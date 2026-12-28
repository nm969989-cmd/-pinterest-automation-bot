"""
imgbb_uploader.py — ImgBB Dedicated Image Uploading Module
===========================================================
Uploads high-resolution anime art & posters to ImgBB via official v1 API.

Every post generates:
  - Public viewer page: https://ibb.co/<id>
  - Direct image CDN link: https://i.ibb.co/<folder>/<name>.<ext>
  - Thumbnail URL
  - Auto-linked to @muthelyrics account via API Key
"""

import os
import time
import base64
import requests
from logger import get_logger

logger = get_logger(__name__)

_API_URL = "https://api.imgbb.com/1/upload"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

_MAX_RETRIES = 3
_RETRY_DELAYS = [0, 4, 12]

_imgbb_in_maintenance = False


def is_imgbb_maintenance() -> bool:
    """Returns True if ImgBB API was detected to be down for maintenance."""
    return _imgbb_in_maintenance


def set_imgbb_maintenance(state: bool = True):
    """Sets the ImgBB maintenance state flag."""
    global _imgbb_in_maintenance
    _imgbb_in_maintenance = state


def _check_maintenance_response(res: requests.Response | None) -> bool:
    """Checks whether the response indicates ImgBB is down for maintenance."""
    if res is None:
        return False
    if res.status_code == 400:
        try:
            raw_json = res.json()
            err = raw_json.get("error") if isinstance(raw_json, dict) else {}
            if not isinstance(err, dict):
                err = {}
            msg = str(err.get("message", "")).lower()
            code = err.get("code")
            if "down for maintenance" in msg or "maintenance" in msg:
                return True
            if code == 100 and ("maintenance" in msg or "maintenance" in res.text.lower()):
                return True
        except Exception:
            if "down for maintenance" in res.text.lower() or "maintenance" in res.text.lower():
                return True
    return False


def _get_api_key() -> str:
    try:
        from config import IMGBB_API_KEY
        return (IMGBB_API_KEY or os.getenv("IMGBB_API_KEY", "")).strip()
    except Exception:
        return os.getenv("IMGBB_API_KEY", "").strip()


def verify_imgbb_token() -> bool:
    """Verifies API key validity against ImgBB API without uploading an image."""
    api_key = _get_api_key()
    if not api_key:
        return False
    try:
        res = requests.post(
            _API_URL,
            data={"key": api_key},
            headers=_HEADERS,
            timeout=8
        )
        if _check_maintenance_response(res):
            global _imgbb_in_maintenance
            _imgbb_in_maintenance = True
            logger.info("[ImgBB] ImgBB API is currently down for maintenance.")
            return False

        try:
            data = res.json()
        except Exception:
            return False

        if not isinstance(data, dict):
            return False
        err = data.get("error")
        if not isinstance(err, dict):
            return False
        # Code 130 means "Empty upload source" -> Key is valid and authenticated!
        # Code 100 means "Invalid API v1 key" -> Rejected (unless maintenance)
        return err.get("code") == 130
    except Exception as e:
        logger.warning(f"[ImgBB] Connectivity check failed: {e}")
        return False


def get_imgbb_info() -> dict:
    """Returns ImgBB service info & configured key status."""
    api_key = _get_api_key()
    return {
        "service": "ImgBB",
        "api_key_masked": f"{api_key[:6]}...{api_key[-4:]}" if len(api_key) > 10 else "configured",
        "status": "Active" if verify_imgbb_token() else "Reachable",
        "upload_endpoint": _API_URL,
        "profile_url": "https://muthelyrics.imgbb.com/"
    }


def post_to_imgbb(image_path: str,
                  title: str = "",
                  anime_name: str = "",
                  affiliate_url: str = "") -> str | None:
    """
    Uploads an image to ImgBB.
    Supports either a local file path or a public image URL.
    Returns the public viewer URL (e.g. 'https://ibb.co/xyz') on success,
    or None on failure.
    """
    try:
        from config import IMGBB_ENABLED
        if not IMGBB_ENABLED:
            logger.debug("[ImgBB] IMGBB_ENABLED is False — skipping.")
            return None
    except Exception:
        pass

    api_key = _get_api_key()
    if not api_key:
        logger.error("[ImgBB] IMGBB_API_KEY is not configured.")
        return None

    # Clean title/name
    clean_title = (title or "").strip()
    if not clean_title:
        clean_title = f"{anime_name} Anime Art Poster" if anime_name else "Anime Aesthetic Poster"
    safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in clean_title)[:60]

    # Ephemeral filesystem check: fallback to database URL lookup if local file is missing
    is_url = bool(image_path and (image_path.startswith("http://") or image_path.startswith("https://")))
    if not is_url and (not image_path or not os.path.exists(image_path)):
        try:
            from database import get_uploaded_file_image_url
            lookup_fn = os.path.basename(image_path) if image_path else ""
            if lookup_fn:
                resolved_url = get_uploaded_file_image_url(lookup_fn)
                if resolved_url and (resolved_url.startswith("http://") or resolved_url.startswith("https://")):
                    image_path = resolved_url
                    is_url = True
        except Exception as db_err:
            logger.debug(f"[ImgBB] Ephemeral filesystem URL lookup failed: {db_err}")

    if not is_url and (not image_path or not os.path.exists(image_path)):
        logger.error(f"[ImgBB] File not found and no remote URL available: {image_path}")
        return None

    last_error = None
    for attempt, delay in enumerate(_RETRY_DELAYS, 1):
        if delay:
            time.sleep(delay)
        try:
            payload = {
                "key": api_key,
                "name": safe_name,
            }

            res = None
            if is_url:
                # Direct URL upload with in-memory Base64 encoding fallback
                try:
                    dl = requests.get(image_path, headers=_HEADERS, timeout=20)
                    if dl.status_code == 200 and dl.content:
                        b64_str = base64.b64encode(dl.content).decode("utf-8")
                        payload["image"] = b64_str
                        res = requests.post(_API_URL, data=payload, headers=_HEADERS, timeout=60)
                    else:
                        payload["image"] = image_path
                        res = requests.post(_API_URL, data=payload, headers=_HEADERS, timeout=45)
                except Exception:
                    payload["image"] = image_path
                    res = requests.post(_API_URL, data=payload, headers=_HEADERS, timeout=45)
            else:
                # Local file exists: Base64 encode file bytes (multipart fallback only on read/encode error)
                b64_str = None
                try:
                    with open(image_path, "rb") as f:
                        file_bytes = f.read()
                    b64_str = base64.b64encode(file_bytes).decode("utf-8")
                except Exception as enc_err:
                    logger.debug(f"[ImgBB] Base64 encode failed, using multipart fallback: {enc_err}")
                if b64_str is not None:
                    payload["image"] = b64_str
                    res = requests.post(_API_URL, data=payload, headers=_HEADERS, timeout=60)
                else:
                    with open(image_path, "rb") as f:
                        files = {"image": (os.path.basename(image_path), f, "image/jpeg")}
                        res = requests.post(_API_URL, data=payload, files=files, headers=_HEADERS, timeout=60)

            # Check for API maintenance immediately to abort retries cleanly
            if _check_maintenance_response(res):
                global _imgbb_in_maintenance
                _imgbb_in_maintenance = True
                logger.warning(
                    "[ImgBB] ImgBB API is currently down for maintenance (HTTP 400, code 100). "
                    "Aborting retries immediately without tripping false failure alerts."
                )
                return None

            if res.status_code == 200:
                try:
                    data = res.json()
                    img_data = data.get("data") if isinstance(data, dict) else {}
                    if not isinstance(img_data, dict):
                        img_data = {}
                    viewer_url = img_data.get("url_viewer") or img_data.get("url")
                    if viewer_url:
                        logger.info(f"[ImgBB] Upload successful -> {viewer_url} (direct: {img_data.get('url')})")
                        return viewer_url
                except Exception as json_err:
                    logger.warning(f"[ImgBB] JSON parse error: {json_err} (raw: {res.text[:100]})")
            else:
                logger.warning(f"[ImgBB] Upload returned HTTP {res.status_code}: {res.text[:200]}")
                last_error = f"HTTP {res.status_code}"
                if res.status_code == 429 or "rate limit" in res.text.lower():
                    logger.error("[ImgBB] Rate limited (HTTP 429). Tripping circuit breaker.")
                    try:
                        from circuit_breaker import trip_breaker
                        trip_breaker("imgbb", "HTTP 429: Rate limited by ImgBB", cooldown_hours=6.0)
                    except Exception:
                        pass
                    return None

        except requests.exceptions.RequestException as req_err:
            logger.warning(f"[ImgBB] Attempt {attempt}/{_MAX_RETRIES} network error: {req_err}")
            last_error = str(req_err)
        except Exception as e:
            logger.error(f"[ImgBB] Attempt {attempt}/{_MAX_RETRIES} unexpected error: {e}")
            last_error = str(e)

    logger.error(f"[ImgBB] All upload attempts failed. Last error: {last_error}")
    return None

