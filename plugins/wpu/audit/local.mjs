/**
 * Local SEO on the live site: are the location pages consistent with the business, marked up, linked and distinct?
 *
 *   node audit/local.mjs                 # every published URL from shots/url-inventory.json
 *   node audit/local.mjs /austin/ /dallas/   # specific ones
 *
 * READ ONLY. Writes shots/local.json.
 *
 * WHAT IS TRUE comes from the member, never from the page: site.json "local" (business_name, offices with address,
 * phone and cities) and, when it has been pulled, the client's Business Profile in local/gbp.json.
 *
 * A LOCATION PAGE is one whose URL, title or H1 names a city an office serves (local.offices[].cities), or a path
 * listed in local.location_pages.
 *
 * CHECKS
 *   site:  phone numbers that are not an office or Business Profile number; an areas hub page linking the location
 *          pages; location pages nothing links to; location pages that repeat each other (5-word phrase overlap,
 *          lib/similarity.mjs, city names blanked out first)
 *   page:  LocalBusiness markup with the right phone and address, geo, areaServed and opening hours; a click-to-call
 *          link; a map or directions link; enough text to say something local
 *
 * Findings are signals for the member, not ranking promises.
 */
import { readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { cfg as siteCfg, ROOT, launchBrowser } from "../lib/lib.mjs";
import { pairs, verdict, WARN, BLOCK } from "../lib/similarity.mjs";

mkdirSync(`${ROOT}/shots`, { recursive: true });

const cfg = siteCfg();
const base = cfg.baseUrl.replace(/\/$/, "");
const local = cfg.local || {};
const rel = (u) => u.replace(base, "") || "/";
/** "/austin" and "/austin/" are the same page; files ("/a.pdf") and query strings keep their form. */
const norm = (p) => { const q = String(p || "/").split(/[?#]/)[0] || "/"; return /\/$|\.[a-z0-9]{2,5}$/i.test(q) ? q : q + "/"; };
const rest = process.argv.slice(2);

let PAGES;
if (rest.length) {
  PAGES = rest.map((p) => ({ path: p, type: "" }));
  /* Only the named pages are loaded, so who links to them is unknown: the hub and orphan checks would be false. */
} else {
  const invFile = `${ROOT}/shots/url-inventory.json`;
  if (!existsSync(invFile)) {
    console.error("shots/url-inventory.json not found: run scripts/rinventory.ps1 first, or name the pages to check.");
    process.exit(2);
  }
  const inv = JSON.parse(readFileSync(invFile, "utf8"));
  PAGES = [{ path: "/", type: "page" }, ...Object.keys(inv.types).filter((t) => !t.startsWith("tax:"))
    .flatMap((t) => (inv.types[t] || []).map((r) => ({ path: rel(r.url), type: t })))]
    .filter((v, i, a) => a.findIndex((x) => x.path === v.path) === i);
}

/* ------------------------------------------------------------------ what is true ------------------------------- */
const digits = (p) => String(p || "").replace(/\D/g, "").slice(-10);
const ABBR = [
  [/\bstreet\b/g, "st"], [/\bavenue\b/g, "ave"], [/\broad\b/g, "rd"], [/\bboulevard\b/g, "blvd"], [/\bdrive\b/g, "dr"],
  [/\blane\b/g, "ln"], [/\bcourt\b/g, "ct"], [/\bplace\b/g, "pl"], [/\bhighway\b/g, "hwy"], [/\bparkway\b/g, "pkwy"],
  [/\bsuite\b/g, "ste"], [/#\s*/g, "ste "], [/\bunit\b/g, "ste"], [/\bnorth\b/g, "n"], [/\bsouth\b/g, "s"],
  [/\beast\b/g, "e"], [/\bwest\b/g, "w"], [/\bcircle\b/g, "cir"], [/\btrail\b/g, "trl"], [/\bfreeway\b/g, "fwy"],
  [/\bterrace\b/g, "ter"], [/\bexpressway\b/g, "expy"], [/\bsquare\b/g, "sq"], [/\bmount\b/g, "mt"], [/\bfloor\b/g, "fl"],
];
const normAddr = (a) => {
  let s = String(a || "").toLowerCase();
  for (const [re, to] of ABBR) s = s.replace(re, to);
  return s.replace(/[^a-z0-9 ]+/g, " ").replace(/\s+/g, " ").trim();
};
/** The street line ("123 main st ste 4"), the part that must match. */
const streetKey = (a) => normAddr(String(a || "").split(",")[0]);
const addrText = (a) => (typeof a === "string" ? a
  : a && typeof a === "object" ? [a.streetAddress, a.addressLocality, a.addressRegion, a.postalCode].filter(Boolean).join(", ") : "");

const offices = local.offices || [];
let gbp = null;
try {
  const g = JSON.parse(readFileSync(`${ROOT}/local/gbp.json`, "utf8"));
  gbp = Object.values(g.profiles || {}).find((p) => p.is_client) || null;
} catch { /* not pulled yet */ }

const knownPhones = new Set([...offices.map((o) => digits(o.phone)), digits(gbp?.phone)].filter((d) => d.length >= 7));
const knownStreets = [...offices.map((o) => streetKey(o.address)), streetKey(gbp?.address)].filter(Boolean);
const placeWords = [...new Set(offices.flatMap((o) => o.cities || []).flatMap((c) => String(c).split(",").slice(0, 2)).map((s) => s.trim()).filter(Boolean))];
const cityLabel = new Map(offices.flatMap((o) => o.cities || []).map((c) => String(c).split(",")[0].trim()).filter(Boolean).map((c) => [c.toLowerCase(), c]));
const cityNames = [...cityLabel.keys()];
/* When the member lists the location pages, that list is complete: nothing else is guessed. */
const listed = new Set((local.location_pages || []).map((p) => norm(rel(p))));
const businessWords = String(local.business_name || "").toLowerCase();
const nameKey = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "");

const F = [];
const add = (sev, area, path, msg) => F.push({ sev, area, path, msg });

/* ------------------------------------------------------------------ read the pages ----------------------------- */
const b = await launchBrowser();
const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 } });
const rows = [];

for (const { path, type } of PAGES) {
  const p = await ctx.newPage();
  let status = 0;
  try {
    const r = await p.goto(base + path + (path.includes("?") ? "&" : "?") + "nc=" + Date.now(), { waitUntil: "domcontentloaded", timeout: 90000 });
    status = r ? r.status() : 0;
  } catch {
    rows.push({ path, type, status: 0, err: "navigation failed" });
    await p.close();
    continue;
  }
  await p.waitForTimeout(700);

  const d = await p.evaluate((origin) => {
    const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
    const main = (document.querySelector("main, .elementor-location-single, .site-main, article") || document.body).cloneNode(true);
    main.querySelectorAll("header, footer, nav, aside, script, style, noscript").forEach((e) => e.remove());
    const text = clean(main.textContent);

    const ld = [];
    for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
      try {
        const j = JSON.parse(s.textContent || "{}");
        for (const n of j["@graph"] || (Array.isArray(j) ? j : [j])) ld.push(n);
      } catch { ld.push({ "@type": "INVALID JSON" }); }
    }
    /* Every node, nested ones too (a LocalBusiness is often a Service's "provider"). A business node = a LocalBusiness
       subtype by name, or any node with an address or phone whose type is not one of the non-business types. */
    const all = [];
    const walk = (n, depth) => {
      if (!n || typeof n !== "object" || depth > 6) return;
      if (Array.isArray(n)) { n.forEach((x) => walk(x, depth + 1)); return; }
      if (n["@type"]) all.push(n);
      for (const v of Object.values(n)) if (v && typeof v === "object") walk(v, depth + 1);
    };
    walk(ld, 0);
    const LB = /LocalBusiness|Business$|Store$|Restaurant|Contractor$|Plumber|Electrician|Dentist|Attorney|Agent$|Clinic|ProfessionalService|FinancialService|LegalService|AutoRepair|AutoBodyShop|AutoDealer|HairSalon|BeautySalon|NailSalon|DaySpa|HealthClub|Hotel|Motel|LodgingBusiness|VeterinaryCare|ChildCare|Locksmith|MovingCompany|Physician|Optician|Pharmacy|Notary|Accounting|Insurance|RealEstate|Office$|Center$|Shop$/i;
    const NOT = /^(WebSite|WebPage|AboutPage|ContactPage|CollectionPage|ItemPage|Person|Organization|Corporation|BreadcrumbList|ListItem|FAQPage|Question|Answer|ImageObject|VideoObject|Article|BlogPosting|NewsArticle|Product|Offer|AggregateOffer|Service|PostalAddress|GeoCoordinates|Place|City|State|Country|AdministrativeArea|OpeningHoursSpecification|Review|Rating|AggregateRating|ContactPoint|SearchAction|EntryPoint|SiteNavigationElement|WPHeader|WPFooter)$/;
    const types = (n) => [].concat(n["@type"] || []).map(String);
    const biz = all.filter((n) => types(n).some((t) => LB.test(t)) || ((n.address || n.telephone) && types(n).every((t) => !NOT.test(t))))
      .filter((n, i, a) => a.indexOf(n) === i)
      .sort((x, y) => (y.address ? 1 : 0) - (x.address ? 1 : 0))
      .map((n) => ({
        type: types(n).join(","), name: n.name || null, telephone: n.telephone || null,
        address: n.address || null, geo: !!(n.geo && (n.geo.latitude || n.geo.longitude)),
        areaServed: !!(n.areaServed && [].concat(n.areaServed).length),
        hours: !!(n.openingHoursSpecification || n.openingHours),
      }));

    const hrefs = [...document.querySelectorAll("a[href]")].map((a) => a.getAttribute("href"));
    const internal = [...new Set(hrefs.map((h) => { try { const u = new URL(h, location.href); return u.origin === origin ? u.pathname : null; } catch { return null; } }).filter(Boolean))];
    const MAP = /google\.[a-z.]+\/maps|maps\.google\.|maps\.app\.goo\.gl|goo\.gl\/maps|g\.page\/|bing\.com\/maps|maps\.apple\.com/i;
    const map = [...document.querySelectorAll("iframe[src]")].some((f) => MAP.test(f.getAttribute("src"))) || hrefs.some((h) => MAP.test(h || ""));

    return {
      title: document.title, h1: clean(document.querySelector("h1")?.textContent),
      text, words: text ? text.split(" ").length : 0,
      phones: [...document.querySelectorAll('a[href^="tel:"]')].map((a) => a.getAttribute("href").replace(/[^\d+]/g, "")).filter((n) => n.length >= 7),
      biz, invalid: ld.some((n) => n["@type"] === "INVALID JSON"), internal, map,
      robots: document.querySelector('meta[name="robots"]')?.getAttribute("content") || "",
    };
  }, new URL(base).origin);

  /* A location page names its city in the URL, or in the H1 once the business's own name is taken out ("Austin
     Roofing Pros" would otherwise make every page an Austin page). Blog posts are not location pages. */
  const h1 = businessWords ? String(d.h1 || "").toLowerCase().split(businessWords).join(" ") : String(d.h1 || "").toLowerCase();
  const hay = `${path} ${h1}`.toLowerCase().replace(/[-_/]+/g, " ");
  const city = cityNames.find((c) => new RegExp(`\\b${c.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`).test(hay)) || null;
  const isPost = type === "post" || /^post/.test(type);
  const location = listed.size ? listed.has(norm(path)) : (!!city && norm(path) !== "/" && !isPost);
  rows.push({ path: norm(path), type, status, ...d, internal: d.internal.map(norm), city: city ? cityLabel.get(city) : null, location });
  await p.close();
}
await ctx.close();
await b.close();

/* ------------------------------------------------------------------ findings ------------------------------------ */
const ok = rows.filter((r) => !r.err && r.status === 200 && !/noindex/i.test(r.robots || ""));
for (const r of rows) if (r.err || r.status !== 200) add("high", "status", r.path, `HTTP ${r.status || "error"}`);
const locs = ok.filter((r) => r.location);

if (!offices.length) add("med", "setup", "(site)", 'site.json has no "local": {"offices": [...]} - add each office (name, address, phone, cities) so pages can be checked against them');
if (!locs.length) add("low", "pages", "(site)", `no location pages found${cityNames.length ? ` for ${cityNames.slice(0, 5).join(", ")}` : ""} - list them in local.location_pages if their URLs do not name the city`);

/* Phone numbers: every tel: link should be an office or Business Profile number. */
const phoneSeen = {};
for (const r of ok) for (const n of new Set((r.phones || []).map(digits))) (phoneSeen[n] ||= []).push(r.path);
if (knownPhones.size) {
  for (const [n, paths] of Object.entries(phoneSeen)) {
    if (!knownPhones.has(n)) add("med", "nap", paths[0], `phone ${n} (on ${paths.length} page(s)) is not an office or Business Profile number`);
  }
}

/* Hub and orphans. */
const locPaths = new Set(locs.map((r) => r.path));
const wholeSite = !rest.length;
if (!wholeSite && locs.length) console.log("(named pages only: hub and orphan checks skipped - run without page names to check links)");
if (wholeSite && locs.length >= 3) {
  const hub = ok.find((r) => !r.location && r.internal.filter((u) => locPaths.has(u)).length >= Math.ceil(locs.length / 2));
  if (!hub) add("med", "links", "(site)", `${locs.length} location pages but no page links to at least half of them - add an areas hub page that links every location`);
}
for (const r of wholeSite ? locs : []) {
  const from = ok.filter((o) => o.path !== r.path && o.internal.includes(r.path));
  if (!from.length) add("med", "links", r.path, "no other checked page links here - link it from the areas hub and its service pages");
}

/* Per location page. */
for (const r of locs) {
  if (r.invalid) add("high", "schema", r.path, "structured data does not parse");
  const lb = r.biz[0];
  if (!lb) {
    add("med", "schema", r.path, "no LocalBusiness markup - add the serving office (name, address, phone, geo, opening hours, area served)");
  } else {
    if (knownPhones.size && lb.telephone && !knownPhones.has(digits(lb.telephone))) add("high", "nap", r.path, `markup phone ${lb.telephone} does not match an office or the Business Profile`);
    const a = addrText(lb.address);
    if (knownStreets.length && a && !knownStreets.some((k) => k && ` ${normAddr(a)} `.includes(` ${k} `))) add("med", "nap", r.path, `markup address "${a.slice(0, 60)}" does not match an office or the Business Profile`);
    if (local.business_name && lb.name && nameKey(lb.name) !== nameKey(local.business_name)) add("low", "nap", r.path, `markup name "${lb.name}" differs from "${local.business_name}"`);
    const missing = [!lb.geo && "geo", !lb.areaServed && "areaServed", !lb.hours && "opening hours", !lb.telephone && "telephone", !a && "address"].filter(Boolean);
    if (missing.length) add("low", "schema", r.path, `LocalBusiness markup has no ${missing.join(", ")}`);
  }
  if (!(r.phones || []).length) add("med", "conversion", r.path, "no click-to-call (tel:) link");
  if (!r.map) add("low", "conversion", r.path, "no map embed or directions link");
  if (r.words < 300) add("low", "content", r.path, `${r.words} words in the main content - too little to say anything specific about ${r.city || "this place"}`);
}

/* Location pages that repeat each other. */
const sim = pairs(locs.map((r) => ({ id: r.path, text: r.text })), { ignore: placeWords });
for (const s of sim) {
  const v = verdict(s.score);
  if (v === "block") add("high", "duplicate", s.a, `${Math.round(s.score * 100)}% the same 5-word phrases as ${s.b} (limit ${Math.round(BLOCK * 100)}%) - rewrite from local facts or merge the two`);
  else if (v === "warn") add("med", "duplicate", s.a, `${Math.round(s.score * 100)}% the same 5-word phrases as ${s.b} (warning at ${Math.round(WARN * 100)}%)`);
}

/* ------------------------------------------------------------------ report -------------------------------------- */
const order = { high: 0, med: 1, low: 2 };
F.sort((a, c) => order[a.sev] - order[c.sev] || a.area.localeCompare(c.area) || a.path.localeCompare(c.path));

console.log(`\n=== Local SEO findings: ${rows.length} URLs, ${locs.length} location page(s) ===`);
console.log(`Checked against: ${offices.length} office(s) in site.json${gbp ? ", the client's Business Profile (local/gbp.json)" : " (no Business Profile pulled yet - run dataforseo.py gbp)"}`);
if (locs.length) console.log(`Location pages: ${locs.map((r) => r.path).join(", ")}`);
if (sim.length) console.log(`Most alike: ${sim[0].a} and ${sim[0].b} at ${Math.round(sim[0].score * 100)}%`);
let last = "";
for (const f of F) {
  if (f.sev !== last) { console.log(`\n--- ${f.sev.toUpperCase()} ---`); last = f.sev; }
  console.log(`  [${f.area}] ${f.path.padEnd(40)} ${f.msg}`);
}
const counts = F.reduce((m, f) => ((m[f.sev] = (m[f.sev] || 0) + 1), m), {});
console.log(`\n${F.length} finding(s): ${counts.high || 0} high, ${counts.med || 0} medium, ${counts.low || 0} low`);

writeFileSync(`${ROOT}/shots/local.json`, JSON.stringify({
  site: { offices: offices.length, gbp: !!gbp, location_pages: [...locPaths], phones: phoneSeen },
  rows: rows.map(({ text, ...r }) => r), similarity: sim, findings: F,
}, null, 1));
console.log("shots/local.json written");
