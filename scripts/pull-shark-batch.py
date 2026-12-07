#!/usr/bin/env python3
"""
Pull Shark & Pair Extraordinaire Batch Automation (Cross-Platform Python 3)

Features:
- Creates and merges varied conventional-commit Pull Requests via the GitHub Git Data & Pulls REST API.
- Optional Co-authored-by trailer support to advance Pair Extraordinaire simultaneously.
- Live profile check option (--stop-on-gold) that stops automatically as soon as Pull Shark Gold unlocks.
- Uses GITHUB_TOKEN env var, --token argument, or Git Credential Manager automatically.
- Commit/branch numbers use a persistent global counter instead of resetting to #1 on every run.
  The first run seeds the counter from the latest PR number in the target repository.

Usage:
    python scripts/pull-shark-batch.py --owner YOUR_USER --repo YOUR_REPO --count 50
    python scripts/pull-shark-batch.py --owner YOUR_USER --repo YOUR_REPO --count 100 \
        --coauthor-name FriendHandle --coauthor-email "12345+FriendHandle@users.noreply.github.com" \
        --stop-on-gold
    python scripts/pull-shark-batch.py --owner YOUR_USER --repo YOUR_REPO --count 1 --start-index 1964
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path


TASK_CATALOG = [
    ("feat", "tracker", "add export to json flag for achievement dashboard", "cli/exporters", "py"),
    ("fix", "parser", "handle missing hovercard elements gracefully", "cli/parsers", "py"),
    ("docs", "badges", "document pair extraordinaire co-author evaluation timing", "docs/badges", "md"),
    ("perf", "http", "reuse persistent keep-alive connections for api calls", "src/net", "ts"),
    ("test", "schema", "validate tier threshold monotonicity across all badges", "tests/schema", "py"),
    ("refactor", "config", "extract shared repository constants to config module", "src/config", "ts"),
    ("docs", "faq", "clarify pull shark default branch merge requirement", "docs/faq", "md"),
    ("chore", "deps", "pin workflow action versions for reproducible ci runs", "configs/ci", "yaml"),
    ("feat", "cli", "display progress bar toward next achievement tier", "cli/ui", "py"),
    ("fix", "state", "handle utf-8 bom when loading persisted state json", "src/storage", "ts"),
]

SOURCE_ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = SOURCE_ROOT / ".achievement_batch_state.json"
LOCK_PATH = SOURCE_ROOT / ".achievement_batch.lock"
LOCK_TIMEOUT_SECONDS = 60
LOCK_STALE_SECONDS = 600


def resolve_token(cli_token):
    if cli_token:
        return cli_token
    if os.environ.get("GITHUB_TOKEN"):
        return os.environ["GITHUB_TOKEN"]
    try:
        proc = subprocess.Popen(
            ["git", "credential", "fill"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        stdout, _ = proc.communicate("protocol=https\nhost=github.com\n", timeout=10)
        for line in stdout.splitlines():
            if line.startswith("password="):
                return line.split("=", 1)[1].strip()
    except Exception:
        pass
    return None


def api_call(url, headers, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        if resp.status == 204:
            return True
        return json.loads(resp.read().decode("utf-8"))


class BatchLock:
    """Cross-platform file lock for serializing counter allocation."""

    def __init__(self, path: Path):
        self.path = path
        self._acquired = False

    def __enter__(self) -> "BatchLock":
        deadline = time.time() + LOCK_TIMEOUT_SECONDS
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, str(os.getpid()).encode("utf-8"))
                finally:
                    os.close(fd)
                self._acquired = True
                return self
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except OSError:
                    age = 0
                if age > LOCK_STALE_SECONDS:
                    try:
                        self.path.unlink()
                    except OSError:
                        pass
                    continue
                if time.time() >= deadline:
                    raise RuntimeError(f"等待批量任务锁超时: {self.path}")
                time.sleep(0.2)

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._acquired:
            try:
                self.path.unlink()
            except OSError:
                pass
            self._acquired = False


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {}
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state: dict) -> None:
    tmp_path = STATE_PATH.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, STATE_PATH)


def state_key(owner: str, repo: str, branch: str) -> str:
    return f"{owner}/{repo}:{branch}"


def fetch_latest_pr_number(owner: str, repo: str, headers: dict) -> int:
    try:
        pulls = api_call(
            f"https://api.github.com/repos/{owner}/{repo}/pulls"
            "?state=all&sort=created&direction=desc&per_page=1",
            headers,
        )
        if isinstance(pulls, list) and pulls:
            return int(pulls[0].get("number") or 0)
    except Exception as exc:
        print(f"WARN: 无法读取最新 PR 号，改用本地计数: {exc}", file=sys.stderr)
    return 0


def allocate_start_index(owner, repo, branch, count, headers, explicit_start=None) -> int:
    key = state_key(owner, repo, branch)
    with BatchLock(LOCK_PATH):
        state = load_state()
        if explicit_start is not None:
            start = max(1, int(explicit_start))
        else:
            entry = state.get(key)
            if isinstance(entry, dict) and entry.get("next_index"):
                start = int(entry["next_index"])
            else:
                latest = fetch_latest_pr_number(owner, repo, headers)
                start = latest + 1
                print(f"首次运行：以最新 PR #{latest} 为基准，起始编号为 #{start}")
        state[key] = {"next_index": start + count}
        save_state(state)
        return start


def check_pull_shark_gold(owner):
    url = f"https://github.com/{owner}?tab=achievements"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        for tag in re.findall(r"<img[^>]+achievement[^>]+>", html, re.IGNORECASE):
            if 'alt="Achievement: Pull Shark"' in tag and "gold" in tag.lower():
                return True
    except Exception:
        pass
    return False


def main():
    parser = argparse.ArgumentParser(description="Batch Pull Shark / Pair Extraordinaire PR merger")
    parser.add_argument("--owner", required=True, help="GitHub username or repo owner")
    parser.add_argument("--repo", required=True, help="Target sandbox repository name")
    parser.add_argument("--count", type=int, default=20, help="Maximum number of PRs to merge in this run")
    parser.add_argument("--branch", default="main", help="Default branch name (default: main)")
    parser.add_argument("--delay", type=float, default=1.2, help="Delay in seconds between PRs (default: 1.2)")
    parser.add_argument("--token", default=None, help="GitHub PAT (defaults to GITHUB_TOKEN or git credential)")
    parser.add_argument("--coauthor-name", default=None, help="Optional co-author GitHub handle")
    parser.add_argument("--coauthor-email", default=None, help="Optional co-author GitHub noreply email")
    parser.add_argument("--stop-on-gold", action="store_true", help="Check profile every 5 PRs and stop once Pull Shark Gold unlocks")
    parser.add_argument("--start-index", type=int, default=None, help="Override the first batch index (default: persistent counter or latest PR + 1)")
    args = parser.parse_args()

    token = resolve_token(args.token)
    if not token:
        print("ERROR: No GitHub token found. Pass --token, set GITHUB_TOKEN, or sign in with Git Credential Manager.", file=sys.stderr)
        sys.exit(1)

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Achievements-Playground-Batch",
    }

    merged_count = 0
    consecutive_errors = 0

    start_index = allocate_start_index(
        args.owner, args.repo, args.branch, args.count, headers, args.start_index
    )
    end_index = start_index + args.count - 1

    print(
        f"=== Starting batch run on {args.owner}/{args.repo} "
        f"(max {args.count} PRs, batch items #{start_index}-#{end_index}) ==="
    )

    for i in range(1, args.count + 1):
        batch_index = start_index + i - 1
        commit_type, scope, desc, folder, ext = TASK_CATALOG[(batch_index - 1) % len(TASK_CATALOG)]
        ts_suffix = int(time.time()) % 100000

        commit_msg = f"{commit_type}({scope}): {desc} (#{batch_index})"
        if args.coauthor_name and args.coauthor_email:
            commit_msg += f"\n\nCo-authored-by: {args.coauthor_name} <{args.coauthor_email}>"

        pr_title = f"{commit_type}({scope}): {desc}"
        file_path = f"{folder}/batch_{ts_suffix}_{batch_index}.{ext}"
        branch_name = f"{commit_type}/{scope}-b{batch_index}-{ts_suffix}"
        file_content = (
            f"# Module: {scope}\n"
            f"# Type: {commit_type}\n"
            f"# Batch Item: #{batch_index}\n"
            f"# Timestamp: {time.strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
        )

        try:
            # Check rate limit every 25 PRs
            if i % 25 == 0:
                rl = api_call("https://api.github.com/rate_limit", headers)
                remaining = rl["rate"]["remaining"]
                print(f"[Checkpoint #{batch_index}] API Rate limit remaining: {remaining}/5000")
                if remaining < 150:
                    print("Rate limit safety buffer reached (<150). Stopping cleanly.")
                    break

            ref = api_call(f"https://api.github.com/repos/{args.owner}/{args.repo}/git/ref/heads/{args.branch}", headers)
            parent_sha = ref["object"]["sha"]

            blob = api_call(
                f"https://api.github.com/repos/{args.owner}/{args.repo}/git/blobs",
                headers,
                "POST",
                {"content": file_content, "encoding": "utf-8"},
            )
            tree = api_call(
                f"https://api.github.com/repos/{args.owner}/{args.repo}/git/trees",
                headers,
                "POST",
                {
                    "base_tree": parent_sha,
                    "tree": [{"path": file_path, "mode": "100644", "type": "blob", "sha": blob["sha"]}],
                },
            )
            commit = api_call(
                f"https://api.github.com/repos/{args.owner}/{args.repo}/git/commits",
                headers,
                "POST",
                {"message": commit_msg, "tree": tree["sha"], "parents": [parent_sha]},
            )
            api_call(
                f"https://api.github.com/repos/{args.owner}/{args.repo}/git/refs",
                headers,
                "POST",
                {"ref": f"refs/heads/{branch_name}", "sha": commit["sha"]},
            )
            pr = api_call(
                f"https://api.github.com/repos/{args.owner}/{args.repo}/pulls",
                headers,
                "POST",
                {
                    "title": pr_title,
                    "body": f"### Summary\n- Module: `{scope}`\n- Type: `{commit_type}`\n- Automated sandbox PR",
                    "head": branch_name,
                    "base": args.branch,
                },
            )

            time.sleep(0.7)

            merged = False
            for _ in range(3):
                try:
                    m = api_call(
                        f"https://api.github.com/repos/{args.owner}/{args.repo}/pulls/{pr['number']}/merge",
                        headers,
                        "PUT",
                        {"merge_method": "merge"},
                    )
                    merged = bool(m.get("merged", True))
                    break
                except Exception:
                    time.sleep(2)

            try:
                api_call(
                    f"https://api.github.com/repos/{args.owner}/{args.repo}/git/refs/heads/{branch_name}",
                    headers,
                    "DELETE",
                )
            except Exception:
                pass

            if merged:
                merged_count += 1
                consecutive_errors = 0
                print(f"[{merged_count}/{args.count}] Merged PR #{pr['number']} (batch #{batch_index}, {pr_title})")

                if args.stop_on_gold and merged_count % 5 == 0:
                    if check_pull_shark_gold(args.owner):
                        print("Pull Shark Gold detected live on profile! Stopping early.")
                        break

            time.sleep(args.delay)

        except urllib.error.HTTPError as e:
            consecutive_errors += 1
            print(f"HTTP {e.code} on item #{batch_index}", file=sys.stderr)
            if e.code in (403, 429) or consecutive_errors >= 5:
                print("Stopping cleanly due to rate limit or repeated errors.", file=sys.stderr)
                break
            time.sleep(5)
        except Exception as e:
            consecutive_errors += 1
            print(f"Error on item #{batch_index}: {e}", file=sys.stderr)
            if consecutive_errors >= 5:
                break
            time.sleep(5)

    print(f"=== Completed. Total merged in this run: {merged_count} ===")


if __name__ == "__main__":
    main()
