# Pass 29 Growth Research — Primary-Source Findings

**Scope:** Inline SVG price-history sparklines & Core Web Vitals, Pinterest A/B title/hook testing & deduplication, cross-store price-comparison compliance (Amazon.in, Flipkart, EarnKaro, ASCI), and Telegram `/watch` subscriber notifications & payout CSV privacy.  
**Verification date:** 2026-12-31. Every claim cites its primary/official URL inline. Confirmed requirements are separated from caveats/engineering cautions.

---

## 1. Inline SVG Price-History Sparklines & Core Web Vitals

### Confirmed Facts

- **Core Web Vitals thresholds (field, 75th percentile segmented by mobile/desktop):**
  - **LCP (Largest Contentful Paint):** Good `<= 2.5 s` (`<= 2500 ms`), Poor `> 4.0 s` (`> 4000 ms`) — https://web.dev/articles/vitals, https://web.dev/defining-core-web-vitals-thresholds, https://web.dev/lcp
  - **INP (Interaction to Next Paint):** Good `<= 200 ms`, Poor `> 500 ms` — https://web.dev/articles/vitals, https://web.dev/articles/inp, https://web.dev/articles/optimize-inp
  - **CLS (Cumulative Layout Shift):** Good `<= 0.1`, Poor `> 0.25` — https://web.dev/articles/vitals, https://web.dev/articles/cls, https://web.dev/articles/optimize-cls
  - A page passes Core Web Vitals when it meets the recommended target at the **75th percentile** for all three metrics — https://web.dev/articles/vitals

- **LCP hero image priority & lazy-loading rules:**
  - Never apply `loading="lazy"` to the LCP image or images visible in the initial viewport; lazy loading defers fetching until layout confirms viewport proximity, adding avoidable resource load delay — https://web.dev/articles/optimize-lcp, https://web.dev/articles/browser-level-image-lazy-loading, https://web.dev/articles/top-cwv
  - Apply `fetchpriority="high"` to the page's likely LCP `<img>` (or `<link rel="preload" fetchpriority="high" as="image" ...>` if referenced only in CSS/JS) so it starts at `High` priority immediately rather than waiting for layout — https://web.dev/articles/fetch-priority, https://web.dev/articles/optimize-lcp
  - Do **not** put `fetchpriority="high"` on more than one or two images; overusing it negates prioritization benefit — https://web.dev/articles/optimize-lcp
  - Reserve `loading="lazy"` strictly for offscreen / below-the-fold images; use `loading="eager"` (or omit `loading`) for above-the-fold images — https://web.dev/articles/browser-level-image-lazy-loading
  - Combining `loading="lazy"` and `fetchpriority="high"` on the same image still delays fetching while offscreen and is unnecessary — https://web.dev/articles/browser-level-image-lazy-loading
  - Use `fetchpriority="low"` to deprioritize above-the-fold images that are not immediately important (e.g., non-active carousel slides) — https://web.dev/articles/fetch-priority

- **Image & media sizing for `CLS <= 0.1`:**
  - Always include explicit `width` and `height` attributes (or CSS `aspect-ratio` / explicit dimensions) on `<img>`, video, and reserved containers so the browser allocates space before assets load — https://web.dev/articles/optimize-cls, https://web.dev/articles/browser-level-image-lazy-loading

- **Accessible inline SVG sparkline markup:**
  - Inline `<svg>` does not support `alt` — https://developer.mozilla.org/en-US/docs/Web/SVG/Guides/SVG_in_HTML
  - Setting `role="img"` on the outer `<svg>` instructs assistive technologies to treat the SVG as a single indivisible graphic rather than traversing internal paths/nodes — https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/img_role, https://www.w3.org/TR/svg-aam-1.0, http://w3c.github.io/aria/graphics-aria
  - Any `<svg>` with explicit `role="img"` **must** have a non-empty accessible name to pass WCAG 2.x SC 1.1.1 (Non-text Content, Level A) — https://www.w3.org/WAI/standards-guidelines/act/rules/7d6734, https://www.w3.org/WAI/ARIA/apg/practices/names-and-descriptions
  - Accessible-name precedence defined by SVG-AAM 1.0: (1) `aria-labelledby`, (2) `aria-label`, (3) direct child `<title>`, (4) `xlink:title` on a link, (5) text content for text containers — https://www.w3.org/TR/svg-aam-1.0
  - Place `<title>` as the **first child element** inside `<svg>` (for SVG 1.1 compatibility and tooltip fallback) — https://developer.mozilla.org/en-US/docs/Web/SVG/Guides/SVG_in_HTML, https://developer.mozilla.org/en-US/docs/Web/SVG/Reference/Element/title
  - When a visible caption/label already exists in the DOM, prefer `aria-labelledby` referencing that visible element (and/or `<title id="...">` + `<desc id="...">`) — https://developer.mozilla.org/en-US/docs/Web/SVG/Reference/Element/title, https://data.europa.eu/apps/data-visualisation-guide/accessible-svg-and-aria

  **Minimal compliant pattern:**
  ```html
  <svg role="img"
       width="160" height="40" viewBox="0 0 160 40"
       aria-label="30-day price history: min ₹1,299, max ₹1,699, latest ₹1,349 as of 2026-12-31 14:00 IST">
    <title>30-day price trend (min ₹1,299, max ₹1,699, latest ₹1,349)</title>
    <polyline fill="none" stroke="currentColor" stroke-width="2" points="..." />
  </svg>
  ```
  - Always set explicit `width`, `height`, and `viewBox` on inline sparklines so layout space is reserved immediately (`CLS = 0` contribution).

### Caveats

- Because `aria-label` overrides `<title>` in the SVG-AAM accessible name calculation (https://www.w3.org/TR/svg-aam-1.0), keep `aria-label` and `<title>` **consistent** (don't put stale/contradictory text in `<title>`). Avoid using an HTML `title` attribute alongside `aria-label` on the same image/graphic, which can cause double announcements in some screen readers (https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/img).
- Note Amazon.in's **price-tracking / price-alerting restriction** in Section 3 below before displaying historical Amazon.in price sparklines without written Amazon approval!
- Purely decorative sparklines whose exact numeric summary is already printed verbatim adjacent in HTML can be marked `aria-hidden="true"` instead of `role="img"` so screen readers don't repeat redundant information.

---

## 2. A/B Testing Pinterest Pin Titles/Hooks (Statistical Significance & Attribution)

### Confirmed Facts

- **Stopping rule / peeking hazard:**
  - Repeatedly testing significance and stopping when a result first looks significant ("peeking") inflates false-positive rates — https://www.evanmiller.org/how-not-to-run-an-ab-test.html
  - Fix the sample size `n` per arm **in advance** using significance level `alpha`, power `1 - beta`, baseline rate `p0`, and minimum detectable effect (MDE) `delta = |p1 - p0|` before evaluating a winner — https://www.evanmiller.org/how-not-to-run-an-ab-test.html, https://www.evanmiller.org/ab-testing/sample-size.html

- **Statistical tests & validity thresholds:**
  - **Two-proportion z-test** (normal approximation, equivalent to Pearson's `chi^2` with 1 df since `z^2 = chi^2`) — https://www.statsmodels.org/stable/generated/statsmodels.stats.proportion.proportions_ztest.html, http://www.evanmiller.org/statistical-formulas-for-programmers.html
  - **Pearson's chi-squared minimum cell count rule:** SciPy explicitly warns that `chi2_contingency` and `chisquare` should only be used when observed and expected frequencies in **every cell are at least 5** (and total observations > 13 for `chisquare`); otherwise exact tests must be used — https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.chi2_contingency.html, https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.chisquare.html
  - **Small-sample exact test:** Use **Fisher's Exact Test** when expected cell counts are `< 5` (two-sided 2x2 contingency table) — https://www.itl.nist.gov/div898/handbook/prc/section3/prc33.htm, https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.fisher_exact.html
  - **NIST two-sided sample size formula** (normal approximation, standard `alpha = 0.05` => `z_{1-alpha/2} = 1.9600`, power `80%` => `z_{1-beta} = 0.8416`, pooled/unpooled variance; Fleiss continuity correction adds `n_cc = ceil(n * (1 + sqrt(1 + 4/(n*delta)))^2 / 4)` — note NIST also notes `N' + 1/delta` approximation) — https://itl.nist.gov/div898/handbook/prc/section2/prc242.htm

- **Computed minimum sample sizes per arm (`alpha = 0.05` two-sided, power `80%`)** (using the exact formula above, verified numerically):

| Baseline CTR (`p0`) | Target CTR (`p1`) | Relative Lift | Uncorrected `n` / arm (impressions) | Fleiss CC `n` / arm | Total Impressions (2 arms) |
| --- | --- | --- | --- | --- | --- |
| `1.0%` | `1.5%` | +50% | `7,750` | `8,146` | `15,500` (CC: `16,292`) |
| `1.0%` | `2.0%` | +100% | `2,319` | `2,516` | `4,638` (CC: `5,032`) |
| `2.0%` | `3.0%` | +50% | `3,826` | `4,024` | `7,652` (CC: `8,048`) |
| `2.0%` | `4.0%` | +100% | `1,141` | `1,239` | `2,282` (CC: `2,478`) |
| `5.0%` | `7.5%` | +50% | `1,471` | `1,550` | `2,942` (CC: `3,100`) |
| `5.0%` | `8.0%` | +60% | `1,059` | — | `2,118` |
| `10.0%` | `13.0%` | +30% | `1,774` | — | `3,548` |

  *Why `5` vs `3` clicks must never flip a template:* Even with equal arm sizes, expected clicks under `H0` is `(5 + 3) / 2 = 4 < 5`, violating the chi-squared validity rule — https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.chi2_contingency.html. Two-sided **Fisher's Exact Test** gives:
  - `5/20` vs `3/20`: `p = 0.6948`
  - `5/50` vs `3/50`: `p = 0.7150`
  - `5/100` vs `3/100`: `p = 0.7209` (naive pooled z-test `z = 0.7217`, `chi^2 = 0.5208`, invalid because expected click count = `4 < 5`)
  - `5/500` vs `3/500`: `p = 0.7255`  
  In every case `p >> 0.05`: indistinguishable from random noise.

- **Pinterest spam, duplicate content, and affiliate policies:**
  - **Prohibited spam / repetitive content:** *"Don't create, save, or distribute content that is repetitive, deceptive, or irrelevant in an attempt to make money"* and *"Coordinated or scaled activity that aims to manipulate search results, flood Pinterest with repetitive content, or otherwise overwhelm our systems violates Spam policy"* — https://policy.pinterest.com/en/community-guidelines (last updated November 2026)
  - **Duplicate Pins warning:** *"Try not to repeatedly save the same Pins or upload content that already exists on Pinterest. You may get flagged as spam and get temporarily blocked from creating Pins."* — https://help.pinterest.com/en/business/article/pin-performance-and-distribution
  - **Developer API spam check guidance:** *"Limit the creation of duplicate content: Is the content being submitted for creation by your users identical? Check descriptions, titles, and urls for duplicate content. If a user is submitting significant amounts of duplicate content, they should be considered a spam risk."* — https://developers.pinterest.com/docs/key-concepts/best-practices
  - **Rate-limit blocks:** Adding/saving many Pins from the same website quickly can trigger temporary rate-limit blocks (most clear within 24 hours) — https://help.pinterest.com/en/article/rate-limit-blocks
  - **Deceptive linking / redirects:** *"Pinners should be able to reasonably anticipate where your link will take them. Links that exhibit excessive or deceptive redirection, as well as shortener services that are abused for spam, may be blocked."* — https://policy.pinterest.com/en/community-guidelines
  - **Affiliate Pins moderation:** *"Creating affiliate Pins repetitively or in large volumes - marketers should follow our spam policy and use affiliate links in moderation."* Paid/quid-pro-quo saving of affiliate Pins is prohibited — https://policy.pinterest.com/en/commercial-and-branded-content-guidelines
  - **Unauthorized automation:** *"Don't use automation that hasn't been explicitly approved by Pinterest."* — https://policy.pinterest.com/en/community-guidelines

- **Official Pinterest attribution metrics definitions:**
  - **Pin clicks:** Total clicks on a Pin opening closeup (or on/off Pinterest per stats table); **Outbound clicks:** Actions leading off Pinterest to the destination URL (*measured starting from the date the link is added*); **Outbound click rate:** Outbound clicks / Impressions; **Saves:** Saves to a board — https://help.pinterest.com/en/business/article/pinterest-analytics, https://developers.pinterest.com/docs/analytics-and-reports/metrics-glossary, https://help.pinterest.com/en/business/article/pin-stats

### Caveats

- Pinterest does **not** publish a single numeric cap on "how many Pins may point to the same URL per week" in its official policy pages above; the safe engineering inference is to treat **same-image + same-URL** as duplicate (never re-upload), require genuinely distinct creative images for any A/B test linking to the same canonical destination page, vary titles/descriptions meaningfully, and pace creation across days/weeks.
- Because Pinterest distributes organic Pins unevenly over time and **not** via randomized 50/50 split traffic, an observational A/B test across two Pins is subject to confounding (posting time, board, topic, fresh-pin boost). Require both the minimum sample threshold **and** a fixed observation window (e.g., 14–28 days after publish) plus a hard guard against multiple-testing / peeking before promoting a template winner.
- If multiple title/hook variants (`k > 2`) are tested simultaneously, family-wise false-positive risk rises (`1 - (1 - alpha)^m`); apply Bonferroni (`alpha / m`) or restrict tests to pairwise champion-vs-challenger runs.
- Note that `Outbound clicks` differs from `Pin clicks`; optimize title/hook tests on **Outbound click rate** (or **Saves** for upper-funnel), not raw closeup `Pin clicks`, and note `Outbound clicks` only starts counting once the link is attached (https://developers.pinterest.com/docs/analytics-and-reports/metrics-glossary).

---

## 3. Cross-Store Price Comparison Compliance (Amazon.in, Flipkart, EarnKaro & ASCI)

### Confirmed Facts

#### Amazon Associates India (`affiliate-program.amazon.in`)
- **Authorized price sources only:** Your site may show Amazon product prices and availability **only** if: (a) Amazon serves the link displaying them, or (b) you obtain them via the Product Advertising API (now transitioning to **Creators API** — see below) in compliance with its License Agreement. *"You may not otherwise include price information on your site."* — https://affiliate-program.amazon.in/help/operating/linking
- **Side-by-side price comparison rule:** If you display Amazon prices in any *"comparison"* format (including price-comparison tools/engines) together with third-party sites' prices for the same or similar product, **you must display both the lowest "new" price and, if provided, the lowest "used" price** available on Amazon.in — https://affiliate-program.amazon.in/help/operating/linking
- **24-hour caching limit:** You may **not** store/cache Product Advertising Content images (image *links* may be cached up to 24 hours). Non-image Product Advertising Content (including prices/availability) may be cached for **up to 24 hours**, after which you must immediately refresh and re-display from the API / Data Feed. Individual ASINs may be stored indefinitely until license termination — https://affiliate-program.amazon.in/help/operating/agreement (Section 11, clause 13)
- **Mandatory date/time stamp & disclaimer:** If you obtain content from a Data Feed, call the API, or refresh displayed pricing/availability **less frequently than hourly**, you must place a date/time stamp adjacent to the price (date may be omitted only during the same day it was fetched/refreshed), e.g., `Amazon.in Price: Rs.3500 (as of 13/07/2013 14:11 IST - Details)` or `(as of 14:11 IST - More info)`, **plus** this disclaimer adjacent or linked via popup/Details:
  > *"Product prices and availability are accurate as of the date/time indicated and are subject to change. Any price and availability information displayed on [relevant Amazon Site(s), as applicable] at the time of purchase will apply to the purchase of this product."* — https://affiliate-program.amazon.in/help/operating/agreement (Section 11, clause 14)
- **Required plain-view content attribution notice (when displaying text PAC):**
  > *"CERTAIN CONTENT THAT APPEARS [IN THIS APPLICATION or ON THIS SITE, as applicable] COMES FROM AMAZON SELLER SERVICES PRIVATE LIMITED. THIS CONTENT IS PROVIDED ‘AS IS’ AND IS SUBJECT TO CHANGE OR REMOVAL AT ANY TIME."* — https://affiliate-program.amazon.in/help/operating/agreement
- **No inaccurate/overbroad/misleading claims & no cloaking:** You must not make inaccurate, overbroad, deceptive, or misleading claims about products, promotions, or prices (https://affiliate-program.amazon.in/help/operating/linking), and you must not cloak/hide/spoof/obscure URLs containing Special Links (https://affiliate-program.amazon.in/help/operating/participation, clause 30).
- **CRITICAL — Price tracking / price alerting prohibition:**
  - *Participation Requirements §31:* **"Unless otherwise agreed by Amazon, your site must not have price tracking and/or price alerting functionality."** — https://affiliate-program.amazon.in/help/operating/participation, https://affiliate-program.amazon.in/help/operating/policies
  - *Operating Agreement §21(4) (Mobile Application Policy):* Mobile apps *"must not have price tracking and/or price alerting functionality, unless approved in advance by Amazon in writing."* — https://affiliate-program.amazon.in/help/operating/agreement
- **PA-API 5.0 deprecation → Creators API:**
  - Amazon's PA-API 5.0 docs explicitly state: *"PA-API will be deprecated on May 15th, 2026. Please migrate to Creators API."* — https://webservices.amazon.com/paapi5/documentation/best-programming-practices.html
  - Amazon.in's Creators API License page routes India's IP License directly to the Operating Agreement (`https://affiliate-program.amazon.in/help/operating/agreement`) and requires caching compliance — https://affiliate-program.amazon.in/creatorsapi/docs/en-us/license-agreement, https://affiliate-program.amazon.in/creatorsapi/docs/en-us/concepts/best-programming-practices
- **Affiliate disclosure:** You must include a legally compliant disclosure with links and identify yourself on your site as an Amazon Associate — https://affiliate-program.amazon.in/help/node/topic/GPXFHVYZMTGPUMPE

#### Flipkart Affiliate (`affiliate.flipkart.com`) & EarnKaro (`earnkaro.com`)
- **Flipkart price display rule:** *"Because price changes may affect Products that you have listed on your site, your site may only show prices when we serve the link in which those prices are displayed."* — https://affiliate.flipkart.com/terms-and-conditions
- **Flipkart prohibited misleading offers:** Affiliates must not *"Advertise misleading/wrong offers/deals running on Flipkart."* — https://affiliate.flipkart.com/terms-and-conditions
- **Flipkart API rate limit & terms:** Affiliate API calls are capped at **20 calls per second**; API ToU forbids using the API *"in a similar or competitive platform"* and forbids using Flipkart name/trademarks in advertising/publications without prior written consent — https://affiliate.flipkart.com/api-docs/af_tou.html. Note that Flipkart's Affiliate API FAQ states it is intended as an alternative to crawling (e.g., for comparison shopping sites) — https://affiliate.flipkart.com/api-docs/af_faq.html.
- **Flipkart post-termination:** Non-removal of Flipkart trademarks, logos, and **prices** after termination is treated as illegal crawling and trademark infringement — https://affiliate.flipkart.com/terms-and-conditions
- **EarnKaro Terms & Conditions:** Members are strictly prohibited from running paid advertisements (Google, Facebook, or other paid channels) that direct traffic to retailer platforms pointing directly through EarnKaro — https://earnkaro.com/terms-conditions

#### ASCI Code (India — comparative & pricing claims)
- **Substantiation & objectivity:** All objectively ascertainable claims and comparisons must be truthful, accurate, capable of substantiation, and state the **source and date** where based on independent research/assessment — https://www.ascionline.in/the-asci-code
- **Fair comparison rules:** Comparisons must not select parameters to confer an artificial advantage, must be factual/substantiable, and must not mislead consumers — https://www.ascionline.in/the-asci-code, https://www.ascionline.in/wp-content/uploads/2026/03/The-AdLaw-Compendium.pdf (superlative/comparative claims like "cheapest" / "best" / "No. 1" require defined comparator set, methodology, data period, and territory; disclaimers cannot contradict or "cure" a misleading headline claim).
- **Proximity & font size for comparative disclaimers:** Basis of comparison must be placed **immediately next to or immediately below the claim** in a font size **at least 25% of the font size of the claim** — https://www.ascionline.in/the-asci-code-guidelines
- **Drip pricing prohibition:** Quoted prices must include non-optional taxes, duties, fees, and charges applicable to all/most buyers — https://www.ascionline.in/the-asci-code-guidelines

### Caveats

- **Major compliance conflict to resolve before Pass 29 ships:** Storing/plotting historical **Amazon.in** prices (`sparklines`) and sending **Amazon.in** price-drop alerts (`/watch` Telegram notifications) directly implicates Amazon.in **Participation Requirements §31** and **Operating Agreement §11(13)** (24-hour max cache on non-image Product Advertising Content). **Do not** launch Amazon.in price-history storage or Amazon.in price-drop alerts without explicit written approval from Amazon, OR confine price-history sparklines / `/watch` alerts strictly to non-Amazon merchants whose terms permit it (and clearly check Flipkart/EarnKaro's exact API/sub-affiliate rules before persisting their price histories).
- Never display static/hardcoded `"Always Cheaper"`, `"Lowest Price Guaranteed"`, or undated store-vs-store price winner badges. Use neutral timestamped language (e.g., `"₹X at Store A as of DD MMM HH:MM IST — check current price"`).
- Flipkart's Operating Agreement (`terms-and-conditions`) says prices may only be shown when served by Flipkart's link, while its API docs explicitly mention comparison shopping sites using API `price` JSON fields (`mrp`, `price`, `inStock` — https://affiliate.flipkart.com/api-docs/af_prod_ref.html). Treat the stricter reading (live API/feed refresh with timestamps, zero stale hardcoded prices) as mandatory, and verify whether you have direct Flipkart Affiliate API credentials vs EarnKaro deep links.
- EarnKaro's public T&C page excerpt does not enumerate detailed price-caching rules; confirm EarnKaro's retailer-specific campaign rules inside the EarnKaro dashboard before displaying historical prices sourced from EarnKaro merchants.

---

## 4. Telegram Bot `/watch` Subscriber Notifications & Monthly Payout CSV Privacy

### Confirmed Facts

#### Telegram Bot API & Platform Rules
- **User must initiate `/start` (no unsolicited DMs):** *"Bots can't start conversations with users. A user must either add them to a group or send them a message first. People can search for your bot's username or start a chat via its unique t.me/bot_username link."* — https://core.telegram.org/bots
- **Handling `/start`:** Bot Guidelines state it is *"vitally important"* to handle `/start` well and suggest including `/start`, `/stop`, `/help` in the command menu — https://core.telegram.org/bots/guidelines
- **HTTP `403` errors and exact handling:**
  - General RPC `403 FORBIDDEN`: Privacy violation, e.g., messaging a user who blocked you — https://core.telegram.org/api/errors
  - Exact Bot API 403 JSON pattern for never-started users: `{"ok": false, "error_code": 403, "description": "Forbidden: bot can't initiate conversation with a user"}` — https://github.com/TelegramBotAPI/errors/blob/master/json/forbidden-cant-initiate-conversation.json
  - Blocked / deactivated 403 descriptions (`Forbidden: bot was blocked by the user`, `Forbidden: user is deactivated`): mark the subscriber inactive/removed immediately and stop retrying so you don't waste rate-limit budget (note: exact phrasing confirmed via Bot API ecosystem error logs/guides; see Caveats).
- **Proactive block/unblock detection (`my_chat_member`):** For private chats, Telegram sends the `my_chat_member` (`ChatMemberUpdated`) update *"only when the bot is blocked or unblocked by the user."* — https://core.telegram.org/Bots/api, https://core.telegram.org/bots/api/types/update, https://docs.python-telegram-bot.org/en/stable/examples.chatmemberbot.html
  - Note: No `my_chat_member` update is sent when a user starts a private chat for the **first time** — record opt-in explicitly in the `/start` handler — https://docs.python-telegram-bot.org/en/stable/examples.chatmemberbot.html
- **Broadcast rate limits (free tier):**
  - Single chat: avoid `> 1 msg/sec` (short bursts allowed, then `429`) — https://core.telegram.org/bots/faq
  - Single group: max `20 msg/min` — https://core.telegram.org/bots/faq
  - Bulk notifications across users: max `~30 msg/sec` free tier; exceeding yields `429` errors — https://core.telegram.org/bots/faq, https://core.telegram.org/Bots/api
  - Higher speed (`up to 1000 msg/sec`) requires Paid Broadcasts (`0.1 Telegram Stars/msg` above `30/sec`). Note a **discrepancy between official Telegram docs**: Bots FAQ states minimum `100,000 Stars` balance and `100,000 MAU` (https://core.telegram.org/bots/faq), while the Bot API docs state `10,000 Stars` balance (https://core.telegram.org/Bots/api).

#### Telegram Developer ToS & Standard Bot Privacy Policy
- **Mandatory deletion triggers (Developer ToS §4.2):** Without undue delay, bots **must** delete user data: (a) upon user (or Telegram) request, (b) when retention is no longer necessary to operate the bot, (c) when the bot ceases operations (absent explicit consent), and (d) upon lawful request — https://telegram.org/tos/bot-developers
- **Data minimization (Developer ToS §4.3 & Standard Bot Privacy Policy §5.1):** Do not collect, store, aggregate, or process data beyond what is essential for designated bot features; anonymous non-linked diagnostics/usage stats are explicitly permitted — https://telegram.org/tos/bot-developers, https://telegram.org/privacy-tpa
- **No third-party sharing:** Never share user data with third parties unless explicitly authorized or legally required — https://telegram.org/privacy-tpa
- **User rights:** Users may request a copy of collected personal data and timely deletion — https://telegram.org/privacy-tpa (§7.4)

#### Privacy Law (India DPDP Act 2023 + Rules 2025 & GDPR Benchmark)
- **India DPDP Act, 2023 — Section 8(7) & Section 12:**
  - Data Fiduciary must erase personal data upon consent withdrawal OR as soon as it is reasonable to assume the specified purpose is no longer served (whichever is earlier), unless retention is legally required; must also cause Data Processors to erase it — https://indiacode.gov.in/server/api/core/bitstreams/52f9ecbb-b927-4ba6-ae6f-ca2fac50d4df/content
  - Section 12 grants Data Principals the right to correction, completion, updating, and erasure — https://indiacode.gov.in/server/api/core/bitstreams/52f9ecbb-b927-4ba6-ae6f-ca2fac50d4df/content
- **India DPDP Rules, 2025 (G.S.R. 846(E), notified 13 Nov 2025) — Rule 8:** Prescribes Third Schedule retention/inactivity erasure periods for specified classes of Data Fiduciaries, requiring **at least 48 hours' advance notice** before erasure upon inactivity timeout — https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf?v=20260801224721, https://www.pib.gov.in/PressReleasePage.aspx?PRID=2190655
- **GDPR benchmark (pseudonymization vs anonymization & minimization):**
  - Art. 4(5) defines *pseudonymisation* (separating/hashing identifiers with extra mapping kept separately); Recital 26 explicitly states **pseudonymised data remains personal data**, whereas truly *anonymous* data (not reasonably re-identifiable) is outside GDPR — https://gdpr-info.eu/art-4-gdpr/, https://gdpr-info.eu/recitals/no-26/
  - Art. 5(1)(c) requires *data minimisation* and Art. 5(1)(e) requires *storage limitation* — https://gdpr-info.eu/art-5-gdpr/

### Caveats

- **A Telegram `chat_id` / `user_id` is personal data** under DPDP/GDPR, and a plain SHA-256 hash is **pseudonymized**, not anonymous (small numeric ID space makes unsalted hashes trivially reversible). Do **not** store `username`, `first_name`, `last_name`, phone numbers, or message text for `/watch` subscribers — store only the minimal `chat_id` required to deliver alerts (encrypted at rest if persisted, or keyed HMAC for lookup/deduplication), plus `(merchant, sku_id, target_price, created_at, expires_at)`.
- **Monthly payout CSV isolation:** Affiliate payout CSVs contain **transaction-level revenue, order IDs, timestamps, SKUs, and potentially financial/tax identifiers** — never join, embed, or export subscriber `chat_id`s or Telegram identifiers into payout CSVs or analytics exports. Keep payout reconciliation strictly separated from subscriber watchlists; retain only aggregate per-campaign/per-SKU non-PII metrics (counts, revenue totals) in reporting artifacts.
- Implement `/stop` / `/unwatch` and `/delete_my_data` commands that **immediately hard-delete** the user's watchlist rows (and handle `my_chat_member` status `kicked`/blocked and `403` errors by purging/deactivating immediately). Set explicit watchlist TTLs (e.g., 90 days idle auto-expiry with 48h advance notice).
- Note on exact `403` text: `core.telegram.org/Bots/api` does not publish an exhaustive table of every Bot API HTTP 403 description string verbatim; match primarily on HTTP status `403` + case-insensitive substring checks (`blocked`, `deactivated`, `initiate conversation`), never crash or retry `403` errors, and verify `my_chat_member` is enabled in `allowed_updates` (note `core.telegram.org/bots/api` default updates exclude `chat_member`, while `my_chat_member` handles block/unblock in private chats).
- **Double check Amazon.in §31** before allowing `/watch` alerts on Amazon.in ASINs (see Section 3).

---

## Safe Design Parameters for Pass 29

| Area | Safe Parameter / Rule | Rationale / Primary Source |
| --- | --- | --- |
| **Core Web Vitals** | Target `LCP <= 2.5s`, `INP <= 200ms`, `CLS <= 0.1` at p75 (mobile & desktop) | https://web.dev/articles/vitals |
| **Hero / Above-the-Fold Media** | `fetchpriority="high"` on **1** LCP hero `<img>` max; **no** `loading="lazy"` above the fold; explicit `width` + `height` / `aspect-ratio` on all images & containers | https://web.dev/articles/optimize-lcp, https://web.dev/articles/fetch-priority, https://web.dev/articles/optimize-cls, https://web.dev/articles/browser-level-image-lazy-loading |
| **Below-the-Fold Media** | `loading="lazy"` with explicit `width` + `height` | https://web.dev/articles/browser-level-image-lazy-loading |
| **Inline SVG Sparklines** | `role="img"`, explicit `width`/`height`/`viewBox`, first-child `<title>`, consistent `aria-label` (or `aria-labelledby` to visible summary); or `aria-hidden="true"` if purely decorative | https://www.w3.org/TR/svg-aam-1.0, https://developer.mozilla.org/en-US/docs/Web/SVG/Guides/SVG_in_HTML, https://www.w3.org/WAI/standards-guidelines/act/rules/7d6734 |
| **A/B Winner Gate** | Fixed-horizon `alpha = 0.05` (two-sided), power `80%`, **no peeking**; require min **`~1,141`–`7,750` impressions/arm** (e.g., `>= 2,319/arm` for `1%→2%` CTR; `>= 3,826/arm` for `2%→3%`; `>= 1,471/arm` for `5%→7.5%`). Use **Fisher's Exact Test** whenever any cell `< 5` (e.g. `5/100` vs `3/100` gives `p = 0.7209` → no change) | https://www.evanmiller.org/how-not-to-run-an-ab-test.html, https://itl.nist.gov/div898/handbook/prc/section2/prc242.htm, https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.chi2_contingency.html, https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.fisher_exact.html |
| **A/B Primary Metric** | Optimize title/hook tests on **Outbound click rate** (or **Saves**), observed over a fixed 14–28 day window | https://developers.pinterest.com/docs/analytics-and-reports/metrics-glossary |
| **Pinterest Anti-Spam** | Never re-upload identical image+URL pairs; distinct creative + distinct title/description per variant; pace posting; no deceptive shorteners/redirects; affiliate links in moderation | https://policy.pinterest.com/en/community-guidelines, https://help.pinterest.com/en/business/article/pin-performance-and-distribution, https://developers.pinterest.com/docs/key-concepts/best-practices, https://policy.pinterest.com/en/commercial-and-branded-content-guidelines |
| **Amazon.in Price Display** | Only from Amazon-served link or Creators API (PA-API 5.0 deprecated **May 15, 2026**); cache `<= 24h` (no image caching); show lowest **new** + lowest **used** (if provided) in comparisons; adjacent IST timestamp + required disclaimer + `AMAZON SELLER SERVICES PRIVATE LIMITED` notice | https://affiliate-program.amazon.in/help/operating/agreement, https://affiliate-program.amazon.in/help/operating/linking, https://webservices.amazon.com/paapi5/documentation/best-programming-practices.html |
| **Amazon.in Tracking / Alerts Gate** | **Disabled by default** for Amazon.in ASINs (no Amazon price history sparkline DB & no Amazon price-drop alerts) unless prior written Amazon approval exists | https://affiliate-program.amazon.in/help/operating/participation (§31), https://affiliate-program.amazon.in/help/operating/agreement (§21(4)) |
| **Flipkart / EarnKaro / ASCI** | Flipkart API `<= 20 calls/sec`; never show stale/hardcoded prices or misleading offers; no paid ads pointing directly via EarnKaro; **ban** `"Always Cheaper"` / superlative badges; comparison basis immediately adjacent at `>= 25%` of claim font size; include non-optional charges (no drip pricing) | https://affiliate.flipkart.com/terms-and-conditions, https://affiliate.flipkart.com/api-docs/af_tou.html, https://earnkaro.com/terms-conditions, https://www.ascionline.in/the-asci-code, https://www.ascionline.in/the-asci-code-guidelines |
| **Telegram Opt-In & 403 Handling** | Require user-initiated `/start` before any DM; listen to `my_chat_member` for block/unblock; on any `403` (`blocked`, `deactivated`, `can't initiate conversation`), immediately disable/delete subscription and do **not** retry | https://core.telegram.org/bots, https://core.telegram.org/Bots/api, https://github.com/TelegramBotAPI/errors/blob/master/json/forbidden-cant-initiate-conversation.json, https://docs.python-telegram-bot.org/en/stable/examples.chatmemberbot.html |
| **Telegram Rate Limits** | Pace `<= 1 msg/sec` per user chat, `<= 20 msg/min` per group, `<= 25 msg/sec` global bulk (safety margin under `~30/sec` free cap); backoff on `429` | https://core.telegram.org/bots/faq |
| **Watchlist & Payout CSV Privacy** | Store **zero** `username`/`first_name`/phone/message text; treat `chat_id` (even hashed) as personal data; provide `/stop` + `/delete_my_data` instant hard delete; apply inactivity TTL (e.g., 90 days) with 48h advance notice; strictly separate payout CSVs from subscriber tables (aggregate non-PII metrics only in CSV/reports) | https://telegram.org/tos/bot-developers, https://telegram.org/privacy-tpa, https://indiacode.gov.in/server/api/core/bitstreams/52f9ecbb-b927-4ba6-ae6f-ca2fac50d4df/content, https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf?v=20260801224721, https://gdpr-info.eu/art-4-gdpr/, https://gdpr-info.eu/recitals/no-26/ |
