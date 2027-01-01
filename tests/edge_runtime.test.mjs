// Node 20 built-in runtime tests for Cloudflare Pages Functions (zero npm deps)
import assert from "node:assert/strict";
import {
  BOT_UA_RE,
  formatVariantQuery,
  pickEdgeVariant,
  resolveGeoRegion,
  validateRedirectUrl,
} from "../functions/_shared/edge_utils.js";
import { onRequestGet as ogGet } from "../functions/api/og.js";
import { onRequestPost as eventPost } from "../functions/api/event.js";
import { onRequestGet as redirectGet } from "../functions/r/[code].js";

function makeContext(url, opts = {}) {
  const req = new Request(url, {
    method: opts.method || "GET",
    headers: opts.headers || {},
    body: opts.body,
  });
  Object.defineProperty(req, "cf", { value: opts.cf || { country: "IN" } });
  const waits = [];
  return {
    request: req,
    params: opts.params || {},
    env: opts.env || {},
    waitUntil(p) {
      waits.push(p);
    },
    _waits: waits,
  };
}

// 1. edge_utils helpers
assert.equal(resolveGeoRegion("IN"), "in");
assert.equal(resolveGeoRegion("us"), "us");
assert.equal(resolveGeoRegion("DE"), "intl");
assert.equal(resolveGeoRegion(""), "intl");

const v1 = pickEdgeVariant("dp_B0G3PDDZ7P", "abc123", ["a", "b"]);
const v2 = pickEdgeVariant("dp_B0G3PDDZ7P", "abc123", ["a", "b"]);
assert.equal(v1, v2);
assert.ok(v1 === "a" || v1 === "b");

assert.equal(formatVariantQuery("", "a"), "?v=a");
assert.equal(formatVariantQuery("?src=pin", "b"), "?src=pin&v=b");
assert.equal(formatVariantQuery("?src=pin&v=a", "b"), "?src=pin&v=a");

assert.equal(validateRedirectUrl("https://www.amazon.in/dp/B0G3PDDZ7P?tag=animeasthet06-21"), "https://www.amazon.in/dp/B0G3PDDZ7P?tag=animeasthet06-21");
assert.equal(validateRedirectUrl("https://evil.example.com/phish"), null);
assert.equal(validateRedirectUrl("http://www.amazon.in/dp/B0G3PDDZ7P"), null);

assert.equal(BOT_UA_RE.test("curl/8.5.0"), true);
assert.equal(BOT_UA_RE.test("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"), false);

// 2. /api/og XSS escaping, strict price validation, SVG CSP header
const ogRes = await ogGet(
  makeContext("https://animanoizing.pages.dev/api/og?title=%3Cscript%3Ealert(1)%3C/script%3E&price=notnum")
);
assert.equal(ogRes.status, 200);
assert.equal(ogRes.headers.get("Content-Security-Policy"), "default-src 'none'; sandbox");
assert.match(ogRes.headers.get("Content-Type") || "", /image\/svg\+xml/);
const ogBody = await ogRes.text();
assert.ok(!ogBody.includes("<script>"), "og.js must XML-escape <script>");
assert.ok(ogBody.includes("&lt;script&gt;"), "og.js must emit escaped tag");
assert.ok(ogBody.includes("VIEW LIVE DEALS"), "og.js must omit invalid price");

// 3. /api/event streaming 413 guard (no Content-Length header)
const bigChunk = new TextEncoder().encode("x".repeat(5000));
const bigStream = new ReadableStream({
  start(controller) {
    controller.enqueue(bigChunk);
    controller.close();
  },
});
const evReq = new Request("https://animanoizing.pages.dev/api/event", {
  method: "POST",
  headers: { "User-Agent": "Mozilla/5.0" },
  body: bigStream,
  duplex: "half",
});
const evRes = await eventPost({ request: evReq, env: {}, waitUntil() {} });
assert.equal(evRes.status, 413);

// 4. /r/[code] __geo:us:<code> KV hit + headers + no double ping on Render fallback
const fakeKv = {
  async get(k) {
    if (k === "__geo:us:dp_B0G3PDDZ7P") {
      return JSON.stringify({ url: "https://www.amazon.com/dp/B0G3PDDZ7P?tag=animeasthet-20", m: "amazon_us" });
    }
    return null;
  },
};
const rUs = await redirectGet(
  makeContext("https://animanoizing.pages.dev/r/dp_B0G3PDDZ7P", {
    params: { code: "dp_B0G3PDDZ7P" },
    cf: { country: "US" },
    headers: { "User-Agent": "" }, // empty UA => bot => skips outbound fetch
    env: { DEAL_ROUTES: fakeKv },
  })
);
assert.equal(rUs.status, 302);
assert.equal(rUs.headers.get("X-Route-Source"), "kv-geo");
assert.equal(rUs.headers.get("X-Geo-Region"), "us");
assert.ok(["a", "b"].includes(rUs.headers.get("X-Edge-Variant") || ""));
assert.equal(rUs.headers.get("Location"), "https://www.amazon.com/dp/B0G3PDDZ7P?tag=animeasthet-20");

const rMiss = await redirectGet(
  makeContext("https://animanoizing.pages.dev/r/dp_ZZZZZZZZZZ", {
    params: { code: "dp_ZZZZZZZZZZ" },
    cf: { country: "IN" },
    headers: { "User-Agent": "Mozilla/5.0" },
    env: {},
  })
);
assert.equal(rMiss.status, 302);
assert.equal(rMiss.headers.get("X-Route-Source"), "fallback");
assert.equal(rMiss.headers.get("X-Geo-Region"), "in");

console.log("edge_runtime.test.mjs: ALL PASS");
