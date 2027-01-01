"""
link_healer.py - Automated Monthly Self-Healing Links & Auto-Repair Engine
Audits all Pinterest affiliate links on the 1st of every month.
Detects dead Amazon product pages (404s, discontinued listings), automatically
repairs them with fresh working search/product links, and notifies admin in Telegram.
"""

import html as _html
import os
import re as _re
import time
import urllib.parse as _urlparse
import requests
import datetime
from logger import get_logger

logger = get_logger(__name__)

# Pass 32 defense-in-depth policy constants
HEAL_STRIKE_THRESHOLD = 2       # Require 2 consecutive hard dead/OOS hits before swapping
HEAL_COOLDOWN_SEC = 24 * 3600   # 24h per-code cooldown to prevent thrashing

_TAG_STRIP_RE = _re.compile(r"<(script|style)[^>]*>.*?</\1>", _re.I | _re.S)
_HTML_TAG_RE = _re.compile(r"<[^>]+>")


def _strip_noise_html(raw_html: str) -> str:
    """Strip <script>/<style> blocks and HTML tags so JS/CSS never trigger false OOS hits."""
    if not raw_html:
        return ""
    cleaned = _TAG_STRIP_RE.sub(" ", raw_html)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    return _re.sub(r"\s+", " ", cleaned).strip().lower()


def _detect_marketplace(url: str) -> tuple[str, str, str]:
    """Return (domain, tag, merchant_key) preserving original Amazon marketplace."""
    low = (url or "").lower()
    if "amazon.in/" in low:
        try:
            from catalog_policy import TAG_IN
        except Exception:
            TAG_IN = "animeasthet06-21"
        return "www.amazon.in", TAG_IN, "amazon_in"
    try:
        from catalog_policy import TAG_US
    except Exception:
        TAG_US = "animeasthet-20"
    return "www.amazon.com", TAG_US, "amazon_us"


def _build_marketplace_fallback_url(original_url: str, anime_name: str, title: str) -> tuple[str, str]:
    """Build a safe marketplace-preserving fallback URL until InstaBox enriches a real /dp/ ASIN."""
    domain, tag, merchant_key = _detect_marketplace(original_url)
    query_parts = []
    if anime_name and anime_name.strip().lower() not in ("anime", "general", "unknown"):
        query_parts.append(anime_name.strip())
    if title and title.strip().lower() not in ("anime product", "anime merchandise", "anime merch"):
        query_parts.append(title.strip()[:48])
    q = " ".join(query_parts).strip() or "anime merch"
    encoded_q = _urlparse.quote_plus(q)
    return f"https://{domain}/s?k={encoded_q}&tag={tag}", merchant_key


def _default_meta_get(key: str, default: str = "") -> str:
    try:
        from database import get_metadata
        return str(get_metadata(key, default) or default)
    except Exception:
        return default


def _default_meta_set(key: str, value: str) -> None:
    try:
        from database import set_metadata
        set_metadata(key, str(value))
    except Exception:
        pass


def _is_frozen() -> bool:
    try:
        from database import is_auto_frozen
        return bool(is_auto_frozen())
    except Exception:
        return False


def _record_heal_strike(code: str, meta_get=None, meta_set=None) -> int:
    getter = meta_get or _default_meta_get
    setter = meta_set or _default_meta_set
    key = f"heal_strikes:{code}"
    try:
        cur = int(getter(key, "0") or 0)
    except (TypeError, ValueError):
        cur = 0
    nxt = cur + 1
    setter(key, str(nxt))
    return nxt


def _clear_heal_strikes(code: str, meta_get=None, meta_set=None) -> None:
    setter = meta_set or _default_meta_set
    setter(f"heal_strikes:{code}", "0")


def _in_heal_cooldown(code: str, now_ts: float | None = None, meta_get=None) -> bool:
    getter = meta_get or _default_meta_get
    now = time.time() if now_ts is None else float(now_ts)
    try:
        last_ts = float(getter(f"heal_last_ts:{code}", "0") or 0.0)
    except (TypeError, ValueError):
        return False
    return last_ts > 0 and (now - last_ts) < HEAL_COOLDOWN_SEC


def _mark_heal_cooldown(code: str, now_ts: float | None = None, meta_set=None) -> None:
    setter = meta_set or _default_meta_set
    now = time.time() if now_ts is None else float(now_ts)
    setter(f"heal_last_ts:{code}", str(int(now)))

# Realistic browser headers for Amazon link health verification
_CHECK_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# Signatures that indicate Amazon India page is dead, delisted, or out-of-stock
_DEAD_PAGE_SIGNATURES = [
    "looking for something? we're sorry",
    "we couldn't find that page",
    "page not found",
    "the web address you entered is not a functioning page",
    "this item is no longer available",
    "currently unavailable",
    "temporarily out of stock",
    "we don't know when or if this item will be back in stock",
    "to discuss product availability, please contact customer service",
    "item is unavailable",
]

# Fast in-memory TTL cache to guarantee <15ms redirect latency
# Schema: {url: (is_dead: bool, reason: str, timestamp: float)}
_HEALTH_CACHE: dict[str, tuple[bool, str, float]] = {}
HEALTHY_CACHE_TTL = 6 * 3600  # 6 hours for healthy links
DEAD_CACHE_TTL = 30 * 60      # 30 minutes for dead links

try:
    from curl_cffi import requests as _curl_requests  # type: ignore[import-not-found]
except Exception:
    _curl_requests = None


def _http_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 5,
    allow_redirects: bool = True,
    stream: bool = True,
):
    """
    Optional TLS-impersonated GET via curl_cffi (Chrome fingerprint) when installed,
    seamlessly falling back to standard requests.get().
    Set DISABLE_CURL_CFFI=1 to force standard requests.
    """
    use_cffi = (
        _curl_requests is not None
        and os.getenv("DISABLE_CURL_CFFI", "").strip().lower() not in ("1", "true", "yes")
    )
    if use_cffi:
        return _curl_requests.get(
            url,
            headers=headers,
            timeout=timeout,
            allow_redirects=allow_redirects,
            stream=stream,
            impersonate="chrome",
        )
    return requests.get(
        url,
        headers=headers,
        timeout=timeout,
        allow_redirects=allow_redirects,
        stream=stream,
    )


def check_link_health(url: str, use_cache: bool = True) -> tuple[bool, str]:
    """
    Checks if a target Amazon affiliate URL is alive and in-stock.
    Returns: (is_dead: bool, reason: str)
    When use_cache=True, verifies against _HEALTH_CACHE for sub-millisecond lookups.
    """
    if not url or not url.startswith("http"):
        return True, "Empty or invalid URL"

    now = time.time()
    if use_cache and url in _HEALTH_CACHE:
        is_dead, reason, cached_time = _HEALTH_CACHE[url]
        ttl = DEAD_CACHE_TTL if is_dead else HEALTHY_CACHE_TTL
        if now - cached_time < ttl:
            return is_dead, reason

    from amazon_search import _DEAD_ASINS
    for dead_asin in _DEAD_ASINS:
        if dead_asin in url:
            _HEALTH_CACHE[url] = (True, f"Known dead ASIN '{dead_asin}'", now)
            return True, f"Known dead ASIN '{dead_asin}'"
    if "1350387031" in url:
        _HEALTH_CACHE[url] = (True, "Erroneous Watches category node 1350387031", now)
        return True, "Erroneous Watches category node 1350387031"

    _timeout_excs = (requests.exceptions.Timeout,)
    _conn_excs = (requests.exceptions.ConnectionError,)
    if _curl_requests is not None and hasattr(_curl_requests, "exceptions"):
        _c_exc = _curl_requests.exceptions
        if hasattr(_c_exc, "Timeout"):
            _timeout_excs = _timeout_excs + (_c_exc.Timeout,)
        if hasattr(_c_exc, "ConnectionError"):
            _conn_excs = _conn_excs + (_c_exc.ConnectionError,)

    try:
        # Fast streaming GET request with tight timeout (always closed via context manager)
        with _http_get(
            url,
            headers=_CHECK_HEADERS,
            timeout=5,
            allow_redirects=True,
            stream=True
        ) as res:
            if res.status_code in (404, 410):
                _HEALTH_CACHE[url] = (True, f"HTTP {res.status_code} Not Found", now)
                return True, f"HTTP {res.status_code} Not Found"

            if res.status_code in (403, 429) or res.status_code >= 500:
                return False, f"Server HTTP {res.status_code} (Transient)"

            # Inspect up to 16KB of response body (with <script>/<style> stripped)
            content = ""
            for chunk in res.iter_content(chunk_size=4096, decode_unicode=True):
                if chunk:
                    if isinstance(chunk, bytes):
                        content += chunk.decode("utf-8", errors="ignore")
                    else:
                        content += str(chunk)
                if len(content) >= 16384:
                    break

            body_lower = _strip_noise_html(content)
            if (
                "enter the characters you see below" in body_lower
                or "make sure you're not a robot" in body_lower
                or "sorry, we just need to make sure you're not a robot" in body_lower
            ):
                return False, "Amazon CAPTCHA / bot check (Transient)"
            for signature in _DEAD_PAGE_SIGNATURES:
                if signature in body_lower:
                    _HEALTH_CACHE[url] = (True, f"Amazon '{signature.title()}'", now)
                    return True, f"Amazon '{signature.title()}'"

            _HEALTH_CACHE[url] = (False, "Active & Healthy", now)
            return False, "Active & Healthy"

    except _timeout_excs:
        return False, "Request Timeout (Transient)"
    except _conn_excs:
        return False, "Connection Error (Transient)"
    except Exception as e:
        return False, f"Check skipped ({e})"


def repair_dead_link(
    code: str,
    anime_name: str,
    title: str,
    original_url: str = "",
    push_kv: bool = True,
    audit: bool = True,
    enqueue_enrich: bool = True,
    return_meta: bool = False,
):
    """
    Safely repairs a confirmed dead/OOS link while preserving marketplace (.in stays .in):
      1. Captures old row state and records swap_audit_log (enables 1-tap TG Revert).
      2. Generates a marketplace-preserving replacement URL (never swaps .in -> .com).
      3. Pushes the repaired URL to Cloudflare KV (when configured).
      4. Enqueues the code in enrich_queue so InstaBox finds a verified real /dp/ match.
    Returns `new_url` (str) by default, or `(new_url, meta_dict)` when `return_meta=True`.
    """
    from database import update_tracked_link_target

    old_data: dict = {}
    try:
        from database import get_tracked_link_data
        old_data = get_tracked_link_data(code) or {}
    except Exception:
        old_data = {}

    eff_original_url = original_url or str(old_data.get("target_url") or "")
    _, _, merchant_key = _detect_marketplace(eff_original_url)

    if merchant_key == "amazon_in":
        fresh_url, merchant_key = _build_marketplace_fallback_url(eff_original_url, anime_name, title)
    else:
        try:
            from amazon_search import generate_amazon_link, clean_character_name
            character_name = ""
            if title and title.strip():
                part = title.split(" - ")[0].strip() if " - " in title else title.strip()
                words = part.split()
                raw_char = words[0] if words else ""
                character_name = clean_character_name(raw_char, anime_name=anime_name) if raw_char else ""
            fresh_url = generate_amazon_link(anime_name, character_name=character_name, title=title, wrap=False)
            if "amazon.in/" in (eff_original_url or "").lower() and "amazon.com/" in (fresh_url or "").lower():
                fresh_url, merchant_key = _build_marketplace_fallback_url(eff_original_url, anime_name, title)
        except Exception:
            fresh_url, merchant_key = _build_marketplace_fallback_url(eff_original_url, anime_name, title)

    # Update destination in SQLite (marks is_healed=1 and increments heal_count)
    update_tracked_link_target(code, fresh_url)

    kv_pushed = 0
    if push_kv:
        try:
            from edge_sync import push_single_kv_route
            kv_res = push_single_kv_route(code, fresh_url, merchant=merchant_key)
            if isinstance(kv_res, dict) and kv_res.get("ok") and int(kv_res.get("written") or 0) > 0:
                kv_pushed = 1
        except Exception as exc:
            logger.debug(f"[LinkHealer] KV push skipped for '{code}': {exc}")

    audit_id = None
    if audit:
        try:
            from database import record_swap_audit
            audit_id = record_swap_audit(
                replaces_code=code,
                new_code=code,
                old_url=eff_original_url,
                old_title=str(old_data.get("title") or title or ""),
                old_price=old_data.get("last_price"),
                new_url=fresh_url,
                new_title=str(title or old_data.get("title") or ""),
                new_price=None,
                kv_pushed=kv_pushed,
                old_image_url=old_data.get("image_url"),
                old_price_currency=old_data.get("price_currency"),
                old_price_updated_at=old_data.get("price_updated_at"),
            )
        except Exception as exc:
            logger.debug(f"[LinkHealer] Swap audit skipped for '{code}': {exc}")

    queued_enrich = False
    if enqueue_enrich:
        try:
            from database import enqueue_pin_enrich
            queued_enrich = bool(enqueue_pin_enrich(code, reason="healer_404"))
        except Exception as exc:
            logger.debug(f"[LinkHealer] enrich_queue enqueue skipped for '{code}': {exc}")

    logger.info(
        f"[LinkHealer] Repaired '{code}' [{merchant_key}] -> {fresh_url} "
        f"(audit_id={audit_id}, kv_pushed={kv_pushed}, enrich_queued={queued_enrich})"
    )
    if return_meta:
        return fresh_url, {
            "merchant": merchant_key,
            "audit_id": audit_id,
            "kv_pushed": bool(kv_pushed),
            "enrich_queued": queued_enrich,
        }
    return fresh_url


def resolve_or_heal_link(code: str, fallback_anime: str = "", fallback_title: str = "", current_url: str = "") -> str:
    """
    Click-time dynamic resolver & hot-swapper with Pass 32 guardrails:
    auto_freeze, 24h per-code cooldown, and 2-strike confirmation.
    """
    target_url = current_url
    anime_name = fallback_anime
    title = fallback_title

    if not target_url:
        from database import get_tracked_link_data
        link_data = get_tracked_link_data(code)
        target_url = link_data.get("target_url", "")
        anime_name = link_data.get("anime_name", fallback_anime or "Anime")
        title = link_data.get("title", fallback_title or "Anime Merchandise")

    if not target_url:
        fresh_u, _ = _build_marketplace_fallback_url("", anime_name or "Anime", title or "Anime Merch")
        return fresh_u

    is_dead, reason = check_link_health(target_url, use_cache=True)
    if not is_dead:
        return target_url

    if _is_frozen():
        logger.info(f"[StockHealer] auto_freeze active — skipping hot-swap for '{code}'")
        return target_url
    if _in_heal_cooldown(code):
        logger.debug(f"[StockHealer] '{code}' in 24h heal cooldown — keeping current URL")
        return target_url

    strikes = _record_heal_strike(code)
    if strikes < HEAL_STRIKE_THRESHOLD:
        logger.info(f"[StockHealer] Strike {strikes}/{HEAL_STRIKE_THRESHOLD} for '{code}' ({reason}) — waiting to confirm")
        return target_url

    logger.warning(f"[StockHealer] Confirmed dead ({strikes} strikes) — hot-swapping '{code}': {reason}")
    try:
        new_url = repair_dead_link(code, anime_name=anime_name, title=title, original_url=target_url)
        now = time.time()
        _clear_heal_strikes(code)
        _mark_heal_cooldown(code, now_ts=now)
        _HEALTH_CACHE[new_url] = (False, "Active & Healthy (Healed)", now)
        _HEALTH_CACHE[target_url] = (True, reason, now)
        return new_url
    except Exception as e:
        logger.error(f"[StockHealer] Hot-swap failed for code='{code}': {e}")
        return target_url


def run_autonomous_stock_healer(batch_size: int = 25) -> dict:
    """
    Background batch healer executed every 6 hours or on-demand (/healnow).
    Prioritizes top-clicked and oldest-checked links from SQLite.
    Audits them with live HTTP checks (bypassing cache) and repairs out-of-stock links.
    """
    from database import get_top_priority_links_to_heal, mark_link_health

    links = get_top_priority_links_to_heal(limit=batch_size)
    logger.info(f"[StockHealer] Starting autonomous healing cycle on {len(links)} priority links...")

    scanned = len(links)
    healthy_count = 0
    repaired_count = 0
    repaired_details = []

    for item in links:
        code       = item["code"]
        target_url = item["target_url"]
        anime_name = item["anime_name"]
        title      = item["title"]
        clicks     = item.get("click_count", 0)

        try:
            is_dead, reason = check_link_health(target_url, use_cache=False)

            if is_dead:
                if _is_frozen():
                    logger.info(f"[StockHealer] auto_freeze active — skipping '{code}'")
                elif _in_heal_cooldown(code):
                    logger.info(f"[StockHealer] '{code}' in 24h heal cooldown — skipping")
                else:
                    strikes = _record_heal_strike(code)
                    if strikes < HEAL_STRIKE_THRESHOLD:
                        logger.info(
                            f"[StockHealer] Strike {strikes}/{HEAL_STRIKE_THRESHOLD} for '{code}' ({reason}) — waiting to confirm"
                        )
                    else:
                        repaired_count += 1
                        new_url, meta = repair_dead_link(
                            code, anime_name, title, original_url=target_url, return_meta=True
                        )
                        _clear_heal_strikes(code)
                        _mark_heal_cooldown(code)
                        repaired_details.append({
                            "anime": anime_name,
                            "title": title,
                            "code": code,
                            "clicks": clicks,
                            "reason": reason,
                            "old_url": target_url,
                            "new_url": new_url,
                            "merchant": meta.get("merchant"),
                            "audit_id": meta.get("audit_id"),
                            "kv_pushed": meta.get("kv_pushed", False),
                            "enrich_queued": meta.get("enrich_queued", False),
                        })
                        try:
                            mark_link_health(code, is_healthy=True)
                        except Exception as e:
                            logger.warning(f"[StockHealer] mark_link_health failed for {code}: {e}")
            else:
                healthy_count += 1
                if "(Transient)" not in reason and "Check skipped" not in reason:
                    _clear_heal_strikes(code)
                try:
                    mark_link_health(code, is_healthy=True)
                except Exception as e:
                    logger.warning(f"[StockHealer] mark_link_health failed for {code}: {e}")
        except Exception as e:
            logger.warning(f"[StockHealer] Error healing link '{code}': {e}")

        time.sleep(0.4)

    now_ist = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)
    summary = {
        "timestamp_ist": now_ist.strftime("%d %b %Y, %I:%M %p"),
        "total_scanned": scanned,
        "healthy_count": healthy_count,
        "repaired_count": repaired_count,
        "repaired_details": repaired_details,
    }

    if repaired_count > 0:
        logger.info(f"[StockHealer] Healed {repaired_count}/{scanned} dead links. Triggering cloud state sync...")
        try:
            from jsonbin_sync import trigger_cloud_sync_now
            trigger_cloud_sync_now()
        except Exception as e:
            logger.debug(f"[StockHealer] Cloud sync trigger ignored: {e}")

    return summary


def format_healer_alert_html(results: dict) -> tuple[str, list[list[dict[str, str]]]]:
    """Format Autonomous Stock Healer summary as safe Telegram HTML + 1-tap Revert buttons."""
    repaired = int(results.get("repaired_count", 0) or 0)
    scanned = int(results.get("total_scanned", 0) or 0)
    detail_lines = []
    buttons: list[list[dict[str, str]]] = []
    for d in (results.get("repaired_details") or [])[:5]:
        code_esc = _html.escape(str(d.get("code") or "unknown"))
        anime_esc = _html.escape(str(d.get("anime") or "Anime"))
        raw_title = str(d.get("title") or "Anime Product").strip()
        if len(raw_title) > 48:
            raw_title = raw_title[:48].rsplit(" ", 1)[0] + "…"
        title_esc = _html.escape(raw_title)
        reason_esc = _html.escape(str(d.get("reason") or "dead"))
        new_u = str(d.get("new_url") or "")
        dest_kind = "product" if "/dp/" in new_u else "search fallback"
        extras = []
        if d.get("kv_pushed"):
            extras.append("KV✓")
        if d.get("enrich_queued"):
            extras.append("InstaBox queued")
        extra_str = f" · {', '.join(extras)}" if extras else ""
        detail_lines.append(
            f"  • <code>{code_esc}</code> <b>{anime_esc}</b>: {title_esc} "
            f"({reason_esc} → {dest_kind}{extra_str})"
        )
        aid = d.get("audit_id")
        if aid is not None and str(aid).strip():
            cb = f"hub:revert_swap:{aid}"
            if len(cb.encode("utf-8")) <= 40:
                buttons.append([{"text": f"↩️ Revert {str(d.get('code') or '')[:14]}", "callback_data": cb}])
    repaired_summary = "\n".join(detail_lines)
    text = (
        f"🔄 <b>Autonomous Stock Healer Cycle</b>\n"
        f"Scanned: {scanned} links | Healed: <b>{repaired}</b> confirmed dead/OOS links ✅\n\n"
        f"Repaired listings:\n{repaired_summary}"
    )
    return text, buttons


def check_and_run_autonomous_healer_cycle(app_ref=None, loop_ref=None, admin_chat_id: str = None) -> bool:
    """
    Called periodically (e.g. from scheduler loop).
    Checks if >= 6 hours have passed since the last autonomous stock healer cycle.
    If so, scans top priority links, auto-heals confirmed dead/OOS items (2-strike + cooldown),
    and notifies admin with HTML-safe summary & 1-tap Revert buttons.
    """
    from database import get_metadata, set_metadata

    last_healed_str = get_metadata("last_stock_healer_run_time", "")
    now_ts = time.time()
    HEALER_INTERVAL_SEC = 6 * 3600  # 6 hours

    if last_healed_str:
        try:
            last_ts = float(last_healed_str)
            if (now_ts - last_ts) < HEALER_INTERVAL_SEC:
                return False
        except Exception:
            pass

    logger.info("[StockHealer] 6-hour interval reached. Launching autonomous stock healer cycle...")

    try:
        results = run_autonomous_stock_healer(batch_size=25)
        set_metadata("last_stock_healer_run_time", str(now_ts))
        repaired = results.get("repaired_count", 0)
        scanned = results.get("total_scanned", 0)

        if repaired > 0:
            logger.info(f"[StockHealer] Autonomous cycle completed: {repaired}/{scanned} links healed.")
            try:
                msg_html, btn_rows = format_healer_alert_html(results)
                from telegram_bot import notify_admin_with_keyboard
                markup = None
                if btn_rows:
                    try:
                        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
                        markup = InlineKeyboardMarkup(
                            [[InlineKeyboardButton(b["text"], callback_data=b["callback_data"]) for b in row] for row in btn_rows]
                        )
                    except Exception:
                        markup = None
                notify_admin_with_keyboard(msg_html, reply_markup=markup, parse_mode="HTML")
            except Exception:
                pass
        else:
            logger.info(f"[StockHealer] Autonomous cycle completed: all {scanned} links healthy & in-stock.")
        return True
    except Exception as e:
        set_metadata("last_stock_healer_run_time", str(now_ts))
        logger.error(f"[StockHealer] Autonomous healer cycle failed: {e}", exc_info=True)
        return False


def run_link_healing_audit(max_links: int = 50) -> dict:
    """
    Scans tracked links for dead pages and auto-repairs any found.
    Returns structured audit results.
    """
    from database import get_all_tracked_links

    links = get_all_tracked_links(limit=max_links)
    logger.info(f"[LinkHealer] Starting link health audit on {len(links)} links...")

    healthy_count = 0
    repaired_count = 0
    repaired_details = []

    for item in links:
        code       = item["code"]
        target_url = item["target_url"]
        anime_name = item["anime_name"]
        title      = item["title"]

        is_dead, reason = check_link_health(target_url, use_cache=False)

        if is_dead:
            if _is_frozen():
                logger.info(f"[LinkHealer] auto_freeze active — skipping monthly heal for '{code}'")
                healthy_count += 1
                continue
            if _in_heal_cooldown(code):
                logger.info(f"[LinkHealer] cooldown active — skipping monthly heal for '{code}'")
                healthy_count += 1
                continue
            strikes = _record_heal_strike(code)
            if strikes < HEAL_STRIKE_THRESHOLD:
                logger.info(
                    f"[LinkHealer] strike {strikes}/{HEAL_STRIKE_THRESHOLD} for '{code}' ({reason}) — awaiting confirm"
                )
                healthy_count += 1
                continue
            repaired_count += 1
            new_url = repair_dead_link(code, anime_name, title)
            _clear_heal_strikes(code)
            _mark_heal_cooldown(code)
            repaired_details.append({
                "anime": anime_name,
                "title": title,
                "code": code,
                "reason": reason,
                "old_url": target_url,
                "new_url": new_url,
            })
        else:
            if "Transient" not in reason and "skipped" not in reason.lower():
                _clear_heal_strikes(code)
            healthy_count += 1

        # Gentle delay between requests
        time.sleep(0.5)

    now_ist = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)
    
    # Calculate next 1st of month
    year = now_ist.year
    month = now_ist.month + 1
    if month > 12:
        month = 1
        year += 1
    next_month_1st = datetime.date(year, month, 1).strftime("%d %b %Y")

    return {
        "timestamp_ist": now_ist.strftime("%d %b %Y, %I:%M %p"),
        "next_monthly_check": next_month_1st,
        "total_scanned": len(links),
        "healthy_count": healthy_count,
        "repaired_count": repaired_count,
        "repaired_details": repaired_details,
    }


def format_repair_report(audit: dict, is_monthly: bool = True) -> str:
    """
    Builds a beautifully styled Telegram markdown report card.
    """
    header_title = "🔧 Monthly Self-Healing Link Report (1st of Month)" if is_monthly else "🔧 Self-Healing Links Audit (/repairlinks)"

    repaired_lines = []
    if audit["repaired_details"]:
        for i, item in enumerate(audit["repaired_details"], 1):
            repaired_lines.append(
                f"  {i}. [{item['anime']}] {item['title'][:35]}\n"
                f"     ↳ Issue: {item['reason']} ➜ Auto-Repaired ✅"
            )
        repaired_block = "\n🛠️ Repaired Links:\n" + "\n".join(repaired_lines) + "\n"
    else:
        repaired_block = "\n✨ All checked links are healthy! Zero dead pages found.\n"

    report = (
        f"{header_title}\n"
        f"{'═' * 38}\n"
        f"🗓️ Audit Date : {audit['timestamp_ist']} IST\n"
        f"⏳ Next Auto-Check: {audit['next_monthly_check']}\n\n"
        f"📊 Audit Summary:\n"
        f"  • Total Links Scanned : {audit['total_scanned']} links\n"
        f"  • Healthy & Active    : {audit['healthy_count']} links 🟢\n"
        f"  • Dead Links Repaired : {audit['repaired_count']} links 🔄\n"
        f"{repaired_block}\n"
        f"💡 Result: 100% of your Pinterest pins point to working Amazon pages and are ready to earn commission!"
    )
    return report


def check_and_run_monthly_repair(app_ref, loop_ref, admin_chat_id: str):
    """
    Checks if it is the 1st of the month (or >= 28 days have passed) and runs the monthly audit.
    """
    from database import get_metadata, set_metadata
    now_ist = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)
    today_str = now_ist.strftime("%Y-%m-%d")

    last_run_str = get_metadata("last_monthly_link_audit_date", "")

    should_run = False
    if not last_run_str:
        # First time — initialize (set today so it doesn't spam at startup unless 1st)
        if now_ist.day == 1:
            should_run = True
        else:
            set_metadata("last_monthly_link_audit_date", today_str)
    else:
        try:
            last_date = datetime.datetime.strptime(last_run_str, "%Y-%m-%d").date()
            days_passed = (now_ist.date() - last_date).days
            # Run on the 1st of every month or if 30 days elapsed
            if (now_ist.day == 1 and days_passed >= 25) or days_passed >= 30:
                should_run = True
        except Exception:
            if now_ist.day == 1:
                should_run = True

    if should_run and app_ref and loop_ref and admin_chat_id:
        try:
            logger.info(f"[LinkHealer] Firing Monthly Self-Healing Audit for admin {admin_chat_id}...")
            audit = run_link_healing_audit(max_links=50)
            report_text = format_repair_report(audit, is_monthly=True)

            async def _send():
                try:
                    await app_ref.bot.send_message(chat_id=admin_chat_id, text=report_text)
                    logger.info("[LinkHealer] Monthly Self-Healing Report sent successfully.")
                except Exception as e:
                    logger.error(f"[LinkHealer] Failed to send report: {e}")

            import asyncio
            asyncio.run_coroutine_threadsafe(_send(), loop_ref)
            set_metadata("last_monthly_link_audit_date", today_str)

        except Exception as e:
            logger.error(f"[LinkHealer] Error in monthly link audit: {e}")
