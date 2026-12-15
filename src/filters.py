from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import re
from typing import Any, Iterable
from urllib.parse import urlparse

from src.schedule import hours_since, to_tehran

PERSIAN_TRANS = str.maketrans(
    {
        "ي": "ی",
        "ك": "ک",
        "ة": "ه",
        "ؤ": "و",
        "إ": "ا",
        "أ": "ا",
        "آ": "ا",
        "۰": "0",
        "۱": "1",
        "۲": "2",
        "۳": "3",
        "۴": "4",
        "۵": "5",
        "۶": "6",
        "۷": "7",
        "۸": "8",
        "۹": "9",
        "٠": "0",
        "١": "1",
        "٢": "2",
        "٣": "3",
        "٤": "4",
        "٥": "5",
        "٦": "6",
        "٧": "7",
        "٨": "8",
        "٩": "9",
        "\u200c": " ",
        "\u200f": " ",
        "\u200e": " ",
        "ـ": "",
    }
)
DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670]")

URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"'\)\]]+|(?:t\.me|telegram\.me)/[^\s<>\"'\)\]]+", re.I)
INVITE_URL_RE = re.compile(r"(?:t\.me|telegram\.me)/(?:\+|joinchat/)[A-Za-z0-9_-]{6,}", re.I)
REFERRAL_PARAM_RE = re.compile(r"[?&](?:ref|referral|invite|aff|affiliate|start|utm_campaign)=", re.I)
PHONE_RE = re.compile(r"(?<!\d)(?:\+?98|0)9\d{9}(?!\d)|(?<!\d)0\d{2}[- ]?\d{7,8}(?!\d)")
HANDLE_RE = re.compile(r"(?<![A-Za-z0-9_])@([A-Za-z][A-Za-z0-9_]{3,})(?![A-Za-z0-9_])")
SUSPICIOUS_HANDLE_RE = re.compile(
    r"(?:bot$|admin|support|pv|shop|vpn|ads|order|sell|buy|store|market|tabligh|poshtibani)",
    re.I,
)
TOMAN_PRICE_RE = re.compile(
    r"(?:\d[\d,٬.\s]*(?:هزار\s*|میلیون\s*)?(?:تومان|تومن)|\d{1,2}\s*[%٪]\s*تخفیف)"
)
PROMO_EMOJI_RE = re.compile(r"[👇👆🔗🎁💸🚨🔴✅💎🔥💰🎉📢]")

SHORTENER_OR_PROMO_DOMAINS = frozenset(
    {
        "bit.ly",
        "yun.ir",
        "b2n.ir",
        "zil.ink",
        "t.ly",
        "tinyurl.com",
        "cutt.ly",
        "rb.gy",
        "digikala.com",
        "basalam.com",
        "rubika.ir",
        "eitaa.com",
        "wa.me",
        "instagram.com",
        "t.me",
        "telegram.me",
    }
)

HARD_AD_KEYWORDS = (
    "#تبلیغ",
    "#تبلیغات",
    "#رپورتاژ",
    "#اسپانسر",
    "سفارش تبلیغ",
    "تعرفه تبلیغ",
    "رزرو تبلیغ",
    "تبادل",
    "تخفیف ویژه",
    "کد تخفیف",
    "کد معرف",
    "لینک دعوت",
    "لینک خرید",
    "برای خرید",
    "مشاوره رایگان",
    "شماره تماس",
    "کانال vip",
    "سیگنال تضمینی",
    "درآمد دلاری تضمینی",
    "درامد دلاری تضمینی",
    "وام فوری",
    "کازینو",
    "شرط بندی",
    "پیش بینی فوتبال",
    "خرید vpn",
    "فیلترشکن پرسرعت",
    "کانفیگ رایگان",
    "وی پی ان اختصاصی",
    "فروش ویژه",
    "پشتیبانی 24 ساعته",
    "ثبت نام با لینک",
    "اکانت پرمیوم",
    "فروش فالوور",
    "خرید ممبر",
    "افزایش ممبر",
)

CTA_KEYWORDS = (
    "جوین شید",
    "عضو شوید",
    "عضو شید",
    "کلیک کنید",
    "همین الان",
    "همین حالا",
    "از دست ندید",
    "ظرفیت محدود",
    "فرصت محدود",
    "فقط تا امشب",
    "رایگان دریافت",
    "ثبت نام کنید",
    "لینک زیر",
    "به ما بپیوندید",
    "دایرکت",
    "پی وی",
    "پکیج",
    "دوره جامع",
    "ارزان ترین",
    "تضمین",
    "هدیه رایگان",
    "پشتیبانی آنلاین",
)

# Time-of-day greetings: (label_fa, patterns, start_minutes, end_minutes)
TIME_GREETINGS: tuple[tuple[str, tuple[str, ...], int, int], ...] = (
    (
        "صبح بخیر",
        (
            "صبح بخیر",
            "صب بخیر",
            "صبحتون بخیر",
            "صبح همگی بخیر",
            "صبح قشنگتون",
            "صبح زیبا",
            "سلام صبح",
            "good morning",
            "اول صبح بخیر",
        ),
        8 * 60,
        11 * 60,
    ),
    (
        "ظهر بخیر",
        ("ظهر بخیر", "ظهرتون بخیر", "ظهر همگی بخیر", "good afternoon"),
        11 * 60 + 30,
        14 * 60 + 30,
    ),
    (
        "عصر بخیر",
        ("عصر بخیر", "عصرتون بخیر", "غروب بخیر", "good evening"),
        15 * 60,
        19 * 60,
    ),
    (
        "شب بخیر",
        (
            "شب بخیر",
            "شبتون بخیر",
            "شبتون اروم",
            "شبتون آرام",
            "شب خوش",
            "شب همگی بخیر",
            "good night",
            "موقع خواب",
        ),
        22 * 60,
        24 * 60 + 59,  # 22:00 through 00:59 (wraps midnight)
    ),
)

# Python weekday(): Mon=0, Tue=1, Wed=2, Thu=3, Fri=4, Sat=5, Sun=6
WEEKDAY_GREETINGS: tuple[tuple[str, tuple[str, ...], frozenset[int]], ...] = (
    ("شنبه", ("شنبه بخیر", "اول هفته بخیر", "شروع هفته بخیر"), frozenset({5})),
    ("یکشنبه", ("یکشنبه بخیر",), frozenset({6})),
    ("دوشنبه", ("دوشنبه بخیر",), frozenset({0})),
    ("سه‌شنبه", ("سه شنبه بخیر",), frozenset({1})),
    ("چهارشنبه", ("چهارشنبه بخیر",), frozenset({2})),
    ("پنجشنبه / آخر هفته", ("پنجشنبه بخیر", "اخر هفته بخیر"), frozenset({3, 4})),
    ("جمعه / آدینه", ("جمعه بخیر", "جمعه تون", "ادینه بخیر", "ادینه تون"), frozenset({4})),
)


@dataclass
class CandidateInput:
    source_key: str
    source_label: str
    item_id: str
    text: str
    posted_at: datetime
    media_type: str = "text"
    media_size_mb: float = 0.0
    is_forwarded: bool = False
    has_url_buttons: bool = False
    inline_urls: list[str] = field(default_factory=list)
    category: str = "general"
    allowed_media: list[str] = field(
        default_factory=lambda: ["text", "photo", "video", "gif", "album"]
    )


@dataclass
class FilterResult:
    accepted: bool
    ad_score: int
    reasons: list[str]
    stage: str  # "passed" | "structural" | "dedup" | "ad" | "time"


def normalize_persian(text: str) -> str:
    if not text:
        return ""
    s = DIACRITICS_RE.sub("", text).translate(PERSIAN_TRANS).lower()
    return re.sub(r"\s+", " ", s).strip()


def content_fingerprint(text: str, media_type: str = "text", media_size_mb: float = 0.0) -> str:
    norm = normalize_persian(text)
    norm = URL_RE.sub(" ", norm)
    norm = HANDLE_RE.sub(" ", norm)
    # Keep Persian/Arabic/Latin letters and digits so emoji/punctuation tweaks still dedup
    core = re.sub(r"[^\w\u0600-\u06FF]+", "", norm)
    if len(core) >= 12:
        basis = f"text:{core[:300]}"
    else:
        basis = f"media:{media_type}:{round(media_size_mb, 2)}:{core}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]


def _extract_host(raw_url: str) -> str:
    u = raw_url.strip()
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    host = (urlparse(u).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _is_allowed_domain(host: str, allowed_domains: Iterable[str]) -> bool:
    for dom in allowed_domains:
        d = dom.strip().lower()
        if d and (host == d or host.endswith("." + d)):
            return True
    return False


def _in_minute_window(minute_of_day: int, start_m: int, end_m: int) -> bool:
    if end_m < 24 * 60:
        return start_m <= minute_of_day <= end_m
    # Wraps past midnight (e.g. 22:00..00:59)
    return minute_of_day >= start_m or minute_of_day <= (end_m - 24 * 60)


def check_time_and_weekday(
    norm_text: str,
    posted_at: datetime,
    now: datetime,
    *,
    strict_greeting_reject: bool = False,
    tz_name: str = "Asia/Tehran",
) -> list[str]:
    if not norm_text:
        return []
    reasons: list[str] = []
    local_now = to_tehran(now, tz_name)
    now_minutes = local_now.hour * 60 + local_now.minute
    age_h = hours_since(posted_at, now)

    for label, phrases, start_m, end_m in TIME_GREETINGS:
        if any(p in norm_text for p in phrases):
            if strict_greeting_reject:
                reasons.append(f"فیلتر سلام/احوالپرسی فعال است: «{label}»")
            elif not _in_minute_window(now_minutes, start_m, end_m):
                reasons.append(
                    f"ناهمخوانی زمان: «{label}» در ساعت {local_now.strftime('%H:%M')} تهران"
                )
            elif age_h > 3.0:
                reasons.append(
                    f"پست زمان‌دار قدیمی: «{label}» مربوط به {age_h:.1f} ساعت پیش"
                )

    for day_label, phrases, valid_days in WEEKDAY_GREETINGS:
        if any(p in norm_text for p in phrases):
            if strict_greeting_reject:
                reasons.append(f"فیلتر پیام روز هفته فعال است: «{day_label}»")
            elif local_now.weekday() not in valid_days:
                reasons.append(f"ناهمخوانی روز هفته: پیام مربوط به «{day_label}»")
            elif age_h > 12.0:
                reasons.append(f"پیام روز هفته قدیمی ({age_h:.1f} ساعت پیش)")

    return reasons


def score_ad_signals(
    cand: CandidateInput,
    norm_text: str,
    settings: dict[str, Any],
) -> tuple[int, list[str]]:
    score = 0
    reasons: list[str] = []
    raw_text = cand.text or ""
    allowed_domains = settings.get("allowed_domains", [])

    # Collect all URLs (raw text + inline TextUrl entities)
    all_urls = list(dict.fromkeys(URL_RE.findall(raw_text) + list(cand.inline_urls)))

    # 1. Hard-reject signals (+100)
    if any(INVITE_URL_RE.search(u) for u in all_urls) or INVITE_URL_RE.search(raw_text):
        score += 100
        reasons.append("لینک دعوت کانال/گروه دیگر (+100)")

    if PHONE_RE.search(norm_text):
        score += 100
        reasons.append("شماره تماس در متن (+100)")

    if any(REFERRAL_PARAM_RE.search(u) for u in all_urls):
        score += 100
        reasons.append("لینک ریفرال/دعوت (+100)")

    for kw in HARD_AD_KEYWORDS:
        if normalize_persian(kw) in norm_text:
            score += 100
            reasons.append(f"کلیدواژه تبلیغاتی قطعی «{kw}» (+100)")
            break

    for kw in settings.get("extra_ad_keywords", []):
        nkw = normalize_persian(kw)
        if nkw and nkw in norm_text:
            score += 50
            reasons.append(f"کلیدواژه مسدود سفارشی «{kw}» (+50)")

    # 2. External @mentions (own source was already removed in Phase 1)
    for m in HANDLE_RE.finditer(raw_text):
        handle = m.group(1)
        if SUSPICIOUS_HANDLE_RE.search(handle):
            score += 55
            reasons.append(f"منشن آیدی ربات/فروش/ادمین @{handle} (+55)")
        else:
            score += 35
            reasons.append(f"منشن کانال/آیدی دیگر @{handle} (+35)")

    # 3. External URLs with category-aware allowlist
    has_non_allowed_link = False
    is_news_cat = cand.category in {"tech_ai", "gaming", "crypto"}
    for u in all_urls:
        if INVITE_URL_RE.search(u):
            continue  # already scored +100
        host = _extract_host(u)
        if not host or _is_allowed_domain(host, allowed_domains):
            continue
        has_non_allowed_link = True
        if host in SHORTENER_OR_PROMO_DOMAINS or any(
            host.endswith("." + d) for d in SHORTENER_OR_PROMO_DOMAINS
        ):
            score += 45
            reasons.append(f"لینک کوتاه‌کننده/شبکه تبلیغاتی {host} (+45)")
        else:
            pts = 10 if is_news_cat else 20
            score += pts
            reasons.append(f"لینک خارجی {host} (+{pts})")

    # 4. Call-to-action keywords
    cta_hits: list[str] = []
    for kw in CTA_KEYWORDS:
        if normalize_persian(kw) in norm_text:
            cta_hits.append(kw)
    if cta_hits:
        pts = min(75, 25 * len(cta_hits))
        score += pts
        reasons.append(f"عبارات دعوت/فروش ({'، '.join(cta_hits[:3])}) (+{pts})")

    # 5. Commercial Toman price or % discount paired with CTA/link/handle
    if TOMAN_PRICE_RE.search(norm_text) and (
        cta_hits or has_non_allowed_link or HANDLE_RE.search(raw_text)
    ):
        score += 30
        reasons.append("قیمت/تخفیف تجاری همراه با لینک یا CTA (+30)")

    # 6. Promo emoji density
    promo_emojis = PROMO_EMOJI_RE.findall(raw_text)
    if len(promo_emojis) >= 6 or raw_text.count("👇") >= 3:
        score += 20
        reasons.append(f"تراکم بالای ایموجی تبلیغاتی ({len(promo_emojis)}) (+20)")

    return score, reasons


def evaluate_candidate(
    cand: CandidateInput,
    settings: dict[str, Any],
    *,
    now: datetime,
    seen_keys: set[str] | None = None,
    seen_hashes: set[str] | None = None,
) -> FilterResult:
    tz_name = settings.get("timezone", "Asia/Tehran")
    # Stage A: Structural, media type, age, size
    if cand.media_type not in set(cand.allowed_media):
        return FilterResult(
            False, 0, [f"نوع مدیای غیرمجاز: {cand.media_type}"], "structural"
        )

    if cand.media_type == "text" and not (cand.text or "").strip():
        return FilterResult(False, 0, ["پست خالی بدون متن و مدیا"], "structural")

    if settings.get("reject_forwarded", True) and cand.is_forwarded:
        return FilterResult(False, 0, ["پست فورواردی (احتمال تبادل/تبلیغ)"], "structural")

    if cand.has_url_buttons:
        return FilterResult(False, 100, ["دارای دکمه شیشه‌ای لینک‌دار (تبلیغ/ربات)"], "ad")

    age_h = hours_since(cand.posted_at, now)
    max_age = float(settings.get("max_source_age_hours", 24.0))
    if age_h > max_age:
        return FilterResult(
            False, 0, [f"پست قدیمی ({age_h:.1f} ساعت > {max_age:g} ساعت)"], "structural"
        )

    max_mb = float(settings.get("max_media_mb", 45.0))
    if cand.media_size_mb > max_mb:
        return FilterResult(
            False, 0, [f"حجم فایل زیاد ({cand.media_size_mb:.1f} MB > {max_mb:g} MB)"], "structural"
        )

    # Deduplication
    dedup_key = f"{cand.source_key.lower()}:{cand.item_id}"
    if seen_keys and dedup_key in seen_keys:
        return FilterResult(False, 0, ["قبلاً ارسال شده (تکراری مبدأ)"], "dedup")

    fp = content_fingerprint(cand.text, cand.media_type, cand.media_size_mb)
    if seen_hashes and fp in seen_hashes:
        return FilterResult(False, 0, ["محتوای تکراری بین کانال‌ها"], "dedup")

    # Stage B: Weighted ad scorer
    norm_text = normalize_persian(cand.text)
    ad_score, ad_reasons = score_ad_signals(cand, norm_text, settings)
    threshold = int(settings.get("ad_score_threshold", 50))
    if ad_score >= threshold:
        return FilterResult(False, ad_score, ad_reasons, "ad")

    # Stage C: Time-of-day & weekday sensitivity
    time_reasons = check_time_and_weekday(
        norm_text,
        cand.posted_at,
        now,
        strict_greeting_reject=bool(settings.get("strict_greeting_reject", False)),
        tz_name=tz_name,
    )
    if time_reasons:
        return FilterResult(False, ad_score, time_reasons, "time")

    return FilterResult(True, ad_score, [], "passed")
