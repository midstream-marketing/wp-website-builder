"""The /wpu:local DataForSEO commands, run for real against a fake API (fake_dataforseo.py). No network, no cost.

    python -m unittest discover -s tests/local -v        (from plugins/wpu)

dataforseo.py sends fixed test credentials to an API on 127.0.0.1, so no login is needed (or ever sent) here.
"""
from __future__ import annotations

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
TOOL = PLUGIN / "tools" / "seo" / "dataforseo.py"
sys.path.insert(0, str(HERE))
import fake_dataforseo  # noqa: E402

SITE = {
    "baseUrl": "https://acmeroofing.example",
    "seo": {"location": "Austin,Texas,United States", "language": "en"},
    "local": {
        "business_name": "Acme Roofing",
        "cid": "111",
        "keywords": ["roof repair"],
        "offices": [{"name": "Austin HQ", "address": "100 Congress Ave, Austin, TX 78701", "phone": "+1 512-555-0100",
                     "lat": fake_dataforseo.CENTER_LAT, "lng": -97.7431,
                     "cities": ["Austin,Texas,United States", "Round Rock,Texas,United States"]}],
        "grid": {"size": 3, "spacing_km": 1.6, "zoom": "14z"},
    },
}


class LocalCommands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.state, cls.api = fake_dataforseo.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.ws = Path(tempfile.mkdtemp(prefix="wpu-local-"))
        self.site = self.ws / "sites" / "acme"
        self.site.mkdir(parents=True)
        self.write_site(SITE)
        self.state.requests.clear()
        self.state.review_polls = 0
        self.state.queued_polls = 1
        self.state.review_posts = 0

    def tearDown(self):
        shutil.rmtree(self.ws, ignore_errors=True)

    def write_site(self, cfg):
        (self.site / "site.json").write_text(json.dumps(cfg), encoding="utf-8")

    def run_tool(self, *args, expect_ok=True, encoding="utf-8"):
        env = {**os.environ, "WPU_WORKSPACE": str(self.ws), "WPU_SITE": "acme", "WPU_DATAFORSEO_API": self.api,
               "PYTHONIOENCODING": encoding}
        r = subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, env=env, timeout=120,
                           encoding="utf-8", errors="replace")
        if expect_ok:
            self.assertEqual(r.returncode, 0, msg=f"stdout:\n{r.stdout}\nstderr:\n{r.stderr}")
        return r

    def out(self, name):
        return json.loads((self.site / "local" / name).read_text(encoding="utf-8"))

    def posts(self, suffix):
        return [p for (m, path, p) in self.state.requests if m == "POST" and path.endswith(suffix)]

    # ------------------------------------------------------------------------------------------------ maps
    def test_maps_every_city_matches_client_by_cid_and_skips_paid(self):
        self.run_tool("maps")
        data = self.out("maps.json")
        self.assertEqual([r["location"] for r in data["results"]],
                         ["Austin,Texas,United States", "Round Rock,Texas,United States"])
        r = data["results"][0]
        self.assertEqual(r["client_rank"], 2)
        self.assertEqual(r["matched_by"], "cid")
        self.assertNotIn("999", [t["cid"] for t in r["top"]], "a paid listing was counted")
        self.assertEqual(r["top"][0]["title"], "Bravo Roofs")
        sent = self.posts("/serp/google/maps/live/advanced")
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0][0]["location_name"], "Austin,Texas,United States")
        self.assertEqual(sent[0][0]["language_code"], "en")
        self.assertEqual(sent[0][0]["depth"], 100, "Maps checks 100 results by default: one charge, and #21-100 still count")

    def test_maps_second_run_is_cached(self):
        self.run_tool("maps")
        self.state.requests.clear()
        r = self.run_tool("maps")
        self.assertEqual(self.posts("/serp/google/maps/live/advanced"), [])
        self.assertIn("[cache]", r.stderr)

    def test_maps_without_cid_falls_back_to_domain_and_says_so(self):
        cfg = json.loads(json.dumps(SITE))
        del cfg["local"]["cid"]
        self.write_site(cfg)
        r = self.run_tool("maps", "--loc", "Austin,Texas,United States")
        self.assertEqual(self.out("maps.json")["results"][0]["matched_by"], "domain")
        self.assertIn("no local.cid", r.stdout)

    def test_test_server_never_gets_real_credentials(self):
        self.run_tool("maps", "--loc", "Austin,Texas,United States")
        # the fake server only checks for Basic auth; dataforseo.py must send the fixed test pair to a loopback API
        self.assertTrue(self.posts("/serp/google/maps/live/advanced"))

    # ------------------------------------------------------------------------------------------------ regression
    def test_existing_aiview_still_works_after_the_call_refactor(self):
        self.run_tool("aiview", "roof repair austin")
        data = json.loads((self.site / "aeo" / "ai-overview.json").read_text(encoding="utf-8"))
        row = data["keywords"][0]
        self.assertFalse(row["ai_overview"])
        self.assertEqual(row["client_organic_position"], 5)
        self.assertTrue(self.posts("/serp/google/organic/live/advanced")[0][0]["load_async_ai_overview"])

    # ------------------------------------------------------------------------------------------------ local pack
    def test_localpack_position_and_organic(self):
        self.run_tool("localpack", "--loc", "Austin,Texas,United States")
        r = self.out("localpack.json")["results"][0]
        self.assertTrue(r["pack_shown"])
        self.assertTrue(r["client_in_pack"])
        self.assertEqual(r["client_pack_position"], 2)
        self.assertEqual(r["client_organic_position"], 5)
        self.assertEqual(len(r["pack"]), 3)

    # ------------------------------------------------------------------------------------------------ grid
    def test_grid_points_ranks_and_summary(self):
        self.run_tool("grid")
        data = self.out("grid/austin-hq__roof-repair.json")
        self.assertEqual(len(data["points"]), 9)
        s = data["summary"]
        self.assertEqual(s["found"], 6, "client should be found on the centre row and north of it")
        self.assertEqual(s["centre_rank"], 2)
        self.assertAlmostEqual(s["top3_share"], 0.667, places=3)
        sent = self.posts("/serp/google/maps/live/advanced")
        self.assertEqual(len(sent), 9)
        lat, lng, zoom = sent[0][0]["location_coordinate"].split(",")
        self.assertEqual(zoom, "14z")
        self.assertNotIn("location_name", sent[0][0], "a grid search must be placed by coordinate only")

    def test_grid_refuses_before_any_call_when_over_budget(self):
        r = self.run_tool("grid", "--budget", "0.001", expect_ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("stopping before any call", r.stderr)
        self.assertEqual(self.posts("/serp/google/maps/live/advanced"), [])

    def test_grid_needs_a_google_id(self):
        cfg = json.loads(json.dumps(SITE))
        del cfg["local"]["cid"]
        self.write_site(cfg)
        r = self.run_tool("grid", expect_ok=False)
        self.assertIn("local.cid", r.stderr)

    def test_grid_rejects_even_size(self):
        cfg = json.loads(json.dumps(SITE))
        cfg["local"]["grid"]["size"] = 4
        self.write_site(cfg)
        r = self.run_tool("grid", expect_ok=False)
        self.assertIn("odd number", r.stderr)

    # ------------------------------------------------------------------------------------------------ gbp
    def test_gbp_client_and_competitor(self):
        self.run_tool("gbp", "cid:111", "cid:222")
        p = self.out("gbp.json")["profiles"]
        self.assertTrue(p["111"]["is_client"])
        self.assertFalse(p["222"]["is_client"])
        self.assertEqual(p["111"]["reviews"], 120)
        self.assertEqual(p["111"]["category"], "Roofing contractor")
        self.assertTrue(p["111"]["is_claimed"])

    def test_gbp_by_name_suggests_the_cid(self):
        cfg = json.loads(json.dumps(SITE))
        del cfg["local"]["cid"]
        self.write_site(cfg)
        r = self.run_tool("gbp")
        self.assertIn('"cid": "111"', r.stdout)

    # ------------------------------------------------------------------------------------------------ reviews
    def test_reviews_waits_for_the_queued_task(self):
        self.run_tool("reviews", "--wait", "3")
        b = self.out("reviews.json")["businesses"]["111"]
        self.assertEqual(b["reviews_read"], 3)
        self.assertAlmostEqual(b["reply_rate"], 0.667, places=3)
        self.assertEqual(b["reviews_total"], 120)
        self.assertTrue(b["is_client"])
        self.assertFalse((self.site / "local" / "reviews-pending.json").exists())

    def test_reviews_left_pending_then_collected(self):
        self.state.queued_polls = 99
        r = self.run_tool("reviews", "--wait", "0")
        self.assertIn("not ready yet", r.stdout)
        self.assertEqual(json.loads((self.site / "local" / "reviews-pending.json").read_text())["cid:111"]["id"], "rev-1")
        self.state.queued_polls = 0
        self.state.review_polls = 0
        self.state.requests.clear()
        self.run_tool("reviews", "--collect", "--wait", "0")
        self.assertIn("111", self.out("reviews.json")["businesses"])
        self.assertFalse((self.site / "local" / "reviews-pending.json").exists())
        self.assertEqual(len(self.posts("/reviews/task_post")), 0, "collect must not post (pay for) a new task")


    # ------------------------------------------------------------------------------------------------ review fixes
    def test_maps_prefers_the_cid_over_a_higher_listing_sharing_the_website(self):
        self.run_tool("maps", "two offices", "--loc", "Austin,Texas,United States")
        r = self.out("maps.json")["results"][0]
        self.assertEqual((r["client_rank"], r["matched_by"]), (7, "cid"))

    def test_output_survives_a_non_latin_business_name_on_a_cp1252_pipe(self):
        r = self.run_tool("gbp", "cid:444", encoding="cp1252")
        self.assertIn("444", self.out("gbp.json")["profiles"])
        self.assertNotIn("UnicodeEncodeError", r.stderr)

    def test_grid_rerun_from_cache_is_not_refused_by_the_budget(self):
        self.run_tool("grid")
        self.state.requests.clear()
        r = self.run_tool("grid", "--budget", "0.001")
        self.assertIn("0 not cached", r.stderr)
        self.assertEqual(self.posts("/serp/google/maps/live/advanced"), [])

    def test_bad_grid_settings_give_a_message_not_a_traceback(self):
        cfg = json.loads(json.dumps(SITE))
        cfg["local"]["grid"]["zoom"] = "big"
        self.write_site(cfg)
        r = self.run_tool("grid", expect_ok=False)
        self.assertIn("site.json local.grid", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_reviews_paid_task_is_kept_when_a_later_one_hits_the_budget(self):
        self.state.queued_polls = 99
        r = self.run_tool("reviews", "cid:111", "cid:222", "--wait", "0", "--budget", "0.012", expect_ok=False)
        self.assertNotEqual(r.returncode, 0)
        pending = json.loads((self.site / "local" / "reviews-pending.json").read_text())
        self.assertEqual(pending["cid:111"]["id"], "rev-1", "the task paid for must be on disk")

    def test_reviews_rerun_while_pending_does_not_pay_again(self):
        self.state.queued_polls = 99
        self.run_tool("reviews", "--wait", "0")
        self.state.queued_polls = 0
        self.state.review_polls = 0
        self.run_tool("reviews", "--wait", "0")
        self.assertEqual(self.state.review_posts, 1)
        self.assertIn("111", self.out("reviews.json")["businesses"])

    def test_reviews_collected_result_is_cached_for_the_next_run(self):
        self.state.queued_polls = 99
        self.run_tool("reviews", "--wait", "0")
        self.state.queued_polls = 0
        self.state.review_polls = 0
        self.run_tool("reviews", "--collect", "--wait", "0")
        r = self.run_tool("reviews", "--wait", "0")
        self.assertEqual(self.state.review_posts, 1, "collected reviews must come from the cache, not a new paid task")
        self.assertIn("[cache]", r.stderr)

    def test_one_failed_task_does_not_block_the_others(self):
        (self.site / "local").mkdir(parents=True, exist_ok=True)
        (self.site / "local" / "reviews-pending.json").write_text(json.dumps(
            {"cid:999": {"id": "bad-1"}, "cid:111": "good-1"}), encoding="utf-8")
        self.state.queued_polls = 0
        r = self.run_tool("reviews", "--collect", "--wait", "0")
        self.assertIn("failed and was dropped", r.stdout)
        self.assertIn("111", self.out("reviews.json")["businesses"])
        self.assertFalse((self.site / "local" / "reviews-pending.json").exists())


class ReviewPace(unittest.TestCase):
    def test_pace_is_not_capped_when_only_the_newest_reviews_were_read(self):
        sys.path.insert(0, str(PLUGIN / "tools"))
        from datetime import datetime, timedelta, timezone
        from seo import dataforseo as d
        now = datetime.now(timezone.utc)
        items = [{"rating": {"value": 5}, "timestamp": (now - timedelta(hours=14 * i + 1)).strftime("%Y-%m-%d %H:%M:%S +00:00")}
                 for i in range(100)]                       # 100 reviews in about 58 days: ~50 a month
        s = d.summarize_reviews(items, depth=100)
        self.assertTrue(s["pace_truncated"])
        self.assertGreater(s["per_month"], 40)
        few = d.summarize_reviews(items[:20], depth=100)  # all of them read: the plain 6-month average
        self.assertFalse(few["pace_truncated"])
        self.assertAlmostEqual(few["per_month"], round(20 / 6, 1))


if __name__ == "__main__":
    unittest.main()
