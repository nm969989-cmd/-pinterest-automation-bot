# Pinterest Free RSS Auto-Publish Setup (G1)

Your live RSS feed is already online and verified (`HTTP 200 OK`):

```text
https://pinterest-automation-bot.onrender.com/feed.xml
```

## 1-Minute Setup in Pinterest Business
1. Log in to **Pinterest Business** → **Settings** → **Bulk create Pins** (or **Auto-publish**).
2. Click **Connect RSS feed**.
3. Paste: `https://pinterest-automation-bot.onrender.com/feed.xml`
4. Choose your target board (e.g., *Anime Hoodies & Merch Finds* or *Anime Wallpapers 4K*).
5. Save — Pinterest will automatically check the feed and publish new pins with **zero extra automation cost** and **zero Render/Make.com overage**.

## Best-Practice Split Strategy (G2)
- **Merch Boards:** Point straight to `/r/<code>` (Amazon US tagged search `200` / verified KV US ASIN / Amazon India `200`).
- **Wallpaper Boards:** Point to the bridge page where visitors get the 4K download **plus** the *"Complete This Setup"* merch strip below it.

## Optional Follow-Up Connections (G10)
- **DeviantArt:** Send `/da_auth` in Telegram → reconnect OAuth → `/resetbreaker`.
- **Public Telegram Drops:** Set `TELEGRAM_PUBLIC_CHANNEL_ID` (and optional `TELEGRAM_PUBLIC_CHANNEL_URL`) in Render.
- **Extra India UPI Cashback:** Send `/setextrape <url>` or `/setcuelinks <url>` in Telegram.
