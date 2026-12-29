"""
in_fashion_finder.py — Indian Anime Fashion Deal Link Finder (EarnKaro)
=======================================================================
Builds & HTTP-checks curated Flipkart, Myntra, and Ajio anime fashion
search/category URLs so you can convert the best ones in 1 click on
EarnKaro ("Make Links") and paste the winning link into `/setearnkaro`.
No CAPTCHA bypassing or scraping of gated pages — lightweight status checks only.
"""

import sys
import requests

CANDIDATES = [
    ("Flipkart", "Anime Oversized T-Shirts", "https://www.flipkart.com/search?q=anime+oversized+t+shirt"),
    ("Flipkart", "Naruto Hoodies & Jackets", "https://www.flipkart.com/search?q=naruto+hoodie+men"),
    ("Flipkart", "One Piece Streetwear", "https://www.flipkart.com/search?q=one+piece+anime+t+shirt"),
    ("Myntra", "Anime Graphic Tees", "https://www.myntra.com/anime-tshirts"),
    ("Myntra", "Anime Hoodies", "https://www.myntra.com/anime-hoodies"),
    ("Ajio", "Anime T-Shirts & Merch", "https://www.ajio.com/search/?text=anime%20tshirt"),
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-IN,en;q=0.9",
}


def find_indian_fashion_deals() -> dict:
    verified = []
    unreachable = []
    for store, label, url in CANDIDATES:
        status = 0
        try:
            r = requests.get(url, headers=HEADERS, timeout=10, allow_redirects=True, stream=True)
            status = r.status_code
            r.close()
        except Exception:
            status = 0

        if 200 <= status < 400:
            verified.append({"store": store, "label": label, "url": url, "status": status})
            print(f"[OK] {store} | {label} (HTTP {status})\n     {url}")
        else:
            # Some Indian CDNs block datacenter IPs (403/timeout); still show link clearly as unverified
            unreachable.append({"store": store, "label": label, "url": url, "status": status})
            print(f"[LIST] {store} | {label} (HTTP {status or 'timeout'} from worker)\n       {url}")

    print("\nTip: Convert any link above at earnkaro.com -> Make Links, then send:")
    print("/setearnkaro <generated_link>")
    print(f"[SUMMARY] verified={len(verified)} total={len(CANDIDATES)}")
    return {"ok": True, "verified": verified, "unreachable": unreachable}


if __name__ == "__main__":
    res = find_indian_fashion_deals()
    sys.exit(0 if res["ok"] else 1)
