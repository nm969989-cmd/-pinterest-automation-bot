"""
tag_sweep.py — One-Shot Multi-Region Amazon Affiliate Tag Sweep
================================================================
Paginates through ALL `tracked_links` on Render (`GET /api/tracked_links`),
runs `verify_and_repair_tag()` from `region_checker.py`, and posts ONLY
repaired URLs back to `POST /api/sync_deals`.

Safe dry-run mode when `SYNC_API_TOKEN` is unset.
"""

import os
import sys
import json
import urllib.parse
import urllib.request
import urllib.error

try:
    from region_checker import verify_and_repair_tag
except ImportError:
    from instabox_worker.region_checker import verify_and_repair_tag


def _get_base_url() -> str:
    return (
        os.environ.get("RENDER_BASE_URL")
        or os.environ.get("APP_BASE_URL")
        or "https://pinterest-automation-bot.onrender.com"
    ).strip().rstrip("/")


def _http_get_json(url: str, token: str = "", timeout: int = 20) -> dict | list:
    headers = {"User-Agent": "InstaBox-TagSweep/1.0", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_post_json(url: str, payload: dict, token: str, timeout: int = 25) -> dict:
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "User-Agent": "InstaBox-TagSweep/1.0",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
    }
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_tag_sweep(base_url: str = "", token: str = "", page_size: int = 25, max_pages: int = 40) -> dict:
    """
    Fetches all tracked_links in pages, repairs missing/wrong regional tags,
    and posts only repaired rows to POST /api/sync_deals.
    """
    base = (base_url or _get_base_url()).rstrip("/")
    tok = (token if token else os.environ.get("SYNC_API_TOKEN", "")).strip()
    dry_run = not bool(tok)

    if dry_run:
        print("[WARN] SYNC_API_TOKEN not set — running in SAFE DRY-RUN mode (no writes to Render).")

    total_checked = 0
    repaired_items = []
    offset = 0
    page_num = 0
    region_counts: dict[str, int] = {}

    while page_num < max_pages:
        qs = urllib.parse.urlencode({"limit": page_size, "offset": offset})
        url = f"{base}/api/tracked_links?{qs}"
        try:
            data = _http_get_json(url, token=tok)
        except urllib.error.HTTPError as e:
            print(f"[WARN] GET {url} failed: HTTP {e.code} {e.reason}")
            break
        except Exception as e:
            print(f"[WARN] GET {url} error: {e}")
            break

        if isinstance(data, dict):
            rows = data.get("links") or data.get("items") or data.get("results") or []
            next_offset = data.get("next_offset")
        elif isinstance(data, list):
            rows = data
            next_offset = None
        else:
            rows = []
            next_offset = None

        if not rows:
            break

        for row in rows:
            if not isinstance(row, dict):
                continue
            code = str(row.get("code") or "").strip()
            target_url = str(row.get("target_url") or row.get("url") or "").strip()
            if not code or not target_url:
                continue

            total_checked += 1
            fixed_url, region, was_fixed = verify_and_repair_tag(target_url)
            region_counts[region] = region_counts.get(region, 0) + 1

            if was_fixed and fixed_url != target_url:
                repaired_items.append({
                    "code": code,
                    "target_url": fixed_url,
                    "region": region,
                    "tag_fixed": True,
                })
                print(f"[OK] Repaired tag ({region}) code={code}")

        if next_offset is not None:
            next_off_int = int(next_offset)
            if next_off_int == 0 or next_off_int <= offset:
                break
            offset = next_off_int
        else:
            if len(rows) < page_size:
                break
            offset += page_size
        page_num += 1

    posted_count = 0
    if repaired_items and not dry_run:
        sync_url = f"{base}/api/sync_deals"
        try:
            # Post in batches of 25
            for i in range(0, len(repaired_items), 25):
                batch = repaired_items[i:i + 25]
                resp = _http_post_json(sync_url, {"deals": batch}, token=tok)
                if isinstance(resp, dict):
                    posted_count += int(resp.get("updated", resp.get("synced", len(batch))))
                else:
                    posted_count += len(batch)
            print(f"[OK] Synced {posted_count} repaired tag(s) to {sync_url}")
        except urllib.error.HTTPError as e:
            print(f"[WARN] POST {sync_url} failed: HTTP {e.code} {e.reason}")
        except Exception as e:
            print(f"[WARN] POST {sync_url} error: {e}")
    elif repaired_items and dry_run:
        print(f"[WARN] Dry-run: {len(repaired_items)} repaired item(s) NOT posted (SYNC_API_TOKEN unset).")

    summary = {
        "checked": total_checked,
        "repaired": len(repaired_items),
        "posted": posted_count,
        "dry_run": dry_run,
        "regions": region_counts,
    }
    print(
        f"[SUMMARY] checked={total_checked} repaired={len(repaired_items)} "
        f"posted={posted_count} dry_run={dry_run} regions={region_counts}"
    )
    return summary


if __name__ == "__main__":
    try:
        run_tag_sweep()
    except Exception as exc:
        print(f"[WARN] tag_sweep aborted: {exc}")
        sys.exit(1)
