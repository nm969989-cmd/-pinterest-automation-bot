"""
Telegram Channel Scraper + Backlog Mode
=======================================
1. Checks channel for NEW posts every 10 min
2. If new posts found → send to smart scheduler as PRIORITY (new > backlog)
3. If NO new posts found → enter BACKLOG MODE:
   - Fetch older posts via ?before=OLDEST_ID pagination
   - Double-check: skip if already posted (by post_id AND image_url)
   - Add unposted ones to backlog queue (max 100 old posts)
"""

import os
import time
import random
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse
from logger import get_logger
from config import TELEGRAM_CHANNELS, SCRAPE_INTERVAL_MINUTES
from database import (is_post_processed, mark_post_processed,
                      get_processed_count, get_oldest_seen_post_numeric_id,
                      is_image_url_uploaded, is_image_duplicate)

logger = get_logger(__name__)

# Callback: fires for NEW images only
_on_new_image_callback = None

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0",
]

BACKLOG_MAX_POSTS = 100  # How many old posts to scan for backlog


def set_image_callback(callback):
    global _on_new_image_callback
    _on_new_image_callback = callback


def _make_headers() -> dict:
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
    }


def download_image(url: str, filename_hint: str) -> str | None:
    """Downloads an image from a URL to the downloads directory."""
    os.makedirs("downloads", exist_ok=True)
    ext = os.path.splitext(urlparse(url).path)[1] or ".jpg"
    filepath = os.path.join("downloads", f"{filename_hint}{ext}")
    try:
        with requests.get(url, stream=True, timeout=10) as response:
            response.raise_for_status()
            with open(filepath, "wb") as f:
                for chunk in response.iter_content(1024):
                    f.write(chunk)
        if not os.path.exists(filepath) or os.path.getsize(filepath) <= 1024:
            logger.warning(f"Downloaded image too small/empty from {url}; removing.")
            try:
                if os.path.exists(filepath):
                    os.remove(filepath)
            except Exception:
                pass
            return None
        return filepath
    except Exception as e:
        logger.error(f"Failed to download image from {url}: {e}")
        try:
            if os.path.exists(filepath):
                os.remove(filepath)
        except Exception:
            pass
        return None


def _extract_image_url(msg) -> str | None:
    """Extract background-image URL from a tgme_widget_message div."""
    photo_wrap = msg.find("a", class_="tgme_widget_message_photo_wrap")
    if not photo_wrap:
        return None
    style = photo_wrap.get("style", "")
    if "background-image:url(" not in style:
        return None
    start = style.find("url('") + 5
    end = style.find("')", start)
    if start > 4 and end > start:
        return style[start:end]
    return None


def _scrape_url(url: str) -> list:
    """Fetch and parse a t.me/s page, returning message divs."""
    try:
        response = requests.get(url, headers=_make_headers(), timeout=15)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        return soup.find_all("div", class_="tgme_widget_message")
    except requests.exceptions.HTTPError as e:
        code = e.response.status_code if e.response else "?"
        if code == 429:
            logger.error("Rate limited by Telegram. Backing off.")
        elif code == 404:
            logger.error(f"Channel not found: {url}")
        else:
            logger.error(f"HTTP {code} scraping {url}: {e}")
    except Exception as e:
        logger.error(f"Error scraping {url}: {e}")
    return []


def check_channel(channel: str) -> int:
    """
    Scrapes a channel for NEW posts.
    Returns number of new images found.
    """
    clean_channel = channel.replace("@", "")
    url = f"https://t.me/s/{clean_channel}"

    logger.info(f"Scraping channel: {url}")
    messages = _scrape_url(url)

    if not messages:
        logger.warning("No messages found. Channel may be private or renamed.")
        return 0

    # ── First-run guard ────────────────────────────────────────────────────────
    if get_processed_count() == 0:
        skipped = sum(
            1 for msg in messages
            if msg.get("data-post") and (mark_post_processed(msg.get("data-post")) or True)
        )
        logger.info(
            f"Fresh DB — marked {skipped} existing posts as seen. "
            f"Only truly NEW posts will be uploaded going forward."
        )
        return 0

    new_found = 0
    for msg in messages:
        post_id = msg.get("data-post")
        if not post_id or is_post_processed(post_id):
            continue

        img_url = _extract_image_url(msg)
        if not img_url:
            mark_post_processed(post_id)
            continue

        # Double-check: skip if image URL already posted
        if is_image_url_uploaded(img_url):
            logger.info(f"[New] Image already posted (URL match), skipping: {post_id}")
            mark_post_processed(post_id)
            continue

        caption_div = msg.find("div", class_="tgme_widget_message_text")
        caption = caption_div.get_text(separator="\n", strip=True) if caption_div else ""

        # Pre-download Gate: Check promotional / marketing keywords in caption
        from image_processor import is_promotional_caption, is_marketing_or_ad_image
        is_promo, promo_reason = is_promotional_caption(caption)
        if is_promo:
            logger.warning(f"[New] Skipping promotional post {post_id}: {promo_reason}")
            mark_post_processed(post_id)
            continue

        logger.info(f"Found new image in post {post_id}")

        safe_post_id = post_id.replace("/", "_")
        filepath = download_image(img_url, f"post_{safe_post_id}")

        if filepath:
            # Gate 0: Anti-Marketing & Ad Safeguard (CV Text Density + Flat UI check)
            is_ad, ad_reason = is_marketing_or_ad_image(filepath, caption)
            if is_ad:
                logger.warning(f"[New] Blocked marketing/ad image in post {post_id}: {ad_reason}")
                try:
                    os.remove(filepath)
                except Exception:
                    pass
                mark_post_processed(post_id)
                continue

            # Gate 1: Check visual and exact duplicate before processing
            is_dup, reason = is_image_duplicate(filepath=filepath)
            if is_dup:
                logger.info(f"[New] Skipping visual duplicate: {post_id} - {reason}")
                try:
                    os.remove(filepath)
                except Exception:
                    pass
                mark_post_processed(post_id)
                continue

            if _on_new_image_callback:
                _on_new_image_callback(filepath, caption, clean_channel, img_url)
                new_found += 1

        mark_post_processed(post_id)

    return new_found


def _backlog_scrape(channel: str, max_posts: int = BACKLOG_MAX_POSTS):
    """
    When no new posts exist, fetch OLDER posts via ?before=ID pagination.
    Adds unposted ones to the backlog queue (priority=0).
    Scans at most `max_posts` older posts.
    """
    from image_processor import process_image
    from amazon_search import generate_amazon_link
    from ai_caption import generate_pin_content
    from scheduler import scheduler
    import config

    clean_channel = channel.replace("@", "")
    oldest_id = get_oldest_seen_post_numeric_id()

    if oldest_id <= 1:
        logger.info("[Backlog] No pagination anchor found, skipping backlog scan.")
        return

    logger.info(f"[Backlog] Scanning older posts before ID {oldest_id} for {clean_channel}...")
    backlog_added = 0
    current_before = oldest_id

    while backlog_added < max_posts:
        url = f"https://t.me/s/{clean_channel}?before={current_before}"
        messages = _scrape_url(url)

        if not messages:
            logger.info("[Backlog] No more older posts found.")
            break

        for msg in messages:
            post_id = msg.get("data-post")
            if not post_id:
                continue

            # Already seen?
            if is_post_processed(post_id):
                continue

            img_url = _extract_image_url(msg)
            if not img_url:
                mark_post_processed(post_id)
                continue

            # Double-check: already uploaded?
            if is_image_url_uploaded(img_url):
                mark_post_processed(post_id)
                continue

            # Found an unposted old image — process it
            caption_div = msg.find("div", class_="tgme_widget_message_text")
            caption = caption_div.get_text(separator="\n", strip=True) if caption_div else ""

            # Pre-download Gate: Check promotional / marketing keywords in caption
            from image_processor import is_promotional_caption, is_marketing_or_ad_image
            is_promo, promo_reason = is_promotional_caption(caption)
            if is_promo:
                logger.warning(f"[Backlog] Skipping promotional post {post_id}: {promo_reason}")
                mark_post_processed(post_id)
                continue

            safe_post_id = post_id.replace("/", "_")
            filepath = download_image(img_url, f"post_{safe_post_id}")
            if not filepath:
                mark_post_processed(post_id)
                continue

            # Gate 0: Anti-Marketing & Ad Safeguard (CV Text Density + Flat UI check)
            is_ad, ad_reason = is_marketing_or_ad_image(filepath, caption)
            if is_ad:
                logger.warning(f"[Backlog] Blocked marketing/ad image in post {post_id}: {ad_reason}")
                try:
                    os.remove(filepath)
                except Exception:
                    pass
                mark_post_processed(post_id)
                continue

            # Gate 1: Check visual and exact duplicate before processing backlog image
            is_dup, reason = is_image_duplicate(filepath=filepath)
            if is_dup:
                logger.info(f"[Backlog] Skipping visual duplicate: {post_id} - {reason}")
                try:
                    os.remove(filepath)
                except Exception:
                    pass
                mark_post_processed(post_id)
                continue

            # Generate content
            processed_path = process_image(filepath, clean_channel)

            # Upload to permanent host immediately — Telegram CDN URLs expire
            # in ~1 hour. Store permanent URL so scheduler can resurrect the
            # image after a Render restart without hitting a 404.
            try:
                from image_host import upload_image_to_host
                permanent_url = upload_image_to_host(processed_path)
                stored_image_url = permanent_url if permanent_url else img_url
                if permanent_url:
                    logger.info(f"[Backlog] Permanent image URL stored: {permanent_url[:60]}...")
                else:
                    logger.warning(
                        "[Backlog] Permanent host upload failed — falling back to Telegram "
                        "CDN URL (may expire before posting slot)."
                    )
            except Exception as _host_err:
                logger.warning(f"[Backlog] Permanent host upload error (non-critical): {_host_err}")
                stored_image_url = img_url
            anime_name, title, desc_template = generate_pin_content(
                caption, clean_channel,
                image_path=processed_path,
                api_key=config.GEMINI_API_KEY,
                openrouter_key=config.OPENROUTER_API_KEY
            )
            if anime_name == "REJECTED_AD" or not anime_name:
                logger.warning(f"[Backlog] Content generation rejected ad/marketing post: {title}")
                try:
                    os.remove(processed_path)
                except Exception:
                    pass
                mark_post_processed(post_id)
                continue
            character_name = ""
            if title:
                if " - " in title:
                    raw_char = title.split(" - ")[0].strip().split()[0]
                else:
                    raw_char = title.strip().split()[0]
                from amazon_search import clean_character_name
                character_name = clean_character_name(raw_char, anime_name=anime_name)

            amazon_link = generate_amazon_link(anime_name, character_name=character_name, title=title)
            description = desc_template.replace("##LINK_PLACEHOLDER##", amazon_link)

            # Apply Multi-Intent SEO description & hashtags (same as new images in main.py)
            board_id = ""
            try:
                from seo_matrix import build_multi_intent_description, generate_multi_intent_tags
                from board_router import get_board_for_anime
                genre, board_id = get_board_for_anime(anime_name)
                description = build_multi_intent_description(
                    base_description=desc_template,
                    anime_name=anime_name,
                    character_name=character_name,
                    link_url=amazon_link,
                )
                color_tags = []
                try:
                    from image_processor import extract_image_color_tags
                    color_tags = extract_image_color_tags(processed_path)
                except Exception:
                    pass
                optimized_tags = generate_multi_intent_tags(
                    anime_name=anime_name,
                    character_name=character_name,
                    genre=genre,
                    target_count=13,
                    include_disclosure=True,
                    color_tags=color_tags,
                )
                description = description.rstrip() + "\n\n" + optimized_tags
                if "#ad" not in description.lower() and "#affiliate" not in description.lower():
                    description = description.rstrip() + "\n#ad #affiliate"
            except Exception as ht_err:
                logger.warning(f"[Backlog] Multi-intent SEO failed (non-critical): {ht_err}")
                from hashtag_optimizer import optimize_hashtags, replace_hashtags_in_description
                optimized_tags = optimize_hashtags(
                    anime_name=anime_name, genre="general",
                    character_name=character_name, product_hint="anime merch"
                )
                description = replace_hashtags_in_description(description, optimized_tags)
                if "#ad" not in description.lower():
                    description = description.rstrip() + "\n#ad #affiliate"

            # Add to BACKLOG queue (priority=0)
            added = scheduler.enqueue_backlog_image(
                post_id=safe_post_id,
                image_path=processed_path,
                title=title,
                description=description,
                link=amazon_link,
                anime_name=anime_name,
                image_url=stored_image_url,  # permanent URL (Cloudinary/Catbox) or CDN fallback
                board_id=board_id,
            )
            if added:
                backlog_added += 1
                logger.info(f"[Backlog] Added old post to queue: '{title}' ({backlog_added}/{max_posts})")

            mark_post_processed(post_id)

            if backlog_added >= max_posts:
                break

        # Paginate further back
        ids_on_page = []
        for msg in messages:
            pid = msg.get("data-post", "")
            try:
                ids_on_page.append(int(pid.split("/")[-1]))
            except Exception:
                pass

        if ids_on_page:
            next_before = min(ids_on_page)
            if next_before >= current_before:
                logger.info(
                    f"[Backlog] Pagination stopped (next_before={next_before} >= current_before={current_before})."
                )
                break
            current_before = next_before
        else:
            break

        time.sleep(random.uniform(3, 6))  # Be polite to Telegram

    logger.info(f"[Backlog] Scan complete. Added {backlog_added} old posts to queue.")



def scrape_all_channels(max_backlog: int = 10) -> tuple[int, int]:
    """
    Runs one scrape pass across all channels: checks for new posts and
    fills backlog if queue is low. Can be called on-demand via /scrape.
    Returns (new_found, total_queue_count).
    """
    total_new = 0
    for channel in TELEGRAM_CHANNELS:
        new = check_channel(channel)
        total_new += new
        if len(TELEGRAM_CHANNELS) > 1:
            time.sleep(random.randint(2, 5))

    # If no new images or total queue is low → fill backlog
    from database import get_queue_counts
    counts = get_queue_counts()
    if counts["total"] < 5:  # check total, not just backlog
        logger.info(
            f"[Backlog] Queue has {counts['backlog']} backlog items. "
            f"Scanning up to {max_backlog} older posts..."
        )
        for channel in TELEGRAM_CHANNELS:
            _backlog_scrape(channel, max_posts=max_backlog)

    final_counts = get_queue_counts()
    return total_new, final_counts["total"]


def ensure_queue_stocked(target_count: int = 5) -> int:
    """
    Checks if queue depth is below target_count.
    If so, runs a scrape cycle to ensure at least target_count items are ready.
    Returns current total queue count.
    """
    from database import get_queue_counts
    counts = get_queue_counts()
    if counts["total"] < target_count:
        logger.info(
            f"[QueueStock] Queue depth is {counts['total']} (< target {target_count}). "
            f"Triggering channel scrape & backlog refill..."
        )
        scrape_all_channels(max_backlog=max(5, target_count))
        counts = get_queue_counts()
    return counts["total"]



def start_listener():
    """Starts the scraping loop. Runs backlog mode when no new posts found."""
    if not TELEGRAM_CHANNELS:
        logger.error("No channels configured. Set TELEGRAM_CHANNELS in .env")
        return

    logger.info(f"Starting Telegram Web Scraper — watching {len(TELEGRAM_CHANNELS)} channel(s)...")
    for ch in TELEGRAM_CHANNELS:
        logger.info(f"  • {ch}")

    while True:
        try:
            scrape_all_channels()
        except Exception as e:
            logger.error(f"[Scraper] Error in scrape cycle: {e}")

        # Jitter sleep
        base_seconds = SCRAPE_INTERVAL_MINUTES * 60
        jitter = int(base_seconds * 0.2)
        actual_delay = base_seconds + random.randint(-jitter, jitter)
        logger.info(f"All channels checked. Sleeping {actual_delay/60:.1f} min before next cycle.")
        time.sleep(actual_delay)

