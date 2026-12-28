"""
image_host.py - Uploads a local image to a free hosting service and returns a public HTTPS URL.

Used by the Make.com webhook flow, which requires images to be publicly accessible via URL.

Upload chain (auto-fallback):
  1. Cloudinary  — configured with API key, permanent CDN (PRIMARY — most reliable)
  2. Catbox.moe  — no API key, permanent, fast (FALLBACK 1)
  3. 0x0.st      — no API key, expires ~1 year (FALLBACK 2)

Cloudinary is PRIMARY because anonymous hosts (Catbox/0x0.st) go down or reject uploads
silently, causing blank Pinterest pins with no image.

To configure Cloudinary (already set in .env):
  CLOUDINARY_CLOUD_NAME = your_cloud_name
  CLOUDINARY_API_KEY    = your_api_key
  CLOUDINARY_API_SECRET = your_api_secret
"""

import os
import requests
from logger import get_logger

logger = get_logger(__name__)

_CATBOX_URL      = "https://catbox.moe/user/api.php"
_NULLPOINTER_URL = "https://0x0.st"


def _upload_to_cloudinary(image_path: str) -> str | None:
    """Upload to Cloudinary if credentials are set. Returns public URL or None."""
    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "")
    api_key    = os.getenv("CLOUDINARY_API_KEY", "")
    api_secret = os.getenv("CLOUDINARY_API_SECRET", "")

    if not (cloud_name and api_key and api_secret):
        return None  # Not configured — skip silently

    try:
        import hashlib, time
        timestamp = str(int(time.time()))
        # *** FIX: resource_type must NOT be in the signature params. ***
        # Cloudinary only signs upload params (folder, timestamp).
        # Confirmed by Cloudinary's own 401 error: "String to sign - 'folder=...&timestamp=...'".
        # resource_type is passed as a form field but NOT included in the signature.
        params    = {"folder": "pinterest-bot", "timestamp": timestamp}

        # Cloudinary requires all params sorted alphabetically + api_secret appended
        sig_str   = "&".join(f"{k}={v}" for k, v in sorted(params.items())) + api_secret
        signature = hashlib.sha1(sig_str.encode()).hexdigest()

        # resource_type goes in the URL path (not the signature)
        upload_url = f"https://api.cloudinary.com/v1_1/{cloud_name}/image/upload"

        with open(image_path, "rb") as f:
            res = requests.post(
                upload_url,
                data={
                    "api_key":   api_key,
                    "timestamp": timestamp,
                    "signature": signature,
                    "folder":    "pinterest-bot",
                },
                files={"file": f},
                timeout=30,
            )

        if res.status_code == 200:
            try:
                resp_json = res.json()
            except ValueError as json_err:
                logger.warning(f"[ImageHost] Cloudinary invalid JSON: {json_err}")
                resp_json = {}
            url = resp_json.get("secure_url", "") if isinstance(resp_json, dict) else ""
            if url:
                logger.info(f"[ImageHost] Cloudinary upload success: {url}")
                return url
            logger.warning("[ImageHost] Cloudinary response missing secure_url")
        else:
            logger.warning(
                f"[ImageHost] Cloudinary returned {res.status_code}: {res.text[:200]}"
            )
    except Exception as e:
        logger.warning(f"[ImageHost] Cloudinary upload failed: {e}")
    return None


def upload_image_to_host(image_path: str) -> str | None:
    """
    Upload a local image file to a free public host.
    Returns the public HTTPS URL string, or None if all attempts fail.

    Chain: Cloudinary (PRIMARY) -> Catbox -> 0x0.st
    Cloudinary is first because it's permanent, configured, and never goes down.
    Anonymous hosts (Catbox/0x0.st) silently fail and cause blank Pinterest pins.
    """
    # If already a public URL, no upload needed
    if image_path and (image_path.startswith("http://") or image_path.startswith("https://")):
        return image_path

    # Pre-flight: ensure the file actually exists
    if not os.path.exists(image_path):
        logger.error(
            f"[ImageHost] File not found — cannot upload: '{image_path}'. "
            f"This usually means Render restarted and wiped the ephemeral FS. "
            f"The scheduler should have re-downloaded it; check resurrection logs."
        )
        return None

    # 1. PRIMARY: Cloudinary (permanent CDN, already configured)
    url = _upload_to_cloudinary(image_path)
    if url:
        return url

    # 2. Fallback: Catbox.moe
    try:
        logger.info(f"[ImageHost] Cloudinary unavailable — trying Catbox: {image_path}")
        with open(image_path, "rb") as f:
            res = requests.post(
                _CATBOX_URL,
                data={"reqtype": "fileupload"},
                files={"fileToUpload": f},
                timeout=20,
            )
        if res.status_code == 200 and res.text.startswith("https://"):
            url = res.text.strip()
            logger.info(f"[ImageHost] Catbox upload success: {url}")
            return url
        else:
            logger.warning(
                f"[ImageHost] Catbox returned unexpected: {res.status_code} {res.text[:100]}"
            )
    except Exception as e:
        logger.warning(f"[ImageHost] Catbox upload failed: {e}")

    # 3. Final fallback: 0x0.st
    try:
        logger.info(f"[ImageHost] Trying 0x0.st: {image_path}")
        with open(image_path, "rb") as f:
            res = requests.post(
                _NULLPOINTER_URL,
                files={"file": f},
                timeout=20,
            )
        if res.status_code == 200 and res.text.strip().startswith("https://"):
            url = res.text.strip()
            logger.info(f"[ImageHost] 0x0.st upload success: {url}")
            return url
        else:
            logger.warning(
                f"[ImageHost] 0x0.st returned: {res.status_code} {res.text[:100]}"
            )
    except Exception as e:
        logger.warning(f"[ImageHost] 0x0.st upload failed: {e}")

    logger.error("[ImageHost] All upload hosts failed. Cannot get public image URL.")
    return None
