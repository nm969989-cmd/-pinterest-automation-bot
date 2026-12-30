// Cloudflare Pages Function: instant edge 302 affiliate redirects for /r/<code>
// Fires an async non-blocking ?ping=1 beacon to Render for click tracking & TG alerts.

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
  "dp_B0C45FVB91": {
    url: "https://www.amazon.com/dp/B0C45FVB91?tag=animeasthet-20&linkCode=ogi&th=1&psc=1",
    m: "amazon_us",
  },
  "dp_B0BBW7JP7T": {
    url: "https://www.amazon.in/dp/B0BBW7JP7T?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0GDRCQ4WJ": {
    url: "https://www.amazon.in/dp/B0GDRCQ4WJ?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0G44S81LS": {
    url: "https://www.amazon.in/dp/B0G44S81LS?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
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
  "dp_B09F2H9YQV": {
    url: "https://www.amazon.com/dp/B09F2H9YQV?tag=animeasthet-20&linkCode=ogi&th=1&psc=1",
    m: "amazon_us",
  },
  "dp_B0H28R411M": {
    url: "https://www.amazon.in/dp/B0H28R411M?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
  },
  "dp_B0HMY7S9N8": {
    url: "https://www.amazon.in/dp/B0HMY7S9N8?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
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
    "&ping=1";
  const pingTask = fetch(pingUrl, { method: "GET", redirect: "manual" }).catch(() => {});
  if (typeof context.waitUntil === "function") {
    context.waitUntil(pingTask);
  }

  headers.Location = entry.url;
  return new Response(null, { status: 302, headers });
}
