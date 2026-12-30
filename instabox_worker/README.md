# Render + InstaBox Combined Stack (`instabox_worker/`)

Zero-cost, no-credit-card architecture combining **Render Free Tier** (24/7 front door) with **InstaBox Free Tier** (`4 vCPU / 8 GiB RAM / 20 GiB /data`, burst Playwright worker).

---

## 1. What We Are Using (Active Infrastructure)
- **Render Free Web Service** (`pinterest-automation-bot`, 512 MB RAM, 750 hrs/mo): Flask endpoints (`/`, `/ping`, `/health`, `/p/`, `/r/`, `/dl/`, `/feed.xml`, 8 genre feeds `/feed/<genre>.xml`), Telegram bot, geo-routed affiliate links.
- **Render Free Static Site** (`animanoizing.onrender.com`): Landing page & privacy policy.
- **InstaBox Free Tier** (`noble-delta-8673` / `m_agrlgfizkx5z3wauaptyr7uqem`): `4 vCPU / 7.8 GiB RAM / 4 GiB Swap / 20 GiB persistent /data`, preinstalled `Python 3.13.5`, `Chromium 154`, `uv`, `git`, `docker`. Auto-suspends after 30 min idle.
- **Pinterest Auto-Publish RSS**: Claimed domain + `/feed.xml` (up to 200 free Pins/day).
- **IFTTT Webhook**: Free fallback/secondary poster (`1/day` cap).
- **Automated Payout Channels**: Amazon Associates (US & IN), EarnKaro (India UPI/NEFT), GrabCash (India UPI/Bank), Cuelinks (pending), ExtraPe (optional), Involve Asia (AliExpress Global CPS approved + Shopee SEA), Impact/Global (optional).

## 2. What We Added
- `GET /api/tracked_links` & `POST /api/sync_deals` in `keep_alive.py` (protected by `SYNC_API_TOKEN` via constant-time Bearer auth).
- `instabox_worker/scraper.py`: Reuses system `/usr/bin/chromium`, pulls live `tracked_links` from Render (or `watchlist.json` if present), verifies real stock & EUR/GBP/USD/INR prices + CAPTCHA detection, stores history in `/data/anime_deals/prices.db`, and syncs verified in-stock URLs back to Render.
- `instabox_bridge.py` + Telegram commands `/instabox` & `/run_instabox` (wakes suspended InstaBox machine and triggers a live scan straight from Telegram).
- Real-earnings-only reporting in `/digest`, `/revenue`, `/clicks`, and `/analytics` (removed all fake click-based estimates and skewed `3500%` CTR).
- Env var keys added to `render.yaml` and `.env.example` (`SYNC_API_TOKEN`, `INSTABOX_API_KEY`, `INSTABOX_MACHINE_ID`).
- Persistent launcher `/data/workspace/run_worker.sh` and `/data/anime_deals/sync.env` (`chmod 600`) on InstaBox.

## 3. What Is Still Needed (Manual Steps)
1. **Involve Asia API credentials** (once approved): add `INVOLVE_ASIA_API_KEY` and `INVOLVE_ASIA_API_SECRET` on Render so real confirmed commissions auto-sync in `/digest` & `/revenue`.
2. **Shopee SEA links** (optional): set via `/setshopee <my|sg|ph|id> https://invl.me/...` in Telegram.
3. **Direct partner button (optional)**: set `BRIDGE_AD_DIRECT_URL` (or `/setad`) only if you want a plain partner CTA button on `/p/` and `/dl/`. Third-party HTML banner injection is removed.
4. **Security hygiene**: revoke and rotate any API keys that were pasted in chat (Render, InstaBox, Imghippo) once testing is complete, and update the rotated keys in Render / local `.env` / InstaBox `/data/anime_deals/sync.env`.

---

## Manual Run on InstaBox
```bash
/data/workspace/run_worker.sh
```
Or trigger remotely from Telegram using `/run_instabox` (and check status with `/instabox`).
