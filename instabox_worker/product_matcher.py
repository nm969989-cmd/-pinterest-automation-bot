"""
product_matcher.py — Playwright Amazon Auto-Swap & Product Matcher
===================================================================
Used by instabox_worker/scraper.py when:
  - A tracked link is verified out-of-stock / HTTP 404 (Auto-Swap), OR
  - A tracked link has a generic title ("Anime", "Anime Merchandise", etc.)
    or search URL (Auto-Match).

Strategy:
  1. Search Amazon with the pin's anime name (+ merch/figure/manga keywords).
  2. Inspect top direct /dp/<ASIN> candidates using Chromium; pick the first
     verified in-stock product with a real price (> 0) and no CAPTCHA.
  3. Fall back to a clean tagged Amazon search URL only if no direct /dp/
     product passes verification.
"""

import os
import re
import urllib.parse

MIN_PRICE_USD = float(os.environ.get("MIN_PRICE_USD", "3"))
MAX_PRICE_USD = float(os.environ.get("MAX_PRICE_USD", "25"))

GENERIC_TITLES = {
    "",
    "anime",
    "anime merch",
    "anime merchandise",
    "anime art",
    "anime poster",
    "anime product",
    "unknown",
}
ASIN_RE = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})")
CAPTCHA_MARKERS = (
    "enter the characters you see below",
    "make sure you're not a robot",
    "sorry, we just need to make sure you're not a robot",
)
OUT_OF_STOCK_MARKERS = (
    "currently unavailable",
    "out of stock",
    "temporarily out of stock",
    "sold out",
    "we couldn't find that page",
)


def is_generic_title(title: str) -> bool:
    return (title or "").strip().lower() in GENERIC_TITLES


def build_tagged_search_url(anime_name: str, affiliate_tag: str) -> str:
    clean_anime = (anime_name or "anime").strip()
    if clean_anime.lower() in ("anime", "unknown", ""):
        query = "anime hoodie keychain stickers poster"
    else:
        query = f"{clean_anime} hoodie keychain stickers poster"
    q = urllib.parse.quote_plus(query)
    tag = (affiliate_tag or "animeasthet-20").strip()
    return f"https://www.amazon.com/s?k={q}&tag={urllib.parse.quote_plus(tag)}&sort=review-rank"


def _clean_product_title(raw: str, anime_name: str) -> str:
    t = re.sub(r"\s+", " ", (raw or "").strip())
    for suffix in (": Amazon.com", ": Amazon.de", ": Amazon.in", ": Amazon.co.uk"):
        if suffix in t:
            t = t.split(suffix, 1)[0].strip()
    return t[:140] if len(t) >= 6 else f"{anime_name} Collectible Merch"


def _extract_product_image_url(page) -> str:
    """Extract best Amazon product image URL from #landingImage or og:image."""
    try:
        url = page.evaluate(
            """() => {
                const img = document.querySelector('#landingImage');
                if (img) {
                    const hi = img.getAttribute('data-old-hires');
                    if (hi && hi.startsWith('http')) return hi;
                    const dyn = img.getAttribute('data-a-dynamic-image');
                    if (dyn) {
                        try {
                            const obj = JSON.parse(dyn);
                            const keys = Object.keys(obj || {}).filter(k => k.startsWith('http'));
                            if (keys.length) return keys[0];
                        } catch (e) {}
                    }
                    if (img.src && img.src.startsWith('http')) return img.src;
                }
                const og = document.querySelector('meta[property="og:image"]');
                if (og && og.content && og.content.startsWith('http')) return og.content;
                return '';
            }"""
        )
        return str(url or "").strip()
    except Exception:
        return ""


def find_verified_replacement(
    page,
    anime_name: str,
    affiliate_tag: str,
    extract_price_fn,
    max_candidates: int = 3,
    exclude_url: str = "",
) -> dict:
    """
    Search Amazon for a verified in-stock direct /dp/ product matching `anime_name`.
    Returns {"target_url": str, "matched_title": str, "price": float|None, "image_url": str, "direct": bool}.
    """
    search_url = build_tagged_search_url(anime_name, affiliate_tag)
    tag = (affiliate_tag or "animeasthet-20").strip()
    exclude_asin = ""
    em = ASIN_RE.search(exclude_url or "")
    if em:
        exclude_asin = em.group(1)

    try:
        resp = page.goto(search_url, wait_until="domcontentloaded", timeout=12000)
        if not resp or resp.status >= 400:
            return {
                "target_url": search_url,
                "matched_title": "",
                "price": None,
                "image_url": "",
                "direct": False,
            }
        body = (page.inner_text("body") or "")[:12000].lower()
        if any(m in body for m in CAPTCHA_MARKERS):
            return {
                "target_url": search_url,
                "matched_title": "",
                "price": None,
                "image_url": "",
                "direct": False,
            }

        hrefs = page.evaluate(
            """() => Array.from(document.querySelectorAll('a[href*="/dp/"]'))
                .map(a => a.getAttribute('href') || '')
                .slice(0, 25)"""
        )
    except Exception:
        return {
            "target_url": search_url,
            "matched_title": "",
            "price": None,
            "image_url": "",
            "direct": False,
        }

    seen = set()
    candidates = []
    for href in hrefs or []:
        m = ASIN_RE.search(href)
        if not m:
            continue
        asin = m.group(1)
        if asin == exclude_asin or asin in seen:
            continue
        seen.add(asin)
        candidates.append(asin)
        if len(candidates) >= max_candidates:
            break

    best_fallback = None
    for asin in candidates:
        cand_url = f"https://www.amazon.com/dp/{asin}?tag={urllib.parse.quote_plus(tag)}&linkCode=ogi&th=1&psc=1"
        try:
            r2 = page.goto(cand_url, wait_until="domcontentloaded", timeout=12000)
            if not r2 or r2.status >= 400:
                continue
            body_text = (page.inner_text("body") or "")[:15000]
            lower = body_text.lower()
            if any(m in lower for m in CAPTCHA_MARKERS):
                break
            if any(m in lower for m in OUT_OF_STOCK_MARKERS):
                continue
            price = extract_price_fn(page, body_text)
            if price is None or price <= 0:
                continue
            title = _clean_product_title(page.title(), anime_name)
            img_url = _extract_product_image_url(page)
            entry = {
                "target_url": cand_url,
                "matched_title": title,
                "price": price,
                "image_url": img_url,
                "direct": True,
            }
            if MIN_PRICE_USD <= price <= MAX_PRICE_USD:
                return entry
            if best_fallback is None or price < best_fallback["price"]:
                best_fallback = entry
        except Exception:
            continue

    if best_fallback is not None:
        return best_fallback

    return {
        "target_url": search_url,
        "matched_title": "",
        "price": None,
        "image_url": "",
        "direct": False,
    }
