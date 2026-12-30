// Cloudflare Pages Function: instant edge 302 affiliate redirects for /r/<code>
// Fires an async non-blocking ?ping=1&src=cf beacon to Render for click tracking & TG alerts.

const RENDER_BASE = "https://pinterest-automation-bot.onrender.com/r/";

// ROUTES_START
const ROUTES = {
  "dp_B0G3PDDZ7P": {
    url: "https://www.amazon.in/dp/B0G3PDDZ7P?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0C3H8LDQR": {
    url: "https://www.amazon.in/dp/B0C3H8LDQR?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0C3H9LHY6": {
    url: "https://www.amazon.in/dp/B0C3H9LHY6?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0F6KR6NDR": {
    url: "https://www.amazon.in/dp/B0F6KR6NDR?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0GM6JFNGX": {
    url: "https://www.amazon.in/dp/B0GM6JFNGX?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0CQNZBTRQ": {
    url: "https://www.amazon.in/dp/B0CQNZBTRQ?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0HJNLV2ZB": {
    url: "https://www.amazon.in/dp/B0HJNLV2ZB?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B07F8QY2KR": {
    url: "https://www.amazon.in/dp/B07F8QY2KR?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0H28R411M": {
    url: "https://www.amazon.in/dp/B0H28R411M?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0HMY7S9N8": {
    url: "https://www.amazon.in/dp/B0HMY7S9N8?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0HC827K6L": {
    url: "https://www.amazon.in/dp/B0HC827K6L?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0D87Q2K4P": {
    url: "https://www.amazon.in/dp/B0D87Q2K4P?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0G267R6G6": {
    url: "https://www.amazon.in/dp/B0G267R6G6?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0G8Z2XG18": {
    url: "https://www.amazon.in/dp/B0G8Z2XG18?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0HBBJMMK8": {
    url: "https://www.amazon.in/dp/B0HBBJMMK8?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0HKK2HMVV": {
    url: "https://www.amazon.in/dp/B0HKK2HMVV?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0CY47CGV5": {
    url: "https://www.amazon.in/dp/B0CY47CGV5?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0CGVCYMD6": {
    url: "https://www.amazon.in/dp/B0CGVCYMD6?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0C86463H9": {
    url: "https://www.amazon.in/dp/B0C86463H9?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0C3XBM3TF": {
    url: "https://www.amazon.in/dp/B0C3XBM3TF?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0FQBH3WP1": {
    url: "https://www.amazon.in/dp/B0FQBH3WP1?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0FCMWMX6T": {
    url: "https://www.amazon.in/dp/B0FCMWMX6T?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0F315GFF5": {
    url: "https://www.amazon.in/dp/B0F315GFF5?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0C1WT3GRK": {
    url: "https://www.amazon.in/dp/B0C1WT3GRK?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0CW11VGG2": {
    url: "https://www.amazon.in/dp/B0CW11VGG2?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0C1WVGBWV": {
    url: "https://www.amazon.in/dp/B0C1WVGBWV?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0F9MHD74P": {
    url: "https://www.amazon.in/dp/B0F9MHD74P?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0BQJJYB2V": {
    url: "https://www.amazon.in/dp/B0BQJJYB2V?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0FJ5KRC4V": {
    url: "https://www.amazon.in/dp/B0FJ5KRC4V?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B09NCHMDTN": {
    url: "https://www.amazon.in/dp/B09NCHMDTN?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0BNNHPHMR": {
    url: "https://www.amazon.in/dp/B0BNNHPHMR?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0D4F27R8S": {
    url: "https://www.amazon.in/dp/B0D4F27R8S?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B09MLSN6ZW": {
    url: "https://www.amazon.in/dp/B09MLSN6ZW?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0C4FXK1R6": {
    url: "https://www.amazon.in/dp/B0C4FXK1R6?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0C9Y2P5GB": {
    url: "https://www.amazon.in/dp/B0C9Y2P5GB?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0C9JM9PBV": {
    url: "https://www.amazon.in/dp/B0C9JM9PBV?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0GWMQ1Z29": {
    url: "https://www.amazon.in/dp/B0GWMQ1Z29?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0GWJ86NC3": {
    url: "https://www.amazon.in/dp/B0GWJ86NC3?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0H2Z34WC9": {
    url: "https://www.amazon.in/dp/B0H2Z34WC9?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0G3M7ZD9K": {
    url: "https://www.amazon.in/dp/B0G3M7ZD9K?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0H36WWXXM": {
    url: "https://www.amazon.in/dp/B0H36WWXXM?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0CYPSJWB5": {
    url: "https://www.amazon.in/dp/B0CYPSJWB5?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
};
// ROUTES_END

const BOT_UA_RE = /bot|crawler|spider|slurp|headless|lighthouse|bingpreview|facebookexternalhit|twitterbot|whatsapp|telegrambot|uptimerobot/i;
const ALLOWED_SRC_RE = /^[a-z]{2,8}$/;
const VALID_DP_CODE_RE = /^dp_[A-Z0-9]{10}$/;

const PARTNER_ROUTES = {
  earnkaro: { url: "https://fktr.in/9VWVvVb", m: "earnkaro" },
  flipkart: { url: "https://fktr.in/9VWVvVb", m: "flipkart" },
  grabcash: { url: "https://grbcsh.in/f3louxs", m: "grabcash" },
};

function buildHeaders() {
  return {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
  };
}

function resolveSrc(reqUrl) {
  const raw = (reqUrl.searchParams.get("src") || "").trim().toLowerCase();
  if (raw && ALLOWED_SRC_RE.test(raw)) return raw;
  return "cf";
}

async function handleRedirect(context, isHead) {
  const code = String((context.params && context.params.code) || "").trim();
  const reqUrl = new URL(context.request.url);
  const requestedMerchant = (reqUrl.searchParams.get("m") || "").trim().toLowerCase();
  const bypassPartnerEdge = reqUrl.searchParams.get("override") === "1";
  const src = resolveSrc(reqUrl);
  const ua = context.request.headers.get("User-Agent") || "";
  const isBot = BOT_UA_RE.test(ua);
  const entry = Object.prototype.hasOwnProperty.call(ROUTES, code) ? ROUTES[code] : null;
  const partnerEntry =
    requestedMerchant && !bypassPartnerEdge && Object.prototype.hasOwnProperty.call(PARTNER_ROUTES, requestedMerchant)
      ? PARTNER_ROUTES[requestedMerchant]
      : null;
  const headers = buildHeaders();

  // Instant edge 302 for India partner redirects (EarnKaro Flipkart & GrabCash AJIO)
  if (partnerEntry) {
    if (!isHead && code) {
      const country = String((context.request.cf && context.request.cf.country) || "").trim().slice(0, 8);
      let pingUrl =
        RENDER_BASE +
        encodeURIComponent(code) +
        "?m=" +
        encodeURIComponent(partnerEntry.m) +
        "&ping=1&src=" +
        encodeURIComponent(src);
      if (country) pingUrl += "&cc=" + encodeURIComponent(country);
      const pingTask = fetch(pingUrl, { method: "GET", redirect: "manual" }).catch(() => {});
      if (typeof context.waitUntil === "function") {
        context.waitUntil(pingTask);
      }
    }
    headers.Location = partnerEntry.url;
    return new Response(null, { status: 302, headers });
  }

  // Fallback to Render for unknown codes or other merchant overrides (e.g. displate/cuelinks/extrape)
  if (!entry || (requestedMerchant && requestedMerchant !== entry.m)) {
    if (!isHead && !entry && VALID_DP_CODE_RE.test(code) && !isBot) {
      const oosPingUrl =
        RENDER_BASE +
        encodeURIComponent(code) +
        "?ping=1&src=" +
        encodeURIComponent(src) +
        "&oos=1";
      const oosTask = fetch(oosPingUrl, { method: "GET", redirect: "manual" }).catch(() => {});
      if (typeof context.waitUntil === "function") {
        context.waitUntil(oosTask);
      }
    }
    const fallbackUrl = RENDER_BASE + encodeURIComponent(code) + (reqUrl.search || "");
    headers.Location = fallbackUrl;
    return new Response(null, { status: 302, headers });
  }

  // Non-blocking analytics & Telegram click alert ping to Render (skip on HEAD to avoid duplicate counts)
  if (!isHead) {
    const country = String((context.request.cf && context.request.cf.country) || "").trim().slice(0, 8);
    let pingUrl =
      RENDER_BASE +
      encodeURIComponent(code) +
      "?m=" +
      encodeURIComponent(entry.m) +
      "&ping=1&src=" +
      encodeURIComponent(src);
    if (country) pingUrl += "&cc=" + encodeURIComponent(country);
    const pingTask = fetch(pingUrl, { method: "GET", redirect: "manual" }).catch(() => {});
    if (typeof context.waitUntil === "function") {
      context.waitUntil(pingTask);
    }
  }

  headers.Location = entry.url;
  return new Response(null, { status: 302, headers });
}

export async function onRequestGet(context) {
  return handleRedirect(context, false);
}

export async function onRequestHead(context) {
  return handleRedirect(context, true);
}
