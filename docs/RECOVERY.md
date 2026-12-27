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

Recovery takes the maintenance lock, validates ownership and configuration,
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

## Optional systemd boot recovery

Docker's existing restart policy remains the default. Enable this one-shot
unit only on machines where all four services should run after every boot.
It waits up to 30 two-second intervals for configured addresses and checks
readiness up to 12 times. The unit has a four-minute overall timeout and
does not run a continuous watchdog.

Use an existing trusted deployment account with direct Docker access and
UID 1000 for access to private mounts. Docker access is root-equivalent.
The sample disables privilege escalation, so an account requiring sudo
should use manual recovery instead. Do not grant additional permissions
just to enable the unit. Keep the checkout writable only by trusted admins.

```bash
sudo install -m 0644 systemd/jitsi-homelab.service /etc/systemd/system/
sudoedit /etc/systemd/system/jitsi-homelab.service
```

Replace `jitsi-admin` and both occurrences of `/opt/jitsi-linux-homelab`
with the account and absolute checkout path. After reviewing the dry run,
test the unit. Starting it performs recovery immediately.

```bash
sudo systemd-analyze verify /etc/systemd/system/jitsi-homelab.service
sudo systemctl daemon-reload
sudo systemctl start jitsi-homelab.service
sudo journalctl -b -u jitsi-homelab.service --no-pager
sudo systemctl enable jitsi-homelab.service
```

A successful one-shot returns to inactive. Check the journal and exit
status. Before planned shutdown of services, moving the checkout, restore
or uninstall, disable boot recovery with
`sudo systemctl disable --now jitsi-homelab.service`. To remove it, delete
only that installed unit file and run `sudo systemctl daemon-reload`.

## Reboot acceptance test

During a maintenance window with console access available, verify a backup,
record the working URL and run doctor. Reboot the server. Before manually
starting services, inspect the current boot journal for Docker and the
optional unit. Repeat status and doctor. Verify both public ports from
another network, sign in with the existing host account, verify the TLS
certificate and test a three-client meeting. Run recovery again and confirm
it lists no stopped or missing services. Investigate any repeat failures
before relying on unattended startup.
