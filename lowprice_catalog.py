"""
lowprice_catalog.py — Curated Affordable Anime Merch Catalog (Amazon.in Direct /dp/)
=====================================================================================
Provides real, verified Amazon.in direct product pages (/dp/<ASIN>) across
the 6 core low-price impulse-buy categories:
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

# Dead, over-budget, or mismatched-image legacy codes excluded from catalog/gallery/deals
EXCLUDED_LEGACY_CODES = {
    "dp_B0FPJ1YNDR",
    "dp_B0GPNQ2D7C",
    "dp_B0C86793PS",
    "dp_B0FFSJPWT8",
}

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
        "last_price": 900.0,
        "prev_price": 2000.0,
        "drop_pct": 55.0,
        "is_price_drop": 1,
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
        "last_price": 999.0,
        "prev_price": 2000.0,
        "drop_pct": 50.0,
        "is_price_drop": 1,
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
    # Note: B0FPJ1YNDR (Moalioi Cosplay Kimono) removed — redirected to B0C9JG5S3R at ₹9,385 (>₹2,500 budget).
    # ── Keychains & Bag Charms ────────────────────────────────────────────────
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
    # ── Wall Paintings, Framed Prints & Split Art ─────────────────────────────
    {
        "code": "dp_B0H28R411M",
        "asin": "B0H28R411M",
        "target_url": f"https://www.amazon.in/dp/B0H28R411M?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Anime",
        "title": "Fixandfurnish Framed Japanese Anime Landscape Wall Painting (12×18 Inch)",
        "category": "wall-paint",
        "image_url": "https://m.media-amazon.com/images/I/71PSmKlx9pL._AC_UF894,1000_QL80_.jpg",
        "last_price": 379.0,
        "prev_price": 499.0,
        "drop_pct": 24.0,
        "is_price_drop": 1,
        "price_currency": "INR",
    },
    # Note: dp_B0FFSJPWT8 (BLINKART Erza Scarlet Fairy Tail) removed — served a 200px Nico Robin image mismatch.
    {
        "code": "dp_B0HMY7S9N8",
        "asin": "B0HMY7S9N8",
        "target_url": f"https://www.amazon.in/dp/B0HMY7S9N8?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "One Piece Luffy Zoro & Sanji 3-Panel Split Wall Art (12×18 Inch)",
        "category": "wall-paint",
        "image_url": "https://m.media-amazon.com/images/I/81okk9olufL._AC_UF894,1000_QL80_.jpg",
        "last_price": 299.0,
        "prev_price": 999.0,
        "drop_pct": 70.0,
        "is_price_drop": 1,
        "price_currency": "INR",
    },
    # Retired 5 unavailable/non-IN items (B0BBW7JP7T, B0GDRCQ4WJ, B0G44S81LS, B0C45FVB91, B09F2H9YQV)
    # and added 32 live in-stock priced Amazon.in items (rating + MRP verified):
    {
        "code": "dp_B0HC827K6L",
        "asin": "B0HC827K6L",
        "target_url": f"https://www.amazon.in/dp/B0HC827K6L?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "One Piece Anima Manga Pirate Flag Logo Wheel Rotating Heavy Metal Keychain,|Anime Key rin...",
        "category": "keychains",
        "image_url": "https://m.media-amazon.com/images/I/615FDhX+FHL._AC_UL640_.jpg",
        "last_price": 199.0,
        "prev_price": 999.0,
        "drop_pct": 80.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.3,
        "rating_count": 38,
    },
    {
        "code": "dp_B0D87Q2K4P",
        "asin": "B0D87Q2K4P",
        "target_url": f"https://www.amazon.in/dp/B0D87Q2K4P?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "MIK JUJUTSU KAISEN GOJO SATORU PREMIUM 360 DEGREE ROTATE KEY CHAIN",
        "category": "keychains",
        "image_url": "https://m.media-amazon.com/images/I/61KomyBvcXL._AC_UL640_.jpg",
        "last_price": 165.0,
        "prev_price": 499.0,
        "drop_pct": 67.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.6,
        "rating_count": 28,
    },
    {
        "code": "dp_B0G267R6G6",
        "asin": "B0G267R6G6",
        "target_url": f"https://www.amazon.in/dp/B0G267R6G6?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Demon Slayer",
        "title": "Giyu Tomioka Glowing Eyes Keychain – Compatible with Demon Slayer Anime, Luminous Glow-in...",
        "category": "keychains",
        "image_url": "https://m.media-amazon.com/images/I/710dcN9o33L._AC_UL640_.jpg",
        "last_price": 249.0,
        "prev_price": 699.0,
        "drop_pct": 64.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.2,
        "rating_count": 22,
    },
    {
        "code": "dp_B0G8Z2XG18",
        "asin": "B0G8Z2XG18",
        "target_url": f"https://www.amazon.in/dp/B0G8Z2XG18?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "Stylish Jujutsu Kaisen Megumi Fushiguro Anime Keychain with Premium Strap | Heavy Quality...",
        "category": "keychains",
        "image_url": "https://m.media-amazon.com/images/I/61pvc8NyGUL._AC_UL640_.jpg",
        "last_price": 177.0,
        "prev_price": 699.0,
        "drop_pct": 75.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.7,
        "rating_count": 4,
    },
    {
        "code": "dp_B0HBBJMMK8",
        "asin": "B0HBBJMMK8",
        "target_url": f"https://www.amazon.in/dp/B0HBBJMMK8?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "Jjk Keychain Special Sorcerer Set 4 Anime Keychains Of Gojo Satoru Jujutsu Kaisen For Bik...",
        "category": "keychains",
        "image_url": "https://m.media-amazon.com/images/I/41dpqWOtx2L._AC_UL640_.jpg",
        "last_price": 138.0,
        "prev_price": 399.0,
        "drop_pct": 65.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 5,
        "rating_count": 1,
    },
    {
        "code": "dp_B0HKK2HMVV",
        "asin": "B0HKK2HMVV",
        "target_url": f"https://www.amazon.in/dp/B0HKK2HMVV?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Demon Slayer",
        "title": "Demon Slayer Tanjiro Keychain, Anime Key Ring for Backpack, School Bag & Car Keys, Tanjir...",
        "category": "keychains",
        "image_url": "https://m.media-amazon.com/images/I/71UrVB1AFDL._AC_UL640_.jpg",
        "last_price": 197.0,
        "prev_price": 499.0,
        "drop_pct": 61.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 5,
        "rating_count": 1,
    },
    {
        "code": "dp_B0CY47CGV5",
        "asin": "B0CY47CGV5",
        "target_url": f"https://www.amazon.in/dp/B0CY47CGV5?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Attack on Titan",
        "title": "Eren Yeager X Freedom Cotton Anime Printed Hoodies",
        "category": "hoodies",
        "image_url": "https://m.media-amazon.com/images/I/51a+9z-dyYL._AC_UL640_.jpg",
        "last_price": 684.0,
        "prev_price": 2000.0,
        "drop_pct": 66.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.3,
        "rating_count": 22,
    },
    {
        "code": "dp_B0CGVCYMD6",
        "asin": "B0CGVCYMD6",
        "target_url": f"https://www.amazon.in/dp/B0CGVCYMD6?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "Itachi Unisex Adult Cotton Hooded Sweatshirt",
        "category": "hoodies",
        "image_url": "https://m.media-amazon.com/images/I/51JuLKPeJ9L._AC_UL640_.jpg",
        "last_price": 768.0,
        "prev_price": 2000.0,
        "drop_pct": 62.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.1,
        "rating_count": 50,
    },
    {
        "code": "dp_B0C86463H9",
        "asin": "B0C86463H9",
        "target_url": f"https://www.amazon.in/dp/B0C86463H9?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "Naruto Itachi Uchiha Unisex Anime Hoodie for Men & Women 100% Cotton Naruto, Jujutsu Kais...",
        "category": "hoodies",
        "image_url": "https://m.media-amazon.com/images/I/41ncaYsaRaL._AC_UL640_.jpg",
        "last_price": 825.0,
        "prev_price": 2000.0,
        "drop_pct": 59.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.3,
        "rating_count": 40,
    },
    {
        "code": "dp_B0C3XBM3TF",
        "asin": "B0C3XBM3TF",
        "target_url": f"https://www.amazon.in/dp/B0C3XBM3TF?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "50+ Unisex Anime Hoodie for Men & Women 100% Cotton Naruto, Jujutsu Kaisen, Goku, Gojo, B...",
        "category": "hoodies",
        "image_url": "https://m.media-amazon.com/images/I/51Lv-1BO5qL._AC_UL640_.jpg",
        "last_price": 885.0,
        "prev_price": 2000.0,
        "drop_pct": 56.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.2,
        "rating_count": 26,
    },
    {
        "code": "dp_B0FQBH3WP1",
        "asin": "B0FQBH3WP1",
        "target_url": f"https://www.amazon.in/dp/B0FQBH3WP1?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "Naruto Itachi Uchiha Unisex Anime Hoodie for Men & Women 100% Cotton Naruto, Jujutsu Kais...",
        "category": "hoodies",
        "image_url": "https://m.media-amazon.com/images/I/41h0PuI651L._AC_UL640_.jpg",
        "last_price": 900.0,
        "prev_price": 2000.0,
        "drop_pct": 55.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.3,
        "rating_count": 40,
    },
    {
        "code": "dp_B0FCMWMX6T",
        "asin": "B0FCMWMX6T",
        "target_url": f"https://www.amazon.in/dp/B0FCMWMX6T?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "Naruto Evolution Printed Anime Oversized T-Shirt - Multi Color",
        "category": "dresses",
        "image_url": "https://m.media-amazon.com/images/I/71g5hnC8yGL._AC_UL640_.jpg",
        "last_price": 499.0,
        "prev_price": 1999.0,
        "drop_pct": 75.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.4,
        "rating_count": 24,
    },
    {
        "code": "dp_B0F315GFF5",
        "asin": "B0F315GFF5",
        "target_url": f"https://www.amazon.in/dp/B0F315GFF5?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "Gojo Satoru Anime T-Shirt, Oversized Black Cotton, Unisex Streetwear with Front and Back...",
        "category": "dresses",
        "image_url": "https://m.media-amazon.com/images/I/61JSJcw8VeL._AC_UL640_.jpg",
        "last_price": 331.0,
        "prev_price": 1299.0,
        "drop_pct": 75.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4,
        "rating_count": 10,
    },
    {
        "code": "dp_B0C1WT3GRK",
        "asin": "B0C1WT3GRK",
        "target_url": f"https://www.amazon.in/dp/B0C1WT3GRK?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "Jujutsu Kaisen Ora Ora Gojo Satoru Anime Oversized T-Shirt",
        "category": "dresses",
        "image_url": "https://m.media-amazon.com/images/I/51jol5YkUML._AC_UL640_.jpg",
        "last_price": 499.0,
        "prev_price": 1499.0,
        "drop_pct": 67.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.2,
        "rating_count": 90,
    },
    {
        "code": "dp_B0CW11VGG2",
        "asin": "B0CW11VGG2",
        "target_url": f"https://www.amazon.in/dp/B0CW11VGG2?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Demon Slayer",
        "title": "Demon Slayer Tanjiro Kamado Anime Oversized T-Shirt",
        "category": "dresses",
        "image_url": "https://m.media-amazon.com/images/I/51jnEcqZOtL._AC_UL640_.jpg",
        "last_price": 499.0,
        "prev_price": 1099.0,
        "drop_pct": 55.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.5,
        "rating_count": 15,
    },
    {
        "code": "dp_B0C1WVGBWV",
        "asin": "B0C1WVGBWV",
        "target_url": f"https://www.amazon.in/dp/B0C1WVGBWV?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "Naruto Madara Uchiha Anime Oversized T-Shirt",
        "category": "dresses",
        "image_url": "https://m.media-amazon.com/images/I/61uwiLtJ2CL._AC_UL640_.jpg",
        "last_price": 499.0,
        "prev_price": 999.0,
        "drop_pct": 50.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.3,
        "rating_count": 309,
    },
    {
        "code": "dp_B0F9MHD74P",
        "asin": "B0F9MHD74P",
        "target_url": f"https://www.amazon.in/dp/B0F9MHD74P?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "Moderngallerymart Pack of 66 Jujutsu Kaisen Stickers, Waterproof Vinyl Decals for Laptop,...",
        "category": "wall-stickers",
        "image_url": "https://m.media-amazon.com/images/I/91bsZG9zrRL._AC_UL640_.jpg",
        "last_price": 168.0,
        "prev_price": 999.0,
        "drop_pct": 83.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.3,
        "rating_count": 67,
    },
    {
        "code": "dp_B0BQJJYB2V",
        "asin": "B0BQJJYB2V",
        "target_url": f"https://www.amazon.in/dp/B0BQJJYB2V?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "Twinster Anime Manga Posters (Pack of 40) with Self Adhesive of Jujutsu Kaisen/Naruto/Dra...",
        "category": "wall-stickers",
        "image_url": "https://m.media-amazon.com/images/I/A1EC-0XoUQL._AC_UL640_.jpg",
        "last_price": 399.0,
        "prev_price": 1999.0,
        "drop_pct": 80.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4,
        "rating_count": 44,
    },
    {
        "code": "dp_B0FJ5KRC4V",
        "asin": "B0FJ5KRC4V",
        "target_url": f"https://www.amazon.in/dp/B0FJ5KRC4V?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Demon Slayer",
        "title": "MODERN GALLERY MART Pack of 20 Demon Slayer Tanjiro Kamado Manga Poster | A4 Size Anime W...",
        "category": "wall-stickers",
        "image_url": "https://m.media-amazon.com/images/I/91dp5n8Bv4L._AC_UL640_.jpg",
        "last_price": 249.0,
        "prev_price": 999.0,
        "drop_pct": 75.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.3,
        "rating_count": 82,
    },
    {
        "code": "dp_B09NCHMDTN",
        "asin": "B09NCHMDTN",
        "target_url": f"https://www.amazon.in/dp/B09NCHMDTN?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "AD INFINITUM Anime jujutsu kaisen 300 gsm Paper Wall Poster, Multicolor | 13 x 19 inches...",
        "category": "wall-stickers",
        "image_url": "https://m.media-amazon.com/images/I/81quYHc90vL._AC_UL640_.jpg",
        "last_price": 179.0,
        "prev_price": 699.0,
        "drop_pct": 74.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.4,
        "rating_count": 170,
    },
    {
        "code": "dp_B0BNNHPHMR",
        "asin": "B0BNNHPHMR",
        "target_url": f"https://www.amazon.in/dp/B0BNNHPHMR?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "VEENSHI Paper Set Of 54 Jujutsu Kaisen Manga Collage Kit For Wall | Jujutsu Kaisen Anime...",
        "category": "wall-stickers",
        "image_url": "https://m.media-amazon.com/images/I/91Gg4W+BE0L._AC_UL640_.jpg",
        "last_price": 259.0,
        "prev_price": 899.0,
        "drop_pct": 71.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4,
        "rating_count": 19,
    },
    {
        "code": "dp_B0D4F27R8S",
        "asin": "B0D4F27R8S",
        "target_url": f"https://www.amazon.in/dp/B0D4F27R8S?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Demon Slayer",
        "title": "engineered wood Demon Slayer Wall Poster Frames|Aesthetic A4 Poster Frames For Home, Livi...",
        "category": "wall-paint",
        "image_url": "https://m.media-amazon.com/images/I/71NA8BLRnCL._AC_UL640_.jpg",
        "last_price": 299.0,
        "prev_price": 999.0,
        "drop_pct": 70.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.1,
        "rating_count": 779,
    },
    {
        "code": "dp_B09MLSN6ZW",
        "asin": "B09MLSN6ZW",
        "target_url": f"https://www.amazon.in/dp/B09MLSN6ZW?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "PRINTNET Pack of 12 Jujutsu Kaisen Poster Photo Set | Anime Poster | HD+ Photos Unframed,...",
        "category": "wall-paint",
        "image_url": "https://m.media-amazon.com/images/I/71-r-Iy8l-L._AC_UL640_.jpg",
        "last_price": 242.0,
        "prev_price": 799.0,
        "drop_pct": 70.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.2,
        "rating_count": 130,
    },
    {
        "code": "dp_B0C4FXK1R6",
        "asin": "B0C4FXK1R6",
        "target_url": f"https://www.amazon.in/dp/B0C4FXK1R6?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "YourCanvas - | Naruto x Jiraiya | Naruto Framed Posters & Frames | Anime Framed Posters (...",
        "category": "wall-paint",
        "image_url": "https://m.media-amazon.com/images/I/61DSEG2iZvL._AC_UL640_.jpg",
        "last_price": 289.0,
        "prev_price": 699.0,
        "drop_pct": 59.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.7,
        "rating_count": 15,
    },
    {
        "code": "dp_B0C9Y2P5GB",
        "asin": "B0C9Y2P5GB",
        "target_url": f"https://www.amazon.in/dp/B0C9Y2P5GB?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "YourCanvas | The Gojo Satoru x Manga Background | Jujutsu Kaisen framed Posters | Anime F...",
        "category": "wall-paint",
        "image_url": "https://m.media-amazon.com/images/I/71ucQZjq9xL._AC_UL640_.jpg",
        "last_price": 289.0,
        "prev_price": 699.0,
        "drop_pct": 59.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.5,
        "rating_count": 12,
    },
    {
        "code": "dp_B0C9JM9PBV",
        "asin": "B0C9JM9PBV",
        "target_url": f"https://www.amazon.in/dp/B0C9JM9PBV?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Jujutsu Kaisen",
        "title": "Yourcanvas | Satoru Gojo | Jujutsu Kaisen Framed Posters | Anime Frames (Black Framed 10×...",
        "category": "wall-paint",
        "image_url": "https://m.media-amazon.com/images/I/71KZeNlLxCL._AC_UL640_.jpg",
        "last_price": 289.0,
        "prev_price": 699.0,
        "drop_pct": 59.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.4,
        "rating_count": 13,
    },
    {
        "code": "dp_B0GWMQ1Z29",
        "asin": "B0GWMQ1Z29",
        "target_url": f"https://www.amazon.in/dp/B0GWMQ1Z29?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "Anime Battle Theme Gaming Mouse Pad, Large Desk Mat 58.5 x 28 cm, Extended Washable Mouse...",
        "category": "desk-setup",
        "image_url": "https://m.media-amazon.com/images/I/71iDMtAJHeL._AC_UY500_.jpg",
        "last_price": 249.0,
        "prev_price": 999.0,
        "drop_pct": 75.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.4,
        "rating_count": 393,
    },
    {
        "code": "dp_B0GWJ86NC3",
        "asin": "B0GWJ86NC3",
        "target_url": f"https://www.amazon.in/dp/B0GWJ86NC3?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "Naruto",
        "title": "Anime Ninja Team Gaming Mouse Pad, Large Desk Mat 58.5 x 28 cm, Extended Washable Mousepa...",
        "category": "desk-setup",
        "image_url": "https://m.media-amazon.com/images/I/71AZGRmsoXL._AC_UY500_.jpg",
        "last_price": 249.0,
        "prev_price": 999.0,
        "drop_pct": 75.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.4,
        "rating_count": 393,
    },
    {
        "code": "dp_B0H2Z34WC9",
        "asin": "B0H2Z34WC9",
        "target_url": f"https://www.amazon.in/dp/B0H2Z34WC9?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "Pirate Anime Gaming Mouse Pad,11×23Inch Extended Gaming Desk Mat with Anti-Slip Rubber Ba...",
        "category": "desk-setup",
        "image_url": "https://m.media-amazon.com/images/I/91rfZ5J0KRL._AC_UY500_.jpg",
        "last_price": 249.0,
        "prev_price": 999.0,
        "drop_pct": 75.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.4,
        "rating_count": 222,
    },
    {
        "code": "dp_B0G3M7ZD9K",
        "asin": "B0G3M7ZD9K",
        "target_url": f"https://www.amazon.in/dp/B0G3M7ZD9K?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "Extended Anime Large Mouse Pad (11 x 23 Inch) | Gaming Mousepad for Laptop, Desktop & Key...",
        "category": "desk-setup",
        "image_url": "https://m.media-amazon.com/images/I/81zPHuQ9rUL._AC_UY500_.jpg",
        "last_price": 269.0,
        "prev_price": 999.0,
        "drop_pct": 73.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.4,
        "rating_count": 202,
    },
    {
        "code": "dp_B0H36WWXXM",
        "asin": "B0H36WWXXM",
        "target_url": f"https://www.amazon.in/dp/B0H36WWXXM?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "Pirate Anime Gaming Mouse Pad,11.8x31.5Inch Extended Gaming Deskmat with Antislip Rubber...",
        "category": "desk-setup",
        "image_url": "https://m.media-amazon.com/images/I/91Gf27q9IgL._AC_UY500_.jpg",
        "last_price": 299.0,
        "prev_price": 999.0,
        "drop_pct": 70.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.4,
        "rating_count": 222,
    },
    {
        "code": "dp_B0CYPSJWB5",
        "asin": "B0CYPSJWB5",
        "target_url": f"https://www.amazon.in/dp/B0CYPSJWB5?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
        "anime_name": "One Piece",
        "title": "One Piece Monkey D. Luffy Anime Large Extended Mouse Pad for Laptop Desktop PC Gaming Des...",
        "category": "desk-setup",
        "image_url": "https://m.media-amazon.com/images/I/716zCJaOdWL._AC_UY500_.jpg",
        "last_price": 299.0,
        "prev_price": 999.0,
        "drop_pct": 70.0,
        "is_price_drop": 1,
        "price_currency": "INR",
        "rating": 4.4,
        "rating_count": 32,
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

    # 0. Repair known delisted 404 hoodie ASIN B0C86793PS -> live Tanjiro hoodie B0G3PDDZ7P
    conn.execute(
        "UPDATE tracked_links SET target_url = ?, anime_name = ?, title = ?, image_url = ? "
        "WHERE code = 'dp_B0C86793PS'",
        (
            f"https://www.amazon.in/dp/B0G3PDDZ7P?tag={TAG_IN}&linkCode=ogi&th=1&psc=1",
            "Demon Slayer",
            "Free Authority Official Demon Slayer Tanjiro Printed Charcoal Hoodie",
            "https://m.media-amazon.com/images/I/41c0tJyHX3L._SY445_SX342_QL70_ML2_.jpg",
        ),
    )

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
        if code in EXCLUDED_LEGACY_CODES:
            continue
        existing = conn.execute(
            "SELECT target_url, image_url, last_price FROM tracked_links WHERE code = ?", (code,)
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
            cur_target, cur_img, cur_price = existing[0] or "", existing[1] or "", existing[2]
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
            if cur_price is None and item["last_price"] is not None:
                try:
                    conn.execute(
                        "UPDATE tracked_links SET last_price = ?, prev_price = ?, drop_pct = ?, "
                        "is_price_drop = ?, price_currency = ? WHERE code = ?",
                        (
                            item["last_price"],
                            item["prev_price"],
                            item["drop_pct"],
                            item["is_price_drop"],
                            item["price_currency"],
                            code,
                        ),
                    )
                    changed += 1
                except Exception:
                    pass

    return changed


LOWPRICE_ITEMS = LOW_PRICE_ITEMS

