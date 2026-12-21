---
name: aeo
description: AEO / GEO - make a WordPress site easy for AI answer engines (ChatGPT search, Perplexity, Claude, Google AI Overviews and AI Mode) to read, trust and quote - an AI-readiness audit, answer-first content, entity and FAQ schema through Rank Math or Yoast, llms.txt, AI-crawler rules in robots.txt, and AI Overview tracking from DataForSEO, all with dry runs and rollback. Use for AEO, GEO, AI search, llms.txt, "show up in ChatGPT", AI Overviews or AI crawlers.
argument-hint: "[pages or questions to focus on]"
---

# AEO / GEO: be the answer AI engines quote

Load `core` and `seo`; read the AEO section of `${CLAUDE_PLUGIN_ROOT}/knowledge/handbook/02-COPY-AND-SEO.md`.
Input: `$ARGUMENTS`. Files land in `sites/<slug>/aeo/`.

AEO/GEO is ordinary good SEO made easy to extract: clear facts, direct answers, consistent business details,
structured data, and crawlers allowed in. **Nobody can promise that an AI will cite a page** - say "signals" and
"tracking", never "rankings in ChatGPT". DataForSEO costs money: say the budget before big pulls.

## 1. Where the site stands

```
powershell -File "${CLAUDE_PLUGIN_ROOT}/scripts/rinventory.ps1"
powershell -File "${CLAUDE_PLUGIN_ROOT}/scripts/raeo.ps1" info          # SEO plugin, llms.txt, robots.txt, the mu-plugin
node "${CLAUDE_PLUGIN_ROOT}/audit/aeo.mjs"                              # answer-first, questions, schema, llms.txt, AI crawlers
node "${CLAUDE_PLUGIN_ROOT}/audit/seo.mjs"                              # titles, one H1, schema parses - AEO builds on it
python "${CLAUDE_PLUGIN_ROOT}/tools/seo/dataforseo.py" aiview "<5-10 money questions or phrases>"
```

`aiview` writes `aeo/ai-overview.json`: for each phrase, whether Google shows an AI Overview, which sites it cites,
and whether the client is one of them. Keep it: the same phrases next month show what changed.

**Write the findings down before changing anything.**

## 2. AI crawlers (robots.txt) - ask the member first

Two kinds of AI crawler: **answer** crawlers (OAI-SearchBot, ChatGPT-User, Claude-SearchBot, Claude-User,
PerplexityBot, Perplexity-User) fetch pages to answer and cite them now - blocking them hides the site from those
AIs. **Training** crawlers (GPTBot, ClaudeBot, Google-Extended, Applebot-Extended, CCBot, Bytespider,
meta-externalagent) only collect pages for model training. Google AI Overviews use Googlebot - never block that.

The usual choice for a business that wants to be found is `search-only` (allow answers, block training); some
clients want `allow-all`. It is the client's decision: ask, then

```
powershell -File "${CLAUDE_PLUGIN_ROOT}/scripts/raeo.ps1" bots search-only           # dry run
powershell -File "${CLAUDE_PLUGIN_ROOT}/scripts/raeo.ps1" bots search-only apply     # saves aeo/rollback/bots-<time>.json
```

A real `robots.txt` file in the site root wins over WordPress (`raeo.ps1 info` says so): then edit that file through
the hosting or `rfile`, never both.

## 3. llms.txt

```
python "${CLAUDE_PLUGIN_ROOT}/tools/seo/llms_txt.py"          # draft -> sites/<slug>/aeo/llms.txt
```

The summary comes from `site.json` `"aeo": {"summary": "...", "details": ["..."]}`, written from the client's own
words (services, area, years, what makes them different - facts only). Read the whole draft, cut pages that do not
help someone understand the business, then

```
powershell -File "${CLAUDE_PLUGIN_ROOT}/scripts/raeo.ps1" llms sites/<slug>/aeo/llms.txt          # dry run
powershell -File "${CLAUDE_PLUGIN_ROOT}/scripts/raeo.ps1" llms sites/<slug>/aeo/llms.txt apply
```

If the SEO plugin already makes llms.txt (Yoast and Rank Math both can; `raeo.ps1 info`, and `aeo.mjs` shows what
is really served), keep theirs and only improve its content through the plugin - never serve two.

Both need the permanent mu-plugin once per site (it outlives the bridge):
`rfile.ps1 put "${CLAUDE_PLUGIN_ROOT}/site-plugins/wpu-aeo.php" mu-plugins/wpu-aeo.php`.

## 4. Entity and schema (through the seo skill's rseo push)

- Home page: Organization or LocalBusiness with the exact name, address, phone and opening hours shown on the site,
  and `sameAs` with the business's own profiles (Google Business Profile, Facebook, LinkedIn, Yelp, industry
  directories) - the member gives the links, never guess them.
- Pages that answer questions: FAQPage whose questions are **exactly** the ones visible on the page.
- Posts: Article / BlogPosting with a real author (name, and the role that makes them credible) and
  `datePublished` / `dateModified`.
- Check the rendered page first: do not add a type Rank Math, Yoast or an FAQ block already prints (duplicates are
  errors). Then `rseo.ps1 push ... [apply]` as in the seo skill.

## 5. Content: answer-first (posts and page copy)

For each page `aeo.mjs` flagged, prepare changes with the content tools (`rtool.ps1`, `rposts.ps1`) as drafts or
dry runs:

- Open with one or two sentences that say what the page offers, for whom and where (at most ~60 words).
- Turn the questions customers ask (People Also Ask in the SERP data, the client's own FAQs) into H2/H3 questions,
  each answered in the first one or two sentences, details after.
- Facts engines can lift: prices "from", service areas, steps, hours, guarantees - as lists or a table, only what the
  client confirmed. Never invent statistics, reviews or credentials.
- The same business details (name, phone, address) everywhere: `aeo.mjs` lists every phone number it found.
- Posts: a named author, a visible "updated" date, sources linked where a claim needs one.

Visual changes go through `visual-change`; the member approves every live write.

## 6. Verify and report

`node audit/aeo.mjs` again, and `raeo.ps1 info`. Report: findings fixed and open, llms.txt (served, links), crawler
choice, schema added, the AI Overview snapshot (phrases with an overview, sites cited, whether the client is), the
rollback files, and DataForSEO spend. Re-run `aiview` on the same phrases in a month to compare.
Undo: `raeo.ps1 restore sites/<slug>/aeo/rollback/<file>.json apply`, `rseo.ps1 rollback <ref>`.
