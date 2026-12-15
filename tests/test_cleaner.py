import pytest
from telethon.tl.types import (
    MessageEntityBold,
    MessageEntityCode,
    MessageEntityTextUrl,
)

from src.cleaner import (
    clean_and_attach_footer,
    pick_footer,
    strip_own_source_branding,
    utf16_len,
)


def test_phase1_strips_own_source_handle_and_invite_but_keeps_third_party_ads():
    raw = (
        "سلام دوستان برای خرید به @shop_admin پیام بدید!\n"
        "لینک کانال دوم https://t.me/+OtherPromo999\n"
        "🆔 @ChizBergerz\n"
        "https://t.me/+OwnPrivateHash123"
    )
    cleaned, _ = strip_own_source_branding(
        raw,
        entities=[],
        source_username="@ChizBergerz",
        source_invite="https://t.me/+OwnPrivateHash123",
        source_aliases=["چیزبرگرز"],
    )
    assert "@ChizBergerz" not in cleaned
    assert "OwnPrivateHash123" not in cleaned
    # Third-party promo signals MUST survive Phase 1 so Stage B catches them!
    assert "@shop_admin" in cleaned
    assert "OtherPromo999" in cleaned


def test_phase2_strips_source_signatures_and_ensures_single_dest_username():
    raw = (
        "خبر فوری: نسخه جدید بازی GTA VI معرفی شد!\n"
        "جزییات بیشتر درباره نقشه بازی.\n"
        "━━━━━━━━━━\n"
        "🆔 @gamebadnews\n"
        "📣 عضویت در کانال ما 👇\n"
        "https://t.me/gamebadnews"
    )
    footer = "🎮 تازه‌ترین اخبار دنیای گیم:\n@GameGlitchIR"
    res = clean_and_attach_footer(
        raw,
        entities=[],
        dest_username="@GameGlitchIR",
        footer=footer,
        has_media=False,
        source_username="@gamebadnews",
    )
    assert res is not None
    text, _ = res
    assert "@gamebadnews" not in text
    assert "t.me/gamebadnews" not in text
    assert "عضویت در کانال ما" not in text
    assert text.endswith(footer)
    assert text.lower().count("@gameglitchir") == 1


def test_phase2_removes_existing_dest_handle_to_prevent_duplication():
    raw = "این پست قبلاً @DigiPashm داخلش بود ولی نباید دوبار بیاد 😂"
    footer = "😂 بقیه سم‌ها اینجاست 👇\n@DigiPashm"
    res = clean_and_attach_footer(
        raw,
        entities=[],
        dest_username="@DigiPashm",
        footer=footer,
        has_media=False,
    )
    assert res is not None
    text, _ = res
    assert text.lower().count("@digipashm") == 1
    assert text.endswith(footer)


def test_preserves_bold_code_and_non_telegram_links_with_accurate_utf16_offsets():
    # Emoji 😂 takes 2 UTF-16 code units!
    prefix = "🆔 @Linuxor\n"
    body = "😂 ابزار `ripgrep` خیلی سریعه! مخزن گیت‌هاب رو ببین."
    raw = prefix + body

    # Compute UTF-16 offsets in `raw`
    code_start = utf16_len(raw[: raw.index("`ripgrep`")])
    code_len = utf16_len("`ripgrep`")
    link_start = utf16_len(raw[: raw.index("مخزن گیت‌هاب")])
    link_len = utf16_len("مخزن گیت‌هاب")
    bold_start = utf16_len(raw[: raw.index("خیلی سریعه")])
    bold_len = utf16_len("خیلی سریعه")

    entities = [
        MessageEntityCode(offset=code_start, length=code_len),
        MessageEntityBold(offset=bold_start, length=bold_len),
        MessageEntityTextUrl(
            offset=link_start,
            length=link_len,
            url="https://github.com/BurntSushi/ripgrep",
        ),
    ]
    footer = "💻 دنیای کد، لینوکس و AI:\n@Matin_Work"
    res = clean_and_attach_footer(
        raw,
        entities=entities,
        dest_username="@Matin_Work",
        footer=footer,
        has_media=False,
        source_username="@Linuxor",
    )
    assert res is not None
    out_text, out_entities = res
    assert "@Linuxor" not in out_text

    # Verify extracted entity slices via UTF-16 decoding match exact original spans!
    raw_utf16 = out_text.encode("utf-16-le")
    extracted = {}
    for ent in out_entities:
        seg = raw_utf16[ent.offset * 2 : (ent.offset + ent.length) * 2].decode("utf-16-le")
        extracted[type(ent).__name__] = (seg, getattr(ent, "url", None))

    assert extracted["MessageEntityCode"] == ("`ripgrep`", None)
    assert extracted["MessageEntityBold"] == ("خیلی سریعه", None)
    assert extracted["MessageEntityTextUrl"] == (
        "مخزن گیت‌هاب",
        "https://github.com/BurntSushi/ripgrep",
    )


def test_strips_telegram_text_url_entity_without_breaking_sentence():
    raw = "نسخه جدید پایتون منتشر شد. عضویت در کانال"
    cta_start = utf16_len(raw[: raw.index("عضویت در کانال")])
    cta_len = utf16_len("عضویت در کانال")
    entities = [
        MessageEntityTextUrl(
            offset=cta_start, length=cta_len, url="https://t.me/Linuxor"
        )
    ]
    footer = "🤖 تازه‌های هوش مصنوعی:\n@Matin_Work"
    res = clean_and_attach_footer(
        raw,
        entities=entities,
        dest_username="@Matin_Work",
        footer=footer,
        has_media=False,
        source_username="@Linuxor",
    )
    assert res is not None
    out_text, out_entities = res
    assert "عضویت در کانال" not in out_text
    assert not any(isinstance(e, MessageEntityTextUrl) for e in out_entities)
    assert "نسخه جدید پایتون منتشر شد" in out_text


def test_media_caption_truncates_to_1024_preserving_footer_intact():
    long_body = ("این یک متن طولانی خبری است. " * 60).strip()
    footer = "📈 نبض لحظه‌ای بازار رمزارز:\n@CryptoNabze"
    res = clean_and_attach_footer(
        long_body,
        entities=[],
        dest_username="@CryptoNabze",
        footer=footer,
        has_media=True,
    )
    assert res is not None
    out_text, _ = res
    assert len(out_text) <= 1024
    assert out_text.endswith(footer)
    assert "…" in out_text


def test_media_without_caption_gets_footer_only_and_empty_text_only_returns_none():
    footer = "😂 بقیه سم‌ها اینجاست 👇\n@DigiPashm"
    media_res = clean_and_attach_footer(
        "", entities=[], dest_username="@DigiPashm", footer=footer, has_media=True
    )
    assert media_res == (footer, [])

    text_only_res = clean_and_attach_footer(
        "🆔 @ChizBergerz",
        entities=[],
        dest_username="@DigiPashm",
        footer=footer,
        has_media=False,
        source_username="@ChizBergerz",
    )
    assert text_only_res is None


def test_pick_footer_rotates_without_repeating_previous():
    footers = ["F0 @A", "F1 @A", "F2 @A"]
    f1, idx1 = pick_footer(footers, last_index=None)
    f2, idx2 = pick_footer(footers, last_index=idx1)
    f3, idx3 = pick_footer(footers, last_index=idx2)
    f4, idx4 = pick_footer(footers, last_index=idx3)
    assert [idx1, idx2, idx3, idx4] == [0, 1, 2, 0]
    assert f1 == "F0 @A" and f2 == "F1 @A" and f4 == "F0 @A"
