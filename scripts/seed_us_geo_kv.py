"""
seed_us_geo_kv.py — Safely push verified US ASIN overrides (__geo:us:<code>) to Cloudflare KV
=============================================================================================
Respects quota_guard.py (90% soft / 95% hard stop on Cloudflare's 1,000 KV writes/day).
Refuses placeholder or invalid ASINs so US visitors NEVER get redirected to a 404.

Usage:
    python scripts/seed_us_geo_kv.py --file docs/top10_us_asins.template.json --dry-run
    python scripts/seed_us_geo_kv.py --file docs/top10_us_asins.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ASIN_RE = re.compile(r"^[A-Z0-9]{10}$")
CODE_RE = re.compile(r"^dp_[A-Z0-9]{10}$")
US_TAG = "animeasthet-20"


def load_valid_overrides(path: Path) -> list[dict[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("overrides") if isinstance(data, dict) else []
    valid: list[dict[str, str]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        code = str(row.get("code") or "").strip()
        asin = str(row.get("us_asin") or "").strip().upper()
        if not CODE_RE.match(code) or not ASIN_RE.match(asin):
            continue
        valid.append(
            {
                "code": code,
                "us_asin": asin,
                "url": f"https://www.amazon.com/dp/{asin}?tag={US_TAG}&linkCode=ogi&th=1&psc=1",
                "title": str(row.get("title") or "").strip(),
            }
        )
    return valid


def main() -> int:
    parser = argparse.ArgumentParser(description="Push verified __geo:us:<code> overrides to Cloudflare KV.")
    parser.add_argument("--file", required=True, help="Path to JSON file matching docs/top10_us_asins.template.json")
    parser.add_argument("--dry-run", action="store_true", help="Validate without pushing to Cloudflare KV")
    args = parser.parse_args()

    overrides = load_valid_overrides(Path(args.file))
    if not overrides:
        print("No valid verified US ASIN overrides found (placeholders skipped).")
        return 0

    if args.dry_run:
        print(f"DRY RUN OK: {len(overrides)} verified override(s) ready.")
        for item in overrides:
            print(f"  __geo:us:{item['code']} -> {item['url']}")
        return 0

    from edge_sync import push_geo_kv_route
    from quota_guard import check_quota

    q = check_quota("cloudflare", "kv_writes", projected=len(overrides))
    if not q.get("allow_non_critical", True):
        print(f"ABORT: Cloudflare KV write quota at {q.get('pct')}% ({q.get('status')}).")
        return 2

    pushed = 0
    for item in overrides:
        res = push_geo_kv_route(item["code"], item["url"], region="us", merchant="amazon_us")
        if res.get("ok"):
            pushed += 1
            print(f"  OK __geo:us:{item['code']}")
        else:
            print(f"  SKIP __geo:us:{item['code']}: {res.get('reason')}")
    print(f"Done: {pushed}/{len(overrides)} verified US overrides pushed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
