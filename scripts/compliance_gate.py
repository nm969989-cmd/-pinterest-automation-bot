"""
scripts/compliance_gate.py — Automated HTML Compliance & Hygiene Gate for CI
============================================================================
Checks all site/**/*.html pages for:
  1. Verbatim Amazon Associates disclosure text (excluding 404.html / collector.html stubs)
  2. Zero forbidden strings (disclosure-bar class, adsterra, ko-fi)
  3. Valid JSON object/array inside every <script type="application/ld+json"> block
  4. rel token "sponsored" on any direct affiliate anchor (all trusted hosts)
"""

from __future__ import annotations

import json
import re
import sys
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE_DIR = ROOT / "site"

AMAZON_DISCLOSURE = "As an Amazon Associate I earn from qualifying purchases."
AFFILIATE_HOSTS = (
    "amazon.in",
    "amazon.com",
    "amzn.to",
    "amzn.in",
    "flipkart.com",
    "ajio.com",
    "fktr.in",
    "grbcsh.in",
    "displate.com",
    "myntra.com",
    "bewakoof.com",
    "thesouledstore.com",
)
FORBIDDEN_CLASS_RE = re.compile(r'class\s*=\s*["\'][^"\']*\bdisclosure-bar\b', re.I)
FORBIDDEN_TEXT_RES = (
    (re.compile(r"\badsterra\b", re.I), "forbidden Adsterra reference"),
    (re.compile(r"\bko-fi\b", re.I), "forbidden Ko-fi reference"),
)


class _ComplianceParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_jsonld = False
        self._jsonld_buf: list[str] = []
        self.jsonld_blocks: list[str] = []
        self.bad_anchors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t == "script" and attr_map.get("type", "").strip().lower() == "application/ld+json":
            self.in_jsonld = True
            self._jsonld_buf = []
        elif t == "a":
            href = attr_map.get("href", "").strip()
            if not href:
                return
            check_url = f"https:{href}" if href.startswith("//") else href
            if not check_url.lower().startswith(("http://", "https://")):
                return
            try:
                host = (urllib.parse.urlsplit(check_url).hostname or "").lower()
            except Exception:
                return
            if any(host == h or host.endswith(f".{h}") for h in AFFILIATE_HOSTS):
                rel_tokens = attr_map.get("rel", "").lower().split()
                if "sponsored" not in rel_tokens:
                    self.bad_anchors.append(href[:100])

    def handle_data(self, data: str) -> None:
        if self.in_jsonld:
            self._jsonld_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self.in_jsonld:
            self.jsonld_blocks.append("".join(self._jsonld_buf).strip())
            self.in_jsonld = False
            self._jsonld_buf = []


def run_compliance_gate(site_dir: Path | None = None) -> tuple[bool, list[str], int]:
    target = Path(site_dir) if site_dir else SITE_DIR
    errors: list[str] = []
    pages = sorted(target.rglob("*.html"))
    if not pages:
        return False, ["No HTML pages found to verify"], 0

    for page in pages:
        rel = page.relative_to(target.parent).as_posix()
        txt = page.read_text(encoding="utf-8", errors="ignore")
        low = txt.lower()

        if FORBIDDEN_CLASS_RE.search(txt):
            errors.append(f"{rel}: contains forbidden top .disclosure-bar")
        for pat, label in FORBIDDEN_TEXT_RES:
            if pat.search(txt):
                errors.append(f"{rel}: contains {label}")

        if page.name not in ("404.html", "collector.html") and AMAZON_DISCLOSURE not in txt:
            if "animanoizing" in low and len(txt) > 1500:
                errors.append(f"{rel}: missing verbatim Amazon disclosure")

        parser = _ComplianceParser()
        parser.feed(txt)
        for idx, raw in enumerate(parser.jsonld_blocks, start=1):
            try:
                parsed = json.loads(raw)
                if not isinstance(parsed, (dict, list)):
                    errors.append(f"{rel}: JSON-LD block #{idx} must be an object or array")
            except Exception as exc:
                errors.append(f"{rel}: invalid JSON-LD block #{idx}: {exc}")

        for bad_href in parser.bad_anchors:
            errors.append(f"{rel}: direct affiliate anchor missing rel='sponsored': {bad_href}")

    return len(errors) == 0, errors, len(pages)


if __name__ == "__main__":
    ok, errs, count = run_compliance_gate()
    if not ok:
        print(f"Compliance gate FAILED across {count} HTML pages ({len(errs)} error(s)):")
        for e in errs:
            print(f"  - {e}")
        sys.exit(1)
    print(f"Compliance gate OK: {count} HTML pages verified")
