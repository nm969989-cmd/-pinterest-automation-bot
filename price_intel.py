"""
price_intel.py — Deep Price Intelligence & Compliance-Gated Watchlist Module (Pass 29)
======================================================================================
Stdlib-only deep module unifying:
  - PriceStore seam (SqlitePriceStore + InMemoryPriceStore)
  - 30-day price sparkline generation gated by Amazon.in §31
  - Minimal-PII Telegram /watch subscriptions (ZERO username/name/phone/message text)
  - Restock alerts (always eligible) vs price-drop alerts (Amazon.in §31 gated)
  - Instant hard delete for /delete_my_data, /stop, my_chat_member kicked, and HTTP 403
  - 90-day idle TTL sweep with 48h advance notice (DPDP Rules 2025 Rule 8)
  - Cross-store price-gap detection via catalog_policy.evaluate_cross_store_gap
"""

from __future__ import annotations

import math
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Protocol, runtime_checkable

from catalog_policy import (
    _format_ist,
    _parse_ts,
    amazon_price_tracking_approved,
    bucket_sparkline,
    canonical_store_key,
    evaluate_cross_store_gap,
    is_amazon_merchant,
    render_svg_sparkline,
    to_inr,
)

# Telegram free-tier broadcast safety ceilings (under ~30 msg/sec global cap).
MAX_PER_CHAT_PER_SEC: float = 1.0
MAX_GLOBAL_PER_SEC: float = 25.0

DEFAULT_COOLDOWN_HOURS: float = 24.0
DEFAULT_TTL_IDLE_DAYS: float = 90.0
DEFAULT_TTL_WARN_DAYS: float = 88.0

_VALID_WATCH_MODES = frozenset({"restock", "price_drop"})


def _clean_ts_iso(ts: Any = None) -> tuple[datetime, str]:
    dt = _parse_ts(ts) or datetime.now(timezone.utc)
    return dt, dt.isoformat()


def _clean_positive_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, str) and not val.strip():
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num <= 0:
        return None
    return round(num, 2)


@runtime_checkable
class PriceStore(Protocol):
    """Storage seam for SKU price snapshots and minimal-PII watchlist rows."""

    def insert_snapshot(
        self,
        sku_id: str,
        merchant: str,
        price: float | None,
        currency: str,
        in_stock: bool,
        checked_at: str,
    ) -> dict[str, Any]: ...

    def list_snapshots(
        self,
        sku_id: str,
        merchant: str | None = None,
        since_iso: str | None = None,
    ) -> list[dict[str, Any]]: ...

    def list_latest_by_sku(
        self,
        sku_ids: list[str] | None = None,
    ) -> dict[str, list[dict[str, Any]]]: ...

    def upsert_watch(
        self,
        chat_id: str,
        merchant: str,
        sku_id: str,
        watch_mode: str,
        target_inr: float | None,
        now_iso: str,
    ) -> dict[str, Any]: ...

    def delete_watch(self, chat_id: str, sku_id: str | None = None) -> int: ...

    def delete_all_for_chat(self, chat_id: str) -> int: ...

    def get_watches_for_chat(self, chat_id: str) -> list[dict[str, Any]]: ...

    def list_all_watches(self) -> list[dict[str, Any]]: ...

    def mark_alert_sent(self, watch_id: int, sent_iso: str) -> None: ...

    def mark_ttl_warned(self, watch_id: int, warned_iso: str) -> None: ...

    def delete_watch_by_id(self, watch_id: int) -> int: ...


class SqlitePriceStore:
    """
    WAL-friendly SQLite implementation of PriceStore.

    `conn_factory` may return either a context manager yielding a
    `sqlite3.Connection` (such as `database._get_conn`) or a reusable
    `sqlite3.Connection` directly.

    Minimal-PII `watchlist_subs` schema stores ONLY:
      (id, chat_id, merchant, sku_id, watch_mode, target_inr,
       created_at, last_active_at, ttl_warned_at, last_alert_at)
    with ZERO username, first_name, last_name, phone, or message text.
    """

    def __init__(self, conn_factory: Callable[[], Any]) -> None:
        self._conn_factory = conn_factory
        self._lock = threading.RLock()
        self._schema_ready = False

    @contextmanager
    def _conn(self):
        ctx = self._conn_factory()
        if (
            hasattr(ctx, "__enter__")
            and hasattr(ctx, "__exit__")
            and not isinstance(ctx, sqlite3.Connection)
        ):
            with ctx as conn:
                yield conn
        else:
            yield ctx

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        # Check live table existence rather than permanently trusting a stale flag
        # (guards against recreated/swapped SQLite DBs via the same conn_factory).
        if self._schema_ready:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('sku_price_history', 'watchlist_subs')"
            ).fetchall()
            if len(rows) == 2:
                cols = {
                    r[1] for r in conn.execute("PRAGMA table_info(sku_price_history)").fetchall()
                }
                if "merchant" in cols and "currency" in cols:
                    return
            self._schema_ready = False
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            pass

        conn.execute(
            """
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
            """
        )
        # Forward-migrate existing Render sku_price_history tables lacking merchant/currency.
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(sku_price_history)").fetchall()
        }
        if "merchant" not in cols:
            conn.execute(
                "ALTER TABLE sku_price_history ADD COLUMN merchant TEXT DEFAULT 'amazon_in'"
            )
        if "currency" not in cols:
            conn.execute(
                "ALTER TABLE sku_price_history ADD COLUMN currency TEXT DEFAULT 'INR'"
            )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_sku_price_hist_code_time
            ON sku_price_history (code, checked_at)
            """
        )

        # Minimal-PII watchlist schema (no username/name/phone/message text).
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS watchlist_subs (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id        TEXT NOT NULL,
                merchant       TEXT NOT NULL,
                sku_id         TEXT NOT NULL,
                watch_mode     TEXT NOT NULL DEFAULT 'restock',
                target_inr     REAL,
                created_at     TEXT NOT NULL,
                last_active_at TEXT NOT NULL,
                ttl_warned_at  TEXT,
                last_alert_at  TEXT,
                UNIQUE(chat_id, merchant, sku_id)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_watchlist_subs_chat
            ON watchlist_subs (chat_id)
            """
        )
        conn.commit()
        self._schema_ready = True

    @staticmethod
    def _row_to_watch(row: tuple[Any, ...]) -> dict[str, Any]:
        return {
            "id": int(row[0]),
            "chat_id": str(row[1]),
            "merchant": str(row[2]),
            "sku_id": str(row[3]),
            "watch_mode": str(row[4]),
            "target_inr": float(row[5]) if row[5] is not None else None,
            "created_at": str(row[6]),
            "last_active_at": str(row[7]),
            "ttl_warned_at": str(row[8]) if row[8] is not None else None,
            "last_alert_at": str(row[9]) if row[9] is not None else None,
        }

    def insert_snapshot(
        self,
        sku_id: str,
        merchant: str,
        price: float | None,
        currency: str,
        in_stock: bool,
        checked_at: str,
    ) -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            self._ensure_schema(conn)
            cur = conn.execute(
                """
                INSERT INTO sku_price_history (code, merchant, price, currency, in_stock, checked_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sku_id, merchant, price, currency, int(bool(in_stock)), checked_at),
            )
            conn.commit()
            row_id = int(cur.lastrowid or 0)
        return {
            "id": row_id,
            "sku_id": sku_id,
            "merchant": merchant,
            "price": price,
            "price_inr": to_inr(price, currency) if price is not None else None,
            "currency": currency,
            "in_stock": bool(in_stock),
            "checked_at": checked_at,
            "ts": checked_at,
        }

    def list_snapshots(
        self,
        sku_id: str,
        merchant: str | None = None,
        since_iso: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["code = ?"]
        params: list[Any] = [sku_id]
        if merchant is not None:
            clauses.append("LOWER(COALESCE(merchant, 'amazon_in')) = ?")
            params.append(merchant.strip().lower())
        if since_iso is not None:
            clauses.append("checked_at >= ?")
            params.append(since_iso)

        sql = (
            "SELECT id, code, COALESCE(merchant, 'amazon_in'), price, "
            "COALESCE(currency, 'INR'), in_stock, checked_at "
            "FROM sku_price_history WHERE "
            + " AND ".join(clauses)
            + " ORDER BY checked_at ASC, id ASC"
        )
        with self._lock, self._conn() as conn:
            self._ensure_schema(conn)
            rows = conn.execute(sql, tuple(params)).fetchall()

        return [
            {
                "id": int(r[0]),
                "sku_id": str(r[1]),
                "merchant": str(r[2]),
                "price": float(r[3]) if r[3] is not None else None,
                "currency": str(r[4]),
                "in_stock": bool(r[5]),
                "checked_at": str(r[6]),
                "ts": str(r[6]),
            }
            for r in rows
        ]

    def list_latest_by_sku(
        self,
        sku_ids: list[str] | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        params: tuple[Any, ...] = ()
        where = ""
        if sku_ids is not None:
            clean = [str(s).strip() for s in sku_ids if str(s).strip()]
            if not clean:
                return {}
            placeholders = ",".join("?" for _ in clean)
            where = f" WHERE code IN ({placeholders})"
            params = tuple(clean)

        sql = (
            "SELECT id, code, COALESCE(merchant, 'amazon_in'), price, "
            "COALESCE(currency, 'INR'), in_stock, checked_at "
            f"FROM sku_price_history{where} ORDER BY checked_at ASC, id ASC"
        )
        with self._lock, self._conn() as conn:
            self._ensure_schema(conn)
            rows = conn.execute(sql, params).fetchall()

        grouped: dict[str, dict[str, dict[str, Any]]] = {}
        for r in rows:
            sku = str(r[1] or "").strip()
            if not sku:
                continue
            merch = str(r[2] or "amazon_in").strip().lower()
            grouped.setdefault(sku, {})[merch] = {
                "id": int(r[0]),
                "sku_id": sku,
                "merchant": merch,
                "price": float(r[3]) if r[3] is not None else None,
                "currency": str(r[4]),
                "in_stock": bool(r[5]),
                "checked_at": str(r[6]),
                "ts": str(r[6]),
            }
        return {sku: list(merch_map.values()) for sku, merch_map in grouped.items()}

    def upsert_watch(
        self,
        chat_id: str,
        merchant: str,
        sku_id: str,
        watch_mode: str,
        target_inr: float | None,
        now_iso: str,
    ) -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            self._ensure_schema(conn)
            conn.execute(
                """
                INSERT INTO watchlist_subs
                    (chat_id, merchant, sku_id, watch_mode, target_inr,
                     created_at, last_active_at, ttl_warned_at, last_alert_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL)
                ON CONFLICT(chat_id, merchant, sku_id) DO UPDATE SET
                    watch_mode = excluded.watch_mode,
                    target_inr = excluded.target_inr,
                    last_active_at = excluded.last_active_at,
                    ttl_warned_at = NULL
                """,
                (chat_id, merchant, sku_id, watch_mode, target_inr, now_iso, now_iso),
            )
            conn.commit()
            row = conn.execute(
                """
                SELECT id, chat_id, merchant, sku_id, watch_mode, target_inr,
                       created_at, last_active_at, ttl_warned_at, last_alert_at
                FROM watchlist_subs
                WHERE chat_id = ? AND merchant = ? AND sku_id = ?
                """,
                (chat_id, merchant, sku_id),
            ).fetchone()
        return self._row_to_watch(row)

    def delete_watch(self, chat_id: str, sku_id: str | None = None) -> int:
        with self._lock, self._conn() as conn:
            self._ensure_schema(conn)
            if sku_id is None:
                cur = conn.execute(
                    "DELETE FROM watchlist_subs WHERE chat_id = ?", (chat_id,)
                )
            else:
                cur = conn.execute(
                    "DELETE FROM watchlist_subs WHERE chat_id = ? AND sku_id = ?",
                    (chat_id, sku_id),
                )
            conn.commit()
            return int(cur.rowcount or 0)

    def delete_all_for_chat(self, chat_id: str) -> int:
        return self.delete_watch(chat_id, sku_id=None)

    def get_watches_for_chat(self, chat_id: str) -> list[dict[str, Any]]:
        with self._lock, self._conn() as conn:
            self._ensure_schema(conn)
            rows = conn.execute(
                """
                SELECT id, chat_id, merchant, sku_id, watch_mode, target_inr,
                       created_at, last_active_at, ttl_warned_at, last_alert_at
                FROM watchlist_subs
                WHERE chat_id = ?
                ORDER BY id ASC
                """,
                (chat_id,),
            ).fetchall()
        return [self._row_to_watch(r) for r in rows]

    def list_all_watches(self) -> list[dict[str, Any]]:
        with self._lock, self._conn() as conn:
            self._ensure_schema(conn)
            rows = conn.execute(
                """
                SELECT id, chat_id, merchant, sku_id, watch_mode, target_inr,
                       created_at, last_active_at, ttl_warned_at, last_alert_at
                FROM watchlist_subs
                ORDER BY id ASC
                """
            ).fetchall()
        return [self._row_to_watch(r) for r in rows]

    def mark_alert_sent(self, watch_id: int, sent_iso: str) -> None:
        with self._lock, self._conn() as conn:
            self._ensure_schema(conn)
            conn.execute(
                "UPDATE watchlist_subs SET last_alert_at = ? WHERE id = ?",
                (sent_iso, int(watch_id)),
            )
            conn.commit()

    def mark_ttl_warned(self, watch_id: int, warned_iso: str) -> None:
        with self._lock, self._conn() as conn:
            self._ensure_schema(conn)
            conn.execute(
                "UPDATE watchlist_subs SET ttl_warned_at = ? WHERE id = ?",
                (warned_iso, int(watch_id)),
            )
            conn.commit()

    def delete_watch_by_id(self, watch_id: int) -> int:
        with self._lock, self._conn() as conn:
            self._ensure_schema(conn)
            cur = conn.execute(
                "DELETE FROM watchlist_subs WHERE id = ?", (int(watch_id),)
            )
            conn.commit()
            return int(cur.rowcount or 0)


class InMemoryPriceStore:
    """In-memory PriceStore adapter for deterministic unit tests."""

    def __init__(self) -> None:
        self._snapshots: list[dict[str, Any]] = []
        self._watches: dict[int, dict[str, Any]] = {}
        self._next_snap_id = 1
        self._next_watch_id = 1

    def insert_snapshot(
        self,
        sku_id: str,
        merchant: str,
        price: float | None,
        currency: str,
        in_stock: bool,
        checked_at: str,
    ) -> dict[str, Any]:
        row = {
            "id": self._next_snap_id,
            "sku_id": sku_id,
            "merchant": merchant,
            "price": price,
            "price_inr": to_inr(price, currency) if price is not None else None,
            "currency": currency,
            "in_stock": bool(in_stock),
            "checked_at": checked_at,
            "ts": checked_at,
        }
        self._next_snap_id += 1
        self._snapshots.append(dict(row))
        return row

    def list_snapshots(
        self,
        sku_id: str,
        merchant: str | None = None,
        since_iso: str | None = None,
    ) -> list[dict[str, Any]]:
        since_dt = _parse_ts(since_iso) if since_iso is not None else None
        out: list[dict[str, Any]] = []
        for s in self._snapshots:
            if s["sku_id"] != sku_id:
                continue
            if merchant is not None and s["merchant"].lower() != merchant.strip().lower():
                continue
            if since_dt is not None:
                sdt = _parse_ts(s["checked_at"])
                if sdt is None or sdt < since_dt:
                    continue
            out.append(dict(s))
        out.sort(key=lambda r: (r["checked_at"], r["id"]))
        return out

    def list_latest_by_sku(
        self,
        sku_ids: list[str] | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        allow = None
        if sku_ids is not None:
            allow = {str(s).strip() for s in sku_ids if str(s).strip()}
            if not allow:
                return {}
        grouped: dict[str, dict[str, dict[str, Any]]] = {}
        ordered = sorted(self._snapshots, key=lambda r: (r["checked_at"], r["id"]))
        for s in ordered:
            sku = s["sku_id"]
            if allow is not None and sku not in allow:
                continue
            grouped.setdefault(sku, {})[s["merchant"].lower()] = dict(s)
        return {sku: list(merch_map.values()) for sku, merch_map in grouped.items()}

    def upsert_watch(
        self,
        chat_id: str,
        merchant: str,
        sku_id: str,
        watch_mode: str,
        target_inr: float | None,
        now_iso: str,
    ) -> dict[str, Any]:
        for wid, row in self._watches.items():
            if (
                row["chat_id"] == chat_id
                and row["merchant"] == merchant
                and row["sku_id"] == sku_id
            ):
                row["watch_mode"] = watch_mode
                row["target_inr"] = target_inr
                row["last_active_at"] = now_iso
                row["ttl_warned_at"] = None
                return dict(row)

        wid = self._next_watch_id
        self._next_watch_id += 1
        row = {
            "id": wid,
            "chat_id": chat_id,
            "merchant": merchant,
            "sku_id": sku_id,
            "watch_mode": watch_mode,
            "target_inr": target_inr,
            "created_at": now_iso,
            "last_active_at": now_iso,
            "ttl_warned_at": None,
            "last_alert_at": None,
        }
        self._watches[wid] = row
        return dict(row)

    def delete_watch(self, chat_id: str, sku_id: str | None = None) -> int:
        to_delete = [
            wid
            for wid, row in self._watches.items()
            if row["chat_id"] == chat_id and (sku_id is None or row["sku_id"] == sku_id)
        ]
        for wid in to_delete:
            del self._watches[wid]
        return len(to_delete)

    def delete_all_for_chat(self, chat_id: str) -> int:
        return self.delete_watch(chat_id, sku_id=None)

    def get_watches_for_chat(self, chat_id: str) -> list[dict[str, Any]]:
        return [
            dict(row)
            for wid, row in sorted(self._watches.items())
            if row["chat_id"] == chat_id
        ]

    def list_all_watches(self) -> list[dict[str, Any]]:
        return [dict(row) for _, row in sorted(self._watches.items())]

    def mark_alert_sent(self, watch_id: int, sent_iso: str) -> None:
        if int(watch_id) in self._watches:
            self._watches[int(watch_id)]["last_alert_at"] = sent_iso

    def mark_ttl_warned(self, watch_id: int, warned_iso: str) -> None:
        if int(watch_id) in self._watches:
            self._watches[int(watch_id)]["ttl_warned_at"] = warned_iso

    def delete_watch_by_id(self, watch_id: int) -> int:
        return 1 if self._watches.pop(int(watch_id), None) is not None else 0


def record_snapshot(
    store: PriceStore,
    sku_id: str,
    merchant: str,
    price: float | None,
    currency: str = "INR",
    in_stock: bool = True,
    ts: Any = None,
) -> dict[str, Any]:
    """Record a single merchant SKU price/stock snapshot in the store."""
    clean_sku = str(sku_id or "").strip()
    clean_merchant = str(merchant or "amazon_in").strip().lower()
    clean_cur = str(currency or "INR").strip().upper() or "INR"
    clean_price = _clean_positive_float(price)
    _, checked_at = _clean_ts_iso(ts)
    return store.insert_snapshot(
        sku_id=clean_sku,
        merchant=clean_merchant,
        price=clean_price,
        currency=clean_cur,
        in_stock=bool(in_stock),
        checked_at=checked_at,
    )


def get_sparkline_payload(
    store: PriceStore,
    sku_id: str,
    merchant: str = "amazon_in",
    days: int = 30,
    approved: bool | None = None,
) -> dict[str, Any]:
    """
    Return sparkline data + accessible SVG markup for a SKU/merchant pair.
    Enforces Amazon.in §31 gate: disabled by default unless explicitly approved.
    """
    clean_merchant = str(merchant or "amazon_in").strip().lower()
    is_approved = (
        amazon_price_tracking_approved() if approved is None else bool(approved)
    )
    if is_amazon_merchant(clean_merchant) and not is_approved:
        return {
            "enabled": False,
            "gated_reason": "amazon_section_31",
            "checked_ist": _format_ist(datetime.now(timezone.utc)),
            "points": [],
            "svg_points": "",
            "min": None,
            "max": None,
            "latest": None,
            "svg": "",
        }

    snaps = store.list_snapshots(str(sku_id or "").strip(), merchant=clean_merchant)
    raw_points = [
        {"ts": s["checked_at"], "price": s["price"], "currency": s.get("currency", "INR")}
        for s in snaps
        if s.get("price") is not None
    ]
    spark = bucket_sparkline(raw_points, days=days)
    payload = dict(spark)
    payload["enabled"] = True
    payload["gated_reason"] = None
    payload["svg"] = render_svg_sparkline(spark)
    return payload


def add_watch(
    store: PriceStore,
    chat_id: str | int,
    sku_id: str,
    merchant: str = "amazon_in",
    watch_mode: str = "restock",
    target_inr: float | None = None,
    approved: bool | None = None,
) -> dict[str, Any]:
    """
    Add or update a minimal-PII watchlist subscription.
    Forces watch_mode='restock' and target_inr=None for Amazon.in when unapproved.
    """
    clean_chat = str(chat_id).strip()
    clean_sku = str(sku_id or "").strip()
    clean_merchant = str(merchant or "amazon_in").strip().lower()
    mode = str(watch_mode or "restock").strip().lower()
    if mode not in _VALID_WATCH_MODES:
        mode = "restock"

    clean_target = _clean_positive_float(target_inr)
    is_approved = (
        amazon_price_tracking_approved() if approved is None else bool(approved)
    )
    gated_to_restock = False
    if is_amazon_merchant(clean_merchant) and not is_approved:
        if mode != "restock" or clean_target is not None:
            gated_to_restock = True
        mode = "restock"
        clean_target = None

    _, now_iso = _clean_ts_iso()
    row = store.upsert_watch(
        chat_id=clean_chat,
        merchant=clean_merchant,
        sku_id=clean_sku,
        watch_mode=mode,
        target_inr=clean_target,
        now_iso=now_iso,
    )
    row["gated_to_restock"] = gated_to_restock
    return row


def remove_watch(
    store: PriceStore,
    chat_id: str | int,
    sku_id: str | None = None,
) -> int:
    """Remove a specific SKU watch (or all watches when sku_id is None) for chat_id."""
    clean_sku = str(sku_id).strip() if sku_id is not None else None
    return store.delete_watch(str(chat_id).strip(), sku_id=clean_sku)


def delete_user_data(store: PriceStore, chat_id: str | int) -> int:
    """Instant hard delete for /delete_my_data, /stop, and my_chat_member 'kicked'."""
    return store.delete_all_for_chat(str(chat_id).strip())


def list_watches(store: PriceStore, chat_id: str | int) -> list[dict[str, Any]]:
    """List active watchlist subscriptions for a chat_id."""
    return store.get_watches_for_chat(str(chat_id).strip())


def _resolve_state(
    current_states: dict[Any, dict[str, Any]],
    sku_id: str,
    merchant: str,
) -> dict[str, Any] | None:
    target_m = canonical_store_key(merchant)
    if (sku_id, merchant) in current_states:
        return current_states[(sku_id, merchant)]
    for key, val in current_states.items():
        if isinstance(key, tuple) and len(key) == 2 and key[0] == sku_id:
            if canonical_store_key(str(key[1])) == target_m:
                return val
    if sku_id in current_states:
        state = current_states[sku_id]
        if isinstance(state, dict):
            state_m = str(state.get("merchant") or "").strip()
            if state_m and canonical_store_key(state_m) == target_m:
                return state
    return None


def evaluate_watchlist_alerts(
    store: PriceStore,
    current_states: dict[Any, dict[str, Any]],
    approved: bool | None = None,
    cooldown_hours: float = DEFAULT_COOLDOWN_HOURS,
    now_ts: Any = None,
) -> list[dict[str, Any]]:
    """
    Evaluate all watchlist rows against current SKU states.
      - Restock pings (OOS -> IN_STOCK) are always eligible.
      - Price-drop alerts require non-Amazon merchant OR approved=True.
      - Enforces per-(chat_id, sku_id) cooldown window (default 24h).
    """
    if not current_states:
        return []

    is_approved = (
        amazon_price_tracking_approved() if approved is None else bool(approved)
    )
    now_dt, now_iso = _clean_ts_iso(now_ts)
    cooldown_s = max(0.0, float(cooldown_hours)) * 3600.0

    # Track per-(chat_id, sku_id) most recent alert timestamp across all merchants.
    last_alert_by_pair: dict[tuple[str, str], datetime] = {}
    watches = store.list_all_watches()
    for w in watches:
        last_dt = _parse_ts(w.get("last_alert_at"))
        if last_dt is None:
            continue
        pair = (w["chat_id"], w["sku_id"])
        prev = last_alert_by_pair.get(pair)
        if prev is None or last_dt > prev:
            last_alert_by_pair[pair] = last_dt

    alerts: list[dict[str, Any]] = []
    for w in watches:
        chat_id = w["chat_id"]
        sku_id = w["sku_id"]
        merchant = w["merchant"]
        pair = (chat_id, sku_id)

        last_dt = last_alert_by_pair.get(pair)
        if last_dt is not None and (now_dt - last_dt).total_seconds() < cooldown_s:
            continue

        state = _resolve_state(current_states, sku_id, merchant)
        if not isinstance(state, dict):
            continue

        cur_in_stock = bool(state.get("in_stock", False))
        prev_in_stock = state.get("prev_in_stock")
        is_restock = bool(state.get("restocked")) or (
            prev_in_stock is False and cur_in_stock is True
        )

        price_inr = _clean_positive_float(state.get("price_inr"))
        if price_inr is None and state.get("price") is not None:
            price_inr = to_inr(state.get("price"), state.get("currency") or "INR")

        alert_type: str | None = None
        if w["watch_mode"] == "restock":
            if is_restock:
                alert_type = "restock"
        elif w["watch_mode"] == "price_drop":
            if is_amazon_merchant(merchant) and not is_approved:
                continue
            target = w.get("target_inr")
            if cur_in_stock and price_inr is not None and target is not None:
                if price_inr <= float(target):
                    alert_type = "price_drop"
            elif cur_in_stock and target is None and bool(state.get("is_price_drop")):
                alert_type = "price_drop"

        if alert_type is None:
            continue

        store.mark_alert_sent(int(w["id"]), now_iso)
        last_alert_by_pair[pair] = now_dt
        alerts.append(
            {
                "watch_id": int(w["id"]),
                "chat_id": chat_id,
                "sku_id": sku_id,
                "merchant": merchant,
                "alert_type": alert_type,
                "price_inr": price_inr,
                "target_inr": w.get("target_inr"),
                "checked_ist": _format_ist(now_dt),
            }
        )

    return alerts


def handle_telegram_send_error(
    store: PriceStore,
    chat_id: str | int,
    status_code: int,
    description: str = "",
) -> bool:
    """
    On HTTP 403 (blocked, deactivated, can't initiate conversation, or any 403),
    immediately hard-delete all user watchlist data and return True (never retry).
    """
    try:
        code = int(status_code or 0)
    except (TypeError, ValueError):
        code = 0
    if code == 403:
        delete_user_data(store, chat_id)
        return True
    _ = description
    return False


def run_watchlist_ttl_sweep(
    store: PriceStore,
    now_ts: Any = None,
    idle_days: float = DEFAULT_TTL_IDLE_DAYS,
    warn_days: float = DEFAULT_TTL_WARN_DAYS,
) -> dict[str, Any]:
    """
    Enforce DPDP inactivity erasure TTL:
      - Rows idle >= idle_days are hard-deleted.
      - Rows idle >= warn_days (and not yet warned) are marked with ttl_warned_at
        and returned in `warn_chat_ids` for 48h advance notice.
    """
    now_dt, now_iso = _clean_ts_iso(now_ts)
    idle_cutoff_s = max(0.0, float(idle_days)) * 86400.0
    warn_cutoff_s = max(0.0, float(warn_days)) * 86400.0

    warn_chat_ids: set[str] = set()
    warned_count = 0
    deleted_count = 0

    for w in store.list_all_watches():
        active_dt = _parse_ts(w.get("last_active_at") or w.get("created_at"))
        if active_dt is None:
            continue
        age_s = (now_dt - active_dt).total_seconds()
        if age_s >= idle_cutoff_s:
            deleted_count += store.delete_watch_by_id(int(w["id"]))
        elif age_s >= warn_cutoff_s and not w.get("ttl_warned_at"):
            store.mark_ttl_warned(int(w["id"]), now_iso)
            warn_chat_ids.add(str(w["chat_id"]))
            warned_count += 1

    return {
        "warn_chat_ids": sorted(warn_chat_ids),
        "warned_count": warned_count,
        "deleted_count": deleted_count,
    }


def find_cross_store_gaps(
    store: PriceStore,
    sku_ids: list[str] | None = None,
    min_gap_pct: float = 8.0,
    min_gap_inr: float = 50.0,
    now_ts: Any = None,
) -> list[dict[str, Any]]:
    """Evaluate latest per-store snapshots for each SKU via catalog_policy."""
    grouped = store.list_latest_by_sku(sku_ids=sku_ids)
    gaps: list[dict[str, Any]] = []
    for sku_id, snaps in grouped.items():
        gap = evaluate_cross_store_gap(
            snaps,
            min_gap_pct=min_gap_pct,
            min_gap_inr=min_gap_inr,
            now_ts=now_ts,
        )
        if gap is not None:
            item = dict(gap)
            item["sku_id"] = sku_id
            gaps.append(item)
    gaps.sort(key=lambda g: (-float(g["gap_pct"]), str(g["sku_id"])))
    return gaps


__all__ = [
    "DEFAULT_COOLDOWN_HOURS",
    "DEFAULT_TTL_IDLE_DAYS",
    "DEFAULT_TTL_WARN_DAYS",
    "InMemoryPriceStore",
    "MAX_GLOBAL_PER_SEC",
    "MAX_PER_CHAT_PER_SEC",
    "PriceStore",
    "SqlitePriceStore",
    "add_watch",
    "delete_user_data",
    "evaluate_watchlist_alerts",
    "find_cross_store_gaps",
    "get_sparkline_payload",
    "handle_telegram_send_error",
    "is_amazon_merchant",
    "list_watches",
    "record_snapshot",
    "remove_watch",
    "run_watchlist_ttl_sweep",
]
