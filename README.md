# Jitsi Meet Linux Homelab

Self-host Jitsi Meet on CachyOS, Arch Linux, Debian, Ubuntu or Linux Mint using the official Docker Compose stack. Create meetings with authenticated host accounts and invite guests through your own HTTPS domain.

## Quick start — public HTTPS

**Installing on a fresh IPv6-only machine?** Follow the [complete step-by-step IPv6 installation and manual testing guide](docs/IPV6-QUICK-START.md) from DNS and router setup through your first meeting and backup.

### 1. Prepare your domain and network

Use a Linux server with a stable address and inbound internet connectivity. Replace the example domain `jitsi.example.com` and documentation IPs. Choose your connection type:

| Public network | DNS provider | Router |
|---|---|---|
| IPv6 only | AAAA → server global IPv6 | Allow inbound IPv6 traffic to this server's address |
| IPv4 only | A → public WAN IPv4 | Forward ports to the server's reserved LAN IPv4 |
| Dual stack | A and AAAA | Configure both sets of rules |

At Cloudflare or a similar provider, use DNS-only records for the direct setup. IPv6-only hosting works for IPv6-capable guests. For IPv4-only guests, plan reachable dual-stack web and media infrastructure. See [DNS and router instructions](docs/NETWORKING.md#public-ipv6-including-ipv6-only-internet).

| Protocol | Public/router port | Server port | Purpose |
|---|---:|---:|---|
| TCP | 80 | 80 | ACME certificate issuance/renewal and HTTP redirect |
| TCP | 443 | 443 | Jitsi HTTPS and signaling |
| UDP | 10000 | 10000 | Audio/video media |

**IPv6-only UFW rules** (substitute your global IPv6 and ensure `/etc/default/ufw` contains `IPV6=yes`):

```bash
sudo ufw allow proto tcp from ::/0 to 2001:db8:50::10 port 80
sudo ufw allow proto tcp from ::/0 to 2001:db8:50::10 port 443
sudo ufw allow proto udp from ::/0 to 2001:db8:50::10 port 10000
sudo ufw status numbered
```

**IPv4-only UFW rules** (substitute your server's LAN IPv4):

```bash
sudo ufw allow proto tcp from 0.0.0.0/0 to 192.168.50.10 port 80
sudo ufw allow proto tcp from 0.0.0.0/0 to 192.168.50.10 port 443
sudo ufw allow proto udp from 0.0.0.0/0 to 192.168.50.10 port 10000
sudo ufw status numbered
```

Keep existing SSH access if you use it. Docker publishes its own ports and can bypass UFW's normal input rules. See [Networking](docs/NETWORKING.md#firewall-and-router) for Docker-aware filtering, NAT troubleshooting and reverse proxy setups. On a cloud server, also allow these ports in its security group.

### 2. Configure Jitsi

Clone the repository on your server and enter the project directory:

```bash
git clone https://github.com/muhannadnouri/jitsi-linux-homelab.git
cd jitsi-linux-homelab
test -e .env || install -m 600 .env.example .env
nano .env
```

Choose one configuration below. Set these existing keys in `.env` and add your real certificate contact email. Use only reachable addresses in `JVB_ADVERTISE_IPS`.

#### IPv6-only public server

Use the actual global IPv6 address assigned to your server (find it with `ip -6 address show scope global`). In this example, `2001:db8:50::10` is a documentation address.

```dotenv
PUBLIC_URL=https://jitsi.example.com
WEB_BIND_ADDRESS=[2001:db8:50::10]
HTTP_PORT=80
HTTPS_PORT=443
MEDIA_BIND_ADDRESS=[2001:db8:50::10]
JVB_PORT=10000
JVB_ADVERTISE_IPS=2001:db8:50::10
DOCKER_IPV6=true
ENABLE_IPV6=1
ENABLE_LETSENCRYPT=1
LETSENCRYPT_LISTEN_IPV6=1
LETSENCRYPT_DOMAIN=jitsi.example.com
LETSENCRYPT_EMAIL=host@example.com
ENABLE_HTTP_REDIRECT=1
```

#### IPv4 public server

Use the actual WAN IPv4 and the server's reserved LAN IPv4. `203.0.113.10` and `192.168.50.10` are examples.

```dotenv
PUBLIC_URL=https://jitsi.example.com
WEB_BIND_ADDRESS=192.168.50.10
HTTP_PORT=80
HTTPS_PORT=443
MEDIA_BIND_ADDRESS=192.168.50.10
JVB_PORT=10000
JVB_ADVERTISE_IPS=203.0.113.10,192.168.50.10
DOCKER_IPV6=false
ENABLE_LETSENCRYPT=1
LETSENCRYPT_DOMAIN=jitsi.example.com
LETSENCRYPT_EMAIL=host@example.com
ENABLE_HTTP_REDIRECT=1
```

For both families, see [dual stack](docs/NETWORKING.md#dual-stack-ipv4-and-ipv6). If another Jitsi or MDAD installation already shares your router, see [running beside an existing installation](docs/NETWORKING.md#running-beside-an-existing-jitsi-or-mdad-installation).

Only copy `.env.example` when creating a new deployment. Keep existing `.env` files and secrets on subsequent runs.

### 3. Install and create a meeting host

```bash
./scripts/install.sh
```

The installer checks the host, prepares Docker if needed, creates private storage and service passwords, pulls the pinned Jitsi images and starts the containers. With ACME enabled and reachable DNS/ports, the web container obtains and renews the HTTPS certificate.

Create your first meeting host account using the short [host account instructions](docs/SECURITY.md#create-a-meeting-host). Open `https://jitsi.example.com`, choose a room and sign in. Share its URL with your guests. Test with at least three participants using audio and video.

### What the setup handles

| Automated by this project | Administrator handles |
|---|---|
| OS detection and Docker/Compose dependency setup | Choose and prepare the server, update its OS |
| Pinned Jitsi web, Prosody, Jicofo and Videobridge deployment | Buy or control a domain, create DNS records |
| Private persistent storage and generated service secrets | Set `.env`, public/LAN IPs and certificate contact email |
| Internal authentication and guest access configuration | Create and manage meeting host accounts |
| Built-in ACME certificate issuance and renewal when enabled | Configure router port forwarding, host/cloud firewalls and verify external reachability |
| Install/update, backup, restore and uninstall scripts | Store off-host backups and choose future upgrade releases |
| Compose and startup checks | Verify actual multi-client meetings on LAN and internet |

The installer only opens the configured Docker listeners. Router, DNS and firewall changes are manual so you can use existing network infrastructure safely.

## Other deployment modes

- **Local smoke test** — the unmodified `.env.example` uses loopback and a self-signed HTTPS certificate. Use it to check initial service startup.
- **Trusted LAN** — set the actual LAN IP, local DNS name and a certificate trusted by your clients. Router forwarding is unnecessary.
- **Public reverse proxy** — use your existing HTTPS reverse proxy and configure media reachability separately.

See [Networking](docs/NETWORKING.md) for exact configurations.

## Maintenance

If HTTP and HTTPS refuse connections after reboot, start with [recovery and optional boot automation](docs/RECOVERY.md). Collect diagnostics before restarting services.

| Task | Command |
|---|---|
| Check local services and ports | `./scripts/status.sh` |
| Diagnose startup and connectivity | `./scripts/doctor.sh` |
| Save a private support report | `./scripts/diagnostics.sh` |
| Preview recovery | `./scripts/recover.sh --dry-run` |
| [Preview repair of a running web container with incorrect ports](docs/RECOVERY.md#repair-a-running-container-with-incorrect-published-ports) | `./scripts/recover.sh --dry-run --recreate web` |
| Start missing or stopped services | `./scripts/recover.sh` |
| Inspect services | `sudo docker compose ps` |
| Back up | `./scripts/backup.sh` |
| Apply a prepared release | `./scripts/update.sh` |
| Restore | `./scripts/restore.sh backups/<archive>.tar.gz` |
| [Enable optional systemd recovery](docs/RECOVERY.md#optional-systemd-boot-recovery) | `./scripts/boot-recovery.sh enable` |
| [Preview automatic repair of missing port mappings](docs/RECOVERY.md#automatic-repair-of-missing-publications) | `./scripts/recover.sh --dry-run --repair-ports` |
| [Preview migration to boot-time port repair](docs/RECOVERY.md#adopt-an-older-unit-and-enable-port-repair) | `./scripts/boot-recovery.sh migrate --dry-run --repair-ports` |
| Test recovery immediately | `./scripts/boot-recovery.sh test` |
| Inspect the boot unit | `./scripts/boot-recovery.sh status` |
| Disable and remove the managed unit | `./scripts/boot-recovery.sh disable` |
| Remove containers | `./scripts/uninstall.sh` |

Backup and restore preserve credentials, host accounts and TLS state. Read [Configuration and maintenance](docs/CONFIGURATION.md) before changing the pinned version. Archives are private and contain secrets.

## Documentation

- [Public IPv6 installation and manual testing](docs/IPV6-QUICK-START.md)
- [Installation](docs/INSTALLATION.md)
- [Configuration and maintenance](docs/CONFIGURATION.md)
- [Networking, ports and TLS](docs/NETWORKING.md)
- [Security and meeting host accounts](docs/SECURITY.md)
- [Troubleshooting and acceptance tests](docs/TROUBLESHOOTING.md)

## Stack and license

The four core services are pinned to `stable-11509-2`, using the corresponding [official Jitsi Docker release](https://github.com/jitsi/docker-jitsi-meet/releases/tag/stable-11509-2). The adapted Compose configuration is licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE) for attribution.
