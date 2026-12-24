#!/usr/bin/env python3
"""Location pages for /wpu:local phase 2: the page list, the checks, and the build file.

    python tools/seo/local_pages.py init <list.csv> [--force]   the client's own list -> local/plan.json (client mode)
    python tools/seo/local_pages.py approve                     record the member's approval of plan.json (after they said yes)
    python tools/seo/local_pages.py check [--min-facts 3]       plan, facts, drafts, uniqueness gate, independent check
    python tools/seo/local_pages.py hash <slug | _hub>          fingerprint of a draft (the local-auditor records it)
    python tools/seo/local_pages.py build [--max 10] [--skip-schema BreadcrumbList,...]
                                                                ready drafts -> local/build/<run>/manifest.json + previews
Nothing here touches the site. scripts/rlocal.ps1 sends a build to the site as drafts.

Files, all in sites/<slug>/local/:
  plan.json               which pages exist: { "mode": "client" | "data", "approved": false,
                            "hub": { "slug": "areas-we-serve", "title": "Areas we serve", "id": null },
                            "parent_hub": false,
                            "pages": [ { "service", "city", "office", "slug", "focus_keyword", "service_url",
                                         "action": "build" | "merge" | "skip", "client_listed", "client_agreed",
                                         "reason", "notes" } ] }
  facts.json              local facts per city: { "Round Rock": [ { "id": "rr1", "fact": "...", "source": "...",
                                                                    "confirmed": true } ] }
  pages/<slug>/page.json  a draft from the local-writer agent: { "slug", "title", "content" (block markup),
                            "excerpt", "faq": [ { "q", "a" } ], "facts_used": ["rr1", ...],
                            "seo": { "title", "description", "focus_keyword" } }
  pages/_hub/page.json    the areas page: intro and a section for each merged city (same shape, no facts_used)
  pages/<slug>/audit.json the local-auditor's verdict: { "verdict": "pass" | "fix", "page_sha": "<hash>", "issues": [] }

The rules this enforces (the reasons are in skills/local/SKILL.md):
  - the client's list is final: a page they asked for (kept in local/client-list.json by init) stays in the plan,
    and is only merged or skipped with "client_agreed": true
  - a page is written only from confirmed local facts (at least --min-facts for its city, 2 used on the page)
  - no [[CONFIRM]] left, no {city} placeholders, no ranking promises, no phone that is not the serving office's
  - the uniqueness gate: every pair of drafts compared on 5-word phrases with place names blanked (block at 25%)
  - every draft passed by the local-auditor agent AFTER its last change (the fingerprint must match)
  - the member approved the plan (`approve`, which records a fingerprint of it) and it has not changed since;
    at most --max pages per build
The office details, the FAQ section, the link back to the areas page and the schema are added by `build` from
site.json, never written by hand, so they are the same on every page and always match the Business Profile.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _wpu import PLUGIN_ROOT, site_cfg, site_dir, write_json  # noqa: E402

DEFAULT_CAP = 10
MIN_FACTS = 3
MIN_FACTS_USED = 2
MIN_WORDS = 300
TITLE = (30, 60)
DESC = (70, 160)
HUB = "_hub"
SCHEMA_TYPES = ("LocalBusiness", "Service", "FAQPage", "BreadcrumbList")

SLUG_OK = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PLACEHOLDER = re.compile(r"\{\{?\s*(?:city|town|location|area|service|state|county|neighbou?rhood)\s*\}?\}|\[(?:city|town|location)\]", re.I)
CONFIRM = re.compile(r"\[\[\s*CONFIRM", re.I)
FORBIDDEN_TAG = re.compile(r"<\s*(script|iframe|style|form|object|embed)\b", re.I)
# Phone-shaped numbers only: North American 3-3-4 (with or without +1 and separators), or an international number
# written with a leading +. Runs of ZIP codes or years ("78664 78665", "1998 2004 2011") are not phones.
PHONE = re.compile(r"(?<![\w/=.+-])(?:\+1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?![\w/-])"
                   r"|(?<![\w/=.+-])\+(?!1[\s.(-]?\d{3})\d[\d\s().-]{7,}\d(?![\w/-])")
# A local 7-digit number ("call 555-0199") is only taken as a phone when the words around it say so: on its own,
# "100-1500 square feet" has the same shape.
PHONE7 = re.compile(r"\b(?:call|phone|tel|text|dial|ph)\b\.?:?[^\d\n]{0,12}(?<![\d-])(\d{3}[\s.-]\d{4})(?![\d-])", re.I)
TEL = re.compile(r"""href\s*=\s*["']tel:([^"']+)["']""", re.I)
# Ranking or result promises. A warranty ("10-year workmanship guarantee") is a real offer, not a promise of results.
PROMISES = re.compile(r"(?<!\w)(#\s?1 on google|number one on google|rank (?:first|#?1|number one)|top of google|first page of google|"
                      r"guaranteed? (?:rankings?|results|leads|first page|top (?:3|three|spot))|page one guaranteed|"
                      r"(?:rankings?|results|leads) guaranteed)\b", re.I)


# ---------------------------------------------------------------- helpers

def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")


def city_name(s: str) -> str:
    """'Round Rock,Texas,United States' -> 'Round Rock'."""
    return str(s).split(",")[0].strip()


def digits(s: str) -> str:
    return re.sub(r"\D", "", str(s or ""))


def same_phone(a: str, b: str) -> bool:
    da, db = digits(a), digits(b)
    if not da or not db:
        return False
    if 7 in (len(da), len(db)):
        # a local number written without its area code: the same if the last 7 digits are
        return da[-7:] == db[-7:]
    # +1 512 555 0100 and (512) 555-0100 are the same number
    return da == db or (len(da) >= 10 and len(db) >= 10 and da[-10:] == db[-10:])


def text_of(markup: str) -> str:
    s = re.sub(r"<!--.*?-->", " ", str(markup or ""), flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def word_count(text: str) -> int:
    return len(re.findall(r"[^\W_]+", text))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path, default=None):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"{path} is not valid JSON: {e}")


def local_dir() -> Path:
    return site_dir() / "local"


def base_url(cfg: dict) -> str:
    u = cfg.get("baseUrl") or (cfg.get("remote") or {}).get("url") or ""
    return u.rstrip("/")


def site_prefix(base: str) -> str:
    """'/blog' for a WordPress in a sub-folder (https://x.com/blog), else ''. Links in page content need it."""
    return urlparse(base).path.rstrip("/")


def esc(s) -> str:
    return html.escape(str(s or ""), quote=True)


# ---------------------------------------------------------------- the plan

class Report:
    def __init__(self):
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.status: dict[str, str] = {}

    def err(self, where: str, msg: str):
        self.errors.append(f"{where}: {msg}")

    def warn(self, where: str, msg: str):
        self.warnings.append(f"{where}: {msg}")


def offices(cfg: dict) -> list[dict]:
    return [o for o in ((cfg.get("local") or {}).get("offices") or []) if isinstance(o, dict)]


def office_for(cfg: dict, name: str | None, city: str) -> dict | None:
    offs = offices(cfg)
    if name:
        return next((o for o in offs if str(o.get("name", "")).strip().lower() == str(name).strip().lower()), None)
    serving = [o for o in offs if any(city_name(c).lower() == city.lower() for c in o.get("cities") or [])]
    if len(serving) == 1:
        return serving[0]
    return offs[0] if len(offs) == 1 else None


def page_path(plan: dict, slug: str) -> str:
    hub = (plan.get("hub") or {}).get("slug") or "areas-we-serve"
    return f"/{hub}/{slug}/" if plan.get("parent_hub") else f"/{slug}/"


def plan_sha(plan: dict) -> str:
    """Fingerprint of what the member approves: the pages and how they are linked (notes may change freely)."""
    keep = {"mode": plan.get("mode"), "hub": plan.get("hub"), "parent_hub": bool(plan.get("parent_hub")),
            "pages": [{k: v for k, v in p.items() if k not in ("notes",)} for p in plan.get("pages") or []]}
    return hashlib.sha256(json.dumps(keep, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def approval(plan: dict) -> tuple[bool, str]:
    if plan.get("approved") is not True:
        return False, 'not approved yet - the member reads local/plan.json, then `local_pages.py approve` records their yes'
    if plan.get("approved_sha") != plan_sha(plan):
        return False, "plan.json changed after it was approved - the member reads it again, then run `approve` again"
    return True, ""


def check_client_list(plan: dict, rep: Report):
    """Every page the client asked for is still in the plan and still marked as theirs."""
    listed = load_json(local_dir() / "client-list.json")
    if not listed:
        return
    rows = plan.get("pages") or []
    for item in listed:
        match = [p for p in rows if str(p.get("service", "")).strip().lower() == item["service"].lower()
                 and str(p.get("city", "")).strip().lower() == item["city"].lower()]
        if not match:
            rep.err("plan.json", f"the client asked for {item['service']} in {item['city']}; it is missing from the plan")
        elif not any(p.get("client_listed", True) for p in match):
            rep.err("plan.json", f"{item['service']} in {item['city']} is on the client's list but marked client_listed: false")


def check_plan(plan: dict, cfg: dict, rep: Report) -> list[dict]:
    """The rows that will become pages (action build), each with its office resolved."""
    if plan.get("mode") not in ("client", "data"):
        rep.err("plan.json", 'mode must be "client" (the client\'s own list) or "data" (proposed from DataForSEO)')
    pages = plan.get("pages")
    if not isinstance(pages, list) or not pages:
        rep.err("plan.json", "no pages listed")
        return []
    hub = plan.get("hub") or {}
    if not SLUG_OK.match(str(hub.get("slug") or "areas-we-serve")):
        rep.err("plan.json hub", f"slug \"{hub.get('slug')}\" must be lower case letters, digits and hyphens")

    build, slugs, kws = [], {}, {}
    for i, p in enumerate(pages):
        where = f"plan.json page {i + 1} ({p.get('service', '?')} / {p.get('city', '?')})"
        if not str(p.get("service") or "").strip() or not str(p.get("city") or "").strip():
            rep.err(where, "service and city are both needed")
            continue
        action = p.get("action", "build")
        if action not in ("build", "merge", "skip"):
            rep.err(where, f'action "{action}" must be build, merge or skip')
            continue
        listed = p.get("client_listed", plan.get("mode") == "client")
        if action != "build" and listed and not p.get("client_agreed"):
            rep.err(where, f'the client asked for this page; it is only {action}d once they agree - set "client_agreed": true '
                           "after they do, or put the action back to build")
        if action != "build" and not str(p.get("reason") or "").strip():
            rep.warn(where, f"{action}: say why in \"reason\" so the client can see it")
        if action == "merge" and not hub.get("slug"):
            rep.err(where, "a merged city needs the areas page (hub) to hold its section")
        if action != "build":
            continue
        slug = str(p.get("slug") or "")
        if not SLUG_OK.match(slug):
            rep.err(where, f"slug \"{slug}\" must be lower case letters, digits and hyphens")
            continue
        if slug == hub.get("slug") or slug == HUB:
            rep.err(where, f"slug \"{slug}\" is the areas page's slug")
        if slug in slugs:
            rep.err(where, f"slug \"{slug}\" is also used by {slugs[slug]}")
        slugs[slug] = where
        kw = str(p.get("focus_keyword") or "").strip().lower()
        if not kw:
            rep.err(where, "no focus_keyword")
        elif kw in kws:
            rep.err(where, f"focus keyword \"{kw}\" is also on {kws[kw]} - two pages would compete")
        else:
            kws[kw] = where
        off = office_for(cfg, p.get("office"), p["city"])
        if not off:
            rep.err(where, "which office serves this city? Set \"office\" to one of: "
                           + ", ".join(str(o.get("name")) for o in offices(cfg)) if offices(cfg)
                    else "site.json has no local.offices")
            continue
        if not off.get("phone") or not off.get("address"):
            rep.err(where, f"office \"{off.get('name')}\" needs its address and phone (as on the Business Profile) in site.json")
        build.append({**p, "_office": off, "_where": where})

    # Focus keywords already used by the SEO plan for other pages compete too.
    seo_plan = load_json(site_dir() / "seo" / "plan.json", {}) or {}
    for sp in seo_plan.get("pages") or []:
        k = str(sp.get("focus_keyword") or "").strip().lower()
        if k and k in kws:
            rep.warn(kws[k], f"focus keyword \"{k}\" is already page {sp.get('url') or sp.get('id')}'s in seo/plan.json")
    return build


# ---------------------------------------------------------------- facts and drafts

def city_facts(facts: dict, city: str) -> list[dict]:
    for k, v in (facts or {}).items():
        if city_name(k).lower() == city.lower() and isinstance(v, list):
            return [f for f in v if isinstance(f, dict)]
    return []


def check_markup(where: str, d: dict, rep: Report, office: dict | None, cfg: dict):
    content = str(d.get("content") or "")
    texts = [str(d.get("title") or ""), content, str(d.get("excerpt") or "")]
    texts += [f"{q.get('q', '')} {q.get('a', '')}" for q in d.get("faq") or [] if isinstance(q, dict)]
    texts += [str(v) for v in (d.get("seo") or {}).values()]
    joined = "\n".join(texts)
    if not str(d.get("title") or "").strip():
        rep.err(where, "no title")
    if not content.strip():
        rep.err(where, "no content")
    if CONFIRM.search(joined):
        rep.err(where, f"{len(CONFIRM.findall(joined))} [[CONFIRM]] marker(s) left - the client confirms them or they come out")
    m = PLACEHOLDER.search(joined)
    if m:
        rep.err(where, f"template placeholder \"{m.group(0)}\" - each page is written for its own city, not filled in")
    m = PROMISES.search(joined)
    if m:
        rep.err(where, f"promises a ranking or result: \"{m.group(0)}\"")
    m = FORBIDDEN_TAG.search(content)
    if m:
        rep.err(where, f"<{m.group(1)}> in the content - WordPress strips it; the map link and office details are added by build")
    if re.search(r"<h1\b", content, re.I):
        rep.err(where, "an <h1> in the content - the page title is the H1")
    if "<!-- wp:" in content:
        comments = re.findall(r"<!--\s+wp:.*?-->", content, re.S)
        opens = sum(1 for c in comments if not c.endswith("/-->"))
        closes = len(re.findall(r"<!--\s+/wp:[a-z0-9/-]+\s+-->", content))
        if opens != closes:
            rep.err(where, f"block markup is unbalanced ({opens} opening, {closes} closing comments)")
    elif content.strip():
        rep.warn(where, "content is plain HTML, not block markup - it will open as a Classic block")
    allowed = [a for a in [o.get("phone") for o in offices(cfg)] + [(cfg.get("local") or {}).get("phone")] if a]
    plain = text_of(joined)
    found = PHONE.findall(plain) + PHONE7.findall(plain) + TEL.findall(joined)
    for num in dict.fromkeys(n.strip() for n in found):
        if office:
            if not same_phone(num, office.get("phone")):
                other = any(same_phone(num, a) for a in allowed)
                rep.err(where, f"phone {num} is not the serving office's ({office.get('phone')})"
                               + (" - it is another office's number" if other else ""))
        elif not any(same_phone(num, a) for a in allowed):
            rep.err(where, f"phone {num} is not one of the business's numbers in site.json")
    for q in d.get("faq") or []:
        if not isinstance(q, dict) or not str(q.get("q") or "").strip() or not str(q.get("a") or "").strip():
            rep.err(where, "an FAQ entry needs both q and a")
            break
    if len(d.get("faq") or []) > 8:
        rep.warn(where, f"{len(d['faq'])} FAQ entries - keep the ones people really ask")


def check_seo(where: str, d: dict, page: dict | None, rep: Report):
    seo = d.get("seo") or {}
    for f, (lo, hi) in (("title", TITLE), ("description", DESC)):
        v = str(seo.get(f) or "").strip()
        if not v:
            rep.err(where, f"seo.{f} is empty")
        elif not lo <= len(v) <= hi:
            rep.warn(where, f"seo.{f} is {len(v)} characters (usual {lo}-{hi})")
    if page:
        kw = str(page.get("focus_keyword") or "").strip()
        if seo.get("focus_keyword") and str(seo["focus_keyword"]).strip().lower() != kw.lower():
            rep.warn(where, f"seo.focus_keyword \"{seo['focus_keyword']}\" differs from the plan's \"{kw}\" - the plan's is used")
        if kw and kw.lower() not in str(seo.get("title") or "").lower():
            rep.warn(where, f"focus keyword \"{kw}\" is not in seo.title")


def check_page(page: dict, d: dict, facts: dict, cfg: dict, rep: Report, min_facts: int) -> None:
    where = f"pages/{page['slug']}"
    if d.get("slug") and d["slug"] != page["slug"]:
        rep.err(where, f"page.json slug \"{d['slug']}\" is not the plan's \"{page['slug']}\"")
    check_markup(where, d, rep, page["_office"], cfg)
    check_seo(where, d, page, rep)
    city = page["city"]
    text = text_of(d.get("content"))
    n = word_count(text)
    if n < MIN_WORDS:
        rep.err(where, f"{n} words - too few to say anything specific about {city} (at least {MIN_WORDS}); "
                       "add confirmed local facts or merge the city into the areas page")
    if city.lower() not in (str(d.get("title") or "") + " " + text).lower():
        rep.warn(where, f"\"{city}\" appears in neither the title nor the text")
    if page.get("service_url") and page["service_url"] not in str(d.get("content") or ""):
        rep.warn(where, f"no link to the service page {page['service_url']}")
    known = {str(f.get("id")): f for f in city_facts(facts, city)}
    used = [str(x) for x in d.get("facts_used") or []]
    for fid in used:
        if fid not in known:
            rep.err(where, f"facts_used \"{fid}\" is not a fact for {city} in facts.json")
        elif not known[fid].get("confirmed"):
            rep.err(where, f"fact \"{fid}\" is not confirmed yet")
    good = {fid for fid in used if fid in known and known[fid].get("confirmed")}
    if len(good) < MIN_FACTS_USED:
        rep.err(where, f"uses {len(good)} confirmed local fact(s); a page needs at least {MIN_FACTS_USED}")


def audit_state(folder: Path) -> tuple[str, str]:
    """('pass' | 'fix' | 'stale' | 'none', detail)."""
    a = load_json(folder / "audit.json")
    if not a:
        return "none", "not checked by the local-auditor yet"
    if a.get("page_sha") != sha(folder / "page.json"):
        return "stale", "page.json changed after the local-auditor's check - run the check again"
    if a.get("verdict") != "pass" or a.get("issues"):
        return "fix", f"the local-auditor asked for changes: {'; '.join(map(str, a.get('issues') or [])) or 'see audit.json'}"
    return "pass", ""


def gate(drafts: dict[str, str], ignore: list[str], rep: Report) -> dict[str, float]:
    """The uniqueness gate. Returns the worst score per draft."""
    worst = {k: 0.0 for k in drafts}
    if len(drafts) < 2:
        return worst
    node = shutil.which("node")
    if not node:
        rep.err("uniqueness gate", "Node.js is needed to compare the drafts (node was not found)")
        return worst
    r = subprocess.run([node, str(PLUGIN_ROOT / "tools" / "seo" / "local_similarity.mjs")],
                       input=json.dumps({"pages": [{"id": k, "text": v} for k, v in drafts.items()], "ignore": ignore}),
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    if r.returncode != 0:
        rep.err("uniqueness gate", (r.stderr or r.stdout).strip() or "the comparison failed")
        return worst
    out = json.loads(r.stdout)
    for p in out["pairs"]:
        for k in (p["a"], p["b"]):
            worst[k] = max(worst[k], p["score"])
        pct = round(p["score"] * 100)
        if p["verdict"] == "block":
            rep.err(f"pages/{p['a']}", f"{pct}% the same 5-word phrases as pages/{p['b']} (limit {round(out['block'] * 100)}%) "
                                       "- rewrite one from its own local facts")
        elif p["verdict"] == "warn":
            rep.warn(f"pages/{p['a']}", f"{pct}% the same 5-word phrases as pages/{p['b']} (warn at {round(out['warn'] * 100)}%)")
    return worst


def place_words(plan: dict, cfg: dict) -> list[str]:
    out = {str(p.get("city") or "") for p in plan.get("pages") or []}
    for o in offices(cfg):
        for c in o.get("cities") or []:
            parts = [x.strip() for x in str(c).split(",")]
            out.update(parts[:2])
    return sorted(x for x in out if x)


def built_slugs(ld: Path) -> dict[str, dict]:
    """Pages already created on the site by an earlier build (from rlocal.ps1's receipts)."""
    done = {}
    for r in sorted((ld / "build").glob("*/receipt.json")):
        data = load_json(r, {}) or {}
        for c in data.get("created") or []:
            if c.get("slug") and c.get("id") and not c.get("undone"):
                done[c["slug"]] = {**c, "run": r.parent.name}
    return done


def run_checks(min_facts: int) -> tuple[Report, dict, dict, list[dict], dict]:
    cfg = site_cfg()
    ld = local_dir()
    rep = Report()
    plan = load_json(ld / "plan.json")
    if plan is None:
        raise SystemExit(f"{ld / 'plan.json'} not found: make it from the client's list (init) or with the local-strategist agent")
    facts = load_json(ld / "facts.json", {}) or {}
    build = check_plan(plan, cfg, rep)
    check_client_list(plan, rep)
    ok, why = approval(plan)
    if not ok:
        (rep.err if plan.get("approved") is True else rep.warn)("plan.json", why)

    drafts, ready = {}, {}
    for p in build:
        n = len([f for f in city_facts(facts, p["city"]) if f.get("confirmed")])
        folder = ld / "pages" / p["slug"]
        if n < min_facts:
            rep.err(f"pages/{p['slug']}", f"{p['city']} has {n} confirmed local fact(s); a page needs {min_facts}. Confirm more "
                                          "with the client, or (with their agreement) merge the city into the areas page")
        d = load_json(folder / "page.json")
        if d is None:
            rep.status[p["slug"]] = "not written yet"
            continue
        before = len(rep.errors)
        check_page(p, d, facts, cfg, rep, min_facts)
        drafts[p["slug"]] = " ".join([text_of(d.get("content"))] + [str(q.get("a", "")) for q in d.get("faq") or [] if isinstance(q, dict)])
        state, detail = audit_state(folder)
        ready[p["slug"]] = {"page": p, "draft": d, "audit": state, "ok": len(rep.errors) == before}
        if state != "pass":
            rep.status[p["slug"]] = detail
            if state in ("fix", "stale"):
                rep.warn(f"pages/{p['slug']}", detail)

    # The areas page: needed when it is to be created by us, and it must carry every merged city.
    hub = plan.get("hub") or {}
    merged = [p for p in plan.get("pages") or [] if p.get("action") == "merge"]
    hub_folder = ld / "pages" / HUB
    hub_draft = load_json(hub_folder / "page.json")
    if hub_draft is not None:
        before = len(rep.errors)
        check_markup(f"pages/{HUB}", hub_draft, rep, None, cfg)
        check_seo(f"pages/{HUB}", hub_draft, None, rep)
        text = text_of(hub_draft.get("content")).lower()
        for m in merged:
            if m["city"].lower() not in text:
                rep.err(f"pages/{HUB}", f"{m['city']} was merged into the areas page but has no section there")
        drafts[HUB] = text_of(hub_draft.get("content"))
        state, detail = audit_state(hub_folder)
        ready[HUB] = {"page": None, "draft": hub_draft, "audit": state, "ok": len(rep.errors) == before}
        if state != "pass":
            rep.status[HUB] = detail
    elif not hub.get("id") and (build or merged):
        rep.status[HUB] = "not written yet (pages/_hub/page.json: an intro and a section for each merged city)"
        if merged:
            rep.err(f"pages/{HUB}", f"{len(merged)} merged cit(y/ies) need their sections on the areas page")

    worst = gate(drafts, place_words(plan, cfg), rep)
    for k, v in ready.items():
        v["similarity"] = worst.get(k, 0.0)
    return rep, plan, cfg, build, ready


def write_report(rep: Report, build: list[dict], ready: dict, ld: Path) -> Path:
    lines = [f"# Location pages check - {datetime.now().strftime('%Y-%m-%d %H:%M')}", ""]
    lines += ["| Page | City | Status | Max overlap |", "|---|---|---|---|"]
    for p in build:
        r = ready.get(p["slug"])
        status = "ready" if r and r["ok"] and r["audit"] == "pass" else rep.status.get(p["slug"]) or "has errors"
        sim = f"{round(r['similarity'] * 100)}%" if r else "-"
        lines.append(f"| {p['slug']} | {p['city']} | {status} | {sim} |")
    if HUB in ready or HUB in rep.status:
        r = ready.get(HUB)
        status = "ready" if r and r["ok"] and r["audit"] == "pass" else rep.status.get(HUB) or "has errors"
        sim = f"{round(r['similarity'] * 100)}%" if r else "-"
        lines.append(f"| (areas page) | - | {status} | {sim} |")
    lines += ["", f"## Errors ({len(rep.errors)})", ""] + [f"- {e}" for e in rep.errors]
    lines += ["", f"## Warnings ({len(rep.warnings)})", ""] + [f"- {w}" for w in rep.warnings]
    return write_text(ld / "pages-report.md", "\n".join(lines) + "\n")


def write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------- what build adds

def block_heading(text: str, level: int = 2) -> str:
    attrs = "" if level == 2 else f' {{"level":{level}}}'
    return f'<!-- wp:heading{attrs} -->\n<h{level} class="wp-block-heading">{esc(text)}</h{level}>\n<!-- /wp:heading -->'


def block_p(inner_html: str) -> str:
    return f"<!-- wp:paragraph -->\n<p>{inner_html}</p>\n<!-- /wp:paragraph -->"


def block_list(items_html: list[str]) -> str:
    lis = "".join(f"<!-- wp:list-item -->\n<li>{x}</li>\n<!-- /wp:list-item -->" for x in items_html)
    return f'<!-- wp:list -->\n<ul class="wp-block-list">{lis}</ul>\n<!-- /wp:list -->'


def tel(phone: str) -> str:
    p = str(phone or "").strip()
    return ("+" if p.startswith("+") else "") + digits(p)


def maps_url(office: dict, cfg: dict) -> str:
    cid = office.get("cid") or ((cfg.get("local") or {}).get("cid") if len(offices(cfg)) == 1 else "")
    if cid:
        return f"https://www.google.com/maps?cid={quote(str(cid))}"
    return f"https://www.google.com/maps/dir/?api=1&destination={quote(str(office.get('address') or ''))}"


def office_block(office: dict, cfg: dict) -> str:
    name = (cfg.get("local") or {}).get("business_name") or ""
    lines = [f"<strong>{esc(name)}</strong>"] if name else []
    lines += [esc(office.get("address")), f'<a href="tel:{esc(tel(office.get("phone")))}">{esc(office.get("phone"))}</a>']
    hours = office.get("hours") or []
    out = [block_heading(f"Our {office.get('name') or 'office'}"), block_p("<br>".join(lines))]
    if hours:
        out.append(block_p("<br>".join(f"{esc(', '.join(h.get('days') or []))}: {esc(h.get('opens'))}-{esc(h.get('closes'))}"
                                       for h in hours if isinstance(h, dict))))
    out.append(block_p(f'<a href="{esc(maps_url(office, cfg))}">Directions on Google Maps</a>'))
    return "\n\n".join(out)


def faq_block(faq: list[dict]) -> str:
    out = [block_heading("Frequently asked questions")]
    for q in faq:
        out += [block_heading(q["q"], 3), block_p(esc(q["a"]))]
    return "\n\n".join(out)


def address_node(office: dict) -> dict:
    a = {"@type": "PostalAddress"}
    if office.get("street"):
        for k, v in (("streetAddress", "street"), ("addressLocality", "locality"), ("addressRegion", "region"),
                     ("postalCode", "postal_code"), ("addressCountry", "country")):
            if office.get(v):
                a[k] = office[v]
    else:
        a["streetAddress"] = office.get("address")
    return a


def office_node(office: dict, cfg: dict, base: str) -> dict:
    local = cfg.get("local") or {}
    n = {"@type": local.get("business_type") or "LocalBusiness", "@id": f"{base}/#office-{slugify(office.get('name') or 'office')}",
         "name": local.get("business_name") or office.get("name"), "telephone": office.get("phone"), "url": f"{base}/",
         "address": address_node(office)}
    if office.get("lat") is not None and office.get("lng") is not None:
        n["geo"] = {"@type": "GeoCoordinates", "latitude": office["lat"], "longitude": office["lng"]}
    cities = [city_name(c) for c in office.get("cities") or []]
    if cities:
        n["areaServed"] = [{"@type": "City", "name": c} for c in cities]
    hours = [h for h in office.get("hours") or [] if isinstance(h, dict)]
    if hours:
        n["openingHoursSpecification"] = [{"@type": "OpeningHoursSpecification", "dayOfWeek": h.get("days"),
                                           "opens": h.get("opens"), "closes": h.get("closes")} for h in hours]
    if office.get("cid") or local.get("cid"):
        n["hasMap"] = maps_url(office, cfg)
    return n


def faq_node(faq: list[dict]) -> dict:
    return {"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q["q"],
                                                "acceptedAnswer": {"@type": "Answer", "text": q["a"]}} for q in faq]}


def crumbs(base: str, trail: list[tuple[str, str]]) -> dict:
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": name, "item": f"{base}{path}"} for i, (name, path) in enumerate(trail)]}


def drop(schema: list[dict], skip: set[str]) -> list[dict]:
    return [n for n in schema if not (n["@type"] in skip or ("LocalBusiness" in skip and n.get("@id", "").find("#office-") >= 0))]


def build_page(p: dict, d: dict, plan: dict, cfg: dict, base: str, skip: set[str]) -> dict:
    hub = plan.get("hub") or {}
    hub_slug, hub_title = hub.get("slug") or "areas-we-serve", hub.get("title") or "Areas we serve"
    path = page_path(plan, p["slug"])
    faq = [q for q in d.get("faq") or [] if isinstance(q, dict)]
    parts = [str(d["content"]).strip()]
    if faq:
        parts.append(faq_block(faq))
    parts.append(office_block(p["_office"], cfg))
    parts.append(block_p(f'<a href="{esc(site_prefix(base))}/{esc(hub_slug)}/">{esc(hub_title)}</a>'))
    office = office_node(p["_office"], cfg, base)
    schema = [office,
              {"@type": "Service", "name": f"{p['service']} in {p['city']}", "serviceType": p["service"],
               "provider": {"@type": office["@type"], "@id": office["@id"], "name": office["name"]}, "areaServed": {"@type": "City", "name": p["city"]}, "url": f"{base}{path}"}]
    if faq:
        schema.append(faq_node(faq))
    schema.append(crumbs(base, [("Home", "/"), (hub_title, f"/{hub_slug}/"), (d["title"], path)]))
    seo = d.get("seo") or {}
    return {"slug": p["slug"], "title": d["title"], "path": path, "city": p["city"], "service": p["service"],
            "office": p["_office"].get("name"), "excerpt": d.get("excerpt") or "", "content": "\n\n".join(parts),
            "seo": {"title": seo.get("title"), "description": seo.get("description"), "focus_keyword": p["focus_keyword"],
                    "schema": drop(schema, skip)}}


def build_hub(d: dict | None, plan: dict, links: list[dict], cfg: dict, base: str, skip: set[str]) -> dict:
    hub = plan.get("hub") or {}
    slug, title = hub.get("slug") or "areas-we-serve", (d or {}).get("title") or hub.get("title") or "Areas we serve"
    items = [f'<a href="{esc(site_prefix(base) + x["path"])}">{esc(x["title"])}</a>' for x in sorted(links, key=lambda x: x["title"].lower())]
    parts = [str((d or {}).get("content") or "").strip(), block_list(items) if items else ""]
    faq = [q for q in (d or {}).get("faq") or [] if isinstance(q, dict)]
    if faq:
        parts.append(faq_block(faq))
    schema = [crumbs(base, [("Home", "/"), (title, f"/{slug}/")])]
    if faq:
        schema.insert(0, faq_node(faq))
    seo = (d or {}).get("seo") or {}
    return {"slug": slug, "title": title, "path": f"/{slug}/", "excerpt": (d or {}).get("excerpt") or "",
            "content": "\n\n".join(x for x in parts if x),
            "seo": {"title": seo.get("title"), "description": seo.get("description"),
                    "focus_keyword": seo.get("focus_keyword"), "schema": drop(schema, skip)}}


PREVIEW = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>{title}</title><style>body{{font:16px/1.6 system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;color:#222}}
.meta{{background:#f4f4f4;padding:.75rem 1rem;border-radius:6px;font-size:14px}}pre{{white-space:pre-wrap;font-size:12px;background:#f8f8f8;padding:1rem}}</style>
</head><body><div class="meta"><b>Draft preview</b> - {path}<br>SEO title: {seo_title}<br>Description: {seo_desc}<br>Focus keyword: {kw}</div>
<h1>{title}</h1>{content}<h2>Schema</h2><pre>{schema}</pre></body></html>"""


def preview(item: dict) -> str:
    s = item["seo"]
    return PREVIEW.format(title=esc(item["title"]), path=esc(item["path"]), seo_title=esc(s.get("title")),
                          seo_desc=esc(s.get("description")), kw=esc(s.get("focus_keyword")), content=item["content"],
                          schema=esc(json.dumps(s.get("schema"), indent=2, ensure_ascii=False)))


# ---------------------------------------------------------------- commands

def cmd_init(a) -> int:
    ld = local_dir()
    cfg = site_cfg()
    target = ld / "plan.json"
    if target.exists() and not a.force:
        raise SystemExit(f"{target} already exists - edit it, or pass --force to replace it from the list")
    src = Path(a.file)
    if not src.exists():
        raise SystemExit(f"{src} not found")
    with src.open(encoding="utf-8-sig", newline="") as fh:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(fh)]
    if not rows or "service" not in rows[0] or "city" not in rows[0]:
        raise SystemExit("the list needs a header row with at least: service, city (optional: office, slug, service_url, focus_keyword)")
    pages, problems = [], []
    for i, r in enumerate(rows, 2):
        if not r.get("service") or not r.get("city"):
            problems.append(f"line {i}: service and city are both needed")
            continue
        off = office_for(cfg, r.get("office") or None, r["city"])
        if r.get("office") and not off:
            problems.append(f"line {i}: no office called \"{r['office']}\" in site.json")
        pages.append({"service": r["service"], "city": r["city"], "office": (off or {}).get("name") or r.get("office") or None,
                      "slug": r.get("slug") or slugify(f"{r['service']} {r['city']}"),
                      "focus_keyword": r.get("focus_keyword") or f"{r['service']} {r['city']}".lower(),
                      "service_url": r.get("service_url") or None, "action": "build", "client_listed": True,
                      "client_agreed": False, "reason": "", "notes": ""})
    if problems:
        raise SystemExit("Fix the list first:\n  " + "\n  ".join(problems))
    plan = {"mode": "client", "approved": False, "hub": {"slug": "areas-we-serve", "title": "Areas we serve", "id": None},
            "parent_hub": False, "pages": pages}
    write_json(target, plan)
    write_json(ld / "client-list.json", [{"service": p["service"], "city": p["city"]} for p in pages])
    facts_p = ld / "facts.json"
    facts = load_json(facts_p, {}) or {}
    for p in pages:
        if not any(city_name(k).lower() == p["city"].lower() for k in facts):
            facts[p["city"]] = []
    write_json(facts_p, facts)
    print(f"plan.json: {len(pages)} page(s) from the client's list ({target})")
    print(f"facts.json: {len(facts)} cit(y/ies) - each needs {MIN_FACTS}+ confirmed local facts before its page is written")
    return 0


def cmd_approve(a) -> int:
    path = local_dir() / "plan.json"
    plan = load_json(path)
    if plan is None:
        raise SystemExit(f"{path} not found")
    plan["approved"] = True
    plan["approved_sha"] = plan_sha(plan)
    plan["approved_at"] = datetime.now().isoformat(timespec="seconds")
    write_json(path, plan)
    n = sum(1 for p in plan.get("pages") or [] if p.get("action", "build") == "build")
    print(f"plan approved: {n} page(s) to build. Any later change to the pages needs a new approval.")
    return 0


def cmd_check(a) -> int:
    rep, plan, cfg, build, ready = run_checks(a.min_facts)
    path = write_report(rep, build, ready, local_dir())
    n_ready = sum(1 for k, r in ready.items() if k != HUB and r["ok"] and r["audit"] == "pass")
    print(f"{len(build)} page(s) to build, {n_ready} ready, {len(rep.errors)} error(s), {len(rep.warnings)} warning(s)")
    for e in rep.errors:
        print(f"  ERROR {e}")
    for w in rep.warnings:
        print(f"  warn  {w}")
    print(f"report: {path}")
    return 1 if rep.errors else 0


def cmd_hash(a) -> int:
    p = local_dir() / "pages" / a.slug / "page.json"
    if not p.exists():
        raise SystemExit(f"{p} not found")
    print(sha(p))
    return 0


def cmd_build(a) -> int:
    rep, plan, cfg, build, ready = run_checks(a.min_facts)
    ld = local_dir()
    write_report(rep, build, ready, ld)
    if rep.errors:
        print(f"Not built: {len(rep.errors)} error(s) - see {ld / 'pages-report.md'}")
        for e in rep.errors:
            print(f"  ERROR {e}")
        return 1
    ok, why = approval(plan)
    if not ok:
        print(f"Not built: {why}")
        return 1
    base = base_url(cfg)
    if not base:
        print("Not built: site.json has no baseUrl.")
        return 1
    skip = {s.strip() for s in (a.skip_schema or "").split(",") if s.strip()}
    unknown = skip - set(SCHEMA_TYPES)
    if unknown:
        print(f"--skip-schema: unknown type(s) {', '.join(sorted(unknown))} (choose from {', '.join(SCHEMA_TYPES)})")
        return 2
    done = built_slugs(ld)
    todo = [p for p in build if p["slug"] not in done and ready.get(p["slug"], {}).get("audit") == "pass"]
    todo_slugs = {p["slug"] for p in todo}
    waiting = [p["slug"] for p in build if p["slug"] not in done and p["slug"] not in todo_slugs]
    batch, later = todo[:a.max], todo[a.max:]

    hub = plan.get("hub") or {}
    hub_slug = hub.get("slug") or "areas-we-serve"
    hub_ready = ready.get(HUB, {}).get("audit") == "pass"
    pages = [build_page(p, ready[p["slug"]]["draft"], plan, cfg, base, skip) for p in batch]
    links = [{"title": ready[s]["draft"]["title"] if s in ready else s, "path": page_path(plan, s)} for s in done if s != hub_slug]
    links += [{"title": x["title"], "path": x["path"]} for x in pages]

    if hub.get("id"):
        hub_item = {"action": "manual", "id": hub["id"], "slug": hub_slug, "path": f"/{hub_slug}/", "links_to_add": links}
    elif hub_slug in done:
        if not hub_ready:
            print("Not built: the areas page we created needs its new links, but pages/_hub/page.json is not checked "
                  "(changed since the local-auditor's check, or missing). Run the check on it again.")
            return 1
        hub_item = {"action": "update", "id": done[hub_slug]["id"], **build_hub(ready[HUB]["draft"], plan, links, cfg, base, skip)}
    elif hub_ready:
        hub_item = {"action": "create", **build_hub(ready[HUB]["draft"], plan, links, cfg, base, skip)}
    else:
        print("Not built: the areas page (pages/_hub/page.json) is not written and checked yet - every location page links to it.")
        return 1
    if plan.get("parent_hub") and hub_item["action"] == "manual":
        hub_item["parent"] = hub["id"]

    if not pages and hub_item["action"] != "create":
        print("Nothing to build: " + (f"{len(waiting)} page(s) still waiting for a draft or the independent check ({', '.join(waiting)})"
                                     if waiting else "every page in the plan is already on the site"))
        return 0

    run = a.run or datetime.now().strftime("%Y%m%d-%H%M%S")
    out = ld / "build" / run
    if (out / "manifest.json").exists():
        raise SystemExit(f"{out} already has a build - choose another --run name")
    manifest = {"run": run, "site": site_dir().name, "base_url": base, "parent_hub": bool(plan.get("parent_hub")),
                "hub": hub_item, "pages": pages, "created_at": datetime.now().isoformat(timespec="seconds")}
    write_json(out / "manifest.json", manifest)
    for item in pages + ([hub_item] if "content" in hub_item else []):
        write_text(out / "preview" / f"{item['slug']}.html", preview(item))
    rel = out.relative_to(site_dir().parent.parent).as_posix()
    print(f"build {run}: {len(pages)} location page(s)" + (", the areas page" if hub_item["action"] == "create" else "")
          + (f"; {len(later)} more next run (cap {a.max})" if later else "")
          + (f"; {len(waiting)} waiting for a draft or the check" if waiting else ""))
    print(f"previews: {out / 'preview'}")
    if hub_item["action"] == "manual":
        print(f"The areas page is the client's own page (id {hub['id']}, expected at /{hub_slug}/ - rlocal.ps1 checks that): "
              "add these links to it by hand or with /wpu:build:")
        for x in links:
            print(f"  {x['title']}  ->  {site_prefix(base)}{x['path']}")
        merged = [p["city"] for p in plan.get("pages") or [] if p.get("action") == "merge"]
        if merged:
            print(f"  and a section for each merged city: {', '.join(merged)}")
    print("Next, after the member has read the previews:")
    print(f'  powershell -File "<plugin>/scripts/rlocal.ps1" push {rel}/manifest.json          # dry run')
    print(f'  powershell -File "<plugin>/scripts/rlocal.ps1" push {rel}/manifest.json apply    # drafts on the site')
    return 0


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Location pages for /wpu:local (phase 2). Nothing here touches the site.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init", help="the client's list (CSV: service, city[, office, slug, service_url, focus_keyword]) -> plan.json")
    i.add_argument("file")
    i.add_argument("--force", action="store_true")
    for name in ("check", "build"):
        c = sub.add_parser(name)
        c.add_argument("--min-facts", type=int, default=MIN_FACTS)
        if name == "build":
            c.add_argument("--max", type=int, default=DEFAULT_CAP)
            c.add_argument("--skip-schema", default="", help="types the SEO plugin already prints, e.g. BreadcrumbList")
            c.add_argument("--run", default="", help="name of the build folder (default: date and time)")
    sub.add_parser("approve", help="record the member's approval of plan.json")
    h = sub.add_parser("hash")
    h.add_argument("slug")
    a = ap.parse_args()
    if getattr(a, "max", 1) < 1:
        ap.error("--max must be at least 1")
    return {"init": cmd_init, "check": cmd_check, "hash": cmd_hash, "build": cmd_build, "approve": cmd_approve}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
