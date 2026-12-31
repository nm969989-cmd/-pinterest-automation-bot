"""
catalog_policy.py — Pure Zero-I/O Policy Single Source of Truth (Pass 28)
=========================================================================
Centralizes affiliate tags, FX rates, partner links, trusted redirect host
allowlists, code validators, category routing, pure decision thresholds,
combo bundle definitions, and trending spotlight selection.

Zero network calls, zero database I/O, zero config/env side effects.
"""

from __future__ import annotations

import math
import re
import urllib.parse
from typing import Any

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

    FX_RATES_INR: dict[str, float] = dict(_LPC_FX)
    EXCLUDED_LEGACY_CODES: frozenset[str] = frozenset(_LPC_EXCLUDED)
except Exception:
    FX_RATES_INR = dict(_DEFAULT_FX_RATES_INR)
    EXCLUDED_LEGACY_CODES = _DEFAULT_EXCLUDED_LEGACY_CODES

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
_KV_KEY_RE = re.compile(r"^(?:__(?:partner|store):[a-z0-9_-]{2,32}|[a-zA-Z0-9_-]{3,40})$")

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


def infer_merch_category(title: str) -> str:
    """Deterministically infer merch category slug from a product title."""
    t = str(title or "").strip().lower()
    if not t:
        return "under-999"
    if any(k in t for k in ("hoodie", "sweatshirt")):
        return "hoodies"
    if any(k in t for k in ("keychain", "key chain", "key ring", "keyring", "bag charm")):
        return "keychains"
    if any(k in t for k in ("desk mat", "mouse pad", "mousepad")):
        return "desk-setup"
    if any(k in t for k in ("sticker", "decal", "collage")):
        return "wall-stickers"
    if any(k in t for k in ("framed", "wall art", "wall painting", "painting", "canvas", "poster")):
        return "wall-paint"
    if any(k in t for k in ("t-shirt", "tshirt", "tee", "dress", "cosplay", "cloak", "kimono", "shirt")):
        return "dresses"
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
