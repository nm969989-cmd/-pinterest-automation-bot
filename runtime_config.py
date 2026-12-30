"""
runtime_config.py — Dynamic Runtime Config & Webhook Provider Helpers
=====================================================================
Provides live overrides stored in SQLite `bot_metadata` (automatically synced
to JSONBin via `jsonbin_sync.py`) so key bot settings can be updated from
Telegram without editing Render environment variables or redeploying.
"""

import datetime
import os
import threading
from logger import get_logger
import config

logger = get_logger(__name__)
_ifttt_counter_lock = threading.Lock()

# Keys persisted in SQLite bot_metadata
KEY_WEBHOOK_URL          = "runtime_webhook_url"
KEY_FALLBACK_WEBHOOK_URL = "runtime_fallback_webhook_url"
KEY_BRIDGE_MODE          = "runtime_bridge_mode"
KEY_AD_DIRECT_URL        = "runtime_ad_direct_url"
KEY_IFTTT_MAX_DAILY      = "runtime_ifttt_max_daily"
KEY_DOMAIN_VERIFY        = "runtime_pinterest_domain_verify"
KEY_ALIEXPRESS_URL       = "runtime_aliexpress_url"
KEY_SHOPEE_URL_PREFIX    = "runtime_shopee_url_"
KEY_EARNKARO_IN_URL      = "runtime_earnkaro_in_url"
KEY_CUELINKS_URL         = "runtime_cuelinks_url"
KEY_GRABCASH_URL         = "runtime_grabcash_url"
KEY_EXTRAPE_URL          = "runtime_extrape_url"
KEY_IMPACT_GLOBAL_URL    = "runtime_impact_global_url"
KEY_EARNKARO_PROFIT_INR  = "runtime_earnkaro_profit_inr"
KEY_EARNKARO_PROFIT_AT   = "runtime_earnkaro_profit_updated"

IFTTT_FREE_MONTHLY_CREDITS = 1000
IFTTT_CREDITS_PER_PIN = 40  # 20 trigger + 20 action


def _ist_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(hours=5, minutes=30)


def get_setting(key: str, default: str = "") -> str:
    """Read a runtime setting from SQLite bot_metadata, falling back to default."""
    try:
        from database import get_metadata
        val = get_metadata(key, "")
        if val is not None and str(val).strip() != "":
            return str(val).strip()
    except Exception:
        pass
    return default


def set_setting(key: str, value: str, sync: bool = True) -> None:
    """Persist a runtime setting in SQLite bot_metadata and optionally sync to JSONBin."""
    try:
        from database import set_metadata
        set_metadata(key, str(value if value is not None else ""))
    except Exception as e:
        logger.warning(f"[RuntimeConfig] Failed to save '{key}': {e}")
        return

    if sync:
        try:
            import jsonbin_sync
            jsonbin_sync.trigger_cloud_sync_now(min_interval_sec=5)
        except Exception as e:
            logger.debug(f"[RuntimeConfig] Cloud sync skipped for '{key}': {e}")


def get_effective_webhook_url() -> str:
    """Return the active primary webhook URL (Telegram override first, else env/config)."""
    override = get_setting(KEY_WEBHOOK_URL, "")
    if override == "__CLEARED__":
        return ""
    if override:
        return override
    return (getattr(config, "MAKE_WEBHOOK_URL", "") or os.getenv("MAKE_WEBHOOK_URL", "")).strip()


def get_effective_fallback_webhook_url() -> str:
    """Return the backup webhook URL used when primary fails or hits daily credit cap."""
    override = get_setting(KEY_FALLBACK_WEBHOOK_URL, "")
    if override == "__CLEARED__":
        return ""
    if override:
        return override
    return (getattr(config, "FALLBACK_WEBHOOK_URL", "") or os.getenv("FALLBACK_WEBHOOK_URL", "")).strip()


def is_ifttt_webhook(url: str = "") -> bool:
    """Return True if the given (or effective) webhook URL points to IFTTT."""
    target = (url if url != "" else get_effective_webhook_url()).lower()
    return "maker.ifttt.com" in target or "ifttt.com" in target or "ifttt.ai" in target


def get_webhook_provider_name(url: str = "") -> str:
    """Return a friendly provider label for the active webhook URL."""
    target = (url if url != "" else get_effective_webhook_url()).lower()
    if not target:
        return "None"
    if "maker.ifttt.com" in target or "ifttt." in target:
        return "IFTTT"
    if "make.com" in target or "integromat.com" in target:
        return "Make.com"
    if "zapier.com" in target:
        return "Zapier"
    return "Custom Webhook"


def get_effective_bridge_mode() -> bool:
    """Return active Bridge Mode boolean (Telegram override first, else env/config)."""
    override = get_setting(KEY_BRIDGE_MODE, "").lower()
    if override in ("true", "1", "yes", "on"):
        return True
    if override in ("false", "0", "no", "off"):
        return False
    return bool(getattr(config, "BRIDGE_MODE_ENABLED", False))


def get_effective_ad_direct_url() -> str:
    """Return active direct ad link URL (Telegram override first, else env/config)."""
    override = get_setting(KEY_AD_DIRECT_URL, "")
    if override == "__CLEARED__":
        return ""
    if override:
        return override
    return (getattr(config, "BRIDGE_AD_DIRECT_URL", "") or os.getenv("BRIDGE_AD_DIRECT_URL", "")).strip()


def get_effective_domain_verify() -> str:
    """Return Pinterest p:domain_verify token (Telegram override first, else env, else default)."""
    override = get_setting(KEY_DOMAIN_VERIFY, "")
    if override == "__CLEARED__":
        return ""
    if override:
        return override
    return os.getenv("PINTEREST_DOMAIN_VERIFY", "10d6d319b71e48d4387800bf0e73e624").strip()


def get_effective_aliexpress_url() -> str:
    """Return active Involve Asia AliExpress URL (Telegram override first, else env/config)."""
    override = get_setting(KEY_ALIEXPRESS_URL, "")
    if override == "__CLEARED__":
        return ""
    if override:
        return override
    return (getattr(config, "INVOLVE_ASIA_ALIEXPRESS_URL", "") or os.getenv("INVOLVE_ASIA_ALIEXPRESS_URL", "")).strip()


def get_effective_shopee_url(country_code: str) -> str:
    """Return active Shopee SEA URL for MY/SG/PH/ID (Telegram override first, else env/config)."""
    cc = (country_code or "").strip().upper()
    if cc not in ("MY", "SG", "PH", "ID"):
        return ""
    override = get_setting(f"{KEY_SHOPEE_URL_PREFIX}{cc.lower()}", "")
    if override == "__CLEARED__":
        return ""
    if override:
        return override
    env_key = f"INVOLVE_ASIA_SHOPEE_{cc}_URL"
    return (getattr(config, env_key, "") or os.getenv(env_key, "")).strip()


def get_effective_earnkaro_url() -> str:
    """Return active EarnKaro India-only profit link (Telegram override first, else env/config)."""
    override = get_setting(KEY_EARNKARO_IN_URL, "")
    if override == "__CLEARED__":
        return ""
    if override:
        return override
    return (getattr(config, "EARNKARO_IN_URL", "") or os.getenv("EARNKARO_IN_URL", "")).strip()


def get_effective_cuelinks_url() -> str:
    """Return active Cuelinks affiliate link (Telegram override first, else env/config)."""
    override = get_setting(KEY_CUELINKS_URL, "")
    if override == "__CLEARED__":
        return ""
    if override:
        return override
    return (getattr(config, "CUELINKS_URL", "") or os.getenv("CUELINKS_URL", "")).strip()


def get_effective_grabcash_url() -> str:
    """Return active GrabCash affiliate link (Telegram override first, else env/config)."""
    override = get_setting(KEY_GRABCASH_URL, "")
    if override == "__CLEARED__":
        return ""
    if override:
        return override
    return (getattr(config, "GRABCASH_URL", "") or os.getenv("GRABCASH_URL", "")).strip()


def get_effective_extrape_url() -> str:
    """Return active ExtraPe India affiliate link (Telegram override first, else env/config)."""
    override = get_setting(KEY_EXTRAPE_URL, "")
    if override == "__CLEARED__":
        return ""
    if override:
        return override
    return (getattr(config, "EXTRAPE_URL", "") or os.getenv("EXTRAPE_URL", "")).strip()


def get_effective_impact_url() -> str:
    """Return active Impact/Global anime partner link (Telegram override first, else env/config)."""
    override = get_setting(KEY_IMPACT_GLOBAL_URL, "")
    if override == "__CLEARED__":
        return ""
    if override:
        return override
    return (getattr(config, "IMPACT_GLOBAL_URL", "") or os.getenv("IMPACT_GLOBAL_URL", "")).strip()


def get_earnkaro_profit() -> tuple[float | None, str]:
    """Return (saved_profit_inr, updated_ist_str) from /setekprofit, or (None, '')."""
    return get_india_profit("earnkaro")


def set_earnkaro_profit(amount: float) -> str:
    """Persist real user-logged EarnKaro ₹ profit with IST timestamp."""
    return set_india_profit("earnkaro", amount)


_INDIA_PROFIT_KEYS = {
    "earnkaro": (KEY_EARNKARO_PROFIT_INR, KEY_EARNKARO_PROFIT_AT),
    "grabcash": ("runtime_grabcash_profit_inr", "runtime_grabcash_profit_updated"),
    "extrape": ("runtime_extrape_profit_inr", "runtime_extrape_profit_updated"),
    "cuelinks": ("runtime_cuelinks_profit_inr", "runtime_cuelinks_profit_updated"),
}


def get_india_profit(platform: str) -> tuple[float | None, str]:
    """Return (saved_profit_inr, updated_ist_str) for earnkaro/grabcash/cuelinks."""
    pair = _INDIA_PROFIT_KEYS.get((platform or "").strip().lower())
    if not pair:
        return None, ""
    raw = (get_setting(pair[0], "") or "").strip()
    if not raw or raw == "__CLEARED__":
        return None, ""
    try:
        val = float(raw)
    except ValueError:
        return None, ""
    return val, (get_setting(pair[1], "") or "").strip()


def set_india_profit(platform: str, amount: float) -> str:
    """Persist real user-logged ₹ profit for earnkaro/grabcash/cuelinks with IST timestamp."""
    pair = _INDIA_PROFIT_KEYS.get((platform or "").strip().lower())
    if not pair:
        raise ValueError(f"Unsupported platform: {platform}")
    ts = _ist_now().strftime("%d %b %Y %H:%M IST")
    set_setting(pair[0], f"{float(amount):.2f}")
    set_setting(pair[1], ts)
    return ts


def clear_india_profit(platform: str) -> None:
    """Clear saved ₹ profit for earnkaro/grabcash/cuelinks."""
    pair = _INDIA_PROFIT_KEYS.get((platform or "").strip().lower())
    if not pair:
        raise ValueError(f"Unsupported platform: {platform}")
    set_setting(pair[0], "__CLEARED__")
    set_setting(pair[1], "")


def get_all_india_profits() -> dict:
    """Return dict of real logged ₹ profits for all India UPI/bank platforms + sum."""
    out = {}
    total = 0.0
    any_logged = False
    for name in ("earnkaro", "grabcash", "extrape", "cuelinks"):
        val, ts = get_india_profit(name)
        out[name] = (val, ts)
        if val is not None:
            total += val
            any_logged = True
    out["total_inr"] = round(total, 2) if any_logged else None
    return out


KEY_ANIME_IN_LINKS = "runtime_anime_in_links"


def list_anime_in_links() -> dict:
    """Return dict mapping lowercase anime keyword -> {'earnkaro': url, 'grabcash': url}."""
    import json as _json
    raw = (get_setting(KEY_ANIME_IN_LINKS, "") or "").strip()
    if not raw:
        return {}
    try:
        data = _json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_anime_in_link(anime_name: str, merchant: str) -> str:
    """Return per-anime India deep link (exact match first, then substring match), else ''."""
    key = (anime_name or "").strip().lower()
    m = (merchant or "").strip().lower()
    if not key or m not in ("earnkaro", "grabcash"):
        return ""
    mapping = list_anime_in_links()
    if not mapping:
        return ""
    entry = mapping.get(key)
    if isinstance(entry, dict) and entry.get(m):
        return str(entry[m]).strip()
    for kw, ent in sorted(mapping.items(), key=lambda x: -len(x[0])):
        if kw and kw in key and isinstance(ent, dict) and ent.get(m):
            return str(ent[m]).strip()
    return ""


def set_anime_in_link(anime_name: str, merchant: str, url: str) -> None:
    """Save or clear a per-anime EarnKaro/GrabCash deep link."""
    import json as _json
    key = (anime_name or "").strip().lower()
    m = (merchant or "").strip().lower()
    if not key:
        raise ValueError("anime_name cannot be empty")
    mapping = list_anime_in_links()
    if m == "clear":
        mapping.pop(key, None)
    else:
        if m not in ("earnkaro", "grabcash"):
            raise ValueError("merchant must be earnkaro, grabcash, or clear")
        entry = mapping.get(key)
        if not isinstance(entry, dict):
            entry = {}
        if not url or url.lower() in ("clear", "off", "none", "reset"):
            entry.pop(m, None)
        else:
            entry[m] = url.strip()
        if entry:
            mapping[key] = entry
        else:
            mapping.pop(key, None)
    set_setting(KEY_ANIME_IN_LINKS, _json.dumps(mapping, ensure_ascii=False))


KEY_CAT_IN_LINKS = "cat_in_links"
VALID_MERCH_CATEGORIES = ("hoodies", "dresses", "keychains", "wall-stickers", "wall-paint", "desk-setup")


def list_cat_in_links() -> dict:
    """Return dict mapping merch category -> {'earnkaro': url, 'grabcash': url}."""
    import json as _json
    raw = (get_setting(KEY_CAT_IN_LINKS, "") or "").strip()
    if not raw:
        return {}
    try:
        data = _json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_cat_in_link(category: str, merchant: str) -> str:
    """Return per-category India deep link for earnkaro/grabcash, else ''."""
    cat = (category or "").strip().lower()
    m = (merchant or "").strip().lower()
    if not cat or cat not in VALID_MERCH_CATEGORIES or m not in ("earnkaro", "grabcash"):
        return ""
    mapping = list_cat_in_links()
    entry = mapping.get(cat)
    if isinstance(entry, dict) and entry.get(m):
        return str(entry[m]).strip()
    return ""


def set_cat_in_link(category: str, merchant: str, url: str) -> None:
    """Save or clear a per-category EarnKaro/GrabCash deep link."""
    import json as _json
    cat = (category or "").strip().lower()
    m = (merchant or "").strip().lower()
    if cat not in VALID_MERCH_CATEGORIES:
        raise ValueError(f"category must be one of {', '.join(VALID_MERCH_CATEGORIES)}")
    mapping = list_cat_in_links()
    if m == "clear":
        mapping.pop(cat, None)
    else:
        if m not in ("earnkaro", "grabcash"):
            raise ValueError("merchant must be earnkaro, grabcash, or clear")
        entry = mapping.get(cat)
        if not isinstance(entry, dict):
            entry = {}
        if not url or url.lower() in ("clear", "off", "none", "reset"):
            entry.pop(m, None)
        else:
            entry[m] = url.strip()
        if entry:
            mapping[cat] = entry
        else:
            mapping.pop(cat, None)
    set_setting(KEY_CAT_IN_LINKS, _json.dumps(mapping, ensure_ascii=False))


def get_ifttt_max_pins_per_day() -> int:
    """Return max IFTTT pins allowed per IST day (default 1 to protect free 1,000 credits/mo)."""
    raw = get_setting(KEY_IFTTT_MAX_DAILY, "")
    if raw:
        try:
            return max(0, min(25, int(raw)))
        except ValueError:
            pass
    try:
        return max(0, min(25, int(os.getenv("IFTTT_MAX_PINS_PER_DAY", "1"))))
    except ValueError:
        return 1


def get_ifttt_usage() -> dict:
    """Return today's and this month's IFTTT pin counts and estimated free-tier budget."""
    now = _ist_now()
    day_key = f"ifttt_count_{now.strftime('%Y-%m-%d')}"
    month_key = f"ifttt_month_{now.strftime('%Y-%m')}"
    try:
        today_cnt = int(get_setting(day_key, "0") or 0)
    except ValueError:
        today_cnt = 0
    try:
        month_cnt = int(get_setting(month_key, "0") or 0)
    except ValueError:
        month_cnt = 0

    max_monthly_pins = IFTTT_FREE_MONTHLY_CREDITS // IFTTT_CREDITS_PER_PIN  # 25
    return {
        "today": today_cnt,
        "daily_cap": get_ifttt_max_pins_per_day(),
        "month": month_cnt,
        "monthly_cap": max_monthly_pins,
        "credits_used_est": month_cnt * IFTTT_CREDITS_PER_PIN,
        "credits_limit": IFTTT_FREE_MONTHLY_CREDITS,
    }


def record_ifttt_pin_sent() -> dict:
    """Increment IFTTT daily and monthly counters after a successful trigger."""
    with _ifttt_counter_lock:
        now = _ist_now()
        day_key = f"ifttt_count_{now.strftime('%Y-%m-%d')}"
        month_key = f"ifttt_month_{now.strftime('%Y-%m')}"
        usage = get_ifttt_usage()
        set_setting(day_key, str(usage["today"] + 1), sync=False)
        set_setting(month_key, str(usage["month"] + 1), sync=True)
        return get_ifttt_usage()
