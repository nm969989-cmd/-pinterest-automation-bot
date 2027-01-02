// Cloudflare Pages Function: instant edge 302 affiliate redirects for /r/<code>
// Workers KV (env.DEAL_ROUTES) overrides + D1 (env.EVENTS_DB) async event log.
// Validates KV URLs against ALLOWED_REDIRECT_HOSTS (hostname check) and checks
// __partner:<alias> flags via shared helpers from ../_shared/edge_utils.js.
// Fires an async non-blocking ?ping=1&src=cf beacon to Render for click tracking & TG alerts.

import {
  ALLOWED_SRC_RE,
  BOT_UA_RE,
  formatVariantQuery,
  inferMerchantFromHost,
  isPartnerDisabled,
  makeVisitorKey,
  pickEdgeVariant,
  resolveGeoRegion,
  sanitizeMerchant,
  scheduleD1Event,
  validateRedirectUrl,
} from "../_shared/edge_utils.js";

const RENDER_BASE = "https://pinterest-automation-bot.onrender.com/r/";

// ROUTES_START
const ROUTES = {
  "dp_B0G3PDDZ7P": {
    url: "https://www.amazon.in/dp/B0G3PDDZ7P?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Demon Slayer Tanjiro hoodie",
  },
  "dp_B0C3H8LDQR": {
    url: "https://www.amazon.in/dp/B0C3H8LDQR?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Attack on Titan hoodie",
  },
  "dp_B0C3H9LHY6": {
    url: "https://www.amazon.in/dp/B0C3H9LHY6?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Attack on Titan Armored Titan hoodie",
  },
  "dp_B0F6KR6NDR": {
    url: "https://www.amazon.in/dp/B0F6KR6NDR?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "oversized anime black t-shirt streetwear",
  },
  "dp_B0GM6JFNGX": {
    url: "https://www.amazon.in/dp/B0GM6JFNGX?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "One Piece Roronoa Zoro oversized t-shirt",
  },
  "dp_B0CQNZBTRQ": {
    url: "https://www.amazon.in/dp/B0CQNZBTRQ?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Naruto Akatsuki Itachi cloak cosplay",
  },
  "dp_B0HJNLV2ZB": {
    url: "https://www.amazon.in/dp/B0HJNLV2ZB?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "anime wall collage poster kit",
  },
  "dp_B07F8QY2KR": {
    url: "https://www.amazon.in/dp/B07F8QY2KR?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "One Piece Luffy vinyl wall decal sticker",
  },
  "dp_B0H28R411M": {
    url: "https://www.amazon.in/dp/B0H28R411M?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "framed Japanese anime landscape wall art",
  },
  "dp_B0HMY7S9N8": {
    url: "https://www.amazon.in/dp/B0HMY7S9N8?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "One Piece Luffy Zoro Sanji wall art poster",
  },
  "dp_B0HC827K6L": {
    url: "https://www.amazon.in/dp/B0HC827K6L?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "One Piece Jolly Roger metal keychain",
  },
  "dp_B0D87Q2K4P": {
    url: "https://www.amazon.in/dp/B0D87Q2K4P?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen Gojo Satoru metal keychain",
  },
  "dp_B0G267R6G6": {
    url: "https://www.amazon.in/dp/B0G267R6G6?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Demon Slayer Giyu Tomioka keychain",
  },
  "dp_B0G8Z2XG18": {
    url: "https://www.amazon.in/dp/B0G8Z2XG18?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen Megumi Fushiguro keychain",
  },
  "dp_B0HBBJMMK8": {
    url: "https://www.amazon.in/dp/B0HBBJMMK8?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen Gojo Satoru keychain set",
  },
  "dp_B0HKK2HMVV": {
    url: "https://www.amazon.in/dp/B0HKK2HMVV?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Demon Slayer Tanjiro keychain",
  },
  "dp_B0CY47CGV5": {
    url: "https://www.amazon.in/dp/B0CY47CGV5?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Eren Yeager Attack on Titan hoodie",
  },
  "dp_B0CGVCYMD6": {
    url: "https://www.amazon.in/dp/B0CGVCYMD6?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Naruto Itachi cotton hoodie",
  },
  "dp_B0C86463H9": {
    url: "https://www.amazon.in/dp/B0C86463H9?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Naruto Itachi Uchiha black hoodie",
  },
  "dp_B0C3XBM3TF": {
    url: "https://www.amazon.in/dp/B0C3XBM3TF?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "anime hoodie Naruto Gojo Goku",
  },
  "dp_B0FQBH3WP1": {
    url: "https://www.amazon.in/dp/B0FQBH3WP1?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Naruto Itachi Uchiha classic black hoodie",
  },
  "dp_B0FCMWMX6T": {
    url: "https://www.amazon.in/dp/B0FCMWMX6T?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Naruto oversized graphic t-shirt",
  },
  "dp_B0F315GFF5": {
    url: "https://www.amazon.in/dp/B0F315GFF5?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen Gojo Satoru black t-shirt",
  },
  "dp_B0C1WT3GRK": {
    url: "https://www.amazon.in/dp/B0C1WT3GRK?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen Gojo Satoru oversized t-shirt",
  },
  "dp_B0CW11VGG2": {
    url: "https://www.amazon.in/dp/B0CW11VGG2?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Demon Slayer Tanjiro oversized t-shirt",
  },
  "dp_B0C1WVGBWV": {
    url: "https://www.amazon.in/dp/B0C1WVGBWV?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Naruto Madara Uchiha oversized t-shirt",
  },
  "dp_B0F9MHD74P": {
    url: "https://www.amazon.in/dp/B0F9MHD74P?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen waterproof vinyl stickers",
  },
  "dp_B0BQJJYB2V": {
    url: "https://www.amazon.in/dp/B0BQJJYB2V?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen manga wall posters pack",
  },
  "dp_B0FJ5KRC4V": {
    url: "https://www.amazon.in/dp/B0FJ5KRC4V?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Demon Slayer Tanjiro manga wall posters",
  },
  "dp_B09NCHMDTN": {
    url: "https://www.amazon.in/dp/B09NCHMDTN?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen wall poster",
  },
  "dp_B0BNNHPHMR": {
    url: "https://www.amazon.in/dp/B0BNNHPHMR?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen manga wall collage kit",
  },
  "dp_B0D4F27R8S": {
    url: "https://www.amazon.in/dp/B0D4F27R8S?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Demon Slayer framed wall poster set",
  },
  "dp_B09MLSN6ZW": {
    url: "https://www.amazon.in/dp/B09MLSN6ZW?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen wall posters pack",
  },
  "dp_B0C4FXK1R6": {
    url: "https://www.amazon.in/dp/B0C4FXK1R6?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Naruto Jiraiya framed wall poster",
  },
  "dp_B0C9Y2P5GB": {
    url: "https://www.amazon.in/dp/B0C9Y2P5GB?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen Gojo Satoru framed poster",
  },
  "dp_B0C9JM9PBV": {
    url: "https://www.amazon.in/dp/B0C9JM9PBV?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Jujutsu Kaisen Gojo black framed poster",
  },
  "dp_B0GWMQ1Z29": {
    url: "https://www.amazon.in/dp/B0GWMQ1Z29?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "One Piece anime gaming mouse pad desk mat",
  },
  "dp_B0GWJ86NC3": {
    url: "https://www.amazon.in/dp/B0GWJ86NC3?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "Naruto anime gaming mouse pad desk mat",
  },
  "dp_B0H2Z34WC9": {
    url: "https://www.amazon.in/dp/B0H2Z34WC9?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "One Piece extended gaming mouse pad",
  },
  "dp_B0G3M7ZD9K": {
    url: "https://www.amazon.in/dp/B0G3M7ZD9K?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "One Piece large gaming mouse pad anti-slip",
  },
  "dp_B0H36WWXXM": {
    url: "https://www.amazon.in/dp/B0H36WWXXM?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "One Piece extended gaming desk mat",
  },
  "dp_B0CYPSJWB5": {
    url: "https://www.amazon.in/dp/B0CYPSJWB5?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
    m: "amazon_in",
    q: "One Piece Luffy extended gaming mouse pad",
  },
};
// ROUTES_END

const VALID_DP_CODE_RE = /^dp_[A-Z0-9]{10}$/;
const VALID_KV_CODE_RE = /^[a-zA-Z0-9_-]{3,40}$/;
const VALID_GEO_KV_KEY_RE = /^__geo:(?:in|us|intl):[a-zA-Z0-9_-]{3,40}$/;

const PARTNER_ROUTES = {
  earnkaro: { url: "https://fktr.in/9VWVvVb", m: "earnkaro" },
  flipkart: { url: "https://fktr.in/9VWVvVb", m: "flipkart" },
  grabcash: { url: "https://grbcsh.in/f3louxs", m: "grabcash" },
  ajio: { url: "https://grbcsh.in/f3louxs", m: "ajio" },
};

function buildHeaders(routeSource, geoRegion = "", variant = "") {
  const headers = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Route-Source": routeSource,
  };
  if (geoRegion) headers["X-Geo-Region"] = geoRegion;
  if (variant) headers["X-Edge-Variant"] = variant;
  return headers;
}

function resolveSrc(reqUrl) {
  const raw = (reqUrl.searchParams.get("src") || "").trim().toLowerCase();
  if (raw && ALLOWED_SRC_RE.test(raw)) return raw;
  return "cf";
}

async function lookupKvRoute(env, code) {
  const kv = env && env.DEAL_ROUTES;
  if (!kv || typeof kv.get !== "function") return null;
  if (!VALID_KV_CODE_RE.test(code) && !VALID_GEO_KV_KEY_RE.test(code)) return null;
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
    // Distinguish transient KV error from a true KV miss (null)
    return { error: true };
  }
}

function scheduleRenderPing(context, code, merchant, src, country, isBot, visitorKey = "", variant = "") {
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
      if (variant) pingUrl += "&v=" + encodeURIComponent(variant);
      if (refHost) pingUrl += "&ref=" + encodeURIComponent(refHost);
      const vk = visitorKey || (await makeVisitorKey(ip));
      if (vk) pingUrl += "&vk=" + encodeURIComponent(vk);
      const headers = {};
      if (ua) {
        headers["User-Agent"] = ua;
        headers["X-Visitor-UA"] = ua;
      }
      const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
      const timer = controller ? setTimeout(() => controller.abort(), 5000) : null;
      try {
        await fetch(pingUrl, {
          method: "GET",
          redirect: "manual",
          headers,
          signal: controller ? controller.signal : undefined,
        });
      } finally {
        if (timer) clearTimeout(timer);
      }
    } catch (_) {
      // Non-fatal: never block edge redirects
    }
  })();
  if (typeof context.waitUntil === "function") {
    context.waitUntil(pingTask);
  }
}

async function handleRedirect(context, isHead) {
  const code = String((context.params && context.params.code) || "").trim();
  const reqUrl = new URL(context.request.url);
  const requestedMerchant = sanitizeMerchant(reqUrl.searchParams.get("m"));
  const bypassPartnerEdge = reqUrl.searchParams.get("override") === "1";
  const src = resolveSrc(reqUrl);
  const ua = context.request.headers.get("User-Agent") || "";
  const isBot = !ua.trim() || BOT_UA_RE.test(ua);
  const country = String((context.request.cf && context.request.cf.country) || "").trim().slice(0, 8);
  const geoRegion = resolveGeoRegion(country);
  const ip = String(context.request.headers.get("CF-Connecting-IP") || "");
  const visitorKey = isBot ? "bot" : await makeVisitorKey(ip);
  const edgeVariant = pickEdgeVariant(code, visitorKey, ["a", "b"]);
  const reqPath = reqUrl.pathname.slice(0, 160);
  const reqQuery = reqUrl.search.slice(0, 80);
  const variantQuery = formatVariantQuery(reqQuery, edgeVariant);

  const partnerEntry =
    requestedMerchant && !bypassPartnerEdge && Object.prototype.hasOwnProperty.call(PARTNER_ROUTES, requestedMerchant)
      ? PARTNER_ROUTES[requestedMerchant]
      : null;

  // Instant edge 302 for India partner redirects (EarnKaro Flipkart & GrabCash AJIO)
  if (partnerEntry) {
    const partnerDisabled = await isPartnerDisabled(context.env, partnerEntry.m);
    if (partnerDisabled) {
      const geoFbRaw = code && VALID_KV_CODE_RE.test(code)
        ? await lookupKvRoute(context.env, `__geo:${geoRegion}:${code}`)
        : null;
      const geoFb = geoFbRaw && !geoFbRaw.error ? geoFbRaw : null;
      const kvFallbackRaw = geoFb ? null : await lookupKvRoute(context.env, code);
      const kvFallback = geoFb || (kvFallbackRaw && !kvFallbackRaw.error ? kvFallbackRaw : null);
      const fallbackStatic = Object.prototype.hasOwnProperty.call(ROUTES, code) ? ROUTES[code] : null;
      const safeStaticUrl = fallbackStatic ? validateRedirectUrl(fallbackStatic.url) : null;
      const fallbackUrl =
        (kvFallback && kvFallback.url) ||
        safeStaticUrl ||
        (RENDER_BASE + encodeURIComponent(code) + (reqUrl.search || ""));
      const fbMerchant =
        (kvFallback && (kvFallback.m || "custom")) ||
        (safeStaticUrl ? fallbackStatic.m : partnerEntry.m);
      if (!isHead && code) {
        if (!fallbackUrl.startsWith(RENDER_BASE)) {
          scheduleRenderPing(context, code, fbMerchant, src, country, isBot, visitorKey, edgeVariant);
        }
        if (!isBot) {
          scheduleD1Event(context, {
            event_type: "redirect_click",
            path: reqPath,
            query: variantQuery,
            code,
            merchant: fbMerchant,
            src,
            country,
            visitor_key: visitorKey,
          });
        }
      }
      const headers = buildHeaders("partner-fallback", geoRegion, edgeVariant);
      headers.Location = fallbackUrl;
      return new Response(null, { status: 302, headers });
    }
    if (!isHead && code) {
      scheduleRenderPing(context, code, partnerEntry.m, src, country, isBot, visitorKey, edgeVariant);
      if (!isBot) {
        scheduleD1Event(context, {
          event_type: "redirect_click",
          path: reqPath,
          query: variantQuery,
          code,
          merchant: partnerEntry.m,
          src,
          country,
          visitor_key: visitorKey,
        });
      }
    }
    const headers = buildHeaders("partner", geoRegion, edgeVariant);
    headers.Location = partnerEntry.url;
    return new Response(null, { status: 302, headers });
  }

  // Optional geo-scoped Workers KV override (__geo:<region>:<code>) — validated against allowlist
  if (!requestedMerchant && code && VALID_KV_CODE_RE.test(code)) {
    const geoKvKey = `__geo:${geoRegion}:${code}`;
    const geoEntryRaw = await lookupKvRoute(context.env, geoKvKey);
    const geoEntry = geoEntryRaw && !geoEntryRaw.error ? geoEntryRaw : null;
    if (geoEntry && geoEntry.url) {
      if (!isHead) {
        scheduleRenderPing(context, code, geoEntry.m || "custom", src, country, isBot, visitorKey, edgeVariant);
        if (!isBot) {
          scheduleD1Event(context, {
            event_type: "redirect_click",
            path: reqPath,
            query: variantQuery,
            code,
            merchant: geoEntry.m || "custom",
            src,
            country,
            visitor_key: visitorKey,
          });
        }
      }
      const headers = buildHeaders("kv-geo", geoRegion, edgeVariant);
      headers.Location = geoEntry.url;
      return new Response(null, { status: 302, headers });
    }
  }

  // Workers KV override lookup (before static ROUTES)
  const kvEntry = await lookupKvRoute(context.env, code);
  const kvError = Boolean(kvEntry && kvEntry.error);
  const validKvEntry = kvEntry && !kvEntry.error ? kvEntry : null;
  if (validKvEntry && (!requestedMerchant || requestedMerchant === validKvEntry.m)) {
    if (!isHead) {
      scheduleRenderPing(context, code, validKvEntry.m || "custom", src, country, isBot, visitorKey, edgeVariant);
      if (!isBot) {
        scheduleD1Event(context, {
          event_type: "redirect_click",
          path: reqPath,
          query: variantQuery,
          code,
          merchant: validKvEntry.m || "custom",
          src,
          country,
          visitor_key: visitorKey,
        });
      }
    }
    const headers = buildHeaders("kv", geoRegion, edgeVariant);
    headers.Location = validKvEntry.url;
    return new Response(null, { status: 302, headers });
  }

  const staticEntry = Object.prototype.hasOwnProperty.call(ROUTES, code) ? ROUTES[code] : null;

  // Fallback to Render for unknown codes or other merchant overrides (e.g. displate/cuelinks/extrape)
  if (!staticEntry || (requestedMerchant && requestedMerchant !== staticEntry.m)) {
    // Do NOT fire scheduleRenderPing when redirecting directly to RENDER_BASE (prevents double-counting)
    const headers = buildHeaders(kvError ? "fallback-kv-error" : "fallback", geoRegion, edgeVariant);
    headers.Location = RENDER_BASE + encodeURIComponent(code) + (reqUrl.search || "");
    return new Response(null, { status: 302, headers });
  }

  // Instant edge geo-routing strictly for confirmed US visitors (cf.country === "US") when no __geo: KV
  // override exists and caller did not request an explicit merchant (?m=amazon_in stays India).
  // India ASINs (e.g. DUDEME, PRINTNET, local keychains) 404 on amazon.com, so route US visitors to a
  // clean, tagged Amazon US search page with review-rank sorting instead of a blind /dp/<IN_ASIN>.
  const isGlobalGeo = geoRegion === "us" && Boolean(country) && !requestedMerchant && staticEntry.m === "amazon_in" && VALID_DP_CODE_RE.test(code);
  const targetMerchant = isGlobalGeo ? "amazon_us" : staticEntry.m;
  const usQuery = (staticEntry.q || "").trim() || "anime merch";
  const targetUrl = isGlobalGeo
    ? `https://www.amazon.com/s?k=${encodeURIComponent(usQuery)}&tag=animeasthet-20&s=review-rank`
    : staticEntry.url;
  const routeSrc = isGlobalGeo ? "static-geo-us-search" : "static";

  // Non-blocking analytics & Telegram click alert ping to Render (skip on HEAD to avoid duplicate counts)
  if (!isHead) {
    scheduleRenderPing(context, code, targetMerchant, src, country, isBot, visitorKey, edgeVariant);
    if (!isBot) {
      scheduleD1Event(context, {
        event_type: "redirect_click",
        path: reqPath,
        query: variantQuery,
        code,
        merchant: targetMerchant,
        src,
        country,
        visitor_key: visitorKey,
      });
    }
  }

  const headers = buildHeaders(routeSrc, geoRegion, edgeVariant);
  headers.Location = targetUrl;
  return new Response(null, { status: 302, headers });
}

export async function onRequestGet(context) {
  return handleRedirect(context, false);
}

export async function onRequestHead(context) {
  return handleRedirect(context, true);
}
