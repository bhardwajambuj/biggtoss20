#!/usr/bin/env python3
"""Dated, verified backups of the stats log files.

The game calls this by itself: whenever the play-history format changes
(playlog.SCHEMA_VERSION), the existing log files are copied into a folder
named by date BEFORE anything is written in the new format:

    <play log folder>/backups/2026-11-27_schema-v1/
        MANIFEST.json            what was copied, sizes and SHA-256 checksums
        play/<Hindi play history files>
        play-marathi/<Marathi play history files>
        access/<visitor log files>
        metadata/<managed launch and root serving history, when present>

It can also be run by hand at any time, as the user the game runs as:

    python3 backup_logs.py                 # folder ends in _manual
    python3 backup_logs.py --label before-cleanup

Rules this file keeps:
  - the log files are only ever opened for reading
  - a backup never replaces or changes an earlier backup
  - nothing is ever deleted, not even an unfinished backup (it stays behind
    as <name>.partial so it can be looked at)
  - every copy is read back and compared with what was read from the original
"""

import fcntl
import glob
import hashlib
import json
import os
import shutil
import sys
import time

MIN_FREE = 256 * 1024 * 1024     # never fill the disk: this much must stay free after the copy
MANIFEST = "MANIFEST.json"
_CHUNK = 1 << 20
_ATTRIBUTION_FILES = ("game-launches.json", "game-serving.jsonl")


class BackupError(Exception):
    """The backup could not be completed and verified."""


def log_files(base):
    """A log file and its rotated or compressed siblings.

    For base "visits.log" that is visits.log, visits.log.1, visits.log-2026-11-26.gz
    (logrotate style) and visits-2026-11-26T10-00-00.000.log.gz (how Caddy
    names the files it rolls).
    """
    if not base:
        return []
    stem, ext = os.path.splitext(base)
    found = set(glob.glob(glob.escape(base) + "*"))
    if ext:
        found.update(glob.glob(glob.escape(stem) + "-*" + glob.escape(ext) + "*"))
    return [p for p in sorted(found) if os.path.isfile(p) and not os.path.islink(p)]


def marathi_fallbacks(repo=None):
    """Paths historically used when the configured Marathi file wasn't available."""
    home = os.path.expanduser("~")
    if home and home not in ("~", "/"):
        yield "play-marathi-home", os.path.join(home, ".bigtoss", "marathi_sessions.jsonl")
    repo = os.path.dirname(os.path.abspath(__file__)) if repo is None else repo
    yield "play-marathi-repo", os.path.join(repo, "data", "marathi_sessions.jsonl")


def _play_groups(hindi, marathi, include_marathi):
    groups = [("play", log_files(hindi))]
    if include_marathi:
        groups.append(("play-marathi", log_files(marathi)))
        # A previous release may have written to a fallback even if the configured
        # file now exists. Preserve distinct files, including same-named ones.
        groups.extend((group, log_files(p)) for group, p in marathi_fallbacks())
    return groups


def _attribution_files(state_dir):
    if not state_dir:
        return []
    paths = [os.path.join(state_dir, name) for name in _ATTRIBUTION_FILES]
    return [p for p in paths if os.path.lexists(p)]


def _source_stat(group, path):
    if group == "metadata" and os.path.basename(path) == "game-serving.jsonl":
        # The release writer takes an exclusive lock. Capture a complete
        # committed prefix, then let later transitions proceed during copying.
        with open(path, "rb") as fh:
            fcntl.flock(fh, fcntl.LOCK_SH)
            return os.fstat(fh.fileno())
    return os.stat(path)


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for block in iter(lambda: fh.read(_CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def _copy(src, dst, st):
    """Copy src to a file that must not exist yet. Returns (bytes, sha256) of what was read."""
    h, n = hashlib.sha256(), 0
    with open(src, "rb") as fin:
        opened = os.fstat(fin.fileno())
        if (opened.st_dev, opened.st_ino) != (st.st_dev, st.st_ino):
            raise BackupError("source changed during backup; retry: %s" % src)
        with open(dst, "xb") as fout:
            while n < st.st_size:
                block = fin.read(min(_CHUNK, st.st_size - n))
                if not block:
                    raise BackupError("source shortened during backup; retry: %s" % src)
                h.update(block)
                fout.write(block)
                n += len(block)
            fout.flush()
            os.fsync(fout.fileno())
    return n, h.hexdigest()


def snapshots(root):
    """Manifests of every finished backup under root, oldest first."""
    out = []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return out
    for name in names:
        if name.endswith(".partial"):
            continue
        manifest_path = os.path.join(root, name, MANIFEST)
        if not os.path.isfile(manifest_path) or os.path.islink(manifest_path):
            continue
        try:
            with open(manifest_path, "rt", encoding="utf-8") as fh:
                m = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(m, dict):
            m["name"] = name
            out.append(m)
    out.sort(key=lambda m: m["created"] if type(m.get("created")) in (int, float) else 0)
    return out


def take(root, groups, label="manual", schema=None, key=None, min_free=None):
    """Copy the given files into a new dated folder under root and verify them.

    groups is a list of (folder name, [file paths]). Returns the manifest.
    Raises BackupError if anything could not be copied and verified; in that
    case nothing that existed before has been changed.
    """
    min_free = MIN_FREE if min_free is None else min_free
    label = "".join(c if c.isalnum() or c in "._-" else "-" for c in str(label))[:40] or "manual"
    try:
        root = os.path.realpath(root)
        files, seen = [], set()
        for group, paths in groups:
            for p in sorted(set(paths)):
                if not os.path.isfile(p) or os.path.islink(p):
                    raise BackupError("source disappeared or is not a regular file; retry: %s" % p)
                resolved = os.path.realpath(p)
                if os.path.commonpath((root, resolved)) == root:
                    raise BackupError("refusing to back up %s: it is inside the backup folder" % p)
                if resolved not in seen:
                    files.append((group, p, _source_stat(group, p)))
                    seen.add(resolved)
        os.makedirs(root, mode=0o700, exist_ok=True)
        need = sum(st.st_size for _, _, st in files)
        free = shutil.disk_usage(root).free
        if free - need < min_free:
            raise BackupError("not enough disk space for a backup: %d MB needed, %d MB free, %d MB must stay free"
                              % (need >> 20, free >> 20, min_free >> 20))
        now = time.time()
        base = "%s_%s" % (time.strftime("%Y-%m-%d", time.gmtime(now)), label)
        timed = base + "_" + time.strftime("%H%M%S", time.gmtime(now))
        name, attempt = base, 0
        while True:
            tmp = os.path.join(root, name + ".partial")
            final = os.path.join(root, name)
            if not os.path.lexists(final):
                try:
                    os.mkdir(tmp, 0o700)     # reserve this name across concurrent backups
                except FileExistsError:
                    pass
                else:
                    if not os.path.lexists(final):
                        break
            attempt += 1
            name = timed if attempt == 1 else "%s-%d" % (timed, attempt)
        entries = []
        for group, p, st in files:
            os.makedirs(os.path.join(tmp, group), mode=0o700, exist_ok=True)
            dst = os.path.join(tmp, group, os.path.basename(p))
            size, digest = _copy(p, dst, st)
            if os.path.getsize(dst) != size or _sha(dst) != digest:
                raise BackupError("the copy of %s does not match the original" % p)
            os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
            os.chmod(dst, 0o400)
            entries.append({"file": group + "/" + os.path.basename(p), "from": os.path.abspath(p),
                            "size": size, "sha256": digest, "mtime": round(st.st_mtime, 2)})
        manifest = {"created": round(now, 2), "date": name[:10], "label": label, "schema": schema, "key": key,
                    "files": entries, "bytes": sum(e["size"] for e in entries)}
        with open(os.path.join(tmp, MANIFEST), "x", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        os.rename(tmp, final)                         # publish only a complete, verified backup
    except OSError as e:
        raise BackupError("backup failed: %s" % e)
    manifest["name"] = name
    manifest["path"] = os.path.join(root, name)
    return manifest


def ensure_for_schema(root, version, groups, key=None):
    """Make sure a backup taken for this version of the data format exists.

    Returns (manifest, True) if one was taken now, (manifest, False) if the
    logs were already backed up for this version. `key` tells apart several
    play logs that share one backup folder.
    """
    for m in reversed(snapshots(root)):
        if m.get("schema") == version and m.get("key") == key:
            return m, False
    return take(root, groups, label="schema-v%s" % version, schema=version, key=key), True


def verify(path):
    """Re-check a finished backup against its manifest. Returns a list of problems."""
    bad = []
    path = os.path.realpath(path)
    manifest_path = os.path.join(path, MANIFEST)
    if not os.path.isfile(manifest_path) or os.path.islink(manifest_path):
        return ["no readable regular manifest"]
    try:
        with open(manifest_path, "rt", encoding="utf-8") as fh:
            m = json.load(fh)
    except (OSError, ValueError) as e:
        return ["no readable manifest: %s" % e]
    if not isinstance(m, dict) or not isinstance(m.get("files"), list):
        return ["invalid snapshot file inventory"]
    seen, size_total = set(), 0
    for e in m["files"]:
        rel = e.get("file") if isinstance(e, dict) else None
        if (not isinstance(rel, str) or rel in seen or "\0" in rel
                or any(part in ("", ".", "..") for part in rel.split("/"))
                or not isinstance(e.get("from"), str)
                or type(e.get("size")) is not int or e["size"] < 0
                or not isinstance(e.get("sha256"), str)):
            bad.append(f"invalid or repeated snapshot entry: {rel!r}")
            continue
        seen.add(rel)
        size_total += e["size"]
        p = os.path.join(path, rel)
        try:
            if os.path.realpath(p) != p or not os.path.isfile(p):
                bad.append(f"{rel}: missing or not a regular snapshot file")
            elif os.path.getsize(p) != e["size"] or _sha(p) != e["sha256"]:
                bad.append(f"{rel} does not match its checksum")
        except OSError as err:
            bad.append(f"{rel}: {err}")
    if "bytes" in m and (type(m["bytes"]) is not int or m["bytes"] != size_total):
        bad.append("snapshot inventory byte total does not match the manifest")
    return bad


def main(argv):
    import argparse
    import playlog
    ap = argparse.ArgumentParser(description="Take a dated, verified backup of the stats log files.")
    ap.add_argument("--label", default="manual", help="what the backup is for; becomes part of the folder name")
    ap.add_argument("--session-log", help="Hindi play history file (default: where the game keeps it)")
    marathi_args = ap.add_mutually_exclusive_group()
    marathi_args.add_argument("--marathi-session-log",
                              help="configured Marathi play history (default: MARATHI_SESSION_LOG if set); "
                                   "any distinct legacy fallback files are also backed up")
    marathi_args.add_argument("--no-marathi", action="store_true", help="take a Hindi-only play snapshot")
    ap.add_argument("--access-log", default=os.environ.get("ACCESS_LOG", "/var/log/caddy/access.log"),
                    help="visitor log file (default: %(default)s)")
    ap.add_argument("--state-dir", default=os.environ.get("BIGTOSS_STATE_DIR"),
                    help="include launch and serving history from this managed state directory, when present")
    ap.add_argument("--dest", help="backup folder (default: 'backups' next to the play history)")
    ap.add_argument("--list", action="store_true", help="list and re-verify the existing backups, take no new one")
    a = ap.parse_args(argv)
    play = a.session_log or next((p for _, p in playlog._candidates() if log_files(p)), None)
    marathi = a.marathi_session_log or os.environ.get("MARATHI_SESSION_LOG")
    if not marathi and not a.no_marathi:
        marathi = next((p for _, p in marathi_fallbacks() if log_files(p)), None)
    default_play = play
    if not default_play and not a.no_marathi:
        default_play = marathi
    default_state = os.path.dirname(os.path.abspath(default_play)) if default_play else a.state_dir
    dest = a.dest or (os.path.join(default_state, "backups") if default_state else None)
    if not dest:
        print("No play history found; say where backups should go with --dest", file=sys.stderr)
        return 2
    if a.list:
        status = 0
        for m in snapshots(dest):
            bad = verify(os.path.join(dest, m["name"]))
            print("%-36s %3d files %10d bytes  %s" % (m["name"], len(m.get("files", [])), m.get("bytes", 0),
                                                     "OK" if not bad else "PROBLEM: " + "; ".join(bad)))
            status = status or (1 if bad else 0)
        return status
    try:
        groups = _play_groups(play, marathi, not a.no_marathi)
        groups.extend([("access", log_files(a.access_log)),
                       ("metadata", _attribution_files(a.state_dir))])
        m = take(dest, groups, label=a.label,
                 key=os.path.abspath(play) if play else None)
    except BackupError as e:
        print("BACKUP FAILED: %s" % e, file=sys.stderr)
        return 1
    print("Backup written and verified: %s (%d files, %d bytes)" % (m["path"], len(m["files"]), m["bytes"]))
    for e in m["files"]:
        print("  %s  %d bytes  sha256 %s" % (e["file"], e["size"], e["sha256"][:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
