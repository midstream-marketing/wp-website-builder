#!/usr/bin/env python3
"""DataForSEO client for WP Ultimate Build. Standard library only.

    python tools/seo/dataforseo.py overview  "roof repair" "roof replacement" --loc "Austin,Texas,United States"
    python tools/seo/dataforseo.py ideas     "roof repair" --limit 100
    python tools/seo/dataforseo.py serp      "roof repair austin" --depth 20
    python tools/seo/dataforseo.py ranked    competitor.com --limit 200
    python tools/seo/dataforseo.py gap       competitor.com --mine clientsite.com --limit 300
    python tools/seo/dataforseo.py score                     # scores sites/<slug>/seo/keywords.json in place
    python tools/seo/dataforseo.py locations "Austin"        # find the exact location_name
    python tools/seo/dataforseo.py aiview    "roof repair austin" "best roofer austin"   # AI Overviews (AEO/GEO)

  Local SEO (/wpu:local) - keywords and cities default to site.json "local"; results land in sites/<slug>/local/:
    python tools/seo/dataforseo.py gbp       "Acme Roofing"          # Business Profile (find the client's cid first)
    python tools/seo/dataforseo.py gbp       cid:1234567890 cid:987  # client + competitors by Google id
    python tools/seo/dataforseo.py maps      "roof repair"           # Google Maps position, per city
    python tools/seo/dataforseo.py localpack "roof repair"           # the local 3-pack on Google search, per city
    python tools/seo/dataforseo.py grid      "roof repair"           # geo-grid around each office (many calls)
    python tools/seo/dataforseo.py reviews   cid:1234567890 --limit 100   # latest reviews (queued task, waits)

Everything else lands in sites/<slug>/seo/ (keywords.json, serp/<kw>.json, ranked/<domain>.json).
Results are cached for 7 days in sites/<slug>/seo/cache/ so re-running costs nothing.

Rules (from SEO Growth OS, kept):
  - No key set => exits non-zero with a clear message. It never returns fake data.
  - Missing metrics stay null. They are never coerced to 0.
  - Every call prints its DataForSEO cost; --budget (USD, default 2.00 per run) stops the run
    before a call that would go over it.

Credentials: scripts/wpu-secret.ps1 set global dataforseo_login / dataforseo_password
(or WPU_SECRET_GLOBAL_DATAFORSEO_LOGIN / _PASSWORD in the environment).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _wpu import site_dir, site_cfg, secret, write_json  # noqa: E402
from seo.keyword_score import KeywordScoreInput, score_keyword  # noqa: E402
from seo import local_grid  # noqa: E402

API = os.environ.get("WPU_DATAFORSEO_API", "https://api.dataforseo.com/v3/")  # override only for tests
CACHE_DAYS = 7
SPENT = {"usd": 0.0}


class Budget(Exception):
    pass


def auth_header() -> str:
    # The tests point WPU_DATAFORSEO_API at a fake server on this machine. Real credentials are never sent there.
    if re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?/", API):
        return "Basic " + base64.b64encode(b"test:test").decode()
    login = secret("global", "dataforseo_login")
    pw = secret("global", "dataforseo_password")
    if not (login and pw):
        sys.exit("DataForSEO login not set. In your own terminal run:\n"
                 "  powershell -File scripts/wpu-secret.ps1 set global dataforseo_login\n"
                 "  powershell -File scripts/wpu-secret.ps1 set global dataforseo_password")
    return "Basic " + base64.b64encode(f"{login}:{pw}".encode()).decode()


def cache_file(out_dir: Path, endpoint: str, payload) -> Path:
    key = hashlib.sha256((endpoint + json.dumps(payload, sort_keys=True)).encode()).hexdigest()[:24]
    return out_dir / "cache" / f"{key}.json"


def fresh(cache: Path) -> bool:
    return cache.exists() and (time.time() - cache.stat().st_mtime) < CACHE_DAYS * 86400


def cached(cache: Path, endpoint: str) -> dict | None:
    if fresh(cache):
        print(f"  [cache] {endpoint}", file=sys.stderr)
        return json.loads(cache.read_text(encoding="utf-8"))
    return None


class TaskError(Exception):
    """A DataForSEO call that failed. permanent=False: the network or server, worth retrying later."""
    def __init__(self, msg: str, permanent: bool):
        super().__init__(msg)
        self.permanent = permanent


def request(endpoint: str, payload: list | None, ok=(20000,), soft: bool = False) -> dict:
    """One HTTP call (POST with a payload, GET without). Exits on any error - or, with soft=True, raises TaskError."""
    def fail(msg, permanent):
        if soft:
            raise TaskError(msg, permanent)
        sys.exit(msg)

    req = urllib.request.Request(API + endpoint, method="POST" if payload is not None else "GET",
                                 data=json.dumps(payload).encode() if payload is not None else None,
                                 headers={"Authorization": auth_header(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return fail(f"DataForSEO HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}", e.code < 500)
    except urllib.error.URLError as e:
        return fail(f"Could not reach DataForSEO: {e.reason}", False)

    if data.get("status_code") != 20000:
        return fail(f"DataForSEO error {data.get('status_code')}: {data.get('status_message')}", True)
    task = (data.get("tasks") or [{}])[0]
    if task.get("status_code") not in ok:
        return fail(f"DataForSEO task error {task.get('status_code')}: {task.get('status_message')}", True)
    return data


def spend(data: dict, endpoint: str) -> None:
    cost = float(data.get("cost") or 0)
    SPENT["usd"] += cost
    print(f"  ${cost:.4f}  {endpoint}   (run total ${SPENT['usd']:.4f})", file=sys.stderr)


def check_budget(est: float, budget: float) -> None:
    if SPENT["usd"] + est > budget:
        raise Budget(f"stopping: this call could cost ~${est:.3f} and ${SPENT['usd']:.3f} of the ${budget:.2f} budget is spent (raise --budget)")


def call(endpoint: str, payload: list, out_dir: Path, budget: float, est: float) -> dict:
    """POST one task. Cached by endpoint+payload. est = worst-case cost in USD, checked before calling."""
    cache = cache_file(out_dir, endpoint, payload)
    hit = cached(cache, endpoint)
    if hit is not None:
        return hit
    check_budget(est, budget)
    data = request(endpoint, payload)
    spend(data, endpoint)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(data), encoding="utf-8")
    return data


def result(data: dict) -> list:
    return ((data.get("tasks") or [{}])[0].get("result")) or []


def loc_lang(args, cfg):
    seo = cfg.get("seo", {})
    return args.loc or seo.get("location") or "United States", args.lang or seo.get("language") or "en"


def kw_row(kw: str, info: dict, props: dict, intent: dict | None, fetched: str) -> dict:
    """One keyword, every metric nullable."""
    return {
        "keyword": kw,
        "search_volume": info.get("search_volume"),
        "cpc": info.get("cpc"),
        "competition": info.get("competition"),
        "difficulty": props.get("keyword_difficulty"),
        "intent": (intent or {}).get("main_intent"),
        "secondary_intents": (intent or {}).get("foreign_intent"),
        "monthly_searches": info.get("monthly_searches"),
        "provider": "dataforseo",
        "fetched_at": fetched,
    }


def merge_keywords(out_dir: Path, rows: list) -> Path:
    path = out_dir / "keywords.json"
    have = {}
    if path.exists():
        for r in json.loads(path.read_text(encoding="utf-8")).get("keywords", []):
            have[r["keyword"].lower()] = r
    for r in rows:
        old = have.get(r["keyword"].lower(), {})
        # keep the strategist's own fields (relevance, cluster, page) when metrics refresh
        keep = {k: old[k] for k in ("businessRelevance", "cluster", "target_page", "strategic") if k in old}
        have[r["keyword"].lower()] = {**r, **keep}
    data = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "keywords": sorted(have.values(), key=lambda r: -(r.get("search_volume") or 0))}
    return write_json(path, data)


def cmd_overview(args, cfg, out_dir):
    loc, lang = loc_lang(args, cfg)
    rows, now = [], datetime.now(timezone.utc).isoformat(timespec="seconds")
    for i in range(0, len(args.terms), 700):
        chunk = args.terms[i:i + 700]
        d = call("dataforseo_labs/google/keyword_overview/live",
                 [{"keywords": chunk, "location_name": loc, "language_code": lang, "include_serp_info": False}],
                 out_dir, args.budget, est=0.01 + 0.0001 * len(chunk))
        for res in result(d):
            for it in res.get("items") or []:
                rows.append(kw_row(it["keyword"], it.get("keyword_info") or {}, it.get("keyword_properties") or {},
                                   it.get("search_intent_info"), now))
    found = {r["keyword"].lower() for r in rows}
    for t in args.terms:
        if t.lower() not in found:   # no data is a row with nulls, not a missing row
            rows.append(kw_row(t, {}, {}, None, now))
    print(merge_keywords(out_dir, rows))


def cmd_ideas(args, cfg, out_dir):
    loc, lang = loc_lang(args, cfg)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    d = call("dataforseo_labs/google/keyword_ideas/live",
             [{"keywords": args.terms[:200], "location_name": loc, "language_code": lang, "limit": args.limit,
               "include_serp_info": False}],
             out_dir, args.budget, est=0.01 + 0.0001 * args.limit)
    rows = []
    for res in result(d):
        for it in res.get("items") or []:
            rows.append(kw_row(it["keyword"], it.get("keyword_info") or {}, it.get("keyword_properties") or {},
                               it.get("search_intent_info"), now))
    print(f"{len(rows)} ideas")
    print(merge_keywords(out_dir, rows))


def cmd_serp(args, cfg, out_dir):
    loc, lang = loc_lang(args, cfg)
    for kw in args.terms:
        d = call("serp/google/organic/live/advanced",
                 [{"keyword": kw, "location_name": loc, "language_code": lang, "device": args.device, "depth": args.depth}],
                 out_dir, args.budget, est=0.004 * max(1, args.depth // 10))
        res = (result(d) or [{}])[0]
        organic, features = [], []
        for it in res.get("items") or []:
            t = it.get("type")
            if t == "organic":
                organic.append({"position": it.get("rank_absolute"), "url": it.get("url"), "domain": it.get("domain"),
                                "title": it.get("title"), "description": it.get("description")})
            elif t and t not in features:
                features.append(t)
        safe = "".join(c if c.isalnum() else "_" for c in kw)[:80]
        p = write_json(out_dir / "serp" / f"{safe}.json",
                       {"keyword": kw, "location": loc, "device": args.device,
                        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        "features": features, "organic": organic})
        print(f"{kw}: {len(organic)} results, features: {', '.join(features) or 'none'}  -> {p}")


def _domain(value: str) -> str:
    v = (value or "").strip().lower()
    v = v.split("//", 1)[-1].split("/", 1)[0]
    return v[4:] if v.startswith("www.") else v


def ai_overview_refs(node, out: list) -> list:
    """Every cited source inside an AI Overview element: dicts under any "references" list, wherever nested."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "references" and isinstance(v, list):
                for ref in v:
                    if isinstance(ref, dict) and (ref.get("url") or ref.get("domain")):
                        out.append({"domain": _domain(ref.get("domain") or ref.get("url") or ""),
                                    "url": ref.get("url"), "title": ref.get("title")})
            else:
                ai_overview_refs(v, out)
    elif isinstance(node, list):
        for v in node:
            ai_overview_refs(v, out)
    return out


def cmd_aiview(args, cfg, out_dir):
    """AEO/GEO: does Google show an AI Overview for each phrase, which sites does it cite, is the client one of them?

    Uses the same SERP call as `serp`, asking DataForSEO to load the AI Overview too. Writes
    sites/<slug>/aeo/ai-overview.json. An AI Overview appears for some searches and not others, and changes from day
    to day: this is a snapshot to compare over time, not a promise of anything.
    """
    loc, lang = loc_lang(args, cfg)
    mine = _domain(args.mine or cfg.get("baseUrl", ""))
    if not mine:
        sys.exit("--mine <domain> needed (no baseUrl in site.json)")
    rows = []
    for kw in args.terms:
        d = call("serp/google/organic/live/advanced",
                 [{"keyword": kw, "location_name": loc, "language_code": lang, "device": args.device, "depth": 10,
                   "load_async_ai_overview": True}],
                 out_dir, args.budget, est=0.01)
        res = (result(d) or [{}])[0]
        items = res.get("items") or []
        aio = [it for it in items if it.get("type") == "ai_overview"]
        refs = ai_overview_refs(aio, [])
        seen, cited = set(), []
        for r in refs:
            if r["domain"] and r["domain"] not in seen:
                seen.add(r["domain"])
                cited.append(r)
        organic = [it for it in items if it.get("type") == "organic"]
        my_rank = next((it.get("rank_absolute") for it in organic if _domain(it.get("domain") or it.get("url") or "") == mine), None)
        rows.append({"keyword": kw, "ai_overview": bool(aio), "cited": cited,
                     "client_cited": mine in seen, "client_organic_position": my_rank})
        mark = "no AI Overview" if not aio else (f"AI Overview cites {len(cited)} site(s)" + (" - INCLUDING the client" if mine in seen else ""))
        print(f"{kw}: {mark}; client organic position: {my_rank if my_rank is not None else '-'}")
    p = write_json(out_dir.parent / "aeo" / "ai-overview.json",
                   {"client": mine, "location": loc, "device": args.device,
                    "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "keywords": rows})
    shown = sum(1 for r in rows if r["ai_overview"])
    print(f"{shown}/{len(rows)} phrase(s) show an AI Overview; the client is cited in {sum(1 for r in rows if r['client_cited'])}  -> {p}")


def ranked(domain, args, loc, lang, out_dir):
    d = call("dataforseo_labs/google/ranked_keywords/live",
             [{"target": domain, "location_name": loc, "language_code": lang, "limit": args.limit,
               "order_by": ["keyword_data.keyword_info.search_volume,desc"]}],
             out_dir, args.budget, est=0.01 + 0.0001 * args.limit)
    rows = []
    for res in result(d):
        for it in res.get("items") or []:
            kd = it.get("keyword_data") or {}
            se = (it.get("ranked_serp_element") or {}).get("serp_item") or {}
            rows.append({"keyword": kd.get("keyword"), "position": se.get("rank_absolute"), "url": se.get("url"),
                         "search_volume": (kd.get("keyword_info") or {}).get("search_volume"),
                         "difficulty": (kd.get("keyword_properties") or {}).get("keyword_difficulty"),
                         "intent": (kd.get("search_intent_info") or {}).get("main_intent")})
    write_json(out_dir / "ranked" / f"{domain}.json", {"domain": domain, "keywords": rows})
    return rows


def cmd_ranked(args, cfg, out_dir):
    loc, lang = loc_lang(args, cfg)
    for dom in args.terms:
        rows = ranked(dom, args, loc, lang, out_dir)
        print(f"{dom}: {len(rows)} ranked keywords -> {out_dir / 'ranked' / (dom + '.json')}")


def cmd_gap(args, cfg, out_dir):
    loc, lang = loc_lang(args, cfg)
    mine = args.mine or (cfg.get("baseUrl", "").split("//")[-1].split("/")[0])
    if not mine:
        sys.exit("--mine <domain> needed (no baseUrl in site.json)")
    have = {r["keyword"] for r in ranked(mine, args, loc, lang, out_dir)}
    gap = {}
    for dom in args.terms:
        for r in ranked(dom, args, loc, lang, out_dir):
            if r["keyword"] and r["keyword"] not in have and (r["position"] or 99) <= 20:
                g = gap.setdefault(r["keyword"], {**r, "competitors": []})
                g["competitors"].append({"domain": dom, "position": r["position"], "url": r["url"]})
    rows = sorted(gap.values(), key=lambda r: (-len(r["competitors"]), -(r["search_volume"] or 0)))
    p = write_json(out_dir / "gap.json", {"mine": mine, "competitors": args.terms, "keywords": rows})
    print(f"{len(rows)} keywords competitors rank top-20 for and {mine} does not -> {p}")


def cmd_score(args, cfg, out_dir):
    path = out_dir / "keywords.json"
    if not path.exists():
        sys.exit(f"{path} not found - run overview or ideas first")
    data = json.loads(path.read_text(encoding="utf-8"))
    site_type = cfg.get("seo", {}).get("site_type", "local_service")
    now = datetime.now(timezone.utc)
    for r in data["keywords"]:
        age = None
        if r.get("fetched_at"):
            age = (now - datetime.fromisoformat(r["fetched_at"])).days
        intents = ",".join(i for i in [r.get("intent"), *(r.get("secondary_intents") or [])] if i) or None
        r["score"] = score_keyword(KeywordScoreInput(
            searchVolume=r.get("search_volume"), difficulty=r.get("difficulty"), provider="dataforseo",
            metricAgeDays=age, intent=intents, businessRelevance=r.get("businessRelevance"), cpc=r.get("cpc"),
            strategicCluster=r.get("strategic"), siteType=site_type))
    # Rank by opportunity, discounted by how much of it is backed by data: a keyword
    # with no volume data should not outrank a measured one on the strength of a guess.
    def rank(r):
        s = r.get("score") or {}
        return -((s.get("score") or 0) * (0.5 + 0.5 * (s.get("confidence") or 0)))
    data["keywords"].sort(key=rank)
    write_json(path, data)
    for r in data["keywords"][:25]:
        s = r["score"]
        print(f"{(s['score'] if s['score'] is not None else '-'):>5}  conf {s['confidence']:.2f}  "
              f"vol {r.get('search_volume') if r.get('search_volume') is not None else '-':>6}  "
              f"kd {r.get('difficulty') if r.get('difficulty') is not None else '-':>4}  {r['keyword']}")


def cmd_locations(args, cfg, out_dir):
    d = call("dataforseo_labs/locations_and_languages", [], out_dir, args.budget, est=0)
    q = " ".join(args.terms).lower()
    for loc in result(d):
        if q in (loc.get("location_name") or "").lower():
            print(loc.get("location_name"), "|", ", ".join(l.get("language_code", "") for l in loc.get("available_languages") or []))


# ---------------------------------------------------------------------------------------------- local SEO (/wpu:local)
#
# The client's listing is matched by its Google id (cid), then place_id, then website domain - never by name, which
# similar businesses share. Prices (Dec 2026, dataforseo.com/pricing): Maps $0.002 per search of up to 100 results,
# organic $0.004 for the first 10 results, Business Profile $0.0054 each, reviews $0.00075 per 10.

MAPS = "serp/google/maps/live/advanced"
ORGANIC = "serp/google/organic/live/advanced"
GBP = "business_data/google/my_business_info/live"
REVIEWS_POST = "business_data/google/reviews/task_post"
REVIEWS_GET = "business_data/google/reviews/task_get/"
TASK_QUEUED = (40601, 40602)          # "Task Handed", "Task In Queue": not ready yet


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:60] or "x"


def local_dir() -> Path:
    return site_dir() / "local"


def client_ids(args, cfg) -> dict:
    local = cfg.get("local") or {}
    return {"cid": str(args.cid or local.get("cid") or "").strip() or None,
            "place_id": (local.get("place_id") or "").strip() or None,
            "domain": _domain(cfg.get("baseUrl", "")) or None}


def is_client(item: dict, ids: dict) -> str | None:
    """How this listing was recognised as the client: 'cid', 'place_id', 'domain', or None.

    With a Google id known, only the id counts: a second office or a directory listing can share the website, and a
    domain match higher up would otherwise take the client's place. The domain is the fallback when no id is set.
    """
    if ids["cid"] or ids["place_id"]:
        if ids["cid"] and str(item.get("cid") or "") == ids["cid"]:
            return "cid"
        if ids["place_id"] and item.get("place_id") == ids["place_id"]:
            return "place_id"
        return None
    if ids["domain"] and _domain(item.get("domain") or item.get("url") or "") == ids["domain"]:
        return "domain"
    return None


def biz(item: dict) -> dict:
    """One business listing, every field nullable."""
    rating = item.get("rating") or {}
    return {"rank": item.get("rank_group"), "title": item.get("title"), "cid": str(item["cid"]) if item.get("cid") else None,
            "place_id": item.get("place_id"), "domain": _domain(item.get("domain") or item.get("url") or "") or None,
            "category": item.get("category"), "rating": rating.get("value"), "reviews": rating.get("votes_count"),
            "address": item.get("address"), "phone": item.get("phone")}


def listings(res: dict, types=("maps_search",)) -> list:
    """Unpaid business listings of the given item types, in rank order."""
    out = [it for it in (res.get("items") or []) if isinstance(it, dict) and it.get("type") in types and not it.get("is_paid")]
    return sorted(out, key=lambda it: it.get("rank_group") or 999)


def local_keywords(args, cfg) -> list:
    kws = args.terms or (cfg.get("local") or {}).get("keywords") or []
    if not kws:
        sys.exit('no keywords: pass them, or add "local": {"keywords": [...]} to site.json')
    return kws


def local_cities(args, cfg) -> list:
    """--loc wins; else every city the offices serve; else seo.location."""
    if args.loc:
        return [args.loc]
    cities = []
    for o in (cfg.get("local") or {}).get("offices") or []:
        for c in o.get("cities") or []:
            if c not in cities:
                cities.append(c)
    return cities or [loc_lang(args, cfg)[0]]


def maps_payload(kw: str, where: dict, lang: str, args) -> list:
    """where = {"location_name": ...} or {"location_coordinate": ...}. Up to 100 results is one charge."""
    return [{"keyword": kw, **where, "language_code": lang, "device": args.device,
             "depth": max(10, min(args.maps_depth, 100))}]


def maps_search(kw: str, where: dict, lang: str, args, out_dir: Path) -> dict:
    d = call(MAPS, maps_payload(kw, where, lang, args), out_dir, args.budget, est=0.002)
    return (result(d) or [{}])[0]


def cmd_maps(args, cfg, out_dir):
    """Google Maps position of the client for each keyword in each city, plus who holds the top spots."""
    ids = client_ids(args, cfg)
    rows = []
    for city in local_cities(args, cfg):
        for kw in local_keywords(args, cfg):
            res = maps_search(kw, {"location_name": city}, loc_lang(args, cfg)[1], args, out_dir)
            found = listings(res)
            mine = next(((it, how) for it in found for how in [is_client(it, ids)] if how), (None, None))
            rows.append({"keyword": kw, "location": city, "client_rank": mine[0].get("rank_group") if mine[0] else None,
                         "matched_by": mine[1], "results_checked": len(found), "top": [biz(it) for it in found[:10]]})
            print(f"{kw} | {city}: client {('#' + str(rows[-1]['client_rank'])) if mine[0] else 'not in the ' + str(len(found)) + ' results checked'}"
                  + (f" (matched by {mine[1]})" if mine[1] and mine[1] != "cid" else ""))
    if not (ids["cid"] or ids["place_id"]):
        print("note: no local.cid in site.json - the client was matched by website domain only. Run `gbp` to find the cid.")
    p = write_json(local_dir() / "maps.json", {"client": ids, "device": args.device, "fetched_at": now_iso(), "results": rows})
    print(f"-> {p}")


def cmd_localpack(args, cfg, out_dir):
    """The local 3-pack on an ordinary Google search: is the client in it, and who is."""
    ids = client_ids(args, cfg)
    rows = []
    for city in local_cities(args, cfg):
        for kw in local_keywords(args, cfg):
            d = call(ORGANIC, [{"keyword": kw, "location_name": city, "language_code": loc_lang(args, cfg)[1],
                                "device": args.device, "depth": 10}], out_dir, args.budget, est=0.004)
            res = (result(d) or [{}])[0]
            pack = listings(res, ("local_pack",))
            mine = next((it for it in pack if is_client(it, ids)), None)
            organic = [it for it in (res.get("items") or []) if it.get("type") == "organic"]
            my_org = next((it.get("rank_absolute") for it in organic if ids["domain"] and _domain(it.get("domain") or it.get("url") or "") == ids["domain"]), None)
            rows.append({"keyword": kw, "location": city, "pack_shown": bool(pack),
                         "client_in_pack": mine is not None, "client_pack_position": (pack.index(mine) + 1) if mine else None,
                         "pack": [biz(it) for it in pack], "client_organic_position": my_org})
            state = "no local pack" if not pack else ("client IN the pack (#%d)" % rows[-1]["client_pack_position"] if mine
                                                      else "client not in the pack")
            print(f"{kw} | {city}: {state}; organic position: {my_org if my_org is not None else '-'}")
    p = write_json(local_dir() / "localpack.json", {"client": ids, "device": args.device, "fetched_at": now_iso(), "results": rows})
    print(f"-> {p}")


def cmd_grid(args, cfg, out_dir):
    """Geo-grid: Google Maps position at every point of a grid around each office, per keyword."""
    ids = client_ids(args, cfg)
    if not (ids["cid"] or ids["place_id"]):
        sys.exit("grid needs the client's Google id: set local.cid in site.json (find it with `gbp`). "
                 "Matching thousands of grid results by domain alone is not reliable enough.")
    try:
        g = local_grid.grid_settings(cfg)
    except ValueError as e:
        sys.exit(f"site.json local.grid: {e}")
    offices = [o for o in ((cfg.get("local") or {}).get("offices") or []) if o.get("lat") is not None and o.get("lng") is not None]
    if args.office:
        offices = [o for o in offices if slugify(o.get("name", "")) == slugify(args.office)]
    if not offices:
        sys.exit("no office with lat/lng in site.json local.offices" + (f" named {args.office!r}" if args.office else ""))
    kws = local_keywords(args, cfg)
    lang = loc_lang(args, cfg)[1]
    plan = []
    for o in offices:
        try:
            pts = local_grid.grid_points(float(o["lat"]), float(o["lng"]), g["size"], g["spacing_km"])
        except ValueError as e:
            sys.exit(f"office {o.get('name', '?')}: {e}")
        plan.append((o, pts))
    # Price only what is not already cached: a re-run inside the cache window is free and must not be refused.
    total = sum(len(pts) for _, pts in plan) * len(kws)
    new = sum(1 for _, pts in plan for kw in kws for p in pts
              if not fresh(cache_file(out_dir, MAPS, maps_payload(kw, {"location_coordinate": local_grid.coordinate(p, g["zoom"])}, lang, args))))
    est = new * 0.002
    print(f"{total} Maps searches ({len(offices)} office(s) x {len(kws)} keyword(s) x {g['size']}x{g['size']} points), "
          f"{new} not cached: up to ${est:.2f}", file=sys.stderr)
    if SPENT["usd"] + est > args.budget:
        sys.exit(f"stopping before any call: the grid could cost ${est:.2f}, over the ${args.budget:.2f} budget "
                 "(raise --budget, use fewer keywords, or a smaller grid in site.json local.grid.size)")
    for o, pts in plan:
        for kw in kws:
            out_pts = []
            for p in pts:
                res = maps_search(kw, {"location_coordinate": local_grid.coordinate(p, g["zoom"])}, lang, args, out_dir)
                found = listings(res)
                mine = next((it for it in found if is_client(it, ids) in ("cid", "place_id")), None)
                out_pts.append({**p, "rank": mine.get("rank_group") if mine else None,
                                "top3": [it.get("title") for it in found[:3]], "results_checked": len(found)})
            data = {"office": o.get("name", "office"), "keyword": kw, "center": {"lat": o["lat"], "lng": o["lng"]},
                    "size": g["size"], "spacing_km": g["spacing_km"], "zoom": g["zoom"], "device": args.device,
                    "fetched_at": now_iso(), "points": out_pts}
            data["summary"] = local_grid.summarize(out_pts)
            s = data["summary"]
            path = write_json(local_dir() / "grid" / f"{slugify(data['office'])}__{slugify(kw)}.json", data)
            print(f"{kw} around {data['office']}: found at {s['found']}/{s['points']} points, top 3 at "
                  f"{round((s['top3_share'] or 0) * 100)}%, average position {s['average_rank_where_found'] or '-'}  -> {path}")
    print("picture: python tools/seo/local_grid.py render")


def gbp_row(it: dict, ids: dict) -> dict:
    rating = it.get("rating") or {}
    addr = it.get("address_info") or {}
    return {"title": it.get("title"), "cid": str(it["cid"]) if it.get("cid") else None, "place_id": it.get("place_id"),
            "category": it.get("category"), "additional_categories": it.get("additional_categories"),
            "rating": rating.get("value"), "reviews": rating.get("votes_count"),
            "address": it.get("address"), "address_info": addr or None, "phone": it.get("phone"), "url": it.get("url"),
            "domain": _domain(it.get("domain") or it.get("url") or "") or None,
            "latitude": it.get("latitude"), "longitude": it.get("longitude"),
            "work_hours": (it.get("work_time") or {}).get("work_hours") if isinstance(it.get("work_time"), dict) else it.get("work_time"),
            "is_claimed": it.get("is_claimed"), "total_photos": it.get("total_photos"),
            "is_client": bool(is_client(it, ids))}


def cmd_gbp(args, cfg, out_dir):
    """Google Business Profile details for each business named (a name, cid:<id> or place_id:<id>)."""
    ids = client_ids(args, cfg)
    terms = args.terms or ([f"cid:{ids['cid']}"] if ids["cid"] else
                           [n for n in [(cfg.get("local") or {}).get("business_name")] if n])
    if not terms:
        sys.exit('name the business, or set local.business_name / local.cid in site.json')
    loc = loc_lang(args, cfg)[0]
    path = local_dir() / "gbp.json"
    have = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"profiles": {}}
    for t in terms:
        d = call(GBP, [{"keyword": t, "location_name": loc, "language_code": loc_lang(args, cfg)[1]}], out_dir, args.budget, est=0.006)
        items = [it for it in ((result(d) or [{}])[0].get("items") or []) if isinstance(it, dict)]
        if not items:
            print(f"{t}: no Business Profile found in {loc}")
            continue
        row = {**gbp_row(items[0], ids), "searched": t, "fetched_at": now_iso()}
        have["profiles"][row["cid"] or slugify(t)] = row
        have["updated"] = now_iso()
        write_json(path, have)          # after every profile: a later error never loses one already paid for
        print(f"{t}: {row['title']} | {row['category']} | rating {row['rating'] if row['rating'] is not None else '-'} "
              f"({row['reviews'] if row['reviews'] is not None else '-'} reviews) | cid {row['cid'] or '-'} | "
              f"claimed {row['is_claimed'] if row['is_claimed'] is not None else '-'}" + (" | THE CLIENT" if row["is_client"] else ""))
        if not ids["cid"] and row["domain"] and row["domain"] == ids["domain"]:
            print(f'  -> its website matches the client. If this is the right business, set "local": {{"cid": "{row["cid"]}"}} in site.json')
    print(f"-> {path}")


def summarize_reviews(items: list, depth: int, months: int = 6) -> dict:
    """Pace, rating and reply rate from the newest reviews. Timestamps look like '2026-11-02 14:05:00 +00:00'.

    Only the newest `depth` reviews are read. When those all fall inside the window, counting them over the whole
    window would understate a busy business: the pace is then measured over the span they actually cover.
    """
    stamps, ratings, replied = [], [], 0
    for it in items:
        r = (it.get("rating") or {}).get("value")
        if isinstance(r, (int, float)):
            ratings.append(r)
        if it.get("owner_answer"):
            replied += 1
        ts = it.get("timestamp")
        if ts:
            try:
                stamps.append(datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc))
            except ValueError:
                pass
    now = datetime.now(timezone.utc)
    window_days = months * 30.4
    recent = [s for s in stamps if (now - s).days <= window_days]
    truncated = bool(stamps) and len(items) >= depth and (now - min(stamps)).days <= window_days
    if truncated:
        span_months = max((now - min(stamps)).days / 30.4, 0.25)
        per_month = round(len(recent) / span_months, 1)
        basis = f"only the newest {len(items)} reviews were read; they cover {span_months:.1f} months"
    else:
        per_month = round(len(recent) / months, 1)
        basis = f"reviews in the last {months} months"
    return {"reviews_read": len(items),
            "average_rating_read": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "reply_rate": round(replied / len(items), 3) if items else None,
            f"reviews_last_{months}_months": len(recent),
            "per_month": per_month, "pace_basis": basis, "pace_truncated": truncated,
            "newest": max(stamps).date().isoformat() if stamps else None,
            "oldest_read": min(stamps).date().isoformat() if stamps else None}


def reviews_payload(term: str, args, cfg) -> list:
    loc, lang = loc_lang(args, cfg)
    return [{"keyword": term, "location_name": loc, "language_code": lang,
             "depth": max(10, min(args.limit, 1000)), "sort_by": "newest"}]


def load_pending(path: Path) -> dict:
    """term -> {"id": task id, "cache": cache file to fill, "posted_at": ...} (an older file held bare ids)."""
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {t: (v if isinstance(v, dict) else {"id": v}) for t, v in raw.items()}


def save_pending(path: Path, pending: dict) -> None:
    if pending:
        write_json(path, pending)
    elif path.exists():
        path.unlink()


def wait_task(task_id: str, wait: int):
    """('ready', answer) | ('queued', None) | ('error', TaskError). Never exits: one bad task must not stop the rest."""
    deadline = time.time() + max(0, wait)
    while True:
        try:
            data = request(REVIEWS_GET + task_id, None, ok=(20000,) + TASK_QUEUED, soft=True)
        except TaskError as e:
            return "error", e
        if (data.get("tasks") or [{}])[0].get("status_code") == 20000:
            return "ready", data
        if time.time() >= deadline:
            return "queued", None
        time.sleep(min(10, max(1, deadline - time.time())))


def cmd_reviews(args, cfg, out_dir):
    """Latest Google reviews for each business (cid:<id>, place_id:<id> or a name): pace, rating and reply rate.

    DataForSEO serves reviews as a queued task, not live. A task is recorded in local/reviews-pending.json the moment
    it is paid for, so nothing paid is ever lost; this waits up to --wait seconds (default 90 - under Claude Code's
    2-minute command limit), and a task still queued is fetched later, free, by running the same command again or
    `reviews --collect`. Results are written after every business.
    """
    ids = client_ids(args, cfg)
    path = local_dir() / "reviews.json"
    pend_path = local_dir() / "reviews-pending.json"
    have = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"businesses": {}}
    pending = load_pending(pend_path)

    if args.collect:
        if not pending:
            sys.exit("nothing pending")
        terms = list(pending)
    else:
        terms = args.terms or ([f"cid:{ids['cid']}"] if ids["cid"] else [])
        if not terms:
            sys.exit("name the businesses (cid:<id> is best), or set local.cid in site.json")

    for term in terms:
        entry = pending.get(term)
        data = None
        if entry is None:
            payload = reviews_payload(term, args, cfg)
            cache = cache_file(out_dir, REVIEWS_POST, payload)
            data = cached(cache, REVIEWS_POST)
            if data is None:
                check_budget(payload[0]["depth"] / 10 * 0.00075 + 0.001, args.budget)
                posted = request(REVIEWS_POST, payload, ok=(20100, 20000))
                spend(posted, REVIEWS_POST)
                task_id = (posted.get("tasks") or [{}])[0].get("id")
                if not task_id:
                    sys.exit("DataForSEO did not return a task id for the reviews request")
                entry = pending[term] = {"id": task_id, "cache": str(cache), "posted_at": now_iso()}
                save_pending(pend_path, pending)        # before waiting: a paid task is on disk whatever happens next
        else:
            print(f"{term}: already requested (task {entry['id']}) - collecting it, not paying again", file=sys.stderr)

        if data is None:
            state, got = wait_task(entry["id"], args.wait)
            if state == "queued":
                print(f"{term}: not ready yet (task {entry['id']}) - run the same command again in a few minutes (no new charge)")
                continue
            if state == "error":
                if got.permanent:
                    pending.pop(term, None)
                    save_pending(pend_path, pending)
                    print(f"{term}: task {entry['id']} failed and was dropped ({got}) - run reviews again to request it anew")
                else:
                    print(f"{term}: could not collect task {entry['id']} ({got}) - kept; try again later")
                continue
            data = got
            if entry.get("cache"):
                c = Path(entry["cache"])
                c.parent.mkdir(parents=True, exist_ok=True)
                c.write_text(json.dumps(data), encoding="utf-8")
            pending.pop(term, None)
            save_pending(pend_path, pending)

        res = (result(data) or [{}])[0]
        items = [it for it in (res.get("items") or []) if isinstance(it, dict)]
        rating = res.get("rating") or {}
        row = {"title": res.get("title"), "cid": str(res["cid"]) if res.get("cid") else None,
               "rating": rating.get("value"), "reviews_total": res.get("reviews_count") or rating.get("votes_count"),
               **summarize_reviews(items, max(10, min(args.limit, 1000))),
               "is_client": bool(is_client(res, ids)) or term == f"cid:{ids['cid']}",
               "searched": term, "fetched_at": now_iso()}
        have["businesses"][row["cid"] or slugify(term)] = row
        have["updated"] = now_iso()
        write_json(path, have)
        print(f"{term}: {row['title'] or '?'} | {row['reviews_total'] if row['reviews_total'] is not None else '-'} reviews, "
              f"rating {row['rating'] if row['rating'] is not None else '-'} | {row['per_month']}/month lately"
              + (f" ({row['pace_basis']})" if row["pace_truncated"] else "")
              + f" | owner replied to {round((row['reply_rate'] or 0) * 100)}% of the {row['reviews_read']} read")
    print(f"-> {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["overview", "ideas", "serp", "ranked", "gap", "score", "locations", "aiview",
                                    "maps", "localpack", "grid", "gbp", "reviews"])
    ap.add_argument("terms", nargs="*")
    ap.add_argument("--loc", help="location_name, e.g. 'Austin,Texas,United States' (default: site.json seo.location)")
    ap.add_argument("--lang", help="language_code (default: site.json seo.language or en)")
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--depth", type=int, default=20)
    ap.add_argument("--device", default="mobile", choices=["mobile", "desktop"])
    ap.add_argument("--mine", help="the client's domain for gap analysis and aiview (default: site.json baseUrl for aiview)")
    ap.add_argument("--budget", type=float, default=2.0, help="max USD this run may spend (default 2.00)")
    ap.add_argument("--cid", help="local: the client's Google cid (default: site.json local.cid)")
    ap.add_argument("--office", help="grid: only this office (its name in site.json local.offices)")
    ap.add_argument("--maps-depth", type=int, default=100, help="maps/grid: Maps results to check, 10-100 (default 100, one charge)")
    ap.add_argument("--wait", type=int, default=90, help="reviews: seconds to wait for the queued task (default 90)")
    ap.add_argument("--collect", action="store_true", help="reviews: fetch tasks left in local/reviews-pending.json")
    args = ap.parse_args()
    # Claude Code reads this through a pipe; on Windows that is cp1252, and a business name with an emoji or a
    # non-Latin letter would crash the run after the paid call. Print UTF-8 and replace what cannot be shown.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    cfg = site_cfg()
    out_dir = site_dir() / "seo"
    if args.cmd not in ("score", "locations", "maps", "localpack", "grid", "gbp", "reviews") and not args.terms:
        sys.exit(f"{args.cmd} needs at least one keyword or domain")
    try:
        globals()["cmd_" + args.cmd](args, cfg, out_dir)
    except Budget as b:
        sys.exit(str(b))
    if SPENT["usd"]:
        print(f"DataForSEO spend this run: ${SPENT['usd']:.4f}", file=sys.stderr)


if __name__ == "__main__":
    main()
