"""
build_static_hub.py — Cloudflare Pages Static Anime Deals Hub Generator
========================================================================
Pulls live verified anime merch links & price drops from Render's
`GET /api/tracked_links` endpoint (paginating via `next_offset`) plus
optional AniList trending titles from `/data/anime_deals/trending_anime.json`,
and generates a fast, modern, mobile-first static site inside `site/`.

Output:
  site/styles.css          — Clean dark anime-inspired responsive design system
  site/index.html          — Hero + Trending Chips + Featured Drops + Full Grid
  site/deals/index.html    — Full searchable catalog
  site/drops/index.html    — Verified >=15% price drops
  site/deals/<genre>.html  — 8 genre SEO landing pages
  site/sitemap.xml         — Search-engine sitemap
  site/robots.txt          — Robots rules referencing sitemap.xml
  site/_headers            — Cloudflare Pages security & caching headers

Every CTA routes through Render's `/r/<code>` tracker so geo-routing
(Amazon US/IN, EarnKaro, GrabCash, Cuelinks, ExtraPe, AliExpress, Shopee,
Impact, Displate) and Telegram click/revenue reporting stay 100% intact.
Zero Adsterra / third-party banner ads.
"""

import datetime
import html as _html
import json
import os
import sys
import urllib.parse
from pathlib import Path
import requests

DEFAULT_BASE = "https://pinterest-automation-bot.onrender.com"
DEFAULT_SITE_BASE = "https://animanoizing.pages.dev"
TRENDING_PATH = os.environ.get("TRENDING_OUT_PATH", "/data/anime_deals/trending_anime.json")

GENRES = ("shonen", "isekai", "romance", "horror", "mecha", "sports", "fantasy", "general")
GENRE_KEYWORDS = {
    "shonen": ("naruto", "one piece", "luffy", "zoro", "bleach", "dragon ball", "goku", "vegeta", "demon slayer", "tanjiro", "nezuko", "jujutsu", "gojo", "sukuna", "my hero", "deku", "attack on titan", "levi", "eren", "mikasa", "hunter x hunter", "black clover", "chainsaw man", "denji", "mob psycho"),
    "isekai": ("re:zero", "rem", "emilia", "overlord", "konosuba", "mushoku", "slime", "rimuru", "shield hero", "sword art", "sao", "no game", "eminence", "isekai"),
    "romance": ("horimiya", "kaguya", "toradora", "your name", "kimi no na wa", "rent a girlfriend", "my dress-up", "marin", "blue box", "violet evergarden", "quintessential", "fruit basket", "clannad", "silent voice"),
    "horror": ("tokyo ghoul", "kaneki", "parasyte", "death note", "light", "ryuk", "junji ito", "berserk", "guts", "hellsing", "another", "promised neverland", "dorohedoro"),
    "mecha": ("evangelion", "eva", "asuka", "rei", "gundam", "code geass", "lelouch", "gurren lagann", "darling in the franxx", "zero two", "86", "knightmare"),
    "sports": ("haikyuu", "hinata", "blue lock", "isagi", "kuroko", "slam dunk", "hajime no ippo", "free!", "yuri on ice"),
    "fantasy": ("frieren", "apothecary", "maomao", "fullmetal", "edward elric", "fairy tail", "seven deadly", "made in abyss", "steins gate", "spice and wolf", "solo leveling", "jinwoo"),
}

CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "CAD": "CA$", "JPY": "¥",
}

STYLES_CSS = """
:root {
  --bg: #0b0d17;
  --bg-elev: #121628;
  --card: rgba(20, 25, 45, 0.86);
  --card-border: rgba(148, 163, 184, 0.14);
  --text: #f1f5f9;
  --muted: #94a3b8;
  --accent: #6366f1;
  --accent-2: #8b5cf6;
  --emerald: #10b981;
  --amber: #f59e0b;
  --rose: #f43f5e;
  --radius: 16px;
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0;
  background: radial-gradient(circle at 12% 0%, #1e1b4b 0%, var(--bg) 42%, #07080f 100%);
  color: var(--text);
  font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  line-height: 1.5;
  min-height: 100vh;
}
a { color: inherit; text-decoration: none; }
.wrap { max-width: 1240px; margin: 0 auto; padding: 0 20px; }
header.nav {
  position: sticky; top: 0; z-index: 40;
  backdrop-filter: blur(14px);
  background: rgba(11, 13, 23, 0.78);
  border-bottom: 1px solid var(--card-border);
}
.nav-inner {
  display: flex; align-items: center; justify-content: space-between;
  gap: 16px; padding: 14px 0; flex-wrap: wrap;
}
.brand {
  display: flex; align-items: center; gap: 10px;
  font-weight: 800; font-size: 1.15rem; letter-spacing: -0.02em;
}
.brand-dot {
  width: 12px; height: 12px; border-radius: 50%;
  background: linear-gradient(135deg, var(--accent), var(--emerald));
  box-shadow: 0 0 14px rgba(99, 102, 241, 0.8);
}
.nav-links { display: flex; gap: 16px; flex-wrap: wrap; font-size: 0.92rem; color: var(--muted); }
.nav-links a:hover, .nav-links a.active { color: var(--text); }
.hero {
  padding: 44px 0 24px; text-align: center;
}
.hero-badge {
  display: inline-flex; align-items: center; gap: 8px;
  padding: 6px 14px; border-radius: 999px;
  background: rgba(99, 102, 241, 0.14);
  border: 1px solid rgba(99, 102, 241, 0.35);
  color: #c7d2fe; font-size: 0.82rem; font-weight: 600;
}
.hero h1 {
  margin: 16px auto 10px; max-width: 780px;
  font-size: clamp(2rem, 4.4vw, 3.1rem); line-height: 1.12; letter-spacing: -0.03em;
  background: linear-gradient(135deg, #ffffff 10%, #c7d2fe 55%, #6ee7b7 100%);
  -webkit-background-clip: text; background-clip: text; color: transparent;
}
.hero p { margin: 0 auto; max-width: 640px; color: var(--muted); font-size: 1.02rem; }
.stats-row {
  display: flex; justify-content: center; gap: 12px; flex-wrap: wrap;
  margin-top: 22px;
}
.stat-pill {
  padding: 8px 16px; border-radius: 12px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid var(--card-border);
  font-size: 0.86rem; color: #e2e8f0;
}
.toolbar {
  margin: 24px auto 18px;
  display: flex; flex-direction: column; gap: 14px;
}
.search-box {
  width: 100%; max-width: 560px; margin: 0 auto;
  display: flex; align-items: center;
  background: var(--bg-elev); border: 1px solid var(--card-border);
  border-radius: 14px; padding: 6px 14px;
}
.search-box input {
  width: 100%; background: transparent; border: none; outline: none;
  color: var(--text); font-size: 0.96rem; padding: 8px 6px;
}
.chips {
  display: flex; gap: 8px; flex-wrap: wrap; justify-content: center;
}
.chip {
  padding: 6px 13px; border-radius: 999px;
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid var(--card-border);
  color: #cbd5e1; font-size: 0.82rem; font-weight: 600;
  cursor: pointer; transition: all 0.16s ease;
}
.chip:hover, .chip.active {
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  border-color: transparent; color: #fff;
}
.section-head {
  display: flex; align-items: baseline; justify-content: space-between;
  gap: 12px; margin: 28px 0 14px;
}
.section-head h2 { margin: 0; font-size: 1.3rem; letter-spacing: -0.02em; }
.section-head a { color: #a5b4fc; font-size: 0.88rem; font-weight: 600; }
.grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}
@media (max-width: 1080px) { .grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 780px) { .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; } }
@media (max-width: 480px) { .grid { grid-template-columns: 1fr; } }
.card {
  display: flex; flex-direction: column;
  background: var(--card);
  border: 1px solid var(--card-border);
  border-radius: var(--radius);
  overflow: hidden;
  transition: transform 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease;
}
.card:hover {
  transform: translateY(-4px);
  border-color: rgba(99, 102, 241, 0.55);
  box-shadow: 0 14px 30px rgba(0, 0, 0, 0.38);
}
.thumb {
  position: relative; width: 100%; aspect-ratio: 4 / 3;
  background: linear-gradient(135deg, #1e243e, #111526);
  display: flex; align-items: center; justify-content: center;
  overflow: hidden;
}
.thumb img {
  width: 100%; height: 100%; object-fit: cover; display: block;
}
.thumb-fallback {
  font-size: 0.85rem; color: var(--muted); padding: 12px; text-align: center;
}
.badge {
  position: absolute; top: 10px; left: 10px;
  padding: 4px 10px; border-radius: 999px;
  font-size: 0.7rem; font-weight: 800; letter-spacing: 0.03em;
  text-transform: uppercase; color: #fff;
}
.badge-low { background: linear-gradient(135deg, #059669, #10b981); }
.badge-drop { background: linear-gradient(135deg, #d97706, #f59e0b); }
.badge-ok { background: rgba(99, 102, 241, 0.92); }
.card-body {
  padding: 14px; display: flex; flex-direction: column; gap: 8px; flex: 1;
}
.card-meta {
  display: flex; align-items: center; justify-content: space-between;
  gap: 8px; font-size: 0.76rem;
}
.anime-tag {
  color: #a5b4fc; font-weight: 700; text-transform: uppercase;
  letter-spacing: 0.04em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.price {
  color: #6ee7b7; font-weight: 800; font-size: 0.9rem; white-space: nowrap;
}
.card-title {
  margin: 0; font-size: 0.94rem; font-weight: 600; color: #f8fafc;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; min-height: 2.65em;
}
.cta {
  margin-top: auto; padding: 9px 12px; border-radius: 10px;
  text-align: center; font-size: 0.84rem; font-weight: 700;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  color: #fff;
}
.empty {
  grid-column: 1 / -1; text-align: center; padding: 38px 16px;
  color: var(--muted); background: rgba(255,255,255,0.02);
  border: 1px dashed var(--card-border); border-radius: var(--radius);
}
footer {
  margin-top: 56px; padding: 28px 0 40px;
  border-top: 1px solid var(--card-border);
  color: var(--muted); font-size: 0.84rem; text-align: center;
}
footer a { color: #a5b4fc; margin: 0 8px; }
"""

SEARCH_JS = """
<script>
(function(){
  const input = document.getElementById('dealSearch');
  const cards = Array.from(document.querySelectorAll('.card[data-search]'));
  const chips = Array.from(document.querySelectorAll('.chip[data-q]'));
  function apply(q) {
    const term = (q || '').trim().toLowerCase();
    let shown = 0;
    cards.forEach(c => {
      const ok = !term || (c.getAttribute('data-search') || '').includes(term);
      c.style.display = ok ? '' : 'none';
      if (ok) shown++;
    });
    const el = document.getElementById('matchCount');
    if (el) el.textContent = shown + ' deal' + (shown === 1 ? '' : 's') + ' shown';
  }
  if (input) input.addEventListener('input', e => {
    chips.forEach(ch => ch.classList.remove('active'));
    apply(e.target.value);
  });
  chips.forEach(ch => ch.addEventListener('click', () => {
    const q = ch.getAttribute('data-q') || '';
    const was = ch.classList.contains('active');
    chips.forEach(x => x.classList.remove('active'));
    if (was) {
      if (input) input.value = '';
      apply('');
    } else {
      ch.classList.add('active');
      if (input) input.value = q;
      apply(q);
    }
  }));
})();
</script>
"""

CF_HEADERS = """/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  X-Frame-Options: SAMEORIGIN
/styles.css
  Cache-Control: public, max-age=86400
/*.html
  Cache-Control: public, max-age=300
/sitemap.xml
  Cache-Control: public, max-age=3600
"""


def _classify_genre(anime: str, title: str) -> str:
    text = f"{anime} {title}".lower()
    for genre, kws in GENRE_KEYWORDS.items():
        if any(k in text for k in kws):
            return genre
    return "general"


def _fetch_tracked_links(links_url: str, sync_token: str, max_pages: int = 8) -> list[dict]:
    items: list[dict] = []
    seen_codes: set[str] = set()
    offset = 0
    headers = {
        "Authorization": f"Bearer {sync_token}",
        "X-Sync-Token": sync_token,
        "Accept": "application/json",
    }
    for _ in range(max_pages):
        sep = "&" if "?" in links_url else "?"
        url = f"{links_url}{sep}limit=50&offset={offset}"
        r = requests.get(url, headers=headers, timeout=20)
        if not r.ok:
            break
        try:
            body = r.json()
        except ValueError:
            break
        batch = body.get("links") or body.get("items") or []
        if not isinstance(batch, list) or not batch:
            break
        for row in batch:
            if not isinstance(row, dict):
                continue
            code = str(row.get("code") or "").strip()
            target = str(row.get("target_url") or "").strip()
            if not code or code in seen_codes or not target.startswith(("http://", "https://")):
                continue
            seen_codes.add(code)
            items.append(row)
        nxt = body.get("next_offset")
        if nxt is None or int(nxt) <= offset:
            break
        offset = int(nxt)
    return items


def _load_trending() -> list[str]:
    p = Path(TRENDING_PATH)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        return [str(x.get("title") if isinstance(x, dict) else x).strip() for x in data if x][:10]
    except Exception:
        return []


def _format_price(item: dict) -> str:
    raw = item.get("last_price")
    if raw is None:
        return ""
    try:
        num = float(raw)
        if num <= 0:
            return ""
    except (TypeError, ValueError):
        return ""
    cur = str(item.get("price_currency") or "USD").strip().upper()
    sym = CURRENCY_SYMBOLS.get(cur, f"{cur} ")
    return f"{sym}{num:,.2f}"


def _render_card(item: dict, render_base: str) -> str:
    code = str(item.get("code") or "").strip()
    enc_code = urllib.parse.quote(code, safe="")
    href = f"{render_base}/r/{enc_code}"
    anime = str(item.get("anime_name") or item.get("anime") or "Anime").strip()
    title = str(item.get("title") or "Curated Anime Collectible").strip()
    img = str(item.get("image_url") or "").strip()
    is_drop = bool(item.get("is_price_drop"))
    is_low = bool(item.get("is_lowest_30d"))
    try:
        drop_pct = int(round(float(item.get("drop_pct") or 0)))
    except (TypeError, ValueError):
        drop_pct = 0

    if is_low and drop_pct >= 15:
        badge = f'<span class="badge badge-low">Lowest 30d -{drop_pct}%</span>'
    elif is_drop and drop_pct >= 15:
        badge = f'<span class="badge badge-drop">Drop -{drop_pct}%</span>'
    else:
        badge = '<span class="badge badge-ok">Verified</span>'

    safe_anime = _html.escape(anime, quote=True)
    safe_title = _html.escape(title, quote=True)
    safe_href = _html.escape(href, quote=True)
    price_str = _html.escape(_format_price(item))
    price_html = f'<span class="price">{price_str}</span>' if price_str else ""
    genre = _classify_genre(anime, title)
    search_blob = _html.escape(f"{anime} {title} {genre}".lower(), quote=True)

    if img.startswith(("http://", "https://")):
        safe_img = _html.escape(img, quote=True)
        thumb_inner = (
            f'<img src="{safe_img}" alt="{safe_title}" loading="lazy" '
            f'onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'block\';">'
            f'<span class="thumb-fallback" style="display:none;">{safe_anime}</span>'
        )
    else:
        thumb_inner = f'<span class="thumb-fallback">{safe_anime}</span>'

    return (
        f'<a class="card" href="{safe_href}" rel="sponsored noopener" target="_blank" data-search="{search_blob}">'
        f'<div class="thumb">{thumb_inner}{badge}</div>'
        f'<div class="card-body">'
        f'<div class="card-meta"><span class="anime-tag">{safe_anime}</span>{price_html}</div>'
        f'<h3 class="card-title">{safe_title}</h3>'
        f'<span class="cta">Check Deal →</span>'
        f'</div></a>'
    )


def _page_shell(
    title: str,
    description: str,
    canonical_url: str,
    body_html: str,
    css_href: str,
    nav_prefix: str,
    active: str,
    og_image: str = "",
    updated_label: str = "",
) -> str:
    safe_title = _html.escape(title, quote=True)
    safe_desc = _html.escape(description, quote=True)
    safe_canon = _html.escape(canonical_url, quote=True)
    og_img_tag = f'<meta property="og:image" content="{_html.escape(og_image, quote=True)}">' if og_image else ""

    def _cls(name: str) -> str:
        return ' class="active"' if active == name else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="google-site-verification" content="Pn87lzTFfM8nE5dqCL9qmsoNCCO4DZCWIa1yfabfzUk" />
  <title>{safe_title}</title>
  <meta name="description" content="{safe_desc}">
  <link rel="canonical" href="{safe_canon}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{safe_title}">
  <meta property="og:description" content="{safe_desc}">
  <meta property="og:url" content="{safe_canon}">
  {og_img_tag}
  <meta name="twitter:card" content="summary_large_image">
  <link rel="stylesheet" href="{css_href}">
</head>
<body>
  <header class="nav">
    <div class="wrap nav-inner">
      <a class="brand" href="{nav_prefix}index.html"><span class="brand-dot"></span>Animanoizing Deals</a>
      <nav class="nav-links">
        <a href="{nav_prefix}index.html"{_cls("home")}>Home</a>
        <a href="{nav_prefix}deals/index.html"{_cls("deals")}>All Deals</a>
        <a href="{nav_prefix}drops/index.html"{_cls("drops")}>Price Drops</a>
        <a href="{nav_prefix}deals/shonen.html"{_cls("shonen")}>Shonen</a>
        <a href="{nav_prefix}deals/isekai.html"{_cls("isekai")}>Isekai</a>
        <a href="{nav_prefix}deals/fantasy.html"{_cls("fantasy")}>Fantasy</a>
        <a href="{nav_prefix}privacy/index.html">Privacy</a>
      </nav>
    </div>
  </header>
  <main class="wrap">
    {body_html}
  </main>
  <footer>
    <div class="wrap">
      <p>Verified anime figures, posters &amp; streetwear · India (Amazon IN, EarnKaro, GrabCash) &amp; Global (Amazon US, AliExpress, Displate).</p>
      <p>As an affiliate partner we may earn from qualifying purchases at no extra cost to you. Last updated: {_html.escape(updated_label)}.</p>
      <p>
        <a href="{nav_prefix}index.html">Home</a>
        <a href="{nav_prefix}deals/index.html">All Deals</a>
        <a href="{nav_prefix}drops/index.html">Price Drops</a>
        <a href="{nav_prefix}sitemap.xml">Sitemap</a>
        <a href="{nav_prefix}privacy/index.html">Privacy</a>
      </p>
    </div>
  </footer>
  {SEARCH_JS}
</body>
</html>
"""


def build_static_hub(out_dir: str = "", render_base: str = "", site_base: str = "") -> dict:
    r_base = (render_base or os.environ.get("RENDER_BASE_URL") or os.environ.get("APP_BASE_URL") or DEFAULT_BASE).strip().rstrip("/")
    s_base = (site_base or os.environ.get("STATIC_SITE_URL") or DEFAULT_SITE_BASE).strip().rstrip("/")
    links_url = (os.environ.get("RENDER_LINKS_URL") or f"{r_base}/api/tracked_links").strip()
    sync_token = (os.environ.get("SYNC_API_TOKEN") or "").strip()

    if out_dir:
        site_dir = Path(out_dir)
    else:
        site_dir = Path(__file__).resolve().parent.parent / "site"

    if not sync_token:
        print("[FAIL] SYNC_API_TOKEN is required to fetch live tracked_links")
        return {"ok": False, "error": "missing SYNC_API_TOKEN"}

    items = _fetch_tracked_links(links_url, sync_token)
    # Sort: lowest 30d first, then price drops, then highest drop_pct, then items with images
    items.sort(
        key=lambda x: (
            1 if x.get("is_lowest_30d") else 0,
            1 if x.get("is_price_drop") else 0,
            float(x.get("drop_pct") or 0),
            1 if str(x.get("image_url") or "").startswith(("http://", "https://")) else 0,
        ),
        reverse=True,
    )
    drops = [x for x in items if x.get("is_price_drop") and float(x.get("drop_pct") or 0) >= 15]
    trending = _load_trending()
    updated_label = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    today_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

    (site_dir / "deals").mkdir(parents=True, exist_ok=True)
    (site_dir / "drops").mkdir(parents=True, exist_ok=True)

    (site_dir / "styles.css").write_text(STYLES_CSS.strip() + "\n", encoding="utf-8")
    (site_dir / "_headers").write_text(CF_HEADERS.strip() + "\n", encoding="utf-8")

    sample_og = next((str(x.get("image_url")) for x in items if str(x.get("image_url") or "").startswith(("http://", "https://"))), "")

    # Trending chips HTML
    chip_items = [
        f'<button type="button" class="chip" data-q="{_html.escape(t.lower(), quote=True)}">{_html.escape(t)}</button>'
        for t in trending[:8]
    ]
    if not chip_items:
        for fallback_t in ("Naruto", "One Piece", "Attack on Titan", "Demon Slayer", "Jujutsu Kaisen", "Re:Zero"):
            chip_items.append(f'<button type="button" class="chip" data-q="{fallback_t.lower()}">{fallback_t}</button>')
    chips_html = "\n".join(chip_items)

    genre_links_html = "\n".join(
        f'<a class="chip" href="{{prefix}}deals/{g}.html">{g.capitalize()}</a>'
        for g in GENRES
    )

    all_cards = "\n".join(_render_card(x, r_base) for x in items) or '<div class="empty">Fresh verified anime deals are syncing — check back shortly!</div>'
    drop_cards = "\n".join(_render_card(x, r_base) for x in drops) or '<div class="empty">No ≥15% verified price drops right now. Check back after the next scan!</div>'

    # 1. Home page (site/index.html)
    home_body = f"""
    <section class="hero">
      <span class="hero-badge">⚡ Auto-Verified Stock &amp; Price Drops</span>
      <h1>Curated Anime Figures, Hoodies &amp; Wall Art Deals</h1>
      <p>Fast, ad-free anime deals hub — automatically geo-routed for India (UPI/COD) &amp; Worldwide shoppers.</p>
      <div class="stats-row">
        <span class="stat-pill">📦 <strong>{len(items)}</strong> Verified Links</span>
        <span class="stat-pill">🔥 <strong>{len(drops)}</strong> Price Drops (≥15%)</span>
        <span class="stat-pill">🕒 Updated {_html.escape(updated_label)}</span>
      </div>
      <div class="toolbar">
        <div class="search-box">
          <input id="dealSearch" type="search" placeholder="Search anime, figures, hoodies, posters..." aria-label="Search anime deals">
        </div>
        <div class="chips">{chips_html}</div>
        <div class="stats-row" style="margin-top:0;"><span id="matchCount" class="stat-pill">{len(items)} deals shown</span></div>
      </div>
    </section>
    """
    if drops:
        home_body += f"""
    <section>
      <div class="section-head">
        <h2>🔥 Verified Price Drops (≥15% Off)</h2>
        <a href="drops/index.html">View all drops →</a>
      </div>
      <div class="grid">{drop_cards}</div>
    </section>"""
    home_body += f"""
    <section>
      <div class="section-head">
        <h2>Browse by Genre</h2>
      </div>
      <div class="chips" style="justify-content:flex-start;">{genre_links_html.replace("{prefix}", "")}</div>
    </section>
    <section>
      <div class="section-head">
        <h2>✨ Latest Verified Anime Deals</h2>
        <a href="deals/index.html">Full catalog →</a>
      </div>
      <div class="grid">{all_cards}</div>
    </section>"""

    (site_dir / "index.html").write_text(
        _page_shell(
            "Animanoizing — Verified Anime Deals & Price Drops",
            "Auto-verified anime figures, manga, hoodies, and wall art deals with India UPI/COD and global shipping.",
            f"{s_base}/",
            home_body,
            "styles.css",
            "",
            "home",
            og_image=sample_og,
            updated_label=updated_label,
        ),
        encoding="utf-8",
    )

    # 2. Full Deals page (site/deals/index.html)
    deals_body = f"""
    <section class="hero" style="padding-bottom:10px;">
      <h1>All Verified Anime Deals</h1>
      <p>Every link is periodically checked for stock and affiliate tag integrity.</p>
      <div class="toolbar">
        <div class="search-box">
          <input id="dealSearch" type="search" placeholder="Filter all {len(items)} deals..." aria-label="Filter deals">
        </div>
        <div class="chips">{genre_links_html.replace("{prefix}", "../")}</div>
      </div>
    </section>
    <div class="grid">{all_cards}</div>"""
    (site_dir / "deals" / "index.html").write_text(
        _page_shell(
            "All Anime Deals | Animanoizing",
            "Browse all verified anime merchandise, collectibles, and apparel deals.",
            f"{s_base}/deals/",
            deals_body,
            "../styles.css",
            "../",
            "deals",
            og_image=sample_og,
            updated_label=updated_label,
        ),
        encoding="utf-8",
    )

    # 3. Price Drops page (site/drops/index.html)
    drops_body = f"""
    <section class="hero" style="padding-bottom:10px;">
      <span class="hero-badge">🔥 Real Historical Drops (30d / 7d High)</span>
      <h1>Verified Anime Price Drops</h1>
      <p>Only genuine ≥15% drops verified against historical price tracking — no fake discounts.</p>
    </section>
    <div class="grid">{drop_cards}</div>"""
    (site_dir / "drops" / "index.html").write_text(
        _page_shell(
            "Anime Price Drops (15%+ Off) | Animanoizing",
            "Real verified anime merch price drops tracked daily against 30-day highs.",
            f"{s_base}/drops/",
            drops_body,
            "../styles.css",
            "../",
            "drops",
            og_image=sample_og,
            updated_label=updated_label,
        ),
        encoding="utf-8",
    )

    # 4. Genre pages (site/deals/<genre>.html)
    sitemap_urls = [f"{s_base}/", f"{s_base}/deals/", f"{s_base}/drops/"]
    for g in GENRES:
        g_items = [x for x in items if _classify_genre(str(x.get("anime_name") or ""), str(x.get("title") or "")) == g]
        g_cards = "\n".join(_render_card(x, r_base) for x in g_items) or f'<div class="empty">No {g.capitalize()} deals indexed yet — browse <a href="index.html" style="color:#a5b4fc;">all deals</a>.</div>'
        g_body = f"""
        <section class="hero" style="padding-bottom:10px;">
          <h1>{g.capitalize()} Anime Deals</h1>
          <p>{len(g_items)} verified {g.capitalize()} figures, apparel &amp; collectibles.</p>
          <div class="toolbar"><div class="chips">{genre_links_html.replace("{prefix}", "../")}</div></div>
        </section>
        <div class="grid">{g_cards}</div>"""
        (site_dir / "deals" / f"{g}.html").write_text(
            _page_shell(
                f"{g.capitalize()} Anime Deals | Animanoizing",
                f"Verified {g.capitalize()} anime figures, hoodies, posters, and collectibles.",
                f"{s_base}/deals/{g}.html",
                g_body,
                "../styles.css",
                "../",
                g,
                og_image=sample_og,
                updated_label=updated_label,
            ),
            encoding="utf-8",
        )
        sitemap_urls.append(f"{s_base}/deals/{g}.html")

    # 5. Sitemap & robots.txt
    sm_entries = "\n".join(
        f"  <url><loc>{_html.escape(u)}</loc><lastmod>{today_iso}</lastmod></url>"
        for u in sitemap_urls
    )
    (site_dir / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{sm_entries}\n"
        "</urlset>\n",
        encoding="utf-8",
    )
    (site_dir / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {s_base}/sitemap.xml\n",
        encoding="utf-8",
    )

    pages_count = 3 + len(GENRES)
    print(f"[OK] Built static hub in {site_dir}: items={len(items)} drops={len(drops)} pages={pages_count} trending={len(trending)}")
    print(f"[SUMMARY] ok=True items={len(items)} drops={len(drops)} pages={pages_count}")
    return {"ok": True, "items": len(items), "drops": len(drops), "pages": pages_count}


if __name__ == "__main__":
    res = build_static_hub()
    sys.exit(0 if res.get("ok") else 1)
