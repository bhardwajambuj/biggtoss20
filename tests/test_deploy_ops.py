"""Tests for production systemd units, verified backup script, and migration script."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

import backup_logs

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fingerprint(path: Path) -> dict:
    data = path.read_bytes()
    return {
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "mtime_ns": path.stat().st_mtime_ns,
    }


def _parse_systemd_unit(path: Path) -> dict[str, list[tuple[str, str]]]:
    """Parse an INI-style systemd unit preserving repeated keys (e.g. Environment)."""
    sections: dict[str, list[tuple[str, str]]] = {}
    current = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            sections.setdefault(current, [])
            continue
        if "=" in line and current is not None:
            key, val = line.split("=", 1)
            sections[current].append((key.strip(), val.strip()))
    return sections


def _unit_values(sections: dict[str, list[tuple[str, str]]], section: str, key: str) -> list[str]:
    return [v for k, v in sections.get(section, []) if k == key]


class SystemdUnitTests(unittest.TestCase):
    """Verify canonical production systemd units for game service and backups."""

    def test_bigtoss_service_hardening_and_persistence(self) -> None:
        unit_path = DEPLOY / "bigtoss.service"
        self.assertTrue(unit_path.is_file(), "deploy/bigtoss.service must exist")
        u = _parse_systemd_unit(unit_path)

        # Core Oracle VM service settings
        self.assertEqual(_unit_values(u, "Service", "User"), ["bigtoss"])
        self.assertEqual(_unit_values(u, "Service", "Group"), ["bigtoss"])
        self.assertEqual(_unit_values(u, "Service", "WorkingDirectory"), ["/opt/bigtoss"])
        self.assertEqual(_unit_values(u, "Service", "ExecStart"), ["/usr/bin/python3 /opt/bigtoss/server.py"])
        self.assertEqual(_unit_values(u, "Service", "Restart"), ["always"])
        self.assertEqual(_unit_values(u, "Service", "RestartSec"), ["2"])
        self.assertEqual(_unit_values(u, "Service", "LimitNOFILE"), ["16384"])
        self.assertEqual(_unit_values(u, "Service", "NoNewPrivileges"), ["true"])
        self.assertEqual(_unit_values(u, "Service", "ProtectSystem"), ["full"])
        self.assertEqual(_unit_values(u, "Service", "PrivateTmp"), ["true"])

        # Persistence & log-read hardening
        self.assertEqual(_unit_values(u, "Service", "SupplementaryGroups"), ["caddy"])
        self.assertEqual(_unit_values(u, "Service", "StateDirectory"), ["bigtoss"])

        envs = set(_unit_values(u, "Service", "Environment"))
        for expected in (
            "PORT=8020",
            "HOST=127.0.0.1",
            "PYTHONUNBUFFERED=1",
            "PYTHONDONTWRITEBYTECODE=1",
            "SESSION_LOG=/var/lib/bigtoss/sessions.jsonl",
            "STATS_DB=/var/lib/bigtoss/stats.db",
            "ACCESS_LOG=/var/log/caddy/access.log",
        ):
            self.assertIn(expected, envs)

        self.assertEqual(_unit_values(u, "Install", "WantedBy"), ["multi-user.target"])

    def test_backup_service_and_timer(self) -> None:
        svc_path = DEPLOY / "bigtoss-backup.service"
        timer_path = DEPLOY / "bigtoss-backup.timer"
        self.assertTrue(svc_path.is_file(), "deploy/bigtoss-backup.service must exist")
        self.assertTrue(timer_path.is_file(), "deploy/bigtoss-backup.timer must exist")

        svc = _parse_systemd_unit(svc_path)
        self.assertEqual(_unit_values(svc, "Service", "Type"), ["oneshot"])
        self.assertEqual(_unit_values(svc, "Service", "User"), ["bigtoss"])
        self.assertEqual(_unit_values(svc, "Service", "Group"), ["bigtoss"])
        self.assertEqual(_unit_values(svc, "Service", "SupplementaryGroups"), ["caddy"])
        self.assertEqual(_unit_values(svc, "Service", "ReadOnlyPaths"), ["/var/log/caddy"])
        self.assertEqual(_unit_values(svc, "Service", "NoNewPrivileges"), ["true"])
        self.assertEqual(_unit_values(svc, "Service", "ExecStart"), ["/usr/local/bin/bigtoss-backup"])

        timer = _parse_systemd_unit(timer_path)
        self.assertEqual(_unit_values(timer, "Timer", "OnCalendar"), ["*-*-* 02:15:00 UTC"])
        self.assertEqual(_unit_values(timer, "Timer", "Persistent"), ["true"])
        self.assertEqual(_unit_values(timer, "Timer", "RandomizedDelaySec"), ["10m"])
        self.assertEqual(_unit_values(timer, "Install", "WantedBy"), ["timers.target"])


class ShellScriptStaticTests(unittest.TestCase):
    """Syntax, permissions, and safety checks on operational shell scripts."""

    SCRIPTS = (
        DEPLOY / "bigtoss-backup.sh",
        DEPLOY / "migrate-to-var-lib.sh",
    )

    def test_scripts_executable_and_valid_bash_syntax(self) -> None:
        for script in self.SCRIPTS:
            self.assertTrue(script.is_file(), f"missing script: {script}")
            mode = stat.S_IMODE(script.stat().st_mode)
            self.assertEqual(mode & 0o755, 0o755, f"{script.name} must be executable (0755), got {oct(mode)}")

            text = script.read_text(encoding="utf-8")
            self.assertIn("set -euo pipefail", text, f"{script.name} must use strict bash mode")

            proc = subprocess.run(
                ["bash", "-n", str(script)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"bash -n failed for {script.name}:\n{proc.stderr}")

    def test_scripts_contain_no_destructive_commands(self) -> None:
        forbidden = (
            r"\brm\b",
            r"\btruncate\b",
            r"\bshred\b",
            r"\bmv\b",
            r"--delete\b",
            r"\brclone\s+sync\b",
        )
        for script in self.SCRIPTS:
            code_lines = [
                line for line in script.read_text(encoding="utf-8").splitlines()
                if not line.strip().startswith("#")
            ]
            code = "\n".join(code_lines)
            for pat in forbidden:
                self.assertIsNone(
                    re.search(pat, code),
                    f"{script.name} must not contain destructive pattern {pat!r}",
                )


class BackupScriptExecutionTests(unittest.TestCase):
    """End-to-end execution of deploy/bigtoss-backup.sh in an isolated temp dir."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = Path(self._tmpdir.name)
        self.log_dir = self.tmp / "caddy"
        self.state_dir = self.tmp / "state"
        self.backup_dest = self.tmp / "backups"
        self.log_dir.mkdir()
        self.state_dir.mkdir()

        self.access_log = self.log_dir / "access.log"
        self.rolled_gz = self.log_dir / "access-2026-12-07T14-50-31.850-size.log.gz"
        self.session_log = self.state_dir / "sessions.jsonl"

        self.access_log.write_text(
            json.dumps({"ts": 1765110000.0, "status": 200, "request": {"uri": "/", "client_ip": "198.51.100.1"}}) + "\n",
            encoding="utf-8",
        )
        rolled_payload = (
            json.dumps({"ts": 1765023600.0, "status": 200, "request": {"uri": "/stats", "client_ip": "198.51.100.2"}}) + "\n"
        ).encode("utf-8")
        self.rolled_gz.write_bytes(gzip.compress(rolled_payload))
        self.session_log.write_text(
            json.dumps({"e": "boot", "ts": 1765100000.0, "v": 1}) + "\n"
            + json.dumps({"e": "join", "ts": 1765100010.0, "sid": "s1", "u": "abcdefghijkl", "house": "AAAAA", "pub": 1, "char": "X", "n": 1}) + "\n",
            encoding="utf-8",
        )

    def _run_backup(self, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env.update({
            "APP_DIR": str(ROOT),
            "SESSION_LOG": str(self.session_log),
            "ACCESS_LOG": str(self.access_log),
            "BACKUP_DEST": str(self.backup_dest),
        })
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [str(DEPLOY / "bigtoss-backup.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_backup_creates_verified_snapshot_and_leaves_sources_untouched(self) -> None:
        sources = (self.access_log, self.rolled_gz, self.session_log)
        before = {p.name: _fingerprint(p) for p in sources}

        proc = self._run_backup()
        self.assertEqual(proc.returncode, 0, f"backup script failed:\nstdout={proc.stdout}\nstderr={proc.stderr}")

        # Source files must be byte-identical with unchanged mtime
        after = {p.name: _fingerprint(p) for p in sources}
        self.assertEqual(before, after, "backup script must not modify source files")

        # Snapshot exists, contains all three files, and passes manifest verification
        snaps = backup_logs.snapshots(str(self.backup_dest))
        self.assertEqual(len(snaps), 1)
        snap = snaps[0]
        self.assertEqual(snap["label"], "daily")
        backed_files = {e["file"]: e["sha256"] for e in snap["files"]}
        self.assertEqual(
            backed_files,
            {
                "play/sessions.jsonl": before[self.session_log.name]["sha256"],
                "access/access.log": before[self.access_log.name]["sha256"],
                f"access/{self.rolled_gz.name}": before[self.rolled_gz.name]["sha256"],
            },
        )
        snap_dir = self.backup_dest / snap["name"]
        self.assertEqual(backup_logs.verify(str(snap_dir)), [])

        # A second run must keep the first snapshot and add a second one
        proc2 = self._run_backup()
        self.assertEqual(proc2.returncode, 0, f"second backup failed:\nstdout={proc2.stdout}\nstderr={proc2.stderr}")
        snaps2 = backup_logs.snapshots(str(self.backup_dest))
        self.assertEqual(len(snaps2), 2)
        for s in snaps2:
            self.assertEqual(backup_logs.verify(str(self.backup_dest / s["name"])), [])

    def test_remote_backup_hook_uses_additive_rclone_copy(self) -> None:
        fake_bin = self.tmp / "bin"
        fake_bin.mkdir()
        record_file = self.tmp / "rclone_args.txt"
        fake_rclone = fake_bin / "rclone"
        fake_rclone.write_text(
            f"#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > {json.dumps(str(record_file))}\n",
            encoding="utf-8",
        )
        fake_rclone.chmod(0o755)

        proc = self._run_backup({
            "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
            "REMOTE_BACKUP_TARGET": "remote:bigtoss-backups/prod",
        })
        self.assertEqual(proc.returncode, 0, f"backup with remote hook failed:\nstdout={proc.stdout}\nstderr={proc.stderr}")

        args = record_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(args[0], "copy")
        self.assertIn("--immutable", args)
        self.assertNotIn("sync", args)
        self.assertNotIn("--delete", args)
        self.assertEqual(args[-2], str(self.backup_dest))
        self.assertEqual(args[-1], "remote:bigtoss-backups/prod")

    def test_remote_backup_hook_uses_additive_oci_bulk_upload(self) -> None:
        fake_bin = self.tmp / "bin_oci"
        fake_bin.mkdir()
        record_file = self.tmp / "oci_args.txt"
        fake_oci = fake_bin / "oci"
        fake_oci.write_text(
            f"#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > {json.dumps(str(record_file))}\n",
            encoding="utf-8",
        )
        fake_oci.chmod(0o755)

        proc = self._run_backup({
            "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
            "REMOTE_BACKUP_TARGET": "oci://bigtoss-bucket/prod-backups",
        })
        self.assertEqual(proc.returncode, 0, f"backup with OCI hook failed:\nstdout={proc.stdout}\nstderr={proc.stderr}")

        args = record_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(args[:4], ["os", "object", "bulk-upload", "--bucket-name"])
        self.assertIn("bigtoss-bucket", args)
        self.assertIn("--no-overwrite", args)
        self.assertIn("--object-prefix", args)
        self.assertIn("prod-backups/", args)
        self.assertNotIn("--delete", args)


class MigrationScriptExecutionTests(unittest.TestCase):
    """End-to-end execution of deploy/migrate-to-var-lib.sh in an isolated temp dir."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = Path(self._tmpdir.name)
        self.src = self.tmp / "legacy_bigtoss"
        self.dst = self.tmp / "var_lib_bigtoss"
        self.src.mkdir()

        # Seed sessions.jsonl and an existing read-only backup snapshot
        self.src_sessions = self.src / "sessions.jsonl"
        self.src_sessions.write_text(
            json.dumps({"e": "boot", "ts": 1765000000.0, "v": 1}) + "\n"
            + json.dumps({"e": "join", "ts": 1765000005.0, "sid": "old-1", "u": "abcdefghijkl", "house": "AAAAA", "pub": 0, "char": "X", "n": 1}) + "\n",
            encoding="utf-8",
        )
        snap_dir = self.src / "backups" / "2026-12-01_schema-v1"
        (snap_dir / "play").mkdir(parents=True)
        (snap_dir / "access").mkdir(parents=True)
        snap_play = snap_dir / "play" / "sessions.jsonl"
        snap_access = snap_dir / "access" / "access.log"
        snap_manifest = snap_dir / "MANIFEST.json"
        snap_play.write_text(json.dumps({"e": "boot", "ts": 1764000000.0, "v": 1}) + "\n", encoding="utf-8")
        snap_access.write_text(json.dumps({"ts": 1764000000.0, "status": 200}) + "\n", encoding="utf-8")
        snap_manifest.write_text(json.dumps({"label": "schema-v1", "files": []}), encoding="utf-8")
        # Mirror backup_logs.py read-only 0400 file permissions on snapshot payloads
        snap_play.chmod(0o400)
        snap_access.chmod(0o400)
        self.addCleanup(self._restore_perms, self.src)
        self.addCleanup(self._restore_perms, self.dst)

    @staticmethod
    def _restore_perms(base: Path) -> None:
        if not base.exists():
            return
        for root, dirs, files in os.walk(base):
            for d in dirs:
                os.chmod(os.path.join(root, d), 0o700)
            for f in files:
                os.chmod(os.path.join(root, f), 0o600)

    def _run_migrate(self, src: Path | None = None, dst: Path | None = None) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env.update({
            "SRC_DIR": str(src or self.src),
            "DST_DIR": str(dst or self.dst),
            "SKIP_CHOWN": "1",
        })
        return subprocess.run(
            [str(DEPLOY / "migrate-to-var-lib.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_migrate_copies_verifies_preserves_source_and_is_idempotent(self) -> None:
        src_files = sorted(p.relative_to(self.src) for p in self.src.rglob("*") if p.is_file())
        src_before = {rel: _sha256(self.src / rel) for rel in src_files}

        proc = self._run_migrate()
        self.assertEqual(proc.returncode, 0, f"migration failed:\nstdout={proc.stdout}\nstderr={proc.stderr}")

        # Destination directory permissions
        dst_mode = stat.S_IMODE(self.dst.stat().st_mode)
        self.assertEqual(dst_mode, 0o750)

        # Every file exists in destination with identical SHA-256
        for rel, expected_sha in src_before.items():
            dst_file = self.dst / rel
            self.assertTrue(dst_file.is_file(), f"missing migrated file: {rel}")
            self.assertEqual(_sha256(dst_file), expected_sha, f"checksum mismatch for {rel}")
            # Source file must remain completely untouched
            self.assertTrue((self.src / rel).is_file(), f"source file was deleted: {rel}")
            self.assertEqual(_sha256(self.src / rel), expected_sha)

        # Re-running when destination is already identical succeeds cleanly (idempotent)
        proc2 = self._run_migrate()
        self.assertEqual(proc2.returncode, 0, f"idempotent rerun failed:\nstdout={proc2.stdout}\nstderr={proc2.stderr}")

    def test_migrate_refuses_to_overwrite_divergent_destination(self) -> None:
        first = self._run_migrate()
        self.assertEqual(first.returncode, 0, first.stderr)

        # Append a new event to destination so it diverges from source
        dst_sessions = self.dst / "sessions.jsonl"
        divergent_bytes = dst_sessions.read_bytes() + (json.dumps({"e": "tick", "ts": 1765000099.0}) + "\n").encode("utf-8")
        dst_sessions.write_bytes(divergent_bytes)
        expected_dst_sha = _sha256(dst_sessions)

        second = self._run_migrate()
        self.assertNotEqual(second.returncode, 0, "migration must fail when destination differs from source")
        self.assertEqual(
            _sha256(dst_sessions),
            expected_dst_sha,
            "migration must never overwrite an existing divergent destination file",
        )

    def test_migrate_fails_cleanly_when_source_missing(self) -> None:
        missing_src = self.tmp / "does_not_exist"
        fresh_dst = self.tmp / "unused_dst"
        proc = self._run_migrate(src=missing_src, dst=fresh_dst)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(fresh_dst.exists())


if __name__ == "__main__":
    unittest.main()
