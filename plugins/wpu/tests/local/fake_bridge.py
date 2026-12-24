"""A stand-in for the WPU Bridge's /tool and /seo routes, for testing scripts/rlocal.ps1.

Answers like the real bridge (bridge/wpu-bridge.php, bridge/tools/tools-content.php, tools-site.php):
  POST /wp-json/wpu/v1/tool[?apply=1]  { "tool", "args" } -> { "ok": true, "result": ... } | { "ok": false, "error" }
      content_list    pages with id, slug, status; paged (per_page)
      content_get     one page: slug, parent, url
      media_list      Media Library items (title search)
      content_create  refused without ?apply=1 (it has no dry run); returns id, preview, change_id
      content_update  id + changed fields; returns change_id
      change_undo     a create -> the page goes to the trash; an update -> previous fields back
      changes_list    the change log, newest first: id, tool, summary ('Created page #<id> "<title>"'), undone
  GET  /wp-json/wpu/v1/seo           seo_plugin, writable (false when no SEO plugin), pages
  POST /wp-json/wpu/v1/seo           { items, apply } -> results, backup_ref (when applied)
  POST /wp-json/wpu/v1/seo/rollback  { ref }
Like WordPress (wp_unique_post_slug): a DRAFT keeps the slug it was given even if another page or a media item uses
it; only when it is published does it become "<slug>-2". Permalinks are base + parent path + slug.
Every request is recorded in .calls. fail_create_on = a slug whose content_create answers with an error.
lose_answer_on = a slug whose content_create MAKES the page but answers 502, as when the connection drops;
lose_seo_answer = the same for the next /seo write.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

KEY = "test-key"


class Bridge:
    def __init__(self, pages: list[dict] | None = None, base: str = "https://acmeroofing.example", media: list[dict] | None = None):
        self.base = base
        self.media = list(media or [])
        self.pages = {p["id"]: {"parent": 0, **p} for p in pages or []}
        self.next_id = 500
        self.changes: dict[str, dict] = {}
        self.seo: dict[int, dict] = {}
        self.backups: dict[str, dict] = {}
        self.calls: list[dict] = []
        self.fail_create_on: str | None = None
        self.lose_answer_on: str | None = None
        self.lose_seo_answer = False     # the next /seo write is made, but its answer is lost
        self.seo_plugin = "rankmath"

    def url(self, pid: int) -> str:
        p = self.pages[pid]
        if p["status"] != "publish":
            return f"{self.base}/?page_id={pid}"
        parts, cur = [], p
        while cur:
            parts.insert(0, cur["slug"])
            cur = self.pages.get(cur.get("parent") or 0)
        return f"{self.base}/{'/'.join(parts)}/"

    def publish_slug(self, pid: int):
        p = self.pages[pid]
        taken = {q["slug"] for i, q in self.pages.items() if i != pid and q["status"] != "trash"
                 and (q.get("parent") or 0) == (p.get("parent") or 0)}
        taken |= {m["slug"] for m in self.media}
        while p["slug"] in taken:
            p["slug"] += "-2"

    # ---- tools
    def tool(self, name: str, a: dict, apply: bool):
        if name == "content_list":
            per = int(a.get("per_page", 30))
            page = int(a.get("page", 1))
            rows = [{"id": p["id"], "slug": p["slug"], "status": p["status"], "title": p["title"]}
                    for p in self.pages.values() if p["status"] != "trash"]
            pages = max(1, -(-len(rows) // per))
            return {"total": len(rows), "pages": pages, "items": rows[(page - 1) * per: page * per]}
        if name == "content_get":
            pid = int(a["id"])
            if pid not in self.pages:
                raise ValueError(f"No post {pid} that you can edit.")
            p = self.pages[pid]
            seo = {k: self.seo.get(pid, {}).get(k) for k in ("title", "description", "focus_keyword", "schema")}
            return {"id": pid, "slug": p["slug"], "parent": p.get("parent") or 0, "status": p["status"], "url": self.url(pid), "seo": seo}
        if name == "media_list":
            q = str(a.get("search") or "").lower()
            items = [{"id": m["id"], "title": m["title"], "url": f"{self.base}/wp-content/uploads/{m['slug']}.jpg"}
                     for m in self.media if all(w in m["title"].lower() for w in q.split())]
            return {"total": len(items), "items": items}
        writes = {"content_create", "content_update", "change_undo"}
        if name in writes and not apply:
            raise ValueError(f"{name} changes the site. Show the person what will change, then run it again with \"apply\".")
        if name == "content_create":
            if a.get("slug") == self.fail_create_on:
                raise ValueError("Could not insert post into the database.")
            slug = a["slug"]     # a draft keeps it, even when taken
            self.next_id += 1
            pid = self.next_id
            self.pages[pid] = {"id": pid, "slug": slug, "title": a["title"], "status": a.get("status", "draft"),
                               "content": a.get("content", ""), "parent": a.get("parent", 0), "type": a.get("post_type", "page")}
            cid = f"c{len(self.changes) + 1}"
            self.changes[cid] = {"kind": "trash", "id": pid, "tool": "content_create", "summary": f'Created page #{pid} "{a["title"]}"'}
            if a.get("slug") == self.lose_answer_on:
                self.lose_answer_on = None
                raise ConnectionAbortedError("the page was made, the answer is lost")
            return {"id": pid, "status": "draft", "url": f"http://site.test/?page_id={pid}",
                    "preview": f"http://site.test/?page_id={pid}&preview=true", "edit_url": "", "warnings": [], "change_id": cid}
        if name == "content_update":
            pid = int(a["id"])
            if pid not in self.pages:
                raise ValueError("No such post.")
            before = {k: self.pages[pid].get(k) for k in a if k != "id"}
            self.pages[pid].update({k: v for k, v in a.items() if k != "id"})
            if a.get("status") == "publish":
                self.publish_slug(pid)
            cid = f"c{len(self.changes) + 1}"
            self.changes[cid] = {"kind": "restore", "id": pid, "before": before, "tool": "content_update", "summary": f"Updated #{pid}"}
            return {"id": pid, "status": self.pages[pid]["status"], "url": self.url(pid), "change_id": cid}
        if name == "changes_list":
            rows = [{"id": k, "tool": v["tool"], "summary": v["summary"], "kind": v["kind"], "undone": bool(v.get("undone"))}
                    for k, v in reversed(list(self.changes.items()))]
            return {"changes": rows[: int(a.get("limit", 30))]}
        if name == "change_undo":
            c = self.changes.get(a["change_id"])
            if not c:
                raise ValueError("Unknown change_id.")
            c["undone"] = True
            if c["kind"] == "trash":
                self.pages[c["id"]]["status"] = "trash"
            else:
                self.pages[c["id"]].update(c["before"])
            return {"undone": a["change_id"]}
        raise ValueError(f"Unknown tool {name}")

    def seo_write(self, body: dict) -> dict:
        if self.seo_plugin == "none":
            raise PermissionError("No supported SEO plugin is active (found: none). Install Rank Math or Yoast first.")
        apply = bool(body.get("apply"))
        results, backup = [], {}
        for it in body.get("items") or []:
            pid = int(it.get("id", 0))
            if pid not in self.pages:
                results.append({"id": pid, "ok": False, "error": "no such post"})
                continue
            fields = {k: v for k, v in it.items() if k != "id"}
            results.append({"id": pid, "ok": True, "url": "", "changes": {k: {"from": None, "to": v} for k, v in fields.items()}})
            if apply:
                backup[pid] = dict(self.seo.get(pid, {}))
                self.seo.setdefault(pid, {}).update(fields)
        ref = None
        if apply and backup:
            ref = f"seo-test-{len(self.backups) + 1}"
            self.backups[ref] = backup
        return {"ok": True, "applied": apply, "seo_plugin": self.seo_plugin, "backup_ref": ref, "results": results}

    def seo_rollback(self, ref: str) -> dict:
        b = self.backups.pop(ref)
        for pid, before in b.items():
            self.seo[pid] = before
        return {"ok": True, "ref": ref, "restored": list(b)}


def serve(bridge: Bridge):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, obj):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            u = urlparse(self.path)
            if self.headers.get("X-WPU-Key") != KEY:
                return self._send(401, {"code": "rest_forbidden", "message": "bad key"})
            bridge.calls.append({"path": u.path, "apply": False, "body": {}, "method": "GET"})
            if u.path.endswith("/wpu/v1/seo"):
                return self._send(200, {"ok": True, "seo_plugin": bridge.seo_plugin, "writable": bridge.seo_plugin != "none", "pages": []})
            return self._send(404, {"code": "rest_no_route"})

        def do_POST(self):
            u = urlparse(self.path)
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.headers.get("X-WPU-Key") != KEY:
                return self._send(401, {"code": "rest_forbidden", "message": "bad key"})
            apply = parse_qs(u.query).get("apply") == ["1"]
            bridge.calls.append({"path": u.path, "apply": apply, "body": body})
            if u.path.endswith("/wpu/v1/tool"):
                try:
                    return self._send(200, {"ok": True, "tool": body["tool"], "result": bridge.tool(body["tool"], body.get("args") or {}, apply)})
                except ConnectionAbortedError:
                    return self._send(502, {"code": "bad_gateway", "message": "Bad Gateway"})
                except ValueError as e:
                    return self._send(200, {"ok": False, "tool": body.get("tool"), "error": str(e)})
            if u.path.endswith("/wpu/v1/seo"):
                try:
                    out = bridge.seo_write(body)
                    if bridge.lose_seo_answer and body.get("apply"):
                        bridge.lose_seo_answer = False
                        return self._send(502, {"code": "bad_gateway", "message": "Bad Gateway"})
                    return self._send(200, out)
                except PermissionError as e:
                    return self._send(400, {"code": "wpu_seo_plugin", "message": str(e)})
            if u.path.endswith("/wpu/v1/seo/rollback"):
                return self._send(200, bridge.seo_rollback(body["ref"]))
            return self._send(404, {"code": "rest_no_route"})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
