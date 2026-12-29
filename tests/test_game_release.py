import gzip
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
import urllib.request

import backup_logs
import playlog
import release_state
import stats_store


ROOT = Path(__file__).resolve().parents[1]


def observation(ts, uri, ip="192.0.2.1"):
    return json.dumps({"ts": ts, "status": 200, "request": {"uri": uri, "method": "GET", "client_ip": ip}}) + "\n"


class PrepareReleaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.state = root / "state"
        self.state.mkdir()
        logdir = root / "caddy"
        logdir.mkdir()
        self.access = logdir / "access.log"
        self.access.write_text(observation(time.time() - 10, "/"))
        self.archive = logdir / "access-2026-11-27T23-30-00.000.log.gz"
        with gzip.open(self.archive, "wt", encoding="utf-8") as fh:
            fh.write(observation(time.time() - 3600, "/"))
        self.hindi = self.state / "sessions.jsonl"
        self.marathi = self.state / "marathi_sessions.jsonl"
        self.hindi.write_text(json.dumps({"e": "boot", "ts": time.time() - 30, "v": 1}) + "\n")
        self.index = self.state / "stats-games-v2.db"
        self.legacy = self.state / "stats.db"
        old = stats_store.StatsStore(str(self.access), db_path=str(self.legacy))
        old.refresh()
        old.close()
        self.env = {**os.environ, "ACCESS_LOG": str(self.access), "BIGTOSS_STATE_DIR": str(self.state),
                    "SESSION_LOG": str(self.hindi), "MARATHI_SESSION_LOG": str(self.marathi),
                    "STATS_DB": str(self.legacy), "GAME_STATS_DB": str(self.index),
                    "HOME": str(root), "BIGTOSS_LIVE_REPO": str(root / "previous"),
                    "PYTHONDONTWRITEBYTECODE": "1"}

    def prepare(self):
        return subprocess.run([sys.executable, "server.py", "--prepare-release"], cwd=ROOT, env=self.env,
                              text=True, capture_output=True, timeout=30)

    def test_prepares_once_without_changing_original_bytes(self):
        protected = (self.access, self.archive, self.hindi, self.legacy)
        before = {p: hashlib.sha256(p.read_bytes()).digest() for p in protected}
        for _ in range(2):
            run = self.prepare()
            self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(before, {p: hashlib.sha256(p.read_bytes()).digest() for p in protected})
        self.assertFalse((self.state / "game-launches.json").exists(), "preflight is not game launch")
        self.assertFalse(self.marathi.exists(), "preflight does not create or append to session files")
        [snapshot] = backup_logs.snapshots(self.state / "backups")
        self.assertFalse(backup_logs.verify(self.state / "backups" / snapshot["name"]))
        self.assertEqual({Path(item["from"]) for item in snapshot["files"]}, set(protected) - {self.legacy})
        with mock.patch.dict(os.environ, self.env):
            launches = release_state.register_launches(self.state)
            self.assertEqual(launches, release_state.register_launches(self.state, time.time() + 200))
        store = stats_store.GameStatsStore(str(self.access), str(self.index), launch_times=launches)
        try:
            self.assertEqual(store.collect(game_id="hindi")["pages"], 2)
            self.assertEqual(store.collect(game_id="marathi")["pages"], 0)
        finally:
            store.close()

    def test_preflight_halts_if_original_of_indexed_archive_is_missing(self):
        self.archive.rename(self.archive.with_name("not-a-caddy-archive.gz"))
        old_bytes = self.legacy.read_bytes()
        run = self.prepare()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("missing raw files", run.stderr)
        self.assertEqual(self.legacy.read_bytes(), old_bytes)
        self.assertFalse(self.index.exists())

    def test_preflight_finds_indexed_archive_after_compression(self):
        plain = self.access.with_name("access.log.1")
        raw = observation(time.time() - 7200, "/").encode("utf-8")
        plain.write_bytes(raw)
        old = stats_store.StatsStore(str(self.access), db_path=str(self.legacy))
        try:
            old.refresh()
        finally:
            old.close()
        compressed = plain.with_suffix(".1.gz")
        with gzip.open(compressed, "wb") as fh:
            fh.write(raw)
        plain.unlink()
        old_bytes = self.legacy.read_bytes()
        run = self.prepare()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.legacy.read_bytes(), old_bytes)

    def test_preflight_halts_if_same_name_contains_different_history(self):
        self.access.write_text(observation(time.time() - 10, "/", "192.0.2.2"))
        preserved = self.legacy.read_bytes()
        run = self.prepare()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("legacy indexed observation(s) not found", run.stderr)
        self.assertEqual(self.legacy.read_bytes(), preserved)

    def test_preflight_checks_old_traffic_class_even_at_same_time_and_address(self):
        row = json.loads(self.access.read_text())
        self.access.write_text(observation(row["ts"], "/unrelated"))
        run = self.prepare()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("legacy indexed observation(s) not found", run.stderr)

    def test_preflight_checks_marathi_fallback_index(self):
        fallback = Path(self.env["HOME"]) / ".bigtoss" / "marathi_stats.db"
        fallback.parent.mkdir()
        historical = self.access.parent / "access-older.log.gz"
        with gzip.open(historical, "wt", encoding="utf-8") as fh:
            fh.write(observation(time.time() - 172800, "/marathi"))
        old = stats_store.StatsStore(str(self.access), db_path=str(fallback),
                                     page_uris=("/marathi", "/marathi/"), ws_prefix="/marathi-ws")
        old.refresh()
        old.close()
        historical.rename(historical.with_name("preserved-outside-discovery.gz"))
        run = self.prepare()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("marathi_stats.db contains observations from missing raw files", run.stderr)

    def _read_only_home_index(self):
        folder = Path(self.env["HOME"]) / ".bigtoss"
        folder.mkdir()
        legacy = folder / "stats.db"
        old = stats_store.StatsStore(str(self.access), db_path=str(legacy))
        old.refresh()
        old.close()
        self.addCleanup(folder.chmod, 0o755)
        return folder, legacy

    def test_preflight_reads_checkpointed_index_in_read_only_folder(self):
        folder, legacy = self._read_only_home_index()
        self.assertFalse(legacy.with_name("stats.db-wal").exists())
        folder.chmod(0o555)
        before = legacy.read_bytes()
        run = self.prepare()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(legacy.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["stats.db"])

    def test_preflight_blocks_pending_wal_it_cannot_read(self):
        if os.geteuid() == 0:
            self.skipTest("a read-only folder does not restrict root")
        folder, legacy = self._read_only_home_index()
        writer = sqlite3.connect(legacy)
        self.addCleanup(writer.close)
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE pending(n)")
        writer.execute("INSERT INTO pending VALUES (1)")
        writer.commit()
        folder.chmod(0o555)
        run = self.prepare()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("uncheckpointed changes", run.stderr)
        self.assertFalse(self.index.exists())

    def test_partial_marathi_base_blocks_before_certification(self):
        raw = b'{"e":"boot","ts":1796120000,"v":1}'
        self.marathi.write_bytes(raw)
        run = self.prepare()
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(self.marathi.read_bytes(), raw)
        self.assertFalse((self.state / f"prepared-schema-v{playlog.SCHEMA_VERSION}.json").exists())

    def test_existing_certificate_cannot_hide_a_new_partial_tail(self):
        run = self.prepare()
        self.assertEqual(run.returncode, 0, run.stderr)
        raw = b'{"e":"boot","ts":1796120000,"v":1}'
        with self.hindi.open("ab") as fh:
            fh.write(raw)
        run = self.prepare()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("incomplete", run.stderr)
        self.assertTrue(self.hindi.read_bytes().endswith(raw))

    def test_existing_certificate_cannot_hide_a_missing_play_log(self):
        run = self.prepare()
        self.assertEqual(run.returncode, 0, run.stderr)
        preserved = self.hindi.with_name("preserved-hindi-copy")
        self.hindi.rename(preserved)
        run = self.prepare()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("sessions.jsonl", run.stderr)
        self.assertFalse(self.hindi.exists(), "preparation must not replace missing history with a blank writer")
        self.assertTrue(preserved.exists())

    def test_checksum_valid_but_corrupt_snapshot_is_not_reused(self):
        healthy = self.archive.read_bytes()
        self.archive.write_bytes(healthy[:-4])
        with mock.patch.dict(os.environ, self.env):
            root, paths, _ = release_state.managed_paths(self.state)
        bad = backup_logs.take(root / "backups", [("play-hindi", [str(self.hindi)]),
                                                 ("access", [str(self.access), str(self.archive)])],
                               label="bad-but-checksummed", schema=playlog.SCHEMA_VERSION,
                               key=release_state.backup_key(paths, str(self.access)))
        self.archive.write_bytes(healthy)
        run = self.prepare()
        self.assertEqual(run.returncode, 0, run.stderr)
        selected = release_state.prepared_snapshot(root, paths, str(self.access), playlog.SCHEMA_VERSION)
        self.assertNotEqual(selected["name"], bad["name"])
        self.assertTrue((root / "backups" / bad["name"]).is_dir())
        self.assertFalse(backup_logs.verify(root / "backups" / selected["name"]))

    def test_preflight_blocks_incomplete_archive(self):
        (self.access.parent / "access.log.1").write_bytes(b'{"ts":')
        run = self.prepare()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("traffic replay incomplete", run.stderr)

    def test_preflight_does_not_open_an_aliased_writer(self):
        os.link(self.hindi, self.marathi)
        before = self.hindi.read_bytes()
        run = self.prepare()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("aliased file", run.stderr)
        self.assertEqual(self.hindi.read_bytes(), before)

    def test_root_serving_history_survives_retry_and_rollback(self):
        start = time.time() - 500
        with mock.patch.dict(os.environ, self.env):
            release_state.register_launches(self.state, start)
        release_state.record_serving(self.state, "portal", start)
        original = (self.state / "game-serving.jsonl").read_bytes()
        release_state.record_serving(self.state, "portal", start + 5)
        self.assertEqual((self.state / "game-serving.jsonl").read_bytes(), original)
        release_state.record_serving(self.state, "hindi", start + 60)
        release_state.record_serving(self.state, "portal", start + 300)
        self.assertEqual(release_state.portal_periods(self.state), ((start, start + 60), (start + 300, None)))

    def test_prepared_service_starts_and_identifies_both_websocket_routes(self):
        run = self.prepare()
        self.assertEqual(run.returncode, 0, run.stderr)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        env = {**self.env, "HOST": "127.0.0.1", "PORT": str(port)}
        app = subprocess.Popen([sys.executable, "-u", "server.py"], cwd=ROOT, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            url = f"http://127.0.0.1:{port}/readyz"
            readiness = None
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and app.poll() is None:
                try:
                    with urllib.request.urlopen(url, timeout=1) as response:
                        readiness = json.load(response)
                    break
                except OSError:
                    time.sleep(0.05)
            self.assertEqual(readiness, {"ready": True,
                                         "games": {"hindi": True, "marathi": True, "kannada": True, "telugu": True},
                                         "traffic_index": True})
            for path, game, name in (("/ws", "hindi", "Bigg Toss Hindi"),
                                     ("/marathi-ws", "marathi", "Bigg Toss Marathi"),
                                     ("/kannada-ws", "kannada", "Bigg Toss Kannada"),
                                     ("/telugu-ws", "telugu", "Bigg Toss Telugu")):
                with socket.create_connection(("127.0.0.1", port), timeout=1) as client:
                    client.sendall((f"GET {path} HTTP/1.1\r\nHost: localhost\r\n"
                                    "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                                    "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                                    "Sec-WebSocket-Version: 13\r\n\r\n").encode())
                    response = b""
                    while b"\r\n\r\n" not in response:
                        chunk = client.recv(4096)
                        if not chunk:
                            break
                        response += chunk
                    self.assertIn(b"101 Switching Protocols", response)
                    self.assertIn(f"X-Bigtoss-Game-Id: {game}".encode(), response)
                    self.assertIn(f"X-Bigtoss-Game-Name: {name}".encode(), response)
            self.assertEqual(json.loads(self.marathi.read_text().splitlines()[0])["game_id"], "marathi")
            self.assertEqual(json.loads(self.hindi.read_text().splitlines()[-1])["game_id"], "hindi")
        finally:
            app.terminate()
            app.communicate(timeout=10)


if __name__ == "__main__":
    unittest.main()
