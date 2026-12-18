"""Guards against accidental loss of visitor / play history.

These tests must pass before deploy. They check that:
  - stats and playlog only read or append existing data
  - deploy / logging configs never delete or purge history
  - the repo does not contain commands that wipe production log paths
"""

from __future__ import annotations

import asyncio
import calendar
import gzip
import hashlib
import io
import json
import os
import re
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from deploy import dev_release

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"


def _fingerprint(path: Path) -> dict:
    data = path.read_bytes()
    return {
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "mtime_ns": path.stat().st_mtime_ns,
    }


def _write_access_line(path: Path, ts: float, uri: str, ip: str, status: int = 200) -> None:
    ev = {
        "ts": ts,
        "status": status,
        "request": {
            "client_ip": ip,
            "uri": uri,
            "method": "GET",
            "host": "biggtoss.com",
        },
    }
    with path.open("at", encoding="utf-8") as fh:
        fh.write(json.dumps(ev) + "\n")


class AccessLogFingerprintTests(unittest.TestCase):
    """collect_stats must leave every access-log file byte-identical."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.log_dir = Path(self._tmpdir.name)
        self.access = self.log_dir / "access.log"
        self.rotated = self.log_dir / "access.log-2026-11-26"
        self.gz = self.log_dir / "access.log-2026-11-25.gz"

        now = time.time()
        _write_access_line(self.access, now - 60, "/", "1.1.1.1")
        _write_access_line(self.access, now - 30, "/ws", "2.2.2.2", status=101)
        _write_access_line(self.rotated, now - 86400, "/", "3.3.3.3")
        with gzip.open(self.gz, "wt", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "ts": now - 172800,
                "status": 200,
                "request": {"client_ip": "4.4.4.4", "uri": "/", "method": "GET", "host": "biggtoss.com"},
            }) + "\n")

        # Import after env is set so ACCESS_LOG is picked up at module load…
        # server.py reads ACCESS_LOG at import time — patch the module attribute.
        import playlog
        import server
        self.playlog = playlog
        self.server = server
        self._old_log = server.ACCESS_LOG
        self._old_stats_db = server.STATS_DB
        self._old_cache = dict(server._stats_cache)
        self._old_sessions = list(playlog.SESSIONS)
        self._old_active = dict(playlog.ACTIVE)
        server.ACCESS_LOG = str(self.access)
        server.STATS_DB = ""
        server._stats_cache.clear()
        playlog.SESSIONS = []
        playlog.ACTIVE = {}
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        self.server._close_stats_store()
        self.server.ACCESS_LOG = self._old_log
        self.server.STATS_DB = self._old_stats_db
        self.server._stats_cache.clear()
        self.server._stats_cache.update(self._old_cache)
        self.playlog.SESSIONS = self._old_sessions
        self.playlog.ACTIVE = self._old_active

    def test_collect_stats_does_not_modify_any_log_files(self) -> None:
        before = {p.name: _fingerprint(p) for p in (self.access, self.rotated, self.gz)}
        payload = self.server.collect_stats("all")
        after = {p.name: _fingerprint(p) for p in (self.access, self.rotated, self.gz)}

        self.assertEqual(before, after, "collect_stats must not alter access log bytes")
        self.assertGreaterEqual(payload["pages"], 2)
        self.assertGreaterEqual(payload["game_sessions"], 1)
        self.assertEqual(payload["log_files"], 3)
        # Public payload must not leak IPs
        blob = json.dumps(payload)
        for ip in ("1.1.1.1", "2.2.2.2", "3.3.3.3", "4.4.4.4"):
            self.assertNotIn(ip, blob)

    def test_collect_stats_twice_still_preserves_files(self) -> None:
        before = {p.name: _fingerprint(p) for p in (self.access, self.rotated, self.gz)}
        self.server._stats_cache.clear()
        self.server.collect_stats("24h")
        self.server._stats_cache.clear()
        self.server.collect_stats("all")
        after = {p.name: _fingerprint(p) for p in (self.access, self.rotated, self.gz)}
        self.assertEqual(before, after)

    def test_hourly_chart_keeps_quiet_hours_and_the_latest_hour(self) -> None:
        """A long history must not drop the newest hours or skip a quiet one."""
        base = time.time()
        skip = 40
        hours = 90
        for i in range(hours):
            if i == skip:
                continue
            _write_access_line(self.access, base - (hours - 1 - i) * 3600, "/", "203.0.113.10")
        self.server._stats_cache.clear()
        payload = self.server.collect_stats("all")
        series = payload["hourly_active"]
        traffic = payload["by_hour"]
        earliest = time.strftime("%Y-%m-%d %H:00", time.gmtime(base - (hours - 1) * 3600))
        latest = time.strftime("%Y-%m-%d %H:00", time.gmtime(base))
        skipped = time.strftime("%Y-%m-%d %H:00", time.gmtime(base - (hours - 1 - skip) * 3600))
        self.assertEqual(series[0]["t"], earliest)
        self.assertEqual(series[-1]["t"], latest)
        self.assertGreaterEqual(len(series), hours)
        self.assertEqual([row["t"] for row in traffic], [row["t"] for row in series])
        gap = next(row for row in series if row["t"] == skipped)
        self.assertEqual(gap["users"], 0)
        self.assertNotIn("203.0.113.10", json.dumps(payload))

        self.server._stats_cache.clear()
        day = self.server.collect_stats("24h")
        self.assertEqual(day["hourly_active"][-1]["t"], latest)
        self.assertLessEqual(len(day["hourly_active"]), 25)
        self.assertNotEqual(day["hourly_active"][0]["t"], earliest)

    def test_caddy_rolled_archive_included_and_byte_identical(self) -> None:
        """Caddy-rolled .log.gz archives must be discovered, counted, and never modified."""
        rolled = self.log_dir / "access-2026-12-07T14-50-31.850-size.log.gz"
        with gzip.open(rolled, "wt", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "ts": time.time() - 259200,
                "status": 200,
                "request": {"client_ip": "5.5.5.5", "uri": "/", "method": "GET", "host": "biggtoss.com"},
            }) + "\n")

        targets = (self.access, self.rotated, self.gz, rolled)
        before = {p.name: _fingerprint(p) for p in targets}
        self.assertIn(str(rolled), self.server._access_log_paths())

        self.server._stats_cache.clear()
        payload = self.server.collect_stats("all")
        after = {p.name: _fingerprint(p) for p in targets}

        self.assertEqual(before, after, "collect_stats must not alter Caddy-rolled archives")
        self.assertEqual(payload["log_files"], 4)
        self.assertEqual(payload["pages"], 4)
        self.assertNotIn("5.5.5.5", json.dumps(payload))

    def test_collect_stats_health_ok_when_all_files_readable_and_matched(self) -> None:
        """Healthy access-log directory reports health.status == 'ok' with no warnings."""
        self.server._stats_cache.clear()
        payload = self.server.collect_stats("all")
        self.assertIn("health", payload)
        health = payload["health"]
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["warnings"], [])
        self.assertEqual(health["unreadable_files"], [])
        self.assertEqual(health["unmatched_files"], [])
        self.assertEqual(health["corrupt_files"], [])
        self.assertEqual(health["gap_days"], [])
        self.assertEqual(health["db_mode"], "memory")

    def test_unreadable_and_unmatched_files_warn_without_modifying_files(self) -> None:
        """Unreadable or unmatched non-empty files surface health warnings safely."""
        stray = self.log_dir / "other_service.log"
        stray.write_bytes(b"unmatched non-empty file\n")

        locked = None
        if os.geteuid() != 0:
            locked = self.log_dir / "access.log-2026-11-24"
            _write_access_line(locked, time.time() - 345600, "/", "6.6.6.6")
            locked_before = _fingerprint(locked)
            os.chmod(locked, 0o000)
            self.addCleanup(lambda p=locked: os.chmod(p, 0o644) if p.exists() else None)

        readable_targets = (self.access, self.rotated, self.gz, stray)
        before = {p.name: _fingerprint(p) for p in readable_targets}

        self.server._stats_cache.clear()
        payload = self.server.collect_stats("all")
        after = {p.name: _fingerprint(p) for p in readable_targets}

        self.assertEqual(before, after, "collect_stats must not modify files even on health warnings")
        health = payload["health"]
        self.assertEqual(health["status"], "warn")
        self.assertIn(stray.name, health["unmatched_files"])
        self.assertTrue(health["warnings"])

        if locked is not None:
            self.assertIn(locked.name, health["unreadable_files"])
            os.chmod(locked, 0o644)
            self.assertEqual(locked_before["sha256"], _fingerprint(locked)["sha256"])
            self.assertEqual(locked_before["size"], _fingerprint(locked)["size"])

    def test_playlog_gap_days_surface_in_health(self) -> None:
        """Days with playlog visits and 0 access-log events surface in health.gap_days."""
        gap_day = "2026-11-28"
        gap_ts = float(calendar.timegm((2026, 11, 28, 12, 0, 0, 0, 0, 0)))
        self.playlog.SESSIONS = [
            {
                "sid": "gap-1",
                "ts": gap_ts,
                "u": "abcdefghijkl",
                "house": "AAAAA",
                "pub": 1,
                "char": "X",
                "dur": 120.0,
                "segs": [(gap_ts, "X")],
            }
        ]

        self.server._stats_cache.clear()
        payload = self.server.collect_stats("all")
        health = payload["health"]
        self.assertEqual(health["status"], "warn")
        self.assertIn(gap_day, health["gap_days"])
        self.assertTrue(any(gap_day in w for w in health["warnings"]))
        self.assertEqual(payload["play"]["visits"], 1)

    def test_api_stats_async_handle_end_to_end(self) -> None:
        """Async handle() serves /api/stats off the event loop with noindex headers and valid JSON."""
        class _AsyncDummyWriter:
            def __init__(self) -> None:
                self.buf = bytearray()
                self.closed = False

            def write(self, data: bytes) -> None:
                self.buf.extend(data)

            async def drain(self) -> None:
                await asyncio.sleep(0)

            def close(self) -> None:
                self.closed = True

            def parse(self):
                head, _, body = bytes(self.buf).partition(b"\r\n\r\n")
                lines = head.decode("latin1").split("\r\n")
                status = lines[0]
                hdrs = {}
                for line in lines[1:]:
                    k, _, v = line.partition(":")
                    hdrs[k.strip().lower()] = v.strip()
                return status, hdrs, body

        async def _run():
            reader = asyncio.StreamReader()
            reader.feed_data(b"GET /api/stats?window=all HTTP/1.1\r\nHost: localhost\r\n\r\n")
            reader.feed_eof()
            writer = _AsyncDummyWriter()
            ticks = []

            async def _ticker():
                for i in range(3):
                    ticks.append(i)
                    await asyncio.sleep(0)

            await asyncio.gather(self.server.handle(reader, writer), _ticker())
            self.assertEqual(len(ticks), 3)
            self.assertTrue(writer.closed)
            status, hdrs, body = writer.parse()

            reader_head = asyncio.StreamReader()
            reader_head.feed_data(b"HEAD /api/stats?window=24h HTTP/1.1\r\nHost: localhost\r\n\r\n")
            reader_head.feed_eof()
            writer_head = _AsyncDummyWriter()
            await self.server.handle(reader_head, writer_head)
            head_status, head_hdrs, head_body = writer_head.parse()
            return status, hdrs, body, head_status, head_hdrs, head_body

        self.server._stats_cache.clear()
        status, hdrs, body, head_status, head_hdrs, head_body = asyncio.run(_run())

        self.assertEqual(status, "HTTP/1.1 200 OK")
        self.assertEqual(hdrs.get("x-robots-tag"), "noindex, nofollow")
        self.assertIn("application/json", hdrs.get("content-type", ""))
        text = body.decode("utf-8")
        data = json.loads(text)
        self.assertEqual(data["window"], "all")
        self.assertEqual(data["log_files"], 3)
        self.assertEqual(data["health"]["status"], "ok")
        self.assertIn("live", data)
        self.assertIn("play", data)
        for ip in ("1.1.1.1", "2.2.2.2", "3.3.3.3", "4.4.4.4"):
            self.assertNotIn(ip, text)

        self.assertEqual(head_status, "HTTP/1.1 200 OK")
        self.assertEqual(head_hdrs.get("x-robots-tag"), "noindex, nofollow")
        self.assertEqual(head_body, b"")


class PlaylogAppendOnlyTests(unittest.TestCase):
    """playlog must append; existing session history must survive open_log."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.path = Path(self._tmpdir.name) / "sessions.jsonl"
        # Seed history as if from a previous process
        seed = [
            {"e": "boot", "ts": 1000.0},
            {"e": "join", "ts": 1001.0, "sid": "old-1", "u": "abcdefghijkl", "house": "AAAAA", "pub": 0, "char": "X", "n": 1},
            {"e": "leave", "ts": 1061.0, "sid": "old-1", "dur": 60.0, "trp": 10, "slaps": 2, "n": 0},
        ]
        with self.path.open("wt", encoding="utf-8") as fh:
            for ev in seed:
                fh.write(json.dumps(ev) + "\n")
        self.seed_bytes = self.path.read_bytes()
        self.seed_sha = hashlib.sha256(self.seed_bytes).hexdigest()

        import playlog
        self.playlog = playlog
        # Reset module globals for an isolated run
        playlog._fh = None
        playlog.SESSIONS = []
        playlog.ACTIVE = {}
        playlog.storage = "off"
        playlog.path = None
        os.environ["SESSION_LOG"] = str(self.path)
        self.addCleanup(os.environ.pop, "SESSION_LOG", None)
        self.addCleanup(self._close)

    def _close(self) -> None:
        pl = self.playlog
        if pl._fh is not None:
            try:
                pl._fh.close()
            except Exception:
                pass
        pl._fh = None

    def test_open_log_preserves_existing_bytes_as_prefix(self) -> None:
        self.playlog.open_log()
        data = self.path.read_bytes()
        self.assertTrue(
            data.startswith(self.seed_bytes),
            "open_log must keep prior history and only append",
        )
        self.assertGreater(len(data), len(self.seed_bytes))
        # Loaded sessions include the historical one
        self.assertTrue(any(s.get("sid") == "old-1" for s in self.playlog.SESSIONS))

    def test_stats_does_not_rewrite_file(self) -> None:
        self.playlog.open_log()
        before = _fingerprint(self.path)
        _ = self.playlog.stats(None)
        after = _fingerprint(self.path)
        self.assertEqual(before["sha256"], after["sha256"])
        self.assertEqual(before["size"], after["size"])


class DeployScriptSafetyTests(unittest.TestCase):
    """Deploy must never target visitor or play-history paths."""

    FORBIDDEN = [
        r"/var/log/caddy",
        r"access\.log",
        r"sessions\.jsonl",
        r"\.bigtoss",
        r"truncate",
        r">\s*/var/log",
        r"logrotate",
    ]

    def test_deploy_script_does_not_touch_stats_paths(self) -> None:
        script = (DEPLOY / "bigtoss-deploy.sh").read_text(encoding="utf-8")
        # Comments may mention protected paths as warnings — strip full-line comments
        code_lines = []
        for line in script.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            code_lines.append(line)
        code = "\n".join(code_lines)
        for pat in self.FORBIDDEN:
            self.assertIsNone(
                re.search(pat, code),
                f"deploy script must not reference destructive/stats path pattern: {pat}",
            )
        # rm is only allowed for Python bytecode under the app checkout
        for line in code_lines:
            if re.search(r"\brm\b", line):
                self.assertIn("__pycache__", line)
                self.assertIn("$APP", line)
        self.assertNotRegex(code, r"\breset\s+--hard\b")
        self.assertIn("systemctl restart bigtoss", code)
        self.assertIn("checkout --no-overwrite-ignore --detach", code)
        self.assertLess(code.index('systemctl start "bigtoss-prepare@'), code.index("\nsudo systemctl restart bigtoss\n"))

    def test_dev_deploy_is_separate_and_refuses_a_non_dev_instance(self) -> None:
        workflow = (ROOT / ".github/workflows/deploy-dev.yml").read_text(encoding="utf-8")
        self.assertIn("branches: [dev]", workflow)
        self.assertIn("if: github.ref == 'refs/heads/dev'", workflow)
        self.assertIn("name: development", workflow)
        self.assertIn("StrictHostKeyChecking=yes", workflow)
        self.assertNotIn("secrets.SSH_PRIVATE_KEY", workflow)
        self.assertNotIn("/usr/local/bin/bigtoss-deploy", workflow)
        with mock.patch.object(dev_release, "command", return_value="bigtoss\n") as calls:
            with self.assertRaisesRegex(ValueError, "display name"):
                dev_release.deploy(io.BytesIO())
            self.assertEqual(calls.call_count, 1)

    def test_dev_payload_rejects_bad_hash_wrong_commit_and_links(self) -> None:
        sha = "a" * 40
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "release.tar"
            with self.assertRaisesRegex(ValueError, "checksum"):
                dev_release.receive(io.BytesIO(f"{sha} {'b' * 64}\n".encode() + b"bad"), archive)
            with tarfile.open(root / "tree.tar", "w", format=tarfile.PAX_FORMAT,
                              pax_headers={"comment": sha}) as tree:
                link = tarfile.TarInfo("link")
                link.type = tarfile.SYMTYPE
                link.linkname = "/outside-release"
                tree.addfile(link)
            with self.assertRaisesRegex(ValueError, "commit does not match"):
                dev_release.unpack(root / "tree.tar", root, "c" * 40)
            with self.assertRaisesRegex(ValueError, "unsupported archive entry"):
                dev_release.unpack(root / "tree.tar", root, sha)
            self.assertFalse((root / "link").is_symlink())

    def test_dev_failed_smoke_restores_the_config_and_preserves_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dropin = root / "99-dev-release.conf"
            dropin.write_bytes(b"old config\n")
            history = root / "hindi-history"
            history.write_bytes(b"old observations\n")
            before = _fingerprint(history)
            previous = root / "previous"
            (previous / "public").mkdir(parents=True)
            (previous / "public/hindi.html").touch()
            with mock.patch.object(dev_release, "DROPIN", dropin), \
                    mock.patch.object(dev_release, "command") as commands, \
                    mock.patch.object(dev_release, "require_http", side_effect=[RuntimeError("smoke failed"), None]):
                with self.assertRaisesRegex(RuntimeError, "smoke failed"):
                    dev_release.activate(root / "new", previous, "a" * 40)
            self.assertEqual(dropin.read_bytes(), b"old config\n")
            self.assertEqual(before, _fingerprint(history))
            self.assertEqual([call.args[1] for call in commands.call_args_list],
                             ["daemon-reload", "restart", "stop", "daemon-reload", "start"])


class LoggingRetentionConfigTests(unittest.TestCase):
    """Production logging configs must keep long history (never purge-early)."""

    MIN_ROLL_KEEP = 2000
    MIN_ROLL_KEEP_HOURS = 876000  # ~100 years

    def test_caddyfile_retention_floor(self) -> None:
        text = (DEPLOY / "Caddyfile.production").read_text(encoding="utf-8")
        keeps = [int(x) for x in re.findall(r"roll_keep\s+(\d+)", text)]
        hours = [int(x) for x in re.findall(r"roll_keep_for\s+(\d+)h", text)]
        self.assertTrue(keeps, "Caddyfile must set roll_keep")
        self.assertTrue(hours, "Caddyfile must set roll_keep_for")
        self.assertTrue(all(k >= self.MIN_ROLL_KEEP for k in keeps), keeps)
        self.assertTrue(all(h >= self.MIN_ROLL_KEEP_HOURS for h in hours), hours)
        self.assertNotRegex(text, r"\bmaxage\b")

    def test_caddyfile_redirs_are_permanent_and_keep_logging(self) -> None:
        text = (DEPLOY / "Caddyfile.production").read_text(encoding="utf-8")
        code_lines = [
            line.strip()
            for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        redirs = [line for line in code_lines if re.match(r"^redir\b", line)]
        self.assertGreaterEqual(len(redirs), 2, "Caddyfile must redirect alternate hostnames/IP")
        for redir in redirs:
            self.assertRegex(
                redir,
                r"^redir\s+https://biggtoss\.com\{uri\}\s+permanent$",
                f"Caddyfile redir must use permanent 301 redirect: {redir}",
            )
        # Ensure canonical + redirect site blocks all retain access log config without destructive options
        log_outputs = re.findall(r"output\s+file\s+/var/log/caddy/access\.log", text)
        self.assertEqual(len(log_outputs), 3, "Every Caddyfile site block must log to /var/log/caddy/access.log")
        keeps = [int(x) for x in re.findall(r"roll_keep\s+(\d+)", text)]
        hours = [int(x) for x in re.findall(r"roll_keep_for\s+(\d+)h", text)]
        self.assertEqual(len(keeps), 3)
        self.assertEqual(len(hours), 3)
        self.assertTrue(all(k >= self.MIN_ROLL_KEEP for k in keeps), keeps)
        self.assertTrue(all(h >= self.MIN_ROLL_KEEP_HOURS for h in hours), hours)
        self.assertNotRegex(text, r"\bmaxage\b")

    def test_logrotate_never_deletes_by_age(self) -> None:
        text = (DEPLOY / "logrotate.caddy-bigtoss").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"\bmaxage\b")
        self.assertNotRegex(text, r"\bcopytruncate\b")
        self.assertNotRegex(text, r"\bshred\b")
        # A rotate block renames the live file out from under Caddy, which
        # drops new traffic out of the stats charts. Caddy keeps the archives.
        self.assertIsNone(
            re.search(r"^\s*/var/log/caddy/access\.log\s*\{", text, re.M),
            "logrotate must not rename the live Caddy access log",
        )


class RepoSourceSafetyTests(unittest.TestCase):
    """Scan tracked source for commands that would wipe production stats data."""

    # Paths / files that hold historical visitor or play data
    PROTECTED = (
        r"/var/log/caddy",
        r"access\.log",
        r"sessions\.jsonl",
        r"~/\.bigtoss",
        r"\$HOME/\.bigtoss",
    )

    DANGEROUS_NEAR_PROTECTED = (
        r"\brm\s+(-[a-zA-Z]*f[a-zA-Z]*\s+)?",
        r"\btruncate\b",
        r">\s*/var/log/caddy",
        r"unlink\s*\(",
        r"os\.remove\s*\(",
        r"Path\(.*\)\.unlink",
        r"shutil\.rmtree\s*\(",
        r"open\([^)]*[\"']w[\"']",  # write-truncate mode near protected names checked separately
    )

    SKIP_DIRS = {".git", ".cursor", "__pycache__", "node_modules"}

    def test_no_destructive_ops_on_protected_paths_in_source(self) -> None:
        offenders = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in self.SKIP_DIRS]
            for name in filenames:
                if not name.endswith((".py", ".sh", ".yml", ".yaml", ".mdc", ".md", ".txt")):
                    continue
                path = Path(dirpath) / name
                # Allow this test file and the preserve-stats rule to mention bad patterns
                if path.name in {"test_stats_data_safety.py", "preserve-stats-data.mdc"}:
                    continue
                if "deploy/bigtoss-deploy.sh" in str(path).replace("\\", "/"):
                    # covered by DeployScriptSafetyTests
                    continue
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for line_no, line in enumerate(text.splitlines(), 1):
                    stripped = line.strip()
                    if stripped.startswith("#") or stripped.startswith("//"):
                        continue
                    if not any(re.search(p, line) for p in self.PROTECTED):
                        continue
                    # Mentions a protected path — ensure the same line isn't destructive
                    for dang in self.DANGEROUS_NEAR_PROTECTED:
                        if re.search(dang, line):
                            offenders.append(f"{path.relative_to(ROOT)}:{line_no}: {line.strip()}")
                    # Explicit truncate-open of session/access logs
                    if re.search(r"open\([^)]*(access\.log|sessions\.jsonl)[^)]*[\"']w", line):
                        offenders.append(f"{path.relative_to(ROOT)}:{line_no}: {line.strip()}")

        self.assertEqual(offenders, [], "destructive ops on stats paths:\n" + "\n".join(offenders))

    def test_playlog_opens_append_only(self) -> None:
        src = (ROOT / "playlog.py").read_text(encoding="utf-8")
        self.assertRegex(src, r"\bos\.O_WRONLY\s*\|\s*os\.O_APPEND\b")
        self.assertRegex(src, r'os\.fdopen\([^,\n]+\([^,\n]+,\s*flags\),\s*"ab"')
        self.assertNotRegex(src, r"\bos\.(?:O_TRUNC|truncate|ftruncate)\b")
        self.assertNotRegex(src, r'open\(\s*p\s*,\s*"w')
        self.assertNotRegex(src, r'open\(\s*p\s*,\s*"wt"')
        self.assertNotRegex(src, r"os\.remove\s*\(")
        self.assertNotRegex(src, r"unlink\s*\(")


class CursorRulePresentTests(unittest.TestCase):
    def test_preserve_stats_rule_exists(self) -> None:
        rule = ROOT / ".cursor" / "rules" / "preserve-stats-data.mdc"
        self.assertTrue(rule.is_file())
        text = rule.read_text(encoding="utf-8")
        self.assertIn("alwaysApply: true", text)
        self.assertIn("/var/log/caddy", text)


if __name__ == "__main__":
    unittest.main()
