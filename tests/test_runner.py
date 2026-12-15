import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from src.config_schema import load_config
from src.runner import RunOptions, run_emergency_cycle
from src.telegram_client import ChannelStatusInfo, SourceMessageBundle

TEHRAN = ZoneInfo("Asia/Tehran")


class FakeTelegramBackend:
    """In-memory Telegram adapter for deterministic orchestration tests."""

    def __init__(self, dest_last_post: dict[str, datetime | None], source_bundles: dict[str, list[SourceMessageBundle]]):
        self.dest_last_post = dest_last_post
        self.source_bundles = source_bundles
        self.sent: list[dict] = []

    async def get_destination_status(self, username: str) -> ChannelStatusInfo:
        return ChannelStatusInfo(
            username=username,
            last_post_at=self.dest_last_post.get(username),
            signatures_enabled=False,
        )

    async def fetch_source_bundles(
        self,
        source_cfg: dict,
        *,
        limit: int,
        auto_join_invites: bool,
    ) -> tuple[list[SourceMessageBundle], str | None, str | None]:
        target = source_cfg["target"]
        return list(self.source_bundles.get(target, [])), None, None

    async def publish_bundle(
        self,
        dest_username: str,
        bundle: SourceMessageBundle,
        final_text: str,
        final_entities: list,
    ) -> int:
        self.sent.append(
            {
                "dest": dest_username,
                "source_key": bundle.source_key,
                "item_id": bundle.item_id,
                "text": final_text,
                "media_type": bundle.media_type,
            }
        )
        return 9000 + len(self.sent)


def _bundle(
    source_key: str,
    item_id: str,
    text: str,
    posted_at: datetime,
    *,
    media_type: str = "photo",
    is_forwarded: bool = False,
    has_url_buttons: bool = False,
    source_username: str | None = None,
    source_invite: str | None = None,
) -> SourceMessageBundle:
    return SourceMessageBundle(
        source_key=source_key,
        source_label=source_key,
        source_username=source_username or (source_key if source_key.startswith("@") else None),
        source_invite=source_invite,
        item_id=item_id,
        posted_at=posted_at,
        text=text,
        entities=[],
        inline_urls=[],
        media_type=media_type,
        media_size_mb=1.2 if media_type != "text" else 0.0,
        is_forwarded=is_forwarded,
        has_url_buttons=has_url_buttons,
        raw_messages=[],
    )


def test_quiet_hours_skips_everything_unless_overridden(tmp_path):
    cfg = load_config(Path("config/channels.json"))
    now_3am = datetime(2026, 12, 15, 3, 15, tzinfo=TEHRAN)
    backend = FakeTelegramBackend({}, {})
    state_path = tmp_path / "state.json"
    status_path = tmp_path / "status.json"

    status = asyncio.run(
        run_emergency_cycle(
            cfg,
            backend,
            now=now_3am,
            state_path=state_path,
            status_path=status_path,
            options=RunOptions(trigger="schedule"),
        )
    )
    assert status["last_run"]["quiet_hours_skipped"] is True
    assert backend.sent == []


def test_skips_ad_and_morning_greeting_and_picks_clean_post_with_cross_channel_dedup(tmp_path):
    cfg = load_config(Path("config/channels.json"))
    now_14 = datetime(2026, 12, 15, 14, 0, tzinfo=TEHRAN)

    # Both @DigiPashm and @PersiTweet are silent > 4h and share @ChizBergerz!
    dest_times = {
        "@DigiPashm": now_14 - timedelta(hours=5),
        "@PersiTweet": now_14 - timedelta(hours=6),
        "@GameGlitchIR": now_14 - timedelta(hours=1),   # healthy!
        "@CryptoNabze": now_14 - timedelta(hours=2),    # healthy!
        "@Matin_Work": now_14 - timedelta(hours=1.5),   # healthy!
    }
    shared_good_1 = _bundle(
        "@ChizBergerz",
        "200",
        "یه میم باحال جدید بدون تبلیغ 😂\n🆔 @ChizBergerz",
        now_14 - timedelta(minutes=20),
    )
    ad_post = _bundle(
        "@ChizBergerz",
        "201",
        "🔥 فروش ویژه فیلترشکن پرسرعت! برای خرید به @vpn_shop_bot پیام بدید 👇",
        now_14 - timedelta(minutes=5),
    )
    morning_post = _bundle(
        "@ChizBergerz",
        "202",
        "سلام صبح بخیر بچه‌ها ☀️",
        now_14 - timedelta(minutes=10),
    )
    tweet_post = _bundle(
        "@OfficialPersiaTwiter",
        "300",
        "توییت جدید و بامزه روز برای همه رفقا 😄\n@OfficialPersiaTwiter",
        now_14 - timedelta(minutes=45),
        media_type="text",
    )

    backend = FakeTelegramBackend(
        dest_last_post=dest_times,
        source_bundles={
            "@ChizBergerz": [ad_post, morning_post, shared_good_1],
            "@OfficialPersiaTwiter": [tweet_post],
        },
    )
    state_path = tmp_path / "state.json"
    status_path = tmp_path / "status.json"

    status = asyncio.run(
        run_emergency_cycle(
            cfg,
            backend,
            now=now_14,
            state_path=state_path,
            status_path=status_path,
            options=RunOptions(trigger="schedule"),
        )
    )

    # Exactly 2 posts sent: @DigiPashm got shared_good_1, @PersiTweet could NOT reuse shared_good_1 so it got tweet_post!
    assert len(backend.sent) == 2
    by_dest = {s["dest"]: s for s in backend.sent}
    assert by_dest["@DigiPashm"]["item_id"] == "200"
    assert "@ChizBergerz" not in by_dest["@DigiPashm"]["text"]
    assert by_dest["@DigiPashm"]["text"].lower().count("@digipashm") == 1

    assert by_dest["@PersiTweet"]["item_id"] == "300"
    assert by_dest["@PersiTweet"]["text"].lower().count("@persitweet") == 1

    # Healthy channels untouched
    assert status["channels"]["@GameGlitchIR"]["status"] == "healthy"
    # Rejections recorded for dashboard inspection!
    assert len(status["recent_rejections"]) >= 2


def test_dry_run_and_target_channel_ignore_inactivity(tmp_path):
    cfg = load_config(Path("config/channels.json"))
    now_14 = datetime(2026, 12, 15, 14, 0, tzinfo=TEHRAN)
    dest_times = {"@GameGlitchIR": now_14 - timedelta(hours=1)}
    game_post = _bundle(
        "@gamebadnews",
        "500",
        "خبر جدید بازی منتشر شد 🎮\n@gamebadnews",
        now_14 - timedelta(minutes=30),
    )
    backend = FakeTelegramBackend(dest_times, {"@gamebadnews": [game_post]})

    # Dry run with target_channel + ignore_inactivity -> evaluates but sends 0 messages
    status = asyncio.run(
        run_emergency_cycle(
            cfg,
            backend,
            now=now_14,
            state_path=tmp_path / "state.json",
            status_path=tmp_path / "status.json",
            options=RunOptions(
                dry_run=True,
                target_channel="@GameGlitchIR",
                ignore_inactivity=True,
                trigger="workflow_dispatch",
            ),
        )
    )
    assert backend.sent == []
    assert status["channels"]["@GameGlitchIR"]["status"] == "dry_run_ready"
