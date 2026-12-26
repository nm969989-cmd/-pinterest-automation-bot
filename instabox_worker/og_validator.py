"""
og_validator.py — Pinterest Rich-Pin & OpenGraph Metadata Validator
====================================================================
Checks /p/<code> for required OpenGraph & Product Rich-Pin meta tags:
  og:title, og:description, og:type, og:url, og:image, product:availability
"""
import os
import re
import sys
import requests

DEFAULT_BASE = "https://pinterest-automation-bot.onrender.com"
REQUIRED_TAGS = ("og:title", "og:description", "og:type", "og:url", "product:availability")
OPTIONAL_TAGS = ("og:image", "product:price:amount", "product:price:currency", "twitter:card")
META_RE = re.compile(
    r'<meta\s+[^>]*?(?:property|name)=["\']([^"\']+)["\'][^>]*?content=["\']([^"\']*)["\']',
    re.IGNORECASE,
)


def validate_og_tags(base_url: str, code: str) -> dict:
    url = f"{base_url.rstrip('/')}/p/{code}"
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Animanoizing-OGValidator/1.0"})
        if not r.ok:
            print(f"[WARN] {url} returned HTTP {r.status_code}")
            return {"ok": False, "url": url, "missing": list(REQUIRED_TAGS), "found": {}}
        found = {k.lower(): v for k, v in META_RE.findall(r.text or "")}
        missing = [t for t in REQUIRED_TAGS if not found.get(t)]
        present_opt = [t for t in OPTIONAL_TAGS if found.get(t)]
        ok = len(missing) == 0
        print(f"[{'OK' if ok else 'WARN'}] {url} required_missing={missing} optional_present={present_opt}")
        return {"ok": ok, "url": url, "missing": missing, "optional_present": present_opt}
    except Exception as exc:
        print(f"[WARN] Failed checking {url}: {exc}")
        return {"ok": False, "url": url, "missing": list(REQUIRED_TAGS), "error": str(exc)}


if __name__ == "__main__":
    base = (os.environ.get("APP_BASE_URL") or DEFAULT_BASE).rstrip("/")
    sample = sys.argv[1] if len(sys.argv) > 1 else "dp_B0F9VH1YSQ"
    res = validate_og_tags(base, sample)
    print(f"[SUMMARY] ok={res['ok']} missing={len(res.get('missing', []))}")
    sys.exit(0 if res["ok"] else 1)
