# InstaBox Burst Worker (`instabox_worker/`)

Free-tier burst worker (`4 vCPU / 8 GiB RAM / 20 GiB disk`) that verifies real product stock and prices using **Playwright**, stores price history in SQLite (`/data/prices.db`), and pushes verified in-stock links to your 24/7 **Render** bot via `POST /api/sync_deals`.

## 1. Set Render Environment Variable
On Render (`pinterest-automation-bot` → Environment), add:
- `SYNC_API_TOKEN` = a long random secret string (save it privately; never commit it).

## 2. Run on InstaBox
```bash
git clone https://github.com/nm969989-cmd/-pinterest-automation-bot.git
cd -pinterest-automation-bot/instabox_worker
cp watchlist.example.json watchlist.json
# Edit watchlist.json with your real affiliate product URLs

docker build -t anime-deal-worker .
docker run --rm \
  -v /data/anime_deals:/data \
  -e SYNC_API_TOKEN="YOUR_RENDER_SYNC_API_TOKEN" \
  anime-deal-worker
```

## Notes
- InstaBox auto-pauses after ~30 min idle — this worker is designed to finish quickly and exit cleanly, keeping your SQLite price history in `/data/anime_deals/prices.db`.
- Only **verified in-stock** URLs are sent to `POST /api/sync_deals`. If `code` is provided and exists in Render's `tracked_links`, it updates that short link; otherwise it creates a new tracked link.
