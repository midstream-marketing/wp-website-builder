/**
 * AEO / GEO readiness: how well AI answer engines (ChatGPT search, Perplexity, Claude, Google's AI Overviews and AI
 * Mode) can read, trust and quote the site.
 *
 *   node audit/aeo.mjs              # every published URL from shots/url-inventory.json, plus the site-wide checks
 *   node audit/aeo.mjs / /faq/      # specific ones
 *
 * READ ONLY. Writes shots/aeo.json.
 *
 * SITE-WIDE: /llms.txt (served? plain text? a "# Title" line, links on this site), robots.txt rules for the AI
 * crawlers (the ones that answer questions vs the ones that only collect training data), and the business's phone
 * numbers across pages (one business, one number - mixed numbers make AIs unsure which is right).
 *
 * PER PAGE, against the RENDERED page (what a crawler gets, not the stored post):
 *   - answer-first: the first paragraph after the H1, and after every question heading, answers in at most
 *     ~60 words. Engines lift a short, self-contained answer; a long wind-up is skipped.
 *   - question headings ("How much does ...?") and whether they carry FAQPage markup that matches them
 *   - structured data an engine trusts: Organization / LocalBusiness with sameAs (the business's profiles),
 *     Article with an author and dates on posts
 *   - lists and tables (easy to extract), a visible "updated" date on posts
 *
 * These are signals, not guarantees: no tool can promise that an AI will cite a page. Findings say what to fix;
 * the /wpu:aeo skill says how.
 */
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { cfg as siteCfg, ROOT, launchBrowser } from "../lib/lib.mjs";
mkdirSync(`${ROOT}/shots`, { recursive: true });

const cfg = siteCfg();
const base = cfg.baseUrl.replace(/\/$/, "");
const inv = JSON.parse(readFileSync(`${ROOT}/shots/` + "url-inventory.json", "utf8"));
const rel = (u) => u.replace(base, "") || "/";
const pick = (t) => (inv.types[t] || []).map((r) => ({ path: rel(r.url), type: t }));
const rest = process.argv.slice(2);
const PAGES = rest.length
  ? rest.map((p) => ({ path: p, type: "" }))
  : [{ path: "/", type: "page" }, ...Object.keys(inv.types).filter((t) => !t.startsWith("tax:")).flatMap(pick)]
      .filter((v, i, a) => a.findIndex((x) => x.path === v.path) === i);

/* The AI crawlers, as wpu-aeo.php knows them: "answers" fetch pages to answer or cite now; "training" only collect. */
const BOTS = {
  "OAI-SearchBot": "answers", "ChatGPT-User": "answers", "Claude-SearchBot": "answers", "Claude-User": "answers",
  "PerplexityBot": "answers", "Perplexity-User": "answers", "GPTBot": "training", "ClaudeBot": "training",
  "Google-Extended": "training", "Applebot-Extended": "training", "CCBot": "training", "Bytespider": "training",
  "meta-externalagent": "training",
};
const ANSWER_WORDS = 60;

const F = [];
const add = (sev, area, path, msg) => F.push({ sev, area, path, msg });

/* ------------------------------------------------------------------ site-wide: llms.txt, robots.txt ----------- */
async function fetchText(path) {
  try {
    const r = await fetch(base + path + "?nc=" + Date.now(), { redirect: "follow", headers: { "User-Agent": "Mozilla/5.0 (WP Ultimate Build aeo audit)" } });
    return { status: r.status, type: r.headers.get("content-type") || "", body: await r.text() };
  } catch (e) {
    return { status: 0, type: "", body: "", err: String(e.message || e) };
  }
}

const llms = await fetchText("/llms.txt");
const site = { llms: { status: llms.status, type: llms.type, bytes: llms.body.length }, robots: {}, phones: {} };
if (llms.status !== 200) {
  add("med", "llms.txt", "/llms.txt", `not served (HTTP ${llms.status || "error"}): a short plain-text guide to the site for AI tools. Draft one with tools/seo/llms_txt.py`);
} else if (!/text\/plain|text\/markdown/i.test(llms.type) || /<html[\s>]/i.test(llms.body)) {
  add("high", "llms.txt", "/llms.txt", `answers ${llms.type || "no type"} - a theme or plugin is serving an HTML page there, not the file`);
} else {
  const lines = llms.body.split(/\r?\n/);
  const links = [...llms.body.matchAll(/\]\((https?:\/\/[^)\s]+)\)/g)].map((m) => m[1]);
  const host = new URL(base).host;
  site.llms.links = links.length;
  if (!/^#\s+\S/.test(lines.find((l) => l.trim()) || "")) add("low", "llms.txt", "/llms.txt", 'does not start with a "# Business name" line (the llms.txt format)');
  if (!links.length) add("low", "llms.txt", "/llms.txt", "lists no pages - add the key pages as [Title](https://...) links");
  const offsite = links.filter((u) => new URL(u).host !== host);
  if (offsite.length) add("low", "llms.txt", "/llms.txt", `${offsite.length} link(s) to other sites: ${offsite.slice(0, 3).join(", ")}`);
}

const robots = await fetchText("/robots.txt");
if (robots.status === 200) {
  /* Groups: consecutive User-agent lines share the rules that follow. A bot named in no group follows "*". */
  const groups = [];
  let cur = null;
  for (const raw of robots.body.split(/\r?\n/)) {
    const line = raw.replace(/#.*/, "").trim();
    const m = line.match(/^([A-Za-z-]+)\s*:\s*(.*)$/);
    if (!m) continue;
    const key = m[1].toLowerCase(), val = m[2].trim();
    if (key === "user-agent") {
      if (!cur || cur.rules.length) groups.push((cur = { agents: [], rules: [] }));
      cur.agents.push(val.toLowerCase());
    } else if (cur && (key === "disallow" || key === "allow")) cur.rules.push({ key, val });
  }
  const blocksAll = (g) => g && g.rules.some((r) => r.key === "disallow" && r.val === "/") && !g.rules.some((r) => r.key === "allow" && r.val === "/");
  const star = groups.find((g) => g.agents.includes("*"));
  for (const [bot, kind] of Object.entries(BOTS)) {
    const own = groups.find((g) => g.agents.includes(bot.toLowerCase()));
    const blocked = own ? blocksAll(own) : blocksAll(star);
    site.robots[bot] = { kind, blocked, rule: own ? "own group" : "follows *" };
  }
  const hidden = Object.entries(site.robots).filter(([, v]) => v.kind === "answers" && v.blocked).map(([b]) => b);
  if (blocksAll(star)) add("high", "robots", "/robots.txt", "Disallow: / for every crawler - the site is hidden from search and AI answers (expected only before launch)");
  else if (hidden.length) add("high", "robots", "/robots.txt", `blocks crawlers that answer questions (${hidden.join(", ")}): the site cannot be cited by those AIs`);
} else {
  add("low", "robots", "/robots.txt", `no robots.txt (HTTP ${robots.status || "error"})`);
}

/* ------------------------------------------------------------------ per page ----------------------------------- */
const b = await launchBrowser();
const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 } });
const rows = [];

for (const { path, type } of PAGES) {
  const p = await ctx.newPage();
  let status = 0;
  try {
    const r = await p.goto(base + path + "?nc=" + Date.now(), { waitUntil: "domcontentloaded", timeout: 90000 });
    status = r ? r.status() : 0;
  } catch {
    rows.push({ path, status: 0, err: "navigation failed" });
    await p.close();
    continue;
  }
  await p.waitForTimeout(900);
  await p.evaluate(async () => {
    for (let y = 0; y < document.body.scrollHeight; y += 700) { window.scrollTo(0, y); await new Promise((r) => setTimeout(r, 30)); }
    window.scrollTo(0, 0);
  });

  const d = await p.evaluate((ANSWER_WORDS) => {
    const txt = (e) => (e ? (e.textContent || "").replace(/\s+/g, " ").trim() : "");
    const words = (s) => (s ? s.split(" ").filter(Boolean).length : 0);
    const shown = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    const main = document.querySelector("main, .elementor-location-single, .site-main, article") || document.body;
    const inMain = (e) => main.contains(e) && !e.closest("header, footer, nav, aside");

    /* The first block of text after a heading, in document order (works across builder wrappers). */
    const answerAfter = (h) => {
      const all = [...main.querySelectorAll("h1,h2,h3,h4,h5,h6,p,li,dd,td")].filter((e) => shown(e) && inMain(e));
      const i = all.indexOf(h);
      for (const e of all.slice(i + 1)) {
        if (/^H[1-6]$/.test(e.tagName)) return "";
        const t = txt(e);
        if (t) return t;
      }
      return "";
    };
    const QUESTION = /\?\s*$|^(who|what|when|where|why|how|which|can|do|does|is|are|should|will)\b/i;
    const h1 = [...document.querySelectorAll("h1")].filter(shown)[0];
    const intro = h1 ? answerAfter(h1) : "";
    const qs = [...main.querySelectorAll("h2,h3,h4")].filter((h) => shown(h) && inMain(h) && QUESTION.test(txt(h)))
      .map((h) => ({ q: txt(h), a: answerAfter(h) }));

    /* Accordions and toggles (Elementor, Gutenberg details) are questions too, even when their headings are not h2-h4. */
    const toggles = [...main.querySelectorAll(".elementor-tab-title, .e-n-accordion-item-title-text, details > summary, .wp-block-details summary")]
      .map(txt).filter((t) => QUESTION.test(t));

    const ld = [];
    for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
      try {
        const j = JSON.parse(s.textContent || "{}");
        const g = j["@graph"] || (Array.isArray(j) ? j : [j]);
        for (const n of g) ld.push(n);
      } catch { ld.push({ "@type": "INVALID JSON" }); }
    }
    const types = ld.flatMap((n) => [].concat(n["@type"] || []));
    const org = ld.find((n) => [].concat(n["@type"] || []).some((t) => /Organization|LocalBusiness|Store|Restaurant|Service$|Contractor|Plumber|Electrician|Dentist|Attorney|Agent|Clinic/i.test(String(t))));
    const article = ld.find((n) => [].concat(n["@type"] || []).some((t) => /Article|BlogPosting|NewsArticle/.test(String(t))));
    const faq = ld.find((n) => [].concat(n["@type"] || []).includes("FAQPage"));
    const faqQs = faq ? [].concat(faq.mainEntity || []).map((q) => String(q.name || "").trim()).filter(Boolean) : [];

    return {
      intro, introWords: words(intro),
      questions: qs.map((x) => ({ q: x.q, words: words(x.a) })),
      toggles: toggles.length,
      types, invalid: types.includes("INVALID JSON"),
      orgSameAs: org ? [].concat(org.sameAs || []).length : null,
      hasOrg: !!org,
      article: article ? { author: !!(article.author && (article.author.name || article.author[0])), published: !!article.datePublished, modified: !!article.dateModified } : null,
      faqQs,
      lists: [...main.querySelectorAll("ul,ol")].filter((e) => shown(e) && inMain(e) && e.querySelectorAll("li").length >= 3).length,
      tables: [...main.querySelectorAll("table")].filter(shown).length,
      visibleDate: !!document.querySelector("time[datetime], .posted-on, .entry-date, .elementor-post-info__item--type-date"),
      phones: [...document.querySelectorAll('a[href^="tel:"]')].map((a) => a.getAttribute("href").replace(/[^\d+]/g, "")).filter((n) => n.length >= 7),
      robots: document.querySelector('meta[name="robots"]')?.getAttribute("content") || "",
    };
  }, ANSWER_WORDS);

  rows.push({ path, type, status, ...d });
  await p.close();
}
await ctx.close();
await b.close();

/* ------------------------------------------------------------------ findings ------------------------------------ */
const isPost = (r) => r.type === "post" || !!r.article;
for (const r of rows) {
  if (r.err || r.status !== 200) { add("high", "status", r.path, `HTTP ${r.status || "error"}`); continue; }
  if (/noindex/i.test(r.robots)) continue; // reported by seo.mjs; nothing to optimise on a page kept out of search

  if (!r.intro) add("med", "answer-first", r.path, "no text right after the H1 - open with one or two sentences that say what the page offers and for whom");
  else if (r.introWords > ANSWER_WORDS * 1.5) add("low", "answer-first", r.path, `the opening paragraph is ${r.introWords} words - lead with a short direct summary (about ${ANSWER_WORDS} words or fewer)`);

  const longAnswers = r.questions.filter((x) => !x.words || x.words > ANSWER_WORDS * 1.5);
  if (longAnswers.length) add("med", "answer-first", r.path, `${longAnswers.length} question heading(s) not answered in the first sentences: "${longAnswers[0].q.slice(0, 50)}"${longAnswers[0].words ? ` (${longAnswers[0].words} words before a break)` : " (no text under it)"}`);

  const questionCount = r.questions.length + r.toggles;
  if (questionCount >= 2 && !r.faqQs.length) add("med", "schema", r.path, `${questionCount} questions on the page but no FAQPage markup (add it with rseo push - schema - unless the SEO plugin's FAQ block already does)`);
  if (r.faqQs.length) {
    const onPage = new Set(r.questions.map((x) => x.q.toLowerCase()));
    const missing = r.faqQs.filter((q) => !onPage.has(q.toLowerCase()));
    if (missing.length && missing.length === r.faqQs.length && !r.toggles) add("high", "schema", r.path, `FAQPage markup asks questions the page does not show ("${missing[0].slice(0, 50)}") - markup must match visible text`);
  }
  if (r.invalid) add("high", "schema", r.path, "structured data does not parse");

  if (r.path === "/") {
    if (!r.hasOrg) add("med", "entity", r.path, "no Organization / LocalBusiness markup on the home page - AIs use it to know who the business is");
    else if (!r.orgSameAs) add("med", "entity", r.path, "the business markup has no sameAs (its Google Business Profile, Facebook, LinkedIn, directories) - the links that confirm it is the same business everywhere");
  }
  if (isPost(r)) {
    if (!r.article) add("med", "schema", r.path, "a post without Article markup");
    else {
      if (!r.article.author) add("med", "trust", r.path, "Article markup has no author - name a real person (who wrote it, why they know)");
      if (!r.article.modified) add("low", "trust", r.path, "Article markup has no dateModified - engines prefer content that shows it is current");
    }
    if (!r.visibleDate) add("low", "trust", r.path, "no visible published/updated date");
  }
  if (!r.lists && !r.tables && !isPost(r) && r.questions.length === 0 && r.path !== "/") {
    add("low", "structure", r.path, "no lists, tables or question headings - break facts (services, prices, steps, areas) into lists engines can lift");
  }
}

/* One business, one phone number. */
const phoneCounts = {};
for (const r of rows) for (const n of new Set(r.phones || [])) phoneCounts[n] = (phoneCounts[n] || 0) + 1;
site.phones = phoneCounts;
const numbers = Object.keys(phoneCounts);
if (numbers.length > 1) add("med", "entity", "(site)", `${numbers.length} different phone numbers in tel: links (${numbers.slice(0, 4).join(", ")}) - check they are all meant to be there; mixed details make AIs unsure`);

/* ------------------------------------------------------------------ report -------------------------------------- */
const order = { high: 0, med: 1, low: 2 };
F.sort((a, b2) => order[a.sev] - order[b2.sev] || a.area.localeCompare(b2.area) || a.path.localeCompare(b2.path));

console.log(`\n=== AEO / GEO findings across ${rows.length} URLs ===`);
console.log(`llms.txt: ${site.llms.status === 200 ? `served (${site.llms.bytes} bytes, ${site.llms.links ?? 0} links)` : "not served"}`);
const robotsLine = Object.entries(site.robots).filter(([, v]) => v.blocked).map(([k]) => k);
console.log(`AI crawlers blocked in robots.txt: ${robotsLine.length ? robotsLine.join(", ") : "none"}`);
let last = "";
for (const f of F) {
  if (f.sev !== last) { console.log(`\n--- ${f.sev.toUpperCase()} ---`); last = f.sev; }
  console.log(`  [${f.area}] ${f.path.padEnd(44)} ${f.msg}`);
}
const counts = F.reduce((m, f) => ((m[f.sev] = (m[f.sev] || 0) + 1), m), {});
console.log(`\n${F.length} finding(s): ${counts.high || 0} high, ${counts.med || 0} medium, ${counts.low || 0} low`);
console.log("Signals, not guarantees: no change makes an AI certain to cite a page.");

writeFileSync(`${ROOT}/shots/` + "aeo.json", JSON.stringify({ site, rows, findings: F }, null, 1));
console.log("shots/aeo.json written");
