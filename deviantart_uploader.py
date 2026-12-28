"""
deviantart_uploader.py — DeviantArt Cross-Posting Module
=========================================================
Uploads and publishes images directly to your DeviantArt gallery
using the official DeviantArt REST API v1.

Flow:
  1. Downloads image to temporary file (or uses local image_path).
  2. Submits binary file to Sta.sh: POST /api/v1/oauth2/stash/submit
  3. Publishes Sta.sh item to public gallery: POST /api/v1/oauth2/stash/publish
  4. Automatically refreshes access token using refresh_token if expired.

Usage:
    from deviantart_uploader import post_to_deviantart
    ok, url = post_to_deviantart(image_path="...", title="...", description="...")
"""

import os
import sys
import json
import time
import base64
import hashlib
import secrets
import tempfile
import threading
import mimetypes
import urllib.parse
from typing import Tuple, List, Optional
import requests
from logger import get_logger

logger = get_logger(__name__)

_MAX_RETRIES  = 3
_RETRY_DELAYS = [0, 5, 15]

_cached_access_token = ""
_token_lock = threading.Lock()
_pending_oauth_states: dict[str, dict] = {}
_OAUTH_STATE_TTL_SEC = 900  # 15 minutes


def _get_access_token(force_refresh: bool = False) -> str:
    """
    Returns valid access token, auto-refreshing via refresh_token if needed.
    Checks database bot_metadata first, falls back to config / environment.
    """
    global _cached_access_token
    from config import (
        DEVIANTART_CLIENT_ID,
        DEVIANTART_CLIENT_SECRET,
        DEVIANTART_ACCESS_TOKEN,
        DEVIANTART_REFRESH_TOKEN,
    )

    if not force_refresh and _cached_access_token:
        return _cached_access_token

    # 1. Try reading latest persisted tokens from SQLite bot_metadata
    db_access = ""
    db_refresh = ""
    try:
        from database import get_metadata
        db_access = get_metadata("deviantart_access_token", "").strip()
        db_refresh = get_metadata("deviantart_refresh_token", "").strip()
    except Exception as e:
        logger.debug(f"[DeviantArt] Metadata lookup failed: {e}")

    token = "" if force_refresh else (db_access or DEVIANTART_ACCESS_TOKEN or os.getenv("DEVIANTART_ACCESS_TOKEN", "").strip())
    refresh_tok = db_refresh or DEVIANTART_REFRESH_TOKEN or os.getenv("DEVIANTART_REFRESH_TOKEN", "").strip()

    if not token and refresh_tok and DEVIANTART_CLIENT_ID and DEVIANTART_CLIENT_SECRET:
        token = _refresh_token(DEVIANTART_CLIENT_ID, DEVIANTART_CLIENT_SECRET, refresh_tok)

    if token:
        _cached_access_token = token
    return token


def _refresh_token(client_id: str, client_secret: str, refresh_token: str = "", stale_token: str = "") -> str:
    """
    Refreshes the OAuth2 token, saves rotated tokens to bot_metadata, and returns new access_token.
    Thread-safe: serializes rotating refresh_token requests so concurrent threads don't invalidate
    single-use DeviantArt refresh tokens.
    """
    global _cached_access_token

    with _token_lock:
        if stale_token and _cached_access_token and _cached_access_token != stale_token:
            return _cached_access_token

        from config import DEVIANTART_REFRESH_TOKEN as ENV_REFRESH

        db_token = ""
        try:
            from database import get_metadata
            db_token = get_metadata("deviantart_refresh_token", "").strip()
        except Exception:
            pass
        env_token = (ENV_REFRESH or os.getenv("DEVIANTART_REFRESH_TOKEN", "")).strip()

        candidates = []
        primary = (refresh_token or db_token or env_token).strip()
        if primary:
            candidates.append(primary)
        for tok in (db_token, env_token):
            if tok and tok not in candidates:
                candidates.append(tok)

        if not candidates:
            logger.error("[DeviantArt] Cannot refresh token: No refresh_token found.")
            return ""

        url = "https://www.deviantart.com/oauth2/token"
        for cand in candidates:
            data = {
                "grant_type": "refresh_token",
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": cand,
            }
            try:
                r = requests.post(url, data=data, timeout=20)
                if r.status_code == 200:
                    resp = r.json()
                    new_acc = resp.get("access_token", "")
                    new_ref = resp.get("refresh_token", "")
                    if new_acc:
                        _persist_oauth_tokens(new_acc, new_ref)
                        logger.info("[DeviantArt] Successfully refreshed OAuth2 access token.")
                        return new_acc
                elif r.status_code == 400 or r.status_code == 401:
                    logger.warning(f"[DeviantArt] Refresh token rejected (HTTP {r.status_code}): {r.text[:120]}")
            except Exception as e:
                logger.warning(f"[DeviantArt] Token refresh request error: {e}")

        return ""


def post_to_deviantart(
    image_url: str = "",
    title: str = "",
    description: str = "",
    tags: Optional[List[str]] = None,
    link: str = "",
    image_path: str = ""
) -> Tuple[bool, str]:
    """
    Submits an artwork to Sta.sh and publishes it to DeviantArt.
    Returns (success: bool, deviation_url: str).
    """
    from config import (
        DEVIANTART_ENABLED,
        DEVIANTART_CLIENT_ID,
        DEVIANTART_CLIENT_SECRET,
    )

    if not DEVIANTART_ENABLED:
        logger.debug("[DeviantArt] DEVIANTART_ENABLED=false -- skipping post.")
        return False, ""

    if not DEVIANTART_CLIENT_ID or not DEVIANTART_CLIENT_SECRET:
        logger.error("[DeviantArt] Incomplete credentials in config.")
        return False, ""

    if not image_url and not image_path:
        logger.warning("[DeviantArt] No image_url or image_path provided.")
        return False, ""

    access_token = _get_access_token()
    if not access_token:
        logger.error("[DeviantArt] No valid access token available — tap /da_auth in Telegram to re-authorize.")
        _trip_deviantart_auth_breaker("HTTP 401 No valid OAuth token — tap /da_auth in Telegram")
        return False, ""

    # Prepare local image file
    upload_file = ""
    is_temp = False
    if image_path and os.path.exists(image_path) and os.path.isfile(image_path):
        upload_file = image_path
    else:
        target_url = image_url or (image_path if (image_path and str(image_path).startswith(("http://", "https://"))) else "")
        if target_url:
            try:
                logger.info(f"[DeviantArt] Downloading image from {target_url[:60]}...")
                ir = requests.get(target_url, timeout=30)
                if ir.status_code == 200 and len(ir.content) > 1000:
                    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
                    tmp.write(ir.content)
                    tmp.close()
                    upload_file = tmp.name
                    is_temp = True
                else:
                    logger.error(f"[DeviantArt] Failed to download image: HTTP {ir.status_code}")
                    return False, ""
            except Exception as e:
                logger.error(f"[DeviantArt] Error downloading image: {e}")
                return False, ""

    if not upload_file or not os.path.exists(upload_file):
        return False, ""

    # Prepare caption & tags
    formatted_desc = description.strip()
    if link and link not in formatted_desc:
        import html
        safe_link = html.escape(link, quote=True)
        formatted_desc += f"<br><br><b>Download 4K Wallpaper & Merch:</b> <a href='{safe_link}'>{safe_link}</a>"

    tags_list = tags or ["anime", "animeart", "wallpaper", "aesthetic", "4k"]
    tags_str = " ".join([t.lstrip("#").lower() for t in tags_list[:15]])

    clean_title = (title or "Anime Aesthetic Wallpaper").split(" - ")[0].split(" | ")[0].strip()[:50]

    stash_url = "https://www.deviantart.com/api/v1/oauth2/stash/submit"
    publish_url = "https://www.deviantart.com/api/v1/oauth2/stash/publish"

    deviation_url = ""
    success = False

    mime_type = mimetypes.guess_type(upload_file)[0] or "image/png"

    try:
        for attempt in range(1, _MAX_RETRIES + 1):
            delay = _RETRY_DELAYS[attempt - 1]
            if delay:
                time.sleep(delay)

            headers = {"Authorization": f"Bearer {access_token}"}
            stash_data = {
                "title": clean_title,
                "artist_comments": formatted_desc,
                "tags": tags_str,
            }

            try:
                with open(upload_file, "rb") as img_f:
                    files = {"item": (os.path.basename(upload_file), img_f, mime_type)}
                    r = requests.post(stash_url, headers=headers, data=stash_data, files=files, timeout=45)
            except Exception as e:
                logger.warning(f"[DeviantArt] Sta.sh network error (attempt {attempt}): {e}")
                continue

            if r.status_code == 401:
                logger.info("[DeviantArt] Access token expired on Sta.sh upload. Refreshing token...")
                new_token = _refresh_token(DEVIANTART_CLIENT_ID, DEVIANTART_CLIENT_SECRET, stale_token=access_token)
                if not new_token:
                    logger.error("[DeviantArt] OAuth refresh token expired/invalid — tap /da_auth in Telegram to re-authorize.")
                    _trip_deviantart_auth_breaker("HTTP 401 OAuth token expired — tap /da_auth in Telegram")
                    break
                access_token = new_token
                headers["Authorization"] = f"Bearer {access_token}"
                try:
                    with open(upload_file, "rb") as img_f:
                        files = {"item": (os.path.basename(upload_file), img_f, mime_type)}
                        r = requests.post(stash_url, headers=headers, data=stash_data, files=files, timeout=45)
                except Exception as e:
                    logger.warning(f"[DeviantArt] Sta.sh retry network error (attempt {attempt}): {e}")
                    continue

            if r.status_code != 200:
                if r.status_code == 429:
                    from circuit_breaker import trip_breaker
                    trip_breaker("deviantart", f"HTTP 429 Rate Limit: {r.text[:80]}", cooldown_hours=6.0)
                logger.warning(f"[DeviantArt] Sta.sh submit failed (attempt {attempt}): HTTP {r.status_code} - {r.text[:120]}")
                continue

            try:
                resp_json = r.json()
            except ValueError as e:
                logger.warning(f"[DeviantArt] Sta.sh returned invalid JSON (attempt {attempt}): {e}")
                continue
            itemid = resp_json.get("itemid")
            if not itemid:
                logger.warning(f"[DeviantArt] Sta.sh returned no itemid: {resp_json}")
                continue

            logger.info(f"[DeviantArt] Uploaded to Sta.sh (itemid: {itemid}). Publishing to public gallery...")

            # Step 2: Publish to public gallery
            publish_data = {
                "itemid": itemid,
                "is_mature": 0,
                "agree_submission_policy": 1,
                "agree_tos": 1,
            }

            try:
                pr = requests.post(publish_url, headers=headers, data=publish_data, timeout=30)
            except Exception as e:
                logger.warning(f"[DeviantArt] Publish network error (attempt {attempt}): {e}")
                continue
            if pr.status_code == 401:
                logger.info("[DeviantArt] 401 Unauthorized on publish. Refreshing token...")
                new_token = _refresh_token(DEVIANTART_CLIENT_ID, DEVIANTART_CLIENT_SECRET, stale_token=access_token)
                if not new_token:
                    logger.error("[DeviantArt] OAuth refresh token expired/invalid on publish — tap /da_auth in Telegram.")
                    _trip_deviantart_auth_breaker("HTTP 401 OAuth token expired — tap /da_auth in Telegram")
                    break
                access_token = new_token
                headers["Authorization"] = f"Bearer {access_token}"
                try:
                    pr = requests.post(publish_url, headers=headers, data=publish_data, timeout=30)
                except Exception as e:
                    logger.warning(f"[DeviantArt] Publish retry network error (attempt {attempt}): {e}")
                    continue

            if pr.status_code == 200:
                try:
                    p_json = pr.json()
                except ValueError as e:
                    logger.warning(f"[DeviantArt] Publish returned invalid JSON (attempt {attempt}): {e}")
                    continue
                deviation_url = p_json.get("url", f"https://www.deviantart.com/muthelyrics (id: {p_json.get('deviationid', '')})")
                logger.info(f"[DeviantArt] Published successfully! URL: {deviation_url}")
                success = True
                break
            else:
                if pr.status_code == 429:
                    from circuit_breaker import trip_breaker
                    trip_breaker("deviantart", f"HTTP 429 Rate Limit: {pr.text[:80]}", cooldown_hours=6.0)
                logger.warning(f"[DeviantArt] Publish failed (attempt {attempt}): HTTP {pr.status_code} - {pr.text[:120]}")

    finally:
        if is_temp and upload_file and os.path.exists(upload_file):
            try:
                os.remove(upload_file)
            except Exception:
                pass

    return success, deviation_url


def verify_deviantart_token() -> bool:
    """Checks if DeviantArt credentials/tokens are valid, auto-refreshing if expired."""
    access_token = _get_access_token()
    if not access_token:
        return False
    try:
        r = requests.get(
            "https://www.deviantart.com/api/v1/oauth2/user/whoami",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10,
        )
        if r.status_code == 200:
            return True
        elif r.status_code == 401:
            new_token = _get_access_token(force_refresh=True)
            if new_token:
                r2 = requests.get(
                    "https://www.deviantart.com/api/v1/oauth2/user/whoami",
                    headers={"Authorization": f"Bearer {new_token}"},
                    timeout=10,
                )
                return r2.status_code == 200
        return False
    except Exception:
        return False


def refresh_deviantart_startup_token() -> bool:
    """
    Called on startup (e.g. in main.py after restore_db_from_cloud())
    to proactively verify current token validity against /user/whoami,
    refreshing expired tokens immediately with OAuth refresh_token so that
    the bot starts with a healthy OAuth access token.
    """
    from config import DEVIANTART_ENABLED
    if not DEVIANTART_ENABLED:
        logger.debug("[DeviantArt] Startup check skipped: DEVIANTART_ENABLED is False")
        return False

    token = _get_access_token()
    if not token:
        logger.warning("[DeviantArt] Startup token check: no access token available, attempting refresh.")
        token = _get_access_token(force_refresh=True)
        return bool(token)

    try:
        r = requests.get(
            "https://www.deviantart.com/api/v1/oauth2/user/whoami",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        if r.status_code == 200:
            user_data = r.json()
            username = user_data.get("username", "unknown")
            logger.info(f"[DeviantArt] Startup token verified — logged in as @{username}")
            return True
        elif r.status_code == 401:
            logger.info("[DeviantArt] Startup token expired (HTTP 401). Proactively refreshing...")
            new_token = _get_access_token(force_refresh=True)
            if new_token:
                logger.info("[DeviantArt] Startup token refresh successful.")
                return True
            else:
                logger.warning("[DeviantArt] Startup token refresh failed.")
                return False
        else:
            logger.warning(f"[DeviantArt] Startup token check returned HTTP {r.status_code}")
            return False
    except Exception as e:
        logger.warning(f"[DeviantArt] Startup token check failed with exception: {e}")
        return False


def _trip_deviantart_auth_breaker(reason: str) -> None:
    """Trip DeviantArt breaker and alert admin in Telegram with /da_auth."""
    try:
        from circuit_breaker import trip_breaker
        trip_breaker("deviantart", reason, cooldown_hours=24.0)
    except Exception:
        pass
    try:
        from telegram_bot import notify_admin
        notify_admin(
            "⚠️ *DeviantArt OAuth Token Expired*\n\n"
            "DeviantArt cross-posting is paused for 24h because the refresh token expired.\n"
            "Tap /da\\_auth to reconnect in 10 seconds, then /resetbreaker."
        )
    except Exception:
        pass


def _persist_oauth_tokens(new_acc: str, new_ref: str = "") -> None:
    """Persists rotated/new DeviantArt OAuth2 tokens to cache, SQLite, JSONBin, and .env."""
    global _cached_access_token
    _cached_access_token = new_acc
    try:
        from database import set_metadata
        set_metadata("deviantart_access_token", new_acc)
        if new_ref:
            set_metadata("deviantart_refresh_token", new_ref)
    except Exception as db_err:
        logger.warning(f"[DeviantArt] Failed to persist tokens in DB: {db_err}")

    try:
        from circuit_breaker import clear_breaker
        clear_breaker("deviantart")
    except Exception:
        pass

    try:
        import jsonbin_sync
        jsonbin_sync.trigger_cloud_sync_now(min_interval_sec=0)
    except Exception as sync_err:
        logger.warning(f"[DeviantArt] Failed to trigger cloud sync: {sync_err}")

    if (
        not new_acc.startswith("mock_")
        and "unittest" not in sys.modules
        and "pytest" not in sys.modules
    ):
        try:
            from get_deviantart_token import update_env_file
            update_env_file(new_acc, new_ref)
        except Exception:
            pass


def build_deviantart_auth_url(redirect_uri: str) -> Tuple[str, str]:
    """
    Generates a PKCE OAuth2 authorization URL and stores the verifier keyed by state
    (both in-memory and in SQLite bot_metadata) for one-tap Telegram/web re-auth.
    Returns (auth_url, state).
    """
    from config import DEVIANTART_CLIENT_ID
    client_id = (DEVIANTART_CLIENT_ID or os.getenv("DEVIANTART_CLIENT_ID", "")).strip()
    if not client_id:
        raise ValueError("DEVIANTART_CLIENT_ID is not configured.")

    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("utf-8")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("utf-8").rstrip("=")
    state = secrets.token_urlsafe(24)

    payload = {
        "verifier": verifier,
        "redirect_uri": redirect_uri,
        "ts": time.time(),
    }
    now_ts = payload["ts"]
    for _k in [k for k, v in _pending_oauth_states.items() if (now_ts - float(v.get("ts", 0))) > _OAUTH_STATE_TTL_SEC]:
        _pending_oauth_states.pop(_k, None)
    _pending_oauth_states[state] = payload
    try:
        from database import set_metadata
        set_metadata(f"da_oauth_state_{state}", json.dumps(payload))
    except Exception as e:
        logger.debug(f"[DeviantArt] Could not persist OAuth state to DB: {e}")

    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "stash publish browse",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    auth_url = f"https://www.deviantart.com/oauth2/authorize?{urllib.parse.urlencode(params)}"
    return auth_url, state


def consume_deviantart_oauth_state(state: str) -> Optional[dict]:
    """
    Validates and consumes a one-time OAuth2 PKCE state token.
    Returns {"verifier": ..., "redirect_uri": ...} or None if invalid/expired.
    """
    if not state:
        return None
    now_ts = time.time()
    for _k in [k for k, v in _pending_oauth_states.items() if (now_ts - float(v.get("ts", 0))) > _OAUTH_STATE_TTL_SEC]:
        _pending_oauth_states.pop(_k, None)
    data = _pending_oauth_states.pop(state, None)
    if not data:
        try:
            from database import get_metadata, set_metadata
            raw = get_metadata(f"da_oauth_state_{state}", "")
            if raw:
                data = json.loads(raw)
                set_metadata(f"da_oauth_state_{state}", "")
        except Exception:
            data = None
    else:
        try:
            from database import set_metadata
            set_metadata(f"da_oauth_state_{state}", "")
        except Exception:
            pass

    if not data:
        return None
    if (time.time() - float(data.get("ts", 0))) > _OAUTH_STATE_TTL_SEC:
        return None
    return data


def exchange_deviantart_code(code: str, code_verifier: str, redirect_uri: str) -> Tuple[bool, str]:
    """
    Exchanges an OAuth2 authorization code + PKCE code_verifier for fresh tokens,
    persists them, clears the circuit breaker, and verifies the username.
    Returns (success, username_or_error).
    """
    from config import DEVIANTART_CLIENT_ID, DEVIANTART_CLIENT_SECRET
    client_id = (DEVIANTART_CLIENT_ID or os.getenv("DEVIANTART_CLIENT_ID", "")).strip()
    client_secret = (DEVIANTART_CLIENT_SECRET or os.getenv("DEVIANTART_CLIENT_SECRET", "")).strip()
    if not client_id or not client_secret:
        return False, "DEVIANTART_CLIENT_ID or DEVIANTART_CLIENT_SECRET missing."

    try:
        resp = requests.post(
            "https://www.deviantart.com/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "code": code,
                "code_verifier": code_verifier,
            },
            timeout=25,
        )
    except Exception as e:
        return False, f"Token request failed: {e}"

    if resp.status_code != 200:
        return False, f"HTTP {resp.status_code}: {resp.text[:200]}"

    try:
        t_data = resp.json()
    except ValueError:
        return False, "Invalid JSON from DeviantArt token endpoint."
    if not isinstance(t_data, dict):
        return False, "Invalid JSON payload from DeviantArt token endpoint."
    acc = t_data.get("access_token", "")
    ref = t_data.get("refresh_token", "")
    if not acc:
        return False, "No access_token returned by DeviantArt."

    _persist_oauth_tokens(acc, ref)

    username = "muthelyrics"
    try:
        who = requests.get(
            "https://www.deviantart.com/api/v1/oauth2/user/whoami",
            headers={"Authorization": f"Bearer {acc}"},
            timeout=10,
        )
        if who.status_code == 200:
            username = who.json().get("username", username)
    except Exception:
        pass

    logger.info(f"[DeviantArt] OAuth2 authorization completed for @{username}")
    return True, username



