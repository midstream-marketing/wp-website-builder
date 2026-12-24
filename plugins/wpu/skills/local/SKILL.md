---
name: local
description: Local SEO for a business that serves customers in a place - where it shows in Google Maps and the local 3-pack (per city and as a geo-grid around each office), its Google Business Profile and reviews against map competitors, a check of the site's location pages (business details, LocalBusiness markup, links, near-duplicate city pages), and building new location pages from the client's own list of services and cities, written from confirmed local facts and created as drafts. Use for local SEO, Google Maps, map pack, "near me", Business Profile, reviews, location pages or service-area pages.
argument-hint: "[keywords | offices or cities to focus on]"
---

# Local SEO: where the business shows up near its customers

Load `core` and `seo`; read "Location pages are the standing trap" in
`${CLAUDE_PLUGIN_ROOT}/knowledge/handbook/02-COPY-AND-SEO.md`. Input: `$ARGUMENTS`. Files land in `sites/<slug>/local/`.

Steps 1-5 are the **local audit: they change nothing on the site.** Step 6 builds location pages, as drafts, only
after the member approves. Citations and a monthly report (phase 3) come later. Nobody can promise a map position: say "visibility" and "tracking",
never "we will get you into the 3-pack". DataForSEO costs money: say the cost before every pull.

## 1. What is true about the business (from the member, never guessed)

`site.json` needs a `"local"` block (the template has one):

- `business_name`, and each **office**: name, exact address and phone as on the Google Business Profile, `lat`/`lng`
  of the office, and `cities` it serves as DataForSEO location names
  (`python "${CLAUDE_PLUGIN_ROOT}/tools/seo/dataforseo.py" locations "Round Rock"` finds the exact names).
- `keywords`: 5-10 local money searches the client confirms ("roof repair", "emergency roofer") - without the city;
  the tools add the place.
- `location_pages`: only if the location pages' URLs do not name their city.

The **client decides which cities matter.** Their list is final; DataForSEO only measures it.

Then find the client's Google id (cid). It is how every tool recognises the client among similar names:

```
python "${CLAUDE_PLUGIN_ROOT}/tools/seo/dataforseo.py" gbp "<business name>"        # ~$0.006
```

Check the title, address and website it found with the member, then set `"cid"` in `site.json`. Never guess a cid.

## 2. Pull the local data (say the cost first)

```
python "${CLAUDE_PLUGIN_ROOT}/tools/seo/dataforseo.py" maps                 # Maps position per keyword per city  ~$0.002 each
python "${CLAUDE_PLUGIN_ROOT}/tools/seo/dataforseo.py" localpack            # local 3-pack on Google search      ~$0.004 each
python "${CLAUDE_PLUGIN_ROOT}/tools/seo/local_grid.py" points               # preview the grid - free
python "${CLAUDE_PLUGIN_ROOT}/tools/seo/dataforseo.py" grid                 # geo-grid: offices x keywords x points, ~$0.002 each
python "${CLAUDE_PLUGIN_ROOT}/tools/seo/local_grid.py" render               # local/grid.html - free
python "${CLAUDE_PLUGIN_ROOT}/tools/seo/dataforseo.py" gbp cid:<client> cid:<rival1> cid:<rival2> cid:<rival3>
python "${CLAUDE_PLUGIN_ROOT}/tools/seo/dataforseo.py" reviews cid:<client> cid:<rival1> cid:<rival2> cid:<rival3> --limit 100
```

- Keywords and cities default to `site.json`; pass keywords or `--loc "<city>"` to narrow a run.
- `grid` works out its full cost and **refuses before any call** if it is over `--budget` (default $2). A 5 x 5 grid
  for 5 keywords is 125 searches, about $0.25 per office. A bigger grid or more keywords: ask the member first.
- Competitors = the businesses that hold the map spots in `local/maps.json` and `local/localpack.json` (their cids
  are there). Pick the 3 that appear most often.
- `maps` reads the top 100 map results (`--maps-depth`, 10-100; the price is per 100, so 100 costs no more than 20).
- `reviews` is a queued task at DataForSEO: it waits up to 90 seconds (`--wait`), then leaves the rest in
  `local/reviews-pending.json`. Run `dataforseo.py reviews --collect` a few minutes later to fetch them without paying
  again (re-running the same `reviews` command also picks up the pending tasks instead of paying twice). A task
  DataForSEO rejects is dropped from the list and reported; the others carry on.
- Reviews per month is worked out from the reviews read. When `--limit` cut the list short (`pace_truncated`), the pace
  covers only the newest reviews - say so next to the number.
- Results are cached for 7 days: re-running inside a week is free.

## 3. Check the location pages on the live site

```
powershell -File "${CLAUDE_PLUGIN_ROOT}/scripts/rinventory.ps1"
node "${CLAUDE_PLUGIN_ROOT}/audit/local.mjs"               # or name pages: node audit/local.mjs /austin/ /round-rock/
```

It checks the rendered pages against `site.json` and the client's Business Profile (`local/gbp.json`): phone numbers
that are not the business's, LocalBusiness markup (phone, address, geo, area served, hours), a click-to-call link, a
map or directions link, an areas hub page linking every location page, orphan location pages, thin pages, and
**location pages that repeat each other** (5-word phrase overlap with the city names blanked out: warning at 15%,
blocked at 25% - limits still being tuned on real sites). Writes `shots/local.json`.

## 4. Write the audit before anything else

Write `local/audit.md` for the member - short, in this order, every number from the files above:

1. **Visibility:** per keyword and city, Maps position and whether the client is in the 3-pack; the grid summary per
   office (found at x of y points, share in the top 3, average position) with `local/grid.html` attached.
2. **Against competitors:** a table of the client and the 3 rivals - category, rating, review count, reviews per
   month lately, reply rate, photos, claimed. Gaps that stand out (e.g. a rival with 3x the review pace).
3. **Business Profile:** primary and extra categories, hours, phone and website - and anything that differs from
   the site or from `site.json`.
4. **Location pages:** the `audit/local.mjs` findings, high first.
5. **What to do next,** in order of likely impact, labelled as recommendations. Typical: fix mismatched business
   details first, ask happy customers for reviews and reply to every review, add missing categories, give each
   location page real local content or merge it, add the hub page and LocalBusiness markup.

Observations, estimates and recommendations are labelled as such. **No ranking promises.** Report the DataForSEO
spend (each command prints it).

## 5. Keep it comparable

Save the keywords, cities, grid settings and competitor cids in `site.json` / `SITE-NOTES.md`. Re-run the same set
next month - the same points and the same rivals are what make two months comparable.

Changes to existing pages (markup, links, fields) go through `seo` (`rseo.ps1 push` - dry run, apply, rollback) and
`visual-change`; the member approves every live write. Business Profile changes are made by the client in Google -
this toolkit does not edit the profile.

## 6. Build location pages

Only pages worth having, each written from facts that are true of that place, as **drafts**. Ten pages per run at
most. Files: `local/plan.json`, `local/facts.json`, `local/pages/<slug>/`, `local/build/<run>/`.

**a. The page list - ask the member which way:**

- **Client list (default).** The client's own services and cities, as a CSV (`service,city` and optionally
  `office,slug,service_url,focus_keyword`):
  `python "${CLAUDE_PLUGIN_ROOT}/tools/seo/local_pages.py" init <list.csv>`. Every page they ask for is built. The
  `local-strategist` agent may add data as notes and recommend merging a thin city, but only the client can agree to
  that (`"client_agreed": true`, set by the member).
- **Data-led.** No list: the `local-strategist` agent proposes build / merge / skip per city from search volume, the
  Maps results above and the cities each office serves.

Either way the member reads `local/plan.json` and changes what they want. When they say yes, record it:
`python "${CLAUDE_PLUGIN_ROOT}/tools/seo/local_pages.py" approve` - only on the member's word, never on your own.
Nothing is written before that, and any later change to the pages needs a new approval (the plan's fingerprint is
kept). `init` keeps the client's list in `local/client-list.json`: a page they asked for cannot quietly disappear.

Set the areas page in `"hub"`: our own new page (`"id": null`), or the client's existing one (`"id": <page id>` and
its real `"slug"` - it must be a top-level page; `rlocal.ps1` checks it, and we never change it: the links and the
merged cities' sections to add are listed for the member). `"parent_hub": true` puts the pages under it
(`/areas-we-serve/roof-repair-round-rock/`).

**b. Local facts.** For each city, the facts only true there: jobs done, typical buildings, local rules or permits,
neighbourhoods served, travel time from the office. From the client (a short questionnaire is fine) or from public
sources you link. Each goes in `local/facts.json` with an `id`, its `source`, and `"confirmed": true` only once the
member or client has confirmed it. **A city needs 3 confirmed facts before its page is written.** Without them, ask
for more, or recommend merging it into the areas page - the client decides.

**c. Write, gate, check - for each page:**

1. `local-writer` agent writes `local/pages/<slug>/page.json` (and `pages/_hub/page.json`: the areas page intro and a
   section for each merged city).
2. `python "${CLAUDE_PLUGIN_ROOT}/tools/seo/local_pages.py" check` - the plan, the facts, placeholders, `[[CONFIRM]]`,
   promises, phone numbers, and the **uniqueness gate**: every pair of drafts compared on 5-word phrases with the
   place names blanked (blocked at 25%, warned at 15%). A blocked page goes back to the writer to be rewritten from
   its own facts. Writes `local/pages-report.md`.
3. `local-auditor` agent - a separate agent from the writer - checks every claim against the confirmed facts and
   writes `audit.json` with a fingerprint of the draft. A draft changed after its check, or passed with open issues,
   is not built until it is checked again.

**d. Build (still nothing on the site):**

```
python "${CLAUDE_PLUGIN_ROOT}/tools/seo/local_pages.py" build                 # --max 10, --skip-schema BreadcrumbList
```

It refuses while there is any error or the plan is not approved. It adds what must match the Business Profile on
every page - the office name, address, click-to-call phone, hours and directions link, the FAQ section, a link to
the areas page - and the schema: LocalBusiness (the serving office), Service (the city as area served), FAQPage (the
same questions as on the page) and BreadcrumbList. First look at what the SEO plugin already prints on an existing
page (`node audit/seo.mjs /some-page/`): pass those types to `--skip-schema` - two copies are an error in Google.
Previews go to `local/build/<run>/preview/` - the member reads them.

Elementor (or another builder) sites: the drafts are Gutenberg pages. When the client wants location pages in the
site's own design, use the approved `page.json` copy as the content for `/wpu:build` instead of pushing.

**e. Drafts on the site, then publish:**

```
powershell -File "${CLAUDE_PLUGIN_ROOT}/scripts/rlocal.ps1" push   sites/<slug>/local/build/<run>/manifest.json         # dry run
powershell -File "${CLAUDE_PLUGIN_ROOT}/scripts/rlocal.ps1" push   sites/<slug>/local/build/<run>/manifest.json apply   # drafts + SEO + schema
powershell -File "${CLAUDE_PLUGIN_ROOT}/scripts/rlocal.ps1" publish sites/<slug>/local/build/<run>/manifest.json apply  # after approval
powershell -File "${CLAUDE_PLUGIN_ROOT}/scripts/rlocal.ps1" undo   sites/<slug>/local/build/<run>/manifest.json apply   # trash + SEO back
```

`push` first checks the site and refuses if: no Rank Math or Yoast is active (titles, descriptions and schema are
written through it), a slug is already used by a page or a Media Library file (WordPress would publish it as
`...-2` and the links would be wrong), or the client's own areas page is not where the links expect. The schema needs
the mu-plugin once per site (see `seo`).

`push` only makes drafts: nothing public changes. `publish` makes the pages live first, checks each one landed at
the address the links use, and only then updates our areas page with the new links. Every step is saved in
`receipt.json` next to the manifest, so a run that stopped halfway can be run again without duplicates. `undo`
refuses to remove an areas page that a later build's pages still link to - undo the later build first.
**Publish only after the member has opened every preview link and said yes**; the guard asks too.
Then `node audit/local.mjs` checks the live pages.
