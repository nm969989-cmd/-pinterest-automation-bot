# Cloudflare Edge Setup (Optional, ~5 Minutes)

Everything on `animanoizing.pages.dev` already works cleanly with **zero bindings** (`EVENTS_DB` and `DEAL_ROUTES` are 100% optional). Turn these on whenever you want durable edge event logs while Render sleeps, instant `/r/<code>` link swaps without redeploying, fast wallpaper mirroring on R2, or privacy-friendly Web Analytics.

## Exact Binding Names

Use these exact names in **Cloudflare Dashboard → Workers & Pages → `animanoizing` → Settings → Functions / Bindings** (or in a local `wrangler.toml` copied from [wrangler.toml.example](../wrangler.toml.example)):

| Product | Exact Binding Name | Purpose |
| --- | --- | --- |
| D1 Database | `EVENTS_DB` | Stores `edge_events` asynchronously (zero cookies, zero raw IPs/UA) |
| Workers KV | `DEAL_ROUTES` | Instant `/r/<code>` overrides checked before static `ROUTES` |
| R2 Bucket | `WALLPAPERS_R2` | Pure gallery wallpaper mirror (blocks Amazon/Telegram URLs) |

## 1. D1 Edge Event Log (`EVENTS_DB`)

Create the database and apply [migrations/0001_events.sql](../migrations/0001_events.sql):

```bash
npx wrangler d1 create animanoizing-events
npx wrangler d1 execute animanoizing-events --remote --file=migrations/0001_events.sql
```

Then bind the database to your Pages project as **`EVENTS_DB`**.

Quick check queries:

```bash
# Clicks by source (last 24h)
npx wrangler d1 execute animanoizing-events --remote --command "SELECT src, COUNT(*) AS clicks FROM edge_events WHERE event_type='redirect_click' AND ts >= datetime('now','-1 day') GROUP BY src ORDER BY clicks DESC;"

# Top out-of-stock dp_* codes (excluding test codes)
npx wrangler d1 execute animanoizing-events --remote --command "SELECT code, COUNT(*) AS hits FROM edge_events WHERE event_type='oos_report' AND code LIKE 'dp_%' AND UPPER(code) NOT LIKE '%TEST%' GROUP BY code ORDER BY hits DESC LIMIT 10;"
```

`functions/r/[code].js` logs `redirect_click` and `oos_report` (skipped on `HEAD` and bots). `functions/api/event.js` logs `pageview`, `search`, `zero_search`, `buy_click`, and `oos_report`.

## 2. Workers KV Instant Route Overrides (`DEAL_ROUTES`)

Create the namespace:

```bash
npx wrangler kv namespace create DEAL_ROUTES
```

Bind it to your Pages project as **`DEAL_ROUTES`**.

Values can be either JSON (recommended) or a plain `https://` URL:

```json
{"url":"https://www.amazon.in/dp/B0G3PDDZ7P?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1","m":"amazon_in"}
```

Only `https://` URLs on allowlisted retail/partner domains (`amazon.in`, `amazon.com`, `fktr.in`, `flipkart.com`, `grbcsh.in`, `ajio.com`, `myntra.com`, `bewakoof.com`, `thesouledstore.com`, `displate.com`, `animanoizing.pages.dev`) are accepted. Unknown hosts are ignored automatically to prevent open redirects.

Every `/r/<code>` response returns a debug header showing which layer served it:

- `X-Route-Source: partner` — `?m=earnkaro|flipkart|grabcash`
- `X-Route-Source: kv` — `DEAL_ROUTES` override
- `X-Route-Source: static` — built-in `ROUTES` table
- `X-Route-Source: fallback` — forwarded to Render

## 3. R2 Wallpaper Mirror (`WALLPAPERS_R2`)

Create the bucket and enable a public custom domain or `r2.dev` URL:

```bash
npx wrangler r2 bucket create animanoizing-wallpapers
```

Bind it to Pages as **`WALLPAPERS_R2`** (optional). Create an R2 API Token with Object Read & Write access restricted to that bucket.

## 4. Cloudflare Web Analytics

1. Open **Cloudflare Dashboard → Analytics & Logs → Web Analytics → Add a site**.
2. Enter `animanoizing.pages.dev` and copy the site **token**.
3. Set `CF_WEB_ANALYTICS_TOKEN` in your build/InstaBox environment (CSP in `site/_headers` already allows `static.cloudflareinsights.com` and `cloudflareinsights.com`).

## 5. Render & InstaBox Environment Variables

Set only the variables for the features you turn on (leave unused ones unset — never commit real tokens):

| Variable | Where | Purpose |
| --- | --- | --- |
| `CF_ACCOUNT_ID` | Render | Cloudflare account ID (for KV override API) |
| `CF_KV_NAMESPACE_ID` | Render | `DEAL_ROUTES` KV namespace ID |
| `CF_API_TOKEN` | Render | Scoped API token (Workers KV Storage: Edit) |
| `CF_WEB_ANALYTICS_TOKEN` | InstaBox / Build | Optional Web Analytics beacon token |
| `R2_ACCOUNT_ID` | InstaBox | Cloudflare account ID for R2 S3 endpoint |
| `R2_ACCESS_KEY_ID` | InstaBox | Bucket-scoped R2 access key ID |
| `R2_SECRET_ACCESS_KEY` | InstaBox | Bucket-scoped R2 secret access key |
| `R2_BUCKET` | InstaBox | R2 bucket name (e.g. `animanoizing-wallpapers`) |
| `R2_PUBLIC_BASE` | InstaBox | Public HTTPS base URL for mirrored wallpapers |

Test R2 safely in dry-run mode first:

```bash
python instabox_worker/r2_wallpaper_sync.py --dry-run
```

## Quick Redeploy Note

After adding `EVENTS_DB` or `DEAL_ROUTES` bindings in the Cloudflare Pages dashboard, trigger one redeploy of `animanoizing` so the live Pages Functions pick up the new bindings.
