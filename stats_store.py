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

import calendar
import gzip
import hashlib
import hmac
import json
import math
import os
import sqlite3
import threading
import time
import zlib

import backup_logs

SCHEMA_VERSION = "1"
LOGGING_SINCE_DATE = "2026-11-27"
LOGGING_SINCE_NOTE = "Access logging started 2026-11-27; earlier traffic was not recorded."

_STATS_SKIP = frozenset(("/stats", "/marathi-stats", "/api/stats", "/api/marathi/stats", "/api/editions", "/healthz", "/favicon.ico"))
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
