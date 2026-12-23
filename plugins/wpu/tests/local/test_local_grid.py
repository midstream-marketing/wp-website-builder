"""Geo-grid geometry, summary and picture (tools/seo/local_grid.py). Pure functions, no API."""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "tools"))
from seo import local_grid as lg  # noqa: E402


def km(a, b):
    """Haversine distance in km."""
    r = 6371.0
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp, dl = p2 - p1, math.radians(b["lng"] - a["lng"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


class Grid(unittest.TestCase):
    def test_centre_and_spacing(self):
        pts = lg.grid_points(30.2672, -97.7431, 5, 1.6)
        self.assertEqual(len(pts), 25)
        centre = pts[12]
        self.assertEqual((centre["row"], centre["col"]), (2, 2))
        self.assertAlmostEqual(centre["lat"], 30.2672, places=6)
        self.assertAlmostEqual(centre["lng"], -97.7431, places=6)
        # neighbours are spacing_km apart, east-west as well as north-south
        self.assertAlmostEqual(km(centre, pts[13]), 1.6, delta=0.02)
        self.assertAlmostEqual(km(centre, pts[7]), 1.6, delta=0.02)
        # row 0 is north, col 0 is west
        self.assertGreater(pts[0]["lat"], centre["lat"])
        self.assertLess(pts[0]["lng"], centre["lng"])

    def test_high_latitude_spacing_still_right(self):
        pts = lg.grid_points(60.17, 24.94, 3, 2.0)   # Helsinki
        self.assertAlmostEqual(km(pts[4], pts[5]), 2.0, delta=0.03)

    def test_bad_coordinates(self):
        with self.assertRaises(ValueError):
            lg.grid_points(95, 0, 5, 1)

    def test_settings_validation(self):
        self.assertEqual(lg.grid_settings({})["size"], 5)
        for bad in ({"size": 4}, {"size": 11}, {"spacing_km": 0}, {"zoom": "14"}, {"zoom": "25z"}):
            with self.assertRaises(ValueError, msg=bad):
                lg.grid_settings({"local": {"grid": bad}})

    def test_coordinate_format(self):
        self.assertEqual(lg.coordinate({"lat": 30.2672, "lng": -97.7431}, "14z"), "30.2672000,-97.7431000,14z")

    def test_summary(self):
        pts = lg.grid_points(30.0, -97.0, 3, 1.0)
        ranks = [1, 2, None, 4, 3, None, 12, None, None]
        for p, r in zip(pts, ranks):
            p["rank"] = r
        s = lg.summarize(pts)
        self.assertEqual(s["points"], 9)
        self.assertEqual(s["found"], 5)
        self.assertEqual(s["centre_rank"], 3)
        self.assertEqual(s["average_rank_where_found"], 4.4)
        self.assertAlmostEqual(s["top3_share"], 0.333, places=3)
        self.assertAlmostEqual(s["top10_share"], 0.444, places=3)
        self.assertAlmostEqual(s["not_found_share"], 0.444, places=3)

    def test_summary_nothing_found(self):
        pts = lg.grid_points(30.0, -97.0, 3, 1.0)
        s = lg.summarize(pts)
        self.assertEqual(s["found"], 0)
        self.assertIsNone(s["average_rank_where_found"])

    def test_render_escapes_text(self):
        pts = lg.grid_points(30.0, -97.0, 3, 1.0)
        page = lg.render_html([{"office": "<script>x</script>", "keyword": "roof & gutter", "size": 3, "spacing_km": 1.0,
                                "points": pts, "fetched_at": "2026-12-23"}], business="A&B")
        self.assertNotIn("<script>x", page)
        self.assertIn("roof &amp; gutter", page)
        self.assertIn("A&amp;B", page)


if __name__ == "__main__":
    unittest.main()
