from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import time
from typing import Any

from src.cleaner import clean_and_attach_footer, pick_footer, strip_own_source_branding
from src.config_schema import (
    DEFAULT_CONFIG_PATH,
    load_config,
    redact_sensitive,
)
from src.filters import CandidateInput, content_fingerprint, evaluate_candidate
from src.schedule import (
    hours_since,
    is_quiet_hours,
    needs_emergency_post,
    next_scheduled_run_tehran,
    tehran_now,
    to_tehran,
)
from src.telegram_client import SourceMessageBundle, TelethonBackend

DEFAULT_STATE_PATH = Path("data/state.json")
DEFAULT_STATUS_PATH = Path("data/status.json")
STATE_KEY_RETENTION_DAYS = 30
CONTENT_HASH_RETENTION_DAYS = 14
MAX_RECENT_POSTS = 60
MAX_RECENT_REJECTIONS = 120
MAX_RUN_HISTORY = 50


@dataclass
class RunOptions:
    dry_run: bool = False
    target_channel: str | None = None
    ignore_inactivity: bool = False
    ignore_quiet_hours: bool = False
    trigger: str = "manual"


def _load_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return json.loads(json.dumps(default))
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return json.loads(json.dumps(default))


def _save_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _prune_timestamp_dict(mapping: dict[str, str], now: datetime, keep_days: int) -> dict[str, str]:
    cutoff = now.astimezone(timezone.utc) - timedelta(days=keep_days)
    kept: dict[str, str] = {}
    for k, ts in mapping.items():
        try:
            dt = datetime.fromisoformat(ts)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt.astimezone(timezone.utc) >= cutoff:
                kept[k] = ts
        except Exception:
            continue
    return kept


def _preview(text: str, secrets: list[str], limit: int = 160) -> str:
    clean = " ".join((text or "").split())
    clean = redact_sensitive(clean, secrets)
    return clean if len(clean) <= limit else clean[: limit - 1] + "…"


def _collect_env_secrets(cfg: dict[str, Any]) -> list[str]:
    secrets: list[str] = []
    for k in ("TELEGRAM_SESSION_STRING", "TELEGRAM_API_HASH", "TELEGRAM_API_ID"):
        v = os.environ.get(k, "").strip()
        if v:
            secrets.append(v)
    for ch in cfg.get("channels", []):
        for src in ch.get("sources", []):
            t = str(src.get("target", ""))
            if t.startswith("$SECRET:"):
                v = os.environ.get(t.split(":", 1)[1].strip(), "").strip()
                if v:
                    secrets.append(v)
    return secrets


def load_dotenv_if_present(env_path: Path = Path(".env")) -> None:
    """Load optional local .env file and EXTRA_SECRETS_JSON without overriding existing env vars."""
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v

    extra_raw = os.environ.get("EXTRA_SECRETS_JSON", "").strip()
    if extra_raw:
        try:
            extra = json.loads(extra_raw)
            if isinstance(extra, dict):
                for k, v in extra.items():
                    if isinstance(k, str) and isinstance(v, str) and k not in os.environ:
                        os.environ[k] = v
        except Exception:
            pass


async def run_emergency_cycle(
    cfg: dict[str, Any],
    backend: Any,
    *,
    now: datetime | None = None,
    state_path: Path = DEFAULT_STATE_PATH,
    status_path: Path = DEFAULT_STATUS_PATH,
    options: RunOptions | None = None,
) -> dict[str, Any]:
    t0 = time.monotonic()
    opts = options or RunOptions()
    settings = cfg["settings"]
    tz_name = settings.get("timezone", "Asia/Tehran")
    now_dt = to_tehran(now, tz_name) if now else tehran_now(tz_name)
    now_iso_tehran = now_dt.isoformat(timespec="seconds")
    now_iso_utc = now_dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    secrets = _collect_env_secrets(cfg)

    state = _load_json(
        state_path,
        {"posted_keys": {}, "content_hashes": {}, "last_footer_index": {}},
    )
    status = _load_json(
        status_path,
        {
            "last_run": None,
            "channels": {},
            "recent_posts": [],
            "recent_rejections": [],
            "run_history": [],
        },
    )

    state["posted_keys"] = _prune_timestamp_dict(
        state.get("posted_keys", {}), now_dt, STATE_KEY_RETENTION_DAYS
    )
    state["content_hashes"] = _prune_timestamp_dict(
        state.get("content_hashes", {}), now_dt, CONTENT_HASH_RETENTION_DAYS
    )
    state.setdefault("last_footer_index", {})

    quiet_start = int(settings.get("quiet_hours_start", 1))
    quiet_end = int(settings.get("quiet_hours_end", 8))
    next_run_dt = next_scheduled_run_tehran(now_dt, quiet_start, quiet_end, tz_name)

    if is_quiet_hours(now_dt, quiet_start, quiet_end, tz_name) and not opts.ignore_quiet_hours:
        run_summary = {
            "timestamp_tehran": now_iso_tehran,
            "timestamp_utc": now_iso_utc,
            "trigger": opts.trigger,
            "dry_run": opts.dry_run,
            "quiet_hours_skipped": True,
            "next_scheduled_tehran": next_run_dt.isoformat(timespec="seconds"),
            "duration_sec": round(time.monotonic() - t0, 2),
            "checked": 0,
            "posted": 0,
            "healthy": 0,
            "rejected_candidates": 0,
            "errors": 0,
        }
        status["last_run"] = run_summary
        status["run_history"] = ([run_summary] + status.get("run_history", []))[:MAX_RUN_HISTORY]
        _save_json(status_path, status)
        return status

    seen_keys = set(state["posted_keys"].keys())
    seen_hashes = set(state["content_hashes"].keys())
    new_posts: list[dict[str, Any]] = []
    new_rejections: list[dict[str, Any]] = []
    channels_status: dict[str, Any] = dict(status.get("channels", {}))

    checked_count = 0
    posted_count = 0
    healthy_count = 0
    error_count = 0
    rejected_count = 0

    target_filter = opts.target_channel.strip().lower() if opts.target_channel else None

    for ch in cfg["channels"]:
        dest_user = ch["username"]
        if target_filter and dest_user.lower() != target_filter:
            continue

        prev_ch = channels_status.get(dest_user, {})
        inactivity_limit = float(
            ch["inactivity_hours"]
            if ch.get("inactivity_hours") is not None
            else settings["inactivity_hours"]
        )

        if not ch.get("enabled", True):
            channels_status[dest_user] = {
                **prev_ch,
                "id": ch["id"],
                "username": dest_user,
                "title": ch["title"],
                "category": ch["category"],
                "enabled": False,
                "inactivity_limit_hours": inactivity_limit,
                "status": "disabled",
                "checked_at_tehran": now_iso_tehran,
            }
            continue

        checked_count += 1
        warnings: list[str] = []

        try:
            dest_info = await backend.get_destination_status(dest_user)
        except Exception as exc:
            error_count += 1
            err_msg = redact_sensitive(f"{type(exc).__name__}: {exc}", secrets)
            channels_status[dest_user] = {
                **prev_ch,
                "id": ch["id"],
                "username": dest_user,
                "title": ch["title"],
                "category": ch["category"],
                "enabled": True,
                "inactivity_limit_hours": inactivity_limit,
                "status": "error",
                "last_error": err_msg,
                "checked_at_tehran": now_iso_tehran,
            }
            continue

        if dest_info.signatures_enabled:
            warnings.append(
                "گزینه «Sign messages» در تنظیمات این کانال روشن است و ممکن است نام ادمین زیر پست‌ها دیده شود."
            )

        last_post_tehran = (
            to_tehran(dest_info.last_post_at, tz_name).isoformat(timespec="seconds")
            if dest_info.last_post_at
            else None
        )
        silent_h = (
            round(hours_since(dest_info.last_post_at, now_dt), 2)
            if dest_info.last_post_at
            else None
        )
        needs_post = opts.ignore_inactivity or needs_emergency_post(
            dest_info.last_post_at, now_dt, inactivity_limit
        )

        base_entry = {
            "id": ch["id"],
            "username": dest_user,
            "title": ch["title"],
            "category": ch["category"],
            "enabled": True,
            "inactivity_limit_hours": inactivity_limit,
            "last_post_at_tehran": last_post_tehran,
            "hours_since_last_post": silent_h,
            "sources_count": sum(1 for s in ch["sources"] if s.get("enabled", True)),
            "total_bot_posts": int(prev_ch.get("total_bot_posts", 0)),
            "signatures_enabled": dest_info.signatures_enabled,
            "warnings": warnings,
            "last_error": None,
            "checked_at_tehran": now_iso_tehran,
        }

        if not needs_post:
            healthy_count += 1
            channels_status[dest_user] = {**base_entry, "status": "healthy"}
            continue

        # Gather candidates from all enabled sources
        all_bundles: list[tuple[SourceMessageBundle, dict[str, Any]]] = []
        fetch_limit = int(settings.get("source_fetch_limit", 15))
        auto_join = bool(settings.get("auto_join_invites", True))

        for src in ch["sources"]:
            if not src.get("enabled", True):
                continue
            bundles, src_err, _ = await backend.fetch_source_bundles(
                src, limit=fetch_limit, auto_join_invites=auto_join
            )
            if src_err:
                warnings.append(redact_sensitive(src_err, secrets))
                continue
            for b in bundles:
                all_bundles.append((b, src))

        all_bundles.sort(key=lambda pair: pair[0].posted_at, reverse=True)

        chosen_record: dict[str, Any] | None = None
        ch_rejections_logged = 0

        for bundle, src in all_bundles:
            # Phase 1: strip ONLY own-source handle/invite/aliases before ad scoring
            stripped_text, stripped_entities = strip_own_source_branding(
                bundle.text,
                bundle.entities,
                source_username=bundle.source_username,
                source_invite=bundle.source_invite,
                source_aliases=src.get("aliases", []),
            )
            cand = CandidateInput(
                source_key=bundle.source_key,
                source_label=bundle.source_label,
                item_id=bundle.item_id,
                text=stripped_text,
                posted_at=bundle.posted_at,
                media_type=bundle.media_type,
                media_size_mb=bundle.media_size_mb,
                is_forwarded=bundle.is_forwarded,
                has_url_buttons=bundle.has_url_buttons,
                inline_urls=bundle.inline_urls,
                category=ch["category"],
                allowed_media=ch["allowed_media"],
            )
            verdict = evaluate_candidate(
                cand,
                settings,
                now=now_dt,
                seen_keys=seen_keys,
                seen_hashes=seen_hashes,
            )
            if not verdict.accepted:
                rejected_count += 1
                if ch_rejections_logged < 12:
                    ch_rejections_logged += 1
                    new_rejections.append(
                        {
                            "timestamp_tehran": now_iso_tehran,
                            "dest": dest_user,
                            "source_label": bundle.source_label,
                            "media_type": bundle.media_type,
                            "stage": verdict.stage,
                            "ad_score": verdict.ad_score,
                            "reasons": [redact_sensitive(r, secrets) for r in verdict.reasons],
                            "snippet": _preview(stripped_text or bundle.text, secrets),
                        }
                    )
                continue

            # Phase 2: clean remaining source/Telegram links & attach single-@Dest rotating footer
            last_f_idx = state["last_footer_index"].get(dest_user)
            footer, next_f_idx = pick_footer(ch["footers"], last_f_idx)
            cleaned_pkg = clean_and_attach_footer(
                stripped_text,
                stripped_entities,
                dest_username=dest_user,
                footer=footer,
                has_media=(bundle.media_type != "text"),
                source_username=bundle.source_username,
                source_invite=bundle.source_invite,
                source_aliases=src.get("aliases", []),
            )
            if cleaned_pkg is None:
                rejected_count += 1
                new_rejections.append(
                    {
                        "timestamp_tehran": now_iso_tehran,
                        "dest": dest_user,
                        "source_label": bundle.source_label,
                        "media_type": bundle.media_type,
                        "stage": "structural",
                        "ad_score": verdict.ad_score,
                        "reasons": ["متن پس از پاک‌سازی برندینگ مبدأ خالی شد"],
                        "snippet": _preview(bundle.text, secrets),
                    }
                )
                continue

            final_text, final_entities = cleaned_pkg
            dedup_key = f"{bundle.source_key.lower()}:{bundle.item_id}"
            fp = content_fingerprint(stripped_text, bundle.media_type, bundle.media_size_mb)

            if opts.dry_run:
                chosen_record = {
                    "timestamp_tehran": now_iso_tehran,
                    "dest": dest_user,
                    "source_label": bundle.source_label,
                    "media_type": bundle.media_type,
                    "ad_score": verdict.ad_score,
                    "footer_index": next_f_idx,
                    "dry_run": True,
                    "preview": _preview(final_text, secrets, 220),
                }
                channels_status[dest_user] = {
                    **base_entry,
                    "warnings": warnings,
                    "status": "dry_run_ready",
                    "dry_run_candidate": chosen_record,
                }
                break

            try:
                sent_msg_id = await backend.publish_bundle(
                    dest_user, bundle, final_text, final_entities
                )
            except Exception as exc:
                error_count += 1
                warnings.append(
                    f"خطا در ارسال پست از «{bundle.source_label}»: {redact_sensitive(f'{type(exc).__name__}: {exc}', secrets)}"
                )
                continue

            # Record dedup state immediately so sibling channels (e.g. @PersiTweet) don't pick same post!
            seen_keys.add(dedup_key)
            seen_hashes.add(fp)
            state["posted_keys"][dedup_key] = now_iso_utc
            state["content_hashes"][fp] = now_iso_utc
            state["last_footer_index"][dest_user] = next_f_idx

            posted_count += 1
            chosen_record = {
                "timestamp_tehran": now_iso_tehran,
                "dest": dest_user,
                "source_label": bundle.source_label,
                "media_type": bundle.media_type,
                "ad_score": verdict.ad_score,
                "footer_index": next_f_idx,
                "msg_id": sent_msg_id,
                "msg_url": f"https://t.me/{dest_user.lstrip('@')}/{sent_msg_id}",
                "dry_run": False,
                "preview": _preview(final_text, secrets, 220),
            }
            new_posts.append(chosen_record)
            channels_status[dest_user] = {
                **base_entry,
                "warnings": warnings,
                "status": "posted",
                "last_post_at_tehran": now_iso_tehran,
                "hours_since_last_post": 0.0,
                "total_bot_posts": int(base_entry["total_bot_posts"]) + 1,
                "last_bot_post": chosen_record,
            }
            break

        if chosen_record is None:
            channels_status[dest_user] = {
                **base_entry,
                "warnings": warnings,
                "status": "no_eligible_post",
            }

    run_summary = {
        "timestamp_tehran": now_iso_tehran,
        "timestamp_utc": now_iso_utc,
        "trigger": opts.trigger,
        "dry_run": opts.dry_run,
        "quiet_hours_skipped": False,
        "next_scheduled_tehran": next_run_dt.isoformat(timespec="seconds"),
        "duration_sec": round(time.monotonic() - t0, 2),
        "checked": checked_count,
        "posted": posted_count,
        "healthy": healthy_count,
        "rejected_candidates": rejected_count,
        "errors": error_count,
    }

    status["last_run"] = run_summary
    status["channels"] = channels_status
    status["recent_posts"] = (new_posts + status.get("recent_posts", []))[:MAX_RECENT_POSTS]
    status["recent_rejections"] = (
        new_rejections + status.get("recent_rejections", [])
    )[:MAX_RECENT_REJECTIONS]
    status["run_history"] = ([run_summary] + status.get("run_history", []))[:MAX_RUN_HISTORY]

    if not opts.dry_run:
        _save_json(state_path, state)
    _save_json(status_path, status)
    return status


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Emergency Telegram Forwarder Runner")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument("--status", type=Path, default=DEFAULT_STATUS_PATH)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--target-channel", default="")
    parser.add_argument("--ignore-inactivity", action="store_true")
    parser.add_argument("--ignore-quiet-hours", action="store_true")
    parser.add_argument("--trigger", default=os.environ.get("GITHUB_EVENT_NAME", "manual"))
    return parser.parse_args()


async def _main_async(args: argparse.Namespace) -> int:
    load_dotenv_if_present()
    cfg = load_config(args.config)

    api_id_raw = os.environ.get("TELEGRAM_API_ID", "").lstrip("\ufeff").strip()
    api_hash = os.environ.get("TELEGRAM_API_HASH", "").lstrip("\ufeff").strip()
    session_str = os.environ.get("TELEGRAM_SESSION_STRING", "").lstrip("\ufeff").strip()
    if not (api_id_raw and api_hash and session_str):
        raise SystemExit(
            "Missing required secrets: TELEGRAM_API_ID, TELEGRAM_API_HASH, TELEGRAM_SESSION_STRING"
        )

    opts = RunOptions(
        dry_run=args.dry_run,
        target_channel=args.target_channel.strip() or None,
        ignore_inactivity=args.ignore_inactivity,
        ignore_quiet_hours=args.ignore_quiet_hours,
        trigger=args.trigger,
    )
    secrets = _collect_env_secrets(cfg)
    async with TelethonBackend(int(api_id_raw), api_hash, session_str, secrets) as backend:
        status = await run_emergency_cycle(
            cfg,
            backend,
            state_path=args.state,
            status_path=args.status,
            options=opts,
        )
    summary = status["last_run"]
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def main() -> None:
    args = _parse_args()
    raise SystemExit(asyncio.run(_main_async(args)))


if __name__ == "__main__":
    main()
