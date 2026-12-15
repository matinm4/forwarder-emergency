from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

DEFAULT_CONFIG_PATH = Path("config/channels.json")

ALLOWED_MEDIA_TYPES = frozenset(
    {"text", "photo", "video", "gif", "album", "document_pdf"}
)
ALLOWED_CATEGORIES = frozenset(
    {"humor_18", "humor_tweet", "gaming", "crypto", "tech_ai", "general"}
)

SECRET_REF_RE = re.compile(r"^\$SECRET:[A-Z][A-Z0-9_]{1,63}$")
USERNAME_RE = re.compile(r"^@[A-Za-z][A-Za-z0-9_]{3,}$")
INVITE_LEAK_RE = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me)/(?:\+|joinchat/)[A-Za-z0-9_-]{6,}"
    r"|(?:^|(?<=\s))\+[A-Za-z0-9_-]{8,}",
    re.IGNORECASE,
)
SESSION_LEAK_RE = re.compile(r"\b1[A-Za-z0-9_-]{120,}={0,2}\b")


class ConfigError(ValueError):
    """Raised when config/channels.json fails schema or security validation."""


def _assert_no_secret_leak(value: str, field_name: str) -> None:
    if INVITE_LEAK_RE.search(value):
        raise ConfigError(
            f"فیلد {field_name} حاوی لینک دعوت خصوصی است؛ برای جلوگیری از نشت در ریپوی پابلیک از قالب $SECRET:NAME استفاده کنید."
        )
    if SESSION_LEAK_RE.search(value):
        raise ConfigError(
            f"فیلد {field_name} شبیه Session String تلگرام است و نباید در فایل کانفیگ ذخیره شود."
        )


def validate_config(cfg: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(cfg, dict):
        raise ConfigError("ساختار کانفیگ باید یک آبجکت JSON باشد.")

    settings = cfg.get("settings")
    if not isinstance(settings, dict):
        raise ConfigError("بخش settings در کانفیگ الزامی است.")

    tz_name = settings.get("timezone", "Asia/Tehran")
    try:
        ZoneInfo(str(tz_name))
    except Exception as exc:
        raise ConfigError(f"منطقه زمانی نامعتبر است: {tz_name}") from exc

    for num_key, min_val in (
        ("inactivity_hours", 0.1),
        ("max_source_age_hours", 0.5),
        ("max_media_mb", 1.0),
    ):
        val = settings.get(num_key)
        if not isinstance(val, (int, float)) or isinstance(val, bool) or val < min_val:
            raise ConfigError(f"مقدار {num_key} باید عدد >= {min_val} باشد.")

    for int_key, lo, hi in (
        ("quiet_hours_start", 0, 23),
        ("quiet_hours_end", 0, 23),
        ("source_fetch_limit", 1, 100),
        ("ad_score_threshold", 10, 500),
    ):
        val = settings.get(int_key)
        if not isinstance(val, int) or isinstance(val, bool) or not (lo <= val <= hi):
            raise ConfigError(f"مقدار {int_key} باید عدد صحیح بین {lo} تا {hi} باشد.")

    for kw in settings.get("extra_ad_keywords", []):
        if not isinstance(kw, str) or not kw.strip():
            raise ConfigError("کلیدواژه‌های تبلیغاتی باید متن غیرخالی باشند.")
        _assert_no_secret_leak(kw, "settings.extra_ad_keywords")

    channels = cfg.get("channels")
    if not isinstance(channels, list) or not channels:
        raise ConfigError("لیست channels نباید خالی باشد.")

    seen_ids: set[str] = set()
    seen_usernames: set[str] = set()

    for idx, ch in enumerate(channels):
        if not isinstance(ch, dict):
            raise ConfigError(f"کانال شماره {idx + 1} معتبر نیست.")

        ch_id = str(ch.get("id", "")).strip()
        if not ch_id or not re.match(r"^[a-z0-9_-]{2,48}$", ch_id):
            raise ConfigError(f"شناسه کانال نامعتبر است: {ch_id!r}")
        if ch_id in seen_ids:
            raise ConfigError(f"شناسه کانال تکراری است: {ch_id}")
        seen_ids.add(ch_id)

        username = str(ch.get("username", "")).strip()
        if not USERNAME_RE.match(username):
            raise ConfigError(f"یوزرنیم کانال مقصد نامعتبر است: {username!r}")
        low_u = username.lower()
        if low_u in seen_usernames:
            raise ConfigError(f"یوزرنیم کانال مقصد تکراری است: {username}")
        seen_usernames.add(low_u)

        cat = str(ch.get("category", "general"))
        if cat not in ALLOWED_CATEGORIES:
            raise ConfigError(f"دسته‌بندی نامعتبر برای {username}: {cat}")

        override_hours = ch.get("inactivity_hours")
        if override_hours is not None and (
            not isinstance(override_hours, (int, float))
            or isinstance(override_hours, bool)
            or override_hours < 0.1
        ):
            raise ConfigError(f"ساعت سکوت اختصاصی نامعتبر برای {username}")

        allowed_media = ch.get("allowed_media")
        if not isinstance(allowed_media, list) or not allowed_media:
            raise ConfigError(f"لیست allowed_media برای {username} نباید خالی باشد.")
        unknown_media = set(allowed_media) - ALLOWED_MEDIA_TYPES
        if unknown_media:
            raise ConfigError(f"نوع مدیای نامعتبر برای {username}: {unknown_media}")

        sources = ch.get("sources")
        if not isinstance(sources, list):
            raise ConfigError(f"لیست مبدأهای {username} معتبر نیست.")
        for s_idx, src in enumerate(sources):
            if not isinstance(src, dict):
                raise ConfigError(f"مبدأ {s_idx + 1} در {username} معتبر نیست.")
            target = str(src.get("target", "")).strip()
            _assert_no_secret_leak(target, f"{username}.sources[{s_idx}].target")
            if not (USERNAME_RE.match(target) or SECRET_REF_RE.match(target)):
                raise ConfigError(
                    f"مبدأ {target!r} در {username} باید @username یا $SECRET:VAR_NAME باشد."
                )
            label = str(src.get("label", "")).strip()
            _assert_no_secret_leak(label, f"{username}.sources[{s_idx}].label")
            for alias in src.get("aliases", []):
                if not isinstance(alias, str):
                    raise ConfigError(f"alias نامعتبر در {username}")
                _assert_no_secret_leak(alias, f"{username}.sources[{s_idx}].aliases")

        footers = ch.get("footers")
        if not isinstance(footers, list) or not footers:
            raise ConfigError(f"حداقل یک فوتر اختصاصی برای {username} الزامی است.")
        handle_pat = re.compile(
            rf"(?<![A-Za-z0-9_]){re.escape(username)}(?![A-Za-z0-9_])",
            re.IGNORECASE,
        )
        for f_idx, footer in enumerate(footers):
            if not isinstance(footer, str) or not footer.strip():
                raise ConfigError(f"فوتر {f_idx + 1} در {username} نباید خالی باشد.")
            _assert_no_secret_leak(footer, f"{username}.footers[{f_idx}]")
            count = len(handle_pat.findall(footer))
            if count == 0:
                raise ConfigError(
                    f"فوتر {f_idx + 1} در {username} باید شامل آیدی {username} باشد."
                )
            if count > 1:
                raise ConfigError(
                    f"فوتر {f_idx + 1} در {username} نباید آیدی {username} را بیش از یک‌بار تکرار کند."
                )

    return cfg


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return validate_config(data)


def save_config(cfg: dict[str, Any], path: Path = DEFAULT_CONFIG_PATH) -> None:
    validate_config(cfg)
    target_path = Path(path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(target_path.suffix + ".tmp")
    tmp_path.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    tmp_path.replace(target_path)


def resolve_source_target(target: str) -> str | None:
    target = target.strip()
    if target.startswith("$SECRET:"):
        var_name = target.split(":", 1)[1].strip()
        val = os.environ.get(var_name, "").lstrip("\ufeff").strip()
        return val or None
    return target


def redact_sensitive(text: str, secrets: Iterable[str] = ()) -> str:
    if not text:
        return text
    out = text
    for sec in secrets:
        s = (sec or "").strip()
        if len(s) >= 6:
            out = out.replace(s, "[REDACTED]")
            # Also redact bare invite hash if secret is a t.me/+HASH URL
            m = re.search(r"(?:\+|joinchat/)([A-Za-z0-9_-]{6,})", s)
            if m:
                out = out.replace(m.group(1), "[REDACTED]")
    out = INVITE_LEAK_RE.sub("[REDACTED_INVITE]", out)
    out = SESSION_LEAK_RE.sub("[REDACTED_SESSION]", out)
    return out
