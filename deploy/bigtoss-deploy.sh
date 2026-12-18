#!/bin/bash
# Prepare the tested release beside the live checkout, then restart Bigg Toss.
# The rollback restores code/the service unit only; persisted history stays put.
set -euo pipefail
APP=/opt/bigtoss
RELEASES=/opt/bigtoss-releases
UNITS=/etc/systemd/system
BIN=/usr/local/bin
UNIT="$UNITS/bigtoss.service"

git_app() {
  sudo -u bigtoss git -C "$APP" "$@"
}

wait_for_http() {
  local route status attempt all_ok
  for attempt in {1..30}; do
    all_ok=1
    for route in "$@"; do
      if ! status="$(curl -sS --max-time 2 --output /dev/null --write-out '%{http_code}' \
          "http://127.0.0.1:8020$route" 2>/dev/null)" || [ "$status" != 200 ]; then
        all_ok=0
        break
      fi
    done
    if [ "$all_ok" = 1 ]; then
      return 0
    fi
    sleep 1
  done
  echo "HTTP smoke failed at $route (last status ${status:-unavailable})" >&2
  return 1
}

restart_previous() {
  if ! git_app cat-file -e "$previous:public/hindi.html" 2>/dev/null; then
    # This release served Hindi at /. Only the staged binary knows how to
    # record the transition; the old binary must still be restored if it fails.
    if ! sudo -u bigtoss env BIGTOSS_STATE_DIR=/var/lib/bigtoss PYTHONDONTWRITEBYTECODE=1 \
        /usr/bin/timeout --kill-after=2s 10s /usr/bin/python3 "$release/server.py" --mark-hindi-root; then
      echo "ERROR: could not record rollback to Hindi at /; reconcile root traffic attribution before the next rollout" >&2
    fi
  fi
  sudo systemctl restart bigtoss && wait_for_http /healthz
}

# Include manual invocations in the same on-host lock as CI invocations.
exec 9>>"${BIGTOSS_DEPLOY_LOCK:-/run/lock/bigtoss-deploy.lock}"
flock -n 9
git_app fetch origin refs/heads/main:refs/remotes/origin/main
target="$(git_app rev-parse refs/remotes/origin/main)"
if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != "$target" ]; }; then
  echo "Refusing deployment: requested commit is not the current origin/main tip ($target)" >&2
  exit 1
fi
previous="$(git_app rev-parse HEAD)"
git_app merge-base --is-ancestor "$previous" "$target"
tracked_changes="$(git_app status --porcelain --untracked-files=no)"
if [ -n "$tracked_changes" ]; then
  echo "Refusing deployment: tracked local changes in $APP" >&2
  exit 1
fi
fragment="$(systemctl show --property=FragmentPath --value bigtoss.service)"
dropins="$(systemctl show --property=DropInPaths --value bigtoss.service)"
if [ "$fragment" != "$UNIT" ] || [ -n "$dropins" ]; then
  echo "Refusing deployment: expected canonical $UNIT with no service drop-ins" >&2
  exit 1
fi

sudo install -d -m 0755 "$RELEASES"
release="$(sudo mktemp -d "$RELEASES/$target.XXXXXX")"
git_app archive "$target" | sudo tar -x --no-same-owner -C "$release"
sudo install -m 0644 "$UNIT" "$release/previous-bigtoss.service"
sudo chmod 0755 "$release"
sudo install -m 0644 "$release/deploy/bigtoss-prepare@.service" "$UNITS/bigtoss-prepare@.service"
sudo systemctl daemon-reload
echo "== preparing $target (live release $previous keeps serving) =="
sudo systemctl start "bigtoss-prepare@${release##*/}.service"

# Only arm rollback once preparation has succeeded; failure above leaves the
# live checkout and game unit untouched.
rollback=1
restarting=0
finish() {
  local rc="$?"
  trap - EXIT HUP INT TERM
  if [ "$rollback" = 1 ]; then
    echo "Restoring $previous; the prepared state and log history are retained" >&2
    if git_app checkout --no-overwrite-ignore --detach "$previous" &&
       sudo install -m 0644 "$release/previous-bigtoss.service" "$UNIT" &&
       sudo systemctl daemon-reload &&
       { [ "$restarting" = 0 ] || restart_previous; }; then
      echo "Previous release restored" >&2
    else
      echo "Rollback failed; restore $previous and the unit saved in $release" >&2
      sudo systemctl status bigtoss --no-pager -l >&2 || true
    fi
  fi
  exit "$rc"
}
trap finish EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

git_app checkout --no-overwrite-ignore --detach "$target"
sudo install -m 0644 "$release/deploy/bigtoss.service" "$UNIT"
sudo systemctl daemon-reload
restarting=1
sudo systemctl restart bigtoss
if ! wait_for_http /healthz /readyz /hindi /marathi ||
   ! sudo -u bigtoss /usr/bin/python3 "$release/deploy/smoke_websockets.py"; then
  sudo systemctl status bigtoss --no-pager -l >&2 || true
  exit 1
fi
rollback=0

# These are compatible with the new CLI once the new app is serving. A failure
# here fails the deploy job without rolling back an already healthy game.
sudo install -m 0755 "$release/deploy/bigtoss-backup.sh" "$BIN/bigtoss-backup"
sudo install -m 0644 "$release/deploy/bigtoss-backup.service" "$UNITS/bigtoss-backup.service"
sudo install -m 0644 "$release/deploy/bigtoss-backup.timer" "$UNITS/bigtoss-backup.timer"
sudo systemctl daemon-reload
sudo systemctl enable --now bigtoss-backup.timer
sudo install -m 0755 "$release/deploy/bigtoss-deploy.sh" "$BIN/bigtoss-deploy"
echo "deploy ok: $target (Hindi and Marathi ready)"
