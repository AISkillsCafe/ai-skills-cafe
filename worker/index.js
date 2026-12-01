/* AI Skills Café — Cloudflare Worker.
   Serves the static site in /site, plus two tiny endpoints:
     GET  /api/visitors  -> {"visitors": N}
     POST /api/visitors  -> adds one, then {"visitors": N}
          (optional body {"from": "reddit.com"}: the website the visitor came from, also tallied)
     GET  /api/sources   -> {"since": date, "total": {site: n}, "days": {date: {site: n}}}
   The browser only POSTs the first time it opens the café (it remembers that itself).
   Nothing about the visitor is stored: no IP, no cookie, no page address,
   just "one more" and, if known, the name of the website they came from. */
import { DurableObject } from "cloudflare:workers";

const KEEP_DAYS = 90;      // daily tallies older than this are dropped
const MAX_SITES = 150;     // after this many different websites, new ones are counted as "other"

/* Turn whatever the browser sent into a short, tidy website name, grouping the obvious families. */
function tidySite(raw) {
  let h = String(raw || "").toLowerCase().trim();
  if (!h || h === "direct") return "direct";
  if (!/^[a-z0-9.-]{1,80}$/.test(h)) return "other";
  h = h.replace(/^(www|m|old|new|out|np|l|lm)\./, "");
  if (/(^|\.)reddit\.com$|^redd\.it$|^com\.reddit\./.test(h)) return "reddit.com";   // com.reddit.frontpage = the Reddit Android app
  if (/(^|\.)google\.[a-z.]+$/.test(h)) return "google";
  if (/(^|\.)bing\.com$/.test(h)) return "bing.com";
  if (/(^|\.)duckduckgo\.com$/.test(h)) return "duckduckgo.com";
  if (/(^|\.)yahoo\.[a-z.]+$/.test(h)) return "yahoo";
  if (h === "t.co" || h === "twitter.com" || h === "x.com") return "x.com";
  if (/(^|\.)facebook\.com$/.test(h)) return "facebook.com";
  if (/(^|\.)linkedin\.com$|^lnkd\.in$/.test(h)) return "linkedin.com";
  if (/(^|\.)github\.com$/.test(h)) return "github.com";
  if (/(^|\.)aiskillscafe\.com$/.test(h)) return "direct";
  return h;
}

export class Counter extends DurableObject {
  async count(add, from) {
    let n = (await this.ctx.storage.get("visitors")) || 0;
    if (add) {
      n += 1;
      await this.ctx.storage.put("visitors", n);
      try { await this.tally(from); } catch (e) {}   // the count must never fail because of the tally
    }
    return n;
  }

  async tally(from) {
    const today = new Date().toISOString().slice(0, 10);
    const s = (await this.ctx.storage.get("sources")) || { since: today, total: {}, days: {} };
    let site = tidySite(from);
    if (!(site in s.total) && Object.keys(s.total).length >= MAX_SITES) site = "other";
    s.total[site] = (s.total[site] || 0) + 1;
    const day = s.days[today] || (s.days[today] = {});
    day[site] = (day[site] || 0) + 1;
    const cutoff = new Date(Date.now() - KEEP_DAYS * 864e5).toISOString().slice(0, 10);
    for (const d of Object.keys(s.days)) if (d < cutoff) delete s.days[d];
    await this.ctx.storage.put("sources", s);
  }

  async sources() {
    return (await this.ctx.storage.get("sources")) || { since: null, total: {}, days: {} };
  }
}

const NO_STORE = { headers: { "cache-control": "no-store" } };

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/api/visitors" || url.pathname === "/api/sources") {
      try {
        const counter = env.COUNTER.get(env.COUNTER.idFromName("site"));
        if (url.pathname === "/api/sources") {
          if (request.method !== "GET") return new Response("Method not allowed", { status: 405 });
          try { return Response.json(await counter.sources(), NO_STORE); }
          catch (e) { return Response.json({ error: "unavailable", reason: String((e && e.message) || e).slice(0, 200) }, { status: 503, ...NO_STORE }); }
        }
        if (request.method !== "GET" && request.method !== "POST") return new Response("Method not allowed", { status: 405 });
        let from = "";
        if (request.method === "POST") {
          try { from = (JSON.parse((await request.text()).slice(0, 200)) || {}).from || ""; } catch (e) {}
        }
        const visitors = await counter.count(request.method === "POST", from);
        return Response.json({ visitors }, NO_STORE);
      } catch (e) {
        return Response.json({ error: "unavailable" }, { status: 503, ...NO_STORE });
      }
    }
    return env.ASSETS.fetch(request);
  },
};
