#!/usr/bin/env bash
# Daily read-only, SHA-256 verified backup of Bigg Toss play history and Caddy
# access logs. Strictly additive: source logs are only read, and previous
# snapshots are never modified or pruned.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/bigtoss}"
STATE_DIR="${BIGTOSS_STATE_DIR:-/var/lib/bigtoss}"
SESSION_LOG="${SESSION_LOG:-$STATE_DIR/sessions.jsonl}"
MARATHI_SESSION_LOG="${MARATHI_SESSION_LOG:-$STATE_DIR/marathi_sessions.jsonl}"
ACCESS_LOG="${ACCESS_LOG:-/var/log/caddy/access.log}"
BACKUP_DEST="${BACKUP_DEST:-$STATE_DIR/backups}"
BACKUP_LABEL="${BACKUP_LABEL:-daily}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
REMOTE_BACKUP_TARGET="${REMOTE_BACKUP_TARGET:-}"
REMOTE_BACKUP_TOOL="${REMOTE_BACKUP_TOOL:-auto}"

BACKUP_SCRIPT="$APP_DIR/backup_logs.py"
if [ ! -f "$BACKUP_SCRIPT" ]; then
  echo "error: backup script not found at $BACKUP_SCRIPT" >&2
  exit 1
fi

echo "== taking verified snapshot (label=${BACKUP_LABEL}) =="
"$PYTHON_BIN" "$BACKUP_SCRIPT" \
  --label "$BACKUP_LABEL" \
  --session-log "$SESSION_LOG" \
  --marathi-session-log "$MARATHI_SESSION_LOG" \
  --access-log "$ACCESS_LOG" \
  --state-dir "$STATE_DIR" \
  --dest "$BACKUP_DEST"

echo "== verifying all snapshots in ${BACKUP_DEST} =="
"$PYTHON_BIN" "$BACKUP_SCRIPT" \
  --list \
  --dest "$BACKUP_DEST"

if [ -n "$REMOTE_BACKUP_TARGET" ]; then
  echo "== uploading additive copy to ${REMOTE_BACKUP_TARGET} =="
  tool="$REMOTE_BACKUP_TOOL"
  if [ "$tool" = "auto" ]; then
    case "$REMOTE_BACKUP_TARGET" in
      oci://*) tool="oci" ;;
      *) tool="rclone" ;;
    esac
  fi

  case "$tool" in
    oci)
      if ! command -v oci >/dev/null 2>&1; then
        echo "error: REMOTE_BACKUP_TARGET uses OCI, but 'oci' CLI is not installed" >&2
        exit 1
      fi
      oci_path="${REMOTE_BACKUP_TARGET#oci://}"
      oci_bucket="${oci_path%%/*}"
      oci_prefix=""
      if [ "$oci_bucket" != "$oci_path" ]; then
        oci_prefix="${oci_path#*/}"
        oci_prefix="${oci_prefix%/}"
        if [ -n "$oci_prefix" ]; then
          oci_prefix="${oci_prefix}/"
        fi
      fi
      if [ -z "$oci_bucket" ]; then
        echo "error: invalid OCI target '${REMOTE_BACKUP_TARGET}' (expected oci://<bucket>[/<prefix>])" >&2
        exit 1
      fi
      if [ -n "$oci_prefix" ]; then
        oci os object bulk-upload \
          --bucket-name "$oci_bucket" \
          --src-dir "$BACKUP_DEST" \
          --object-prefix "$oci_prefix" \
          --no-overwrite
      else
        oci os object bulk-upload \
          --bucket-name "$oci_bucket" \
          --src-dir "$BACKUP_DEST" \
          --no-overwrite
      fi
      ;;
    rclone)
      if ! command -v rclone >/dev/null 2>&1; then
        echo "error: REMOTE_BACKUP_TARGET is set, but 'rclone' is not installed" >&2
        exit 1
      fi
      # Strictly additive copy: never overwrites or removes remote files.
      rclone copy --immutable "$BACKUP_DEST" "$REMOTE_BACKUP_TARGET"
      ;;
    *)
      echo "error: unsupported REMOTE_BACKUP_TOOL '${tool}' (expected auto, rclone, or oci)" >&2
      exit 1
      ;;
  esac
fi

echo "== backup complete =="
