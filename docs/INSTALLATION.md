# Installation

## Supported hosts

| Family | Supported installer targets |
|---|---|
| Arch | Arch Linux, CachyOS |
| Debian | Debian, Ubuntu, Linux Mint (including recognized Debian-based Mint releases) |

Use a supported, maintained release of your distribution and a CPU architecture supported by the pinned Jitsi images. A recent 64-bit system, systemd, several GiB of available memory, sufficient disk space and a reliable network connection are practical starting requirements. Capacity depends on the number of participants, media quality and bandwidth. The scripts require Bash, Python 3, `flock`, `ss`, Docker Engine and Docker Compose v2 or newer with `up --wait` support.

Prepare the OS with the normal update procedure. On Arch/CachyOS, keep the system fully updated (`sudo pacman -Syu`) before installing packages. Debian/Ubuntu/Mint use `sudo apt update` and normal distribution updates.

## Set up

Follow the [step-by-step IPv6 installation and manual testing walkthrough](IPV6-QUICK-START.md) for a fresh IPv6-only server, the [public Quick start](../README.md#quick-start--public-https) for IPv4/dual-stack deployment, or the [LAN setup](NETWORKING.md#trusted-lan).

1. Clone `https://github.com/muhannadnouri/jitsi-linux-homelab.git` into its own directory on the server.
2. Create `.env` from `.env.example` once, then configure the domain, TLS and media addresses.
3. Run `./scripts/install.sh` as your normal administrator account. The script uses `sudo` for system packages, Docker access or required storage ownership when necessary.
4. Create a [meeting host account](SECURITY.md#create-a-meeting-host).
5. Work through the [acceptance checklist](TROUBLESHOOTING.md#acceptance-checklist).

The installer first tries existing Docker and Compose. Arch uses distro packages. Apt distributions try compatible packages from their existing repositories and may use Docker's signed repository when those packages are unavailable and the Debian/Ubuntu base is recognized. The script aborts if apt would remove existing packages. Docker's upstream repository does not officially support derivatives such as Mint, so the installer uses the appropriate Ubuntu or Debian base where identifiable. See [Docker Engine installation](https://docs.docker.com/engine/install/) for manual installation.

### Inspect the deployment

```bash
sudo docker compose ps
sudo docker compose logs --tail=60 web prosody jicofo jvb
```

Run these commands from the project directory. If your account already has Docker access, `sudo` is optional. Membership in the Docker group grants root-equivalent access.

If the public setup fails to start, check [Troubleshooting](TROUBLESHOOTING.md). Docker/Compose setup, root-owned package management and network reachability will vary by machine. Avoid starting another copy of this Compose project on the same host.

After installation, run `./scripts/doctor.sh` and review [optional systemd boot recovery](RECOVERY.md#optional-systemd-boot-recovery).

To opt in at install time, use `./scripts/install.sh --enable-boot-recovery`.
On an existing deployment, use `./scripts/boot-recovery.sh enable` without
reinstalling. Review the account prerequisites above the [enable and test
commands](RECOVERY.md#optional-systemd-boot-recovery) first.
