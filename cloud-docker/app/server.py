#!/usr/bin/env python3
"""Docker control panel API + scheduler for achievements-playground."""

from __future__ import annotations

import json
import mimetypes
import os
import sqlite3
import sys
import threading
import time
import traceback
import urllib.parse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs

BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = DATA_DIR / "state.db"
PORT = int(os.getenv("APP_PORT", "8080"))

RUNNING: set[Tuple[str, str]] = set()
RUNNING_LOCK = threading.Lock()
MAX_RUNS = 100


def db() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


def prune_runs(conn: sqlite3.Connection) -> None:
    conn.execute(
        "DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY id DESC LIMIT ?)",
        (MAX_RUNS,),
    )


def iso_after(minutes: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=max(1, int(minutes)))).isoformat()


def default_profiles() -> list[Dict]:
    owner_a = os.getenv("DEFAULT_OWNER", "your_main_username")
    repo_a = os.getenv("DEFAULT_REPO", "your_sandbox_repo")
    owner_b = os.getenv("FRIEND_OWNER", owner_a)
    repo_b = os.getenv("FRIEND_REPO", repo_a)
    return [
        {
            "id": "account-a",
            "name": "账号 A（主号）",
            "owner": owner_a,
            "repo": repo_a,
            "primary_token_env": "MX_PAT",
            "questioner_token_env": "FRIEND_PAT",
            "answerer_token_env": "MX_PAT",
            "co_author_name": os.getenv("CO_AUTHOR_A_NAME", ""),
            "co_author_email": os.getenv("CO_AUTHOR_A_EMAIL", ""),
        },
        {
            "id": "account-b",
            "name": "账号 B（好友号）",
            "owner": owner_b,
            "repo": repo_b,
            "primary_token_env": "FRIEND_PAT",
            "questioner_token_env": "MX_PAT",
            "answerer_token_env": "FRIEND_PAT",
            "co_author_name": os.getenv("CO_AUTHOR_B_NAME", ""),
            "co_author_email": os.getenv("CO_AUTHOR_B_EMAIL", ""),
        },
    ]


def init_db() -> None:
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS profiles (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              owner TEXT NOT NULL,
              repo TEXT NOT NULL,
              primary_token_env TEXT NOT NULL,
              questioner_token_env TEXT NOT NULL,
              answerer_token_env TEXT NOT NULL,
              co_author_name TEXT NOT NULL DEFAULT '',
              co_author_email TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS jobs (
              profile_id TEXT NOT NULL,
              achievement_id TEXT NOT NULL,
              enabled INTEGER NOT NULL DEFAULT 0,
              interval_minutes INTEGER NOT NULL DEFAULT 30,
              count INTEGER NOT NULL DEFAULT 1,
              owner TEXT NOT NULL,
              repo TEXT NOT NULL,
              branch TEXT NOT NULL DEFAULT 'main',
              token_env TEXT NOT NULL,
              co_author_name TEXT NOT NULL DEFAULT '',
              co_author_email TEXT NOT NULL DEFAULT '',
              questioner_token_env TEXT NOT NULL DEFAULT '',
              answerer_token_env TEXT NOT NULL DEFAULT '',
              close_delay_seconds INTEGER NOT NULL DEFAULT 3,
              delay REAL NOT NULL DEFAULT 1.2,
              status TEXT NOT NULL DEFAULT 'idle',
              last_message TEXT NOT NULL DEFAULT '',
              last_run_at TEXT,
              next_run_at TEXT,
              success_count INTEGER NOT NULL DEFAULT 0,
              PRIMARY KEY (profile_id, achievement_id)
            );

            CREATE TABLE IF NOT EXISTS runs (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              profile_id TEXT NOT NULL,
              achievement_id TEXT NOT NULL,
              source TEXT NOT NULL DEFAULT 'manual',
              started_at TEXT NOT NULL,
              finished_at TEXT,
              status TEXT NOT NULL,
              message TEXT NOT NULL DEFAULT '',
              output TEXT NOT NULL DEFAULT ''
            );
            """
        )

        job_columns = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
        if "success_count" not in job_columns:
            conn.execute("ALTER TABLE jobs ADD COLUMN success_count INTEGER NOT NULL DEFAULT 0")

        for profile in default_profiles():
            conn.execute(
                """
                INSERT OR IGNORE INTO profiles
                  (id, name, owner, repo, primary_token_env, questioner_token_env,
                   answerer_token_env, co_author_name, co_author_email, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile["id"], profile["name"], profile["owner"], profile["repo"],
                    profile["primary_token_env"], profile["questioner_token_env"],
                    profile["answerer_token_env"], profile["co_author_name"],
                    profile["co_author_email"], jobs.now_iso(),
                ),
            )

        for profile in default_profiles():
            for achievement in jobs.ACHIEVEMENTS:
                exists = conn.execute(
                    "SELECT 1 FROM jobs WHERE profile_id=? AND achievement_id=?",
                    (profile["id"], achievement["id"]),
                ).fetchone()
                if exists:
                    continue
                conn.execute(
                    """
                    INSERT INTO jobs (
                      profile_id, achievement_id, enabled, interval_minutes, count,
                      owner, repo, branch, token_env, co_author_name, co_author_email,
                      questioner_token_env, answerer_token_env,
                      close_delay_seconds, delay, status, last_message
                    ) VALUES (?, ?, 0, ?, ?, ?, ?, 'main', ?, ?, ?, ?, ?, 3, 1.2, 'idle', '')
                    """,
                    (
                        profile["id"], achievement["id"], achievement["default_interval"],
                        achievement["default_count"], profile["owner"], profile["repo"],
                        profile["primary_token_env"], profile["co_author_name"],
                        profile["co_author_email"], profile["questioner_token_env"],
                        profile["answerer_token_env"],
                    ),
                )

        prune_runs(conn)


def get_job(profile_id: str, achievement_id: str) -> Optional[Dict]:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM jobs WHERE profile_id=? AND achievement_id=?",
            (profile_id, achievement_id),
        ).fetchone()
    return dict(row) if row else None


def create_run(job: Dict, source: str = "manual") -> Optional[int]:
    key = (job["profile_id"], job["achievement_id"])
    with RUNNING_LOCK:
        if key in RUNNING:
            return None
        RUNNING.add(key)

    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO runs (profile_id, achievement_id, source, started_at, status, message)
            VALUES (?, ?, ?, ?, 'running', '排队中')
            """,
            (job["profile_id"], job["achievement_id"], source, jobs.now_iso()),
        )
        run_id = int(cur.lastrowid)
        conn.execute(
            "UPDATE jobs SET status='running', last_message='执行中' WHERE profile_id=? AND achievement_id=?",
            (job["profile_id"], job["achievement_id"]),
        )
        prune_runs(conn)

    threading.Thread(
        target=execute_run,
        args=(run_id, job),
        name=f"run-{job['profile_id']}-{job['achievement_id']}",
        daemon=True,
    ).start()
    return run_id


def append_output(run_id: int, lines: list[str], message: str) -> None:
    lines.append(message)
    with db() as conn:
        conn.execute(
            "UPDATE runs SET output=? WHERE id=?",
            ("\n".join(lines[-1000:]), run_id),
        )


def execute_run(run_id: int, job: Dict) -> None:
    lines: list[str] = []

    def emit(message: str) -> None:
        append_output(run_id, lines, message)

    status = "success"
    message = ""
    try:
        message = jobs.run_job(job, emit)
    except Exception as exc:
        status = "error"
        message = str(exc)
        jobs.log_line(emit, f"ERROR: {message}")
        jobs.log_line(emit, traceback.format_exc(limit=3))
    finally:
        finished = jobs.now_iso()
        with db() as conn:
            conn.execute(
                """
                UPDATE runs
                SET finished_at=?, status=?, message=?, output=?
                WHERE id=?
                """,
                (finished, status, message[:1000], "\n".join(lines[-1000:]), run_id),
            )
            interval = int(job.get("interval_minutes") or 30)
            success_delta = 1 if status == "success" else 0
            conn.execute(
                """
                UPDATE jobs
                SET status=?, last_message=?, last_run_at=?, next_run_at=?,
                    success_count=success_count+?
                WHERE profile_id=? AND achievement_id=?
                """,
                (
                    status, message[:500], finished, iso_after(interval),
                    success_delta,
                    job["profile_id"], job["achievement_id"],
                ),
            )
        with RUNNING_LOCK:
            RUNNING.discard((job["profile_id"], job["achievement_id"]))


def scheduler_loop() -> None:
    while True:
        try:
            now = jobs.now_iso()
            with db() as conn:
                rows = conn.execute(
                    """
                    SELECT * FROM jobs
                    WHERE enabled=1
                      AND status != 'running'
                      AND (next_run_at IS NULL OR next_run_at <= ?)
                    ORDER BY next_run_at ASC
                    """,
                    (now,),
                ).fetchall()
            for row in rows:
                job = dict(row)
                achievement_id = job.get("achievement_id")
                achievement = jobs.ACHIEVEMENT_MAP.get(achievement_id)
                # 点亮本仓库 只由页面开关 + 立即执行触发，不进入后台自动调度。
                if not achievement or achievement.get("manual") or achievement_id == "light-up-repo":
                    continue
                create_run(job, source="schedule")
        except Exception:
            print("[scheduler] error", flush=True)
            traceback.print_exc()
        time.sleep(20)


class Handler(BaseHTTPRequestHandler):
    server_version = "AchievementsPanel/1.0"

    def _authorized(self) -> bool:
        password = os.getenv("ACCESS_PASSWORD", "").strip()
        if not password:
            return True
        supplied = (
            self.headers.get("x-access-password")
            or self.headers.get("authorization", "").replace("Bearer ", "", 1)
        )
        return supplied == password

    def _send_json(self, data: object, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, message: str, status: int = 400) -> None:
        self._send_json({"ok": False, "error": message}, status)

    def _read_json(self) -> Dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _serve_static(self, path: str) -> None:
        if path in ("/", ""):
            filename = "index.html"
        else:
            filename = path.lstrip("/")
        target = (WEB_DIR / filename).resolve()
        if WEB_DIR.resolve() not in target.parents and target != WEB_DIR.resolve():
            self._send_error("Forbidden", 403)
            return
        if not target.is_file():
            self._send_error("Not found", 404)
            return
        content = target.read_bytes()
        mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", f"{mime}; charset=utf-8" if mime.startswith("text/") or mime in ("application/javascript", "application/json") else mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path.startswith("/api/"):
            if not self._authorized():
                self._send_error("需要访问密码", 401)
                return
            if path == "/api/health":
                self._send_json({"ok": True, "time": jobs.now_iso()})
                return
            if path == "/api/state":
                limit = min(max(int(query.get("limit", [str(MAX_RUNS)])[0]), 1), MAX_RUNS)
                with db() as conn:
                    profiles = [dict(row) for row in conn.execute("SELECT * FROM profiles ORDER BY created_at, id")]
                    job_rows = [dict(row) for row in conn.execute("SELECT * FROM jobs ORDER BY profile_id, achievement_id")]
                    runs = [
                        dict(row) for row in conn.execute(
                            """
                            SELECT id, profile_id, achievement_id, source, started_at,
                                   finished_at, status, message
                            FROM runs ORDER BY id DESC LIMIT ?
                            """,
                            (limit,),
                        )
                    ]
                success_total = sum(int(job.get("success_count") or 0) for job in job_rows)
                self._send_json(
                    {
                        "ok": True,
                        "achievements": jobs.ACHIEVEMENTS,
                        "profiles": profiles,
                        "jobs": job_rows,
                        "runs": runs,
                        "tokens": {name: bool(os.getenv(name, "").strip()) for name in jobs.TOKEN_ENV_NAMES},
                        "server": {
                            "time": jobs.now_iso(),
                            "scheduler": "running",
                            "success_count_total": success_total,
                        },
                    }
                )
                return
            if path == "/api/logs":
                run_id = query.get("run_id", [""])[0]
                with db() as conn:
                    row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
                if not row:
                    self._send_error("运行记录不存在", 404)
                    return
                self._send_json({"ok": True, "run": dict(row)})
                return
            self._send_error("未知接口", 404)
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if not self._authorized():
            self._send_error("需要访问密码", 401)
            return
        try:
            payload = self._read_json()
        except Exception:
            self._send_error("JSON 格式错误")
            return

        if path == "/api/profile":
            profile_id = str(payload.get("id", "")).strip()
            if not profile_id:
                self._send_error("缺少档案 id")
                return
            fields = [
                "name", "owner", "repo", "primary_token_env",
                "questioner_token_env", "answerer_token_env",
                "co_author_name", "co_author_email",
            ]
            values = [str(payload.get(field, "") or "").strip() for field in fields]
            with db() as conn:
                current = conn.execute("SELECT * FROM profiles WHERE id=?", (profile_id,)).fetchone()
                if not current:
                    conn.execute(
                        """
                        INSERT INTO profiles
                          (id, name, owner, repo, primary_token_env, questioner_token_env,
                           answerer_token_env, co_author_name, co_author_email, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (profile_id, *values, jobs.now_iso()),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE profiles SET name=?, owner=?, repo=?, primary_token_env=?,
                          questioner_token_env=?, answerer_token_env=?,
                          co_author_name=?, co_author_email=? WHERE id=?
                        """,
                        (*values, profile_id),
                    )
            self._send_json({"ok": True})
            return

        if path == "/api/job":
            profile_id = str(payload.get("profile_id", "")).strip()
            achievement_id = str(payload.get("achievement_id", "")).strip()
            job = get_job(profile_id, achievement_id)
            if not job:
                self._send_error("任务不存在", 404)
                return

            update_map = {
                "owner": str,
                "repo": str,
                "branch": str,
                "token_env": str,
                "co_author_name": str,
                "co_author_email": str,
                "questioner_token_env": str,
                "answerer_token_env": str,
                "last_message": str,
                "enabled": int,
                "interval_minutes": int,
                "count": int,
                "close_delay_seconds": int,
                "delay": float,
            }
            updates = {}
            for field, converter in update_map.items():
                if field in payload:
                    try:
                        updates[field] = converter(payload[field])
                    except Exception:
                        self._send_error(f"字段 {field} 格式错误")
                        return

            old_enabled = int(job.get("enabled") or 0)
            old_interval = int(job.get("interval_minutes") or 30)
            new_enabled = int(updates.get("enabled", old_enabled))
            new_interval = int(updates.get("interval_minutes", old_interval))

            if "enabled" in updates:
                updates["enabled"] = 1 if new_enabled else 0
            if "interval_minutes" in updates:
                updates["interval_minutes"] = max(1, new_interval)
            if "count" in updates:
                updates["count"] = max(0, int(updates["count"]))
            if "close_delay_seconds" in updates:
                updates["close_delay_seconds"] = min(240, max(3, int(updates["close_delay_seconds"])))
            if "delay" in updates:
                updates["delay"] = max(0.5, float(updates["delay"]))

            if new_enabled and not old_enabled:
                updates["next_run_at"] = jobs.now_iso()
            elif new_enabled and new_interval != old_interval:
                updates["next_run_at"] = iso_after(new_interval)
            elif not new_enabled:
                updates["next_run_at"] = None

            if updates:
                assignments = ", ".join(f"{field}=?" for field in updates)
                with db() as conn:
                    conn.execute(
                        f"UPDATE jobs SET {assignments} WHERE profile_id=? AND achievement_id=?",
                        (*updates.values(), profile_id, achievement_id),
                    )
            self._send_json({"ok": True})
            return

        if path == "/api/run":
            profile_id = str(payload.get("profile_id", "")).strip()
            achievement_id = str(payload.get("achievement_id", "")).strip()
            job = get_job(profile_id, achievement_id)
            if not job:
                self._send_error("任务不存在", 404)
                return
            # 点亮本仓库：每个账号每次部署仅允许执行一次。
            if achievement_id == "light-up-repo" and int(job.get("success_count") or 0) >= 1:
                self._send_error("该账号已点亮过本仓库，每个账号每次部署只能点击一次", 409)
                return
            run_id = create_run(job, source="manual")
            if run_id is None:
                self._send_error("该任务正在执行中", 409)
                return
            self._send_json({"ok": True, "run_id": run_id})
            return

        self._send_error("未知接口", 404)

    def log_message(self, fmt: str, *args) -> None:
        print(f"[http] {self.address_string()} - {fmt % args}", flush=True)


def main() -> None:
    init_db()
    threading.Thread(target=scheduler_loop, name="scheduler", daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"achievements panel listening on 0.0.0.0:{PORT}", flush=True)
    print(f"data dir: {DATA_DIR}", flush=True)
    print(f"source root: {jobs.SOURCE_ROOT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
