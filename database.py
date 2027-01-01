import sqlite3
import os
import datetime
import contextlib
import threading
import time
from logger import get_logger
try:
    from catalog_policy import ALLOWED_SITE_EVENT_TYPES as _POLICY_SITE_EVENT_TYPES
except Exception:
    _POLICY_SITE_EVENT_TYPES = (
        "pageview",
        "search",
        "zero_search",
        "buy_click",
        "oos_report",
        "page_not_found",
        "redirect_click",
    )

logger = get_logger(__name__)

_VALID_SITE_EVENT_TYPES = tuple(_POLICY_SITE_EVENT_TYPES)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot_state.db")

_db_lock = threading.RLock()
_local = threading.local()


@contextlib.contextmanager
def _get_conn(timeout: float = 60.0):
    """
    Thread-safe SQLite connection context manager with RLock and thread-local reuse.
    Guarantees concurrency safety across all background threads and web requests.
    """
    with _db_lock:
        if getattr(_local, "conn", None) is not None:
            # Re-entrant call on the same thread: reuse active connection
            yield _local.conn
            return

        conn = None
        for attempt in range(5):
            try:
                conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=timeout)
                conn.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
                conn.execute("PRAGMA synchronous = NORMAL")
                conn.execute("PRAGMA temp_store = MEMORY")
                conn.execute("PRAGMA cache_size = -8000")
                break
            except sqlite3.OperationalError as e:
                if attempt < 4 and ("locked" in str(e).lower() or "busy" in str(e).lower()):
                    time.sleep(0.1 * (2 ** attempt))
                else:
                    raise

        _local.conn = conn
        try:
            with conn:
                yield conn
        finally:
            _local.conn = None
            try:
                conn.close()
            except Exception:
                pass


def init_db():
    """Creates tables if they don't exist yet and enables WAL mode."""
    with _get_conn() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS processed_posts (
                post_id TEXT PRIMARY KEY,
                processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS uploaded_files (
                filename   TEXT PRIMARY KEY,
                uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                title      TEXT,
                anime_name TEXT,
                image_url  TEXT,
                sha256     TEXT,
                phash      TEXT,
                is_organic INTEGER DEFAULT 0
            )
        """)
        # ── Backlog queue table ─────────────────────────────────────────────
        # Stores images waiting to be posted (priority: new > backlog)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pin_queue (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id     TEXT UNIQUE,
                image_path  TEXT,
                title       TEXT,
                description TEXT,
                link        TEXT,
                anime_name  TEXT,
                image_url   TEXT,
                board_id    TEXT DEFAULT '',   -- Pinterest board ID for multi-board routing
                priority    INTEGER DEFAULT 0,   -- 1=new, 0=backlog
                scheduled_date TEXT,             -- YYYY-MM-DD when to post
                retry_count INTEGER DEFAULT 0,   -- auto-retry: drop after 3 fails
                sha256      TEXT,
                phash       TEXT,
                is_organic  INTEGER DEFAULT 0,   -- 1=organic trust pin (no affiliate link), 0=monetized
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # ── Bot Metadata / State Store ──────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_metadata (
                key         TEXT PRIMARY KEY,
                value       TEXT,
                updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Add new columns if upgrading from older schema
        for col in ["anime_name TEXT", "image_url TEXT", "board_id TEXT DEFAULT ''",
                    "retry_count INTEGER DEFAULT 0", "sha256 TEXT", "phash TEXT",
                    "is_organic INTEGER DEFAULT 0"]:
            try:
                conn.execute(f"ALTER TABLE uploaded_files ADD COLUMN {col}")
            except Exception:
                pass
        # Add board_id, retry_count, sha256, phash, is_organic to pin_queue if upgrading from older schema
        for col in ["board_id TEXT DEFAULT ''", "retry_count INTEGER DEFAULT 0",
                    "sha256 TEXT", "phash TEXT", "is_organic INTEGER DEFAULT 0"]:
            try:
                conn.execute(f"ALTER TABLE pin_queue ADD COLUMN {col}")
            except Exception:
                pass

        # ── Dead-Letter Queue (pins that exhausted all retries) ─────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS dead_letter_queue (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id     TEXT,
                image_path  TEXT,
                title       TEXT,
                description TEXT,
                link        TEXT,
                anime_name  TEXT,
                image_url   TEXT,
                fail_reason TEXT,          -- last error / reason for dropping
                retry_count INTEGER DEFAULT 0,
                failed_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # ── Affiliate Link Tracking Tables ──────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tracked_links (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                code            TEXT UNIQUE,
                target_url      TEXT,
                anime_name      TEXT,
                title           TEXT,
                image_url       TEXT DEFAULT '',
                last_checked_at TIMESTAMP,
                is_healed       INTEGER DEFAULT 0,
                heal_count      INTEGER DEFAULT 0,
                created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS link_clicks (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                code           TEXT,
                anime_name     TEXT,
                title          TEXT,
                user_agent     TEXT,
                referrer       TEXT,
                merchant       TEXT DEFAULT 'amazon',
                country        TEXT DEFAULT '',
                image_url      TEXT DEFAULT '',
                image_filename TEXT DEFAULT '',
                click_source   TEXT DEFAULT '',
                clicked_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Add columns to tracked_links if upgrading from older schema
        for col in [
            "image_url TEXT DEFAULT ''",
            "last_checked_at TIMESTAMP",
            "is_healed INTEGER DEFAULT 0",
            "heal_count INTEGER DEFAULT 0",
            "last_price REAL",
            "prev_price REAL",
            "is_price_drop INTEGER DEFAULT 0",
            "drop_pct REAL DEFAULT 0",
            "is_lowest_30d INTEGER DEFAULT 0",
            "price_currency TEXT DEFAULT ''",
            "price_updated_at TIMESTAMP",
            "rating REAL",
            "rating_count INTEGER",
            "coupon_note TEXT",
            "coupon_expires_at TEXT",
        ]:
            try:
                conn.execute(f"ALTER TABLE tracked_links ADD COLUMN {col}")
            except Exception:
                pass

        # Add new columns to link_clicks if upgrading from older schema
        for col in ["merchant TEXT DEFAULT 'amazon'", "country TEXT DEFAULT ''", "image_url TEXT DEFAULT ''", "image_filename TEXT DEFAULT ''", "click_source TEXT DEFAULT ''"]:
            try:
                conn.execute(f"ALTER TABLE link_clicks ADD COLUMN {col}")
            except Exception:
                pass

        # ── Deal Candidates Staging Table (approved via /hub Review Deals) ──
        conn.execute("""
            CREATE TABLE IF NOT EXISTS deal_candidates (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                code           TEXT UNIQUE NOT NULL,
                target_url     TEXT NOT NULL,
                anime_name     TEXT DEFAULT 'Anime',
                title          TEXT DEFAULT 'Anime Merch',
                category       TEXT DEFAULT '',
                image_url      TEXT DEFAULT '',
                last_price     REAL,
                prev_price     REAL,
                drop_pct       REAL DEFAULT 0,
                price_currency TEXT DEFAULT 'INR',
                source         TEXT DEFAULT 'instabox',
                status         TEXT DEFAULT 'pending',
                replaces_code  TEXT DEFAULT '',
                created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                decided_at     TIMESTAMP
            )
        """)
        try:
            conn.execute("ALTER TABLE deal_candidates ADD COLUMN replaces_code TEXT DEFAULT ''")
        except Exception:
            pass
        for _dc_col in ("rating REAL", "rating_count INTEGER"):
            try:
                conn.execute(f"ALTER TABLE deal_candidates ADD COLUMN {_dc_col}")
            except Exception:
                pass

        # ── Anonymous Website Monitoring Events (Zero Cookies / Zero PII) ────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS site_events (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type  TEXT NOT NULL,
                path        TEXT DEFAULT '',
                query       TEXT DEFAULT '',
                code        TEXT DEFAULT '',
                country     TEXT DEFAULT '',
                visitor_key TEXT DEFAULT '',
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_site_events_type_time
            ON site_events (event_type, created_at)
        """)

        # ── Pass 27: Autonomous 4-Platform Automation Tables ────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS enrich_queue (
                code       TEXT PRIMARY KEY,
                reason     TEXT DEFAULT 'pin_click',
                hits       INTEGER DEFAULT 1,
                status     TEXT DEFAULT 'pending',
                queued_at  TEXT,
                updated_at TEXT
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_enrich_queue_priority
            ON enrich_queue (status, hits DESC, updated_at ASC)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS drop_broadcast_log (
                code      TEXT PRIMARY KEY,
                drop_pct  REAL DEFAULT 0,
                price     REAL DEFAULT 0,
                posted_at TEXT
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_drop_broadcast_posted_at
            ON drop_broadcast_log (posted_at)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS swap_audit_log (
                id                   INTEGER PRIMARY KEY AUTOINCREMENT,
                replaces_code        TEXT,
                new_code             TEXT,
                old_url              TEXT,
                old_title            TEXT,
                old_price            REAL,
                old_image_url        TEXT,
                old_price_currency   TEXT,
                old_price_updated_at TEXT,
                old_is_healed        INTEGER,
                old_prev_price       REAL,
                new_url              TEXT,
                new_title            TEXT,
                new_price            REAL,
                kv_pushed            INTEGER DEFAULT 0,
                reverted             INTEGER DEFAULT 0,
                created_at           TEXT
            )
        """)
        for _sa_col in (
            "old_image_url TEXT",
            "old_price_currency TEXT",
            "old_price_updated_at TEXT",
            "old_is_healed INTEGER",
            "old_prev_price REAL",
        ):
            try:
                conn.execute(f"ALTER TABLE swap_audit_log ADD COLUMN {_sa_col}")
            except Exception:
                pass
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_swap_audit_replaces
            ON swap_audit_log (replaces_code, id DESC)
        """)

        # ── Pass 28: 7-Loop History, Strikes & Backlink Tables ──────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sku_price_history (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                code       TEXT,
                merchant   TEXT DEFAULT 'amazon_in',
                price      REAL,
                currency   TEXT DEFAULT 'INR',
                mrp        REAL,
                in_stock   INTEGER DEFAULT 1,
                checked_at TEXT
            )
        """)
        for _sph_col in (
            "merchant TEXT DEFAULT 'amazon_in'",
            "currency TEXT DEFAULT 'INR'",
        ):
            try:
                conn.execute(f"ALTER TABLE sku_price_history ADD COLUMN {_sph_col}")
            except Exception:
                pass
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_sku_price_hist_code_time
            ON sku_price_history (code, checked_at)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sku_health_strikes (
                code          TEXT PRIMARY KEY,
                fail_count    INTEGER DEFAULT 0,
                first_fail_at TEXT,
                last_fail_at  TEXT,
                last_reason   TEXT,
                archived      INTEGER DEFAULT 0,
                archive_url   TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS partner_health_strikes (
                partner        TEXT PRIMARY KEY,
                fail_count     INTEGER DEFAULT 0,
                disabled_in_kv INTEGER DEFAULT 0,
                last_error     TEXT,
                updated_at     TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS backlink_health_log (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                platform    TEXT,
                url         TEXT,
                status_code INTEGER,
                healthy     INTEGER,
                checked_at  TEXT
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_backlink_health_time
            ON backlink_health_log (checked_at)
        """)

        # ── Stock Uploads Tracking Table ─────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS stock_uploads (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                platform    TEXT,
                filename    TEXT,
                title       TEXT,
                status      TEXT DEFAULT 'success',
                uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # ── Are.na Cross-Post Tracking ────────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS arena_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                block_id    INTEGER,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # ── Backlink SEO Waterfall Ledger ────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS backlink_ledger (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT,
                anime_name  TEXT,
                platform    TEXT,
                target_url  TEXT,
                anchor_type TEXT DEFAULT 'pinterest',
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # ── Viral Pin Surge Radar Alerts ─────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS viral_surge_alerts (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                code         TEXT NOT NULL,
                anime_name   TEXT,
                visits_count INTEGER DEFAULT 0,
                clicks_count INTEGER DEFAULT 0,
                surge_score  REAL DEFAULT 0.0,
                alerted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_surge_code_time
            ON viral_surge_alerts (code, alerted_at)
        """)

        # ── Performance indexes (makes scheduler 100x faster) ───────────────
        # Scheduler queries pin_queue every 30s — 2,880 times/day — needs an index
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_queue_sched
            ON pin_queue (scheduled_date, priority DESC, id ASC)
        """)
        # count_posts_today() also runs every 30s — index on uploaded_at
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_uploads_date
            ON uploaded_files (uploaded_at)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_uploads_sha256
            ON uploaded_files (sha256)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_uploads_phash
            ON uploaded_files (phash)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_queue_sha256
            ON pin_queue (sha256)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_queue_phash
            ON pin_queue (phash)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_tracked_code
            ON tracked_links (code)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_tracked_healed
            ON tracked_links (is_healed)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_tracked_checked
            ON tracked_links (last_checked_at)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_clicks_time
            ON link_clicks (clicked_at)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_stock_plat_date
            ON stock_uploads (platform, uploaded_at)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_arena_filename
            ON arena_posts (filename)
        """)

        # ── Bluesky Cross-Post Tracking ───────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bluesky_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_uri    TEXT,
                post_cid    TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_bluesky_filename
            ON bluesky_posts (filename)
        """)

        # ── Raindrop.io Cross-Post Tracking ──────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS raindrop_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                drop_id     INTEGER,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_raindrop_filename
            ON raindrop_posts (filename)
        """)

        # ── Mastodon Cross-Post Tracking ──────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mastodon_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_mastodon_filename
            ON mastodon_posts (filename)
        """)

        # ── Pixelfed Cross-Post Tracking ─────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pixelfed_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_pixelfed_filename
            ON pixelfed_posts (filename)
        """)

        # ── Freeimage.host Cross-Post Tracking ──────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS freeimage_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_freeimage_filename
            ON freeimage_posts (filename)
        """)

        # ── Imghippo Cross-Post Tracking ─────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS imghippo_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_imghippo_filename
            ON imghippo_posts (filename)
        """)

        # ── Wallhaven.cc Cross-Post Tracking ─────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS wallhaven_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_wallhaven_filename
            ON wallhaven_posts (filename)
        """)

        # ── DeviantArt Cross-Post Tracking ──────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS deviantart_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                itemid      INTEGER,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_deviantart_filename
            ON deviantart_posts (filename)
        """)
        try:
            conn.execute("ALTER TABLE deviantart_posts ADD COLUMN post_url TEXT DEFAULT ''")
        except Exception:
            pass

        # ── Nostr Cross-Post Tracking ───────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS nostr_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_nostr_filename
            ON nostr_posts (filename)
        """)

        # ── Diigo Cross-Post Tracking ───────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS diigo_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tumblr_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_diigo_filename
            ON diigo_posts (filename)
        """)
        # ── ImgBB Cross-Post Tracking ────────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS imgbb_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_imgbb_filename
            ON imgbb_posts (filename)
        """)

        # ── ImageKit Cross-Post Tracking ─────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS imagekit_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                title       TEXT,
                image_url   TEXT,
                file_id     TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_imagekit_filename
            ON imagekit_posts (filename)
        """)

        # ── ImgPile Cross-Post Tracking ──────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS imgpile_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT UNIQUE,
                post_url    TEXT,
                title       TEXT,
                image_url   TEXT,
                posted_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_imgpile_filename
            ON imgpile_posts (filename)
        """)



        # ── Bridge Visits Tracking (Analytics & Viral Radar) ─────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bridge_visits (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                code        TEXT NOT NULL,
                anime_name  TEXT,
                title       TEXT,
                user_agent  TEXT,
                referrer    TEXT,
                country     TEXT DEFAULT '',
                is_pinterest INTEGER DEFAULT 0,
                visited_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        try:
            conn.execute("ALTER TABLE bridge_visits ADD COLUMN country TEXT DEFAULT ''")
        except Exception:
            pass
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_bridge_visits_code
            ON bridge_visits (code)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_bridge_visits_time
            ON bridge_visits (visited_at)
        """)

        # ── A/B Title Test Tracking ──────────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ab_tests (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                test_id      TEXT,
                variant      TEXT DEFAULT 'A',
                post_id      TEXT,
                anime_name   TEXT,
                title        TEXT,
                image_url    TEXT,
                bridge_code  TEXT,
                visits       INTEGER DEFAULT 0,
                clicks       INTEGER DEFAULT 0,
                status       TEXT DEFAULT 'running',
                posted_at    TIMESTAMP,
                decided_at   TIMESTAMP,
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(test_id, variant)
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_ab_test_id ON ab_tests (test_id)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_ab_code ON ab_tests (bridge_code)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_ab_status ON ab_tests (status, created_at)
        """)

        # ── Revenue Tracking (estimated earnings) ────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS revenue_log (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                date_ist     TEXT,
                anime_name   TEXT,
                clicks       INTEGER DEFAULT 0,
                est_revenue  REAL DEFAULT 0.0,
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(date_ist, anime_name)
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_revenue_date ON revenue_log (date_ist)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_revenue_anime ON revenue_log (anime_name)
        """)

        # ── Ghost Pin Reviver Tracking ───────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ghost_revive_log (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                original_post_id  TEXT,
                new_post_id       TEXT,
                anime_name        TEXT,
                original_title    TEXT,
                new_title         TEXT,
                image_url         TEXT,
                revived_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_revive_orig ON ghost_revive_log (original_title, anime_name)
        """)
        # ── SEO Keyword Cache Table ──────────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS seo_keyword_cache (
                anime_name    TEXT PRIMARY KEY,
                keywords_json TEXT,
                fetched_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # ── Self-Learning Evolved Keywords Table ─────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS evolved_keywords (
                keyword       TEXT PRIMARY KEY,
                wins          INTEGER DEFAULT 0,
                losses        INTEGER DEFAULT 0,
                total_clicks  INTEGER DEFAULT 0,
                total_visits  INTEGER DEFAULT 0,
                score         REAL DEFAULT 1.0,
                last_updated  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_evolved_keywords_score
            ON evolved_keywords (score DESC, wins DESC)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_uploads_filename
            ON uploaded_files (filename)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_queue_image_url
            ON pin_queue (image_url)
        """)

        try:
            from lowprice_catalog import seed_lowprice_catalog_and_backfill
            seed_lowprice_catalog_and_backfill(conn)
        except Exception as _seed_err:
            logger.warning(f"[DB] lowprice_catalog seed failed: {_seed_err}")

        conn.commit()
    logger.info(f"Database initialized at: {DB_PATH}")


# ── Are.na Cross-Post Tracking ───────────────────────────────────────────────

def is_arena_posted(filename: str) -> bool:
    """Returns True if this image was already posted to Are.na (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM arena_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_arena_posted(filename: str, block_id: int = 0,
                      title: str = "", image_url: str = "") -> None:
    """Records a successful Are.na post. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO arena_posts (filename, block_id, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, block_id, title, image_url)
        )
        conn.commit()




def get_arena_stats(today_str: str = None) -> dict:
    """Returns today's and all-time Are.na posting statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM arena_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM arena_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, image_url, posted_at
            FROM arena_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "image_url": r[2], "posted_at": r[3]}
            for r in recent
        ]
    }



def get_bluesky_stats(today_str: str = None) -> dict:
    """Returns today's and all-time Bluesky posting statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM bluesky_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM bluesky_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, post_uri, post_cid, image_url, posted_at
            FROM bluesky_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "post_uri": r[1], "post_cid": r[2], "image_url": r[3], "posted_at": r[4]}
            for r in recent
        ]
    }


def is_bluesky_posted(filename: str) -> bool:
    """Returns True if this image was already posted to Bluesky (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM bluesky_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_bluesky_posted(filename: str, post_uri: str = "", post_cid: str = "",
                        image_url: str = "") -> None:
    """Records a successful Bluesky post. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO bluesky_posts (filename, post_uri, post_cid, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, post_uri, post_cid, image_url)
        )
        conn.commit()


# ── Raindrop.io Cross-Post Tracking ──────────────────────────────────────────

def is_raindrop_posted(filename: str) -> bool:
    """Returns True if this image was already posted to Raindrop.io (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM raindrop_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_raindrop_posted(filename: str, drop_id: int = 0,
                         title: str = "", image_url: str = "") -> None:
    """Records a successful Raindrop.io post. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO raindrop_posts (filename, drop_id, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, drop_id, title, image_url)
        )
        conn.commit()


def get_raindrop_stats(today_str: str = None) -> dict:
    """Returns today's and all-time Raindrop.io posting statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM raindrop_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM raindrop_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, image_url, posted_at
            FROM raindrop_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "image_url": r[2], "posted_at": r[3]}
            for r in recent
        ]
    }


# ── Mastodon Cross-Post Tracking ─────────────────────────────────────────────

def is_mastodon_posted(filename: str) -> bool:
    """Returns True if this image was already posted to Mastodon (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM mastodon_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_mastodon_posted(filename: str, post_url: str = "",
                         title: str = "", image_url: str = "") -> None:
    """Records a successful Mastodon post. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO mastodon_posts (filename, post_url, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, post_url, title, image_url)
        )
        conn.commit()


def get_mastodon_stats(today_str: str = None) -> dict:
    """Returns today's and all-time Mastodon posting statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM mastodon_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM mastodon_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM mastodon_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ]
    }




# ── Pixelfed Cross-Post Tracking ─────────────────────────────────────────────

def is_pixelfed_posted(filename: str) -> bool:
    """Returns True if this image was already posted to Pixelfed (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM pixelfed_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_pixelfed_posted(filename: str, post_url: str = "",
                         title: str = "", image_url: str = "") -> None:
    """Records a successful Pixelfed post. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO pixelfed_posts (filename, post_url, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, post_url, title, image_url)
        )
        conn.commit()


def get_pixelfed_stats(today_str: str = None) -> dict:
    """Returns today's and all-time Pixelfed posting statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM pixelfed_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM pixelfed_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM pixelfed_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ]
    }


def is_deviantart_posted(filename: str) -> bool:
    """Returns True if this image was already posted to DeviantArt (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM deviantart_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_deviantart_posted(filename: str, post_url: str = "",
                          title: str = "", image_url: str = "", itemid: int = 0) -> None:
    """Records a successful DeviantArt post. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO deviantart_posts (filename, post_url, itemid, title, image_url)
            VALUES (?, ?, ?, ?, ?)
            """,
            (filename, post_url, itemid, title, image_url)
        )
        conn.commit()


def get_deviantart_stats(today_str: str = None) -> dict:
    """Returns today's and all-time DeviantArt posting statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM deviantart_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM deviantart_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM deviantart_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ]
    }


def is_nostr_posted(filename: str) -> bool:
    """Returns True if this image was already posted to Nostr."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM nostr_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_nostr_posted(filename: str, post_url: str = "", title: str = "", image_url: str = "") -> None:
    """Records a successful Nostr post."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO nostr_posts (filename, post_url, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, post_url, title, image_url),
        )
        conn.commit()


def get_nostr_stats(today_str: str = None) -> dict:
    """Returns today's and all-time Nostr posting statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM nostr_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM nostr_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM nostr_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ],
    }


def is_diigo_posted(filename: str) -> bool:
    """Returns True if this image was already bookmarked on Diigo."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM diigo_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_diigo_posted(filename: str, post_url: str = "", title: str = "", image_url: str = "") -> None:
    """Records a successful Diigo bookmark."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO diigo_posts (filename, post_url, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, post_url, title, image_url),
        )
        conn.commit()


def is_tumblr_posted(filename: str) -> bool:
    """Returns True if this image was already published to Tumblr."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM tumblr_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_tumblr_posted(filename: str, post_url: str = "", title: str = "", image_url: str = "") -> None:
    """Records a successful Tumblr NPF photo + link post."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO tumblr_posts (filename, post_url, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, post_url, title, image_url),
        )
        conn.commit()


def get_tumblr_stats(today_str: str = None) -> dict:
    """Returns today's and all-time Tumblr cross-posting statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM tumblr_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM tumblr_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM tumblr_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ],
    }


def get_diigo_stats(today_str: str = None) -> dict:
    """Returns today's and all-time Diigo bookmarking statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM diigo_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM diigo_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM diigo_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ],
    }




# ── ImgBB Cross-Post Tracking ────────────────────────────────────────────────

def is_imgbb_posted(filename: str) -> bool:
    """Returns True if this image was already posted to ImgBB (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM imgbb_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_imgbb_posted(filename: str, post_url: str = "",
                      title: str = "", image_url: str = "") -> None:
    """Records a successful ImgBB upload. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO imgbb_posts (filename, post_url, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, post_url, title, image_url)
        )
        conn.commit()


def get_imgbb_stats(today_str: str = None) -> dict:
    """Returns today's and all-time ImgBB upload statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM imgbb_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM imgbb_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM imgbb_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ]
    }


# ── ImageKit Cross-Post Tracking ─────────────────────────────────────────────

def is_imagekit_posted(filename: str) -> bool:
    """Returns True if this image was already posted to ImageKit (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM imagekit_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_imagekit_posted(filename: str, post_url: str = "",
                         title: str = "", image_url: str = "", file_id: str = "") -> None:
    """Records a successful ImageKit upload. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO imagekit_posts (filename, post_url, title, image_url, file_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (filename, post_url, title, image_url, file_id)
        )
        conn.commit()


def get_imagekit_stats(today_str: str = None) -> dict:
    """Returns today's and all-time ImageKit upload statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM imagekit_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM imagekit_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM imagekit_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ]
    }


# ── ImgPile Cross-Post Tracking ──────────────────────────────────────────────

def is_imgpile_posted(filename: str) -> bool:
    """Returns True if this image was already posted to ImgPile (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM imgpile_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_imgpile_posted(filename: str, post_url: str = "",
                        title: str = "", image_url: str = "") -> None:
    """Records a successful ImgPile upload. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO imgpile_posts (filename, post_url, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, post_url, title, image_url)
        )
        conn.commit()


def get_imgpile_stats(today_str: str = None) -> dict:
    """Returns today's and all-time ImgPile upload statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM imgpile_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM imgpile_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM imgpile_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ]
    }



def get_multi_platform_stats(today_str: str = None) -> dict:
    """Returns an aggregated snapshot of all platforms (Pinterest, Are.na, Bluesky, Raindrop, Mastodon, Pixelfed, Freeimage, Imghippo, Wallhaven, DeviantArt, ImgBB, ImageKit)."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    
    pins_today = get_today_uploads(today_str)
    all_time_pins = get_all_time_stats()
    arena_stats = get_arena_stats(today_str)
    bluesky_stats = get_bluesky_stats(today_str)
    raindrop_stats = get_raindrop_stats(today_str)
    mastodon_stats = get_mastodon_stats(today_str)
    pixelfed_stats = get_pixelfed_stats(today_str)
    freeimage_stats = get_freeimage_stats(today_str)
    imghippo_stats = get_imghippo_stats(today_str)
    wallhaven_stats = get_wallhaven_stats(today_str)
    deviantart_stats = get_deviantart_stats(today_str)
    imgbb_stats = get_imgbb_stats(today_str)
    imagekit_stats = get_imagekit_stats(today_str)
    imgpile_stats = get_imgpile_stats(today_str)

    return {
        "date": today_str,
        "pinterest": {
            "today": len(pins_today),
            "total": all_time_pins.get("total", 0),
            "pins": pins_today,
        },
        "arena": arena_stats,
        "bluesky": bluesky_stats,
        "raindrop": raindrop_stats,
        "mastodon": mastodon_stats,
        "pixelfed": pixelfed_stats,
        "freeimage": freeimage_stats,
        "imghippo": imghippo_stats,
        "wallhaven": wallhaven_stats,
        "deviantart": deviantart_stats,
        "imgbb": imgbb_stats,
        "imagekit": imagekit_stats,
        "imgpile": imgpile_stats,
    }



# ── Freeimage.host Cross-Post Tracking ───────────────────────────────────────

def is_freeimage_posted(filename: str) -> bool:
    """Returns True if this image was already posted to Freeimage.host (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM freeimage_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_freeimage_posted(filename: str, post_url: str = "",
                          title: str = "", image_url: str = "") -> None:
    """Records a successful Freeimage.host upload. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO freeimage_posts (filename, post_url, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, post_url, title, image_url)
        )
        conn.commit()


def get_freeimage_stats(today_str: str = None) -> dict:
    """Returns today's and all-time Freeimage.host upload statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM freeimage_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM freeimage_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM freeimage_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ]
    }




# ── Imghippo Cross-Post Tracking ─────────────────────────────────────────────

def is_imghippo_posted(filename: str) -> bool:
    """Returns True if this image was already posted to Imghippo (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM imghippo_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_imghippo_posted(filename: str, post_url: str = "",
                         title: str = "", image_url: str = "") -> None:
    """Records a successful Imghippo upload. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO imghippo_posts (filename, post_url, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, post_url, title, image_url)
        )
        conn.commit()


def get_imghippo_stats(today_str: str = None) -> dict:
    """Returns today's and all-time Imghippo upload statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM imghippo_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM imghippo_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM imghippo_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ]
    }


# ── Wallhaven.cc Cross-Post Tracking ─────────────────────────────────────────

def is_wallhaven_posted(filename: str) -> bool:
    """Returns True if this image was already posted or syndicated to Wallhaven (prevents duplicates)."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM wallhaven_posts WHERE filename = ?", (filename,)
        ).fetchone()
        return row is not None


def mark_wallhaven_posted(filename: str, post_url: str = "",
                          title: str = "", image_url: str = "") -> None:
    """Records a successful Wallhaven syndication. Ignores duplicates (INSERT OR IGNORE)."""
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO wallhaven_posts (filename, post_url, title, image_url)
            VALUES (?, ?, ?, ?)
            """,
            (filename, post_url, title, image_url)
        )
        conn.commit()


def get_wallhaven_stats(today_str: str = None) -> dict:
    """Returns today's and all-time Wallhaven upload statistics."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        today_count = conn.execute("""
            SELECT COUNT(*) FROM wallhaven_posts
            WHERE date(posted_at, '+5 hours', '+30 minutes') = ?
        """, (today_str,)).fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM wallhaven_posts").fetchone()[0]
        recent = conn.execute("""
            SELECT filename, title, post_url, posted_at
            FROM wallhaven_posts
            ORDER BY id DESC LIMIT 5
        """).fetchall()
    return {
        "today": today_count,
        "total": total_count,
        "recent": [
            {"filename": r[0], "title": r[1], "post_url": r[2], "posted_at": r[3]}
            for r in recent
        ]
    }


# ── Processed Posts (Telegram) ──────────────────────────────────────────────

def is_post_processed(post_id: str) -> bool:
    """Returns True if this Telegram post ID was already handled (in processed_posts or uploaded_files)."""
    if not post_id:
        return False
    safe_id = post_id.replace("/", "_")
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM processed_posts WHERE post_id = ? OR post_id = ? LIMIT 1",
            (post_id, safe_id),
        ).fetchone()
        if row is not None:
            return True
        # Fallback: check if a file derived from this post_id was already uploaded
        u_row = conn.execute(
            "SELECT 1 FROM uploaded_files WHERE filename LIKE ? LIMIT 1",
            (f"%{safe_id}%",),
        ).fetchone()
        return u_row is not None


def mark_post_processed(post_id: str):
    """Marks a Telegram post ID as processed so it won't be re-downloaded."""
    if not post_id:
        return
    with _get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO processed_posts (post_id) VALUES (?)", (post_id,)
        )
        conn.commit()
    try:
        num = int(str(post_id).replace("_", "/").split("/")[-1])
        if num > 0:
            cur_min_raw = get_metadata("oldest_backlog_post_id", "")
            cur_min = int(cur_min_raw) if cur_min_raw.isdigit() else 0
            if cur_min == 0 or num < cur_min:
                set_metadata("oldest_backlog_post_id", str(num))
    except Exception:
        pass


def get_processed_post_count() -> int:
    with _get_conn() as conn:
        return conn.execute("SELECT COUNT(*) FROM processed_posts").fetchone()[0]

# Alias used by telegram_listener
get_processed_count = get_processed_post_count

def get_oldest_seen_post_numeric_id() -> int:
    """Returns the smallest numeric post ID seen across processed_posts, uploaded_files, and bot_metadata."""
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT post_id FROM processed_posts"
        ).fetchall()
        u_rows = conn.execute(
            "SELECT filename FROM uploaded_files WHERE filename LIKE 'post_%'"
        ).fetchall()
    # post_id format: "ChannelName/1234" — extract the number
    ids = []
    for (pid,) in rows:
        try:
            n = int(str(pid).replace("_", "/").split("/")[-1])
            if n > 0:
                ids.append(n)
        except Exception:
            pass
    for (fn,) in u_rows:
        try:
            stem = os.path.splitext(str(fn))[0]
            n = int(stem.split("_")[-1])
            if n > 0:
                ids.append(n)
        except Exception:
            pass
    try:
        meta_min = get_metadata("oldest_backlog_post_id", "")
        if meta_min and meta_min.isdigit() and int(meta_min) > 0:
            ids.append(int(meta_min))
    except Exception:
        pass
    return min(ids) if ids else 0


# ── Uploaded Files (Pinterest) ───────────────────────────────────────────────

def is_file_uploaded(filename: str) -> bool:
    """Returns True if this file was already uploaded to Pinterest."""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM uploaded_files WHERE filename = ?", (filename,)
        ).fetchone()
    return row is not None


def is_image_url_uploaded(image_url: str) -> bool:
    """Double-check: returns True if this image URL was already posted."""
    if not image_url:
        return False
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM uploaded_files WHERE image_url = ?", (image_url,)
        ).fetchone()
    return row is not None


def mark_file_uploaded(filename: str, title: str = "", anime_name: str = "",
                       image_url: str = "", sha256: str = "", phash: str = "",
                       is_organic: int = 0):
    """Records that a file has been successfully uploaded to Pinterest with fingerprints and organic flag."""
    if (not sha256 or not phash) and filename:
        try:
            from image_dedup import get_image_fingerprints
            for cand in [os.path.join("processed", filename), os.path.join("downloads", filename), filename]:
                if os.path.isfile(cand):
                    calc_sha, calc_phash = get_image_fingerprints(cand)
                    sha256 = sha256 or calc_sha
                    phash = phash or calc_phash
                    break
        except Exception:
            pass

    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO uploaded_files (filename, title, anime_name, image_url, sha256, phash, is_organic)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (filename, title, anime_name, image_url, sha256, phash, is_organic),
        )
        conn.execute(
            """
            UPDATE uploaded_files
            SET sha256 = COALESCE(NULLIF(sha256, ''), ?),
                phash = COALESCE(NULLIF(phash, ''), ?),
                is_organic = CASE WHEN ? = 1 THEN 1 ELSE is_organic END
            WHERE filename = ?
            """,
            (sha256, phash, is_organic, filename)
        )
        conn.commit()


def normalize_image_url(url: str) -> str:
    """Strips query parameters, anchors, and trailing slashes for duplicate comparison."""
    if not url or not isinstance(url, str):
        return ""
    import urllib.parse
    try:
        parsed = urllib.parse.urlparse(url.strip())
        clean = f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/").lower()
        return clean
    except Exception:
        return url.strip().split("?")[0].rstrip("/").lower()


def is_image_duplicate(filepath: str = None, sha256: str = None, phash: str = None,
                       image_url: str = None, filename: str = None,
                       max_distance: int = 4, exclude_queue_id: int = None) -> tuple[bool, str]:
    """
    Checks if an image is already in uploaded_files or pin_queue across 4 layers:
    1. Source Image URL (normalized without query params)
    2. Base Filename (normalized, ignoring path)
    3. Exact Cryptographic SHA-256 match
    4. Perceptual Difference Hash (dHash) with Hamming distance <= max_distance
    
    Returns (is_duplicate: bool, reason: str).
    """
    if (not sha256 or not phash) and filepath and os.path.isfile(filepath):
        try:
            from image_dedup import get_image_fingerprints
            calc_sha, calc_phash = get_image_fingerprints(filepath)
            sha256 = sha256 or calc_sha
            phash = phash or calc_phash
        except Exception as e:
            logger.warning(f"[Dedup] Error extracting fingerprints from {filepath}: {e}")

    target_filename = ""
    if filename:
        target_filename = os.path.basename(filename).strip().lower()
    elif filepath:
        target_filename = os.path.basename(filepath).strip().lower()

    generic_names = {"image.jpg", "image.png", "image.jpeg", "download.jpg", "download.png", "processed.jpg", "temp.jpg"}
    if target_filename in generic_names or len(target_filename) < 6:
        target_filename = ""

    norm_url = normalize_image_url(image_url) if image_url else ""

    with _get_conn() as conn:
        # ── Layer 1: Source Image URL check ───────────────────────────────────
        if norm_url and len(norm_url) > 10:
            u_rows = conn.execute(
                "SELECT filename, title, image_url FROM uploaded_files WHERE image_url IS NOT NULL AND image_url != '' ORDER BY uploaded_at DESC LIMIT 2000"
            ).fetchall()
            for u_fn, u_title, u_url in u_rows:
                if normalize_image_url(u_url) == norm_url:
                    return True, f"Source URL match with uploaded pin '{u_title}' ({u_fn})"

            if exclude_queue_id:
                q_rows = conn.execute(
                    "SELECT id, title, image_url FROM pin_queue WHERE image_url IS NOT NULL AND image_url != '' AND id != ?",
                    (exclude_queue_id,)
                ).fetchall()
            else:
                q_rows = conn.execute(
                    "SELECT id, title, image_url FROM pin_queue WHERE image_url IS NOT NULL AND image_url != ''"
                ).fetchall()
            for q_id, q_title, q_url in q_rows:
                if normalize_image_url(q_url) == norm_url:
                    return True, f"Source URL match with queued pin #{q_id} '{q_title}'"

        # ── Layer 2: Base Filename check ──────────────────────────────────────
        if target_filename:
            u_row = conn.execute(
                "SELECT filename, title FROM uploaded_files WHERE lower(filename) = ? LIMIT 1",
                (target_filename,)
            ).fetchone()
            if u_row:
                return True, f"Filename match with uploaded pin '{u_row[1]}' ({u_row[0]})"

            if exclude_queue_id:
                q_items = conn.execute(
                    "SELECT id, title, image_path FROM pin_queue WHERE image_path IS NOT NULL AND id != ?",
                    (exclude_queue_id,)
                ).fetchall()
            else:
                q_items = conn.execute(
                    "SELECT id, title, image_path FROM pin_queue WHERE image_path IS NOT NULL"
                ).fetchall()
            for q_id, q_title, q_path in q_items:
                if q_path and os.path.basename(q_path).strip().lower() == target_filename:
                    return True, f"Filename match with queued pin #{q_id} '{q_title}'"

        # ── Layer 3: Exact SHA-256 match ──────────────────────────────────────
        if sha256:
            row = conn.execute(
                "SELECT filename, title FROM uploaded_files WHERE sha256 = ? LIMIT 1",
                (sha256,)
            ).fetchone()
            if row:
                return True, f"Exact SHA-256 match with uploaded pin '{row[1]}' ({row[0]})"

            if exclude_queue_id:
                row = conn.execute(
                    "SELECT id, title FROM pin_queue WHERE sha256 = ? AND id != ? LIMIT 1",
                    (sha256, exclude_queue_id)
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT id, title FROM pin_queue WHERE sha256 = ? LIMIT 1",
                    (sha256,)
                ).fetchone()
            if row:
                return True, f"Exact SHA-256 match with queued pin #{row[0]} '{row[1]}'"

        # ── Layer 4: Perceptual dHash check ───────────────────────────────────
        if phash and len(phash) == 16:
            try:
                from image_dedup import hamming_distance
                uploads = conn.execute(
                    "SELECT filename, title, phash FROM uploaded_files "
                    "WHERE phash IS NOT NULL AND length(phash) = 16 "
                    "ORDER BY uploaded_at DESC LIMIT 2000"
                ).fetchall()
                for u_fn, u_title, u_phash in uploads:
                    dist = hamming_distance(phash, u_phash)
                    if dist <= max_distance:
                        return True, f"Visual duplicate of uploaded pin '{u_title}' ({u_fn}, dHash dist {dist}/{max_distance})"

                if exclude_queue_id:
                    queue_items = conn.execute(
                        "SELECT id, title, phash FROM pin_queue "
                        "WHERE phash IS NOT NULL AND length(phash) = 16 AND id != ?",
                        (exclude_queue_id,)
                    ).fetchall()
                else:
                    queue_items = conn.execute(
                        "SELECT id, title, phash FROM pin_queue "
                        "WHERE phash IS NOT NULL AND length(phash) = 16"
                    ).fetchall()
                for q_id, q_title, q_phash in queue_items:
                    dist = hamming_distance(phash, q_phash)
                    if dist <= max_distance:
                        return True, f"Visual duplicate of queued pin #{q_id} '{q_title}' (dHash dist {dist}/{max_distance})"
            except ImportError:
                pass

    return False, ""


def is_intentional_repin(post_id: str) -> bool:
    """Returns True if post_id is an intentional A/B Variant B, Viral Spinoff, or Ghost Revival pin."""
    if not post_id:
        return False
    pid = str(post_id).strip().lower()
    return (
        pid.startswith("spinoff_")
        or pid.startswith("revive_")
        or (pid.startswith("ab_") and ("_b_" in pid or pid.endswith("_b")))
    )


def update_stale_queue_dates(today_str: str) -> int:
    """
    Re-dates all pin_queue items whose scheduled_date is in the past to today_str.
    This prevents stale entries from being eligible at every slot indefinitely.
    Should be called once at startup (after restore_db_from_cloud).
    Returns the number of items re-dated.
    """
    with _get_conn() as conn:
        conn.execute(
            "UPDATE pin_queue SET scheduled_date = ? WHERE scheduled_date < ?",
            (today_str, today_str)
        )
        conn.commit()
        n = conn.execute("SELECT changes()").fetchone()[0]
    if n:
        logger.info(f"[DB] Re-dated {n} stale queue item(s) to {today_str} to prevent repeat posting.")
    return n


def purge_already_posted_queue_items() -> int:
    """
    After a cloud restore, scans pin_queue and removes any item that is already
    present in uploaded_files (by filename, SHA-256, or pHash).
    Closes the Render-restart race window where a successfully-posted image
    returns to the queue because the cloud snapshot was taken before the DB sync.
    Returns the number of items removed.
    """
    removed = 0
    try:
        with _get_conn() as conn:
            items = conn.execute(
                "SELECT id, post_id, image_path, title, sha256, phash, image_url FROM pin_queue"
            ).fetchall()
    except Exception as e:
        logger.warning(f"[DB] purge_already_posted_queue_items: query failed: {e}")
        return 0

    for item_id, post_id, img_path, title, sha256, phash, img_url in items:
        # Never remove intentional re-pins (spinoffs, A/B-B, revivals)
        if is_intentional_repin(post_id):
            continue
        is_dup, reason = is_image_duplicate(
            filepath=img_path,
            sha256=sha256 or "",
            phash=phash or "",
            image_url=img_url or "",
            filename=os.path.basename(img_path) if img_path else "",
            exclude_queue_id=item_id,
        )
        if is_dup:
            try:
                with _get_conn() as conn:
                    conn.execute("DELETE FROM pin_queue WHERE id = ?", (item_id,))
                    conn.commit()
                logger.warning(
                    f"[DB] Purged already-posted queue item '{title}' (id={item_id}): {reason}"
                )
                removed += 1
            except Exception as del_err:
                logger.warning(f"[DB] Failed to purge queue item {item_id}: {del_err}")
    if removed:
        logger.info(f"[DB] purge_already_posted_queue_items: removed {removed} duplicate(s) from queue.")
    return removed


def clean_duplicate_queue_items(max_distance: int = 4) -> int:
    """
    Scans the entire pin_queue across all 4 layers (URL, Filename, SHA-256, dHash).
    Removes any queued item that:
    1. Has already been uploaded.
    2. Is a duplicate of an earlier queued item.
    Returns number of purged queue items.
    """
    try:
        from image_dedup import get_image_fingerprints, hamming_distance
    except ImportError:
        return 0

    purged_count = 0
    with _get_conn() as conn:
        items = conn.execute(
            "SELECT id, post_id, image_path, title, sha256, phash, image_url FROM pin_queue ORDER BY priority DESC, id ASC"
        ).fetchall()

    seen_urls = set()
    seen_filenames = set()
    seen_shas = set()
    seen_phashes = []

    generic_names = {"image.jpg", "image.png", "image.jpeg", "download.jpg", "download.png", "processed.jpg", "temp.jpg"}

    for item_id, post_id, img_path, title, sha256, phash, img_url in items:
        if is_intentional_repin(post_id):
            continue
        # Populate missing fingerprints if file exists
        if (not sha256 or not phash) and img_path and os.path.isfile(img_path):
            calc_sha, calc_phash = get_image_fingerprints(img_path)
            sha256 = sha256 or calc_sha
            phash = phash or calc_phash
            if sha256 or phash:
                with _get_conn() as conn:
                    conn.execute(
                        "UPDATE pin_queue SET sha256 = ?, phash = ? WHERE id = ?",
                        (sha256, phash, item_id)
                    )
                    conn.commit()

        base_fn = os.path.basename(img_path).strip().lower() if img_path else ""
        if base_fn in generic_names or len(base_fn) < 6:
            base_fn = ""

        norm_url = normalize_image_url(img_url) if img_url else ""

        # 1. Check against uploaded_files & other items via 4-layer is_image_duplicate
        is_dup, reason = is_image_duplicate(
            filepath=img_path, sha256=sha256, phash=phash,
            image_url=img_url, filename=base_fn,
            max_distance=max_distance, exclude_queue_id=item_id
        )
        if is_dup:
            logger.info(f"[Dedup Scan] Dropping queued pin #{item_id} '{title}': {reason}")
            remove_queued_pin(item_id)
            purged_count += 1
            continue

        # 2. Check intra-queue duplicate tracking (Layer 1: URL)
        if norm_url and norm_url in seen_urls:
            logger.info(f"[Dedup Scan] Dropping duplicate in queue #{item_id} '{title}' (duplicate URL in queue)")
            remove_queued_pin(item_id)
            purged_count += 1
            continue

        # 3. Check intra-queue duplicate tracking (Layer 2: Filename)
        if base_fn and base_fn in seen_filenames:
            logger.info(f"[Dedup Scan] Dropping duplicate in queue #{item_id} '{title}' (duplicate filename in queue)")
            remove_queued_pin(item_id)
            purged_count += 1
            continue

        # 4. Check intra-queue duplicate tracking (Layer 3: SHA-256)
        if sha256 and sha256 in seen_shas:
            logger.info(f"[Dedup Scan] Dropping duplicate in queue #{item_id} '{title}' (duplicate SHA in queue)")
            remove_queued_pin(item_id)
            purged_count += 1
            continue

        # 5. Check intra-queue duplicate tracking (Layer 4: dHash)
        is_intra_queue_dup = False
        if phash and len(phash) == 16:
            for s_phash, s_label in seen_phashes:
                if hamming_distance(phash, s_phash) <= max_distance:
                    logger.info(f"[Dedup Scan] Dropping duplicate in queue #{item_id} '{title}' (matches {s_label})")
                    remove_queued_pin(item_id)
                    purged_count += 1
                    is_intra_queue_dup = True
                    break

        if is_intra_queue_dup:
            continue

        # Register seen
        if norm_url:
            seen_urls.add(norm_url)
        if base_fn:
            seen_filenames.add(base_fn)
        if sha256:
            seen_shas.add(sha256)
        if phash and len(phash) == 16:
            seen_phashes.append((phash, f"#{item_id} '{title}'"))

    return purged_count


def backfill_fingerprints_batch(limit: int = 200) -> int:
    """
    Backfills missing sha256 and phash for uploaded_files and pin_queue rows
    using existing files in processed/ or downloads/.
    Returns count of updated rows.
    """
    try:
        from image_dedup import get_image_fingerprints
    except ImportError:
        return 0

    updated = 0
    with _get_conn() as conn:
        # 1. Backfill pin_queue
        q_rows = conn.execute(
            "SELECT id, image_path FROM pin_queue "
            "WHERE (sha256 IS NULL OR sha256 = '' OR phash IS NULL OR phash = '') "
            "LIMIT ?", (limit,)
        ).fetchall()
        for q_id, img_path in q_rows:
            if img_path and os.path.isfile(img_path):
                sha, phash = get_image_fingerprints(img_path)
                if sha or phash:
                    conn.execute(
                        "UPDATE pin_queue SET sha256 = ?, phash = ? WHERE id = ?",
                        (sha, phash, q_id)
                    )
                    updated += 1

        # 2. Backfill uploaded_files
        u_rows = conn.execute(
            "SELECT filename FROM uploaded_files "
            "WHERE (sha256 IS NULL OR sha256 = '' OR phash IS NULL OR phash = '') "
            "LIMIT ?", (limit,)
        ).fetchall()
        for (fn,) in u_rows:
            target_path = None
            for cand in [os.path.join("processed", fn), os.path.join("downloads", fn), fn]:
                if os.path.isfile(cand):
                    target_path = cand
                    break
            if target_path:
                sha, phash = get_image_fingerprints(target_path)
                if sha or phash:
                    conn.execute(
                        "UPDATE uploaded_files SET sha256 = ?, phash = ? WHERE filename = ?",
                        (sha, phash, fn)
                    )
                    updated += 1
        conn.commit()
    return updated


def get_uploaded_file_image_url(filename: str) -> str:
    """Returns the hosted public image URL stored in uploaded_files for a filename."""
    if not filename:
        return ""
    try:
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT image_url FROM uploaded_files WHERE filename = ? ORDER BY uploaded_at DESC LIMIT 1",
                (filename,)
            ).fetchone()
            if row and row[0]:
                return str(row[0]).strip()
    except Exception:
        pass
    return ""


def get_today_uploads(today_str: str = None) -> list:
    """Returns all pins uploaded today (IST) as list of dicts.
    Uses IST-adjusted date (same as count_posts_today) to avoid UTC/IST mismatch.
    Accepts optional today_str (IST date 'YYYY-MM-DD') or auto-computes it.
    """
    if not today_str:
        # Compute IST date inline to avoid circular imports
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        rows = conn.execute("""
            SELECT title, anime_name, image_url, uploaded_at
            FROM uploaded_files
            WHERE date(uploaded_at, '+5 hours', '+30 minutes') = ?
            ORDER BY uploaded_at DESC
        """, (today_str,)).fetchall()
    return [
        {"title": r[0], "anime": r[1], "image_url": r[2], "uploaded_at": r[3]}
        for r in rows
    ]


def get_all_time_stats() -> dict:
    """Returns all-time upload statistics (today bucketed in IST)."""
    with _get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) FROM uploaded_files").fetchone()[0]
        today = conn.execute(
            "SELECT COUNT(*) FROM uploaded_files "
            "WHERE date(uploaded_at, '+5 hours', '+30 minutes') = date('now', '+5 hours', '+30 minutes')"
        ).fetchone()[0]
        top = conn.execute("""
            SELECT anime_name, COUNT(*) as cnt FROM uploaded_files
            WHERE anime_name IS NOT NULL AND anime_name != ''
            GROUP BY anime_name ORDER BY cnt DESC LIMIT 5
        """).fetchall()
    return {"total": total, "today": today, "top_anime": top}


def get_uploaded_count() -> int:
    with _get_conn() as conn:
        return conn.execute("SELECT COUNT(*) FROM uploaded_files").fetchone()[0]


# ── Pin Queue (multi-day backlog) ────────────────────────────────────────────

def enqueue_pin(post_id: str, image_path: str, title: str, description: str,
                link: str, anime_name: str, image_url: str = "",
                board_id: str = "",
                priority: int = 0, scheduled_date: str = "",
                sha256: str = "", phash: str = "",
                is_organic: int = 0,
                allow_duplicate: bool = False) -> bool:
    """
    Add a pin to the persistent queue.
    priority=1 → new image (posted before backlog)
    priority=0 → backlog image
    is_organic=1 → organic trust pin (no affiliate link)
    allow_duplicate=True → bypasses 4-layer duplicate check (used for A/B Variant B, Spinoffs, Ghost Reviver)
    Returns True if added, False if already in queue or duplicate.
    """
    if (not sha256 or not phash) and image_path and os.path.isfile(image_path):
        try:
            from image_dedup import get_image_fingerprints
            calc_sha, calc_phash = get_image_fingerprints(image_path)
            sha256 = sha256 or calc_sha
            phash = phash or calc_phash
        except Exception:
            pass

    # Pre-enqueue 4-layer duplicate check (skipped for intentional re-pins)
    if not allow_duplicate and not is_intentional_repin(post_id):
        fn = os.path.basename(image_path) if image_path else ""
        is_dup, reason = is_image_duplicate(
            filepath=image_path,
            sha256=sha256,
            phash=phash,
            image_url=image_url,
            filename=fn,
        )
        if is_dup:
            logger.warning(f"[DB] Rejecting enqueue_pin for '{title}': {reason}")
            return False

    if not is_organic:
        try:
            from amazon_search import preflight_validate_destination
            link = preflight_validate_destination(link, anime_name=anime_name, title=title)
        except Exception:
            pass

    with _get_conn() as conn:
        try:
            conn.execute("""
                INSERT OR IGNORE INTO pin_queue
                    (post_id, image_path, title, description, link, anime_name,
                     image_url, board_id, priority, scheduled_date, sha256, phash, is_organic)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (post_id, image_path, title, description, link, anime_name,
                  image_url, board_id, priority, scheduled_date, sha256, phash, is_organic))
            conn.commit()
            return conn.execute(
                "SELECT changes()"
            ).fetchone()[0] > 0
        except Exception as e:
            logger.error(f"[DB] enqueue_pin error: {e}")
            return False


def get_next_queued_pin(today_str: str) -> dict | None:
    """
    Fetch the next pin to post.
    Priority: new images (priority=1) first, then backlog (priority=0).
    Only returns pins scheduled for today or earlier.
    """
    with _get_conn() as conn:
        row = conn.execute("""
            SELECT id, post_id, image_path, title, description, link,
                   anime_name, image_url, priority, board_id, is_organic,
                   sha256, phash, retry_count
            FROM pin_queue
            WHERE scheduled_date <= ?
            ORDER BY priority DESC, id ASC
            LIMIT 1
        """, (today_str,)).fetchone()
    if not row:
        return None
    link_val = row[5]
    is_organic = row[10] if len(row) > 10 and row[10] is not None else 0
    if not is_organic:
        try:
            from amazon_search import preflight_validate_destination
            link_val = preflight_validate_destination(link_val, anime_name=row[6], title=row[3])
        except Exception:
            pass

    return {
        "id": row[0], "post_id": row[1], "image_path": row[2],
        "title": row[3], "description": row[4], "link": link_val,
        "anime_name": row[6], "image_url": row[7], "priority": row[8],
        "board_id": row[9] or "",
        "is_organic": is_organic,
        "sha256": row[11] or "" if len(row) > 11 else "",
        "phash": row[12] or "" if len(row) > 12 else "",
        "retry_count": row[13] or 0 if len(row) > 13 else 0,
    }


def should_next_pin_be_organic(target_ratio: float = 0.20) -> bool:
    """
    Checks recent upload history to determine if the next pin should be organic.
    Maintains the 80/20 ratio (1 organic pin for every 4 affiliate pins).
    Safety Rule: If the last 4 consecutive posts were all monetized (is_organic=0),
    the 5th post MUST be organic to protect domain trust.
    """
    with _get_conn() as conn:
        rows = conn.execute("""
            SELECT is_organic FROM uploaded_files
            ORDER BY uploaded_at DESC LIMIT 4
        """).fetchall()
        if len(rows) >= 4 and all((r[0] or 0) == 0 for r in rows):
            return True
        recent_20 = conn.execute("""
            SELECT is_organic FROM uploaded_files
            ORDER BY uploaded_at DESC LIMIT 20
        """).fetchall()
        if recent_20:
            org_count = sum(1 for r in recent_20 if (r[0] or 0) == 1)
            actual_ratio = org_count / len(recent_20)
            if actual_ratio < target_ratio and len(rows) >= 2 and all((r[0] or 0) == 0 for r in rows[:2]):
                return True
        return False


def get_organic_trust_stats() -> dict:
    """
    Returns telemetry on the 80/20 organic trust ratio:
    total posts, organic count, monetized count, ratio percentage, and current consecutive streak.
    """
    with _get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) FROM uploaded_files").fetchone()[0]
        organic = conn.execute("SELECT COUNT(*) FROM uploaded_files WHERE is_organic = 1").fetchone()[0]
        monetized = total - organic
        ratio_pct = round((organic / max(1, total)) * 100, 1)

        rows = conn.execute("""
            SELECT is_organic FROM uploaded_files
            ORDER BY uploaded_at DESC LIMIT 10
        """).fetchall()
        streak = 0
        for r in rows:
            if (r[0] or 0) == 0:
                streak += 1
            else:
                break

        queue_org = conn.execute("SELECT COUNT(*) FROM pin_queue WHERE is_organic = 1").fetchone()[0]

    return {
        "total_posts": total,
        "organic_posts": organic,
        "monetized_posts": monetized,
        "ratio_pct": ratio_pct,
        "monetized_streak": streak,
        "queue_organic": queue_org,
    }


def rebalance_queue_organic(target_ratio: float = 0.20) -> dict:
    """
    Scans pending pin_queue and rebalances it so that the 80/20 organic trust ratio
    is strictly respected, guaranteeing no more than 4 consecutive monetized pins.
    """
    import re
    import config
    from amazon_search import wrap_with_tracker

    profile_url = getattr(config, "ORGANIC_PIN_LINK", "") or getattr(config, "PINTEREST_PROFILE_URL", "https://in.pinterest.com/muthelyrics/")

    with _get_conn() as conn:
        # Check current monetized streak from upload history
        rows = conn.execute("""
            SELECT is_organic FROM uploaded_files
            ORDER BY uploaded_at DESC LIMIT 10
        """).fetchall()
        simulated_streak = 0
        for r in rows:
            if (r[0] or 0) == 0:
                simulated_streak += 1
            else:
                break

        queue_pins = conn.execute("""
            SELECT id, title, description, link, anime_name, image_url, is_organic
            FROM pin_queue
            ORDER BY priority DESC, id ASC
        """).fetchall()

        rebalanced_count = 0
        org_in_q = 0
        mon_in_q = 0

        for q_id, title, desc, link, anime, img_url, is_org in queue_pins:
            is_org = is_org or 0
            # Needs to be organic if simulated streak >= 4
            should_be_organic = (simulated_streak >= 4)

            if should_be_organic:
                # Force organic
                new_desc = re.sub(r'#ad\b|#affiliate\b|#sponsored\b', '', desc or '').strip()
                new_desc = re.sub(r'\s+', ' ', new_desc)
                conn.execute("""
                    UPDATE pin_queue
                    SET is_organic = 1, link = ?, description = ?
                    WHERE id = ?
                """, (profile_url, new_desc, q_id))
                simulated_streak = 0
                org_in_q += 1
                if not is_org:
                    rebalanced_count += 1
            else:
                # Monetized pin: wrap with tracker if APP_BASE_URL is active and link is direct Amazon link
                new_link = link
                if getattr(config, "APP_BASE_URL", "") and link and "amazon." in link and "/r/" not in link:
                    try:
                        new_link = wrap_with_tracker(link, anime_name=anime or "", title=title or "", image_url=img_url or "")
                    except Exception:
                        new_link = link

                if new_link != link or is_org != 0:
                    conn.execute("""
                        UPDATE pin_queue
                        SET is_organic = 0, link = ?
                        WHERE id = ?
                    """, (new_link, q_id))
                    if is_org != 0 or new_link != link:
                        rebalanced_count += 1
                simulated_streak += 1
                mon_in_q += 1

        conn.commit()

    return {
        "rebalanced": rebalanced_count,
        "organic_in_queue": org_in_q,
        "monetized_in_queue": mon_in_q,
        "simulated_streak": simulated_streak,
    }


def remove_queued_pin(pin_id: int):
    """Remove a pin from the queue after it has been posted."""
    with _get_conn() as conn:
        conn.execute("DELETE FROM pin_queue WHERE id = ?", (pin_id,))
        conn.commit()


def get_queue_counts() -> dict:
    """Returns counts of new vs backlog pins in queue."""
    with _get_conn() as conn:
        new_count = conn.execute(
            "SELECT COUNT(*) FROM pin_queue WHERE priority = 1"
        ).fetchone()[0]
        backlog_count = conn.execute(
            "SELECT COUNT(*) FROM pin_queue WHERE priority = 0"
        ).fetchone()[0]
    return {"new": new_count, "backlog": backlog_count, "total": new_count + backlog_count}


def get_queued_image_basenames() -> set:
    """Basenames of image files still referenced by queued pins (must not be cleaned up)."""
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                "SELECT image_path FROM pin_queue WHERE image_path IS NOT NULL AND image_path != ''"
            ).fetchall()
    except Exception:
        return set()
    return {os.path.basename(str(r[0]).replace("\\", "/")) for r in rows}


def count_posts_today(today_str: str) -> int:
    """Count how many pins were actually uploaded to Pinterest today (IST).
    Uses IST-adjusted date so midnight-5:30 AM UTC posts count for the correct IST day.

    One post can own two rows (processed filename + original filename, both kept
    for dedup), so rows are collapsed by title + minute to count each post once."""
    with _get_conn() as conn:
        return conn.execute(
            "SELECT COUNT(DISTINCT COALESCE(title, '') || '|' || strftime('%Y-%m-%d %H:%M', uploaded_at)) "
            "FROM uploaded_files "
            "WHERE date(uploaded_at, '+5 hours', '+30 minutes') = ?",
            (today_str,)
        ).fetchone()[0]


def count_posts_on_utc_date(utc_date_str: str) -> int:
    """Count how many pins were uploaded on a specific UTC calendar date.
    Used by startup recovery to compare UTC slots vs UTC posts without
    IST/UTC cross-midnight timezone mismatch.
    utc_date_str: 'YYYY-MM-DD' in UTC.
    """
    with _get_conn() as conn:
        return conn.execute(
            "SELECT COUNT(DISTINCT COALESCE(title, '') || '|' || strftime('%Y-%m-%d %H:%M', uploaded_at)) "
            "FROM uploaded_files "
            "WHERE date(uploaded_at) = ?",
            (utc_date_str,)
        ).fetchone()[0]


def increment_retry_count(pin_id: int) -> int:
    """
    Increments retry_count for a queued pin after a failed upload attempt.
    Returns the new retry_count value.
    Used by scheduler to decide whether to keep retrying or drop the pin.
    """
    with _get_conn() as conn:
        conn.execute(
            "UPDATE pin_queue SET retry_count = retry_count + 1 WHERE id = ?",
            (pin_id,)
        )
        conn.commit()
        new_count = conn.execute(
            "SELECT retry_count FROM pin_queue WHERE id = ?", (pin_id,)
        ).fetchone()
    return new_count[0] if new_count else 0


def update_pin_image_path(pin_id: int, new_image_path: str):
    """
    Updates the image_path for a queued pin after the file has been
    re-downloaded (e.g. after Render's ephemeral FS wiped it on restart).
    """
    with _get_conn() as conn:
        conn.execute(
            "UPDATE pin_queue SET image_path = ? WHERE id = ?",
            (new_image_path, pin_id),
        )
        conn.commit()


def move_to_dead_letter(pin: dict, fail_reason: str = ""):
    """
    Moves a failed pin from pin_queue to dead_letter_queue after exhausting retries.
    Preserves full pin metadata so the admin can review and manually re-queue via /deadqueue.
    The pin is NOT deleted from pin_queue here — caller must call remove_queued_pin() separately.
    """
    with _get_conn() as conn:
        try:
            conn.execute("""
                INSERT INTO dead_letter_queue
                    (post_id, image_path, title, description, link, anime_name,
                     image_url, fail_reason, retry_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                pin.get("post_id", ""),
                pin.get("image_path", ""),
                pin.get("title", ""),
                pin.get("description", ""),
                pin.get("link", ""),
                pin.get("anime_name", ""),
                pin.get("image_url", ""),
                fail_reason[:500] if fail_reason else "Max retries exceeded",
                pin.get("retry_count", 0),
            ))
            conn.commit()
            logger.info(f"[DB] Pin moved to dead-letter queue: '{pin.get('title', '')}' — reason: {fail_reason[:80]}")
        except Exception as e:
            logger.error(f"[DB] move_to_dead_letter error: {e}")


def get_dead_letter_pins(limit: int = 20) -> list:
    """
    Returns the most recent dead-letter pins for admin review (/deadqueue command).
    Each row is a dict with full pin metadata plus fail_reason and failed_at.
    """
    with _get_conn() as conn:
        rows = conn.execute("""
            SELECT id, title, anime_name, fail_reason, retry_count, failed_at
            FROM dead_letter_queue
            ORDER BY failed_at DESC
            LIMIT ?
        """, (limit,)).fetchall()
    return [
        {
            "id": r[0], "title": r[1], "anime_name": r[2],
            "fail_reason": r[3], "retry_count": r[4], "failed_at": r[5],
        }
        for r in rows
    ]


def count_dead_letter_pins() -> int:
    """Returns total number of pins in the dead-letter queue."""
    with _get_conn() as conn:
        return conn.execute("SELECT COUNT(*) FROM dead_letter_queue").fetchone()[0]


def clear_dead_letter_queue() -> int:
    """Clears all entries from the dead-letter queue. Returns count deleted."""
    with _get_conn() as conn:
        conn.execute("DELETE FROM dead_letter_queue")
        conn.commit()
        return conn.execute("SELECT changes()").fetchone()[0]


def get_weekly_stats() -> dict:
    """
    Returns posting statistics for the last 7 days.
    Used by the /analytics Telegram command.
    Returns:
      - daily_counts: list of {date, count} for last 7 days
      - top_anime: top 5 anime by pin count this week
      - total_week: total pins this week
      - total_all_time: all-time total pins
      - failed_retries: pins currently stuck in retry queue (retry_count > 0)
    """
    with _get_conn() as conn:
        # Daily counts for last 7 IST calendar days
        daily = conn.execute("""
            SELECT date(uploaded_at, '+5 hours', '+30 minutes') as day, COUNT(*) as cnt
            FROM uploaded_files
            WHERE date(uploaded_at, '+5 hours', '+30 minutes') >= date('now', '+5 hours', '+30 minutes', '-6 days')
            GROUP BY day
            ORDER BY day ASC
        """).fetchall()

        # Top 5 anime this week (IST)
        top_anime = conn.execute("""
            SELECT anime_name, COUNT(*) as cnt
            FROM uploaded_files
            WHERE date(uploaded_at, '+5 hours', '+30 minutes') >= date('now', '+5 hours', '+30 minutes', '-6 days')
              AND anime_name IS NOT NULL AND anime_name != ''
            GROUP BY anime_name
            ORDER BY cnt DESC
            LIMIT 5
        """).fetchall()

        # Total this week (IST)
        total_week = conn.execute("""
            SELECT COUNT(*) FROM uploaded_files
            WHERE date(uploaded_at, '+5 hours', '+30 minutes') >= date('now', '+5 hours', '+30 minutes', '-6 days')
        """).fetchone()[0]

        # All-time total
        total_all = conn.execute(
            "SELECT COUNT(*) FROM uploaded_files"
        ).fetchone()[0]

        # Pins stuck in retry loop
        failed = conn.execute(
            "SELECT COUNT(*) FROM pin_queue WHERE retry_count > 0"
        ).fetchone()[0]

    return {
        "daily_counts": [{"date": r[0], "count": r[1]} for r in daily],
        "top_anime":    [(r[0], r[1]) for r in top_anime],
        "total_week":   total_week,
        "total_all_time": total_all,
        "failed_retries": failed,
    }


# ── Queue management helpers (used by Telegram bot commands) ─────────────────

def clear_pin_queue() -> int:
    """
    Deletes ALL rows from pin_queue.
    Used by the Telegram /clearqueue command.
    Returns number of rows deleted.
    """
    with _get_conn() as conn:
        conn.execute("DELETE FROM pin_queue")
        deleted = conn.execute("SELECT changes()").fetchone()[0]
        conn.commit()
    logger.info(f"[DB] pin_queue cleared: {deleted} pins removed.")
    return deleted


def get_queue_detail() -> list[dict]:
    """
    Returns a per-date breakdown of the pin queue for the /queue Telegram command.
    Each entry: {scheduled_date, new_count, backlog_count}
    Sorted by date ascending.
    """
    with _get_conn() as conn:
        rows = conn.execute("""
            SELECT
                scheduled_date,
                SUM(CASE WHEN priority = 1 THEN 1 ELSE 0 END) AS new_count,
                SUM(CASE WHEN priority = 0 THEN 1 ELSE 0 END) AS backlog_count
            FROM pin_queue
            GROUP BY scheduled_date
            ORDER BY scheduled_date ASC
        """).fetchall()
    return [
        {"date": r[0], "new": r[1], "backlog": r[2]}
        for r in rows
    ]


def get_upcoming_queued_pins(limit: int = 5) -> list[dict]:
    """
    Returns the next `limit` pins in line to be posted, ordered by priority DESC, id ASC.
    Used by /queue to show the titles and anime names of upcoming pins.
    """
    with _get_conn() as conn:
        rows = conn.execute("""
            SELECT id, title, anime_name, priority, scheduled_date
            FROM pin_queue
            ORDER BY priority DESC, id ASC
            LIMIT ?
        """, (limit,)).fetchall()
    return [
        {
            "id": r[0],
            "title": r[1],
            "anime_name": r[2],
            "priority": r[3],
            "scheduled_date": r[4]
        }
        for r in rows
    ]



def pop_next_pin_for_immediate_post() -> dict | None:
    """
    Fetches and REMOVES the next highest-priority pin from the queue,
    regardless of its scheduled_date. Used by /post_now Telegram command.
    Returns pin dict or None if queue is empty.
    """
    with _get_conn() as conn:
        row = conn.execute("""
            SELECT id, post_id, image_path, title, description, link,
                   anime_name, image_url, priority, board_id, is_organic
            FROM pin_queue
            ORDER BY priority DESC, id ASC
            LIMIT 1
        """).fetchone()
        if not row:
            return None
        # Remove from queue immediately (optimistic — upload may still fail)
        conn.execute("DELETE FROM pin_queue WHERE id = ?", (row[0],))
        conn.commit()
    link_val = row[5]
    is_organic = row[10] if len(row) > 10 and row[10] is not None else 0
    if not is_organic:
        try:
            from amazon_search import preflight_validate_destination
            link_val = preflight_validate_destination(link_val, anime_name=row[6], title=row[3])
        except Exception:
            pass

    return {
        "id": row[0], "post_id": row[1], "image_path": row[2],
        "title": row[3], "description": row[4], "link": link_val,
        "anime_name": row[6], "image_url": row[7], "priority": row[8],
        "board_id": row[9] or "",
        "is_organic": is_organic,
    }


# ── Click Tracking & Affiliate Analytics ──────────────────────────────────────

def create_tracked_link(target_url: str, anime_name: str = "", title: str = "", image_url: str = "") -> str:
    """
    Stores a destination URL and returns a short code.
    If target_url is a direct product (/dp/ASIN), embeds the ASIN (e.g. 'dp_B0CHR8R1L3')
    making the link stateless and 100% resilient across server restarts.
    Also stores image_url for the multi-merchant showcase bridge page.
    """
    import hashlib, time, random, re

    # Never allow self-referential /r/ or /p/ URLs into tracked_links
    if "/r/" in target_url or "/p/" in target_url or "onrender.com" in target_url:
        asin_embedded = re.search(r'dp_([A-Z0-9]{10})', target_url)
        if asin_embedded:
            target_url = f"https://www.amazon.com/dp/{asin_embedded.group(1)}?tag=animeasthet-20&linkCode=ogi&th=1&psc=1"
        else:
            import urllib.parse
            q = urllib.parse.quote_plus(f"{anime_name or 'anime'} merchandise poster figure".strip())
            target_url = f"https://www.amazon.com/s?k={q}&tag=animeasthet-20&sort=review-rank"

    asin_match = re.search(r'/(?:dp|gp/product)/([A-Z0-9]{10})', target_url)
    if asin_match:
        code = f"dp_{asin_match.group(1)}"
    else:
        seed = f"{target_url}_{anime_name}_{time.time()}_{random.random()}"
        code = hashlib.md5(seed.encode()).hexdigest()[:6]

    with _get_conn() as conn:
        try:
            conn.execute("""
                INSERT OR REPLACE INTO tracked_links (code, target_url, anime_name, title, image_url)
                VALUES (?, ?, ?, ?, ?)
            """, (code, target_url, anime_name, title, image_url))
            conn.commit()
        except Exception as e:
            logger.error(f"[DB] Error creating tracked link: {e}")
    return code


def record_tracked_link(code: str, target_url: str, anime_name: str = "", title: str = "", image_url: str = "") -> bool:
    """Store or update a tracked link with a specific pre-assigned code."""
    import re
    if "/r/" in target_url or "/p/" in target_url or "onrender.com" in target_url:
        asin_embedded = re.search(r'dp_([A-Z0-9]{10})', target_url)
        if asin_embedded:
            target_url = f"https://www.amazon.com/dp/{asin_embedded.group(1)}?tag=animeasthet-20&linkCode=ogi&th=1&psc=1"
        else:
            import urllib.parse
            q = urllib.parse.quote_plus(f"{anime_name or 'anime'} merchandise poster figure".strip())
            target_url = f"https://www.amazon.com/s?k={q}&tag=animeasthet-20&sort=review-rank"
    with _get_conn() as conn:
        try:
            conn.execute("""
                INSERT OR REPLACE INTO tracked_links (code, target_url, anime_name, title, image_url)
                VALUES (?, ?, ?, ?, ?)
            """, (code.strip(), target_url.strip(), (anime_name or "")[:200], (title or "")[:200], (image_url or "").strip()))
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB] Error recording tracked link: {e}")
            return False


def _lookup_asin_metadata(conn, asin: str) -> tuple[str, str, str]:
    """
    Recovers (anime_name, title, image_url) for a stateless dp_<ASIN> or ASIN code
    from tracked_links, pin_queue, or bridge_visits when exact code row is missing.
    """
    try:
        r = conn.execute(
            "SELECT anime_name, title, image_url FROM tracked_links "
            "WHERE target_url LIKE ? AND anime_name != '' AND anime_name != 'Anime' "
            "ORDER BY created_at DESC LIMIT 1",
            (f"%/dp/{asin}%",),
        ).fetchone()
        if r:
            return r[0] or "Anime", r[1] or "Anime Merchandise", r[2] or ""
    except Exception:
        pass

    try:
        r = conn.execute(
            "SELECT anime_name, title, image_url FROM pin_queue "
            "WHERE link LIKE ? ORDER BY id DESC LIMIT 1",
            (f"%{asin}%",),
        ).fetchone()
        if r and (r[0] or r[1]):
            return r[0] or "Anime", r[1] or "Anime Merchandise", r[2] or ""
    except Exception:
        pass

    try:
        r = conn.execute(
            "SELECT anime_name, title FROM bridge_visits "
            "WHERE code = ? AND anime_name != '' AND anime_name != 'Anime' "
            "ORDER BY id DESC LIMIT 1",
            (f"dp_{asin}",),
        ).fetchone()
        if r:
            return r[0] or "Anime", r[1] or "Anime Merchandise", ""
    except Exception:
        pass

    return "Anime", "Anime Product", ""


def get_tracked_link_data(code: str) -> dict:
    """
    Returns full tracked link data (target_url, anime_name, title, image_url).
    Supports stateless ASIN self-healing if code was not found in DB.
    """
    from config import AMAZON_AFFILIATE_TAG
    tag = AMAZON_AFFILIATE_TAG or "animeasthet-20"

    with _get_conn() as conn:
        row = conn.execute("""
            SELECT target_url, anime_name, title, image_url FROM tracked_links WHERE code = ?
        """, (code,)).fetchone()
        if row:
            return {
                "target_url": row[0] or "",
                "anime_name": row[1] or "Anime",
                "title":      row[2] or "Anime Merchandise",
                "image_url":  row[3] or "",
            }

    # Stateless recovery for ASIN codes
    asin = None
    if code.startswith("dp_") and len(code) == 13 and code[3:].isalnum():
        asin = code[3:]
    elif len(code) == 10 and code.isalnum() and code.isupper():
        asin = code

    if asin:
        direct_product_url = f"https://www.amazon.com/dp/{asin}?tag={tag}&linkCode=ogi&th=1&psc=1"
        with _get_conn() as conn:
            rec_anime, rec_title, rec_img = _lookup_asin_metadata(conn, asin)
        return {
            "target_url": direct_product_url,
            "anime_name": rec_anime,
            "title":      rec_title,
            "image_url":  rec_img,
        }

    fallback_url = f"https://www.amazon.com/s?k=anime+merchandise+poster+figure&tag={tag}&sort=review-rank"
    return {
        "target_url": fallback_url,
        "anime_name": "Anime",
        "title":      "Anime Merchandise",
        "image_url":  "",
    }


def record_link_click(code: str, user_agent: str = "", referrer: str = "", merchant: str = "amazon", country: str = "", click_source: str = "") -> tuple[str, str, str]:
    """
    Records a click for the given link code, merchant, visitor country, and source.
    Automatically captures image attribution from tracked_links.
    Returns: (target_url, anime_name, title)
    """
    import re, os
    from config import AMAZON_AFFILIATE_TAG
    tag = AMAZON_AFFILIATE_TAG or "animeasthet-20"
    country_code = (country or "").strip().upper()[:10]
    src_clean = (click_source or "").strip().lower()[:16]

    with _get_conn() as conn:
        row = conn.execute("""
            SELECT target_url, anime_name, title, image_url FROM tracked_links WHERE code = ?
        """, (code,)).fetchone()

        if row:
            target_url, anime_name, title = row[0], row[1] or "Anime", row[2] or "Anime Merch"
            img_url = row[3] or ""
            img_filename = os.path.basename(img_url.rstrip("/")) if img_url else ""
            try:
                conn.execute("""
                    INSERT INTO link_clicks
                        (code, anime_name, title, user_agent, referrer, merchant, country, image_url, image_filename, click_source)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (code, anime_name, title, user_agent[:255], referrer[:255], merchant[:50],
                      country_code, img_url[:500], img_filename[:200], src_clean))
            except Exception:
                conn.execute("""
                    INSERT INTO link_clicks
                        (code, anime_name, title, user_agent, referrer, merchant, country, image_url, image_filename)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (code, anime_name, title, user_agent[:255], referrer[:255], merchant[:50],
                      country_code, img_url[:500], img_filename[:200]))
            conn.commit()
            return target_url, anime_name, title

        # Stateless self-healing recovery: reconstruct direct product URL from ASIN code
        asin = None
        if code.startswith("dp_") and len(code) == 13 and code[3:].isalnum():
            asin = code[3:]
        elif len(code) == 10 and code.isalnum() and code.isupper():
            asin = code

        if asin:
            direct_product_url = (
                f"https://www.amazon.com/dp/{asin}"
                f"?tag={tag}&linkCode=ogi&th=1&psc=1"
            )
            rec_anime, rec_title, rec_img = _lookup_asin_metadata(conn, asin)
            rec_img_fn = os.path.basename(rec_img.rstrip("/")) if rec_img else ""
            logger.info(f"[DB] Reconstructed stateless product link for ASIN: {asin} ({rec_anime})")
            try:
                conn.execute("""
                    INSERT OR REPLACE INTO tracked_links (code, target_url, anime_name, title, image_url)
                    VALUES (?, ?, ?, ?, ?)
                """, (code, direct_product_url, rec_anime, rec_title, rec_img[:500]))
                conn.execute("""
                    INSERT INTO link_clicks
                        (code, anime_name, title, user_agent, referrer, merchant, country, image_url, image_filename, click_source)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (code, rec_anime, rec_title, user_agent[:255], referrer[:255], merchant[:50],
                      country_code, rec_img[:500], rec_img_fn[:200], src_clean))
                conn.commit()
            except Exception:
                pass
            return direct_product_url, rec_anime, rec_title

        # Best-in-class fallback: clean anime merchandise search (NO broken category node)
        fallback_url = (
            f"https://www.amazon.com/s?k=anime+merchandise+poster+figure"
            f"&tag={tag}&sort=review-rank"
        )
        return fallback_url, "Anime", "Anime Merch"


def count_clicks_today() -> int:
    """Returns number of affiliate link clicks received today (IST)."""
    with _get_conn() as conn:
        row = conn.execute("""
            SELECT COUNT(*) FROM link_clicks
            WHERE date(clicked_at, '+5 hours', '+30 minutes') = date('now', '+5 hours', '+30 minutes')
        """).fetchone()
        return row[0] if row else 0


def get_top_clicked_products(days: int = 7, limit: int = 5) -> list[dict]:
    """Returns top clicked products in the last `days` days for daily digest & pin prioritization."""
    with _get_conn() as conn:
        try:
            rows = conn.execute(
                """
                SELECT lc.code,
                       COALESCE(NULLIF(MAX(lc.title), ''), MAX(tl.title), lc.code) AS title,
                       COALESCE(NULLIF(MAX(lc.anime_name), ''), MAX(tl.anime_name), 'Anime') AS anime_name,
                       COUNT(*) AS clicks
                FROM link_clicks lc
                LEFT JOIN tracked_links tl ON tl.code = lc.code
                WHERE lc.clicked_at >= datetime('now', ?)
                  AND lc.code IS NOT NULL AND lc.code != ''
                GROUP BY lc.code
                ORDER BY clicks DESC
                LIMIT ?
                """,
                (f"-{int(days)} days", int(limit)),
            ).fetchall()
            return [
                {"code": str(r[0]), "title": str(r[1])[:55], "anime_name": str(r[2]), "clicks": int(r[3] or 0)}
                for r in rows
            ]
        except Exception:
            return []


_BOT_UA_MARKERS = (
    "bot",
    "crawler",
    "spider",
    "slurp",
    "bingpreview",
    "facebookexternalhit",
    "headlesschrome",
    "curl/",
    "python-requests",
    "uptime",
)

_CATEGORY_PATTERNS = (
    ("hoodies", r"\b(?:hoodies?|sweatshirts?|pullovers?|zipper\s+jackets?|jackets?)\b"),
    ("wall-stickers", r"\b(?:stickers?|decals?|vinyl|murals?|wallpapers?|wall\s+paper)\b"),
    ("keychains", r"\b(?:keychains?|key\s+chains?|keyrings?|key\s+rings?|lanyards?|pendants?|necklaces?|bracelets?)\b"),
    ("dresses", r"\b(?:dresses?|t-?shirts?|tees?|shirts?|oversized|cosplay|costumes?|kimonos?|robes?|haori|jerseys?|kurti|crop\s+tops?|apparel)\b"),
    ("wall-paint", r"\b(?:posters?|wall\s+art|paintings?|wall\s+paint|canvas|frames?|scrolls?|tapestr(?:y|ies)|prints?|displate|metal\s+plates?|plaques?|art\s+boards?)\b"),
    ("desk-setup", r"\b(?:desk\s*mats?|desk|mousepads?|mouse\s+pads?|lamps?|lights?|led|figures?|figurines?|bobbleheads?|statues?|plush(?:ies)?|mugs?|cups?|bottles?|stands?|holders?|clocks?|notebooks?|diar(?:y|ies))\b"),
)


def _infer_merch_category(title: str, explicit_category: str = "") -> str:
    """Infer canonical merch category from explicit column (if valid) or product title."""
    import re as _re
    valid = {"hoodies", "dresses", "keychains", "wall-stickers", "wall-paint", "desk-setup", "other"}
    exp = str(explicit_category or "").strip().lower()
    if exp in valid and exp != "other":
        return exp
    t = str(title or "").strip().lower()
    if not t:
        return "other"
    for cat, pat in _CATEGORY_PATTERNS:
        if _re.search(pat, t):
            return cat
    return "other"


def get_top_clicked_series_and_categories(days: int = 7, limit: int = 6) -> dict:
    """
    Read-only 7d (configurable) IST click rollup grouped by anime series and inferred
    merch category, excluding bot clicks. Safely handles schemas with or without
    optional columns (e.g. `link_clicks.is_bot`, `tracked_links.category`).
    """
    d = max(1, min(365, int(days or 7)))
    lim = max(1, min(50, int(limit or 6)))
    out = {"days": d, "total_clicks": 0, "series": [], "categories": []}
    with _get_conn() as conn:
        try:
            lc_cols = {str(r[1]).lower() for r in conn.execute("PRAGMA table_info(link_clicks)").fetchall()}
            if not lc_cols or "clicked_at" not in lc_cols:
                return out
            tl_cols = {str(r[1]).lower() for r in conn.execute("PRAGMA table_info(tracked_links)").fetchall()}

            has_lc_code = "code" in lc_cols
            has_lc_anime = "anime_name" in lc_cols
            has_lc_title = "title" in lc_cols
            has_lc_ua = "user_agent" in lc_cols
            has_lc_is_bot = "is_bot" in lc_cols

            has_tl_join = has_lc_code and "code" in tl_cols
            has_tl_anime = has_tl_join and "anime_name" in tl_cols
            has_tl_title = has_tl_join and "title" in tl_cols
            has_tl_cat = has_tl_join and "category" in tl_cols

            anime_parts = []
            if has_lc_anime:
                anime_parts.append("NULLIF(TRIM(lc.anime_name), '')")
            if has_tl_anime:
                anime_parts.append("NULLIF(TRIM(tl.anime_name), '')")
            anime_expr = f"COALESCE({', '.join(anime_parts)}, 'Anime')" if anime_parts else "'Anime'"

            title_parts = []
            if has_lc_title:
                title_parts.append("NULLIF(TRIM(lc.title), '')")
            if has_tl_title:
                title_parts.append("NULLIF(TRIM(tl.title), '')")
            title_expr = f"COALESCE({', '.join(title_parts)}, '')" if title_parts else "''"

            cat_expr = "COALESCE(TRIM(tl.category), '')" if has_tl_cat else "''"
            ua_expr = "COALESCE(lc.user_agent, '')" if has_lc_ua else "''"
            join_sql = "LEFT JOIN tracked_links tl ON tl.code = lc.code" if has_tl_join else ""
            bot_sql = "AND COALESCE(lc.is_bot, 0) = 0" if has_lc_is_bot else ""

            rows = conn.execute(
                f"""
                SELECT {anime_expr} AS anime_name,
                       {title_expr} AS title,
                       {cat_expr} AS category,
                       {ua_expr} AS user_agent
                FROM link_clicks lc
                {join_sql}
                WHERE datetime(lc.clicked_at, '+5 hours', '+30 minutes')
                      >= datetime('now', '+5 hours', '+30 minutes', ?)
                  {bot_sql}
                """,
                (f"-{d} days",),
            ).fetchall()

            from catalog_policy import infer_anime_series as _cp_infer_series, infer_merch_category as _cp_infer_cat
            series_counts: dict[str, int] = {}
            cat_counts: dict[str, int] = {}
            total_clicks = 0
            for anime_raw, title_raw, cat_raw, ua_raw in rows:
                ua_low = str(ua_raw or "").lower()
                if ua_low and any(m in ua_low for m in _BOT_UA_MARKERS):
                    continue
                total_clicks += 1
                anime = str(anime_raw or "Anime").strip() or "Anime"
                title_str = str(title_raw or "")
                if anime.lower() in ("anime", "general", "unknown", ""):
                    inferred_series = _cp_infer_series(title_str)
                    if inferred_series:
                        anime = inferred_series
                cat = _infer_merch_category(title_str, str(cat_raw or ""))
                if cat in ("", "other", "general"):
                    cp_cat = _cp_infer_cat(title_str)
                    if cp_cat and cp_cat != "under-999":
                        cat = cp_cat
                series_counts[anime] = series_counts.get(anime, 0) + 1
                cat_counts[cat] = cat_counts.get(cat, 0) + 1

            out["total_clicks"] = total_clicks
            out["series"] = [
                [name, cnt]
                for name, cnt in sorted(series_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:lim]
            ]
            out["categories"] = [
                [cat, cnt]
                for cat, cnt in sorted(cat_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:lim]
            ]
        except Exception:
            return {"days": d, "total_clicks": 0, "series": [], "categories": []}
    return out


def get_clicks_24h_by_source() -> dict:
    """Returns click counts over the last 24h grouped by click_source (cf, pin, tg, web)."""
    out = {"cf": 0, "pin": 0, "tg": 0, "web": 0}
    with _get_conn() as conn:
        try:
            rows = conn.execute(
                """
                SELECT LOWER(COALESCE(NULLIF(TRIM(click_source), ''), 'web')) AS src, COUNT(*)
                FROM link_clicks
                WHERE clicked_at >= datetime('now', '-24 hours')
                GROUP BY src
                """
            ).fetchall()
            for r in rows:
                k = str(r[0] or "web").strip().lower()
                if k not in out:
                    k = "web"
                out[k] += int(r[1] or 0)
        except Exception:
            pass
    return out


def record_site_event(
    event_type: str,
    path: str = "",
    query: str = "",
    code: str = "",
    country: str = "",
    visitor_key: str = "",
) -> bool:
    """Safely record an anonymous website monitoring event (zero raw IP/PII)."""
    ev = str(event_type or "").strip().lower()
    if ev not in _VALID_SITE_EVENT_TYPES:
        return False
    try:
        with _get_conn() as conn:
            conn.execute(
                """
                INSERT INTO site_events (event_type, path, query, code, country, visitor_key)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    ev,
                    str(path or "")[:160],
                    str(query or "").strip().lower()[:80],
                    str(code or "").strip()[:64],
                    str(country or "").strip().upper()[:8],
                    str(visitor_key or "").strip()[:16],
                ),
            )
            conn.commit()
        return True
    except Exception:
        return False


def prune_old_site_events(days: int = 30) -> int:
    """Delete anonymous site_events rows older than `days` days to keep SQLite compact."""
    d = max(7, min(365, int(days or 30)))
    try:
        with _get_conn() as conn:
            cur = conn.execute(
                "DELETE FROM site_events WHERE created_at < datetime('now', ?)",
                (f"-{d} days",),
            )
            conn.commit()
            return int(cur.rowcount or 0)
    except Exception:
        return 0


def get_site_monitoring_stats(hours: int = 24) -> dict:
    """Aggregate anonymous website traffic, searches, zero-result searches, and buy clicks."""
    h = max(1, min(720, int(hours or 24)))
    out = {
        "pageviews": 0,
        "unique_visitors": 0,
        "searches": 0,
        "zero_searches": 0,
        "buy_clicks": 0,
        "oos_reports": 0,
        "oos_non_test_reports": 0,
        "edge_redirect_clicks": 0,
        "not_found_404": 0,
        "top_queries": [],
        "zero_result_queries": [],
        "top_oos_codes": [],
    }
    try:
        win = f"-{h} hours"
        with _get_conn() as conn:
            rows = conn.execute(
                "SELECT event_type, COUNT(*) FROM site_events "
                "WHERE created_at >= datetime('now', ?) GROUP BY event_type",
                (win,),
            ).fetchall()
            for r in rows:
                et, cnt = str(r[0] or ""), int(r[1] or 0)
                if et == "pageview":
                    out["pageviews"] = cnt
                elif et == "search":
                    out["searches"] += cnt
                elif et == "zero_search":
                    out["zero_searches"] += cnt
                    out["searches"] += cnt
                elif et == "buy_click":
                    out["buy_clicks"] = cnt
                elif et == "oos_report":
                    out["oos_reports"] = cnt
                elif et == "redirect_click":
                    out["edge_redirect_clicks"] = cnt
                elif et == "page_not_found":
                    out["not_found_404"] = cnt
            u_row = conn.execute(
                "SELECT COUNT(DISTINCT visitor_key) FROM site_events "
                "WHERE event_type = 'pageview' AND visitor_key != '' "
                "AND created_at >= datetime('now', ?)",
                (win,),
            ).fetchone()
            out["unique_visitors"] = int(u_row[0]) if u_row and u_row[0] else 0
            tq = conn.execute(
                "SELECT query, COUNT(*) AS cnt FROM site_events "
                "WHERE event_type IN ('search', 'zero_search') AND query != '' "
                "AND created_at >= datetime('now', ?) "
                "GROUP BY query ORDER BY cnt DESC LIMIT 5",
                (win,),
            ).fetchall()
            out["top_queries"] = [[str(r[0]), int(r[1] or 0)] for r in tq]
            zq = conn.execute(
                "SELECT query, COUNT(*) AS cnt FROM site_events "
                "WHERE event_type = 'zero_search' AND query != '' "
                "AND created_at >= datetime('now', ?) "
                "GROUP BY query ORDER BY cnt DESC LIMIT 5",
                (win,),
            ).fetchall()
            out["zero_result_queries"] = [[str(r[0]), int(r[1] or 0)] for r in zq]
            oos_rows = conn.execute(
                "SELECT code, COUNT(*) AS cnt FROM site_events "
                "WHERE event_type = 'oos_report' AND code != '' "
                "AND UPPER(code) NOT LIKE '%TEST%' AND code LIKE 'dp_%' "
                "AND created_at >= datetime('now', ?) "
                "GROUP BY code ORDER BY cnt DESC LIMIT 10",
                (win,),
            ).fetchall()
            out["top_oos_codes"] = [[str(r[0]), int(r[1] or 0)] for r in oos_rows]
            oos_nt = conn.execute(
                "SELECT COUNT(*) FROM site_events "
                "WHERE event_type = 'oos_report' AND code != '' "
                "AND UPPER(code) NOT LIKE '%TEST%' AND code LIKE 'dp_%' "
                "AND created_at >= datetime('now', ?)",
                (win,),
            ).fetchone()
            out["oos_non_test_reports"] = int(oos_nt[0]) if oos_nt and oos_nt[0] else 0
    except Exception:
        pass
    return out


def upsert_deal_candidate(data: dict) -> bool:
    """Insert or update a pending deal candidate staged for Telegram /hub approval."""
    code = str(data.get("code") or "").strip()
    target_url = str(data.get("target_url") or "").strip()
    if not code or not target_url:
        return False
    anime_name = str(data.get("anime_name") or "Anime").strip()[:120]
    title = str(data.get("title") or "Anime Merch").strip()[:220]
    category = str(data.get("category") or "").strip().lower()[:40]
    image_url = str(data.get("image_url") or "").strip()[:500]
    last_price = float(data["last_price"]) if data.get("last_price") not in (None, "") else None
    prev_price = float(data["prev_price"]) if data.get("prev_price") not in (None, "") else None
    drop_pct = float(data.get("drop_pct") or 0.0)
    if drop_pct <= 0 and prev_price and last_price and prev_price > last_price > 0:
        drop_pct = round(((prev_price - last_price) / prev_price) * 100.0, 1)
    price_currency = str(data.get("price_currency") or "INR").strip().upper()[:8]
    source = str(data.get("source") or "instabox").strip()[:40]
    rating = float(data["rating"]) if data.get("rating") not in (None, "") else None
    rating_count = int(data["rating_count"]) if data.get("rating_count") not in (None, "") else None
    replaces_code = str(data.get("replaces_code") or "").strip()[:64]
    with _get_conn() as conn:
        try:
            conn.execute(
                """
                INSERT INTO deal_candidates
                  (code, target_url, anime_name, title, category, image_url,
                   last_price, prev_price, drop_pct, price_currency, source, replaces_code,
                   rating, rating_count, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                ON CONFLICT(code) DO UPDATE SET
                  target_url = excluded.target_url,
                  anime_name = excluded.anime_name,
                  title = excluded.title,
                  category = excluded.category,
                  image_url = excluded.image_url,
                  last_price = excluded.last_price,
                  prev_price = excluded.prev_price,
                  drop_pct = excluded.drop_pct,
                  price_currency = excluded.price_currency,
                  source = excluded.source,
                  replaces_code = excluded.replaces_code,
                  rating = excluded.rating,
                  rating_count = excluded.rating_count
                WHERE deal_candidates.status = 'pending'
                """,
                (
                    code, target_url, anime_name, title, category, image_url,
                    last_price, prev_price, drop_pct, price_currency, source, replaces_code,
                    rating, rating_count,
                ),
            )
        except Exception:
            try:
                conn.execute(
                    """
                    INSERT INTO deal_candidates
                      (code, target_url, anime_name, title, category, image_url,
                       last_price, prev_price, drop_pct, price_currency, source, replaces_code, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                    ON CONFLICT(code) DO UPDATE SET
                      target_url = excluded.target_url,
                      anime_name = excluded.anime_name,
                      title = excluded.title,
                      category = excluded.category,
                      image_url = excluded.image_url,
                      last_price = excluded.last_price,
                      prev_price = excluded.prev_price,
                      drop_pct = excluded.drop_pct,
                      price_currency = excluded.price_currency,
                      source = excluded.source,
                      replaces_code = excluded.replaces_code
                    WHERE deal_candidates.status = 'pending'
                    """,
                    (
                        code, target_url, anime_name, title, category, image_url,
                        last_price, prev_price, drop_pct, price_currency, source, replaces_code,
                    ),
                )
            except Exception:
                conn.execute(
                    """
                    INSERT INTO deal_candidates
                      (code, target_url, anime_name, title, category, image_url,
                       last_price, prev_price, drop_pct, price_currency, source, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                    """,
                    (
                        code, target_url, anime_name, title, category, image_url,
                        last_price, prev_price, drop_pct, price_currency, source,
                    ),
                )
        conn.commit()
    return True


def get_deal_candidate(code: str) -> dict | None:
    """Fetch a single deal_candidates row by code."""
    c = str(code or "").strip()
    if not c:
        return None
    with _get_conn() as conn:
        try:
            r = conn.execute(
                "SELECT code, target_url, anime_name, title, category, image_url, "
                "last_price, prev_price, drop_pct, price_currency, source, status, "
                "created_at, decided_at, COALESCE(replaces_code, ''), rating, rating_count "
                "FROM deal_candidates WHERE code = ?",
                (c,),
            ).fetchone()
        except Exception:
            try:
                r = conn.execute(
                    "SELECT code, target_url, anime_name, title, category, image_url, "
                    "last_price, prev_price, drop_pct, price_currency, source, status, "
                    "created_at, decided_at, COALESCE(replaces_code, ''), NULL, NULL "
                    "FROM deal_candidates WHERE code = ?",
                    (c,),
                ).fetchone()
            except Exception:
                r = conn.execute(
                    "SELECT code, target_url, anime_name, title, category, image_url, "
                    "last_price, prev_price, drop_pct, price_currency, source, status, "
                    "created_at, decided_at, '', NULL, NULL "
                    "FROM deal_candidates WHERE code = ?",
                    (c,),
                ).fetchone()
    if not r:
        return None
    return {
        "code": r[0], "target_url": r[1], "anime_name": r[2], "title": r[3],
        "category": r[4], "image_url": r[5], "last_price": r[6], "prev_price": r[7],
        "drop_pct": float(r[8] or 0.0), "price_currency": r[9] or "INR",
        "source": r[10] or "instabox", "status": r[11] or "pending",
        "created_at": str(r[12] or ""), "decided_at": str(r[13] or ""),
        "replaces_code": str(r[14] or ""),
        "rating": float(r[15]) if (len(r) > 15 and r[15] is not None) else None,
        "rating_count": int(r[16]) if (len(r) > 16 and r[16] is not None) else None,
    }


def list_pending_candidates(limit: int = 10) -> list[dict]:
    """List pending deal candidates ordered newest first."""
    lim = max(1, min(50, int(limit or 10)))
    with _get_conn() as conn:
        try:
            rows = conn.execute(
                "SELECT code, target_url, anime_name, title, category, image_url, "
                "last_price, prev_price, drop_pct, price_currency, source, status, "
                "created_at, COALESCE(replaces_code, '') "
                "FROM deal_candidates WHERE status = 'pending' "
                "ORDER BY id DESC LIMIT ?",
                (lim,),
            ).fetchall()
        except Exception:
            return []
    return [
        {
            "code": r[0], "target_url": r[1], "anime_name": r[2], "title": r[3],
            "category": r[4], "image_url": r[5], "last_price": r[6], "prev_price": r[7],
            "drop_pct": float(r[8] or 0.0), "price_currency": r[9] or "INR",
            "source": r[10] or "instabox", "status": r[11] or "pending",
            "created_at": str(r[12] or ""), "replaces_code": str(r[13] or ""),
        }
        for r in rows
    ]


def get_tracked_links_count() -> int:
    """Return total number of rows in tracked_links."""
    try:
        with _get_conn() as conn:
            row = conn.execute("SELECT COUNT(*) FROM tracked_links").fetchone()
            return int(row[0] or 0) if row else 0
    except Exception:
        return 0


def get_pending_candidates_count() -> int:
    """Return count of pending rows in deal_candidates."""
    try:
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM deal_candidates WHERE status = 'pending'"
            ).fetchone()
            return int(row[0] or 0) if row else 0
    except Exception:
        return 0


def decide_deal_candidate(code: str, status: str, update_tracked_link: bool = True) -> dict:
    """Approve or skip a deal candidate. Ensures Amazon.in affiliate tag on approval.
    Pass update_tracked_link=False when auto_approve_safe_replacement() already updated tracked_links.
    """
    c = str(code or "").strip()
    st = str(status or "").strip().lower()
    if st not in ("approved", "skipped", "rejected"):
        return {"ok": False, "error": "invalid status"}
    cand = get_deal_candidate(c)
    if not cand:
        return {"ok": False, "error": "candidate not found"}
    replaces = str(cand.get("replaces_code") or "").strip()
    target_code = replaces or cand["code"]
    safe_target_url = str(cand.get("target_url") or "")
    if st == "approved" and safe_target_url:
        try:
            from catalog_policy import ensure_amazon_in_tag
            if "amazon.in/" in safe_target_url.lower():
                safe_target_url = ensure_amazon_in_tag(safe_target_url)
        except Exception:
            pass
    with _get_conn() as conn:
        if st == "approved" and update_tracked_link:
            is_drop = 1 if (cand["drop_pct"] >= 10.0) else 0
            try:
                conn.execute(
                    """
                    INSERT INTO tracked_links
                      (code, target_url, anime_name, title, image_url,
                       last_price, prev_price, drop_pct, is_price_drop, price_currency,
                       rating, rating_count)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(code) DO UPDATE SET
                      target_url = excluded.target_url,
                      anime_name = excluded.anime_name,
                      title = excluded.title,
                      image_url = CASE WHEN excluded.image_url != '' THEN excluded.image_url ELSE tracked_links.image_url END,
                      last_price = excluded.last_price,
                      prev_price = excluded.prev_price,
                      drop_pct = excluded.drop_pct,
                      is_price_drop = excluded.is_price_drop,
                      price_currency = excluded.price_currency,
                      rating = COALESCE(excluded.rating, tracked_links.rating),
                      rating_count = COALESCE(excluded.rating_count, tracked_links.rating_count)
                    """,
                    (
                        target_code, safe_target_url, cand["anime_name"], cand["title"],
                        cand["image_url"], cand["last_price"], cand["prev_price"],
                        cand["drop_pct"], is_drop, cand["price_currency"],
                        cand.get("rating"), cand.get("rating_count"),
                    ),
                )
            except Exception:
                try:
                    conn.execute(
                        """
                        INSERT INTO tracked_links
                          (code, target_url, anime_name, title, image_url,
                           last_price, prev_price, drop_pct, is_price_drop, price_currency)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(code) DO UPDATE SET
                          target_url = excluded.target_url,
                          anime_name = excluded.anime_name,
                          title = excluded.title,
                          image_url = CASE WHEN excluded.image_url != '' THEN excluded.image_url ELSE tracked_links.image_url END,
                          last_price = excluded.last_price,
                          prev_price = excluded.prev_price,
                          drop_pct = excluded.drop_pct,
                          is_price_drop = excluded.is_price_drop,
                          price_currency = excluded.price_currency
                        """,
                        (
                            target_code, safe_target_url, cand["anime_name"], cand["title"],
                            cand["image_url"], cand["last_price"], cand["prev_price"],
                            cand["drop_pct"], is_drop, cand["price_currency"],
                        ),
                    )
                except Exception:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO tracked_links
                          (code, target_url, anime_name, title, image_url)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (target_code, safe_target_url, cand["anime_name"], cand["title"], cand["image_url"]),
                    )
        conn.execute(
            "UPDATE deal_candidates SET status = ?, decided_at = CURRENT_TIMESTAMP WHERE code = ?",
            (st, c),
        )
        conn.commit()
    return {"ok": True, "code": c, "target_code": target_code, "replaces_code": replaces, "status": st, "title": cand["title"]}


def count_bridge_visits_today() -> int:
    """Returns number of real bridge/download page views received today (IST)."""
    with _get_conn() as conn:
        try:
            row = conn.execute("""
                SELECT COUNT(*) FROM bridge_visits
                WHERE date(visited_at, '+5 hours', '+30 minutes') = date('now', '+5 hours', '+30 minutes')
            """).fetchone()
            return row[0] if row else 0
        except Exception:
            return 0


def get_click_stats() -> dict:
    """
    Returns full click analytics and conversion estimates for Telegram commands,
    including merchant breakdown (Amazon, Displate, Wallpaper).
    """
    with _get_conn() as conn:
        today_clicks = conn.execute("""
            SELECT COUNT(*) FROM link_clicks
            WHERE date(clicked_at, '+5 hours', '+30 minutes') = date('now', '+5 hours', '+30 minutes')
        """).fetchone()[0]

        week_clicks = conn.execute("""
            SELECT COUNT(*) FROM link_clicks
            WHERE date(clicked_at, '+5 hours', '+30 minutes') >= date('now', '+5 hours', '+30 minutes', '-6 days')
        """).fetchone()[0]

        total_clicks = conn.execute("""
            SELECT COUNT(*) FROM link_clicks
        """).fetchone()[0]

        top_anime = conn.execute("""
            SELECT anime_name, COUNT(*) as cnt
            FROM link_clicks
            WHERE anime_name IS NOT NULL AND anime_name != ''
            GROUP BY anime_name
            ORDER BY cnt DESC
            LIMIT 5
        """).fetchall()

        top_pins = conn.execute("""
            SELECT title, anime_name, COUNT(*) as cnt
            FROM link_clicks
            WHERE title IS NOT NULL AND title != ''
            GROUP BY title
            ORDER BY cnt DESC
            LIMIT 3
        """).fetchall()

        # Top clicked images
        top_images = conn.execute("""
            SELECT image_filename, anime_name, title, COUNT(*) as cnt
            FROM link_clicks
            WHERE image_filename IS NOT NULL AND image_filename != ''
            GROUP BY image_filename
            ORDER BY cnt DESC
            LIMIT 5
        """).fetchall()

        # Top clicked visitor countries
        top_countries = conn.execute("""
            SELECT COALESCE(NULLIF(country, ''), 'Unknown') as c, COUNT(*) as cnt
            FROM link_clicks
            GROUP BY c
            ORDER BY cnt DESC
            LIMIT 5
        """).fetchall()

        # Merchant breakdown (Today & Total)
        today_merchant_rows = conn.execute("""
            SELECT COALESCE(merchant, 'amazon') as m, COUNT(*) as cnt
            FROM link_clicks
            WHERE date(clicked_at, '+5 hours', '+30 minutes') = date('now', '+5 hours', '+30 minutes')
            GROUP BY m
        """).fetchall()
        today_by_merchant = {r[0]: r[1] for r in today_merchant_rows}

        total_merchant_rows = conn.execute("""
            SELECT COALESCE(merchant, 'amazon') as m, COUNT(*) as cnt
            FROM link_clicks
            GROUP BY m
        """).fetchall()
        by_merchant = {r[0]: r[1] for r in total_merchant_rows}

    # Calculate estimated conversions -- Amazon.com US program:
    # ~2-5% conversion rate, avg $1.50-$3.50 commission per order (3% on $50 anime merch)
    est_orders_min = max(0, int(week_clicks * 0.02))
    est_orders_max = max(1 if week_clicks >= 5 else 0, int(week_clicks * 0.05))
    est_revenue_usd_min = round(est_orders_min * 1.5, 2)
    est_revenue_usd_max = round(est_orders_max * 3.5, 2)
    # INR reference (centralized USD_TO_INR rate)
    try:
        from lowprice_catalog import FX_RATES_INR
        usd_inr = float(FX_RATES_INR.get("USD", 93.70))
    except Exception:
        usd_inr = 93.70
    est_revenue_min = int(est_revenue_usd_min * usd_inr)
    est_revenue_max = int(est_revenue_usd_max * usd_inr)

    return {
        "today": today_clicks,
        "week": week_clicks,
        "total": total_clicks,
        "today_by_merchant": today_by_merchant,
        "by_merchant": by_merchant,
        "top_anime": [(r[0], r[1]) for r in top_anime],
        "top_pins": [(r[0], r[1], r[2]) for r in top_pins],
        "top_images": [(r[0], r[1], r[2], r[3]) for r in top_images],
        "top_countries": [(r[0], r[1]) for r in top_countries],
        "est_orders_min": est_orders_min,
        "est_orders_max": est_orders_max,
        "est_revenue_usd_min": est_revenue_usd_min,
        "est_revenue_usd_max": est_revenue_usd_max,
        "est_revenue_min": est_revenue_min,
        "est_revenue_max": est_revenue_max,
    }


def get_merchant_click_counts(days: int = 30) -> dict:
    """
    Return exact tracked click counts grouped by merchant across:
      today (IST day), week (last 7 days), period (last `days` days), total (all-time).
    Normalizes shopee_* variants into 'shopee'.
    """
    span = max(1, min(365, int(days)))
    offset_week = "-6 days"
    offset_period = f"-{span - 1} days"

    def _norm(m: str) -> str:
        name = (m or "amazon").strip().lower()
        if name.startswith("shopee"):
            return "shopee"
        return name

    buckets = {"today": {}, "week": {}, "period": {}, "total": {}}
    queries = {
        "today": (
            "SELECT COALESCE(merchant, 'amazon'), COUNT(*) FROM link_clicks "
            "WHERE date(clicked_at, '+5 hours', '+30 minutes') = date('now', '+5 hours', '+30 minutes') "
            "GROUP BY 1",
            (),
        ),
        "week": (
            "SELECT COALESCE(merchant, 'amazon'), COUNT(*) FROM link_clicks "
            "WHERE date(clicked_at, '+5 hours', '+30 minutes') >= date('now', '+5 hours', '+30 minutes', ?) "
            "GROUP BY 1",
            (offset_week,),
        ),
        "period": (
            "SELECT COALESCE(merchant, 'amazon'), COUNT(*) FROM link_clicks "
            "WHERE date(clicked_at, '+5 hours', '+30 minutes') >= date('now', '+5 hours', '+30 minutes', ?) "
            "GROUP BY 1",
            (offset_period,),
        ),
        "total": (
            "SELECT COALESCE(merchant, 'amazon'), COUNT(*) FROM link_clicks GROUP BY 1",
            (),
        ),
    }
    try:
        with _get_conn() as conn:
            for key, (sql, params) in queries.items():
                for merch, cnt in conn.execute(sql, params).fetchall():
                    nm = _norm(merch)
                    buckets[key][nm] = buckets[key].get(nm, 0) + int(cnt or 0)
    except Exception:
        pass
    return buckets


# ── Metadata & 3-Day Health Check Helpers ─────────────────────────────────────

def get_metadata(key: str, default: str = "") -> str:
    """Retrieve a persistent setting or state string by key."""
    with _get_conn() as conn:
        row = conn.execute("SELECT value FROM bot_metadata WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default


def set_metadata(key: str, value: str):
    """Store or update a persistent setting or state string."""
    with _get_conn() as conn:
        conn.execute("""
            INSERT INTO bot_metadata (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP
        """, (key, str(value)))
        conn.commit()


def get_3day_stats() -> dict:
    """Returns analytics for the 3-day health diagnostic report."""
    with _get_conn() as conn:
        pins_3d = conn.execute("""
            SELECT COUNT(*) FROM uploaded_files
            WHERE uploaded_at >= datetime('now', '-3 days')
        """).fetchone()[0]

        clicks_3d = conn.execute("""
            SELECT COUNT(*) FROM link_clicks
            WHERE clicked_at >= datetime('now', '-3 days')
        """).fetchone()[0]

        total_pins = conn.execute("SELECT COUNT(*) FROM uploaded_files").fetchone()[0]
        total_clicks = conn.execute("SELECT COUNT(*) FROM link_clicks").fetchone()[0]

        failed_retries = conn.execute(
            "SELECT COUNT(*) FROM pin_queue WHERE retry_count > 0"
        ).fetchone()[0]

    q = get_queue_counts()

    est_orders = max(0, int(clicks_3d * 0.03))
    est_rev_min = est_orders * 40
    est_rev_max = max(est_orders * 110, 0 if clicks_3d == 0 else 60)

    return {
        "pins_3d": pins_3d,
        "clicks_3d": clicks_3d,
        "total_pins": total_pins,
        "total_clicks": total_clicks,
        "queue": q,
        "failed_retries": failed_retries,
        "est_orders": est_orders,
        "est_rev_min": est_rev_min,
        "est_rev_max": est_rev_max,
    }


# ── Self-Healing Link Helpers ─────────────────────────────────────────────────

def get_all_tracked_links(limit: int = 100) -> list[dict]:
    """
    Returns list of all tracked affiliate links for health auditing.
    """
    with _get_conn() as conn:
        rows = conn.execute("""
            SELECT id, code, target_url, anime_name, title, created_at
            FROM tracked_links
            ORDER BY id DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [
            {
                "id": r[0],
                "code": r[1],
                "target_url": r[2],
                "anime_name": r[3] or "Anime",
                "title": r[4] or "Anime Merch",
                "created_at": r[5],
            }
            for r in rows
        ]


def update_tracked_link_target(code: str, new_target_url: str) -> bool:
    """
    Updates the target destination URL for a given tracked short link code.
    Used by the Self-Healing Link Engine to repair dead 404 links.
    """
    with _get_conn() as conn:
        cursor = conn.execute("""
            UPDATE tracked_links
            SET target_url = ?,
                is_healed = 1,
                heal_count = COALESCE(heal_count, 0) + 1,
                last_checked_at = CURRENT_TIMESTAMP
            WHERE code = ?
        """, (new_target_url, code))
        conn.commit()
        return cursor.rowcount > 0


def mark_link_health(code: str, is_healthy: bool, new_target_url: str = None) -> bool:
    """
    Records the audit result for a tracked link.
    If new_target_url is given, updates destination and increments heal_count.
    Otherwise simply updates last_checked_at timestamp.
    """
    with _get_conn() as conn:
        if new_target_url:
            cursor = conn.execute("""
                UPDATE tracked_links
                SET target_url = ?,
                    is_healed = 1,
                    heal_count = COALESCE(heal_count, 0) + 1,
                    last_checked_at = CURRENT_TIMESTAMP
                WHERE code = ?
            """, (new_target_url, code))
        else:
            cursor = conn.execute("""
                UPDATE tracked_links
                SET last_checked_at = CURRENT_TIMESTAMP
                WHERE code = ?
            """, (code,))
        conn.commit()
        return cursor.rowcount > 0


def get_top_priority_links_to_heal(limit: int = 25) -> list[dict]:
    """
    Returns links prioritized by popularity (most clicks) and audit staleness.
    High-traffic links with dead products get repaired first to maximize saved revenue.
    """
    with _get_conn() as conn:
        rows = conn.execute("""
            SELECT t.code, t.target_url, t.anime_name, t.title, t.image_url,
                   t.last_checked_at, t.is_healed, t.heal_count,
                   COUNT(c.id) AS click_count
            FROM tracked_links t
            LEFT JOIN link_clicks c ON t.code = c.code
            GROUP BY t.id
            ORDER BY
                click_count DESC,
                CASE WHEN t.last_checked_at IS NULL THEN 0 ELSE 1 END ASC,
                t.last_checked_at ASC,
                t.id DESC
            LIMIT ?
        """, (limit,)).fetchall()

    return [
        {
            "code": r[0],
            "target_url": r[1],
            "anime_name": r[2] or "Anime",
            "title": r[3] or "Anime Merch",
            "image_url": r[4] or "",
            "last_checked_at": r[5],
            "is_healed": bool(r[6]),
            "heal_count": r[7] or 0,
            "click_count": r[8] or 0,
        }
        for r in rows
    ]


def get_link_healing_stats() -> dict:
    """
    Returns aggregated metrics on link health and autonomous healing activity.
    """
    with _get_conn() as conn:
        total_links = conn.execute("SELECT COUNT(*) FROM tracked_links").fetchone()[0]
        healed_links = conn.execute("SELECT COUNT(*) FROM tracked_links WHERE is_healed = 1").fetchone()[0]
        total_heals = conn.execute("SELECT COALESCE(SUM(heal_count), 0) FROM tracked_links").fetchone()[0]
        checked_links = conn.execute("SELECT COUNT(*) FROM tracked_links WHERE last_checked_at IS NOT NULL").fetchone()[0]
        top_healed = conn.execute("""
            SELECT code, anime_name, title, target_url, heal_count
            FROM tracked_links
            WHERE is_healed = 1
            ORDER BY heal_count DESC, last_checked_at DESC
            LIMIT 5
        """).fetchall()

    return {
        "total_links": total_links,
        "healed_links": healed_links,
        "total_heals": total_heals,
        "checked_links": checked_links,
        "top_healed": [
            {"code": r[0], "anime": r[1], "title": r[2], "target_url": r[3], "heals": r[4]}
            for r in top_healed
        ]
    }


def get_tracked_target_url(link_or_code: str) -> str:
    """
    Returns the destination Amazon URL for a given tracking URL or code.
    If not a tracked redirect, returns link_or_code as-is.
    """
    if not link_or_code:
        return ""
    code = link_or_code.split("/r/")[-1].strip() if "/r/" in link_or_code else link_or_code.strip()
    with _get_conn() as conn:
        row = conn.execute("SELECT target_url FROM tracked_links WHERE code = ?", (code,)).fetchone()
        return row[0] if row else link_or_code


# ── Multi-Stock Upload Tracking ──────────────────────────────────────────────

def mark_stock_uploaded(platform: str, filename: str, title: str = "", status: str = "success"):
    """Record an upload attempt/success for a stock photography platform."""
    with _get_conn() as conn:
        conn.execute("""
            INSERT INTO stock_uploads (platform, filename, title, status)
            VALUES (?, ?, ?, ?)
        """, (platform.lower().strip(), filename, title, status))
        conn.commit()


def is_stock_uploaded(platform: str, filename: str) -> bool:
    """Check if a file was already successfully uploaded to a given platform."""
    if not filename:
        return False
    with _get_conn() as conn:
        row = conn.execute("""
            SELECT 1 FROM stock_uploads
            WHERE platform = ? AND filename = ? AND status = 'success'
        """, (platform.lower().strip(), filename)).fetchone()
        return row is not None


def count_stock_posts_today(platform: str, today_str: str = "") -> int:
    """Count how many items were uploaded to a given platform today (IST)."""
    if not today_str:
        import datetime as _dt
        today_str = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) + _dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    with _get_conn() as conn:
        row = conn.execute("""
            SELECT COUNT(*) FROM stock_uploads
            WHERE platform = ? AND status = 'success'
              AND date(uploaded_at, '+5 hours', '+30 minutes') = ?
        """, (platform.lower().strip(), today_str)).fetchone()
        return row[0] if row else 0


def get_stock_stats_today(today_str: str = "") -> dict:
    """Returns today's upload count for each stock platform."""
    platforms = ["shutterstock", "adobe", "freepik", "depositphotos", "dreamstime", "123rf"]
    return {p: count_stock_posts_today(p, today_str) for p in platforms}


def get_stock_stats_alltime() -> dict:
    """
    Returns all-time total successful upload count per stock platform
    and a grand total. Used by /stockstats Telegram command.
    """
    platforms = ["shutterstock", "adobe", "freepik", "depositphotos", "dreamstime", "123rf"]
    result = {}
    with _get_conn() as conn:
        for p in platforms:
            row = conn.execute(
                "SELECT COUNT(*) FROM stock_uploads WHERE platform = ? AND status = 'success'",
                (p,)
            ).fetchone()
            result[p] = row[0] if row else 0
    result["total"] = sum(result.values())
    return result


# ── Backlink SEO Waterfall Tracking Functions ───────────────────────────────

def record_backlink(filename: str, anime_name: str, platform: str, target_url: str, anchor_type: str = "pinterest"):
    """Records a syndication backlink generated for an artwork."""
    try:
        with _get_conn() as conn:
            conn.execute(
                """
                INSERT INTO backlink_ledger (filename, anime_name, platform, target_url, anchor_type)
                VALUES (?, ?, ?, ?, ?)
                """,
                (filename, anime_name, platform.lower().strip(), target_url.strip(), anchor_type),
            )
            conn.commit()
    except Exception as e:
        logger.debug(f"[Database] record_backlink failed: {e}")


def get_backlink_stats() -> dict:
    """Returns all-time and today's backlink counts grouped by platform."""
    try:
        with _get_conn() as conn:
            total = conn.execute("SELECT COUNT(*) FROM backlink_ledger").fetchone()[0]
            today = conn.execute(
                "SELECT COUNT(*) FROM backlink_ledger WHERE date(created_at, '+5 hours', '+30 minutes') = date('now', '+5 hours', '+30 minutes')"
            ).fetchone()[0]
            rows = conn.execute(
                "SELECT platform, COUNT(*) FROM backlink_ledger GROUP BY platform ORDER BY COUNT(*) DESC"
            ).fetchall()
            by_platform = {r[0]: r[1] for r in rows}
            return {
                "total": total,
                "today": today,
                "by_platform": by_platform,
            }
    except Exception as e:
        logger.debug(f"[Database] get_backlink_stats failed: {e}")
        return {"total": 0, "today": 0, "by_platform": {}}


def record_surge_alert(code: str, anime_name: str, visits_count: int, clicks_count: int, surge_score: float) -> bool:
    """Record an alert sent for a viral surge on a pin code. Returns True on success, False on failure."""
    clean_code = (code or "").strip()
    if not clean_code:
        return False
    success = False
    try:
        with _get_conn() as conn:
            conn.execute(
                """
                INSERT INTO viral_surge_alerts (code, anime_name, visits_count, clicks_count, surge_score)
                VALUES (?, ?, ?, ?, ?)
                """,
                (clean_code, (anime_name or "")[:200], visits_count, clicks_count, float(surge_score)),
            )
            conn.commit()
            success = True
    except Exception as e:
        logger.error(f"[Database] record_surge_alert failed to insert into viral_surge_alerts: {e}")

    # Mirror into bot_metadata so cooldown survives Render restarts via JSONBin
    try:
        import json
        import time
        raw = get_metadata("last_viral_alerts", "{}")
        alerts_map = json.loads(raw) if raw else {}
        alerts_map[clean_code] = time.time()
        # Keep only last 100 alerts to stay lightweight (<5KB)
        if len(alerts_map) > 100:
            sorted_keys = sorted(alerts_map.keys(), key=lambda k: alerts_map[k], reverse=True)[:100]
            alerts_map = {k: alerts_map[k] for k in sorted_keys}
        set_metadata("last_viral_alerts", json.dumps(alerts_map))
        success = True
    except Exception as e:
        logger.warning(f"[Database] record_surge_alert metadata mirror error: {e}")

    return success


def is_surge_alerted_recently(code: str, cooldown_hours: int = 48) -> bool:
    """Check if an alert was already triggered for this code within cooldown window."""
    clean_code = (code or "").strip()
    if not clean_code:
        return False
    cooldown_seconds = cooldown_hours * 3600

    # 1. Check bot_metadata first (survives Render restarts via JSONBin)
    try:
        import json
        import time
        raw = get_metadata("last_viral_alerts", "{}")
        if raw:
            alerts_map = json.loads(raw)
            last_ts = float(alerts_map.get(clean_code, 0.0))
            if (time.time() - last_ts) < cooldown_seconds:
                return True
    except Exception as e:
        logger.debug(f"[Database] metadata alert check error: {e}")

    # 2. Check viral_surge_alerts table
    try:
        import datetime
        cutoff = (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(hours=cooldown_hours)).strftime("%Y-%m-%d %H:%M:%S")
        with _get_conn() as conn:
            row = conn.execute(
                """
                SELECT id FROM viral_surge_alerts
                WHERE code = ? AND alerted_at >= ?
                LIMIT 1
                """,
                (clean_code, cutoff),
            ).fetchone()
            return bool(row)
    except Exception as e:
        logger.debug(f"[Database] is_surge_alerted_recently failed: {e}")
        return False


def boost_queue_priority_by_anime(anime_name: str, new_priority: int = 2, limit: int = 2) -> int:
    """
    Boost priority of queued pins for a specific anime to express priority (priority=2).
    Also sets scheduled_date to today so they are posted at the very next slot.
    Returns the count of pins boosted.
    """
    if not anime_name:
        return 0
    clean_anime = anime_name.strip().lower()
    today_str = (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    try:
        with _get_conn() as conn:
            # Find eligible matching pins in queue
            rows = conn.execute(
                """
                SELECT id FROM pin_queue
                WHERE LOWER(anime_name) = ? OR LOWER(anime_name) LIKE ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (clean_anime, f"%{clean_anime}%", limit),
            ).fetchall()

            if not rows:
                return 0

            ids = [r[0] for r in rows]
            placeholders = ",".join("?" for _ in ids)
            conn.execute(
                f"""
                UPDATE pin_queue
                SET priority = ?, scheduled_date = ?
                WHERE id IN ({placeholders})
                """,
                [new_priority, today_str] + ids,
            )
            conn.commit()
            return len(ids)
    except Exception as e:
        logger.error(f"[Database] boost_queue_priority_by_anime failed: {e}")
        return 0


def get_active_surge_history(limit: int = 10) -> list[dict]:
    """Returns recent surge alerts from the database."""
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                """
                SELECT code, anime_name, visits_count, clicks_count, surge_score, alerted_at
                FROM viral_surge_alerts
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [
                {
                    "code": r[0],
                    "anime_name": r[1],
                    "visits_count": r[2],
                    "clicks_count": r[3],
                    "surge_score": r[4],
                    "alerted_at": r[5],
                }
                for r in rows
            ]
    except Exception as e:
        logger.debug(f"[Database] get_active_surge_history failed: {e}")
        return []


# ── A/B Split Testing Helpers ────────────────────────────────────────────────

def record_ab_test(test_id: str, variant: str, post_id: str, anime_name: str,
                   title: str, image_url: str, bridge_code: str,
                   posted_at: str | None = None):
    """Register a new A/B test variant in the database."""
    try:
        with _get_conn() as conn:
            if posted_at:
                conn.execute("""
                    INSERT OR IGNORE INTO ab_tests
                        (test_id, variant, post_id, anime_name, title, image_url, bridge_code, posted_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (test_id, variant, post_id, anime_name, title, image_url, bridge_code, posted_at))
            else:
                conn.execute("""
                    INSERT OR IGNORE INTO ab_tests
                        (test_id, variant, post_id, anime_name, title, image_url, bridge_code)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (test_id, variant, post_id, anime_name, title, image_url, bridge_code))
            conn.commit()
    except Exception as e:
        logger.error(f"[Database] record_ab_test failed: {e}")


def mark_ab_test_posted(
    test_id: str,
    variant: str | None = None,
    bridge_code: str | None = None,
    posted_at: str | None = None,
) -> bool:
    """Stamp posted_at on an A/B test (or specific variant/bridge_code)."""
    ts = posted_at or _utc_now_str()
    try:
        with _get_conn() as conn:
            if bridge_code:
                cur = conn.execute(
                    "UPDATE ab_tests SET posted_at = COALESCE(posted_at, ?) WHERE bridge_code = ?",
                    (ts, bridge_code),
                )
            elif variant:
                cur = conn.execute(
                    "UPDATE ab_tests SET posted_at = COALESCE(posted_at, ?) WHERE test_id = ? AND variant = ?",
                    (ts, test_id, variant),
                )
            else:
                cur = conn.execute(
                    "UPDATE ab_tests SET posted_at = COALESCE(posted_at, ?) WHERE test_id = ?",
                    (ts, test_id),
                )
            conn.commit()
            return bool(cur.rowcount)
    except Exception as e:
        logger.error(f"[Database] mark_ab_test_posted failed: {e}")
        return False


def update_ab_test_stats(bridge_code: str, visits: int, clicks: int):
    """Update visit/click counts for an A/B variant by its bridge code."""
    try:
        with _get_conn() as conn:
            conn.execute("""
                UPDATE ab_tests SET visits = ?, clicks = ?
                WHERE bridge_code = ? AND status = 'running'
            """, (visits, clicks, bridge_code))
            conn.commit()
    except Exception as e:
        logger.error(f"[Database] update_ab_test_stats failed: {e}")


def get_running_ab_tests() -> list[dict]:
    """Returns all currently running A/B tests."""
    try:
        with _get_conn() as conn:
            rows = conn.execute("""
                SELECT test_id, variant, anime_name, title, bridge_code,
                       visits, clicks, created_at
                FROM ab_tests WHERE status = 'running'
                ORDER BY created_at DESC
            """).fetchall()
        return [
            {
                "test_id": r[0],
                "variant": r[1],
                "anime": r[2],
                "title": r[3],
                "code": r[4],
                "visits": r[5],
                "clicks": r[6],
                "created_at": r[7],
            }
            for r in rows
        ]
    except Exception as e:
        logger.error(f"[Database] get_running_ab_tests failed: {e}")
        return []


def declare_ab_winner(test_id: str, winner_variant: str):
    """Mark winner/loser for a completed A/B test pair."""
    import datetime
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
    try:
        with _get_conn() as conn:
            conn.execute("""
                UPDATE ab_tests SET status = 'winner', decided_at = ?
                WHERE test_id = ? AND variant = ?
            """, (now, test_id, winner_variant))
            loser = 'B' if winner_variant == 'A' else 'A'
            conn.execute("""
                UPDATE ab_tests SET status = 'loser', decided_at = ?
                WHERE test_id = ? AND variant = ?
            """, (now, test_id, loser))
            conn.commit()
    except Exception as e:
        logger.error(f"[Database] declare_ab_winner failed: {e}")


# ── Self-Learning Winning Keyword Evolver ────────────────────────────────────

def record_keyword_evolution(keyword: str, won: bool, clicks: int = 0, visits: int = 0):
    """
    Records or updates a search keyword/modifier's performance in evolved_keywords.
    Calculates Bayesian-adjusted win score: (wins + 1) / (wins + losses + 2).
    """
    if not keyword or not keyword.strip():
        return
    kw = keyword.strip()
    try:
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT wins, losses, total_clicks, total_visits FROM evolved_keywords WHERE keyword = ?",
                (kw,)
            ).fetchone()
            if row:
                wins = row[0] + (1 if won else 0)
                losses = row[1] + (0 if won else 1)
                t_clicks = row[2] + clicks
                t_visits = row[3] + visits
            else:
                wins = 1 if won else 0
                losses = 0 if won else 1
                t_clicks = clicks
                t_visits = visits

            # Bayesian smoothed win score
            score = round((wins + 1.0) / (wins + losses + 2.0), 4)
            if t_visits > 0:
                ctr_bonus = round(min(0.5, (t_clicks / t_visits)), 4)
                score = round(score + ctr_bonus, 4)

            conn.execute("""
                INSERT INTO evolved_keywords (keyword, wins, losses, total_clicks, total_visits, score, last_updated)
                VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(keyword) DO UPDATE SET
                    wins = excluded.wins,
                    losses = excluded.losses,
                    total_clicks = excluded.total_clicks,
                    total_visits = excluded.total_visits,
                    score = excluded.score,
                    last_updated = CURRENT_TIMESTAMP
            """, (kw, wins, losses, t_clicks, t_visits, score))
            conn.commit()
            logger.info(f"[Evolver] Recorded keyword '{kw}': won={won}, wins={wins}, losses={losses}, score={score}")
    except Exception as e:
        logger.error(f"[Evolver] Failed to record keyword evolution: {e}")


def get_top_evolved_keywords(limit: int = 5) -> list[str]:
    """
    Returns top-performing search keywords/modifiers sorted by win score and wins.
    Only returns keywords that have at least 1 win and score >= 0.5.
    """
    try:
        with _get_conn() as conn:
            rows = conn.execute("""
                SELECT keyword FROM evolved_keywords
                WHERE wins > 0 AND score >= 0.5
                ORDER BY score DESC, wins DESC, total_clicks DESC
                LIMIT ?
            """, (limit,)).fetchall()
            return [r[0] for r in rows if r[0]]
    except Exception as e:
        logger.error(f"[Evolver] Failed to fetch top evolved keywords: {e}")
        return []


# ── Revenue Tracking Helpers ─────────────────────────────────────────────────

def get_revenue_summary(days: int = 7) -> dict:
    """Aggregate estimated revenue for the last N calendar IST days (inclusive of today)."""
    import datetime
    span = max(1, int(days or 7))
    today_ist = (
        datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        + datetime.timedelta(hours=5, minutes=30)
    ).date()
    cutoff = (today_ist - datetime.timedelta(days=max(0, span - 1))).strftime("%Y-%m-%d")
    try:
        with _get_conn() as conn:
            total = conn.execute("""
                SELECT COALESCE(SUM(est_revenue), 0), COALESCE(SUM(clicks), 0)
                FROM revenue_log WHERE date_ist >= ?
            """, (cutoff,)).fetchone()
            by_anime = conn.execute("""
                SELECT anime_name, SUM(clicks) as c, SUM(est_revenue) as r
                FROM revenue_log WHERE date_ist >= ?
                GROUP BY anime_name ORDER BY r DESC LIMIT 10
            """, (cutoff,)).fetchall()
        return {
            "total_revenue": round(total[0], 2) if total else 0.0,
            "total_clicks": total[1] if total else 0,
            "by_anime": [
                {"anime": r[0], "clicks": r[1], "revenue": round(r[2], 2)}
                for r in by_anime
            ]
        }
    except Exception as e:
        logger.error(f"[Database] get_revenue_summary failed: {e}")
        return {"total_revenue": 0.0, "total_clicks": 0, "by_anime": []}


# ── Ghost Pin Reviver Helpers ────────────────────────────────────────────────

def get_uploaded_files_with_zero_visits(days_old: int = 7, limit: int = 10) -> list[dict]:
    """Returns uploaded pins older than N days with NO bridge_visits recorded."""
    import datetime
    cutoff = (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(days=days_old)).strftime("%Y-%m-%d %H:%M:%S")
    try:
        with _get_conn() as conn:
            rows = conn.execute("""
                SELECT uf.filename, uf.title, uf.anime_name, uf.image_url, uf.uploaded_at
                FROM uploaded_files uf
                LEFT JOIN bridge_visits bv ON (
                    bv.title = uf.title
                    OR (bv.anime_name = uf.anime_name AND bv.title LIKE '%' || substr(uf.title, 1, 15) || '%')
                )
                WHERE uf.uploaded_at <= ?
                  AND uf.image_url IS NOT NULL AND uf.image_url != ''
                  AND bv.id IS NULL
                GROUP BY uf.filename
                ORDER BY uf.uploaded_at ASC
                LIMIT ?
            """, (cutoff, limit)).fetchall()
        return [
            {
                "filename": r[0],
                "title": r[1],
                "anime": r[2],
                "image_url": r[3],
                "uploaded_at": r[4],
            }
            for r in rows
        ]
    except Exception as e:
        logger.error(f"[Database] get_uploaded_files_with_zero_visits failed: {e}")
        return []


def heal_pending_queue() -> int:
    """
    Scans pin_queue for items with corrupted, placeholder, or quote-concatenated
    anime_name or title fields, and automatically repairs them.
    Returns the number of healed pins.
    """
    healed_count = 0
    try:
        from board_router import extract_canonical_anime_name, get_board_for_anime
        from seo_matrix import build_multi_intent_title
        from amazon_search import generate_amazon_link

        with _get_conn() as conn:
            rows = conn.execute("""
                SELECT id, anime_name, title, description, link
                FROM pin_queue
            """).fetchall()

            for row_id, anime_name, title, description, link in rows:
                needs_heal = False

                # Check for placeholders
                if "<" in (anime_name or "") or "<" in (title or ""):
                    needs_heal = True
                # Check for concatenated quotes / overly long anime_name
                elif len(anime_name or "") > 35 or any(ch in (anime_name or "") for ch in (".", "!", "?", "\n")):
                    needs_heal = True

                if needs_heal:
                    clean_anime = extract_canonical_anime_name(anime_name or "")
                    genre, board_id = get_board_for_anime(clean_anime)
                    clean_title = build_multi_intent_title(
                        original_title=title or "",
                        anime_name=clean_anime,
                        character_name="",
                        genre=genre,
                    )
                    clean_link = generate_amazon_link(clean_anime, title=clean_title)
                    new_desc = description or ""
                    if anime_name and clean_anime:
                        new_desc = new_desc.replace(anime_name, clean_anime)
                    if link and clean_link:
                        new_desc = new_desc.replace(link, clean_link)

                    conn.execute("""
                        UPDATE pin_queue
                        SET anime_name = ?, title = ?, description = ?, link = ?, board_id = ?
                        WHERE id = ?
                    """, (clean_anime, clean_title, new_desc, clean_link, board_id, row_id))
                    healed_count += 1
                    logger.info(f"[Database] Healed queued pin #{row_id}: '{clean_anime}' | '{clean_title}'")

        if healed_count:
            logger.info(f"[Database] Total healed queue items: {healed_count}")
    except Exception as e:
        logger.error(f"[Database] heal_pending_queue failed: {e}")

    return healed_count


# ── Pass 27: Autonomous 4-Platform Automation Helpers ───────────────────────
# _VALID_SITE_EVENT_TYPES is imported from catalog_policy at module top.


def _utc_now_str() -> str:
    """Return naive UTC ISO timestamp ('YYYY-MM-DD HH:MM:SS')."""
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None).isoformat(
        sep=" ", timespec="seconds"
    )


def _normalize_utc_ts(raw_ts) -> str:
    """Normalize ISO-8601/SQLite timestamp string to naive UTC 'YYYY-MM-DD HH:MM:SS'."""
    s = str(raw_ts or "").strip()
    if not s:
        return _utc_now_str()
    try:
        iso = s[:-1] + "+00:00" if s.endswith("Z") else s
        dt = datetime.datetime.fromisoformat(iso)
        if dt.tzinfo is not None:
            dt = dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        return dt.isoformat(sep=" ", timespec="seconds")
    except Exception:
        cleaned = s.replace("T", " ").rstrip("Z")
        return cleaned[:19] if len(cleaned) >= 19 else _utc_now_str()


def is_unenriched_dp_row(code: str, link_data: dict | None) -> bool:
    """Return True when a dp_* tracked link row is still an unenriched stub."""
    c = str(code or "").strip()
    if not c.startswith("dp_"):
        return False
    if not isinstance(link_data, dict):
        return True
    title_low = str(link_data.get("title") or "").strip().lower()
    image_url = str(link_data.get("image_url") or "").strip()
    raw_price = link_data.get("last_price")
    try:
        has_price = raw_price is not None and float(raw_price) > 0
    except (TypeError, ValueError):
        has_price = False
    if title_low in ("", "anime product", "anime merchandise"):
        return True
    if title_low.endswith("- epic anime poster") and not has_price:
        return True
    if not has_price and not image_url:
        return True
    return False


def enqueue_pin_enrich(code: str, reason: str = "pin_click") -> bool:
    """Upsert a code into enrich_queue, incrementing hits and marking status='pending'."""
    c = str(code or "").strip()
    if not c:
        return False
    r = str(reason or "pin_click").strip()[:64] or "pin_click"
    now = _utc_now_str()
    try:
        with _get_conn() as conn:
            conn.execute(
                """
                INSERT INTO enrich_queue (code, reason, hits, status, queued_at, updated_at)
                VALUES (?, ?, 1, 'pending', ?, ?)
                ON CONFLICT(code) DO UPDATE SET
                    reason = excluded.reason,
                    hits = enrich_queue.hits + 1,
                    status = 'pending',
                    updated_at = excluded.updated_at
                """,
                (c, r, now, now),
            )
            conn.commit()
        return True
    except Exception as e:
        logger.error(f"[Database] enqueue_pin_enrich failed for {c}: {e}")
        return False


def list_pending_enrich_codes(limit: int = 10) -> list[dict]:
    """Return pending enrich_queue rows ordered by hits DESC, updated_at ASC."""
    lim = max(1, min(200, int(limit or 10)))
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                """
                SELECT code, reason, hits, queued_at, updated_at
                FROM enrich_queue
                WHERE status = 'pending'
                ORDER BY hits DESC, updated_at ASC
                LIMIT ?
                """,
                (lim,),
            ).fetchall()
        return [
            {
                "code": r[0],
                "reason": r[1],
                "hits": int(r[2] or 0),
                "queued_at": r[3],
                "updated_at": r[4],
            }
            for r in rows
        ]
    except Exception as e:
        logger.error(f"[Database] list_pending_enrich_codes failed: {e}")
        return []


def mark_enrich_codes_done(codes: list[str]) -> int:
    """Mark matching enrich_queue codes as status='done'; return updated row count."""
    clean = list({str(c or "").strip() for c in (codes or []) if str(c or "").strip()})
    if not clean:
        return 0
    now = _utc_now_str()
    placeholders = ",".join("?" for _ in clean)
    try:
        with _get_conn() as conn:
            cur = conn.execute(
                f"""
                UPDATE enrich_queue
                SET status = 'done', updated_at = ?
                WHERE code IN ({placeholders})
                """,
                [now] + clean,
            )
            conn.commit()
            return int(cur.rowcount or 0)
    except Exception as e:
        logger.error(f"[Database] mark_enrich_codes_done failed: {e}")
        return 0


def count_drop_broadcasts_today_ist() -> int:
    """Count drop_broadcast_log rows posted on today's IST date."""
    try:
        with _get_conn() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*)
                FROM drop_broadcast_log
                WHERE date(posted_at, '+5 hours', '+30 minutes')
                    = date('now', '+5 hours', '+30 minutes')
                """
            ).fetchone()
            return int(row[0]) if row and row[0] else 0
    except Exception as e:
        logger.error(f"[Database] count_drop_broadcasts_today_ist failed: {e}")
        return 0


def list_eligible_price_drops(
    min_drop_pct: float = 20.0,
    dedup_hours: int = 72,
    limit: int = 3,
) -> list[dict]:
    """List verified dp_* price drops not broadcast within dedup_hours."""
    min_pct = max(0.0, float(min_drop_pct))
    dedup_win = f"-{max(0, int(dedup_hours))} hours"
    lim = max(1, min(50, int(limit or 3)))
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                """
                SELECT
                    tl.code,
                    tl.title,
                    tl.anime_name,
                    tl.target_url,
                    tl.image_url,
                    tl.last_price,
                    tl.prev_price,
                    ((tl.prev_price - tl.last_price) * 100.0 / tl.prev_price) AS calc_drop_pct
                FROM tracked_links tl
                WHERE tl.code LIKE 'dp_%'
                  AND tl.last_price IS NOT NULL
                  AND tl.last_price > 0
                  AND tl.prev_price IS NOT NULL
                  AND tl.prev_price > tl.last_price
                  AND ((tl.prev_price - tl.last_price) * 100.0 / tl.prev_price) >= ?
                  AND NOT EXISTS (
                      SELECT 1
                      FROM drop_broadcast_log dbl
                      WHERE dbl.code = tl.code
                        AND dbl.posted_at >= datetime('now', ?)
                  )
                ORDER BY calc_drop_pct DESC
                LIMIT ?
                """,
                (min_pct, dedup_win, lim),
            ).fetchall()
        return [
            {
                "code": r[0],
                "title": r[1] or "",
                "anime_name": r[2] or "",
                "target_url": r[3] or "",
                "image_url": r[4] or "",
                "last_price": float(r[5]),
                "prev_price": float(r[6]),
                "drop_pct": round(float(r[7]), 1),
            }
            for r in rows
        ]
    except Exception as e:
        logger.error(f"[Database] list_eligible_price_drops failed: {e}")
        return []


def mark_drop_broadcasted(code: str, drop_pct: float, price: float) -> bool:
    """Upsert a code into drop_broadcast_log with the current UTC timestamp."""
    c = str(code or "").strip()
    if not c:
        return False
    now = _utc_now_str()
    try:
        with _get_conn() as conn:
            conn.execute(
                """
                INSERT INTO drop_broadcast_log (code, drop_pct, price, posted_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(code) DO UPDATE SET
                    drop_pct = excluded.drop_pct,
                    price = excluded.price,
                    posted_at = excluded.posted_at
                """,
                (c, float(drop_pct or 0.0), float(price or 0.0), now),
            )
            conn.commit()
        return True
    except Exception as e:
        logger.error(f"[Database] mark_drop_broadcasted failed for {c}: {e}")
        return False


def record_swap_audit(
    replaces_code: str,
    new_code: str,
    old_url: str,
    old_title: str,
    old_price: float | None,
    new_url: str,
    new_title: str,
    new_price: float | None,
    kv_pushed: int = 0,
    old_image_url: str | None = None,
    old_price_currency: str | None = None,
    old_price_updated_at: str | None = None,
    old_is_healed: int | None = None,
    old_prev_price: float | None = None,
) -> int:
    """Insert a swap_audit_log entry (saving full old tracked_links state) and return its id."""
    now = _utc_now_str()
    with _get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO swap_audit_log (
                replaces_code, new_code, old_url, old_title, old_price,
                old_image_url, old_price_currency, old_price_updated_at,
                old_is_healed, old_prev_price,
                new_url, new_title, new_price, kv_pushed, reverted, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                str(replaces_code or "").strip(),
                str(new_code or "").strip(),
                str(old_url or ""),
                str(old_title or ""),
                float(old_price) if old_price is not None else None,
                old_image_url,
                old_price_currency,
                old_price_updated_at,
                int(old_is_healed) if old_is_healed is not None else None,
                float(old_prev_price) if old_prev_price is not None else None,
                str(new_url or ""),
                str(new_title or ""),
                float(new_price) if new_price is not None else None,
                1 if kv_pushed else 0,
                now,
            ),
        )
        conn.commit()
        return int(cur.lastrowid or 0)


def get_swap_audit(audit_id: int) -> dict | None:
    """Fetch a single swap_audit_log row as a dict, or None if not found."""
    try:
        with _get_conn() as conn:
            row = conn.execute(
                """
                SELECT id, replaces_code, new_code, old_url, old_title, old_price,
                       old_image_url, old_price_currency, old_price_updated_at,
                       old_is_healed, old_prev_price,
                       new_url, new_title, new_price, kv_pushed, reverted, created_at
                FROM swap_audit_log
                WHERE id = ?
                """,
                (int(audit_id),),
            ).fetchone()
        if not row:
            return None
        return {
            "id": int(row[0]),
            "replaces_code": row[1],
            "new_code": row[2],
            "old_url": row[3],
            "old_title": row[4],
            "old_price": row[5],
            "old_image_url": row[6],
            "old_price_currency": row[7],
            "old_price_updated_at": row[8],
            "old_is_healed": int(row[9]) if row[9] is not None else None,
            "old_prev_price": row[10],
            "new_url": row[11],
            "new_title": row[12],
            "new_price": row[13],
            "kv_pushed": int(row[14] or 0),
            "reverted": int(row[15] or 0),
            "created_at": row[16],
        }
    except Exception as e:
        logger.error(f"[Database] get_swap_audit failed for {audit_id}: {e}")
        return None


def revert_swap_audit(audit_id: int) -> dict:
    """
    Restore full prior tracked_links state (target_url, title, last_price,
    image_url, price_currency, price_updated_at, is_healed, prev_price)
    and mark the audit row reverted.
    """
    try:
        aid = int(audit_id)
    except (TypeError, ValueError):
        return {"ok": False, "error": "invalid_audit_id"}
    now = _utc_now_str()
    try:
        with _get_conn() as conn:
            row = conn.execute(
                """
                SELECT replaces_code, old_url, old_title, old_price,
                       old_image_url, old_price_currency, old_price_updated_at,
                       old_is_healed, old_prev_price, reverted
                FROM swap_audit_log
                WHERE id = ?
                """,
                (aid,),
            ).fetchone()
            if not row:
                return {"ok": False, "error": "audit_not_found"}
            (
                replaces_code,
                old_url,
                old_title,
                old_price,
                old_image_url,
                old_price_currency,
                old_price_updated_at,
                old_is_healed,
                old_prev_price,
                reverted,
            ) = row
            if int(reverted or 0) != 0:
                return {"ok": False, "error": "already_reverted"}
            if not replaces_code or not old_url:
                return {"ok": False, "error": "missing_restore_target"}
            conn.execute(
                """
                UPDATE tracked_links
                SET target_url = ?,
                    title = ?,
                    last_price = ?,
                    image_url = ?,
                    price_currency = ?,
                    price_updated_at = ?,
                    is_healed = ?,
                    prev_price = ?,
                    last_checked_at = ?
                WHERE code = ?
                """,
                (
                    old_url,
                    old_title or "",
                    old_price,
                    old_image_url if old_image_url is not None else "",
                    old_price_currency if old_price_currency is not None else "",
                    old_price_updated_at,
                    int(old_is_healed) if old_is_healed is not None else 0,
                    old_prev_price,
                    now,
                    replaces_code,
                ),
            )
            conn.execute(
                "UPDATE swap_audit_log SET reverted = 1 WHERE id = ?",
                (aid,),
            )
            conn.commit()
        return {
            "ok": True,
            "replaces_code": replaces_code,
            "restored_url": old_url,
            "restored_title": old_title or "",
            "restored_image_url": old_image_url if old_image_url is not None else "",
            "restored_price_currency": old_price_currency if old_price_currency is not None else "",
            "restored_price_updated_at": old_price_updated_at,
            "restored_is_healed": int(old_is_healed) if old_is_healed is not None else 0,
            "restored_prev_price": old_prev_price,
        }
    except Exception as e:
        logger.error(f"[Database] revert_swap_audit failed for {audit_id}: {e}")
        return {"ok": False, "error": str(e)}


def get_recent_swap_audits(hours: int = 2) -> list[dict]:
    """Return un-reverted swap_audit_log entries created within the last N hours."""
    win = f"-{max(1, int(hours or 2))} hours"
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                """
                SELECT id, replaces_code, new_code, old_url, old_title, old_price,
                       new_url, new_title, new_price, kv_pushed, reverted, created_at
                FROM swap_audit_log
                WHERE reverted = 0
                  AND created_at >= datetime('now', ?)
                ORDER BY id DESC
                """,
                (win,),
            ).fetchall()
        return [
            {
                "id": int(r[0]),
                "replaces_code": r[1],
                "new_code": r[2],
                "old_url": r[3],
                "old_title": r[4],
                "old_price": r[5],
                "new_url": r[6],
                "new_title": r[7],
                "new_price": r[8],
                "kv_pushed": int(r[9] or 0),
                "reverted": int(r[10] or 0),
                "created_at": r[11],
            }
            for r in rows
        ]
    except Exception as e:
        logger.error(f"[Database] get_recent_swap_audits failed: {e}")
        return []


# ── Pass 28: 7-Loop Price History, Strikes, Shares & Freeze Helpers ─────────

def record_price_snapshot(
    code: str,
    price: float | None,
    mrp: float | None = None,
    in_stock: int = 1,
) -> bool:
    """Append a real price/stock snapshot to sku_price_history."""
    c = str(code or "").strip()
    if not c:
        return False
    now = _utc_now_str()
    try:
        p_val = float(price) if price is not None else None
    except (TypeError, ValueError):
        p_val = None
    try:
        m_val = float(mrp) if mrp is not None else None
    except (TypeError, ValueError):
        m_val = None
    stock_val = 1 if int(in_stock or 0) else 0
    try:
        with _get_conn() as conn:
            conn.execute(
                """
                INSERT INTO sku_price_history (code, price, mrp, in_stock, checked_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (c, p_val, m_val, stock_val, now),
            )
            conn.commit()
        return True
    except Exception as e:
        logger.error(f"[Database] record_price_snapshot failed for {c}: {e}")
        return False


def get_30d_min_price(code: str) -> float | None:
    """Return the lowest positive recorded price for code over the last 30 days."""
    c = str(code or "").strip()
    if not c:
        return None
    try:
        with _get_conn() as conn:
            row = conn.execute(
                """
                SELECT MIN(price)
                FROM sku_price_history
                WHERE code = ?
                  AND price IS NOT NULL
                  AND price > 0
                  AND checked_at >= datetime('now', '-30 days')
                """,
                (c,),
            ).fetchone()
        if row and row[0] is not None:
            return float(row[0])
        return None
    except Exception as e:
        logger.error(f"[Database] get_30d_min_price failed for {c}: {e}")
        return None


def set_verified_coupon_note(code: str, note: str, ttl_hours: int = 24) -> bool:
    """Attach a verified seller coupon note with an explicit UTC expiry timestamp."""
    c = str(code or "").strip()
    n = str(note or "").strip()[:120]
    if not c or not n:
        return False
    ttl = max(1, min(168, int(ttl_hours or 24)))
    expires = (
        datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        + datetime.timedelta(hours=ttl)
    ).isoformat(sep=" ", timespec="seconds")
    try:
        with _get_conn() as conn:
            cur = conn.execute(
                """
                UPDATE tracked_links
                SET coupon_note = ?, coupon_expires_at = ?
                WHERE code = ?
                """,
                (n, expires, c),
            )
            conn.commit()
            return bool(cur.rowcount)
    except Exception as e:
        logger.error(f"[Database] set_verified_coupon_note failed for {c}: {e}")
        return False


def get_live_badge_codes() -> dict:
    """
    Return strictly verified live badge flags derived from real SQLite history:
      - low30d_codes: dp_* codes at true 30-day low
      - restock_codes: dp_* codes that transitioned from in_stock=0 -> in_stock=1
      - coupons: {code: note} with unexpired coupon_expires_at > now
    """
    from catalog_policy import is_true_30d_low

    now_str = _utc_now_str()
    low30d_codes: list[str] = []
    restock_codes: list[str] = []
    coupons: dict[str, str] = {}

    try:
        with _get_conn() as conn:
            # 1. True 30-day lows
            rows = conn.execute(
                """
                SELECT tl.code, tl.last_price, tl.prev_price, MIN(h.price) AS min_30d
                FROM tracked_links tl
                JOIN sku_price_history h ON h.code = tl.code
                WHERE tl.code LIKE 'dp_%'
                  AND tl.last_price IS NOT NULL AND tl.last_price > 0
                  AND h.price IS NOT NULL AND h.price > 0
                  AND h.checked_at >= datetime('now', '-30 days')
                GROUP BY tl.code
                """
            ).fetchall()
            for code, last_price, prev_price, min_30d in rows:
                if is_true_30d_low(last_price, min_30d, prev_price):
                    low30d_codes.append(str(code))

            # 2. OOS -> Restock transitions in the last 14 days
            hist_rows = conn.execute(
                """
                SELECT code, in_stock, checked_at, id
                FROM sku_price_history
                WHERE code LIKE 'dp_%'
                  AND checked_at >= datetime('now', '-14 days')
                ORDER BY code ASC, checked_at ASC, id ASC
                """
            ).fetchall()
            by_code: dict[str, list[int]] = {}
            for code, in_stock, _, _ in hist_rows:
                by_code.setdefault(str(code), []).append(1 if int(in_stock or 0) else 0)
            for code, seq in by_code.items():
                if seq and seq[-1] == 1 and any(s == 0 for s in seq[:-1]):
                    restock_codes.append(code)

            # 3. Unexpired verified coupon notes
            coupon_rows = conn.execute(
                """
                SELECT code, coupon_note, coupon_expires_at
                FROM tracked_links
                WHERE coupon_note IS NOT NULL
                  AND TRIM(coupon_note) != ''
                  AND coupon_expires_at IS NOT NULL
                  AND coupon_expires_at > ?
                """,
                (now_str,),
            ).fetchall()
            for code, note, _ in coupon_rows:
                coupons[str(code)] = str(note).strip()
    except Exception as e:
        logger.error(f"[Database] get_live_badge_codes failed: {e}")

    return {
        "low30d_codes": sorted(set(low30d_codes)),
        "restock_codes": sorted(set(restock_codes)),
        "coupons": coupons,
    }


def _hours_since_utc(ts_str: str | None) -> float:
    if not ts_str:
        return 0.0
    try:
        dt = datetime.datetime.fromisoformat(_normalize_utc_ts(ts_str))
        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        return max(0.0, (now - dt).total_seconds() / 3600.0)
    except Exception:
        return 0.0


def record_sku_strike(code: str, reason: str, is_soft_error: bool = False) -> dict:
    """
    Record a health check failure for code. Soft errors (503/CAPTCHA/429) never
    increment fail_count or trigger 3-strike archival.
    """
    from catalog_policy import should_archive_3strike

    c = str(code or "").strip()
    if not c:
        return {"code": "", "fail_count": 0, "first_fail_age_hours": 0.0, "should_archive": False, "is_soft_error": bool(is_soft_error)}

    now = _utc_now_str()
    clean_reason = str(reason or "dead").strip()[:160]
    try:
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT fail_count, first_fail_at, archived FROM sku_health_strikes WHERE code = ?",
                (c,),
            ).fetchone()
            if is_soft_error:
                cur_count = int(row[0] or 0) if row else 0
                first_at = row[1] if row else None
                return {
                    "code": c,
                    "fail_count": cur_count,
                    "first_fail_age_hours": round(_hours_since_utc(first_at), 2),
                    "should_archive": False,
                    "is_soft_error": True,
                }

            if row:
                new_count = int(row[0] or 0) + 1
                first_at = row[1] or now
                conn.execute(
                    """
                    UPDATE sku_health_strikes
                    SET fail_count = ?, first_fail_at = ?, last_fail_at = ?, last_reason = ?
                    WHERE code = ?
                    """,
                    (new_count, first_at, now, clean_reason, c),
                )
            else:
                new_count = 1
                first_at = now
                conn.execute(
                    """
                    INSERT INTO sku_health_strikes
                        (code, fail_count, first_fail_at, last_fail_at, last_reason, archived, archive_url)
                    VALUES (?, 1, ?, ?, ?, 0, '')
                    """,
                    (c, now, now, clean_reason),
                )
            conn.commit()
        age_h = round(_hours_since_utc(first_at), 2)
        return {
            "code": c,
            "fail_count": new_count,
            "first_fail_age_hours": age_h,
            "should_archive": should_archive_3strike(new_count, age_h, is_soft_error=False),
            "is_soft_error": False,
        }
    except Exception as e:
        logger.error(f"[Database] record_sku_strike failed for {c}: {e}")
        return {"code": c, "fail_count": 0, "first_fail_age_hours": 0.0, "should_archive": False, "is_soft_error": bool(is_soft_error)}


def clear_sku_strike(code: str) -> bool:
    """Clear strike counters and archived flag when an ASIN recovers / restocks."""
    c = str(code or "").strip()
    if not c:
        return False
    try:
        with _get_conn() as conn:
            cur = conn.execute("DELETE FROM sku_health_strikes WHERE code = ?", (c,))
            conn.commit()
            return bool(cur.rowcount)
    except Exception as e:
        logger.error(f"[Database] clear_sku_strike failed for {c}: {e}")
        return False


def list_3strike_archive_candidates(limit: int = 10) -> list[dict]:
    """Return unarchived SKUs with >= 3 consecutive real failures across >= 72 hours."""
    from catalog_policy import should_archive_3strike

    lim = max(1, min(100, int(limit or 10)))
    out: list[dict] = []
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                """
                SELECT s.code, s.fail_count, s.first_fail_at, s.last_fail_at, s.last_reason,
                       COALESCE(tl.title, '')
                FROM sku_health_strikes s
                LEFT JOIN tracked_links tl ON tl.code = s.code
                WHERE s.archived = 0
                  AND s.fail_count >= 3
                ORDER BY s.first_fail_at ASC
                LIMIT ?
                """,
                (lim * 3,),
            ).fetchall()
        for code, fail_count, first_at, last_at, last_reason, title in rows:
            age_h = round(_hours_since_utc(first_at), 2)
            if should_archive_3strike(fail_count, age_h, is_soft_error=False):
                out.append({
                    "code": str(code),
                    "fail_count": int(fail_count or 0),
                    "first_fail_at": first_at,
                    "last_fail_at": last_at,
                    "first_fail_age_hours": age_h,
                    "last_reason": last_reason or "",
                    "title": title or "",
                })
                if len(out) >= lim:
                    break
    except Exception as e:
        logger.error(f"[Database] list_3strike_archive_candidates failed: {e}")
    return out


def archive_dead_sku(code: str, archive_url: str) -> bool:
    """Mark a 3-strike dead SKU as archived=1 and record its 302 fallback archive_url."""
    c = str(code or "").strip()
    url = str(archive_url or "").strip()
    if not c or not url:
        return False
    now = _utc_now_str()
    try:
        with _get_conn() as conn:
            conn.execute(
                """
                INSERT INTO sku_health_strikes
                    (code, fail_count, first_fail_at, last_fail_at, last_reason, archived, archive_url)
                VALUES (?, 3, ?, ?, 'archived', 1, ?)
                ON CONFLICT(code) DO UPDATE SET
                    archived = 1,
                    archive_url = excluded.archive_url,
                    last_fail_at = excluded.last_fail_at
                """,
                (c, now, now, url),
            )
            conn.commit()
        return True
    except Exception as e:
        logger.error(f"[Database] archive_dead_sku failed for {c}: {e}")
        return False


def record_partner_probe(
    partner: str,
    ok: bool,
    error: str = "",
    is_soft_error: bool = False,
) -> dict:
    """
    Track consecutive partner redirect probe results for the 2-strike KV
    circuit-breaker. Soft errors never increment fail_count or trip the breaker.
    """
    from catalog_policy import should_trip_partner_breaker

    name = str(partner or "").strip().lower()
    if not name:
        return {"partner": "", "fail_count": 0, "should_trip": False, "disabled_in_kv": 0}
    now = _utc_now_str()
    err_txt = str(error or "").strip()[:160]
    try:
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT fail_count, disabled_in_kv FROM partner_health_strikes WHERE partner = ?",
                (name,),
            ).fetchone()
            cur_fail = int(row[0] or 0) if row else 0
            cur_disabled = int(row[1] or 0) if row else 0

            if ok:
                conn.execute(
                    """
                    INSERT INTO partner_health_strikes (partner, fail_count, disabled_in_kv, last_error, updated_at)
                    VALUES (?, 0, 0, '', ?)
                    ON CONFLICT(partner) DO UPDATE SET
                        fail_count = 0,
                        disabled_in_kv = 0,
                        last_error = '',
                        updated_at = excluded.updated_at
                    """,
                    (name, now),
                )
                conn.commit()
                return {
                    "partner": name,
                    "fail_count": 0,
                    "should_trip": False,
                    "disabled_in_kv": 0,
                }

            if is_soft_error:
                return {
                    "partner": name,
                    "fail_count": cur_fail,
                    "should_trip": False,
                    "disabled_in_kv": cur_disabled,
                }

            new_fail = cur_fail + 1
            conn.execute(
                """
                INSERT INTO partner_health_strikes (partner, fail_count, disabled_in_kv, last_error, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(partner) DO UPDATE SET
                    fail_count = excluded.fail_count,
                    last_error = excluded.last_error,
                    updated_at = excluded.updated_at
                """,
                (name, new_fail, cur_disabled, err_txt, now),
            )
            conn.commit()
        return {
            "partner": name,
            "fail_count": new_fail,
            "should_trip": should_trip_partner_breaker(new_fail, is_soft_error=False),
            "disabled_in_kv": cur_disabled,
        }
    except Exception as e:
        logger.error(f"[Database] record_partner_probe failed for {name}: {e}")
        return {"partner": name, "fail_count": 0, "should_trip": False, "disabled_in_kv": 0}


def set_partner_disabled_flag(partner: str, disabled: bool) -> bool:
    """Set disabled_in_kv flag for a partner in partner_health_strikes."""
    name = str(partner or "").strip().lower()
    if not name:
        return False
    now = _utc_now_str()
    val = 1 if disabled else 0
    try:
        with _get_conn() as conn:
            conn.execute(
                """
                INSERT INTO partner_health_strikes (partner, fail_count, disabled_in_kv, last_error, updated_at)
                VALUES (?, 0, ?, '', ?)
                ON CONFLICT(partner) DO UPDATE SET
                    disabled_in_kv = excluded.disabled_in_kv,
                    updated_at = excluded.updated_at
                """,
                (name, val, now),
            )
            conn.commit()
        return True
    except Exception as e:
        logger.error(f"[Database] set_partner_disabled_flag failed for {name}: {e}")
        return False


def get_disabled_partners() -> list[str]:
    """Return sorted list of partners currently marked disabled_in_kv=1."""
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                "SELECT partner FROM partner_health_strikes WHERE disabled_in_kv = 1 ORDER BY partner ASC"
            ).fetchall()
        return [str(r[0]) for r in rows if r[0]]
    except Exception as e:
        logger.error(f"[Database] get_disabled_partners failed: {e}")
        return []


def get_store_click_shares_14d() -> dict:
    """Aggregate 14-day link_clicks by inferred merch category and store bucket."""
    from catalog_policy import infer_merch_category

    out: dict[str, dict[str, int]] = {}
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                """
                SELECT COALESCE(lc.merchant, 'amazon'),
                       COALESCE(NULLIF(TRIM(tl.title), ''), NULLIF(TRIM(lc.title), ''), '')
                FROM link_clicks lc
                LEFT JOIN tracked_links tl ON tl.code = lc.code
                WHERE lc.clicked_at >= datetime('now', '-14 days')
                """
            ).fetchall()
        for merchant, title in rows:
            m = str(merchant or "amazon").strip().lower()
            if m in ("flipkart", "earnkaro"):
                bucket = "flipkart"
            elif m in ("ajio", "grabcash"):
                bucket = "ajio"
            elif m.startswith("amazon"):
                bucket = "amazon"
            else:
                continue
            cat = infer_merch_category(title)
            entry = out.setdefault(cat, {"amazon": 0, "flipkart": 0, "ajio": 0})
            entry[bucket] += 1
    except Exception as e:
        logger.error(f"[Database] get_store_click_shares_14d failed: {e}")
    return out


def get_geo_click_shares_30d() -> dict:
    """Aggregate 30-day link_clicks by IN / US / OTHER plus top countries list."""
    counts = {"IN": 0, "US": 0, "OTHER": 0}
    top_countries: list[dict] = []
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                """
                SELECT UPPER(TRIM(COALESCE(country, ''))) AS cc, COUNT(*) AS cnt
                FROM link_clicks
                WHERE clicked_at >= datetime('now', '-30 days')
                GROUP BY cc
                ORDER BY cnt DESC
                """
            ).fetchall()
        for cc, cnt in rows:
            n = int(cnt or 0)
            code = str(cc or "").strip()
            if code == "IN":
                counts["IN"] += n
            elif code == "US":
                counts["US"] += n
            else:
                counts["OTHER"] += n
            if code:
                top_countries.append({"country": code, "count": n})
    except Exception as e:
        logger.error(f"[Database] get_geo_click_shares_30d failed: {e}")
    return {
        "IN": counts["IN"],
        "US": counts["US"],
        "OTHER": counts["OTHER"],
        "top_countries": top_countries[:10],
    }


def record_backlink_probe(
    platform: str,
    url: str,
    status_code: int,
    healthy: bool | int,
) -> bool:
    """Insert a backlink health check result into backlink_health_log."""
    plat = str(platform or "").strip().lower()[:64]
    target = str(url or "").strip()[:512]
    if not plat or not target:
        return False
    now = _utc_now_str()
    try:
        with _get_conn() as conn:
            conn.execute(
                """
                INSERT INTO backlink_health_log (platform, url, status_code, healthy, checked_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (plat, target, int(status_code or 0), 1 if healthy else 0, now),
            )
            conn.commit()
        return True
    except Exception as e:
        logger.error(f"[Database] record_backlink_probe failed for {plat}: {e}")
        return False


def get_backlink_health_summary(days: int = 14) -> dict:
    """Summarize backlink health probes over the last N days."""
    win = f"-{max(1, int(days or 14))} days"
    total = 0
    healthy = 0
    by_platform: dict[str, dict[str, int]] = {}
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                """
                SELECT platform, COUNT(*), COALESCE(SUM(CASE WHEN healthy = 1 THEN 1 ELSE 0 END), 0)
                FROM backlink_health_log
                WHERE checked_at >= datetime('now', ?)
                GROUP BY platform
                ORDER BY platform ASC
                """,
                (win,),
            ).fetchall()
        for plat, tot, ok_cnt in rows:
            t_i = int(tot or 0)
            h_i = int(ok_cnt or 0)
            b_i = max(0, t_i - h_i)
            by_platform[str(plat)] = {"total": t_i, "healthy": h_i, "broken": b_i}
            total += t_i
            healthy += h_i
    except Exception as e:
        logger.error(f"[Database] get_backlink_health_summary failed: {e}")
    return {
        "total": total,
        "healthy": healthy,
        "broken": max(0, total - healthy),
        "by_platform": by_platform,
    }


def list_sleeping_dp_links(limit: int = 5) -> list[dict]:
    """List dead/archived or low-click unenriched dp_* links needing attention."""
    from catalog_policy import EXCLUDED_LEGACY_CODES

    lim = max(1, min(50, int(limit or 5)))
    out: list[dict] = []
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                """
                SELECT tl.code, tl.title, tl.image_url, tl.last_price,
                       COALESCE(s.archived, 0) AS archived,
                       COALESCE(c.clicks_14d, 0) AS clicks_14d
                FROM tracked_links tl
                LEFT JOIN sku_health_strikes s ON s.code = tl.code
                LEFT JOIN (
                    SELECT code, COUNT(*) AS clicks_14d
                    FROM link_clicks
                    WHERE clicked_at >= datetime('now', '-14 days')
                    GROUP BY code
                ) c ON c.code = tl.code
                WHERE tl.code LIKE 'dp_%'
                  AND (
                      COALESCE(s.archived, 0) = 1
                      OR (
                          COALESCE(c.clicks_14d, 0) <= 1
                          AND (
                              tl.last_price IS NULL OR tl.last_price <= 0
                              OR tl.image_url IS NULL OR TRIM(tl.image_url) = ''
                          )
                      )
                  )
                ORDER BY COALESCE(s.archived, 0) DESC, COALESCE(c.clicks_14d, 0) ASC
                LIMIT ?
                """,
                (lim * 3,),
            ).fetchall()
        for code, title, image_url, last_price, archived, clicks_14d in rows:
            c = str(code or "").strip()
            if c in EXCLUDED_LEGACY_CODES:
                continue
            out.append({
                "code": c,
                "title": title or "",
                "image_url": image_url or "",
                "last_price": float(last_price) if last_price is not None else None,
                "archived": bool(archived),
                "clicks_14d": int(clicks_14d or 0),
            })
            if len(out) >= lim:
                break
    except Exception as e:
        logger.error(f"[Database] list_sleeping_dp_links failed: {e}")
    return out


def is_auto_frozen() -> bool:
    """Return True when incident auto-freeze is active in bot_metadata."""
    try:
        return str(get_metadata("auto_freeze", "0") or "0").strip() == "1"
    except Exception:
        return False


def set_auto_freeze(frozen: bool, reason: str = "") -> bool:
    """Persist incident auto-freeze state and reason in bot_metadata."""
    try:
        set_metadata("auto_freeze", "1" if frozen else "0")
        set_metadata("auto_freeze_reason", str(reason or "").strip()[:160] if frozen else "")
        return True
    except Exception as e:
        logger.error(f"[Database] set_auto_freeze failed: {e}")
        return False


def _normalize_edge_ts(raw_ts) -> str:
    """Normalize edge event timestamp to UTC preserving sub-second precision when present."""
    if raw_ts is None or isinstance(raw_ts, bool):
        return _utc_now_str()
    if isinstance(raw_ts, (int, float)):
        try:
            val = float(raw_ts)
            if abs(val) > 1e12:
                val /= 1000.0
            dt = datetime.datetime.fromtimestamp(val, tz=datetime.timezone.utc).replace(tzinfo=None)
            if dt.microsecond:
                return dt.isoformat(sep=" ", timespec="milliseconds")
            return dt.isoformat(sep=" ", timespec="seconds")
        except Exception:
            return _utc_now_str()
    s = str(raw_ts).strip()
    if not s:
        return _utc_now_str()
    try:
        iso = s[:-1] + "+00:00" if s.endswith("Z") else s
        dt = datetime.datetime.fromisoformat(iso)
        if dt.tzinfo is not None:
            dt = dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        if dt.microsecond:
            return dt.isoformat(sep=" ", timespec="milliseconds")
        return dt.isoformat(sep=" ", timespec="seconds")
    except Exception:
        cleaned = s.replace("T", " ").rstrip("Z")
        return cleaned[:26] if len(cleaned) >= 19 else _utc_now_str()


def import_d1_edge_events(rows: list[dict]) -> int:
    """Idempotently insert D1 edge_events rows into site_events; return inserted count."""
    if not rows:
        return 0
    inserted = 0
    try:
        with _get_conn() as conn:
            for item in rows:
                if not isinstance(item, dict):
                    continue
                ev = str(item.get("event_type") or "").strip().lower()
                if ev not in _VALID_SITE_EVENT_TYPES:
                    continue
                path = str(item.get("path") or "")[:160]
                query = str(item.get("query") or "")[:120]
                code = str(item.get("code") or "")[:64]
                country = str(item.get("country") or "").upper()[:8]
                visitor_key = str(item.get("visitor_key") or "")[:64]
                created_at = _normalize_edge_ts(item.get("ts") or item.get("created_at"))
                exists = conn.execute(
                    """
                    SELECT 1 FROM site_events
                    WHERE event_type = ? AND path = ? AND query = ?
                      AND code = ? AND country = ? AND visitor_key = ?
                      AND created_at = ?
                    LIMIT 1
                    """,
                    (ev, path, query, code, country, visitor_key, created_at),
                ).fetchone()
                if exists:
                    continue
                conn.execute(
                    """
                    INSERT INTO site_events (event_type, path, query, code, country, visitor_key, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (ev, path, query, code, country, visitor_key, created_at),
                )
                inserted += 1
            conn.commit()
    except Exception as e:
        logger.error(f"[Database] import_d1_edge_events failed: {e}")
    return inserted


# Initialize on import
init_db()
heal_pending_queue()




