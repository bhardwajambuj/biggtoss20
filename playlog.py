"""Play history: who joined which house and for how long.

Every join and leave is appended to a JSON-lines file that is never rewritten,
truncated or rotated by this code, so the history survives restarts and
deploys. Players are identified by an anonymous random id that their browser
keeps; no IP addresses or names are stored.

File format: one JSON object per line (see SCHEMA below). In v2 every event
carries its game id and name. The old writers used identical v1 event
schemas; only a bound edition source can attribute their untagged records.

If the server dies without writing a leave (crash, kill -9), the session is
closed at the last timestamp seen before the next boot; the heartbeat keeps
that within about a minute of the truth.

Changing the format: edit SCHEMA and raise SCHEMA_VERSION. The next time the
server starts it copies the existing log files into a dated backup folder
(see backup_logs.py) before it writes a single line in the new format. If
that backup cannot be made, nothing is written at all.
"""

import fcntl
import fnmatch
import glob
import heapq
import json
import math
import os
import re
import stat
import sys
import time
import uuid
from types import SimpleNamespace

import backup_logs

# The data model of the play log: every event and the fields it carries.
# _write() refuses anything else, and tests/test_schema_backup.py pins this
# table to SCHEMA_VERSION, so the format cannot change without a new version
# number, and a new version number always triggers a backup first.
SCHEMA_VERSION = 2
GAME_NAMES = {
    "hindi": "Bigg Toss Hindi",
    "marathi": "Bigg Toss Marathi",
    "kannada": "Bigg Toss Kannada",
    "telugu": "Bigg Toss Telugu",
}
_LOG_BINDINGS = {
    "hindi": ("SESSION_LOG", "sessions.jsonl"),
    "marathi": ("MARATHI_SESSION_LOG", "marathi_sessions.jsonl"),
    "kannada": ("KANNADA_SESSION_LOG", "kannada_sessions.jsonl"),
    "telugu": ("TELUGU_SESSION_LOG", "telugu_sessions.jsonl"),
}
_GAME_FIELDS = ("game_id", "game_name")
SCHEMA = {
    "boot": ("e", "ts", "v") + _GAME_FIELDS,
    "join": ("e", "ts", "sid", "u", "house", "pub", "char", "n") + _GAME_FIELDS,
    "char": ("e", "ts", "sid", "char") + _GAME_FIELDS,
    "leave": ("e", "ts", "sid", "dur", "trp", "slaps", "n") + _GAME_FIELDS,
    "tick": ("e", "ts") + _GAME_FIELDS,
}

VISIT_GAP = 30 * 60      # back within this many seconds = the same visit (covers reconnects and deploys)
PID_RE = re.compile(r"^[a-z0-9]{12,32}$")

env_var, default_filename = "SESSION_LOG", "sessions.jsonl"
game_id, game_name = "hindi", GAME_NAMES["hindi"]
_fh = None
_boot = uuid.uuid4().hex
_seq = 0
SESSIONS = []            # every session ever, in join order
ACTIVE = {}              # sid -> session still in progress
storage = "off"          # "custom" | "home" | "repo" | "off"
path = None
backup = None            # manifest of the backup taken for this SCHEMA_VERSION
problem = None           # why nothing is being saved, when storage is "off"


def _candidates_for(env_var="SESSION_LOG", default_filename="sessions.jsonl"):
    env = os.environ.get(env_var)
    if env:
        yield "custom", env
    home = os.path.expanduser("~")
    if home and home not in ("~", "/"):
        # Outside the code checkout on purpose: a deploy that replaces or
        # cleans the checkout must not take the history with it.
        yield "home", os.path.join(home, ".bigtoss", default_filename)
    yield "repo", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", default_filename)


def _candidates():
    yield from _candidates_for("SESSION_LOG", "sessions.jsonl")


def _pid(value):
    return value if isinstance(value, str) and PID_RE.fullmatch(value) else ""


def _timestamp(value):
    try:
        ts = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return ts if -62135596800 <= ts < 253402300800 else None  # UTC years 1–9999


def _signature(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def _check_file(st):
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise OSError("the play log must be a regular, non-aliased file")
    return st


def _check_configured_alias(p, game):
    for other_game, (other_env, other_name) in _LOG_BINDINGS.items():
        if other_game == game:
            continue
        if os.path.basename(p).casefold() == other_name:
            raise OSError("the play log path is reserved for another edition")
        if other := os.environ.get(other_env):
            if os.path.realpath(p) == os.path.realpath(other):
                raise OSError("two editions are configured to use the same play log")
            try:
                if os.path.samefile(p, other):
                    raise OSError("two editions are configured to use the same play log")
            except FileNotFoundError:
                pass


class UnreconciledPlayHistory(OSError):
    """A play source has archives that cannot safely be replayed as one stream."""


class AccessLogAlias(OSError):
    """A proposed play writer points at protected traffic history."""


def _family_name(name, base):
    if name.startswith(base):
        return True
    stem, ext = os.path.splitext(base)
    return bool(ext) and fnmatch.fnmatchcase(name, glob.escape(stem) + "-*" + glob.escape(ext) + "*")


def _family_entries(base):
    parent, name = os.path.split(os.fspath(base))
    try:
        entries = os.scandir(parent or ".")
    except FileNotFoundError:
        return
    with entries:
        for entry in entries:
            if _family_name(entry.name, name):
                yield entry


def _check_access_log_alias(p, access_log=None, append_stat=None):
    configured = (access_log, os.environ.get("ACCESS_LOG", "/var/log/caddy/access.log"))
    protected = {normalize(base) for base in configured if base for normalize in (os.path.abspath, os.path.realpath)}
    if not protected:
        return
    resolved = os.path.realpath(p)
    if append_stat is None:
        try:
            append_stat = os.stat(p)
        except FileNotFoundError:
            pass
    target_parent, target_name = os.path.split(resolved)
    for path in sorted(protected):
        # Inspect both the configured and resolved log families. Do not use
        # backup_logs.log_files(): protection must include symlink entries and
        # even a not-yet-created log/archive name, not just backup inputs.
        parent, name = os.path.split(path)
        if (os.path.realpath(parent).casefold() == target_parent.casefold()
                and _family_name(target_name.casefold(), name.casefold())):
            raise AccessLogAlias("the play log path is reserved for the access log or its archives")
        for entry in _family_entries(path):
            aliased = os.path.realpath(entry.path) == resolved
            if not aliased and append_stat is not None:
                try:
                    aliased = os.path.samestat(append_stat, entry.stat())
                except FileNotFoundError:
                    continue  # Caddy can rotate between the scan and stat.
            if aliased:
                raise AccessLogAlias("the play log aliases protected access history: %s" % entry.path)


def _check_rotated_play_source(p):
    name = os.path.basename(p)
    for entry in _family_entries(p):
        if entry.name == name:
            continue
        info = entry.stat(follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_size:
            raise UnreconciledPlayHistory(
                "unreconciled rotated play history at %s; no events will be appended" % entry.path
            )


def validate_log_source(p, access_log=None):
    """Reject aliases and rotated play sources whose overlap/order is unknown.

    Call in managed preflight/startup before registering a launch. Unlike
    Caddy archives, play logs have no rotation protocol: an arbitrary sibling
    could be a copy or have a join in one file and its leave in another.
    """
    _check_access_log_alias(p, access_log)
    _check_rotated_play_source(p)


def _log_fd(p, flags, *, lock=True):
    # O_NOFOLLOW rejects leaf symlinks. Link count rejects hardlink aliases;
    # inode-level locking also catches same-path and symlinked-parent aliases.
    fd = os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o666)
    try:
        _check_file(os.fstat(fd))
        if lock:
            writer = bool(flags & os.O_APPEND)
            try:
                fcntl.flock(fd, (fcntl.LOCK_EX if writer else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            except BlockingIOError as e:
                raise OSError("the play log is already open for writing") from e
            _check_file(os.fstat(fd))
    except (OSError, ValueError):
        os.close(fd)
        raise
    return fd


def _pinned_lines(fh, remaining):
    """Unbuffered reads confined to an observed file size (no read-ahead)."""
    pending = bytearray()
    while remaining:
        block = fh.read(min(remaining, 64 * 1024))
        if not block:
            raise OSError("the live play log shortened during validation")
        remaining -= len(block)
        parts = block.split(b"\n")
        pending.extend(parts[0])
        if len(pending) > 1024 * 1024:
            raise ValueError("the live play log contains an oversized event")
        if len(parts) > 1:
            yield bytes(pending) + b"\n"
            for line in parts[1:-1]:
                yield line + b"\n"
            pending = bytearray(parts[-1])
    if pending:
        yield bytes(pending)


def _live_lines(fh, p, signature):
    # Parse a bounded prefix. If new bytes arrive, check their next observed
    # prefix too, but do not follow the file indefinitely on a busy server.
    offset = 0
    for _ in range(3):
        size = signature[2]
        yield from _pinned_lines(fh, size - offset)
        current = _signature(_check_file(os.stat(p, follow_symlinks=False)))
        if current[:2] != signature[:2]:
            raise OSError("the live play log was replaced during validation")
        if current[2] < size or (size and os.pread(fh.fileno(), 1, size - 1) != b"\n"):
            raise OSError("the validated play log prefix changed during validation")
        if current == signature:
            return
        if current[2] == size:
            raise OSError("the live play log changed without appending")
        offset, signature = size, current
    raise OSError("the live play log kept growing during validation; retry preflight")


def _replay(p, bound_game, legacy_bound=False, require_complete=False, *, live=False):
    """Return recovered sessions and the source's append eligibility."""
    sessions, opened, last_ts, legacy_rows = [], {}, None, set()
    partial, foreign_game, unbound_legacy = False, False, False
    # Very early Hindi logs could predate the versioned boot record. The
    # actual v1 Marathi writer always emitted {"e":"boot","v":1} first.
    legacy_epoch = legacy_bound and bound_game == "hindi"

    def finish(r, end):
        r["dur"] = max(0.0, end - r["ts"])

    def cut():      # close crashed sessions at the last valid sign of life in this boot
        for r in opened.values():
            finish(r, last_ts)
        opened.clear()

    def reject(line_no, reason):
        if require_complete:
            raise ValueError("cannot replay %s line %d: %s" % (p, line_no, reason))

    try:
        fd = _log_fd(p, os.O_RDONLY, lock=not live)
    except FileNotFoundError:
        if require_complete and not live:
            raise
        return sessions, False, None, None
    with os.fdopen(fd, "rb", buffering=0 if live else -1) as fh:
        signature = _signature(os.fstat(fh.fileno()))
        lines = _live_lines(fh, p, signature) if live else fh
        for line_no, line in enumerate(lines, 1):
            if not line.endswith(b"\n"):
                reject(line_no, "incomplete final line")
                partial = True
                # A short write may have lost only the delimiter. Recover a
                # complete final observation for reports but never append to
                # an unterminated source, even if its JSON decodes.
            try:
                ev = json.loads(line.decode("utf-8"))
            except (ValueError, RecursionError):
                reject(line_no, "invalid JSON event")
                continue
            if not isinstance(ev, dict):
                reject(line_no, "expected a JSON object")
                continue
            kind, ts = ev.get("e"), _timestamp(ev.get("ts"))
            if not isinstance(kind, str) or kind not in SCHEMA or ts is None:
                reject(line_no, "unknown event or invalid timestamp")
                continue
            legacy = not any(k in ev for k in _GAME_FIELDS)
            if legacy:
                if not legacy_bound:
                    reject(line_no, "legacy event lacks a trusted edition binding")
                    unbound_legacy = True
                    continue
                if kind == "boot":
                    version = ev.get("v", 1 if bound_game == "hindi" else None)
                    if type(version) is not int or version != 1:
                        reject(line_no, "unbound or unsupported legacy boot")
                        continue
                elif not legacy_epoch:
                    reject(line_no, "unbound legacy event outside a v1 boot")
                    continue
            else:
                event_game = ev.get("game_id")
                # The ID is the stable edition identity. A prior display
                # name remains valid historical metadata and is never edited.
                if not isinstance(event_game, str) or event_game not in GAME_NAMES:
                    reject(line_no, "missing or mismatched game identity")
                    continue
                if event_game != bound_game:
                    reject(line_no, "event belongs to another edition")
                    foreign_game = True
                    continue
                if not isinstance(ev.get("game_name"), str):
                    reject(line_no, "missing or mismatched game identity")
                    continue
            if require_complete:
                expected = set(SCHEMA[kind])
                if legacy:
                    expected.difference_update(_GAME_FIELDS)
                    if kind == "boot" and bound_game == "hindi" and "v" not in ev:
                        expected.remove("v")
                if set(ev) != expected:
                    reject(line_no, "event fields do not match its schema")
                if kind == "boot" and not legacy:
                    version = ev.get("v")
                    if type(version) is not int or not 2 <= version <= SCHEMA_VERSION:
                        reject(line_no, "unsupported tagged boot version")
            if kind == "boot":
                cut()
                last_ts = ts
                legacy_epoch = legacy
                continue
            sid = ev.get("sid")
            if kind in ("join", "char", "leave") and (not isinstance(sid, str) or not sid):
                reject(line_no, "missing session ID")
                continue
            key = legacy, sid
            char = ev.get("char")
            if kind in ("join", "char") and (not isinstance(char, str) or not char):
                reject(line_no, "invalid character")
                continue
            if kind == "join":
                house = ev.get("house")
                if not isinstance(house, str) or not house or key in opened:
                    reject(line_no, "invalid house or duplicate open session")
                    continue
                r = {"sid": sid, "ts": ts, "u": _pid(ev.get("u")), "house": house,
                     "pub": 1 if ev.get("pub") else 0, "char": char, "dur": None, "segs": [(ts, char)]}
                opened[key] = r
                if not require_complete:
                    sessions.append(r)
                    if legacy:
                        legacy_rows.add(id(r))
            elif kind == "char":
                r = opened.get(key)
                if not r or ts < r["segs"][-1][0]:
                    reject(line_no, "character switch has no matching session or predates it")
                    continue
                if r["char"] != char:
                    r["char"] = char
                    r["segs"].append((ts, char))
            elif kind == "leave":
                r = opened.pop(key, None)
                if not r:
                    reject(line_no, "leave has no matching session")
                    continue
                # v1 reported its independently rounded duration; keep that
                # value. v2 times use the same event clock end to end.
                d = ev.get("dur")
                if legacy and isinstance(d, (int, float)) and _timestamp(d) is not None:
                    r["dur"] = max(0.0, d)
                else:
                    finish(r, ts)
            last_ts = ts if last_ts is None else max(last_ts, ts)
        if not live and signature != _signature(_check_file(os.fstat(fh.fileno()))):
            raise OSError("the play log changed during recovery")
    cut()
    problem = None
    if foreign_game:
        # A foreign edition's valid tags invalidate this file's provenance for
        # untagged records; only explicitly attributable sessions are safe.
        sessions = [r for r in sessions if id(r) not in legacy_rows]
        problem = "the play log contains events belonging to another edition"
    elif unbound_legacy:
        problem = "the play log contains legacy events without a trusted edition binding"
    return sessions, partial, signature, problem


def validate_snapshot_play_log(path, game_id):
    """Prove that a checksum-verified, inactive base copy is fully replayable.

    The caller binds the copy to an explicitly verified manifest group/source,
    not its basename. Never pass the active writer's path. An empty copy is
    valid; a missing copy or a malformed, partial, foreign, or unbound record
    raises OSError or ValueError. An unmatched join can represent an in-flight
    session or a crash and is recoverable at the last recorded timestamp.
    """
    if not isinstance(game_id, str) or game_id not in GAME_NAMES:
        raise ValueError("unknown game for play snapshot: %r" % (game_id,))
    _replay(path, game_id, legacy_bound=True, require_complete=True)


def validate_live_play_log(path, game_id):
    """Validate the current managed base using read-only, lock-free replay.

    The configured source is the verified edition binding for v1. A missing
    source is allowed on first launch. A present file must stay regular and
    non-aliased, and its validated prefix must end at a complete record.
    """
    if not isinstance(game_id, str) or game_id not in GAME_NAMES:
        raise ValueError("unknown game for live play log: %r" % (game_id,))
    _check_configured_alias(path, game_id)
    validate_log_source(path)
    _replay(path, game_id, legacy_bound=True, require_complete=True, live=True)


def _load_into(p, sessions, bound_game="hindi"):
    recovered, _, _, _ = _replay(p, bound_game, legacy_bound=os.path.basename(p) == _LOG_BINDINGS[bound_game][1])
    sessions.extend(recovered)


def _load(p):
    recovered, _, _, _ = _replay(p, "hindi", legacy_bound=True)
    SESSIONS.extend(recovered)


def _format_event(kind, fields):
    names = SCHEMA[kind][1:]
    if set(fields) != set(names):
        raise ValueError("play log event %r does not match SCHEMA" % kind)
    ev = {"e": kind}
    for k in names:
        ev[k] = fields[k]
    return json.dumps(ev, separators=(",", ":"), allow_nan=False) + "\n"


def _close(fh):
    if fh is not None:
        try:
            fh.close()
        except OSError:
            pass


def _write_state(state, kind, **fields):
    if any(field in fields for field in _GAME_FIELDS):
        raise ValueError("the play log supplies its own game identity")
    line = _format_event(kind, {**fields, "game_id": state.game_id, "game_name": state.game_name})
    fh = state._fh
    if fh is None:
        return
    try:
        data = line.encode("utf-8")
        if fh.write(data) != len(data):
            raise OSError("short write")
    except OSError as e:
        # The file is unbuffered. Never retry a possibly partial record or try
        # to repair the source; leave recovery of complete prior lines intact.
        state._fh, state.storage = None, "off"
        state.problem = "cannot append to the play log (%s): %s" % (kind, e)
        _close(fh)


def _write(kind, **fields):
    _write_state(sys.modules[__name__], kind, **fields)


def _open_state(state, access_log, prepared_backup, strict):
    if state._fh is not None:
        return
    if strict:
        p = os.environ.get(state.env_var)
        if not p and state.game_id not in ("hindi", "marathi") and os.environ.get("BIGTOSS_STATE_DIR"):
            p = os.path.join(os.environ["BIGTOSS_STATE_DIR"], state.default_filename)
        if not p:
            state.problem = "no configured play log (set %s)" % state.env_var
            return
        candidates = [("custom", p)]
    else:
        candidates = _candidates_for(state.env_var, state.default_filename)
    state.problem = "no writable place for the play log (set %s)" % state.env_var
    for kind, p in candidates:
        try:
            _check_configured_alias(p, state.game_id)
            validate_log_source(p, access_log)
            legacy_env, legacy_name = _LOG_BINDINGS[state.game_id]
            legacy_bound = state.env_var == legacy_env or os.path.basename(p) == legacy_name
            sessions, partial, signature, replay_problem = _replay(p, state.game_id, legacy_bound)
        except OSError as e:
            state.problem = "cannot read the play log: %s" % e
            if strict and isinstance(e, (AccessLogAlias, UnreconciledPlayHistory)):
                raise
            return
        if signature is not None:
            # Keep showing recovered history even if appending is blocked.
            state.SESSIONS[:] = sessions
            state.ACTIVE.clear()
            state.path = p
        bk = prepared_backup
        if strict and not (isinstance(bk, dict) and isinstance(bk.get("name"), str) and bk["name"]):
            state.problem = "no verified backup was supplied for the configured play log"
            return
        if partial:
            state.problem = "the play log has an incomplete final line; no events will be appended"
            return
        if replay_problem:
            state.problem = replay_problem + "; no events will be appended"
            return
        try:
            os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
            flags = os.O_WRONLY | os.O_APPEND
            if signature is None:
                flags |= os.O_CREAT | os.O_EXCL
            fh = os.fdopen(_log_fd(p, flags), "ab", buffering=0)
        except OSError as e:
            state.problem = "cannot open the play log for appending: %s" % e
            if strict or signature is not None:
                return
            continue
        if not strict:
            full = os.path.abspath(p)
            root = os.path.join(os.path.dirname(full), "backups")
            try:
                groups = [("play", backup_logs.log_files(full))]
                if access_log:
                    groups.append(("access", backup_logs.log_files(access_log)))
                bk, fresh = backup_logs.ensure_for_schema(root, SCHEMA_VERSION, groups, key=full)
                if not fresh:
                    problems = backup_logs.verify(os.path.join(root, bk["name"]))
                    if problems:
                        raise backup_logs.BackupError("; ".join(problems))
            except (backup_logs.BackupError, OSError, ValueError, TypeError, KeyError) as e:
                _close(fh)
                state.problem = "the log files could not be backed up before using data format v%d: %s" % (
                    SCHEMA_VERSION, e)
                return
        try:
            _check_configured_alias(p, state.game_id)
            st = os.fstat(fh.fileno())
            _check_access_log_alias(p, access_log, append_stat=st)
            _check_rotated_play_source(p)
            opened = _signature(_check_file(st))
            if signature is not None and opened != signature:
                raise OSError("the play log changed before opening it for appending")
            if opened != _signature(os.stat(p, follow_symlinks=False)):
                raise OSError("the configured play log changed before appending")
            if signature is None and opened[2]:
                raise OSError("the new play log is not empty")
        except OSError as e:
            _close(fh)
            state.problem = "cannot open the play log for appending: %s" % e
            if strict and isinstance(e, (AccessLogAlias, UnreconciledPlayHistory)):
                raise
            return
        if signature is None:
            state.SESSIONS.clear()
            state.ACTIVE.clear()
        state._fh, state.storage, state.path, state.backup, state.problem = fh, kind, p, bk, None
        state._write("boot", ts=time.time(), v=SCHEMA_VERSION)
        return


def open_log(access_log=None, prepared_backup=None, strict=False):
    """Recover and open the Hindi play log at startup.

    Managed (strict) startup uses only SESSION_LOG and requires a manifest
    from the caller-verified snapshot; unmanaged startup takes its own
    verifiable schema backup before appending. Unreconciled rotated history
    aborts managed startup so that launch cannot hide part of the history.
    """
    _open_state(sys.modules[__name__], access_log, prepared_backup, strict)


def _start_session(state, pid, house, public, char, players):
    state._seq += 1
    sid = "%s-%s-%d" % (state.game_id, state._boot, state._seq)
    r = {"sid": sid, "ts": time.time(), "u": _pid(pid), "house": house,
         "pub": 1 if public else 0, "char": char, "dur": None}
    r["segs"] = [(r["ts"], char)]      # (since when, character): grows when the player switches
    state.SESSIONS.append(r)
    state.ACTIVE[sid] = r
    state._write("join", ts=r["ts"], sid=sid, u=r["u"], house=house, pub=r["pub"], char=char, n=players)
    return r


def start(pid, house, public, char, players):
    """A player entered a house. Returns the session to hand back to end()."""
    return _start_session(sys.modules[__name__], pid, house, public, char, players)


def _switch_session(state, r, char):
    if not r or state.ACTIVE.get(r["sid"]) is not r or r["char"] == char:
        return
    t = max(time.time(), r["segs"][-1][0])
    r["char"] = char
    r["segs"].append((t, char))
    state._write("char", ts=t, sid=r["sid"], char=char)


def switch(r, char):
    """The player became another character without leaving the house."""
    _switch_session(sys.modules[__name__], r, char)


def _end_session(state, r, trp=0, slaps=0, players=0, at=None):
    if not r or state.ACTIVE.get(r["sid"]) is not r:
        return
    t = time.time()
    if at is not None:
        t = min(t, at)
    t = max(t, r["ts"])
    r["dur"] = t - r["ts"]
    state.ACTIVE.pop(r["sid"], None)
    state._write("leave", ts=t, sid=r["sid"], dur=r["dur"], trp=trp, slaps=slaps, n=players)


def end(r, trp=0, slaps=0, players=0, at=None):
    """The player left. `at` backdates the end to when they were last heard
    from, for connections that went quiet and then timed out."""
    _end_session(sys.modules[__name__], r, trp=trp, slaps=slaps, players=players, at=at)


def tick():
    """Heartbeat, so a crash loses at most the time since the last one."""
    if ACTIVE:
        _write("tick", ts=time.time())


def close_all():
    """Clean shutdown: everyone still playing gets a proper leave record."""
    for r in list(ACTIVE.values()):
        end(r)


# ------------------------------------------------------------------- reports
def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return 0.0
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _mask(code, public):
    """Private house codes work as invite passwords, so reports only hint at them."""
    return code if public else code[:2] + "***"


_DAY = 86400
_IST = 19800  # India Standard Time is UTC+5:30 and does not observe daylight saving.
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_RETURN_DAYS = (2, 7, 15)


def _ist_day(ts):
    return math.floor((ts + _IST) / _DAY)


def _ist_weekday(day):
    """Monday is 0. 1970-01-01, IST day 0, was a Thursday."""
    return (day + 3) % 7


def _ist_date(day):
    return time.strftime("%Y-%m-%d", time.gmtime(day * _DAY))


def _empty_day():
    return {"visits": 0, "play": 0.0, "who": set(), "back": set(), "visits_with_play": 0}


def _mark_presence(days, start, end):
    """IST calendar days touched by the half-open interval [start, end)."""
    if end <= start:
        days.add(_ist_day(start))
        return
    t = start
    while t < end:
        day = _ist_day(t)
        days.add(day)
        nxt = (day + 1) * _DAY - _IST
        if nxt <= t:
            break
        t = nxt


def _counted_spans(v, until):
    """Play intervals that count for this report, clipped to each row's launch."""
    spans = []
    for r, end in v.get("rows") or ():
        bound = r.get("report_from", -math.inf)
        stop = min(end, until)
        if r["ts"] >= bound and r["ts"] < until and stop <= r["ts"]:
            spans.append((r["ts"], r["ts"]))
            continue
        start = max(r["ts"], bound)
        if start < stop:
            spans.append((start, stop))
    return spans


def _retention(visits, until):
    """D2, D7, and D15 are later IST days. Day 1 is the first visit.

    A player is eligible for DN only when that later day has fully ended
    before `until`. Playing in either edition counts once the visits have
    already been merged. Untracked joins have no identity to follow.
    """
    by_user = {}
    for v in visits:
        if not v["u"]:
            continue
        spans = _counted_spans(v, until)
        if not spans:
            continue
        rec = by_user.setdefault(v["u"], {"first": spans[0][0], "days": set()})
        for start, end in spans:
            rec["first"] = min(rec["first"], start)
            _mark_presence(rec["days"], start, end)
    current = _ist_day(until)
    report = []
    for n in _RETURN_DAYS:
        eligible = returned = 0
        for rec in by_user.values():
            target = _ist_day(rec["first"]) + (n - 1)
            if target >= current:
                continue
            eligible += 1
            returned += target in rec["days"]
        report.append({
            "day": n,
            "returned": returned,
            "eligible": eligible,
            "pct": round(100 * returned / eligible) if eligible else None,
        })
    return {"timezone": "Asia/Kolkata", "offset_seconds": _IST, "days": report}


def _activity_heatmap(visits, lower, until):
    """Average distinct tracked players for each Monday–Sunday hour in IST.

    Each weekday-hour averages every time that hour occurs inside the window,
    including hours with nobody playing. Hours the window does not cover are
    omitted. A player in two editions during one hour counts once.
    """
    tracked = [v for v in visits if v["u"]]
    spans = [(v["u"], start, end) for v in tracked for start, end in _counted_spans(v, until)]
    if lower == -math.inf:
        lower = min((start for _u, start, _end in spans), default=until)
    present = {}
    if lower < until:
        for uid, start, end in spans:
            a = max(start, lower)
            b = end
            if b <= a:
                if lower <= start < until:
                    day, hour, _ = _ist_hour(start)
                    present.setdefault((day, hour), set()).add(uid)
                continue
            t = a
            while t < b:
                day, hour, nxt = _ist_hour(t)
                present.setdefault((day, hour), set()).add(uid)
                if nxt <= t:
                    break
                t = nxt
    samples = [[[] for _ in range(24)] for _ in range(7)]
    if lower < until:
        last = _ist_day(until - 1e-9)
        for day in range(_ist_day(lower), last + 1):
            wd = _ist_weekday(day)
            for hour in range(24):
                start = day * _DAY - _IST + hour * 3600
                end = start + 3600
                if end <= lower or start >= until:
                    continue
                samples[wd][hour].append(len(present.get((day, hour), ())))
    players, counts = [], []
    for wd in range(7):
        row, nrow = [], []
        for hour in range(24):
            vals = samples[wd][hour]
            nrow.append(len(vals))
            row.append(round(sum(vals) / len(vals), 1) if vals else None)
        players.append(row)
        counts.append(nrow)
    return {
        "timezone": "Asia/Kolkata",
        "offset_seconds": _IST,
        "weekdays": list(_WEEKDAYS),
        "players": players,
        "samples": counts,
    }


def _ist_hour(ts):
    shifted = ts + _IST
    day = math.floor(shifted / _DAY)
    hour_index = math.floor(shifted / 3600)
    return day, hour_index % 24, (hour_index + 1) * 3600 - _IST


def _session_rows(sessions, until):
    rows = []
    for r in sorted(sessions, key=lambda r: (r["ts"], r["sid"])):
        start = r["ts"]
        if start >= until:
            break
        end = r["ts"] + r["dur"] if r["dur"] is not None else math.inf
        # A known browser has one identity in this game. Unknown joins are
        # always separate, even when timestamps or legacy ids coincide.
        person = (True, r["u"]) if r["u"] else (False, len(rows))
        rows.append((r, person, min(end, until), end > until))
    return rows


def _visits(rows):
    visits, last = [], {}
    for r, person, end_ts, active in rows:
        v = last.get(person) if r["u"] else None
        if v and r["ts"] - v["end"] <= VISIT_GAP:
            v["end"] = max(v["end"], end_ts)
            v["active"] = v["active"] or active
        else:
            v = {"person": person, "u": r["u"], "start": r["ts"], "end": end_ts, "play": 0.0,
                 "n": (v["n"] + 1) if v else 1, "active": active, "rows": []}
            visits.append(v)
            if r["u"]:
                last[person] = v
        v["rows"].append((r, end_ts))
    return visits


def _attributed_spans(spans):
    """Partition a visit's play time: earliest session wins overlap (sid breaks ties)."""
    pending = iter(sorted(spans))
    waiting = next(pending, None)
    if waiting is None:
        return
    heap, t = [], waiting[0]
    while waiting or heap:
        while waiting and waiting[0] <= t:
            start, priority, end, char = waiting
            heapq.heappush(heap, (priority, end, char))
            waiting = next(pending, None)
        while heap and heap[0][1] <= t:
            heapq.heappop(heap)
        if heap:
            _, end, char = heap[0]
            stop = min(end, waiting[0]) if waiting else end
            yield t, stop, char
            t = stop
        elif waiting:
            t = waiting[0]


def _daily(when, days):
    day = math.floor(when / _DAY)
    return days.setdefault(day, {"visits": 0, "play": 0.0, "who": set(), "back": set(), "visits_with_play": 0})


def _character(char, chars):
    return chars.setdefault(char, {"char": char, "picks": 0, "visits": 0, "play": 0.0, "who": set()})


def _report_lower(r, lower):
    return max(lower, r.get("report_from", -math.inf))


def _house_key(r):
    return r.get("game_id"), r["house"]


def _report_game(row):
    return {"game_name": row["game_name"]} if "game_name" in row else {}


def _visit_in_window(v, lower):
    return v["start"] >= _report_lower(v["rows"][0][0], lower)


def _visit_play(v, lower, until, days, chars, ist_days=None):
    start = v["start"]
    if _visit_in_window(v, lower):
        d = _daily(start, days)
        d["visits"] += 1
        if ist_days is not None:
            ist = ist_days.setdefault(_ist_day(start), _empty_day())
            ist["visits"] += 1
        if v["u"]:
            d["who"].add(v["u"])
            if v["n"] >= 2:
                d["back"].add(v["u"])
            if ist_days is not None:
                ist["who"].add(v["u"])
                if v["n"] >= 2:
                    ist["back"].add(v["u"])
    spans, touched, play_days, ist_play_days = [], set(), set(), set()
    for priority, (r, end) in enumerate(v["rows"]):
        row_lower = _report_lower(r, lower)
        segs = r["segs"]
        for i, (t0, char) in enumerate(segs):
            if t0 >= until:
                break
            # A recorded selection is a pick even when it did not win any
            # dwell time (an immediate switch/leave or another tab playing).
            if row_lower <= t0:
                c = _character(char, chars)
                c["picks"] += 1
                touched.add(char)
            a = max(row_lower, t0)
            b = min(end, segs[i + 1][0]) if i + 1 < len(segs) else end
            if a < b:
                spans.append((a, priority, b, char))
    for a, b, char in _attributed_spans(spans):
        c = _character(char, chars)
        c["play"] += b - a
        v["play"] += b - a
        touched.add(char)
        while a < b:
            day = math.floor(a / _DAY)
            utc_end = min(b, (day + 1) * _DAY)
            ist_day = _ist_day(a)
            ist_end = min(b, (ist_day + 1) * _DAY - _IST)
            step = min(utc_end, ist_end)
            _daily(a, days)["play"] += step - a
            play_days.add(day)
            if ist_days is not None:
                ist_days.setdefault(ist_day, _empty_day())["play"] += step - a
                ist_play_days.add(ist_day)
            a = step
    for day in play_days:
        days[day]["visits_with_play"] += 1
    if ist_days is not None:
        for day in ist_play_days:
            ist_days[day]["visits_with_play"] += 1
    for char in touched:
        chars[char]["visits"] += 1
        chars[char]["who"].add(v["person"])


def _houses(rows, lower):
    houses, cur = [], {}
    # At equal starts, attach instantaneous joins to a house that actually
    # has occupants, if one exists at that instant.
    ordered = sorted(rows, key=lambda row: (row[0]["ts"], row[2] <= row[0]["ts"]))
    for r, person, end, active in ordered:
        start = r["ts"]
        key = _house_key(r)
        h = cur.get(key)
        # Half-open occupancy: even at an equal timestamp the old house
        # emptied before the next join, unless someone stayed inside.
        if h is None or start >= h["end"]:
            h = cur[key] = {"code": r["house"], "pub": r["pub"], "start": start, "end": end,
                            "who": set(), "joins": 0, "ev": [], "active": False,
                            "lower": _report_lower(r, lower), **_report_game(r)}
            houses.append(h)
        h["end"] = max(h["end"], end)
        a = max(start, h["lower"])
        if a < end:
            h["ev"].extend(((a, 1, person), (end, -1, person)))
        if start >= h["lower"] or a < end:
            h["who"].add(person)
            h["joins"] += int(start >= h["lower"])
            h["active"] = h["active"] or active
    for h in houses:
        if not h["who"]:
            continue
        # Integrate distinct occupants, not connections. Endings before
        # starts at a tie cannot inflate the peak.
        counts, peak, play = {}, 0, 0.0
        t0 = max(h["lower"], h["start"])
        for t, step, person in sorted(h["ev"]):
            play += len(counts) * (t - t0)
            n = counts.get(person, 0) + step
            if n:
                counts[person] = n
            else:
                counts.pop(person)
            peak = max(peak, len(counts))
            t0 = t
        h["peak"], h["play"] = peak, play
        yield h


def _recent_visit(v, until):
    r = v["rows"][-1][0]
    char = next(ch for t, ch in reversed(r["segs"]) if t < until)
    return {"t": round(v["start"]), "house": _mask(r["house"], r["pub"]), "pub": r["pub"], "char": char,
            "play": round(v["play"]), "n": v["n"], "active": v["active"], "who": v["u"][:4],
            "houses": len({_house_key(joined) for joined, _ in v["rows"]}), **_report_game(r)}


def _compute_stats(state, since=None, recent=40, now_ts=None):
    until = time.time() if now_ts is None else float(now_ts)
    lower = -math.inf if since is None else float(since)
    rows = _session_rows(state.SESSIONS, until)
    visits = _visits(rows)
    days, ist_days, chars = {}, {}, {}
    for v in visits:
        _visit_play(v, lower, until, days, chars, ist_days)
    win = [v for v in visits if _visit_in_window(v, lower)]
    hwin = list(_houses(rows, lower))
    known = {v["u"] for v in win if v["u"]}
    returning = {v["u"] for v in win if v["u"] and v["n"] >= 2}
    plays = [v["play"] for v in visits if v["play"] > 0]
    total = sum(plays)
    def _day_rows(bucket, label):
        return [{"t": label(day),
                 "visits": d["visits"], "visits_with_play": d["visits_with_play"], "players": len(d["who"]),
                 "new_players": len(d["who"] - d["back"]), "returning": len(d["back"]),
                 "avg_play": round(d["play"] / d["visits_with_play"], 1) if d["visits_with_play"] else 0,
                 "total_play": round(d["play"])}
                for day, d in sorted(bucket.items(), reverse=True)]

    daily = _day_rows(days, lambda day: time.strftime("%Y-%m-%d", time.gmtime(day * _DAY)))
    ist_daily = _day_rows(ist_days, _ist_date)
    ranked = sorted(chars.values(), key=lambda c: (-c["picks"], -c["play"], c["char"]))
    bk = state.backup
    recent = max(0, recent)

    return {
        "tracking": state.storage != "off",
        "storage": state.storage,
        "problem": state.problem,
        "game_id": state.game_id,
        "game_name": state.game_name,
        "schema": SCHEMA_VERSION,
        "backup": {"name": bk["name"], "at": round(bk.get("created") or 0),
                   "files": len(bk.get("files", [])), "bytes": bk.get("bytes", 0)} if bk else None,
        "since": round(rows[0][0]["ts"]) if rows else None,
        "window_since": since,
        "until": until,
        "visit_gap_min": VISIT_GAP // 60,
        "visits": len(win),
        "visits_with_play": len(plays),
        "players": len(known),
        "untracked_visits": sum(1 for v in win if not v["u"]),
        "new_players": len(known - returning),
        "returning_players": len(returning),
        "returning_pct": round(100 * len(returning) / len(known)) if known else 0,
        "avg_play": round(total / len(plays), 1) if plays else 0,
        "median_play": round(_median(plays), 1),
        "total_play": round(total),
        "playing_now": len({person for _, person, _, active in rows if active}),
        "houses": len(hwin),
        "houses_started": sum(1 for h in hwin if h["start"] >= h["lower"]),
        "shared_houses": sum(1 for h in hwin if h["peak"] >= 2),
        "max_together": max((h["peak"] for h in hwin), default=0),
        "top_char": ranked[0]["char"] if ranked else None,
        "characters": [{"char": c["char"], "picks": c["picks"], "visits": c["visits"],
                        "players": len(c["who"]), "play": round(c["play"])}
                       for c in ranked],
        "daily": daily,
        "ist_daily": ist_daily,
        "retention": _retention(visits, until),
        "activity_heatmap": _activity_heatmap(visits, lower, until),
        "recent": [_recent_visit(v, until) for v in reversed(win[-recent:])] if recent else [],
        "house_list": [{"t": round(h["start"]), "code": _mask(h["code"], h["pub"]), "pub": h["pub"], "players": len(h["who"]),
                        "peak": h["peak"], "joins": h["joins"], "play": round(h["play"]),
                        "open": round(h["end"] - max(h["start"], h["lower"])), "active": h["active"], **_report_game(h)}
                       for h in reversed(hwin[-recent:])] if recent else [],
    }


def stats(since=None, recent=40, now_ts=None):
    """Hindi report for [since, now_ts), with all earlier history if since is None.

    Visits/cohorts count visit starts; durations only use wall time inside
    the window. A carry-in contributes to visits_with_play, not visits.
    """
    return _compute_stats(sys.modules[__name__], since, recent, now_ts)


def combined_stats(states, since=None, recent=40, now_ts=None, launches=None):
    """Report one visit timeline per browser across editions, without rewriting the logs."""
    sessions, unavailable = [], []
    for state in states:
        if state.storage == "off":
            unavailable.append(state.game_name)
        launch = (launches or {}).get(state.game_id)
        labels = {}
        for row in state.SESSIONS:
            segs = [(t, labels.setdefault(char, f"{char} · {state.game_name}")) for t, char in row["segs"]]
            sessions.append({**row, "segs": segs, "game_id": state.game_id,
                             "game_name": state.game_name, "report_from": -math.inf if launch is None else launch})
    tracking = len(unavailable) < len(states)
    snapshot = SimpleNamespace(SESSIONS=sessions, storage="combined" if tracking else "off",
                               problem=None if tracking else "no edition is saving play history", backup=None,
                               game_id="all", game_name="All games")
    report = _compute_stats(snapshot, since, recent, now_ts)
    report["unavailable_games"] = unavailable
    return report


class PlayLog:
    """Isolated play-history tracker for an edition (e.g. Marathi)."""

    def __init__(self, env_var, default_filename, game_id=None):
        self.env_var = env_var
        self.default_filename = default_filename
        if game_id is None:
            game_id = next(
                (gid for gid, (ev, fn) in _LOG_BINDINGS.items() if env_var == ev or default_filename == fn),
                "hindi",
            )
        self.game_id, self.game_name = game_id, GAME_NAMES[game_id]
        self._fh = None
        self._boot = uuid.uuid4().hex
        self._seq = 0
        self.SESSIONS = []
        self.ACTIVE = {}
        self.storage = "off"
        self.path = None
        self.backup = None
        self.problem = None

    def _write(self, kind, **fields):
        _write_state(self, kind, **fields)

    def open_log(self, access_log=None, prepared_backup=None, strict=False):
        """Recover and open this edition's play log (see module open_log)."""
        _open_state(self, access_log, prepared_backup, strict)

    def start(self, pid, house, public, char, players):
        return _start_session(self, pid, house, public, char, players)

    def switch(self, r, char):
        _switch_session(self, r, char)

    def end(self, r, trp=0, slaps=0, players=0, at=None):
        _end_session(self, r, trp=trp, slaps=slaps, players=players, at=at)

    def tick(self):
        if self.ACTIVE:
            self._write("tick", ts=time.time())

    def close_all(self):
        for r in list(self.ACTIVE.values()):
            self.end(r)

    def reset_for_tests(self):
        _close(self._fh)
        self._fh = None
        self.SESSIONS = []
        self.ACTIVE = {}
        self.storage = "off"
        self.path = None
        self.backup = None
        self.problem = None

    def stats(self, since=None, recent=40, now_ts=None):
        return _compute_stats(self, since, recent, now_ts)


marathi_playlog = PlayLog("MARATHI_SESSION_LOG", "marathi_sessions.jsonl", game_id="marathi")
kannada_playlog = PlayLog("KANNADA_SESSION_LOG", "kannada_sessions.jsonl", game_id="kannada")
telugu_playlog = PlayLog("TELUGU_SESSION_LOG", "telugu_sessions.jsonl", game_id="telugu")
