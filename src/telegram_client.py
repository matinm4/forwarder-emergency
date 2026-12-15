from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import re
import tempfile
from typing import Any

from telethon import TelegramClient
from telethon.errors import UserAlreadyParticipantError
from telethon.sessions import StringSession
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest
from telethon.tl.types import (
    ChatInvite,
    ChatInviteAlready,
    DocumentAttributeAnimated,
    DocumentAttributeAudio,
    DocumentAttributeFilename,
    DocumentAttributeSticker,
    DocumentAttributeVideo,
    Message,
    MessageEntityTextUrl,
    MessageMediaContact,
    MessageMediaDice,
    MessageMediaDocument,
    MessageMediaGame,
    MessageMediaGeo,
    MessageMediaGeoLive,
    MessageMediaGiveaway,
    MessageMediaPhoto,
    MessageMediaPoll,
    MessageMediaWebPage,
    MessageService,
    ReplyInlineMarkup,
)

from src.config_schema import redact_sensitive, resolve_source_target

BLOCKED_DOC_EXTENSIONS = frozenset(
    {".exe", ".apk", ".zip", ".rar", ".7z", ".msi", ".bat", ".sh", ".cmd", ".torrent", ".dmg"}
)
INVITE_HASH_RE = re.compile(r"(?:(?:https?://)?(?:t\.me|telegram\.me)/)?(?:\+|joinchat/)([A-Za-z0-9_-]{6,})", re.I)


@dataclass
class ChannelStatusInfo:
    username: str
    last_post_at: datetime | None
    signatures_enabled: bool = False
    title: str | None = None


@dataclass
class SourceMessageBundle:
    source_key: str
    source_label: str
    source_username: str | None
    source_invite: str | None
    item_id: str
    posted_at: datetime
    text: str
    entities: list[Any]
    inline_urls: list[str]
    media_type: str
    media_size_mb: float
    is_forwarded: bool
    has_url_buttons: bool
    raw_messages: list[Any] = field(default_factory=list)


def _classify_single_media(msg: Message) -> tuple[str, float]:
    media = msg.media
    if media is None or isinstance(media, MessageMediaWebPage):
        return "text", 0.0
    if isinstance(media, MessageMediaPhoto):
        size = 0
        if getattr(media, "photo", None) and getattr(media.photo, "sizes", None):
            for sz in media.photo.sizes:
                size = max(size, getattr(sz, "size", 0) or 0)
        return "photo", size / (1024 * 1024)
    if isinstance(media, MessageMediaPoll):
        return "poll", 0.0
    if isinstance(media, (MessageMediaDice, MessageMediaGame, MessageMediaContact, MessageMediaGeo, MessageMediaGeoLive, MessageMediaGiveaway)):
        return "unsupported", 0.0
    if isinstance(media, MessageMediaDocument) and getattr(media, "document", None):
        doc = media.document
        size_mb = (getattr(doc, "size", 0) or 0) / (1024 * 1024)
        mime = (getattr(doc, "mime_type", "") or "").lower()
        attrs = getattr(doc, "attributes", None) or []

        is_animated = False
        is_video = False
        is_round = False
        is_voice = False
        is_sticker = False
        filename = ""

        for attr in attrs:
            if isinstance(attr, DocumentAttributeSticker):
                is_sticker = True
            elif isinstance(attr, DocumentAttributeAnimated):
                is_animated = True
            elif isinstance(attr, DocumentAttributeVideo):
                is_video = True
                if getattr(attr, "round_message", False):
                    is_round = True
            elif isinstance(attr, DocumentAttributeAudio):
                if getattr(attr, "voice", False):
                    is_voice = True
            elif isinstance(attr, DocumentAttributeFilename):
                filename = (attr.file_name or "").lower()

        if is_sticker or "webp" in mime or "tgsticker" in mime:
            return "sticker", size_mb
        if is_voice:
            return "voice", size_mb
        if is_round:
            return "video_note", size_mb
        if is_animated or mime == "image/gif":
            return "gif", size_mb
        if is_video or mime.startswith("video/"):
            return "video", size_mb
        if mime.startswith("image/"):
            return "photo", size_mb

        ext = Path(filename).suffix.lower() if filename else ""
        if ext in BLOCKED_DOC_EXTENSIONS:
            return "document_other", size_mb
        if mime == "application/pdf" or ext == ".pdf":
            return "document_pdf", size_mb
        return "document_other", size_mb

    return "unsupported", 0.0


def _has_url_buttons(msg: Message) -> bool:
    markup = getattr(msg, "reply_markup", None)
    if not isinstance(markup, ReplyInlineMarkup):
        return False
    for row in markup.rows or []:
        for btn in row.buttons or []:
            # Works across both Telethon <=1.42 (KeyboardButtonUrl.url) and >=1.45 (KeyboardButton.button)
            if getattr(btn, "url", None):
                return True
            inner = getattr(btn, "button", None)
            if inner is not None and (
                getattr(inner, "url", None)
                or "url" in type(inner).__name__.lower()
                or "webview" in type(inner).__name__.lower()
            ):
                return True
            tname = type(btn).__name__.lower()
            if "url" in tname or "webview" in tname:
                return True
    return False


def _extract_inline_urls(entities: list[Any] | None) -> list[str]:
    if not entities:
        return []
    return [e.url for e in entities if isinstance(e, MessageEntityTextUrl) and getattr(e, "url", None)]


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def group_messages_to_bundles(
    messages: list[Message],
    *,
    source_key: str,
    source_label: str,
    source_username: str | None,
    source_invite: str | None,
) -> list[SourceMessageBundle]:
    """Group Telethon messages (merging albums sharing grouped_id) newest-first."""
    grouped: dict[str, list[Message]] = {}
    order: list[str] = []

    for msg in messages:
        if isinstance(msg, MessageService) or not isinstance(msg, Message):
            continue
        gid = getattr(msg, "grouped_id", None)
        key = f"g:{gid}" if gid else f"m:{msg.id}"
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(msg)

    bundles: list[SourceMessageBundle] = []
    for key in order:
        items = sorted(grouped[key], key=lambda m: m.id)
        caption_msg = next((m for m in items if (m.message or "").strip()), items[0])
        text = caption_msg.message or ""
        entities = list(caption_msg.entities or [])
        inline_urls = _extract_inline_urls(entities)

        total_mb = 0.0
        types: list[str] = []
        for m in items:
            mt, sz = _classify_single_media(m)
            types.append(mt)
            total_mb += sz

        if len(items) > 1:
            # Reject album if any member is disallowed (e.g. voice/document_other)
            if all(t in {"photo", "video", "gif"} for t in types):
                media_type = "album"
            else:
                media_type = next((t for t in types if t not in {"photo", "video", "gif"}), "unsupported")
        else:
            media_type = types[0]

        is_fwd = any(getattr(m, "fwd_from", None) is not None for m in items)
        has_btns = any(_has_url_buttons(m) for m in items)
        newest_dt = max(_to_utc(m.date) for m in items)

        bundles.append(
            SourceMessageBundle(
                source_key=source_key,
                source_label=source_label,
                source_username=source_username,
                source_invite=source_invite,
                item_id=key,
                posted_at=newest_dt,
                text=text,
                entities=entities,
                inline_urls=inline_urls,
                media_type=media_type,
                media_size_mb=round(total_mb, 3),
                is_forwarded=is_fwd,
                has_url_buttons=has_btns,
                raw_messages=items,
            )
        )

    bundles.sort(key=lambda b: b.posted_at, reverse=True)
    return bundles


class TelethonBackend:
    def __init__(self, api_id: int, api_hash: str, session_string: str, secrets_to_redact: list[str] | None = None):
        self.client = TelegramClient(StringSession(session_string), api_id, api_hash)
        self._secrets = list(secrets_to_redact or [])
        self._secrets.extend([str(api_id), api_hash, session_string])
        self._entity_cache: dict[str, Any] = {}

    async def __aenter__(self) -> "TelethonBackend":
        await self.client.connect()
        if not await self.client.is_user_authorized():
            raise RuntimeError("سشن تلگرام معتبر نیست یا منقضی شده است.")
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.client.disconnect()

    def _safe_err(self, exc: Exception) -> str:
        return redact_sensitive(f"{type(exc).__name__}: {exc}", self._secrets)

    async def _resolve_entity(self, raw_target: str, *, auto_join_invites: bool) -> tuple[Any, str | None, str | None]:
        """Resolve @username or private invite link to Telethon entity.

        Returns (entity, resolved_username_or_None, resolved_invite_or_None).
        """
        if raw_target in self._entity_cache:
            return self._entity_cache[raw_target]

        inv_match = INVITE_HASH_RE.search(raw_target)
        if inv_match:
            inv_hash = inv_match.group(1)
            self._secrets.append(inv_hash)
            self._secrets.append(raw_target)
            res = await self.client(CheckChatInviteRequest(inv_hash))
            if isinstance(res, ChatInviteAlready):
                entity = res.chat
            elif isinstance(res, ChatInvite):
                if not auto_join_invites:
                    raise RuntimeError("اکانت عضو این کانال خصوصی نیست و عضویت خودکار خاموش است.")
                try:
                    updates = await self.client(ImportChatInviteRequest(inv_hash))
                    entity = updates.chats[0]
                except UserAlreadyParticipantError:
                    res2 = await self.client(CheckChatInviteRequest(inv_hash))
                    entity = res2.chat
            else:
                raise RuntimeError("لینک دعوت خصوصی نیاز به تأیید ادمین دارد یا نامعتبر است.")
            uname = f"@{entity.username}" if getattr(entity, "username", None) else None
            packed = (entity, uname, raw_target)
            self._entity_cache[raw_target] = packed
            return packed

        entity = await self.client.get_entity(raw_target)
        uname = f"@{entity.username}" if getattr(entity, "username", None) else (
            raw_target if raw_target.startswith("@") else None
        )
        packed = (entity, uname, None)
        self._entity_cache[raw_target] = packed
        return packed

    async def get_destination_status(self, username: str) -> ChannelStatusInfo:
        entity, _, _ = await self._resolve_entity(username, auto_join_invites=False)
        signatures = bool(getattr(entity, "signatures", False))
        title = getattr(entity, "title", None)
        last_post_at: datetime | None = None
        async for msg in self.client.iter_messages(entity, limit=10):
            if isinstance(msg, MessageService) or not isinstance(msg, Message):
                continue
            last_post_at = _to_utc(msg.date)
            break
        return ChannelStatusInfo(
            username=username,
            last_post_at=last_post_at,
            signatures_enabled=signatures,
            title=title,
        )

    async def fetch_source_bundles(
        self,
        source_cfg: dict[str, Any],
        *,
        limit: int,
        auto_join_invites: bool,
    ) -> tuple[list[SourceMessageBundle], str | None, str | None]:
        target_ref = source_cfg["target"]
        label = source_cfg.get("label") or target_ref
        resolved = resolve_source_target(target_ref)
        if not resolved:
            return [], f"سکرت مبدأ «{label}» ({target_ref}) در متغیرهای محیطی تنظیم نشده است.", None

        try:
            entity, uname, inv = await self._resolve_entity(
                resolved, auto_join_invites=auto_join_invites
            )
            # Fetch slightly more raw messages when albums exist so we get ~limit logical posts
            raw_msgs = await self.client.get_messages(entity, limit=min(100, limit * 2))
            bundles = group_messages_to_bundles(
                list(raw_msgs),
                source_key=target_ref,
                source_label=label,
                source_username=uname,
                source_invite=inv,
            )[:limit]
            return bundles, None, uname
        except Exception as exc:
            return [], f"خطا در خواندن مبدأ «{label}»: {self._safe_err(exc)}", None

    async def publish_bundle(
        self,
        dest_username: str,
        bundle: SourceMessageBundle,
        final_text: str,
        final_entities: list[Any],
    ) -> int:
        dest_entity, _, _ = await self._resolve_entity(dest_username, auto_join_invites=False)
        if bundle.media_type == "text":
            sent = await self.client.send_message(
                dest_entity,
                final_text,
                formatting_entities=final_entities or None,
                link_preview=False,
            )
            return sent.id

        # Download media to isolated temporary directory and re-upload cleanly (no forward header!)
        with tempfile.TemporaryDirectory(prefix="tg_fwd_") as tmp_dir:
            downloaded: list[str] = []
            for idx, raw_msg in enumerate(bundle.raw_messages):
                if getattr(raw_msg, "media", None) is None or isinstance(raw_msg.media, MessageMediaWebPage):
                    continue
                path = await self.client.download_media(raw_msg, file=Path(tmp_dir) / f"item_{idx}")
                if path:
                    downloaded.append(str(path))

            if not downloaded:
                sent = await self.client.send_message(
                    dest_entity,
                    final_text,
                    formatting_entities=final_entities or None,
                    link_preview=False,
                )
                return sent.id

            files_arg: Any = downloaded[0] if len(downloaded) == 1 else downloaded
            sent = await self.client.send_file(
                dest_entity,
                files_arg,
                caption=final_text,
                formatting_entities=final_entities or None,
            )
            if isinstance(sent, list):
                return sent[0].id
            return sent.id
