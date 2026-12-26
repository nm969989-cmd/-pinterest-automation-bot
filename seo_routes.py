"""
seo_routes.py — Sitemap XML & robots.txt Generators for Animanoizing
====================================================================
Generates search-engine-friendly `/sitemap.xml` and `/robots.txt` payloads
covering public pages, `/deals`, master/drops RSS feeds, and all 8 niche
genre RSS feeds defined in `rss_feeds.SUPPORTED_GENRES`.
"""

import html as _html
from rss_feeds import SUPPORTED_GENRES


def build_sitemap_xml(base_url: str) -> str:
    """Return a valid XML sitemap listing core public routes and all RSS feeds."""
    base = (base_url or "https://pinterest-automation-bot.onrender.com").rstrip("/")
    paths = [
        "/",
        "/deals",
        "/privacy",
        "/feed.xml",
        "/feed/drops.xml",
    ] + [f"/deals/{genre}" for genre in SUPPORTED_GENRES] + [f"/feed/{genre}.xml" for genre in SUPPORTED_GENRES]

    url_entries = []
    for path in paths:
        loc = _html.escape(f"{base}{path}")
        url_entries.append(f"  <url><loc>{loc}</loc></url>")

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(url_entries)
        + "\n</urlset>\n"
    )


def build_robots_txt(base_url: str) -> str:
    """Return robots.txt allowing public pages/feeds and disallowing /api/."""
    base = (base_url or "https://pinterest-automation-bot.onrender.com").rstrip("/")
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        f"Sitemap: {base}/sitemap.xml\n"
    )
