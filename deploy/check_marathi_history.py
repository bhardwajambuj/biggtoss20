"""Fail closed if a managed release would leave legacy Marathi history behind."""

import fnmatch
import os
import sys
from pathlib import Path

from backup_logs import marathi_fallbacks


def _is_prefix(source, target):
    with source.open("rb") as old, target.open("rb") as adopted:
        for block in iter(lambda: old.read(1 << 20), b""):
            if adopted.read(len(block)) != block:
                return False
    return True


def unadopted_history(managed, live_repo="/opt/bigtoss"):
    managed = Path(managed)
    for _, fallback in marathi_fallbacks(live_repo):
        # Inspect symlinks and irregular files too; log_files() intentionally
        # excludes them from backups, but they must not be silently ignored here.
        legacy = Path(fallback)
        try:
            paths = sorted(legacy.parent.iterdir())
        except FileNotFoundError:
            continue
        for source in paths:
            if source.name.startswith(legacy.name):
                target = managed.with_name(managed.name + source.name[len(legacy.name):])
            elif fnmatch.fnmatchcase(source.name, legacy.stem + "-*" + legacy.suffix + "*"):
                target = managed.with_name(managed.stem + source.name[len(legacy.stem):])
            else:
                continue
            if source.is_symlink() or not source.is_file():
                yield source, target
            elif source.stat().st_size and not (
                target.is_file() and not target.is_symlink() and _is_prefix(source, target)
            ):
                yield source, target


def main():
    try:
        for source, target in unadopted_history(os.environ["MARATHI_SESSION_LOG"]):
            print(f"Unadopted Marathi history: {source} (managed counterpart: {target})", file=sys.stderr)
            return 1
    except (OSError, KeyError) as exc:
        print(f"Cannot verify legacy Marathi history: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
