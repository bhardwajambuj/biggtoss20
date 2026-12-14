# Production release and backups

The game runs as `bigtoss` in `/opt/bigtoss` and reads Caddy logs through its
`caddy` supplementary group. Its persistent state directory is `/var/lib/bigtoss`:

- `sessions.jsonl`: existing Hindi history, left in place.
- `marathi_sessions.jsonl`: Marathi history.
- `stats-games-v2.db`: side-by-side, replayable game traffic index. Preparation
  can consult earlier databases read-only; the new binary does not write them.
- `game-launches.json` and `game-serving.jsonl`: launch timestamps and append-only
  root serving transitions used to attribute traffic during replay.
- `backups/`: verified, additive snapshots. Caddy keeps the original live and
  rotated access logs; deployments don't install a Caddy or logrotate config.

## Before the first managed release

Confirm the current unit is `/etc/systemd/system/bigtoss.service` with no
drop-ins, `/opt/bigtoss` has no tracked local edits, and the SSH deployment
account can run the systemd/install commands and Git as `bigtoss` via `sudo`.
The workflow uses the existing SSH credentials and runs after the full unit
test suite, only from `main`. Keep `main` protected; the tested commit supplies
the deployment entry point.

Check `~bigtoss/.bigtoss/` and `/opt/bigtoss/data/` for earlier Marathi play
history, including rotated siblings. If present, take and verify an additive
copy before adoption. To adopt an unrotated stream, quiesce the legacy writer,
copy into an absent managed path, preserve the bytes, and set ownership to
`bigtoss`. Verify checksums and keep the original. Reconcile rotated siblings
separately. Preparation rejects any nonempty fallback
that isn't already a byte prefix of its managed counterpart; if histories
diverge, reconcile them explicitly before deploying. Do not copy over or
truncate a managed file. The configured Marathi log is a trusted edition
source: replay accepts untagged v1 events following that log's explicit v1 boot
record, and v2 events with matching Marathi tags. Do not retag historical
events or use a mixed-edition file as a trusted source. If Marathi has already
been played or the existing checkout has a portal, supply the verified Unix
launch timestamps in `/etc/default/bigtoss-launch` as
`BIGTOSS_MARATHI_LAUNCHED_AT` and `BIGTOSS_PORTAL_LAUNCHED_AT`. The game and
prepare units both read that optional root-managed file; don't put path or
other service overrides there.

## What the deployment does

CI extracts the deploy entry point from the exact tested `main` commit on the
host, without running the old installed script or changing the checkout. The
entry point refuses to run for a superseded commit and serializes deployments
on the VM. It stages code under `/opt/bigtoss-releases`, then starts and waits
for `bigtoss-prepare@<stage>.service`. Preparation runs as `bigtoss` with the
game's state and environment while the old game still accepts traffic. It
checks the live checkout for unadopted history and tests whether each managed
play source is safe to append to, without appending. Unlike Caddy archives,
nonempty rotated play logs have no reliable ordering or overlap information:
keep them and reconcile them before trying again. An unreconciled play source
or an incomplete Caddy replay fails preparation before checkout or restart.

Preparation reuses a schema snapshot only if it qualifies for restore. It
checks the manifest and hashes, validates that the play copies replay for
their intended editions and match prefixes of current history, and checks
that archived access logs are readable through EOF and end on a record
boundary. A valid checksum alone does not make a truncated gzip restorable.
Unqualified snapshots stay on disk; when warranted, preparation takes a new
verified snapshot. After validating the side-by-side replay, preparation
records which snapshot qualified for startup.

After preparation succeeds, the checkout moves to the tested commit and the
game restarts. Deploy waits for HTTP 200 on `/healthz`, `/readyz` (both games
and traffic index ready), `/hindi`, and `/marathi`, then verifies the WebSocket
upgrade and edition identity on `/ws` and `/marathi-ws` without joining either
game. A restart or smoke failure restores the previous commit and service unit,
and checks its `/healthz`. If that commit served Hindi at `/`, rollback also
records the root serving transition before restarting it. A failed marker
requires attribution reconciliation, but does not stop the old game from
restarting. No rollback step reverts a log, snapshot or database. Keep the
release stage and saved unit for diagnosis if automated rollback fails.

Once smoke checks pass the daily backup script, unit, and timer are installed.
If that final installation fails, the workflow reports failure and leaves the
healthy release running; retry installation with the same tested release.
No new or modified Caddy configuration is needed.

## Scheduled and manual backups

The timer takes one verified snapshot for both play histories and the live and
rotated Caddy logs, plus existing launch and serving transitions in `metadata/`.
If a distinct Marathi fallback is still present, backup
puts it in `play-marathi-home/` or `play-marathi-repo/` instead of losing it
or overwriting a same-named copy. The scheduled job also verifies older
snapshots; optional remote uploads remain additive.

For a manual snapshot, `backup_logs.py` accepts `--session-log`,
`--marathi-session-log`, `--access-log`, `--state-dir`, and `--dest`. Without Marathi flags
it checks `MARATHI_SESSION_LOG` and both legacy locations, preserving the old
Hindi/access options. Use `--no-marathi` only for an intentional Hindi-only
copy. Before a restore, run `backup_logs.py --list --dest <backups>` to
verify manifests and files. Restore one snapshot into an empty location, using
the `metadata/` files alongside the play logs in its state directory. Replay
with a fresh index there; don't replace live logs, metadata, or databases.

## What is tested locally

Run `python3 -m unittest discover -s tests -p test_deploy_ops.py -v`.
The tests execute the deployment shell against mocked host commands, including
failed prepare and WebSocket-triggered rollback, and execute the real rollback
marker against fixture state. They also run the real `--prepare-release` with
explicit log and state fixtures, restore shared snapshots, replay a legacy v1
Marathi log, and check attribution across a portal-to-Hindi transition. The
WebSocket helper upgrades both editions on a local Python listener. These
tests do not invoke systemd, access Oracle, or deploy.
