// Cloudflare Pages Function: instant edge 302 affiliate redirects for /r/<code>
// Optional Workers KV (env.DEAL_ROUTES) overrides + optional D1 (env.EVENTS_DB) async event log.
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
const VALID_KV_CODE_RE = /^[a-zA-Z0-9_-]{3,40}$/;

const ALLOWED_REDIRECT_HOSTS = new Set([
  "amazon.in",
  "www.amazon.in",
  "amazon.com",
  "www.amazon.com",
  "fktr.in",
  "flipkart.com",
  "www.flipkart.com",
  "grbcsh.in",
  "ajio.com",
  "www.ajio.com",
  "myntra.com",
  "www.myntra.com",
  "bewakoof.com",
  "www.bewakoof.com",
  "thesouledstore.com",
  "www.thesouledstore.com",
  "displate.com",
  "animanoizing.pages.dev",
]);

const PARTNER_ROUTES = {
  earnkaro: { url: "https://fktr.in/9VWVvVb", m: "earnkaro" },
  flipkart: { url: "https://fktr.in/9VWVvVb", m: "flipkart" },
  grabcash: { url: "https://grbcsh.in/f3louxs", m: "grabcash" },
};

function buildHeaders(routeSource) {
  return {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Route-Source": routeSource,
  };
}

function resolveSrc(reqUrl) {
  const raw = (reqUrl.searchParams.get("src") || "").trim().toLowerCase();
  if (raw && ALLOWED_SRC_RE.test(raw)) return raw;
  return "cf";
}

function sanitizeMerchant(raw) {
  return String(raw || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, "")
    .slice(0, 32);
}

function inferMerchantFromHost(hostname) {
  const h = String(hostname || "").toLowerCase();
  if (h === "amazon.in" || h.endsWith(".amazon.in")) return "amazon_in";
  if (h === "amazon.com" || h.endsWith(".amazon.com")) return "amazon_us";
  if (h === "fktr.in" || h === "flipkart.com" || h.endsWith(".flipkart.com")) return "flipkart";
  if (h === "grbcsh.in" || h === "ajio.com" || h.endsWith(".ajio.com")) return "grabcash";
  if (h === "displate.com" || h.endsWith(".displate.com")) return "displate";
  return "";
}

function validateRedirectUrl(rawUrl) {
  if (typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed || trimmed.length > 2048) return null;
  let parsed;
  try {
    parsed = new URL(trimmed);
  } catch (_) {
    return null;
  }
  if (parsed.protocol !== "https:") return null;
  if (parsed.username || parsed.password) return null;
  const host = parsed.hostname.toLowerCase();
  if (!host) return null;
  for (const allowed of ALLOWED_REDIRECT_HOSTS) {
    if (host === allowed || host.endsWith("." + allowed)) {
      return parsed.toString();
    }
  }
  return null;
}

async function lookupKvRoute(env, code) {
  const kv = env && env.DEAL_ROUTES;
  if (!kv || typeof kv.get !== "function") return null;
  if (!VALID_KV_CODE_RE.test(code)) return null;
  try {
    const raw = await kv.get(code);
    if (!raw || typeof raw !== "string") return null;
    const trimmed = raw.trim();
    if (!trimmed) return null;
    let urlCandidate = trimmed;
    let merchant = "";
    if (trimmed.startsWith("{")) {
      const parsed = JSON.parse(trimmed);
      if (!parsed || typeof parsed !== "object") return null;
      urlCandidate = parsed.url;
      merchant = sanitizeMerchant(parsed.m);
    }
    const safeUrl = validateRedirectUrl(urlCandidate);
    if (!safeUrl) return null;
    if (!merchant) {
      merchant = inferMerchantFromHost(new URL(safeUrl).hostname);
    }
    return { url: safeUrl, m: merchant };
  } catch (_) {
    return null;
  }
}

async function makeVisitorKey(ip) {
  const day = new Date().toISOString().slice(0, 10);
  const raw = `${day}|${ip || "anon"}|animanoizing-edge`;
  try {
    const buf = new TextEncoder().encode(raw);
    const hash = await crypto.subtle.digest("SHA-256", buf);
    const hex = Array.from(new Uint8Array(hash))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
    return hex.slice(0, 12);
  } catch (_) {
    return "";
  }
}

function scheduleD1Event(context, evt) {
  const db = context.env && context.env.EVENTS_DB;
  if (!db || typeof db.prepare !== "function") return;
  const task = (async () => {
    try {
      const ip = context.request.headers.get("CF-Connecting-IP") || "";
      const visitorKey = await makeVisitorKey(ip);
      const ts = new Date().toISOString();
      await db
        .prepare(
          "INSERT INTO edge_events (ts, event_type, path, query, code, merchant, src, country, visitor_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        .bind(
          ts,
          String(evt.event_type || "").slice(0, 32),
          String(evt.path || "").slice(0, 160),
          String(evt.query || "").slice(0, 80),
          String(evt.code || "").slice(0, 64),
          sanitizeMerchant(evt.merchant),
          String(evt.src || "cf").slice(0, 16),
          String(evt.country || "").slice(0, 8),
          visitorKey
        )
        .run();
    } catch (_) {
      // Non-fatal: never block or break edge redirects
    }
  })();
  if (typeof context.waitUntil === "function") {
    context.waitUntil(task);
  }
}

function scheduleRenderPing(context, code, merchant, src, country, isBot) {
  if (isBot) return;
  const reqHeaders = (context && context.request && context.request.headers) || null;
  const ua = reqHeaders ? String(reqHeaders.get("User-Agent") || "").slice(0, 300) : "";
  const refRaw = reqHeaders ? String(reqHeaders.get("Referer") || "") : "";
  const ip = reqHeaders ? String(reqHeaders.get("CF-Connecting-IP") || "") : "";
  let refHost = "";
  if (refRaw) {
    try {
      refHost = new URL(refRaw).hostname.slice(0, 64);
    } catch (_) {
      refHost = "";
    }
  }
  const pingTask = (async () => {
    try {
      let pingUrl =
        RENDER_BASE +
        encodeURIComponent(code) +
        "?m=" +
        encodeURIComponent(merchant) +
        "&ping=1&src=" +
        encodeURIComponent(src);
      if (country) pingUrl += "&cc=" + encodeURIComponent(country);
      if (refHost) pingUrl += "&ref=" + encodeURIComponent(refHost);
      const vk = await makeVisitorKey(ip);
      if (vk) pingUrl += "&vk=" + encodeURIComponent(vk);
      const headers = {};
      if (ua) {
        headers["User-Agent"] = ua;
        headers["X-Visitor-UA"] = ua;
      }
      await fetch(pingUrl, { method: "GET", redirect: "manual", headers });
    } catch (_) {
      // Non-fatal: never block edge redirects
    }
  })();
  if (typeof context.waitUntil === "function") {
    context.waitUntil(pingTask);
  }
}

async function isPartnerDisabled(env, partnerName) {
  const kv = env && env.DEAL_ROUTES;
  if (!kv || typeof kv.get !== "function") return false;
  const safeName = sanitizeMerchant(partnerName);
  if (!safeName) return false;
  try {
    const raw = await kv.get("__partner:" + safeName);
    if (!raw || typeof raw !== "string") return false;
    const trimmed = raw.trim().toLowerCase();
    if (!trimmed) return false;
    if (trimmed === "disabled" || trimmed === '"disabled"') return true;
    if (trimmed.startsWith("{")) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object" && parsed.enabled === false) {
        return true;
      }
    }
    return false;
  } catch (_) {
    return false;
  }
}

async function handleRedirect(context, isHead) {
  const code = String((context.params && context.params.code) || "").trim();
  const reqUrl = new URL(context.request.url);
  const requestedMerchant = sanitizeMerchant(reqUrl.searchParams.get("m"));
  const bypassPartnerEdge = reqUrl.searchParams.get("override") === "1";
  const src = resolveSrc(reqUrl);
  const ua = context.request.headers.get("User-Agent") || "";
  const isBot = BOT_UA_RE.test(ua);
  const country = String((context.request.cf && context.request.cf.country) || "").trim().slice(0, 8);
  const reqPath = reqUrl.pathname.slice(0, 160);
  const reqQuery = reqUrl.search.slice(0, 80);

  const partnerEntry =
    requestedMerchant && !bypassPartnerEdge && Object.prototype.hasOwnProperty.call(PARTNER_ROUTES, requestedMerchant)
      ? PARTNER_ROUTES[requestedMerchant]
      : null;

  // Instant edge 302 for India partner redirects (EarnKaro Flipkart & GrabCash AJIO)
  if (partnerEntry) {
    const partnerDisabled = await isPartnerDisabled(context.env, partnerEntry.m);
    if (partnerDisabled) {
      const fallbackStatic = Object.prototype.hasOwnProperty.call(ROUTES, code) ? ROUTES[code] : null;
      const safeStaticUrl = fallbackStatic ? validateRedirectUrl(fallbackStatic.url) : null;
      const fallbackUrl = safeStaticUrl || (RENDER_BASE + encodeURIComponent(code) + (reqUrl.search || ""));
      if (!isHead && code) {
        const fbMerchant = safeStaticUrl ? fallbackStatic.m : partnerEntry.m;
        scheduleRenderPing(context, code, fbMerchant, src, country, isBot);
        if (!isBot) {
          scheduleD1Event(context, {
            event_type: "redirect_click",
            path: reqPath,
            query: reqQuery,
            code,
            merchant: fbMerchant,
            src,
            country,
          });
        }
      }
      const headers = buildHeaders("partner-fallback");
      headers.Location = fallbackUrl;
      return new Response(null, { status: 302, headers });
    }
    if (!isHead && code) {
      scheduleRenderPing(context, code, partnerEntry.m, src, country, isBot);
      if (!isBot) {
        scheduleD1Event(context, {
          event_type: "redirect_click",
          path: reqPath,
          query: reqQuery,
          code,
          merchant: partnerEntry.m,
          src,
          country,
        });
      }
    }
    const headers = buildHeaders("partner");
    headers.Location = partnerEntry.url;
    return new Response(null, { status: 302, headers });
  }

  // Optional Workers KV override lookup (before static ROUTES)
  const kvEntry = await lookupKvRoute(context.env, code);
  if (kvEntry && (!requestedMerchant || requestedMerchant === kvEntry.m)) {
    if (!isHead) {
      scheduleRenderPing(context, code, kvEntry.m || "custom", src, country, isBot);
      if (!isBot) {
        scheduleD1Event(context, {
          event_type: "redirect_click",
          path: reqPath,
          query: reqQuery,
          code,
          merchant: kvEntry.m || "custom",
          src,
          country,
        });
      }
    }
    const headers = buildHeaders("kv");
    headers.Location = kvEntry.url;
    return new Response(null, { status: 302, headers });
  }

  const staticEntry = Object.prototype.hasOwnProperty.call(ROUTES, code) ? ROUTES[code] : null;

  // Fallback to Render for unknown codes or other merchant overrides (e.g. displate/cuelinks/extrape)
  if (!staticEntry || (requestedMerchant && requestedMerchant !== staticEntry.m)) {
    if (!isHead && !staticEntry && !kvEntry && VALID_DP_CODE_RE.test(code) && !isBot) {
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
      scheduleD1Event(context, {
        event_type: "oos_report",
        path: reqPath,
        query: reqQuery,
        code,
        merchant: requestedMerchant,
        src,
        country,
      });
    }
    const headers = buildHeaders("fallback");
    headers.Location = RENDER_BASE + encodeURIComponent(code) + (reqUrl.search || "");
    return new Response(null, { status: 302, headers });
  }

  // Non-blocking analytics & Telegram click alert ping to Render (skip on HEAD to avoid duplicate counts)
  if (!isHead) {
    scheduleRenderPing(context, code, staticEntry.m, src, country, isBot);
    if (!isBot) {
      scheduleD1Event(context, {
        event_type: "redirect_click",
        path: reqPath,
        query: reqQuery,
        code,
        merchant: staticEntry.m,
        src,
        country,
      });
    }
  }

  const headers = buildHeaders("static");
  headers.Location = staticEntry.url;
  return new Response(null, { status: 302, headers });
}

export async function onRequestGet(context) {
  return handleRedirect(context, false);
}

export async function onRequestHead(context) {
  return handleRedirect(context, true);
}
