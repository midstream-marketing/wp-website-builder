#!/usr/bin/env python3
"""Geo-grid maths and the grid report for /wpu:local. Standard library only. Costs nothing.

    python tools/seo/local_grid.py points            # preview the grid points for every office (no data pulled)
    python tools/seo/local_grid.py render            # sites/<slug>/local/grid/*.json -> sites/<slug>/local/grid.html

A geo-grid shows where a business appears in Google Maps for one keyword, as seen from a square of points around
an office (5 x 5 by default, about 1.6 km apart). `dataforseo.py grid` pulls the rankings; this file holds the
geometry, the summary and the picture, so they can be tested without the API.

The grid settings come from site.json:
    "local": { "offices": [{"name": "...", "lat": 30.27, "lng": -97.74, ...}],
               "grid": {"size": 5, "spacing_km": 1.6, "zoom": "14z"} }
"""
from __future__ import annotations

import html
import json
import math
import re
import sys
from pathlib import Path

KM_PER_DEG_LAT = 111.32
DEFAULT_GRID = {"size": 5, "spacing_km": 1.6, "zoom": "14z"}
MAX_SIZE = 9          # 81 points per keyword is already a lot of paid calls


def grid_settings(cfg: dict) -> dict:
    g = {**DEFAULT_GRID, **((cfg.get("local") or {}).get("grid") or {})}
    size = int(g["size"])
    if size < 3 or size > MAX_SIZE or size % 2 == 0:
        raise ValueError(f"grid size must be an odd number from 3 to {MAX_SIZE} (got {size})")
    spacing = float(g["spacing_km"])
    if not 0.1 <= spacing <= 50:
        raise ValueError(f"grid spacing_km must be between 0.1 and 50 (got {spacing})")
    zoom = str(g["zoom"])
    m = re.fullmatch(r"(\d{1,2})z", zoom)
    if not m or not 3 <= int(m.group(1)) <= 21:
        raise ValueError(f'grid zoom must look like "14z", from 3z to 21z (got {zoom!r})')
    return {"size": size, "spacing_km": spacing, "zoom": zoom}


def grid_points(lat: float, lng: float, size: int, spacing_km: float) -> list[dict]:
    """size x size points centred on (lat, lng), spacing_km apart. Row 0 is the north edge, col 0 the west edge."""
    if not (-85 <= lat <= 85 and -180 <= lng <= 180):
        raise ValueError(f"office coordinates look wrong: {lat}, {lng}")
    half = size // 2
    dlat = spacing_km / KM_PER_DEG_LAT
    dlng = spacing_km / (KM_PER_DEG_LAT * math.cos(math.radians(lat)))
    pts = []
    for row in range(size):
        for col in range(size):
            pts.append({
                "row": row, "col": col,
                "lat": round(lat + (half - row) * dlat, 7),
                "lng": round(lng + (col - half) * dlng, 7),
            })
    return pts


def coordinate(point: dict, zoom: str) -> str:
    """DataForSEO location_coordinate: "latitude,longitude,zoom"."""
    return f"{point['lat']:.7f},{point['lng']:.7f},{zoom}"


def summarize(points: list[dict]) -> dict:
    """rank = position in Google Maps at that point, or None when the business is not in the results checked."""
    n = len(points)
    ranks = [p.get("rank") for p in points]
    found = [r for r in ranks if isinstance(r, int)]
    size = int(math.isqrt(n)) if n else 0
    centre = points[(size // 2) * size + size // 2].get("rank") if n and size * size == n else None
    share = lambda test: round(sum(1 for r in found if test(r)) / n, 3) if n else None  # noqa: E731
    return {
        "points": n,
        "found": len(found),
        "average_rank_where_found": round(sum(found) / len(found), 1) if found else None,
        "top3_share": share(lambda r: r <= 3),
        "top10_share": share(lambda r: r <= 10),
        "not_found_share": round((n - len(found)) / n, 3) if n else None,
        "centre_rank": centre,
    }


def band(rank) -> str:
    if not isinstance(rank, int):
        return "none"
    if rank <= 3:
        return "top3"
    if rank <= 10:
        return "top10"
    return "low"


COLOURS = {"top3": "#2e7d32", "top10": "#f9a825", "low": "#e65100", "none": "#9e9e9e"}


def grid_svg(data: dict, cell: int = 44) -> str:
    """One grid as an SVG: a square per point, coloured by rank band, the rank written in it ("-" = not found)."""
    size = data["size"]
    pad = 8
    w = size * cell + pad * 2
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {w}" width="{w}" height="{w}" role="img" '
             f'aria-label="{html.escape(data["keyword"])} around {html.escape(data["office"])}">']
    for p in data["points"]:
        x, y = pad + p["col"] * cell, pad + p["row"] * cell
        r = p.get("rank")
        fill = COLOURS[band(r)]
        centre = p["row"] == size // 2 and p["col"] == size // 2
        stroke = ' stroke="#000" stroke-width="3"' if centre else ' stroke="#fff" stroke-width="2"'
        parts.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="6" fill="{fill}"{stroke}/>')
        label = str(r) if isinstance(r, int) else "-"
        parts.append(f'<text x="{x + cell / 2}" y="{y + cell / 2 + 5}" text-anchor="middle" font-family="Arial, sans-serif" '
                     f'font-size="14" font-weight="700" fill="#fff">{label}</text>')
    parts.append("</svg>")
    return "".join(parts)


def render_html(grids: list[dict], business: str = "") -> str:
    rows = []
    for g in grids:
        s = g.get("summary") or summarize(g["points"])
        pct = lambda v: "-" if v is None else f"{round(v * 100)}%"  # noqa: E731
        rows.append(
            "<section><h2>" + html.escape(g["keyword"]) + " <small>around " + html.escape(g["office"]) + "</small></h2>"
            + grid_svg(g)
            + "<p>Found at " + f"{s['found']} of {s['points']}" + " points. Average position where found: "
            + ("-" if s["average_rank_where_found"] is None else str(s["average_rank_where_found"]))
            + ". In the top 3 at " + pct(s["top3_share"]) + " of points; not found at " + pct(s["not_found_share"])
            + ". Grid " + f"{g['size']} x {g['size']}, {g['spacing_km']} km apart, checked {html.escape(str(g.get('fetched_at', '')))}"
            + ".</p></section>"
        )
    legend = " ".join(f'<span style="background:{c};color:#fff;padding:2px 8px;border-radius:4px">{t}</span>'
                      for t, c in (("1-3", COLOURS["top3"]), ("4-10", COLOURS["top10"]), ("11+", COLOURS["low"]),
                                   ("not found", COLOURS["none"])))
    title = "Google Maps visibility" + (f" - {html.escape(business)}" if business else "")
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>" + title + "</title>"
            "<style>body{font-family:Arial,sans-serif;max-width:960px;margin:24px auto;padding:0 16px;color:#222}"
            "section{margin:28px 0}h2 small{color:#666;font-weight:400}p{max-width:640px}</style></head><body>"
            "<h1>" + title + "</h1><p>Position in Google Maps at each point of the grid. The black-edged square is "
            "the office. A snapshot, not a promise: map results change by the hour and by searcher.</p><p>" + legend
            + "</p>" + "".join(rows) + "</body></html>")


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from _wpu import site_cfg, site_dir  # noqa: E402

    if len(sys.argv) < 2 or sys.argv[1] not in ("points", "render"):
        sys.exit(__doc__)
    cfg = site_cfg()
    if sys.argv[1] == "points":
        try:
            g = grid_settings(cfg)
        except ValueError as e:
            sys.exit(f"site.json local.grid: {e}")
        offices = (cfg.get("local") or {}).get("offices") or []
        if not offices:
            sys.exit('site.json has no "local": {"offices": [...]} yet')
        for o in offices:
            if o.get("lat") is None or o.get("lng") is None:
                print(f"{o.get('name', '?')}: no lat/lng - add them to site.json first")
                continue
            pts = grid_points(float(o["lat"]), float(o["lng"]), g["size"], g["spacing_km"])
            print(f"{o.get('name', '?')}: {len(pts)} points, {g['spacing_km']} km apart, zoom {g['zoom']}")
            for p in pts:
                print(f"  r{p['row']} c{p['col']}  {coordinate(p, g['zoom'])}")
        return
    gdir = site_dir() / "local" / "grid"
    files = sorted(gdir.glob("*.json")) if gdir.exists() else []
    if not files:
        sys.exit(f"no grid results in {gdir} - run dataforseo.py grid first")
    grids = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    out = site_dir() / "local" / "grid.html"
    out.write_text(render_html(grids, (cfg.get("local") or {}).get("business_name", "")), encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
