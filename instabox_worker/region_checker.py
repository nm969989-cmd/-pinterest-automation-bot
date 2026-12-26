"""
region_checker.py — Multi-Region Amazon Affiliate Tag Verifier
===============================================================
Verifies that Amazon URLs carry the matching regional affiliate tag:
  - amazon.com -> AMAZON_AFFILIATE_TAG_US (default: animeasthet-20)
  - amazon.in  -> AMAZON_AFFILIATE_TAG_IN (default: animeasthet06-21)
  - amazon.de  -> AMAZON_AFFILIATE_TAG_DE (optional)
Returns repaired URL + region key ("us", "in", "de", "other") + tag_fixed bool.
"""

import os
import urllib.parse


def get_region_tags() -> dict:
    us = (
        os.environ.get("AMAZON_AFFILIATE_TAG_US")
        or os.environ.get("AMAZON_AFFILIATE_TAG")
        or "animeasthet-20"
    ).strip()
    ind = (os.environ.get("AMAZON_AFFILIATE_TAG_IN") or "animeasthet06-21").strip()
    de = (os.environ.get("AMAZON_AFFILIATE_TAG_DE") or "").strip()
    return {"us": us, "in": ind, "de": de}


def verify_and_repair_tag(url: str) -> tuple[str, str, bool]:
    """
    Checks an Amazon URL and ensures the matching regional `tag=` parameter is set.
    Returns (normalized_url, region_key, tag_was_fixed).
    """
    if not url or not url.startswith(("http://", "https://")):
        return url, "other", False

    parsed = urllib.parse.urlparse(url)
    host = (parsed.netloc or "").lower()
    tags = get_region_tags()

    region = "other"
    expected_tag = ""
    if "amazon.com" in host:
        region = "us"
        expected_tag = tags["us"]
    elif "amazon.in" in host:
        region = "in"
        expected_tag = tags["in"]
    elif "amazon.de" in host:
        region = "de"
        expected_tag = tags["de"]

    if not expected_tag:
        return url, region, False

    qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    current = (qs.get("tag") or [""])[0].strip()
    if current == expected_tag:
        return url, region, False

    qs["tag"] = [expected_tag]
    new_query = urllib.parse.urlencode(qs, doseq=True)
    fixed_url = urllib.parse.urlunparse(parsed._replace(query=new_query))
    return fixed_url, region, True
