"""
catalog_policy.py — Pure Zero-I/O Policy Single Source of Truth (Pass 28/29)
============================================================================
Centralizes affiliate tags, FX rates, partner links, trusted redirect host
allowlists, code validators, category routing, pure decision thresholds,
combo bundle definitions, trending spotlight selection, sparkline bucketing/
SVG rendering, cross-store gap evaluation, and the explicit opt-in
`amazon_price_tracking_approved()` env gate.

Zero network calls, zero database I/O, zero import-time config/env side effects.
"""

from __future__ import annotations

import html
import math
import os
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol, runtime_checkable

TAG_IN = "animeasthet06-21"
TAG_US = "animeasthet-20"

_DEFAULT_FX_RATES_INR: dict[str, float] = {
    "INR": 1.0,
    "USD": 93.70,
    "EUR": 99.45,
    "GBP": 118.50,
    "CAD": 68.50,
    "JPY": 0.62,
}

_DEFAULT_EXCLUDED_LEGACY_CODES: frozenset[str] = frozenset({
    "dp_B0FPJ1YNDR",
    "dp_B0GPNQ2D7C",
    "dp_B0C86793PS",
    "dp_B0FFSJPWT8",
})

try:
    from lowprice_catalog import EXCLUDED_LEGACY_CODES as _LPC_EXCLUDED
    from lowprice_catalog import FX_RATES_INR as _LPC_FX

    FX_RATES_INR: dict[str, float] = dict(_DEFAULT_FX_RATES_INR)
    FX_RATES_INR.update({str(k).upper(): float(v) for k, v in _LPC_FX.items()})
    EXCLUDED_LEGACY_CODES: frozenset[str] = frozenset(_LPC_EXCLUDED)
except Exception:
    FX_RATES_INR = dict(_DEFAULT_FX_RATES_INR)
    EXCLUDED_LEGACY_CODES = _DEFAULT_EXCLUDED_LEGACY_CODES

# Canonical FX conversion table (Pass 29 alias covering INR, USD, EUR, GBP, CAD, JPY).
FX_TO_INR: dict[str, float] = dict(FX_RATES_INR)

_IST = timezone(timedelta(hours=5, minutes=30))
_TRUTHY_ENV = frozenset({"1", "true", "yes"})
_AMAZON_MAX_AGE_SECONDS = 24 * 3600

PARTNER_URLS: dict[str, str] = {
    "earnkaro": "https://fktr.in/9VWVvVb",
    "flipkart": "https://fktr.in/9VWVvVb",
    "grabcash": "https://grbcsh.in/f3louxs",
}

# Exact 18-host allowlist matching functions/r/[code].js ALLOWED_REDIRECT_HOSTS.
TRUSTED_REDIRECT_HOSTS: frozenset[str] = frozenset({
    "amazon.in",
    "www.amazon.in",
    "amazon.com",
    "www.amazon.com",
    "fktr.in",
    "flipkart.com",
    "www.flipkart.com",
    "grbcsh.in",
    "ajio.com",
    "www.ajio.com",
    "myntra.com",
    "www.myntra.com",
    "bewakoof.com",
    "www.bewakoof.com",
    "thesouledstore.com",
    "www.thesouledstore.com",
    "displate.com",
    "animanoizing.pages.dev",
})

_DP_CODE_RE = re.compile(r"^dp_[A-Z0-9]{10}$")
_ROUTE_CODE_RE = re.compile(r"^[a-zA-Z0-9_-]{3,40}$")
_KV_KEY_RE = re.compile(r"^(?:__(?:partner|store):[a-z0-9_-]{2,32}|__geo:(?:in|us|intl):[a-zA-Z0-9_-]{3,40}|[a-zA-Z0-9_-]{3,40})$")
_TEE_WORD_RE = re.compile(r"\btee(?:s)?\b")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

# Canonical anonymous site event allowlist (matches Cloudflare D1 functions/_shared/edge_utils.js).
ALLOWED_SITE_EVENT_TYPES: tuple[str, ...] = (
    "pageview",
    "search",
    "zero_search",
    "buy_click",
    "oos_report",
    "page_not_found",
    "redirect_click",
)

_STORE_KEY_ALIASES: dict[str, str] = {
    "amazon": "amazon",
    "amazon_in": "amazon_in",
    "amazonin": "amazon_in",
    "amzn_in": "amazon_in",
    "amazon_us": "amazon_us",
    "amazonus": "amazon_us",
    "amazon_com": "amazon_us",
    "amzn_us": "amazon_us",
    "amazon_de": "amazon_de",
    "amzn_de": "amazon_de",
    "amazon_uk": "amazon_uk",
    "amazon_co_uk": "amazon_uk",
    "amzn_uk": "amazon_uk",
    "amazon_ca": "amazon_ca",
    "amzn_ca": "amazon_ca",
    "amazon_jp": "amazon_jp",
    "amazon_co_jp": "amazon_jp",
    "amzn_jp": "amazon_jp",
    "flipkart": "flipkart",
    "flipkart_com": "flipkart",
    "fktr_in": "flipkart",
    "ajio": "ajio",
    "ajio_com": "ajio",
    "myntra": "myntra",
    "myntra_com": "myntra",
    "bewakoof": "bewakoof",
    "bewakoof_com": "bewakoof",
    "thesouledstore": "thesouledstore",
    "thesouledstore_com": "thesouledstore",
    "displate": "displate",
    "displate_com": "displate",
    "grabcash": "grabcash",
    "grabcash_in": "grabcash",
    "grbcsh_in": "grabcash",
    "earnkaro": "earnkaro",
    "earnkaro_com": "earnkaro",
    "extrape": "extrape",
    "cuelinks": "cuelinks",
}


@runtime_checkable
class MetadataStore(Protocol):
    """Shared key-value metadata persistence protocol (used by loop_runner & edge_sync)."""

    def get(self, key: str, default: str = "") -> str: ...
    def set(self, key: str, value: str) -> None: ...


def validate_site_event_type(event_type: str) -> bool:
    """Return True if event_type is in ALLOWED_SITE_EVENT_TYPES."""
    if not isinstance(event_type, str):
        return False
    return event_type.strip().lower() in ALLOWED_SITE_EVENT_TYPES


def canonical_store_key(name: str) -> str:
    """Normalize store/merchant names (e.g. 'Amazon IN', 'amazon.in', 'amazon_in' -> 'amazon_in')."""
    raw = str(name or "").strip().lower()
    if not raw:
        return ""
    slug = _NON_ALNUM_RE.sub("_", raw).strip("_")
    if not slug:
        return ""
    if slug.startswith("www_"):
        slug = slug[4:]
    return _STORE_KEY_ALIASES.get(slug, slug)


def is_amazon_merchant(merchant: str) -> bool:
    """Return True if merchant refers to an Amazon storefront."""
    key = canonical_store_key(merchant)
    return key == "amazon" or key.startswith("amazon_") or key.startswith("amzn")

CATEGORY_FALLBACK_PATHS: dict[str, str] = {
    "hoodies": "/deals/hoodies",
    "dresses": "/deals/dresses",
    "keychains": "/deals/keychains",
    "wall-stickers": "/deals/wall-stickers",
    "wall-paint": "/deals/wall-paint",
    "desk-setup": "/deals/desk-setup",
}

# Canonical definitions matching site/deals/combos.html real dp_* codes.
COMBO_BUNDLES: list[dict[str, Any]] = [
    {
        "id": "hostel",
        "title": "Hostel Room Setup Under ₹999",
        "threshold_inr": 999.0,
        "codes": [
            "dp_B0HJNLV2ZB",
            "dp_B0GWMQ1Z29",
            "dp_B0HMY7S9N8",
            "dp_B07F8QY2KR",
        ],
        "optional_codes": [],
    },
    {
        "id": "gift499",
        "title": "Anime Gift Box Under ₹499",
        "threshold_inr": 499.0,
        "codes": [
            "dp_B0HBBJMMK8",
            "dp_B0F9MHD74P",
            "dp_B09NCHMDTN",
        ],
        "optional_codes": ["dp_B0HKK2HMVV"],
    },
    {
        "id": "winter",
        "title": "Winter Hoodie + Keychain Combo",
        "threshold_inr": 999.0,
        "codes": [
            "dp_B0CY47CGV5",
            "dp_B0HC827K6L",
        ],
        "optional_codes": ["dp_B0D87Q2K4P"],
    },
]


def is_valid_dp_code(code: str) -> bool:
    """Return True if code matches canonical Amazon /dp/ route format dp_<10 alnum>."""
    return isinstance(code, str) and bool(_DP_CODE_RE.fullmatch(code.strip()))


def is_valid_route_code(code: str) -> bool:
    """Return True if code matches safe /r/<code> KV route key format."""
    if not isinstance(code, str):
        return False
    clean = code.strip()
    if ".." in clean:
        return False
    return bool(_ROUTE_CODE_RE.fullmatch(clean))


def is_valid_kv_key(key: str) -> bool:
    """Return True for valid route codes or __partner:<name> / __store:<cat> control keys."""
    if not isinstance(key, str):
        return False
    clean = key.strip()
    if ".." in clean:
        return False
    return bool(_KV_KEY_RE.fullmatch(clean))


def _host_matches_allowed(hostname: str, allowed_host: str) -> bool:
    h = hostname.lower().rstrip(".")
    a = allowed_host.lower().rstrip(".")
    return h == a or h.endswith("." + a)


def is_trusted_redirect_url(url: str) -> bool:
    """Validate HTTPS redirect URL against the 18-host allowlist (no creds, <=2048 chars)."""
    if not isinstance(url, str):
        return False
    trimmed = url.strip()
    if not trimmed or len(trimmed) > 2048:
        return False
    try:
        parsed = urllib.parse.urlsplit(trimmed)
    except Exception:
        return False
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return any(_host_matches_allowed(host, allowed) for allowed in TRUSTED_REDIRECT_HOSTS)


def ensure_amazon_in_tag(url: str, tag: str = TAG_IN) -> str:
    """Ensure an amazon.in URL carries the expected Associates tag query parameter."""
    raw = str(url or "").strip()
    if not raw:
        return raw
    clean_tag = str(tag or TAG_IN).strip() or TAG_IN
    try:
        parsed = urllib.parse.urlsplit(raw)
        host = (parsed.hostname or "").lower()
        if not (host == "amazon.in" or host.endswith(".amazon.in")):
            return raw
        params = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        new_params = [(k, v) for k, v in params if k.lower() != "tag"]
        new_params.append(("tag", clean_tag))
        return urllib.parse.urlunsplit((
            parsed.scheme or "https",
            parsed.netloc,
            parsed.path,
            urllib.parse.urlencode(new_params),
            "",
        ))
    except Exception:
        return raw


_ANIME_SERIES_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Jujutsu Kaisen", ("jujutsu kaisen", "jjk", "gojo", "sukuna", "megumi", "yuji", "itadori", "nobara", "toji", "geto")),
    ("One Piece", ("one piece", "luffy", "zoro", "sanji", "nami", "ace", "shanks", "chopper", "straw hat", "gear 5")),
    ("Naruto", ("naruto", "sasuke", "itachi", "madara", "kakashi", "akatsuki", "sharingan", "uchiha", "minato", "obito", "hinata")),
    ("Attack On Titan", ("attack on titan", "shingeki", "aot", "eren", "yeager", "levi", "mikasa", "armin")),
    ("Demon Slayer", ("demon slayer", "kimetsu", "tanjiro", "nezuko", "zenitsu", "inosuke", "rengoku", "muzan")),
    ("Solo Leveling", ("solo leveling", "sung jinwoo", "jin-woo", "igris", "shadow monarch")),
    ("Chainsaw Man", ("chainsaw man", "denji", "makima", "pochita")),
    ("Dragon Ball", ("dragon ball", "dbz", "goku", "vegeta", "gohan", "broly", "saiyan")),
    ("Bleach", ("bleach", "ichigo", "aizen", "renji", "rukia", "bankai")),
    ("My Hero Academia", ("my hero academia", "mha", "boku no hero", "deku", "midoriya", "bakugo", "todoroki", "all might")),
    ("Hunter x Hunter", ("hunter x hunter", "hxh", "killua", "gon", "hisoka", "kurapika")),
    ("Death Note", ("death note", "light yagami", "ryuk", "misa amane")),
    ("Spy x Family", ("spy x family", "anya forger", "loid", "yor forger")),
    ("Tokyo Revengers", ("tokyo revengers", "mikey", "draken", "takemichi")),
    ("Blue Lock", ("blue lock", "isagi", "bachira", "rin itoshi", "nagi")),
    ("Berserk", ("berserk", "guts", "griffith", "brand of sacrifice")),
    ("Kaiju No. 8", ("kaiju no 8", "kaiju no. 8", "kafka hibino")),
    ("Haikyuu", ("haikyuu", "hinata shoyo", "kageyama", "karasuno")),
    ("JoJo's Bizarre Adventure", ("jojo", "jotaro", "dio brando")),
    ("Evangelion", ("evangelion", "eva-01", "shinji", "asuka")),
)


def infer_anime_series(text: str) -> str:
    """Infer canonical anime series name from a title/label, or '' if unknown."""
    low = str(text or "").strip().lower()
    if not low:
        return ""
    for series, keywords in _ANIME_SERIES_PATTERNS:
        for kw in keywords:
            if len(kw) <= 3:
                if re.search(rf"\b{re.escape(kw)}\b", low):
                    return series
            elif kw in low:
                return series
    return ""


def infer_merch_category(title: str) -> str:
    """Deterministically infer merch category slug from a product title."""
    t = str(title or "").strip().lower()
    if not t:
        return "under-999"
    if any(k in t for k in ("hoodie", "sweatshirt")):
        return "hoodies"
    if any(k in t for k in ("keychain", "key chain", "key ring", "keyring", "bag charm")):
        return "keychains"
    if any(k in t for k in ("desk mat", "mouse pad", "mousepad", "lamp", "led light", "night light")):
        return "desk-setup"
    if any(k in t for k in ("sticker", "decal", "collage")):
        return "wall-stickers"
    if any(k in t for k in ("framed", "wall art", "wall painting", "painting", "canvas", "poster", "split wall", "banner", "tapestry")):
        return "wall-paint"
    if any(k in t for k in ("t-shirt", "tshirt", "dress", "cosplay", "cloak", "kimono", "shirt", "jacket")) or _TEE_WORD_RE.search(t):
        return "dresses"
    if any(k in t for k in ("figure", "figurine", "statue", "action figure", "plush", "bobblehead", "nendoroid")):
        return "under-999"
    return "under-999"


def category_fallback_path(cat: str) -> str:
    """Map a merch category slug to its canonical 302 fallback path on animanoizing."""
    key = str(cat or "").strip().lower()
    return CATEGORY_FALLBACK_PATHS.get(key, "/deals/under-999")


def evaluate_store_winner(
    stats_14d: dict[str, dict[str, int]],
    min_clicks: int = 20,
    min_ratio: float = 2.0,
) -> dict[str, dict[str, Any]]:
    """
    Evaluate 14-day click shares per category to find store winners.
    Strictly sets auto_eligible=False when leader_clicks < min_clicks or ratio < min_ratio.
    """
    results: dict[str, dict[str, Any]] = {}
    if not isinstance(stats_14d, dict):
        return results
    req_clicks = max(1, int(min_clicks))
    req_ratio = max(1.0, float(min_ratio))

    for cat, store_counts in stats_14d.items():
        if not isinstance(store_counts, dict):
            continue
        cleaned = []
        for store, cnt in store_counts.items():
            try:
                val = max(0, int(cnt or 0))
            except (TypeError, ValueError):
                val = 0
            cleaned.append((str(store).strip().lower(), val))
        cleaned.sort(key=lambda pair: (pair[1], pair[0]), reverse=True)

        if not cleaned or cleaned[0][1] <= 0:
            results[str(cat)] = {
                "winner": "",
                "leader_clicks": 0,
                "runner_up_clicks": 0,
                "ratio": 0.0,
                "auto_eligible": False,
            }
            continue

        winner_store, leader_clicks = cleaned[0]
        runner_up_clicks = cleaned[1][1] if len(cleaned) > 1 else 0
        if runner_up_clicks > 0:
            ratio = round(leader_clicks / runner_up_clicks, 2)
        else:
            ratio = float(leader_clicks)

        auto_eligible = bool(leader_clicks >= req_clicks and ratio >= req_ratio)
        results[str(cat)] = {
            "winner": winner_store,
            "leader_clicks": leader_clicks,
            "runner_up_clicks": runner_up_clicks,
            "ratio": ratio,
            "auto_eligible": auto_eligible,
        }
    return results


def is_true_30d_low(
    last_price: float | None,
    min_30d_price: float | None,
    prev_price: float | None = None,
) -> bool:
    """Return True only when last_price is a verified real <= 30-day historical low."""
    try:
        if last_price is None or min_30d_price is None:
            return False
        cur = float(last_price)
        low30 = float(min_30d_price)
        if not (math.isfinite(cur) and math.isfinite(low30)):
            return False
        if cur <= 0 or low30 <= 0:
            return False
        if cur > low30 + 1e-6:
            return False
        if prev_price is not None:
            prev = float(prev_price)
            if math.isfinite(prev) and prev > 0 and cur >= prev - 1e-6:
                return False
        return True
    except (TypeError, ValueError):
        return False


def should_archive_3strike(
    fail_count: int,
    first_fail_age_hours: float,
    is_soft_error: bool = False,
) -> bool:
    """
    True only after >= 3 real consecutive dead/404 strikes spanning >= 72 hours.
    Never archives on soft errors (HTTP 503, 429, CAPTCHA/robot-check pages).
    """
    if is_soft_error:
        return False
    try:
        return int(fail_count or 0) >= 3 and float(first_fail_age_hours or 0.0) >= 72.0
    except (TypeError, ValueError):
        return False


def should_trip_partner_breaker(fail_count: int, is_soft_error: bool = False) -> bool:
    """Trip partner KV circuit-breaker only after >= 2 real consecutive failures."""
    if is_soft_error:
        return False
    try:
        return int(fail_count or 0) >= 2
    except (TypeError, ValueError):
        return False


def should_trip_incident_freeze(
    failed_edge_checks: int,
    drop_pct_2h: float | None = None,
) -> bool:
    """Trip auto-freeze on >= 3 failed edge checks or > 70% 2-hour click drop."""
    try:
        if int(failed_edge_checks or 0) >= 3:
            return True
        if drop_pct_2h is not None:
            drop = float(drop_pct_2h)
            if math.isfinite(drop) and drop > 70.0:
                return True
        return False
    except (TypeError, ValueError):
        return False


def compute_bundle_totals(
    combo_bundles: list[dict[str, Any]] | None,
    price_map: dict[str, Any],
) -> list[dict[str, Any]]:
    """
    Compute live combined INR totals, MRP sums, savings, and is_drop flags
    for each combo bundle strictly from real SQLite prices.
    price_map accepts {code: float} or {code: {"last_price": float, "prev_price": float, ...}}.
    """
    bundles = combo_bundles if combo_bundles is not None else COMBO_BUNDLES
    out: list[dict[str, Any]] = []
    if not isinstance(price_map, dict):
        price_map = {}

    for bundle in bundles:
        if not isinstance(bundle, dict):
            continue
        bid = str(bundle.get("id") or "").strip()
        title = str(bundle.get("title") or bid).strip()
        codes = [str(c).strip() for c in (bundle.get("codes") or []) if str(c).strip()]
        threshold = bundle.get("threshold_inr")

        total_inr = 0.0
        mrp_sum_inr = 0.0
        missing_codes: list[str] = []
        any_price_drop = False
        has_mrp = False

        for code in codes:
            raw = price_map.get(code)
            price = None
            mrp = None
            item_drop = False
            if isinstance(raw, dict):
                try:
                    if raw.get("last_price") not in (None, ""):
                        price = float(raw["last_price"])
                except (TypeError, ValueError):
                    price = None
                try:
                    if raw.get("prev_price") not in (None, ""):
                        mrp = float(raw["prev_price"])
                except (TypeError, ValueError):
                    mrp = None
                item_drop = bool(raw.get("is_price_drop"))
            elif raw not in (None, ""):
                try:
                    price = float(raw)
                except (TypeError, ValueError):
                    price = None

            if price is None or not math.isfinite(price) or price <= 0:
                missing_codes.append(code)
                continue

            total_inr += price
            if mrp is not None and math.isfinite(mrp) and mrp > 0:
                mrp_sum_inr += max(mrp, price)
                has_mrp = True
                if mrp > price:
                    item_drop = True
            else:
                mrp_sum_inr += price
            if item_drop:
                any_price_drop = True

        total_inr = round(total_inr, 2)
        mrp_sum_inr = round(mrp_sum_inr, 2)
        savings_inr = round(max(0.0, mrp_sum_inr - total_inr), 2) if has_mrp else 0.0
        under_threshold = (
            bool(not missing_codes and total_inr > 0 and total_inr <= float(threshold))
            if threshold is not None
            else False
        )
        is_drop = bool(not missing_codes and total_inr > 0 and (any_price_drop or savings_inr > 0))
        out.append({
            "id": bid,
            "title": title,
            "codes": codes,
            "total_inr": total_inr,
            "mrp_sum_inr": mrp_sum_inr,
            "savings_inr": savings_inr,
            "missing_codes": missing_codes,
            "under_threshold": under_threshold,
            "is_drop": is_drop,
        })
    return out


def pick_trending_spotlight(
    trending_names: list[str],
    candidates: list[dict[str, Any]],
    clicks_7d: dict[str, int] | None = None,
) -> dict[str, Any] | None:
    """
    Pick the best matching in-stock dp_* deal for the Homepage Spotlight.
    Returns None when no candidate matches any trending anime name.
    """
    if not trending_names or not candidates:
        return None
    click_map = clicks_7d if isinstance(clicks_7d, dict) else {}
    norm_trends = [str(n or "").strip().lower() for n in trending_names if str(n or "").strip()]
    if not norm_trends:
        return None

    matched: list[tuple[tuple[int, int, float, float], dict[str, Any]]] = []
    for idx, cand in enumerate(candidates):
        if not isinstance(cand, dict):
            continue
        code = str(cand.get("code") or "").strip()
        if not is_valid_dp_code(code) or code in EXCLUDED_LEGACY_CODES:
            continue
        if cand.get("archived"):
            continue
        if cand.get("in_stock") in (0, False):
            continue

        anime_low = str(cand.get("anime_name") or "").strip().lower()
        title_low = str(cand.get("title") or "").strip().lower()
        best_rank = None
        for t_idx, trend in enumerate(norm_trends):
            if trend in anime_low or trend in title_low:
                best_rank = t_idx
                break
        if best_rank is None:
            continue

        clicks = int(click_map.get(code, 0) or 0)
        try:
            drop_pct = float(cand.get("drop_pct") or 0.0)
        except (TypeError, ValueError):
            drop_pct = 0.0
        try:
            price = float(cand.get("last_price") or 999999.0)
        except (TypeError, ValueError):
            price = 999999.0

        # Prioritize higher 7d clicks, earlier trend rank, bigger drop %, lower price.
        score = (clicks, -best_rank, drop_pct, -price)
        matched.append((score, cand))

    if not matched:
        return None
    matched.sort(key=lambda pair: pair[0], reverse=True)
    return matched[0][1]


def amazon_price_tracking_approved() -> bool:
    """
    Return True only when AMAZON_PRICE_TRACKING_APPROVED is explicitly opted in
    (truthy values: '1', 'true', 'yes'; default False per Amazon.in §31).
    """
    raw = os.environ.get("AMAZON_PRICE_TRACKING_APPROVED", "")
    return str(raw).strip().lower() in _TRUTHY_ENV


def to_inr(amount: Any, currency: str = "INR") -> float | None:
    """Convert a positive finite price amount from currency to INR via FX_TO_INR."""
    if amount is None or isinstance(amount, bool):
        return None
    if isinstance(amount, str) and not amount.strip():
        return None
    try:
        val = float(amount)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(val) or val <= 0:
        return None
    cur = str(currency or "INR").strip().upper() or "INR"
    rate = FX_TO_INR.get(cur)
    if rate is None or not math.isfinite(rate) or rate <= 0:
        return None
    return round(val * rate, 2)


def _parse_ts(ts: Any) -> datetime | None:
    """Parse an ISO-8601 string, epoch seconds (or ms), or datetime to UTC datetime."""
    if ts is None or isinstance(ts, bool):
        return None
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            return ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)
    if isinstance(ts, (int, float)):
        val = float(ts)
        if not math.isfinite(val):
            return None
        if abs(val) > 1e12:
            val /= 1000.0
        try:
            return datetime.fromtimestamp(val, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(ts, str):
        raw = ts.strip()
        if not raw:
            return None
        try:
            num = float(raw)
            if math.isfinite(num):
                if abs(num) > 1e12:
                    num /= 1000.0
                return datetime.fromtimestamp(num, tz=timezone.utc)
        except ValueError:
            pass
        iso = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        try:
            dt = datetime.fromisoformat(iso)
        except ValueError:
            return None
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    return None


def _format_ist(dt_utc: datetime) -> str:
    return dt_utc.astimezone(_IST).strftime("%Y-%m-%d %H:%M IST")


def _format_inr_label(val: float) -> str:
    return f"₹{int(round(val)):,}"


def _is_amazon_store(name: str) -> bool:
    return is_amazon_merchant(name)


def bucket_sparkline(
    points: list[dict[str, Any]] | None,
    days: int = 30,
    width: int = 160,
    height: int = 40,
) -> dict[str, Any]:
    """
    Pure function normalizing [{"ts": iso_or_epoch, "price": float}, ...] into
    daily IST buckets over the trailing `days` window (relative to latest point).
    Safe for empty/invalid input.
    """
    empty: dict[str, Any] = {
        "points": [],
        "min": None,
        "max": None,
        "latest": None,
        "checked_ist": "",
        "svg_points": "",
    }
    if not points:
        return empty

    by_day: dict[str, tuple[datetime, float]] = {}
    for item in points:
        if not isinstance(item, dict):
            continue
        dt = _parse_ts(item.get("ts") if "ts" in item else item.get("checked_at"))
        if dt is None:
            continue
        raw_price = item.get("price")
        cur = item.get("currency")
        if cur:
            price = to_inr(raw_price, cur)
        else:
            price = to_inr(raw_price, "INR")
        if price is None:
            continue
        day_key = dt.astimezone(_IST).strftime("%Y-%m-%d")
        prev = by_day.get(day_key)
        if prev is None or dt >= prev[0]:
            by_day[day_key] = (dt, price)

    if not by_day:
        return empty

    latest_dt = max(entry[0] for entry in by_day.values())
    try:
        span_days = max(1, int(days))
    except (TypeError, ValueError):
        span_days = 30

    cutoff_date = latest_dt.astimezone(_IST).date() - timedelta(days=span_days - 1)
    sorted_days = [
        (day_key, val[0], val[1])
        for day_key, val in sorted(by_day.items())
        if datetime.strptime(day_key, "%Y-%m-%d").date() >= cutoff_date
    ]
    if not sorted_days:
        return empty

    prices = [row[2] for row in sorted_days]
    min_p = round(min(prices), 2)
    max_p = round(max(prices), 2)
    latest_p = round(prices[-1], 2)
    checked_ist = _format_ist(sorted_days[-1][1])

    w = max(10.0, float(width))
    h = max(10.0, float(height))
    pad_x = 2.0
    pad_y = 3.0
    usable_w = max(1.0, w - 2.0 * pad_x)
    usable_h = max(1.0, h - 2.0 * pad_y)
    span_p = max_p - min_p
    count = len(sorted_days)

    coords: list[str] = []
    for idx, (_, _, price) in enumerate(sorted_days):
        if count == 1:
            x = w / 2.0
        else:
            x = pad_x + (usable_w * idx) / (count - 1)
        if span_p <= 1e-9:
            y = h / 2.0
        else:
            y = pad_y + usable_h * (1.0 - (price - min_p) / span_p)
        coords.append(f"{x:.1f},{y:.1f}")

    return {
        "points": [{"d": day_key, "p": round(price, 2)} for day_key, _, price in sorted_days],
        "min": min_p,
        "max": max_p,
        "latest": latest_p,
        "checked_ist": checked_ist,
        "svg_points": " ".join(coords),
    }


def evaluate_cross_store_gap(
    snapshots: list[dict[str, Any]] | None,
    min_gap_pct: float = 8.0,
    min_gap_inr: float = 50.0,
    now_ts: Any = None,
) -> dict[str, Any] | None:
    """
    Compare latest fresh store prices normalized to INR.
    Drops stale Amazon.in snapshots (> 24h old per Amazon.in §11(13)).
    Returns neutral factual ASCI-compliant gap metadata, or None.
    """
    if not snapshots:
        return None

    now_dt = _parse_ts(now_ts) or datetime.now(timezone.utc)
    latest_by_store: dict[str, tuple[datetime | None, str, float]] = {}

    for snap in snapshots:
        if not isinstance(snap, dict):
            continue
        if snap.get("in_stock") in (0, False):
            continue
        raw_store = snap.get("merchant") or snap.get("store") or ""
        store_label = str(raw_store).strip()
        if not store_label:
            continue
        store_key = canonical_store_key(store_label)
        if not store_key:
            continue
        price_inr = to_inr(snap.get("price"), snap.get("currency") or "INR")
        if price_inr is None:
            continue

        snap_dt = _parse_ts(snap.get("ts") if "ts" in snap else snap.get("checked_at"))
        if _is_amazon_store(store_key):
            if snap_dt is None:
                continue
            age_s = (now_dt - snap_dt).total_seconds()
            if age_s > _AMAZON_MAX_AGE_SECONDS:
                continue

        existing = latest_by_store.get(store_key)
        if existing is None:
            latest_by_store[store_key] = (snap_dt, store_label, price_inr)
        else:
            prev_dt = existing[0]
            if snap_dt is not None and (prev_dt is None or snap_dt >= prev_dt):
                latest_by_store[store_key] = (snap_dt, store_label, price_inr)

    if len(latest_by_store) < 2:
        return None

    entries = list(latest_by_store.values())
    entries.sort(key=lambda row: (row[2], row[1].lower()))
    low_dt, low_store, low_inr = entries[0]
    high_dt, high_store, high_inr = entries[-1]

    gap_inr = round(high_inr - low_inr, 2)
    gap_pct = round((gap_inr / high_inr) * 100.0, 2) if high_inr > 0 else 0.0
    if gap_inr < float(min_gap_inr) or gap_pct < float(min_gap_pct):
        return None

    ref_dts = [d for d in (low_dt, high_dt) if d is not None]
    checked_dt = max(ref_dts) if ref_dts else now_dt
    checked_ist = _format_ist(checked_dt)

    return {
        "low_store": low_store,
        "low_inr": round(low_inr, 2),
        "high_store": high_store,
        "high_inr": round(high_inr, 2),
        "gap_inr": gap_inr,
        "gap_pct": gap_pct,
        "checked_ist": checked_ist,
        "label": f"{low_store} ₹{int(round(low_inr))} vs {high_store} ₹{int(round(high_inr))} (as of {checked_ist})",
        "disclaimer": "Prices accurate as of timestamp shown; verify live checkout price at store.",
    }


def render_svg_sparkline(
    sparkline_dict: dict[str, Any] | None,
    label_prefix: str = "30-day price trend",
    width: int = 160,
    height: int = 40,
) -> str:
    """
    Render an accessible inline SVG sparkline (role="img", explicit dimensions,
    first-child <title>, matching aria-label, emerald #10B981 polyline).
    Returns "" when fewer than 2 points are present.
    """
    if not isinstance(sparkline_dict, dict):
        return ""
    pts = sparkline_dict.get("points") or []
    svg_points = str(sparkline_dict.get("svg_points") or "").strip()
    if len(pts) < 2 or not svg_points:
        return ""

    min_p = sparkline_dict.get("min")
    max_p = sparkline_dict.get("max")
    latest_p = sparkline_dict.get("latest")
    checked_ist = str(sparkline_dict.get("checked_ist") or "").strip()
    prefix = str(label_prefix or "30-day price trend").strip()

    parts = [prefix]
    stats: list[str] = []
    if min_p is not None:
        stats.append(f"min {_format_inr_label(float(min_p))}")
    if max_p is not None:
        stats.append(f"max {_format_inr_label(float(max_p))}")
    if latest_p is not None:
        stats.append(f"latest {_format_inr_label(float(latest_p))}")
    if stats:
        parts.append(": " + ", ".join(stats))
    if checked_ist:
        parts.append(f" as of {checked_ist}")
    accessible_label = html.escape("".join(parts), quote=True)
    safe_points = html.escape(svg_points, quote=True)
    w = max(10, int(width))
    h = max(10, int(height))

    return (
        f'<svg role="img" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
        f'aria-label="{accessible_label}">'
        f"<title>{accessible_label}</title>"
        f'<polyline fill="none" stroke="#10B981" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round" points="{safe_points}" />'
        f"</svg>"
    )
