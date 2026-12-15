import json
from pathlib import Path
import threading
import urllib.error
import urllib.request

import pytest

from dashboard import create_server


@pytest.fixture()
def live_dashboard(tmp_path):
    # Copy default config into isolated tmp_path so tests never mutate repo config
    cfg_dir = tmp_path / "config"
    data_dir = tmp_path / "data"
    cfg_dir.mkdir()
    data_dir.mkdir()
    (cfg_dir / "channels.json").write_text(
        Path("config/channels.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (data_dir / "status.json").write_text(
        Path("data/status.json").read_text(encoding="utf-8"), encoding="utf-8"
    )

    server = create_server(
        host="127.0.0.1",
        port=0,
        repo_root=tmp_path,
        ui_dir=Path("dashboard").resolve(),
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", tmp_path
    finally:
        server.shutdown()
        server.server_close()


def _req(url: str, method: str = "GET", payload: dict | None = None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def test_overview_endpoint_returns_channels_and_tehran_meta(live_dashboard):
    base, _ = live_dashboard
    code, body = _req(f"{base}/api/overview")
    assert code == 200
    assert len(body["config"]["channels"]) == 5
    assert "tehran_now" in body["meta"]
    assert "is_quiet" in body["meta"]


def test_put_config_persists_valid_edit_and_blocks_private_invite_leak(live_dashboard):
    base, tmp_root = live_dashboard
    _, overview = _req(f"{base}/api/overview")
    cfg = overview["config"]

    # Valid edit: add a new source channel to @GameGlitchIR
    cfg["channels"][2]["sources"].append(
        {"target": "@NewGameFeed", "label": "فید گیم جدید", "aliases": [], "enabled": True}
    )
    code, resp = _req(f"{base}/api/config", method="PUT", payload=cfg)
    assert code == 200
    assert resp["ok"] is True

    saved = json.loads((tmp_root / "config/channels.json").read_text(encoding="utf-8"))
    assert any(s["target"] == "@NewGameFeed" for s in saved["channels"][2]["sources"])

    # Security guard: attempting to save a plaintext private invite MUST fail with 400
    cfg["channels"][0]["sources"][0]["target"] = "https://t.me/+LeakedInvite9999"
    bad_code, bad_resp = _req(f"{base}/api/config", method="PUT", payload=cfg)
    assert bad_code == 400
    assert "SECRET" in bad_resp["error"]


def test_live_filter_tester_catches_morning_greeting_at_noon_and_formats_clean_post(live_dashboard):
    base, _ = live_dashboard

    # Morning greeting at 14:00 -> rejected
    code1, r1 = _req(
        f"{base}/api/filter/test",
        method="POST",
        payload={
            "dest_username": "@DigiPashm",
            "source_username": "@ChizBergerz",
            "text": "سلام صبح بخیر بچه‌ها ☀️\n🆔 @ChizBergerz",
            "tehran_hour": 14,
            "media_type": "text",
        },
    )
    assert code1 == 200
    assert r1["accepted"] is False
    assert r1["stage"] == "time"

    # Clean post at 14:00 -> accepted, source stripped, single @DigiPashm in footer
    code2, r2 = _req(
        f"{base}/api/filter/test",
        method="POST",
        payload={
            "dest_username": "@DigiPashm",
            "source_username": "@ChizBergerz",
            "text": "یه جک خیلی سم و خفن 😂\n🆔 @ChizBergerz",
            "tehran_hour": 14,
            "media_type": "photo",
        },
    )
    assert code2 == 200
    assert r2["accepted"] is True
    assert "@ChizBergerz" not in r2["cleaned_preview"]
    assert r2["dest_handle_count"] == 1
