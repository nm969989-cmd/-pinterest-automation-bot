"""
lowprice_catalog.py — Curated Affordable Anime Merch Catalog (Amazon.in Direct /dp/)
=====================================================================================
Provides real, verified Amazon.in direct product pages (/dp/<ASIN>) across
the 5 core low-price impulse-buy categories:
  - hoodies       (₹809 – ₹1,381)
  - dresses       (cosplay / kimono / oversized tees ₹299 – ₹1,699)
  - keychains     (metal & acrylic bag charms)
  - wall-stickers (vinyl decals & 50-pc collage sticker packs ₹249 – ₹259)
  - wall-paint    (framed prints, split wall art & posters ₹379 – ₹389)

Every row carries:
  - A direct verified /dp/<ASIN> URL with the right storefront tag
    (animeasthet06-21 for Amazon.in, animeasthet-20 for Amazon.com)
  - A verified HTTP-200 official product image URL
  - Exact verified price + MRP discount ONLY when verified from live search
    (None otherwise — never fabricated prices).

Also holds `LEGACY_IMAGE_BACKFILL` so Render's SQLite `tracked_links` table
matches `animanoizing.pages.dev` inside AND outside 100%.
"""

TAG_IN = "animeasthet06-21"
TAG_US = "animeasthet-20"

# Verified HTTP-200 image backfill map for existing Render DB codes
LEGACY_IMAGE_BACKFILL = {
    "dp_B09X592PR7": "https://static.wixstatic.com/media/793711_9754bd70a4164538b6ccd7c0a04e18d1~mv2.jpg/v1/fill/w_1000,h_900,al_c,q_85,enc_avif,quality_auto/793711_9754bd70a4164538b6ccd7c0a04e18d1~mv2.jpg",
    "dp_B0B35KLFWG": "https://m.media-amazon.com/images/I/61oJFGdHzJL._AC_SY300_SX300_QL70_FMwebp_.jpg",
    "dp_B00G21S5SK": "https://m.media-amazon.com/images/I/61F07sSzKOL._AC_UF1000,1000_QL80_.jpg",
    "dp_B0FGCMF13N": "https://figuya-media.com/cdn-cgi/image/width=1200,quality=75,format=auto,fit=scale-down/uploads/store/55d701f81611248daa88d63919455e53.jpg",
    "dp_B0DYK4HCNS": "https://m.media-amazon.com/images/I/71HUTaiufdL.jpg",
    "dp_B0HFLJFMZX": "https://m.media-amazon.com/images/I/91kz8Zh6U-L._AC_UF1000,1000_QL80_.jpg",
    "dp_B0GGY44NDV": "https://hachimonjiya.com/cdn/shop/files/gachiakuta_19_1200x1200.jpg?v=1784165097",
}

LOW_PRICE_ITEMS = [
    # ── Hoodies ───────────────────────────────────────────────────────────────
    {
        "code": "dp_B0C86793PS",
        "asin": "B0C86793PS",
        "target_url": f"https://www.amazon.in/dp/B0C86793PS?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "DUDEME One Piece Luffy Gear 5 Unisex 100% Cotton Anime Hoodie",
        "category": "hoodies",
        "image_url": "https://www.dudeme.in/cdn/shop/files/12_2e7299bf-6daa-4daf-9210-5fa7e316e3ad.jpg?v=1686990822",
        "last_price": 999.0,
        "prev_price": 2000.0,
        "drop_pct": 50.0,
        "is_price_drop": 1,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0G3PDDZ7P",
        "asin": "B0G3PDDZ7P",
        "target_url": f"https://www.amazon.in/dp/B0G3PDDZ7P?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Demon Slayer",
        "title": "Free Authority Official Demon Slayer Tanjiro Printed Charcoal Hoodie",
        "category": "hoodies",
        "image_url": "https://m.media-amazon.com/images/I/41c0tJyHX3L._SY445_SX342_QL70_ML2_.jpg",
        "last_price": 1381.0,
        "prev_price": 2499.0,
        "drop_pct": 45.0,
        "is_price_drop": 1,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0C3H8LDQR",
        "asin": "B0C3H8LDQR",
        "target_url": f"https://www.amazon.in/dp/B0C3H8LDQR?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Attack on Titan",
        "title": "DUDEME Attack on Titan Attack Titan Black Unisex Cotton Hoodie",
        "category": "hoodies",
        "image_url": "https://m.media-amazon.com/images/I/61vxv1F23mL._AC_UY1100_.jpg",
        "last_price": None,
        "prev_price": None,
        "drop_pct": 0.0,
        "is_price_drop": 0,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0C3H9LHY6",
        "asin": "B0C3H9LHY6",
        "target_url": f"https://www.amazon.in/dp/B0C3H9LHY6?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Attack on Titan",
        "title": "DUDEME AOT Armored Titan Unisex Anime Hoodie (100% Cotton)",
        "category": "hoodies",
        "image_url": "https://m.media-amazon.com/images/I/6141pYN2hdL.jpg",
        "last_price": None,
        "prev_price": None,
        "drop_pct": 0.0,
        "is_price_drop": 0,
        "price_currency": "INR",
    },
    # ── Dresses, Cosplay & Oversized Tees ─────────────────────────────────────
    {
        "code": "dp_B0F6KR6NDR",
        "asin": "B0F6KR6NDR",
        "target_url": f"https://www.amazon.in/dp/B0F6KR6NDR?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Anime",
        "title": "REAL DAY Cotton Oversized Anime T-Shirt (Black Streetwear)",
        "category": "dresses",
        "image_url": "https://m.media-amazon.com/images/I/61H6ba0RcrL._AC_UY1100_.jpg",
        "last_price": 299.0,
        "prev_price": 799.0,
        "drop_pct": 63.0,
        "is_price_drop": 1,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0GM6JFNGX",
        "asin": "B0GM6JFNGX",
        "target_url": f"https://www.amazon.in/dp/B0GM6JFNGX?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "TEESANIME Roronoa Zoro Oversized Baggy Fit Anime T-Shirt",
        "category": "dresses",
        "image_url": "https://m.media-amazon.com/images/I/61Tm-m1S6zL._AC_UY1100_.jpg",
        "last_price": 499.0,
        "prev_price": None,
        "drop_pct": 0.0,
        "is_price_drop": 0,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0CQNZBTRQ",
        "asin": "B0CQNZBTRQ",
        "target_url": f"https://www.amazon.in/dp/B0CQNZBTRQ?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "PATPAT Akatsuki Itachi Cloak 4-Pc Anime Cosplay Dress Set",
        "category": "dresses",
        "image_url": "https://m.media-amazon.com/images/I/51RUxxyrRoL._AC_UL960_FMwebp_QL65_.jpg",
        "last_price": 1699.0,
        "prev_price": 2367.0,
        "drop_pct": 28.0,
        "is_price_drop": 1,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0FPJ1YNDR",
        "asin": "B0FPJ1YNDR",
        "target_url": f"https://www.amazon.in/dp/B0FPJ1YNDR?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Demon Slayer",
        "title": "Moalioi Anime Cosplay Adult Kimono Costume Dress Outfit",
        "category": "dresses",
        "image_url": "https://m.media-amazon.com/images/I/61fIiY9vTAL._SL1500_.jpg",
        "last_price": None,
        "prev_price": None,
        "drop_pct": 0.0,
        "is_price_drop": 0,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0C45FVB91",
        "asin": "B0C45FVB91",
        "target_url": f"https://www.amazon.com/dp/B0C45FVB91?tag={TAG_US}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Anime",
        "title": "C-ZOFEK Women Anime Off-Shoulder Cosplay Fishtail Dress",
        "category": "dresses",
        "image_url": "https://m.media-amazon.com/images/I/61OmE7hUh+L._AC_UY1000_.jpg",
        "last_price": None,
        "prev_price": None,
        "drop_pct": 0.0,
        "is_price_drop": 0,
        "price_currency": "USD",
    },
    # ── Keychains & Bag Charms ────────────────────────────────────────────────
    {
        "code": "dp_B0BBW7JP7T",
        "asin": "B0BBW7JP7T",
        "target_url": f"https://www.amazon.in/dp/B0BBW7JP7T?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "Skyuni Steel One Piece Straw Hat Metal Keychain (Luffy/Zoro/Sanji)",
        "category": "keychains",
        "image_url": "https://m.media-amazon.com/images/I/615cp+1LMxL._AC_UY1100_.jpg",
        "last_price": None,
        "prev_price": None,
        "drop_pct": 0.0,
        "is_price_drop": 0,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0GDRCQ4WJ",
        "asin": "B0GDRCQ4WJ",
        "target_url": f"https://www.amazon.in/dp/B0GDRCQ4WJ?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "Naruto 360° Rotating Alloy Metal Spin Keychain (Red Star)",
        "category": "keychains",
        "image_url": "https://m.media-amazon.com/images/I/51IeZjBNlWL._AC_UY1100_.jpg",
        "last_price": None,
        "prev_price": None,
        "drop_pct": 0.0,
        "is_price_drop": 0,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0G44S81LS",
        "asin": "B0G44S81LS",
        "target_url": f"https://www.amazon.in/dp/B0G44S81LS?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "Naruto Heavy-Duty Metal Anime Keychain & Bag Charm",
        "category": "keychains",
        "image_url": "https://m.media-amazon.com/images/I/51b30uWidSL._AC_UF1000,1000_QL80_.jpg",
        "last_price": None,
        "prev_price": None,
        "drop_pct": 0.0,
        "is_price_drop": 0,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0GPNQ2D7C",
        "asin": "B0GPNQ2D7C",
        "target_url": f"https://www.amazon.in/dp/B0GPNQ2D7C?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "Naruto Rotating Alloy Keychain (Black Inner Star Edition)",
        "category": "keychains",
        "image_url": "https://m.media-amazon.com/images/I/41hOQCbs5JL._AC_UY1100_.jpg",
        "last_price": None,
        "prev_price": None,
        "drop_pct": 0.0,
        "is_price_drop": 0,
        "price_currency": "INR",
    },
    # ── Wall Stickers & Vinyl Decals ──────────────────────────────────────────
    {
        "code": "dp_B0HJNLV2ZB",
        "asin": "B0HJNLV2ZB",
        "target_url": f"https://www.amazon.in/dp/B0HJNLV2ZB?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Anime",
        "title": "Anime 50-Piece 300 GSM Wall Collage Sticker Kit (4×6 Inch)",
        "category": "wall-stickers",
        "image_url": "https://m.media-amazon.com/images/I/91o68to1guL._AC_UF894,1000_QL80_.jpg",
        "last_price": 249.0,
        "prev_price": 599.0,
        "drop_pct": 58.0,
        "is_price_drop": 1,
        "price_currency": "INR",
    },
    {
        "code": "dp_B07F8QY2KR",
        "asin": "B07F8QY2KR",
        "target_url": f"https://www.amazon.in/dp/B07F8QY2KR?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "GADGETS WRAP Monkey D. Luffy Vinyl Anime Wall Decal Sticker",
        "category": "wall-stickers",
        "image_url": "https://m.media-amazon.com/images/I/71YXBWLIYjL.jpg",
        "last_price": 259.0,
        "prev_price": 1001.0,
        "drop_pct": 74.0,
        "is_price_drop": 1,
        "price_currency": "INR",
    },
    {
        "code": "dp_B09F2H9YQV",
        "asin": "B09F2H9YQV",
        "target_url": f"https://www.amazon.com/dp/B09F2H9YQV?tag={TAG_US}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Anime",
        "title": "Peel & Stick Japanese Anime Vinyl Wall Decal Mural Sticker",
        "category": "wall-stickers",
        "image_url": "https://m.media-amazon.com/images/I/71GEdxZrMpL._AC_UF894,1000_QL80_.jpg",
        "last_price": None,
        "prev_price": None,
        "drop_pct": 0.0,
        "is_price_drop": 0,
        "price_currency": "USD",
    },
    # ── Wall Paintings, Framed Prints & Split Art ─────────────────────────────
    {
        "code": "dp_B0H28R411M",
        "asin": "B0H28R411M",
        "target_url": f"https://www.amazon.in/dp/B0H28R411M?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Anime",
        "title": "Fixandfurnish Framed Japanese Anime Landscape Wall Painting (12×18\")",
        "category": "wall-paint",
        "image_url": "https://m.media-amazon.com/images/I/71PSmKlx9pL._AC_UF894,1000_QL80_.jpg",
        "last_price": 379.0,
        "prev_price": 499.0,
        "drop_pct": 24.0,
        "is_price_drop": 1,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0FFSJPWT8",
        "asin": "B0FFSJPWT8",
        "target_url": f"https://www.amazon.in/dp/B0FFSJPWT8?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Fairy Tail",
        "title": "BLINKART Erza Scarlet Fairy Tail Framed A4 Wall Painting",
        "category": "wall-paint",
        "image_url": "https://m.media-amazon.com/images/I/419CsYJyOoL._QL92_SH45_SS200_.jpg",
        "last_price": 389.0,
        "prev_price": 799.0,
        "drop_pct": 51.0,
        "is_price_drop": 1,
        "price_currency": "INR",
    },
    {
        "code": "dp_B0HMY7S9N8",
        "asin": "B0HMY7S9N8",
        "target_url": f"https://www.amazon.in/dp/B0HMY7S9N8?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "One Piece Luffy Zoro & Sanji 3-Panel Split Wall Art (12×18\")",
        "category": "wall-paint",
        "image_url": "https://m.media-amazon.com/images/I/81okk9olufL._AC_UF894,1000_QL80_.jpg",
        "last_price": None,
        "prev_price": None,
        "drop_pct": 0.0,
        "is_price_drop": 0,
        "price_currency": "INR",
    },
]


def seed_lowprice_catalog_and_backfill(conn) -> int:
    """
    Idempotently seeds curated low-price Amazon.in/Amazon.com /dp/<ASIN> items
    and backfills blank `image_url` rows in Render's SQLite `tracked_links` table
    so images match inside (/r/<code>) AND outside (animanoizing.pages.dev).
    Never overwrites a newer non-empty live image or live scraped price.
    """
    changed = 0

    # 1. Backfill blank image_url for existing ASIN codes
    for code, img_url in LEGACY_IMAGE_BACKFILL.items():
        if not img_url:
            continue
        cur = conn.execute(
            "UPDATE tracked_links SET image_url = ? "
            "WHERE code = ? AND (image_url IS NULL OR TRIM(image_url) = '')",
            (img_url, code),
        )
        changed += cur.rowcount or 0

    # 2. Seed curated low-price products (INSERT OR IGNORE; fill blank image/price if missing)
    for item in LOW_PRICE_ITEMS:
        code = item["code"]
        existing = conn.execute(
            "SELECT target_url, image_url FROM tracked_links WHERE code = ?", (code,)
        ).fetchone()
        if not existing:
            try:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO tracked_links
                      (code, target_url, anime_name, title, image_url,
                       last_price, prev_price, drop_pct, is_price_drop, price_currency)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        code,
                        item["target_url"],
                        item["anime_name"],
                        item["title"],
                        item["image_url"],
                        item["last_price"],
                        item["prev_price"],
                        item["drop_pct"],
                        item["is_price_drop"],
                        item["price_currency"],
                    ),
                )
                changed += 1
            except Exception:
                # Older schema fallback without price columns
                conn.execute(
                    """
                    INSERT OR IGNORE INTO tracked_links
                      (code, target_url, anime_name, title, image_url)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        code,
                        item["target_url"],
                        item["anime_name"],
                        item["title"],
                        item["image_url"],
                    ),
                )
                changed += 1
        else:
            cur_target, cur_img = existing[0] or "", existing[1] or ""
            if not cur_img.strip():
                conn.execute(
                    "UPDATE tracked_links SET image_url = ? WHERE code = ?",
                    (item["image_url"], code),
                )
                changed += 1
            if ("/s?" in cur_target or not cur_target.strip()) and "/dp/" in item["target_url"]:
                conn.execute(
                    "UPDATE tracked_links SET target_url = ? WHERE code = ?",
                    (item["target_url"], code),
                )
                changed += 1

    return changed


LOWPRICE_ITEMS = LOW_PRICE_ITEMS

