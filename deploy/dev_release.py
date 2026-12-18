"""Root-owned forced SSH command on the OCI dev VM; the game always runs unprivileged."""

import fcntl
import hashlib
import ipaddress
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request


BASE = Path("/opt/bigtoss-dev-releases")
OLD = Path("/opt/bigtoss")
DROPIN = Path("/etc/systemd/system/bigtoss.service.d/99-dev-release.conf")
STATE = Path("/var/lib/bigtoss-dev")
PORT = 8080
MAX_ARCHIVE = 64 * 1024 * 1024
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
GAME_ENV = {
    "HOME": str(STATE),
    "BIGTOSS_STATE_DIR": str(STATE),
    "SESSION_LOG": str(STATE / "sessions.jsonl"),
    "MARATHI_SESSION_LOG": str(STATE / "marathi_sessions.jsonl"),
    "STATS_DB": str(STATE / "stats.db"),
    "GAME_STATS_DB": str(STATE / "stats-games-v2.db"),
    "ACCESS_LOG": "/var/lib/caddy-dev/logs/access.log",
    "PYTHONDONTWRITEBYTECODE": "1",
}


def command(*args, capture=False, timeout=30):
    return subprocess.run(args, check=True, text=True, timeout=timeout,
                          stdout=subprocess.PIPE if capture else None).stdout


def require_dev():
    name = command("/usr/bin/curl", "--noproxy", "*", "-fsS", "--max-time", "4", "-H",
                   "Authorization: Bearer Oracle", "http://169.254.169.254/opc/v2/instance/displayName",
                   capture=True).strip()
    if name != "dev":
        raise ValueError("refusing to deploy: instance display name is not dev")
    interfaces = command("/usr/sbin/ip", "-o", "-4", "addr", "show", "dev", "ens3", capture=True)
    if not any(ipaddress.ip_interface(line.split()[3]) == ipaddress.ip_interface("10.42.249.123/16")
               for line in interfaces.splitlines()):
        raise ValueError("refusing to deploy: instance does not have the dev private address")


def receive(incoming, archive):
    try:
        sha, digest = incoming.readline(110).decode("ascii").split()
    except ValueError:
        raise ValueError("expected a commit SHA and SHA-256 header") from None
    if not SHA.fullmatch(sha) or not DIGEST.fullmatch(digest):
        raise ValueError("invalid release header")
    received = 0
    checksum = hashlib.sha256()
    with archive.open("xb") as target:
        for block in iter(lambda: incoming.read(1 << 20), b""):
            received += len(block)
            if received > MAX_ARCHIVE:
                raise ValueError("release archive exceeds the size limit")
            target.write(block)
            checksum.update(block)
    if checksum.hexdigest() != digest:
        raise ValueError("release archive checksum mismatch")
    return sha, digest


def unpack(archive, directory, sha):
    """Extract only directories and plain files, never links or special members."""
    total = 0
    with tarfile.open(archive, mode="r:") as tree:
        if tree.pax_headers.get("comment") != sha:
            raise ValueError("Git archive commit does not match the requested release")
        for member in tree:
            relative = PurePosixPath(member.name)
            if relative.is_absolute() or ".." in relative.parts or not relative.parts:
                raise ValueError(f"unsafe archive path: {member.name!r}")
            destination = directory.joinpath(*relative.parts)
            if member.isdir():
                destination.mkdir(parents=True, exist_ok=True)
            elif member.type in (tarfile.REGTYPE, tarfile.AREGTYPE) and member.size >= 0:
                total += member.size
                if total > MAX_ARCHIVE:
                    raise ValueError("unpacked release exceeds the size limit")
                destination.parent.mkdir(parents=True, exist_ok=True)
                with tree.extractfile(member) as source, destination.open("xb") as target:
                    shutil.copyfileobj(source, target)
            else:
                raise ValueError(f"unsupported archive entry: {member.name!r}")


def atomic_dropin(contents):
    if contents is None:
        DROPIN.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(dir=DROPIN.parent, prefix=".dev-release-", delete=False) as staged:
        temporary = Path(staged.name)
        try:
            staged.write(contents)
            staged.flush()
            os.fchmod(staged.fileno(), 0o644)
            os.fsync(staged.fileno())
            temporary.replace(DROPIN)
        finally:
            temporary.unlink(missing_ok=True)


def preflight(release, previous):
    command("/usr/bin/systemd-run", "--wait", "--pipe", "--collect", "--property=User=bigtoss",
            "--property=Group=bigtoss", "--property=SupplementaryGroups=caddy",
            "--property=RuntimeMaxSec=180s", f"--property=WorkingDirectory={release}",
            *(f"--setenv={key}={value}" for key, value in GAME_ENV.items()),
            f"--setenv=BIGTOSS_LIVE_REPO={previous}",
            "/usr/bin/python3", str(release / "server.py"), "--prepare-release", timeout=195)


def require_http(*paths):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last = None
    for _ in range(15):
        try:
            for path in paths:
                with opener.open(f"http://127.0.0.1:{PORT}{path}", timeout=2) as response:
                    if response.status != 200:
                        raise ValueError(f"{path}: HTTP {response.status}")
            return
        except (OSError, ValueError) as exc:
            last = exc
            time.sleep(1)
    raise RuntimeError(f"dev HTTP smoke check failed: {last}")


def activate(release, previous, sha):
    original = DROPIN.read_bytes() if DROPIN.exists() else None
    replacement = (
        f"[Service]\nWorkingDirectory={release}\nExecStart=\n"
        f"ExecStart=/usr/bin/python3 {release}/server.py\n"
        f"Environment=PYTHONDONTWRITEBYTECODE=1 BIGTOSS_DEPLOY_SHA={sha}\n"
    ).encode()
    atomic_dropin(replacement)
    try:
        command("/usr/bin/systemctl", "daemon-reload")
        command("/usr/bin/systemctl", "restart", "bigtoss.service", timeout=90)
        require_http("/healthz", "/readyz", "/hindi", "/marathi", "/stats")
        command("/usr/bin/sudo", "-u", "bigtoss", "/usr/bin/python3",
                str(release / "deploy/smoke_websockets.py"))
    except (Exception, KeyboardInterrupt):
        try:
            command("/usr/bin/systemctl", "stop", "bigtoss.service", timeout=90)
            if not (previous / "public/hindi.html").is_file() and (STATE / "game-serving.jsonl").is_file():
                try:
                    command("/usr/bin/sudo", "-u", "bigtoss", "/usr/bin/env",
                            f"BIGTOSS_STATE_DIR={STATE}", "PYTHONDONTWRITEBYTECODE=1",
                            "/usr/bin/python3", str(release / "server.py"), "--mark-hindi-root")
                except Exception as exc:
                    print(f"Could not record Hindi rollback transition: {exc}", file=sys.stderr)
        finally:
            atomic_dropin(original)
            command("/usr/bin/systemctl", "daemon-reload")
            command("/usr/bin/systemctl", "start", "bigtoss.service", timeout=90)
        require_http("/healthz")
        print(f"Restored dev release {previous}; analytics files retained.", file=sys.stderr)
        raise


def deploy(incoming):
    require_dev()
    os.umask(0o022)
    BASE.mkdir(mode=0o755, exist_ok=True)
    with (BASE / ".deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with tempfile.TemporaryDirectory(dir=BASE, prefix=".incoming-") as scratch:
            work = Path(scratch)
            archive = work / "release.tar"
            sha, digest = receive(incoming, archive)
            release = BASE / sha
            if release.exists():
                if (release / ".deployment-digest").read_text().strip() != digest:
                    raise ValueError("staged release does not match this archive")
            else:
                payload = work / "checkout"
                payload.mkdir()
                unpack(archive, payload, sha)
                for required in ("server.py", "public/hindi.html", "public/marathi.html",
                                 "deploy/smoke_websockets.py"):
                    if not (payload / required).is_file():
                        raise ValueError(f"release is missing {required}")
                (payload / ".deployment-digest").write_text(digest + "\n")
                payload.rename(release)
        previous = Path(command("/usr/bin/systemctl", "show", "--property=WorkingDirectory", "--value",
                                "bigtoss.service", capture=True).strip())
        if not (previous == OLD or (previous.parent == BASE and SHA.fullmatch(previous.name))):
            raise ValueError(f"unexpected previous dev release: {previous}")
        preflight(release, previous)
        activate(release, previous, sha)
        print(f"Deployed dev {sha}", flush=True)


if __name__ == "__main__":
    def interrupted(signum, _frame):
        raise InterruptedError(f"dev deployment interrupted by signal {signum}")

    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGALRM):
        signal.signal(sig, interrupted)
    signal.alarm(900)
    try:
        deploy(sys.stdin.buffer)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, tarfile.TarError) as exc:
        sys.exit(f"dev deployment failed: {exc}")
