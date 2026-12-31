import os
import re
import time
import threading
import datetime
import html as _html
import urllib.parse
from email.utils import parsedate_to_datetime
import requests
from config import PINTEREST_ACCESS_TOKEN, PINTEREST_BOARD_ID, DRY_RUN, MAKE_WEBHOOK_URL
from image_host import upload_image_to_host
from logger import get_logger
from database import is_file_uploaded, mark_file_uploaded
from amazon_search import preflight_validate_destination, is_direct_product_link

logger = get_logger(__name__)

# ── Token-free verification via public profile RSS feed ──────────────────────
# Make.com replies "Accepted" the moment it RECEIVES the webhook — even if the
# scenario is paused/erroring and the pin never reaches Pinterest. Without a
# Pinterest API token we verify through the public RSS feed instead.
# Check schedule (minutes after submission). RSS can lag, so poll up to 90 min.
_RSS_CHECK_SCHEDULE_MIN = [3, 10, 25, 45, 90]


def _pinterest_rss_url() -> str:
    try:
        from config import PINTEREST_PROFILE_URL
    except Exception:
        PINTEREST_PROFILE_URL = ""
    m = re.search(r"pinterest\.[a-z.]+/([^/?#]+)", PINTEREST_PROFILE_URL or "")
    user = os.getenv("PINTEREST_USERNAME") or (m.group(1) if m else "")
    return f"https://www.pinterest.com/{user}/feed.rss" if user else ""


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def find_pin_in_rss(needles: list[str], since_utc: datetime.datetime) -> str:
    """Return the pin URL if a pin created after `since_utc` matches any needle."""
    feed = _pinterest_rss_url()
    if not feed:
        return ""
    res = requests.get(feed, timeout=20, headers={"User-Agent": "Mozilla/5.0",
                                                   "Cache-Control": "no-cache"})
    if res.status_code != 200:
        logger.warning(f"[PinVerify-RSS] Feed HTTP {res.status_code}")
        return ""
    keys = [_norm(n)[:40] for n in needles if n and len(_norm(n)) >= 12]
    for item in re.findall(r"<item>(.*?)</item>", res.text, flags=re.S):
        link_m = re.search(r"<link>(.*?)</link>", item, flags=re.S)
        date_m = re.search(r"<pubDate>(.*?)</pubDate>", item, flags=re.S)
        try:
            pub_dt = parsedate_to_datetime(date_m.group(1).strip()) if date_m else None
            if pub_dt is not None:
                pub = pub_dt.astimezone(datetime.timezone.utc).replace(tzinfo=None) if pub_dt.tzinfo else pub_dt
            else:
                pub = None
        except Exception:
            pub = None
        if pub and pub < since_utc - datetime.timedelta(minutes=5):
            continue  # older pin — never match pins created before this upload
        text = _norm(_html.unescape(item))
        if any(k in text for k in keys):
            return link_m.group(1).strip() if link_m else feed
    return ""


def verify_pin_via_rss_async(title: str, anime_name: str = "", description: str = ""):
    """Background check: alert the admin with the TRUE Pinterest status."""
    if not _pinterest_rss_url():
        return
    since = datetime.datetime.utcnow()
    needles = [title, anime_name, description[:80]]

    def _worker():
        waited = 0
        for mins in _RSS_CHECK_SCHEDULE_MIN:
            time.sleep((mins - waited) * 60)
            waited = mins
            try:
                url = find_pin_in_rss(needles, since)
            except Exception as e:
                logger.warning(f"[PinVerify-RSS] Check failed: {e}")
                url = ""
            if url:
                logger.info(f"[PinVerify-RSS] ✅ Pin VERIFIED on Pinterest after ~{mins}m: {url}")
                try:
                    from telegram_bot import notify_admin
                    notify_admin(f"✅ *Pin verified on Pinterest*\n{title[:80]}\n{url}")
                except Exception:
                    pass
                return
            logger.info(f"[PinVerify-RSS] Pin not on profile yet (~{mins}m): '{title[:60]}'")
        logger.error(f"[PinVerify-RSS] ❌ Pin NEVER appeared on Pinterest: '{title}'")
        try:
            import runtime_config as _rc
            provider = _rc.get_webhook_provider_name()
            fix_hint = (
                "📋 *Fix:* ifttt.ai → My Applets → *pinterest_pin* → Activity.\n"
                "• Check if the applet is *Connected* and Pinterest is linked.\n"
                "• Free plan limit: 1,000 credits/month (~25 pins/mo)."
                if provider == "IFTTT"
                else (
                    "📋 *Fix:* make.com → your Pinterest scenario → *History*.\n"
                    "• Scenario *Inactive*? Toggle ON.\n"
                    "• Red error on Pinterest module? Reconnect the Pinterest connection.\n"
                    "• Out of operations? Check Organization → Usage."
                )
            )
            from telegram_bot import notify_admin
            notify_admin(
                "🚨 *Pin NOT on Pinterest*\n\n"
                f"*{title[:80]}*\n"
                f"{provider} accepted it, but it is still missing from your profile after "
                f"{_RSS_CHECK_SCHEDULE_MIN[-1]} min.\n\n"
                f"{fix_hint}"
            )
        except Exception:
            pass

    threading.Thread(target=_worker, name="PinVerifyRSS", daemon=True).start()


def _make_response_confirms_pin(res) -> bool:
    """True only if the Make scenario returned a real Pinterest pin id/url
    (requires a 'Webhook response' module after 'Create a Pin').
    The default Make reply is plain 'Accepted', which proves nothing."""
    body = (res.text or "").strip()
    if not body or body.lower() == "accepted":
        return False
    try:
        data = res.json()
        if isinstance(data, dict):
            pid = str(data.get("pin_id") or data.get("id") or "")
            if pid.isdigit() or "pinterest." in str(data.get("url", "")):
                return True
    except Exception:
        pass
    return bool(re.search(r"pinterest\.[a-z.]+/pin/\d+", body))

# ── Pin verification after Make.com webhook ───────────────────────────────────
# How long (seconds) to wait after Make.com accepts before checking Pinterest.
# Make.com typically takes 5-20 s to forward and Pinterest to process.
_VERIFY_WAIT_SECS = 20
_VERIFY_RETRIES   = 5   # poll attempts after initial wait
_VERIFY_INTERVAL  = 10  # seconds between polling attempts

# Duplicate uploads are now tracked in SQLite (see database.py)
# Persistent across restarts — duplicates are prevented even after a crash.

# Module-level board ID cache so we only fetch once per session
_resolved_board_id: str = ""

# ── Webhook health tracking (keyed by provider name) ──────────────────────────
# Counts consecutive webhook failures per provider across posting slots.
# Resets to 0 on any success. Triggers a Telegram admin alert after >= 1 failure so
# the user knows to reactivate the scenario/applet — before a full day is missed.
_webhook_consecutive_failures: dict[str, int] = {}
_webhook_alert_sent: dict[str, bool] = {}  # Only send one alert per "down" period per provider


def check_make_health() -> bool:
    """Probe the Make.com webhook — uses GET so nothing gets queued.

    Make.com webhooks return 405 Method Not Allowed for GET requests on
    active scenarios (without queuing anything), and 400 for inactive ones.

    *** ROOT CAUSE FIX ***
    Previously we sent POST {"_health_check": True}. When the scenario was
    inactive that POST got queued. On reactivation Make.com processed it
    through Pinterest "Create a Pin" -> BundleValidationError (missing
    image_url / url) -> auto-deactivation again -> endless loop.

    Using GET avoids all queuing: Make.com rejects it at the HTTP layer before
    any module runs.

    Returns True if the webhook is healthy (active), False otherwise.
    Sends a Telegram admin alert if unhealthy.
    Called periodically by the scheduler (every 6 h) so problems surface
    BEFORE a posting slot is missed.
    """
    import runtime_config as _rc
    webhook_url = _rc.get_effective_webhook_url()
    if not webhook_url:
        return True  # Not using webhook — nothing to check
    provider = _rc.get_webhook_provider_name(webhook_url)
    if _rc.is_ifttt_webhook(webhook_url):
        # IFTTT maker webhooks actually EXECUTE on HTTP GET!
        # Never GET-probe IFTTT or it will fire blank pins and drain free credits.
        logger.debug("[IFTTT] Skipping GET health probe (maker.ifttt.com triggers on GET).")
        return True
    try:
        # GET -> Make.com returns 405 (active) without queuing anything.
        # 400 means inactive / queue full.
        res = requests.get(webhook_url, timeout=10)
        is_healthy = res.status_code in (200, 201, 204, 405)
        if is_healthy:
            if _webhook_alert_sent.get(provider, False):
                # Recovered — send a "back online" notification
                try:
                    from telegram_bot import notify_admin
                    notify_admin(f"✅ *{provider} Webhook Recovered*\n\nThe webhook is active again and accepting pins.")
                except Exception:
                    pass
            _webhook_alert_sent[provider] = False
            logger.info(f"[{provider}] Health check ✅ — webhook is active (HTTP {res.status_code}).")
            return True
        else:
            logger.warning(
                f"[{provider}] Health check ❌ — HTTP {res.status_code}: {res.text[:80]}. "
                f"Webhook scenario/applet may be INACTIVE."
            )
            if not _webhook_alert_sent.get(provider, False):
                _webhook_alert_sent[provider] = True
                try:
                    from telegram_bot import notify_admin
                    notify_admin(
                        f"🚨 *{provider} Scenario is DOWN*\n\n"
                        f"Health check failed: HTTP {res.status_code} — scenario is likely *Inactive*.\n\n"
                        "📋 *Fix now (30 seconds):*\n"
                        "1. Open [make.com](https://make.com)\n"
                        "2. Click your *Integration Webhooks, Pinterest* scenario\n"
                        "3. Toggle the switch to *Active*\n"
                        "4. Click *Delete old data* when prompted\n\n"
                        "⚠️ Pins are currently NOT posting until you fix this."
                    )
                except Exception:
                    pass
            return False
    except Exception as e:
        logger.warning(f"[{provider}] Health check failed with exception: {e}")
        return False

def get_board_id_dynamically(headers):
    """Fetches the board ID dynamically using the API if the user didn't provide it"""
    try:
        url = "https://api.pinterest.com/v5/boards"
        res = requests.get(url, headers=headers, timeout=15)
        if res.status_code == 200:
            boards = res.json().get('items', [])
            for b in boards:
                # Prefer anime-themed board; fall back to first board
                if "anime" in b.get('name', '').lower() or not PINTEREST_BOARD_ID:
                    return b.get('id')
            if boards:
                return boards[0].get('id')  # Fallback to first board
    except Exception as e:
        logger.error(f"Failed to fetch board ID: {e}")
    return PINTEREST_BOARD_ID


def _resolve_board_id(board_id_override: str = "") -> str:
    """
    Resolves the Pinterest board ID to use for a pin.
    Priority order:
      1. Caller-supplied board_id_override (from board_router)
      2. PINTEREST_BOARD_ID from .env
      3. Dynamically fetched via Pinterest API (cached for the session)
    Logs clearly which source was used.
    """
    global _resolved_board_id

    # 1. Caller override (from genre board router)
    if board_id_override and board_id_override.strip().isdigit():
        logger.info(f"[Pinterest] Using genre-routed board_id: {board_id_override}")
        return board_id_override.strip()

    # 2. .env PINTEREST_BOARD_ID
    if PINTEREST_BOARD_ID and PINTEREST_BOARD_ID.strip().isdigit():
        logger.info(f"[Pinterest] Using PINTEREST_BOARD_ID from .env: {PINTEREST_BOARD_ID}")
        return PINTEREST_BOARD_ID.strip()

    # 3. Already fetched this session
    if _resolved_board_id:
        logger.info(f"[Pinterest] Using cached dynamically-fetched board_id: {_resolved_board_id}")
        return _resolved_board_id

    # 4. Fetch dynamically via Pinterest API only if token is provided
    if PINTEREST_ACCESS_TOKEN and PINTEREST_ACCESS_TOKEN.strip():
        headers = {
            "Authorization": f"Bearer {PINTEREST_ACCESS_TOKEN}",
            "Content-Type": "application/json",
        }
        fetched = get_board_id_dynamically(headers)
        if fetched:
            _resolved_board_id = str(fetched)
            logger.info(f"[Pinterest] Auto-fetched board_id from API: {_resolved_board_id} (cached for session)")
            return _resolved_board_id

    if MAKE_WEBHOOK_URL:
        logger.info("[Pinterest] Using Make.com scenario default board.")
    else:
        logger.warning(
            "[Pinterest] PINTEREST_BOARD_ID is empty. "
            "Set PINTEREST_BOARD_ID in .env to specify a board."
        )
    return ""

def _verify_public_image_url(url: str, timeout: int = 15) -> bool:
    """
    Pre-flight check: Pinterest/Make can only fetch images that are publicly
    reachable. A Cloudinary/Catbox URL that 404s/blocks HEAD requests produces
    exactly the reported symptom: Telegram says 'Live' but nothing (or a blank)
    appears on the Pinterest Created tab.
    Returns True if the URL looks fetchable, False otherwise.
    """
    if not url or not url.startswith("https://"):
        logger.error(f"[Pinterest] Refusing to send non-HTTPS image_url to Make: {url!r}")
        return False
    # Try HEAD first (cheap), fall back to ranged GET (some hosts block HEAD).
    try:
        head = requests.head(url, timeout=timeout, allow_redirects=True)
        ctype = (head.headers.get("Content-Type", "") or "").lower()
        if head.status_code == 200 and ("image" in ctype or "octet" in ctype or ctype == ""):
            return True
        logger.warning(
            f"[Pinterest] image_url HEAD check: {head.status_code} "
            f"ctype={ctype or '?'} url={url[:100]} — trying ranged GET"
        )
    except Exception as e:
        logger.warning(f"[Pinterest] image_url HEAD check failed ({e}) — trying ranged GET")
    try:
        g = requests.get(url, timeout=timeout, stream=True,
                         headers={"Range": "bytes=0-1023", "User-Agent": "Mozilla/5.0"})
        ctype = (g.headers.get("Content-Type", "") or "").lower()
        if g.status_code in (200, 206) and ("image" in ctype or "octet" in ctype or ctype == ""):
            g.close()
            return True
        logger.error(
            f"[Pinterest] image_url NOT publicly fetchable: "
            f"GET {g.status_code} ctype={ctype or '?'} url={url[:120]}"
        )
        g.close()
    except Exception as e:
        logger.error(f"[Pinterest] image_url NOT reachable: {e} url={url[:120]}")
    return False


def verify_pin_created(title: str, board_id: str = "", wait_secs: int = _VERIFY_WAIT_SECS) -> bool:
    """
    Polls Pinterest API to confirm a pin with the given title was actually created
    on the board after Make.com accepted the webhook.

    Returns True if the pin is confirmed live on Pinterest.
    Returns False if not found within the retry window (pin may still be processing).

    Requires PINTEREST_ACCESS_TOKEN in .env to work. If not set, returns False
    (can't verify — caller should treat as "queued", not "live").
    """
    if not PINTEREST_ACCESS_TOKEN or not PINTEREST_ACCESS_TOKEN.strip():
        logger.debug("[PinVerify] PINTEREST_ACCESS_TOKEN not set — cannot verify via API.")
        return False  # can't verify → NOT live (was True: caused false "Confirmed Live")

    resolved_board = board_id or PINTEREST_BOARD_ID
    if not resolved_board:
        logger.warning("[PinVerify] No board_id available — cannot verify via API.")
        return False  # can't verify → NOT live (was True: caused false "Confirmed Live")

    headers = {
        "Authorization": f"Bearer {PINTEREST_ACCESS_TOKEN}",
        "Content-Type":  "application/json",
    }

    logger.info(
        f"[PinVerify] Waiting {wait_secs}s for Make.com to forward pin to Pinterest..."
    )
    time.sleep(wait_secs)

    title_lower = title.strip().lower()[:80]  # Pinterest truncates titles to 100 chars

    for attempt in range(1, _VERIFY_RETRIES + 1):
        try:
            url = (
                f"https://api.pinterest.com/v5/boards/{resolved_board}/pins"
                f"?page_size=10&sort_by=created_at"
            )
            res = requests.get(url, headers=headers, timeout=15)
            if res.status_code == 200:
                pins = res.json().get("items", [])
                for pin in pins:
                    pin_title = (pin.get("title") or "").strip().lower()
                    # Match on first 60 chars to handle minor truncation differences
                    if pin_title[:60] == title_lower[:60] or title_lower[:60] in pin_title:
                        pin_id  = pin.get("id", "?")
                        pin_url = f"https://www.pinterest.com/pin/{pin_id}/"
                        logger.info(
                            f"[PinVerify] ✅ Pin CONFIRMED LIVE on Pinterest! "
                            f"id={pin_id} url={pin_url}"
                        )
                        return True
                logger.info(
                    f"[PinVerify] Attempt {attempt}/{_VERIFY_RETRIES}: pin not yet visible "
                    f"(checked {len(pins)} recent pins)."
                )
            elif res.status_code == 401:
                logger.error(
                    "[PinVerify] ❌ Pinterest API returned 401 Unauthorized. "
                    "Your PINTEREST_ACCESS_TOKEN may be expired. "
                    "Renew it at developers.pinterest.com."
                )
                return False
            elif res.status_code == 403:
                logger.error(
                    "[PinVerify] ❌ Pinterest API returned 403 Forbidden. "
                    "Token may lack 'boards:read' or 'pins:read' scopes."
                )
                return False
            else:
                logger.warning(
                    f"[PinVerify] Attempt {attempt}/{_VERIFY_RETRIES}: "
                    f"Pinterest API returned HTTP {res.status_code}: {res.text[:80]}"
                )
        except Exception as e:
            logger.warning(f"[PinVerify] Attempt {attempt}/{_VERIFY_RETRIES} exception: {e}")

        if attempt < _VERIFY_RETRIES:
            time.sleep(_VERIFY_INTERVAL)

    logger.warning(
        f"[PinVerify] ⚠️ Pin NOT confirmed after {_VERIFY_RETRIES} attempts. "
        f"Possible causes: (1) Make.com scenario inactive/failed, "
        f"(2) Pinterest access token expired, "
        f"(3) Pin is in moderation queue (new account). "
        f"Check make.com History tab and your Pinterest 'Created' tab manually."
    )
    return False


def upload_via_make_webhook(image_path: str, title: str, description: str, link: str,
                            anime_name: str = "", board_id: str = "",
                            alt_text: str = "", webhook_url_override: str = "") -> str | bool:
    """
    Posts a pin via Make.com Custom Webhook -> Pinterest: Create a Pin module.
    RETURN CONTRACT (tri-state for accurate status reporting):
      (image_url, True)  = webhook accepted AND pin confirmed live on Pinterest.
      (image_url, False) = webhook accepted but pin NOT confirmed (queued/pending).
      False              = webhook failed entirely. Do not claim live.
    Retries up to 3 times with exponential backoff on failure.
    board_id is passed in the payload so Make.com can route to the correct board.
    alt_text is passed for Pinterest visual search SEO (Pinterest supports it).
    After Make.com accepts, verify_pin_created() polls Pinterest API to confirm
    the pin is actually visible — fixing the invisible pin bug.
    """
    import runtime_config as _rc
    webhook_url = (webhook_url_override or "").strip() or _rc.get_effective_webhook_url()
    provider_name = _rc.get_webhook_provider_name(webhook_url)
    if not webhook_url:
        logger.error("[Webhook] No webhook URL configured in env or runtime_config")
        return False

    # Enforce IFTTT Free credit cap (40 credits/pin = ~25 pins/month) for ANY IFTTT URL
    is_ifttt = _rc.is_ifttt_webhook(webhook_url)
    if is_ifttt:
        usage = _rc.get_ifttt_usage()
        if usage["daily_cap"] == 0 or usage["today"] >= usage["daily_cap"]:
            logger.info(
                f"[IFTTT] Daily cap reached ({usage['today']}/{usage['daily_cap']}) — "
                f"keeping pin safely queued to preserve free monthly credits "
                f"({usage['month']}/{usage['monthly_cap']} used this month)."
            )
            return "ifttt_cap_reached"

    # Step 1: Upload image to a public host to get a URL
    image_url = upload_image_to_host(image_path)
    if not image_url:
        logger.error("[Make.com] Could not get public image URL, aborting.")
        return False
    if not _verify_public_image_url(image_url):
        logger.error(f"[Make] image_url unreachable, aborting pin '{title}': {image_url[:120]}")
        return False

    # Step 2: POST to Make.com webhook with retry (3 attempts)
    # ── MANDATORY PRE-FLIGHT GATEKEEPER: Zero-404 Destination Verification ──
    pinterest_link = preflight_validate_destination(link, anime_name=anime_name, title=title)
    logger.info(f"[Make.com] Pre-flight destination verified: {pinterest_link[:80]}")

    # Resolve the board ID — auto-fetch if PINTEREST_BOARD_ID is empty
    resolved_board = _resolve_board_id(board_id)

    hook_variant = "default"
    if is_ifttt:
        # IFTTT Webhooks ("Receive a web request") expects value1/value2/value3
        try:
            from ifttt_hooks import format_ifttt_description
            ifttt_desc, hook_variant = format_ifttt_description(
                title=title, description=description, anime_name=anime_name, record_impression=False
            )
        except Exception:
            ifttt_desc = f"{title[:100]}\n\n{description[:380]}".strip() if description else title[:100]
            hook_variant = "default"
        payload = {
            "value1": image_url,
            "value2": ifttt_desc[:500],
            "value3": pinterest_link,
        }
        logger.info(f"[IFTTT] Sending pin payload (variant={hook_variant}, value1=image_url, value2=hook+desc, value3=link)")
    else:
        payload = {
            "title":           title[:100],
            "description":     description[:500],
            "link":            pinterest_link,
            "destination_url": pinterest_link,
            "image_url":       image_url,
            "url":             image_url,           # Required by Make.com Pinterest "Create a Pin" module
            "media_url":       image_url,
            "photo_url":       image_url,
            "image":           image_url,
            "alt_text":        alt_text[:500] if alt_text else "",
        }
        # Only send board_id if non-empty, so Make.com uses its configured default board
        if resolved_board:
            payload["board_id"] = resolved_board

    delays = [0, 5, 15]  # seconds between attempts
    for attempt, delay in enumerate(delays, 1):
        if delay:
            time.sleep(delay)
        try:
            res = requests.post(webhook_url, json=payload, timeout=20)
            if res.status_code in (200, 201, 204):
                if is_ifttt:
                    try:
                        _rc.record_ifttt_pin_sent()
                    except Exception:
                        pass
                    if hook_variant and hook_variant != "default":
                        try:
                            from ifttt_hooks import record_hook_impression
                            record_hook_impression(hook_variant)
                        except Exception:
                            pass
                        # Persist variant by tracked link code so /r/<code> click handler records real CTR
                        try:
                            _code_m = re.search(r"/(?:r|p)/([A-Za-z0-9_-]+)", pinterest_link or "")
                            if _code_m:
                                from database import set_metadata
                                set_metadata(f"hook_var_{_code_m.group(1)}", hook_variant)
                        except Exception:
                            pass
                logger.info(
                    f"[{provider_name}] Webhook accepted (HTTP {res.status_code}), pin queued for creation: '{title}'"
                    + (f" (attempt {attempt})" if attempt > 1 else "")
                )
                # ── Verify pin on Pinterest only if developer API token is configured ──
                if PINTEREST_ACCESS_TOKEN and PINTEREST_ACCESS_TOKEN.strip():
                    resolved_board = _resolve_board_id(board_id)
                    pin_confirmed = verify_pin_created(title, board_id=resolved_board)
                    if pin_confirmed:
                        logger.info(f"[{provider_name}] Pin CONFIRMED LIVE on Pinterest: '{title}'")
                        try:
                            import threading as _threading
                            from ghost_pin_checker import run_ghost_check_and_notify
                            encoded_q = urllib.parse.quote_plus(title[:30])
                            _ghost_thread = _threading.Thread(
                                target=run_ghost_check_and_notify,
                                args=(f"https://www.pinterest.com/search/pins/?q={encoded_q}", title),
                                daemon=True,
                                name="GhostPinCheck",
                            )
                            _ghost_thread.start()
                        except Exception as _ge:
                            logger.debug(f"[{provider_name}] Ghost check launch failed (non-critical): {_ge}")
                    else:
                        logger.warning(
                            f"[{provider_name}] Pin not yet visible via Pinterest API. "
                            f"Starting background RSS verification."
                        )
                        verify_pin_via_rss_async(title, anime_name, description)
                else:
                    # Webhook mode (no Pinterest developer API token).
                    # "Accepted" only means the provider RECEIVED the data — NOT that the
                    # pin exists. Never claim "live" here; verify via RSS instead.
                    pin_confirmed = _make_response_confirms_pin(res)
                    if pin_confirmed:
                        logger.info(f"[{provider_name}] Webhook returned a Pinterest pin id — CONFIRMED: '{title}'")
                    else:
                        logger.info(
                            f"[{provider_name}] Webhook accepted (unverified): '{title}'. "
                            f"Starting background RSS verification."
                        )
                        verify_pin_via_rss_async(title, anime_name, description)

                return (image_url, pin_confirmed)
            elif res.status_code == 400:
                # HTTP 400 = scenario/applet is INACTIVE or task queue is full
                logger.warning(
                    f"[{provider_name}] Attempt {attempt}/3 failed: HTTP 400 — "
                    f"webhook scenario/applet is likely INACTIVE or queue is full. "
                    f"Response: {res.text[:100]}"
                )
            else:
                logger.warning(
                    f"[{provider_name}] Attempt {attempt}/3 failed: "
                    f"HTTP {res.status_code} {res.text[:100]}"
                )
        except Exception as e:
            logger.warning(f"[{provider_name}] Attempt {attempt}/3 exception: {e}")

    logger.error(f"[{provider_name}] All 3 attempts failed for '{title}'. Pin will retry next slot.")
    # Increment persistent failure counter keyed by provider so health checker knows we're degraded
    fail_count = _webhook_consecutive_failures.get(provider_name, 0) + 1
    _webhook_consecutive_failures[provider_name] = fail_count
    if fail_count >= 1 and not _webhook_alert_sent.get(provider_name, False):
        _webhook_alert_sent[provider_name] = True
        fix_steps = (
            "📋 *Fix (30 seconds):*\n"
            "1. Open [ifttt.com](https://ifttt.com) → My Applets\n"
            "2. Check your *pinterest_pin* applet is *Connected*\n"
            "3. Verify Pinterest account link & credit balance\n"
            if is_ifttt
            else (
                "📋 *Fix (30 seconds):*\n"
                "1. Open [make.com](https://make.com)\n"
                "2. Click your *Integration Webhooks, Pinterest* scenario\n"
                "3. Toggle to *Active*\n"
                "4. Click *Delete old data*\n"
            )
        )
        try:
            from telegram_bot import notify_admin
            notify_admin(
                f"🚨 *{provider_name} Down — {fail_count} Consecutive Failure(s)*\n\n"
                f"Pins are not posting. Webhook scenario/applet may be *Inactive*.\n\n"
                f"{fix_steps}\n"
                "Bot will retry automatically on next slot."
            )
        except Exception:
            pass
    return False



_DP_HOOK_RE = re.compile(r"(?:^|/|\b)(dp_[A-Z0-9]{10})(?:$|[/?#&])")


def _extract_dp_code_and_target(link: str) -> tuple[str, str]:
    """Extract a canonical dp_<ASIN> code and optional direct Amazon URL from a pin link."""
    raw = str(link or "").strip()
    if not raw:
        return "", ""
    m = _DP_HOOK_RE.search(raw)
    if m:
        code = m.group(1)
        direct_url = raw if ("amazon.in/dp/" in raw.lower() or "amazon.com/dp/" in raw.lower()) else ""
        return code, direct_url
    m_asin = re.search(r"amazon\.in/dp/([A-Z0-9]{10})", raw, flags=re.IGNORECASE)
    if m_asin:
        return f"dp_{m_asin.group(1).upper()}", raw
    return "", ""


def _post_publish_dp_hook(link: str, anime_name: str = "") -> None:
    """Quietly enqueue dp_* pin enrichment and mirror to CF KV (non-blocking)."""
    try:
        code, direct_url = _extract_dp_code_and_target(link)
        if not code:
            return
        try:
            from database import enqueue_pin_enrich
            enqueue_pin_enrich(code, reason="pin_publish")
        except Exception as _eq_err:
            logger.debug(f"[PinHook] enqueue_pin_enrich skipped for {code}: {_eq_err}")

        def _mirror_bg():
            try:
                import config as _cfg
                if not getattr(_cfg, "PIN_PRECLICK_MIRROR_ENABLED", True):
                    return
                target = direct_url
                if not target:
                    try:
                        from database import _get_conn
                        with _get_conn() as conn:
                            row = conn.execute(
                                "SELECT target_url FROM tracked_links WHERE code = ?",
                                (code,),
                            ).fetchone()
                            if row and row[0]:
                                target = str(row[0]).strip()
                    except Exception:
                        target = ""
                if not target:
                    asin = code[3:]
                    tag_in = getattr(_cfg, "AMAZON_AFFILIATE_TAG_IN", "") or "animeasthet06-21"
                    target = f"https://www.amazon.in/dp/{asin}?tag={tag_in}&linkCode=ogi&th=1&psc=1"
                from automation_loops import run_pin_preclick_mirror
                run_pin_preclick_mirror(code, target, merchant="amazon_in")
            except Exception as _mr_err:
                logger.debug(f"[PinHook] preclick mirror skipped for {code}: {_mr_err}")

        threading.Thread(
            target=_mirror_bg,
            name=f"PinMirror-{code}",
            daemon=True,
        ).start()
    except Exception as exc:
        logger.debug(f"[PinHook] post-publish hook skipped: {exc}")


def upload_to_pinterest(image_path, title, description, link, anime_name="",
                        board_id="", alt_text="", allow_duplicate=False):
    """
    Master upload function.
    TRI-STATE RETURN: "live" = real pin on Pinterest (direct API),
    "queued" = Make webhook accepted (NOT yet on Pinterest), False = failed.
    Routes to Make.com webhook (instant public pins) if MAKE_WEBHOOK_URL is set,
    otherwise falls back to the official Pinterest API v5.
    board_id overrides PINTEREST_BOARD_ID for multi-board routing.
    alt_text is used for Pinterest visual search SEO (passed to both routes).
    When DRY_RUN=true in .env, logs the pin data instead of uploading.
    """
    filename = os.path.basename(image_path)

    # ── Duplicate check ───────────────────────────────────────────────────────
    if not allow_duplicate and is_file_uploaded(filename):
        logger.info(f"Duplicate detected (persistent), skipping: {filename}")
        return False

    # ── Dry Run Mode ──────────────────────────────────────────────────────────
    if DRY_RUN:
        logger.info("[DRY RUN] ----------------------------------------")
        logger.info("[DRY RUN] Would upload pin:")
        logger.info(f"[DRY RUN]   Image    : {image_path}")
        logger.info(f"[DRY RUN]   Title    : {title}")
        logger.info(f"[DRY RUN]   Link     : {link}")
        logger.info(f"[DRY RUN]   Alt Text : {alt_text[:60]}..." if alt_text else "[DRY RUN]   Alt Text : (none)")
        logger.info(f"[DRY RUN]   Desc     : {description[:100]}...")
        if MAKE_WEBHOOK_URL:
            logger.info("[DRY RUN]   Method   : Make.com Webhook (instant public pins)")
        else:
            logger.info("[DRY RUN]   Method   : Pinterest API v5")
        logger.info("[DRY RUN] ----------------------------------------")
        mark_file_uploaded(filename, title, anime_name)  # Still track so no duplicates
        return True  # Return success so scheduler doesn't re-queue

    # ── Route: Webhook (IFTTT / Make.com / Zapier) with Fallback Protection ──
    import runtime_config as _rc
    primary_webhook = _rc.get_effective_webhook_url()
    fallback_webhook = _rc.get_effective_fallback_webhook_url()

    if primary_webhook:
        result = upload_via_make_webhook(
            image_path, title, description, link,
            anime_name=anime_name, board_id=board_id, alt_text=alt_text
        )
        if result == "ifttt_cap_reached":
            # Layer 2 protection: try backup webhook before deferring to tomorrow
            if fallback_webhook and fallback_webhook != primary_webhook:
                fb_prov = _rc.get_webhook_provider_name(fallback_webhook)
                logger.info(f"[Fallback] IFTTT cap reached — failing over to backup {fb_prov} webhook.")
                fb_res = upload_via_make_webhook(
                    image_path, title, description, link,
                    anime_name=anime_name, board_id=board_id, alt_text=alt_text,
                    webhook_url_override=fallback_webhook,
                )
                if fb_res is not False and fb_res != "ifttt_cap_reached":
                    fb_img, fb_conf = fb_res
                    mark_file_uploaded(filename, title, anime_name, fb_img if isinstance(fb_img, str) else "")
                    _post_publish_dp_hook(link, anime_name)
                    return "live" if fb_conf else "queued"
            # No backup webhook (or backup also capped) — safely defer without alerting/dead-lettering
            return "ifttt_cap_reached"

        if result is not False:
            # result is (image_url, pin_confirmed) tuple
            image_url, pin_confirmed = result
            # Success — reset failure counter for this provider
            primary_prov = _rc.get_webhook_provider_name(primary_webhook)
            _webhook_consecutive_failures[primary_prov] = 0
            _webhook_alert_sent[primary_prov] = False
            mark_file_uploaded(filename, title, anime_name, image_url if isinstance(image_url, str) else "")
            _post_publish_dp_hook(link, anime_name)
            # Return "live" only when verified by Pinterest API, else "queued"
            return "live" if pin_confirmed else "queued"

        # Layer 2 protection: primary webhook failed -> try backup webhook before alerting
        if fallback_webhook and fallback_webhook != primary_webhook:
            fb_prov = _rc.get_webhook_provider_name(fallback_webhook)
            logger.warning(f"[Fallback] Primary webhook failed for '{title}' — trying backup {fb_prov}.")
            fb_res = upload_via_make_webhook(
                image_path, title, description, link,
                anime_name=anime_name, board_id=board_id, alt_text=alt_text,
                webhook_url_override=fallback_webhook,
            )
            if fb_res is not False and fb_res != "ifttt_cap_reached":
                fb_img, fb_conf = fb_res
                mark_file_uploaded(filename, title, anime_name, fb_img if isinstance(fb_img, str) else "")
                _post_publish_dp_hook(link, anime_name)
                return "live" if fb_conf else "queued"

        # Primary (and backup, if configured) failed — notify admin with real provider name
        _prov = _rc.get_webhook_provider_name(primary_webhook)
        logger.warning(
            f"[Pinterest] {_prov} failed for '{title}'. "
            f"{'Falling back to Pinterest API v5.' if PINTEREST_ACCESS_TOKEN else 'No PINTEREST_ACCESS_TOKEN — pin will retry next slot.'}"
        )
        try:
            from telegram_bot import notify_admin
            notify_admin(
                f"⚠️ *{_prov} Webhook Down*\n\n"
                f"{_prov} rejected the last pin upload.\n\n"
                f"Pin affected: *{title[:60]}*\n"
                + ("✅ Retrying via direct Pinterest API v5..." if PINTEREST_ACCESS_TOKEN else "❌ No PINTEREST\\_ACCESS\\_TOKEN set — pin will retry next slot.")
            )
        except Exception:
            pass

        if not PINTEREST_ACCESS_TOKEN:
            return False
        # else: fall through to direct Pinterest API v5 below


    # ── Route: Official Pinterest API v5 (Direct — no Make.com needed) ────────
    if not PINTEREST_ACCESS_TOKEN:
        logger.error("Pinterest credentials missing. Set PINTEREST_ACCESS_TOKEN or MAKE_WEBHOOK_URL.")
        return False

    try:
        import base64
        import config as _cfg

        api_base = (getattr(_cfg, "PINTEREST_API_BASE", "https://api.pinterest.com/v5") or "https://api.pinterest.com/v5").rstrip("/")
        logger.info(f"[Pinterest API v5] Uploading pin directly via {api_base}: '{title}'")

        # Pinterest API v5 endpoint for creating pins
        url = f"{api_base}/pins"

        headers = {
            "Authorization": f"Bearer {PINTEREST_ACCESS_TOKEN}",
            "Content-Type": "application/json"
        }

        # Use board_id from router first, then fall back to config/dynamic lookup
        actual_board_id = board_id or PINTEREST_BOARD_ID
        if not actual_board_id or not str(actual_board_id).isdigit():
            actual_board_id = get_board_id_dynamically(headers)
            if not actual_board_id:
                logger.error("[Pinterest API v5] Could not determine Board ID.")
                return False

        # Step 1: Prefer public image_url (Cloudinary/permanent host), fall back to image_base64
        image_url = ""
        try:
            image_url = upload_image_to_host(image_path) or ""
        except Exception as _host_err:
            logger.debug(f"[Pinterest API v5] Image host upload failed, falling back to base64: {_host_err}")

        if image_url and _verify_public_image_url(image_url):
            media_source = {
                "source_type": "image_url",
                "url": image_url,
            }
        else:
            with open(image_path, "rb") as f:
                b64_data = base64.b64encode(f.read()).decode("utf-8")
            ext = os.path.splitext(image_path)[1].lower()
            content_type = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
            media_source = {
                "source_type": "image_base64",
                "content_type": content_type,
                "data": b64_data,
            }

        # ── MANDATORY PRE-FLIGHT GATEKEEPER: Zero-404 Destination Verification ──
        pinterest_link = preflight_validate_destination(link, anime_name=anime_name, title=title)
        logger.info(f"[Pinterest API v5] Pre-flight destination verified: {pinterest_link[:80]}")

        # --- Pin Creation ---
        pin_data = {
            "board_id": str(actual_board_id),
            "media_source": media_source,
            "title":       title[:100],
            "description": description[:500],
            "link":        pinterest_link,
        }
        if alt_text:
            pin_data["alt_text"] = alt_text[:500]

        res = requests.post(url, headers=headers, json=pin_data, timeout=30)

        if res.status_code in (200, 201):
            pin_id = ""
            try:
                pin_id = str((res.json() or {}).get("id", ""))
            except Exception:
                pass
            logger.info(
                f"[Pinterest API v5] Successfully uploaded pin: '{title}'"
                + (f" (pin_id={pin_id})" if pin_id else "")
            )
            mark_file_uploaded(filename, title, anime_name, image_url if isinstance(image_url, str) else "")
            _post_publish_dp_hook(pinterest_link or link, anime_name)
            return "live"
        else:
            logger.error(f"[Pinterest API v5] Failed to create pin (HTTP {res.status_code}): {res.text[:300]}")
            return False

    except Exception as e:
        logger.error(f"[Pinterest API v5] Error in Pinterest upload: {str(e)}")
        return False
