# Tests for /wpu:local

Run from `plugins/wpu`:

```
python -m unittest discover -s tests/local -v
node --test tests/local/similarity.test.mjs tests/local/local-audit.test.mjs
```

No network and no DataForSEO cost:

- `fake_dataforseo.py` is a stand-in DataForSEO API on 127.0.0.1. Its answers follow DataForSEO's documented
  responses (docs.dataforseo.com/v3, read Dec 2026). `dataforseo.py` sends fixed test credentials to an API on
  127.0.0.1, so no login is needed and a member's real login is never sent there.
- `local-audit.test.mjs` serves a small fake site with planted problems (a city-swapped duplicate pair, a wrong phone
  in the markup, a page with no LocalBusiness markup, an orphan thin page) and one good page that must get no findings.
  It needs Chrome or Playwright's Chromium and skips without one.

What these tests do **not** prove: that DataForSEO's live answers have exactly these field names. The first live run
on a real client (`gbp`, then `maps` for one keyword) is the check for that - compare with Google Maps by hand.
