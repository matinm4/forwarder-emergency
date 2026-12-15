# Emergency Telegram Channel Forwarder & Monitoring Dashboard — Design Document

**Date:** 2026-12-15
**GitHub Account:** `matinm4`
**Repository:** `matinm4/forwarder-emergency` (**Public**, with strict zero-leak security for credentials and private invite links)

---

## 1. Intent & Why

Keep five Persian Telegram channels active during waking hours without running a paid server. Whenever a destination channel has had **no new post for more than 4 hours** during active hours (**08:00–01:00 `Asia/Tehran`**), an automated GitHub Actions job (every 2 hours) pulls the newest suitable post from that channel's configured source channels, removes all source attribution, appends a natural channel-specific Persian footer containing the destination handle **exactly once**, and publishes it as an original post (never Telegram-forwarded).

Alongside automation, a comprehensive local Persian RTL graphical web dashboard lets the owner inspect real-time channel health, posted items, rejected posts (with exact ad scores and filter reasons), test filters live, trigger manual GitHub Actions runs, and add/edit/remove destination channels, source channels, footers, and filter rules with one-click Git sync.

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- **Zero-server automation:** Runs on GitHub Actions every 2 hours during active Tehran hours (08:00–00:00), plus on-demand `workflow_dispatch` (with `dry_run`, `target_channel`, `ignore_inactivity`, and `ignore_quiet_hours` inputs).
- **Source concealment:** Re-sends messages (text, single media, and grouped media albums) instead of forwarding; strips source `@usernames`, `t.me/...` links, inline `t.me` hyperlinks, and trailing source signatures; ensures `@Destination` appears **only once** inside the rotating custom footer.
- **High-precision Persian content filtering:**
  - Multi-signal weighted ad/promo/cross-promo/spam detector tuned for Persian Telegram channels, with category-aware exemptions so real crypto/tech news is not falsely rejected.
  - Time-of-day and weekday sensitivity filter (rejects morning/noon/afternoon/night/weekday greetings outside their valid `Asia/Tehran` windows).
  - Cross-channel deduplication so shared sources (`@ChizBergerz`, `@badgram` shared by `@DigiPashm` and `@PersiTweet`) do not post the same item twice.
- **Full monitoring & CRUD dashboard:** Comprehensive local graphical web dashboard (Persian RTL, zero external CDN dependencies so it loads reliably on Iranian networks) with live filter tester, git Pull/Push sync, and one-click manual GitHub Actions execution.

### Non-Goals
- Real-time streaming/instant forwarding (2-hour polling fallback is the goal).
- Hosting a 24/7 VPS or paid cloud backend.
- Mobile-hosted public web dashboard (Approach 1 chosen: local browser dashboard on PC with private repo).

### Anti-Goals (Failure Modes to Prevent)
- **Zero sensitive-info leakage in Public repo:**
  - `TELEGRAM_SESSION_STRING`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` live strictly in GitHub Actions Secrets (configured via `gh secret set`) and optional gitignored `.env`.
  - **Private invite links** (such as دارکوب's private invite link) are NEVER committed to `config/channels.json`, `data/state.json`, `data/status.json`, or logs. Instead, `config/channels.json` references `"target": "$SECRET:SOURCE_DARKOOB"` (resolved from env/GitHub Secret `SOURCE_DARKOOB`), and telemetry/logs display only the public label (`دارکوب`) and redact any `t.me/+...` pattern.
  - `.gitignore` strictly excludes `.env`, `*.session`, `*.session-journal`, `__pycache__/`, and temp downloads.
- **Never duplicate `@Destination`:** Never replace `@Source` with `@Dest` and also append a footer with `@Dest`.
- **Never flood a channel:** Publish at most **1 post per inactive destination channel per run**.
- **Never post during quiet hours:** 01:00–08:00 `Asia/Tehran` must strictly skip posting (enforced in both cron schedule and Python code).
- **Never crash the whole run on one bad channel/source:** Isolate per-channel and per-source errors, log them to `data/status.json`, and continue processing the remaining channels.

---

## 3. Approaches Considered

| Approach | Summary | Trade-offs | Decision |
| --- | --- | --- | --- |
| **Approach 1: Local Web Dashboard + Private Repo Git Sync** | GitHub Actions runs bot using `config/channels.json` and commits telemetry to `data/status.json`. Local one-click launcher (`start_dashboard.bat` / `python dashboard.py`) pulls latest status, serves Persian RTL web UI on `localhost:8787`, edits config, pushes to GitHub, and triggers runs via `gh`. | Repo stays 100% Private; zero hosting/PAT setup; zero extra dependencies. Only opens on PC where repo is cloned (not mobile browser). | **Selected by user** |
| **Approach 2: Static Web Dashboard + GitHub API (PAT)** | Pure HTML/JS page hosted on Vercel/Cloudflare (or opened locally) talking to Private repo via Fine-grained GitHub PAT stored in browser `localStorage`. | Accessible from phone + PC; requires creating/entering a PAT and static host deployment. | Rejected |
| **Approach 3: Always-on VPS Bot & Web Panel** | Persistent Python service + web panel on a VPS. | Paid server & maintenance; contradicts GitHub Actions serverless requirement. | Dropped |

---

## 4. Channel Mapping & Custom Footers

All 5 destination channels pre-configured in `config/channels.json` (fully editable via dashboard):

| Destination | Topic / Category | Sources | Rotating Footers (`@Dest` appears once) |
| --- | --- | --- | --- |
| `@DigiPashm` | طنز و مثبت ۱۸+ (`humor_18`) | `@ChizBergerz`, `@badgram`, دارکوب (`$SECRET:SOURCE_DARKOOB`) | 4 natural Persian humor footers ending with `@DigiPashm` |
| `@PersiTweet` | طنز و پیام طنز (`humor_tweet`) | `@OfficialPersiaTwiter`, `@TweetyChannel`, `@Mozkhrfats`, `@ChizBergerz`, `@badgram` | 4 natural Persian tweet footers ending with `@PersiTweet` |
| `@GameGlitchIR` | اخبار گیم — BadGameNews (`gaming`) | `@gamebadnews`, `@Games_DL` | 4 gaming news footers ending with `@GameGlitchIR` |
| `@CryptoNabze` | اخبار کریپتو (`crypto`) | `@arz_jo`, `@mihanblockchain`, `@ramzarznews` | 4 crypto news footers ending with `@CryptoNabze` |
| `@Matin_Work` | هوش مصنوعی / برنامه‌نویسی (`tech_ai`) | `@MatinSenPaii`, `@ITSecurityComputer`, `@Linuxor`, `@devtwitter`, `@AILearnCamp`, `@iFutureAI` | 4 AI/programming footers ending with `@Matin_Work` |

Footer rotation avoids repeating the immediately previous footer used on that channel (tracked via `last_footer_index` in `data/state.json`).

### 4.1 Provisioning & Account Assumptions
- `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, and `TELEGRAM_SESSION_STRING` have already been provided by the owner (no interactive session-generator flow needed). They will be stored exclusively in GitHub Repository Secrets (`matinm4/forwarder-emergency`) via `gh secret set` and never committed to Git.
- The Telegram account behind `TELEGRAM_SESSION_STRING` is an admin with posting rights on all 5 destination channels. During the final read-only dry-run verification, the runner also checks each destination channel's `signatures` ("Sign messages") flag and reports a warning in `status.json` if enabled (since admin signatures could expose poster identity).

### 4.2 Source Entry Schema *(Builder Call)*
Each source inside a destination channel's `sources` array is an object:
```json
{
  "target": "$SECRET:SOURCE_DARKOOB",
  "label": "دارکوب",
  "aliases": ["دارکوب"],
  "enabled": true
}
```
`target` supports `@username` OR `$SECRET:<ENV_VAR_NAME>` (for private invite links stored safely in GitHub Secrets / gitignored `.env`, never written in plaintext to the public repo). `aliases` (optional list of strings, editable in the Dashboard Source Manager) lists backup handles or brand tags belonging exclusively to that source channel so own-source stripping works accurately even for private channels without a public `@username`.

---

## 5. System Architecture & Data Flow

```text
GitHub Actions (every 2h: 08:00..00:00 Tehran) / manual workflow_dispatch
   │
   ├─► Reads config/channels.json + data/state.json + GitHub Secrets
   ├─► Checks Asia/Tehran quiet hours (01:00–08:00)
   ├─► Connects via Telethon (StringSession)
   ├─► For each enabled destination channel:
   │     1. Read latest non-service message date in destination
   │     2. If silence < inactivity_hours → mark "healthy", continue
   │     3. Resolve sources (including secret-backed private invite links)
   │     4. Fetch recent messages (grouping albums by grouped_id)
   │     5. Sort merged candidates newest-first
   │     6. Pre-strip ONLY own-source handle/invite/aliases (leaving external links/handles/CTAs intact)
   │     7. Filter each candidate (Structural & Media Type → Dedup → Ad Scorer → Time/Weekday)
   │     8. First passing candidate → Final entity-safe clean → Attach 1 footer → Send copy
   │     9. Record posted & rejected items with scores/reasons
   ├─► Writes updated data/state.json & data/status.json
   └─► Commits & pushes telemetry back to private repo [skip ci]

Local PC (start_dashboard.bat / python dashboard.py)
   ├─► Optional auto git pull on start + Pull button
   ├─► Serves dashboard/index.html on http://127.0.0.1:8787
   └─► Local JSON API:
         GET  /api/overview        (reads config/channels.json + data/status.json + git status)
         PUT  /api/config          (validates & saves config/channels.json)
         POST /api/sync/pull       (git pull --rebase)
         POST /api/sync/push       (git add config/channels.json && commit && push)
         POST /api/actions/trigger (gh workflow run emergency_forwarder.yml ...)
         GET  /api/actions/runs    (gh run list --limit 10 --json ...)
         POST /api/filter/test     (runs real Python filters.py + cleaner.py on pasted sample)
```

---

## 6. Core Logic Specifications

### 6.1 Quiet Hours & Cron Schedule
- Iran (`Asia/Tehran`) is permanently **UTC+03:30** (DST abolished in 2022).
- GitHub Actions cron: `30 4,6,8,10,12,14,16,18,20 * * *` → triggers at **08:00, 10:00, 12:00, 14:00, 16:00, 18:00, 20:00, 22:00, 00:00 Tehran time**.
- Python double-checks `now_tehran = datetime.now(ZoneInfo("Asia/Tehran"))`:
  - Quiet window supports wrap-around (`start <= end`: `start <= hour < end`; `start > end`: `hour >= start or hour < end`). Default: `1 <= hour < 8`.
  - If inside quiet hours (and `ignore_quiet_hours` is false), record a `quiet_hours` run entry in `data/status.json` and exit cleanly with code 0.
- At **08:00 AM**, if a destination's last post was before 01:00 AM (so `>= 4h` elapsed), it qualifies immediately to wake up the channel in the morning.

- Manual `workflow_dispatch` inputs *(Builder Call)*:
  - `dry_run` (boolean, default `false`): evaluate and commit telemetry without sending to Telegram.
  - `target_channel` (string, optional): restrict the run to a single destination `@username` (default empty = all enabled channels).
  - `ignore_inactivity` (boolean, default `false`): when `true`, bypasses the 4-hour silence threshold to force an immediate post on demand (otherwise `target_channel` still respects the 4-hour check).
  - `ignore_quiet_hours` (boolean, default `false`): allow manual runs during 01:00–08:00 Tehran time.

### 6.2 Private Invite Link Resolution (`دارکوب` via `$SECRET:SOURCE_DARKOOB`)
- Source `target` values starting with `$SECRET:` are resolved from environment variables (GitHub Actions Secrets in CI, or gitignored `.env` locally). The resolved invite hash is NEVER persisted to `state.json`, `status.json`, or stdout logs.
- Resolution order for private invite targets (`https://t.me/+<hash>` or `+<hash>`):
  1. Call `CheckChatInviteRequest(hash)`:
     - `ChatInviteAlready` → directly extract `.chat`.
     - `ChatInvite` → attempt `ImportChatInviteRequest(hash)` if `auto_join_invites` is enabled (default `true`); if join requires approval or fails, record a redacted warning (showing only `label`, never the hash) in `status.json` and skip that source without failing the channel.
  2. When Phase-1 own-source stripping runs on posts from a `$SECRET:` invite source, the resolved invite hash is automatically added to in-memory own-source patterns so the channel's own invite link is stripped cleanly before Stage B ad scoring (and never leaked!).

### 6.3 Album Handling, Media Types & Copy Rules *(Builder Call)*
- Messages sharing a non-null `grouped_id` within a source fetch window are grouped into a single logical `CandidatePost` (ordered by message ID ascending, taking the non-empty caption and entities from whichever item carries them).
- **Allowed media types** (configurable per channel via `allowed_media`, default `["text", "photo", "video", "gif", "album"]`):
  - Allowed by default: plain text, photos, standard videos, GIFs/animations, and photo/video albums.
  - Blocked globally by default: **voice notes**, **round video notes** (expose source admin voice/face), **polls**, **stickers**, **dice/games/contacts/locations/giveaways**, and **non-visual/executable/archive documents** (`.exe`, `.apk`, `.zip`, `.rar`, `.7z`, `.msi`, `.bat`, `.sh`, `.torrent`). Optional `"document_pdf"` can be enabled per channel (e.g., on `@Matin_Work`) in config/dashboard.
- Single-file / album downloads use a temporary directory (`tempfile.TemporaryDirectory`) and re-upload via `client.send_file(dest, files, caption=final_text, formatting_entities=final_entities)` — never `forward_messages`.
- Media size guard: skip posts whose total media size exceeds `max_media_mb` (default `45 MB`) to prevent GitHub Actions timeouts.
- For text-only posts, send via `client.send_message(dest, final_text, formatting_entities=final_entities, link_preview=False)`.

### 6.4 Two-Phase Entity-Safe Cleaning & Single-Footer Guarantee (`src/cleaner.py`) *(Builder Call)*
Formatting entities (`Bold`, `Italic`, `Code`, `Pre`, `Spoiler`, `Blockquote`, and non-Telegram `MessageEntityTextUrl` such as `github.com` / `arxiv.org` / `store.steampowered.com`) are preserved via a compact UTF-16 span-deletion helper that adjusts entity offsets/lengths whenever text spans are removed or truncated.

- **Phase 1 — Pre-Filter Own-Source Stripping (`strip_own_source_branding`):**
  Runs *before* Stage B Ad Scoring. Removes ONLY the current source channel's own `@username`, its own `t.me/<source>` or own invite link (resolved at runtime for secret-backed private channels like `دارکوب`), and its explicitly configured `aliases` (plus Telegram `MessageEntityTextUrl` pointing to that own source). All third-party `@handles`, other invite links, external URLs, and promo CTAs remain intact so Stage B accurately scores ads without rejecting 100% of normal posts from channels that sign their own posts.
- **Phase 2 — Post-Filter Final Clean & Footer Injection (`clean_and_attach_footer`):**
  Runs *after* a candidate passes all filters:
  1. Strip remaining `t.me/...` and `telegram.me/...` URLs and `MessageEntityTextUrl` entities pointing to Telegram (drop anchor text if it is a pure CTA/handle like `عضویت`/`کلیک کنید`, otherwise keep plain anchor text without the Telegram URL). Keep non-Telegram `MessageEntityTextUrl` links intact.
  2. Strip any occurrence of `@Destination` that might already appear in the text (guarantees zero duplication).
  3. Strip trailing generic signature lines (bottom 1–3 non-empty lines matching lone `@handles`, `🆔`, `📣`, `🔗`, `👇`, separator lines `━━━`/`───`/`•••`, or short lines containing `عضویت` / `کانال ما` / `منبع` / `اینستاگرام` / `پیج`).
  4. Collapse excess blank lines (`\n{3,}` → `\n\n`) and trim outer whitespace (keeping entity offsets synced).
  5. If cleaned text is empty AND post has no media → reject as empty after cleaning.
  6. Select next rotating footer for the destination channel.
  7. Enforce Telegram length limits (`1024` chars for media caption, `4096` chars for text): if `len(body) + 2 + len(footer) > limit`, cleanly truncate `body` on a word/sentence boundary with `…` (clipping any overlapping entities cleanly) so the footer is always preserved intact.
  8. Append `\n\n{footer}` (or just `{footer}` if media has no original caption).

### 6.5 Multi-Stage Advanced Filter Engine (`src/filters.py`)

Returns `FilterResult(accepted: bool, ad_score: int, reasons: list[str], category: str)`.

1. **Stage A — Structural, Media Type, Age & Dedup (Hard Reject):**
   - Service messages, disallowed media types (voice notes, video notes, polls, stickers, dice, contacts, locations, giveaways, executable/archive/disallowed documents), empty messages.
   - Forwarded messages (`msg.fwd_from is not None`) when `reject_forwarded` is true (default `true`).
   - Inline URL buttons (`reply_markup` containing URL/WebApp buttons).
   - Post older than `max_source_age_hours` (default `24h`).
   - Total media size > `max_media_mb` (default `45 MB`).
   - Duplicate source key `(source_key, msg_or_group_id)` in `state.json` OR duplicate content fingerprint (SHA-256 of normalized text stripped of handles/URLs/emojis/punctuation, or media signature) across **any** destination channel within the last 14 days. Note: cross-channel dedup handles `@ChizBergerz` and `@badgram` being shared by `@DigiPashm` and `@PersiTweet` without needing artificial format splits (both accept standard media from their sources; any format/media overrides remain configurable per channel via `allowed_media`).

2. **Stage B — Weighted Persian Ad / Promo Detector (runs on Phase-1 own-source-stripped text; default threshold `>= 50` → Reject):**
   - **Normalization for matching:** unify Arabic/Persian `ي→ی`, `ك→ک`, `ة→ه`, Persian/Arabic digits→Latin digits, remove ZWNJ/tatweel/diacritics for keyword matching.
   - **Hard-reject signals (+100 each):**
     - Private/other Telegram invite link (`t.me/+`, `t.me/joinchat/`).
     - Phone numbers (`09\d{9}`, `+98\d{10}`, `0\d{2}-?\d{7,8}`).
     - Explicit ad tags & promo markers: `#تبلیغ`, `#تبلیغات`, `#رپورتاژ`, `#اسپانسر`, `سفارش تبلیغ`, `تعرفه تبلیغ`, `رزرو تبلیغ`, `تبادل`, `تخفیف ویژه`, `کد تخفیف`, `کد معرف`, `لینک دعوت`, `لینک خرید`, `برای خرید`, `مشاوره رایگان`, `شماره تماس`, `کانال vip`, `سیگنال تضمینی`, `درآمد دلاری تضمینی`, `وام فوری`, `کازینو`, `شرط بندی`, `پیش بینی فوتبال`, `خرید vpn`, `فیلترشکن پرسرعت`, `کانفیگ رایگان`, `فروش ویژه`, `پشتیبانی ۲۴ ساعته`.
     - Referral/tracking URL params (`?ref=`, `?referral=`, `?invite=`, `?start=`, `utm_campaign=`).
   - **Weighted signals:**
     - Mention of another `@username` ≠ source channel: `+35` each (`+55` if username ends with `bot` or contains `admin`/`support`/`pv`/`shop`/`vpn`/`ads`/`order`/`sell`/`buy`).
     - External URLs: `+20` each (`+45` for shorteners `bit.ly`, `yun.ir`, `b2n.ir`, `zil.ink`, `t.ly` or social/shop promo domains `instagram.com`, `rubika.ir`, `eitaa.com`, `wa.me`, `digikala.com`, `basalam.com`). **Category exemptions:** `0` penalty for allowlisted tech/news/gaming domains (`github.com`, `huggingface.co`, `arxiv.org`, `openai.com`, `anthropic.com`, `blog.google`, `store.steampowered.com`, `ign.com`, `coindesk.com`, `cointelegraph.com`, plus user-configured `allowed_domains`).
     - Promo CTAs (`جوین شید`, `عضو شوید`, `عضو شید`, `کلیک کنید`, `همین الان`, `از دست ندید`, `ظرفیت محدود`, `فرصت محدود`, `فقط تا امشب`, `رایگان دریافت`, `ثبت نام کنید`, `لینک زیر`, `به ما بپیوندید`, `دایرکت`, `پی وی`, `پکیج`, `دوره جامع`, `ارزان ترین`, `تضمین`): `+25` each.
     - Commercial price patterns (`تومان`/`تومن`/`هزار تومان`/`میلیون تومان` or `٪ تخفیف`) when paired with a link or CTA: `+30`. (Non-promo crypto price news in `$`/USDT on `@CryptoNabze` is NOT penalized.)
     - High promo-emoji density (`👇👆🔗🎁💸🚨🔴✅💎🔥`: ≥ 6 occurrences or ≥ 3 downward arrows `👇`): `+20`.
     - Custom `extra_ad_keywords` from `config/channels.json`: `+50` each.

3. **Stage C — Time-of-Day & Weekday Sensitivity Filter (`Asia/Tehran`):**
   - **Morning greetings** (`صبح بخیر`, `صب بخیر`, `صبحتون بخیر`, `صبح همگی بخیر`, `صبح قشنگ`, `صبح زیبا`, `سلام صبح`, `good morning`, `اول صبح`): valid only **08:00–11:00** AND post age `<= 3h`. Otherwise reject (`ناهمخوانی زمان: سلام صبحگاهی`).
   - **Noon greetings** (`ظهر بخیر`, `ظهرتون بخیر`, `good afternoon`): valid only **11:30–14:30** AND post age `<= 3h`.
   - **Afternoon/Evening greetings** (`عصر بخیر`, `عصرتون بخیر`, `غروب بخیر`, `good evening`): valid only **15:00–19:00** AND post age `<= 3h`.
   - **Night greetings** (`شب بخیر`, `شبتون بخیر`, `شبتون آروم`, `شب خوش`, `شب همگی بخیر`, `good night`, `موقع خواب`): valid only **22:00–00:59** AND post age `<= 3h`.
   - **Weekday greetings** (`شنبه بخیر`, `یکشنبه بخیر`, ..., `جمعه بخیر`, `آدینه بخیر`, `اول هفته بخیر`, `آخر هفته بخیر`): must match current `Asia/Tehran` weekday (e.g., `جمعه`/`آدینه` only on Friday, `شنبه`/`اول هفته` only on Saturday, `پنجشنبه`/`آخر هفته` only on Thursday/Friday).
   - Optional `strict_greeting_reject` config flag (default `false`): when enabled, rejects all greeting posts regardless of time.

---

## 7. Repository & File Layout

```text
forwarder_emergency/
├── .github/
│   └── workflows/
│       └── emergency_forwarder.yml   # Cron (every 2h Tehran active) + workflow_dispatch + telemetry commit
├── config/
│   └── channels.json                 # Single source of truth for channels, sources, footers, filter & schedule rules
├── data/
│   ├── state.json                    # Dedup keys, content hashes, footer rotation, resolved invites
│   └── status.json                   # Telemetry snapshot for dashboard (capped history)
├── src/
│   ├── __init__.py
│   ├── config_schema.py              # Load/validate/save config/channels.json
│   ├── schedule.py                   # Asia/Tehran time, quiet hours, inactivity calculation
│   ├── filters.py                    # Structural, dedup, weighted Persian ad scorer, time/weekday filter
│   ├── cleaner.py                    # Strip source branding/links/signatures, single-@Dest footer injection
│   ├── telegram_client.py            # Telethon wrapper: invite resolution, album grouping, copy-send
│   └── runner.py                     # Main orchestration entry point (`python -m src.runner`)
├── dashboard/
│   └── index.html                    # Self-contained Persian RTL SPA (CSS + JS + SVG charts, zero CDN)
├── dashboard.py                      # Local HTTP server (127.0.0.1:8787) + git/gh API endpoints
├── start_dashboard.bat               # One-click Windows launcher (starts server & opens browser)
├── tests/
│   ├── test_schedule.py
│   ├── test_filters.py
│   ├── test_cleaner.py
│   ├── test_config_and_dashboard.py
├── requirements.txt                  # telethon, tzdata (minimal dependencies!)
├── .env.example                      # Optional local dry-run reference (never committed with real values)
├── .gitignore
└── README.md                         # Concise Persian setup & usage guide
```

---

## 8. Dashboard Design Details

- **Visual Style:** Clean dark slate/emerald Persian RTL dashboard (`dir="rtl"`), Tahoma/Vazirmatn-ready system typography, zero external CDN dependencies (works offline and reliably on Iranian internet), crisp status badges and inline SVG charts.
- **Top Bar:** Project title, live Tehran clock, Quiet Hours status pill, unsaved-changes indicator, and action buttons:
  - `بروزرسانی از گیت‌هاب (Pull)`
  - `ذخیره و ارسال به گیت‌هاب (Push)`
  - `اجرای دستی ربات` (modal/popover with `dry_run` checkbox, optional `target_channel` selector, `ignore_inactivity` checkbox to force posting even if <4h, and `ignore_quiet_hours` checkbox)
- **Navigation Tabs (4 clean views):**
  1. **نمای کلی (Overview):** KPI cards, 5 destination channel cards with inactivity progress bars (`X / 4 ساعت`), last post timestamp & origin (`دستی` vs `ربات`), recent run status, inline SVG trend/filter charts, and recent GitHub Actions run history.
  2. **مدیریت کانال‌ها (Channels & Sources CRUD):** Full list + Add New Destination button; expandable/selected channel editor for username, title, category, enabled toggle, custom inactivity hours, allowed media checkboxes, **Source Manager** (add/edit/toggle/remove `@handles` or invite links with Persian labels and optional `aliases` for own-source stripping), and **Footer Manager** (add/edit/remove rotating footers with live preview + duplicate `@Dest` validation).
  3. **بازرس پست‌ها و فیلتر (Posts & Filter Inspector):** Sub-tabs for **پست‌های ارسال‌شده**, **پست‌های ردشده** (filterable by channel & reason, showing Ad Score badge and exact Persian breakdown), and **تست‌گر زنده فیلتر** (paste any post text + pick destination & source channel + Tehran time → live verdict, score breakdown, and cleaned post preview).
  4. **تنظیمات سیستم (Settings):** Quiet hours, default inactivity hours, max source age, ad score threshold, `reject_forwarded`, `strict_greeting_reject`, custom extra ad keywords, and allowed news/tech domains.

---

## 9. Left to the Builder

- Exact HTML/CSS visual polish and inline SVG chart layout inside `dashboard/index.html`.
- Exact helper decomposition inside `src/telegram_client.py` and `src/runner.py`.
- Git commit conflict handling details in `dashboard.py` (e.g., stash/rebase error messaging if the user has uncommitted local edits).
- Running a safe **read-only dry-run** after creating the private repo and configuring GitHub Secrets via `gh secret set` to verify Telegram session connectivity, channel admin/read access, and دارکوب invite resolution before declaring done.
