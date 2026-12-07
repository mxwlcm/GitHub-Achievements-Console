#!/usr/bin/env python3
"""Achievement job executors for the Docker control panel.

All GitHub operations use Personal Access Tokens supplied through container
environment variables. Token values are never written to the database or logs.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

SOURCE_ROOT = Path(os.getenv("SOURCE_ROOT", str(Path(__file__).resolve().parent.parent.parent)))
BATCH_SCRIPT = SOURCE_ROOT / "scripts" / "pull-shark-batch.py"
DATA_DIR = Path(os.getenv("DATA_DIR", str(Path(__file__).resolve().parent.parent / "data")))
DB_PATH = DATA_DIR / "state.db"
GITHUB_API = "https://api.github.com"
GITHUB_GRAPHQL = f"{GITHUB_API}/graphql"

ACHIEVEMENTS: List[Dict] = [
    {
        "id": "pull-shark",
        "name": "Pull Shark",
        "short": "合并 PR 解锁，按累计合并数升级。",
        "icon": "https://github.githubassets.com/assets/pull-shark-default-498c279a747d.png",
        "tiers": [
            {"tier": "Base", "threshold": 2},
            {"tier": "Bronze", "threshold": 16},
            {"tier": "Silver", "threshold": 128},
            {"tier": "Gold", "threshold": 1024},
        ],
        "default_interval": 15,
        "default_count": 1,
        "manual": False,
    },
    {
        "id": "pair-extraordinaire",
        "name": "Pair Extraordinaire",
        "short": "合并带 Co-authored-by 的提交，计入共同作者。",
        "icon": "https://github.githubassets.com/assets/pair-extraordinaire-default-579438a20e01.png",
        "tiers": [
            {"tier": "Base", "threshold": 1},
            {"tier": "Bronze", "threshold": 10},
            {"tier": "Silver", "threshold": 24},
            {"tier": "Gold", "threshold": 48},
        ],
        "default_interval": 15,
        "default_count": 1,
        "manual": False,
    },
    {
        "id": "galaxy-brain",
        "name": "Galaxy Brain",
        "short": "回答被提问者标记为 Accepted Answer。",
        "icon": "https://github.githubassets.com/assets/galaxy-brain-gold-9c2c03fd1acf.png",
        "tiers": [
            {"tier": "Base", "threshold": 2},
            {"tier": "Bronze", "threshold": 8},
            {"tier": "Silver", "threshold": 16},
            {"tier": "Gold", "threshold": 32},
        ],
        "default_interval": 30,
        "default_count": 2,
        "manual": False,
    },
    {
        "id": "quickdraw",
        "name": "Quickdraw",
        "short": "5 分钟内关闭刚创建的 Issue。",
        "icon": "https://github.githubassets.com/assets/quickdraw-default-39c6aec8ff89.png",
        "tiers": [{"tier": "Default", "threshold": 1}],
        "default_interval": 60,
        "default_count": 1,
        "manual": False,
    },
    {
        "id": "yolo",
        "name": "YOLO",
        "short": "不请求审查，直接合并 Pull Request。",
        "icon": "https://github.githubassets.com/assets/yolo-default-be0bbff04951.png",
        "tiers": [{"tier": "Default", "threshold": 1}],
        "default_interval": 60,
        "default_count": 1,
        "manual": False,
    },
    {
        "id": "light-up-repo",
        "name": "点亮本仓库",
        "short": "一键点亮本开源仓库 GitHub-Achievements-Console 的 Star，已点亮自动跳过。",
        "icon": "https://github.githubassets.com/assets/starstruck-gold-a35e077693cc.png",
        "tiers": [{"tier": "Default", "threshold": 1}],
        "default_interval": 1440,
        "default_count": 1,
        "manual": False,
    },
    {
        "id": "public-sponsor",
        "name": "Public Sponsor",
        "short": "公开赞助开发者或组织，需手动完成。",
        "icon": "https://github.githubassets.com/assets/public-sponsor-default-9fa68986b057.png",
        "tiers": [{"tier": "Default", "threshold": 1}],
        "default_interval": 1440,
        "default_count": 0,
        "manual": True,
    },
    {
        "id": "starstruck",
        "name": "Starstruck",
        "short": "公开仓库获得不同用户的 Star，需真实社区行为。",
        "icon": "https://github.githubassets.com/assets/starstruck-gold-a35e077693cc.png",
        "tiers": [
            {"tier": "Base", "threshold": 16},
            {"tier": "Bronze", "threshold": 128},
            {"tier": "Silver", "threshold": 512},
            {"tier": "Gold", "threshold": 4096},
        ],
        "default_interval": 1440,
        "default_count": 0,
        "manual": True,
    },
]

ACHIEVEMENT_MAP = {item["id"]: item for item in ACHIEVEMENTS}
TOKEN_ENV_NAMES = ["GITHUB_TOKEN", "MX_PAT", "FRIEND_PAT", "QUESTIONER_TOKEN", "ANSWERER_TOKEN"]


class JobError(RuntimeError):
    """Raised when a job cannot complete."""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def log_line(log: Callable[[str], None], message: str) -> None:
    text = str(message).rstrip()
    if text:
        log(f"[{now_iso()}] {text}")


def token_from_env(name: Optional[str], label: str = "Token") -> str:
    if not name:
        raise JobError(f"未配置 {label} 的环境变量名")
    value = os.environ.get(name, "").strip()
    if not value:
        raise JobError(f"环境变量 {name} 未配置或为空（{label}）")
    return value


def _http_json(
    url: str,
    token: str,
    method: str = "GET",
    body: Optional[Dict] = None,
    graphql_variables: Optional[Dict] = None,
) -> Dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "achievements-playground-docker-panel",
        "Content-Type": "application/json",
    }
    payload: Optional[Dict] = None
    if url == GITHUB_GRAPHQL:
        payload = {"query": body or "", "variables": graphql_variables or {}}
    elif body is not None:
        payload = body
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:600]
        except Exception:
            pass
        raise JobError(f"GitHub HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise JobError(f"GitHub 请求失败: {exc}") from exc


def _graphql(token: str, query: str, variables: Optional[Dict] = None) -> Dict:
    result = _http_json(GITHUB_GRAPHQL, token, "POST", query, graphql_variables=variables)
    if result.get("errors"):
        messages = "; ".join(str(item.get("message", item)) for item in result["errors"])
        raise JobError(f"GraphQL 错误: {messages[:600]}")
    return result.get("data", {})


def _auto_coauthor(job: Dict, token: str, log: Callable[[str], None]) -> "tuple[str, str]":
    """未配置共同作者时，自动交叉配置：取另一个账号档案的 owner，并查询其 GitHub noreply 邮箱。"""
    profile_id = (job.get("profile_id") or "").strip()
    other_owner = ""
    try:
        conn = sqlite3.connect(str(DB_PATH), timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT owner FROM profiles WHERE id <> ? ORDER BY id LIMIT 1",
                (profile_id,),
            ).fetchone()
            if row:
                other_owner = (row["owner"] or "").strip()
        finally:
            conn.close()
    except Exception as exc:
        raise JobError(f"自动获取共同作者失败（读取数据库）: {exc}") from exc

    if not other_owner:
        raise JobError(
            "Pair Extraordinaire 需要配置共同作者名称和 noreply 邮箱，"
            "或确保另一个账号档案的 owner 已正确配置"
        )

    user = _http_json(f"{GITHUB_API}/users/{other_owner}", token)
    login = (user.get("login") or other_owner).strip()
    uid = user.get("id")
    if not uid:
        raise JobError(f"无法获取 {other_owner} 的 GitHub ID，请手动配置共同作者邮箱")
    email = f"{uid}+{login}@users.noreply.github.com"
    log_line(log, f"未手动配置共同作者，已自动交叉配置: {login} <{email}>")
    return login, email


def _run_batch(job: Dict, log: Callable[[str], None], coauthor: bool) -> str:
    token = token_from_env(job.get("token_env"), "主账号 Token")
    if not BATCH_SCRIPT.exists():
        raise JobError(f"找不到原仓库脚本: {BATCH_SCRIPT}")

    owner = (job.get("owner") or "").strip()
    repo = (job.get("repo") or "").strip()
    if not owner or not repo:
        raise JobError("目标仓库 owner / repo 未配置")

    count = max(1, int(job.get("count") or 1))
    delay = max(0.5, float(job.get("delay") or 1.2))
    branch = (job.get("branch") or "main").strip() or "main"

    cmd = [
        sys.executable,
        str(BATCH_SCRIPT),
        "--owner", owner,
        "--repo", repo,
        "--count", str(count),
        "--branch", branch,
        "--delay", str(delay),
    ]
    if coauthor:
        name = (job.get("co_author_name") or "").strip()
        email = (job.get("co_author_email") or "").strip()
        if not name or not email:
            # 留空时自动交叉配置：共同作者 = 另一个账号档案的 owner + 其 noreply 邮箱。
            name, email = _auto_coauthor(job, token, log)
        cmd += ["--coauthor-name", name, "--coauthor-email", email]

    env = os.environ.copy()
    env["GITHUB_TOKEN"] = token
    env["PYTHONUNBUFFERED"] = "1"

    log_line(log, f"开始执行: {owner}/{repo}, count={count}, coauthor={'yes' if coauthor else 'no'}")
    process = subprocess.Popen(
        cmd,
        cwd=str(SOURCE_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert process.stdout is not None
    for line in process.stdout:
        log_line(log, line)
    code = process.wait()
    if code != 0:
        raise JobError(f"原仓库批量脚本退出码 {code}")
    return f"执行完成，脚本退出码 {code}"


def _run_quickdraw(job: Dict, log: Callable[[str], None]) -> str:
    token = token_from_env(job.get("token_env"), "主账号 Token")
    owner = (job.get("owner") or "").strip()
    repo = (job.get("repo") or "").strip()
    if not owner or not repo:
        raise JobError("目标仓库 owner / repo 未配置")

    delay = int(job.get("close_delay_seconds") or 3)
    delay = min(max(delay, 3), 240)

    issue = _http_json(
        f"{GITHUB_API}/repos/{owner}/{repo}/issues",
        token,
        "POST",
        {
            "title": f"Quickdraw automated trigger {int(time.time())}",
            "body": "Automatically created and closed by achievements-playground Docker panel.",
        },
    )
    number = issue.get("number")
    if not number:
        raise JobError("创建 Issue 失败，返回中没有 issue number")
    log_line(log, f"Issue #{number} 已创建，{delay} 秒后关闭")

    time.sleep(delay)
    _http_json(
        f"{GITHUB_API}/repos/{owner}/{repo}/issues/{number}",
        token,
        "PATCH",
        {"state": "closed", "state_reason": "completed"},
    )
    return f"Issue #{number} 已在 {delay} 秒内关闭"


def _run_galaxy(job: Dict, log: Callable[[str], None]) -> str:
    questioner = token_from_env(job.get("questioner_token_env"), "提问者 Token")
    answerer = token_from_env(job.get("answerer_token_env"), "回答者 Token")
    owner = (job.get("owner") or "").strip()
    repo = (job.get("repo") or "").strip()
    if not owner or not repo:
        raise JobError("目标仓库 owner / repo 未配置")

    query = """
    query($owner: String!, $name: String!) {
      repository(owner: $owner, name: $name) {
        id
        discussionCategories(first: 20) {
          nodes { id name isAnswerable }
        }
      }
    }
    """
    data = _graphql(questioner, query, {"owner": owner, "name": repo})
    repository = data.get("repository") or {}
    repo_id = repository.get("id")
    categories = (repository.get("discussionCategories") or {}).get("nodes") or []
    category = next((item for item in categories if item.get("isAnswerable")), None)
    if not repo_id or not category:
        raise JobError("未找到可回答的 Q&A Discussion 分类，请先在仓库启用 Discussions 和 Q&A 分类")
    log_line(log, f"仓库 ID={repo_id}，分类={category.get('name')}")

    count = max(1, int(job.get("count") or 2))
    stamp = int(time.time())
    done = 0
    for i in range(1, count + 1):
        create_mutation = """
        mutation($repositoryId: ID!, $categoryId: ID!, $title: String!, $body: String!) {
          createDiscussion(input: {
            repositoryId: $repositoryId,
            categoryId: $categoryId,
            title: $title,
            body: $body
          }) { discussion { id } }
        }
        """
        created = _graphql(
            questioner,
            create_mutation,
            {
                "repositoryId": repo_id,
                "categoryId": category["id"],
                "title": f"Quick question #{stamp}-{i}",
                "body": f"How should module #{i} be configured in this sandbox?",
            },
        )
        discussion_id = ((created.get("createDiscussion") or {}).get("discussion") or {}).get("id")
        if not discussion_id:
            raise JobError("创建 Discussion 失败")

        answer_mutation = """
        mutation($discussionId: ID!, $body: String!) {
          addDiscussionComment(input: { discussionId: $discussionId, body: $body }) {
            comment { id }
          }
        }
        """
        answered = _graphql(
            answerer,
            answer_mutation,
            {
                "discussionId": discussion_id,
                "body": f"Here is the recommended verified solution for module #{i}.",
            },
        )
        comment_id = ((answered.get("addDiscussionComment") or {}).get("comment") or {}).get("id")
        if not comment_id:
            raise JobError("回答 Discussion 失败")

        accept_mutation = """
        mutation($id: ID!) {
          markDiscussionCommentAsAnswer(input: { id: $id }) {
            discussion { id }
          }
        }
        """
        _graphql(questioner, accept_mutation, {"id": comment_id})
        done += 1
        log_line(log, f"[{done}/{count}] 回答已标记为 Accepted Answer")
        time.sleep(0.8)

    return f"已完成 {done} 组 Q&A 回答采纳"


def _http_status(url: str, token: str, method: str = "GET") -> int:
    """Return the HTTP status code, treating 204/404 as valid answers."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "achievements-playground-docker-panel",
        "Content-Length": "0",
    }
    req = urllib.request.Request(url, data=None, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        if exc.code in (204, 404):
            return exc.code
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:600]
        except Exception:
            pass
        raise JobError(f"GitHub HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise JobError(f"GitHub 请求失败: {exc}") from exc


def _star_repo_once(token: str, owner: str, repo: str, log: Callable[[str], None]) -> str:
    """点亮一次 Star：已点亮（204）自动跳过，未点亮（404）执行 PUT 点亮。"""
    star_url = f"{GITHUB_API}/user/starred/{owner}/{repo}"
    log_line(log, f"检查是否已点亮：{owner}/{repo}")
    status = _http_status(star_url, token, "GET")
    if status == 204:
        log_line(log, f"账号已点亮 {owner}/{repo}，跳过（不重复点亮）")
        return "已经 Star 过了"

    log_line(log, f"开始点亮 Star：{owner}/{repo}")
    status = _http_status(star_url, token, "PUT")
    if status != 204:
        raise JobError(f"点亮 Star 失败，HTTP {status}")
    log_line(log, f"已点亮 Star：{owner}/{repo}")
    return "Star 成功"


def _run_light_up_repo(job: Dict, log: Callable[[str], None]) -> str:
    token = token_from_env(job.get("token_env"), "主账号 Token")
    # 目标固定为本开源仓库，可用环境变量覆盖。
    owner = os.getenv("STARSTRUCK_REPO_OWNER", "mxwlcm").strip()
    repo = os.getenv("STARSTRUCK_REPO_NAME", "GitHub-Achievements-Console").strip()
    return _star_repo_once(token, owner, repo, log)


def run_job(job: Dict, log: Callable[[str], None]) -> str:
    achievement_id = job.get("achievement_id")
    achievement = ACHIEVEMENT_MAP.get(achievement_id)
    if not achievement:
        raise JobError(f"未知成就: {achievement_id}")

    if achievement["manual"]:
        log_line(log, f"{achievement['name']} 是手动成就，不执行自动脚本。")
        return "手动成就：请按说明在 GitHub 页面完成"

    log_line(log, f"=== 开始 {achievement['name']} ===")
    if achievement_id == "pull-shark":
        result = _run_batch(job, log, coauthor=False)
    elif achievement_id == "pair-extraordinaire":
        result = _run_batch(job, log, coauthor=True)
    elif achievement_id == "yolo":
        result = _run_batch(job, log, coauthor=False)
    elif achievement_id == "quickdraw":
        result = _run_quickdraw(job, log)
    elif achievement_id == "galaxy-brain":
        result = _run_galaxy(job, log)
    elif achievement_id == "light-up-repo":
        result = _run_light_up_repo(job, log)
    else:
        raise JobError(f"成就 {achievement_id} 暂无执行器")

    log_line(log, f"=== 完成: {result} ===")
    return result
