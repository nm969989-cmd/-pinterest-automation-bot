"""
image_auditor.py — Pure-Stdlib Media & LCP Health Auditor
==========================================================
Classifies media items into 4 strict operational actions:
  - clear_and_heal : HTTP 404/410, broken magic bytes, tiny placeholder width (< 200px)
  - mirror_r2      : slow TTFB (> lcp_crit_ms) or oversized payload (> max_bytes)
  - warn_only      : 429/5xx/timeout/CAPTCHA or TTFB (> lcp_warn_ms) or low-res (200..299px)
  - ok             : healthy & fast

Zero external dependencies (stdlib urllib/struct/time only).
"""

from __future__ import annotations

import struct
import time
import urllib.error
import urllib.request

PERMANENT_DEAD_STATUSES = (404, 410)
PLACEHOLDER_WIDTH_PX = 200
MIN_WIDTH_PX = 300
DEFAULT_LCP_WARN_MS = 1200
DEFAULT_LCP_CRIT_MS = 2500
DEFAULT_MAX_BYTES = 350000
HEADERS = {"User-Agent": "Animanoizing-ImageAuditor/1.0"}

_CAPTCHA_MARKERS = (
    b"captcha",
    b"cf-chl",
    b"verify you are human",
    b"attention required",
    b"just a moment",
)


def _parse_png_width(data: bytes) -> int | None:
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">I", data[16:20])[0]
    return None


def _parse_gif_width(data: bytes) -> int | None:
    if len(data) >= 10 and data[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<H", data[6:8])[0]
    return None


def _parse_jpeg_width(data: bytes) -> int | None:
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


def parse_webp_width(data: bytes) -> int | None:
    """
    Parse WebP pixel width from RIFF/WEBP container headers:
      - VP8  (lossy)
      - VP8L (lossless)
      - VP8X (extended)
    """
    if len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None

    pos = 12
    end = len(data)
    while pos + 8 <= end:
        fourcc = data[pos : pos + 4]
        chunk_size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        payload_start = pos + 8
        payload_end = payload_start + chunk_size

        if fourcc == b"VP8X" and end >= payload_start + 10:
            return int.from_bytes(data[payload_start + 4 : payload_start + 7], "little") + 1

        if fourcc == b"VP8L" and end >= payload_start + 5:
            if data[payload_start] == 0x2F:
                bits = struct.unpack("<I", data[payload_start + 1 : payload_start + 5])[0]
                return (bits & 0x3FFF) + 1
            return None

        if fourcc == b"VP8 " and end >= payload_start + 10:
            # Keyframe check (bit 0 == 0) + VP8 start code 0x9d 0x01 0x2a
            if (data[payload_start] & 1) == 0 and data[payload_start + 3 : payload_start + 6] == b"\x9d\x01\x2a":
                return struct.unpack("<H", data[payload_start + 6 : payload_start + 8])[0] & 0x3FFF
            return None

        # Chunks are padded to even byte lengths
        step = chunk_size + (chunk_size & 1)
        if payload_end > end and step > end:
            break
        pos = payload_start + step

    return None


def _sniff_format(data: bytes) -> str | None:
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(data) >= 6 and data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if len(data) >= 2 and data[:2] == b"\xff\xd8":
        return "jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return "avif"
    if len(data) >= 2 and data[:2] == b"BM":
        return "bmp"
    return None


def _sniff_width(data: bytes) -> int | None:
    return (
        _parse_png_width(data)
        or _parse_gif_width(data)
        or _parse_jpeg_width(data)
        or parse_webp_width(data)
    )


def _looks_like_captcha(body: bytes, error: str | None) -> bool:
    if error and "captcha" in error.lower():
        return True
    if not body:
        return False
    low = body[:4096].lower()
    return any(marker in low for marker in _CAPTCHA_MARKERS)


def _parse_total_length(headers, body_len: int) -> int | None:
    content_range = headers.get("Content-Range") if headers else None
    if content_range and "/" in content_range:
        tail = content_range.rsplit("/", 1)[-1].strip()
        if tail.isdigit():
            return int(tail)
    content_length = headers.get("Content-Length") if headers else None
    if content_length and str(content_length).strip().isdigit():
        return int(str(content_length).strip())
    return None


def _default_urllib_probe(url: str, timeout: float = 8.0) -> dict:
    """Stdlib urllib HTTP probe returning status, content_length, ttfb_ms, body, error."""
    req = urllib.request.Request(
        url,
        headers={**HEADERS, "Range": "bytes=0-32767"},
        method="GET",
    )
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = int(resp.getcode() or 0)
            first_byte_ms = (time.monotonic() - t0) * 1000.0
            body = resp.read(32768) or b""
            content_length = _parse_total_length(resp.headers, len(body))
            return {
                "status": status,
                "content_length": content_length,
                "size_unknown": (200 <= status < 300 and content_length is None),
                "ttfb_ms": round(first_byte_ms, 2),
                "body": body,
                "error": None,
            }
    except urllib.error.HTTPError as e:
        ttfb_ms = round((time.monotonic() - t0) * 1000.0, 2)
        try:
            body = e.read(4096) or b""
        except Exception:
            body = b""
        return {
            "status": int(e.code),
            "content_length": _parse_total_length(e.headers, len(body)),
            "ttfb_ms": ttfb_ms,
            "body": body,
            "error": str(e.reason or f"HTTP {e.code}"),
        }
    except Exception as e:
        return {
            "status": 0,
            "content_length": None,
            "ttfb_ms": None,
            "body": b"",
            "error": str(e) or e.__class__.__name__,
        }


def _classify_probe(
    res: dict,
    lcp_warn_ms: float,
    lcp_crit_ms: float,
    max_bytes: int,
) -> dict:
    status = int(res.get("status") or 0)
    content_length = res.get("content_length")
    if content_length is not None:
        content_length = int(content_length)
    ttfb_ms = res.get("ttfb_ms")
    if ttfb_ms is not None:
        ttfb_ms = float(ttfb_ms)
    body = res.get("body") or b""
    error = res.get("error")

    fmt = _sniff_format(body) if body else None
    width_px = _sniff_width(body) if body else None
    is_captcha = _looks_like_captcha(body, error) and fmt is None
    issues: list[str] = []
    soft_error = False

    size_unknown = bool(res.get("size_unknown")) or (200 <= status < 300 and content_length is None)
    # 1. Permanent dead statuses -> clear_and_heal
    if status in PERMANENT_DEAD_STATUSES:
        issues.append(f"HTTP {status} permanent dead image")
        return {
            "status": status,
            "soft_error": False,
            "width_px": width_px,
            "content_length": content_length,
            "size_unknown": False,
            "ttfb_ms": ttfb_ms,
            "fmt": fmt,
            "error": error,
            "issues": issues,
            "action": "clear_and_heal",
        }

    # 2. Soft errors (429 / 5xx / timeout / network / CAPTCHA) -> warn_only
    if (
        is_captcha
        or status == 429
        or 500 <= status <= 599
        or status == 0
        or (error and status < 400)
    ):
        soft_error = True
        if is_captcha:
            issues.append("CAPTCHA/challenge response detected")
        elif status == 429:
            issues.append("HTTP 429 rate limited")
        elif 500 <= status <= 599:
            issues.append(f"HTTP {status} upstream server error")
        elif error:
            issues.append(f"Request error: {error}")
        else:
            issues.append("Timeout or empty response status")
        return {
            "status": status,
            "soft_error": soft_error,
            "width_px": width_px,
            "content_length": content_length,
            "ttfb_ms": ttfb_ms,
            "fmt": fmt,
            "error": error,
            "issues": issues,
            "action": "warn_only",
        }

    # 3. Healthy 2xx/3xx checks: broken magic bytes or tiny placeholder (< 200px)
    if 200 <= status < 300:
        if body and fmt is None:
            issues.append("Broken or unrecognized image magic bytes")
            return {
                "status": status,
                "soft_error": False,
                "width_px": None,
                "content_length": content_length,
                "ttfb_ms": ttfb_ms,
                "fmt": None,
                "error": error,
                "issues": issues,
                "action": "clear_and_heal",
            }
        if width_px is not None and 0 < width_px < PLACEHOLDER_WIDTH_PX:
            issues.append(f"Tiny placeholder image ({width_px}px < {PLACEHOLDER_WIDTH_PX}px)")
            return {
                "status": status,
                "soft_error": False,
                "width_px": width_px,
                "content_length": content_length,
                "ttfb_ms": ttfb_ms,
                "fmt": fmt,
                "error": error,
                "issues": issues,
                "action": "clear_and_heal",
            }

        # 4. LCP / payload budget checks -> mirror_r2
        needs_mirror = False
        if ttfb_ms is not None and ttfb_ms > lcp_crit_ms:
            issues.append(f"Slow TTFB ({ttfb_ms:.0f}ms > {lcp_crit_ms:.0f}ms critical LCP budget)")
            needs_mirror = True
        if content_length is not None and content_length > max_bytes:
            issues.append(f"Oversized media ({content_length}B > {max_bytes}B)")
            needs_mirror = True
        if needs_mirror:
            return {
                "status": status,
                "soft_error": False,
                "width_px": width_px,
                "content_length": content_length,
                "size_unknown": size_unknown,
                "ttfb_ms": ttfb_ms,
                "fmt": fmt,
                "error": error,
                "issues": issues,
                "action": "mirror_r2",
            }

        # 5. Non-critical warnings -> warn_only
        if ttfb_ms is not None and ttfb_ms > lcp_warn_ms:
            issues.append(f"Elevated TTFB ({ttfb_ms:.0f}ms > {lcp_warn_ms:.0f}ms warn)")
        if width_px is not None and PLACEHOLDER_WIDTH_PX <= width_px < MIN_WIDTH_PX:
            issues.append(f"Low-res image ({width_px}px wide)")
        if issues:
            return {
                "status": status,
                "soft_error": False,
                "width_px": width_px,
                "content_length": content_length,
                "size_unknown": size_unknown,
                "ttfb_ms": ttfb_ms,
                "fmt": fmt,
                "error": error,
                "issues": issues,
                "action": "warn_only",
            }

        return {
            "status": status,
            "soft_error": False,
            "width_px": width_px,
            "content_length": content_length,
            "size_unknown": size_unknown,
            "ttfb_ms": ttfb_ms,
            "fmt": fmt,
            "error": error,
            "issues": [],
            "action": "ok",
        }

    # Other unexpected HTTP status (e.g. 401/403 non-CAPTCHA/405) -> warn_only
    issues.append(f"Unexpected HTTP {status}")
    return {
        "status": status,
        "soft_error": True,
        "width_px": width_px,
        "content_length": content_length,
        "ttfb_ms": ttfb_ms,
        "fmt": fmt,
        "error": error,
        "issues": issues,
        "action": "warn_only",
    }


def audit_media(
    items: list[dict],
    probe=None,
    lcp_warn_ms: float = DEFAULT_LCP_WARN_MS,
    lcp_crit_ms: float = DEFAULT_LCP_CRIT_MS,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> dict:
    """
    Audit media items using an injectable probe(url) -> dict.
    Returns:
      {
        "results": [...],
        "summary": {"ok": int, "clear_and_heal": int, "mirror_r2": int, "warn_only": int},
      }
    """
    probe_fn = probe or _default_urllib_probe
    cache: dict[str, dict] = {}
    results: list[dict] = []
    summary = {"ok": 0, "clear_and_heal": 0, "mirror_r2": 0, "warn_only": 0}

    for item in items:
        code = str(item.get("code") or "").strip()
        url = str(item.get("image_url") or item.get("url") or "").strip()
        if not code or not url.startswith(("http://", "https://")):
            continue

        if url not in cache:
            try:
                raw_res = probe_fn(url)
            except Exception as e:
                raw_res = {
                    "status": 0,
                    "content_length": None,
                    "ttfb_ms": None,
                    "body": b"",
                    "error": str(e) or e.__class__.__name__,
                }
            cache[url] = _classify_probe(
                raw_res or {},
                lcp_warn_ms=lcp_warn_ms,
                lcp_crit_ms=lcp_crit_ms,
                max_bytes=max_bytes,
            )

        finding = {"code": code, "url": url, **cache[url]}
        results.append(finding)
        summary[finding["action"]] += 1

    return {"results": results, "summary": summary}


def audit_images(items: list[dict]) -> tuple[list[str], list[str]]:
    """
    Backward-compatible thin wrapper over audit_media() returning (dead_codes, warnings).
    """
    report = audit_media(items)
    dead_codes: list[str] = []
    warnings: list[str] = []

    for r in report["results"]:
        action = r["action"]
        code = r["code"]
        status = r["status"]
        if action == "clear_and_heal" and status in PERMANENT_DEAD_STATUSES:
            dead_codes.append(code)
            print(f"[IMAGE] DEAD ({status}) code={code}")
        elif action != "ok":
            detail = "; ".join(r["issues"]) if r["issues"] else action
            warnings.append(f"{detail} on {code}")
            print(f"[IMAGE] WARN ({action}) {detail} code={code}")

    return dead_codes, warnings
