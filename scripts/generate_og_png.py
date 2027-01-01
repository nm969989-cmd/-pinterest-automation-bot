"""
scripts/generate_og_png.py — Generate static 1200x630 PNG OG social share card
for /deals/weekly-top-5 (WhatsApp, Pinterest, X require PNG/JPG, not SVG).

Uses Pillow when available (matches root requirements.txt Pillow==10.4.0).
Reads verified items from lowprice_catalog.py (zero fabricated prices).
"""

from __future__ import annotations

import os
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WIDTH = 1200
HEIGHT = 630
OUT_PATH = ROOT / "site" / "og" / "weekly-top-5.png"


def _load_top_items(limit: int = 5) -> list[dict]:
    from lowprice_catalog import LOW_PRICE_ITEMS
    items = [x for x in LOW_PRICE_ITEMS if x.get("price_inr")]
    return items[:limit]


def _render_with_pillow(out_path: Path, items: list[dict]) -> None:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (WIDTH, HEIGHT), (13, 12, 22))
    draw = ImageDraw.Draw(img)

    # Subtle obsidian vertical gradient
    for y in range(HEIGHT):
        t = y / max(1, HEIGHT - 1)
        r = int(13 + 12 * t)
        g = int(12 + 9 * t)
        b = int(22 + 21 * t)
        draw.line([(0, y), (WIDTH, y)], fill=(r, g, b))

    # Outer frame
    draw.rounded_rectangle([40, 40, WIDTH - 40, HEIGHT - 40], radius=28, outline=(44, 39, 72), width=3)

    # Accent pill
    draw.rounded_rectangle([80, 88, 430, 134], radius=23, fill=(33, 29, 56), outline=(124, 92, 255), width=2)

    def _font(size: int, bold: bool = False):
        candidates = (
            [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "C:/Windows/Fonts/segoeuib.ttf",
                "C:/Windows/Fonts/arialbd.ttf",
            ]
            if bold
            else [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "C:/Windows/Fonts/segoeui.ttf",
                "C:/Windows/Fonts/arial.ttf",
            ]
        )
        for path in candidates:
            if os.path.exists(path):
                try:
                    return ImageFont.truetype(path, size)
                except Exception:
                    pass
        return ImageFont.load_default()

    f_badge = _font(20, bold=True)
    f_title = _font(56, bold=True)
    f_item = _font(26, bold=False)
    f_price = _font(26, bold=True)
    f_foot = _font(22, bold=True)

    draw.text((108, 100), "WEEKLY TOP 5 DEALS · INDIA", font=f_badge, fill=(199, 188, 255))
    draw.text((80, 168), "Top Anime Merch Picks", font=f_title, fill=(245, 245, 255))

    y = 268
    for idx, it in enumerate(items[:5], start=1):
        title = str(it.get("title") or it.get("anime") or "Anime Merch").strip()
        if len(title) > 46:
            title = title[:45].rstrip() + "…"
        price = it.get("price_inr")
        price_str = f"INR {int(round(float(price)))}" if price else ""
        draw.text((88, y), f"#{idx}  {title}", font=f_item, fill=(224, 221, 245))
        if price_str:
            draw.text((WIDTH - 240, y), price_str, font=f_price, fill=(167, 139, 250))
        y += 50

    draw.rounded_rectangle([80, 524, 380, 566], radius=12, fill=(124, 92, 255))
    draw.text((112, 533), "Verified In-Stock Picks", font=f_badge, fill=(255, 255, 255))
    draw.text((WIDTH - 340, 532), "animanoizing.pages.dev", font=f_foot, fill=(154, 149, 184))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG", optimize=True)


def _render_stdlib_fallback(out_path: Path) -> None:
    """Minimal valid 1200x630 RGB PNG generator (zero external dependencies)."""
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

    rows = bytearray()
    for y in range(HEIGHT):
        rows.append(0)  # filter byte None
        t = y / max(1, HEIGHT - 1)
        r = int(13 + 12 * t)
        g = int(12 + 9 * t)
        b = int(22 + 21 * t)
        rows.extend(bytes((r, g, b)) * WIDTH)

    ihdr = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=6)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(png)


def generate_weekly_top5_png(out_path: Path | None = None) -> Path:
    dest = Path(out_path) if out_path else OUT_PATH
    items = _load_top_items(5)
    try:
        _render_with_pillow(dest, items)
    except ImportError:
        _render_stdlib_fallback(dest)
    return dest


if __name__ == "__main__":
    p = generate_weekly_top5_png()
    print(f"Generated {p} ({p.stat().st_size} bytes)")
