from __future__ import annotations

import copy
import re
from typing import Any, Iterable, Sequence

try:
    from telethon.tl.types import (
        MessageEntityBlockquote,
        MessageEntityBold,
        MessageEntityCode,
        MessageEntityItalic,
        MessageEntityMention,
        MessageEntityPre,
        MessageEntitySpoiler,
        MessageEntityStrike,
        MessageEntityTextUrl,
        MessageEntityUnderline,
        MessageEntityUrl,
    )
except ImportError:  # pragma: no cover
    MessageEntityTextUrl = object  # type: ignore[assignment,misc]
    MessageEntityMention = object  # type: ignore[assignment,misc]
    MessageEntityUrl = object  # type: ignore[assignment,misc]

TELEGRAM_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/[^\s<>\"'\)\]]+",
    re.IGNORECASE,
)
ANY_HANDLE_RE = re.compile(r"(?<![A-Za-z0-9_])@[A-Za-z][A-Za-z0-9_]{3,}(?![A-Za-z0-9_])")
SEPARATOR_ONLY_RE = re.compile(r"^[\s\-_=~•·▪▫▬━─═┄┅┈┉|│┃*#✨⚡🔥🆔📣🔗👉👇👆📌💎🎯]+$")
TRAILING_SIG_KEYWORDS_RE = re.compile(
    r"(?:عضویت|جوین|کانال\s*ما|کانال\s*اصلی|کانال\s*دوم|منبع|پیج|اینستاگرام|روبیکا|ایتا|سروش|بله|"
    r"همراه\s*ما|ما\s*را\s*دنبال|بیشتر\s*بخوانید|ادامه\s*در|join|channel|source|via\s*:)",
    re.IGNORECASE,
)
CTA_ANCHOR_RE = re.compile(
    r"(?:عضویت|جوین|کلیک|اینجا|کانال|ورود|مشاهده|لینک|join|click|here|channel|@)",
    re.IGNORECASE,
)
PRESERVED_ENTITY_TYPES = (
    MessageEntityBold,
    MessageEntityItalic,
    MessageEntityUnderline,
    MessageEntityStrike,
    MessageEntityCode,
    MessageEntityPre,
    MessageEntitySpoiler,
    MessageEntityBlockquote,
    MessageEntityTextUrl,
)


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _build_offset_maps(text: str) -> tuple[list[int], dict[int, int]]:
    py_to_u16 = [0] * (len(text) + 1)
    u16_to_py: dict[int, int] = {0: 0}
    acc = 0
    for idx, ch in enumerate(text):
        units = 2 if ord(ch) > 0xFFFF else 1
        acc += units
        py_to_u16[idx + 1] = acc
        u16_to_py[acc] = idx + 1
    return py_to_u16, u16_to_py


def _u16_to_py_index(u16_off: int, u16_to_py: dict[int, int], max_py: int) -> int:
    if u16_off <= 0:
        return 0
    if u16_off in u16_to_py:
        return u16_to_py[u16_off]
    # If offset lands inside a surrogate pair, step back by 1 unit
    if (u16_off - 1) in u16_to_py:
        return u16_to_py[u16_off - 1]
    return max_py


def _entities_to_py_spans(
    text: str, entities: Sequence[Any] | None
) -> list[tuple[int, int, Any]]:
    if not entities:
        return []
    _, u16_to_py = _build_offset_maps(text)
    max_py = len(text)
    spans: list[tuple[int, int, Any]] = []
    for ent in entities:
        if not isinstance(ent, PRESERVED_ENTITY_TYPES):
            continue
        s = _u16_to_py_index(ent.offset, u16_to_py, max_py)
        e = _u16_to_py_index(ent.offset + ent.length, u16_to_py, max_py)
        if e > s:
            spans.append((s, e, copy.copy(ent)))
    return spans


def _py_spans_to_entities(
    text: str, spans: list[tuple[int, int, Any]]
) -> list[Any]:
    if not spans:
        return []
    py_to_u16, _ = _build_offset_maps(text)
    max_py = len(text)
    out: list[Any] = []
    for s, e, ent in spans:
        s = max(0, min(s, max_py))
        e = max(0, min(e, max_py))
        if e <= s:
            continue
        u_start = py_to_u16[s]
        u_len = py_to_u16[e] - u_start
        if u_len > 0:
            cloned = copy.copy(ent)
            cloned.offset = u_start
            cloned.length = u_len
            out.append(cloned)
    return out


def _delete_py_ranges(
    text: str,
    spans: list[tuple[int, int, Any]],
    deletions: Iterable[tuple[int, int]],
) -> tuple[str, list[tuple[int, int, Any]]]:
    n = len(text)
    if n == 0:
        return text, []
    keep = [True] * n
    any_deleted = False
    for s, e in deletions:
        s = max(0, min(s, n))
        e = max(0, min(e, n))
        for i in range(s, e):
            if keep[i]:
                keep[i] = False
                any_deleted = True
    if not any_deleted:
        return text, spans

    old_to_new = [0] * (n + 1)
    new_chars: list[str] = []
    pos = 0
    for i, ch in enumerate(text):
        old_to_new[i] = pos
        if keep[i]:
            new_chars.append(ch)
            pos += 1
    old_to_new[n] = pos

    new_spans: list[tuple[int, int, Any]] = []
    for s, e, ent in spans:
        ns = old_to_new[max(0, min(s, n))]
        ne = old_to_new[max(0, min(e, n))]
        if ne > ns:
            new_spans.append((ns, ne, ent))
    return "".join(new_chars), new_spans


def _is_telegram_url(url: str) -> bool:
    return bool(re.match(r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/", url.strip(), re.I))


def _extract_invite_hash(target: str | None) -> str | None:
    if not target:
        return None
    m = re.search(r"(?:\+|joinchat/)([A-Za-z0-9_-]{6,})", target)
    return m.group(1) if m else None


def _own_source_patterns(
    source_username: str | None,
    source_invite: str | None,
    source_aliases: Sequence[str] | None,
) -> list[re.Pattern[str]]:
    patterns: list[re.Pattern[str]] = []
    if source_username:
        bare = source_username.lstrip("@").strip()
        if bare:
            patterns.append(
                re.compile(rf"(?<![A-Za-z0-9_])@{re.escape(bare)}(?![A-Za-z0-9_])", re.I)
            )
            patterns.append(
                re.compile(
                    rf"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/{re.escape(bare)}(?:/[^\s<>\"'\)\]]*)?",
                    re.I,
                )
            )
    inv_hash = _extract_invite_hash(source_invite)
    if inv_hash:
        patterns.append(
            re.compile(
                rf"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/(?:\+|joinchat/){re.escape(inv_hash)}[^\s<>\"'\)\]]*",
                re.I,
            )
        )
        patterns.append(re.compile(rf"\+{re.escape(inv_hash)}", re.I))
    for alias in source_aliases or ():
        a = alias.strip()
        if not a:
            continue
        if a.startswith("@"):
            bare_a = a.lstrip("@")
            patterns.append(
                re.compile(rf"(?<![A-Za-z0-9_])@{re.escape(bare_a)}(?![A-Za-z0-9_])", re.I)
            )
            patterns.append(
                re.compile(
                    rf"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/{re.escape(bare_a)}(?:/[^\s<>\"'\)\]]*)?",
                    re.I,
                )
            )
        else:
            patterns.append(re.compile(re.escape(a), re.I))
    return patterns


def _is_own_source_url(url: str, source_username: str | None, source_invite: str | None) -> bool:
    u = url.lower()
    if source_username:
        bare = source_username.lstrip("@").lower()
        if bare and (f"t.me/{bare}" in u or f"telegram.me/{bare}" in u):
            return True
    inv_hash = _extract_invite_hash(source_invite)
    if inv_hash and inv_hash.lower() in u:
        return True
    return False


def _collapse_whitespace_preserving_spans(
    text: str, spans: list[tuple[int, int, Any]]
) -> tuple[str, list[tuple[int, int, Any]]]:
    deletions: list[tuple[int, int]] = []
    # Strip trailing horizontal spaces on each line
    for m in re.finditer(r"[ \t]+(?=\n|$)", text):
        deletions.append((m.start(), m.end()))
    # Collapse 3+ newlines down to 2 newlines
    for m in re.finditer(r"\n{3,}", text):
        deletions.append((m.start() + 2, m.end()))
    # Collapse repeated spaces inside lines (2+ -> 1)
    for m in re.finditer(r"[ \t]{2,}", text):
        deletions.append((m.start() + 1, m.end()))
    text, spans = _delete_py_ranges(text, spans, deletions)

    # Trim leading and trailing whitespace
    lead = len(text) - len(text.lstrip(" \t\r\n"))
    trail = len(text) - len(text.rstrip(" \t\r\n"))
    trim_dels: list[tuple[int, int]] = []
    if lead:
        trim_dels.append((0, lead))
    if trail and trail < len(text):
        trim_dels.append((len(text) - trail, len(text)))
    elif lead >= len(text):
        trim_dels = [(0, len(text))]
    return _delete_py_ranges(text, spans, trim_dels)


def strip_own_source_branding(
    text: str,
    entities: Sequence[Any] | None = None,
    *,
    source_username: str | None = None,
    source_invite: str | None = None,
    source_aliases: Sequence[str] | None = None,
) -> tuple[str, list[Any]]:
    """Phase 1: Remove ONLY the source channel's own handle/invite/aliases before ad scoring.

    Third-party @mentions, external URLs, other invite links, and CTAs stay intact so
    Stage B ad scoring detects cross-promos without false-rejecting own-signed posts.
    """
    if not text:
        return "", []
    spans = _entities_to_py_spans(text, entities)
    deletions: list[tuple[int, int]] = []

    # Drop TextUrl entities pointing strictly to own source
    kept_spans: list[tuple[int, int, Any]] = []
    for s, e, ent in spans:
        if isinstance(ent, MessageEntityTextUrl) and _is_own_source_url(
            ent.url, source_username, source_invite
        ):
            anchor = text[s:e].strip()
            if CTA_ANCHOR_RE.search(anchor) or len(anchor) <= 28:
                deletions.append((s, e))
            # Always drop the own-source TextUrl entity itself
        else:
            kept_spans.append((s, e, ent))
    spans = kept_spans

    for pat in _own_source_patterns(source_username, source_invite, source_aliases):
        for m in pat.finditer(text):
            deletions.append((m.start(), m.end()))

    text, spans = _delete_py_ranges(text, spans, deletions)

    # Remove lines that became bare icon/separator stubs after own-handle removal
    line_dels: list[tuple[int, int]] = []
    pos = 0
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped and SEPARATOR_ONLY_RE.match(stripped):
            line_dels.append((pos, pos + len(line)))
        pos += len(line)
    text, spans = _delete_py_ranges(text, spans, line_dels)
    text, spans = _collapse_whitespace_preserving_spans(text, spans)
    return text, _py_spans_to_entities(text, spans)


def _strip_trailing_signature_lines(
    text: str, spans: list[tuple[int, int, Any]]
) -> tuple[str, list[tuple[int, int, Any]]]:
    lines = text.splitlines(keepends=True)
    if not lines:
        return text, spans

    # Inspect up to the last 4 non-empty lines from the bottom
    cut_from_line = len(lines)
    inspected = 0
    for idx in range(len(lines) - 1, -1, -1):
        stripped = lines[idx].strip()
        if not stripped:
            cut_from_line = idx
            continue
        inspected += 1
        if inspected > 4:
            break
        is_sig = (
            bool(SEPARATOR_ONLY_RE.match(stripped))
            or bool(ANY_HANDLE_RE.fullmatch(stripped))
            or (
                len(stripped) <= 65
                and (
                    bool(TRAILING_SIG_KEYWORDS_RE.search(stripped))
                    or bool(ANY_HANDLE_RE.search(stripped))
                    or bool(TELEGRAM_URL_RE.search(stripped))
                )
            )
        )
        if is_sig:
            cut_from_line = idx
        else:
            break

    if cut_from_line < len(lines):
        cut_offset = sum(len(l) for l in lines[:cut_from_line])
        text, spans = _delete_py_ranges(text, spans, [(cut_offset, len(text))])
    return text, spans


def _truncate_body(
    text: str, spans: list[tuple[int, int, Any]], max_len: int
) -> tuple[str, list[tuple[int, int, Any]]]:
    if len(text) <= max_len:
        return text, spans
    target = max(1, max_len - 1)  # room for ellipsis '…'
    cut = text.rfind("\n", 0, target)
    if cut < target * 0.6:
        cut = text.rfind(" ", 0, target)
    if cut < target * 0.5:
        cut = target
    truncated = text[:cut].rstrip(" \t\r\n.,،؛:") + "…"
    trimmed_spans: list[tuple[int, int, Any]] = []
    limit_body = len(truncated) - 1  # exclude added ellipsis
    for s, e, ent in spans:
        if s >= limit_body:
            continue
        trimmed_spans.append((s, min(e, limit_body), ent))
    return truncated, trimmed_spans


def clean_and_attach_footer(
    text: str,
    entities: Sequence[Any] | None,
    *,
    dest_username: str,
    footer: str,
    has_media: bool,
    source_username: str | None = None,
    source_invite: str | None = None,
    source_aliases: Sequence[str] | None = None,
) -> tuple[str, list[Any]] | None:
    """Phase 2: Strip remaining source/Telegram branding, ensure single @Dest in footer,
    preserve formatting entities, and enforce Telegram length limits.
    """
    footer = footer.strip()
    max_total = 1024 if has_media else 4096

    if not text or not text.strip():
        return (footer, []) if has_media else None

    # Ensure Phase 1 own-source stripping has run
    body, mid_entities = strip_own_source_branding(
        text,
        entities,
        source_username=source_username,
        source_invite=source_invite,
        source_aliases=source_aliases,
    )
    spans = _entities_to_py_spans(body, mid_entities)

    # Strip any Telegram TextUrl entities (drop CTA anchor text; preserve non-Telegram links!)
    deletions: list[tuple[int, int]] = []
    kept_spans: list[tuple[int, int, Any]] = []
    for s, e, ent in spans:
        if isinstance(ent, MessageEntityTextUrl) and _is_telegram_url(ent.url):
            anchor = body[s:e].strip()
            if CTA_ANCHOR_RE.search(anchor):
                deletions.append((s, e))
        else:
            kept_spans.append((s, e, ent))
    spans = kept_spans

    # Remove all t.me / telegram.me URLs
    for m in TELEGRAM_URL_RE.finditer(body):
        deletions.append((m.start(), m.end()))

    # Remove any pre-existing @dest_username so it ONLY appears once in the footer
    bare_dest = dest_username.lstrip("@").strip()
    if bare_dest:
        dest_pat = re.compile(
            rf"(?<![A-Za-z0-9_])@{re.escape(bare_dest)}(?![A-Za-z0-9_])", re.I
        )
        for m in dest_pat.finditer(body):
            deletions.append((m.start(), m.end()))

    body, spans = _delete_py_ranges(body, spans, deletions)
    body, spans = _strip_trailing_signature_lines(body, spans)
    body, spans = _collapse_whitespace_preserving_spans(body, spans)

    # Strip orphaned trailing punctuation left when an end-of-sentence CTA link was removed
    body = body.rstrip()
    if not body:
        return (footer, []) if has_media else None

    # Truncate body safely to guarantee footer fits within Telegram limits
    available_body = max_total - len(footer) - 2  # 2 for "\n\n"
    if available_body <= 0:
        return footer[:max_total], []
    body, spans = _truncate_body(body, spans, available_body)

    final_text = f"{body}\n\n{footer}"
    return final_text, _py_spans_to_entities(final_text, spans)


def pick_footer(
    footers: Sequence[str], last_index: int | None = None
) -> tuple[str, int]:
    if not footers:
        raise ValueError("footers list cannot be empty")
    if last_index is None or not (0 <= last_index < len(footers)):
        idx = 0
    else:
        idx = (last_index + 1) % len(footers)
    return footers[idx], idx
