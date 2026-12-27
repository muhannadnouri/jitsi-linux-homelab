# Configuration and maintenance

## Environment settings

Keep `.env` private (`chmod 600 .env`). It is a Docker Compose dotenv file. The scripts use Compose's parser and never execute it as a shell program.

| Setting | Purpose |
|---|---|
| `PUBLIC_URL` | Full HTTPS origin used by clients, including a nonstandard port |
| `WEB_BIND_ADDRESS` | Host IP for HTTP/HTTPS listeners |
| `HTTP_PORT`, `HTTPS_PORT` | Host web ports, default 8000 and 8443 |
| `MEDIA_BIND_ADDRESS` | Host IP for UDP media listener |
| `JVB_PORT` | Host and container UDP media port, default 10000 |
| `DOCKER_IPV6` | Set `true` for IPv6 on the project bridge network |
| `JVB_ADVERTISE_IPS` | Comma-separated media IPs the clients can reach |
| `JVB_DISABLE_STUN` | Set to `1` to use explicit media IP configuration |
| `ENABLE_P2P` | Default `0` to route meetings through your Videobridge |
| `ENABLE_GUESTS` | `1` permits invited unauthenticated attendees, `0` requires accounts |
| `ENABLE_LETSENCRYPT` | `1` enables built-in ACME issuance and renewal |
| `LETSENCRYPT_LISTEN_IPV6` | `1` for built-in ACME with IPv6 web bindings; empty for IPv4-only |
| `LETSENCRYPT_DOMAIN`, `LETSENCRYPT_EMAIL` | Domain and contact email for ACME |
| `DISABLE_HTTPS` | `1` only when a trusted external HTTPS proxy terminates TLS |
| `JICOFO_AUTH_PASSWORD`, `JVB_AUTH_PASSWORD` | Private service credentials generated on initial installation |

See [Networking](NETWORKING.md) for complete mode-specific examples. Keep `ENABLE_AUTH=1` and `AUTH_TYPE=internal`. Host and service passwords are separate. Existing service passwords must be preserved even after container removal.

## Persistent storage

| Path | Contents |
|---|---|
| `config/web`, `config/prosody`, `config/jicofo`, `config/jvb` | Service configuration inputs and custom certificates |
| `config/storage/prosody` | Meeting host accounts and Prosody persistent data |
| `config/storage/web` | TLS certificates, ACME keys and related web state |
| `config/storage/transcripts`, `config/tmp` | Other upstream bind mount paths |
| `.env` | Private settings and service credentials |
| `backups/` | Local private backup archives and previous restore state |

This release uses unprivileged UID/GID 1000 containers, read-only container filesystems and runtime configuration under `/run`. The installer creates the necessary bind mount paths with private permissions and UID/GID 1000 ownership. If your administrator UID differs, use `sudo` where needed to read or edit the service directories. Use real files and directories under `config/` (links or special files are rejected by backups).

## Change configuration

Edit `.env` and run `./scripts/install.sh` again. Compose recreates services when required. Use `sudo docker compose logs --tail=60` for diagnosis. Preserve service secrets and certificate material.

## Back up

```bash
./scripts/backup.sh
```

The script stops the currently running project services while it archives `config/`, `.env` and `compose.yaml`, then resumes that same set. It removes incomplete archives and attempts to resume service even if copying fails. The archive is owned by the invoking administrator with mode `600`, in a mode `700` directory. Keep a separately protected off-host copy and test restore regularly.

## Update and rollback

1. Inspect [Jitsi release notes](https://github.com/jitsi/docker-jitsi-meet/releases) for migration and permission changes.
2. Run `./scripts/backup.sh` before modifying `compose.yaml` and record the archive path.
3. Review the new upstream Compose file against our adapted file. Carry forward the project-local bind mounts, explicit host bindings, internal authentication, private defaults and removed management port mappings. Pin each of the four `ghcr.io/jitsi` images to the same exact new stable tag.
4. Adjust `.env.example` and storage paths if upstream changed them. Retain the actual `.env` and its secrets.
5. Run `./scripts/update.sh`, which validates the prepared configuration, makes another state backup, pulls the configured images and applies them. Run the [acceptance checklist](TROUBLESHOOTING.md#acceptance-checklist).

If the upgrade fails, use the archive made in step 2 to restore the matching previous Compose file, state and credentials. Review any release-specific migration notes first. Use the original pre-edit archive for rollback because the backup taken during update contains the already-edited Compose file.

## Restore

```bash
./scripts/restore.sh backups/<archive>.tar.gz
./scripts/install.sh
```

Only use archives you created and trust. The restore script first extracts and checks the archive in a private staging directory. It rejects links, unexpected paths, duplicate paths and invalid configuration, asks for confirmation, and removes the deployment's containers before replacing files. The prior files are retained under `backups/restore-*/previous/`. The restored service remains stopped until installation is explicitly run. Use the recorded previous archive or retained files to recover if necessary.

## Uninstall

If enabled, run `./scripts/boot-recovery.sh disable` first to remove the optional systemd unit.

```bash
./scripts/uninstall.sh
```

This removes this Compose project's containers and network. Local configuration, accounts, certificates, `.env` and backups stay available for another installation. Permanent data removal is a separate administrator action after checking backups and confirming exactly which files to delete. Never use system-wide Docker pruning as part of a Jitsi uninstall.

## Maintainer notes

The Compose manifest is intentionally kept close to the tagged upstream version. It changes image selection, host bindings, persistent mount roots, management-port publication, privacy defaults and opt-in IPv6. Review that small set of differences when moving to another release.

The shell scripts share a project lock and explicitly select the local Docker socket, Compose project name, project directory, dotenv and manifest. They inspect existing container labels before modifying them. This prevents a second checkout with the same project name from taking over an older deployment. Compose is the source of truth for dotenv interpolation; `scripts/project.py` checks its resolved model without printing secrets. It also checks host sockets and Docker's published bindings before startup.

The media bridge is separate from HTTPS signaling. In particular, an IPv6 public binding requires an IPv6-enabled Docker bridge because upstream JVB derives its internal IPv6 candidate address from the container's routing table. A shared web proxy does not replace the UDP route.

The archive helper allows regular files and directories only and stages restores before stopping services. Backup and restore retention are local by design: the operator controls off-host copying and permanent data deletion. Review archive and credential-handling changes with the supplied failure-path tests.

## Deployment recovery

See [recovery](RECOVERY.md) for diagnosis, safe startup, adoption of health checks on existing containers and disabling the optional boot unit before maintenance.
