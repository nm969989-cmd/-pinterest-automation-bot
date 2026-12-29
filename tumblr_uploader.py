"""
tumblr_uploader.py — Tumblr API v2 NPF Photo + Click-Through Link Uploader
===========================================================================
Uses Tumblr's modern Neue Post Format (NPF):
  POST https://api.tumblr.com/v2/blog/{blog_identifier}/posts
Free tier: 250 posts/images per day per user, native clickable link block to /p/<code>.
Disabled by default (TUMBLR_ENABLED=false) until OAuth 2.0 Bearer credentials are set.
"""

import os
import requests

TUMBLR_API_BASE = "https://api.tumblr.com/v2"


def get_tumblr_status() -> dict:
    enabled = (os.getenv("TUMBLR_ENABLED", "false") or "false").strip().lower() in ("true", "1", "yes")
    token = (os.getenv("TUMBLR_ACCESS_TOKEN", "") or "").strip()
    blog = (os.getenv("TUMBLR_BLOG_IDENTIFIER", "") or "").strip()
    return {
        "enabled": enabled,
        "configured": bool(token and blog),
        "blog": blog,
    }


def post_to_tumblr(
    image_url: str,
    title: str,
    link_url: str,
    tags: list[str] | None = None,
    state: str = "published",
    timeout: int = 20,
) -> dict:
    """
    Publish an NPF photo + link post to Tumblr.
    Returns {"ok": bool, "post_id": str, "error": str}.
    Safely no-ops when TUMBLR_ENABLED=false or OAuth token/blog is missing.
    """
    st = get_tumblr_status()
    if not st["enabled"]:
        return {"ok": False, "post_id": "", "error": "TUMBLR_ENABLED is false"}
    if not st["configured"]:
        return {"ok": False, "post_id": "", "error": "Missing TUMBLR_ACCESS_TOKEN or TUMBLR_BLOG_IDENTIFIER"}
    if not image_url or not image_url.startswith(("http://", "https://")):
        return {"ok": False, "post_id": "", "error": "Invalid image_url"}

    token = os.getenv("TUMBLR_ACCESS_TOKEN", "").strip()
    blog = st["blog"]

    blocks = [
        {
            "type": "image",
            "media": [{"url": image_url.strip()}],
            "alt_text": (title or "Anime artwork")[:200],
        },
        {
            "type": "text",
            "text": (title or "Curated Anime Artwork & Collectibles")[:250],
        },
    ]
    if link_url and link_url.startswith(("http://", "https://")):
        blocks.append({
            "type": "link",
            "url": link_url.strip(),
            "title": (title or "View 4K Wallpaper & Merch")[:120],
        })

    clean_tags = [str(t).strip().lstrip("#") for t in (tags or ["anime", "animeart", "wallpaper"]) if str(t).strip()]
    payload = {
        "content": blocks,
        "state": state,
        "tags": ",".join(clean_tags[:10]),
    }

    try:
        r = requests.post(
            f"{TUMBLR_API_BASE}/blog/{blog}/posts",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json=payload,
            timeout=timeout,
        )
        try:
            body = r.json()
        except ValueError:
            body = {}
        if not r.ok or not isinstance(body, dict):
            return {"ok": False, "post_id": "", "error": f"Tumblr HTTP {r.status_code}"}
        resp_obj = body.get("response") or {}
        post_id = str(resp_obj.get("id") or "") if isinstance(resp_obj, dict) else ""
        return {"ok": True, "post_id": post_id, "error": ""}
    except Exception as e:
        return {"ok": False, "post_id": "", "error": str(e)[:120]}
