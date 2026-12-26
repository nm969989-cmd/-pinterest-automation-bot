"""
image_auditor.py — Safe Dead-Image & Low-Res Auditor for /feed.xml
===================================================================
Rules:
  - HTTP 404 or 410 ONLY -> mark as dead (cleared from Render tracked_links).
  - Image width < 300px  -> warning only (never auto-deleted).
  - Timeouts / 429 / 5xx -> ignored (never falsely clears healthy images).
"""

import struct
import requests

PERMANENT_DEAD_STATUSES = (404, 410)
MIN_WIDTH_PX = 300
HEADERS = {"User-Agent": "Animanoizing-ImageAuditor/1.0"}


def _parse_png_width(data: bytes):
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">I", data[16:20])[0]
    return None


def _parse_gif_width(data: bytes):
    if len(data) >= 10 and data[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<H", data[6:8])[0]
    return None


def _parse_jpeg_width(data: bytes):
    if len(data) < 4 or data[0:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            return struct.unpack(">H", data[i + 7 : i + 9])[0]
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            i += 2
            continue
        if i + 4 > len(data):
            break
        seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
        if seg_len < 2:
            break
        i += 2 + seg_len
    return None


def _sniff_width(data: bytes):
    return _parse_png_width(data) or _parse_gif_width(data) or _parse_jpeg_width(data)


def audit_images(items: list[dict]) -> tuple[list[str], list[str]]:
    """
    Returns (dead_image_codes, warnings).
    """
    dead_codes = []
    warnings = []
    cache: dict[str, tuple[int, int | None]] = {}

    for item in items:
        code = str(item.get("code") or "").strip()
        url = str(item.get("image_url") or "").strip()
        if not code or not url.startswith(("http://", "https://")):
            continue

        if url not in cache:
            status = 0
            width = None
            try:
                with requests.head(url, headers=HEADERS, timeout=8, allow_redirects=True) as r:
                    status = r.status_code
                if status == 405 or (200 <= status < 300):
                    with requests.get(
                        url,
                        headers={**HEADERS, "Range": "bytes=0-32767"},
                        timeout=8,
                        allow_redirects=True,
                        stream=True,
                    ) as r2:
                        if status == 405:
                            status = r2.status_code
                        if 200 <= r2.status_code < 300:
                            chunk = next(r2.iter_content(chunk_size=32768), b"")
                            width = _sniff_width(chunk)
            except Exception:
                status = 0
            cache[url] = (status, width)

        status, width = cache[url]
        if status in PERMANENT_DEAD_STATUSES:
            dead_codes.append(code)
            print(f"[IMAGE] DEAD ({status}) code={code}")
        elif width is not None and 0 < width < MIN_WIDTH_PX:
            warnings.append(f"Low-res image ({width}px wide) on {code}")
            print(f"[IMAGE] WARN low-res ({width}px) code={code}")

    return dead_codes, warnings
