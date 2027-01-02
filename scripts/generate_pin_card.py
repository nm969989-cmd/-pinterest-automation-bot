"""
scripts/generate_pin_card.py — Tall 1000x1500 (2:3) Pinterest Pin Overlay Generator
===================================================================================
Pure-Python Pillow generator (with stdlib PNG fallback) producing vertical 2:3
Pinterest-ready cards with series pill, clean word-wrapped title, and site footer.
Zero fabricated prices, zero headless browser dependency.
"""

from __future__ import annotations

import os
import struct
import zlib
from pathlib import Path

WIDTH = 1000
HEIGHT = 1500


def _wrap_lines(text: str, max_chars: int = 20, max_lines: int = 3) -> list[str]:
    words = " ".join(str(text or "").split()).split()
    if not words:
        return ["Anime Merch Pick"]
    lines: list[str] = []
    cur = ""
    truncated = False
    for w in words:
        nxt = f"{cur} {w}".strip()
        if len(nxt) <= max_chars or not cur:
            cur = nxt
        elif len(lines) < max_lines - 1:
            lines.append(cur)
            cur = w
        else:
            truncated = True
            break
    if cur:
        if truncated:
            cur = cur[: max(1, max_chars - 1)].rstrip(" ,.;:(-/&") + "…"
        lines.append(cur)
    return lines


def generate_pin_card_png(
    out_path: str | Path,
    title: str,
    series: str = "Anime",
    subtitle: str = "Verified In-Stock Merch Find",
) -> Path:
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (WIDTH, HEIGHT), (13, 12, 22))
        draw = ImageDraw.Draw(img)
        for y in range(HEIGHT):
            t = y / max(1, HEIGHT - 1)
            draw.line([(0, y), (WIDTH, y)], fill=(int(13 + 14 * t), int(12 + 10 * t), int(22 + 24 * t)))

        draw.rounded_rectangle([48, 48, WIDTH - 48, HEIGHT - 48], radius=36, outline=(52, 46, 86), width=4)
        draw.rounded_rectangle([96, 110, 480, 174], radius=32, fill=(33, 29, 56), outline=(124, 92, 255), width=3)

        def _font(size: int, bold: bool = False):
            paths = (
                ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf"]
                if bold
                else ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf"]
            )
            for p in paths:
                if os.path.exists(p):
                    try:
                        return ImageFont.truetype(p, size)
                    except Exception:
                        pass
            return ImageFont.load_default()

        draw.text((132, 126), (series or "ANIME").upper()[:20], font=_font(28, bold=True), fill=(199, 188, 255))
        lines = _wrap_lines(title, max_chars=18, max_lines=4)
        y = 520
        for ln in lines:
            draw.text((96, y), ln, font=_font(72, bold=True), fill=(245, 245, 255))
            y += 96

        draw.text((96, y + 36), subtitle[:42], font=_font(32, bold=False), fill=(176, 170, 212))
        draw.rounded_rectangle([96, 1290, 560, 1368], radius=20, fill=(124, 92, 255))
        draw.text((136, 1312), "Shop Verified Deal →", font=_font(32, bold=True), fill=(255, 255, 255))
        draw.text((96, 1400), "animanoizing.pages.dev", font=_font(26, bold=True), fill=(154, 149, 184))
        img.save(dest, format="PNG", optimize=True)
    except ImportError:
        def _chunk(ctype: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

        rows = bytearray()
        for y in range(HEIGHT):
            rows.append(0)
            t = y / max(1, HEIGHT - 1)
            rows.extend(bytes((int(13 + 14 * t), int(12 + 10 * t), int(22 + 24 * t))) * WIDTH)
        ihdr = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)
        idat = zlib.compress(bytes(rows), level=6)
        dest.write_bytes(b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b""))
    return dest
