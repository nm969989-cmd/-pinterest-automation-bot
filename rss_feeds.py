"""
rss_feeds.py — Multi-Board RSS 2.0 Generator & tracked_links Seeder
====================================================================
Supports Pinterest's Auto-Publish RSS Feed (up to 200 free Pins/day per feed):
  - Master feed: /feed.xml
  - Niche board feeds: /feed/<genre>.xml for all 8 genres in board_router.py
  - Auto-seeding: ensures queued/rescued pins with public image_url appear in feeds
"""

import datetime as _dt
import html as _html
import re as _re
from email.utils import format_datetime as _fmt_dt
from logger import get_logger

_XML_CTRL_RE = _re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean_xml_text(value: str) -> str:
    """Strip XML 1.0 illegal control characters before escaping."""
    return _XML_CTRL_RE.sub("", str(value or ""))

logger = get_logger(__name__)

SUPPORTED_GENRES = (
    "shonen",
    "isekai",
    "romance",
    "horror",
    "mecha",
    "sports",
    "fantasy",
    "general",
)


def classify_pin_genre(anime_name: str = "", title: str = "") -> str:
    """Map an anime name/title to one of the 8 board_router genres."""
    try:
        from board_router import _ANIME_GENRE
    except Exception:
        return "general"

    hay = f"{anime_name or ''} {title or ''}".strip().lower()
    if not hay:
        return "general"

    # Exact anime_name match first
    clean = (anime_name or "").strip().lower()
    if clean in _ANIME_GENRE:
        g = _ANIME_GENRE[clean]
        return g if g in SUPPORTED_GENRES else "general"

    # Substring match (longest keys first for accuracy)
    for key in sorted(_ANIME_GENRE.keys(), key=len, reverse=True):
        if key and key in hay:
            g = _ANIME_GENRE[key]
            return g if g in SUPPORTED_GENRES else "general"
    return "general"


def build_rss_xml(base_url: str, genre: str = "", limit: int = 30) -> tuple[str, int]:
    """
    Build a Pinterest-compliant RSS 2.0 XML feed (with xmlns:media).
    If `genre` is set, filters items to that genre only.
    Returns (rss_xml, item_count).
    """
    base = (base_url or "https://pinterest-automation-bot.onrender.com").rstrip("/")
    g_filter = (genre or "").strip().lower()
    fetch_limit = max(limit, 300) if g_filter else limit

    rows = []
    try:
        from database import _get_conn
        with _get_conn() as conn:
            try:
                rows = conn.execute(
                    "SELECT code, anime_name, title, image_url, created_at, "
                    "COALESCE(is_price_drop, 0), COALESCE(drop_pct, 0), "
                    "COALESCE(is_lowest_30d, 0) "
                    "FROM tracked_links "
                    "WHERE image_url IS NOT NULL AND image_url != '' "
                    "ORDER BY is_price_drop DESC, created_at DESC LIMIT ?",
                    (fetch_limit,),
                ).fetchall()
            except Exception:
                try:
                    rows = conn.execute(
                        "SELECT code, anime_name, title, image_url, created_at, "
                        "COALESCE(is_price_drop, 0), COALESCE(drop_pct, 0), 0 "
                        "FROM tracked_links "
                        "WHERE image_url IS NOT NULL AND image_url != '' "
                        "ORDER BY is_price_drop DESC, created_at DESC LIMIT ?",
                        (fetch_limit,),
                    ).fetchall()
                except Exception:
                    rows = conn.execute(
                        "SELECT code, anime_name, title, image_url, created_at, 0, 0, 0 "
                        "FROM tracked_links "
                        "WHERE image_url IS NOT NULL AND image_url != '' "
                        "ORDER BY created_at DESC LIMIT ?",
                        (fetch_limit,),
                    ).fetchall()
    except Exception as e:
        logger.debug(f"[RSS] Query failed: {e}")
        rows = []

    items_xml = []
    seen_imgs = set()
    for row in rows:
        code, anime_name, title, image_url, created_at = (
            row[0],
            row[1] or "Anime",
            row[2] or "Anime Wallpaper",
            row[3] or "",
            row[4],
        )
        is_drop = bool(row[5]) if len(row) > 5 else False
        drop_pct = float(row[6] or 0) if len(row) > 6 else 0.0
        is_lowest_30d = bool(row[7]) if len(row) > 7 else False
        if not image_url.startswith(("http://", "https://")):
            continue
        if image_url in seen_imgs:
            continue
        if g_filter and classify_pin_genre(anime_name, title) != g_filter:
            continue
        seen_imgs.add(image_url)

        link_url = f"{base}/p/{code}"
        display_title = _clean_xml_text(title)
        desc_suffix = "Curated 4K anime wallpaper & merch hub."
        if is_drop and drop_pct >= 15 and not display_title.startswith(("[Price Drop", "[Lowest in 30d")):
            pct_int = int(round(drop_pct))
            if is_lowest_30d:
                display_title = f"[Lowest in 30d -{pct_int}%] {display_title}"
                desc_suffix = f"Lowest price in 30 days (-{pct_int}%)! Curated 4K anime wallpaper & merch hub."
            else:
                display_title = f"[Price Drop -{pct_int}%] {display_title}"
                desc_suffix = f"Verified price drop (-{pct_int}%)! Curated 4K anime wallpaper & merch hub."
        safe_title = _html.escape(display_title[:100])
        safe_desc = _html.escape(_clean_xml_text(f"{anime_name} — {title}. {desc_suffix}"))
        safe_link = _html.escape(_clean_xml_text(link_url))
        safe_img = _html.escape(_clean_xml_text(image_url), quote=True)
        pub_dt = _dt.datetime.now(_dt.timezone.utc)
        if created_at:
            try:
                parsed = _dt.datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=_dt.timezone.utc)
                pub_dt = parsed
            except Exception:
                pass
        pub_str = _fmt_dt(pub_dt)
        items_xml.append(
            f"    <item>\n"
            f"      <title>{safe_title}</title>\n"
            f"      <link>{safe_link}</link>\n"
            f"      <guid isPermaLink=\"true\">{safe_link}</guid>\n"
            f"      <description>{safe_desc}</description>\n"
            f"      <enclosure url=\"{safe_img}\" type=\"image/jpeg\" length=\"0\" />\n"
            f"      <media:content url=\"{safe_img}\" medium=\"image\" type=\"image/jpeg\" />\n"
            f"      <pubDate>{pub_str}</pubDate>\n"
            f"    </item>"
        )
        if len(items_xml) >= limit:
            break

    genre_label = f" ({g_filter.capitalize()})" if g_filter else ""
    channel_link = f"{base}/feed/{g_filter}.xml" if g_filter else base
    self_link = f"{base}/feed/{g_filter}.xml" if g_filter else f"{base}/feed.xml"
    rss_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        '  <channel>\n'
        f'    <title>Animanoizing — Curated Anime Art{genre_label}</title>\n'
        f'    <link>{_html.escape(channel_link)}</link>\n'
        f'    <atom:link href="{_html.escape(self_link, quote=True)}" rel="self" type="application/rss+xml" />\n'
        f'    <description>Latest curated anime artwork{genre_label}, 4K wallpapers, and collectible merch finds.</description>\n'
        '    <language>en-us</language>\n'
        + ("\n".join(items_xml) + "\n" if items_xml else "")
        + '  </channel>\n'
        '</rss>\n'
    )
    return rss_xml, len(items_xml)


def build_drops_rss_xml(base_url: str, limit: int = 30) -> tuple[str, int]:
    """
    Build a Pinterest-compliant RSS 2.0 XML feed (with xmlns:media) containing
    ONLY verified price drops (is_price_drop = 1 AND drop_pct >= 15).
    Gracefully returns an empty feed if price-drop columns are missing.
    Returns (rss_xml, item_count).
    """
    base = (base_url or "https://pinterest-automation-bot.onrender.com").rstrip("/")
    rows = []
    try:
        from database import _get_conn
        with _get_conn() as conn:
            try:
                rows = conn.execute(
                    "SELECT code, anime_name, title, image_url, created_at, "
                    "COALESCE(is_price_drop, 0), COALESCE(drop_pct, 0), "
                    "COALESCE(is_lowest_30d, 0) "
                    "FROM tracked_links "
                    "WHERE image_url IS NOT NULL AND image_url != '' "
                    "AND COALESCE(is_price_drop, 0) = 1 AND COALESCE(drop_pct, 0) >= 15 "
                    "ORDER BY is_lowest_30d DESC, drop_pct DESC, created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            except Exception:
                try:
                    rows = conn.execute(
                        "SELECT code, anime_name, title, image_url, created_at, "
                        "COALESCE(is_price_drop, 0), COALESCE(drop_pct, 0), 0 "
                        "FROM tracked_links "
                        "WHERE image_url IS NOT NULL AND image_url != '' "
                        "AND COALESCE(is_price_drop, 0) = 1 AND COALESCE(drop_pct, 0) >= 15 "
                        "ORDER BY drop_pct DESC, created_at DESC LIMIT ?",
                        (limit,),
                    ).fetchall()
                except Exception:
                    rows = []
    except Exception as e:
        logger.debug(f"[RSS-Drops] Query failed: {e}")
        rows = []

    items_xml = []
    seen_imgs = set()
    for row in rows:
        code, anime_name, title, image_url, created_at = (
            row[0],
            row[1] or "Anime",
            row[2] or "Anime Merch Deal",
            row[3] or "",
            row[4],
        )
        drop_pct = float(row[6] or 0) if len(row) > 6 else 0.0
        is_lowest_30d = bool(row[7]) if len(row) > 7 else False
        if not image_url.startswith(("http://", "https://")) or drop_pct < 15:
            continue
        if image_url in seen_imgs:
            continue
        seen_imgs.add(image_url)

        pct_int = int(round(drop_pct))
        link_url = f"{base}/p/{code}"
        raw_title = _clean_xml_text(title)
        if not raw_title.startswith(("[Price Drop", "[Lowest in 30d")):
            if is_lowest_30d:
                raw_title = f"[Lowest in 30d -{pct_int}%] {raw_title}"
            else:
                raw_title = f"[Price Drop -{pct_int}%] {raw_title}"
        safe_title = _html.escape(raw_title[:100])
        drop_label = "Lowest price in 30 days" if is_lowest_30d else "Verified price drop"
        safe_desc = _html.escape(
            _clean_xml_text(
                f"{anime_name} — {title}. {drop_label} (-{pct_int}%)! Curated anime merch deal."
            )
        )
        safe_link = _html.escape(_clean_xml_text(link_url))
        safe_img = _html.escape(_clean_xml_text(image_url), quote=True)
        pub_dt = _dt.datetime.now(_dt.timezone.utc)
        if created_at:
            try:
                parsed = _dt.datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=_dt.timezone.utc)
                pub_dt = parsed
            except Exception:
                pass
        pub_str = _fmt_dt(pub_dt)
        items_xml.append(
            f"    <item>\n"
            f"      <title>{safe_title}</title>\n"
            f"      <link>{safe_link}</link>\n"
            f"      <guid isPermaLink=\"true\">{safe_link}</guid>\n"
            f"      <description>{safe_desc}</description>\n"
            f"      <enclosure url=\"{safe_img}\" type=\"image/jpeg\" length=\"0\" />\n"
            f"      <media:content url=\"{safe_img}\" medium=\"image\" type=\"image/jpeg\" />\n"
            f"      <pubDate>{pub_str}</pubDate>\n"
            f"    </item>"
        )
        if len(items_xml) >= limit:
            break

    channel_link = f"{base}/feed/drops.xml"
    rss_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        '  <channel>\n'
        '    <title>Animanoizing — Verified Anime Price Drops</title>\n'
        f'    <link>{_html.escape(channel_link)}</link>\n'
        f'    <atom:link href="{_html.escape(channel_link, quote=True)}" rel="self" type="application/rss+xml" />\n'
        '    <description>Latest verified anime merch price drops (15%+ off).</description>\n'
        '    <language>en-us</language>\n'
        + ("\n".join(items_xml) + "\n" if items_xml else "")
        + '  </channel>\n'
        '</rss>\n'
    )
    return rss_xml, len(items_xml)


def count_drop_items() -> int:
    """Count verified price-drop items (is_price_drop = 1, drop_pct >= 15, valid image_url)."""
    try:
        from database import _get_conn
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM tracked_links "
                "WHERE image_url IS NOT NULL AND image_url != '' "
                "AND COALESCE(is_price_drop, 0) = 1 AND COALESCE(drop_pct, 0) >= 15"
            ).fetchone()
            return int(row[0] or 0) if row else 0
    except Exception:
        return 0


def count_rss_items_by_genre(limit: int = 200) -> dict:
    """Count available RSS items per genre for /rss_feeds."""
    counts = {g: 0 for g in SUPPORTED_GENRES}
    total = 0
    try:
        from database import _get_conn
        with _get_conn() as conn:
            rows = conn.execute(
                "SELECT anime_name, title, image_url FROM tracked_links "
                "WHERE image_url IS NOT NULL AND image_url != '' "
                "ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        for anime_name, title, img in rows:
            if not (img or "").startswith(("http://", "https://")):
                continue
            g = classify_pin_genre(anime_name, title)
            counts[g] = counts.get(g, 0) + 1
            total += 1
    except Exception:
        pass
    counts["total"] = total
    return counts


def seed_tracked_link_for_pin(pin: dict) -> str:
    """
    Idempotently ensure a pin with a public image_url has a tracked_links row
    so it appears in /feed.xml and /feed/<genre>.xml. Returns code or "".
    """
    if not isinstance(pin, dict):
        return ""
    image_url = (pin.get("image_url") or "").strip()
    if not image_url.startswith(("http://", "https://")):
        return ""

    title = (pin.get("title") or "Anime Artwork").strip()[:200]
    anime_name = (pin.get("anime_name") or "Anime").strip()[:120]
    target_url = (pin.get("link") or "").strip()

    try:
        from database import _get_conn, create_tracked_link
        with _get_conn() as conn:
            existing = conn.execute(
                "SELECT code FROM tracked_links WHERE image_url = ? LIMIT 1",
                (image_url,),
            ).fetchone()
            if existing and existing[0]:
                return str(existing[0])

        if not target_url or not target_url.startswith(("http://", "https://")):
            import urllib.parse
            from config import AMAZON_AFFILIATE_TAG
            tag = AMAZON_AFFILIATE_TAG or "animeasthet-20"
            q = urllib.parse.quote_plus(f"{anime_name} anime poster figure".strip())
            target_url = f"https://www.amazon.com/s?k={q}&tag={tag}&sort=review-rank"

        return create_tracked_link(
            target_url=target_url,
            anime_name=anime_name,
            title=title,
            image_url=image_url,
        ) or ""
    except Exception as e:
        logger.debug(f"[RSS-Seed] Failed to seed tracked link: {e}")
        return ""


def backfill_tracked_links(limit: int = 60) -> int:
    """Seed missing tracked_links rows from pin_queue and uploaded_files."""
    seeded = 0
    candidates = []
    try:
        from database import _get_conn
        with _get_conn() as conn:
            q_rows = conn.execute(
                "SELECT title, anime_name, link, image_url FROM pin_queue "
                "WHERE image_url IS NOT NULL AND image_url != '' "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            for r in q_rows:
                candidates.append({"title": r[0], "anime_name": r[1], "link": r[2], "image_url": r[3]})

            u_rows = conn.execute(
                "SELECT title, anime_name, image_url FROM uploaded_files "
                "WHERE image_url IS NOT NULL AND image_url != '' "
                "ORDER BY rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
            for r in u_rows:
                candidates.append({"title": r[0], "anime_name": r[1], "link": "", "image_url": r[2]})
    except Exception as e:
        logger.debug(f"[RSS-Backfill] Query failed: {e}")
        return 0

    existing_imgs = set()
    try:
        from database import _get_conn
        with _get_conn() as conn:
            ex_rows = conn.execute(
                "SELECT image_url FROM tracked_links WHERE image_url IS NOT NULL AND image_url != ''"
            ).fetchall()
            existing_imgs = {str(r[0]).strip() for r in ex_rows if r[0]}
    except Exception:
        existing_imgs = set()

    for pin in candidates:
        img = (pin.get("image_url") or "").strip()
        if not img.startswith(("http://", "https://")) or img in existing_imgs:
            continue
        if seed_tracked_link_for_pin(pin):
            existing_imgs.add(img)
            seeded += 1
    return seeded
