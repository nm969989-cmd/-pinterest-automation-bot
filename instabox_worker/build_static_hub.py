"""
build_static_hub.py — Cloudflare Pages Static Anime Deals Hub Generator
========================================================================
Pulls live verified anime merch links & price drops from Render's
`GET /api/tracked_links` endpoint (paginating via `next_offset`) plus
optional AniList trending titles from `/data/anime_deals/trending_anime.json`,
and generates a fast, Obsidian Collector static site inside `site/`.

Design System: Google Stitch "Animanoizing Deals — Obsidian Collector"
  - Canvas: #09090b | Surfaces: #111114 / #16161b | Hairline: #27272a
  - Fonts: Space Grotesk (display) + Inter (UI & tabular-nums prices)
  - Accents: #6366f1 -> #8b5cf6 (CTA), #10b981 (Verified/Lowest 30d), #f59e0b/#f43f5e (Drops)

Output:
  site/styles.css          — Premium Obsidian Collector design system
  site/index.html          — Compact Hero + Featured Spotlight + Category Tabs + Grid
  site/deals/index.html    — Full searchable catalog with category tabs
  site/drops/index.html    — Verified >=15% price drops
  site/deals/<genre>.html  — 8 genre SEO landing pages
  site/sitemap.xml         — Search-engine sitemap (clean extensionless URLs)
  site/robots.txt          — Robots rules referencing sitemap.xml
  site/_headers            — Cloudflare Pages security & caching headers

Every CTA routes through Render's `/r/<code>` tracker so geo-routing
(Amazon US/IN, EarnKaro, GrabCash, Cuelinks, ExtraPe, AliExpress, Shopee,
Impact, Displate) and Telegram click/revenue reporting stay 100% intact.
Zero Adsterra / third-party banner ads.
"""

import datetime
import hashlib
import html as _html
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path
import requests

DEFAULT_BASE = "https://pinterest-automation-bot.onrender.com"
DEFAULT_SITE_BASE = "https://animanoizing.pages.dev"
TRENDING_PATH = os.environ.get("TRENDING_OUT_PATH", "/data/anime_deals/trending_anime.json")
USD_TO_INR_RATE = float(os.environ.get("USD_TO_INR_RATE", "93.70"))

GENRES = ("shonen", "isekai", "romance", "horror", "mecha", "sports", "fantasy", "general")
GENRE_KEYWORDS = {
    "shonen": ("naruto", "one piece", "luffy", "zoro", "bleach", "dragon ball", "goku", "vegeta", "demon slayer", "tanjiro", "nezuko", "jujutsu", "gojo", "sukuna", "my hero", "deku", "izuku", "midoriya", "attack on titan", "levi", "eren", "mikasa", "hunter x hunter", "black clover", "chainsaw man", "denji", "mob psycho", "gachiakuta"),
    "isekai": ("re:zero", "rem", "emilia", "overlord", "konosuba", "mushoku", "slime", "rimuru", "shield hero", "sword art", "sao", "no game", "eminence", "isekai"),
    "romance": ("horimiya", "kaguya", "toradora", "your name", "kimi no na wa", "rent a girlfriend", "my dress-up", "marin", "blue box", "violet evergarden", "quintessential", "fruit basket", "clannad", "silent voice"),
    "horror": ("tokyo ghoul", "kaneki", "parasyte", "death note", "ryuk", "junji ito", "berserk", "guts", "hellsing", "promised neverland", "dorohedoro"),
    "mecha": ("evangelion", "eva", "asuka", "gundam", "code geass", "lelouch", "gurren lagann", "darling in the franxx", "zero two", "86", "knightmare"),
    "sports": ("haikyuu", "hinata", "blue lock", "isagi", "kuroko", "slam dunk", "hajime no ippo", "yuri on ice"),
    "fantasy": ("frieren", "freeren", "apothecary", "maomao", "fullmetal", "edward elric", "fairy tail", "seven deadly", "made in abyss", "steins gate", "spice and wolf", "solo leveling", "jinwoo"),
}

SERIES_PATTERNS = (
    ("re:zero", "Re:Zero"),
    ("jujutsu kaisen", "Jujutsu Kaisen"),
    ("attack on titan", "Attack on Titan"),
    ("levi ackerman", "Attack on Titan"),
    ("one piece", "One Piece"),
    ("luffy", "One Piece"),
    ("zoro", "One Piece"),
    ("naruto", "Naruto"),
    ("demon slayer", "Demon Slayer"),
    ("tanjiro", "Demon Slayer"),
    ("nezuko", "Demon Slayer"),
    ("my hero academia", "My Hero Academia"),
    ("izuku midoriya", "My Hero Academia"),
    ("deku", "My Hero Academia"),
    ("frieren", "Frieren"),
    ("freeren", "Frieren"),
    ("gachiakuta", "Gachiakuta"),
    ("chainsaw man", "Chainsaw Man"),
    ("dragon ball", "Dragon Ball"),
    ("goku", "Dragon Ball"),
    ("bleach", "Bleach"),
    ("berserk", "Berserk"),
    ("evangelion", "Evangelion"),
    ("gundam", "Gundam"),
    ("haikyuu", "Haikyuu"),
    ("blue lock", "Blue Lock"),
    ("solo leveling", "Solo Leveling"),
    ("black clover", "Black Clover"),
    ("apothecary", "Apothecary Diaries"),
    ("spy x family", "Spy x Family"),
    ("tokyo ghoul", "Tokyo Ghoul"),
    ("death note", "Death Note"),
    ("hunter x hunter", "Hunter x Hunter"),
    ("fullmetal", "Fullmetal Alchemist"),
    ("gojo", "Jujutsu Kaisen"),
    ("sukuna", "Jujutsu Kaisen"),
)

CATEGORY_KEYWORDS = {
    "hoodies": ("hoodie", "sweatshirt", "pullover", "zip-up", "zip up", "jacket", "jersey", "beanie"),
    "dresses": ("dress", "skirt", "cosplay", "costume", "kimono", "yukata", "oversized tee", "t-shirt", "shirt", "tee", "top", "outfit", "apparel"),
    "keychains": ("keychain", "keyring", "key ring", "lanyard", "acrylic charm", "charm", "pendant", "necklace", "badge", "pin "),
    "wall-stickers": ("sticker", "decal", "vinyl", "collage", "wall sticker", "laptop sticker", "bumper", "pack of"),
    "wall-paint": ("painting", "canvas", "framed", "wall art", "poster", "tapestry", "scroll", "print", "displate", "wallpaper", "frame", "art ", "lockscreen", "oled"),
    "desk-setup": ("mouse pad", "mousepad", "desk mat", "lamp", "night light", "led light", "rgb", "acrylic stand", "standee", "desk setup", "bobblehead", "phone case"),
    "manga": ("manga", "box set", "light novel", "comic", "book", "artbook", "volume", "band 1"),
    "figures": ("figure", "statue", "figma", "nendoroid", "pvc", "scale", "blind box", "plush", "funko", "collectible", "toy", "controller"),
}

LOW_QUALITY_SUBSTRINGS = (
    "anime product",
    "do you enjoy reading this channel",
    "free aesthetic art",
    "join our telegram",
    "subscribe for more",
)

CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "CAD": "CA$", "JPY": "¥",
}

CATEGORY_ICONS = {
    "hoodies": ("🧥", "Hoodies"),
    "dresses": ("👗", "Dresses & Tees"),
    "keychains": ("🔑", "Keychains"),
    "wall-stickers": ("✨", "Wall Stickers"),
    "wall-paint": ("🎨", "Wall Paint"),
    "desk-setup": ("🖥️", "Desk Setup"),
    "manga": ("📚", "Manga"),
    "figures": ("🗿", "Figure"),
    "collector": ("🏆", "Collector"),
}

LANDING_CATEGORIES = (
    ("hoodies", "Hoodies", "Oversized fleece & graphic hoodies"),
    ("dresses", "Dresses & Tees", "Anime dresses, cosplay & oversized tees"),
    ("keychains", "Keychains", "Acrylic charms, metal rings & bags"),
    ("wall-paint", "Wall Paint & Canvas", "Framed art, canvas & scrolls"),
    ("wall-stickers", "Wall Stickers", "Vinyl decals & room collage packs"),
    ("desk-setup", "Desk Setup", "XL desk mats, LED lamps & stands"),
)

MAX_HOME_INR = 2500.0
_FALLBACK_EXCLUDED_LEGACY_CODES = {"dp_B0FPJ1YNDR", "dp_B0GPNQ2D7C", "dp_B0C86793PS", "dp_B0FFSJPWT8"}
try:
    _repo_root_for_policy = str(Path(__file__).resolve().parent.parent)
    if _repo_root_for_policy not in sys.path:
        sys.path.insert(0, _repo_root_for_policy)
    from catalog_policy import EXCLUDED_LEGACY_CODES as _POLICY_EXCLUDED_CODES
    EXCLUDED_LEGACY_CODES = set(_POLICY_EXCLUDED_CODES)
except Exception:
    EXCLUDED_LEGACY_CODES = set(_FALLBACK_EXCLUDED_LEGACY_CODES)

SERIES_CANON_MAP = {
    "attack on titan": "Attack on Titan",
    "jujutsu kaisen": "Jujutsu Kaisen",
    "one piece": "One Piece",
    "demon slayer": "Demon Slayer",
    "my hero academia": "My Hero Academia",
    "dragon ball": "Dragon Ball",
    "death note": "Death Note",
    "solo leveling": "Solo Leveling",
    "tokyo ghoul": "Tokyo Ghoul",
    "chainsaw man": "Chainsaw Man",
    "hunter x hunter": "Hunter x Hunter",
    "black clover": "Black Clover",
    "blue lock": "Blue Lock",
    "spy x family": "Spy x Family",
    "fullmetal alchemist": "Fullmetal Alchemist",
    "re:zero": "Re:Zero",
    "apothecary diaries": "Apothecary Diaries",
    "naruto": "Naruto",
    "bleach": "Bleach",
    "berserk": "Berserk",
    "frieren": "Frieren",
    "evangelion": "Evangelion",
    "gundam": "Gundam",
    "haikyuu": "Haikyuu",
    "gachiakuta": "Gachiakuta",
}

# Pass 31: Removed ~1,638 lines of stale inline STYLES_CSS / INTERACTIVE_JS fallbacks.
# site/styles.css and site/app.js are the single source of truth on disk.

CF_HEADERS = """/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  X-Frame-Options: SAMEORIGIN
  Permissions-Policy: camera=(), microphone=(), geolocation=()
  Strict-Transport-Security: max-age=31536000; includeSubDomains
  Content-Security-Policy: default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'self'; script-src 'self' 'unsafe-inline' https://static.cloudflareinsights.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: https://m.media-amazon.com https://res.cloudinary.com https://ik.imagekit.io https://i.ibb.co https://freeimage.host https://static.wixstatic.com https://figuya-media.com https://hachimonjiya.com; connect-src 'self' https://cloudflareinsights.com https://pinterest-automation-bot.onrender.com; form-action 'self' https://wa.me;
/
  Cache-Control: public, max-age=300
/deals/*
  Cache-Control: public, max-age=300
/gallery/
  Cache-Control: public, max-age=300
/drops/
  Cache-Control: public, max-age=300
/privacy/
  Cache-Control: public, max-age=300
/*.html
  Cache-Control: public, max-age=300
/styles.css
  Cache-Control: public, max-age=86400
/app.js
  Cache-Control: public, max-age=86400
/sw.js
  Cache-Control: no-cache
/sitemap.xml
  Cache-Control: public, max-age=3600
"""


def _is_low_quality_item(item: dict) -> bool:
    title = str(item.get("title") or "").strip().lower()
    if not title or len(title) < 6:
        return True
    return any(bad in title for bad in LOW_QUALITY_SUBSTRINGS)


def _infer_series_name(anime: str, title: str) -> str:
    clean_anime = (anime or "").strip()
    if clean_anime and clean_anime.lower() not in ("anime", "general", "unknown", "none"):
        return clean_anime
    low = f"{clean_anime} {title}".lower()
    for needle, label in SERIES_PATTERNS:
        if needle in low:
            return label
    return "Curated"


def _shorten_chip(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = s.split(":", 1)[0].strip()
    s = re.sub(r"\s+(Season|Part|Cour)\s+\d+.*$", "", s, flags=re.IGNORECASE).strip()
    words = s.split()
    if len(words) > 3:
        s = " ".join(words[:3])
    return s.title() if s.isupper() and len(s) > 4 else s


def _classify_category(title: str) -> str:
    low = f" {(title or '').lower()} "
    for cat, kws in CATEGORY_KEYWORDS.items():
        if any(k in low for k in kws):
            return cat
    return "figures"


def _classify_genre(anime: str, title: str) -> str:
    text = f"{anime} {title}".lower()
    for genre, kws in GENRE_KEYWORDS.items():
        if any(k in text for k in kws):
            return genre
    return "general"


def _fetch_tracked_links(links_url: str, sync_token: str, max_pages: int = 8) -> list[dict]:
    items: list[dict] = []
    seen_codes: set[str] = set()
    offset = 0
    headers = {
        "Authorization": f"Bearer {sync_token}",
        "X-Sync-Token": sync_token,
        "Accept": "application/json",
    }
    for _ in range(max_pages):
        sep = "&" if "?" in links_url else "?"
        url = f"{links_url}{sep}limit=50&offset={offset}"
        r = requests.get(url, headers=headers, timeout=20)
        if not r.ok:
            break
        try:
            body = r.json()
        except ValueError:
            break
        batch = body.get("links") or body.get("items") or []
        if not isinstance(batch, list) or not batch:
            break
        for row in batch:
            if not isinstance(row, dict):
                continue
            code = str(row.get("code") or "").strip()
            target = str(row.get("target_url") or "").strip()
            if not code or code in seen_codes or not target.startswith(("http://", "https://")):
                continue
            seen_codes.add(code)
            items.append(row)
        nxt = body.get("next_offset")
        if nxt is None or int(nxt) <= offset:
            break
        offset = int(nxt)
    return items


def _load_trending() -> list[str]:
    p = Path(TRENDING_PATH)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        out: list[str] = []
        seen: set[str] = set()
        for x in data:
            raw = str(x.get("title") if isinstance(x, dict) else x).strip()
            short = _shorten_chip(raw)
            key = short.lower()
            if short and key not in seen:
                seen.add(key)
                out.append(short)
            if len(out) >= 8:
                break
        return out
    except Exception:
        return []


def _format_price(item: dict) -> str:
    raw = item.get("last_price")
    if raw is None:
        return ""
    try:
        num = float(raw)
        if num <= 0:
            return ""
    except (TypeError, ValueError):
        return ""
    cur = str(item.get("price_currency") or "USD").strip().upper()
    sym = CURRENCY_SYMBOLS.get(cur, f"{cur} ")
    return f"{sym}{num:,.2f}"


def _badge_html(item: dict) -> tuple[str, bool]:
    if item.get("in_stock") is False or not item.get("last_price"):
        return '<span class="badge badge-live">Check Live Price</span>', False
    is_drop = bool(item.get("is_price_drop"))
    is_low = bool(item.get("is_lowest_30d"))
    try:
        drop_pct = int(round(float(item.get("drop_pct") or 0)))
    except (TypeError, ValueError):
        drop_pct = 0
    if drop_pct < 15:
        try:
            mrp = float(item.get("mrp") or item.get("prev_price") or 0)
            price = float(item.get("last_price") or 0)
            if mrp > price > 0:
                drop_pct = int(round(((mrp - price) / mrp) * 100.0))
        except (TypeError, ValueError):
            pass
    if is_low and drop_pct >= 15:
        return f'<span class="badge badge-low">Lowest 30d -{drop_pct}%</span>', True
    if drop_pct >= 15:
        return f'<span class="badge badge-drop">-{drop_pct}% Off</span>', True
    if is_drop:
        return '<span class="badge badge-drop">Price Drop</span>', True
    micro = _extract_micro_badge(str(item.get("title") or ""))
    return f'<span class="badge badge-micro">{_html.escape(micro)}</span>', False


def _extract_micro_badge(title: str) -> str:
    low = (title or "").lower()
    checks = (
        ("100% cotton", "100% Cotton"),
        ("300 gsm", "300 GSM"),
        ("360°", "360° Spin"),
        ("360 ", "360° Spin"),
        ("50-piece", "50-Pc Pack"),
        ("50 piece", "50-Pc Pack"),
        ("4-pc", "4-Pc Set"),
        ("4 piece", "4-Pc Set"),
        ("3-panel", "Split Art"),
        ("split wall", "Split Art"),
        ("metal", "Metal Alloy"),
        ("alloy", "Metal Alloy"),
        ("steel", "Metal Alloy"),
        ("framed", "Framed Art"),
        ("vinyl", "Vinyl Decal"),
        ("oversized", "Oversized Fit"),
        ("rgb", "RGB LED"),
        ("desk mat", "XL Desk Mat"),
        ("mouse pad", "XL Desk Mat"),
        ("mousepad", "XL Desk Mat"),
        ("waterproof", "Waterproof"),
        ("non-slip", "Non-Slip"),
        ("acrylic stand", "Acrylic Stand"),
        ("usb", "USB Powered"),
        ("double-sided", "Double-Sided"),
    )
    for needle, label in checks:
        if needle in low:
            return label
    return "Curated Pick"


_GALLERY_SOURCE_LABELS = {
    "imagekit cdn": "Wallpaper",
    "imgbb cdn": "High-Res Mirror",
    "cloudinary cdn": "Original Art",
    "freeimage": "High-Res Mirror",
    "wallhaven": "Wallpaper",
    "mastodon": "Artist Post",
    "deviantart": "Original Art",
    "bluesky": "Artist Post",
    "pixelfed": "Artist Post",
    "image cdn": "Wallpaper",
}


def _clean_source_label(raw: str) -> str:
    key = (raw or "").strip().lower()
    if key in _GALLERY_SOURCE_LABELS:
        return _GALLERY_SOURCE_LABELS[key]
    return (raw or "Wallpaper").strip()[:32]


def _write_cf_redirect_function(repo_root: Path, items: list[dict]) -> bool:
    """Sync ROUTES block inside functions/r/[code].js when file exists."""
    fn_path = repo_root / "functions" / "r" / "[code].js"
    if not fn_path.exists():
        return False
    try:
        src = fn_path.read_text(encoding="utf-8")
        if "// ROUTES_START" not in src or "// ROUTES_END" not in src:
            return False
        lines = ["// ROUTES_START", "const ROUTES = {"]
        seen: set[str] = set()
        for it in items:
            code = str(it.get("code") or "").strip()
            target = str(it.get("target_url") or "").strip()
            if not code or code in seen or not target.startswith(("http://", "https://")):
                continue
            if code in EXCLUDED_LEGACY_CODES:
                continue
            seen.add(code)
            merchant = "amazon_in" if "amazon.in" in target.lower() else "amazon_us"
            lines.append(f'  {json.dumps(code)}: {{ url: {json.dumps(target)}, m: {json.dumps(merchant)} }},')
        lines.append("};")
        lines.append("// ROUTES_END")
        block = "\n".join(lines)
        updated = re.sub(r"// ROUTES_START.*?// ROUTES_END", block, src, flags=re.DOTALL)
        if updated != src:
            fn_path.write_text(updated, encoding="utf-8")
        return True
    except Exception:
        return False


def _effective_inr_price(item: dict) -> float:
    raw = item.get("last_price")
    if raw is None:
        return 0.0
    try:
        num = float(raw)
        if num <= 0:
            return 0.0
    except (TypeError, ValueError):
        return 0.0
    cur = str(item.get("price_currency") or "USD").strip().upper()
    if cur == "INR":
        return num
    if cur == "USD":
        return num * USD_TO_INR_RATE
    return num * USD_TO_INR_RATE


def _is_safe_public_img(url: str) -> bool:
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        return False
    low = u.lower()
    return not any(bad in low for bad in ("api.telegram.org", "localhost", "127.0.0.1"))


def _clean_gallery_sources(sources) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    if not isinstance(sources, list):
        return out
    for s in sources:
        if not isinstance(s, dict):
            continue
        url = str(s.get("url") or "").strip()
        if not _is_safe_public_img(url) or url in seen:
            continue
        seen.add(url)
        label = _clean_source_label(str(s.get("label") or "Wallpaper"))
        out.append({"label": label, "url": url})
    return out


def _normalize_series_label(raw: str) -> str:
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if not s:
        return "Anime"
    low = s.lower()
    if low in SERIES_CANON_MAP:
        return SERIES_CANON_MAP[low]
    return re.sub(r"\bOn\b", "on", s.title()) if s.islower() or " On " in s else s


def _normalize_gallery_title(raw: str) -> str:
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if not s or s in ("...", "…", "-", "—"):
        return "Anime Aesthetic Art"
    return s[:140]


def _extract_real_mrp(item: dict) -> tuple[float, float, int]:
    """Return (price, mrp, save_pct) strictly when real mrp/prev_price > last_price > 0."""
    try:
        price = float(item.get("last_price") or 0)
    except (TypeError, ValueError):
        price = 0.0
    try:
        mrp = float(item.get("mrp") or item.get("prev_price") or 0)
    except (TypeError, ValueError):
        mrp = 0.0
    if price > 0 and mrp > price:
        pct = int(round(((mrp - price) / mrp) * 100.0))
        return price, mrp, pct
    return price, 0.0, 0


def _price_block_html(item: dict, price_str: str, price_num: str, price_cur: str, spotlight: bool = False) -> tuple[str, str, str, int]:
    """Return (price_html, mrp_attr, save_inr_attr, save_pct)."""
    if not (price_str and price_num):
        return '<span class="price-live">Live Price</span>', "", "0", 0
    price_val, mrp_val, save_pct = _extract_real_mrp(item)
    cur_up = (price_cur or "USD").strip().upper()
    style_attr = ' style="font-size:1.1rem;"' if spotlight else ""
    main_span = f'<span class="price"{style_attr} data-price-num="{price_num}" data-price-cur="{cur_up}">{price_str}</span>'
    if mrp_val > price_val > 0:
        sym = CURRENCY_SYMBOLS.get(cur_up, f"{cur_up} ")
        mrp_fmt = f"{sym}{int(round(mrp_val)):,}" if cur_up == "INR" else f"{sym}{mrp_val:,.2f}"
        save_diff = mrp_val - price_val
        save_inr = save_diff if cur_up == "INR" else save_diff * USD_TO_INR_RATE
        save_fmt = f"{sym}{int(round(save_diff)):,}" if cur_up == "INR" else f"{sym}{save_diff:,.2f}"
        mrp_span = f'<span class="price-mrp" data-mrp-num="{mrp_val:.2f}" data-price-cur="{cur_up}">MRP {mrp_fmt}</span>'
        save_span = (
            f'<span class="save-pill" data-save-mrp="{mrp_val:.2f}" data-save-price="{price_val:.2f}" '
            f'data-price-cur="{cur_up}" data-save-pct="{save_pct}">Save {save_fmt}</span>'
        )
        return f'<div class="price-row">{main_span}{mrp_span}{save_span}</div>', f"{mrp_val:.2f}", f"{save_inr:.0f}", save_pct
    return main_span, "", "0", 0


def _fetch_public_gallery(render_base: str, fallback_items: list[dict], site_dir: Path, limit: int = 60) -> list[dict]:
    """Fetch public 4K gallery items from Render, falling back to snapshot or tracked_links."""
    url = f"{render_base}/api/public_gallery?limit={max(1, min(limit, 60))}"
    raw_list: list[dict] = []
    try:
        r = requests.get(url, headers={"Accept": "application/json"}, timeout=15)
        if r.ok:
            body = r.json()
            if isinstance(body, dict) and isinstance(body.get("items"), list):
                raw_list = body["items"]
    except Exception:
        raw_list = []

    if not raw_list:
        snap = site_dir / "gallery_snapshot.json"
        if snap.exists():
            try:
                data = json.loads(snap.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("items"), list):
                    raw_list = data["items"]
                elif isinstance(data, list):
                    raw_list = data
            except Exception:
                raw_list = []

    out: list[dict] = []
    seen_urls: set[str] = set()
    for row in raw_list:
        if not isinstance(row, dict):
            continue
        img_url = str(row.get("image_url") or "").strip()
        if not _is_safe_public_img(img_url) or "m.media-amazon.com" in img_url.lower():
            continue
        code_hint = str(row.get("code") or "").strip()
        if code_hint in EXCLUDED_LEGACY_CODES:
            continue
        merch_raw = str(row.get("merch_url") or "").strip()
        if any(f"/r/{bad}" in merch_raw for bad in EXCLUDED_LEGACY_CODES):
            merch_raw = ""
        sources = _clean_gallery_sources(row.get("sources"))
        raw_src_labels = [str(s.get("label") or "").strip().lower() for s in (row.get("sources") or []) if isinstance(s, dict)]
        if raw_src_labels and all(lbl == "product page" for lbl in raw_src_labels):
            continue
        norm = img_url.rstrip("/")
        if norm in seen_urls:
            continue
        seen_urls.add(norm)
        title = _normalize_gallery_title(str(row.get("title") or ""))
        anime = _normalize_series_label(_infer_series_name(str(row.get("anime_name") or ""), title))
        art_id = str(row.get("id") or hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12])
        merch = merch_raw if (merch_raw and _is_safe_public_img(merch_raw)) else ""
        out.append({
            "id": art_id,
            "title": title,
            "anime_name": anime,
            "image_url": img_url,
            "sources": sources,
            "merch_url": merch,
            "posted_at": str(row.get("posted_at") or "").strip(),
        })
        if len(out) >= limit:
            return out

    # Final fallback: unique artwork URLs from tracked_links / catalog items
    if not out:
        for item in fallback_items:
            if not isinstance(item, dict):
                continue
            img_url = str(item.get("image_url") or "").strip()
            if not _is_safe_public_img(img_url):
                continue
            code = str(item.get("code") or "").strip()
            if code in EXCLUDED_LEGACY_CODES:
                continue
            norm = img_url.rstrip("/")
            if norm in seen_urls:
                continue
            seen_urls.add(norm)
            title = _normalize_gallery_title(str(item.get("title") or ""))
            anime = _normalize_series_label(_infer_series_name(str(item.get("anime_name") or item.get("anime") or ""), title))
            merch_url = f"{render_base}/r/{urllib.parse.quote(code, safe='')}" if code else ""
            out.append({
                "id": hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12],
                "title": title,
                "anime_name": anime,
                "image_url": img_url,
                "sources": [{"label": "Product Page", "url": merch_url}] if merch_url else [],
                "merch_url": merch_url,
                "posted_at": "",
            })
            if len(out) >= limit:
                break
    return out


def _render_gallery_tile(art: dict, eager: bool = False) -> str:
    art_id = _html.escape(str(art.get("id") or ""), quote=True)
    title = _html.escape(_normalize_gallery_title(str(art.get("title") or "")), quote=True)
    series = _html.escape(_normalize_series_label(str(art.get("anime_name") or "Anime")), quote=True)
    img = _html.escape(str(art.get("image_url") or ""), quote=True)
    merch = _html.escape(str(art.get("merch_url") or ""), quote=True)
    sources = art.get("sources") if isinstance(art.get("sources"), list) else []
    badge_label = _html.escape(str(sources[0].get("label") or "4K Art") if sources else "4K Art", quote=True)
    sources_json = _html.escape(json.dumps(sources, ensure_ascii=False), quote=True)
    loading_attr = "eager" if eager else "lazy"
    return (
        f'<button type="button" class="gallery-tile" data-art-id="{art_id}" '
        f'data-art-title="{title}" data-art-series="{series}" '
        f'data-art-img="{img}" data-art-merch="{merch}" data-art-sources="{sources_json}">'
        f'<img src="{img}" alt="{title}" loading="{loading_attr}" decoding="async">'
        f'<span class="gallery-badge">{badge_label}</span>'
        f'<span class="gallery-saved-dot" aria-hidden="true">♥</span>'
        f'<span class="gallery-overlay">'
        f'<span class="gallery-series">{series}</span>'
        f'<span class="gallery-title">{title}</span>'
        f'</span></button>'
    )


def _build_gallery_jsonld(site_base: str, gallery_items: list[dict]) -> str:
    objs = []
    for art in gallery_items[:24]:
        img = str(art.get("image_url") or "").strip()
        if not img:
            continue
        objs.append({
            "@type": "ImageObject",
            "name": str(art.get("title") or "4K Anime Artwork")[:120],
            "contentUrl": img,
            "thumbnailUrl": img,
            "caption": f"{art.get('anime_name') or 'Anime'} — {art.get('title') or 'Artwork'}"[:140],
        })
    graph = {
        "@context": "https://schema.org",
        "@type": "ImageGallery",
        "name": "Animanoizing 4K Anime Gallery & Collected Images",
        "url": f"{site_base}/gallery/",
        "image": objs,
    }
    raw_json = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json">{raw_json}</script>'


def _is_amazon_cutout(img_url: str) -> bool:
    """Amazon product photos typically have pure #FFFFFF backgrounds."""
    return "m.media-amazon.com" in (img_url or "").lower()


def _monogram_html(series: str, cat: str, hidden: bool = False) -> str:
    icon, label = CATEGORY_ICONS.get(cat, ("🎌", "Collectible"))
    style = ' style="display:none;"' if hidden else ""
    safe_series = _html.escape(series or "Animanoizing", quote=True)
    return (
        f'<div class="thumb-monogram"{style}>'
        f'<span class="monogram-icon">{icon}</span>'
        f'<span class="monogram-series">{safe_series}</span>'
        f'<span class="monogram-cat">{_html.escape(label)}</span>'
        f'</div>'
    )


def _render_card(item: dict, render_base: str, nav_prefix: str = "", site_base: str = "") -> str:
    code = str(item.get("code") or "").strip()
    enc_code = urllib.parse.quote(code, safe="")
    href = f"{nav_prefix}r/{enc_code}"
    target_url = str(item.get("target_url") or "").lower()
    cur_hint = str(item.get("price_currency") or "INR").strip().upper()
    is_in = ("amazon.in" in target_url) or (cur_hint == "INR" and "amazon.com" not in target_url)
    in_stock = item.get("in_stock") is not False and bool(item.get("last_price"))
    raw_anime = str(item.get("anime_name") or item.get("anime") or "Anime").strip()
    title = str(item.get("title") or "Curated Anime Collectible").strip()
    anime = _infer_series_name(raw_anime, title)
    img = str(item.get("image_url") or "").strip()
    badge, is_drop_flag = _badge_html(item)
    cat = str(item.get("category") or "").strip().lower() or _classify_category(title)
    if cat not in CATEGORY_ICONS:
        cat = _classify_category(title)
    genre = _classify_genre(anime, title)
    has_img = img.startswith(("http://", "https://"))
    is_studio = has_img and _is_amazon_cutout(img)
    inr_val = _effective_inr_price(item)
    inr_attr = f"{inr_val:.0f}" if inr_val > 0 else "0"
    try:
        drop_pct_val = int(round(float(item.get("drop_pct") or 0)))
    except (TypeError, ValueError):
        drop_pct_val = 0
    if drop_pct_val <= 0:
        try:
            _mrp = float(item.get("mrp") or item.get("prev_price") or 0)
            _prc = float(item.get("last_price") or 0)
            if _mrp > _prc > 0:
                drop_pct_val = int(round(((_mrp - _prc) / _mrp) * 100.0))
        except (TypeError, ValueError):
            pass
    safe_code = _html.escape(code, quote=True)

    safe_anime = _html.escape(anime, quote=True)
    safe_title = _html.escape(title, quote=True)
    safe_href = _html.escape(href, quote=True)
    safe_img = _html.escape(img if has_img else "", quote=True)
    raw_price = item.get("last_price")
    price_num = ""
    try:
        p_val = float(raw_price) if raw_price is not None else 0.0
        if p_val > 0:
            price_num = f"{p_val:.2f}"
    except (TypeError, ValueError):
        price_num = ""
    price_cur = _html.escape(cur_hint, quote=True)
    price_str = _html.escape(_format_price(item), quote=True)
    price_html, mrp_attr, save_inr_attr, save_pct_val = _price_block_html(item, price_str, price_num, price_cur, spotlight=False)
    if save_pct_val > drop_pct_val:
        drop_pct_val = save_pct_val
    search_blob = _html.escape(f"{anime} {title} {genre} {cat}".lower(), quote=True)

    thumb_cls = "thumb thumb-studio" if is_studio else "thumb thumb-dark"
    if safe_img:
        img_el = (
            f'<img src="{safe_img}" alt="{safe_title}" loading="lazy" decoding="async">'
            + _monogram_html(anime, cat, hidden=True)
        )
        thumb_inner = f'<div class="thumb-pedestal">{img_el}</div>' if is_studio else img_el
    else:
        thumb_inner = _monogram_html(anime, cat, hidden=False)

    if in_stock:
        cta_label = "Buy on Amazon India →" if is_in else "Buy on Amazon →"
    else:
        cta_label = "View Price on Amazon India →" if is_in else "View on Amazon →"
    fk_url = str(item.get("earnkaro_url") or "").strip()
    gc_url = str(item.get("grabcash_url") or "").strip()
    s_base_card = (site_base or DEFAULT_SITE_BASE).strip().rstrip("/")
    wa_text = urllib.parse.quote(f"{title} — {s_base_card}/r/{code}", safe="")
    resolved_fk = fk_url if fk_url.startswith(("http://", "https://")) else ("https://fktr.in/9VWVvVb" if cat in ("hoodies", "dresses") else "")
    resolved_gc = gc_url if gc_url.startswith(("http://", "https://")) else ("https://grbcsh.in/f3louxs" if cat == "dresses" else "")
    partner_parts = []
    if resolved_fk:
        fk_label = "Flipkart ↗" if resolved_gc else "Also check Flipkart / Fashion →"
        partner_parts.append(f'<a class="ek-link" href="{_html.escape(resolved_fk, quote=True)}" target="_blank" rel="sponsored noopener noreferrer">{fk_label}</a>')
    if resolved_gc:
        partner_parts.append(f'<a class="gc-link" href="{_html.escape(resolved_gc, quote=True)}" target="_blank" rel="sponsored noopener noreferrer">AJIO Tees ↗</a>')
    ek_html = f'<div class="partner-links">{"".join(partner_parts)}</div>' if partner_parts else ""
    stores_list = ["amazon"]
    if resolved_fk:
        stores_list.append("flipkart")
    if resolved_gc:
        stores_list.append("ajio")
    stores_attr = ",".join(stores_list)
    fk_html = ""
    wa_btn = f'<a class="wa-btn" href="https://wa.me/?text={wa_text}" target="_blank" rel="noopener noreferrer" aria-label="Share on WhatsApp" title="Share on WhatsApp">↗</a>'
    fact_badge = _extract_micro_badge(title)
    fact_html = (
        f'<span class="fact-pill">{_html.escape(fact_badge)}</span>'
        if fact_badge and fact_badge != "Curated Pick" else ""
    )
    rating_html = ""
    try:
        r_val = float(item.get("rating") or 0)
        rc_val = int(item.get("rating_count") or 0)
        if r_val > 0:
            r_cnt = f" ({rc_val})" if rc_val > 0 else ""
            rating_html = f'<span class="rating-pill">★ {r_val:.1f}{r_cnt}</span>'
    except (TypeError, ValueError):
        pass
    pills_row = f'<div class="meta-pills">{fact_html}{rating_html}</div>' if (fact_html or rating_html) else ""

    return (
        f'<article class="card" data-code="{safe_code}" data-search="{search_blob}" data-cat="{cat}" data-stores="{stores_attr}" '
        f'data-drop="{"1" if is_drop_flag else "0"}" data-drop-pct="{drop_pct_val}" data-in-stock="{"1" if in_stock else "0"}" data-series="{safe_anime}" '
        f'data-title="{safe_title}" data-price="{price_str}" data-price-num="{price_num}" '
        f'data-price-cur="{price_cur}" data-price-inr="{inr_attr}" data-mrp="{mrp_attr}" '
        f'data-save-inr="{save_inr_attr}" data-img="{safe_img}" '
        f'data-studio="{"1" if is_studio else "0"}" data-href="{safe_href}">'
        f'<div class="thumb-wrap">'
        f'<a class="{thumb_cls}" href="{safe_href}" rel="sponsored noopener" target="_blank">{thumb_inner}{badge}</a>'
        f'<button type="button" class="wish-btn js-wish" data-code="{safe_code}" aria-label="Save deal" aria-pressed="false">♡</button>'
        f'</div>'
        f'<div class="card-body">'
        f'<div class="card-meta"><span class="anime-tag">{safe_anime}</span>{price_html}</div>'
        f'<h3 class="card-title">{safe_title}</h3>'
        f'{pills_row}'
        f'{fk_html}'
        f'<div class="card-actions">'
        f'<button type="button" class="btn-ghost js-quick-view">Quick View</button>'
        f'<a class="cta" href="{safe_href}" rel="sponsored noopener" target="_blank">{cta_label}</a>'
        f'{ek_html}'
        f'{wa_btn}'
        f'</div></div></article>'
    )


def _render_spotlight(item: dict, render_base: str, nav_prefix: str = "") -> str:
    code = str(item.get("code") or "").strip()
    href = f"{nav_prefix}r/{urllib.parse.quote(code, safe='')}"
    raw_anime = str(item.get("anime_name") or item.get("anime") or "Anime").strip()
    title = str(item.get("title") or "Curated Anime Collectible").strip()
    anime = _infer_series_name(raw_anime, title)
    img = str(item.get("image_url") or "").strip()
    badge, _ = _badge_html(item)
    cat = _classify_category(title)
    has_img = img.startswith(("http://", "https://"))
    is_studio = has_img and _is_amazon_cutout(img)
    raw_price = item.get("last_price")
    price_num = ""
    try:
        p_val = float(raw_price) if raw_price is not None else 0.0
        if p_val > 0:
            price_num = f"{p_val:.2f}"
    except (TypeError, ValueError):
        price_num = ""
    price_cur = _html.escape(str(item.get("price_currency") or "INR").strip().upper(), quote=True)
    price_str = _html.escape(_format_price(item))
    price_html, _sp_mrp, _sp_save, _sp_pct = _price_block_html(item, price_str, price_num, price_cur, spotlight=True)

    safe_anime = _html.escape(anime, quote=True)
    safe_title = _html.escape(title, quote=True)
    safe_href = _html.escape(href, quote=True)
    media_cls = "spotlight-media thumb-studio" if is_studio else "spotlight-media"
    if has_img:
        media_inner = f'<img src="{_html.escape(img, quote=True)}" alt="{safe_title}" width="400" height="250" loading="eager" fetchpriority="high">'
    else:
        media_inner = _monogram_html(anime, cat, hidden=False)

    return (
        f'<a class="spotlight" href="{safe_href}" rel="sponsored noopener" target="_blank">'
        f'<div class="{media_cls}">{media_inner}{badge}<span class="spotlight-label">Best Low-Price Deal</span></div>'
        f'<div class="spotlight-body">'
        f'<div class="card-meta"><span class="anime-tag">{safe_anime}</span>{price_html}</div>'
        f'<h2 class="spotlight-title">{safe_title}</h2>'
        f'<span class="cta" style="width:100%;">Buy on Amazon India →</span>'
        f'</div></a>'
    )


def _build_jsonld(site_base: str, render_base: str, visible_items: list[dict], primary_image: str = "") -> str:
    item_elements = []
    for idx, x in enumerate(visible_items[:12], 1):
        code = str(x.get("code") or "").strip()
        if not code:
            continue
        title = _html.unescape(str(x.get("title") or "Anime Merch").strip())
        cur = str(x.get("price_currency") or "INR").strip().upper()
        try:
            price = float(x.get("last_price") or 0)
        except (TypeError, ValueError):
            price = 0.0
        prod = {
            "@type": "ListItem",
            "position": idx,
            "url": f"{site_base}/r/{urllib.parse.quote(code, safe='')}",
            "name": title[:120],
        }
        if price > 0:
            prod["item"] = {
                "@type": "Product",
                "name": title[:120],
                "offers": {
                    "@type": "Offer",
                    "priceCurrency": cur if cur in CURRENCY_SYMBOLS else "USD",
                    "price": f"{price:.2f}",
                    "availability": "https://schema.org/InStock",
                    "url": prod["url"],
                },
            }
        item_elements.append(prod)
    graph_nodes = [
        {
            "@type": "WebSite",
            "name": "Animanoizing Deals",
            "url": f"{site_base}/",
            "potentialAction": {
                "@type": "SearchAction",
                "target": f"{site_base}/deals/?q={{search_term_string}}",
                "query-input": "required name=search_term_string",
            },
        },
        {
            "@type": "ItemList",
            "name": "Verified Anime Deals",
            "itemListElement": item_elements,
        },
    ]
    if primary_image and _is_safe_public_img(primary_image):
        graph_nodes.append({
            "@type": "WebPage",
            "url": f"{site_base}/",
            "primaryImageOfPage": {
                "@type": "ImageObject",
                "contentUrl": primary_image,
            },
        })
    graph = {
        "@context": "https://schema.org",
        "@graph": graph_nodes,
    }
    raw_json = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json">{raw_json}</script>'


def _page_shell(
    title: str,
    description: str,
    canonical_url: str,
    body_html: str,
    css_href: str,
    nav_prefix: str,
    active: str,
    og_image: str = "",
    updated_label: str = "",
    jsonld_html: str = "",
    deals_count: int = 0,
    gallery_count: int = 0,
    robots_meta: str = "",
) -> str:
    safe_title = _html.escape(title, quote=True)
    safe_desc = _html.escape(description, quote=True)
    safe_canon = _html.escape(canonical_url, quote=True)
    og_img_tag = (
        f'<meta property="og:image" content="{_html.escape(og_image, quote=True)}">\n'
        f'  <meta name="twitter:image" content="{_html.escape(og_image, quote=True)}">'
        if og_image
        else ""
    )
    robots_tag = f'<meta name="robots" content="{_html.escape(robots_meta, quote=True)}">' if robots_meta else ""

    def _cls(name: str) -> str:
        return ' class="active"' if active == name else ""

    nav_items = (
        f'<a href="/"{_cls("home")}>Home</a>'
        f'<a href="/deals/under-999"{_cls("under-999")}>Under ₹999</a>'
        f'<a href="/deals/hoodies"{_cls("hoodies")}>Hoodies</a>'
        f'<a href="/deals/dresses"{_cls("dresses")}>Dresses</a>'
        f'<a href="/deals/keychains"{_cls("keychains")}>Keychains</a>'
        f'<a href="/deals/wall-stickers"{_cls("wall-stickers")}>Wall Stickers</a>'
        f'<a href="/deals/desk-setup"{_cls("desk-setup")}>Desk Setup</a>'
        f'<a href="/gallery/"{_cls("gallery")}>Gallery</a>'
    )
    mobile_nav_items = (
        f'<a href="/"{_cls("home")}>Home</a>'
        f'<a href="/deals/weekly-top-5"{_cls("weekly-top-5")}>Weekly Top 5</a>'
        f'<a href="/deals/under-999"{_cls("under-999")}>Under ₹999</a>'
        f'<a href="/deals/hoodies"{_cls("hoodies")}>Hoodies</a>'
        f'<a href="/deals/dresses"{_cls("dresses")}>Dresses</a>'
        f'<a href="/deals/keychains"{_cls("keychains")}>Keychains</a>'
        f'<a href="/deals/wall-stickers"{_cls("wall-stickers")}>Wall Stickers</a>'
        f'<a href="/deals/desk-setup"{_cls("desk-setup")}>Desk Setup</a>'
        + f'<a href="/deals/combos"{_cls("combos")}>Combos</a>'
        + f'<a href="/deals/festival-deals"{_cls("festival-deals")}>Festival Deals</a>'
        + f'<a href="/gallery/"{_cls("gallery")}>Gallery</a>'
        + f'<a href="/deals/wall-paint"{_cls("wall-paint")}>Wall Paint</a>'
        + f'<a href="/deals/"{_cls("deals")}>All Deals</a>'
        + '<a href="/privacy/">Privacy</a>'
    )
    sync_badge_html = (
        '<div class="sync-badge"><span class="sync-dot"></span>'
        'Curated Ad-Free Anime Deals for India · Updated Daily</div>'
    )
    disclosure_bar_html = ""
    tg_chan = os.environ.get("TELEGRAM_PUBLIC_CHANNEL_URL", "").strip()
    wa_chan = os.environ.get("WHATSAPP_CHANNEL_URL", "").strip()
    chan_btns = ""
    if tg_chan.startswith(("http://", "https://")):
        chan_btns += f'<a class="cta" href="{_html.escape(tg_chan, quote=True)}" target="_blank" rel="noopener noreferrer">Join Telegram Channel</a>'
    if wa_chan.startswith(("http://", "https://")):
        chan_btns += f'<a class="wa-btn" href="{_html.escape(wa_chan, quote=True)}" target="_blank" rel="noopener noreferrer">Join WhatsApp Channel</a>'
    channel_banner_html = (
        '<section class="channel-banner">'
        '<div><h3>Join Our Deal-Drop Channel</h3>'
        '<p>Instant alerts when verified anime hoodies, stickers &amp; desk mats drop in price.</p></div>'
        f'<div class="channel-actions">{chan_btns}</div>'
        '</section>'
    ) if chan_btns else ""
    cf_token = os.getenv("CF_WEB_ANALYTICS_TOKEN", "").strip()
    cf_beacon_tag = (
        f'  <script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon=\'{{"token":"{cf_token}"}}\'></script>\n'
        if cf_token and re.fullmatch(r"[A-Za-z0-9-]+", cf_token)
        else ""
    )
    transparent_gif = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="google-site-verification" content="Pn87lzTFfM8nE5dqCL9qmsoNCCO4DZCWIa1yfabfzUk" />
  <meta name="theme-color" content="#09090b">
  {robots_tag}
  <title>{safe_title}</title>
  <meta name="description" content="{safe_desc}">
  <link rel="canonical" href="{safe_canon}">
  <link rel="manifest" href="/manifest.json">
  <link rel="icon" type="image/svg+xml" href="/icon.svg">
  <link rel="apple-touch-icon" href="/apple-touch-icon.png">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{safe_title}">
  <meta property="og:description" content="{safe_desc}">
  <meta property="og:url" content="{safe_canon}">
  {og_img_tag}
  <meta name="twitter:card" content="summary_large_image">
  {jsonld_html}
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="/{css_href.lstrip('./')}">
</head>
<body data-nav-prefix="/">
  <header class="nav">
    <div class="wrap nav-inner">
      <a class="brand" href="/"><span class="brand-dot"></span>Animanoizing Deals</a>
      <nav class="nav-links" aria-label="Primary">{nav_items}</nav>
      <div class="nav-right">
        <div id="curToggle" class="cur-toggle" role="group" aria-label="Currency switcher">
          <button type="button" class="cur-btn active" data-cur="INR" aria-pressed="true">₹</button>
          <button type="button" class="cur-btn" data-cur="USD" aria-pressed="false">$</button>
        </div>
        <span class="trust-pill"><span class="trust-dot"></span>India UPI · COD</span>
        <button id="wishDrawerBtn" class="wish-header-btn" type="button" aria-label="Open saved deals" aria-expanded="false" aria-controls="wishDrawer">♥ <span id="wishHeaderCount">0</span></button>
        <button id="menuToggle" class="menu-toggle" type="button" aria-label="Toggle menu" aria-expanded="false" aria-controls="mobileDrawer">☰</button>
      </div>
    </div>
    <nav id="mobileDrawer" class="mobile-drawer" aria-label="Mobile">{mobile_nav_items}</nav>
    <div id="scrollProgress" class="scroll-progress" aria-hidden="true"></div>
  </header>
  <main class="wrap">
    {disclosure_bar_html}
    {body_html}
    {channel_banner_html}
  </main>
  <footer>
    <div class="wrap">
      <div class="seo-strip">
        <a href="/deals/weekly-top-5">Weekly Top 5</a>
        <a href="/deals/hoodies">Anime Hoodies</a>
        <a href="/deals/dresses">Anime Dresses &amp; Tees</a>
        <a href="/deals/keychains">Anime Keychains</a>
        <a href="/deals/wall-stickers">Anime Wall Stickers</a>
        <a href="/deals/wall-paint">Framed Wall Paintings</a>
        <a href="/deals/under-999">Best Deals Under ₹999</a>
        <a href="/deals/stickers-under-299">Stickers Under ₹299</a>
        <a href="/deals/gifts-under-500">Anime Gifts Under ₹500</a>
        <a href="/deals/combos">Combo Bundles</a>
        <a href="/deals/festival-deals">Festival Deals</a>
        <a href="/deals/shonen">Shonen Merch</a>
        <a href="/deals/one-piece">One Piece Merch</a>
        <a href="/deals/naruto">Naruto Merch</a>
        <a href="/deals/attack-on-titan">Attack on Titan Merch</a>
        <a href="/deals/demon-slayer">Demon Slayer Merch</a>
        <a href="/deals/jujutsu-kaisen">Jujutsu Kaisen Merch</a>
        <a href="/deals/anime-desk-setup">Anime Desk Setup</a>
        <a href="/gallery/">4K Anime Gallery</a>
      </div>
      {sync_badge_html}
      <p>As an Amazon Associate I earn from qualifying purchases. Prices verified {_html.escape(updated_label) if updated_label else "30 Dec 2026"} — check live price at store.</p>
      <p>
        <a href="/">Home</a>
        <a href="/deals/">All Deals</a>
        <a href="/drops/">Price Drops</a>
        <a href="/gallery/">Gallery</a>
        <a href="/sitemap.xml">Sitemap</a>
        <a href="/privacy/">Privacy</a>
      </p>
    </div>
  </footer>
  <div id="dealModal" class="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
    <div class="modal">
      <button id="modalClose" class="modal-close" type="button" aria-label="Close preview">✕</button>
      <div id="modalMedia" class="modal-media"><img id="modalImg" src="{transparent_gif}" alt="Selected deal preview" width="400" height="300"></div>
      <div class="modal-body">
        <div class="card-meta"><span id="modalSeries" class="anime-tag"></span><span id="modalCat" class="stat-pill" style="padding:3px 8px;font-size:0.7rem;"></span></div>
        <h3 id="modalTitle" class="modal-title"></h3>
        <div id="modalPrice" class="modal-price"></div>
        <div id="modalSavings" class="modal-savings" style="display:none;">
          <span id="modalMrp" class="modal-mrp"></span>
          <span id="modalSave" class="save-pill"></span>
        </div>
        <div class="discount-callout">Verified Discount · Shop here for live Amazon India UPI/Bank offers &amp; COD — zero ads.</div>
        <div id="modalSparkline" class="qv-sparkline-box" aria-live="polite"></div>
        <div id="modalGap" class="qv-gap-box" hidden></div>
        <a id="modalWatchBtn" class="qv-watch-btn" href="#" target="_blank" rel="noopener noreferrer" hidden>🔔 Watch Restock</a>
        <div class="modal-actions">
          <a id="modalCta" class="cta" href="#" rel="sponsored noopener" target="_blank" style="padding:11px 16px;font-size:0.9rem;">Buy on Amazon India →</a>
          <a id="modalWa" class="wa-btn" href="#" target="_blank" rel="noopener noreferrer" style="padding:10px 12px;">WhatsApp</a>
          <button id="modalShare" class="btn-ghost" type="button" style="padding:10px 13px;">Share</button>
        </div>
      </div>
    </div>
  </div>
  <div id="artLightbox" class="lightbox-backdrop" role="dialog" aria-modal="true" aria-labelledby="lbTitle">
    <div class="lightbox">
      <button id="lbClose" class="modal-close" type="button" aria-label="Close lightbox">✕</button>
      <div class="lightbox-media">
        <button id="lbPrev" class="lightbox-nav lightbox-prev" type="button" aria-label="Previous artwork">‹</button>
        <img id="lbImg" src="{transparent_gif}" alt="Selected 4K artwork" width="640" height="800">
        <button id="lbNext" class="lightbox-nav lightbox-next" type="button" aria-label="Next artwork">›</button>
      </div>
      <div class="lightbox-side">
        <div class="card-meta"><span id="lbSeries" class="anime-tag"></span><span class="stat-pill" style="padding:3px 8px;font-size:0.68rem;">4K Art</span></div>
        <h3 id="lbTitle" class="modal-title"></h3>
        <div class="lightbox-actions">
          <a id="lbDownload" class="lb-btn" href="#" target="_blank" rel="noopener noreferrer" download>⬇ Download 4K</a>
          <button id="lbCopy" class="lb-btn" type="button">🔗 Copy Image Link</button>
        </div>
        <button id="lbSave" class="lb-btn" type="button" style="width:100%;">♡ Save</button>
        <a id="lbMerch" class="cta" href="#" style="display:none;padding:10px 14px;">Shop Merch Under ₹499 →</a>
        <div class="lb-sources">
          <div class="lb-sources-title">Collected Links &amp; Sources</div>
          <div id="lbSources" class="source-pill-list"></div>
        </div>
      </div>
    </div>
  </div>
  <button id="bttBtn" class="btt-btn" type="button" aria-label="Back to top">↑</button>
  <div id="wishDrawerBackdrop" class="wish-drawer-backdrop" hidden>
    <aside id="wishDrawer" class="wish-drawer" role="dialog" aria-modal="true" aria-labelledby="wishDrawerTitle">
      <div class="wish-drawer-head">
        <h3 id="wishDrawerTitle">♥ Saved Deals</h3>
        <button id="wishDrawerClose" class="modal-close" type="button" aria-label="Close saved deals">✕</button>
      </div>
      <div id="wishDrawerBody" class="wish-drawer-body"></div>
      <div id="wishDrawerFoot" class="wish-drawer-foot">
        <div class="wish-drawer-total"><span>Saved Total</span><strong id="wishDrawerTotal">₹0</strong></div>
        <div class="wish-drawer-actions">
          <a id="wishDrawerWa" class="cta" href="https://wa.me/?text=My%20Anime%20Deals%20Wishlist%20%E2%80%94%20https%3A%2F%2Fanimanoizing.pages.dev%2F" target="_blank" rel="noopener noreferrer">Share Wishlist on WhatsApp</a>
          <button id="wishDrawerClear" class="btn-ghost" type="button">Clear All</button>
        </div>
      </div>
    </aside>
  </div>
  <div id="toast" class="toast" role="status" aria-live="polite"></div>
  <script src="/app.js?v={css_href.split('?v=')[-1] if '?v=' in css_href else 'obsidian34'}" defer></script>
{cf_beacon_tag}</body>
</html>
"""


def _category_tabs_html() -> str:
    return (
        '<div class="tabs-bar">'
        '<div class="tabs" role="tablist" aria-label="Filter by category">'
        '<button type="button" class="tab active" role="tab" aria-selected="true" data-cat="all">All</button>'
        '<button type="button" class="tab" role="tab" aria-selected="false" data-cat="hoodies">Hoodies</button>'
        '<button type="button" class="tab" role="tab" aria-selected="false" data-cat="dresses">Dresses &amp; Tees</button>'
        '<button type="button" class="tab" role="tab" aria-selected="false" data-cat="keychains">Keychains</button>'
        '<button type="button" class="tab" role="tab" aria-selected="false" data-cat="wall-paint">Wall Paint</button>'
        '<button type="button" class="tab" role="tab" aria-selected="false" data-cat="wall-stickers">Wall Stickers</button>'
        '<button type="button" class="tab" role="tab" aria-selected="false" data-cat="desk-setup">Desk Setup</button>'
        '<button type="button" class="tab" role="tab" aria-selected="false" data-cat="drops">🔥 Drops</button>'
        '</div>'
        '<select id="dealSort" class="sort-select" aria-label="Sort deals">'
        '<option value="featured">Sort: Featured</option>'
        '<option value="price-asc">Lowest Price</option>'
        '<option value="drop-desc">Biggest Discount</option>'
        '<option value="default">Newest</option>'
        '</select>'
        '</div>'
    )


def _budget_chips_html(cat_slug: str = "") -> str:
    if cat_slug == "hoodies":
        return (
            '<div id="budgetChips" class="budget-bar" role="group" aria-label="Filter by price band">'
            '<button type="button" class="budget-chip active" data-budget="all">All Budgets</button>'
            '<button type="button" class="budget-chip" data-budget="799" data-min-inr="0" data-max-inr="799">Under ₹799</button>'
            '<button type="button" class="budget-chip" data-budget="999" data-min-inr="800" data-max-inr="999">₹800–₹999</button>'
            '<button type="button" class="budget-chip" data-budget="1299" data-min-inr="1000" data-max-inr="1299">₹1,000–₹1,299</button>'
            '<button type="button" class="budget-chip" data-budget="saved">♥ Saved (<span id="wishCount">0</span>)</button>'
            '</div>'
        )
    if cat_slug == "dresses":
        return (
            '<div id="budgetChips" class="budget-bar" role="group" aria-label="Filter by price band">'
            '<button type="button" class="budget-chip active" data-budget="all">All Budgets</button>'
            '<button type="button" class="budget-chip" data-budget="399" data-min-inr="0" data-max-inr="399">Under ₹399</button>'
            '<button type="button" class="budget-chip" data-budget="599" data-min-inr="400" data-max-inr="599">₹400–₹599</button>'
            '<button type="button" class="budget-chip" data-budget="99999" data-min-inr="600" data-max-inr="99999">₹600+</button>'
            '<button type="button" class="budget-chip" data-budget="saved">♥ Saved (<span id="wishCount">0</span>)</button>'
            '</div>'
        )
    return (
        '<div id="budgetChips" class="budget-bar" role="group" aria-label="Filter by budget">'
        '<button type="button" class="budget-chip active" data-budget="all">All Budgets</button>'
        '<button type="button" class="budget-chip" data-budget="299">Under ₹299</button>'
        '<button type="button" class="budget-chip" data-budget="499">Under ₹499</button>'
        '<button type="button" class="budget-chip" data-budget="999">Under ₹999</button>'
        '<button type="button" class="budget-chip" data-budget="1999">Under ₹1,999</button>'
        '<button type="button" class="budget-chip" data-budget="saved">♥ Saved (<span id="wishCount">0</span>)</button>'
        '</div>'
    )


def _store_chips_html(cat_slug: str, count: int) -> str:
    if cat_slug not in ("hoodies", "dresses"):
        return ""
    btns = [
        f'<button type="button" class="store-chip active" data-store="all" aria-pressed="true">All Stores <span class="store-count">({count})</span></button>',
        f'<button type="button" class="store-chip" data-store="amazon" aria-pressed="false">Amazon.in <span class="store-count">({count})</span></button>',
        f'<button type="button" class="store-chip" data-store="flipkart" aria-pressed="false">Flipkart <span class="store-count">({count})</span></button>',
    ]
    if cat_slug == "dresses":
        btns.append(
            f'<button type="button" class="store-chip" data-store="ajio" aria-pressed="false">AJIO <span class="store-count">({count})</span></button>'
        )
    return f'<div id="storeChips" class="store-bar" role="group" aria-label="Filter by store"><span class="store-label">Store:</span>{"".join(btns)}</div>'


def _load_lowprice_catalog_fallback() -> list[dict]:
    """Load seeded low-price catalog items if present (fallback / merge)."""
    try:
        root = str(Path(__file__).resolve().parent.parent)
        if root not in sys.path:
            sys.path.insert(0, root)
        import lowprice_catalog  # type: ignore
        raw = getattr(lowprice_catalog, "LOWPRICE_ITEMS", None) or getattr(lowprice_catalog, "CATALOG", None) or []
        return [dict(x) for x in raw if isinstance(x, dict)]
    except Exception:
        return []


def _build_buyer_guide_html(topic: str, faqs: list[tuple[str, str]]) -> str:
    faq_items = "".join(
        f'<details class="faq-item"><summary>{_html.escape(q)}</summary><p>{_html.escape(a)}</p></details>'
        for q, a in faqs
    )
    return (
        f'<section class="buyer-guide">'
        f'<h2>{_html.escape(topic)} — India Buyer Guide</h2>'
        f'<p>Every pick on this page is curated for Indian anime fans looking for genuine low prices with UPI, Cash on Delivery (COD), '
        f'and bank offer eligibility on Amazon India. Before ordering apparel or room decor, check the size chart and fabric/material notes '
        f'(such as 100% cotton hoodies or 300 GSM collage kits), compare the real strikethrough MRP against the live price, and tap '
        f'Quick View to share deals with friends on WhatsApp. Links route cleanly through our fast redirect layer with zero popup ads or fake coupons.</p>'
        f'<div class="faq-list">{faq_items}</div>'
        f'</section>'
    )


def _build_faq_jsonld(faqs: list[tuple[str, str]]) -> str:
    if not faqs:
        return ""
    graph = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": q,
                "acceptedAnswer": {"@type": "Answer", "text": a},
            }
            for q, a in faqs
        ],
    }
    raw_json = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json">{raw_json}</script>'


def _series_pills_html() -> str:
    pills = [
        ("all", "All Series"),
        ("one piece", "One Piece"),
        ("naruto", "Naruto"),
        ("attack on titan", "Attack on Titan"),
        ("demon slayer", "Demon Slayer"),
        ("jujutsu kaisen", "Jujutsu Kaisen"),
        ("fairy tail", "Fairy Tail"),
    ]
    inner = "".join(
        f'<button type="button" class="chip{" active" if k == "all" else ""}" data-series-filter="{k}">{lbl}</button>'
        for k, lbl in pills
    )
    return f'<div class="series-bar" role="group" aria-label="Filter by anime series">{inner}</div>'


def _gift_finder_html(prefix: str = "") -> str:
    return (
        '<div class="gift-finder">'
        '<a class="gift-card" href="/deals/stickers-under-299">'
        '<strong>Gifts Under ₹299</strong><span>Vinyl decals &amp; pocket-friendly anime stickers →</span></a>'
        '<a class="gift-card" href="/deals/gifts-under-500">'
        '<strong>College Room Decor Under ₹499</strong><span>Wall art, collage kits &amp; gifts →</span></a>'
        '<a class="gift-card" href="/deals/hoodies">'
        '<strong>Winter Hoodies Under ₹999</strong><span>100% cotton anime streetwear →</span></a>'
        '</div>'
    )


def build_top5_seo_spec(
    deals: list[dict],
    click_map: dict | None = None,
    render_base: str = DEFAULT_BASE,
    site_base: str = DEFAULT_SITE_BASE,
    css_ver: str = "obsidian34",
    updated_label: str = "",
    deals_count: int = 0,
    gallery_count: int = 0,
) -> dict:
    """Build Weekly Top-5 SEO landing page spec (/deals/weekly-top-5).

    Reuses _page_shell, _render_card, _build_jsonld, _build_faq_jsonld.
    Returns noindex=True when fewer than 3 qualifying in-stock deals exist.
    """
    s_base = (site_base or DEFAULT_SITE_BASE).strip().rstrip("/")
    r_base = (render_base or DEFAULT_BASE).strip().rstrip("/")
    clicks = click_map if isinstance(click_map, dict) else {}
    checked_label = updated_label or datetime.datetime.now(datetime.timezone.utc).strftime("%d %b %Y")

    eligible = [
        x for x in (deals or [])
        if isinstance(x, dict)
        and str(x.get("code") or "").strip() not in EXCLUDED_LEGACY_CODES
        and not _is_low_quality_item(x)
        and x.get("in_stock") is not False
        and _effective_inr_price(x) > 0
        and str(x.get("image_url") or "").startswith(("http://", "https://"))
    ]

    def _score_deal(item: dict) -> tuple:
        code = str(item.get("code") or "").strip()
        try:
            clk = int(clicks.get(code, 0) or 0)
        except (TypeError, ValueError):
            clk = 0
        _p, _m, pct = _extract_real_mrp(item)
        try:
            rating = float(item.get("rating") or 0)
        except (TypeError, ValueError):
            rating = 0.0
        try:
            drop_pct = max(pct, int(round(float(item.get("drop_pct") or 0))))
        except (TypeError, ValueError):
            drop_pct = pct
        return (clk, 1 if item.get("is_lowest_30d") else 0, drop_pct, rating, -_effective_inr_price(item))

    ranked_all = sorted(eligible, key=_score_deal, reverse=True)
    # Prefer category diversity across top 5 before backfilling.
    ranked: list[dict] = []
    seen_cats: set[str] = set()
    seen_codes: set[str] = set()
    for it in ranked_all:
        code = str(it.get("code") or "").strip()
        if not code or code in seen_codes:
            continue
        cat = str(it.get("category") or "").strip().lower() or _classify_category(str(it.get("title") or ""))
        if cat not in seen_cats:
            seen_cats.add(cat)
            seen_codes.add(code)
            ranked.append(it)
            if len(ranked) >= 5:
                break
    if len(ranked) < 5:
        for it in ranked_all:
            code = str(it.get("code") or "").strip()
            if not code or code in seen_codes:
                continue
            seen_codes.add(code)
            ranked.append(it)
            if len(ranked) >= 5:
                break

    noindex = len(ranked) < 3
    page_h1 = "Weekly Top 5 Anime Merch Deals (India)"
    page_title = "Weekly Top 5 Anime Merch Deals India | Animanoizing"
    page_desc = (
        "Ranked weekly shortlist of 5 verified in-stock anime merch deals in India "
        "with factual INR pricing, timestamps, UPI/COD eligibility, and WhatsApp sharing."
    )
    wa_lines = ["Weekly Top 5 Anime Merch Deals (India):"]
    for idx, it in enumerate(ranked, 1):
        code = str(it.get("code") or "").strip()
        title = str(it.get("title") or "Anime Merch").strip()
        price_str = _format_price(it) or "Check live price"
        wa_lines.append(f"#{idx} {title} — {price_str} ({s_base}/r/{code})")
    wa_lines.append(f"Full list: {s_base}/deals/weekly-top-5")
    wa_href = "https://wa.me/?text=" + urllib.parse.quote("\n".join(wa_lines), safe="")

    card_blocks = []
    for idx, it in enumerate(ranked, 1):
        code = str(it.get("code") or "").strip()
        enc_code = urllib.parse.quote(code, safe="")
        href = f"/r/{enc_code}"
        safe_code = _html.escape(code, quote=True)
        safe_href = _html.escape(href, quote=True)
        raw_anime = str(it.get("anime_name") or it.get("anime") or "Anime").strip()
        title = str(it.get("title") or "Curated Anime Collectible").strip()
        anime = _infer_series_name(raw_anime, title)
        safe_anime = _html.escape(anime, quote=True)
        safe_title = _html.escape(title, quote=True)
        cat = str(it.get("category") or "").strip().lower() or _classify_category(title)
        if cat not in CATEGORY_ICONS:
            cat = _classify_category(title)
        img = str(it.get("image_url") or "").strip()
        has_img = img.startswith(("http://", "https://"))
        safe_img = _html.escape(img if has_img else "", quote=True)
        is_studio = has_img and _is_amazon_cutout(img)
        badge, is_drop_flag = _badge_html(it)
        inr_val = _effective_inr_price(it)
        inr_attr = f"{inr_val:.0f}" if inr_val > 0 else "0"
        raw_price = it.get("last_price")
        price_num = ""
        try:
            p_val = float(raw_price) if raw_price is not None else 0.0
            if p_val > 0:
                price_num = f"{p_val:.2f}"
        except (TypeError, ValueError):
            price_num = ""
        price_cur = _html.escape(str(it.get("price_currency") or "INR").strip().upper(), quote=True)
        price_str = _html.escape(_format_price(it), quote=True)
        price_html, mrp_attr, save_inr_attr, save_pct_val = _price_block_html(it, price_str, price_num, price_cur, spotlight=False)
        try:
            drop_pct_val = int(round(float(it.get("drop_pct") or 0)))
        except (TypeError, ValueError):
            drop_pct_val = 0
        if save_pct_val > drop_pct_val:
            drop_pct_val = save_pct_val
        fk_url = str(it.get("earnkaro_url") or "").strip()
        gc_url = str(it.get("grabcash_url") or "").strip()
        resolved_fk = fk_url if fk_url.startswith(("http://", "https://")) else ("https://fktr.in/9VWVvVb" if cat in ("hoodies", "dresses") else "")
        resolved_gc = gc_url if gc_url.startswith(("http://", "https://")) else ("https://grbcsh.in/f3louxs" if cat == "dresses" else "")
        stores_list = ["amazon"]
        partner_parts = []
        if resolved_fk:
            stores_list.append("flipkart")
            partner_parts.append(f'<a class="ek-link" href="{_html.escape(resolved_fk, quote=True)}" target="_blank" rel="sponsored noopener noreferrer">Flipkart ↗</a>')
        if resolved_gc:
            stores_list.append("ajio")
            partner_parts.append(f'<a class="gc-link" href="{_html.escape(resolved_gc, quote=True)}" target="_blank" rel="sponsored noopener noreferrer">AJIO Tees ↗</a>')
        stores_attr = ",".join(stores_list)
        partner_html = f'<div class="partner-links">{"".join(partner_parts)}</div>' if partner_parts else ""
        fact_badge = _extract_micro_badge(title)
        fact_html = (
            f'<span class="fact-pill">{_html.escape(fact_badge)}</span>'
            if fact_badge and fact_badge != "Curated Pick" else ""
        )
        rating_html = ""
        try:
            r_val = float(it.get("rating") or 0)
            rc_val = int(it.get("rating_count") or 0)
            if r_val > 0:
                r_cnt = f" ({rc_val})" if rc_val > 0 else ""
                rating_html = f'<span class="rating-pill">★ {r_val:.1f}{r_cnt}</span>'
        except (TypeError, ValueError):
            pass
        if idx == 1:
            img_load = 'loading="eager" fetchpriority="high" decoding="async"'
        elif idx == 2:
            img_load = 'loading="eager" decoding="async"'
        else:
            img_load = 'loading="lazy" decoding="async"'
        media_img = (
            f'<img src="{safe_img}" alt="{safe_title}" width="400" height="300" {img_load}>'
            if has_img else _monogram_html(anime, cat, hidden=False)
        )
        top5_price_html = price_html.replace('class="price"', 'class="price top5-price"', 1)
        if '<div class="price-row">' in top5_price_html:
            top5_price_html = top5_price_html.replace('<div class="price-row">', "", 1)
            if top5_price_html.endswith("</div>"):
                top5_price_html = top5_price_html[:-6]
        card_blocks.append(
            f'<article class="top5-card" data-rank="{idx}" data-code="{safe_code}" data-cat="{cat}" data-stores="{stores_attr}" '
            f'data-drop="{"1" if is_drop_flag else "0"}" data-drop-pct="{drop_pct_val}" data-in-stock="1" '
            f'data-price-inr="{inr_attr}" data-mrp="{mrp_attr}" data-save-inr="{save_inr_attr}" '
            f'data-series="{safe_anime}" data-title="{safe_title}" data-price="{price_str}" '
            f'data-price-num="{price_num}" data-price-cur="{price_cur}" data-img="{safe_img}" '
            f'data-studio="{"1" if is_studio else "0"}" data-href="{safe_href}">'
            f'<span class="top5-rank-pill" aria-label="Rank {idx}">#{idx}</span>'
            f'<a class="top5-media" href="{safe_href}" rel="sponsored noopener" target="_blank">{media_img}</a>'
            f'<div class="top5-body">'
            f'<div class="top5-meta"><span class="anime-tag">{safe_anime}</span>{badge}{fact_html}{rating_html}</div>'
            f'<h2 class="top5-title">{safe_title}</h2>'
            f'<div class="top5-price-row">{top5_price_html}<span class="top5-checked">Verified {_html.escape(checked_label)}</span></div>'
            f'<div class="top5-gap-slot" data-code="{safe_code}" hidden></div>'
            f'<div class="top5-actions">'
            f'<a class="cta" href="{safe_href}" rel="sponsored noopener" target="_blank">Buy on Amazon India →</a>'
            f'<button type="button" class="btn-ghost js-quick-view">Quick View</button>'
            f'{partner_html}'
            f'</div></div></article>'
        )

    list_html = (
        f'<section class="top5-list" aria-label="Weekly Top 5 Ranked Deals">{"".join(card_blocks)}</section>'
        if card_blocks
        else '<div class="empty">Weekly Top 5 picks are refreshing — browse <a href="/deals/">all deals</a>.</div>'
    )

    guide_text = (
        "This weekly shortlist highlights five verified, in-stock anime merchandise picks available to shoppers across India. "
        "Each ranked item shows its observed INR price, listed MRP where available, and verification timestamp so you can "
        "compare real value before opening the store page. Because e-commerce prices, Lightning Deals, bank card offers, "
        "and shipping windows change frequently, always verify the final live checkout price on Amazon India, Flipkart, "
        "or AJIO before paying. Apparel buyers should double-check seller size charts, GSM fabric weight, and return windows, "
        "while sticker, poster, and desk-mat buyers should confirm dimensions and lamination notes. Every link opens the "
        "retailer directly with Cash on Delivery and UPI support where eligible, zero popup ads, zero email forms, and "
        "one-tap WhatsApp sharing to compare picks with friends."
    )
    guide_words = len(guide_text.split())
    faqs = [
        ("How are the Weekly Top 5 anime deals selected?", "Picks are ranked from verified in-stock items using real discount percentage against listed MRP, shopper click signals, ratings, and category variety across apparel, decor, and accessories."),
        ("Are prices on this page guaranteed to stay the same?", "No — all prices are factual snapshots as of the timestamp shown. Always confirm the live checkout price, seller rating, and delivery fee directly on the store page."),
        ("Does this page support Cash on Delivery (COD) and UPI in India?", "Eligible Amazon India, Flipkart, and AJIO listings support UPI, COD, and bank offers directly at retailer checkout."),
    ]
    faq_items = "".join(
        f'<details class="faq-item"><summary>{_html.escape(q)}</summary><p>{_html.escape(a)}</p></details>'
        for q, a in faqs
    )
    buyer_guide_html = (
        '<section class="buyer-guide">'
        '<h2>Weekly Top 5 — Quick Buyer Guide</h2>'
        f'<p>{_html.escape(guide_text)}</p>'
        f'<div class="faq-list">{faq_items}</div>'
        '</section>'
    )
    body_html = (
        '<section class="hero-simple">'
        f'<span class="hero-badge">Weekly Ranked Feed · Checked {_html.escape(checked_label)}</span>'
        f'<h1 class="hero-title" style="font-size:clamp(1.7rem,3vw,2.3rem);">{_html.escape(page_h1)}</h1>'
        f'<p class="hero-sub">{_html.escape(page_desc)}</p>'
        '<div class="top5-hero-actions">'
        f'<a class="top5-wa-btn" href="{_html.escape(wa_href, quote=True)}" target="_blank" rel="noopener noreferrer">WhatsApp Share Top 5 ↗</a>'
        '<a class="btn-ghost" href="/deals/under-999">All Under ₹999 →</a>'
        '</div>'
        '</section>'
        f'{list_html}'
        f'{buyer_guide_html}'
    )
    breadcrumb_jsonld = (
        '<script type="application/ld+json">'
        + json.dumps({
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{s_base}/"},
                {"@type": "ListItem", "position": 2, "name": "Deals", "item": f"{s_base}/deals/"},
                {"@type": "ListItem", "position": 3, "name": "Weekly Top 5", "item": f"{s_base}/deals/weekly-top-5"},
            ],
        }, ensure_ascii=False).replace("</", "<\\/")
        + '</script>'
    )
    jsonld_html = _build_jsonld(s_base, r_base, ranked) + _build_faq_jsonld(faqs) + breadcrumb_jsonld
    hero_og = str(ranked[0].get("image_url") or "") if ranked else ""
    page_html = _page_shell(
        page_title,
        page_desc,
        f"{s_base}/deals/weekly-top-5",
        body_html,
        f"styles.css?v={css_ver}",
        "/",
        "weekly-top-5",
        og_image=hero_og,
        updated_label=checked_label,
        jsonld_html=jsonld_html,
        deals_count=deals_count or len(deals or []),
        gallery_count=gallery_count,
        robots_meta="noindex,follow" if noindex else "",
    )
    return {
        "slug": "weekly-top-5",
        "h1": page_h1,
        "title": page_title,
        "desc": page_desc,
        "items": ranked,
        "noindex": noindex,
        "html": page_html,
        "jsonld": jsonld_html,
        "buyer_guide_words": guide_words,
    }
def _bento_categories_html(items: list[dict], prefix: str = "") -> str:
    cards = []
    for cat_key, label, _desc in LANDING_CATEGORIES:
        icon, _ = CATEGORY_ICONS.get(cat_key, ("🎌", label))
        cat_items = [
            x for x in items
            if (str(x.get("category") or "").strip().lower() or _classify_category(str(x.get("title") or ""))) == cat_key
        ]
        prices = [_effective_inr_price(x) for x in cat_items if _effective_inr_price(x) > 0]
        from_txt = f"From ₹{int(round(min(prices))):,}" if prices else "Explore deals"
        cards.append(
            f'<a class="bento-card" href="/deals/{cat_key}">'
            f'<div class="bento-top"><span class="bento-icon">{icon}</span>'
            f'<span class="bento-count">{len(cat_items)}</span></div>'
            f'<div class="bento-title">{_html.escape(label)}</div>'
            f'<div class="bento-from">{_html.escape(from_txt)}</div>'
            f'</a>'
        )
    return f'<div class="bento-grid">{"".join(cards)}</div>'


def build_static_hub(out_dir: str = "", render_base: str = "", site_base: str = "") -> dict:
    r_base = (render_base or os.environ.get("RENDER_BASE_URL") or os.environ.get("APP_BASE_URL") or DEFAULT_BASE).strip().rstrip("/")
    s_base = (site_base or os.environ.get("STATIC_SITE_URL") or DEFAULT_SITE_BASE).strip().rstrip("/")
    links_url = (os.environ.get("RENDER_LINKS_URL") or f"{r_base}/api/tracked_links").strip()
    sync_token = (os.environ.get("SYNC_API_TOKEN") or "").strip()

    site_dir = Path(out_dir) if out_dir else Path(__file__).resolve().parent.parent / "site"

    if not sync_token:
        raw_items = _load_lowprice_catalog_fallback()
        if not raw_items:
            print("[FAIL] SYNC_API_TOKEN is required to fetch live tracked_links")
            return {"ok": False, "error": "missing SYNC_API_TOKEN"}
        print(f"[WARN] SYNC_API_TOKEN unset — using lowprice_catalog fallback ({len(raw_items)} items)")
    else:
        raw_items = _fetch_tracked_links(links_url, sync_token)
        seen_codes = {str(x.get("code") or "").strip() for x in raw_items if x.get("code")}
        for lp in _load_lowprice_catalog_fallback():
            c = str(lp.get("code") or "").strip()
            if c and c not in seen_codes:
                seen_codes.add(c)
                raw_items.append(lp)

    clean_items = [
        x for x in raw_items
        if not _is_low_quality_item(x) and str(x.get("code") or "").strip() not in EXCLUDED_LEGACY_CODES
    ]
    items = clean_items if len(clean_items) >= 8 else [
        x for x in raw_items if str(x.get("code") or "").strip() not in EXCLUDED_LEGACY_CODES
    ]

    items.sort(
        key=lambda x: (
            1 if (x.get("in_stock") is not False and bool(x.get("last_price"))) else 0,
            1 if (0 < _effective_inr_price(x) <= MAX_HOME_INR) else 0,
            1 if x.get("is_lowest_30d") else 0,
            1 if x.get("is_price_drop") else 0,
            float(x.get("drop_pct") or 0),
            1 if str(x.get("image_url") or "").startswith(("http://", "https://")) else 0,
            1 if _format_price(x) else 0,
        ),
        reverse=True,
    )
    home_items = [x for x in items if _effective_inr_price(x) <= MAX_HOME_INR] or items
    collector_items = [x for x in items if _effective_inr_price(x) > MAX_HOME_INR]
    under_999_items = [x for x in items if 0 < _effective_inr_price(x) <= 999.0]
    drops = [x for x in items if _badge_html(x)[1]]
    home_drops = [x for x in home_items if _badge_html(x)[1]]
    trending = _load_trending()
    updated_label = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    today_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

    gallery_items = _fetch_public_gallery(r_base, items, site_dir, limit=60)
    deals_cnt = len(items)
    gallery_cnt = len(gallery_items)

    (site_dir / "deals").mkdir(parents=True, exist_ok=True)
    (site_dir / "drops").mkdir(parents=True, exist_ok=True)
    (site_dir / "gallery").mkdir(parents=True, exist_ok=True)

    if not (site_dir / "styles.css").is_file():
        raise FileNotFoundError(f"Missing required stylesheet: {site_dir / 'styles.css'}")
    (site_dir / "_headers").write_text(CF_HEADERS.strip() + "\n", encoding="utf-8")
    css_ver = "obsidian34"

    sample_og = next((str(x.get("image_url")) for x in home_items if str(x.get("image_url") or "").startswith(("http://", "https://"))), "")
    spotlight_html = _render_spotlight(home_items[0], r_base, nav_prefix="") if home_items else ""

    chip_items = [
        f'<button type="button" class="chip" data-q="{_html.escape(t.lower(), quote=True)}">{_html.escape(t)}</button>'
        for t in trending[:6]
    ]
    if not chip_items:
        for fallback_t in ("One Piece", "Attack on Titan", "Jujutsu Kaisen", "Re:Zero", "Frieren", "Naruto"):
            chip_items.append(f'<button type="button" class="chip" data-q="{fallback_t.lower()}">{fallback_t}</button>')
    chips_html = "\n".join(chip_items)

    genre_links_html = "\n".join(
        f'<a class="chip" href="/deals/{g}">{g.capitalize()}</a>'
        for g in GENRES
    )

    home_cards = "\n".join(_render_card(x, r_base, nav_prefix="/", site_base=s_base) for x in home_items) or '<div class="empty">Fresh verified anime deals are syncing — check back shortly!</div>'
    all_cards = "\n".join(_render_card(x, r_base, nav_prefix="/", site_base=s_base) for x in items) or '<div class="empty">Fresh verified anime deals are syncing — check back shortly!</div>'
    drop_cards = "\n".join(_render_card(x, r_base, nav_prefix="/", site_base=s_base) for x in drops) or '<div class="empty">No ≥15% verified price drops right now. Check back after the next scan!</div>'
    home_drop_cards = "\n".join(_render_card(x, r_base, nav_prefix="/", site_base=s_base) for x in home_drops)
    bento_html = _bento_categories_html(items, prefix="")

    home_body = f"""
    <section class="hero-split hero-ambient">
      <canvas class="ambient-canvas" data-ambient="hero" aria-hidden="true"></canvas>
      <div>
        <span class="hero-badge">⚡ Low-Price Anime Merch · ₹89–₹1,999</span>
        <h1 class="hero-title">Anime <span>Stickers, Hoodies, Dresses &amp; Keychains</span></h1>
        <p class="hero-sub">Fast, ad-free hub — affordable anime merch auto-routed for India (UPI/COD) &amp; Worldwide shoppers.</p>
        <div class="hero-stats">
          <span class="stat-pill">📦 <strong>{len(home_items)}</strong> Affordable Picks</span>
          <span class="stat-pill">🔥 <strong>{len(home_drops)}</strong> Drops ≥15%</span>
          <span class="stat-pill">🕒 {_html.escape(updated_label)}</span>
        </div>
        <div class="search-wrap">
          <span class="search-icon">⌕</span>
          <input id="dealSearch" type="search" placeholder="Search stickers, hoodies under 999, dresses, keychains..." aria-label="Search anime deals">
          <span id="matchCount" class="match-badge">{len(home_items)} deals</span>
        </div>
        {_budget_chips_html()}
        <div class="chips-scroll">{chips_html}</div>
      </div>
      <div>{spotlight_html}</div>
    </section>
    <section>
      <div class="section-head">
        <h2>Shop by Category</h2>
        <a href="/deals/under-999">All under ₹999 →</a>
      </div>
      {bento_html}
      {_gift_finder_html(prefix="")}
    </section>
    {_series_pills_html()}
    {_category_tabs_html()}
    """
    if home_drops:
        home_body += f"""
    <section>
      <div class="section-head">
        <h2>🔥 Verified Price Drops (≥15% Off)</h2>
        <a href="/drops/">View all drops →</a>
      </div>
      <div class="grid">{home_drop_cards}</div>
    </section>"""
    home_gallery_tiles = "\n".join(_render_gallery_tile(art, eager=False) for art in gallery_items[:8])
    home_body += f"""
    <section>
      <div class="section-head">
        <h2>✨ Latest Low-Price Anime Merch</h2>
        <a href="/deals/">Full catalog ({len(items)}) →</a>
      </div>
      <div class="grid">{home_cards}</div>
    </section>"""
    if gallery_items:
        home_body += f"""
    <section>
      <div class="section-head">
        <h2>🖼️ 4K Anime Gallery &amp; Collected Images</h2>
        <a href="/gallery/">Open Full Gallery →</a>
      </div>
      <div class="gallery-grid">{home_gallery_tiles}</div>
    </section>"""
    home_body += f"""
    <section>
      <div class="section-head">
        <h2>Browse by Genre</h2>
        <a href="/deals/combos">Bundle Builder →</a>
      </div>
      <div class="chips-wrap">{genre_links_html.replace("{prefix}", "/").replace(".html", "")}</div>
    </section>"""

    (site_dir / "index.html").write_text(
        _page_shell(
            "Animanoizing — Anime Stickers, Hoodies Under ₹999, Dresses, Keychains & Wall Art India",
            "Verified low-price anime stickers, hoodies under 999, dresses, keychains, and framed wall paintings in India (UPI/COD) & worldwide.",
            f"{s_base}/",
            home_body,
            f"styles.css?v={css_ver}",
            "",
            "home",
            og_image=sample_og,
            updated_label=updated_label,
            jsonld_html=_build_jsonld(s_base, r_base, home_items, primary_image=sample_og),
            deals_count=deals_cnt,
            gallery_count=gallery_cnt,
        ),
        encoding="utf-8",
    )

    deals_body = f"""
    <section class="hero-simple">
      <h1 class="hero-title" style="font-size:clamp(1.7rem,3vw,2.3rem);">All Verified <span>Anime Deals</span></h1>
      <p class="hero-sub">Every link is periodically checked for stock, thumbnails, and affiliate tag integrity.</p>
      <div class="search-wrap">
        <span class="search-icon">⌕</span>
        <input id="dealSearch" type="search" placeholder="Filter all {len(items)} deals..." aria-label="Filter deals">
        <span id="matchCount" class="match-badge">{len(items)} deals</span>
      </div>
      {_budget_chips_html()}
      {_series_pills_html()}
      <div class="chips-scroll">{genre_links_html.replace("{prefix}", "../")}</div>
    </section>
    {_category_tabs_html()}
    <div class="grid">{all_cards}</div>"""
    (site_dir / "deals" / "index.html").write_text(
        _page_shell(
            "All Anime Deals — Stickers, Hoodies, Dresses & Keychains | Animanoizing",
            "Browse all verified anime stickers, hoodies under 999, dresses, keychains, wall paintings, and collector figures.",
            f"{s_base}/deals/",
            deals_body,
            f"../styles.css?v={css_ver}",
            "../",
            "deals",
            og_image=sample_og,
            updated_label=updated_label,
            jsonld_html=_build_jsonld(s_base, r_base, items),
            deals_count=deals_cnt,
            gallery_count=gallery_cnt,
        ),
        encoding="utf-8",
    )

    drops_body = f"""
    <section class="hero-simple">
      <span class="hero-badge">🔥 Real Historical Drops &amp; Discounts</span>
      <h1 class="hero-title" style="font-size:clamp(1.7rem,3vw,2.3rem);">Verified Anime <span>Price Drops</span></h1>
      <p class="hero-sub">Genuine ≥15% discounts verified against MRP and historical price tracking.</p>
    </section>
    <div class="grid">{drop_cards}</div>"""
    (site_dir / "drops" / "index.html").write_text(
        _page_shell(
            "Anime Price Drops (15%+ Off) | Animanoizing",
            "Real verified anime merch price drops across stickers, hoodies, dresses, keychains, and wall art.",
            f"{s_base}/drops/",
            drops_body,
            f"../styles.css?v={css_ver}",
            "../",
            "drops",
            og_image=sample_og,
            updated_label=updated_label,
            jsonld_html=_build_jsonld(s_base, r_base, drops),
            deals_count=deals_cnt,
            gallery_count=gallery_cnt,
        ),
        encoding="utf-8",
    )

    # Dedicated 4K Anime Gallery page (case-insensitive series chip deduping)
    series_map: dict[str, str] = {}
    for a in gallery_items:
        norm_s = _normalize_series_label(str(a.get("anime_name") or "Anime"))
        a["anime_name"] = norm_s
        key_s = norm_s.lower()
        if key_s not in series_map:
            series_map[key_s] = norm_s
    gallery_series = sorted(series_map.values(), key=lambda s: s.lower())
    g_series_chips = ['<button type="button" class="chip active" data-gseries="all">All Series</button>']
    for s_name in gallery_series[:14]:
        g_series_chips.append(
            f'<button type="button" class="chip" data-gseries="{_html.escape(s_name.lower(), quote=True)}">{_html.escape(s_name)}</button>'
        )
    full_gallery_tiles = "\n".join(_render_gallery_tile(art, eager=(idx < 4)) for idx, art in enumerate(gallery_items)) or (
        '<div class="empty">Fresh 4K anime artworks are syncing — check back shortly!</div>'
    )
    gallery_og = next((str(a.get("image_url")) for a in gallery_items if a.get("image_url")), sample_og)
    gallery_body = f"""
    <section class="hero-simple hero-ambient">
      <canvas class="ambient-canvas" data-ambient="gallery" aria-hidden="true"></canvas>
      <span class="hero-badge">🖼️ Verified Public CDN Sources · Click to Zoom</span>
      <h1 class="hero-title" style="font-size:clamp(1.7rem,3vw,2.3rem);">4K Anime Gallery &amp; <span>Collected Images</span></h1>
      <p class="hero-sub">High-resolution anime artworks collected across ImageKit, ImgBB, Wallhaven, Bluesky, Mastodon &amp; more. Click any tile to download, copy link, save, or explore sources.</p>
      <div class="gallery-toolbar">
        <div id="gallerySeriesChips" class="chips-scroll" style="margin-top:0;">{"".join(g_series_chips)}</div>
        <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;">
          <button id="gallerySavedToggle" type="button" class="budget-chip">♥ Saved Art (<span id="savedArtCount">0</span>)</button>
          <span id="galleryMatchCount" class="match-badge">{len(gallery_items)} artworks</span>
        </div>
      </div>
    </section>
    <div class="gallery-grid">{full_gallery_tiles}</div>"""
    (site_dir / "gallery" / "index.html").write_text(
        _page_shell(
            "4K Anime Gallery & Collected Images | Animanoizing",
            "Browse curated 4K anime artworks with clean public CDN links, keyboard lightbox viewer, and matching merch.",
            f"{s_base}/gallery/",
            gallery_body,
            f"../styles.css?v={css_ver}",
            "../",
            "gallery",
            og_image=gallery_og,
            updated_label=updated_label,
            jsonld_html=_build_gallery_jsonld(s_base, gallery_items),
            deals_count=deals_cnt,
            gallery_count=gallery_cnt,
        ),
        encoding="utf-8",
    )

    sitemap_urls = [f"{s_base}/", f"{s_base}/deals/", f"{s_base}/drops/", f"{s_base}/gallery/", f"{s_base}/deals/combos", f"{s_base}/deals/festival-deals", f"{s_base}/privacy/"]

    def _match_series(x: dict, needle: str) -> bool:
        blob = f"{x.get('anime_name') or ''} {x.get('anime') or ''} {x.get('title') or ''}".lower()
        return needle in blob

    # Dedicated low-price category + budget + fandom SEO landing pages
    extra_pages = [
        ("hoodies", "Anime Hoodies", "Affordable anime graphic & oversized cotton hoodies in India with UPI/COD.", [x for x in items if (str(x.get("category") or "").strip().lower() or _classify_category(str(x.get("title") or ""))) == "hoodies"]),
        ("dresses", "Anime Dresses & Tees", "Anime dresses, cosplay outfits & oversized graphic tees in India.", [x for x in items if (str(x.get("category") or "").strip().lower() or _classify_category(str(x.get("title") or ""))) == "dresses"]),
        ("keychains", "Anime Keychains", "Acrylic charms, metal alloy keyrings & anime bag accessories in India.", [x for x in items if (str(x.get("category") or "").strip().lower() or _classify_category(str(x.get("title") or ""))) == "keychains"]),
        ("wall-stickers", "Anime Wall Stickers", "Vinyl decals, room collage packs & laptop stickers in India.", [x for x in items if (str(x.get("category") or "").strip().lower() or _classify_category(str(x.get("title") or ""))) == "wall-stickers"]),
        ("wall-paint", "Anime Wall Paint & Canvas", "Framed anime paintings, canvas art, posters & split wall art in India.", [x for x in items if (str(x.get("category") or "").strip().lower() or _classify_category(str(x.get("title") or ""))) == "wall-paint"]),
        ("under-999", "Anime Merch Under ₹999", "All verified anime stickers, hoodies, tees, keychains & wall art priced under ₹999 in India.", under_999_items),
        ("stickers-under-299", "Anime Stickers Under ₹299", "Budget anime vinyl decals, laptop stickers & room collage packs under ₹299 in India.", [x for x in items if (str(x.get("category") or "").strip().lower() or _classify_category(str(x.get("title") or ""))) == "wall-stickers" and 0 < _effective_inr_price(x) <= 299.0]),
        ("gifts-under-500", "Anime Gifts Under ₹500", "Affordable anime keychains, stickers, tees & wall art gifts under ₹500 in India.", [x for x in items if 0 < _effective_inr_price(x) <= 500.0]),
        ("one-piece", "One Piece Merch India", "Affordable One Piece Luffy, Zoro & Sanji hoodies, tees, wall decals & split art in India.", [x for x in items if _match_series(x, "one piece") or _match_series(x, "luffy") or _match_series(x, "zoro")]),
        ("naruto", "Naruto Merch India", "Affordable Naruto Akatsuki cosplay cloaks, metal alloy keychains & merch in India.", [x for x in items if _match_series(x, "naruto") or _match_series(x, "akatsuki") or _match_series(x, "itachi")]),
        ("attack-on-titan", "Attack on Titan Merch India", "Affordable Attack on Titan cotton hoodies & wall art in India with UPI/COD.", [x for x in items if _match_series(x, "attack on titan") or _match_series(x, "aot")]),
        ("demon-slayer", "Demon Slayer Merch India", "Affordable Demon Slayer Tanjiro & Nezuko hoodies, keychains, stickers & desk mats in India.", [x for x in items if _match_series(x, "demon slayer") or _match_series(x, "tanjiro") or _match_series(x, "nezuko")]),
        ("jujutsu-kaisen", "Jujutsu Kaisen Merch India", "Affordable Jujutsu Kaisen Gojo, Sukuna & Yuji hoodies, lamps, desk mats & keychains in India.", [x for x in items if _match_series(x, "jujutsu") or _match_series(x, "gojo") or _match_series(x, "sukuna")]),
        ("desk-setup", "Anime Desk Setup", "XL waterproof desk mats, RGB LED night lamps & acrylic stands for gaming desks in India.", [x for x in items if (str(x.get("category") or "").strip().lower() or _classify_category(str(x.get("title") or ""))) == "desk-setup"]),
        ("anime-desk-setup", "Anime Desk Setup Guide India", "Curated anime XL mouse pads, LED lamps, acrylic stands & wall decor under ₹999 for Indian gaming setups.", [x for x in items if (str(x.get("category") or "").strip().lower() or _classify_category(str(x.get("title") or ""))) in ("desk-setup", "wall-stickers", "wall-paint")]),
        ("collector", "Collector Statues Archive", "Archive for higher-priced anime import statues.", collector_items),
    ]
    for slug, page_h1, page_desc, p_items in extra_pages:
        p_cards = "\n".join(_render_card(x, r_base, nav_prefix="/", site_base=s_base) for x in p_items) or f'<div class="empty">No {_html.escape(page_h1)} listed yet — browse <a href="/deals/" style="color:#a5b4fc;">all deals</a>.</div>'
        p_topic = page_h1.replace(" India", "").replace(" Guide", "")
        p_faqs = [
            (f"Are these {p_topic} items available with Cash on Delivery (COD) in India?", "Yes — eligible Amazon India listings support COD, UPI, and bank card offers at checkout."),
            ("Are these real prices on Amazon India?", "Yes — we display live tracked prices and real strikethrough MRP savings only when MRP exceeds the current price."),
            ("Do you charge any extra fee or show popup ads?", "No — this hub is 100% ad-free and clicking a deal opens the retailer directly at no extra cost."),
        ]
        store_block = _store_chips_html(slug, len(p_items)) if slug in ("hoodies", "dresses") else ""
        budget_block = _budget_chips_html(slug) if len(p_items) > 4 else ""
        sort_bar = (
            f'<div class="tabs-bar" style="justify-content:space-between;">'
            f'<span id="matchCount" class="match-badge">{len(p_items)} deals</span>'
            f'<select id="dealSort" class="sort-select" aria-label="Sort deals">'
            f'<option value="featured">Sort: Featured</option>'
            f'<option value="price-asc">Lowest Price</option>'
            f'<option value="drop-desc">Biggest Discount</option>'
            f'<option value="default">Newest</option>'
            f'</select></div>'
        ) if slug in ("hoodies", "dresses") else ""
        p_body = f"""
        <section class="hero-simple">
          <h1 class="hero-title" style="font-size:clamp(1.7rem,3vw,2.3rem);">{_html.escape(page_h1)}</h1>
          <p class="hero-sub">{len(p_items)} curated items · {_html.escape(page_desc)}</p>
          {store_block}
          {budget_block}
          <div class="chips-scroll">{genre_links_html.replace("{prefix}", "/").replace(".html", "")}</div>
        </section>
        {sort_bar}
        <div class="grid">{p_cards}</div>
        {_build_buyer_guide_html(page_h1, p_faqs)}"""
        page_og = next((str(x.get("image_url") or "").strip() for x in p_items if str(x.get("image_url") or "").startswith(("http://", "https://"))), sample_og)
        (site_dir / "deals" / f"{slug}.html").write_text(
            _page_shell(
                f"{page_h1} | Animanoizing",
                page_desc,
                f"{s_base}/deals/{slug}",
                p_body,
                f"styles.css?v={css_ver}",
                "/",
                "deals",
                og_image=page_og,
                updated_label=updated_label,
                jsonld_html=_build_jsonld(s_base, r_base, p_items) + _build_faq_jsonld(p_faqs),
                deals_count=deals_cnt,
                gallery_count=gallery_cnt,
                robots_meta="noindex,follow" if slug == "collector" or len(p_items) == 0 else "",
            ),
            encoding="utf-8",
        )
        if slug != "collector" and len(p_items) > 0:
            sitemap_urls.append(f"{s_base}/deals/{slug}")

    top5_spec = build_top5_seo_spec(
        items,
        click_map=None,
        render_base=r_base,
        site_base=s_base,
        css_ver=css_ver,
        updated_label=updated_label,
        deals_count=deals_cnt,
        gallery_count=gallery_cnt,
    )
    (site_dir / "deals" / "weekly-top-5.html").write_text(top5_spec["html"], encoding="utf-8")
    if not top5_spec["noindex"]:
        sitemap_urls.append(f"{s_base}/deals/weekly-top-5")

    for g in GENRES:
        g_items = [x for x in items if _classify_genre(_infer_series_name(str(x.get("anime_name") or ""), str(x.get("title") or "")), str(x.get("title") or "")) == g]
        g_cards = "\n".join(_render_card(x, r_base, nav_prefix="/", site_base=s_base) for x in g_items) or f'<div class="empty">No {g.capitalize()} deals indexed yet — browse <a href="/deals/" style="color:#a5b4fc;">all deals</a>.</div>'
        g_body = f"""
        <section class="hero-simple">
          <h1 class="hero-title" style="font-size:clamp(1.7rem,3vw,2.3rem);">{g.capitalize()} <span>Anime Deals</span></h1>
          <p class="hero-sub">{len(g_items)} verified {g.capitalize()} stickers, hoodies, keychains &amp; collectibles.</p>
          {_budget_chips_html()}
          <div class="chips-scroll">{genre_links_html.replace("{prefix}", "/").replace(".html", "")}</div>
        </section>
        {_category_tabs_html()}
        <div class="grid">{g_cards}</div>"""
        g_og = next((str(x.get("image_url") or "").strip() for x in g_items if str(x.get("image_url") or "").startswith(("http://", "https://"))), sample_og)
        (site_dir / "deals" / f"{g}.html").write_text(
            _page_shell(
                f"{g.capitalize()} Anime Deals | Animanoizing",
                f"Verified {g.capitalize()} anime stickers, hoodies, dresses, keychains & posters.",
                f"{s_base}/deals/{g}",
                g_body,
                f"styles.css?v={css_ver}",
                "/",
                g,
                og_image=g_og,
                updated_label=updated_label,
                jsonld_html=_build_jsonld(s_base, r_base, g_items),
                deals_count=deals_cnt,
                gallery_count=gallery_cnt,
                robots_meta="noindex,follow" if len(g_items) == 0 or g == "general" else "",
            ),
            encoding="utf-8",
        )
        if len(g_items) > 0 and g != "general":
            sitemap_urls.append(f"{s_base}/deals/{g}")

    sm_entries = "\n".join(
        f"  <url><loc>{_html.escape(u)}</loc><lastmod>{today_iso}</lastmod></url>"
        for u in sitemap_urls
    )
    (site_dir / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{sm_entries}\n"
        "</urlset>\n",
        encoding="utf-8",
    )
    (site_dir / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nDisallow: /r/\nDisallow: /api/\nSitemap: {s_base}/sitemap.xml\n",
        encoding="utf-8",
    )

    # Keep external app.js, sw.js & styles.css synced — preserve hand-crafted obsidian34 assets if already newer on disk
    if not (site_dir / "app.js").is_file():
        raise FileNotFoundError(f"Missing required script: {site_dir / 'app.js'}")
    (site_dir / "sw.js").write_text(
        f'// Animanoizing Deals — Lightweight Offline PWA Service Worker (v34)\n'
        f'const CACHE_NAME = "animanoizing-v34";\n'
        f'const PRECACHE_URLS = ["/","/index.html","/404.html","/styles.css?v={css_ver}","/app.js?v={css_ver}","/icon.svg","/icon-192.png","/apple-touch-icon.png","/manifest.json"];\n'
        'self.addEventListener("install",e=>e.waitUntil(caches.open(CACHE_NAME).then(c=>Promise.all(PRECACHE_URLS.map(u=>c.add(new Request(u,{cache:"reload"})).catch(()=>{})))).then(()=>self.skipWaiting())));\n'
        'self.addEventListener("activate",e=>e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==CACHE_NAME).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));\n'
        'self.addEventListener("fetch",e=>{const r=e.request;if(r.method!=="GET")return;const u=new URL(r.url);if(u.origin!==self.location.origin||u.pathname.startsWith("/r/")||u.pathname.startsWith("/api/"))return;'
        'if(u.pathname.endsWith(".css")||u.pathname.endsWith(".js")||u.pathname.endsWith(".svg")||u.pathname.endsWith(".png")||u.pathname.endsWith("manifest.json")){e.respondWith(caches.match(r).then(h=>h||fetch(r).then(res=>{if(res&&res.ok){const cl=res.clone();caches.open(CACHE_NAME).then(c=>c.put(r,cl)).catch(()=>{});}return res;})));return;}'
        'if(r.mode==="navigate"||(r.headers.get("Accept")||"").includes("text/html")){e.respondWith(fetch(r).then(res=>{if(res&&res.ok&&!res.redirected){const cl=res.clone();caches.open(CACHE_NAME).then(c=>c.put(r,cl)).catch(()=>{});}return res;}).catch(()=>caches.match(r).then(h=>h||caches.match("/index.html")||caches.match("/404.html"))));}});\n',
        encoding="utf-8",
    )

    _write_cf_redirect_function(Path(__file__).resolve().parent.parent, items)

    pages_count = 4 + len(extra_pages) + len(GENRES) + 1
    print(f"[OK] Built static hub in {site_dir}: items={len(items)} home={len(home_items)} collector={len(collector_items)} gallery={gallery_cnt} filtered={len(raw_items) - len(items)} drops={len(drops)} pages={pages_count} trending={len(trending)}")
    print(f"[SUMMARY] ok=True items={len(items)} home={len(home_items)} gallery={gallery_cnt} drops={len(drops)} pages={pages_count}")
    return {"ok": True, "items": len(items), "home_items": len(home_items), "gallery": gallery_cnt, "drops": len(drops), "pages": pages_count}


if __name__ == "__main__":
    res = build_static_hub()
    sys.exit(0 if res.get("ok") else 1)
