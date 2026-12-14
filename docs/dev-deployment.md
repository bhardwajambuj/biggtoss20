# Dev deployment

A push to `dev` (normally a merged PR) runs `Deploy dev`. After the full test
suite passes, GitHub Actions sends the exact Git archive to the isolated OCI
dev VM over SSH. The VM does not fetch from GitHub. The existing production
workflow still deploys only from `main`; the dev workflow uses neither its
credentials nor its deployment script.

The GitHub `development` environment allows the `dev` branch and has:

- `DEV_SSH_HOST`: dev VM address.
- `DEV_SSH_KNOWN_HOSTS`: verified SSH host key as `bigtoss-dev ssh-ed25519 …`.
- `DEV_SSH_KEY`: dedicated deploy key. Its public half is installed with
  `restrict` and a forced command, permitting the upload protocol only.

The forced command is `/usr/bin/sudo -n /usr/bin/python3 -I
/usr/local/sbin/bigtoss-dev-release.py`. The helper is installed separately by
an operator from `deploy/dev_release.py`, root-owned. The deployment key
cannot replace it. The helper validates the dev VM identity, checks the
archive digest and Git commit, stages the build in `/opt/bigtoss-dev-releases`,
and runs preflight as `bigtoss`. After restart it checks readiness, both
editions, stats, and WebSockets. On failure it restores the prior service
configuration; it never restores older data over current history.

Find the deployed SHA in the successful `Deploy dev` run or the active
`bigtoss.service` working directory. To retry the current dev tip, re-run its
workflow in GitHub Actions. A newer `dev` push supersedes older runs.

Browser access via `dev.biggtoss.com` is configured separately. The deploy
health checks use the VM's existing loopback Caddy listener; they do not
require public HTTPS, and deployment does not change Caddy or firewall rules.
