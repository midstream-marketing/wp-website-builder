"""A stand-in DataForSEO API for the /wpu:local tests. Standard library only; no network, no cost.

Answers are shaped after DataForSEO's documented responses (docs.dataforseo.com/v3, read Dec 2026). Fields the docs
did not show in full are an assumption - the live test on a real site is what proves them (see tests/local/README.md).

The client in these answers: "Acme Roofing", cid 111, acmeroofing.example. Competitors: cid 222 and 333.
Maps grid rule: the client is #2 at points on or north of the office latitude, absent south of it.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CENTER_LAT = 30.2672
CLIENT = {"title": "Acme Roofing", "cid": "111", "place_id": "PL111", "domain": "acmeroofing.example",
          "url": "https://acmeroofing.example/", "phone": "+1 512-555-0100", "address": "100 Congress Ave, Austin, TX 78701"}
RIVAL_A = {"title": "Bravo Roofs", "cid": "222", "place_id": "PL222", "domain": "bravo.example", "phone": "+1 512-555-0200",
           "address": "200 Main St, Austin, TX 78701"}
RIVAL_B = {"title": "Charlie Roofing Co", "cid": "333", "place_id": "PL333", "domain": "charlie.example",
           "phone": "+1 512-555-0300", "address": "300 Oak Rd, Austin, TX 78702"}


def envelope(result, cost=0.002, task_status=20000, task_id="task-1"):
    return {"status_code": 20000, "status_message": "Ok.", "cost": cost, "tasks_count": 1, "tasks_error": 0,
            "tasks": [{"id": task_id, "status_code": task_status, "status_message": "Ok." if task_status == 20000 else "Task In Queue.",
                       "cost": cost, "result_count": len(result or []), "result": result}]}


def listing(b, rank, kind="maps_search", rating=4.6, votes=120):
    return {"type": kind, "rank_group": rank, "rank_absolute": rank, "title": b["title"], "cid": b["cid"],
            "place_id": b["place_id"], "domain": b["domain"], "phone": b["phone"], "address": b["address"],
            "category": "Roofing contractor", "is_paid": False,
            "rating": {"rating_type": "Max5", "value": rating, "votes_count": votes, "rating_max": 5}}


SECOND_OFFICE = {"title": "Acme Roofing North", "cid": "112", "place_id": "PL112", "domain": "acmeroofing.example",
                 "phone": "+1 512-555-0111", "address": "9 North Rd, Austin, TX 78750"}


def maps_answer(task):
    if task["keyword"] == "two offices":
        # the client's other office shares the website and ranks higher; the client itself (cid 111) is #7
        items = [listing(SECOND_OFFICE, 1)] + [listing({**RIVAL_B, "cid": str(300 + i), "place_id": f"PL{300 + i}"}, i)
                                               for i in range(2, 7)] + [listing(CLIENT, 7)]
        return envelope([{"keyword": task["keyword"], "items": items}])
    coord = task.get("location_coordinate")
    client_in = True
    if coord:
        lat = float(coord.split(",")[0])
        client_in = lat >= CENTER_LAT - 1e-9
    items = [listing(RIVAL_A, 1, rating=4.8, votes=310)]
    rank = 2
    if client_in:
        items.append(listing(CLIENT, 2))
        rank = 3
    items.append(listing(RIVAL_B, rank, rating=4.1, votes=45))
    items.append({**listing({"title": "Paid Ad Roofing", "cid": "999", "place_id": "PL999", "domain": "ad.example",
                             "phone": "", "address": ""}, 0), "is_paid": True})
    return envelope([{"keyword": task["keyword"], "type": "maps", "items_count": len(items), "items": items}])


def organic_answer(task):
    items = [listing(RIVAL_A, 1, kind="local_pack"), listing(CLIENT, 2, kind="local_pack"), listing(RIVAL_B, 3, kind="local_pack"),
             {"type": "organic", "rank_group": 1, "rank_absolute": 4, "domain": "bravo.example", "url": "https://bravo.example/"},
             {"type": "organic", "rank_group": 2, "rank_absolute": 5, "domain": "acmeroofing.example", "url": "https://acmeroofing.example/roof-repair/"}]
    return envelope([{"keyword": task["keyword"], "items": items}], cost=0.004)


def gbp_answer(task):
    kw = task["keyword"]
    emoji = {**RIVAL_B, "title": "Zed Roofing \u2713 \U0001F3E0 \u65e5\u672c", "cid": "444", "place_id": "PL444"}
    b = {"cid:111": CLIENT, "cid:222": RIVAL_A, "cid:333": RIVAL_B, "cid:444": emoji}.get(kw, CLIENT if "acme" in kw.lower() else None)
    if not b:
        return envelope([{"keyword": kw, "items": []}], cost=0.0054)
    item = {"type": "google_business_info", "title": b["title"], "cid": b["cid"], "place_id": b["place_id"],
            "domain": b["domain"], "url": f"https://{b['domain']}/", "phone": b["phone"], "address": b["address"],
            "address_info": {"address": b["address"].split(",")[0], "city": "Austin", "zip": "78701", "region": "Texas"},
            "category": "Roofing contractor", "additional_categories": ["Gutter service"],
            "rating": {"rating_type": "Max5", "value": 4.6, "votes_count": 120, "rating_max": 5},
            "latitude": CENTER_LAT, "longitude": -97.7431, "is_claimed": True, "total_photos": 42,
            "work_time": {"work_hours": {"timetable": {"monday": [{"open": {"hour": 8, "minute": 0}, "close": {"hour": 17, "minute": 0}}]}}}}
    return envelope([{"keyword": kw, "items": [item]}], cost=0.0054)


def reviews_result():
    items = [
        {"type": "google_reviews_search", "rating": {"value": 5}, "timestamp": "2026-12-01 10:00:00 +00:00",
         "review_text": "Fixed our leak fast.", "owner_answer": "Thank you!"},
        {"type": "google_reviews_search", "rating": {"value": 4}, "timestamp": "2026-11-15 09:30:00 +00:00",
         "review_text": "Good crew.", "owner_answer": None},
        {"type": "google_reviews_search", "rating": {"value": 5}, "timestamp": "2025-01-10 12:00:00 +00:00",
         "review_text": "Old review.", "owner_answer": "Thanks"},
    ]
    return [{"keyword": "cid:111", "title": "Acme Roofing", "cid": "111", "reviews_count": 120,
             "rating": {"value": 4.6, "votes_count": 120}, "items_count": len(items), "items": items}]


class State:
    def __init__(self):
        self.requests = []          # (method, path, payload)
        self.review_polls = 0
        self.queued_polls = 1       # how many task_get answers say "in queue" before the result is ready
        self.review_posts = 0


def make_handler(state: State):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, obj):
            body = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            state.requests.append(("GET", self.path, None))
            if "/business_data/google/reviews/task_get/" in self.path:
                if self.path.endswith("/bad-1"):
                    return self.reply(envelope(None, cost=0, task_status=40401))
                state.review_polls += 1
                if state.review_polls <= state.queued_polls:
                    return self.reply(envelope(None, cost=0, task_status=40602))
                return self.reply(envelope(reviews_result(), cost=0))
            self.reply({"status_code": 40400, "status_message": "Not Found."})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(n) or b"[]")
            state.requests.append(("POST", self.path, payload))
            if not self.headers.get("Authorization", "").startswith("Basic "):
                return self.reply({"status_code": 40100, "status_message": "Not authorized."})
            task = payload[0] if payload else {}
            if self.path.endswith("/serp/google/maps/live/advanced"):
                return self.reply(maps_answer(task))
            if self.path.endswith("/serp/google/organic/live/advanced"):
                return self.reply(organic_answer(task))
            if self.path.endswith("/business_data/google/my_business_info/live"):
                return self.reply(gbp_answer(task))
            if self.path.endswith("/business_data/google/reviews/task_post"):
                state.review_posts += 1
                return self.reply(envelope(None, cost=0.0075, task_status=20100, task_id=f"rev-{state.review_posts}"))
            self.reply({"status_code": 40400, "status_message": "Not Found."})
    return H


def start():
    """Start the server on a free port. Returns (server, state, base_url)."""
    state = State()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, state, f"http://127.0.0.1:{srv.server_address[1]}/v3/"
