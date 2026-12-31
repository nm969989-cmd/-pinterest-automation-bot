# Pass 28 Automation Research (Primary-Source Reference)

Concise limits, policy rules, and safe design bounds for automated `DEAL_ROUTES` updates, hourly D1 click-share rollups, link health checks, and Monday Telegram Ops Cards. Every claim is tagged as **Confirmed** (official docs/spec) or **Caveat** (operational limit, undocumented threshold, or third-party risk).

## 1. Cloudflare Workers KV REST API & Pages Functions (Free Tier)

### Workers KV Limits & Consistency

**Confirmed** ([Workers KV Platform Limits](https://developers.cloudflare.com/kv/platform/limits/), [How KV Works](https://developers.cloudflare.com/kv/concepts/how-kv-works/)):

- **Daily quotas (Free plan, reset `00:00 UTC`):** `100,000` reads/day, `1,000` writes/day (different keys), `1,000` deletes/day, `1,000` `list` requests/day. Exceeding a limit fails further operations of that type until reset.
- **Storage & sizes:** `1 GB` total storage, up to `1,000` namespaces (default), max key size `512 bytes`, max value size `25 MiB`, max serialized JSON metadata `1,024 bytes`.
- **Same-key write throttle:** Max **`1 write / second / key`** (Free and Paid). Faster writes to the same key return `429 Too Many Requests`.
- **Bulk write REST API:** `PUT /accounts/{account_id}/storage/kv/namespaces/{namespace_id}/bulk` accepts up to **`10,000` KV pairs** and **`< 100 MB`** per request. Each KV pair in the batch counts as **1 individual write** against the `1,000`/day Free quota.
- **Global REST API rate limit:** Cloudflare REST API calls share **`1,200 requests / 5 minutes`** per user/account (`429 Too Many Requests` if exceeded; client IP cap `200 req/s`).
- **Eventual consistency:** Writes/deletes are typically visible immediately at the originating PoP, but take **up to `60 seconds` (or more)** to propagate globally across edge locations. Negative lookups (missing key) are also edge-cached for the same window.

**Caveats:**

- Because `DEAL_ROUTES` updates are eventually consistent, never rely on KV for strong read-after-write counters or instant global kill-switches; expect up to ~60s of mixed old/new routes across regions after a circuit-breaker or store-winner flip.
- With only `1,000` KV writes/day, **write diffs only** (skip unchanged `store-winner` / `pin-mirror` values) and batch changes through the `/bulk` endpoint rather than hourly full-table overwrites.
- Do not call KV `list` in hot paths (`1,000`/day cap).

### Pages Functions Limits

**Confirmed** ([Workers Platform Limits](https://developers.cloudflare.com/workers/platform/limits/)):

- Pages Functions share quotas with **Cloudflare Workers Free plan**:
  - **Requests:** `100,000 / day` shared across all Workers and Pages Functions (resets `00:00 UTC`). Pure static asset requests on Pages are free and unlimited.
  - **CPU time:** **`10 ms` active CPU** per invocation (network/KV/D1 I/O wait time does not count against CPU time).
  - **Memory:** `128 MB` per invocation.
  - **External subrequests:** **`50` per request/invocation** (separate higher allowance of `1,000` subrequests applies to Cloudflare-service bindings such as KV/D1/R2 per Free-tier docs).

**Caveats:**

- Every `/r/<code>` request hitting `functions/r/[code].js` invokes a Function and counts toward the `100,000`/day pool (including bot traffic before the script filters it). Keep JSON parsing minimal to stay well under `10 ms` CPU.
- Reserve external `fetch()` fan-outs for Render cron jobs, not Pages Functions.

---

## 2. Cloudflare D1 REST API & Free Tier Limits

**Confirmed** ([D1 Platform Limits](https://developers.cloudflare.com/d1/platform/limits/), [D1 REST API Docs](https://developers.cloudflare.com/api/resources/d1/subresources/database/methods/query/)):

- **Free-plan daily quotas (reset `00:00 UTC`):** **`5,000,000` rows read/day** and **`100,000` rows written/day** (`INSERT`, `UPDATE`, `DELETE`). Exceeding either halts queries until `00:00 UTC`.
- **Rows read metric:** Counts **rows scanned**, not rows returned.
- **Storage & database caps:** `5 GB` total storage per account, **`500 MB` max per database**, `10` databases max per account.
- **Per-query execution limits:**
  - **Query timeout / max SQL duration:** **`30 seconds`** (global across plans).
  - **Max SQL statement length:** `100,000 bytes` (`100 KB`).
  - **Max query result response size:** **`50 MB`** (import/export exempt).
  - **Max row size (string/BLOB/table row):** `2 MB` (`2,000,000 bytes`).
  - **Max columns per table / query result:** `100`.
  - **Max bound parameters per query:** `100`.
  - **Max queries per Worker invocation (Free):** `1,000`.
- **REST API endpoint:** `POST /accounts/{account_id}/d1/database/{database_id}/query` is governed by the Cloudflare global REST API limit (**`1,200 requests / 5 minutes`**). Responses include `meta.duration` (SQL execution time in ms), `meta.rows_read`, and `meta.rows_written`.

**Repo Alignment & Caveats (`migrations/0001_events.sql`):**

- `edge_events` currently has `idx_edge_events_ts (ts)` and `idx_edge_events_type_code (event_type, code)`.
- Always return aggregated rows (`GROUP BY code, merchant`) to stay far under the `50 MB` response limit, log `meta.rows_read` on every hourly run, and add a daily rollup table once 14-day volume approaches ~50k rows (or query daily deltas once per day instead of full 14-day rescans hourly).
- Remember `meta.duration` measures SQLite execution only, not Render↔Cloudflare network latency; set a client timeout comfortably around `30–35s` with retry/backoff.

---

## 3. Pinterest Outbound Links & Amazon Associates India Health Checks

### Policy & Compliance

**Confirmed:**

- **Amazon Associates India** ([Operating Agreement](https://affiliate-program.amazon.in/help/operating/agreement), [Program Policies](https://affiliate-program.amazon.in/help/operating/policies)):
  - Every link to Amazon must be a properly formatted Special Link containing your Associates tag (e.g., `tag=animeasthet06-21`).
  - Link-shortening services are allowed **only** if they do not make it unclear that the user is linking to an Amazon Site.
  - Live pricing and availability may only be displayed via authorized tools (SiteStripe / PA-API / Creators API), **not** unauthorized frontend HTML scraping.
- **Pinterest** ([Community Guidelines](https://policy.pinterest.com/en/community-guidelines), [Claim Your Website](https://help.pinterest.com/en/business/article/claim-your-website)):
  - Do not link to unsafe, deceptive, untrustworthy, or spam-facilitating destinations, and do not use redirection to bypass blocks or link to prohibited sites.
  - Affiliate links are allowed in moderation with clear commercial disclosure (`#ad` / `#affiliate`). Claiming your own domain (`animanoizing.pages.dev` or custom domain) via HTML tag or DNS TXT record builds trust.

**Caveats:**

- Pinterest anti-spam filters frequently flag public URL shorteners and multi-hop redirect chains. Linking Pins to your claimed landing page rather than chaining multiple shorteners reduces block risk.
- **Probing `amazon.in/dp/` from datacenter IPs (e.g., Render):** Automated bursts commonly trigger **`503 Service Unavailable`** or **HTTP `200 OK` CAPTCHA / Robot Check pages**. Never treat HTTP `200` as "in stock" or HTTP `503` as "dead ASIN" without inspecting response signatures and requiring multi-day confirmation (e.g., `72h` / 3-strike dead streak + `oos_report` signals).
- **Probing `fktr.in` (EarnKaro) & `grbcsh.in` (GrabCash):** Neither shortener publishes open health-check SLAs. Probe only low-rate/sampled checks with exponential backoff, and never strip redirect query parameters.

### Redirect & Archiving Semantics (`302` vs `301`)

**Confirmed** ([RFC 9110 §15.4.2 & §15.4.3](https://datatracker.ietf.org/doc/html/rfc9110)):

- **`301 Moved Permanently` (§15.4.2):** Cacheable by default — clients may permanently stop hitting `/r/<code>`.
- **`302 Found` (§15.4.3):** Temporary, **not cacheable by default** — clients continue requesting `/r/<code>`.

**Safe choice for `animanoizing`:**

- Keep **`302 Found`** with `Cache-Control: no-store` for **all** dynamic routing: store-winner swaps, circuit-breaker fallbacks, temporary OOS redirects, and **72h-dead ASIN archiving/fallback** so restocks and future swaps recover immediately.

---

## 4. Telegram Bot API Rate Limits & Inline Keyboard Limits

**Confirmed** ([Telegram Bots FAQ](https://core.telegram.org/bots/faq), [Telegram Bot API Reference](https://core.telegram.org/bots/api)):

- **Rate limits (`sendMessage` / `editMessageText`):** Single/private chat **`<= 1 msg/s`**; group/supergroup **`<= 20 msg/min`**; global bulk broadcast **`~30 msg/s`**. Honor `429 retry_after`.
- **Text & caption caps:** `sendMessage` / `editMessageText` max **`4,096 chars`**; media captions max **`1,024 chars`**.
- **`InlineKeyboardButton.callback_data` hard cap:** **`1–64 bytes` (UTF-8)** — bytes, not characters.
- **`editMessageText`:** Catch harmless `400 Bad Request: message is not modified`; always call `answerCallbackQuery` so clients stop showing a spinner.

**Caveats:** Keep Monday Ops Card body `<= 3,500 chars`, short ASCII `callback_data` tokens `<= 40 bytes` (e.g. `sw:cat:hoodies:ek`), and cap at `<= 24` inline buttons.

---

## Safe Design Parameters for Pass 28

| Module / Surface | Hard Official Limit | Safe Pass 28 Design Parameter | Primary Source |
| --- | --- | --- | --- |
| KV `DEAL_ROUTES` writes (Free) | `1,000` writes/day; `1 write/s/key` | Diff-only writes via `/bulk`; cap `<= 250`/day; `>= 2s` gap/key | [KV Limits](https://developers.cloudflare.com/kv/platform/limits/) |
| KV propagation window | Up to `60s+` eventual consistency | Convergent in `60–120s`; no immediate read-after-write asserts | [How KV Works](https://developers.cloudflare.com/kv/concepts/how-kv-works/) |
| KV `list` / `delete` / reads (Free) | `1,000` list/day; `1,000` del/day; `100k` reads/day | Avoid `list` in hot paths; mirror active keys on Render | [KV Limits](https://developers.cloudflare.com/kv/platform/limits/) |
| Pages Functions (Free) | `100k` req/day; `10 ms` CPU; `50` ext subrequests | Zero external fan-out in `/r/<code>`; offload cron to Render | [Workers Limits](https://developers.cloudflare.com/workers/platform/limits/) |
| D1 reads / writes / size (Free) | `5M` rows read/day; `100k` written/day; `500 MB`/DB | Aggregate `GROUP BY` only; log `meta.rows_read`; daily rollup before 14d > `50k` rows | [D1 Limits](https://developers.cloudflare.com/d1/platform/limits/) |
| D1 REST `/query` | `30s` SQL timeout; `50 MB` result; `1,200 req/5 min` | `<= 24` hourly queries/day; `35s` client timeout; backoff on `429` | [D1 Query API](https://developers.cloudflare.com/api/resources/d1/subresources/database/methods/query/) |
| Amazon.in / shortlink probes | No probe SLA; `503` & `200`-CAPTCHA risk | Low-rate checks only; require `72h` / 3-strike dead + D1 `oos_report` | [Amazon.in Policies](https://affiliate-program.amazon.in/help/operating/policies) |
| `/r/<code>` dead-ASIN redirect | `301` cacheable; `302` temporary | Use **`302 Found`** + `Cache-Control: no-store` for all swaps & archives | [RFC 9110](https://datatracker.ietf.org/doc/html/rfc9110) |
| Pinterest link safety | Prohibits deceptive redirects / spam shorteners | Claim domain; prefer landing page over chained shorteners | [Pinterest Guidelines](https://policy.pinterest.com/en/community-guidelines) |
| Telegram rate limits | `1 msg/s` private; `20/min` group; `~30/s` global | Queue `>= 1.1s` per chat; honor `429 retry_after` | [Telegram Bots FAQ](https://core.telegram.org/bots/faq) |
| Telegram Ops Card markup | `4,096` chars; `64-byte` `callback_data` | `<= 3,500` chars; ASCII tokens `<= 40 bytes`; `<= 24` buttons | [Telegram Bot API](https://core.telegram.org/bots/api) |
