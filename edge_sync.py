"""
edge_sync.py — Unified Cloudflare KV/D1 REST + Multi-Hop Audit (Pass 28)
========================================================================
Wraps Cloudflare Workers KV bulk diff-only writes, D1 delta reads, and
multi-hop affiliate redirect/tag verification behind clean testable adapters.

Respects official Free-tier limits (docs/RESEARCH_PASS28_AUTOMATION.md):
  - KV DEAL_ROUTES: diff-only writes via PUT .../bulk, <= 250/day cap, >= 2s/key gap
  - D1 /query: 35s client timeout, logs meta.rows_read, bounded 429 backoff
  - Amazon/shortener probes: treats 503/429/CAPTCHA as soft_error=True (never dead!)
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import threading
import time
import urllib.parse
from typing import Any, Callable, Protocol

from catalog_policy import (
    MetadataStore,
    TAG_IN,
    ensure_amazon_in_tag,
    is_trusted_redirect_url,
    is_valid_kv_key,
    is_valid_route_code,
)
from logger import get_logger

logger = get_logger(__name__)

DEFAULT_MAX_DAILY_KV_WRITES = 250
MIN_KEY_WRITE_GAP_SEC = 2.0
_IST_OFFSET = datetime.timedelta(hours=5, minutes=30)
_KV_WRITE_LOCK = threading.Lock()

_CAPTCHA_MARKERS = (
    "validatecaptcha",
    "robot check",
    "sorry, we just need to make sure",
    "type the characters you see",
    "automated access to amazon data",
)


class EdgeKVAdapter(Protocol):
    def put_bulk(self, entries: list[dict[str, str]]) -> dict[str, Any]: ...


class EdgeD1Adapter(Protocol):
    def query(self, sql: str, params: list[Any], timeout_sec: int = 35) -> dict[str, Any]: ...


class _DbMetadataStore:
    def get(self, key: str, default: str = "") -> str:
        from database import get_metadata
        return str(get_metadata(key, default) or default)

    def set(self, key: str, value: str) -> None:
        from database import set_metadata
        set_metadata(key, str(value))


def _cfg_or_env(key: str, default: str = "") -> str:
    val = os.getenv(key)
    if val is not None and val.strip():
        return val.strip()
    try:
        import config as _cfg
        cval = getattr(_cfg, key, "")
        if cval is not None and str(cval).strip():
            return str(cval).strip()
    except Exception:
        pass
    return default


def _sanitize_secret(text: str, secret: str) -> str:
    out = str(text or "")
    if secret:
        out = out.replace(secret, "***")
    return out[:200]


def _utc_now(now_utc: datetime.datetime | None = None) -> datetime.datetime:
    if now_utc is None:
        return datetime.datetime.now(datetime.timezone.utc)
    if now_utc.tzinfo is None:
        return now_utc.replace(tzinfo=datetime.timezone.utc)
    return now_utc.astimezone(datetime.timezone.utc)


def _today_ist(now_utc: datetime.datetime) -> str:
    return (now_utc + _IST_OFFSET).strftime("%Y-%m-%d")


def _serialize_kv_value(val: Any) -> str:
    if isinstance(val, str):
        return val
    return json.dumps(val, sort_keys=True, separators=(",", ":"))


def _hash_value(val_str: str) -> str:
    return hashlib.sha256(val_str.encode("utf-8")).hexdigest()[:24]


class _CloudflareKVRestAdapter:
    def __init__(self, account_id: str, namespace_id: str, api_token: str) -> None:
        self.account_id = account_id
        self.namespace_id = namespace_id
        self.api_token = api_token

    def put_bulk(self, entries: list[dict[str, str]]) -> dict[str, Any]:
        import requests

        url = (
            f"https://api.cloudflare.com/client/v4/accounts/"
            f"{urllib.parse.quote(self.account_id, safe='')}/storage/kv/namespaces/"
            f"{urllib.parse.quote(self.namespace_id, safe='')}/bulk"
        )
        try:
            resp = requests.put(
                url,
                headers={
                    "Authorization": f"Bearer {self.api_token}",
                    "Content-Type": "application/json",
                },
                json=entries,
                timeout=15,
            )
            if 200 <= resp.status_code < 300:
                return {"ok": True, "status_code": resp.status_code, "count": len(entries)}
            return {
                "ok": False,
                "status_code": resp.status_code,
                "reason": f"cf_http_{resp.status_code}",
            }
        except Exception as exc:
            return {
                "ok": False,
                "reason": "request_failed",
                "error": _sanitize_secret(str(exc), self.api_token),
            }


class _CloudflareD1RestAdapter:
    def __init__(self, account_id: str, database_id: str, api_token: str) -> None:
        self.account_id = account_id
        self.database_id = database_id
        self.api_token = api_token

    def query(self, sql: str, params: list[Any], timeout_sec: int = 35) -> dict[str, Any]:
        import requests

        url = (
            f"https://api.cloudflare.com/client/v4/accounts/"
            f"{urllib.parse.quote(self.account_id, safe='')}/d1/database/"
            f"{urllib.parse.quote(self.database_id, safe='')}/query"
        )
        timeout = max(5, min(int(timeout_sec or 35), 45))
        headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
        }
        payload = {"sql": sql, "params": list(params or [])}

        for attempt in range(2):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
            except Exception as exc:
                return {
                    "ok": False,
                    "reason": "request_failed",
                    "error": _sanitize_secret(str(exc), self.api_token),
                }

            if resp.status_code == 429 and attempt == 0:
                retry_hdr = resp.headers.get("Retry-After", "2")
                try:
                    wait_sec = max(1.0, min(float(retry_hdr), 5.0))
                except (TypeError, ValueError):
                    wait_sec = 2.0
                time.sleep(wait_sec)
                continue

            if resp.status_code == 429:
                return {"ok": False, "reason": "d1_rate_limited", "status_code": 429}
            if not (200 <= resp.status_code < 300):
                return {"ok": False, "reason": f"d1_http_{resp.status_code}", "status_code": resp.status_code}

            try:
                body = resp.json() or {}
            except Exception:
                return {"ok": False, "reason": "invalid_json"}

            if body.get("success") is False:
                return {"ok": False, "reason": "d1_query_error"}
            return {"ok": True, "body": body}

        return {"ok": False, "reason": "d1_rate_limited"}


def _default_kv_adapter() -> EdgeKVAdapter | None:
    acct = _cfg_or_env("CF_ACCOUNT_ID")
    ns = _cfg_or_env("CF_KV_NAMESPACE_ID")
    tok = _cfg_or_env("CF_API_TOKEN")
    if acct and ns and tok:
        return _CloudflareKVRestAdapter(acct, ns, tok)
    return None


def _default_d1_adapter() -> EdgeD1Adapter | None:
    acct = _cfg_or_env("CF_ACCOUNT_ID")
    db_id = _cfg_or_env("CF_D1_DATABASE_ID")
    tok = _cfg_or_env("CF_API_TOKEN")
    if acct and db_id and tok:
        return _CloudflareD1RestAdapter(acct, db_id, tok)
    return None


def _normalize_pairs(pairs: dict[str, Any] | list[Any]) -> list[tuple[str, Any]]:
    if isinstance(pairs, dict):
        return [(str(k).strip(), v) for k, v in pairs.items()]
    out: list[tuple[str, Any]] = []
    if isinstance(pairs, list):
        for item in pairs:
            if isinstance(item, dict) and "key" in item:
                out.append((str(item["key"]).strip(), item.get("value")))
            elif isinstance(item, (tuple, list)) and len(item) == 2:
                out.append((str(item[0]).strip(), item[1]))
    return out


def push_kv_diffs(
    pairs: dict[str, Any] | list[Any],
    kv_adapter: EdgeKVAdapter | None = None,
    metadata_store: MetadataStore | None = None,
    max_daily_writes: int = DEFAULT_MAX_DAILY_KV_WRITES,
    min_key_gap_sec: float = MIN_KEY_WRITE_GAP_SEC,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """
    Diff-only KV bulk writer:
      - Hashes each serialized value & skips unchanged entries
      - Enforces <= max_daily_writes per IST day (default 250)
      - Enforces >= min_key_gap_sec between writes to the same key (default 2s)
      - Uses PUT .../bulk via adapter; cleanly skips when CF KV is unconfigured
    """
    adapter = kv_adapter if kv_adapter is not None else _default_kv_adapter()
    if adapter is None:
        return {
            "ok": False,
            "skipped": True,
            "reason": "kv_not_configured",
            "pushed": 0,
            "skipped_unchanged": 0,
            "throttled": 0,
            "capped": 0,
        }

    meta: MetadataStore = metadata_store if metadata_store is not None else _DbMetadataStore()
    now_dt = _utc_now(now_utc)
    now_ts = now_dt.timestamp()
    cap_key = f"kv_writes_{_today_ist(now_dt)}"
    cap_limit = max(0, int(max_daily_writes))

    with _KV_WRITE_LOCK:
        try:
            used_today = int((meta.get(cap_key, "0") or "0").strip() or "0")
        except ValueError:
            used_today = 0

        normalized = _normalize_pairs(pairs)
        to_write: list[dict[str, str]] = []
        meta_updates: list[tuple[str, str]] = []
        skipped_unchanged = 0
        throttled = 0
        capped = 0
        invalid = 0

        # Deduplicate by key (last-write-wins) before quota/gap checks.
        deduped: dict[str, Any] = {}
        for key, raw_val in normalized:
            if not is_valid_kv_key(key):
                invalid += 1
                continue
            if key in deduped:
                del deduped[key]
            deduped[key] = raw_val

        for key, raw_val in deduped.items():
            val_str = _serialize_kv_value(raw_val)
            digest = _hash_value(val_str)
            if str(meta.get(f"kv_hash:{key}", "") or "") == digest:
                skipped_unchanged += 1
                continue

            last_ts_raw = str(meta.get(f"kv_ts:{key}", "") or "").strip()
            if last_ts_raw:
                try:
                    if (now_ts - float(last_ts_raw)) < float(min_key_gap_sec):
                        throttled += 1
                        continue
                except ValueError:
                    pass

            if (used_today + len(to_write)) >= cap_limit:
                capped += 1
                continue

            to_write.append({"key": key, "value": val_str})
            meta_updates.append((key, digest))

        if not to_write:
            if capped > 0:
                reason = "daily_cap_reached"
                ok_val = False
            elif throttled > 0:
                reason = "throttled"
                ok_val = True
            elif invalid > 0:
                reason = "all_invalid"
                ok_val = False
            else:
                reason = "no_changes"
                ok_val = True
            return {
                "ok": ok_val,
                "skipped": True,
                "reason": reason,
                "pushed": 0,
                "skipped_unchanged": skipped_unchanged,
                "throttled": throttled,
                "capped": capped,
                "invalid": invalid,
                "used_today": used_today,
            }

        try:
            from quota_guard import check_quota, record_usage
            q_state = check_quota("cloudflare", "kv_writes", projected=len(to_write), metadata_store=meta, now_utc=now_dt)
            if not q_state.get("allow_critical", True):
                return {
                    "ok": False,
                    "skipped": True,
                    "reason": "quota_hard_stop_95pct",
                    "pushed": 0,
                    "skipped_unchanged": skipped_unchanged,
                    "throttled": throttled,
                    "capped": len(to_write),
                    "invalid": invalid,
                    "used_today": used_today,
                }
        except Exception:
            record_usage = None  # type: ignore[assignment]

        res = adapter.put_bulk(to_write)
        if not res.get("ok"):
            return {
                "ok": False,
                "skipped": False,
                "reason": res.get("reason", "kv_put_failed"),
                "error": res.get("error", ""),
                "pushed": 0,
                "skipped_unchanged": skipped_unchanged,
                "throttled": throttled,
                "capped": capped,
                "invalid": invalid,
                "used_today": used_today,
            }

        for key, digest in meta_updates:
            meta.set(f"kv_hash:{key}", digest)
            meta.set(f"kv_ts:{key}", f"{now_ts:.3f}")
        new_used = used_today + len(to_write)
        meta.set(cap_key, str(new_used))
        if record_usage is not None:
            try:
                record_usage("cloudflare", "kv_writes", amount=float(len(to_write)), metadata_store=meta, now_utc=now_dt)
            except Exception:
                pass

        return {
            "ok": True,
            "skipped": False,
            "pushed": len(to_write),
            "skipped_unchanged": skipped_unchanged,
            "throttled": throttled,
            "capped": capped,
            "invalid": invalid,
            "used_today": new_used,
        }


def push_single_kv_route(
    code: str,
    target_url: str,
    merchant: str = "amazon_in",
    kv_adapter: EdgeKVAdapter | None = None,
    metadata_store: MetadataStore | None = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Validate and push a single /r/<code> route override via diff-only KV bulk writer."""
    clean_code = str(code or "").strip()
    if not is_valid_route_code(clean_code):
        return {"ok": False, "skipped": False, "reason": "invalid_code"}
    clean_url = str(target_url or "").strip()
    if not is_trusted_redirect_url(clean_url):
        return {"ok": False, "skipped": False, "reason": "untrusted_target_url"}
    clean_merchant = str(merchant or "amazon_in").strip().lower()[:32] or "amazon_in"
    return push_kv_diffs(
        {clean_code: {"url": clean_url, "m": clean_merchant}},
        kv_adapter=kv_adapter,
        metadata_store=metadata_store,
        now_utc=now_utc,
    )


def set_partner_state(
    partner: str,
    enabled: bool,
    reason: str = "",
    kv_adapter: EdgeKVAdapter | None = None,
    metadata_store: MetadataStore | None = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Write __partner:<name> circuit-breaker state into CF KV."""
    name = str(partner or "").strip().lower()
    if not name:
        return {"ok": False, "skipped": False, "reason": "invalid_partner"}
    key = f"__partner:{name}"
    if not is_valid_kv_key(key):
        return {"ok": False, "skipped": False, "reason": "invalid_partner_key"}
    payload = {"enabled": bool(enabled), "reason": str(reason or "").strip()[:120]}
    return push_kv_diffs(
        {key: payload},
        kv_adapter=kv_adapter,
        metadata_store=metadata_store,
        now_utc=now_utc,
    )


def set_category_primary_store(
    cat: str,
    store: str,
    kv_adapter: EdgeKVAdapter | None = None,
    metadata_store: MetadataStore | None = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Write __store:<cat> primary store winner metadata into CF KV."""
    clean_cat = str(cat or "").strip().lower()
    clean_store = str(store or "").strip().lower()
    if not clean_cat or not clean_store:
        return {"ok": False, "skipped": False, "reason": "invalid_store_winner"}
    key = f"__store:{clean_cat}"
    if not is_valid_kv_key(key):
        return {"ok": False, "skipped": False, "reason": "invalid_store_key"}
    return push_kv_diffs(
        {key: {"store": clean_store}},
        kv_adapter=kv_adapter,
        metadata_store=metadata_store,
        now_utc=now_utc,
    )


def mirror_verified_pin_to_kv(
    code: str,
    target_url: str,
    merchant: str = "amazon_in",
    kv_adapter: EdgeKVAdapter | None = None,
    metadata_store: MetadataStore | None = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Pre-click mirror a verified Pinterest dp_* link to CF KV with enforced IN tag."""
    clean_merchant = str(merchant or "amazon_in").strip().lower()[:32] or "amazon_in"
    url = ensure_amazon_in_tag(target_url, TAG_IN) if clean_merchant == "amazon_in" else str(target_url or "").strip()
    return push_single_kv_route(
        code=code,
        target_url=url,
        merchant=clean_merchant,
        kv_adapter=kv_adapter,
        metadata_store=metadata_store,
        now_utc=now_utc,
    )


def fetch_d1_delta(
    cursor: str = "",
    d1_adapter: EdgeD1Adapter | None = None,
    timeout_sec: int = 35,
    limit: int = 200,
    cursor_id: int = 0,
) -> dict[str, Any]:
    """
    Fetch incremental edge_events rows from Cloudflare D1 REST API using
    (ts, id) tiebreaker pagination so multiple events in the same second are
    never skipped. Logs meta.rows_read and handles 429 rate-limit responses.
    """
    clean_cursor = str(cursor or "").strip()
    try:
        clean_cursor_id = max(0, int(cursor_id or 0))
    except (TypeError, ValueError):
        clean_cursor_id = 0

    adapter = d1_adapter if d1_adapter is not None else _default_d1_adapter()
    if adapter is None:
        return {
            "ok": False,
            "skipped": True,
            "reason": "d1_not_configured",
            "rows": [],
            "rows_read": 0,
            "duration_ms": 0.0,
            "cursor": clean_cursor,
            "next_cursor_ts": clean_cursor,
            "next_cursor_id": clean_cursor_id,
        }

    lim = max(1, min(int(limit or 200), 1000))
    sql = (
        "SELECT id, ts, event_type, path, query, code, country, visitor_key "
        f"FROM edge_events WHERE (ts > ? OR (ts = ? AND id > ?)) ORDER BY ts ASC, id ASC LIMIT {lim}"
    )
    resp = adapter.query(sql, [clean_cursor, clean_cursor, clean_cursor_id], timeout_sec=timeout_sec)
    if not resp.get("ok"):
        return {
            "ok": False,
            "skipped": False,
            "reason": resp.get("reason", "d1_query_failed"),
            "error": resp.get("error", ""),
            "rows": [],
            "rows_read": 0,
            "duration_ms": 0.0,
            "cursor": clean_cursor,
            "next_cursor_ts": clean_cursor,
            "next_cursor_id": clean_cursor_id,
        }

    body = resp.get("body") or {}
    results = body.get("result") or []
    rows: list[dict[str, Any]] = []
    rows_read = 0
    duration_ms = 0.0
    if isinstance(results, list) and results:
        first = results[0] or {}
        if isinstance(first, dict):
            if isinstance(first.get("results"), list):
                rows = first["results"]
            meta = first.get("meta") or {}
            if isinstance(meta, dict):
                rows_read = int(meta.get("rows_read") or 0)
                duration_ms = float(meta.get("duration") or 0.0)

    logger.info(f"[EdgeSync] D1 delta: rows={len(rows)} rows_read={rows_read} duration_ms={duration_ms:.1f}")
    new_cursor = clean_cursor
    new_cursor_id = clean_cursor_id
    if rows:
        last_row = rows[-1] or {}
        last_ts = str(last_row.get("ts") or "").strip()
        try:
            last_id = int(last_row.get("id") or 0)
        except (TypeError, ValueError):
            last_id = 0
        if last_ts:
            if not new_cursor or last_ts > new_cursor:
                new_cursor = last_ts
                new_cursor_id = last_id
            elif last_ts == new_cursor and last_id > new_cursor_id:
                new_cursor_id = last_id

    return {
        "ok": True,
        "skipped": False,
        "rows": rows,
        "rows_read": rows_read,
        "duration_ms": duration_ms,
        "cursor": new_cursor,
        "next_cursor_ts": new_cursor,
        "next_cursor_id": new_cursor_id,
    }


def _default_http_get(url: str, headers: dict[str, str] | None = None, allow_redirects: bool = False, timeout: int = 8):
    import requests
    return requests.get(url, headers=headers or {}, allow_redirects=allow_redirects, timeout=timeout)


def _has_tag(url: str, expected_tag: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(url)
        qs = urllib.parse.parse_qs(parsed.query)
        tags = [t.strip() for t in qs.get("tag", []) if t.strip()]
        return expected_tag in tags
    except Exception:
        return False


def audit_redirect_hops(
    url: str,
    expected_tag: str = TAG_IN,
    expected_host: str = "",
    max_hops: int = 6,
    http_get: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """
    Follow a redirect chain hop-by-hop (no auto-redirect) to verify health,
    detect redirect loops, confirm expected host/tag, and classify soft errors
    (503/429/CAPTCHA) separately from true dead 404/410 responses.
    """
    getter = http_get if http_get is not None else _default_http_get
    current = str(url or "").strip()
    if not current:
        return {
            "ok": False,
            "dead": True,
            "soft_error": False,
            "reason": "empty_url",
            "hops": [],
            "final_url": "",
            "final_host": "",
            "status_code": 0,
            "tag_present": False,
            "loop_detected": False,
        }

    hops: list[dict[str, Any]] = []
    visited: set[str] = set()
    limit = max(1, min(int(max_hops or 6), 12))
    headers = {"User-Agent": "Mozilla/5.0 (compatible; AnimanoizingAudit/1.0)"}

    for _ in range(limit + 1):
        if current in visited:
            return {
                "ok": False,
                "dead": False,
                "soft_error": False,
                "reason": "redirect_loop",
                "hops": hops,
                "final_url": current,
                "final_host": (urllib.parse.urlsplit(current).hostname or "").lower(),
                "status_code": 0,
                "tag_present": False,
                "loop_detected": True,
            }
        visited.add(current)

        try:
            resp = getter(current, headers=headers, allow_redirects=False, timeout=8)
        except Exception as exc:
            return {
                "ok": False,
                "dead": False,
                "soft_error": True,
                "reason": "request_error",
                "error": str(exc)[:160],
                "hops": hops,
                "final_url": current,
                "final_host": (urllib.parse.urlsplit(current).hostname or "").lower(),
                "status_code": 0,
                "tag_present": False,
                "loop_detected": False,
            }

        status = int(getattr(resp, "status_code", 0) or 0)
        resp_headers = {str(k).lower(): str(v) for k, v in (getattr(resp, "headers", None) or {}).items()}
        loc = resp_headers.get("location", "").strip()
        hops.append({"url": current, "status": status, "location": loc})

        if status in (301, 302, 303, 307, 308):
            if not loc:
                return {
                    "ok": False,
                    "dead": True,
                    "soft_error": False,
                    "reason": "redirect_without_location",
                    "hops": hops,
                    "final_url": current,
                    "final_host": (urllib.parse.urlsplit(current).hostname or "").lower(),
                    "status_code": status,
                    "tag_present": False,
                    "loop_detected": False,
                }
            next_url = urllib.parse.urljoin(current, loc)
            if len(hops) > limit:
                return {
                    "ok": False,
                    "dead": False,
                    "soft_error": False,
                    "reason": "max_hops_exceeded",
                    "hops": hops,
                    "final_url": next_url,
                    "final_host": (urllib.parse.urlsplit(next_url).hostname or "").lower(),
                    "status_code": status,
                    "tag_present": False,
                    "loop_detected": False,
                }
            current = next_url
            continue

        final_host = (urllib.parse.urlsplit(current).hostname or "").lower()
        tag_ok = _has_tag(current, expected_tag) if expected_tag else True

        if status in (404, 410):
            return {
                "ok": False,
                "dead": True,
                "soft_error": False,
                "reason": f"http_{status}",
                "hops": hops,
                "final_url": current,
                "final_host": final_host,
                "status_code": status,
                "tag_present": tag_ok,
                "loop_detected": False,
            }

        if status in (429, 500, 502, 503, 504):
            return {
                "ok": False,
                "dead": False,
                "soft_error": True,
                "reason": f"soft_http_{status}",
                "hops": hops,
                "final_url": current,
                "final_host": final_host,
                "status_code": status,
                "tag_present": tag_ok,
                "loop_detected": False,
            }

        if 200 <= status < 300:
            body_text = str(getattr(resp, "text", "") or "").lower()
            if any(marker in body_text for marker in _CAPTCHA_MARKERS):
                return {
                    "ok": False,
                    "dead": False,
                    "soft_error": True,
                    "reason": "captcha_detected",
                    "hops": hops,
                    "final_url": current,
                    "final_host": final_host,
                    "status_code": status,
                    "tag_present": tag_ok,
                    "loop_detected": False,
                }

            if expected_host:
                exp = expected_host.strip().lower().rstrip(".")
                if not (final_host == exp or final_host.endswith("." + exp)):
                    return {
                        "ok": False,
                        "dead": False,
                        "soft_error": False,
                        "reason": "unexpected_host",
                        "hops": hops,
                        "final_url": current,
                        "final_host": final_host,
                        "status_code": status,
                        "tag_present": tag_ok,
                        "loop_detected": False,
                    }

            is_amazon_in = final_host == "amazon.in" or final_host.endswith(".amazon.in")
            if expected_tag and is_amazon_in and not tag_ok:
                return {
                    "ok": False,
                    "dead": False,
                    "soft_error": False,
                    "reason": "missing_tag",
                    "hops": hops,
                    "final_url": current,
                    "final_host": final_host,
                    "status_code": status,
                    "tag_present": False,
                    "loop_detected": False,
                }

            return {
                "ok": True,
                "dead": False,
                "soft_error": False,
                "reason": "ok",
                "hops": hops,
                "final_url": current,
                "final_host": final_host,
                "status_code": status,
                "tag_present": tag_ok,
                "loop_detected": False,
            }

        return {
            "ok": False,
            "dead": False,
            "soft_error": status >= 400,
            "reason": f"http_{status}",
            "hops": hops,
            "final_url": current,
            "final_host": final_host,
            "status_code": status,
            "tag_present": tag_ok,
            "loop_detected": False,
        }

    return {
        "ok": False,
        "dead": False,
        "soft_error": False,
        "reason": "max_hops_exceeded",
        "hops": hops,
        "final_url": current,
        "final_host": (urllib.parse.urlsplit(current).hostname or "").lower(),
        "status_code": 0,
        "tag_present": False,
        "loop_detected": False,
    }


def _ensure_amazon_us_tag(url: str, tag: str = "animeasthet-20") -> str:
    """Ensure an amazon.com URL carries tag=animeasthet-20 using parsed hostname checks."""
    raw = str(url or "").strip()
    if not raw:
        return raw
    eff_tag = str(tag or "animeasthet-20").strip() or "animeasthet-20"
    try:
        parsed = urllib.parse.urlsplit(raw)
        host = (parsed.hostname or "").lower()
        if not (host == "amazon.com" or host.endswith(".amazon.com")):
            return raw
        params = [(k, v) for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=False) if k.lower() != "tag"]
        params.append(("tag", eff_tag))
        return urllib.parse.urlunsplit((
            parsed.scheme or "https",
            parsed.netloc,
            parsed.path,
            urllib.parse.urlencode(params),
            "",
        ))
    except Exception:
        return raw


def push_geo_kv_route(
    code: str,
    target_url: str,
    region: str = "us",
    merchant: str = "amazon_us",
    kv_adapter: EdgeKVAdapter | None = None,
    metadata_store: MetadataStore | None = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """
    Push a geo-scoped Cloudflare KV override (__geo:<region>:<code>) via push_kv_diffs()
    so it reuses _CloudflareKVRestAdapter, diff dedup, 2s/key throttle, _KV_WRITE_LOCK,
    and the 250/day KV write cap.
    """
    reg = str(region or "").strip().lower()
    if reg not in ("in", "us", "intl"):
        return {"ok": False, "error": f"invalid_region:{reg}"}
    clean_code = str(code or "").strip()
    if not is_valid_route_code(clean_code):
        return {"ok": False, "error": f"invalid_code:{clean_code}"}

    raw_url = str(target_url or "").strip()
    try:
        host = (urllib.parse.urlsplit(raw_url).hostname or "").lower()
    except Exception:
        host = ""
    if host == "amazon.in" or host.endswith(".amazon.in"):
        norm_url = ensure_amazon_in_tag(raw_url, TAG_IN)
    elif host == "amazon.com" or host.endswith(".amazon.com"):
        norm_url = _ensure_amazon_us_tag(raw_url, "animeasthet-20")
    else:
        norm_url = raw_url

    if not is_trusted_redirect_url(norm_url):
        return {"ok": False, "error": "untrusted_redirect_url"}

    geo_key = f"__geo:{reg}:{clean_code}"
    if not is_valid_kv_key(geo_key):
        return {"ok": False, "error": f"invalid_geo_key:{geo_key}"}

    eff_merchant = str(merchant or ("amazon_in" if reg == "in" else "amazon_us")).strip()[:32]
    res = push_kv_diffs(
        {geo_key: {"url": norm_url, "m": eff_merchant}},
        kv_adapter=kv_adapter,
        metadata_store=metadata_store,
        now_utc=now_utc,
    )
    return {
        "ok": bool(res.get("ok")),
        "skipped": bool(res.get("skipped")),
        "key": geo_key,
        "url": norm_url,
        "region": reg,
        "reason": str(res.get("reason") or ""),
        "error": str(res.get("error") or res.get("reason") or ""),
    }
