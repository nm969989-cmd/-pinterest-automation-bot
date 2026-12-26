"""
InstaBox Burst Worker: verifies real product stock & prices with Playwright,
stores price history in SQLite (/data/prices.db), and syncs verified in-stock
deals to Render's protected POST /api/sync_deals endpoint.
"""
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

DB_PATH = os.environ.get("DB_PATH", "/data/prices.db")
WATCHLIST_PATH = os.environ.get("WATCHLIST_PATH", "watchlist.json")
RENDER_SYNC_URL = os.environ.get(
    "RENDER_SYNC_URL",
    "https://pinterest-automation-bot.onrender.com/api/sync_deals",
).strip()
SYNC_API_TOKEN = os.environ.get("SYNC_API_TOKEN", "").strip()

OUT_OF_STOCK_PATTERNS = (
    "currently unavailable",
    "out of stock",
    "temporarily out of stock",
    "sold out",
    "we couldn't find that page",
)
PRICE_RE = re.compile(r"(?:\$|₹|USD|INR)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)")


def init_db(db_path: str) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target_url TEXT NOT NULL,
            anime TEXT,
            title TEXT,
            price REAL,
            in_stock INTEGER NOT NULL,
            checked_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def get_previous_price(conn: sqlite3.Connection, target_url: str):
    row = conn.execute(
        """
        SELECT price FROM price_history
        WHERE target_url = ? AND price IS NOT NULL
        ORDER BY id DESC LIMIT 1
        """,
        (target_url,),
    ).fetchone()
    return row[0] if row else None


def extract_price(text: str):
    m = PRICE_RE.search(text or "")
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def load_watchlist(path: str) -> list[dict]:
    p = Path(path)
    if not p.exists():
        example = Path("watchlist.example.json")
        if example.exists():
            print(f"[INFO] {path} not found, falling back to {example}")
            return json.loads(example.read_text(encoding="utf-8"))
        print(f"[ERROR] No watchlist file found at {path}")
        return []
    return json.loads(p.read_text(encoding="utf-8"))


def check_products(items: list[dict], conn: sqlite3.Connection) -> list[dict]:
    verified_deals = []
    now = datetime.now(timezone.utc).isoformat()

    with sync_playwright() as p:
        exec_path = os.environ.get("CHROMIUM_EXECUTABLE_PATH", "").strip()
        if not exec_path and Path("/usr/bin/chromium").exists():
            exec_path = "/usr/bin/chromium"
        launch_kwargs = {"headless": True}
        if exec_path:
            launch_kwargs["executable_path"] = exec_path
        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            )
        )
        page = context.new_page()

        for item in items:
            url = str(item.get("target_url") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue

            anime = str(item.get("anime") or "Anime").strip()
            title = str(item.get("title") or "Anime Merch").strip()
            code = str(item.get("code") or "").strip()
            image_url = str(item.get("image_url") or "").strip()

            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=25000)
                status = resp.status if resp else 0
                body_text = (page.inner_text("body") or "")[:15000]
                lower = body_text.lower()

                in_stock = (200 <= status < 400) and not any(
                    pat in lower for pat in OUT_OF_STOCK_PATTERNS
                )
                price = extract_price(body_text)
                prev_price = get_previous_price(conn, url)

                conn.execute(
                    """
                    INSERT INTO price_history (target_url, anime, title, price, in_stock, checked_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (url, anime, title, price, int(in_stock), now),
                )
                conn.commit()

                dropped = (prev_price is not None and price is not None and price < prev_price)
                print(
                    f"[CHECK] {anime} | status={status} | in_stock={in_stock} "
                    f"| price={price} | prev={prev_price} | drop={dropped}"
                )

                if in_stock:
                    verified_deals.append(
                        {
                            "code": code,
                            "anime": anime,
                            "title": title,
                            "target_url": url,
                            "image_url": image_url,
                            "price": price,
                            "prev_price": prev_price,
                            "in_stock": True,
                        }
                    )
            except Exception as exc:
                print(f"[WARN] Failed checking {url}: {exc}")

        browser.close()
    return verified_deals


def sync_to_render(deals: list[dict]) -> int:
    if not deals:
        print("[INFO] No verified in-stock deals to sync.")
        return 0
    if not SYNC_API_TOKEN:
        print("[WARN] SYNC_API_TOKEN not set; skipping Render sync (dry run).")
        return 0

    headers = {
        "Authorization": f"Bearer {SYNC_API_TOKEN}",
        "Content-Type": "application/json",
    }
    resp = requests.post(
        RENDER_SYNC_URL,
        headers=headers,
        json={"deals": deals},
        timeout=30,
    )
    print(f"[SYNC] HTTP {resp.status_code}: {resp.text[:300]}")
    return 0 if resp.ok else 1


def main() -> int:
    items = load_watchlist(WATCHLIST_PATH)
    if not items:
        return 1
    conn = init_db(DB_PATH)
    try:
        deals = check_products(items, conn)
        return sync_to_render(deals)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
