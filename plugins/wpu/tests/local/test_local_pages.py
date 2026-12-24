"""/wpu:local phase 2: tools/seo/local_pages.py (plan, checks, uniqueness gate, build) and scripts/rlocal.ps1
(drafts on the site) against a fake bridge (fake_bridge.py). No network, nothing real is changed.

    python -m unittest discover -s tests/local -v        (from plugins/wpu)
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent.parent
TOOL = PLUGIN / "tools" / "seo" / "local_pages.py"
RLOCAL = PLUGIN / "scripts" / "rlocal.ps1"
sys.path.insert(0, str(HERE))
import fake_bridge  # noqa: E402

CITIES = ["Austin", "Round Rock", "Georgetown"]
OFFICE = {"name": "Austin HQ", "address": "100 Congress Ave, Austin, TX 78701", "phone": "+1 512-555-0100",
          "street": "100 Congress Ave", "locality": "Austin", "region": "TX", "postal_code": "78701", "country": "US",
          "lat": 30.2672, "lng": -97.7431, "hours": [{"days": ["Monday", "Tuesday"], "opens": "08:00", "closes": "17:00"}],
          "cities": [f"{c},Texas,United States" for c in CITIES]}
SITE = {"baseUrl": "https://acmeroofing.example",
        "local": {"business_name": "Acme Roofing", "business_type": "RoofingContractor", "cid": "111", "offices": [OFFICE]}}


def unique(seed: int, n: int = 330) -> str:
    """Text that is different on every page - real local facts would do this; here, numbered words."""
    return " ".join(f"w{seed}x{(i * 7919 + seed * 104729) % 100003}" for i in range(n))


def swapped(city: str) -> str:
    return " ".join(f"Our {city} roofers fixed leak number {i} for neighbours across {city} with care and a warranty."
                    for i in range(30))


def para(text: str) -> str:
    return f"<!-- wp:paragraph -->\n<p>{text}</p>\n<!-- /wp:paragraph -->"


def slug(city: str) -> str:
    return "roof-repair-" + city.lower().replace(" ", "-")


def draft(city: str, seed: int, body: str | None = None, **over) -> dict:
    s = slug(city)
    d = {"slug": s, "title": f"Roof repair in {city}",
         "content": para(f'Roof repair in {city}. See our <a href="/roof-repair/">roof repair</a> service.') + "\n\n"
                    + para(body if body is not None else unique(seed)),
         "excerpt": f"Roof repair for homes in {city}.",
         "faq": [{"q": f"How fast can you reach {city}?", "a": f"Usually the same day in {city}."}],
         "facts_used": [f"{s}-1", f"{s}-2"],
         "seo": {"title": f"Roof Repair {city} | Acme Roofing", "focus_keyword": f"roof repair {city.lower()}",
                 "description": f"Roof repair in {city} from a local crew: inspections, leak repair and storm damage, with a written warranty."}}
    d.update(over)
    return d


def hub_draft(extra: str = "") -> dict:
    return {"slug": "areas-we-serve", "title": "Areas we serve",
            "content": para("We repair roofs across central Texas. " + unique(99, 120)) + extra,
            "seo": {"title": "Areas We Serve | Acme Roofing Central Texas",
                    "description": "The cities our roofers serve from the Austin office, with a page for each and what is different there."}}


class Workspace(unittest.TestCase):
    def setUp(self):
        self.ws = Path(tempfile.mkdtemp(prefix="wpu-local-pages-"))
        self.site = self.ws / "sites" / "acme"
        self.local = self.site / "local"
        self.local.mkdir(parents=True)
        self.write(self.site / "site.json", SITE)

    def tearDown(self):
        shutil.rmtree(self.ws, ignore_errors=True)

    def write(self, path: Path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) if not isinstance(data, str) else data, encoding="utf-8")

    def run_tool(self, *args, expect=0):
        env = {**os.environ, "WPU_WORKSPACE": str(self.ws), "WPU_SITE": "acme", "PYTHONIOENCODING": "utf-8"}
        r = subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, env=env, timeout=120,
                           encoding="utf-8", errors="replace")
        out = r.stdout + r.stderr
        if expect is not None:
            self.assertEqual(r.returncode, expect, msg=out)
        return out

    def plan(self, cities=CITIES, approved=True, **over) -> dict:
        p = {"mode": "client", "approved": False, "hub": {"slug": "areas-we-serve", "title": "Areas we serve", "id": None},
             "parent_hub": False,
             "pages": [{"service": "Roof repair", "city": c, "office": "Austin HQ", "slug": slug(c),
                        "focus_keyword": f"roof repair {c.lower()}", "service_url": "/roof-repair/", "action": "build",
                        "client_listed": True} for c in cities]}
        p.update(over)
        return self.save_plan(p, approved)

    def save_plan(self, p: dict, approve: bool = True) -> dict:
        """Write plan.json; with approve, record the member's approval the way the skill does (local_pages.py approve)."""
        p = {k: v for k, v in p.items() if k not in ("approved", "approved_sha", "approved_at")}
        p["approved"] = False
        self.write(self.local / "plan.json", p)
        if approve:
            self.run_tool("approve")
        return p

    def facts(self, cities=CITIES, n=3, confirmed=True):
        self.write(self.local / "facts.json", {c: [{"id": f"{slug(c)}-{i}", "fact": f"fact {i} about {c}", "source": "client",
                                                    "confirmed": confirmed} for i in range(1, n + 1)] for c in cities})

    def put_draft(self, key: str, d: dict, audit: str | None = "pass"):
        folder = self.local / "pages" / key
        self.write(folder / "page.json", d)
        if audit:
            self.audit(key, audit)

    def audit(self, key: str, verdict="pass"):
        folder = self.local / "pages" / key
        h = hashlib.sha256((folder / "page.json").read_bytes()).hexdigest()
        self.write(folder / "audit.json", {"verdict": verdict, "page_sha": h, "issues": [] if verdict == "pass" else ["fix the FAQ"]})

    def ready_set(self, cities=CITIES):
        self.plan(cities)
        self.facts(cities)
        for i, c in enumerate(cities):
            self.put_draft(slug(c), draft(c, i + 1))
        self.put_draft("_hub", hub_draft())


class Init(Workspace):
    def test_client_list_becomes_the_plan(self):
        csv = self.ws / "list.csv"
        csv.write_text("Service,City,Office,Service_URL\nRoof repair,Round Rock,Austin HQ,/roof-repair/\nGutters,Cedar Park,,\n",
                       encoding="utf-8")
        out = self.run_tool("init", str(csv))
        self.assertIn("2 page(s)", out)
        plan = json.loads((self.local / "plan.json").read_text(encoding="utf-8"))
        self.assertEqual(plan["mode"], "client")
        self.assertFalse(plan["approved"])
        self.assertEqual([p["slug"] for p in plan["pages"]], ["roof-repair-round-rock", "gutters-cedar-park"])
        self.assertTrue(all(p["client_listed"] and p["action"] == "build" for p in plan["pages"]))
        self.assertEqual(plan["pages"][1]["office"], "Austin HQ")       # the only office
        facts = json.loads((self.local / "facts.json").read_text(encoding="utf-8"))
        self.assertEqual(set(facts), {"Round Rock", "Cedar Park"})
        out = self.run_tool("init", str(csv), expect=1)
        self.assertIn("already exists", out)

    def test_unknown_office_is_refused(self):
        csv = self.ws / "list.csv"
        csv.write_text("service,city,office\nRoof repair,Austin,Dallas Branch\n", encoding="utf-8")
        out = self.run_tool("init", str(csv), expect=1)
        self.assertIn('no office called "Dallas Branch"', out)
        self.assertFalse((self.local / "plan.json").exists())


class Check(Workspace):
    def test_ready_set_passes(self):
        self.ready_set()
        out = self.run_tool("check")
        self.assertIn("3 page(s) to build, 3 ready, 0 error(s)", out)
        self.assertTrue((self.local / "pages-report.md").exists())

    def test_too_few_confirmed_facts(self):
        self.plan(["Austin"])
        self.facts(["Austin"], n=3, confirmed=False)
        out = self.run_tool("check", expect=1)
        self.assertIn("Austin has 0 confirmed local fact(s); a page needs 3", out)

    def test_client_list_is_final(self):
        p = self.plan()
        p["pages"][2].update(action="merge", reason="nothing local to say yet")
        self.save_plan(p)
        self.facts()
        out = self.run_tool("check", expect=1)
        self.assertIn("the client asked for this page; it is only merged once they agree", out)
        p["pages"][2]["client_agreed"] = True
        self.save_plan(p)
        self.put_draft("_hub", hub_draft())
        out = self.run_tool("check", expect=1)
        self.assertIn("Georgetown was merged into the areas page but has no section there", out)
        self.put_draft("_hub", hub_draft(para("Georgetown: we cover the whole town from Austin, " + unique(77, 60))))
        out = self.run_tool("check")
        self.assertNotIn("Georgetown was merged", out)

    def test_bad_draft_is_caught(self):
        self.plan(["Austin"])
        self.facts(["Austin"])
        bad = draft("Austin", 1,
                    body=unique(1) + " Call 512-555-0999 today. We are guaranteed #1 on Google in {city}. [[CONFIRM: years]]",
                    facts_used=["roof-repair-austin-1", "made-up"])
        bad["content"] += '\n<!-- wp:paragraph -->\n<h1>Second title</h1><iframe src="https://www.google.com/maps/embed"></iframe>'
        self.put_draft(slug("Austin"), bad)
        out = self.run_tool("check", expect=1)
        for msg in ("[[CONFIRM]] marker", 'template placeholder "{city}"', "promises a ranking or result",
                    "<iframe> in the content", "an <h1> in the content", "phone 512-555-0999 is not the serving office's",
                    'facts_used "made-up" is not a fact for Austin', "uses 1 confirmed local fact(s)",
                    "block markup is unbalanced"):
            self.assertIn(msg, out)

    def test_office_phone_in_any_format_is_fine(self):
        self.plan(["Austin"])
        self.facts(["Austin"])
        self.put_draft(slug("Austin"), draft("Austin", 1, body=unique(1) + " Call (512) 555-0100 or +15125550100."))
        out = self.run_tool("check")
        self.assertNotIn("is not the serving office", out)

    def test_thin_page(self):
        self.plan(["Austin"])
        self.facts(["Austin"])
        self.put_draft(slug("Austin"), draft("Austin", 1, body=unique(1, 120)))
        out = self.run_tool("check", expect=1)
        self.assertIn("too few to say anything specific about Austin", out)

    def test_uniqueness_gate_blocks_a_city_swap(self):
        self.ready_set(["Round Rock", "Georgetown"])
        self.put_draft(slug("Round Rock"), draft("Round Rock", 1, body=swapped("Round Rock")))
        self.put_draft(slug("Georgetown"), draft("Georgetown", 2, body=swapped("Georgetown")))
        out = self.run_tool("check", expect=1)
        self.assertRegex(out, r"pages/roof-repair-(round-rock|georgetown): \d+% the same 5-word phrases as pages/roof-repair-")
        self.run_tool("build", expect=1)

    def test_draft_changed_after_the_independent_check(self):
        self.ready_set(["Austin"])
        d = draft("Austin", 1)
        d["title"] = "Roof repair in Austin, Texas"
        self.put_draft(slug("Austin"), d, audit=None)       # page.json changed, the old audit.json stays
        out = self.run_tool("check")
        self.assertIn("changed after the local-auditor's check", out)
        self.assertIn("0 ready", out)
        self.audit(slug("Austin"), "fix")
        out = self.run_tool("check")
        self.assertIn("the local-auditor asked for changes: fix the FAQ", out)

    def test_same_slug_or_keyword_twice(self):
        p = self.plan(["Austin", "Round Rock"])
        p["pages"][1].update(slug="roof-repair-austin", focus_keyword="Roof Repair Austin")
        self.save_plan(p)
        self.facts()
        out = self.run_tool("check", expect=1)
        self.assertIn('slug "roof-repair-austin" is also used by', out)
        self.assertIn('focus keyword "roof repair austin" is also on', out)

    def test_normal_numbers_and_warranties_are_not_errors(self):
        self.plan(["Austin"])
        self.facts(["Austin"])
        self.put_draft(slug("Austin"), draft("Austin", 1, body=unique(1) + " We cover ZIP codes 78701 78702 and 78703, "
                       "have roofed here since 1998 2004 2011 storms, and every job has a 10-year workmanship guarantee."))
        out = self.run_tool("check")
        self.assertNotIn("phone", out.split("report:")[0])
        self.assertNotIn("promises", out)

    def test_wrong_phone_in_a_call_link(self):
        self.plan(["Austin"])
        self.facts(["Austin"])
        self.put_draft(slug("Austin"), draft("Austin", 1, body=unique(1) + ' <a href="tel:+15125550199">call us</a>'))
        out = self.run_tool("check", expect=1)
        self.assertIn("phone +15125550199 is not the serving office's", out)

    def test_local_seven_digit_numbers(self):
        self.plan(["Austin"])
        self.facts(["Austin"])
        self.put_draft(slug("Austin"), draft("Austin", 1, body=unique(1) + " Call 555-0199 any time. Our office line is "
                       "555-0100 and roofs here run 100-1500 square feet."))
        out = self.run_tool("check", expect=1)
        self.assertIn("phone 555-0199 is not the serving office's", out)
        self.assertNotIn("555-0100 is not", out)          # the office's own number, without its area code
        self.assertNotIn("100-1500", out)

    def test_hub_with_a_stray_phone(self):
        self.ready_set()
        self.put_draft("_hub", hub_draft(para("Call 512-555-0777 for anywhere we serve.")))
        out = self.run_tool("check", expect=1)
        self.assertIn("pages/_hub: phone 512-555-0777 is not one of the business's numbers", out)

    def test_page_removed_from_the_client_list(self):
        csv = self.ws / "list.csv"
        csv.write_text("service,city\nRoof repair,Austin\nRoof repair,Round Rock\n", encoding="utf-8")
        self.run_tool("init", str(csv))
        p = json.loads((self.local / "plan.json").read_text(encoding="utf-8"))
        p["pages"] = p["pages"][:1]
        self.save_plan(p)
        out = self.run_tool("check", expect=1)
        self.assertIn("the client asked for Roof repair in Round Rock; it is missing from the plan", out)

    def test_plan_changed_after_approval(self):
        self.ready_set()
        p = json.loads((self.local / "plan.json").read_text(encoding="utf-8"))
        p["pages"][0]["slug"] = "roofing-austin"
        self.write(self.local / "plan.json", p)                # approved stays true, the fingerprint no longer matches
        out = self.run_tool("check", expect=1)
        self.assertIn("plan.json changed after it was approved", out)
        self.run_tool("build", expect=1)
        p["approved"] = "yes"
        self.write(self.local / "plan.json", p)
        out = self.run_tool("build", expect=1)
        self.assertIn("not approved", out)

    def test_a_pass_with_open_issues_is_not_a_pass(self):
        self.ready_set(["Austin"])
        folder = self.local / "pages" / slug("Austin")
        a = json.loads((folder / "audit.json").read_text(encoding="utf-8"))
        a["issues"] = ["the year 2009 is not a confirmed fact"]
        self.write(folder / "audit.json", a)
        out = self.run_tool("check")
        self.assertIn("0 ready", out)


class Build(Workspace):
    def manifest(self) -> dict:
        runs = sorted((self.local / "build").glob("*/manifest.json"))
        return json.loads(runs[-1].read_text(encoding="utf-8"))

    def test_unapproved_plan_is_not_built(self):
        self.ready_set()
        self.plan(approved=False)
        out = self.run_tool("build", expect=1)
        self.assertIn("not approved", out)
        self.assertFalse((self.local / "build").exists())

    def test_build_adds_office_faq_links_and_schema(self):
        self.ready_set()
        out = self.run_tool("build", "--run", "r1")
        self.assertIn("3 location page(s), the areas page", out)
        m = self.manifest()
        self.assertEqual(m["hub"]["action"], "create")
        page = next(p for p in m["pages"] if p["slug"] == "roof-repair-round-rock")
        c = page["content"]
        self.assertIn('<a href="tel:+15125550100">+1 512-555-0100</a>', c)
        self.assertIn("https://www.google.com/maps?cid=111", c)
        self.assertIn("How fast can you reach Round Rock?", c)
        self.assertIn('<a href="/areas-we-serve/">Areas we serve</a>', c)
        types = [n["@type"] for n in page["seo"]["schema"]]
        self.assertEqual(types, ["RoofingContractor", "Service", "FAQPage", "BreadcrumbList"])
        biz = page["seo"]["schema"][0]
        self.assertEqual(biz["address"]["postalCode"], "78701")
        self.assertEqual(biz["telephone"], "+1 512-555-0100")
        svc = page["seo"]["schema"][1]
        self.assertEqual(svc["areaServed"]["name"], "Round Rock")
        self.assertEqual(svc["provider"]["@id"], biz["@id"])
        faq = page["seo"]["schema"][2]["mainEntity"][0]
        self.assertEqual(faq["name"], "How fast can you reach Round Rock?")      # schema = the visible FAQ
        self.assertEqual(page["seo"]["focus_keyword"], "roof repair round rock")
        for s in ("roof-repair-austin", "roof-repair-round-rock", "roof-repair-georgetown"):
            self.assertIn(f'href="/{s}/"', m["hub"]["content"])
        self.assertTrue((self.local / "build" / "r1" / "preview" / "roof-repair-austin.html").exists())

    def test_skip_schema_and_cap(self):
        self.ready_set()
        out = self.run_tool("build", "--max", "2", "--skip-schema", "BreadcrumbList,LocalBusiness", "--run", "r1")
        self.assertIn("1 more next run (cap 2)", out)
        m = self.manifest()
        self.assertEqual(len(m["pages"]), 2)
        self.assertEqual([n["@type"] for n in m["pages"][0]["seo"]["schema"]], ["Service", "FAQPage"])
        self.assertEqual(m["pages"][0]["seo"]["schema"][0]["provider"]["name"], "Acme Roofing")
        self.run_tool("build", "--skip-schema", "Organization", expect=2)

    def test_next_run_skips_built_pages_and_updates_the_areas_page(self):
        self.ready_set()
        self.run_tool("build", "--max", "2", "--run", "r1")
        first = self.manifest()
        self.write(self.local / "build" / "r1" / "receipt.json", {"run": "r1", "created": [
            {"slug": "areas-we-serve", "id": 900}, *({"slug": p["slug"], "id": 901 + i} for i, p in enumerate(first["pages"]))]})
        self.run_tool("build", "--run", "r2")
        m = self.manifest()
        self.assertEqual([p["slug"] for p in m["pages"]], ["roof-repair-georgetown"])
        self.assertEqual((m["hub"]["action"], m["hub"]["id"]), ("update", 900))
        for s in ("roof-repair-austin", "roof-repair-round-rock", "roof-repair-georgetown"):
            self.assertIn(f'href="/{s}/"', m["hub"]["content"])

    def test_client_hub_is_left_alone(self):
        self.ready_set()
        self.plan(hub={"slug": "service-areas", "title": "Service areas", "id": 42}, parent_hub=True)
        shutil.rmtree(self.local / "pages" / "_hub")
        out = self.run_tool("build", "--run", "r1")
        self.assertIn("is the client's own page (id 42, expected at /service-areas/", out)
        m = self.manifest()
        self.assertEqual(m["hub"]["action"], "manual")
        self.assertEqual(m["pages"][0]["path"], "/service-areas/roof-repair-austin/")

    def test_wordpress_in_a_sub_folder(self):
        cfg = json.loads(json.dumps(SITE))
        cfg["baseUrl"] = "https://acmeroofing.example/site"
        self.write(self.site / "site.json", cfg)
        self.ready_set()
        self.run_tool("build", "--run", "r1")
        m = self.manifest()
        self.assertIn('<a href="/site/areas-we-serve/">', m["pages"][0]["content"])
        self.assertIn('href="/site/roof-repair-austin/"', m["hub"]["content"])
        self.assertEqual(m["pages"][0]["path"], "/roof-repair-austin/")
        crumbs = m["pages"][0]["seo"]["schema"][-1]["itemListElement"]
        self.assertEqual(crumbs[-1]["item"], "https://acmeroofing.example/site/roof-repair-austin/")


@unittest.skipUnless(shutil.which("powershell"), "needs Windows PowerShell")
class Push(Workspace):
    """scripts/rlocal.ps1 against the fake bridge."""

    def setUp(self):
        super().setUp()
        self.bridge = fake_bridge.Bridge([{"id": 7, "slug": "about", "title": "About", "status": "publish"}])
        self.srv = fake_bridge.serve(self.bridge)
        cfg = json.loads(json.dumps(SITE))
        cfg["remote"] = {"url": f"http://127.0.0.1:{self.srv.server_address[1]}", "auth": "key", "key": fake_bridge.KEY}
        self.write(self.site / "site.json", cfg)
        self.ready_set()
        self.run_tool("build", "--run", "r1")
        self.mf = self.local / "build" / "r1" / "manifest.json"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def ps(self, *args, expect=0):
        env = {**os.environ, "WPU_WORKSPACE": str(self.ws), "WPU_SITE": "acme"}
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(RLOCAL), *args],
                           capture_output=True, text=True, env=env, timeout=180, encoding="utf-8", errors="replace")
        out = r.stdout + r.stderr
        if expect is not None:
            self.assertEqual(r.returncode, expect, msg=out)
        return out

    def writes(self):
        return [c for c in self.bridge.calls if c.get("method") != "GET"
                and (c["apply"] or c["path"].endswith("/seo") or c["path"].endswith("/rollback"))]

    def receipt(self):
        return json.loads((self.local / "build" / "r1" / "receipt.json").read_text(encoding="utf-8-sig"))

    def test_dry_run_changes_nothing(self):
        out = self.ps("push", str(self.mf))
        self.assertIn("DRY RUN", out)
        self.assertIn("/roof-repair-austin/", out)
        self.assertEqual(self.writes(), [])

    def test_taken_slug_is_refused_before_anything_is_created(self):
        self.bridge.pages[8] = {"id": 8, "slug": "roof-repair-austin", "title": "Old", "status": "draft"}
        out = self.ps("push", str(self.mf), "apply", expect=1)
        self.assertIn("slug roof-repair-austin is already used by page #8, draft", out)
        self.assertEqual(self.writes(), [])

    def test_apply_publish_and_undo(self):
        out = self.ps("push", str(self.mf), "apply")
        self.assertIn("Drafts only", out)
        creates = [c["body"]["args"] for c in self.bridge.calls if c["body"].get("tool") == "content_create"]
        self.assertEqual([a["slug"] for a in creates][0], "areas-we-serve")          # the areas page first
        self.assertEqual(len(creates), 4)
        self.assertTrue(all(a["status"] == "draft" and a["post_type"] == "page" for a in creates))
        r = self.receipt()
        ids = [c["id"] for c in r["created"]]
        self.assertEqual(len(ids), 4)
        self.assertTrue(all(self.bridge.pages[i]["status"] == "draft" for i in ids))
        # SEO fields and schema for every page we made, schema as a list of nodes
        self.assertEqual(sorted(self.bridge.seo), sorted(ids))
        page_id = next(c["id"] for c in r["created"] if c["slug"] == "roof-repair-austin")
        self.assertEqual(self.bridge.seo[page_id]["focus_keyword"], "roof repair austin")
        self.assertEqual(self.bridge.seo[page_id]["schema"][1]["@type"], "Service")

        # a second apply creates nothing new
        n = len(self.bridge.calls)
        self.ps("push", str(self.mf), "apply")
        self.assertFalse([c for c in self.bridge.calls[n:] if c.get("method") != "GET" and (c["apply"] or c["path"].endswith("/seo"))])

        out = self.ps("publish", str(self.mf))
        self.assertIn("Dry run", out)
        self.assertTrue(all(self.bridge.pages[i]["status"] == "draft" for i in ids))
        self.ps("publish", str(self.mf), "apply")
        self.assertTrue(all(self.bridge.pages[i]["status"] == "publish" for i in ids))

        self.ps("undo", str(self.mf), "apply")
        self.assertTrue(all(self.bridge.pages[i]["status"] == "trash" for i in ids))
        self.assertEqual(self.bridge.backups, {})                                # SEO rolled back
        self.assertTrue(all(c.get("undone") for c in self.receipt()["created"]))
        self.assertEqual(self.bridge.pages[7]["status"], "publish")              # the client's own page untouched

    def test_stops_halfway_and_resumes(self):
        self.bridge.fail_create_on = "roof-repair-round-rock"
        out = self.ps("push", str(self.mf), "apply", expect=1)
        self.assertIn("content_create failed", out)
        done = [c["slug"] for c in self.receipt()["created"]]
        self.assertIn("areas-we-serve", done)
        self.assertNotIn("roof-repair-round-rock", done)
        self.bridge.fail_create_on = None
        self.ps("push", str(self.mf), "apply")
        slugs = [c["body"]["args"]["slug"] for c in self.bridge.calls if c["body"].get("tool") == "content_create" and c["apply"]]
        self.assertEqual(len(slugs), len(set(slugs)) + 1)     # only the failed one was sent twice
        self.assertEqual(len(self.receipt()["created"]), 4)
        live = [p["slug"] for p in self.bridge.pages.values() if p["status"] != "trash"]
        self.assertEqual(len(live), len(set(live)))            # no "-2" duplicates

    def test_lost_answer_is_recovered_not_duplicated(self):
        self.bridge.lose_answer_on = "roof-repair-round-rock"
        out = self.ps("push", str(self.mf), "apply", expect=1)
        self.assertIn("HTTP 502", out)
        self.assertEqual([p["slug"] for p in self.receipt()["pending"]], ["roof-repair-round-rock"])
        out = self.ps("push", str(self.mf), "apply")
        self.assertIn("recovered", out)
        live = [p["slug"] for p in self.bridge.pages.values() if p["status"] != "trash"]
        self.assertEqual(live.count("roof-repair-round-rock"), 1)          # made once, not twice
        r = self.receipt()
        self.assertEqual(r["pending"], [])
        rr = next(c for c in r["created"] if c["slug"] == "roof-repair-round-rock")
        self.assertTrue(rr["change_id"])
        self.assertIn(rr["id"], self.bridge.seo)                           # and it got its SEO fields
        self.ps("undo", str(self.mf), "apply")
        self.assertEqual(self.bridge.pages[rr["id"]]["status"], "trash")   # and undo removes it

    def test_areas_page_seo_comes_back_after_a_lost_answer(self):
        shutil.rmtree(self.local / "build")
        self.run_tool("build", "--max", "2", "--run", "a")
        a = self.local / "build" / "a" / "manifest.json"
        self.ps("push", str(a), "apply")
        self.ps("publish", str(a), "apply")
        hub_id = next(c["id"] for c in json.loads((a.parent / "receipt.json").read_text(encoding="utf-8-sig"))["created"]
                      if c["slug"] == "areas-we-serve")
        # the member has since edited the areas page's SEO fields by hand
        self.bridge.seo[hub_id] = {"title": "Where we work | Acme", "description": "Hand-written by the member.",
                                   "focus_keyword": "roofing central texas", "schema": None}
        member = dict(self.bridge.seo[hub_id])

        self.run_tool("build", "--run", "b")
        b = self.local / "build" / "b" / "manifest.json"
        self.ps("push", str(b), "apply")
        self.bridge.lose_seo_answer = True
        out = self.ps("publish", str(b), "apply", expect=1)
        self.assertIn("HTTP 502", out)
        self.assertNotEqual(self.bridge.seo[hub_id]["title"], member["title"])    # the write happened, the answer was lost
        self.ps("publish", str(b), "apply")                                         # a re-run finishes the SEO step
        self.assertEqual(self.bridge.seo[hub_id]["schema"][0]["@type"], "BreadcrumbList")

        self.ps("undo", str(b), "apply")
        self.assertEqual(self.bridge.seo[hub_id], member)                           # the member's values, not ours

    def test_wrong_site_is_refused(self):
        m = json.loads(self.mf.read_text(encoding="utf-8"))
        m["site"] = "other"
        self.write(self.mf, m)
        out = self.ps("push", str(self.mf), "apply", expect=1)
        self.assertIn("this build is for site 'other'", out)
        self.assertEqual(self.writes(), [])

    def test_areas_page_gets_its_one_node_schema(self):
        self.ps("push", str(self.mf), "apply")
        hub_id = next(c["id"] for c in self.receipt()["created"] if c["slug"] == "areas-we-serve")
        self.assertEqual([n["@type"] for n in self.bridge.seo[hub_id]["schema"]], ["BreadcrumbList"])

    def test_no_seo_plugin(self):
        self.bridge.seo_plugin = "none"
        out = self.ps("push", str(self.mf), expect=1)
        self.assertIn("no SEO plugin the bridge can write to", out)
        self.assertEqual(self.writes(), [])

    def test_slug_used_by_an_image(self):
        self.bridge.media.append({"id": 300, "title": "Roof Repair Austin", "slug": "roof-repair-austin"})
        out = self.ps("push", str(self.mf), "apply", expect=1)
        self.assertIn("already used by an image or file in the Media Library (#300", out)
        self.assertEqual(self.writes(), [])

    def test_publish_stops_when_wordpress_changes_the_address(self):
        self.ps("push", str(self.mf), "apply")
        self.bridge.pages[99] = {"id": 99, "slug": "roof-repair-austin", "title": "Made meanwhile", "status": "publish", "parent": 0}
        out = self.ps("publish", str(self.mf), "apply", expect=1)
        self.assertIn("WordPress changed its address", out)
        self.assertIn("roof-repair-austin-2", out)

    def test_client_hub_in_another_place_is_refused(self):
        self.bridge.pages[42] = {"id": 42, "slug": "service-areas", "title": "Service areas", "status": "publish", "parent": 0}
        shutil.rmtree(self.local / "build")
        self.plan(hub={"slug": "areas-we-serve", "title": "Areas we serve", "id": 42})
        self.run_tool("build", "--run", "r1")
        out = self.ps("push", str(self.mf), expect=1)
        self.assertIn("is at https://acmeroofing.example/service-areas/, but the pages link to /areas-we-serve/", out)

    def test_second_build_changes_the_live_areas_page_only_at_publish(self):
        shutil.rmtree(self.local / "build")
        self.run_tool("build", "--max", "2", "--run", "a")
        a = self.local / "build" / "a" / "manifest.json"
        self.ps("push", str(a), "apply")
        self.ps("publish", str(a), "apply")
        hub_id = next(c["id"] for c in json.loads((a.parent / "receipt.json").read_text(encoding="utf-8-sig"))["created"]
                      if c["slug"] == "areas-we-serve")
        live = self.bridge.pages[hub_id]["content"]
        self.assertNotIn("roof-repair-georgetown", live)

        self.run_tool("build", "--run", "b")
        b = self.local / "build" / "b" / "manifest.json"
        self.ps("push", str(b), "apply")
        self.assertEqual(self.bridge.pages[hub_id]["content"], live)            # nothing public changed at push
        out = self.ps("undo", str(a), "apply", expect=1)
        self.assertIn("build(s) b still have pages that link to it", out)

        n = len(self.bridge.calls)
        self.ps("publish", str(b), "apply")
        self.assertIn('href="/roof-repair-georgetown/"', self.bridge.pages[hub_id]["content"])
        order = [(c["body"]["args"].get("id"), c["body"]["args"].get("status", "content"))
                 for c in self.bridge.calls[n:] if c["body"].get("tool") == "content_update"]
        geo = next(c["id"] for c in json.loads((b.parent / "receipt.json").read_text(encoding="utf-8-sig"))["created"])
        self.assertEqual(order, [(geo, "publish"), (hub_id, "content")])         # the page is live before the link to it

        self.ps("undo", str(b), "apply")
        self.assertNotIn("roof-repair-georgetown", self.bridge.pages[hub_id]["content"])   # the areas page is put back
        self.ps("undo", str(a), "apply")
        self.assertEqual(self.bridge.pages[hub_id]["status"], "trash")


if __name__ == "__main__":
    unittest.main()
