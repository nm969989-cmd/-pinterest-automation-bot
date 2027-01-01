"""
r2_wallpaper_sync.py — Optional Cloudflare R2 Pure Wallpaper Mirror
=================================================================
Safe CLI utility to mirror pure public gallery wallpapers from Render
(`/api/public_gallery?limit=60`) to Cloudflare R2.

Safety defaults:
  - `--dry-run` is the default mode.
  - `--upload` runs ONLY when all 5 env vars are set:
      R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET, R2_PUBLIC_BASE
  - Strictly skips m.media-amazon.com, images-amazon.com, api.telegram.org,
    localhost, loopback IPs, and any non-HTTPS URL.
  - Mirrors ONLY image files ending in .jpg, .jpeg, .png, or .webp.
  - Never logs or prints any credentials.
  - Gracefully reports a dry-run manifest when boto3 or R2_* env vars are absent.
"""

import argparse
import hashlib
import ipaddress
import os
import posixpath
import re
import sys
import urllib.parse
import requests

DEFAULT_BASE = "https://pinterest-automation-bot.onrender.com"
ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
CONTENT_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
BLOCKED_HOSTS = (
    "m.media-amazon.com",
    "images-amazon.com",
    "api.telegram.org",
    "localhost",
    "127.0.0.1",
    "0.0.0.0",
    "::1",
)
MAX_IMAGE_BYTES = 25 * 1024 * 1024


def _get_base_url(override: str = "") -> str:
    return (
        override
        or os.environ.get("RENDER_BASE_URL")
        or os.environ.get("APP_BASE_URL")
        or DEFAULT_BASE
    ).strip().rstrip("/")


def _read_r2_config() -> dict:
    return {
        "account_id": (os.environ.get("R2_ACCOUNT_ID") or "").strip(),
        "access_key_id": (os.environ.get("R2_ACCESS_KEY_ID") or "").strip(),
        "secret_access_key": (os.environ.get("R2_SECRET_ACCESS_KEY") or "").strip(),
        "bucket": (os.environ.get("R2_BUCKET") or "").strip(),
        "public_base": (os.environ.get("R2_PUBLIC_BASE") or "").strip().rstrip("/"),
    }


def _is_r2_configured(cfg: dict) -> bool:
    return all(bool(cfg.get(k)) for k in ("account_id", "access_key_id", "secret_access_key", "bucket", "public_base"))


def is_allowed_wallpaper_url(url: str) -> tuple[bool, str, str]:
    """
    Validate a gallery URL against strict HTTPS, host-blocklist, and extension rules.
    Returns (allowed, normalized_ext, skip_reason).
    """
    raw = str(url or "").strip()
    if not raw or any(ch.isspace() for ch in raw):
        return False, "", "empty_or_whitespace"
    try:
        parts = urllib.parse.urlsplit(raw)
    except Exception:
        return False, "", "malformed_url"
    if parts.scheme.lower() != "https":
        return False, "", "non_https"
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False, "", "missing_host"
    if host.endswith(".local") or any(host == b or host.endswith("." + b) for b in BLOCKED_HOSTS):
        return False, "", f"blocked_host:{host}"
    try:
        ip_obj = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        ip_obj = None
    if ip_obj is not None:
        mapped = getattr(ip_obj, "ipv4_mapped", None)
        check_ip = mapped if mapped is not None else ip_obj
        if (
            check_ip.is_private
            or check_ip.is_loopback
            or check_ip.is_link_local
            or check_ip.is_reserved
            or check_ip.is_multicast
            or check_ip.is_unspecified
        ):
            return False, "", f"blocked_ip:{host}"
    ext = posixpath.splitext(parts.path or "")[1].lower()
    if ext not in ALLOWED_EXTS:
        return False, "", f"disallowed_ext:{ext or 'none'}"
    return True, ext, ""


def _build_object_key(url: str, item: dict, ext: str) -> str:
    raw_name = str(item.get("filename") or item.get("title") or "").strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", raw_name).strip("-")[:48]
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    stem = f"{slug}-{digest}" if slug else f"wp-{digest}"
    return f"wallpapers/{stem}{ext}"


def fetch_gallery_manifest(base_url: str, limit: int = 60) -> dict:
    """Fetch public gallery entries and partition into eligible vs policy-skipped items."""
    safe_limit = max(1, min(100, int(limit or 60)))
    api_url = f"{base_url}/api/public_gallery?limit={safe_limit}"
    resp = requests.get(api_url, timeout=20)
    resp.raise_for_status()
    body = resp.json() if resp.content else {}
    rows = []
    if isinstance(body, dict):
        rows = body.get("items") or body.get("gallery") or body.get("wallpapers") or []
    elif isinstance(body, list):
        rows = body

    eligible: list[dict] = []
    skipped: list[dict] = []
    seen_keys: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        url = str(row.get("image_url") or row.get("url") or "").strip()
        allowed, ext, reason = is_allowed_wallpaper_url(url)
        if not allowed:
            skipped.append({"url": url[:140], "reason": reason})
            continue
        key = _build_object_key(url, row, ext)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        eligible.append({
            "key": key,
            "url": url,
            "ext": ext,
            "content_type": CONTENT_TYPES[ext],
        })
    return {"eligible": eligible, "skipped": skipped, "fetched": len(rows)}


def _probe_wallpaper_health(url: str, timeout_sec: float = 8.0) -> tuple[bool, str]:
    """
    Probe a pure gallery wallpaper URL (HEAD, falling back to ranged GET).
    Returns (is_broken, reason) where status >= 400, timeout, or request error
    marks the image as broken/slow and eligible for R2 mirroring.
    """
    try:
        resp = requests.head(url, timeout=timeout_sec, allow_redirects=True)
        status = int(resp.status_code)
        if status in (403, 405, 501):
            with requests.get(
                url,
                headers={"Range": "bytes=0-1023"},
                timeout=timeout_sec,
                stream=True,
                allow_redirects=True,
            ) as g_resp:
                status = int(g_resp.status_code)
        if status >= 400:
            return True, f"http_{status}"
        return False, "ok"
    except requests.Timeout:
        return True, "timeout"
    except requests.RequestException:
        return True, "request_error"


def sync_wallpapers_to_r2(
    base_url: str = "",
    limit: int = 60,
    upload: bool = False,
    only_broken: bool = False,
) -> dict:
    """Run dry-run manifest inspection or optional R2 upload (optionally only broken/slow URLs)."""
    base = _get_base_url(base_url)
    r2_cfg = _read_r2_config()
    r2_ready = _is_r2_configured(r2_cfg)

    try:
        import boto3  # noqa: F401
        boto3_ready = True
    except ImportError:
        boto3_ready = False

    manifest = fetch_gallery_manifest(base, limit=limit)
    eligible = manifest["eligible"]
    skipped = manifest["skipped"]

    skipped_healthy = 0
    broken_reasons: dict[str, int] = {}
    if only_broken and eligible:
        broken_entries: list[dict] = []
        for entry in eligible:
            is_broken, reason = _probe_wallpaper_health(entry["url"])
            if is_broken:
                broken_entries.append({**entry, "probe_reason": reason})
                broken_reasons[reason] = broken_reasons.get(reason, 0) + 1
            else:
                skipped_healthy += 1
        eligible = broken_entries

    skip_counts: dict[str, int] = {}
    for s in skipped:
        r = str(s.get("reason") or "unknown")
        skip_counts[r] = skip_counts.get(r, 0) + 1

    if not upload or not r2_ready or not boto3_ready:
        mode_note = "dry_run"
        if upload and not r2_ready:
            mode_note = "dry_run_r2_unconfigured"
            print("[INFO] R2 env vars incomplete — falling back to dry-run manifest.")
        elif upload and not boto3_ready:
            mode_note = "dry_run_boto3_missing"
            print("[INFO] boto3 unavailable — falling back to dry-run manifest.")
        sample_keys = [e["key"] for e in eligible[:5]]
        print(
            f"[SUMMARY] ok=True mode={mode_note} only_broken={only_broken} fetched={manifest['fetched']} "
            f"eligible={len(eligible)} skipped_healthy={skipped_healthy} skipped_policy={len(skipped)} "
            f"uploaded=0 r2_configured={r2_ready} boto3_available={boto3_ready} sample_keys={sample_keys}"
        )
        return {
            "ok": True,
            "mode": mode_note,
            "only_broken": only_broken,
            "fetched": manifest["fetched"],
            "eligible": len(eligible),
            "skipped_healthy": skipped_healthy,
            "broken_reasons": broken_reasons,
            "skipped_policy": len(skipped),
            "skip_counts": skip_counts,
            "uploaded": 0,
            "skipped_existing": 0,
            "failed": 0,
            "r2_configured": r2_ready,
            "boto3_available": boto3_ready,
            "sample_keys": sample_keys,
        }

    import boto3
    from botocore.exceptions import ClientError

    endpoint_url = f"https://{r2_cfg['account_id']}.r2.cloudflarestorage.com"
    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=r2_cfg["access_key_id"],
        aws_secret_access_key=r2_cfg["secret_access_key"],
        region_name="auto",
    )

    uploaded = 0
    skipped_existing = 0
    failed = 0
    bucket = r2_cfg["bucket"]
    pub_base = r2_cfg["public_base"]
    secrets_to_mask = [s for s in (r2_cfg["access_key_id"], r2_cfg["secret_access_key"], r2_cfg["account_id"]) if s]

    def _mask(msg: str) -> str:
        out = str(msg)
        for s in secrets_to_mask:
            out = out.replace(s, "***")
        return out

    for entry in eligible:
        key = entry["key"]
        try:
            s3.head_object(Bucket=bucket, Key=key)
            skipped_existing += 1
            continue
        except ClientError as ce:
            err_code = str(ce.response.get("Error", {}).get("Code") or "")
            if err_code not in ("404", "NoSuchKey", "NotFound"):
                failed += 1
                print(f"[WARN] head_object failed for {key}: {_mask(str(ce))[:140]}")
                continue
        except Exception as exc:
            failed += 1
            print(f"[WARN] head_object error for {key}: {_mask(str(exc))[:140]}")
            continue

        img_resp = None
        try:
            img_resp = requests.get(entry["url"], timeout=20, stream=True)
            if not img_resp.ok:
                failed += 1
                print(f"[WARN] fetch failed HTTP {img_resp.status_code} for {key}")
                continue
            ctype = (img_resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype and not ctype.startswith("image/"):
                failed += 1
                print(f"[WARN] non-image content-type '{ctype}' for {key}")
                continue
            chunks = []
            total = 0
            oversized = False
            for chunk in img_resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_IMAGE_BYTES:
                    oversized = True
                    break
                chunks.append(chunk)
            if oversized or total == 0:
                failed += 1
                print(f"[WARN] skipped {key} (bytes={total}, oversized={oversized})")
                continue
            payload = b"".join(chunks)
            s3.put_object(
                Bucket=bucket,
                Key=key,
                Body=payload,
                ContentType=entry["content_type"],
                CacheControl="public, max-age=31536000, immutable",
            )
            uploaded += 1
            print(f"[UPLOADED] {pub_base}/{key} ({total} B)")
        except Exception as exc:
            failed += 1
            print(f"[WARN] upload failed for {key}: {_mask(str(exc))[:160]}")
        finally:
            if img_resp is not None:
                img_resp.close()

    ok = failed == 0
    print(
        f"[SUMMARY] ok={ok} mode=upload only_broken={only_broken} fetched={manifest['fetched']} "
        f"eligible={len(eligible)} skipped_healthy={skipped_healthy} uploaded={uploaded} "
        f"skipped_existing={skipped_existing} skipped_policy={len(skipped)} failed={failed}"
    )
    return {
        "ok": ok,
        "mode": "upload",
        "only_broken": only_broken,
        "fetched": manifest["fetched"],
        "eligible": len(eligible),
        "skipped_healthy": skipped_healthy,
        "broken_reasons": broken_reasons,
        "skipped_policy": len(skipped),
        "skip_counts": skip_counts,
        "uploaded": uploaded,
        "skipped_existing": skipped_existing,
        "failed": failed,
        "r2_configured": True,
        "boto3_available": True,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mirror pure public gallery wallpapers to Cloudflare R2.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Inspect manifest only without uploading (default).")
    mode.add_argument("--upload", action="store_true", help="Upload eligible wallpapers when all R2_* vars are set.")
    parser.add_argument(
        "--only-broken",
        action="store_true",
        help="Probe each eligible gallery URL and mirror only failing/slow (status >= 400 or timeout) images.",
    )
    parser.add_argument("--limit", type=int, default=60, help="Max public gallery items to fetch (1-100).")
    parser.add_argument("--base-url", default="", help="Optional Render base URL override.")
    args = parser.parse_args(argv)
    try:
        res = sync_wallpapers_to_r2(
            base_url=args.base_url,
            limit=args.limit,
            upload=bool(args.upload),
            only_broken=bool(args.only_broken),
        )
        return 0 if res.get("ok") else 1
    except Exception as exc:
        print(f"[FAIL] r2_wallpaper_sync failed: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
