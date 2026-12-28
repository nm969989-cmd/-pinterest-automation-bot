"""
title_cleaner.py — Real Amazon /dp/ Title Cleanup (+ Optional OpenRouter AI)
============================================================================
Paginates ALL tracked_links via `next_offset`, finds rows with generic titles
("Anime", "Anime Merch", "Anime Merchandise", "Anime Art", "Unknown", etc.),
fetches the real Amazon product title via Playwright (blocking heavy assets),
optionally shortens messy titles (>90 chars) with OpenRouter AI if configured,
and posts updates to POST /api/sync_deals with refresh_title=True.
"""

import os
import re
import sys
import requests
from playwright.sync_api import sync_playwright

GENERIC_TITLES = {
    "",
    "anime",
    "anime merch",
    "anime merchandise",
    "anime art",
    "anime poster",
    "anime product",
    "unknown",
}
CAPTCHA_MARKERS = (
    "enter the characters you see below",
    "make sure you're not a robot",
    "sorry, we just need to make sure you're not a robot",
)
RENDER_LINKS_URL = os.environ.get(
    "RENDER_LINKS_URL",
    "https://pinterest-automation-bot.onrender.com/api/tracked_links",
).strip()
RENDER_SYNC_URL = os.environ.get(
    "RENDER_SYNC_URL",
    "https://pinterest-automation-bot.onrender.com/api/sync_deals",
).strip()
SYNC_API_TOKEN = os.environ.get("SYNC_API_TOKEN", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
MAX_CLEAN = max(1, min(30, int(os.environ.get("MAX_CLEAN_TITLES", "12"))))


def _is_generic(title: str) -> bool:
    return (title or "").strip().lower() in GENERIC_TITLES


def _rule_clean_title(raw: str) -> str:
    t = re.sub(r"\s+", " ", (raw or "").strip())
    for marker in (": Amazon.com", ": Amazon.de", ": Amazon.in", ": Amazon.co.uk", " | Amazon"):
        if marker in t:
            t = t.split(marker, 1)[0].strip()
    t = t.strip(" -|:,")
    if len(t) > 95:
        t = t[:95].rsplit(" ", 1)[0].strip()
    return t


def _ai_shorten_title(title: str) -> str:
    if not OPENROUTER_API_KEY or len(title) <= 85:
        return title
    try:
        r = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": "meta-llama/llama-3.2-3b-instruct:free",
                "messages": [
                    {
                        "role": "system",
                        "content": "Shorten this anime product title to 6-12 crisp words for Pinterest SEO. Output only the title.",
                    },
                    {"role": "user", "content": title[:220]},
                ],
                "max_tokens": 40,
            },
            timeout=12,
        )
        if r.ok:
            txt = (r.json()["choices"][0]["message"]["content"] or "").strip().strip('"').strip("'")
            if 6 <= len(txt) <= 100:
                return txt
    except Exception:
        pass
    return title


def _fetch_all_links() -> list[dict]:
    if not SYNC_API_TOKEN:
        return []
    out = []
    offset = 0
    for _ in range(20):
        r = requests.get(
            f"{RENDER_LINKS_URL}?limit=25&offset={offset}",
            headers={"Authorization": f"Bearer {SYNC_API_TOKEN}"},
            timeout=20,
        )
        if not r.ok:
            break
        try:
            data = r.json()
        except ValueError as exc:
            print(f"[WARN] Non-JSON response from tracked_links (offset={offset}): {exc}")
            break
        if not isinstance(data, dict):
            break
        rows = data.get("links") or []
        if not rows:
            break
        out.extend(rows)
        next_off = int(data.get("next_offset") or 0)
        if next_off == 0 or next_off <= offset:
            break
        offset = next_off
    return out


def run_title_cleaner() -> int:
    all_links = _fetch_all_links()
    targets = [
        lnk
        for lnk in all_links
        if _is_generic(lnk.get("title", "")) and "/dp/" in (lnk.get("target_url") or "")
    ][:MAX_CLEAN]

    print(f"[INFO] Loaded {len(all_links)} link(s); {len(targets)} generic /dp/ title(s) queued.")
    if not targets:
        print("[SUMMARY] updated=0 checked=0")
        return 0

    updates = []
    with sync_playwright() as p:
        exec_path = os.environ.get("CHROMIUM_EXECUTABLE_PATH", "").strip()
        if not exec_path and os.path.exists("/usr/bin/chromium"):
            exec_path = "/usr/bin/chromium"
        launch_kwargs = {"headless": True}
        if exec_path:
            launch_kwargs["executable_path"] = exec_path
        browser = p.chromium.launch(**launch_kwargs)
        page = browser.new_page(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            )
        )
        page.route(
            "**/*",
            lambda rt: rt.abort() if rt.request.resource_type in ("image", "media", "font") else rt.continue_(),
        )

        for item in targets:
            code = str(item.get("code") or "").strip()
            url = str(item.get("target_url") or "").strip()
            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=15000)
                if not resp or resp.status >= 400:
                    continue
                body = (page.inner_text("body") or "")[:4000].lower()
                if any(m in body for m in CAPTCHA_MARKERS):
                    print(f"[CAPTCHA] Skipped {code}")
                    continue
                raw_title = ""
                try:
                    el = page.locator("#productTitle")
                    if el.count() > 0:
                        raw_title = (el.first.text_content(timeout=1500) or "").strip()
                except Exception:
                    pass
                if not raw_title:
                    raw_title = page.title() or ""
                clean = _ai_shorten_title(_rule_clean_title(raw_title))
                if clean and not _is_generic(clean) and len(clean) >= 6:
                    updates.append({
                        "code": code,
                        "anime": item.get("anime") or "Anime",
                        "title": item.get("title") or "Anime Merch",
                        "matched_title": clean,
                        "target_url": url,
                        "in_stock": True,
                        "refresh_title": True,
                    })
                    print(f"[TITLE] {code} -> {clean}")
            except Exception as exc:
                print(f"[WARN] {code}: {exc}")

        browser.close()

    if not updates:
        print(f"[SUMMARY] updated=0 checked={len(targets)}")
        return 0

    if not SYNC_API_TOKEN:
        print(f"[WARN] DRY RUN: {len(updates)} title update(s) ready.")
        return 0

    resp = requests.post(
        RENDER_SYNC_URL,
        headers={"Authorization": f"Bearer {SYNC_API_TOKEN}", "Content-Type": "application/json"},
        json={"deals": updates},
        timeout=25,
    )
    print(f"[SYNC] HTTP {resp.status_code}: {resp.text[:300]}")
    print(f"[SUMMARY] updated={len(updates)} checked={len(targets)}")
    return 0 if resp.ok else 1


if __name__ == "__main__":
    sys.exit(run_title_cleaner())
