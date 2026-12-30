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

export async function onRequestGet(context) {
  const code = String((context.params && context.params.code) || "").trim();
  const reqUrl = new URL(context.request.url);
  const requestedMerchant = (reqUrl.searchParams.get("m") || "").trim().toLowerCase();
  const entry = Object.prototype.hasOwnProperty.call(ROUTES, code) ? ROUTES[code] : null;

  const headers = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
  };

  // Fallback to Render for unknown codes or non-mapped merchant overrides (e.g. flipkart/grabcash/earnkaro)
  if (!entry || (requestedMerchant && requestedMerchant !== entry.m)) {
    if (!entry && code) {
      const oosPingUrl = RENDER_BASE + encodeURIComponent(code) + "?ping=1&src=cf&oos=1";
      const oosTask = fetch(oosPingUrl, { method: "GET", redirect: "manual" }).catch(() => {});
      if (typeof context.waitUntil === "function") {
        context.waitUntil(oosTask);
      }
    }
    const fallbackUrl = RENDER_BASE + encodeURIComponent(code) + (reqUrl.search || "");
    headers.Location = fallbackUrl;
    return new Response(null, { status: 302, headers });
  }

  // Non-blocking analytics & Telegram click alert ping to Render
  const pingUrl =
    RENDER_BASE +
    encodeURIComponent(code) +
    "?m=" +
    encodeURIComponent(entry.m) +
    "&ping=1&src=cf";
  const pingTask = fetch(pingUrl, { method: "GET", redirect: "manual" }).catch(() => {});
  if (typeof context.waitUntil === "function") {
    context.waitUntil(pingTask);
  }

  headers.Location = entry.url;
  return new Response(null, { status: 302, headers });
}
