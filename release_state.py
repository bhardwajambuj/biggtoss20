"""Append-only production cutover metadata and read-only history checks."""

import fcntl
import gzip
import hashlib
import hmac
import json
import math
import os
import sqlite3
import stat
import tempfile
import time
from contextlib import closing
from pathlib import Path

import backup_logs


def managed_paths(state_dir):
    root = Path(state_dir).resolve()
    paths = {
        "hindi": Path(os.environ["SESSION_LOG"]),
        "marathi": Path(os.environ["MARATHI_SESSION_LOG"]),
        "index": Path(os.environ["GAME_STATS_DB"]),
    }
    for game, env_key, default_name in (
        ("kannada", "KANNADA_SESSION_LOG", "kannada_sessions.jsonl"),
        ("telugu", "TELUGU_SESSION_LOG", "telugu_sessions.jsonl"),
    ):
        paths[game] = Path(os.environ.get(env_key) or (root / default_name))
    legacy = [db for _, db in legacy_indexes(root)]
    for path in paths.values():
        if not path.is_absolute() or path.parent.resolve() != root or path.is_symlink():
            raise ValueError(f"{path} must be a regular, non-symlink file directly inside {root}")
        if path.exists():
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError(f"{path} must be a regular, non-aliased file")
    if len(set(p.resolve() for p in paths.values())) != len(paths):
        raise ValueError("the game logs and index require different paths")
    if any(p.resolve() in {v.resolve() for v in paths.values()} for p in legacy):
        raise ValueError("do not point a new writer at a legacy stats database")
    return root, paths, legacy


def legacy_indexes(root, live_repo=None):
    """Include the production names and both fallback paths used by old binaries."""
    checkout = Path(live_repo or os.environ.get("BIGTOSS_LIVE_REPO", "/opt/bigtoss"))
    seen = set()
    for game, key, filename in (
        ("hindi", "STATS_DB", "stats.db"), ("marathi", "MARATHI_STATS_DB", "marathi_stats.db")
    ):
        for db in (Path(os.environ.get(key) or root / filename),
                   Path.home() / ".bigtoss" / filename, checkout / "data" / filename):
            canonical = db.resolve()
            if canonical not in seen:
                seen.add(canonical)
                yield game, db


def require_no_stray_play_history(paths, repo_dir):
    for game, basename in (("hindi", "sessions.jsonl"), ("marathi", "marathi_sessions.jsonl")):
        target = paths[game]
        for directory in (Path.home() / ".bigtoss", Path(repo_dir) / "data"):
            alternate = directory / basename
            if alternate.resolve() == target.resolve() or not alternate.is_file() or not alternate.stat().st_size:
                continue
            with alternate.open("rb") as old:
                try:
                    new = target.open("rb")
                except FileNotFoundError:
                    raise ValueError(f"unmigrated {game} play history at {alternate}") from None
                with new:
                    for block in iter(lambda: old.read(1 << 20), b""):
                        if new.read(len(block)) != block:
                            raise ValueError(f"unreconciled {game} play history at {alternate}")


def require_play_sources(root, paths, *, games=("hindi", "marathi"), compare_content=True):
    """Do not start a fresh log over history known to exist in prior snapshots."""
    unchecked = {str(paths[game]) for game in games}
    for snapshot in reversed(backup_logs.snapshots(root / "backups")):
        for item in snapshot["files"]:
            source = item["from"]
            if source not in unchecked or not item["size"]:
                continue
            if Path(source).stat().st_size < item["size"]:
                raise ValueError(f"the current play history at {source} is shorter than {snapshot['name']}")
            copy = root / "backups" / snapshot["name"] / item["file"]
            if compare_content:
                with copy.open("rb") as old, open(source, "rb") as current:
                    for block in iter(lambda: old.read(1 << 20), b""):
                        if current.read(len(block)) != block:
                            raise ValueError(f"the current play history at {source} is missing bytes in {snapshot['name']}")
            unchecked.remove(source)
        if not unchecked:
            break


def _access_source_name(path):
    source = Path(path)
    return source.stem if source.suffix == ".gz" else source.name


def _legacy_uri(db):
    """Read-only URI for a legacy index, including one in a read-only folder.

    SQLite cannot set up a WAL index's shared memory in a read-only folder. With
    nothing pending in the WAL the main file is the whole index, so it is read
    as immutable; pending WAL content cannot be read there and blocks the release.
    """
    path = db.resolve()
    if os.access(path.parent, os.W_OK):
        return path.as_uri() + "?mode=ro"
    wal = path.with_name(path.name + "-wal")
    if wal.exists() and wal.stat().st_size:
        raise ValueError(f"{db} has uncheckpointed changes in a read-only folder; checkpoint it before the release")
    return path.as_uri() + "?immutable=1"


def require_replay_sources(legacy_dbs, access_files):
    """Block known incomplete replays; never open the legacy index for writing."""
    names = {_access_source_name(p) for p in access_files}
    for db in legacy_dbs:
        if not db.is_file():
            continue
        with closing(sqlite3.connect(_legacy_uri(db), uri=True)) as conn:
            indexed_names = {
                _access_source_name(path)
                for (path,) in conn.execute(
                    "SELECT path FROM sources WHERE EXISTS "
                    "(SELECT 1 FROM events WHERE events.source_id = sources.id)"
                )
            }
        missing = indexed_names - names
        if missing:
            raise ValueError(f"{db.name} contains observations from missing raw files: {', '.join(sorted(missing))}")


def _legacy_kinds(entry, req, game):
    """Possible classifications in the previous releases, not the new rules."""
    uri = req.get("uri") or "/"
    if not isinstance(uri, str):
        return ()
    uri = uri.split("?", 1)[0]
    status = int(entry.get("status") or 0)
    if game == "hindi":
        if status < 400 and uri == "/":
            return (1,)
        if status < 400 and uri in ("/hindi", "/hindi/"):
            return (1, 3)  # Was OTHER on the pre-edition binary.
        return (2,) if uri.startswith("/ws") and status in (101, 200) else (3,)
    if status < 400 and uri in ("/marathi", "/marathi/"):
        return (1,)
    return (2,) if uri.startswith("/marathi-ws") and status in (101, 200) else (3,)


def verify_observations(root, indexed_games, access_files):
    """Reconcile the legacy index with the raw replay without changing either.

    Compare timestamps, original salted IPs, and compatible legacy classes,
    including multiplicity. The old indexes did not retain the exact URI;
    the verifier's scratch table likewise contains no raw addresses or URIs.
    """
    existing = [(game, db) for game, db in indexed_games if db.is_file()]
    if not existing:
        return
    with tempfile.TemporaryDirectory(dir=root, prefix=".replay-audit-") as directory, closing(
        sqlite3.connect(Path(directory) / "audit.db", uri=True)
    ) as audit:
        audit.execute("PRAGMA journal_mode=OFF")
        audit.execute("PRAGMA synchronous=OFF")
        audit.execute("CREATE TABLE wanted(ts REAL, ip BLOB, kind INTEGER, remaining INTEGER, "
                      "PRIMARY KEY(ts, ip, kind)) WITHOUT ROWID")
        audit.execute("CREATE TABLE ambiguous(ts REAL, ip BLOB, observations INTEGER, PRIMARY KEY(ts, ip)) WITHOUT ROWID")
        for game, db in existing:
            audit.execute("ATTACH DATABASE ? AS legacy", (_legacy_uri(db),))
            audit.execute("DELETE FROM wanted")
            audit.execute("DELETE FROM ambiguous")
            salt = bytes.fromhex(audit.execute("SELECT v FROM legacy.meta WHERE k='ip_salt'").fetchone()[0])
            audit.execute(
                "INSERT INTO wanted SELECT ts, COALESCE(ip_hash, X''), kind, COUNT(*) "
                "FROM legacy.events GROUP BY ts, COALESCE(ip_hash, X''), kind"
            )
            audit.commit()
            audit.execute("DETACH DATABASE legacy")
            first, last = audit.execute("SELECT MIN(ts), MAX(ts) FROM wanted").fetchone()
            if first is None:
                continue
            batch, ambiguous = [], []
            update = "UPDATE wanted SET remaining=remaining-1 WHERE ts=? AND ip=? AND kind=? AND remaining>0"
            defer = ("INSERT INTO ambiguous VALUES (?, ?, 1) ON CONFLICT(ts, ip) "
                     "DO UPDATE SET observations=observations+1")
            for path in access_files:
                compressed = str(path).endswith(".gz")
                with (gzip.open if compressed else open)(path, "rb") as incoming:
                    for line in incoming:
                        if not compressed and not line.endswith(b"\n"):
                            break  # A growing live file may still be writing this observation.
                        try:
                            row = json.loads(line.decode("utf-8", errors="replace"))
                            ts = row["ts"]
                            req = row.get("request") or {}
                            if not isinstance(ts, (int, float)) or isinstance(ts, bool) or not first <= ts <= last:
                                continue
                            ip = req.get("client_ip") or req.get("remote_ip") or ""
                            ip = ip.split("%", 1)[0] if isinstance(ip, str) else ""
                            if ip.startswith("::ffff:"):
                                ip = ip[7:]
                            digest = hmac.new(salt, ip.encode("utf-8"), hashlib.sha256).digest()[:12] if ip else b""
                            kinds = _legacy_kinds(row, req, game)
                        except (AttributeError, KeyError, ValueError, TypeError, OverflowError, RecursionError):
                            continue
                        if len(kinds) == 1:
                            batch.append((ts, digest, kinds[0]))
                        elif kinds:
                            ambiguous.append((ts, digest))
                        if len(batch) >= 5000:
                            audit.executemany(update, batch)
                            batch.clear()
                        if len(ambiguous) >= 5000:
                            audit.executemany(defer, ambiguous)
                            ambiguous.clear()
            audit.executemany(update, batch)
            audit.executemany(defer, ambiguous)
            remaining = audit.execute(
                "SELECT COALESCE(SUM(fixed + MAX(0, compatible - COALESCE(observations, 0))), 0) "
                "FROM (SELECT ts, ip, SUM(CASE WHEN kind=2 THEN remaining ELSE 0 END) AS fixed, "
                "SUM(CASE WHEN kind IN (1,3) THEN remaining ELSE 0 END) AS compatible "
                "FROM wanted GROUP BY ts, ip) "
                "LEFT JOIN ambiguous USING(ts, ip)"
            ).fetchone()[0]
            audit.commit()
            if remaining:
                raise ValueError(
                    f"{db.name}: {remaining} legacy indexed observation(s) not found in the raw replay; "
                    "retain both indexes and recover the original archives before deploying"
                )


def backup_key(paths, access_log):
    items = [str(paths[g].resolve()) for g in ("hindi", "marathi", "kannada", "telugu") if g in paths]
    items.append(os.path.realpath(access_log))
    return json.dumps(items, separators=(",", ":"))


def find_snapshot(root, paths, access_log, version, qualify):
    folder = root / "backups"
    key = backup_key(paths, access_log)
    for manifest in reversed(backup_logs.snapshots(folder)):
        if manifest.get("schema") != version or manifest.get("key") != key:
            continue
        try:
            qualify(manifest)
        except (OSError, EOFError, ValueError, backup_logs.BackupError):
            continue
        return manifest
    return None


def qualify_snapshot(root, manifest, paths, validate_play):
    """Verify contents can actually be replayed, not merely checksummed."""
    snapshot = root / "backups" / manifest["name"]
    if problems := backup_logs.verify(snapshot):
        raise ValueError(f"{snapshot.name}: {'; '.join(problems)}")
    contents = {entry["from"]: snapshot / entry["file"] for entry in manifest["files"]}
    for game in ("hindi", "marathi", "kannada", "telugu"):
        if game not in paths:
            continue
        source = paths[game]
        copy = contents.get(str(source))
        if copy is None:
            if source.is_file() and source.stat().st_size:
                raise ValueError(f"{snapshot.name} has no copy of {source.name}")
            continue
        validate_play(copy, game)
        with copy.open("rb") as old, source.open("rb") as current:
            for block in iter(lambda: old.read(1 << 20), b""):
                if current.read(len(block)) != block:
                    raise ValueError(f"{snapshot.name} is not a prefix of {source.name}")
    for entry in manifest["files"]:
        if not entry["file"].startswith("access/"):
            continue
        file = snapshot / entry["file"]
        end = b""
        if file.suffix == ".gz":
            if not file.stat().st_size:
                raise ValueError(f"{file.name}: empty gzip container")
            with gzip.open(file, "rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    end = block[-1:]
        elif file.stat().st_size:
            with file.open("rb") as fh:
                fh.seek(-1, os.SEEK_END)
                end = fh.read(1)
        if end and end != b"\n":
            raise ValueError(f"{file.name}: snapshot ends with an incomplete access record")


def _prepared_path(root, version):
    return root / f"prepared-schema-v{version}.json"


def certify_snapshot(root, paths, access_log, version, snapshot):
    """Publish a pointer only after both source replay and snapshot verification."""
    data = {"key": backup_key(paths, access_log), "index": str(paths["index"].resolve()), "backup": snapshot["name"]}
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, prefix=".prepared-", delete=False) as fh:
        temporary = fh.name
        try:
            json.dump(data, fh)
            fh.flush()
            os.fsync(fh.fileno())
            os.replace(temporary, _prepared_path(root, version))
            directory = os.open(root, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def prepared_snapshot(root, paths, access_log, version):
    try:
        with _prepared_path(root, version).open(encoding="utf-8") as fh:
            prepared = json.load(fh)
    except FileNotFoundError:
        return None
    expected = backup_key(paths, access_log)
    if prepared["key"] != expected or prepared["index"] != str(paths["index"].resolve()):
        return None
    return next((m for m in backup_logs.snapshots(root / "backups")
                 if m["name"] == prepared["backup"] and m.get("schema") == version and m.get("key") == expected), None)


def launch_times(root):
    file = root / "game-launches.json"
    try:
        with file.open(encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or not {"marathi", "portal"} <= set(data) or any(
        type(ts) not in (int, float) or not math.isfinite(ts) or ts <= 0 for ts in data.values()
    ):
        raise ValueError(f"{file} contains invalid launch metadata")
    return data


def _configured_launch(name):
    env = "BIGTOSS_" + name.upper() + "_LAUNCHED_AT"
    value = os.environ.get(env)
    if not value:
        return None
    timestamp = float(value)
    if not math.isfinite(timestamp) or not (0 < timestamp <= time.time()):
        raise ValueError(f"{env} must be a positive Unix timestamp in the past")
    return timestamp


def validate_launch(root, paths, previous_serves_portal=False):
    previous = launch_times(root)
    requested = {name: _configured_launch(name) for name in ("marathi", "portal")}
    if previous:
        if any(ts is not None and ts != previous[name] for name, ts in requested.items()):
            raise ValueError("the persisted launch times may not be changed by an environment override")
        return
    if previous_serves_portal and (requested["marathi"] is None or requested["portal"] is None):
        raise ValueError("the live checkout already has a portal; register its observed launch times first")
    if not paths["marathi"].is_file():
        return
    with paths["marathi"].open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("e") == "join":
                if requested["marathi"] is None or requested["portal"] is None:
                    raise ValueError("existing Marathi observations require explicit Marathi and portal launch times")
                if isinstance(row.get("ts"), (int, float)) and row["ts"] < requested["marathi"]:
                    raise ValueError("the requested Marathi launch would exclude existing play history")


def register_launches(root, started_at=None):
    """Create the initial launch marker exactly once. Never move launch time on a retry."""
    previous = launch_times(root)
    if previous:
        return previous
    at = time.time() if started_at is None else started_at
    value = {name: _configured_launch(name) or at for name in ("marathi", "portal")}
    # Link a completed file into place rather than letting a failed writer leave
    # a partial or empty marker. Only our temporary metadata file is removed.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, prefix=".launch-") as fh:
        json.dump(value, fh)
        fh.flush()
        os.fsync(fh.fileno())
        try:
            os.link(fh.name, root / "game-launches.json")
        except FileExistsError:
            return launch_times(root)
        directory = os.open(root, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    return value


def _read_serving(fh):
    result = []
    fh.seek(0)
    for line in fh:
        if not line.endswith("\n"):
            raise ValueError("the serving history has an incomplete record")
        transition = json.loads(line)
        at, root_page = transition["ts"], transition["root"]
        if (type(at) not in (int, float) or not math.isfinite(at) or at <= 0
                or root_page not in ("hindi", "portal") or (result and at < result[-1][0])):
            raise ValueError("invalid root serving history")
        result.append((at, root_page))
    return result


def portal_periods(root):
    try:
        with (root / "game-serving.jsonl").open(encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_SH)
            rows = _read_serving(fh)
    except FileNotFoundError:
        return None  # The legacy-cutover fallback remains available.
    return tuple((at, rows[i + 1][0] if i + 1 < len(rows) else None)
                 for i, (at, kind) in enumerate(rows) if kind == "portal")


def record_serving(root, kind, started_at=None):
    """Append root transitions, including transitions back to a legacy Hindi server."""
    at = time.time() if started_at is None else started_at
    if kind not in ("portal", "hindi") or not math.isfinite(at) or at <= 0:
        raise ValueError("invalid root serving transition")
    path = root / "game-serving.jsonl"
    descriptor = os.open(path, os.O_APPEND | os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        if os.fstat(fh.fileno()).st_nlink != 1:
            raise ValueError("the serving history must not be a hardlink")
        rows = _read_serving(fh)
        transitions = []
        if not rows:
            launch = launch_times(root).get("portal")
            if launch is not None and launch <= at:
                transitions.append((launch, "portal"))
        sequence = rows + transitions
        if sequence and at < sequence[-1][0]:
            raise ValueError("refusing to append a backdated root transition")
        if not sequence or sequence[-1][1] != kind:
            transitions.append((at, kind))
        for start, page in transitions:
            fh.write(json.dumps({"ts": start, "root": page}, separators=(",", ":")) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
