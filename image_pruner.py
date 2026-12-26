"""
image_pruner.py — Safe Dead-Image Auto-Pruner for /feed.xml & pin_queue
=========================================================================
Checks public `image_url` entries with lightweight HTTP HEAD requests
(falling back to a tiny ranged GET on HTTP 405).
ONLY clears `image_url` on confirmed permanent HTTP 404 or 410 responses —
never touches timeouts, 429s, or 5xx errors so healthy pins are never lost.
"""

import requests
from logger import get_logger

logger = get_logger(__name__)

PERMANENT_DEAD_STATUSES = (404, 410)


def check_image_url_status(url: str, timeout: int = 8) -> int:
    """
    Return HTTP status code for an image URL, or 0 on network/timeout error.
    Uses HEAD first; falls back to ranged GET only if server rejects HEAD (405).
    """
    if not url or not url.startswith(("http://", "https://")):
        return 0
    headers = {"User-Agent": "Animanoizing-ImageChecker/1.0"}
    try:
        res = requests.head(url, headers=headers, timeout=timeout, allow_redirects=True)
        if res.status_code == 405:
            res = requests.get(
                url,
                headers={**headers, "Range": "bytes=0-1"},
                timeout=timeout,
                stream=True,
                allow_redirects=True,
            )
            code = res.status_code
            res.close()
            return code
        return res.status_code
    except Exception:
        return 0


def prune_dead_images(dry_run: bool = False, limit: int = 40) -> dict:
    """
    Scan recent tracked_links and pin_queue image_url values and clear ONLY
    confirmed HTTP 404/410 dead image URLs.
    Returns dict: {"checked": int, "pruned": int, "kept": int, "dead_urls": list[str]}.
    """
    from database import _get_conn

    checked = 0
    pruned = 0
    kept = 0
    dead_urls = []
    status_cache: dict[str, int] = {}

    def _status(u: str) -> int:
        if u not in status_cache:
            status_cache[u] = check_image_url_status(u)
        return status_cache[u]

    try:
        with _get_conn() as conn:
            tl_rows = conn.execute(
                "SELECT code, image_url FROM tracked_links "
                "WHERE image_url IS NOT NULL AND image_url != '' "
                "ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            pq_rows = conn.execute(
                "SELECT id, image_url FROM pin_queue "
                "WHERE image_url IS NOT NULL AND image_url != '' "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
    except Exception as e:
        logger.warning(f"[ImagePruner] DB query failed: {e}")
        return {"checked": 0, "pruned": 0, "kept": 0, "dead_urls": []}

    dead_tl_codes = []
    for code, url in tl_rows:
        checked += 1
        st = _status(url)
        if st in PERMANENT_DEAD_STATUSES:
            dead_tl_codes.append(code)
            if url not in dead_urls:
                dead_urls.append(url)
            pruned += 1
        else:
            kept += 1

    dead_pq_ids = []
    for row_id, url in pq_rows:
        checked += 1
        st = _status(url)
        if st in PERMANENT_DEAD_STATUSES:
            dead_pq_ids.append(row_id)
            if url not in dead_urls:
                dead_urls.append(url)
            pruned += 1
        else:
            kept += 1

    if not dry_run and (dead_tl_codes or dead_pq_ids):
        try:
            with _get_conn() as conn:
                if dead_tl_codes:
                    conn.executemany(
                        "UPDATE tracked_links SET image_url = '' WHERE code = ?",
                        [(c,) for c in dead_tl_codes],
                    )
                if dead_pq_ids:
                    conn.executemany(
                        "UPDATE pin_queue SET image_url = '' WHERE id = ?",
                        [(i,) for i in dead_pq_ids],
                    )
                conn.commit()
        except Exception as e:
            logger.warning(f"[ImagePruner] Failed clearing dead image URLs: {e}")

    logger.info(
        f"[ImagePruner] {'DRY RUN: ' if dry_run else ''}"
        f"Checked {checked}, pruned {pruned}, kept {kept}."
    )
    return {
        "checked": checked,
        "pruned": pruned,
        "kept": kept,
        "dead_urls": dead_urls,
    }
