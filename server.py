#!/usr/bin/env python3
"""Bigg Toss server: static files + WebSocket game rooms + bot housemates.

Zero dependencies: runs on the Python 3 standard library.

    python3 server.py            # http://localhost:8020
    PORT=9000 python3 server.py
"""

import asyncio
import base64
import gzip
import hashlib
import json
import math
import os
import random
import re
import signal
import struct
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote

import backup_logs
import playlog
import release_state
import stats_store
import world
import world_kannada
import world_marathi
import world_telugu

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public")
PORT = int(os.environ.get("PORT", "8020"))
HOST = os.environ.get("HOST", "0.0.0.0")

TICK = 1 / 12
MAXHP = 5
SLAP_RANGE = 76
SLAP_CD = 0.42
SWITCH_CD = 4.0
HOP_T = 0.42          # seconds a bot takes to hop on/off furniture
BOT_SPEED = 118
CHASE_SPEED = 158
HOST_SPEED = 92       # the host strolls, he does not hurry
BAG_RANGE = 78        # how close you must be to punch the garden punching bag
BAG_COMBO_GAP = 1.5   # seconds between punches before a combo resets
MAX_CLIENTS = 3000
MAX_HOUSES = 400
MAX_TOTAL_HOUSES = max(1, int(os.environ.get("BIGTOSS_MAX_TOTAL_HOUSES", "200")))
CODE_RE = re.compile(r"^[A-Z0-9]{3,8}$")
ROOM_WEIGHTS = [("garden", 30), ("living", 26), ("kitchen", 12), ("bed", 12),
                ("bath", 8), ("conf", 3), ("r20", 4), ("r2x", 5)]

MIME = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json",
    ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
    ".webp": "image/webp", ".ico": "image/x-icon",
    ".webmanifest": "application/manifest+json",
    ".txt": "text/plain; charset=utf-8", ".xml": "application/xml; charset=utf-8",
}
_STATIC_ASSET_EXTS = {".js", ".css", ".png", ".svg", ".webp", ".webmanifest", ".json"}
_EXCLUDED_HTML_SLUGS = {"index", "stats", "404"}
_ADSENSE_RE = re.compile(r"^(?:ca-)?(pub-\d{10,20})\Z")
_HEAD_CLOSE_RE = re.compile(rb"</head>", re.IGNORECASE)

# Caddy access logs (JSON lines). Override for local/dev.
_DEFAULT_ACCESS_LOG = os.environ.get("ACCESS_LOG", "/var/log/caddy/access.log")
ACCESS_LOG = _DEFAULT_ACCESS_LOG
STATS_DB = os.environ.get("STATS_DB", "")
MARATHI_STATS_DB = os.environ.get("MARATHI_STATS_DB", "")
GAME_STATS_DB = os.environ.get("GAME_STATS_DB", "")
STATE_DIR = os.environ.get("BIGTOSS_STATE_DIR", "")
_launch_times = {}
_portal_periods = None
_index_ready = not STATE_DIR
_stats_cache = {}  # Hindi window -> (expires_at, payload)
_marathi_stats_cache = {}  # Marathi window -> (expires_at, payload)
_ALL_STATS_SCOPE = SimpleNamespace(id=stats_store.ALL_GAMES, name="All games", stats_cache={})
_stats_store_lock = threading.Lock()
_stats_store = None
_stats_store_key = None
_stats_inflight = {}

HOUSES = {}          # Hindi houses (kept as module-level dict for compatibility)
MARATHI_HOUSES = {}  # Marathi houses (isolated room codes & game state)
CLIENTS = set()


class Edition:
    """Configuration & isolated runtime state for one Bigg Toss game edition."""

    def __init__(self, eid, label, world_mod, cast_file, houses, plog,
                 page_path, socket_path, cache_dict):
        if plog.game_id != eid:
            raise ValueError(f"{eid} play log belongs to {plog.game_id}")
        self.id = eid
        self.name = plog.game_name
        self.label = label
        self.world = world_mod
        self.world_json = json.dumps(world_mod.as_json(), separators=(",", ":")).encode()
        with open(os.path.join(ROOT, "data", cast_file), encoding="utf-8") as fh:
            data = json.load(fh)
        self.cast = data["cast"]
        self.cast_ids = [c["id"] for c in self.cast]
        self.n = len(self.cast_ids)
        self.host_char = data["host"]
        self.host_i = self.n
        self.host_lines = len(self.host_char["quips"])
        self.host_blocks = len(self.host_char["block"])
        self.houses = houses
        self.playlog = plog
        self.page_path = page_path
        self.socket_path = socket_path
        self.stats_cache = cache_dict


HINDI_EDITION = Edition(
    eid="hindi",
    label="Bigg Toss Hindi · Season 20",
    world_mod=world.hindi_world,
    cast_file="cast.json",
    houses=HOUSES,
    plog=playlog,
    page_path="/hindi",
    socket_path="/ws",
    cache_dict=_stats_cache,
)

MARATHI_EDITION = Edition(
    eid="marathi",
    label="Bigg Toss Marathi · Season 6",
    world_mod=world_marathi.marathi_world,
    cast_file="marathi_cast.json",
    houses=MARATHI_HOUSES,
    plog=playlog.marathi_playlog,
    page_path="/marathi",
    socket_path="/marathi-ws",
    cache_dict=_marathi_stats_cache,
)

KANNADA_EDITION = Edition(
    eid="kannada",
    label="Bigg Toss Kannada · Season 13",
    world_mod=world_kannada.kannada_world,
    cast_file="kannada_cast.json",
    houses={},
    plog=playlog.kannada_playlog,
    page_path="/kannada",
    socket_path="/kannada-ws",
    cache_dict={},
)

TELUGU_EDITION = Edition(
    eid="telugu",
    label="Bigg Toss Telugu · Season 10",
    world_mod=world_telugu.telugu_world,
    cast_file="telugu_cast.json",
    houses={},
    plog=playlog.telugu_playlog,
    page_path="/telugu",
    socket_path="/telugu-ws",
    cache_dict={},
)

EDITIONS = {
    "hindi": HINDI_EDITION,
    "marathi": MARATHI_EDITION,
    "kannada": KANNADA_EDITION,
    "telugu": TELUGU_EDITION,
}
EDITION_PAGES = {ed.page_path: ed for ed in EDITIONS.values()}
EDITION_SOCKETS = {ed.socket_path: ed for ed in EDITIONS.values()}
GAME_REGISTRY = {
    ed.id: {"id": ed.id, "name": ed.name, "page_paths": (ed.page_path,), "socket_path": ed.socket_path}
    for ed in EDITIONS.values()
}

# Module-level Hindi constants preserved for existing callers and tests.
CAST = HINDI_EDITION.cast
CAST_IDS = HINDI_EDITION.cast_ids
N = HINDI_EDITION.n
HOST_CHAR = HINDI_EDITION.host_char
HOST_I = HINDI_EDITION.host_i
HOST_LINES = HINDI_EDITION.host_lines
HOST_BLOCKS = HINDI_EDITION.host_blocks
WORLD_JSON = HINDI_EDITION.world_json
MARATHI_WORLD_JSON = MARATHI_EDITION.world_json


def now():
    return time.monotonic()


def _wall():
    return time.time()


def _parse_stats_window(raw):
    """Return earliest unix ts to include, or None for all history."""
    return stats_store.parse_window(raw, now_ts=_wall())


def _access_log_paths():
    return backup_logs.log_files(ACCESS_LOG)


def _open_access_log(path):
    if path.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "rt", encoding="utf-8", errors="replace")


def _resolve_stats_db_path(access_log):
    if GAME_STATS_DB:
        db = os.path.abspath(GAME_STATS_DB)
        paths = (STATS_DB, MARATHI_STATS_DB, *(ed.playlog.path for ed in EDITIONS.values()))
        if any(p and os.path.realpath(db) == os.path.realpath(p) for p in paths):
            raise ValueError("the game index must not overwrite play history or a legacy index")
        if os.path.islink(db) or (os.path.isfile(db) and os.stat(db).st_nlink != 1):
            raise ValueError("the game index must not alias an existing file")
        return db
    if access_log != _DEFAULT_ACCESS_LOG:
        return ":memory:"
    if playlog.path:
        return os.path.join(os.path.dirname(os.path.abspath(playlog.path)), "stats-games-v2.db")
    return ":memory:"


def _new_stats_store(db_path=None, launch_times=None, portal_periods=None):
    return stats_store.GameStatsStore(
        ACCESS_LOG, db_path=db_path or _resolve_stats_db_path(ACCESS_LOG),
        games=GAME_REGISTRY, launch_times=_launch_times if launch_times is None else launch_times,
        portal_periods=_portal_periods if portal_periods is None else portal_periods,
    )


def _get_stats_store():
    global _stats_store, _stats_store_key
    db_path = _resolve_stats_db_path(ACCESS_LOG)
    key = (os.path.abspath(ACCESS_LOG) if ACCESS_LOG else "", db_path,
           tuple(sorted(_launch_times.items())), _portal_periods)
    with _stats_store_lock:
        if _stats_store is not None and _stats_store_key == key:
            return _stats_store
        old = _stats_store
        store = _stats_store = _new_stats_store(db_path=db_path)
        _stats_store_key = key
    if old is not None:
        old.close()
    return store


def _close_stats_store():
    global _stats_store, _stats_store_key
    with _stats_store_lock:
        old, _stats_store = _stats_store, None
        _stats_store_key = None
    if old is not None:
        old.close()


def _warm_stats_store():
    global _index_ready
    try:
        store = _get_stats_store()
        for attempt in range(3):
            result = store.refresh()
            _index_ready = bool(result["ready"]) if STATE_DIR else True
            if _index_ready or attempt == 2:
                break
            time.sleep(0.25)
    except Exception as ex:
        _index_ready = False
        print("stats store warmup error: %r" % (ex,), flush=True)


def _game_ready(ed):
    return not STATE_DIR or ed.playlog.storage != "off"


def _room_capacity(edition):
    return len(edition.houses) < MAX_HOUSES and sum(len(ed.houses) for ed in EDITIONS.values()) < MAX_TOTAL_HOUSES


def live_snapshot(edition=HINDI_EDITION):
    """Who is playing right now in this edition (no IPs)."""
    if isinstance(edition, str):
        edition = EDITIONS[edition]
    houses = []
    for h in edition.houses.values():
        players = []
        for e in h.ents:
            if not e.client:
                continue
            players.append({
                "char": edition.cast[e.i]["short"] if e.i < len(edition.cast) else str(e.i),
                "nick": e.nick or "",
                "trp": e.trp,
            })
        if players:
            houses.append({
                "code": playlog._mask(h.code, h.public),
                "public": bool(h.public),
                "players": players,
                "count": len(players),
            })
    houses.sort(key=lambda x: (-x["count"], x["code"]))
    ed_clients = [c for c in CLIENTS if c.edition is edition]
    return {
        "online": sum(1 for c in ed_clients if c.ent),
        "connections": len(ed_clients),
        "houses": len(edition.houses),
        "active_houses": houses,
        "as_of": int(_wall()),
    }


def editions_snapshot():
    """Live player and room summary for the landing edition chooser."""
    out = {}
    for eid, ed in EDITIONS.items():
        ed_clients = [c for c in CLIENTS if c.edition is ed]
        out[eid] = {
            "id": eid,
            "name": ed.name,
            "label": ed.label,
            "launched_at": _launch_times.get(eid),
            "ready": _game_ready(ed),
            "online": sum(1 for c in ed_clients if c.ent),
            "houses": len(ed.houses),
        }
    return out


def _play_inputs(edition):
    """Snapshot active rows on the game loop; completed rows never mutate."""
    log = edition.playlog
    rows = tuple(r if r["dur"] is not None else {**r, "segs": tuple(r["segs"])} for r in log.SESSIONS)
    return SimpleNamespace(SESSIONS=rows, storage=log.storage, problem=log.problem, backup=log.backup,
                           game_id=edition.id, game_name=edition.name)


def _stats_inputs(edition):
    if edition is _ALL_STATS_SCOPE:
        return tuple(_play_inputs(ed) for ed in EDITIONS.values())
    return _play_inputs(edition)


def _stats_live(edition):
    if edition is not _ALL_STATS_SCOPE:
        return live_snapshot(edition)
    combined = {"online": 0, "connections": 0, "houses": 0, "active_houses": [], "as_of": int(_wall())}
    for ed in EDITIONS.values():
        snapshot = live_snapshot(ed)
        for field in ("online", "connections", "houses"):
            combined[field] += snapshot[field]
        combined["active_houses"].extend(dict(house, game_name=ed.name) for house in snapshot["active_houses"])
    combined["active_houses"].sort(key=lambda house: (-house["count"], house["game_name"], house["code"]))
    return combined


def _resolve_stats_scope(edition):
    if not isinstance(edition, str):
        return edition
    return _ALL_STATS_SCOPE if edition == stats_store.ALL_GAMES else EDITIONS[edition]


def _edition_play(snap, since, now_ts):
    launch = _launch_times.get(snap.game_id)
    if launch is not None:
        since = launch if since is None else max(since, launch)
    return playlog._compute_stats(snap, since=since, now_ts=now_ts)


def _public_play(play):
    return {key: play[key] for key in (
        "visits", "total_play", "returning_players", "returning_pct", "players")}


def _attach_edition_play(payload, plays):
    for row in payload.get("editions") or []:
        play = plays.get(row.get("game_id"))
        edition = EDITIONS.get(row.get("game_id"))
        if edition is not None:
            row["label"] = edition.label
        if play is None:
            continue
        row["play"] = _public_play(play)
        row["retention"] = play["retention"]


def _apply_live(payload, edition):
    payload["live"] = _stats_live(edition)
    if edition is not _ALL_STATS_SCOPE:
        return payload
    for row in payload.get("editions") or []:
        game = EDITIONS.get(row.get("game_id"))
        if game is None:
            continue
        snap = live_snapshot(game)
        row["live_players"] = snap["online"]
        row["busy_houses"] = len(snap["active_houses"])
        row["label"] = game.label
    return payload


def _collect_stats_blocking(window, inputs, now_ts, edition=HINDI_EDITION):
    global _index_ready
    since = stats_store.parse_window(window, now_ts=now_ts)
    launch = _launch_times.get(edition.id)
    if edition is _ALL_STATS_SCOPE:
        play_summary = playlog.combined_stats(inputs, since=since, now_ts=now_ts, launches=_launch_times)
        per_edition = {snap.game_id: _edition_play(snap, since, now_ts) for snap in inputs}
    else:
        if launch is not None:
            since = launch if since is None else max(since, launch)
        play_summary = playlog._compute_stats(inputs, since=since, now_ts=now_ts)
        per_edition = {}
    store = _get_stats_store()
    payload = store.collect(window, play_stats=play_summary, now_ts=now_ts, game_id=edition.id)
    if STATE_DIR:
        _index_ready = bool(payload["health"]["ready"])
    payload["play"] = play_summary
    payload["edition"] = edition.id
    payload["game_id"] = edition.id
    payload["game_name"] = edition.name
    payload["launched_at"] = launch
    _attach_edition_play(payload, per_edition)
    return payload


def collect_stats(window="all", edition=HINDI_EDITION):
    """Aggregate access logs for one edition or all games, without exposing raw IPs."""
    edition = _resolve_stats_scope(edition)
    now_ts = _wall()
    cache_key = window or "all"
    hit = edition.stats_cache.get(cache_key)
    if hit and hit[0] > now_ts:
        payload = dict(hit[1])
        return _apply_live(payload, edition)

    payload = _collect_stats_blocking(window, _stats_inputs(edition), now_ts, edition=edition)
    edition.stats_cache[cache_key] = (_wall() + 8, payload)
    return _apply_live(dict(payload), edition)


async def _collect_stats_async(window="all", edition=HINDI_EDITION):
    """Async wrapper for /api/stats: keeps disk/gzip/SQLite work off the event loop."""
    edition = _resolve_stats_scope(edition)
    now_ts = _wall()
    cache_key = window or "all"
    hit = edition.stats_cache.get(cache_key)
    if hit and hit[0] > now_ts:
        payload = dict(hit[1])
        return _apply_live(payload, edition)

    loop = asyncio.get_running_loop()
    key = (loop, edition.id, cache_key)
    task = _stats_inflight.get(key)
    if task is None:
        task = loop.run_in_executor(None, _collect_stats_blocking, window, _stats_inputs(edition), now_ts, edition)
        _stats_inflight[key] = task

        def finish(future):
            _stats_inflight.pop(key, None)
            if not future.cancelled() and future.exception() is None:
                edition.stats_cache[cache_key] = (_wall() + 8, future.result())

        task.add_done_callback(finish)
    payload = await asyncio.shield(task)
    return _apply_live(dict(payload), edition)


# ------------------------------------------------------------------ entities
class Ent:
    def __init__(self, i, edition=HINDI_EDITION):
        w = edition.world
        self.edition = edition
        self.i = i
        self.x, self.y = w.random_point(_weighted_room())
        self.f = random.choice((1, -1))
        self.client = None
        self.nick = ""
        self.hp = MAXHP
        self.lives = 2
        self.trp = 0
        self.slaps = 0
        self.seat = -1
        self.seat_t = 0.0
        self.stun = 0.0
        self.air = 0.0
        self.next_slap = 0.0
        self.regen_at = 0.0
        self.ko_until = 0.0
        self.ko_kind = 0
        self.ko_dest = None
        self.acc = 0.0
        # bot brain
        t = now()
        self.path = []
        self.wait = t + random.uniform(0, 4)
        self.want_seat = -1
        self.target = -1
        self.rev_until = 0.0
        self.rev_hits = 0
        self.repath = 0.0
        self.next_say = t + random.uniform(4, 22)
        self.next_drama = t + random.uniform(10, 40)
        self.perch = None        # (floor x, floor y, top x, top y) while standing on furniture
        self.want_perch = None
        self.hop = None          # (x0, y0, x1, y1, t0, getting_on)
        self.next_bop = 0.0
        self.bag_n = 0           # current punching-bag combo
        self.bag_t = 0.0
        # host only
        self.host = i == edition.host_i
        self.talk_until = 0.0
        self.next_block = 0.0
        self.deck = []
        if self.host:
            for _ in range(20):
                if not w.in_water(self.x, self.y):
                    break
                self.x, self.y = w.random_point(_weighted_room())
            self.next_say = t + random.uniform(3, 6)

    def grounded(self):
        """Forget any furniture-hopping state (KO, takeover, teleport)."""
        self.perch = self.want_perch = self.hop = None


def _weighted_room():
    total = sum(w for _, w in ROOM_WEIGHTS)
    r = random.uniform(0, total)
    for rid, w in ROOM_WEIGHTS:
        r -= w
        if r <= 0:
            return rid
    return "garden"


class House:
    def __init__(self, code, public, edition=HINDI_EDITION):
        self.edition = edition
        self.world = edition.world
        self.code = code
        self.public = public
        self.ents = [Ent(i, edition) for i in range(edition.n)]     # contestants only
        self.host = Ent(edition.host_i, edition)
        self.clients = set()
        self.seats = {}
        self.dirty = True

    # -- messaging
    def cast(self, obj):
        text = json.dumps(obj, separators=(",", ":"))
        for c in list(self.clients):
            c.send(text)

    def roster(self):
        return {"t": "r", "e": [
            [1 if e.client else 0, e.nick, e.hp, e.lives, e.trp, e.seat, e.slaps]
            for e in self.ents]}

    def snapshot(self):
        p = []
        for e in self.ents:
            p += (round(e.x), round(e.y), e.f)
        return {"t": "s", "p": p, "h": self.host_pos()}

    def host_pos(self):
        h = self.host
        return [round(h.x), round(h.y), h.f]

    def humans(self):
        return sum(1 for e in self.ents if e.client)

    # -- seats
    def sit(self, e, si, t):
        if si in self.seats or e.seat >= 0:
            return False
        s = self.world.SEATS[si]
        self.seats[si] = e.i
        e.seat = si
        e.seat_t = t
        e.x, e.y = s["x"], s["y"]
        if s["f"]:
            e.f = s["f"]
        e.path = []
        self.dirty = True
        if s["k"] == "throne":
            self.cast({"t": "bb", "k": "captain", "i": e.i})
        return True

    def unseat(self, e):
        if e.seat < 0:
            return
        s = self.world.SEATS[e.seat]
        self.seats.pop(e.seat, None)
        e.seat = -1
        e.x, e.y = s["ex"], s["ey"]
        self.dirty = True

    # -- slapping
    def slap(self, a, t, reach=SLAP_RANGE):
        if t < a.next_slap or t < a.stun or a.ko_until or a.seat >= 0:
            return
        a.next_slap = t + SLAP_CD
        best, bd = None, reach
        for e in self.ents:
            if e is a or e.ko_until or t < e.air:
                continue
            d = math.hypot(e.x - a.x, (e.y - a.y) * 1.5)
            if d < bd:
                best, bd = e, d
        if best is None:
            miss = {"t": "slap", "a": a.i, "v": -1}
            bx, by = self.world.BAG
            if math.hypot(bx - a.x, (by - a.y) * 1.5) < BAG_RANGE:
                # Nobody to slap, but the punching bag is right there.
                if abs(bx - a.x) > 2:
                    a.f = 1 if bx > a.x else -1
                a.bag_n = a.bag_n + 1 if t - a.bag_t <= BAG_COMBO_GAP else 1
                a.bag_t = t
                gain = 6 if a.bag_n % 10 == 0 else 1     # every 10th in a row pays a bonus
                a.trp += gain
                miss.update(b=a.f, n=a.bag_n, g=gain)
                self.cast(miss)
                self.dirty = True
                return
            hs = self.host
            if math.hypot(hs.x - a.x, (hs.y - a.y) * 1.5) < reach:
                # The host is never a victim: the swing is waved away and he
                # has something to say about it.
                miss["h"] = 1
                self.host_block(a, t)
            self.cast(miss)
            return
        v = best
        self.unseat(v)
        dx, dy = v.x - a.x, v.y - a.y
        d = math.hypot(dx, dy) or 1.0
        nx, ny = dx / d, dy / d
        if abs(dx) > 2:
            a.f = 1 if dx > 0 else -1
        v.hp -= 1
        v.stun = t + 0.8
        v.regen_at = t + 6
        a.trp += 10
        a.slaps += 1
        ko = 0
        if v.hp <= 0:
            v.lives -= 1
            if v.lives > 0:
                ko = 1
                v.ko_dest = (self.world.SPAWN_2X[0] + random.uniform(-70, 70), self.world.SPAWN_2X[1])
            else:
                ko = 2
                a.trp += 50
                v.ko_dest = (self.world.SPAWN_GATE[0] + random.uniform(-90, 90), self.world.SPAWN_GATE[1])
            v.ko_kind = ko
            v.ko_until = t + 1.2
            v.path = []
            v.target = -1
            v.grounded()
        elif not v.client:
            self.shove(v, nx, ny, 46)
            v.path = []
            v.want_seat = -1
            v.want_perch = None
            v.wait = t + 0.9
            if random.random() < 0.65:
                v.target = a.i
                v.rev_until = t + 4.5
                v.rev_hits = random.choice((1, 1, 2))
                v.repath = 0
        self.cast({"t": "slap", "a": a.i, "v": v.i, "nx": round(nx, 2), "ny": round(ny, 2), "ko": ko})
        self.dirty = True

    def shove(self, e, nx, ny, dist):
        """Knock e back up to dist px, sliding along walls and furniture
        instead of popping through them."""
        if self.world.blocked(e.x, e.y):
            return
        moved = 0.0
        while moved < dist:
            st = min(4.0, dist - moved)
            x, y = e.x + nx * st, e.y + ny * st
            if self.world.blocked(x, y):
                if not self.world.blocked(x, e.y):
                    y = e.y
                elif not self.world.blocked(e.x, y):
                    x = e.x
                else:
                    break
            e.x, e.y = x, y
            moved += st

    # -- simulation
    def tick(self, t, dt):
        for e in self.ents:
            if e.ko_until:
                if t >= e.ko_until:
                    self.resolve_ko(e, t)
                continue
            if e.hp < MAXHP and t >= e.regen_at:
                e.hp += 1
                e.regen_at = t + 4
                self.dirty = True
            if e.seat >= 0:
                self.seat_effects(e, t, dt)
            if not e.client:
                self.bot(e, t, dt)
        self.host_bot(self.host, t, dt)
        self.cast(self.snapshot())
        if self.dirty:
            self.dirty = False
            self.cast(self.roster())

    def resolve_ko(self, e, t):
        e.ko_until = 0.0
        e.hp = MAXHP
        if e.ko_kind == 2:
            e.lives = 2
            e.trp //= 2
        x, y = e.ko_dest
        if self.world.blocked(x, y):
            x, y = self.world.SPAWN_GATE if e.ko_kind == 2 else self.world.SPAWN_2X
        e.x, e.y = x, y
        e.stun = t + 0.4
        e.wait = t + random.uniform(1, 3)
        e.path = []
        e.grounded()
        if e.client:
            e.client.send_obj({"t": "tp", "x": round(x), "y": round(y)})
        self.dirty = True

    def seat_effects(self, e, t, dt):
        k = self.world.SEATS[e.seat]["k"]
        if k == "bed":
            if t - e.seat_t > 7:
                self.cast({"t": "bb", "k": "rooster", "i": e.i})
                self.unseat(e)
                e.trp = max(0, e.trp - 5)
                e.wait = t + 1
        elif k == "pod":
            if t - e.seat_t > 6:
                e.seat_t = t
                if e.lives < 2:
                    e.lives = 2
                    self.dirty = True
                    self.cast({"t": "bb", "k": "regain", "i": e.i})
        elif k == "throne":
            e.acc += dt
            if e.acc >= 1:
                e.acc -= 1
                e.trp += 3
                self.dirty = True

    def hop(self, e, t, on):
        gx, gy, tx, ty = e.perch
        x1, y1 = (tx, ty) if on else (gx, gy)
        e.hop = (e.x, e.y, x1, y1, t, on)
        if abs(x1 - e.x) > 2:
            e.f = 1 if x1 > e.x else -1
        e.air = t + 0.45
        self.cast({"t": "jump", "i": e.i})

    def bot(self, e, t, dt):
        if e.hop:
            x0, y0, x1, y1, t0, on = e.hop
            k = min(1.0, (t - t0) / HOP_T)
            e.x, e.y = x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
            if k >= 1:
                e.hop = None
                if on:
                    e.wait = t + random.uniform(3, 8)
                    e.next_bop = t + random.uniform(0.7, 2)
                else:
                    e.perch = None
                    e.wait = t + random.uniform(0.2, 1.2)
            return
        if t < e.stun:
            return
        if t >= e.next_say and e.seat < 0:
            e.next_say = t + random.uniform(10, 28)
            self.cast({"t": "say", "i": e.i, "q": random.randrange(1000)})
        if e.perch:
            # showing off on the furniture; hop down when bored or provoked
            if e.target >= 0 or t >= e.wait:
                self.hop(e, t, False)
            elif t >= e.next_bop:
                e.next_bop = t + random.uniform(0.9, 2.4)
                e.f = -e.f
                e.air = t + 0.45
                self.cast({"t": "jump", "i": e.i})
            return
        # revenge mode
        if e.target >= 0:
            e.want_perch = None
            v = self.ents[e.target]
            if t > e.rev_until or v.ko_until or e.rev_hits <= 0:
                e.target = -1
                e.path = []
                e.wait = t + random.uniform(0.3, 1.5)
            else:
                d = math.hypot(v.x - e.x, (v.y - e.y) * 1.5)
                if d < 56:
                    e.path = []
                    if abs(v.x - e.x) > 2:
                        e.f = 1 if v.x > e.x else -1
                    if t >= e.next_slap + 0.35:
                        self.slap(e, t)
                        e.rev_hits -= 1
                else:
                    if t >= e.repath:
                        e.repath = t + 0.5
                        e.path = self.world.find_path(e.x, e.y, v.x, v.y)
                    self.follow(e, dt, CHASE_SPEED)
                    if not e.path and d < 115 and t >= e.next_slap + 0.35 and self.world.blocked(v.x, v.y):
                        # as close as the floor allows and the target is up on
                        # furniture: leap and swing, so tables are not a safe zone
                        if abs(v.x - e.x) > 2:
                            e.f = 1 if v.x > e.x else -1
                        e.air = t + 0.45
                        self.cast({"t": "jump", "i": e.i})
                        self.slap(e, t, reach=120)
                        e.rev_hits -= 1
                return
        if e.seat >= 0:
            if t >= e.wait:
                self.unseat(e)
                e.wait = t + random.uniform(0.3, 1.2)
            return
        # random drama: slap whoever is standing too close
        if t >= e.next_drama:
            e.next_drama = t + 1.5
            for o in self.ents:
                if o is not e and not o.ko_until and math.hypot(o.x - e.x, (o.y - e.y) * 1.5) < 54:
                    self.slap(e, t)
                    e.next_drama = t + random.uniform(18, 50)
                    break
        if e.path:
            self.follow(e, dt, BOT_SPEED)
            if not e.path:
                if e.want_perch:
                    pc, e.want_perch = e.want_perch, None
                    if math.hypot(e.x - pc[0], e.y - pc[1]) < 6:
                        e.perch = pc
                        self.hop(e, t, True)
                        return
                if e.want_seat >= 0:
                    si, e.want_seat = e.want_seat, -1
                    if self.sit(e, si, t):
                        k = self.world.SEATS[si]["k"]
                        e.wait = t + (random.uniform(3, 9.5) if k == "bed" else random.uniform(4, 13))
                        return
                e.wait = t + random.uniform(0.4, 3.5)
            return
        if t < e.wait:
            return
        r = random.random()
        if r < 0.25:
            free = [i for i in range(len(self.world.SEATS)) if i not in self.seats]
            si = random.choice(free)
            s = self.world.SEATS[si]
            e.path = self.world.find_path(e.x, e.y, s["ex"], s["ey"])
            e.want_seat = si if e.path else -1
        elif r < 0.36:
            # go and stand on a bed, sofa or table
            pc = random.choice(self.world.PERCHES)
            if not any(o.perch == pc or o.want_perch == pc for o in self.ents):
                e.path = self.world.find_path(e.x, e.y, pc[0], pc[1])
                e.want_perch = pc if e.path else None
        elif r < 0.9:
            gx, gy = self.world.random_point(_weighted_room())
            e.path = self.world.find_path(e.x, e.y, gx, gy)
        else:
            e.wait = t + random.uniform(1, 4)
            if random.random() < 0.5:
                e.air = t + 0.45
                self.cast({"t": "jump", "i": e.i})
        if not e.path and t >= e.wait:
            e.wait = t + 1

    # -- the host
    def host_block(self, a, t):
        """Someone swung at the host: he turns to them and answers back."""
        hs = self.host
        if abs(a.x - hs.x) > 2:
            hs.f = 1 if a.x > hs.x else -1
        hs.talk_until = max(hs.talk_until, t + 1.6)
        if t >= hs.next_block:
            hs.next_block = t + 2.5
            hs.next_say = max(hs.next_say, t + 6)
            self.cast({"t": "say", "i": self.edition.host_i, "q": 500 + random.randrange(self.edition.host_blocks)})

    def host_bot(self, e, t, dt):
        """Stroll around the house delivering dialogues. He never sits, climbs,
        slaps or gets slapped, so none of the contestant brain applies."""
        if t >= e.next_say:
            e.next_say = t + random.uniform(8, 15)
            if not e.deck:
                e.deck = random.sample(range(self.edition.host_lines), self.edition.host_lines)
            e.talk_until = t + 2.6
            # stop and say it to whoever is closest
            near = min(self.ents, key=lambda o: (o.x - e.x) ** 2 + (o.y - e.y) ** 2)
            if not near.ko_until and abs(near.x - e.x) > 2 and math.hypot(near.x - e.x, near.y - e.y) < 320:
                e.f = 1 if near.x > e.x else -1
            self.cast({"t": "say", "i": self.edition.host_i, "q": e.deck.pop()})
        if t < e.talk_until:
            return
        if e.path:
            o = self.ents[e.target] if e.target >= 0 else None
            if o and (o.ko_until or math.hypot(o.x - e.x, o.y - e.y) < 88):
                e.path = []         # close enough to the player he came to see
            else:
                self.follow(e, dt, HOST_SPEED)
            if not e.path:
                e.target = -1
                e.wait = t + random.uniform(1.5, 5)
            return
        if t < e.wait:
            return
        path = []
        e.target = -1
        humans = [o for o in self.ents if o.client and not o.ko_until]
        if humans and random.random() < 0.5:
            o = random.choice(humans)       # drop in on a player
            path = self.world.find_path(e.x, e.y, o.x, o.y)
            if path:
                e.target = o.i
        if not path:
            gx, gy = self.world.random_point(_weighted_room())
            path = self.world.find_path(e.x, e.y, gx, gy)
        if self.wet(e.x, e.y, path):
            path = []                       # not in this blazer
            e.target = -1
        e.path = path
        if not path:
            e.wait = t + 0.5

    def wet(self, x, y, path):
        """Would walking this path from (x, y) take you through the pool?"""
        for px, py in path:
            n = max(1, int(math.hypot(px - x, py - y) / 12))
            for i in range(1, n + 1):
                if self.world.in_water(x + (px - x) * i / n, y + (py - y) * i / n):
                    return True
            x, y = px, py
        return False

    def follow(self, e, dt, speed):
        step = speed * dt
        if self.world.in_water(e.x, e.y):
            step *= 0.6
        while step > 0 and e.path:
            tx, ty = e.path[0]
            dx, dy = tx - e.x, ty - e.y
            d = math.hypot(dx, dy)
            if abs(dx) > 1.5:
                e.f = 1 if dx > 0 else -1
            if d <= step:
                nx, ny = tx, ty
            else:
                nx, ny = e.x + dx / d * step, e.y + dy / d * step
            # Last line of defence: never step into a wall, whatever the path says.
            if self.world.blocked_hard(nx, ny) or (self.world.blocked(nx, ny) and not self.world.blocked(e.x, e.y)):
                e.path = []
                return
            e.x, e.y = nx, ny
            if d <= step:
                e.path.pop(0)
                step -= d
            else:
                step = 0


def new_code(houses=None):
    pool = houses if houses is not None else HOUSES
    while True:
        code = "".join(random.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(5))
        if code not in pool:
            return code


def best_public(char_idx=None, edition=HINDI_EDITION):
    best = None
    for h in edition.houses.values():
        if not h.public:
            continue
        if char_idx is not None and h.ents[char_idx].client:
            continue
        if best is None or h.humans() > best.humans():
            best = h
    return best


# ------------------------------------------------------------------- clients
class Client:
    def __init__(self, reader, writer, edition=HINDI_EDITION):
        self.r = reader
        self.w = writer
        self.edition = edition
        self.alive = True
        self.house = None
        self.ent = None
        self.sess = None         # play-log record while in a house
        self.seen = _wall()      # last time this client sent anything
        self.last_say = 0.0
        self.last_switch = 0.0
        self.msgs = 0
        self.msg_t = 0.0

    def send(self, text):
        if not self.alive:
            return
        data = text.encode()
        n = len(data)
        if n < 126:
            hdr = bytes((0x81, n))
        elif n < 65536:
            hdr = bytes((0x81, 126)) + struct.pack(">H", n)
        else:
            hdr = bytes((0x81, 127)) + struct.pack(">Q", n)
        try:
            if self.w.transport.get_write_buffer_size() > 1 << 18:
                self.kill()
                return
            self.w.write(hdr + data)
        except Exception:
            self.alive = False

    def send_obj(self, obj):
        self.send(json.dumps(obj, separators=(",", ":")))

    def kill(self):
        self.alive = False
        try:
            self.w.close()
        except Exception:
            pass

    def leave(self):
        h, e = self.house, self.ent
        self.house = self.ent = None
        if not h:
            return
        h.clients.discard(self)
        if self.sess:
            # A tab that was closed or put in the background just stops talking
            # and times out over a minute later: count play time up to when the
            # player was last heard from, not up to the timeout.
            quiet = _wall() - self.seen > 10
            self.edition.playlog.end(
                self.sess, e.trp if e else 0, e.slaps if e else 0,
                h.humans() - (1 if e and e.client is self else 0), at=self.seen if quiet else None
            )
            self.sess = None
        if e and e.client is self:
            e.client = None
            e.nick = ""
            e.path = []
            e.target = -1
            e.grounded()
            e.wait = now() + random.uniform(1, 3)
            h.dirty = True
        if not h.clients:
            self.edition.houses.pop(h.code, None)

    # -- protocol
    def on_message(self, m):
        t = m.get("t")
        w = self.edition.world
        if t == "p":
            e = self.ent
            if not e or e.seat >= 0 or e.ko_until:
                return
            x, y, f = m.get("x"), m.get("y"), m.get("f")
            if not (isinstance(x, (int, float)) and isinstance(y, (int, float))):
                return
            if not (math.isfinite(x) and math.isfinite(y)) or not w.in_walk(x, y):
                return
            e.x = min(w.W, max(0, x))
            e.y = min(w.H, max(0, y))
            e.f = -1 if f == -1 else 1
        elif t == "slap":
            if self.ent:
                self.house.slap(self.ent, now())
        elif t == "jump":
            e = self.ent
            tn = now()
            if e and e.seat < 0 and not e.ko_until and tn >= e.air + 0.15:
                e.air = tn + 0.45
                self.house.cast({"t": "jump", "i": e.i})
        elif t == "sit":
            e, si = self.ent, m.get("s")
            if not e or e.ko_until or now() < e.stun:
                return
            if not isinstance(si, int) or not 0 <= si < len(w.SEATS):
                return
            s = w.SEATS[si]
            tx, ty, tw, th = s["t"]
            dx = max(tx - e.x, 0, e.x - (tx + tw))
            dy = max(ty - e.y, 0, e.y - (ty + th))
            if math.hypot(dx, dy) > 90:
                return
            self.house.sit(e, si, now())
        elif t == "stand":
            if self.ent:
                self.house.unseat(self.ent)
        elif t == "say":
            e, q = self.ent, m.get("q")
            tn = now()
            if e and isinstance(q, int) and 0 <= q < 1000 and tn - self.last_say > 1.2:
                self.last_say = tn
                self.house.cast({"t": "say", "i": e.i, "q": q})
        elif t == "peek":
            self.peek(m.get("house"))
        elif t == "join":
            self.join(m)
        elif t == "switch":
            self.switch(m)

    def peek(self, code):
        ed = self.edition
        h = ed.houses.get(code) if isinstance(code, str) else None
        if h is None and not (isinstance(code, str) and CODE_RE.match(code)):
            h = best_public(edition=ed)
        taken = {}
        if h:
            taken = {str(e.i): e.nick for e in h.ents if e.client}
        online = sum(1 for c in CLIENTS if c.ent and c.edition is ed)
        self.send_obj({"t": "lobby", "taken": taken, "online": online})

    def join(self, m):
        if self.ent:
            return
        ed = self.edition
        if not _game_ready(ed):
            self.send_obj({"t": "full"})
            return
        cid = m.get("c")
        if cid not in ed.cast_ids:
            return
        idx = ed.cast_ids.index(cid)
        code = m.get("house")
        nick = ""
        h = None
        if isinstance(code, str) and CODE_RE.match(code):
            h = ed.houses.get(code)
            if h is None:
                if not _room_capacity(ed):
                    self.send_obj({"t": "full"})
                    return
                h = ed.houses[code] = House(code, public=False, edition=ed)
            elif h.ents[idx].client:
                self.send_obj({"t": "taken", "taken": {str(e.i): e.nick for e in h.ents if e.client}})
                return
        else:
            h = best_public(idx, edition=ed)
            if h is None:
                if not _room_capacity(ed):
                    self.send_obj({"t": "full"})
                    return
                code = new_code(ed.houses)
                h = ed.houses[code] = House(code, public=True, edition=ed)
        e = h.ents[idx]
        e.client = self
        e.nick = nick
        e.path = []
        e.target = -1
        e.want_seat = -1
        e.grounded()
        h.unseat(e)
        self.house, self.ent = h, e
        h.clients.add(self)
        h.dirty = True
        self.sess = ed.playlog.start(m.get("u"), h.code, h.public, ed.cast[idx]["short"], h.humans())
        self.welcome()
        h.cast({"t": "bb", "k": "join", "i": idx})

    def welcome(self):
        h, e = self.house, self.ent
        self.send_obj({"t": "welcome", "you": e.i, "house": h.code, "x": round(e.x), "y": round(e.y),
                       "r": h.roster()["e"], "p": h.snapshot()["p"], "h": h.host_pos()})

    def switch(self, m):
        """Become another housemate without leaving the house.

        The two characters trade places and scores, so the player stays where
        they are and keeps their health, lives and TRP; switching is a costume
        change, not a way to dodge a beating. The old body goes back to the bots.
        """
        h, a = self.house, self.ent
        ed = self.edition
        cid = m.get("c")
        if not a or cid not in ed.cast_ids:
            return
        b = h.ents[ed.cast_ids.index(cid)]
        if b is a:
            return
        tn = now()
        why = None
        if b.client:
            why = "taken"
        elif a.ko_until or b.ko_until:
            why = "ko"
        elif tn - self.last_switch < SWITCH_CD:
            why = "wait"
        if why:
            self.send_obj({"t": "noswitch", "why": why})
            return
        self.last_switch = tn
        h.unseat(a)
        h.unseat(b)
        for k in ("x", "y", "f", "hp", "lives", "trp", "slaps", "stun", "air", "next_slap", "regen_at", "acc"):
            va, vb = getattr(a, k), getattr(b, k)
            setattr(a, k, vb)
            setattr(b, k, va)
        b.client, b.nick = self, a.nick
        a.client, a.nick = None, ""
        for e in h.ents:
            # grudges follow the player, not the costume
            if e.target == a.i:
                e.target = b.i
            elif e.target == b.i:
                e.target = a.i
        for e in (a, b):
            e.path = []
            e.target = -1
            e.want_seat = -1
            e.rev_until = 0.0
            e.grounded()
        a.wait = tn + random.uniform(1, 3)
        self.ent = b
        h.dirty = True
        ed.playlog.switch(self.sess, ed.cast[b.i]["short"])
        self.welcome()
        h.cast({"t": "bb", "k": "switch", "i": b.i, "o": a.i, "n": b.nick})


async def read_frame(reader):
    h = await reader.readexactly(2)
    op = h[0] & 0x0F
    n = h[1] & 0x7F
    if n == 126:
        n = struct.unpack(">H", await reader.readexactly(2))[0]
    elif n == 127:
        n = struct.unpack(">Q", await reader.readexactly(8))[0]
    if n > 4096:
        raise ValueError("frame too large")
    mask = await reader.readexactly(4) if h[1] & 0x80 else None
    data = await reader.readexactly(n)
    if mask:
        data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
    return op, data


async def ws_session(reader, writer, headers, edition=HINDI_EDITION):
    key = headers.get("sec-websocket-key")
    if not key or len(CLIENTS) >= MAX_CLIENTS or not _game_ready(edition):
        writer.write(b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
        return
    accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
    writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  "Sec-WebSocket-Accept: %s\r\n%s\r\n" % (accept, _game_headers(edition))).encode())
    c = Client(reader, writer, edition=edition)
    CLIENTS.add(c)
    try:
        while c.alive:
            op, data = await asyncio.wait_for(read_frame(reader), 75)
            if op == 8:
                break
            if op == 9:
                writer.write(bytes((0x8A, len(data))) + data)
                continue
            if op != 1:
                continue
            c.seen = _wall()
            t = now()
            if t - c.msg_t > 1:
                c.msg_t, c.msgs = t, 0
            c.msgs += 1
            if c.msgs > 60:
                continue
            try:
                m = json.loads(data.decode("utf-8"))
            except ValueError:
                continue
            if isinstance(m, dict):
                c.on_message(m)
    except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ValueError, OSError):
        pass
    finally:
        c.alive = False
        CLIENTS.discard(c)
        c.leave()


# -------------------------------------------------------------------- static
_gz_cache = {}


def _adsense_pub_id():
    """Return (ca_pub, pub) tuple if ADSENSE_PUB_ID is valid, else (None, None)."""
    raw = os.environ.get("ADSENSE_PUB_ID", "").strip()
    m = _ADSENSE_RE.match(raw)
    if not m:
        return None, None
    pub = m.group(1)
    return "ca-" + pub, pub


def _respond(writer, status, body=b"", ctype="text/plain; charset=utf-8", extra="", head=False, cache_control="no-cache"):
    hdr = ("HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\nCache-Control: %s\r\n"
           "X-Content-Type-Options: nosniff\r\nReferrer-Policy: strict-origin-when-cross-origin\r\n"
           "Connection: close\r\n%s\r\n" % (status, ctype, len(body), cache_control, extra))
    writer.write(hdr.encode() + (b"" if head else body))


def _redirect(writer, target, headers, head=False):
    q = (headers.get("x-bt-query") or "").replace("\r", "").replace("\n", "")
    loc = "%s?%s" % (target, q) if q else target
    return _respond(writer, "301 Moved Permanently", b"", extra="Location: %s\r\n" % loc, head=head)


def _respond_404(writer, head=False):
    root_real = os.path.realpath(ROOT)
    not_found = os.path.realpath(os.path.join(root_real, "404.html"))
    extra = "X-Robots-Tag: noindex, nofollow\r\n"
    if not_found.startswith(root_real + os.sep) and os.path.isfile(not_found):
        with open(not_found, "rb") as f:
            body = f.read()
        return _respond(writer, "404 Not Found", body, MIME[".html"], extra=extra, head=head)
    return _respond(writer, "404 Not Found", b"Not found", extra=extra, head=head)


def _resolve_clean_html(root_real, slug):
    if not slug or "/" in slug or "\\" in slug or "\x00" in slug or slug in _EXCLUDED_HTML_SLUGS or slug in (".", ".."):
        return None
    full = os.path.realpath(os.path.join(root_real, slug + ".html"))
    if full.startswith(root_real + os.sep) and os.path.isfile(full):
        return full
    return None


def _parse_stats_window_param(query):
    window = parse_qs(query or "").get("window", ["all"])[0]
    return window if window in {"24h", "7d", "30d", "all"} else "all"


_EDITION_STATS_API = {f"/api/{ed.id}/stats": ed for ed in EDITIONS.values() if ed.id != "hindi"}
_EDITION_STATS_PAGES = {f"/{ed.id}-stats": ed for ed in EDITIONS.values() if ed.id != "hindi"}
_EDITION_WORLD_PATHS = {
    ("/data/world.json" if ed.id == "hindi" else f"/data/{ed.id}_world.json"): ed
    for ed in EDITIONS.values()
}


def _stats_edition(path, query):
    if path in _EDITION_STATS_API:
        return _EDITION_STATS_API[path]
    game = parse_qs(query or "").get("game", ["hindi"])[0]
    return _ALL_STATS_SCOPE if game == stats_store.ALL_GAMES else EDITIONS.get(game)


def _game_headers(edition):
    game_id, name = (edition.id, edition.name) if edition is not None else ("portal", "Bigg Toss")
    return f"X-Bigtoss-Game-Id: {game_id}\r\nX-Bigtoss-Game-Name: {name}\r\n"


def _respond_api_stats(writer, payload, head=False, status="200 OK"):
    body = json.dumps(payload, separators=(",", ":")).encode()
    return _respond(writer, status, body, MIME[".json"],
                    "X-Robots-Tag: noindex, nofollow\r\n", head,
                    cache_control="no-store")


def serve_static(writer, method, path, headers):
    head = method == "HEAD"
    if method not in ("GET", "HEAD"):
        return _respond(writer, "405 Method Not Allowed")
    if path == "/healthz":
        return _respond(writer, "200 OK", b"ok", extra="X-Robots-Tag: noindex, nofollow\r\n", head=head)
    if path == "/readyz":
        games = {ed.id: _game_ready(ed) for ed in EDITIONS.values()}
        ready = all(games.values()) and _index_ready
        return _respond_api_stats(writer, {"ready": ready, "games": games, "traffic_index": _index_ready},
                                  head=head, status="200 OK" if ready else "503 Service Unavailable")
    if path == "/api/stats" or path in _EDITION_STATS_API:
        query = headers.get("x-bt-query")
        window = _parse_stats_window_param(query)
        edition = _stats_edition(path, query)
        if edition is None:
            return _respond_api_stats(writer, {"error": "unknown game"}, head=head, status="404 Not Found")
        return _respond_api_stats(writer, collect_stats(window, edition), head=head)
    if path == "/api/editions":
        return _respond_api_stats(writer, editions_snapshot(), head=head)

    decoded = unquote(path)
    for p in (path, decoded):
        if (
            not p.startswith("/")
            or "//" in p
            or "\\" in p
            or "\x00" in p
            or any(seg in (".", "..") for seg in p.split("/"))
        ):
            return _respond_404(writer, head=head)

    if decoded == "/index.html":
        return _redirect(writer, "/", headers, head=head)
    if decoded == "/":
        invite = parse_qs(headers.get("x-bt-query") or "").get("h", [""])[0]
        if invite.isascii() and CODE_RE.fullmatch(invite.upper()):
            return _redirect(writer, "/hindi", headers, head=head)
    if decoded in ("/404", "/404/", "/404.html"):
        return _respond_404(writer, head=head)

    _stats_aliases = {"/stats", "/stats/", "/stats.html"}
    for _sp in _EDITION_STATS_PAGES:
        _stats_aliases.update((_sp, _sp + "/"))
    noindex = decoded in _stats_aliases
    if noindex:
        decoded = "/stats.html"
    if decoded == "/favicon.ico":
        decoded = "/favicon.svg"

    root_real = os.path.realpath(ROOT)

    if not noindex and decoded.startswith("/") and not decoded.startswith("//"):
        seg = decoded[1:]
        if seg.endswith(".html"):
            slug = seg[:-5]
            if _resolve_clean_html(root_real, slug):
                return _redirect(writer, "/" + slug, headers, head=head)
        elif seg.endswith("/") and len(seg) > 1:
            slug = seg[:-1]
            if _resolve_clean_html(root_real, slug):
                return _redirect(writer, "/" + slug, headers, head=head)

    gz_ok = "gzip" in headers.get("accept-encoding", "")
    ca_pub = None
    cache_control = "no-cache"
    edition = EDITION_PAGES.get(decoded)
    if edition is not None and not _game_ready(edition):
        return _respond(writer, "503 Service Unavailable", b"This game is not ready yet.", head=head)

    if decoded in _EDITION_WORLD_PATHS:
        ed = _EDITION_WORLD_PATHS[decoded]
        body, ctype, key = ed.world_json, MIME[".json"], (f"{ed.id}_world", len(ed.world_json))
        cache_control = "public, max-age=3600"
    elif decoded == "/ads.txt":
        ads_full = os.path.realpath(os.path.join(root_real, "ads.txt"))
        if ads_full.startswith(root_real + os.sep) and os.path.isfile(ads_full):
            ctype = MIME[".txt"]
            with open(ads_full, "rb") as f:
                body = f.read()
            key = (ads_full, os.path.getmtime(ads_full))
        else:
            _, pub = _adsense_pub_id()
            if not pub:
                return _respond_404(writer, head=head)
            body = ("google.com, %s, DIRECT, f08c47fec0942fa0\n" % pub).encode("utf-8")
            ctype = MIME[".txt"]
            ver = int(hashlib.sha1(body).hexdigest()[:12], 16)
            key = ("ads.txt", ver)
    else:
        rel = decoded.lstrip("/") or "index.html"
        full = os.path.realpath(os.path.join(root_real, rel))
        if not (full.startswith(root_real + os.sep) and os.path.isfile(full)):
            clean_full = _resolve_clean_html(root_real, decoded[1:]) if decoded.startswith("/") and not decoded.startswith("//") else None
            if not clean_full:
                return _respond_404(writer, head=head)
            full = clean_full
        rel_real = os.path.relpath(full, root_real)
        if rel_real == "404.html":
            return _respond_404(writer, head=head)
        if rel_real == "stats.html":
            noindex = True
        ext = os.path.splitext(full)[1].lower()
        ctype = MIME.get(ext, "application/octet-stream")
        cache_control = "public, max-age=3600" if ext in _STATIC_ASSET_EXTS else "no-cache"
        with open(full, "rb") as f:
            body = f.read()
        mtime = os.path.getmtime(full)
        if ctype.startswith("text/html") and not noindex:
            ca_pub, _ = _adsense_pub_id()
            if ca_pub and b"google-adsense-account" not in body.lower():
                meta = ('<meta name="google-adsense-account" content="%s">\n' % ca_pub).encode("utf-8")
                body = _HEAD_CLOSE_RE.sub(lambda m: meta + m.group(0), body, count=1)
        key = (full, mtime, ca_pub) if ca_pub else (full, mtime)

    ver = int(key[1] * 1000) if isinstance(key[1], float) else key[1]
    if ca_pub:
        etag = '"%x-%x-%s"' % (ver, len(body), hashlib.sha1(ca_pub.encode("utf-8")).hexdigest()[:8])
    else:
        etag = '"%x-%x"' % (ver, len(body))
    extra = "ETag: %s\r\n" % etag
    if edition is not None or decoded == "/":
        extra += _game_headers(edition)
    if noindex:
        extra += "X-Robots-Tag: noindex, nofollow\r\n"
    if headers.get("if-none-match", "").strip() == etag:
        return _respond(writer, "304 Not Modified", b"", ctype, extra, head=True, cache_control=cache_control)
    if gz_ok and (ctype.startswith("text/") or "json" in ctype or "svg" in ctype or "xml" in ctype) and len(body) > 600:
        if key not in _gz_cache:
            _gz_cache[key] = gzip.compress(body, 6)
        body = _gz_cache[key]
        extra += "Content-Encoding: gzip\r\nVary: Accept-Encoding\r\n"
    _respond(writer, "200 OK", body, ctype, extra, head, cache_control=cache_control)


async def handle(reader, writer):
    try:
        line = await asyncio.wait_for(reader.readline(), 15)
        parts = line.decode("latin1").split()
        if len(parts) < 2:
            return
        method, target = parts[0], parts[1]
        headers = {}
        for _ in range(80):
            l = await asyncio.wait_for(reader.readline(), 15)
            if l in (b"\r\n", b"\n", b""):
                break
            k, _, v = l.decode("latin1").partition(":")
            headers[k.strip().lower()] = v.strip()
        raw_no_frag = target.split("#", 1)[0]
        path, _, query = raw_no_frag.partition("?")
        headers["x-bt-query"] = query
        if path in EDITION_SOCKETS and headers.get("upgrade", "").lower() == "websocket":
            await ws_session(reader, writer, headers, edition=EDITION_SOCKETS[path])
        elif (path == "/api/stats" or path in _EDITION_STATS_API) and method in ("GET", "HEAD"):
            window = _parse_stats_window_param(query)
            ed = _stats_edition(path, query)
            if ed is None:
                _respond_api_stats(writer, {"error": "unknown game"}, head=(method == "HEAD"), status="404 Not Found")
            else:
                payload = await _collect_stats_async(window, edition=ed)
                _respond_api_stats(writer, payload, head=(method == "HEAD"))
            await writer.drain()
        else:
            serve_static(writer, method, path, headers)
            await writer.drain()
    except (asyncio.TimeoutError, ConnectionError, OSError, ValueError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def game_loop():
    last = now()
    deadline = last + TICK
    while True:
        await asyncio.sleep(max(0, deadline - now()))
        t = now()
        dt = min(0.25, t - last)
        last = t
        for ed in EDITIONS.values():
            for h in list(ed.houses.values()):
                try:
                    h.tick(t, dt)
                except Exception as ex:  # one bad house must not stop the others
                    print("tick error in %s house %s: %r" % (ed.id, h.code, ex), flush=True)
        completed = now()
        deadline += TICK
        if deadline < completed:
            deadline += (math.floor((completed - deadline) / TICK) + 1) * TICK


async def playlog_heartbeat():
    while True:
        await asyncio.sleep(60)
        for ed in EDITIONS.values():
            ed.playlog.tick()


def prepare_release():
    """Run separately while the previous game server still accepts traffic."""
    root, paths, legacy = release_state.managed_paths(STATE_DIR)
    if not ACCESS_LOG or not Path(ACCESS_LOG).is_file() or Path(ACCESS_LOG).is_symlink():
        raise ValueError("the managed release requires the regular Caddy access log")
    live_repo = Path(os.environ.get("BIGTOSS_LIVE_REPO", "/opt/bigtoss"))
    release_state.require_no_stray_play_history(paths, live_repo)
    release_state.require_play_sources(root, paths)
    for ed in EDITIONS.values():
        if ed.id not in paths:
            continue
        playlog.validate_log_source(paths[ed.id])
        playlog.validate_live_play_log(paths[ed.id], ed.id)
    release_state.validate_launch(root, paths, previous_serves_portal=(live_repo / "public/hindi.html").is_file())
    access = None
    for attempt in range(3):
        access = _access_log_paths()
        try:
            release_state.require_replay_sources(legacy, access)
            release_state.verify_observations(root, release_state.legacy_indexes(root, live_repo), access)
            if access != _access_log_paths():
                raise ValueError("the access log rotated during reconciliation; retrying discovery")
            break
        except (ValueError, FileNotFoundError, EOFError):
            if attempt == 2:
                raise
            time.sleep(0.25)
    store = _new_stats_store(db_path=str(paths["index"]), launch_times=release_state.launch_times(root),
                             portal_periods=release_state.portal_periods(root))
    try:
        for attempt in range(3):
            progress = store.refresh()
            if progress["ready"]:
                break
            if attempt < 2:
                time.sleep(0.25)
        if not progress["ready"]:
            raise ValueError(f"traffic replay incomplete: {progress}")
        release_state.require_replay_sources(legacy, _access_log_paths())
    finally:
        store.close()

    def qualify(manifest):
        release_state.qualify_snapshot(root, manifest, paths, playlog.validate_snapshot_play_log)

    snapshot = release_state.find_snapshot(root, paths, ACCESS_LOG, playlog.SCHEMA_VERSION, qualify)
    if snapshot is None:
        groups = [("play-" + game, backup_logs.log_files(str(paths[game]))) for game in EDITIONS if game in paths]
        snapshot = backup_logs.take(
            root / "backups", groups + [("access", _access_log_paths())],
            label=f"release-schema-v{playlog.SCHEMA_VERSION}", schema=playlog.SCHEMA_VERSION,
            key=release_state.backup_key(paths, ACCESS_LOG),
        )
        qualify(snapshot)
    release_state.certify_snapshot(root, paths, ACCESS_LOG, playlog.SCHEMA_VERSION, snapshot)
    print(f"release prepared; verified {snapshot['name']}; {progress['log_files']} traffic log files", flush=True)


async def main():
    global _launch_times, _portal_periods
    snapshot = None
    root = None
    if STATE_DIR:
        root, paths, _ = release_state.managed_paths(STATE_DIR)
        snapshot = release_state.prepared_snapshot(root, paths, ACCESS_LOG, playlog.SCHEMA_VERSION)
        if snapshot is None or not paths["index"].is_file():
            raise ValueError("run the managed release preflight before starting this version")
        release_state.validate_launch(root, paths)
    for ed in EDITIONS.values():
        try:
            if root is not None and ed.id in paths:
                release_state.require_play_sources(root, paths, games=(ed.id,), compare_content=False)
            ed.playlog.open_log(ACCESS_LOG, prepared_backup=snapshot, strict=bool(STATE_DIR))
        except (OSError, ValueError) as exc:
            ed.playlog.problem = str(exc)
        if ed.playlog.storage == "off":
            print("[%s] Play history is OFF: %s" % (ed.id, ed.playlog.problem), flush=True)
        else:
            print("[%s] Play history: %s (%d sessions so far, data format v%d, logs backed up in %s)"
                  % (ed.id, ed.playlog.path, len(ed.playlog.SESSIONS), playlog.SCHEMA_VERSION, ed.playlog.backup["name"]), flush=True)
    server = await asyncio.start_server(handle, HOST, PORT, start_serving=False)
    try:
        if root is not None:
            _launch_times = release_state.register_launches(root)
            release_state.record_serving(root, "portal")
            _portal_periods = release_state.portal_periods(root)
        await server.start_serving()
    except BaseException:
        server.close()
        await server.wait_closed()
        raise
    print("Bigg Toss portal is open: http://localhost:%d (Hindi: /hindi · Marathi: /marathi)" % PORT, flush=True)
    loop = asyncio.get_running_loop()
    warmup = loop.run_in_executor(None, _warm_stats_store)
    asyncio.ensure_future(game_loop())
    asyncio.ensure_future(playlog_heartbeat())
    # Stop cleanly on a restart or deploy so everyone still playing gets their
    # play time written before the process goes away.
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass
    await stop.wait()
    for c in list(CLIENTS):
        c.leave()           # writes each player's leave record with their final score
        c.kill()
    for ed in EDITIONS.values():
        ed.playlog.close_all()
    if not warmup.done():
        await warmup
    _close_stats_store()
    server.close()
    try:
        await asyncio.wait_for(server.wait_closed(), 3)
    except Exception:
        pass


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--prepare-release"]:
            if not STATE_DIR:
                raise ValueError("BIGTOSS_STATE_DIR is required for a managed preflight")
            prepare_release()
        elif sys.argv[1:] == ["--mark-hindi-root"] and STATE_DIR:
            release_state.record_serving(Path(STATE_DIR).resolve(), "hindi")
        elif sys.argv[1:] == ["--register-observed-launch"] and STATE_DIR:
            if not all(os.environ.get(key) for key in ("BIGTOSS_MARATHI_LAUNCHED_AT", "BIGTOSS_PORTAL_LAUNCHED_AT")):
                raise ValueError("specify both observed Unix launch timestamps explicitly")
            root, paths, _ = release_state.managed_paths(STATE_DIR)
            release_state.validate_launch(root, paths)
            print(release_state.register_launches(root), flush=True)
        elif not sys.argv[1:]:
            asyncio.run(main())
        else:
            raise ValueError("usage: server.py [--prepare-release | --mark-hindi-root | --register-observed-launch]")
    except KeyboardInterrupt:
        pass
    except (ValueError, KeyError, OSError, backup_logs.BackupError) as exc:
        sys.exit(f"bigtoss: {exc}")
    finally:
        for ed in EDITIONS.values():
            ed.playlog.close_all()
        _close_stats_store()
