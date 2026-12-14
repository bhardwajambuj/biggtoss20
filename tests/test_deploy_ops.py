"""Tests for production systemd units, verified backup script, and migration script."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import backup_logs
import playlog
import release_state
import server
import stats_store
from deploy.check_marathi_history import unadopted_history
from deploy.smoke_websockets import smoke as smoke_websockets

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
            "BIGTOSS_STATE_DIR=/var/lib/bigtoss",
            "SESSION_LOG=/var/lib/bigtoss/sessions.jsonl",
            "MARATHI_SESSION_LOG=/var/lib/bigtoss/marathi_sessions.jsonl",
            "STATS_DB=/var/lib/bigtoss/stats.db",
            "GAME_STATS_DB=/var/lib/bigtoss/stats-games-v2.db",
            "ACCESS_LOG=/var/log/caddy/access.log",
        ):
            self.assertIn(expected, envs)

        self.assertEqual(_unit_values(u, "Install", "WantedBy"), ["multi-user.target"])

    def test_prepare_is_a_separate_oneshot_with_game_environment(self) -> None:
        game = _parse_systemd_unit(DEPLOY / "bigtoss.service")
        prepare = _parse_systemd_unit(DEPLOY / "bigtoss-prepare@.service")
        for key in ("User", "Group", "SupplementaryGroups", "StateDirectory", "StateDirectoryMode",
                    "Environment", "EnvironmentFile", "LimitNOFILE", "NoNewPrivileges", "PrivateTmp"):
            self.assertEqual(_unit_values(prepare, "Service", key), _unit_values(game, "Service", key))
        self.assertEqual(_unit_values(prepare, "Service", "Type"), ["oneshot"])
        self.assertEqual(_unit_values(prepare, "Service", "WorkingDirectory"), ["/opt/bigtoss-releases/%i"])
        self.assertEqual(_unit_values(prepare, "Service", "ExecStart"), [
            "/usr/bin/python3 -m deploy.check_marathi_history",
            "/usr/bin/python3 /opt/bigtoss-releases/%i/server.py --prepare-release",
        ])
        self.assertEqual(_unit_values(game, "Service", "ExecStartPre"), [])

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
        self.assertIn("MARATHI_SESSION_LOG=/var/lib/bigtoss/marathi_sessions.jsonl",
                      _unit_values(svc, "Service", "Environment"))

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


class DeploySequenceTests(unittest.TestCase):
    """Run the actual entry point with host commands replaced by local fixtures."""

    TARGET = "a" * 40
    CURRENT = "b" * 40
    HOST_FIXTURE = r"""
        sudo() {
            printf 'sudo %s\n' "$*" >> "$TRACE"
            if [ "$1" = -u ]; then
                case "$3" in
                    env)
                        if [ "$FAIL_MARKER" != 0 ]; then return 1; fi
                        if [ -n "$MARKER_STATE" ]; then
                            BIGTOSS_STATE_DIR="$MARKER_STATE" "$PYTHON" "$FIXTURE_SERVER" --mark-hindi-root
                            return "$?"
                        fi
                        return 0 ;;
                    /usr/bin/python3)
                        if [ "$FAIL" = websocket ]; then return 1; fi
                        return 0 ;;
                esac
                shift 5  # -u bigtoss git -C /opt/bigtoss
                case "$*" in
                    'rev-parse refs/remotes/origin/main') printf '%s\n' "$TARGET" ;;
                    'rev-parse HEAD') printf '%s\n' "$CURRENT" ;;
                    'cat-file -e '*)
                        if [ "$LEGACY_ROOT" != 0 ]; then return 1; fi
                        return 0 ;;
                esac
                return 0
            fi
            case "$1" in
                mktemp) printf '/opt/bigtoss-releases/%s.Fixture\n' "$TARGET" ;;
                tar) while IFS= read -r line; do :; done ;;
                systemctl) if [ "$2" = start ] && [ "$FAIL" = prepare ]; then return 1; fi ;;
            esac
        }
        systemctl() {
            case "$2" in
                --property=FragmentPath) printf '/etc/systemd/system/bigtoss.service\n' ;;
                --property=DropInPaths) : ;;
                *) return 2 ;;
            esac
        }
        curl() {
            printf 'curl %s\n' "${@: -1}" >> "$TRACE"
            case "${@: -1}" in
                */marathi) if [ "$FAIL" = marathi ]; then printf 503; else printf 200; fi ;;
                *) printf 200 ;;
            esac
        }
        flock() { :; }
        sleep() { :; }
        script="$1"
        shift
        source "$script" "$@"
    """

    def run_deploy(self, failure="", requested=None, legacy_root=False, fail_marker=False, marker_state=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            trace = path / "trace"
            run = subprocess.run(
                ["bash", "-c", self.HOST_FIXTURE, "deploy-fixture", str(DEPLOY / "bigtoss-deploy.sh"),
                 requested or self.TARGET],
                env={**os.environ, "TRACE": str(trace), "TARGET": self.TARGET,
                     "CURRENT": self.CURRENT, "FAIL": failure,
                     "LEGACY_ROOT": str(int(legacy_root)), "FAIL_MARKER": str(int(fail_marker)),
                     "MARKER_STATE": str(marker_state or ""), "PYTHON": sys.executable,
                     "FIXTURE_SERVER": str(ROOT / "server.py"),
                     "BIGTOSS_DEPLOY_LOCK": str(path / "lock")},
                capture_output=True, text=True, check=False,
            )
            return run, trace.read_text(encoding="utf-8").splitlines()

    def test_prepare_precedes_cutover_and_all_four_probes_precede_backup_enable(self):
        run, trace = self.run_deploy()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        prepare = trace.index(f"sudo systemctl start bigtoss-prepare@{self.TARGET}.Fixture.service")
        checkout = trace.index(f"sudo -u bigtoss git -C /opt/bigtoss checkout --no-overwrite-ignore --detach {self.TARGET}")
        restart = trace.index("sudo systemctl restart bigtoss")
        enable = trace.index("sudo systemctl enable --now bigtoss-backup.timer")
        self.assertLess(prepare, checkout)
        self.assertLess(checkout, restart)
        self.assertEqual(trace[restart + 1:restart + 5],
                         [f"curl http://127.0.0.1:8020{p}" for p in ("/healthz", "/readyz", "/hindi", "/marathi")])
        self.assertTrue(trace[restart + 5].endswith("/deploy/smoke_websockets.py"), trace)
        self.assertGreater(enable, restart + 5)

    def test_failed_preflight_leaves_the_live_checkout_and_unit_untouched(self):
        run, trace = self.run_deploy("prepare")
        self.assertNotEqual(run.returncode, 0)
        self.assertTrue(any("systemctl start bigtoss-prepare@" in line for line in trace))
        self.assertFalse(any(" checkout " in line or "systemctl restart" in line for line in trace), trace)
        self.assertFalse(any("/deploy/bigtoss.service " in line for line in trace), trace)

    def test_marathi_probe_failure_restores_and_restarts_previous_release(self):
        run, trace = self.run_deploy("marathi")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("Previous release restored", run.stderr)
        self.assertIn(f"sudo -u bigtoss git -C /opt/bigtoss checkout --no-overwrite-ignore --detach {self.CURRENT}", trace)
        self.assertIn(f"sudo install -m 0644 /opt/bigtoss-releases/{self.TARGET}.Fixture/previous-bigtoss.service "
                      "/etc/systemd/system/bigtoss.service", trace)
        self.assertEqual(trace.count("sudo systemctl restart bigtoss"), 2)
        self.assertFalse(any("enable --now" in line for line in trace))
        self.assertFalse(any("--mark-hindi-root" in line for line in trace))

    def test_legacy_marker_precedes_rollback_restart_even_on_marker_failure(self):
        for fail_marker in (False, True):
            with self.subTest(fail_marker=fail_marker):
                run, trace = self.run_deploy("websocket", legacy_root=True, fail_marker=fail_marker)
                self.assertNotEqual(run.returncode, 0)
                smoke = next(i for i, line in enumerate(trace) if line.endswith("/deploy/smoke_websockets.py"))
                marker = next(i for i, line in enumerate(trace) if line.endswith("/server.py --mark-hindi-root"))
                self.assertIn("sudo -u bigtoss env BIGTOSS_STATE_DIR=/var/lib/bigtoss", trace[marker])
                self.assertLess(smoke, marker)
                self.assertEqual(trace[marker + 1], "sudo systemctl restart bigtoss")
                self.assertEqual(trace[marker + 2], "curl http://127.0.0.1:8020/healthz")
                self.assertIn("Previous release restored", run.stderr)
                self.assertEqual("reconcile root traffic attribution" in run.stderr, fail_marker)

    def test_rollback_marker_appends_real_metadata_in_fixture_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            release_state.record_serving(state, "portal", started_at=1765100000)
            history = state / "game-serving.jsonl"
            original = history.read_bytes()
            run, trace = self.run_deploy("websocket", legacy_root=True, marker_state=state)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("Previous release restored", run.stderr)
            self.assertNotIn("reconcile root traffic attribution", run.stderr)
            self.assertTrue(history.read_bytes().startswith(original))
            transitions = [json.loads(line) for line in history.read_bytes().splitlines()]
            self.assertEqual([row["root"] for row in transitions], ["portal", "hindi"])
            self.assertEqual(trace.count("sudo systemctl restart bigtoss"), 2)

    def test_stale_workflow_commit_is_rejected_before_staging(self):
        run, trace = self.run_deploy(requested="c" * 40)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("not the current origin/main tip", run.stderr)
        self.assertFalse(any("mktemp" in line for line in trace))

    def test_workflow_bootstraps_the_tested_entrypoint_with_main_only_deploy(self):
        workflow = (ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")
        self.assertIn("permissions:\n  contents: read", workflow)
        self.assertIn("if: github.ref == 'refs/heads/main'", workflow)
        self.assertIn("needs: test", workflow)
        self.assertNotIn("environment: production", workflow)
        self.assertIn('show "$DEPLOY_SHA:deploy/bigtoss-deploy.sh"', workflow)
        self.assertIn('bash "$entrypoint" "$DEPLOY_SHA"', workflow)
        self.assertNotIn("/usr/local/bin/bigtoss-deploy", workflow)


class WebSocketSmokeTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_upgrades_verify_the_edition_without_a_join(self):
        listener = await asyncio.start_server(server.handle, "127.0.0.1", 0)
        async with listener:
            port = listener.sockets[0].getsockname()[1]
            loop = asyncio.get_running_loop()
            with mock.patch.object(server, "_game_ready", return_value=True):
                await loop.run_in_executor(None, smoke_websockets, "127.0.0.1", port)
                with mock.patch.object(server, "_game_headers",
                                       return_value="X-Bigtoss-Game-Id: hindi\r\n"):
                    with self.assertRaisesRegex(ValueError, "marathi-ws.*got HTTP 101 and game 'hindi'"):
                        await loop.run_in_executor(None, smoke_websockets, "127.0.0.1", port)


class BackupScriptExecutionTests(unittest.TestCase):
    """End-to-end execution of deploy/bigtoss-backup.sh in an isolated temp dir."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = Path(self._tmpdir.name)
        self.log_dir = self.tmp / "caddy"
        self.state_dir = self.tmp / "state"
        self.backup_dest = self.tmp / "backups"
        self.home = self.tmp / "home"
        self.log_dir.mkdir()
        self.state_dir.mkdir()
        self.home.mkdir()

        self.access_log = self.log_dir / "access.log"
        self.rolled_gz = self.log_dir / "access-2026-12-07T14-50-31.850-size.log.gz"
        self.session_log = self.state_dir / "sessions.jsonl"
        self.marathi_session_log = self.state_dir / "marathi_sessions.jsonl"

        self.access_log.write_text(
            json.dumps({"ts": 1765110000.0, "status": 200, "request": {"uri": "/hindi", "client_ip": "198.51.100.1"}}) + "\n",
            encoding="utf-8",
        )
        rolled_payload = (
            json.dumps({"ts": 1765023600.0, "status": 200, "request": {"uri": "/marathi", "client_ip": "198.51.100.2"}}) + "\n"
        ).encode("utf-8")
        self.rolled_gz.write_bytes(gzip.compress(rolled_payload))
        self.session_log.write_text(
            json.dumps({"e": "boot", "ts": 1765100000.0, "v": 1}) + "\n"
            + json.dumps({"e": "join", "ts": 1765100010.0, "sid": "s1", "u": "abcdefghijkl", "house": "AAAAA", "pub": 1, "char": "X", "n": 1}) + "\n",
            encoding="utf-8",
        )
        self.marathi_session_log.write_text(
            "\n".join(json.dumps({**event, "game_id": "marathi", "game_name": "Bigg Toss Marathi"}) for event in (
                {"e": "boot", "ts": 1765100000.0, "v": 2},
                {"e": "join", "ts": 1765100010.0, "sid": "mr-1", "u": "mnopqrstuvwx",
                 "house": "BBBBB", "pub": 1, "char": "Y", "n": 1},
            )) + "\n",
            encoding="utf-8",
        )

    def _run_backup(self, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env.update({
            "APP_DIR": str(ROOT),
            "HOME": str(self.home),
            "BIGTOSS_STATE_DIR": str(self.state_dir),
            "SESSION_LOG": str(self.session_log),
            "MARATHI_SESSION_LOG": str(self.marathi_session_log),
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
        sources = (self.access_log, self.rolled_gz, self.session_log, self.marathi_session_log)
        before = {p.name: _fingerprint(p) for p in sources}

        proc = self._run_backup()
        self.assertEqual(proc.returncode, 0, f"backup script failed:\nstdout={proc.stdout}\nstderr={proc.stderr}")

        # Source files must be byte-identical with unchanged mtime
        after = {p.name: _fingerprint(p) for p in sources}
        self.assertEqual(before, after, "backup script must not modify source files")

        # A single snapshot contains all four sources and passes manifest verification.
        snaps = backup_logs.snapshots(str(self.backup_dest))
        self.assertEqual(len(snaps), 1)
        snap = snaps[0]
        self.assertEqual(snap["label"], "daily")
        backed_files = {e["file"]: e["sha256"] for e in snap["files"]}
        self.assertEqual(
            backed_files,
            {
                "play/sessions.jsonl": before[self.session_log.name]["sha256"],
                "play-marathi/marathi_sessions.jsonl": before[self.marathi_session_log.name]["sha256"],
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

    def test_fallback_is_preserved_separately_and_can_be_intentionally_excluded(self) -> None:
        fallback = self.home / ".bigtoss" / self.marathi_session_log.name
        fallback.parent.mkdir()
        fallback.write_text('{"e":"boot","ts":1765100100,"v":1}\n', encoding="utf-8")
        run = self._run_backup()
        self.assertEqual(run.returncode, 0, run.stderr)
        snap, = backup_logs.snapshots(self.backup_dest)
        self.assertEqual(sum(e["from"] == str(fallback) for e in snap["files"]), 1)
        self.assertEqual((self.backup_dest / snap["name"] / "play-marathi-home" / fallback.name).read_bytes(),
                         fallback.read_bytes())
        manual_dest = self.tmp / "hindi-only"
        run = subprocess.run(
            [sys.executable, str(ROOT / "backup_logs.py"), "--no-marathi", "--session-log", str(self.session_log),
             "--access-log", str(self.access_log), "--dest", str(manual_dest)],
            env={**os.environ, "HOME": str(self.home), "MARATHI_SESSION_LOG": str(self.marathi_session_log)},
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        snap, = backup_logs.snapshots(manual_dest)
        self.assertEqual({e["file"].split("/")[0] for e in snap["files"]}, {"access", "play"})

    def test_same_second_backups_never_replace_an_existing_snapshot(self) -> None:
        groups = [("access", [str(self.access_log)])]
        with mock.patch.object(backup_logs.time, "time", return_value=1765111000.0):
            first = backup_logs.take(self.backup_dest, groups)
            first_path = self.backup_dest / first["name"] / "access" / self.access_log.name
            fingerprint = _fingerprint(first_path)
            with self.access_log.open("ab") as fh:
                fh.write(b'{"ts":1765110001.0,"status":200,"request":{"uri":"/hindi"}}\n')
            second = backup_logs.take(self.backup_dest, groups)
            third = backup_logs.take(self.backup_dest, groups)
        self.assertEqual(len({first["name"], second["name"], third["name"]}), 3)
        self.assertEqual(_fingerprint(first_path), fingerprint)
        for manifest in (first, second, third):
            self.assertEqual(backup_logs.verify(self.backup_dest / manifest["name"]), [])

    def test_scheduled_snapshot_restores_launch_and_root_serving_history(self) -> None:
        launches = self.state_dir / "game-launches.json"
        serving = self.state_dir / "game-serving.jsonl"
        launches.write_text(json.dumps({"marathi": 1765100000, "portal": 1765100000}), encoding="utf-8")
        serving.write_text('{"ts":1765100000,"root":"portal"}\n'
                           '{"ts":1765100300,"root":"hindi"}\n', encoding="utf-8")
        with self.access_log.open("at", encoding="utf-8") as fh:
            for ts in (1765100010, 1765100310):
                fh.write(json.dumps({"ts": ts, "status": 200,
                                     "request": {"uri": "/", "client_ip": "198.51.100.3"}}) + "\n")
        index = self.state_dir / "stats-games-v2.db"
        index.write_bytes(b"fixture database; not a backup source")
        before = {p: _fingerprint(p) for p in (launches, serving, index)}
        run = self._run_backup()
        self.assertEqual(run.returncode, 0, run.stderr)
        snap, = backup_logs.snapshots(self.backup_dest)
        self.assertEqual({e["file"] for e in snap["files"] if e["file"].startswith("metadata/")},
                         {"metadata/game-launches.json", "metadata/game-serving.jsonl"})
        self.assertNotIn(str(index), {e["from"] for e in snap["files"]})
        snapshot = self.backup_dest / snap["name"]
        self.assertEqual(backup_logs.verify(snapshot), [])
        restored = self.tmp / "restored"
        shutil.copytree(snapshot, restored)
        launch_times = release_state.launch_times(restored / "metadata")
        portal_periods = release_state.portal_periods(restored / "metadata")
        self.assertEqual(launch_times, {"marathi": 1765100000, "portal": 1765100000})
        self.assertEqual(portal_periods, ((1765100000, 1765100300),))
        store = stats_store.GameStatsStore(str(restored / "access" / "access.log"), str(restored / "fresh.db"),
                                           launch_times=launch_times, portal_periods=portal_periods)
        try:
            self.assertEqual(store.collect(game_id="portal", now_ts=1765111000)["pages"], 1)
            self.assertEqual(store.collect(game_id="hindi", now_ts=1765111000)["pages"], 2)
        finally:
            store.close()
        self.assertEqual(before, {p: _fingerprint(p) for p in before})

    def test_backup_copies_the_checked_prefix_when_the_live_log_keeps_growing(self) -> None:
        original = self.access_log.read_bytes()
        copy = backup_logs._copy

        def append_then_copy(source, destination, checked_stat):
            with self.access_log.open("ab") as fh:
                fh.write(b'{"ts":1765110001.0,"status":200,"request":{"uri":"/hindi"}}\n')
            return copy(source, destination, checked_stat)

        with mock.patch.object(backup_logs, "_copy", side_effect=append_then_copy):
            snap = backup_logs.take(self.backup_dest, [("access", [str(self.access_log)])])
        payload = self.backup_dest / snap["name"] / "access" / self.access_log.name
        self.assertEqual(payload.read_bytes(), original)
        self.assertGreater(self.access_log.stat().st_size, len(original))
        self.assertEqual(backup_logs.verify(self.backup_dest / snap["name"]), [])

    def test_serving_history_snapshot_excludes_later_complete_transition(self) -> None:
        serving = self.state_dir / "game-serving.jsonl"
        release_state.record_serving(self.state_dir, "portal", started_at=1765100000)
        original = serving.read_bytes()
        copy = backup_logs._copy

        def append_then_copy(source, destination, checked_stat):
            release_state.record_serving(self.state_dir, "hindi", started_at=1765100300)
            return copy(source, destination, checked_stat)

        flock = mock.patch.object(backup_logs.fcntl, "flock", wraps=backup_logs.fcntl.flock)
        with mock.patch.object(backup_logs, "_copy", side_effect=append_then_copy), flock as locks:
            snap = backup_logs.take(self.backup_dest, [("metadata", [str(serving)])])
        self.assertEqual([call.args[1] for call in locks.call_args_list],
                         [backup_logs.fcntl.LOCK_SH, backup_logs.fcntl.LOCK_EX])
        snapshot = self.backup_dest / snap["name"]
        self.assertEqual((snapshot / "metadata" / serving.name).read_bytes(), original)
        self.assertEqual(release_state.portal_periods(snapshot / "metadata"), ((1765100000, None),))
        self.assertEqual(release_state.portal_periods(self.state_dir), ((1765100000, 1765100300),))
        self.assertEqual(backup_logs.verify(snapshot), [])

    def test_verifier_rejects_malformed_and_escaping_inventory_entries(self) -> None:
        scratch = self.tmp / "untrusted-snapshot"
        scratch.mkdir()
        manifest = scratch / backup_logs.MANIFEST
        escaped = {"file": "../caddy/access.log", "from": str(self.access_log),
                   "size": self.access_log.stat().st_size, "sha256": _sha256(self.access_log)}
        manifest.write_text(json.dumps({"files": [None, escaped]}), encoding="utf-8")
        self.assertEqual(len(backup_logs.verify(scratch)), 2)

    def test_prepared_snapshot_restores_and_replays_both_editions(self) -> None:
        # A genuine v1 Marathi file is untagged and opens with a v1 boot.
        original_marathi = [json.loads(line) for line in self.marathi_session_log.read_bytes().splitlines()]
        for event in original_marathi:
            event.pop("game_id")
            event.pop("game_name")
            if event["e"] == "boot":
                event["v"] = 1
        self.marathi_session_log.write_text("".join(json.dumps(event) + "\n" for event in original_marathi),
                                           encoding="utf-8")
        sources = (self.access_log, self.rolled_gz, self.session_log, self.marathi_session_log)
        before = {p: _fingerprint(p) for p in sources}
        legacy_db = self.state_dir / "stats.db"
        legacy = stats_store.StatsStore(str(self.access_log), str(legacy_db))
        try:
            self.assertEqual(legacy.refresh()["events_added"], 2)
        finally:
            legacy.close()
        old_db = _fingerprint(legacy_db)
        env = {
            **os.environ,
            "HOME": str(self.home),
            "BIGTOSS_STATE_DIR": str(self.state_dir),
            "BIGTOSS_LIVE_REPO": str(self.tmp / "previous-checkout"),
            "SESSION_LOG": str(self.session_log),
            "MARATHI_SESSION_LOG": str(self.marathi_session_log),
            "ACCESS_LOG": str(self.access_log),
            "STATS_DB": str(legacy_db),
            "MARATHI_STATS_DB": str(self.state_dir / "marathi_stats.db"),
            "GAME_STATS_DB": str(self.state_dir / "stats-games-v2.db"),
            "BIGTOSS_MARATHI_LAUNCHED_AT": "1765000000",
            "BIGTOSS_PORTAL_LAUNCHED_AT": "1765000000",
        }
        backup_dir = self.state_dir / "backups"
        # Two preparations must reuse a single verified pre-schema snapshot.
        original = None
        for _ in range(2):
            run = subprocess.run([sys.executable, str(ROOT / "server.py"), "--prepare-release"],
                                 env=env, capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            snap, = backup_logs.snapshots(backup_dir)
            self.assertEqual(snap["schema"], 2)
            self.assertEqual(len(snap["files"]), len(sources))
            self.assertEqual({e["from"] for e in snap["files"]}, set(map(str, sources)))
            if original is not None:
                self.assertEqual(snap, original)
            original = snap
        self.assertTrue(Path(env["GAME_STATS_DB"]).is_file())
        self.assertEqual(before, {p: _fingerprint(p) for p in sources})
        self.assertEqual(old_db, _fingerprint(legacy_db))

        snapshot = backup_dir / snap["name"]
        self.assertEqual(backup_logs.verify(snapshot), [])
        restored = self.tmp / "restored"
        shutil.copytree(snapshot, restored)
        by_source = {e["from"]: restored / e["file"] for e in snap["files"]}
        for game, path, sid in (("hindi", self.session_log, "s1"), ("marathi", self.marathi_session_log, "mr-1")):
            recovered = []
            playlog._load_into(by_source[str(path)], recovered, game)
            self.assertEqual([row["sid"] for row in recovered], [sid])
        store = stats_store.GameStatsStore(str(by_source[str(self.access_log)]), str(restored / "restored.db"))
        try:
            report = store.refresh()
            self.assertTrue(report["ready"], report)
            self.assertEqual(report["log_files"], 2)
            self.assertEqual(report["events_added"], 2)
            for game in ("hindi", "marathi"):
                self.assertEqual(store.collect(game_id=game, now_ts=1765111000.0)["pages"], 1)
        finally:
            store.close()
        self.assertEqual(backup_logs.verify(snapshot), [])

    def test_migration_guard_checks_the_live_repo_and_home(self) -> None:
        live_repo = self.tmp / "live"
        old = live_repo / "data" / self.marathi_session_log.name
        old.parent.mkdir(parents=True)
        old.write_bytes(b"older data")
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            self.assertEqual(list(unadopted_history(self.marathi_session_log, live_repo)),
                             [(old, self.marathi_session_log)])
            old.write_bytes(self.marathi_session_log.read_bytes()[:64])
            self.assertEqual(list(unadopted_history(self.marathi_session_log, live_repo)), [])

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
