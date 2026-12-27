# Recovering after a restart

Run these commands as the deployment administrator in the original checkout.
Keep the current `.env`, certificates and `config/`. Collect evidence before
restarting anything. A normal deployment includes web, prosody, jicofo and jvb.
A missing web service can explain refusals on both HTTP and HTTPS.

```bash
./scripts/status.sh
./scripts/doctor.sh
./scripts/diagnostics.sh
./scripts/recover.sh --dry-run
```

Status and doctor exit nonzero if local checks fail or cannot complete. They
never start services or change configuration. The scripts may need sudo for
local Docker, private storage or UFW. Use the original private mode 600
`.env`. Restore missing secrets from a known backup. The support command
saves a mode 600 archive under `diagnostics/` even when checks fail. It
contains controlled report text only. Raw logs, paths, addresses, resolved
environment and exceptions are excluded. Review the report before sharing.
If initialization fails, run doctor locally for the specific error.

## Interpret the report

- **Exited or missing web** — check `sudo docker compose ps -a` and
  `sudo journalctl -b -u docker --no-pager -n 200`. A bind failure can
  precede application logs. Log hints can reflect earlier failures or
  unrelated Docker containers. Journal visibility depends on permissions.
- **Address unavailable** — compare `ip -br address` and
  `ip -6 address show scope global` with both configured bind addresses.
  Check for changed addresses or tentative IPv6 addresses after boot.
  Correct stale DNS, forwarding and firewall destinations manually.
- **Publication mismatch or collision** — compare `sudo docker compose ps -a`,
  `sudo docker ps` and `sudo ss -lntup`. Check the configured custom ports.
  Never stop an unknown listener automatically.
- **Running but HTTP or HTTPS fails** — inspect
  `sudo docker compose logs --tail=100 web`. Follow the
  [ACME troubleshooting steps](TROUBLESHOOTING.md#diagnose-failed-certificate-authorization)
  before retrying a failed or rate-limited authorization.
- **Local checks pass** — test the domain from a different network using
  [the address and TLS checks](TROUBLESHOOTING.md#test-addresses-and-tls).
  A DNS difference can be expected with NAT, split DNS or a proxy. The
  resolver check uses the server's local name service. UFW status alone
  cannot prove reachability through Docker or a router.

The local HTTP probe expects a successful page or a redirect when enabled.
HTTPS uses the public hostname for SNI and checks trust and expiry. Without
built-in ACME, an untrusted certificate produces a warning and a second
unverified availability check to support self-signed installations. Verify
public TLS independently. Proxy mode checks the HTTP backend only. Wildcard
binds are tested through loopback. JVB port publication does not test media.

## Apply the preview

```bash
./scripts/recover.sh
./scripts/doctor.sh
```

Default recovery takes the maintenance lock, validates ownership and configuration,
checks storage, addresses and port conflicts, then starts stopped services
and creates missing ones from cached images. It also starts intentionally
stopped services. It leaves running containers alone, including unhealthy
ones, and reports a failure if they remain unavailable. It never pulls,
regenerates passwords, rewrites configuration, or removes containers.
Normal service startup may renew certificates or update persistent state.
If every container is gone, check for an intentional uninstall first.
Use the installer explicitly for a fresh deployment or to apply reviewed
configuration changes. Dry runs do not guarantee cached image availability.

Existing containers show `unchecked` until recreated with the new manifest.
To adopt health checks, schedule downtime, run `./scripts/backup.sh` and
then `./scripts/install.sh`. The installer pulls pinned images. Compose
waits for the local Nginx page, Prosody health, Jicofo metrics and JVB health.
These checks publish no additional ports. A failing health check alone
does not trigger Docker's restart policy. Always test a three-person call.

## Repair a running container with incorrect published ports

Start with `./scripts/doctor.sh`. Each line compares a Compose host port and
container target against Docker's saved creation settings
(`HostConfig.PortBindings`) and the current publication
(`NetworkSettings.Ports`). For example:

```text
FAIL web IPv6 TCP 80 -> 8000 container config=matches, active=missing
OK web IPv6 TCP 443 -> 8443 container config=matches, active=matches
```

The first line means Docker was asked to publish port 80 but the active
table lacks that binding. A difference in the saved settings can also
mean someone edited the deployment. Check the current branch, manifest
and private settings before applying them. If everything matches and the
site is working, leave it running.

Historical hints describe earlier errors. A current conflict means another
container or host listener is using a required port now. Doctor prints the
Docker owner and restart policy or visible host process and PID locally.
Names and PIDs go to stderr and stay out of support archives. Use
`sudo ss -lntup` when process details are hidden. A policy of `always`
can bring a competing service back at boot. Resolve ownership or adjust
the deployment before retrying. The scripts never stop another application.

If the **active** mapping differs, preview repair for that one service:

```bash
./scripts/recover.sh --dry-run --recreate web
```

Schedule a maintenance window, check your backup and verify the configured
image is cached. Replacing web can interrupt signaling. Replacing JVB
interrupts media. The command applies all current settings for the selected
service and discards its old container layer. Persistent bind mounts remain.

```bash
./scripts/recover.sh --recreate web
./scripts/doctor.sh
```

Substitute `jvb` for a JVB UDP mismatch. Each invocation checks the live
state again. Matching services, inspection errors and active conflicts
block replacement. The explicit `--recreate` option targets just one service. If another fault remains,
the final deployment check can still fail after a successful replacement.
Check external HTTP and HTTPS and complete a three-client call.

## Automatic repair of missing publications

Use this mode when the container starts successfully but Docker still
reports missing active host ports. It can interrupt meetings. Review the
current configuration and verify your backup and cached images first.

```bash
./scripts/recover.sh --dry-run --repair-ports
./scripts/recover.sh --repair-ports
./scripts/doctor.sh
```

The preview lists current candidates. It cannot predict which mappings
will be missing after starting a stopped container. A real run checks
again after startup, including when both web and JVB exited at boot.

- Only running web and JVB containers qualify. Docker's saved publications
  must exactly match Compose. Active bindings must be a strict subset of
  the expected ones. A different address or port, an extra publication
  or an inspection failure blocks automatic replacement.
- Recovery requires three identical observations of affected container
  IDs and mappings, with up to five rechecks three seconds apart. A
  mapping that returns during this period needs no repair.
- The script rechecks project ownership, configuration, storage, host
  addresses and conflicts, then makes at most one Compose recreation
  attempt per invocation for the affected services together. It uses
  cached images, preserves persistent mounts and skips dependencies.
- Before automatic replacement, the preview and the real run compare
  each affected container's Compose configuration hash (a fingerprint
  of its service settings) and image ID with the current service and
  cached image. A pending configuration edit, changed image or Compose
  version that produces a different hash can block repair. Review
  changes before using the targeted manual recreation procedure, which
  applies the current settings. Avoid editing the checkout during recovery.
- If the final checks fail, inspect doctor output and the journal before
  trying again. The command exits nonzero if any service still needs
  attention, even if another service was repaired successfully.

Plain recovery and existing boot units retain their original policy.
The flag authorizes replacement for this invocation only. To persist it,
use the systemd instructions below.

## Optional systemd boot recovery

Docker restart policies remain the default. Opt in only if every Jitsi
service should start after every reboot, including intentionally stopped
services. The one-shot unit runs after Docker and `network-online.target`.
It waits up to 30 two-second intervals for configured addresses and checks
service readiness up to 12 times, with a four-minute overall timeout.
It never stops competing applications. Running containers are left alone
unless you opt in to missing port repair.

Use the original trusted deployment account without prefixing the scripts
with sudo. Check these prerequisites:

```bash
id -u
docker --host unix:///var/run/docker.sock info >/dev/null
```

The account must already have UID 1000 for private mounts and direct local
Docker access. The unit sets `NoNewPrivileges=yes` and cannot prompt for
sudo at boot. The manager uses sudo for system administration during setup.
Docker access is root-equivalent. If these prerequisites fail, keep manual
recovery. Do not grant Docker access or change user IDs just to enable it.
Keep the checkout on a persistent filesystem available before login, outside
`/tmp` and `/var/tmp`. Only trusted administrators should be able to edit
the checkout or its parent directories.

### Existing deployment

```bash
./scripts/doctor.sh
./scripts/boot-recovery.sh enable
./scripts/boot-recovery.sh test
./scripts/boot-recovery.sh status
sudo journalctl -b -u jitsi-homelab.service --no-pager
```

Enable runs a recovery preview, renders the current account and absolute
checkout path into the template, verifies the unit and enables it for
future boots. It does not pull images or restart containers. No manual
unit editing is required. The separate test **runs recovery immediately**
via systemd and may start missing or stopped services. Inspect the journal
and resolve failures before rebooting. A successful one-shot normally shows
`UnitFileState=enabled`, `ActiveState=inactive`, `Result=success` and
`ExecMainStatus=0`. Use the current boot journal to confirm it actually ran.

If status reports `RepairMissingPorts=unverified`, inspect the unit with
`sudo systemctl cat jitsi-homelab.service`. Check the account, checkout,
command and any overrides. If `systemctl show jitsi-homelab.service -p NeedDaemonReload`
reports `yes`, review pending systemd changes before running
`sudo systemctl daemon-reload`. Repeat status and test before rebooting.

### Adopt an older unit and enable port repair

If the unit already exists, preview migration first. This also works for
a managed unit that needs a policy change.

```bash
./scripts/boot-recovery.sh migrate --dry-run --repair-ports
```

Proceed only if the preview identifies a compatible unit or says it
already matches. Migration preserves the enabled or disabled state.
The enable command explicitly opts in to unattended port repair.

```bash
./scripts/boot-recovery.sh migrate --repair-ports &&
./scripts/boot-recovery.sh enable --repair-ports &&
./scripts/boot-recovery.sh test &&
./scripts/boot-recovery.sh status
```

If there is no installed unit, skip migration and start at enable.
Check for `RepairMissingPorts=yes`, `UnitFileState=enabled` and success
in the journal. To return to start-only recovery, run
`./scripts/boot-recovery.sh migrate --dry-run` followed by
`./scripts/boot-recovery.sh migrate` without the repair flag.

Migration accepts the old unit rendered for this account and checkout
or either managed policy. If your checkout is elsewhere, the original
sample pointing at `/opt/jitsi-linux-homelab` is eligible only when the
unit is disabled and that path is absent. The only permitted edit to
that sample is replacing `jitsi-admin` with the current account.
Other customizations, another deployment, a running unit, a symlink or
a drop-in require manual review.
Inspect it with `sudo systemctl cat jitsi-homelab.service`. Never discard
a custom unit to bypass this check.

Before replacing the file, migration verifies the new unit, creates a
unique root-only mode 600 copy under
`/etc/systemd/jitsi-homelab.service.backup.*` and compares its contents.
Keep the printed backup path. If a reload fails after replacement,
inspect the installed file and use the saved copy to restore the previous
unit if needed, then run `sudo systemctl daemon-reload`. These unit backups
are independent of the deployment archives in `backups/`.

### During installation

```bash
./scripts/install.sh --enable-boot-recovery
./scripts/boot-recovery.sh test
```

The installer pulls pinned images and may recreate services. Use this
option during a planned install or when applying the new Compose health
checks. If setup fails after installation, fix the reported issue and
retry the standalone enable command. Running the installer without the
flag preserves existing boot settings. The installer flag selects start-only
recovery. Use migration to change an existing policy.

### Disable or troubleshoot the unit

Before a planned service shutdown, checkout move, restore or uninstall:

```bash
./scripts/boot-recovery.sh disable
```

Disable removes the matching managed unit and leaves containers and
Docker restart policies alone. Repeated enable and disable commands are
safe. A different unit, symlink or systemd override requires manual review
with `sudo systemctl cat jitsi-homelab.service`. Back up any custom unit
before deciding whether to migrate. The manager refuses to overwrite it.

## Reboot acceptance test

During a maintenance window with console access available, verify a
backup and record the working URL. After a successful unit test, reboot
with `sudo systemctl reboot`. Reconnect and enter the original checkout.
Before starting anything manually, run:

```bash
./scripts/boot-recovery.sh status
sudo journalctl -b -u jitsi-homelab.service --no-pager
./scripts/doctor.sh
./scripts/recover.sh --dry-run
```

Check that the journal shows success for this boot, all four services
are running, publications match and the preview proposes no changes.
With port repair enabled, add `--repair-ports` to the preview. The journal
line `Repairing missing publications once for` identifies a repair attempt.
Confirm it succeeded by checking the later port results and service exit
status. Healthy boots need no recreation. Historical bind errors can
remain visible after recovery.

On failure, check `sudo journalctl -b -u docker --no-pager -n 200` and
collect diagnostics before retrying. Test public HTTP and HTTPS from a
separate network, sign in with the existing host account and verify a
three-client audio, video and screen sharing session.
