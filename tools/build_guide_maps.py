#!/usr/bin/env python3
"""Build the static house diagrams and the data-derived map sections of /rooms.

Geometry comes from ``world.hindi_world`` and ``world_marathi.marathi_world``,
the same objects the game server uses for collision and bot navigation, so no
running server is needed. Output is deterministic: rebuilding without a
geometry change rewrites identical bytes.

    python3 tools/build_guide_maps.py           # rewrite SVGs + rooms.html sections
    python3 tools/build_guide_maps.py --check   # exit 1 if anything is stale
"""

from __future__ import annotations

import hashlib
import html
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import world  # noqa: E402
import world_marathi  # noqa: E402

PUBLIC = ROOT / "public"
ASSET_DIR = PUBLIC / "guides" / "a2"
ASSET_URL = "/guides/a2"
ROOMS_HTML = PUBLIC / "rooms.html"
CSS_NAME = "rooms-map.css"

LEGEND_H = 250
FONT = "Arial, Helvetica, sans-serif"
INK = "#2b1b3d"
PAPER = "#fff7e6"
ROUTE = "#c2185b"
ROOM_FILL = {
    "garden": "#e2f0d6", "living": "#fbe2c6", "kitchen": "#fbe9a6", "bed": "#e6dbf5",
    "bath": "#d6edf5", "conf": "#f6d4de", "r20": "#eee4cf", "r2x": "#d3efe7",
}
LANDMARK_KINDS = {"pod", "bag", "choc"}

EDITIONS = (
    {
        "slug": "hindi",
        "label": "Hindi",
        "lobby": "/hindi",
        "world": world.hindi_world,
        "short": {
            "garden": "Garden Area", "bath": "Bathroom", "bed": "Bedroom", "living": "Living Area",
            "kitchen": "BB Food Truck", "conf": "Confession Room", "r20": "Room 20", "r2x": "Room 2X",
        },
        "hall": "Living Area",
        "pod_room": "Room 2X",
        "kitchen": "BB Food Truck kitchen",
        "throne": "Teapot Throne",
        "pod": "Jeevandaan pod",
        "mini_sign": "DRINK ME",
        "shortcut_route": False,
        # Directions printed on /rooms. The build refuses to run if the geometry disagrees.
        "expect": {"kitchen": "east", "bag": "west", "route_sign": "2X"},
    },
    {
        "slug": "marathi",
        "label": "Marathi",
        "lobby": "/marathi",
        "world": world_marathi.marathi_world,
        "short": {
            "garden": "Aangan garden", "kitchen": "Misal & Ration Kitchen", "living": "Sabhamandap hall",
            "bed": "Swarg & Narak bedroom", "bath": "Royal Snangruh", "r2x": "Power Chamber",
            "r20": "Ulta-Pulta Fame", "conf": "BB Darbar",
        },
        "hall": "Sabhamandap living hall",
        "pod_room": "the Power Chamber",
        "kitchen": "Misal & Ration Kitchen",
        "throne": "Power Throne",
        "pod": "Power Key pod",
        "mini_sign": "SHORTCUT",
        "shortcut_route": True,
        "expect": {"kitchen": "west", "bag": "east", "route_sign": "POWER"},
    },
)

SCREEN = {"west": "left", "east": "right"}


# ---------------------------------------------------------------- geometry

def _center(r):
    x, y, w, h = r
    return (x + w / 2, y + h / 2)


def _inside(r, x, y):
    return r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]


def _by_id(items):
    return {it["id"]: it for it in items}


def door_rooms(w, door):
    """The two rooms a door joins, north/west room first."""
    x, y, dw, dh = door["r"]
    cx, cy = _center(door["r"])
    ends = ((x - 6, cy), (x + dw + 6, cy)) if door["d"] == "v" else ((cx, y - 6), (cx, y + dh + 6))
    a, b = (w.room_at(px, py) for px, py in ends)
    if not a or not b or a == b:
        raise ValueError("door %r does not join two rooms" % door["id"])
    return a, b


def _side(x, rect):
    return "east" if x > _center(rect)[0] else "west"


def _column(w, x):
    f = x / w.W
    return "west" if f < 0.36 else "east" if f > 0.64 else "centre"


def _row(w, rect):
    cy = _center(rect)[1]
    return "north" if cy < w.H * 0.25 else "south" if cy > w.H * 0.55 else "middle"


def _standable(w, x, y):
    for rad in range(0, 240, 8):
        for dx, dy in ((0, 0), (rad, 0), (-rad, 0), (0, rad), (0, -rad)):
            if not w.blocked(x + dx, y + dy):
                return (round(x + dx), round(y + dy))
    raise ValueError("no standable point near %r" % ((x, y),))


def _leg(w, a, b):
    pts = [(round(px), round(py)) for px, py in w.find_path(a[0], a[1], b[0], b[1])]
    if not pts or math.hypot(pts[-1][0] - b[0], pts[-1][1] - b[1]) > 30:
        raise ValueError("no walkable path %r -> %r" % (a, b))
    return pts


def route(w, door_id):
    """Walkable polyline: hall centre -> kitchen doorway -> door_id -> nearest pod."""
    rooms, doors = _by_id(w.ROOMS), _by_id(w.DOORS)
    d = doors[door_id]["r"]
    cx = round(d[0] + d[2] / 2)
    pods = [s for s in w.SEATS if s["k"] == "pod"]
    pod = min(pods, key=lambda s: (abs(s["x"] - cx), s["x"]))
    stops = [
        _standable(w, *_center(rooms["living"]["r"])),
        tuple(round(v) for v in _center(doors["livkitchen"]["r"])),
        (cx, d[1] + d[3] + 24),
        (cx, d[1] - 24),
        (pod["ex"], pod["ey"]),
    ]
    pts = [stops[0]]
    for a, b in zip(stops, stops[1:]):
        pts += _leg(w, a, b)
    pts.append((pod["x"], pod["y"]))
    out = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
    return out, stops


def _samples(points, step=6):
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        n = max(1, math.ceil(math.hypot(x2 - x1, y2 - y1) / step))
        for i in range(n):
            t = i / n
            yield (x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
    yield points[-1]


def rooms_along(w, points):
    seq = []
    for x, y in _samples(points):
        rid = w.room_at(x, y)
        if rid and (not seq or seq[-1] != rid):
            seq.append(rid)
    return seq


def doors_along(w, points):
    seq = []
    for x, y in _samples(points):
        for d in w.DOORS:
            if _inside(d["r"], x, y) and (not seq or seq[-1] != d["id"]):
                seq.append(d["id"])
    return seq


def _door_phrase(ed, d):
    if d.get("mini"):
        return "narrow %s door" % ed["mini_sign"]
    if d.get("label"):
        return "door signed %s" % d["label"]
    if d["id"] == "main":
        return "main entrance"
    if d["d"] == "v" and d["r"][3] >= 200:
        return "wide opening"
    return "doorway"


def describe(ed):
    """Derive every fact the page prints, and check it against ed['expect']."""
    w, slug = ed["world"], ed["slug"]
    rooms, doors = _by_id(w.ROOMS), _by_id(w.DOORS)
    if len(rooms) != 8:
        raise ValueError("%s: expected 8 rooms, found %d" % (slug, len(rooms)))
    living, kitchen, garden, pod_room = (rooms[k]["r"] for k in ("living", "kitchen", "garden", "r2x"))
    pods = sorted((s for s in w.SEATS if s["k"] == "pod"), key=lambda s: s["x"])
    throne = next(s for s in w.SEATS if s["k"] == "throne")
    bag = next(p for p in w.PROPS if p["k"] == "bag")
    sign_door = doors["r2x"]
    mini = next(d for d in w.DOORS if d.get("mini"))

    main_pts, main_stops = route(w, "r2x")
    short_pts = route(w, mini["id"])[0] if ed["shortcut_route"] else None

    f = {
        "kitchen_side": _side(_center(kitchen)[0], living),
        "bag_side": _side(_center(bag["r"])[0], garden),
        "pool_side": _side(_center(w.WATER)[0], garden),
        "throne_side": _side(throne["x"], living),
        "pod_side": _side(sum(p["x"] for p in pods) / len(pods), pod_room),
        "pod_corner": _column(w, _center(pod_room)[0]),
        "sign": sign_door["label"],
        "mini_rel": "east" if _center(mini["r"])[0] > _center(sign_door["r"])[0] else "west",
        "livkitchen": _door_phrase(ed, doors["livkitchen"]),
        "pod_count": len(pods),
        "pod_room": ed["pod_room"],
        "route": main_pts,
        "stops": main_stops,
        "shortcut": short_pts,
        "pods": pods,
        "throne": throne,
        "bag": bag,
        "mini": mini,
    }

    exp = ed["expect"]
    problems = []
    if f["kitchen_side"] != exp["kitchen"]:
        problems.append("kitchen is %s of the hall, page says %s" % (f["kitchen_side"], exp["kitchen"]))
    if f["bag_side"] != exp["bag"]:
        problems.append("bag is in the %s garden, page says %s" % (f["bag_side"], exp["bag"]))
    if f["sign"] != exp["route_sign"]:
        problems.append("pod-room door is signed %r, page says %r" % (f["sign"], exp["route_sign"]))
    for d in (sign_door, mini):
        if door_rooms(w, d) != ("r2x", "kitchen"):
            problems.append("door %r no longer joins the kitchen to the pod room" % d["id"])
    if set(door_rooms(w, doors["livkitchen"])) != {"living", "kitchen"}:
        problems.append("hall-kitchen doorway moved")
    if f["pod_count"] != 2:
        problems.append("expected 2 pods, found %d" % f["pod_count"])
    if rooms_along(w, main_pts) != ["living", "kitchen", "r2x"]:
        problems.append("marked route crosses %r" % rooms_along(w, main_pts))
    if doors_along(w, main_pts) != ["livkitchen", "r2x"]:
        problems.append("marked route uses doors %r" % doors_along(w, main_pts))
    if short_pts is not None and doors_along(w, short_pts) != ["livkitchen", mini["id"]]:
        problems.append("shortcut route uses doors %r" % doors_along(w, short_pts))
    if problems:
        raise ValueError("%s map out of date: %s" % (slug, "; ".join(problems)))
    return f


# ---------------------------------------------------------------- SVG

def _esc(s):
    return html.escape(str(s), quote=True)


def _text_w(text, size):
    em = 0.0
    for ch in text:
        em += 0.69 if ch.isupper() or ch.isdigit() else 0.56 if ch.isalpha() else 0.3 if ch == " " else 0.42
    return em * size


def _fit(text, width, size, floor=28):
    while size > floor and _text_w(text, size) > width:
        size -= 1
    return size


def _text(x, y, text, size, fill=INK, anchor="middle", weight="700"):
    return ('<text x="%d" y="%d" font-size="%d" font-weight="%s" fill="%s" text-anchor="%s">%s</text>'
            % (round(x), round(y), size, weight, fill, anchor, _esc(text)))


def _pill(x, y, text, size=40, anchor="middle"):
    """White label with an ink border; (x, y) is the centre (middle) or left edge (start)."""
    tw, pad, h = _text_w(text, size), size * 0.45, size * 1.35
    left = x - tw / 2 - pad if anchor == "middle" else x
    return ('<rect x="%d" y="%d" width="%d" height="%d" rx="%d" fill="#ffffff" stroke="%s" stroke-width="5"/>'
            % (round(left), round(y - h / 2), round(tw + 2 * pad), round(h), round(h / 2.6), INK)
            + _text(left + pad + tw / 2, y + size * 0.36, text, size))


def _sign(x, y, text, size=34):
    """In-game door sign: white text on an ink badge, legible over walls and doorways alike."""
    tw, pad, h = _text_w(text, size), size * 0.4, size * 1.3
    return ('<rect x="%d" y="%d" width="%d" height="%d" rx="8" fill="%s" stroke="#ffffff" stroke-width="3"/>'
            % (round(x - tw / 2 - pad), round(y - h / 2), round(tw + 2 * pad), round(h), INK)
            + _text(x, y + size * 0.36, text, size, fill="#ffffff"))


def _step(x, y, n):
    return ('<circle cx="%d" cy="%d" r="36" fill="%s" stroke="#ffffff" stroke-width="7"/>' % (x, y, INK)
            + _text(x, y + 15, str(n), 42, fill="#ffffff"))


def _poly(points, **attrs):
    pts = " ".join("%d,%d" % p for p in points)
    extra = "".join(' %s="%s"' % (k.replace("_", "-"), v) for k, v in attrs.items())
    return '<polyline points="%s" fill="none" stroke-linejoin="round" stroke-linecap="round"%s/>' % (pts, extra)


def _alt(ed, f):
    return ("%s house diagram: route from the %s %s through the %s and north via the %s door to the pods in %s; "
            "punching bag in the %s garden." % (ed["label"], ed["hall"], f["kitchen_side"], ed["kitchen"], f["sign"],
                                                 f["pod_room"], f["bag_side"]))


def _desc(ed, f):
    s = ("Top-down diagram of the %s house with north at the top, drawn from the game's geometry: "
         "eight rooms, doorways, obstacles and the pool. A marked route runs from the %s %s (%s on screen) "
         "into the %s, then north through the door signed %s to the two pods in %s. "
         "The punching bag is in the %s half of the garden and the %s is on the %s side of the %s."
         % (ed["label"], ed["hall"], f["kitchen_side"], SCREEN[f["kitchen_side"]], ed["kitchen"], f["sign"],
            f["pod_room"], f["bag_side"], ed["throne"], f["throne_side"], ed["hall"]))
    if f["shortcut"]:
        s += " A dashed line shows the optional narrow %s door." % ed["mini_sign"]
    else:
        s += " The narrow %s door, %s of the %s door, is shown but not marked." % (
            ed["mini_sign"], f["mini_rel"], f["sign"])
    return s


def render_svg(ed, f):
    w = ed["world"]
    W, H = w.W, w.H + LEGEND_H
    rooms = _by_id(w.ROOMS)
    o = []
    a = o.append
    a('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" role="img" '
      'aria-labelledby="title desc" font-family="%s">' % (W, H, W, H, FONT))
    a("<title id=\"title\">Bigg Toss %s house map</title>" % _esc(ed["label"]))
    a('<desc id="desc">%s</desc>' % _esc(_desc(ed, f)))
    a("<defs>"
      '<pattern id="hatch" width="18" height="18" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
      '<rect width="18" height="18" fill="#cfc6da"/><rect width="6" height="18" fill="#7b6a90"/></pattern>'
      '<pattern id="narrow" width="16" height="16" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)">'
      '<rect width="16" height="16" fill="%s"/><rect width="6" height="16" fill="%s"/></pattern>'
      '<pattern id="water" width="80" height="44" patternUnits="userSpaceOnUse">'
      '<rect width="80" height="44" fill="#bfe5f1"/>'
      '<path d="M0 28 Q20 12 40 28 T80 28" fill="none" stroke="#1d6c87" stroke-width="5"/></pattern>'
      '<marker id="arrow" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="3.4" markerHeight="3.4" '
      'orient="auto"><path d="M0 0 L10 5 L0 10 z" fill="%s"/></marker>'
      "</defs>" % (PAPER, INK, ROUTE))
    a('<rect width="%d" height="%d" fill="%s"/>' % (W, H, INK))

    for r in w.ROOMS:
        x, y, rw, rh = r["r"]
        a('<rect x="%d" y="%d" width="%d" height="%d" fill="%s"/>' % (x, y, rw, rh, ROOM_FILL[r["id"]]))
    for d in w.DOORS:
        x, y, dw, dh = d["r"]
        a('<rect x="%d" y="%d" width="%d" height="%d" fill="%s"/>'
          % (x, y, dw, dh, "url(#narrow)" if d.get("mini") else PAPER))
    wx, wy, ww, wh = w.WATER
    a('<rect x="%d" y="%d" width="%d" height="%d" rx="60" fill="url(#water)" stroke="%s" stroke-width="6"/>'
      % (wx, wy, ww, wh, INK))
    for p in w.PROPS:
        if p["s"] and p["k"] not in LANDMARK_KINDS:
            x, y, pw, ph = p["r"]
            a('<rect x="%d" y="%d" width="%d" height="%d" fill="url(#hatch)" stroke="%s" stroke-width="3"/>'
              % (x, y, pw, ph, INK))

    for r in w.ROOMS:
        x, y, rw, rh = r["r"]
        label = ed["short"][r["id"]]
        if _row(w, r["r"]) == "north":
            size = _fit(label, rw + 60, 46)
            a(_text(x + rw / 2, y - 26, label, size, fill="#ffffff"))
        else:
            size = _fit(label, rw - 90, 42)
            a(_pill(x + 18, y + rh - 18 - size * 0.68, label, size, anchor="start"))

    a(_poly(f["route"], stroke="#ffffff", stroke_width="34"))
    if f["shortcut"]:
        a(_poly(f["shortcut"], stroke="#ffffff", stroke_width="24"))
        a(_poly(f["shortcut"], stroke=INK, stroke_width="11", stroke_dasharray="26 20"))
    a(_poly(f["route"], stroke=ROUTE, stroke_width="18", marker_end="url(#arrow)"))

    for d in w.DOORS:
        sign = ed["mini_sign"] if d.get("mini") else d.get("label") or ("MAIN DOOR" if d["id"] == "main" else "")
        if not sign:
            continue
        x, y, dw, dh = d["r"]
        a(_sign(x + dw / 2, y + dh - 36 if d["d"] == "n" else y + dh / 2, sign))

    bx, by = _center(f["bag"]["r"])
    a('<circle cx="%d" cy="%d" r="34" fill="#ffffff" stroke="%s" stroke-width="8"/>' % (bx, by, INK))
    a('<circle cx="%d" cy="%d" r="12" fill="%s"/>' % (bx, by, INK))
    a(_pill(bx, by - 78, "PUNCHING BAG", 38))
    tx, ty, tw, th = f["throne"]["t"]
    a('<rect x="%d" y="%d" width="%d" height="%d" rx="10" fill="#ffffff" stroke="%s" stroke-width="8"/>'
      % (tx, ty, tw, th, INK))
    a(_pill(tx + tw / 2, ty - 40, "THRONE", 38))
    pod_l = min(p["t"][0] for p in f["pods"])
    pod_r = max(p["t"][0] + p["t"][2] for p in f["pods"])
    for p in f["pods"]:
        px, py, pw, ph = p["t"]
        a('<rect x="%d" y="%d" width="%d" height="%d" rx="14" fill="#ffffff" stroke="%s" stroke-width="8"/>'
          % (px, py, pw, ph, INK))
    a(_pill((pod_l + pod_r) / 2, f["pods"][0]["t"][1] - 34, "PODS", 36))

    for n, (sx, sy) in enumerate(f["stops"][:4], 1):
        a(_step(round(sx), round(sy), n))

    # legend strip below the house
    top = w.H
    a('<rect x="0" y="%d" width="%d" height="6" fill="%s"/>' % (top, W, PAPER))
    a(_text(100, top + 74, "BIGG TOSS %s HOUSE  ·  North is up  ·  West \u2190  \u2192 East"
            % ed["label"].upper(), 46, fill="#ffffff", anchor="start"))
    col, row1, row2 = 640, top + 150, top + 214
    items = [
        (row1, 0, "route", "Marked route to the pods"),
        (row1, 1, "step", "Route step (matches the text)"),
        (row1, 2, "shortcut" if f["shortcut"] else "narrow", "Optional narrow shortcut" if f["shortcut"]
         else "Narrow door (not on the route)"),
        (row1, 3, "landmark", "Landmark label"),
        (row2, 0, "door", "Doorway or floor"),
        (row2, 1, "obstacle", "Furniture you walk around"),
        (row2, 2, "water", "Pool (you move slower)"),
        (row2, 3, "narrow" if f["shortcut"] else "wall", "Narrow door" if f["shortcut"] else "Wall"),
    ]
    for y, c, kind, label in items:
        x = 100 + c * col
        a(_legend_icon(kind, x, y))
        a(_text(x + 110, y + 12, label, 34, fill="#ffffff", anchor="start", weight="400"))
    a("</svg>")
    return "\n".join(o) + "\n"


def _legend_icon(kind, x, y):
    if kind == "route":
        return (_poly([(x, y), (x + 80, y)], stroke="#ffffff", stroke_width="30")
                + _poly([(x, y), (x + 70, y)], stroke=ROUTE, stroke_width="16", marker_end="url(#arrow)"))
    if kind == "shortcut":
        return (_poly([(x, y), (x + 86, y)], stroke="#ffffff", stroke_width="22")
                + _poly([(x, y), (x + 86, y)], stroke=INK, stroke_width="10", stroke_dasharray="20 14"))
    if kind == "step":
        return _step(x + 40, y, 1)
    if kind == "landmark":
        return ('<rect x="%d" y="%d" width="88" height="44" rx="17" fill="#ffffff" stroke="%s" stroke-width="5"/>'
                % (x, y - 22, INK))
    fill = {"door": PAPER, "obstacle": "url(#hatch)", "water": "url(#water)", "narrow": "url(#narrow)",
            "wall": INK}[kind]
    return ('<rect x="%d" y="%d" width="88" height="44" fill="%s" stroke="#ffffff" stroke-width="3"/>'
            % (x, y - 22, fill))


# ---------------------------------------------------------------- HTML

def _version(data):
    return hashlib.sha256(data.encode("utf-8")).hexdigest()[:10]


def render_fragment(ed, f, svg_url):
    w = ed["world"]
    rooms, slug = _by_id(w.ROOMS), ed["slug"]
    hall = ed["hall"]
    ks, sign, mini = f["kitchen_side"], f["sign"], ed["mini_sign"]
    e = _esc
    L = []
    L.append('<ul class="a2-facts">')
    L.append('  <li><strong>Kitchen:</strong> %s of the %s (%s on screen).</li>'
             % (e(ks.capitalize()), e(hall), SCREEN[ks]))
    L.append('  <li><strong>Pods:</strong> %d %ss in %s, %s side of the room.</li>'
             % (f["pod_count"], e(ed["pod"]), e(f["pod_room"]), f["pod_side"]))
    L.append('  <li><strong>Punching bag:</strong> %s half of the garden.</li>' % e(f["bag_side"].capitalize()))
    L.append('  <li><strong>Throne:</strong> %s, %s side of the %s.</li>' % (e(ed["throne"]), f["throne_side"], e(hall)))
    L.append("</ul>")
    L.append('<figure class="a2-figure">')
    L.append('  <div class="a2-scroll" role="region" tabindex="0" aria-label="%s house diagram; scrolls sideways '
             'on narrow screens">' % e(ed["label"]))
    L.append('    <img src="%s" width="%d" height="%d" alt="%s" loading="lazy" decoding="async">'
             % (svg_url, w.W, w.H + LEGEND_H, e(_alt(ed, f))))
    L.append("  </div>")
    L.append('  <figcaption>%s house, north at the top. Numbered circles match the steps below. '
             '<a href="%s">Open the full-size %s diagram</a>.</figcaption>' % (e(ed["label"]), svg_url, e(ed["label"])))
    L.append("</figure>")
    L.append('<h3 id="%s-route">Route from the hall to the pods</h3>' % slug)
    L.append('<ol class="a2-route">')
    L.append("  <li>Start in the %s, the hall with the %s.</li>" % (e(hall), e(ed["throne"])))
    L.append("  <li>Go %s (%s) through the %s into the %s.</li>"
             % (SCREEN[ks], ks, e(f["livkitchen"]), e(ed["kitchen"])))
    if f["shortcut"]:
        third = ("Turn north and take the door signed <strong>%s</strong> on the kitchen's north wall. "
                 "The narrow <strong>%s</strong> door to its %s also leads in; it is the optional dashed line."
                 % (e(sign), e(mini), f["mini_rel"]))
    else:
        third = ("Turn north and take the door signed <strong>%s</strong> on the kitchen's north wall. "
                 "The narrow <strong>%s</strong> door further %s also leads in, but it is not the marked route."
                 % (e(sign), e(mini), f["mini_rel"]))
    L.append("  <li>%s</li>" % third)
    L.append("  <li>In %s the pods are on the %s side. Stay seated in one for about 6 seconds to get a lost "
             "life back.</li>" % (e(f["pod_room"]), f["pod_side"]))
    L.append("</ol>")
    L.append('<p>Losing your first life drops you in %s automatically. Use this route if you walk out before a '
             'pod restores your life.</p>' % e(f["pod_room"]))
    L.append('<h3 id="%s-doors">Rooms and doorways</h3>' % slug)
    L.append('<div class="table-wrap">')
    L.append("  <table>")
    L.append("    <caption>%s house: every room and the rooms it opens into</caption>" % e(ed["label"]))
    L.append('    <thead><tr><th scope="col">Room</th><th scope="col">Label on the diagram</th>'
             '<th scope="col">Position</th><th scope="col">Opens into</th></tr></thead>')
    L.append("    <tbody>")
    for r in w.ROOMS:
        links = []
        for d in w.DOORS:
            pair = door_rooms(w, d)
            if r["id"] in pair:
                other = pair[1] if pair[0] == r["id"] else pair[0]
                links.append("%s (%s)" % (rooms[other]["name"], _door_phrase(ed, d)))
        row, column = _row(w, r["r"]), _column(w, _center(r["r"])[0])
        pos = "%s row, %s" % (row, column) if row != "south" else "south, full width"
        L.append('      <tr><th scope="row">%s</th><td>%s</td><td>%s</td><td>%s</td></tr>'
                 % (e(r["name"]), e(ed["short"][r["id"]]), e(pos), e("; ".join(links))))
    L.append("    </tbody>")
    L.append("  </table>")
    L.append("</div>")
    return L


def render_compare(pairs):
    e = _esc
    rows = [
        ("Kitchen from the hall", lambda ed, f: "%s (%s): %s" % (
            SCREEN[f["kitchen_side"]].capitalize(), f["kitchen_side"], ed["kitchen"])),
        ("Door to the pods", lambda ed, f: "Signed %s, into %s" % (f["sign"], f["pod_room"])),
        ("Narrow door", lambda ed, f: "%s, %s of %s" % (ed["mini_sign"], f["mini_rel"], f["sign"])),
        ("Punching bag", lambda ed, f: "%s half of the garden" % f["bag_side"].capitalize()),
        ("Pool", lambda ed, f: "%s half of the garden" % f["pool_side"].capitalize()),
        ("Throne", lambda ed, f: "%s, %s side of the hall" % (ed["throne"], f["throne_side"])),
    ]
    L = ['<div class="table-wrap">', "  <table>", "    <caption>Landmarks side by side</caption>",
         '    <thead><tr><th scope="col">Landmark</th>%s</tr></thead>'
         % "".join('<th scope="col">%s house</th>' % e(ed["label"]) for ed, _ in pairs),
         "    <tbody>"]
    for label, cell in rows:
        L.append('      <tr><th scope="row">%s</th>%s</tr>'
                 % (e(label), "".join("<td>%s</td>" % e(cell(ed, f)) for ed, f in pairs)))
    L += ["    </tbody>", "  </table>", "</div>"]
    return L


def _replace_region(text, slug, lines, indent="    "):
    start, end = "<!-- a2:%s:start -->" % slug, "<!-- a2:%s:end -->" % slug
    pattern = re.compile(r"(%s).*?(\n[ \t]*%s)" % (re.escape(start), re.escape(end)), re.S)
    if not pattern.search(text):
        raise ValueError("rooms.html is missing the %s region markers" % slug)
    body = "\n".join(indent + ln for ln in lines)
    return pattern.sub(lambda m: m.group(1) + "\n" + body + m.group(2), text, count=1)


def build():
    """Return {path: expected text} for every file this tool manages."""
    out = {}
    page = ROOMS_HTML.read_text(encoding="utf-8")
    css = (ASSET_DIR / CSS_NAME).read_text(encoding="utf-8")
    page, n = re.subn(r"%s/%s\?v=[0-9a-f]+" % (re.escape(ASSET_URL), re.escape(CSS_NAME)),
                      "%s/%s?v=%s" % (ASSET_URL, CSS_NAME, _version(css)), page)
    if n != 1:
        raise ValueError("rooms.html must link %s/%s?v=... exactly once" % (ASSET_URL, CSS_NAME))
    pairs = []
    for ed in EDITIONS:
        f = describe(ed)
        pairs.append((ed, f))
        svg = render_svg(ed, f)
        name = "%s-house-map.svg" % ed["slug"]
        out[ASSET_DIR / name] = svg
        page = _replace_region(page, ed["slug"], render_fragment(ed, f, "%s/%s?v=%s" % (ASSET_URL, name, _version(svg))))
    out[ROOMS_HTML] = _replace_region(page, "compare", render_compare(pairs))
    return out


def stale(expected=None):
    expected = build() if expected is None else expected
    return [p for p, text in expected.items()
            if not p.is_file() or p.read_text(encoding="utf-8") != text]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    expected = build()
    old = stale(expected)
    if "--check" in argv:
        for p in old:
            print("stale: %s" % p.relative_to(ROOT))
        return 1 if old else 0
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    for p in old:
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(expected[p])
        print("wrote %s" % p.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
