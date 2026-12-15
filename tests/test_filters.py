from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from src.config_schema import load_config
from src.filters import (
    CandidateInput,
    content_fingerprint,
    evaluate_candidate,
)

TEHRAN = ZoneInfo("Asia/Tehran")
CFG = load_config(Path("config/channels.json"))
SETTINGS = CFG["settings"]


def _cand(
    text: str,
    *,
    now: datetime | None = None,
    age_hours: float = 1.0,
    media_type: str = "text",
    media_size_mb: float = 0.0,
    is_forwarded: bool = False,
    has_url_buttons: bool = False,
    inline_urls: tuple[str, ...] = (),
    source_key: str = "@ChizBergerz",
    item_id: str = "1001",
    category: str = "humor_18",
    allowed_media: tuple[str, ...] = ("text", "photo", "video", "gif", "album"),
) -> CandidateInput:
    ref_now = now or datetime(2026, 12, 15, 14, 0, tzinfo=TEHRAN)
    return CandidateInput(
        source_key=source_key,
        source_label=source_key,
        item_id=item_id,
        text=text,
        posted_at=ref_now - timedelta(hours=age_hours),
        media_type=media_type,
        media_size_mb=media_size_mb,
        is_forwarded=is_forwarded,
        has_url_buttons=has_url_buttons,
        inline_urls=list(inline_urls),
        category=category,
        allowed_media=list(allowed_media),
    )


def test_rejects_forwarded_buttons_disallowed_media_and_stale_posts():
    now = datetime(2026, 12, 15, 14, 0, tzinfo=TEHRAN)
    assert not evaluate_candidate(_cand("پست خوب", now=now, is_forwarded=True), SETTINGS, now=now).accepted
    assert not evaluate_candidate(_cand("پست خوب", now=now, has_url_buttons=True), SETTINGS, now=now).accepted
    assert not evaluate_candidate(_cand("ویس", now=now, media_type="voice"), SETTINGS, now=now).accepted
    assert not evaluate_candidate(_cand("گرد", now=now, media_type="video_note"), SETTINGS, now=now).accepted
    assert not evaluate_candidate(_cand("فایل", now=now, media_type="document_other"), SETTINGS, now=now).accepted
    assert not evaluate_candidate(_cand("قدیمی", now=now, age_hours=30.0), SETTINGS, now=now).accepted
    assert not evaluate_candidate(_cand("حجیم", now=now, media_type="video", media_size_mb=60.0), SETTINGS, now=now).accepted

    # Photos, videos, GIFs, albums MUST be accepted!
    for mt in ("photo", "video", "gif", "album"):
        r = evaluate_candidate(_cand("یه ویدیو یا عکس طنز باحال", now=now, media_type=mt, media_size_mb=5.0), SETTINGS, now=now)
        assert r.accepted, f"Expected {mt} to pass, got {r.reasons}"


def test_detects_persian_ads_promos_phones_invites_and_referrals():
    now = datetime(2026, 12, 15, 14, 0, tzinfo=TEHRAN)
    ad_samples = [
        "🔥 فروش ویژه فیلترشکن پرسرعت بدون قطعی! برای خرید به @vpn_shop_bot پیام بدید 👇",
        "#تبلیغ\nدوره جامع برنامه‌نویسی با کد تخفیف ویژه فقط تا امشب!",
        "جهت مشاوره رایگان تماس بگیرید: 09123456789",
        "بیا تو کانال دوممون که عالیه https://t.me/+ThirdPartyInvite99",
        "درآمد دلاری تضمینی و سیگنال تضمینی در کانال VIP ما 👇",
        "همین الان عضو شوید و رایگان دریافت کنید 👇 https://zil.ink/offer?ref=123",
        "برای سفارش تبلیغات به @ads_admin پیام بدید",
    ]
    for sample in ad_samples:
        res = evaluate_candidate(_cand(sample, now=now), SETTINGS, now=now)
        assert not res.accepted, f"Ad slipped through: {sample}"
        assert res.ad_score >= SETTINGS["ad_score_threshold"]


def test_does_not_false_positive_on_real_crypto_gaming_and_tech_news():
    now = datetime(2026, 12, 15, 14, 0, tzinfo=TEHRAN)

    crypto_news = _cand(
        "بیت‌کوین امروز در صرافی بایننس به ۹۸٬۵۰۰ دلار رسید و حجم معاملات بازار ارز دیجیتال ۱۲ درصد رشد کرد.\n"
        "جزییات بیشتر در https://coindesk.com/markets/btc",
        now=now,
        category="crypto",
        source_key="@mihanblockchain",
    )
    r_crypto = evaluate_candidate(crypto_news, SETTINGS, now=now)
    assert r_crypto.accepted, f"Crypto news falsely rejected: {r_crypto.reasons}"

    tech_news = _cand(
        "ابزار متن‌باز جدید برای توسعه با هوش مصنوعی منتشر شد و بنچمارک‌های جذابی ثبت کرده است.\n"
        "مخزن پروژه: https://github.com/example/open-ai-tool",
        now=now,
        category="tech_ai",
        source_key="@Linuxor",
    )
    r_tech = evaluate_candidate(tech_news, SETTINGS, now=now)
    assert r_tech.accepted, f"Tech news falsely rejected: {r_tech.reasons}"

    gaming_news = _cand(
        "تریلر جدید نسخه بعدی بازی منتشر شد و صفحه رسمی آن در استیم بالا آمد.\n"
        "https://store.steampowered.com/app/1091500",
        now=now,
        category="gaming",
        source_key="@gamebadnews",
    )
    r_game = evaluate_candidate(gaming_news, SETTINGS, now=now)
    assert r_game.accepted, f"Gaming news falsely rejected: {r_game.reasons}"


def test_time_of_day_and_weekday_greeting_filter():
    tue_14 = datetime(2026, 12, 15, 14, 0, tzinfo=TEHRAN)  # Tuesday 14:00
    tue_09 = datetime(2026, 12, 15, 9, 0, tzinfo=TEHRAN)   # Tuesday 09:00
    tue_23 = datetime(2026, 12, 15, 23, 0, tzinfo=TEHRAN)  # Tuesday 23:00
    fri_11 = datetime(2026, 12, 18, 11, 0, tzinfo=TEHRAN)  # Friday 11:00

    # Morning greeting at 14:00 -> REJECT!
    r1 = evaluate_candidate(_cand("سلام صبح بخیر بچه‌ها ☀️", now=tue_14), SETTINGS, now=tue_14)
    assert not r1.accepted
    assert any("صبح" in reason for reason in r1.reasons)

    # Morning greeting at 09:00 (fresh, 1h old) -> ACCEPT!
    r2 = evaluate_candidate(_cand("سلام صبح بخیر بچه‌ها ☀️", now=tue_09, age_hours=1.0), SETTINGS, now=tue_09)
    assert r2.accepted

    # Morning greeting at 09:00 BUT posted 18h ago (stale!) -> REJECT!
    r3 = evaluate_candidate(_cand("سلام صبح بخیر بچه‌ها ☀️", now=tue_09, age_hours=18.0), SETTINGS, now=tue_09)
    assert not r3.accepted

    # Night greeting at 09:00 -> REJECT; at 23:00 (fresh) -> ACCEPT
    assert not evaluate_candidate(_cand("شب بخیر رفقا، شبتون آروم 🌙", now=tue_09), SETTINGS, now=tue_09).accepted
    assert evaluate_candidate(_cand("شب بخیر رفقا، شبتون آروم 🌙", now=tue_23, age_hours=0.5), SETTINGS, now=tue_23).accepted

    # Friday greeting on Tuesday -> REJECT; on Friday -> ACCEPT
    assert not evaluate_candidate(_cand("جمعه بخیر دوستان، آدینه‌تون شاد!", now=tue_14), SETTINGS, now=tue_14).accepted
    assert evaluate_candidate(_cand("جمعه بخیر دوستان، آدینه‌تون شاد!", now=fri_11, age_hours=1.0), SETTINGS, now=fri_11).accepted

    # Normal news mentioning morning/night casually MUST NOT false-reject!
    r_casual = evaluate_candidate(
        _cand("امروز صبح بیت‌کوین رشد کرد و دیشب هم اتریوم رکورد زد", now=tue_14, category="crypto"),
        SETTINGS,
        now=tue_14,
    )
    assert r_casual.accepted

    # Strict greeting reject mode rejects even at 09:00
    strict_settings = {**SETTINGS, "strict_greeting_reject": True}
    assert not evaluate_candidate(_cand("سلام صبح بخیر بچه‌ها", now=tue_09), strict_settings, now=tue_09).accepted


def test_cross_channel_dedup_by_source_key_and_content_fingerprint():
    now = datetime(2026, 12, 15, 14, 0, tzinfo=TEHRAN)
    c1 = _cand("این یه جوک خیلی خفن درباره برنامه‌نویس‌هاست 😂", now=now, source_key="@ChizBergerz", item_id="55")
    fp = content_fingerprint(c1.text, c1.media_type, c1.media_size_mb)

    # Exact source key already posted -> reject
    r_key = evaluate_candidate(c1, SETTINGS, now=now, seen_keys={"@chizbergerz:55"}, seen_hashes=set())
    assert not r_key.accepted

    # Slightly modified whitespace/emojis on another destination -> same fingerprint -> reject!
    c2 = _cand("  این یه جوک خیلی خفن درباره برنامه‌نویس‌هاست!  ", now=now, source_key="@badgram", item_id="99")
    r_hash = evaluate_candidate(c2, SETTINGS, now=now, seen_keys=set(), seen_hashes={fp})
    assert not r_hash.accepted


def test_custom_extra_ad_keywords_in_settings():
    now = datetime(2026, 12, 15, 14, 0, tzinfo=TEHRAN)
    custom = {**SETTINGS, "extra_ad_keywords": ["فروشگاه اختصاصی"]}
    r = evaluate_candidate(_cand("محصول جدید در فروشگاه اختصاصی موجود شد", now=now), custom, now=now)
    assert not r.accepted
    assert r.ad_score >= custom["ad_score_threshold"]
