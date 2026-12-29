"""Incremental, read-only SQLite-backed aggregator for Caddy JSON access logs.

Design invariants:
  - Access log files are ONLY ever opened read-only ("rb"). They are never
    modified, renamed, truncated, or deleted.
  - Raw IP addresses are never stored in SQLite or emitted in any output.
    Non-empty IPs are keyed-hashed with a random per-DB 32-byte HMAC-SHA256
    secret stored in the `meta` table.
  - Compatible with Python 3.8.10+ and SQLite 3.31.1+ using stdlib only.
  - Supports both logrotate-style (access.log-YYYY-MM-DD[.gz]) and Caddy-rolled
    (access-YYYY-MM-DDTHH-MM-SS.mmm*.log.gz) archives via backup_logs.log_files.
"""

import bisect
import calendar
import ctypes
import errno
import gzip
import hashlib
import hmac
import json
import math
import os
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import zlib

import backup_logs

SCHEMA_VERSION = "1"
LOGGING_SINCE_DATE = "2026-11-27"
LOGGING_SINCE_NOTE = "Access logging started 2026-11-27; earlier traffic was not recorded."

_STATS_SKIP = frozenset((
    "/stats", "/marathi-stats", "/kannada-stats", "/telugu-stats",
    "/api/stats", "/api/marathi/stats", "/api/kannada/stats", "/api/telugu/stats",
    "/api/editions", "/healthz", "/favicon.ico",
))
_KIND_PAGE = 1
_KIND_GAME = 2
_KIND_OTHER = 3
_LIVE_KEY = "__live__"
_BATCH_SIZE = 5000


def parse_window(raw, now_ts=None):
    """Return earliest unix ts to include, or None for all history."""
    if not raw or raw in ("all", "forever", "history"):
        return None
    now = time.time() if now_ts is None else float(now_ts)
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
    if not isinstance(raw, str) or len(raw) < 2 or raw[-1] not in units:
        return now - 86400
    try:
        return now - float(raw[:-1]) * units[raw[-1]]
    except ValueError:
        return now - 86400


class _Tx:
    """Explicit SQLite transaction context manager for isolation_level=None."""

    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        self._conn.execute("BEGIN")
        return self._conn

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is None:
            self._conn.execute("COMMIT")
        else:
            try:
                self._conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        return False


def _fill_slots(bucket_counts, start_ts, end_ts, step, fmt, since):
    """Continuous UTC series. Quiet slots stay with zero so the axis is not compressed."""
    if start_ts is None or end_ts is None:
        return []
    t0 = int(start_ts) - (int(start_ts) % step)
    t1 = int(end_ts) - (int(end_ts) % step)
    if since is not None:
        t0 = max(t0, int(since) - (int(since) % step))
    if t0 > t1:
        return []
    cap = 24 * 120 if step == 3600 else 4000
    min_t0 = t1 - (cap - 1) * step
    if t0 < min_t0:
        t0 = min_t0
    out = []
    t = t0
    while t <= t1:
        bucket_id = t // step
        label = time.strftime(fmt, time.gmtime(t))
        n = bucket_counts.get(bucket_id, 0)
        out.append({"t": label, "users": n, "distinct": n})
        t += step
        if len(out) > cap:
            break
    if len(out) > cap:
        out = out[-cap:]
    return out


def _day_str_to_id(day_str):
    """Convert 'YYYY-MM-DD' to UTC day_id (unix_ts // 86400), or None if invalid."""
    if not isinstance(day_str, str) or len(day_str) != 10:
        return None
    try:
        tm = time.strptime(day_str, "%Y-%m-%d")
    except ValueError:
        return None
    return calendar.timegm(tm) // 86400


class StatsStore:
    """Incremental SQLite-backed store for Caddy JSON access logs."""

    def __init__(self, access_log, db_path=None, page_uris=("/", ""), ws_prefix="/ws"):
        self.access_log = access_log
        self._requested_db_path = db_path
        self._page_uris = tuple(page_uris)
        self._ws_prefix = ws_prefix
        self._db_path = None
        self._db_mode = "memory"
        self._conn = None
        self._ip_salt = b""
        self._lock = threading.RLock()
        self._init_warnings = []
        self._last_unreadable = []
        self._last_corrupt = []
        self._last_discovered = []
        self._init_db()

    def _is_unsafe_db_path(self, db_path):
        """Refuse any DB path that could collide with log or play-history files."""
        low = db_path.lower()
        if low.endswith((".log", ".jsonl", ".gz")):
            return True
        real_db = os.path.realpath(db_path)
        if self.access_log:
            if real_db == os.path.realpath(self.access_log):
                return True
            for p in backup_logs.log_files(self.access_log):
                if real_db == os.path.realpath(p):
                    return True
        return False

    # ----------------------------------------------------------------- DB setup
    def _init_db(self):
        self._init_warnings = []
        if not self._requested_db_path or self._requested_db_path == ":memory:":
            self._open_memory()
            return

        db_path = os.path.abspath(self._requested_db_path)
        if self._is_unsafe_db_path(db_path):
            self._init_warnings.append(
                "Refusing unsafe STATS_DB path %s (must not point to a log file); using in-memory store"
                % os.path.basename(db_path)
            )
            self._open_memory()
            return
        self._db_path = db_path
        try:
            parent = os.path.dirname(db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            conn = self._connect_file(db_path)
            self._ensure_schema(conn)
            self._conn = conn
            self._db_mode = "sqlite"
            return
        except sqlite3.DatabaseError as err:
            self._close_quietly(locals().get("conn"))
            msg = str(err).lower()
            is_corrupt = (
                not isinstance(err, sqlite3.OperationalError)
                or "not a database" in msg
                or "malformed" in msg
                or "corrupt" in msg
            )
            if is_corrupt and self._try_rebuild_corrupt_file(db_path, err):
                return
            self._init_warnings.append(
                "Stats cache DB unavailable (%s); using in-memory store" % err
            )
            self._open_memory()
        except OSError as err:
            self._close_quietly(locals().get("conn"))
            self._init_warnings.append(
                "Stats cache DB unavailable (%s); using in-memory store" % err
            )
            self._open_memory()

    def _try_rebuild_corrupt_file(self, db_path, orig_err):
        """Move aside a corrupt SQLite cache file (never touch logs) and recreate."""
        stamp = "%d" % int(time.time())
        try:
            for suffix in ("", "-wal", "-shm", "-journal"):
                src = db_path + suffix
                if os.path.exists(src):
                    os.replace(src, "%s.corrupt.%s%s" % (db_path, stamp, suffix))
            conn = self._connect_file(db_path)
            self._ensure_schema(conn)
            self._conn = conn
            self._db_mode = "sqlite"
            self._init_warnings.append(
                "Recovered stats cache DB after corruption (%s); rebuilt from access logs" % orig_err
            )
            return True
        except (sqlite3.Error, OSError):
            self._close_quietly(locals().get("conn"))
            return False

    def _connect_file(self, db_path):
        conn = sqlite3.connect(
            db_path,
            timeout=30.0,
            isolation_level=None,
            check_same_thread=False,
        )
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA temp_store=MEMORY")
        except Exception:
            self._close_quietly(conn)
            raise
        return conn

    def _open_memory(self):
        conn = sqlite3.connect(
            ":memory:",
            isolation_level=None,
            check_same_thread=False,
        )
        try:
            self._ensure_schema(conn)
        except Exception:
            self._close_quietly(conn)
            raise
        self._conn = conn
        self._db_mode = "memory"

    @staticmethod
    def _close_quietly(conn):
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def _ensure_schema(self, conn):
        # Touch sqlite_master to trigger DatabaseError early if file is corrupt.
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='meta'"
        ).fetchone()
        need_reset = False
        if row is not None:
            ver_row = conn.execute(
                "SELECT v FROM meta WHERE k='schema_version'"
            ).fetchone()
            if ver_row is None or ver_row[0] != SCHEMA_VERSION:
                need_reset = True

        with _Tx(conn):
            if need_reset:
                conn.execute("DROP TABLE IF EXISTS events")
                conn.execute("DROP TABLE IF EXISTS sources")
                conn.execute("DROP TABLE IF EXISTS meta")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS meta ("
                "  k TEXT PRIMARY KEY,"
                "  v TEXT NOT NULL"
                ")"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS sources ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  source_key TEXT UNIQUE NOT NULL,"
                "  path TEXT NOT NULL,"
                "  inode INTEGER,"
                "  size INTEGER,"
                "  mtime_ns INTEGER,"
                "  byte_offset INTEGER,"
                "  is_gz INTEGER,"
                "  done INTEGER,"
                "  bad_lines INTEGER DEFAULT 0"
                ")"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS events ("
                "  source_id INTEGER NOT NULL,"
                "  ts REAL NOT NULL,"
                "  hour_id INTEGER NOT NULL,"
                "  day_id INTEGER NOT NULL,"
                "  ip_hash BLOB,"
                "  kind INTEGER NOT NULL"
                ")"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_source ON events(source_id)")
            conn.execute(
                "INSERT OR IGNORE INTO meta(k, v) VALUES ('schema_version', ?)",
                (SCHEMA_VERSION,),
            )
            conn.execute(
                "INSERT OR IGNORE INTO meta(k, v) VALUES ('ip_salt', ?)",
                (os.urandom(32).hex(),),
            )

        salt_row = conn.execute("SELECT v FROM meta WHERE k='ip_salt'").fetchone()
        self._ip_salt = bytes.fromhex(salt_row[0])

    def close(self):
        with self._lock:
            self._close_quietly(self._conn)
            self._conn = None

    # ------------------------------------------------------------ line parsing
    def _hash_ip(self, ip):
        if not ip:
            return None
        return hmac.new(self._ip_salt, ip.encode("utf-8"), hashlib.sha256).digest()[:12]

    def _parse_line(self, raw_line):
        """Parse one JSONL access-log line.

        Returns (tuple_or_None, is_bad_line).
        Tuple format: (ts, hour_id, day_id, ip_hash, kind).
        """
        if isinstance(raw_line, bytes):
            text = raw_line.decode("utf-8", errors="replace").strip()
        else:
            text = raw_line.strip()
        if not text:
            return None, False
        try:
            e = json.loads(text)
        except ValueError:
            return None, True
        if not isinstance(e, dict):
            return None, True
        ts = e.get("ts")
        if not isinstance(ts, (int, float)) or isinstance(ts, bool) or not math.isfinite(ts):
            return None, True
        req = e.get("request")
        if req is None:
            req = {}
        elif not isinstance(req, dict):
            return None, True
        raw_uri = req.get("uri")
        if raw_uri is None or raw_uri == "":
            uri = "/"
        elif isinstance(raw_uri, str):
            uri = raw_uri.split("?")[0]
        else:
            return None, True
        if uri in _STATS_SKIP or uri.startswith("/apple-touch"):
            return None, False
        try:
            status = int(e.get("status") or 0)
        except (TypeError, ValueError):
            return None, True
        raw_ip = req.get("client_ip") or req.get("remote_ip") or ""
        if not isinstance(raw_ip, str):
            raw_ip = ""
        ip = raw_ip.split("%")[0]
        if ip.startswith("::ffff:"):
            ip = ip[7:]
        is_page = uri in self._page_uris and status < 400
        is_game = uri.startswith(self._ws_prefix) and status in (101, 200)
        if is_page:
            kind = _KIND_PAGE
        elif is_game:
            kind = _KIND_GAME
        else:
            kind = _KIND_OTHER
        ts_f = float(ts)
        ts_int = int(math.floor(ts_f))
        hour_id = ts_int // 3600
        day_id = ts_int // 86400
        ip_hash = self._hash_ip(ip)
        return (ts_f, hour_id, day_id, ip_hash, kind), False

    # --------------------------------------------------------------- ingestion
    def _source_key_for(self, path, live_real):
        if live_real and os.path.realpath(path) == live_real:
            return _LIVE_KEY
        return "file:" + os.path.basename(path)

    def _get_source(self, source_key):
        return self._conn.execute(
            "SELECT id, path, inode, size, mtime_ns, byte_offset, is_gz, done, bad_lines "
            "FROM sources WHERE source_key = ?",
            (source_key,),
        ).fetchone()

    def _insert_events(self, source_id, rows):
        if not rows:
            return
        self._conn.executemany(
            "INSERT INTO events(source_id, ts, hour_id, day_id, ip_hash, kind) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(source_id, r[0], r[1], r[2], r[3], r[4]) for r in rows],
        )

    def _ingest_plain(self, path, source_key):
        """Incrementally ingest an uncompressed log file (live or rotated)."""
        try:
            pre_st = os.stat(path)
        except FileNotFoundError:
            return False, 0
        except OSError:
            self._last_unreadable.append(os.path.basename(path))
            return False, 0

        existing = self._get_source(source_key)
        if existing is not None:
            src_id, _, prev_ino, prev_size, prev_mtime, prev_off, prev_gz, _, _ = existing
            if (
                prev_gz == 0
                and prev_ino == pre_st.st_ino
                and prev_size == pre_st.st_size
                and prev_mtime == pre_st.st_mtime_ns
            ):
                # File unchanged on disk (same inode, size, mtime_ns); do not reopen.
                return False, 0

        try:
            fh = open(path, "rb")
        except FileNotFoundError:
            return False, 0
        except OSError:
            self._last_unreadable.append(os.path.basename(path))
            return False, 0

        events_added = 0
        with fh:
            st = os.fstat(fh.fileno())
            existing = self._get_source(source_key)
            if existing is not None:
                src_id, _, prev_ino, prev_size, prev_mtime, prev_off, prev_gz, _, _ = existing
                if (
                    prev_gz == 0
                    and prev_ino == st.st_ino
                    and st.st_size >= (prev_off or 0)
                ):
                    reset = False
                    start_offset = prev_off or 0
                else:
                    reset = True
                    start_offset = 0
            else:
                src_id = None
                reset = True
                start_offset = 0

            fh.seek(start_offset)
            new_offset = start_offset
            bad_delta = 0
            batch = []

            with _Tx(self._conn):
                if src_id is None:
                    cur = self._conn.execute(
                        "INSERT INTO sources(source_key, path, inode, size, mtime_ns, byte_offset, is_gz, done, bad_lines) "
                        "VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0)",
                        (source_key, path, st.st_ino, st.st_size, st.st_mtime_ns, start_offset),
                    )
                    src_id = cur.lastrowid
                elif reset:
                    self._conn.execute("DELETE FROM events WHERE source_id = ?", (src_id,))
                    self._conn.execute(
                        "UPDATE sources SET path=?, inode=?, size=?, mtime_ns=?, byte_offset=0, is_gz=0, done=0, bad_lines=0 "
                        "WHERE id=?",
                        (path, st.st_ino, st.st_size, st.st_mtime_ns, src_id),
                    )

                while True:
                    raw_line = fh.readline()
                    if not raw_line:
                        break
                    if not raw_line.endswith(b"\n"):
                        # Partial line at EOF (Caddy mid-write): do not ingest or advance byte_offset.
                        break
                    new_offset += len(raw_line)
                    ev, is_bad = self._parse_line(raw_line)
                    if is_bad:
                        bad_delta += 1
                    elif ev is not None:
                        batch.append(ev)
                        if len(batch) >= _BATCH_SIZE:
                            self._insert_events(src_id, batch)
                            events_added += len(batch)
                            batch = []

                if batch:
                    self._insert_events(src_id, batch)
                    events_added += len(batch)

                if reset:
                    self._conn.execute(
                        "UPDATE sources SET path=?, inode=?, size=?, mtime_ns=?, byte_offset=?, is_gz=0, done=0, bad_lines=? "
                        "WHERE id=?",
                        (path, st.st_ino, st.st_size, st.st_mtime_ns, new_offset, bad_delta, src_id),
                    )
                else:
                    self._conn.execute(
                        "UPDATE sources SET path=?, inode=?, size=?, mtime_ns=?, byte_offset=?, is_gz=0, done=0, "
                        "bad_lines = bad_lines + ? WHERE id=?",
                        (path, st.st_ino, st.st_size, st.st_mtime_ns, new_offset, bad_delta, src_id),
                    )
        return True, events_added

    def _ingest_gz(self, path, source_key):
        """Ingest a .gz archive once; roll back and retry later if incomplete/corrupt."""
        try:
            pre_st = os.stat(path)
        except FileNotFoundError:
            return False, 0
        except OSError:
            self._last_unreadable.append(os.path.basename(path))
            return False, 0

        existing = self._get_source(source_key)
        if existing is not None:
            src_id, _, prev_ino, prev_size, prev_mtime, _, prev_gz, prev_done, _ = existing
            if (
                prev_gz == 1
                and prev_done == 1
                and prev_ino == pre_st.st_ino
                and prev_size == pre_st.st_size
                and prev_mtime == pre_st.st_mtime_ns
            ):
                # Completed immutable archive unchanged on disk; never reopen or decompress.
                return False, 0

        try:
            raw_fh = open(path, "rb")
        except FileNotFoundError:
            return False, 0
        except OSError:
            self._last_unreadable.append(os.path.basename(path))
            return False, 0

        events_added = 0
        with raw_fh:
            st = os.fstat(raw_fh.fileno())
            if st.st_size == 0:
                self._last_corrupt.append(os.path.basename(path))
                return True, 0
            existing = self._get_source(source_key)
            src_id = existing[0] if existing is not None else None
            bad_count = 0
            batch = []

            try:
                with _Tx(self._conn):
                    if src_id is None:
                        cur = self._conn.execute(
                            "INSERT INTO sources(source_key, path, inode, size, mtime_ns, byte_offset, is_gz, done, bad_lines) "
                            "VALUES (?, ?, ?, ?, ?, 0, 1, 0, 0)",
                            (source_key, path, st.st_ino, st.st_size, st.st_mtime_ns),
                        )
                        src_id = cur.lastrowid
                    else:
                        self._conn.execute("DELETE FROM events WHERE source_id = ?", (src_id,))

                    with gzip.GzipFile(fileobj=raw_fh, mode="rb") as gz_fh:
                        while True:
                            raw_line = gz_fh.readline()
                            if not raw_line:
                                break
                            ev, is_bad = self._parse_line(raw_line)
                            if is_bad:
                                bad_count += 1
                            elif ev is not None:
                                batch.append(ev)
                                if len(batch) >= _BATCH_SIZE:
                                    self._insert_events(src_id, batch)
                                    events_added += len(batch)
                                    batch = []

                    if batch:
                        self._insert_events(src_id, batch)
                        events_added += len(batch)

                    self._conn.execute(
                        "UPDATE sources SET path=?, inode=?, size=?, mtime_ns=?, byte_offset=?, is_gz=1, done=1, bad_lines=? "
                        "WHERE id=?",
                        (path, st.st_ino, st.st_size, st.st_mtime_ns, st.st_size, bad_count, src_id),
                    )
            except (EOFError, zlib.error, OSError):
                # Transaction already rolled back by _Tx; do not mark done=1 so next refresh retries.
                self._last_corrupt.append(os.path.basename(path))
                return True, 0

        return True, events_added

    def refresh(self):
        """Scan log directory and incrementally ingest any new or changed files."""
        with self._lock:
            self._last_unreadable = []
            self._last_corrupt = []

            discovered = backup_logs.log_files(self.access_log)
            self._last_discovered = list(discovered)

            live_real = os.path.realpath(self.access_log) if self.access_log else ""
            active_keys = set()
            files_read = 0
            files_skipped = 0
            events_added = 0

            for path in discovered:
                source_key = self._source_key_for(path, live_real)
                active_keys.add(source_key)
                if path.endswith(".gz"):
                    did_read, added = self._ingest_gz(path, source_key)
                else:
                    did_read, added = self._ingest_plain(path, source_key)
                if did_read:
                    files_read += 1
                    events_added += added
                else:
                    files_skipped += 1

            # Prune sources whose files are no longer present on disk (e.g. rotated away).
            existing_sources = self._conn.execute(
                "SELECT id, source_key FROM sources"
            ).fetchall()
            stale_ids = [row[0] for row in existing_sources if row[1] not in active_keys]
            if stale_ids:
                with _Tx(self._conn):
                    for sid in stale_ids:
                        self._conn.execute("DELETE FROM events WHERE source_id = ?", (sid,))
                        self._conn.execute("DELETE FROM sources WHERE id = ?", (sid,))

            self._last_unreadable = sorted(set(self._last_unreadable))
            self._last_corrupt = sorted(set(self._last_corrupt))

            return {
                "log_files": len(discovered),
                "files_read": files_read,
                "files_skipped": files_skipped,
                "events_added": events_added,
                "unreadable_files": list(self._last_unreadable),
                "corrupt_files": list(self._last_corrupt),
            }

    # --------------------------------------------------------- health & audit
    def _own_db_basenames(self, log_dir_real):
        if not self._db_path:
            return set()
        if os.path.realpath(os.path.dirname(self._db_path)) != log_dir_real:
            return set()
        base = os.path.basename(self._db_path)
        return {
            base,
            base + "-wal",
            base + "-shm",
            base + "-journal",
        }

    def audit_health(self, play_stats=None):
        """Return blind-spot diagnostics and warnings (never containing raw IPs)."""
        with self._lock:
            unreadable = set(self._last_unreadable)
            corrupt = sorted(set(self._last_corrupt))
            unmatched = []
            extra_warnings = list(self._init_warnings)

            discovered = backup_logs.log_files(self.access_log)
            discovered_real = {os.path.realpath(p) for p in discovered}
            for p in discovered:
                if not os.access(p, os.R_OK):
                    unreadable.add(os.path.basename(p))

            log_dir = os.path.dirname(os.path.abspath(self.access_log)) if self.access_log else ""
            base_stem = os.path.splitext(os.path.basename(self.access_log or ""))[0]
            if log_dir and os.path.isdir(log_dir):
                log_dir_real = os.path.realpath(log_dir)
                ignore_names = self._own_db_basenames(log_dir_real)
                try:
                    entries = sorted(os.listdir(log_dir))
                except OSError as err:
                    entries = []
                    extra_warnings.append("Cannot list access log directory: %s" % err)
                for name in entries:
                    if name.startswith(".") or name in ignore_names:
                        continue
                    if self._db_path and name.startswith(os.path.basename(self._db_path) + ".corrupt."):
                        continue
                    full = os.path.join(log_dir, name)
                    if not os.path.isfile(full) or os.path.islink(full):
                        continue
                    real = os.path.realpath(full)
                    if real in discovered_real:
                        continue
                    try:
                        st = os.stat(full)
                    except OSError:
                        continue
                    if not os.access(full, os.R_OK) and base_stem and name.startswith(base_stem):
                        unreadable.add(name)
                    if st.st_size > 0:
                        unmatched.append(name)

            bad_row = self._conn.execute(
                "SELECT COALESCE(SUM(bad_lines), 0) FROM sources"
            ).fetchone()
            bad_lines = int(bad_row[0] or 0)

            gap_days = self._compute_gap_days(play_stats)

            unreadable_list = sorted(unreadable)
            unmatched_list = sorted(set(unmatched))

            warnings = list(extra_warnings)
            if unreadable_list:
                warnings.append("Unreadable log file(s): " + ", ".join(unreadable_list))
            if unmatched_list:
                warnings.append("Unmatched non-empty file(s) in log dir: " + ", ".join(unmatched_list))
            if corrupt:
                warnings.append("Corrupt or incomplete archive(s): " + ", ".join(corrupt))
            if bad_lines > 0:
                warnings.append("Skipped %d malformed log line(s)" % bad_lines)
            if gap_days:
                warnings.append(
                    "Access log has 0 events on day(s) with playlog activity: " + ", ".join(gap_days)
                )

            return {
                "status": "ok" if not warnings else "warn",
                "db_mode": self._db_mode,
                "unreadable_files": unreadable_list,
                "unmatched_files": unmatched_list,
                "corrupt_files": corrupt,
                "bad_lines": bad_lines,
                "gap_days": gap_days,
                "warnings": warnings,
            }

    def _compute_gap_days(self, play_stats):
        if not isinstance(play_stats, dict):
            return []
        daily = play_stats.get("daily")
        if not isinstance(daily, list) or not daily:
            return []

        day_rows = self._conn.execute(
            "SELECT DISTINCT day_id FROM events"
        ).fetchall()
        event_day_ids = {r[0] for r in day_rows}
        first_access_day = (
            time.strftime("%Y-%m-%d", time.gmtime(min(event_day_ids) * 86400))
            if event_day_ids
            else None
        )

        gaps = []
        for row in daily:
            if not isinstance(row, dict):
                continue
            day_str = row.get("t")
            visits = row.get("visits") or 0
            if not day_str or visits <= 0:
                continue
            day_id = _day_str_to_id(day_str)
            if day_id is None:
                continue
            if day_id in event_day_ids:
                continue
            if day_str >= LOGGING_SINCE_DATE or (
                first_access_day is not None and day_str >= first_access_day
            ):
                gaps.append(day_str)

        return sorted(set(gaps))

    # --------------------------------------------------------------- querying
    def collect(self, window="all", play_stats=None, now_ts=None):
        """Refresh from disk and aggregate metrics for `window`."""
        with self._lock:
            now_val = time.time() if now_ts is None else float(now_ts)
            cache_key = window or "all"
            since = parse_window(window, now_ts=now_val)

            self.refresh()

            if since is not None:
                where = "WHERE ts >= ?"
                params = (since,)
            else:
                where = ""
                params = ()

            summary = self._conn.execute(
                "SELECT "
                "  COUNT(*), "
                "  MIN(ts), "
                "  MAX(ts), "
                "  COALESCE(SUM(CASE WHEN kind = 1 THEN 1 ELSE 0 END), 0), "
                "  COALESCE(SUM(CASE WHEN kind = 2 THEN 1 ELSE 0 END), 0), "
                "  COALESCE(SUM(CASE WHEN kind = 3 THEN 1 ELSE 0 END), 0), "
                "  COUNT(DISTINCT ip_hash), "
                "  COUNT(DISTINCT CASE WHEN kind = 1 THEN ip_hash END), "
                "  COUNT(DISTINCT CASE WHEN kind = 2 THEN ip_hash END) "
                "FROM events " + where,
                params,
            ).fetchone()

            events = int(summary[0] or 0)
            first_ts = summary[1]
            last_ts = summary[2]
            pages = int(summary[3] or 0)
            games = int(summary[4] or 0)
            other = int(summary[5] or 0)
            distinct_ips = int(summary[6] or 0)
            distinct_visitors = int(summary[7] or 0)
            distinct_players = int(summary[8] or 0)

            hour_rows = self._conn.execute(
                "SELECT hour_id, "
                "  COUNT(DISTINCT ip_hash), "
                "  COUNT(DISTINCT CASE WHEN kind IN (1, 2) THEN ip_hash END) "
                "FROM events " + where + " GROUP BY hour_id",
                params,
            ).fetchall()
            by_hour_map = {r[0]: int(r[1] or 0) for r in hour_rows}
            by_hour_active_map = {r[0]: int(r[2] or 0) for r in hour_rows}

            day_rows = self._conn.execute(
                "SELECT day_id, COUNT(DISTINCT ip_hash) "
                "FROM events " + where + " GROUP BY day_id",
                params,
            ).fetchall()
            by_day_map = {r[0]: int(r[1] or 0) for r in day_rows}

            end_bound = now_val
            if last_ts is not None and last_ts > end_bound:
                end_bound = last_ts
            start_bound = first_ts if first_ts is not None else end_bound
            if since is not None:
                start_bound = since

            hourly_active = _fill_slots(
                by_hour_active_map, start_bound, end_bound, 3600, "%Y-%m-%d %H:00", since
            )
            hour_series = _fill_slots(
                by_hour_map, start_bound, end_bound, 3600, "%Y-%m-%d %H:00", since
            )
            day_series = _fill_slots(
                by_day_map, start_bound, end_bound, 86400, "%Y-%m-%d", since
            )

            health = self.audit_health(play_stats=play_stats)

            return {
                "window": cache_key,
                "events": events,
                "from": int(first_ts) if first_ts else None,
                "to": int(last_ts) if last_ts else None,
                "generated_at": int(now_val),
                "pages": pages,
                "distinct_visitors": distinct_visitors,
                "game_sessions": games,
                "distinct_players": distinct_players,
                "distinct_ips": distinct_ips,
                "other_requests": other,
                "hourly_active": hourly_active,
                "by_hour": hour_series,
                "by_day": day_series,
                "log_files": len(self._last_discovered),
                "logging_since_note": LOGGING_SINCE_NOTE,
                "stats_engine": "sqlite" if self._db_mode == "sqlite" else "sqlite-memory",
                "health": health,
            }


_GAME_DB_APPLICATION = 0x42544753  # BTGS; not the legacy StatsStore database.
_GAME_DB_VERSION = 1
_MIN_TS = -62135596800  # 0001-01-01 UTC
_MAX_TS = 253402300800  # 10000-01-01 UTC, exclusive
_MAX_SERIES_BUCKETS = 360
_PORTAL_NAME = "Bigg Toss"
ALL_GAMES = "all"
IST_OFFSET = 19800  # UTC+5:30. Day and hour buckets for the dashboard use this.
_DEFAULT_GAMES = {
    "hindi": {"id": "hindi", "name": "Bigg Toss Hindi", "page_paths": ("/hindi",), "socket_path": "/ws"},
    "marathi": {"id": "marathi", "name": "Bigg Toss Marathi",
                "page_paths": ("/marathi",), "socket_path": "/marathi-ws"},
}


class _IncompleteArchiveLine(EOFError):
    """The gzip container is readable, but its final JSON record is incomplete."""


class GameStatsStore:
    """One append-only traffic index for all games, portal, and other site traffic.

    The database stores hashed path/header identities, never raw request
    metadata. Apply the current registry and launch times at query time so a
    corrected cutover or route does not require deleting or replaying history.
    A serving journal supplies half-open portal_periods for untagged root
    traffic; None uses the legacy single-cutover fallback.
    """

    def __init__(self, access_log, db_path=None, games=None, launch_times=None, *, portal_periods=None):
        self.access_log = os.path.abspath(access_log) if access_log else ""
        self._lock = threading.RLock()
        self._db_mode = "memory"
        self._db_path = None
        self._warnings = []
        self._conn = None
        self._report = {}
        self._launches = {
            key: float(value) for key, value in (launch_times or {}).items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
            and _MIN_TS <= value < _MAX_TS
        }
        self._portal_launch = self._launches.get("portal", self._launches.get("marathi"))
        if portal_periods is None:
            portal_periods = () if self._portal_launch is None else ((self._portal_launch, None),)
        periods = []
        for start, end in portal_periods:
            if (not _MIN_TS <= start < _MAX_TS
                    or (end is not None and not start <= end < _MAX_TS)
                    or (periods and (periods[-1][1] is None or start < periods[-1][1]))):
                raise ValueError("portal periods must be ordered, non-overlapping Unix timestamp intervals")
            periods.append((start, end))
        self._portal_starts = tuple(start for start, _ in periods)
        self._portal_ends = tuple(end for _, end in periods)
        if self._portal_launch is None and periods:
            self._portal_launch = periods[0][0]
        self._games = {}
        owners = {}
        for game_id, game in (_DEFAULT_GAMES if games is None else games).items():
            if game_id in (ALL_GAMES, "portal", "sitewide") or game.get("id") != game_id:
                raise ValueError("Invalid game registry ID: %r" % game_id)
            pages = tuple(dict.fromkeys(path or "/" for path in game["page_paths"]))
            socket_path = game["socket_path"]
            for path in (*pages, socket_path):
                if not isinstance(path, str) or not path.startswith("/") or "?" in path:
                    raise ValueError("Invalid traffic route for %s" % game_id)
                if path == "/" and game_id == "hindi" and path in pages and path != socket_path:
                    continue  # root has its own historical cutover rule
                if path == "/" or path in owners:
                    raise ValueError("Ambiguous traffic route: %s" % path)
                owners[path] = game_id
            self._games[game_id] = (game["name"], tuple(p for p in pages if p != "/"), socket_path)
        if db_path is None:
            db_path = (os.path.join(os.path.dirname(self.access_log),
                                    "." + os.path.basename(self.access_log) + ".games-v1.sqlite3")
                       if self.access_log else ":memory:")
        self._open_db(os.fspath(db_path))
        self._conn.create_function("portal_active", 1, self._portal_active, deterministic=True)
        self._root_key = self._token("/")
        self._route_keys = {
            self._token(path) for _, paths, socket_path in self._games.values()
            for path in (*paths, socket_path)
        } | {self._root_key}

    def _unsafe_path(self, path):
        # Refuse future log archive names as well as symlink/hardlink aliases.
        protected_names = {"stats.db", "marathi_stats.db"}
        protected_paths = {
            os.path.realpath(os.environ[key])
            for key in ("STATS_DB", "MARATHI_STATS_DB", "SESSION_LOG", "MARATHI_SESSION_LOG")
            if os.environ.get(key) and os.environ[key] != ":memory:"
        }
        log_paths = {self.access_log, os.path.realpath(self.access_log)} if self.access_log else set()
        for suffix in ("", "-wal", "-shm", "-journal"):
            candidate = path + suffix
            resolved = os.path.realpath(candidate)
            name = os.path.basename(resolved).casefold()
            if (resolved in protected_paths or name in protected_names
                    or name.endswith((".log", ".json", ".jsonl", ".gz", ".zip"))
                    or os.path.islink(candidate)):
                return True
            for log in log_paths:
                directory, base = os.path.split(log.casefold())
                stem, ext = os.path.splitext(base)
                if os.path.dirname(resolved).casefold() == directory and (
                    name.startswith(base) or (ext and name.startswith(stem + "-") and ext in name)
                ):
                    return True
            try:
                info = os.lstat(candidate)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return True
            if suffix:
                if not os.path.exists(path):
                    return True  # Never take ownership of orphaned SQLite sidecars.
                # SQLite may overwrite or remove its own sidecars. Do not
                # let it claim a non-SQLite file that happens to use that name.
                try:
                    with open(candidate, "rb") as fh:
                        prefix = fh.read(8)
                except FileNotFoundError:
                    continue  # A separate connection may have just closed.
                if not prefix or prefix == bytes(8):
                    continue
                if suffix == "-wal":
                    valid = prefix[:4] in (b"\x37\x7f\x06\x82", b"\x37\x7f\x06\x83")
                elif suffix == "-shm":
                    valid = any(int.from_bytes(prefix[:4], order) == 3007000
                                for order in ("little", "big"))
                else:
                    valid = prefix == b"\xd9\xd5\x05\xf9\x20\xa1\x63\xd7"
                if not valid:
                    return True
        return False

    @staticmethod
    def _connect(path):
        return sqlite3.connect(path, timeout=30.0, isolation_level=None, check_same_thread=False)

    @staticmethod
    def _publish_exclusive(source, destination):
        """Publish atomically without replacing an existing file or leaving a second link."""
        libc = ctypes.CDLL(None, use_errno=True)
        paths = os.fsencode(source), os.fsencode(destination)
        if sys.platform == "darwin" and hasattr(libc, "renamex_np"):
            result = libc.renamex_np(*paths, 4)  # RENAME_EXCL
        elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
            result = libc.renameat2(-100, paths[0], -100, paths[1], 1)  # AT_FDCWD, RENAME_NOREPLACE
        else:
            # Portable no-replace fallback. Only the name created by the
            # current initializer is unlinked; never unlink the destination.
            os.link(source, destination)
            os.unlink(source)
            return
        if result != 0:
            error = ctypes.get_errno() or errno.EIO
            raise OSError(error, os.strerror(error), destination)

    def _initialize_file(self, path):
        folder = os.path.dirname(path)
        fd, staging = tempfile.mkstemp(prefix=".bigtoss-index-", suffix=".partial", dir=folder)
        os.close(fd)
        try:
            conn = self._connect(staging)
            try:
                # Rollback journal mode keeps the committed ownership marker,
                # schema and salt in the main file before it is published.
                self._create_db(conn)
            finally:
                conn.close()
            self._publish_exclusive(staging, path)
            fd = os.open(folder, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            try:
                os.unlink(staging)
            except FileNotFoundError:
                pass  # The staged file was atomically published.

    def _open_db(self, requested):
        if requested != ":memory:":
            path = os.path.abspath(requested)
            try:
                if self._unsafe_path(path):
                    raise ValueError("unsafe database path")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                if not os.path.lexists(path):
                    try:
                        self._initialize_file(path)
                    except FileExistsError:
                        pass  # A concurrent initializer or another file won.
                if self._unsafe_path(path):
                    raise ValueError("unsafe database path")
                with open(path, "rb") as fh:
                    header = fh.read(100)
                if (header[:16] != b"SQLite format 3\0"
                        or int.from_bytes(header[68:72], "big") != _GAME_DB_APPLICATION
                        or int.from_bytes(header[60:64], "big") != _GAME_DB_VERSION):
                    raise ValueError("not a supported game index; existing file left untouched")
                conn = self._connect(path)
                try:
                    self._load_salt(conn)
                    # The schema and ownership marker are committed before enabling WAL.
                    conn.execute("PRAGMA journal_mode=WAL")
                    conn.execute("PRAGMA synchronous=NORMAL")
                except (sqlite3.Error, ValueError):
                    conn.close()
                    raise
                self._conn = conn
                self._db_path = path
                self._db_mode = "sqlite"
                return
            except (OSError, sqlite3.Error, ValueError) as err:
                self._warnings.append("Game stats index unavailable (%s); using in-memory index"
                                      % (err.args[0] if isinstance(err, ValueError) else
                                         getattr(err, "strerror", None) or type(err).__name__))
        self._conn = self._connect(":memory:")
        self._create_db(self._conn)
        self._load_salt(self._conn)

    def _create_db(self, conn):
        with _Tx(conn):
            conn.execute("PRAGMA application_id=%d" % _GAME_DB_APPLICATION)
            conn.execute("PRAGMA user_version=%d" % _GAME_DB_VERSION)
            conn.execute("CREATE TABLE index_meta (log_path TEXT NOT NULL, salt BLOB NOT NULL)")
            conn.execute("INSERT INTO index_meta VALUES (?, ?)",
                         (os.path.realpath(self.access_log) if self.access_log else "", os.urandom(32)))
            conn.execute(
                "CREATE TABLE streams (id INTEGER PRIMARY KEY, path TEXT NOT NULL, dev INTEGER NOT NULL,"
                " ino INTEGER NOT NULL, size INTEGER NOT NULL, mtime INTEGER NOT NULL,"
                " offset INTEGER NOT NULL, digest BLOB NOT NULL, tail BLOB, complete INTEGER NOT NULL,"
                " live INTEGER NOT NULL, bad_lines INTEGER NOT NULL, duplicate_of INTEGER)"
            )
            conn.execute("CREATE INDEX streams_path ON streams(path, id)")
            conn.execute(
                "CREATE TABLE traffic (ts REAL NOT NULL, hour INTEGER NOT NULL, route BLOB NOT NULL,"
                " ip BLOB, page INTEGER NOT NULL, socket INTEGER NOT NULL, game_id BLOB, game_name BLOB)"
            )
            conn.execute("CREATE INDEX traffic_ts ON traffic(ts)")
            conn.execute("CREATE INDEX traffic_route_ts ON traffic(route, ts)")

    def _load_salt(self, conn):
        row = conn.execute("SELECT log_path, salt FROM index_meta").fetchone()
        if not row or row[0] != (os.path.realpath(self.access_log) if self.access_log else ""):
            raise ValueError("index belongs to another access log")
        if not isinstance(row[1], bytes) or len(row[1]) != 32:
            raise ValueError("invalid index identity")
        self._salt = row[1]

    def close(self):
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _token(self, value):
        return hmac.digest(self._salt, value.encode("utf-8", errors="surrogatepass"), "sha256")[:16]

    @staticmethod
    def _header(headers, name):
        """Return one normalized header value, None when absent, '' if ambiguous."""
        values = []
        if isinstance(headers, dict):
            for key, value in headers.items():
                if key.casefold() == name:
                    values.extend(value if isinstance(value, list) and value else [value])
        if not values:
            return None
        if len(values) != 1 or not isinstance(values[0], str):
            return ""
        return values[0].strip()

    def _parse_traffic(self, raw):
        """Return (safe observation or None, malformed flag)."""
        if not raw.strip():
            return None, False
        try:
            entry = json.loads(raw.decode("utf-8", errors="replace"))
            ts, req, status = entry["ts"], entry["request"], entry["status"]
        except (ValueError, KeyError, TypeError, RecursionError):
            return None, True
        if (not isinstance(ts, (float, int)) or isinstance(ts, bool) or not _MIN_TS <= ts < _MAX_TS
                or not isinstance(req, dict) or type(status) is not int):
            return None, True
        # Missing method occurs in legacy exports. Explicit non-GET traffic is not a visit.
        if "method" in req and req["method"] != "GET":
            return None, False
        uri = req.get("uri", "")
        if not isinstance(uri, str):
            return None, True
        request_path = uri.split("?", 1)[0]
        path = request_path or "/"
        if path in _STATS_SKIP or path == "/readyz" or path.startswith("/apple-touch"):
            return None, False
        response_headers = entry.get("resp_headers")
        upgrade = self._header(response_headers, "upgrade")
        websocket = upgrade is not None and upgrade.casefold() == "websocket"
        # 101 status is sufficient for legacy exact-route rows with no response
        # Upgrade header. A logged 200 is an equivalent only if the response
        # itself confirms websocket; a request Upgrade merely shows an attempt.
        socket = (status == 101 and (upgrade is None or websocket)) or (status == 200 and websocket)
        page = status in (200, 304) and not socket
        if not page and not socket:
            return None, False
        ip = req.get("client_ip") or req.get("remote_ip") or ""
        ip = ip.split("%", 1)[0] if isinstance(ip, str) else ""
        if ip.startswith("::ffff:"):
            ip = ip[7:]
        gid = self._header(response_headers, "x-bigtoss-game-id")
        name = self._header(response_headers, "x-bigtoss-game-name")
        if not request_path and (gid is not None or name is not None):
            return None, False  # A tagged response needs an actual route to verify.
        return (ts, math.floor(ts) // 3600, self._token(path), self._token(ip) if ip else None,
                int(page), int(socket), self._token(gid) if gid is not None else None,
                self._token(name) if name is not None else None), False

    @staticmethod
    def _identity(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns

    @staticmethod
    def _tail_hash(fh, offset):
        start = max(0, offset - 4096)
        fh.seek(start)
        return hashlib.sha256(fh.read(offset - start)).digest()

    def _verify_live_prefix(self, reader, length, digest, first_line, checkpoints):
        """Verify both the short copy and a longer, already indexed live checkpoint."""
        limit = max(checkpoints)
        observed = self._salt
        pos = 0
        matched = False
        while pos < limit:
            boundary = length if not matched else limit
            line = reader.readline(boundary - pos)
            if not line.endswith(b"\n"):
                return None
            observed = hashlib.sha256(observed + line).digest()
            if not pos and first_line is not None and observed != first_line:
                return None
            pos += len(line)
            if pos == length:
                if observed != digest:
                    return None
                matched = True
            if matched:
                sid = checkpoints.get(pos, {}).get(observed)
                if sid is not None:
                    return sid
        return None

    def _probe_live_prefix(self, path, length, digest, first_line, checkpoints, identity=None):
        if not checkpoints:
            return None
        try:
            info = os.stat(path, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode):
                return None
            compressed = path.endswith(".gz")
            if not compressed and info.st_size < length:
                return None
            with open(path, "rb") as raw:
                snapshot = os.fstat(raw.fileno())
                inode = snapshot.st_dev, snapshot.st_ino
                if inode != (info.st_dev, info.st_ino) or (identity is not None and inode != identity):
                    return None
                if compressed:
                    with gzip.GzipFile(fileobj=raw, mode="rb") as reader:
                        return self._verify_live_prefix(reader, length, digest, first_line, checkpoints)
                return self._verify_live_prefix(raw, length, digest, first_line, checkpoints)
        except (OSError, EOFError, zlib.error):
            return None  # The normal file scan reports its own errors.

    def _indexed_live_prefix(self, source, discovered, length, digest, first_line):
        """Find an exact shorter copy of an active or provably rotated live log."""
        if not length or not self.access_log:
            return None
        try:
            info = os.stat(self.access_log, follow_symlinks=False)
            live_inode = (info.st_dev, info.st_ino)
            live_size = info.st_size if stat.S_ISREG(info.st_mode) else 0
        except OSError:
            live_inode, live_size = None, 0
        active, retired = {}, {}
        for sid, dev, ino, indexed, expected in self._conn.execute(
                "SELECT id, dev, ino, offset, digest FROM streams WHERE path=? AND offset>=?",
                (self.access_log, length),
        ):
            target = active if (dev, ino) == live_inode and indexed <= live_size else retired
            target.setdefault(indexed, {})[expected] = sid
        match = self._probe_live_prefix(self.access_log, length, digest, first_line, active, live_inode)
        if match is not None or not retired:
            return match
        # A plain rename or gzip rotation can carry the longer generation,
        # even if it sorts after the shorter copy. Probe discovered paths
        # only when there is a retired checkpoint against which to verify.
        for path in discovered:
            if path not in (source, self.access_log):
                match = self._probe_live_prefix(path, length, digest, first_line, retired)
                if match is not None:
                    return match
        return None

    def _ingest(self, path, discovered):
        """Index observed bytes without removing any prior source or observation."""
        conn = self._conn
        is_live = path == self.access_log
        compressed = path.endswith(".gz")
        previous = conn.execute(
            "SELECT id, dev, ino, size, mtime, offset, digest, tail, complete, duplicate_of "
            "FROM streams WHERE path=? ORDER BY id DESC LIMIT 1", (path,)
        ).fetchone()
        info = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise OSError("not a regular log file")
        if previous and previous[1:5] == self._identity(info):
            return False, 0, bool(previous[9]), bool(previous[8])

        with open(path, "rb") as raw:
            snapshot = os.fstat(raw.fileno())
            if self._identity(snapshot)[:2] != self._identity(info)[:2]:
                raise OSError("log changed while opening")
            return self._index_stream(path, discovered, raw, snapshot, previous, is_live, compressed)

    def _index_stream(self, path, discovered, raw, info, previous, is_live, compressed):
        conn = self._conn
        identity = self._identity(info)
        # Normal append: same inode has grown, and its previous boundary still
        # has the same bytes. Shrink, replacement and suspicious edits get a
        # fresh generation; old observations remain queryable.
        append = (not compressed and previous and previous[1:3] == identity[:2]
                  and info.st_size > previous[3]
                  and previous[7] == self._tail_hash(raw, previous[5]))
        offset, digest = (previous[5], previous[6]) if append else (0, self._salt)
        raw.seek(offset)
        candidates = {}
        for candidate in conn.execute(
                "SELECT id, path, dev, ino, offset, digest, complete, live FROM streams WHERE offset > ?",
                (offset,),
        ):
            candidates.setdefault(candidate[4], []).append(candidate)

        prefix = offset
        related = None
        exact = None
        # Stage current observations inside the file savepoint. This permits
        # comparison against the *actual* archive byte stream, not guessed
        # names, timestamp/IP tuples, or a set of independently hashed rows.
        pending = []
        can_extend = not compressed
        if compressed and info.st_size == 0:
            raise EOFError("empty gzip")
        reader = gzip.GzipFile(fileobj=raw, mode="rb") if compressed else raw
        first_line = None
        try:
            while compressed or offset < info.st_size:
                line = reader.readline() if compressed else reader.readline(info.st_size - offset)
                if not line:
                    break
                if not line.endswith(b"\n"):
                    if not compressed:
                        break
                    if line.strip():
                        try:
                            json.loads(line.decode("utf-8"))
                        except (ValueError, RecursionError) as err:
                            # The gzip checksum only proves the compressed
                            # bytes arrived; the copied JSON may still end
                            # mid-record. Retry the whole archive later.
                            raise _IncompleteArchiveLine from err
                offset += len(line)
                digest = hashlib.sha256(digest + line).digest()
                if offset == len(line):
                    first_line = digest
                for cid, old_path, dev, ino, _, old_digest, done, was_live in candidates.get(offset, ()):
                    if old_digest != digest:
                        continue
                    if done:
                        exact = (offset, cid)
                    same_file = old_path == path or (dev, ino) == identity[:2]
                    live_and_archive = bool(was_live) != is_live
                    same_archive = not is_live and not was_live and (
                        old_path == path + ".gz" or old_path + ".gz" == path)
                    if same_file or live_and_archive or same_archive:
                        prefix, related = offset, cid
                parsed, bad = self._parse_traffic(line)
                if parsed is not None or bad:
                    pending.append((offset, int(bad), *(parsed or (None,) * 8)))
                    if len(pending) >= _BATCH_SIZE:
                        conn.executemany("INSERT INTO pending VALUES (?,?,?,?,?,?,?,?,?,?)", pending)
                        pending.clear()
        finally:
            if compressed:
                reader.close()
        complete = compressed or offset == info.st_size
        if compressed and self._identity(os.fstat(raw.fileno())) != identity:
            raise EOFError("gzip changed during read")
        if pending:
            conn.executemany("INSERT INTO pending VALUES (?,?,?,?,?,?,?,?,?,?)", pending)

        duplicate = None
        if complete and exact and exact[0] == offset:
            prefix, duplicate = exact
        elif complete and prefix == offset:
            duplicate = related
        elif complete and not is_live:
            # The live file may already have grown past the copy's end
            # without a checkpoint there. Verify the archive's entire prefix
            # against the live bytes *and* the longer indexed fingerprint.
            duplicate = self._indexed_live_prefix(path, discovered, offset, digest, first_line)
            if duplicate is not None:
                prefix = offset
        conn.execute(
            "INSERT INTO traffic SELECT ts, hour, route, ip, page, socket, game_id, game_name "
            "FROM pending WHERE offset > ? AND bad=0", (prefix,)
        )
        added = conn.execute("SELECT changes()").fetchone()[0]
        bad = conn.execute("SELECT COUNT(*) FROM pending WHERE offset > ? AND bad=1", (prefix,)).fetchone()[0]
        conn.execute("DELETE FROM pending")  # Transient rows only, not indexed history.
        tail = self._tail_hash(raw, offset) if can_extend else None
        if append:
            # Keep prior checkpoints as immutable rows, including a live
            # prefix that a concurrent rotation may later present as gzip.
            if not added and not bad and offset == previous[5]:
                duplicate = previous[9]
        conn.execute(
            "INSERT INTO streams(path, dev, ino, size, mtime, offset, digest, tail, complete, live,"
            " bad_lines, duplicate_of) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (path, *identity, offset, digest, tail, int(complete), int(is_live), bad, duplicate)
        )
        return True, added, bool(duplicate), complete

    def _unmatched_logs(self, discovered):
        if not self.access_log:
            return [], None
        folder = os.path.dirname(self.access_log)
        try:
            entries = os.scandir(folder)
        except OSError as err:
            return [], err.strerror
        known = {os.path.basename(path) for path in discovered}
        unmatched = []
        with entries:
            for entry in entries:
                if entry.name in known or entry.name.startswith("."):
                    continue
                if not entry.name.casefold().endswith((".log", ".log.gz")):
                    continue
                try:
                    if entry.is_file(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_size:
                        unmatched.append(entry.name)
                except OSError:
                    unmatched.append(entry.name)
        return sorted(unmatched), None

    def refresh(self):
        """Import newly observed bytes once and return shared source/readiness diagnostics."""
        with self._lock:
            conn = self._conn
            discovered = backup_logs.log_files(self.access_log)
            unmatched, directory_error = self._unmatched_logs(discovered)
            unreadable, corrupt, incomplete, duplicate, unavailable = [], [], [], [], []
            files_read = files_skipped = events_added = 0
            conn.execute(
                "CREATE TEMP TABLE IF NOT EXISTS pending (offset INTEGER, bad INTEGER, ts REAL,"
                " hour INTEGER, route BLOB, ip BLOB, page INTEGER, socket INTEGER, game_id BLOB, game_name BLOB)"
            )
            # One writer across processes; the same file cannot be ingested
            # twice if distinct workers happen to share the same index.
            conn.execute("BEGIN IMMEDIATE")
            try:
                # The active checkpoint lets multiple newly discovered
                # archive copies prove their full prefixes independently.
                for path in sorted(discovered, key=lambda p: (p != self.access_log, p)):
                    name = os.path.basename(path)
                    conn.execute("SAVEPOINT log_file")
                    try:
                        did_read, added, is_duplicate, complete = self._ingest(path, discovered)
                    except (OSError, EOFError, zlib.error) as err:
                        conn.execute("ROLLBACK TO log_file")
                        if isinstance(err, FileNotFoundError):
                            unavailable.append(name)
                        elif isinstance(err, _IncompleteArchiveLine):
                            incomplete.append(name)
                        elif isinstance(err, (EOFError, zlib.error, gzip.BadGzipFile)):
                            corrupt.append(name)
                        else:
                            unreadable.append(name)
                    else:
                        files_read += int(did_read)
                        files_skipped += int(not did_read)
                        events_added += added
                        if is_duplicate:
                            duplicate.append(name)
                        if not complete and path != self.access_log:
                            incomplete.append(name)
                    finally:
                        conn.execute("RELEASE log_file")
                bad_lines = conn.execute("SELECT COALESCE(SUM(bad_lines), 0) FROM streams").fetchone()[0]
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise

            warnings = list(self._warnings)
            if directory_error:
                warnings.append("Cannot scan access log directory: " + directory_error)
            elif not discovered:
                warnings.append("No access log files found")
            for items, description in (
                (unreadable, "Unreadable log file(s)"),
                (unmatched, "Unmatched non-empty file(s) in log dir"),
                (corrupt, "Corrupt or incomplete archive(s)"),
                (incomplete, "Archive(s) with incomplete final line"),
                (unavailable, "Log file(s) rotated during scan; will retry"),
                (duplicate, "Byte-identical archive copy or rotation already indexed"),
            ):
                if items:
                    warnings.append(description + ": " + ", ".join(sorted(items)))
            if bad_lines:
                warnings.append("Skipped %d malformed log line(s)" % bad_lines)
            self._report = {
                "status": "warn" if warnings else "ok",
                "ready": self._db_mode == "sqlite" and bool(discovered) and not (
                    unreadable or corrupt or incomplete or unavailable or directory_error
                ),
                "db_mode": self._db_mode,
                "log_files": len(discovered),
                "files_indexed": files_read + files_skipped,
                "files_read": files_read,
                "files_skipped": files_skipped,
                "events_added": events_added,
                "unreadable_files": sorted(unreadable),
                "unmatched_files": unmatched,
                "corrupt_files": sorted(corrupt),
                "incomplete_files": sorted(incomplete),
                "unavailable_files": sorted(unavailable),
                "duplicate_files": sorted(duplicate),
                "bad_lines": bad_lines,
                "warnings": warnings,
            }
            return dict(self._report)

    def _portal_active(self, ts):
        i = bisect.bisect_right(self._portal_starts, ts) - 1
        return int(i >= 0 and (self._portal_ends[i] is None or ts < self._portal_ends[i]))

    def _scope_sql(self, game_id):
        """Return (kind expression, kind args, scope condition, condition args)."""
        if game_id == ALL_GAMES:
            # Query the union before counting distinct IPs (both totals and buckets).
            clauses, args = [], []
            for edition in self._games:
                _, _, scope, scope_args = self._scope_sql(edition)
                launch = self._launches.get(edition)
                if launch is not None:
                    scope += " AND ts>=?"
                    scope_args = (*scope_args, launch)
                clauses.append(f"({scope})")
                args.extend(scope_args)
            return ("CASE WHEN socket=1 THEN 2 ELSE 1 END", (), " OR ".join(clauses) or "0", tuple(args))

        if game_id == "sitewide":
            keys = sorted(self._route_keys)
            return ("3", (), "page=1 AND route NOT IN (%s) AND game_id IS NULL AND game_name IS NULL"
                    % ",".join("?" for _ in keys), tuple(keys))

        gid = self._token(game_id)
        # A supplied ID is authoritative once the route matches. The
        # retained name is only attribution evidence for rows without an ID.
        identity = "(game_id=? OR (game_id IS NULL AND (game_name IS NULL OR game_name=?)))"
        if game_id == "portal":
            name = self._token(_PORTAL_NAME)
            return ("1", (), "route=? AND page=1 AND " + identity + " "
                    "AND (game_id IS NOT NULL OR game_name IS NOT NULL OR portal_active(ts))",
                    (self._root_key, gid, name))

        name, pages, socket_path = self._games[game_id]
        socket_key = self._token(socket_path)
        route_parts = ["(route=? AND socket=1)"]
        route_args = [socket_key]
        if pages:
            route_parts.append("(page=1 AND route IN (%s))" % ",".join("?" for _ in pages))
            route_args.extend(self._token(path) for path in pages)
        if game_id == "hindi":
            route_parts.append("(route=? AND page=1 "
                               "AND (game_id IS NOT NULL OR game_name IS NOT NULL OR NOT portal_active(ts)))")
            route_args.append(self._root_key)
        return (
            "CASE WHEN route=? THEN 2 ELSE 1 END", (socket_key,),
            "(" + " OR ".join(route_parts) + ") AND " + identity,
            (*route_args, gid, self._token(name)),
        )

    @staticmethod
    def _bounds(window, now_ts):
        now = time.time() if now_ts is None else float(now_ts)
        if not _MIN_TS <= now < _MAX_TS:
            raise ValueError("now_ts must be a supported Unix timestamp")
        since = parse_window(window, now_ts=now)
        if since is not None:
            since = max(_MIN_TS, since if math.isfinite(since) else now - 86400)
        return since, now

    @staticmethod
    def _bucket_hours(start, end, requested):
        if start is None or start >= end:
            return requested
        # Whole UTC-aligned buckets, never a sample or sum of precomputed
        # distinct counts. Increase resolution until all history fits.
        options = (1, 6, 24, 168, 672)
        for hours in options:
            if hours < requested:
                continue
            width = hours * 3600
            if GameStatsStore._exclusive_bucket(end, width) - int(start // width) <= _MAX_SERIES_BUCKETS:
                return hours
        hours = options[-1]
        while (GameStatsStore._exclusive_bucket(end, hours * 3600) - int(start // (hours * 3600))
               > _MAX_SERIES_BUCKETS):
            hours *= 4
        return hours

    @staticmethod
    def _exclusive_bucket(end, width):
        whole, remainder = divmod(end, width)
        return int(whole) + bool(remainder)

    def _series(self, query, params, start, end, hours, active=False):
        width = hours * 3600
        meta = {
            "bucket_seconds": width,
            "label": ("%d hour%s" % (hours, "s" if hours != 1 else "")) if hours < 24
            else "%d day%s" % (hours // 24, "s" if hours != 24 else ""),
            "timezone": "UTC",
            "from": start,
            "to": end,
            "exact": True,
            "coarsened": hours > (1 if active else 24),
        }
        if start is None or start >= end:
            return [], [], meta
        # SQLite integer division rounds toward zero. This also gets negative
        # hour IDs right should fixtures contain pre-epoch observations.
        bucket = "(hour - ((hour %% %d + %d) %% %d)) / %d" % (hours, hours, hours, hours)
        active_select = ", COUNT(DISTINCT CASE WHEN kind IN (1, 2) THEN ip END)" if active else ""
        rows = self._conn.execute(
            query + "SELECT " + bucket + " AS bucket, COUNT(DISTINCT ip)" + active_select
            + " FROM scoped GROUP BY bucket", params,
        )
        counts = {row[0]: row[1:] for row in rows}
        series, active_series = [], []
        for bid in range(int(start // width), self._exclusive_bucket(end, width)):
            slot = bid * width
            lower = max(start, slot)
            upper = min(end, slot + width)
            users = counts.get(bid, (0, 0))
            point = {
                "t": time.strftime("%Y-%m-%d %H:00" if hours < 24 else "%Y-%m-%d", time.gmtime(slot)),
                "bucket_start": slot, "from": lower, "to": upper,
                "partial": lower != slot or upper != slot + width,
            }
            series.append(dict(point, users=users[0], distinct=users[0]))
            if active:
                active_series.append(dict(point, users=users[1], distinct=users[1]))
        return series, active_series, meta

    def _gap_days(self, play_stats, query, params, since, now, first):
        """Only in-window canonical traffic for this game can clear a gap."""
        daily = play_stats.get("daily") if isinstance(play_stats, dict) else None
        if not isinstance(daily, list):
            return []
        logging_start = _day_str_to_id(LOGGING_SINCE_DATE)
        if first is not None:
            logging_start = min(logging_start, math.floor(first / 86400))
        first_day = max(logging_start, math.floor(since / 86400)) if since is not None else logging_start
        last_day = self._exclusive_bucket(now, 86400) - 1
        gaps = set()
        if since is not None and since >= now:
            return []
        for row in daily:
            if not isinstance(row, dict):
                continue
            visits = row.get("visits")
            day = _day_str_to_id(row.get("t"))
            if (not isinstance(visits, (int, float)) or not visits > 0
                    or day is None or not first_day <= day <= last_day):
                continue
            seen = self._conn.execute(
                query + "SELECT 1 FROM scoped WHERE ts>=? AND ts<? LIMIT 1",
                (*params, day * 86400, (day + 1) * 86400),
            ).fetchone()
            if seen is None:
                gaps.add(row["t"])
        return sorted(gaps)

    def _fit_offset_width(self, start, end, width, offset):
        if start is None or start >= end:
            return width

        def span(bucket):
            first = math.floor((start + offset) / bucket)
            last = math.floor((end + offset - 1e-9) / bucket)
            return last - first + 1

        fitted = width
        while span(fitted) > _MAX_SERIES_BUCKETS:
            fitted *= 7 if fitted == 86400 else 4
        return fitted

    def _offset_series(self, query, params, start, end, width, offset, timezone, active=False):
        """Distinct IPs in buckets aligned to `offset` (IST is 19800 seconds)."""
        width = self._fit_offset_width(start, end, width, offset)
        meta = {
            "bucket_seconds": width,
            "timezone": timezone,
            "from": start,
            "to": end,
            "exact": True,
            "coarsened": width > (3600 if active else 86400),
        }
        if start is None or start >= end:
            return [], meta
        expr = "CAST((ts + %d) / %d AS INTEGER)" % (offset, width)
        counted = ("COUNT(DISTINCT CASE WHEN kind IN (1, 2) THEN ip END)" if active
                   else "COUNT(DISTINCT ip)")
        rows = self._conn.execute(
            query + "SELECT " + expr + ", " + counted + " FROM scoped GROUP BY 1", params
        )
        counts = {row[0]: row[1] for row in rows}
        first = math.floor((start + offset) / width)
        last = math.floor((end + offset - 1e-9) / width)
        stamp = "%Y-%m-%d %H:00" if width < 86400 else "%Y-%m-%d"
        series = []
        for bid in range(first, last + 1):
            slot = bid * width - offset
            lower = max(start, slot)
            upper = min(end, slot + width)
            users = counts.get(bid, 0)
            series.append({
                "t": time.strftime(stamp, time.gmtime(slot + offset)),
                "bucket_start": slot, "from": lower, "to": upper,
                "partial": lower != slot or upper != slot + width,
                "users": users, "distinct": users,
            })
        return series, meta

    def _edition_traffic(self, now, since):
        """Per-game page loads and visitor IPs for the All games comparison."""
        rows = []
        for game_id, (name, _pages, _socket) in self._games.items():
            kind, kind_args, scope, scope_args = self._scope_sql(game_id)
            launched = self._launches.get(game_id)
            bounds = [value for value in (since, launched) if value is not None]
            lower = max(bounds) if bounds else None
            where = "ts<? AND (" + scope + ")"
            params = (*kind_args, now, *scope_args)
            if lower is not None:
                where += " AND ts>=?"
                params += (lower,)
            query = ("WITH scoped AS (SELECT ip, " + kind + " AS kind FROM traffic WHERE " + where + ") ")
            events, pages, sessions, visitors = self._conn.execute(
                query + "SELECT COUNT(*), COUNT(CASE WHEN kind=1 THEN 1 END),"
                " COUNT(CASE WHEN kind=2 THEN 1 END),"
                " COUNT(DISTINCT CASE WHEN kind=1 THEN ip END) FROM scoped",
                params,
            ).fetchone()
            rows.append({
                "game_id": game_id,
                "game_name": name,
                "launched_at": launched,
                "events": events,
                "pages": pages,
                "game_sessions": sessions,
                "distinct_visitors": visitors,
            })
        return rows

    def collect(self, window="all", play_stats=None, now_ts=None, game_id="hindi"):
        """Refresh and return traffic for one game (Hindi by default) or a combined scope."""
        since, now = self._bounds(window, now_ts)
        kind, kind_args, scope, scope_args = self._scope_sql(game_id)
        launched = self._portal_launch if game_id == "portal" else self._launches.get(game_id)
        # A verified portal marker is stronger evidence than the journal or
        # launch metadata. The launch bound still applies to game editions.
        event_launch = None if game_id == "portal" else launched
        lower = max(value for value in (since, event_launch) if value is not None) if (
            since is not None or event_launch is not None) else None
        where = "ts<? AND (" + scope + ")"
        params = (*kind_args, now, *scope_args)
        if lower is not None:
            where += " AND ts>=?"
            params += (lower,)
        query = ("WITH scoped AS (SELECT ts, hour, ip, " + kind + " AS kind FROM traffic WHERE "
                 + where + ") ")
        with self._lock:
            health = self.refresh()
            with _Tx(self._conn):
                summary = self._conn.execute(
                    query + "SELECT COUNT(*), MIN(ts), MAX(ts), COUNT(CASE WHEN kind=1 THEN 1 END),"
                    " COUNT(CASE WHEN kind=2 THEN 1 END), COUNT(CASE WHEN kind=3 THEN 1 END),"
                    " COUNT(DISTINCT ip), COUNT(DISTINCT CASE WHEN kind=1 THEN ip END),"
                    " COUNT(DISTINCT CASE WHEN kind=2 THEN ip END) FROM scoped", params
                ).fetchone()
                events, first, last, pages, sessions, other, ips, visitors, players = summary
                # All begins at the first *scoped* observation; otherwise
                # sparse logs could be mistaken for pre-coverage zero traffic.
                chart_from = lower if since is not None else first
                if since is not None and game_id == "portal" and launched is not None:
                    chart_from = max(since, min(launched, first) if first is not None else launched)
                hourly, active, hour_meta = self._series(
                    query, params, chart_from, now, self._bucket_hours(chart_from, now, 1), active=True
                )
                daily, _, day_meta = self._series(
                    query, params, chart_from, now, self._bucket_hours(chart_from, now, 24)
                )
                ist_hourly, ist_hour_meta = self._offset_series(
                    query, params, chart_from, now, 3600, IST_OFFSET, "IST", active=True
                )
                ist_daily, ist_day_meta = self._offset_series(
                    query, params, chart_from, now, 86400, IST_OFFSET, "IST", active=True
                )
                editions = self._edition_traffic(now, since) if game_id == ALL_GAMES else None
                scoped_play = (isinstance(play_stats, dict)
                               and play_stats.get("game_id", game_id) == game_id)
                gap_days = (self._gap_days(play_stats, query, params, lower, now, first)
                            if scoped_play and (game_id in self._games or game_id == ALL_GAMES) else [])

            if gap_days:
                health["status"] = "warn"
                health["warnings"] = health["warnings"] + [
                    "Access log has 0 %s events on day(s) with playlog activity: %s"
                    % ("game" if game_id == ALL_GAMES else game_id, ", ".join(gap_days))
                ]
            health["gap_days"] = gap_days
            from_ts = math.floor(first) if first is not None else None
            to_ts = math.floor(last) if last is not None else None
            return {
                "window": window or "all",
                "game_id": game_id,
                "events": events,
                "from": from_ts,
                "to": to_ts,
                "generated_at": math.floor(now),
                "pages": pages,
                "distinct_visitors": visitors,
                "game_sessions": sessions,
                "distinct_players": players,
                "distinct_ips": ips,
                "other_requests": other,
                "hourly_active": active,
                "by_hour": hourly,
                "by_day": daily,
                "hourly_active_ist": ist_hourly,
                "by_ist_day": ist_daily,
                "hour_bucket_seconds": hour_meta["bucket_seconds"],
                "day_bucket_seconds": day_meta["bucket_seconds"],
                "series": {"hourly_active": hour_meta, "by_hour": hour_meta, "by_day": day_meta,
                           "hourly_active_ist": ist_hour_meta, "by_ist_day": ist_day_meta},
                "coverage": {"game_id": game_id, "launch_ts": launched, "from": first, "to": last,
                             "window_from": lower, "window_to": now, "has_events": bool(events)},
                "log_files": health["log_files"],
                "logging_since_note": LOGGING_SINCE_NOTE,
                "stats_engine": "sqlite" if self._db_mode == "sqlite" else "sqlite-memory",
                "health": health,
                **({"editions": editions} if editions is not None else {}),
            }
