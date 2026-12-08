#!/usr/bin/env bash
# Safely copy existing Bigg Toss play history and backup snapshots out of the
# app checkout (default /opt/bigtoss/.bigtoss) into /var/lib/bigtoss.
#
# Safety guarantees:
#   - Read-only on SRC_DIR: never moves, modifies, or removes source files.
#   - Never overwrites an existing destination file that differs from source.
#   - Idempotent: re-running when destination already matches source succeeds.
#   - Verifies SHA-256 checksums for every file between SRC_DIR and DST_DIR.
set -euo pipefail

SRC_DIR="${SRC_DIR:-/opt/bigtoss/.bigtoss}"
DST_DIR="${DST_DIR:-/var/lib/bigtoss}"
TARGET_OWNER="${TARGET_OWNER:-bigtoss:bigtoss}"
SKIP_CHOWN="${SKIP_CHOWN:-0}"

sha256_file() {
  local target="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$target" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$target" | awk '{print $1}'
  else
    python3 - "$target" <<'PY'
import hashlib, sys
h = hashlib.sha256()
with open(sys.argv[1], "rb") as fh:
    for chunk in iter(lambda: fh.read(1 << 20), b""):
        h.update(chunk)
print(h.hexdigest())
PY
  fi
}

resolve_path() {
  python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$1"
}

echo "== pre-flight checks =="
if [ ! -d "$SRC_DIR" ]; then
  echo "error: source directory does not exist: $SRC_DIR" >&2
  exit 1
fi

SRC_SESSIONS="$SRC_DIR/sessions.jsonl"
if [ ! -f "$SRC_SESSIONS" ]; then
  echo "error: source play history file not found: $SRC_SESSIONS" >&2
  exit 1
fi

SRC_REAL="$(resolve_path "$SRC_DIR")"
DST_REAL="$(resolve_path "$DST_DIR")"
if [ "$SRC_REAL" = "$DST_REAL" ]; then
  echo "error: source and destination resolve to the same directory: $SRC_REAL" >&2
  exit 1
fi

if [ "$SKIP_CHOWN" != "1" ] && [ "$(id -u)" -ne 0 ]; then
  echo "error: must run as root to chown $DST_DIR to $TARGET_OWNER (or set SKIP_CHOWN=1)" >&2
  exit 1
fi

DST_SESSIONS="$DST_DIR/sessions.jsonl"
if [ -e "$DST_SESSIONS" ]; then
  if [ ! -f "$DST_SESSIONS" ]; then
    echo "error: destination path exists and is not a regular file: $DST_SESSIONS" >&2
    exit 1
  fi
  src_sha="$(sha256_file "$SRC_SESSIONS")"
  dst_sha="$(sha256_file "$DST_SESSIONS")"
  if [ "$src_sha" != "$dst_sha" ]; then
    echo "error: destination play history already exists and differs from source!" >&2
    echo "  source ($SRC_SESSIONS): $src_sha" >&2
    echo "  dest   ($DST_SESSIONS): $dst_sha" >&2
    echo "Refusing to overwrite existing destination data." >&2
    exit 1
  fi
  echo "note: $DST_SESSIONS already exists and matches source SHA-256 ($src_sha)"
fi

# Collect relative paths of all files to migrate (sessions.jsonl + backups/*)
FILES_TO_COPY=("sessions.jsonl")
if [ -d "$SRC_DIR/backups" ]; then
  while IFS= read -r -d '' rel_file; do
    FILES_TO_COPY+=("$rel_file")
  done < <(
    cd "$SRC_DIR"
    find backups -type f -print0 | LC_ALL=C sort -z
  )
fi

# Pre-flight check every destination file before copying anything
for rel in "${FILES_TO_COPY[@]}"; do
  src_f="$SRC_DIR/$rel"
  dst_f="$DST_DIR/$rel"
  if [ -e "$dst_f" ]; then
    if [ ! -f "$dst_f" ]; then
      echo "error: destination path exists and is not a regular file: $dst_f" >&2
      exit 1
    fi
    s_sha="$(sha256_file "$src_f")"
    d_sha="$(sha256_file "$dst_f")"
    if [ "$s_sha" != "$d_sha" ]; then
      echo "error: destination file already exists and differs from source: $dst_f" >&2
      echo "  source: $s_sha" >&2
      echo "  dest:   $d_sha" >&2
      echo "Refusing to overwrite existing destination data." >&2
      exit 1
    fi
  fi
done

echo "== preparing destination directory $DST_DIR =="
mkdir -p "$DST_DIR"
chmod 0750 "$DST_DIR"

echo "== copying ${#FILES_TO_COPY[@]} file(s) from $SRC_DIR to $DST_DIR =="
copied=0
skipped=0
for rel in "${FILES_TO_COPY[@]}"; do
  src_f="$SRC_DIR/$rel"
  dst_f="$DST_DIR/$rel"
  dst_parent="$(dirname "$dst_f")"
  mkdir -p "$dst_parent"
  if [ -f "$dst_f" ]; then
    skipped=$((skipped + 1))
  else
    cp -a "$src_f" "$dst_f"
    copied=$((copied + 1))
  fi
done

if [ "$SKIP_CHOWN" != "1" ]; then
  echo "== setting ownership $TARGET_OWNER on $DST_DIR =="
  chown -R "$TARGET_OWNER" "$DST_DIR"
fi

echo "== verifying SHA-256 checksums for all ${#FILES_TO_COPY[@]} file(s) =="
verified=0
for rel in "${FILES_TO_COPY[@]}"; do
  src_f="$SRC_DIR/$rel"
  dst_f="$DST_DIR/$rel"
  if [ ! -f "$dst_f" ]; then
    echo "error: verification failed — missing destination file: $dst_f" >&2
    exit 1
  fi
  s_sha="$(sha256_file "$src_f")"
  d_sha="$(sha256_file "$dst_f")"
  if [ "$s_sha" != "$d_sha" ]; then
    echo "error: SHA-256 mismatch for $rel" >&2
    echo "  source: $s_sha" >&2
    echo "  dest:   $d_sha" >&2
    exit 1
  fi
  echo "  OK  $rel  sha256=${d_sha:0:16}..."
  verified=$((verified + 1))
done

echo ""
echo "Migration copy verified: ${verified} file(s) matched (${copied} copied, ${skipped} already identical)."
echo "Original directory left untouched as a read-only safety archive: $SRC_DIR"
echo ""
echo "Next steps on the production host (run migration with bigtoss stopped):"
echo "  1. Install canonical service unit:"
echo "       sudo install -m 0644 /opt/bigtoss/deploy/bigtoss.service /etc/systemd/system/bigtoss.service"
echo "  2. Install daily backup script, service, and timer:"
echo "       sudo install -m 0755 /opt/bigtoss/deploy/bigtoss-backup.sh /usr/local/bin/bigtoss-backup"
echo "       sudo install -m 0644 /opt/bigtoss/deploy/bigtoss-backup.service /etc/systemd/system/bigtoss-backup.service"
echo "       sudo install -m 0644 /opt/bigtoss/deploy/bigtoss-backup.timer /etc/systemd/system/bigtoss-backup.timer"
echo "  3. Reload systemd and start Bigg Toss:"
echo "       sudo systemctl daemon-reload && sudo systemctl start bigtoss"
echo "       sudo systemctl enable --now bigtoss-backup.timer"
echo "  4. Verify health and stats:"
echo "       curl -sf http://127.0.0.1:8020/healthz && curl -sf http://127.0.0.1:8020/api/stats | head -c 200"
echo "       Open https://biggtoss.com/stats and confirm historical data is intact."
echo "  5. Keep $SRC_DIR intact as a read-only safety archive."
