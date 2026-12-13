#!/usr/bin/env python3
"""Draft llms.txt for a client site (AEO/GEO). Standard library only. Writes a file; changes nothing on the site.

    python tools/seo/llms_txt.py                 # -> sites/<slug>/aeo/llms.txt
    python tools/seo/llms_txt.py --max-posts 10

llms.txt is a short plain-text (Markdown) guide to a site for AI tools: who the business is, then its key pages as
links with one line each. Format: https://llmstxt.org - "# Name", a "> summary" line, then "## Section" lists of
"- [Title](url): what it is".

Built from what the toolkit already has, never invented:
  - name and summary: site.json "name" and "aeo": {"summary": "...", "details": ["...", ...]}
    (the member writes these from the client's own words; without a summary the draft carries a [[CONFIRM]] marker
    and raeo.ps1 refuses to publish it until a person replaces it)
  - pages and posts: shots/url-inventory.json (scripts/rinventory.ps1)
  - one line per page: the meta description from seo/current.json (scripts/rseo.ps1 list), when there is one

Order: the pages in site.json "urls" first (the ones the member picked as key pages), then other pages, then the
newest posts. Read the draft, fix anything wrong, then: scripts/raeo.ps1 llms sites/<slug>/aeo/llms.txt [apply].
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _wpu import site_dir, site_cfg  # noqa: E402

MARK = "[[CONFIRM: {}]]"


def clean(text: str) -> str:
    """One line, no Markdown that would break the list."""
    return " ".join(str(text or "").replace("[", "(").replace("]", ")").split())


def build(cfg: dict, inventory: dict, seo_rows: list, max_posts: int = 15, max_pages: int = 40) -> str:
    base = str(cfg.get("baseUrl", "")).rstrip("/")
    name = clean(cfg.get("name")) or MARK.format("business name")
    aeo = cfg.get("aeo") or {}
    summary = clean(aeo.get("summary")) or MARK.format("one sentence: what the business does, for whom, where")
    details = [clean(d) for d in (aeo.get("details") or []) if clean(d)]

    desc = {}
    for row in seo_rows:
        url = str(row.get("url") or "")
        d = clean(((row.get("seo") or {}).get("description")) or "")
        if url and d:
            desc[url.rstrip("/")] = d

    def line(item: dict) -> str:
        url = str(item.get("url") or "")
        title = clean(item.get("title")) or url
        d = desc.get(url.rstrip("/"))
        return f"- [{title}]({url})" + (f": {d}" if d else "")

    types = inventory.get("types") or {}
    pages = list(types.get("page") or [])
    posts = list(types.get("post") or [])
    key_paths = [str(u).rstrip("/") or "/" for u in (cfg.get("urls") or [])]

    def path_of(item: dict) -> str:
        u = str(item.get("url") or "")
        return (u[len(base):] if base and u.startswith(base) else u).rstrip("/") or "/"

    key = sorted([p for p in pages if path_of(p) in key_paths], key=lambda p: key_paths.index(path_of(p)))
    other = [p for p in pages if p not in key]
    newest = sorted(posts, key=lambda p: int(p.get("id") or 0), reverse=True)[:max_posts]

    # The home page first: it is a key page even when it is the blog list rather than a WordPress page.
    if base and "/" in key_paths and not any(path_of(p) == "/" for p in key):
        key.insert(0, {"url": base + "/", "title": "Home"})

    out = [f"# {name}", "", f"> {summary}", ""]
    if details:
        out += [*details, ""]
    if key:
        out += ["## Key pages", "", *[line(p) for p in key], ""]
    if other:
        out += ["## Other pages", "", *[line(p) for p in other[: max(0, max_pages - len(key))]], ""]
    if newest:
        out += ["## Articles", "", *[line(p) for p in newest], ""]
    other_types = [t for t in types if t not in ("page", "post") and not t.startswith("tax:") and types[t]]
    for t in other_types[:3]:  # products, services, case studies... a few of each, never the whole catalogue
        out += [f"## {t.replace('_', ' ').replace('-', ' ').title()}", "", *[line(p) for p in list(types[t])[:10]], ""]
    return "\n".join(out).rstrip() + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--max-posts", type=int, default=15)
    ap.add_argument("--max-pages", type=int, default=40)
    args = ap.parse_args()

    cfg = site_cfg()
    sdir = site_dir()
    inv_path = sdir / "shots" / "url-inventory.json"
    if not inv_path.exists():
        sys.exit(f"{inv_path} not found - run scripts/rinventory.ps1 first")
    inventory = json.loads(inv_path.read_text(encoding="utf-8"))
    seo_path = sdir / "seo" / "current.json"
    seo_rows = json.loads(seo_path.read_text(encoding="utf-8")).get("pages", []) if seo_path.exists() else []

    text = build(cfg, inventory, seo_rows, args.max_posts, args.max_pages)
    out = sdir / "aeo" / "llms.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\n")
    print(f"draft -> {out} ({len(text.encode('utf-8'))} bytes)")
    if "[[CONFIRM" in text:
        print("Has [[CONFIRM]] markers: add site.json \"aeo\": {\"summary\": ...} from the client's own words, or edit the file. "
              "raeo.ps1 refuses to publish it until they are gone.")


if __name__ == "__main__":
    main()
