"""
build_static_hub.py — Cloudflare Pages Static Anime Deals Hub Generator
========================================================================
Pulls live verified anime merch links & price drops from Render's
`GET /api/tracked_links` endpoint (paginating via `next_offset`) plus
optional AniList trending titles from `/data/anime_deals/trending_anime.json`,
and generates a fast, Obsidian Collector static site inside `site/`.

Design System: Google Stitch "Animanoizing Deals — Obsidian Collector"
  - Canvas: #09090b | Surfaces: #111114 / #16161b | Hairline: #27272a
  - Fonts: Space Grotesk (display) + Inter (UI & tabular-nums prices)
  - Accents: #6366f1 -> #8b5cf6 (CTA), #10b981 (Verified/Lowest 30d), #f59e0b/#f43f5e (Drops)

Output:
  site/styles.css          — Premium Obsidian Collector design system
  site/index.html          — Compact Hero + Featured Spotlight + Category Tabs + Grid
  site/deals/index.html    — Full searchable catalog with category tabs
  site/drops/index.html    — Verified >=15% price drops
  site/deals/<genre>.html  — 8 genre SEO landing pages
  site/sitemap.xml         — Search-engine sitemap (clean extensionless URLs)
  site/robots.txt          — Robots rules referencing sitemap.xml
  site/_headers            — Cloudflare Pages security & caching headers

Every CTA routes through Render's `/r/<code>` tracker so geo-routing
(Amazon US/IN, EarnKaro, GrabCash, Cuelinks, ExtraPe, AliExpress, Shopee,
Impact, Displate) and Telegram click/revenue reporting stay 100% intact.
Zero Adsterra / third-party banner ads.
"""

import datetime
import hashlib
import html as _html
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path
import requests

DEFAULT_BASE = "https://pinterest-automation-bot.onrender.com"
DEFAULT_SITE_BASE = "https://animanoizing.pages.dev"
TRENDING_PATH = os.environ.get("TRENDING_OUT_PATH", "/data/anime_deals/trending_anime.json")
USD_TO_INR_RATE = float(os.environ.get("USD_TO_INR_RATE", "93.70"))

GENRES = ("shonen", "isekai", "romance", "horror", "mecha", "sports", "fantasy", "general")
GENRE_KEYWORDS = {
    "shonen": ("naruto", "one piece", "luffy", "zoro", "bleach", "dragon ball", "goku", "vegeta", "demon slayer", "tanjiro", "nezuko", "jujutsu", "gojo", "sukuna", "my hero", "deku", "izuku", "midoriya", "attack on titan", "levi", "eren", "mikasa", "hunter x hunter", "black clover", "chainsaw man", "denji", "mob psycho", "gachiakuta"),
    "isekai": ("re:zero", "rem", "emilia", "overlord", "konosuba", "mushoku", "slime", "rimuru", "shield hero", "sword art", "sao", "no game", "eminence", "isekai"),
    "romance": ("horimiya", "kaguya", "toradora", "your name", "kimi no na wa", "rent a girlfriend", "my dress-up", "marin", "blue box", "violet evergarden", "quintessential", "fruit basket", "clannad", "silent voice"),
    "horror": ("tokyo ghoul", "kaneki", "parasyte", "death note", "ryuk", "junji ito", "berserk", "guts", "hellsing", "promised neverland", "dorohedoro"),
    "mecha": ("evangelion", "eva", "asuka", "gundam", "code geass", "lelouch", "gurren lagann", "darling in the franxx", "zero two", "86", "knightmare"),
    "sports": ("haikyuu", "hinata", "blue lock", "isagi", "kuroko", "slam dunk", "hajime no ippo", "yuri on ice"),
    "fantasy": ("frieren", "freeren", "apothecary", "maomao", "fullmetal", "edward elric", "fairy tail", "seven deadly", "made in abyss", "steins gate", "spice and wolf", "solo leveling", "jinwoo"),
}

SERIES_PATTERNS = (
    ("re:zero", "Re:Zero"),
    ("jujutsu kaisen", "Jujutsu Kaisen"),
    ("attack on titan", "Attack on Titan"),
    ("levi ackerman", "Attack on Titan"),
    ("one piece", "One Piece"),
    ("luffy", "One Piece"),
    ("zoro", "One Piece"),
    ("naruto", "Naruto"),
    ("demon slayer", "Demon Slayer"),
    ("tanjiro", "Demon Slayer"),
    ("nezuko", "Demon Slayer"),
    ("my hero academia", "My Hero Academia"),
    ("izuku midoriya", "My Hero Academia"),
    ("deku", "My Hero Academia"),
    ("frieren", "Frieren"),
    ("freeren", "Frieren"),
    ("gachiakuta", "Gachiakuta"),
    ("chainsaw man", "Chainsaw Man"),
    ("dragon ball", "Dragon Ball"),
    ("goku", "Dragon Ball"),
    ("bleach", "Bleach"),
    ("berserk", "Berserk"),
    ("evangelion", "Evangelion"),
    ("gundam", "Gundam"),
    ("haikyuu", "Haikyuu"),
    ("blue lock", "Blue Lock"),
    ("solo leveling", "Solo Leveling"),
    ("black clover", "Black Clover"),
    ("apothecary", "Apothecary Diaries"),
    ("spy x family", "Spy x Family"),
    ("tokyo ghoul", "Tokyo Ghoul"),
    ("death note", "Death Note"),
    ("hunter x hunter", "Hunter x Hunter"),
    ("fullmetal", "Fullmetal Alchemist"),
    ("gojo", "Jujutsu Kaisen"),
    ("sukuna", "Jujutsu Kaisen"),
)

CATEGORY_KEYWORDS = {
    "figures": ("figure", "statue", "figma", "nendoroid", "pvc", "scale", "blind box", "plush", "funko", "collectible", "toy", "keychain", "controller"),
    "hoodies": ("hoodie", "sweatshirt", "t-shirt", "shirt", "tee", "jacket", "jersey", "apparel", "cosplay", "cap", "hat", "socks", "beanie"),
    "wall-art": ("poster", "wall art", "print", "canvas", "displate", "wallpaper", "tapestry", "scroll", "frame", "art ", "lockscreen", "oled"),
    "manga": ("manga", "box set", "light novel", "comic", "book", "artbook", "volume", "band 1"),
}

LOW_QUALITY_SUBSTRINGS = (
    "anime product",
    "do you enjoy reading this channel",
    "free aesthetic art",
    "join our telegram",
    "subscribe for more",
)

CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "CAD": "CA$", "JPY": "¥",
}

CATEGORY_ICONS = {
    "figures": ("🗿", "Figure"),
    "hoodies": ("👕", "Apparel"),
    "wall-art": ("🖼️", "Wall Art"),
    "manga": ("📚", "Manga"),
}

STYLES_CSS = """
:root {
  --obsidian: #09090b;
  --surface: #111114;
  --elevated: #16161b;
  --hover: #1c1c22;
  --border: rgba(255, 255, 255, 0.08);
  --border-bright: rgba(255, 255, 255, 0.16);
  --border-solid: #27272a;
  --text: #f4f4f5;
  --muted: #a1a1aa;
  --subtle: #8a8a96;
  --primary: #4f46e5;
  --indigo: #6366f1;
  --violet: #8b5cf6;
  --amber: #f59e0b;
  --amber-bg: #2d1e04;
  --rose: #f43f5e;
  --rose-bg: #330b14;
  --emerald: #10b981;
  --emerald-bg: #062c21;
  --radius-sm: 6px;
  --radius: 10px;
  --radius-md: 12px;
  --radius-lg: 16px;
  --radius-xl: 20px;
  --ease: cubic-bezier(0.2, 0, 0, 1);
  --font-display: "Space Grotesk", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  --font-body: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}

* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
html, body {
  margin: 0; padding: 0;
  background:
    radial-gradient(900px 420px at 12% -6%, rgba(99, 102, 241, 0.14), transparent 62%),
    radial-gradient(700px 360px at 88% 0%, rgba(139, 92, 246, 0.10), transparent 60%),
    var(--obsidian);
  color: var(--text);
  font-family: var(--font-body);
  line-height: 1.5;
  min-height: 100vh;
  -webkit-font-smoothing: antialiased;
}
a { color: inherit; text-decoration: none; }
button { font-family: inherit; }

.wrap { max-width: 1360px; margin: 0 auto; padding: 0 32px; }
@media (max-width: 640px) { .wrap { padding: 0 16px; } }

/* ── Glassmorphic Sticky Navbar ───────────────────────────────────────────── */
header.nav {
  position: sticky; top: 0; z-index: 50;
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  background: rgba(9, 9, 11, 0.84);
  border-bottom: 1px solid var(--border);
}
.nav-inner {
  display: flex; align-items: center; justify-content: space-between;
  gap: 16px; height: 64px;
}
.brand {
  display: inline-flex; align-items: center; gap: 10px;
  font-family: var(--font-display); font-weight: 700; font-size: 1.08rem;
  letter-spacing: -0.025em; white-space: nowrap; flex-shrink: 0;
}
.brand-dot {
  width: 10px; height: 10px; border-radius: 50%;
  background: linear-gradient(135deg, var(--indigo), var(--emerald));
  box-shadow: 0 0 12px rgba(99, 102, 241, 0.85);
}
.nav-links {
  display: flex; align-items: center; gap: 6px;
  font-size: 0.88rem; font-weight: 500; color: var(--muted);
}
.nav-links a {
  padding: 7px 12px; border-radius: var(--radius);
  transition: color 150ms var(--ease), background 150ms var(--ease);
  white-space: nowrap;
}
.nav-links a:hover, .nav-links a.active {
  color: var(--text); background: rgba(255, 255, 255, 0.06);
}
.nav-right {
  display: flex; align-items: center; gap: 10px; flex-shrink: 0;
}
.trust-pill {
  display: inline-flex; align-items: center; gap: 7px;
  padding: 6px 12px; border-radius: 999px;
  background: var(--emerald-bg);
  border: 1px solid rgba(16, 185, 129, 0.28);
  color: #6ee7b7; font-size: 0.76rem; font-weight: 600;
  white-space: nowrap;
}
.trust-dot {
  width: 6px; height: 6px; border-radius: 50%;
  background: var(--emerald);
  box-shadow: 0 0 8px rgba(16, 185, 129, 0.9);
}
.cur-toggle {
  display: inline-flex; align-items: center;
  padding: 2px; border-radius: 999px;
  background: var(--elevated); border: 1px solid var(--border);
  gap: 2px; flex-shrink: 0;
}
.cur-btn {
  border: none; background: transparent; color: var(--muted);
  font-size: 0.74rem; font-weight: 700; line-height: 1;
  padding: 5px 8px; border-radius: 999px; cursor: pointer;
  transition: all 140ms var(--ease);
}
.cur-btn:hover { color: var(--text); }
.cur-btn.active {
  background: linear-gradient(135deg, var(--indigo), var(--violet));
  color: #fff;
}
.menu-toggle {
  display: none; align-items: center; justify-content: center;
  width: 38px; height: 38px; border-radius: var(--radius);
  background: var(--elevated); border: 1px solid var(--border);
  color: var(--text); font-size: 1.15rem; cursor: pointer;
}
.mobile-drawer {
  display: none; flex-direction: column; gap: 4px;
  padding: 12px 16px 16px;
  border-top: 1px solid var(--border);
  background: rgba(17, 17, 20, 0.98);
}
.mobile-drawer.open { display: flex; }
.mobile-drawer a {
  padding: 10px 12px; border-radius: var(--radius);
  color: var(--muted); font-size: 0.94rem; font-weight: 500;
}
.mobile-drawer a.active, .mobile-drawer a:hover {
  background: var(--hover); color: var(--text);
}
@media (max-width: 900px) {
  .nav-links { display: none; }
  .cur-toggle {
  display: inline-flex; align-items: center;
  padding: 2px; border-radius: 999px;
  background: var(--elevated); border: 1px solid var(--border);
  gap: 2px; flex-shrink: 0;
}
.cur-btn {
  border: none; background: transparent; color: var(--muted);
  font-size: 0.74rem; font-weight: 700; line-height: 1;
  padding: 5px 8px; border-radius: 999px; cursor: pointer;
  transition: all 140ms var(--ease);
}
.cur-btn:hover { color: var(--text); }
.cur-btn.active {
  background: linear-gradient(135deg, var(--indigo), var(--violet));
  color: #fff;
}
.menu-toggle { display: inline-flex; }
}
@media (max-width: 480px) {
  .trust-pill { display: none; }
}

/* ── Compact Hero + Above-the-Fold Featured Spotlight ─────────────────────── */
.hero-split {
  display: grid;
  grid-template-columns: minmax(0, 1.18fr) minmax(300px, 0.82fr);
  gap: 28px;
  align-items: center;
  padding: 32px 0 24px;
}
@media (max-width: 960px) {
  .hero-split { grid-template-columns: 1fr; padding: 24px 0 18px; gap: 20px; }
}
.hero-simple {
  padding: 28px 0 18px;
  max-width: 780px;
}
.hero-badge {
  display: inline-flex; align-items: center; gap: 8px;
  padding: 5px 12px; border-radius: 999px;
  background: #1a1a38;
  border: 1px solid rgba(99, 102, 241, 0.34);
  color: #c7d2fe; font-size: 0.78rem; font-weight: 600;
}
.hero-title {
  margin: 14px 0 10px;
  font-family: var(--font-display);
  font-size: clamp(1.9rem, 3.6vw, 2.75rem);
  font-weight: 700; line-height: 1.08; letter-spacing: -0.03em;
  color: var(--text);
}
.hero-title span {
  background: linear-gradient(135deg, #c7d2fe 0%, #a78bfa 55%, #6ee7b7 100%);
  -webkit-background-clip: text; background-clip: text; color: transparent;
}
.hero-sub {
  margin: 0; color: var(--muted); font-size: 0.98rem; max-width: 560px;
}
.hero-stats {
  display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px;
}
.stat-pill {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 6px 12px; border-radius: var(--radius);
  background: var(--surface); border: 1px solid var(--border);
  font-size: 0.82rem; color: var(--muted); font-variant-numeric: tabular-nums;
}
.stat-pill strong { color: var(--text); font-weight: 600; }

.search-wrap {
  margin-top: 18px;
  display: flex; align-items: center; gap: 10px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: 6px 10px 6px 14px;
  transition: border-color 150ms var(--ease);
  max-width: 620px;
}
.search-wrap:focus-within {
  border-color: rgba(99, 102, 241, 0.55);
}
.search-icon { color: var(--subtle); font-size: 0.95rem; flex-shrink: 0; }
.search-wrap input {
  flex: 1; min-width: 0; background: transparent; border: none; outline: none;
  color: var(--text); font-size: 0.94rem; padding: 8px 4px;
}
.search-wrap input::placeholder { color: var(--subtle); }
.match-badge {
  padding: 5px 10px; border-radius: var(--radius-sm);
  background: var(--elevated); border: 1px solid var(--border);
  color: var(--muted); font-size: 0.76rem; font-weight: 600;
  font-variant-numeric: tabular-nums; white-space: nowrap;
}

.chips-scroll {
  display: flex; gap: 8px; margin-top: 14px;
  overflow-x: auto; padding-bottom: 4px;
  scrollbar-width: none; -webkit-overflow-scrolling: touch;
}
.chips-scroll::-webkit-scrollbar { display: none; }
.chips-wrap {
  display: flex; gap: 8px; flex-wrap: wrap;
}
.chip {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 6px 13px; border-radius: 999px;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--muted); font-size: 0.8rem; font-weight: 600;
  cursor: pointer; white-space: nowrap; flex-shrink: 0;
  transition: all 150ms var(--ease);
}
.chip:hover {
  border-color: var(--border-bright); color: var(--text); background: var(--hover);
}
.chip.active {
  background: linear-gradient(135deg, var(--indigo), var(--violet));
  border-color: transparent; color: #fff;
}

/* Featured Spotlight Card */
.spotlight {
  position: relative;
  display: flex; flex-direction: column;
  background: var(--surface);
  border: 1px solid rgba(99, 102, 241, 0.3);
  border-radius: var(--radius-lg);
  overflow: hidden;
  transition: transform 200ms var(--ease), border-color 200ms var(--ease);
}
.spotlight:hover {
  transform: translateY(-2px);
  border-color: rgba(139, 92, 246, 0.6);
}
.spotlight-media {
  position: relative; width: 100%; aspect-ratio: 16 / 10;
  background: linear-gradient(135deg, #161623, #0e0e14);
  overflow: hidden; display: flex; align-items: center; justify-content: center;
  padding: 10px;
}
.spotlight-media.thumb-studio {
  background: #f4f4f5;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
  padding: 14px;
}
.spotlight-media img {
  max-width: 100%; max-height: 100%; width: auto; height: auto;
  object-fit: contain; display: block; border-radius: 8px;
}
.spotlight-label {
  position: absolute; top: 12px; right: 12px;
  padding: 4px 10px; border-radius: 999px;
  background: rgba(9, 9, 11, 0.78); backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.14);
  color: #e4e4e7; font-size: 0.72rem; font-weight: 700;
  letter-spacing: 0.04em; text-transform: uppercase;
}
.spotlight-body {
  padding: 16px 18px 18px; display: flex; flex-direction: column; gap: 10px;
}
.spotlight-title {
  margin: 0; font-family: var(--font-display);
  font-size: 1.12rem; font-weight: 600; line-height: 1.3;
  letter-spacing: -0.015em; color: var(--text);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}

/* ── Category Filter Tabs ─────────────────────────────────────────────────── */
.tabs-bar {
  display: flex; align-items: center; justify-content: space-between;
  gap: 16px; margin: 18px 0 18px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border);
}
.tabs {
  display: flex; gap: 6px; overflow-x: auto; scrollbar-width: none;
  -webkit-overflow-scrolling: touch; padding-bottom: 2px;
}
.tabs::-webkit-scrollbar { display: none; }
.tab {
  padding: 7px 14px; border-radius: 999px;
  background: transparent; border: 1px solid transparent;
  color: var(--muted); font-size: 0.84rem; font-weight: 600;
  cursor: pointer; white-space: nowrap; flex-shrink: 0;
  transition: all 150ms var(--ease);
}
.tab:hover { color: var(--text); background: var(--surface); }
.tab.active {
  background: var(--elevated); border-color: var(--border-bright);
  color: var(--text);
}

/* ── Section Headers ──────────────────────────────────────────────────────── */
.section-head {
  display: flex; align-items: baseline; justify-content: space-between;
  gap: 12px; margin: 30px 0 14px;
}
.section-head h2 {
  margin: 0; font-family: var(--font-display);
  font-size: 1.32rem; font-weight: 600; letter-spacing: -0.02em;
}
.section-head a {
  color: #a5b4fc; font-size: 0.86rem; font-weight: 600; white-space: nowrap;
}
.section-head a:hover { text-decoration: underline; }

/* ── Deal Card Grid ───────────────────────────────────────────────────────── */
.grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 20px;
}
@media (max-width: 1120px) { .grid { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; } }
@media (max-width: 780px) { .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; } }
@media (max-width: 420px) { .grid { grid-template-columns: 1fr; } }

.card {
  display: flex; flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  overflow: hidden;
  transition: transform 200ms var(--ease), border-color 150ms var(--ease), background 150ms var(--ease);
}
.card:hover {
  transform: translateY(-2px);
  border-color: var(--border-bright);
  background: var(--elevated);
}
.thumb {
  position: relative; width: 100%; aspect-ratio: 4 / 3;
  background: linear-gradient(135deg, #171720, #0d0d12);
  display: flex; align-items: center; justify-content: center;
  overflow: hidden; padding: 8px;
}
.thumb.thumb-studio {
  background: linear-gradient(135deg, #14141c, #0f0f15);
  padding: 10px;
}
.thumb-pedestal {
  width: 100%; height: 100%;
  background: #f4f4f5;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 10px;
  padding: 10px;
  display: flex; align-items: center; justify-content: center;
  overflow: hidden;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.7);
}
.thumb img {
  max-width: 100%; max-height: 100%; width: auto; height: auto;
  object-fit: contain; display: block; border-radius: 6px;
  transition: transform 250ms var(--ease);
}
.card:hover .thumb img { transform: scale(1.03); }
.thumb-monogram {
  width: 100%; height: 100%;
  border-radius: 10px;
  background:
    radial-gradient(circle at 20% 20%, rgba(99, 102, 241, 0.22), transparent 55%),
    radial-gradient(circle at 80% 80%, rgba(16, 185, 129, 0.12), transparent 55%),
    linear-gradient(145deg, #181822, #101016);
  border: 1px solid rgba(255, 255, 255, 0.06);
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 6px; padding: 14px; text-align: center;
}
.monogram-icon {
  font-size: 1.55rem; line-height: 1;
}
.monogram-series {
  font-family: var(--font-display);
  font-size: 0.92rem; font-weight: 700; color: var(--text);
  letter-spacing: -0.01em; line-height: 1.2;
}
.monogram-cat {
  font-size: 0.68rem; font-weight: 600; color: #a5b4fc;
  text-transform: uppercase; letter-spacing: 0.06em;
  padding: 2px 8px; border-radius: 999px;
  background: rgba(99, 102, 241, 0.12);
  border: 1px solid rgba(99, 102, 241, 0.24);
}
.thumb-fallback {
  font-size: 0.84rem; color: var(--subtle); padding: 14px; text-align: center;
}
.badge {
  position: absolute; top: 10px; left: 10px;
  display: inline-flex; align-items: center; gap: 5px;
  padding: 4px 10px; border-radius: 999px;
  font-size: 0.7rem; font-weight: 700; letter-spacing: 0.03em;
  text-transform: uppercase;
  backdrop-filter: blur(6px);
}
.badge-low {
  background: rgba(6, 44, 33, 0.92); color: #6ee7b7;
  border: 1px solid rgba(16, 185, 129, 0.45);
}
.badge-drop {
  background: rgba(45, 30, 4, 0.92); color: #fcd34d;
  border: 1px solid rgba(245, 158, 11, 0.45);
}
.badge-ok {
  background: rgba(9, 9, 11, 0.78); color: #d4d4d8;
  border: 1px solid rgba(255, 255, 255, 0.14);
}
.badge-dot {
  width: 6px; height: 6px; border-radius: 50%; background: var(--emerald);
}

.card-body {
  padding: 14px; display: flex; flex-direction: column; gap: 8px; flex: 1;
}
.card-meta {
  display: flex; align-items: center; justify-content: space-between;
  gap: 8px; font-size: 0.74rem;
}
.anime-tag {
  color: #a5b4fc; font-weight: 600; text-transform: uppercase;
  letter-spacing: 0.05em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.price {
  color: #6ee7b7; font-weight: 700; font-size: 0.94rem;
  font-variant-numeric: tabular-nums; white-space: nowrap;
}
.price-live {
  display: inline-flex; align-items: center;
  color: #c7d2fe; font-weight: 600; font-size: 0.7rem;
  letter-spacing: 0.02em; white-space: nowrap;
  padding: 2px 8px; border-radius: 999px;
  background: rgba(99, 102, 241, 0.12);
  border: 1px solid rgba(99, 102, 241, 0.26);
}
.card-title {
  margin: 0; font-size: 0.92rem; font-weight: 600; line-height: 1.38;
  color: var(--text);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; min-height: 2.55em;
}
.card-actions {
  margin-top: auto; padding-top: 6px;
  display: flex; gap: 8px; align-items: center;
}
.btn-ghost {
  padding: 8px 11px; border-radius: var(--radius);
  background: transparent; border: 1px solid var(--border);
  color: var(--muted); font-size: 0.8rem; font-weight: 600;
  cursor: pointer; white-space: nowrap;
  transition: all 150ms var(--ease);
}
.btn-ghost:hover {
  border-color: var(--border-bright); color: var(--text); background: var(--hover);
}
.cta {
  flex: 1; padding: 8px 12px; border-radius: var(--radius);
  text-align: center; font-size: 0.82rem; font-weight: 600;
  background: linear-gradient(135deg, var(--indigo), var(--violet));
  color: #fff; white-space: nowrap;
  transition: opacity 150ms var(--ease), transform 150ms var(--ease);
}
.cta:hover { opacity: 0.92; }

.empty {
  grid-column: 1 / -1; text-align: center; padding: 40px 20px;
  color: var(--muted); background: var(--surface);
  border: 1px dashed var(--border-bright); border-radius: var(--radius-lg);
}

/* ── Quick Deal Preview Modal ─────────────────────────────────────────────── */
.modal-backdrop {
  position: fixed; inset: 0; z-index: 100;
  display: none; align-items: center; justify-content: center;
  padding: 20px;
  background: rgba(9, 9, 11, 0.76);
  backdrop-filter: blur(8px);
}
.modal-backdrop.open { display: flex; }
.modal {
  position: relative; width: 100%; max-width: 720px;
  display: grid; grid-template-columns: 1fr 1fr;
  background: var(--elevated);
  border: 1px solid var(--border-bright);
  border-radius: var(--radius-xl);
  overflow: hidden;
  animation: modalIn 220ms var(--ease);
}
@keyframes modalIn {
  from { opacity: 0; transform: translateY(12px) scale(0.98); }
  to { opacity: 1; transform: translateY(0) scale(1); }
}
@media (max-width: 680px) {
  .modal { grid-template-columns: 1fr; max-height: 90vh; overflow-y: auto; }
}
.modal-close {
  position: absolute; top: 12px; right: 12px; z-index: 5;
  width: 34px; height: 34px; border-radius: 50%;
  background: rgba(9, 9, 11, 0.8); border: 1px solid var(--border-bright);
  color: var(--text); font-size: 1rem; cursor: pointer;
  display: flex; align-items: center; justify-content: center;
}
.modal-media {
  background: #0d0d12; aspect-ratio: 4 / 3;
  display: flex; align-items: center; justify-content: center; overflow: hidden;
  padding: 12px;
}
.modal-media.thumb-studio {
  background: #f4f4f5;
  padding: 16px;
}
.modal-media img { max-width: 100%; max-height: 100%; width: auto; height: auto; object-fit: contain; display: block; border-radius: 8px; }
.modal-body {
  padding: 24px; display: flex; flex-direction: column; gap: 12px;
}
.modal-body .card-meta {
  padding-right: 42px;
}
.modal-title {
  margin: 0; font-family: var(--font-display);
  font-size: 1.2rem; font-weight: 600; line-height: 1.3;
}
.modal-price {
  font-size: 1.35rem; font-weight: 700; color: #6ee7b7;
  font-variant-numeric: tabular-nums;
}
.modal-info {
  padding: 10px 12px; border-radius: var(--radius);
  background: var(--surface); border: 1px solid var(--border);
  font-size: 0.82rem; color: var(--muted);
}

/* ── Footer ───────────────────────────────────────────────────────────────── */
footer {
  margin-top: 56px; padding: 28px 0 40px;
  border-top: 1px solid var(--border);
  color: var(--subtle); font-size: 0.82rem; text-align: center;
}
footer p { margin: 6px 0; }
footer a { color: var(--muted); margin: 0 8px; }
footer a:hover { color: var(--text); }
"""

INTERACTIVE_JS = """
<script>
(function(){
  const input = document.getElementById('dealSearch');
  const cards = Array.from(document.querySelectorAll('.card[data-search]'));
  const chips = Array.from(document.querySelectorAll('.chip[data-q]'));
  const tabs = Array.from(document.querySelectorAll('.tab[data-cat]'));
  let activeCat = 'all';

  function apply() {
    const term = (input ? input.value : '').trim().toLowerCase();
    let shown = 0;
    cards.forEach(c => {
      const hay = c.getAttribute('data-search') || '';
      const cat = c.getAttribute('data-cat') || 'all';
      const isDrop = c.getAttribute('data-drop') === '1';
      const okTerm = !term || hay.includes(term);
      const okCat = activeCat === 'all' || (activeCat === 'drops' ? isDrop : cat === activeCat);
      const ok = okTerm && okCat;
      c.style.display = ok ? '' : 'none';
      if (ok) shown++;
    });
    const el = document.getElementById('matchCount');
    if (el) el.textContent = shown + ' deal' + (shown === 1 ? '' : 's');
  }

  if (input) input.addEventListener('input', () => {
    chips.forEach(ch => ch.classList.remove('active'));
    apply();
  });

  chips.forEach(ch => ch.addEventListener('click', () => {
    const q = ch.getAttribute('data-q') || '';
    const was = ch.classList.contains('active');
    chips.forEach(x => x.classList.remove('active'));
    if (was) {
      if (input) input.value = '';
    } else {
      ch.classList.add('active');
      if (input) input.value = q;
    }
    apply();
  }));

  tabs.forEach(t => t.addEventListener('click', () => {
    tabs.forEach(x => x.classList.remove('active'));
    t.classList.add('active');
    activeCat = t.getAttribute('data-cat') || 'all';
    apply();
  }));

  // Mobile drawer toggle
  const menuBtn = document.getElementById('menuToggle');
  const drawer = document.getElementById('mobileDrawer');
  if (menuBtn && drawer) {
    menuBtn.addEventListener('click', () => {
      const open = drawer.classList.toggle('open');
      menuBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
      menuBtn.textContent = open ? '✕' : '☰';
    });
  }

  // Quick Deal Preview Modal
  const modalBg = document.getElementById('dealModal');
  const mClose = document.getElementById('modalClose');
  const mMedia = modalBg ? modalBg.querySelector('.modal-media') : null;
  const mImg = document.getElementById('modalImg');
  const mSeries = document.getElementById('modalSeries');
  const mTitle = document.getElementById('modalTitle');
  const mPrice = document.getElementById('modalPrice');
  const mCat = document.getElementById('modalCat');
  const mCta = document.getElementById('modalCta');

  // Currency toggle (auto-detects India via Asia/Kolkata tz or en-IN locale)
  const USD_INR = __USD_TO_INR__;
  const curBtns = Array.from(document.querySelectorAll('.cur-btn[data-cur]'));
  function detectDefaultCurrency() {
    try {
      const saved = localStorage.getItem('anim_cur');
      if (saved === 'INR' || saved === 'USD') return saved;
    } catch (e) {}
    try {
      const tz = (Intl.DateTimeFormat().resolvedOptions().timeZone || '');
      const loc = (navigator.language || '');
      if (tz === 'Asia/Kolkata' || tz === 'Asia/Calcutta' || loc.toLowerCase().endsWith('-in')) return 'INR';
    } catch (e) {}
    return 'USD';
  }
  function formatDisplayPrice(num, baseCur, targetCur) {
    if (!num || isNaN(num) || num <= 0) return { text: 'Live Price', title: '' };
    if (baseCur === 'INR') {
      return { text: '₹' + Math.round(num).toLocaleString('en-IN'), title: 'Native INR price' };
    }
    if (targetCur === 'INR' && baseCur === 'USD') {
      const inr = Math.round(num * USD_INR);
      return { text: '~₹' + inr.toLocaleString('en-IN'), title: '$' + num.toFixed(2) + ' USD approx.' };
    }
    const syms = { USD: '$', EUR: '€', GBP: '£', CAD: 'CA$', JPY: '¥', INR: '₹' };
    const sym = syms[baseCur] || (baseCur + ' ');
    return { text: sym + num.toFixed(2), title: '' };
  }
  let activeCur = detectDefaultCurrency();
  function applyCurrency(cur) {
    activeCur = cur;
    curBtns.forEach(b => b.classList.toggle('active', b.getAttribute('data-cur') === cur));
    document.querySelectorAll('.price[data-price-num]').forEach(el => {
      const n = parseFloat(el.getAttribute('data-price-num') || '0');
      const bc = (el.getAttribute('data-price-cur') || 'USD').toUpperCase();
      const fmt = formatDisplayPrice(n, bc, cur);
      el.textContent = fmt.text;
      if (fmt.title) el.setAttribute('title', fmt.title);
      else el.removeAttribute('title');
    });
    if (modalBg && modalBg.classList.contains('open') && mPrice) {
      const mn = parseFloat(mPrice.getAttribute('data-price-num') || '0');
      const mbc = (mPrice.getAttribute('data-price-cur') || 'USD').toUpperCase();
      if (mn > 0) mPrice.textContent = formatDisplayPrice(mn, mbc, cur).text;
    }
  }
  curBtns.forEach(b => b.addEventListener('click', () => {
    const c = b.getAttribute('data-cur') === 'INR' ? 'INR' : 'USD';
    try { localStorage.setItem('anim_cur', c); } catch (e) {}
    applyCurrency(c);
  }));
  applyCurrency(activeCur);

  function closeModal() {
    if (modalBg) modalBg.classList.remove('open');
  }
  document.querySelectorAll('.js-quick-view').forEach(btn => {
    btn.addEventListener('click', e => {
      e.preventDefault();
      const card = btn.closest('.card');
      if (!card || !modalBg) return;
      const src = card.getAttribute('data-img') || '';
      const isStudio = card.getAttribute('data-studio') === '1';
      if (mMedia) mMedia.classList.toggle('thumb-studio', Boolean(src && isStudio));
      if (mImg) {
        mImg.src = src;
        mImg.style.display = src ? 'block' : 'none';
      }
      if (mSeries) mSeries.textContent = card.getAttribute('data-series') || 'ANIME';
      if (mTitle) mTitle.textContent = card.getAttribute('data-title') || '';
      if (mPrice) {
        const pn = parseFloat(card.getAttribute('data-price-num') || '0');
        const pc = (card.getAttribute('data-price-cur') || 'USD').toUpperCase();
        mPrice.setAttribute('data-price-num', pn > 0 ? String(pn) : '');
        mPrice.setAttribute('data-price-cur', pc);
        mPrice.textContent = pn > 0 ? formatDisplayPrice(pn, pc, activeCur).text : 'Live Price';
      }
      if (mCat) mCat.textContent = (card.getAttribute('data-cat') || 'collectible').replace('-', ' ').toUpperCase();
      if (mCta) mCta.href = card.getAttribute('data-href') || '#';
      modalBg.classList.add('open');
    });
  });
  if (mClose) mClose.addEventListener('click', closeModal);
  if (modalBg) modalBg.addEventListener('click', e => { if (e.target === modalBg) closeModal(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });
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


def _is_low_quality_item(item: dict) -> bool:
    title = str(item.get("title") or "").strip().lower()
    if not title or len(title) < 6:
        return True
    return any(bad in title for bad in LOW_QUALITY_SUBSTRINGS)


def _infer_series_name(anime: str, title: str) -> str:
    clean_anime = (anime or "").strip()
    if clean_anime and clean_anime.lower() not in ("anime", "general", "unknown", "none"):
        return clean_anime
    low = f"{clean_anime} {title}".lower()
    for needle, label in SERIES_PATTERNS:
        if needle in low:
            return label
    return "Curated"


def _shorten_chip(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = s.split(":", 1)[0].strip()
    s = re.sub(r"\s+(Season|Part|Cour)\s+\d+.*$", "", s, flags=re.IGNORECASE).strip()
    words = s.split()
    if len(words) > 3:
        s = " ".join(words[:3])
    return s.title() if s.isupper() and len(s) > 4 else s


def _classify_category(title: str) -> str:
    low = f" {(title or '').lower()} "
    for cat, kws in CATEGORY_KEYWORDS.items():
        if any(k in low for k in kws):
            return cat
    return "figures"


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
        out: list[str] = []
        seen: set[str] = set()
        for x in data:
            raw = str(x.get("title") if isinstance(x, dict) else x).strip()
            short = _shorten_chip(raw)
            key = short.lower()
            if short and key not in seen:
                seen.add(key)
                out.append(short)
            if len(out) >= 8:
                break
        return out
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


def _badge_html(item: dict) -> tuple[str, bool]:
    is_drop = bool(item.get("is_price_drop"))
    is_low = bool(item.get("is_lowest_30d"))
    try:
        drop_pct = int(round(float(item.get("drop_pct") or 0)))
    except (TypeError, ValueError):
        drop_pct = 0
    if is_low and drop_pct >= 15:
        return f'<span class="badge badge-low">Lowest 30d -{drop_pct}%</span>', True
    if is_drop and drop_pct >= 15:
        return f'<span class="badge badge-drop">Drop -{drop_pct}%</span>', True
    return '<span class="badge badge-ok"><span class="badge-dot"></span>Verified</span>', False


def _is_amazon_cutout(img_url: str) -> bool:
    """Amazon product photos typically have pure #FFFFFF backgrounds."""
    return "m.media-amazon.com" in (img_url or "").lower()


def _monogram_html(series: str, cat: str, hidden: bool = False) -> str:
    icon, label = CATEGORY_ICONS.get(cat, ("🎌", "Collectible"))
    style = ' style="display:none;"' if hidden else ""
    safe_series = _html.escape(series or "Animanoizing", quote=True)
    return (
        f'<div class="thumb-monogram"{style}>'
        f'<span class="monogram-icon">{icon}</span>'
        f'<span class="monogram-series">{safe_series}</span>'
        f'<span class="monogram-cat">{_html.escape(label)}</span>'
        f'</div>'
    )


def _render_card(item: dict, render_base: str) -> str:
    code = str(item.get("code") or "").strip()
    enc_code = urllib.parse.quote(code, safe="")
    href = f"{render_base}/r/{enc_code}"
    raw_anime = str(item.get("anime_name") or item.get("anime") or "Anime").strip()
    title = str(item.get("title") or "Curated Anime Collectible").strip()
    anime = _infer_series_name(raw_anime, title)
    img = str(item.get("image_url") or "").strip()
    badge, is_drop_flag = _badge_html(item)
    cat = _classify_category(title)
    genre = _classify_genre(anime, title)
    has_img = img.startswith(("http://", "https://"))
    is_studio = has_img and _is_amazon_cutout(img)

    safe_anime = _html.escape(anime, quote=True)
    safe_title = _html.escape(title, quote=True)
    safe_href = _html.escape(href, quote=True)
    safe_img = _html.escape(img if has_img else "", quote=True)
    raw_price = item.get("last_price")
    price_num = ""
    try:
        p_val = float(raw_price) if raw_price is not None else 0.0
        if p_val > 0:
            price_num = f"{p_val:.2f}"
    except (TypeError, ValueError):
        price_num = ""
    price_cur = _html.escape(str(item.get("price_currency") or "USD").strip().upper(), quote=True)
    price_str = _html.escape(_format_price(item), quote=True)
    if price_str and price_num:
        price_html = f'<span class="price" data-price-num="{price_num}" data-price-cur="{price_cur}">{price_str}</span>'
    else:
        price_html = '<span class="price-live">Live Price</span>'
    search_blob = _html.escape(f"{anime} {title} {genre} {cat}".lower(), quote=True)

    thumb_cls = "thumb thumb-studio" if is_studio else "thumb thumb-dark"
    if safe_img:
        img_el = (
            f'<img src="{safe_img}" alt="{safe_title}" loading="lazy" '
            f'onerror="this.parentElement.classList.remove(\'thumb-pedestal\');this.style.display=\'none\';this.nextElementSibling.style.display=\'flex\';">'
            + _monogram_html(anime, cat, hidden=True)
        )
        thumb_inner = f'<div class="thumb-pedestal">{img_el}</div>' if is_studio else img_el
    else:
        thumb_inner = _monogram_html(anime, cat, hidden=False)

    return (
        f'<article class="card" data-search="{search_blob}" data-cat="{cat}" '
        f'data-drop="{"1" if is_drop_flag else "0"}" data-series="{safe_anime}" '
        f'data-title="{safe_title}" data-price="{price_str}" data-price-num="{price_num}" '
        f'data-price-cur="{price_cur}" data-img="{safe_img}" data-studio="{"1" if is_studio else "0"}" data-href="{safe_href}">'
        f'<a class="{thumb_cls}" href="{safe_href}" rel="sponsored noopener" target="_blank">{thumb_inner}{badge}</a>'
        f'<div class="card-body">'
        f'<div class="card-meta"><span class="anime-tag">{safe_anime}</span>{price_html}</div>'
        f'<h3 class="card-title">{safe_title}</h3>'
        f'<div class="card-actions">'
        f'<button type="button" class="btn-ghost js-quick-view">Quick View</button>'
        f'<a class="cta" href="{safe_href}" rel="sponsored noopener" target="_blank">Check Deal →</a>'
        f'</div></div></article>'
    )


def _render_spotlight(item: dict, render_base: str) -> str:
    code = str(item.get("code") or "").strip()
    href = f"{render_base}/r/{urllib.parse.quote(code, safe='')}"
    raw_anime = str(item.get("anime_name") or item.get("anime") or "Anime").strip()
    title = str(item.get("title") or "Curated Anime Collectible").strip()
    anime = _infer_series_name(raw_anime, title)
    img = str(item.get("image_url") or "").strip()
    badge, _ = _badge_html(item)
    cat = _classify_category(title)
    has_img = img.startswith(("http://", "https://"))
    is_studio = has_img and _is_amazon_cutout(img)
    raw_price = item.get("last_price")
    price_num = ""
    try:
        p_val = float(raw_price) if raw_price is not None else 0.0
        if p_val > 0:
            price_num = f"{p_val:.2f}"
    except (TypeError, ValueError):
        price_num = ""
    price_cur = _html.escape(str(item.get("price_currency") or "USD").strip().upper(), quote=True)
    price_str = _html.escape(_format_price(item))
    if price_str and price_num:
        price_html = f'<span class="price" style="font-size:1.1rem;" data-price-num="{price_num}" data-price-cur="{price_cur}">{price_str}</span>'
    else:
        price_html = '<span class="price-live">Live Price</span>'

    safe_anime = _html.escape(anime, quote=True)
    safe_title = _html.escape(title, quote=True)
    safe_href = _html.escape(href, quote=True)
    media_cls = "spotlight-media thumb-studio" if is_studio else "spotlight-media"
    if has_img:
        media_inner = f'<img src="{_html.escape(img, quote=True)}" alt="{safe_title}" loading="eager">'
    else:
        media_inner = _monogram_html(anime, cat, hidden=False)

    return (
        f'<a class="spotlight" href="{safe_href}" rel="sponsored noopener" target="_blank">'
        f'<div class="{media_cls}">{media_inner}{badge}<span class="spotlight-label">Featured Pick</span></div>'
        f'<div class="spotlight-body">'
        f'<div class="card-meta"><span class="anime-tag">{safe_anime}</span>{price_html}</div>'
        f'<h2 class="spotlight-title">{safe_title}</h2>'
        f'<span class="cta" style="width:100%;">Check Verified Deal →</span>'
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

    nav_items = (
        f'<a href="{nav_prefix}index.html"{_cls("home")}>Home</a>'
        f'<a href="{nav_prefix}deals/index.html"{_cls("deals")}>All Deals</a>'
        f'<a href="{nav_prefix}drops/index.html"{_cls("drops")}>Price Drops</a>'
        f'<a href="{nav_prefix}deals/shonen.html"{_cls("shonen")}>Shonen</a>'
        f'<a href="{nav_prefix}deals/isekai.html"{_cls("isekai")}>Isekai</a>'
        f'<a href="{nav_prefix}deals/fantasy.html"{_cls("fantasy")}>Fantasy</a>'
        f'<a href="{nav_prefix}privacy/index.html">Privacy</a>'
    )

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
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="{css_href}">
</head>
<body>
  <header class="nav">
    <div class="wrap nav-inner">
      <a class="brand" href="{nav_prefix}index.html"><span class="brand-dot"></span>Animanoizing Deals</a>
      <nav class="nav-links" aria-label="Primary">{nav_items}</nav>
      <div class="nav-right">
        <div id="curToggle" class="cur-toggle" role="group" aria-label="Currency switcher">
          <button type="button" class="cur-btn" data-cur="INR">₹</button>
          <button type="button" class="cur-btn active" data-cur="USD">$</button>
        </div>
        <span class="trust-pill"><span class="trust-dot"></span>IN UPI · Global</span>
        <button id="menuToggle" class="menu-toggle" type="button" aria-label="Toggle menu" aria-expanded="false">☰</button>
      </div>
    </div>
    <nav id="mobileDrawer" class="mobile-drawer" aria-label="Mobile">{nav_items}</nav>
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
  <div id="dealModal" class="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
    <div class="modal">
      <button id="modalClose" class="modal-close" type="button" aria-label="Close preview">✕</button>
      <div class="modal-media"><img id="modalImg" src="" alt=""></div>
      <div class="modal-body">
        <div class="card-meta"><span id="modalSeries" class="anime-tag"></span><span id="modalCat" class="stat-pill" style="padding:3px 8px;font-size:0.7rem;"></span></div>
        <h3 id="modalTitle" class="modal-title"></h3>
        <div id="modalPrice" class="modal-price"></div>
        <div class="modal-info">🌍 Auto-routed: <strong>India UPI/COD</strong> (Amazon IN, EarnKaro, GrabCash) or <strong>Global</strong> checkout at no extra cost.</div>
        <a id="modalCta" class="cta" href="#" rel="sponsored noopener" target="_blank" style="padding:11px 16px;font-size:0.9rem;">Check Deal →</a>
      </div>
    </div>
  </div>
  {INTERACTIVE_JS.replace("__USD_TO_INR__", f"{USD_TO_INR_RATE:.2f}")}
</body>
</html>
"""


def _category_tabs_html() -> str:
    return (
        '<div class="tabs-bar">'
        '<div class="tabs" role="tablist" aria-label="Filter by category">'
        '<button type="button" class="tab active" data-cat="all">All</button>'
        '<button type="button" class="tab" data-cat="figures">Figures &amp; Gear</button>'
        '<button type="button" class="tab" data-cat="hoodies">Hoodies &amp; Apparel</button>'
        '<button type="button" class="tab" data-cat="wall-art">Wall Art</button>'
        '<button type="button" class="tab" data-cat="manga">Manga</button>'
        '<button type="button" class="tab" data-cat="drops">🔥 Drops</button>'
        '</div>'
        '</div>'
    )


def build_static_hub(out_dir: str = "", render_base: str = "", site_base: str = "") -> dict:
    r_base = (render_base or os.environ.get("RENDER_BASE_URL") or os.environ.get("APP_BASE_URL") or DEFAULT_BASE).strip().rstrip("/")
    s_base = (site_base or os.environ.get("STATIC_SITE_URL") or DEFAULT_SITE_BASE).strip().rstrip("/")
    links_url = (os.environ.get("RENDER_LINKS_URL") or f"{r_base}/api/tracked_links").strip()
    sync_token = (os.environ.get("SYNC_API_TOKEN") or "").strip()

    site_dir = Path(out_dir) if out_dir else Path(__file__).resolve().parent.parent / "site"

    if not sync_token:
        print("[FAIL] SYNC_API_TOKEN is required to fetch live tracked_links")
        return {"ok": False, "error": "missing SYNC_API_TOKEN"}

    raw_items = _fetch_tracked_links(links_url, sync_token)
    clean_items = [x for x in raw_items if not _is_low_quality_item(x)]
    items = clean_items if len(clean_items) >= 8 else raw_items

    items.sort(
        key=lambda x: (
            1 if x.get("is_lowest_30d") else 0,
            1 if x.get("is_price_drop") else 0,
            float(x.get("drop_pct") or 0),
            1 if str(x.get("image_url") or "").startswith(("http://", "https://")) else 0,
            1 if _format_price(x) else 0,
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
    css_ver = hashlib.sha256(STYLES_CSS.strip().encode("utf-8")).hexdigest()[:8]

    sample_og = next((str(x.get("image_url")) for x in items if str(x.get("image_url") or "").startswith(("http://", "https://"))), "")
    spotlight_html = _render_spotlight(items[0], r_base) if items else ""

    chip_items = [
        f'<button type="button" class="chip" data-q="{_html.escape(t.lower(), quote=True)}">{_html.escape(t)}</button>'
        for t in trending[:6]
    ]
    if not chip_items:
        for fallback_t in ("One Piece", "Attack on Titan", "Jujutsu Kaisen", "Re:Zero", "Frieren", "Naruto"):
            chip_items.append(f'<button type="button" class="chip" data-q="{fallback_t.lower()}">{fallback_t}</button>')
    chips_html = "\n".join(chip_items)

    genre_links_html = "\n".join(
        f'<a class="chip" href="{{prefix}}deals/{g}.html">{g.capitalize()}</a>'
        for g in GENRES
    )

    all_cards = "\n".join(_render_card(x, r_base) for x in items) or '<div class="empty">Fresh verified anime deals are syncing — check back shortly!</div>'
    drop_cards = "\n".join(_render_card(x, r_base) for x in drops) or '<div class="empty">No ≥15% verified price drops right now. Check back after the next scan!</div>'

    home_body = f"""
    <section class="hero-split">
      <div>
        <span class="hero-badge">⚡ Auto-Verified Stock &amp; Price Drops</span>
        <h1 class="hero-title">Curated Anime <span>Figures, Hoodies &amp; Wall Art</span></h1>
        <p class="hero-sub">Fast, ad-free collector hub — automatically geo-routed for India (UPI/COD) &amp; Worldwide shoppers.</p>
        <div class="hero-stats">
          <span class="stat-pill">📦 <strong>{len(items)}</strong> Verified</span>
          <span class="stat-pill">🔥 <strong>{len(drops)}</strong> Drops ≥15%</span>
          <span class="stat-pill">🕒 {_html.escape(updated_label)}</span>
        </div>
        <div class="search-wrap">
          <span class="search-icon">⌕</span>
          <input id="dealSearch" type="search" placeholder="Search One Piece, Re:Zero, hoodies, figures..." aria-label="Search anime deals">
          <span id="matchCount" class="match-badge">{len(items)} deals</span>
        </div>
        <div class="chips-scroll">{chips_html}</div>
      </div>
      <div>{spotlight_html}</div>
    </section>
    {_category_tabs_html()}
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
        <h2>✨ Latest Verified Anime Deals</h2>
        <a href="deals/index.html">Full catalog →</a>
      </div>
      <div class="grid">{all_cards}</div>
    </section>
    <section>
      <div class="section-head">
        <h2>Browse by Genre</h2>
      </div>
      <div class="chips-wrap">{genre_links_html.replace("{prefix}", "")}</div>
    </section>"""

    (site_dir / "index.html").write_text(
        _page_shell(
            "Animanoizing — Verified Anime Deals & Price Drops",
            "Auto-verified anime figures, manga, hoodies, and wall art deals with India UPI/COD and global shipping.",
            f"{s_base}/",
            home_body,
            f"styles.css?v={css_ver}",
            "",
            "home",
            og_image=sample_og,
            updated_label=updated_label,
        ),
        encoding="utf-8",
    )

    deals_body = f"""
    <section class="hero-simple">
      <h1 class="hero-title" style="font-size:clamp(1.7rem,3vw,2.3rem);">All Verified <span>Anime Deals</span></h1>
      <p class="hero-sub">Every link is periodically checked for stock, thumbnails, and affiliate tag integrity.</p>
      <div class="search-wrap">
        <span class="search-icon">⌕</span>
        <input id="dealSearch" type="search" placeholder="Filter all {len(items)} deals..." aria-label="Filter deals">
        <span id="matchCount" class="match-badge">{len(items)} deals</span>
      </div>
      <div class="chips-scroll">{genre_links_html.replace("{prefix}", "../")}</div>
    </section>
    {_category_tabs_html()}
    <div class="grid">{all_cards}</div>"""
    (site_dir / "deals" / "index.html").write_text(
        _page_shell(
            "All Anime Deals | Animanoizing",
            "Browse all verified anime merchandise, collectibles, and apparel deals.",
            f"{s_base}/deals/",
            deals_body,
            f"../styles.css?v={css_ver}",
            "../",
            "deals",
            og_image=sample_og,
            updated_label=updated_label,
        ),
        encoding="utf-8",
    )

    drops_body = f"""
    <section class="hero-simple">
      <span class="hero-badge">🔥 Real Historical Drops (30d / 7d High)</span>
      <h1 class="hero-title" style="font-size:clamp(1.7rem,3vw,2.3rem);">Verified Anime <span>Price Drops</span></h1>
      <p class="hero-sub">Only genuine ≥15% drops verified against historical price tracking — no fake discounts.</p>
    </section>
    <div class="grid">{drop_cards}</div>"""
    (site_dir / "drops" / "index.html").write_text(
        _page_shell(
            "Anime Price Drops (15%+ Off) | Animanoizing",
            "Real verified anime merch price drops tracked daily against 30-day highs.",
            f"{s_base}/drops/",
            drops_body,
            f"../styles.css?v={css_ver}",
            "../",
            "drops",
            og_image=sample_og,
            updated_label=updated_label,
        ),
        encoding="utf-8",
    )

    sitemap_urls = [f"{s_base}/", f"{s_base}/deals/", f"{s_base}/drops/"]
    for g in GENRES:
        g_items = [x for x in items if _classify_genre(_infer_series_name(str(x.get("anime_name") or ""), str(x.get("title") or "")), str(x.get("title") or "")) == g]
        g_cards = "\n".join(_render_card(x, r_base) for x in g_items) or f'<div class="empty">No {g.capitalize()} deals indexed yet — browse <a href="index.html" style="color:#a5b4fc;">all deals</a>.</div>'
        g_body = f"""
        <section class="hero-simple">
          <h1 class="hero-title" style="font-size:clamp(1.7rem,3vw,2.3rem);">{g.capitalize()} <span>Anime Deals</span></h1>
          <p class="hero-sub">{len(g_items)} verified {g.capitalize()} figures, apparel &amp; collectibles.</p>
          <div class="chips-scroll">{genre_links_html.replace("{prefix}", "../")}</div>
        </section>
        {_category_tabs_html()}
        <div class="grid">{g_cards}</div>"""
        (site_dir / "deals" / f"{g}.html").write_text(
            _page_shell(
                f"{g.capitalize()} Anime Deals | Animanoizing",
                f"Verified {g.capitalize()} anime figures, hoodies, posters, and collectibles.",
                f"{s_base}/deals/{g}.html",
                g_body,
                f"../styles.css?v={css_ver}",
                "../",
                g,
                og_image=sample_og,
                updated_label=updated_label,
            ),
            encoding="utf-8",
        )
        sitemap_urls.append(f"{s_base}/deals/{g}")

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
    print(f"[OK] Built static hub in {site_dir}: items={len(items)} filtered={len(raw_items) - len(items)} drops={len(drops)} pages={pages_count} trending={len(trending)}")
    print(f"[SUMMARY] ok=True items={len(items)} drops={len(drops)} pages={pages_count}")
    return {"ok": True, "items": len(items), "drops": len(drops), "pages": pages_count}


if __name__ == "__main__":
    res = build_static_hub()
    sys.exit(0 if res.get("ok") else 1)
