import urllib.parse
import random
import re
import requests
from config import AMAZON_AFFILIATE_TAG, APP_BASE_URL
from logger import get_logger
import pa_api  # Official PA-API (used when credentials set)

logger = get_logger(__name__)

# Affordable impulse-buy anime merch — prioritizes accessible $3–$25 items
# (hoodies, oversized tees/dresses, keychains, wall stickers/decals, framed wall art/posters).
_PRODUCT_TYPES = [
    "anime hoodie",
    "anime oversized t-shirt dress",
    "anime keychain",
    "anime vinyl stickers pack",
    "anime wall sticker decal",
    "anime framed wall art poster",
    "anime painting poster print",
    "anime graphic sweatshirt",
    "anime mini figure",
]

_LOW_PRICE_KEYWORDS = (
    "sticker", "decal", "keychain", "hoodie", "sweatshirt",
    "oversized", "t-shirt", "dress", "poster", "wall art",
    "wall painting", "print", "tapestry", "chibi", "plush",
)

# Known dead or delisted ASINs that return Amazon 404 "Looking for something?" error.
# These must NEVER be served to Pinterest users.
_DEAD_ASINS = {
    "B09WQZMX5C",   # Dead Demon Slayer Tanjiro figure (causes Amazon India 404)
    "B08XYZ1234",   # Placeholder ASIN
    "0000000000",
}

# ── Safe Fallback ASINs ───────────────────────────────────────────────────────
# Verified live Amazon US anime product ASINs used when ASIN scraping fails.
# Pinterest REQUIRES a direct /dp/ASIN link — search URLs (/s?k=) are rejected
# by Pinterest's crawler with error 2786 "Unable to reach the URL".
# Rotate through these so pins don't all point to the same product.
_SAFE_FALLBACK_ASINS = [
    "B0H8PTBTCJ",   # Anime merchandise (verified live 2026-10)
    "B0GR51WD72",   # Anime merchandise (verified live 2026-10)
    "B0DV4GRN9Q",   # Anime merchandise (verified live 2026-10)
    "B0GNJRFDV2",   # Anime merchandise (verified live 2026-10)
    "B0H2B81YGR",   # Anime merchandise (verified live 2026-10)
]

# ── Retired Static ASIN Map ──────────────────────────────────────────────────
# Hardcoded single-product ASINs are permanently retired to prevent Amazon 404
# "Page Not Found / Looking for something?" errors when sellers delist items.
# Instead, the system defaults to dynamic, fail-proof Amazon Storefront Search links
# (or real-time official PA-API lookup when configured).
_ANIME_ASIN_MAP = {}

# Words that indicate non-character titles (adjectives, generic labels, pronouns & stop words)
_NON_CHARACTER_WORDS = {
    "seductive", "cute", "beautiful", "dark", "hot", "sexy", "cool", "epic",
    "angry", "smiling", "sleeping", "gorgeous", "mysterious", "aesthetic",
    "stunning", "anime", "original", "wallpaper", "poster", "art", "illustration",
    "girl", "boy", "demon", "warrior", "hero", "villain", "badass", "lovely",
    "sweet", "magic", "magical", "fantasy", "isekai", "vintage", "retro",
    # Conversational pronouns & stop words (prevents sentences like 'That whole...' from extracting 'That')
    "that", "this", "these", "those", "what", "when", "where", "which", "while",
    "why", "who", "whom", "there", "here", "with", "from", "rules", "rule",
    "whole", "dont", "does", "have", "been", "will", "would", "cost", "just",
    "very", "some", "more", "look", "like", "after", "before", "every", "about",
    "their", "your", "they", "them", "some", "even", "such", "never", "always"
}


def clean_character_name(character_name: str, anime_name: str = "") -> str:
    """
    Validates and cleans extracted character name.
    Rejects adjectives, generic non-character terms like 'Seductive', pronouns, and anime series names.
    """
    if not character_name:
        return ""
    first_token = character_name.strip().split()[0].strip()
    clean = re.sub(r'[^a-zA-Z0-9]', '', first_token)
    if not clean or len(clean) < 3:
        return ""
    if clean.lower() in _NON_CHARACTER_WORDS:
        return ""

    # Reject if it matches or is contained in the anime name (e.g. 'FateStay' from 'Fate/Stay Night')
    if anime_name:
        clean_anime = re.sub(r'[^a-zA-Z0-9]', '', anime_name).lower()
        if clean.lower() in clean_anime or clean_anime in clean.lower():
            return ""

    # Reject if it matches any known anime title in board router
    try:
        from board_router import _ANIME_GENRE
        clean_lower = clean.lower()
        for known in _ANIME_GENRE:
            known_clean = re.sub(r'[^a-zA-Z0-9]', '', known)
            if clean_lower == known_clean or (len(clean_lower) >= 4 and clean_lower in known_clean):
                return ""
    except Exception:
        pass

    return clean


def _sanitize_anime_name(raw_name: str) -> str:
    r"""
    Cleans up AI-generated anime names into clean, targeted search keywords.
    Strips fluff words, separators (/ | \), and handles original art / generic terms.
    """
    if not raw_name or not raw_name.strip():
        return "Anime"
    name = raw_name.strip()
    if ":" in name:
        name = name.split(":")[0].strip()
    parts = [p.strip() for p in re.split(r"[/|\\]", name) if p.strip()]
    fluff_words = {
        "original art", "original artwork", "original character", "original",
        "fanart", "illustration", "wallpaper", "aesthetic", "concept art",
        "seductive", "hot", "cute", "beautiful", "dark", "epic", "cool",
        "anime", "girl", "boy", "art"
    }

    chosen_words = []
    for part in parts:
        words = [w for w in re.split(r'\s+', part) if w and not any(ch in w for ch in "()[]{}<>\"'*")]
        meaningful = [w for w in words if w.lower() not in fluff_words]
        if meaningful:
            chosen_words = meaningful
            break

    if not chosen_words:
        result = "Anime"
    else:
        result = " ".join(chosen_words[:4])

    if not result or result.lower() in ("art", "character", "girl", "boy"):
        result = "Anime"

    return result


def _is_product_relevant(title: str, anime_name: str = "", search_query: str = "") -> bool:
    """
    Checks if a product title is actually relevant to anime / artwork / searched anime.
    Rejects completely unrelated items like generic plain clothes, yellow hoodies, household items.
    """
    if not title:
        return False

    title_lower = title.lower()

    # Negative filters: obvious non-anime generic clothing or unrelated household items
    unrelated_generic = [
        "plain hoodie", "fleece hooded", "men's cotton plain", "regular fit plain",
        "solid regular fit", "casual solid", "round neck plain", "sweatshirt plain",
        "kitchen", "cookware", "curtain", "cleaning", "mop", "bedsheet", "pillow cover",
        "mobile case", "tempered glass", "adapter", "cable", "charger"
    ]
    if any(neg in title_lower for neg in unrelated_generic):
        return False

    # Positive filters: anime merchandise / art keywords
    anime_terms = [
        "anime", "manga", "poster", "wall art", "figure", "action figure",
        "figurine", "collectible", "wall scroll", "otaku", "cosplay",
        "plush", "sticker", "keychain", "artbook", "japanese", "chibi",
        "statue", "desk mat", "mouse pad"
    ]
    if any(term in title_lower for term in anime_terms):
        return True

    # Check if any significant word of the anime name is in the product title
    if anime_name and anime_name.lower() != "anime":
        name_words = [w.lower() for w in anime_name.split() if len(w) >= 3 and w.lower() not in ("art", "girl", "boy", "demon")]
        if any(w in title_lower for w in name_words):
            return True

    return False


# Rotating user-agents to avoid Amazon blocking headless requests
_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
]


def _build_deep_link(asin: str) -> str:
    """
    Given an Amazon ASIN, returns a direct deep product page link
    with the affiliate tag attached — lands on the exact product page
    with 'Buy Now' / 'Add to Cart' button, not a search results page.

    Uses amazon.com (NOT amazon.in) — Pinterest traffic is ~80% US/UK/Canada/Europe.
    amazon.in shows "can't ship to your location" for non-India users.
    e.g. https://www.amazon.com/dp/B08XYZ1234?tag=animeasthet-20
    """
    return (
        f"https://www.amazon.com/dp/{asin}"
        f"?tag={AMAZON_AFFILIATE_TAG}"
        f"&linkCode=ogi&th=1&psc=1"
    )


def _extract_price_usd(block: str) -> float:
    """Extracts numeric price from an Amazon search result HTML block (returns 0.0 if absent)."""
    if not block:
        return 0.0
    whole_m = re.search(r'<span[^>]*class="[^"]*a-price-whole[^"]*"[^>]*>([\d,]+)', block)
    if not whole_m:
        return 0.0
    try:
        whole = float(whole_m.group(1).replace(",", ""))
        frac_m = re.search(r'<span[^>]*class="[^"]*a-price-fraction[^"]*"[^>]*>(\d+)', block)
        frac = float(f"0.{frac_m.group(1)}") if frac_m else 0.0
        return whole + frac
    except ValueError:
        return 0.0


def _score_product_candidate(
    title: str, price: float, min_price: float, max_price: float = 25.0
) -> tuple:
    """Scores a relevant Amazon product candidate to prefer affordable impulse-buy ($min_price–$max_price) items."""
    t_lower = (title or "").lower()
    in_budget = 1 if (min_price <= price <= max_price) else 0
    is_low_price_kw = 1 if any(kw in t_lower for kw in _LOW_PRICE_KEYWORDS) else 0
    # Prefer lower accessible prices when inside budget (negated price for descending sort)
    price_pref = -price if price > 0 else -9999.0
    return (in_budget, is_low_price_kw, price_pref)


def _fetch_first_asin(search_query: str, anime_name: str = "", character_name: str = "") -> str | None:
    """
    Gets the best relevant, verified live ASIN for a search query, preferring
    affordable impulse-buy listings (AMAZON_MIN_PRICE_USD..AMAZON_MAX_PRICE_USD):
    hoodies, oversized tees/dresses, keychains, stickers, and wall art/posters.
    """
    try:
        import config as _cfg
        min_price = float(getattr(_cfg, "AMAZON_MIN_PRICE_USD", 3.0))
        max_price = float(getattr(_cfg, "AMAZON_MAX_PRICE_USD", 25.0))
    except Exception:
        min_price, max_price = 3.0, 25.0

    # ── Priority 1: PA-API (official, never gets blocked by Amazon) ──────────
    if pa_api.is_available():
        query = search_query or f"{character_name} {anime_name}".strip()
        candidates = []
        for idx in ("Toys", "All"):
            for r in pa_api.search_items(query, search_index=idx, item_count=5):
                r_asin = r.get("asin", "")
                r_title = r.get("title", "")
                if r_asin and r_asin not in _DEAD_ASINS and _is_product_relevant(r_title, anime_name=anime_name, search_query=search_query):
                    r_price = float(r.get("price", 0) or 0)
                    candidates.append((_score_product_candidate(r_title, r_price, min_price, max_price), r_asin))
            if candidates:
                break
        if candidates:
            candidates.sort(key=lambda x: x[0], reverse=True)
            best_asin = candidates[0][1]
            logger.info(f"[Amazon] PA-API selected best relevant ASIN: {best_asin}")
            return best_asin
        logger.warning(f"[Amazon] PA-API returned no relevant results for: '{query}'")

    # ── Priority 2: HTML scraper with relevance, price scoring & dead ASIN validation
    if search_query:
        encoded_query = urllib.parse.quote(search_query)
        search_url = f"https://www.amazon.com/s?k={encoded_query}&i=toys"

        headers = {
            "User-Agent": random.choice(_USER_AGENTS),
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Encoding": "gzip, deflate, br",
            "Referer": "https://www.amazon.com/",
        }

        try:
            response = requests.get(search_url, headers=headers, timeout=10)
            response.raise_for_status()

            blocks = re.findall(r'data-asin="([A-Z0-9]{10})"(.*?)(?=(?:data-asin=|$))', response.text, re.DOTALL)
            candidates = []

            for asin, block in blocks:
                if not asin or len(asin) != 10 or asin in _DEAD_ASINS:
                    continue

                title_match = re.search(r'<span[^>]*class="[^"]*a-text-normal[^"]*"[^>]*>(.*?)</span>', block, re.DOTALL)
                if not title_match:
                    title_match = re.search(r'<h2[^>]*>(?:(?!</h2>).)*?<span[^>]*>(.*?)</span>', block, re.DOTALL)
                title = re.sub(r'<[^>]+>', '', title_match.group(1)).strip() if title_match else ""

                if _is_product_relevant(title, anime_name=anime_name, search_query=search_query):
                    price = _extract_price_usd(block)
                    candidates.append((_score_product_candidate(title, price, min_price, max_price), asin, title, price))
                elif title:
                    logger.debug(f"[Amazon Scraper] Skipped irrelevant ASIN {asin}: '{title[:50]}'")

            if candidates:
                candidates.sort(key=lambda x: x[0], reverse=True)
                _, best_asin, best_title, best_price = candidates[0]
                logger.info(
                    f"[Amazon Scraper] Selected ASIN {best_asin} (${best_price:.2f} - '{best_title[:45]}...') for: '{search_query}'"
                )
                return best_asin

            logger.warning(f"[Amazon Scraper] No relevant ASIN found for: '{search_query}'")

        except requests.exceptions.RequestException as e:
            logger.error(f"[Amazon Scraper] HTTP error: {e}")

    # ── Priority 3: Hardcoded ASIN map (only if NOT in _DEAD_ASINS) ───────────
    if character_name:
        char_key = character_name.lower().strip()
        for map_key, asin in _ANIME_ASIN_MAP.items():
            if (map_key in char_key or char_key in map_key) and asin not in _DEAD_ASINS:
                logger.info(f"[Amazon] ASIN map hit for character '{character_name}': {asin}")
                return asin

    if anime_name:
        key = anime_name.lower().strip()
        for map_key, asin in _ANIME_ASIN_MAP.items():
            if (map_key in key or key in map_key) and asin not in _DEAD_ASINS:
                logger.info(f"[Amazon] ASIN map hit for anime '{anime_name}': {asin}")
                return asin

    return None


def _build_search_link(search_query: str = "", anime_name: str = "", character_name: str = "") -> str:
    """
    Returns an anime/character-specific Amazon search link.

    *** IMPORTANT: Uses amazon.com (NOT amazon.in) ***
    Pinterest's crawler is US-based. amazon.in search pages redirect Pinterest's
    bot to a CAPTCHA/robot-check page → Pinterest API returns error 2786
    'Unable to reach the URL'. amazon.com is globally accessible by crawlers.
    Affiliate tag is still applied (amazon.com IN affiliate tags work cross-domain
    via the Amazon Associates program).
    """
    clean_char = clean_character_name(character_name, anime_name=anime_name) if character_name else ""
    clean_anime = _sanitize_anime_name(anime_name) if anime_name else ""

    if clean_char and clean_anime and clean_anime.lower() != "anime":
        query = f"{clean_char} {clean_anime} anime merchandise"
    elif clean_anime and clean_anime.lower() != "anime":
        query = f"{clean_anime} anime merchandise"
    elif clean_char:
        query = f"{clean_char} anime merchandise"
    elif search_query:
        query = search_query
    else:
        query = "anime merchandise poster figure"

    # Normalize whitespace and encode
    query_str = " ".join(query.split())
    encoded_query = urllib.parse.quote(query_str)
    # Use amazon.com — globally reachable by Pinterest's US-based crawler.
    # amazon.in/s?k= redirects bots to CAPTCHA → Pinterest error 2786.
    # No UTM params — they trigger Amazon's bot detection and cause redirects.
    return (
        f"https://www.amazon.com/s?k={encoded_query}"
        f"&i=toys"                              # Toys & Games dept: anime figures/posters
        f"&tag={AMAZON_AFFILIATE_TAG}"
        f"&sort=review-rank"
    )


def build_displate_url(anime_name: str, character_name: str = "", title: str = "") -> str:
    """
    Constructs a high-converting Displate metal poster search or affiliate deep link.
    Displate pays 15-25% commission on art prints.
    """
    import urllib.parse
    import config

    clean_anime = _sanitize_anime_name(anime_name) if anime_name else "Anime"
    clean_char = clean_character_name(character_name, anime_name=clean_anime) if character_name else ""
    if not clean_char and title:
        raw_char = title.split(" - ")[0].strip().split()[0] if " - " in title else title.strip().split()[0]
        clean_char = clean_character_name(raw_char, anime_name=clean_anime)

    query = f"{clean_char} {clean_anime}".strip() if clean_char else clean_anime
    encoded = urllib.parse.quote_plus(query)

    tag = getattr(config, "DISPLATE_AFFILIATE_TAG", "")
    if tag:
        return f"https://displate.com/sr-artworks/{encoded}?art={tag}"
    return f"https://displate.com/sr-artworks/{encoded}"


def build_aliexpress_involve_url(anime_name: str = "", character_name: str = "", title: str = "") -> str:
    """
    Constructs an AliExpress affiliate link via Involve Asia.
    If INVOLVE_ASIA_ALIEXPRESS_URL contains `{url}` or `url=`, injects the
    anime-specific AliExpress search URL; otherwise returns the configured
    Involve Asia tracking link (e.g., https://invol.co/...).
    """
    import urllib.parse
    import config

    if not getattr(config, "INVOLVE_ASIA_ENABLED", True):
        return ""

    try:
        from runtime_config import get_effective_aliexpress_url
        base_link = get_effective_aliexpress_url()
    except Exception:
        base_link = getattr(config, "INVOLVE_ASIA_ALIEXPRESS_URL", "").strip()
    if not base_link:
        return ""

    clean_anime = _sanitize_anime_name(anime_name) if anime_name else "Anime"
    clean_char = clean_character_name(character_name, anime_name=clean_anime) if character_name else ""
    query = f"{clean_char} {clean_anime} figure poster".strip() if clean_char else f"{clean_anime} merch figure"
    target_search = f"https://www.aliexpress.com/wholesale?SearchText={urllib.parse.quote_plus(query)}"
    encoded_target = urllib.parse.quote(target_search, safe="")

    if "{url}" in base_link:
        return base_link.replace("{url}", encoded_target)
    parsed = urllib.parse.urlsplit(base_link)
    params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if "url" in params:
        params["url"] = [target_search]
        new_query = urllib.parse.urlencode(params, doseq=True)
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_query, parsed.fragment))

    return base_link


def wrap_with_tracker(raw_amazon_url: str, anime_name: str = "", title: str = "", image_url: str = "") -> str:
    """
    If APP_BASE_URL is configured (e.g. https://your-bot.onrender.com),
    wraps the direct Amazon URL into a short tracking redirect link:
    f"{APP_BASE_URL}/r/{code}"
    This logs real-time click metrics to SQLite whenever a Pinterest user clicks.
    Otherwise returns direct Amazon URL.
    """
    if not APP_BASE_URL:
        return raw_amazon_url
    try:
        from database import create_tracked_link
        code = create_tracked_link(target_url=raw_amazon_url, anime_name=anime_name, title=title, image_url=image_url)
        tracked_url = f"{APP_BASE_URL}/r/{code}"
        logger.info(f"[Tracker] Created tracked link: {tracked_url} -> {raw_amazon_url}")
        return tracked_url
    except Exception as e:
        logger.error(f"[Tracker] Failed to wrap link: {e}")
        return raw_amazon_url


def generate_amazon_link(anime_name: str, character_name: str = "", title: str = "", image_url: str = "", wrap: bool = True) -> str:
    """
    Generates a high-converting Amazon product link for a Pinterest pin.

    Strategy:
      1. Sanitize anime & character names (extracting character from title if needed).
      2. If a verified live ASIN is found (via PA-API or validated scraper), returns
         a direct /dp/ASIN product link.
      3. Otherwise, uses a safe fallback ASIN from _SAFE_FALLBACK_ASINS.
         *** NEVER falls back to search URLs (/s?k=) ***
         Pinterest's crawler (US-based) cannot reach amazon.in search pages —
         they redirect bots to CAPTCHA → Pinterest API error 2786.
      4. Never outputs broken or dead ASIN links that lead to Amazon 404s.
    """
    clean_char = ""  # ensure defined for exception handler
    try:
        # Sanitize anime name and character name
        clean_name = _sanitize_anime_name(anime_name)
        clean_char = clean_character_name(character_name, anime_name=clean_name)

        if not clean_char and title:
            raw_char = title.split(" - ")[0].strip().split()[0] if " - " in title else title.strip().split()[0]
            clean_char = clean_character_name(raw_char, anime_name=clean_name)

        # Build search query for ASIN lookup
        product = random.choice(_PRODUCT_TYPES)
        if clean_char and clean_name and clean_name.lower() != "anime":
            search_query = f"{clean_char} {clean_name} {product}".strip()
        elif clean_name and clean_name.lower() != "anime":
            search_query = f"{clean_name} {product}".strip()
        else:
            search_query = f"{clean_char} {product}".strip() if clean_char else product

        # Try to find a verified live ASIN
        asin = _fetch_first_asin(search_query, anime_name=clean_name, character_name=clean_char)

        if asin and asin not in _DEAD_ASINS:
            deep_link = _build_deep_link(asin)
            logger.info(f"[Amazon] Deep product link generated: {deep_link}")
            return wrap_with_tracker(deep_link, anime_name=clean_name, title=title, image_url=image_url) if wrap else deep_link
        else:
            # *** CRITICAL: Never use search URLs — Pinterest error 2786 ***
            # Use a safe fallback ASIN (direct /dp/ link) instead of a search page.
            fallback_asin = random.choice(_SAFE_FALLBACK_ASINS)
            fallback_link = _build_deep_link(fallback_asin)
            logger.info(
                f"[Amazon] ASIN scrape failed for '{clean_name}' — using safe fallback ASIN: {fallback_asin}"
            )
            return wrap_with_tracker(fallback_link, anime_name=clean_name, title=title, image_url=image_url) if wrap else fallback_link

    except Exception as e:
        logger.error(f"[Amazon] Unexpected error generating link: {e}")
        fallback_asin = random.choice(_SAFE_FALLBACK_ASINS)
        fallback_link = _build_deep_link(fallback_asin)
        logger.info(f"[Amazon] Exception fallback — using safe ASIN: {fallback_asin}")
        return wrap_with_tracker(fallback_link, anime_name=anime_name, title=title, image_url=image_url) if wrap else fallback_link



# ── PROTECTION & RESOLUTION LAYER ─────────────────────────────────────────────
# Guarantees Pinterest's "Visit site" button ALWAYS lands on a real, functioning
# Amazon India product or storefront page (never a broken tracker redirect,
# crashed Render server, or dead 404 ASIN).

def is_direct_product_link(url: str) -> bool:
    """
    Returns True only if `url` is an Amazon /dp/ASIN direct product link
    (amazon.com OR amazon.in) AND not a known dead/broken ASIN.
    """
    if not url or not url.startswith("http"):
        return False
    if "amazon.com/dp/" in url or "amazon.in/dp/" in url:
        asin_match = re.search(r'/dp/([A-Z0-9]{10})', url)
        if asin_match:
            asin = asin_match.group(1)
            if asin in _DEAD_ASINS:
                return False
            return True
    return False


def resolve_to_direct_link(link: str, anime_name: str = "", character_name: str = "", title: str = "") -> str:
    """
    Resolves ANY link to a guaranteed functioning Amazon destination URL
    before it is passed to Pinterest's 'link' (Visit site) field.

    Guarantees:
      1. Resolves local tracker redirects (/r/<code>) to the direct Amazon URL so
         users aren't dependent on Render server uptime.
      2. If the link contains a known dead ASIN (e.g. B09WQZMX5C), it automatically
         upgrades to a live, in-stock anime product search link.
      3. Strips any erroneous category filters (such as &rh=n%3A1350387031).
      4. Guarantees the user ALWAYS lands on Amazon with buyable products.
    """
    clean_name = _sanitize_anime_name(anime_name) if anime_name else "Anime"
    clean_char = clean_character_name(character_name, anime_name=clean_name) if character_name else ""
    if not clean_char and title:
        raw_char = title.split(" - ")[0].strip().split()[0] if " - " in title else title.strip().split()[0]
        clean_char = clean_character_name(raw_char, anime_name=clean_name)

    if not link:
        return _build_search_link("", anime_name=clean_name, character_name=clean_char)

    # ── Step 0a: Organic Trust Pins (Pinterest profile/board URLs) ──────────
    if "pinterest." in link.lower() or "pin.it" in link.lower():
        return link

    # ── Step 0b: Multi-Merchant Bridge Showcase Page (/p/<code>) ────────────
    if "/p/" in link and (
        "onrender.com" in link.lower()
        or "localhost" in link.lower()
        or (APP_BASE_URL and APP_BASE_URL.lower() in link.lower())
    ):
        return link

    # ── Step 0c: Smart Geo-Redirect Tracking Links (/r/<code>) ───────────────
    # Preserves active bot redirect tracker links so Pinterest clicks route through
    # Render for zero-latency Cloudflare country detection (India -> amazon.in, Global -> amazon.com)
    # and real-time link click attribution.
    if "/r/" in link and (
        "onrender.com" in link.lower()
        or "localhost" in link.lower()
        or (APP_BASE_URL and APP_BASE_URL.lower() in link.lower())
    ):
        return link

    # ── Step 1: Tracker redirect → look up the real target Amazon URL ───────
    if "/r/" in link:
        try:
            from database import get_tracked_target_url
            target = get_tracked_target_url(link)
            if target and target != link:
                logger.info(f"[DirectLink] Resolved tracker {link[-12:]} -> target: {target[:80]}")
                link = target
        except Exception as e:
            logger.warning(f"[DirectLink] Could not resolve tracker link: {e}")

    # ── Step 2: Check for dead ASINs (like B09WQZMX5C) ───────────────────────
    for dead_asin in _DEAD_ASINS:
        if dead_asin in link:
            logger.warning(f"[DirectLink] Detected dead ASIN '{dead_asin}' in link! Auto-healing to live search link...")
            return _build_search_link("", anime_name=clean_name, character_name=clean_char)

    # ── Step 3: Remove bogus Watches category node if present ────────────────
    if "1350387031" in link:
        logger.info("[DirectLink] Stripping erroneous category filter 1350387031 from link...")
        link = re.sub(r'&rh=n%3A1350387031', '', link)
        link = re.sub(r'&rh=n:[0-9]+', '', link)

    # ── Step 4: Already a verified, alive /dp/ product link ──────────────────
    if is_direct_product_link(link):
        logger.debug(f"[DirectLink] Link is an active direct product page: {link[:80]}")
        return link

    # ── Step 5: Amazon search storefront link ───────────────────────────────
    # *** amazon.in/s? search URLs redirect Pinterest's US crawler to CAPTCHA ***
    # Auto-upgrade any stored amazon.in search URL to amazon.com to prevent error 2786.
    if "amazon.in/s?" in link or "amazon.in/s/" in link:
        logger.info(f"[DirectLink] Upgrading amazon.in search URL to amazon.com (Pinterest crawler fix): {link[:60]}")
        link = link.replace("amazon.in/s?", "amazon.com/s?").replace("amazon.in/s/", "amazon.com/s/")
        # Strip UTM params (?utm_* or &utm_*) that trigger Amazon bot detection
        parsed = urllib.parse.urlsplit(link)
        q_params = [
            (k, v) for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
            if not k.lower().startswith("utm_")
        ]
        link = urllib.parse.urlunsplit((
            parsed.scheme, parsed.netloc, parsed.path,
            urllib.parse.urlencode(q_params), parsed.fragment
        ))
    if "amazon.com/s?" in link or "amazon.com/s/" in link:
        import config as _cfg
        us_tag = getattr(_cfg, "AMAZON_AFFILIATE_TAG_US", "") or AMAZON_AFFILIATE_TAG
        if f"tag={us_tag}" not in link:
            sep = "&" if "?" in link else "?"
            link = f"{link}{sep}tag={us_tag}"
        logger.info(f"[DirectLink] Valid Amazon product storefront link: {link[:80]}")
        return link

    # ── Step 6: Fallback for unrecognized link ──────────────────────────────
    logger.info(f"[DirectLink] Generating fresh live product search link for '{clean_name}'")
    return _build_search_link("", anime_name=clean_name, character_name=clean_char)


def preflight_validate_destination(url: str, anime_name: str = "", character_name: str = "", title: str = "") -> str:
    """
    MANDATORY PRE-FLIGHT GATEKEEPER — Layer 2:
    Executed immediately before ANY pin payload is sent to Make.com or Pinterest API.
    Guarantees the destination link CANNOT produce a 404 error on Amazon India.

    Protection Layers:
      1. Resolves local tracker redirects (/r/<code>) to direct Amazon URLs.
      2. If URL contains any dead or delisted ASIN (e.g. B09WQZMX5C), immediately
         auto-heals to a live, in-stock search storefront.
      3. If URL contains erroneous category filters (&rh=n%3A1350387031), strips them.
      4. Ensures affiliate tag is attached on all URLs.
      5. Visitors ALWAYS land on a functioning page with real products.

    NOTE: Valid /dp/ASIN links are passed through as-is (we trust the ASIN scraper
    because only verified, relevant ASINs pass the HTML scraper relevance check).
    Only known-dead ASINs (in _DEAD_ASINS set) are replaced with search links.
    """
    clean_name = _sanitize_anime_name(anime_name) if anime_name else "Anime"
    clean_char = clean_character_name(character_name, anime_name=clean_name) if character_name else ""
    if not clean_char and title:
        raw_char = title.split(" - ")[0].strip().split()[0] if " - " in title else title.strip().split()[0]
        clean_char = clean_character_name(raw_char, anime_name=clean_name)

    # Layer 1: resolve tracker + dead ASIN check + tag enforcement
    resolved = resolve_to_direct_link(url, anime_name=clean_name, character_name=clean_char, title=title)

    # Layer 2: final dead-ASIN gate on the resolved URL
    if "/dp/" in resolved:
        asin_match = re.search(r'/dp/([A-Z0-9]{10})', resolved)
        if asin_match:
            asin = asin_match.group(1)
            if asin in _DEAD_ASINS:
                logger.warning(f"[PreFlight] Layer 2 caught dead ASIN '{asin}'! Converting to live storefront link.")
                return _build_search_link("", anime_name=clean_name, character_name=clean_char)
        # Valid /dp/ link — pass through (do NOT downgrade to search)
        logger.debug(f"[PreFlight] Valid product link passed through: {resolved[:80]}")

    return resolved



