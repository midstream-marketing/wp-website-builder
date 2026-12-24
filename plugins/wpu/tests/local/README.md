# Tests for /wpu:local

Run from `plugins/wpu`:

```
python -m unittest discover -s tests/local -v
node --test tests/local/similarity.test.mjs tests/local/local-audit.test.mjs tests/local/guard-local.test.mjs
```

No network and no DataForSEO cost:

- `fake_dataforseo.py` is a stand-in DataForSEO API on 127.0.0.1. Its answers follow DataForSEO's documented
  responses (docs.dataforseo.com/v3, read Dec 2026). `dataforseo.py` sends fixed test credentials to an API on
  127.0.0.1, so no login is needed and a member's real login is never sent there.
- `fake_bridge.py` is a stand-in WPU Bridge (`/tool` and `/seo` routes, answering like `bridge/`). With it,
  `test_local_pages.py` runs `local_pages.py` (plan, checks, uniqueness gate, build) and `scripts/rlocal.ps1` (drafts,
  a slug that is already taken, a run that stops halfway and resumes, publish, undo). The PowerShell part skips
  without Windows PowerShell. The fake behaves like WordPress where it matters: a draft keeps a taken slug and only
  becomes "-2" when published; Media Library files take slugs too.
- `guard-local.test.mjs` checks that the guard lets a plain `rlocal.ps1 push` dry run through and asks for apply,
  publish, undo, chained, escaped (^) and encoded commands.
- `local-audit.test.mjs` serves a small fake site with planted problems (a city-swapped duplicate pair, a wrong phone
  in the markup, a page with no LocalBusiness markup, an orphan thin page) and one good page that must get no findings.
  It needs Chrome or Playwright's Chromium and skips without one.

What these tests do **not** prove: that DataForSEO's live answers have exactly these field names. The first live run
on a real client (`gbp`, then `maps` for one keyword) is the check for that - compare with Google Maps by hand. Nor
that the real bridge, theme and SEO plugin treat the drafts the same: push one build to a test site, open the drafts,
check the schema on a preview (`audit/seo.mjs`), then `rlocal.ps1 undo`.
