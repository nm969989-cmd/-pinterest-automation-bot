"""
dead_letter_rescuer.py — Transient Dead-Letter Auto-Rescuer
============================================================
Inspects `dead_letter_queue` and safely re-queues pins that failed due to
temporary/cap issues (e.g., IFTTT cap, HTTP 429/502/503/504, timeout,
webhook outage) while permanently skipping bad/deleted images (404, invalid).
"""

import datetime
import re
import sqlite3
from logger import get_logger

logger = get_logger(__name__)

# Substrings / keywords in fail_reason considered transient / recoverable
TRANSIENT_REASON_KEYWORDS = (
    "ifttt",
    "cap",
    "429",
    "rate limit",
    "timeout",
    "timed out",
    "connection",
    "502",
    "503",
    "504",
    "500",
    "webhook",
    "inactiveconsumer",
    "temporarily",
)

# Permanent errors that should NOT be auto-rescued
PERMANENT_REASON_KEYWORDS = (
    "404",
    "401",
    "not found",
    "file missing",
    "invalid image",
    "corrupt",
    "duplicate",
)

_TRANSIENT_RE = re.compile(
    r"(?:" + "|".join(r"\b" + re.escape(k) + r"\b" for k in TRANSIENT_REASON_KEYWORDS) + r")",
    re.IGNORECASE,
)


def _today_ist() -> str:
    return (datetime.datetime.utcnow() + datetime.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")


def is_recoverable_reason(fail_reason: str) -> bool:
    """Return True if a dead-letter failure reason looks transient/recoverable."""
    reason = (fail_reason or "").strip().lower()
    if not reason:
        return False
    if any(p in reason for p in PERMANENT_REASON_KEYWORDS):
        return False
    return bool(_TRANSIENT_RE.search(reason))


def rescue_transient_dead_letters(dry_run: bool = False, limit: int = 20) -> dict:
    """
    Re-queue recoverable dead-letter pins with retry_count=0.
    Returns dict: {"rescued": int, "skipped": int, "titles": list[str]}.
    """
    from database import _get_conn

    with _get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, post_id, image_path, title, description, link,
                   anime_name, image_url, fail_reason
            FROM dead_letter_queue
            ORDER BY failed_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    rescued = 0
    skipped = 0
    titles = []
    sched_date = _today_ist()

    for r in rows:
        row_id, post_id, image_path, title, description, link, anime_name, image_url, reason = r
        if not is_recoverable_reason(reason):
            skipped += 1
            continue

        safe_title = title or "Untitled Pin"
        safe_post_id = (post_id or "").strip() or f"rescued_{row_id}"
        titles.append(safe_title[:60])
        if dry_run:
            rescued += 1
            continue

        try:
            with _get_conn() as conn:
                conn.execute(
                    """
                    INSERT INTO pin_queue (
                        post_id, image_path, title, description, link,
                        anime_name, image_url, priority, scheduled_date, retry_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 0)
                    """,
                    (
                        safe_post_id,
                        image_path or "",
                        safe_title,
                        description or "",
                        link or "",
                        anime_name or "",
                        image_url or "",
                        sched_date,
                    ),
                )
                conn.execute("DELETE FROM dead_letter_queue WHERE id = ?", (row_id,))
                conn.commit()
            rescued += 1
        except sqlite3.IntegrityError as ie:
            logger.info(f"[DeadLetterRescuer] Skipping duplicate post_id '{safe_post_id}' for '{safe_title}': {ie}")
            skipped += 1
        except Exception as e:
            logger.warning(f"[DeadLetterRescuer] Failed to rescue '{safe_title}': {e}")
            skipped += 1

    if rescued and not dry_run:
        try:
            import jsonbin_sync
            jsonbin_sync.trigger_cloud_sync_now(min_interval_sec=5)
        except Exception:
            pass

    logger.info(
        f"[DeadLetterRescuer] {'DRY RUN: ' if dry_run else ''}"
        f"Rescued {rescued} pin(s), skipped {skipped}."
    )
    return {"rescued": rescued, "skipped": skipped, "titles": titles}
