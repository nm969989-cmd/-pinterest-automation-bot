"""
ia_matcher.py — Involve Asia / Shopee / AliExpress Link Matcher
================================================================
Selects the best regional affiliate URL for a visitor's country code.
Cleanly falls back to configured `invl.me` shortlinks until Involve Asia
API credentials (`INVOLVE_ASIA_API_KEY` + `INVOLVE_ASIA_API_SECRET`) are set.
"""

import os
import sys
import urllib.parse

_SHOPEE_ENV_BY_CC = {
    "MY": "INVOLVE_ASIA_SHOPEE_MY_URL",
    "SG": "INVOLVE_ASIA_SHOPEE_SG_URL",
    "PH": "INVOLVE_ASIA_SHOPEE_PH_URL",
    "ID": "INVOLVE_ASIA_SHOPEE_ID_URL",
}


def match_involve_asia_link(country_code: str, anime_name: str = "") -> dict:
    """
    Match a visitor country_code to a regional Involve Asia affiliate link.
    Returns: {"merchant": str, "url": str, "deep_linked": bool}.
    """
    cc = (country_code or "").strip().upper()
    anime = (anime_name or "").strip()

    shopee_env = _SHOPEE_ENV_BY_CC.get(cc, "")
    shopee_url = (os.environ.get(shopee_env, "") if shopee_env else "").strip()
    aliexpress_url = os.environ.get("INVOLVE_ASIA_ALIEXPRESS_URL", "").strip()
    api_key = os.environ.get("INVOLVE_ASIA_API_KEY", "").strip()
    api_secret = os.environ.get("INVOLVE_ASIA_API_SECRET", "").strip()

    merchant = "none"
    base_link = ""

    if shopee_url:
        merchant = f"shopee_{cc.lower()}"
        base_link = shopee_url
    elif aliexpress_url:
        merchant = "aliexpress"
        base_link = aliexpress_url

    if not base_link:
        return {"merchant": merchant, "url": "", "deep_linked": False}

    deep_linked = False
    final_url = base_link

    # If live API credentials exist and anime_name is provided, attach a safe search hint
    # on non-shortlink destinations (shortlinks like invl.me stay untouched to preserve tracking).
    if api_key and api_secret and anime:
        host = (urllib.parse.urlparse(base_link).netloc or "").lower()
        if "invl.me" not in host and "involve.asia" not in host:
            q = urllib.parse.quote_plus(f"{anime} anime")
            sep = "&" if "?" in base_link else "?"
            final_url = f"{base_link}{sep}q={q}"
            deep_linked = True

    return {
        "merchant": merchant,
        "url": final_url,
        "deep_linked": deep_linked,
    }


if __name__ == "__main__":
    cc_arg = sys.argv[1] if len(sys.argv) > 1 else "MY"
    anime_arg = sys.argv[2] if len(sys.argv) > 2 else "Naruto"
    out = match_involve_asia_link(cc_arg, anime_arg)
    tag = "[OK]" if out["url"] else "[WARN]"
    print(f"{tag} cc={cc_arg} merchant={out['merchant']} deep_linked={out['deep_linked']} url={out['url']}")
    print(f"[SUMMARY] matched={bool(out['url'])} merchant={out['merchant']} deep_linked={out['deep_linked']}")
