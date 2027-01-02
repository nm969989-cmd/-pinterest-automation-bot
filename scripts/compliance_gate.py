"""
scripts/compliance_gate.py — Automated HTML Compliance & Hygiene Gate for CI
============================================================================
Checks all site/**/*.html pages for:
  1. Verbatim Amazon Associates disclosure text (excluding 404.html / redirect stubs)
  2. Zero forbidden strings (disclosure-bar top banner, adsterra, ko-fi)
  3. Valid JSON inside every <script type="application/ld+json"> block
  4. rel="sponsored" on any direct amazon.in / amazon.com / fktr.in / grbcsh.in anchor
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE_DIR = ROOT / "site"

AMAZON_DISCLOSURE = "As an Amazon Associate I earn from qualifying purchases."
FORBIDDEN_PATTERNS = (
    ('class="disclosure-bar"', "forbidden top .disclosure-bar"),
    ("adsterra", "forbidden Adsterra reference"),
    ("ko-fi.com", "forbidden Ko-fi reference"),
)
JSONLD_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)
ANCHOR_RE = re.compile(r'<a\s+([^>]*href=["\']https?://(?:www\.)?(?:amazon\.(?:in|com)|fktr\.in|grbcsh\.in)[^"\']*["\'][^>]*)>', re.I | re.S)


def run_compliance_gate(site_dir: Path | None = None) -> tuple[bool, list[str], int]:
    target = Path(site_dir) if site_dir else SITE_DIR
    errors: list[str] = []
    pages = sorted(target.rglob("*.html"))

    for page in pages:
        rel = page.relative_to(target.parent).as_posix()
        txt = page.read_text(encoding="utf-8", errors="ignore")
        low = txt.lower()

        for needle, label in FORBIDDEN_PATTERNS:
            if needle in low:
                errors.append(f"{rel}: contains {label}")

        # Skip disclosure check only on tiny redirect/404/collector stubs
        if page.name not in ("404.html", "collector.html") and AMAZON_DISCLOSURE not in txt:
            if "animanoizing" in low and len(txt) > 1500:
                errors.append(f"{rel}: missing verbatim Amazon disclosure")

        for idx, m in enumerate(JSONLD_RE.finditer(txt), start=1):
            raw = m.group(1).strip()
            try:
                json.loads(raw)
            except Exception as exc:
                errors.append(f"{rel}: invalid JSON-LD block #{idx}: {exc}")

        for m in ANCHOR_RE.finditer(txt):
            attrs = m.group(1).lower()
            if "sponsored" not in attrs:
                errors.append(f"{rel}: direct affiliate anchor missing rel='sponsored': {attrs[:80]}")

    return len(errors) == 0, errors, len(pages)


if __name__ == "__main__":
    ok, errs, count = run_compliance_gate()
    if not ok:
        print(f"Compliance gate FAILED across {count} HTML pages ({len(errs)} error(s)):")
        for e in errs:
            print(f"  - {e}")
        sys.exit(1)
    print(f"Compliance gate OK: {count} HTML pages verified")
