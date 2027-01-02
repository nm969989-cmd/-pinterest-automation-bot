"""
involve_asia.py — Involve Asia Publisher API Client & SEA Geo-Routing
======================================================================
Provides:
  1. Bearer token authentication against https://api.involve.asia/api/authenticate
  2. Live conversion / commission sync for /revenue & /clicks in Telegram
  3. Dynamic deeplink generation (when API Key + Secret are approved)
  4. Geo-targeted Shopee offer resolution for MY, SG, PH, and ID visitors
"""

import datetime
import time
import requests
from logger import get_logger
import config

logger = get_logger(__name__)

INVOLVE_API_BASE = "https://api.involve.asia/api"

# In-memory caches to keep Telegram & Flask endpoints fast
_token_cache = {"token": "", "expires_at": 0.0}
_conv_cache = {"key": "", "data": None, "fetched_at": 0.0}

SHOPEE_COUNTRY_META = {
    "MY": ("shopee_my", "Shopee Malaysia (RM)", "INVOLVE_ASIA_SHOPEE_MY_URL", "https://shopee.com.my"),
    "SG": ("shopee_sg", "Shopee Singapore (S$)", "INVOLVE_ASIA_SHOPEE_SG_URL", "https://shopee.sg"),
    "PH": ("shopee_ph", "Shopee Philippines (₱)", "INVOLVE_ASIA_SHOPEE_PH_URL", "https://shopee.ph"),
    "ID": ("shopee_id", "Shopee Indonesia (Rp)", "INVOLVE_ASIA_SHOPEE_ID_URL", "https://shopee.co.id"),
}


def has_api_credentials() -> bool:
    """Return True when both Involve Asia API key and secret are configured."""
    key = (getattr(config, "INVOLVE_ASIA_API_KEY", "") or "").strip()
    secret = (getattr(config, "INVOLVE_ASIA_API_SECRET", "") or "").strip()
    return bool(key and secret)


def get_shopee_country_offer(country_code: str = "", explicit_merchant: str = "") -> tuple[str, str, str]:
    """
    Resolve geo-targeted Shopee offer for MY, SG, PH, ID.
    Returns (merchant_key, button_label, tracking_url).
    Returns ("", "", "") if not enabled or no matching URL is configured.
    """
    if not getattr(config, "INVOLVE_ASIA_ENABLED", True):
        return "", "", ""

    cc = (country_code or "").strip().upper()
    em = (explicit_merchant or "").strip().lower()
    if em.startswith("shopee_") and len(em) == 9:
        em_cc = em[-2:].upper()
        if cc and cc != em_cc:
            # Never misroute a known non-matching country (e.g. US/JP) to Shopee SG/MY/PH/ID
            return "", "", ""
        cc = em_cc

    if cc not in SHOPEE_COUNTRY_META:
        return "", "", ""

    m_key, label, cfg_attr, _ = SHOPEE_COUNTRY_META[cc]
    try:
        from runtime_config import get_effective_shopee_url
        url = get_effective_shopee_url(cc)
    except Exception:
        url = (getattr(config, cfg_attr, "") or "").strip()
    if not url:
        return "", "", ""
    return m_key, label, url


def count_configured_shopee_countries() -> int:
    """Count how many of MY, SG, PH, ID have a Shopee Involve Asia URL configured."""
    count = 0
    for cc, (_, _, cfg_attr, _) in SHOPEE_COUNTRY_META.items():
        try:
            from runtime_config import get_effective_shopee_url
            url = get_effective_shopee_url(cc)
        except Exception:
            url = (getattr(config, cfg_attr, "") or "").strip()
        if url:
            count += 1
    return count


def _authenticate(force: bool = False) -> str:
    """Authenticate with Involve Asia API and return a cached Bearer token."""
    if not has_api_credentials():
        return ""

    now = time.time()
    if not force and _token_cache["token"] and now < _token_cache["expires_at"]:
        return _token_cache["token"]

    key = (getattr(config, "INVOLVE_ASIA_API_KEY", "") or "").strip()
    secret = (getattr(config, "INVOLVE_ASIA_API_SECRET", "") or "").strip()
    try:
        resp = requests.post(
            f"{INVOLVE_API_BASE}/authenticate",
            data={"secret": secret, "key": key},
            timeout=10,
        )
        payload = resp.json() if resp.content else {}
        data_obj = payload.get("data")
        token = (
            (data_obj.get("token") if isinstance(data_obj, dict) else "")
            or payload.get("token")
            or ""
        )
        if resp.ok and token:
            _token_cache["token"] = token
            _token_cache["expires_at"] = now + 3300  # Refresh every 55 min
            return token
        logger.warning(f"[InvolveAsia] Auth failed ({resp.status_code}): {payload.get('message', resp.text[:150])}")
    except Exception as e:
        logger.warning(f"[InvolveAsia] Auth error: {e}")
    return ""


def generate_deeplink(target_url: str, offer_id: str = "", property_id: str = "") -> str:
    """
    Generate a tracked Involve Asia deeplink via API when API credentials are set.
    Returns empty string if API credentials are missing or the offer rejects deeplinking.
    """
    token = _authenticate()
    if not token or not target_url:
        return ""

    prop_id = (property_id or getattr(config, "INVOLVE_ASIA_PROPERTY_ID", "") or "").strip()
    data = {"url": target_url}
    if offer_id:
        data["offer_id"] = str(offer_id)
    if prop_id:
        data["property_id"] = prop_id

    try:
        resp = requests.post(
            f"{INVOLVE_API_BASE}/deeplink/generate",
            headers={"Authorization": f"Bearer {token}"},
            data=data,
            timeout=10,
        )
        payload = resp.json() if resp.content else {}
        d = payload.get("data")
        if not isinstance(d, dict):
            d = {}
        if resp.ok:
            return d.get("tracking_link") or d.get("shortened") or d.get("url") or ""
    except Exception as e:
        logger.debug(f"[InvolveAsia] Deeplink generate error: {e}")
    return ""


def fetch_conversions(days: int = 30, use_cache: bool = True) -> dict:
    """
    Fetch recent conversions & commissions from Involve Asia API.
    Returns dict with keys: ok, conversions, approved_commission, pending_commission,
    currency, error.
    """
    if not has_api_credentials():
        return {"ok": False, "error": "API credentials not configured"}

    cache_key = f"conv_{days}"
    now = time.time()
    if use_cache and _conv_cache["key"] == cache_key and _conv_cache["data"] and (now - _conv_cache["fetched_at"] < 600):
        return _conv_cache["data"]

    token = _authenticate()
    if not token:
        return {"ok": False, "error": "Authentication failed"}

    end_dt = datetime.datetime.utcnow().date()
    start_dt = end_dt - datetime.timedelta(days=max(1, days))

    try:
        resp = requests.post(
            f"{INVOLVE_API_BASE}/conversions/all",
            headers={"Authorization": f"Bearer {token}"},
            data={
                "start_date": start_dt.strftime("%Y-%m-%d"),
                "end_date": end_dt.strftime("%Y-%m-%d"),
                "page": 1,
                "limit": 100,
            },
            timeout=12,
        )
        payload = resp.json() if resp.content else {}
        if not resp.ok:
            return {"ok": False, "error": payload.get("message") or f"HTTP {resp.status_code}"}

        data_obj = payload.get("data")
        if isinstance(data_obj, dict):
            rows = data_obj.get("data") or []
        elif isinstance(data_obj, list):
            rows = data_obj
        else:
            rows = []
        if not isinstance(rows, list):
            rows = []

        approved = 0.0
        pending = 0.0
        currency = "USD"
        for row in rows:
            if not isinstance(row, dict):
                continue
            status = str(row.get("conversion_status") or row.get("status") or "").lower()
            raw_comm = row.get("payout") or row.get("commission") or row.get("adv_commission") or 0
            try:
                comm = float(raw_comm)
            except (TypeError, ValueError):
                comm = 0.0
            if row.get("currency"):
                currency = str(row["currency"]).upper()
            if "approv" in status:
                approved += comm
            elif "reject" not in status and "declin" not in status:
                pending += comm

        result = {
            "ok": True,
            "conversions": len(rows),
            "approved_commission": round(approved, 2),
            "pending_commission": round(pending, 2),
            "currency": currency,
            "error": "",
        }
        _conv_cache["key"] = cache_key
        _conv_cache["data"] = result
        _conv_cache["fetched_at"] = now
        return result
    except Exception as e:
        logger.warning(f"[InvolveAsia] fetch_conversions failed: {e}")
        return {"ok": False, "error": str(e)}
