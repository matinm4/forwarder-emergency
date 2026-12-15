from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
from typing import Any
from urllib.parse import urlparse
import webbrowser

from src.cleaner import clean_and_attach_footer, strip_own_source_branding
from src.config_schema import ConfigError, load_config, save_config
from src.filters import CandidateInput, evaluate_candidate
from src.schedule import (
    TEHRAN_TZ,
    is_quiet_hours,
    next_scheduled_run_tehran,
    tehran_now,
)

WORKFLOW_FILE = "emergency_forwarder.yml"


def _run_cmd(args: list[str], cwd: Path, timeout: int = 30) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError:
        return 127, "", f"دستور {args[0]} روی سیستم پیدا نشد."
    except subprocess.TimeoutExpired:
        return 124, "", "زمان اجرای دستور به پایان رسید (Timeout)."


def _git_meta(repo_root: Path) -> dict[str, Any]:
    rc_b, branch, _ = _run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], repo_root, 5)
    rc_s, status_out, _ = _run_cmd(["git", "status", "--porcelain", "config/channels.json"], repo_root, 5)
    return {
        "git_branch": branch if rc_b == 0 else None,
        "config_dirty": bool(status_out.strip()) if rc_s == 0 else False,
    }


def _read_status(repo_root: Path) -> dict[str, Any]:
    p = repo_root / "data" / "status.json"
    if not p.exists():
        return {"last_run": None, "channels": {}, "recent_posts": [], "recent_rejections": [], "run_history": []}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {"last_run": None, "channels": {}, "recent_posts": [], "recent_rejections": [], "run_history": []}


def create_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    *,
    repo_root: Path | None = None,
    ui_dir: Path | None = None,
) -> ThreadingHTTPServer:
    root = (repo_root or Path(__file__).resolve().parent).resolve()
    ui = (ui_dir or (root / "dashboard")).resolve()
    config_path = root / "config" / "channels.json"

    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            # Keep terminal clean unless debugging
            pass

        def _send_json(self, status_code: int, payload: Any) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, path: Path) -> None:
            if not path.exists():
                self._send_json(404, {"error": "فایل رابط کاربری پیدا نشد."})
                return
            raw = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_body_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path in {"/", "/index.html"}:
                self._send_html(ui / "index.html")
                return

            if parsed.path == "/api/overview":
                try:
                    cfg = load_config(config_path)
                except Exception as exc:
                    self._send_json(500, {"error": f"خطا در خواندن کانفیگ: {exc}"})
                    return
                settings = cfg["settings"]
                tz_name = settings.get("timezone", "Asia/Tehran")
                now_dt = tehran_now(tz_name)
                q_start = int(settings.get("quiet_hours_start", 1))
                q_end = int(settings.get("quiet_hours_end", 8))
                next_run = next_scheduled_run_tehran(now_dt, q_start, q_end, tz_name)
                meta = {
                    "tehran_now": now_dt.isoformat(timespec="seconds"),
                    "tehran_clock": now_dt.strftime("%H:%M:%S"),
                    "is_quiet": is_quiet_hours(now_dt, q_start, q_end, tz_name),
                    "next_run_tehran": next_run.isoformat(timespec="seconds"),
                    "next_run_clock": next_run.strftime("%H:%M"),
                    **_git_meta(root),
                }
                self._send_json(200, {"config": cfg, "status": _read_status(root), "meta": meta})
                return

            if parsed.path == "/api/actions/runs":
                rc, out, err = _run_cmd(
                    [
                        "gh",
                        "run",
                        "list",
                        "--workflow",
                        WORKFLOW_FILE,
                        "--limit",
                        "12",
                        "--json",
                        "databaseId,status,conclusion,createdAt,event,url,displayTitle",
                    ],
                    root,
                    timeout=20,
                )
                if rc != 0:
                    self._send_json(200, {"ok": False, "runs": [], "error": err or out})
                    return
                try:
                    runs = json.loads(out or "[]")
                except Exception:
                    runs = []
                self._send_json(200, {"ok": True, "runs": runs})
                return

            self._send_json(404, {"error": "مسیر یافت نشد."})

        def do_PUT(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path != "/api/config":
                self._send_json(404, {"error": "مسیر یافت نشد."})
                return
            try:
                body = self._read_body_json()
                save_config(body, config_path)
            except ConfigError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"داده نامعتبر: {exc}"})
                return
            self._send_json(200, {"ok": True, "meta": _git_meta(root)})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)

            if parsed.path == "/api/filter/test":
                try:
                    body = self._read_body_json()
                    cfg = load_config(config_path)
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                    return

                dest_user = str(body.get("dest_username", "")).strip()
                ch = next(
                    (c for c in cfg["channels"] if c["username"].lower() == dest_user.lower()),
                    cfg["channels"][0],
                )
                source_user = str(body.get("source_username", "")).strip() or None
                src_aliases = [
                    a
                    for s in ch["sources"]
                    if source_user and s["target"].lower() == source_user.lower()
                    for a in s.get("aliases", [])
                ]
                raw_text = str(body.get("text", ""))
                media_type = str(body.get("media_type", "text"))
                is_fwd = bool(body.get("is_forwarded", False))
                has_btns = bool(body.get("has_url_buttons", False))
                age_h = float(body.get("age_hours", 0.5))

                now_dt = tehran_now(cfg["settings"].get("timezone", "Asia/Tehran"))
                if body.get("tehran_hour") is not None:
                    h = max(0, min(23, int(body["tehran_hour"])))
                    now_dt = now_dt.replace(hour=h, minute=15, second=0, microsecond=0)
                if body.get("weekday") is not None:
                    # Shift to requested Python weekday (0=Mon..6=Sun)
                    target_wd = int(body["weekday"]) % 7
                    delta = (target_wd - now_dt.weekday()) % 7
                    now_dt = now_dt + timedelta(days=delta)

                stripped, stripped_ents = strip_own_source_branding(
                    raw_text,
                    [],
                    source_username=source_user,
                    source_aliases=src_aliases,
                )
                cand = CandidateInput(
                    source_key=source_user or "@sample_source",
                    source_label=source_user or "مبدأ تست",
                    item_id="preview",
                    text=stripped,
                    posted_at=now_dt - timedelta(hours=age_h),
                    media_type=media_type,
                    media_size_mb=1.0 if media_type != "text" else 0.0,
                    is_forwarded=is_fwd,
                    has_url_buttons=has_btns,
                    category=ch["category"],
                    allowed_media=ch["allowed_media"],
                )
                verdict = evaluate_candidate(cand, cfg["settings"], now=now_dt)
                cleaned_pkg = clean_and_attach_footer(
                    stripped,
                    stripped_ents,
                    dest_username=ch["username"],
                    footer=ch["footers"][0],
                    has_media=(media_type != "text"),
                    source_username=source_user,
                    source_aliases=src_aliases,
                )
                cleaned_text = cleaned_pkg[0] if cleaned_pkg else ""
                dest_count = cleaned_text.lower().count(ch["username"].lower()) if cleaned_text else 0

                self._send_json(
                    200,
                    {
                        "accepted": verdict.accepted and cleaned_pkg is not None,
                        "stage": verdict.stage if cleaned_pkg is not None else "structural",
                        "ad_score": verdict.ad_score,
                        "threshold": cfg["settings"]["ad_score_threshold"],
                        "reasons": verdict.reasons
                        if verdict.reasons
                        else ([] if cleaned_pkg is not None else ["متن پس از پاک‌سازی خالی شد"]),
                        "cleaned_preview": cleaned_text,
                        "dest_handle_count": dest_count,
                        "tested_tehran_time": now_dt.strftime("%Y-%m-%d %H:%M"),
                    },
                )
                return

            if parsed.path == "/api/sync/pull":
                rc, out, err = _run_cmd(["git", "pull", "--rebase"], root, timeout=30)
                if rc != 0:
                    self._send_json(500, {"ok": False, "error": err or out})
                    return
                self._send_json(200, {"ok": True, "output": out or "بروزرسانی با موفقیت انجام شد."})
                return

            if parsed.path == "/api/sync/push":
                try:
                    load_config(config_path)
                except ConfigError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                    return
                _run_cmd(["git", "add", "config/channels.json"], root, timeout=10)
                rc_diff, _, _ = _run_cmd(["git", "diff", "--cached", "--quiet"], root, timeout=10)
                if rc_diff != 0:
                    rc_c, out_c, err_c = _run_cmd(
                        ["git", "commit", "-m", "chore(config): update channels from dashboard"],
                        root,
                        timeout=15,
                    )
                    if rc_c != 0:
                        self._send_json(500, {"ok": False, "error": err_c or out_c})
                        return
                rc_p, out_p, err_p = _run_cmd(["git", "push"], root, timeout=30)
                if rc_p != 0:
                    self._send_json(500, {"ok": False, "error": err_p or out_p})
                    return
                self._send_json(200, {"ok": True, "output": out_p or "تغییرات با موفقیت به گیت‌هاب ارسال شد."})
                return

            if parsed.path == "/api/actions/trigger":
                try:
                    body = self._read_body_json()
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                    return
                cmd = [
                    "gh",
                    "workflow",
                    "run",
                    WORKFLOW_FILE,
                    "-f",
                    f"dry_run={'true' if body.get('dry_run') else 'false'}",
                    "-f",
                    f"target_channel={str(body.get('target_channel') or '').strip()}",
                    "-f",
                    f"ignore_inactivity={'true' if body.get('ignore_inactivity') else 'false'}",
                    "-f",
                    f"ignore_quiet_hours={'true' if body.get('ignore_quiet_hours') else 'false'}",
                ]
                rc, out, err = _run_cmd(cmd, root, timeout=25)
                if rc != 0:
                    self._send_json(500, {"ok": False, "error": err or out})
                    return
                self._send_json(200, {"ok": True, "output": out or "اجرای GitHub Actions با موفقیت شروع شد."})
                return

            self._send_json(404, {"error": "مسیر یافت نشد."})

    return ThreadingHTTPServer((host, port), DashboardHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Emergency Forwarder Monitoring & Management Dashboard")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    server = create_server(args.host, args.port)
    url = f"http://{args.host}:{args.port}"
    print(f"Dashboard running at {url}  (Press Ctrl+C to stop)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
