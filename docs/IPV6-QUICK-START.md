# Public IPv6 Jitsi — installation and manual testing

This walkthrough takes a fresh Linux machine from public IPv6 networking to a working Jitsi Meet deployment with authenticated hosts, guests and HTTPS. It also works alongside an existing Jitsi or MDAD server on another machine with its own public IPv6 address.

You need a supported Linux distribution, administrator access, a domain you control, access to the router, and a globally routable IPv6 address on the new machine. IPv4-only guests require additional dual-stack connectivity. All addresses, domains and usernames in this guide are examples.

The project handles Docker installation, the Jitsi Compose stack, persistent storage, generated credentials, automatic certificates and maintenance. You configure the domain, router, host firewall and meeting host account, then verify the deployment from another device.

Use a Bash shell for the following commands. If your default shell is different, enter Bash first with `bash`.

## 1. Find the new machine's public IPv6 address

On the machine that will run Jitsi:

```bash
ip -6 address show scope global
ip -6 route show default
```

Select a stable, globally routable IPv6 address assigned to this machine. Public IPv6 addresses generally begin with `2` or `3`. Avoid link-local addresses beginning with `fe80:`, private addresses beginning with `fc` or `fd`, and addresses marked `temporary`. Make sure you have an IPv6 default route.

**If there is no globally routable address on the machine, stop here.** An address beginning with `fe80:` is link-local. It cannot be used as the public AAAA value or as a Docker port binding. The router having its own public IPv6 address is insufficient; the LAN needs a delegated IPv6 prefix and the machine must obtain an address from it (typically through router advertisements/SLAAC or DHCPv6). Check the router's IPv6 LAN settings and the machine's network configuration before continuing.

Save the address and your intended hostname as temporary shell variables:

```bash
read -rp "Public IPv6 address: " JITSI_IPV6
read -rp "Jitsi domain: " JITSI_DOMAIN
```

Enter the full address without brackets or a `/64` suffix, and the domain without `https://` (for example, `jitsi.example.com`). Keep the same Bash session for the next steps, or enter the variables again in a new session.

If any of the diagnostic tools used below are missing, install them on your maintained system:

**CachyOS / Arch**

```bash
sudo pacman -S --needed bind curl
```

**Debian / Ubuntu / Mint**

```bash
sudo apt update
sudo apt install dnsutils curl
```

## 2. Configure your DNS provider

In your DNS provider's dashboard, add this record for the new deployment. The sample zone is `example.com`.

| Setting | Value |
|---|---|
| Type | `AAAA` |
| Name | `jitsi` |
| IPv6 address | The new machine's public IPv6 address |
| Proxy status (Cloudflare) | DNS only (gray cloud) |
| TTL | Auto or provider default |

If your connection has no reachable public IPv4 address, leave this hostname without an A record. Leave an existing MDAD deployment's records in place. Both Jitsi domains can use standard ports when their AAAA records point to distinct public IPv6 addresses assigned to the respective servers.

Wait for DNS to update, then verify:

```bash
dig +short AAAA "$JITSI_DOMAIN"
dig +short A "$JITSI_DOMAIN"
```

The first command should return your new machine's globally routable address. The second should be empty for an IPv6-only deployment. Address compression can make equivalent IPv6 addresses look different.

If the server's normal DNS lookup is empty, check the variable and query a public resolver directly from the same machine:

```bash
printf 'Domain: %s\n' "$JITSI_DOMAIN"
dig @2606:4700:4700::1111 AAAA "$JITSI_DOMAIN" +noall +comments +answer +authority
```

If outbound IPv4 works, you can also query `dig @1.1.1.1 AAAA "$JITSI_DOMAIN"`. Compare the answer against `ip -6 address show scope global`. If DNS returns `fe80:`, a private `fc`/`fd` address or no usable answer, correct the AAAA record and wait for cached DNS results to expire before proceeding. A separate client network is needed later for the reachability test, not for a basic DNS lookup.

## 3. Configure your router

In your router's IPv6 firewall, port sharing or inbound access settings, select the new machine or specify its exact global IPv6 address. Router interfaces differ, but the required rules are the same.

| Name | Protocol | Public port | Destination port | Purpose |
|---|---|---:|---:|---|
| Jitsi HTTP | TCP | 80 | 80 | Certificate issuance and renewal; HTTP redirect |
| Jitsi HTTPS | TCP | 443 | 443 | Web UI and signaling |
| Jitsi Media | UDP | 10000 | 10000 | Audio and video |

IPv6 normally uses inbound firewall allowances without IPv4-style NAT port forwarding. Leave the existing MDAD machine's rules and necessary ICMPv6 traffic in place. You do not need to expose Prosody, Jicofo or Videobridge management ports.

See [Networking](NETWORKING.md#running-beside-an-existing-jitsi-or-mdad-installation) for additional examples when sharing a network with an existing Jitsi deployment.

## 4. Configure UFW

Install UFW if it is missing and your host uses UFW as its firewall.

**CachyOS / Arch**

```bash
sudo pacman -S --needed ufw
```

**Debian / Ubuntu / Mint**

```bash
sudo apt update
sudo apt install ufw
```

Check IPv6 support:

```bash
grep '^IPV6=' /etc/default/ufw
```

The expected setting is `IPV6=yes`. If necessary, edit it using:

```bash
sudo nano /etc/default/ufw
```

Add the three destination-specific rules:

```bash
sudo ufw allow proto tcp from ::/0 to "$JITSI_IPV6" port 80
sudo ufw allow proto tcp from ::/0 to "$JITSI_IPV6" port 443
sudo ufw allow proto udp from ::/0 to "$JITSI_IPV6" port 10000
```

If you administer the machine remotely, preserve SSH access from your management network on its actual SSH port before enabling or reloading the firewall. Enable the firewall from a session with safe access to the machine and verify its rules:

```bash
sudo ufw enable
sudo ufw reload
sudo ufw status numbered
```

On Arch-based systems, ensure the service also starts at boot:

```bash
sudo systemctl enable ufw.service
```

Docker's published bridge ports can bypass ordinary UFW input rules; the upstream router firewall and binding addresses also determine reachability. See [Docker-aware filtering](NETWORKING.md#docker-aware-filtering) for additional source restrictions.

## 5. Obtain and prepare the project

Clone the project on the new machine:

```bash
git clone https://github.com/muhannadnouri/jitsi-linux-homelab.git
cd jitsi-linux-homelab
```

If you received the `jitsi-linux-homelab.tar.gz` project archive instead, transfer it to the new machine and run:

```bash
tar -xzf jitsi-linux-homelab.tar.gz
cd jitsi-linux-homelab
```

If you already have the source directory, enter it directly. Create the private configuration file once:

```bash
test -e .env || install -m 600 .env.example .env
nano .env
```

## 6. Configure `.env`

In the existing file, replace the corresponding keys with the values below. Substitute your actual IPv6 address, DNS hostname and certificate contact email. `2001:db8:50::10` is reserved for documentation and will not work as your server address.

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

Use brackets for the web and media bind addresses. Keep `JVB_ADVERTISE_IPS` unbracketed. Make sure `DISABLE_HTTPS=0` and `LETSENCRYPT_ACME_SERVER=letsencrypt` remain configured. Uncomment the certificate domain and email settings if needed.

Keep the authentication and guest settings:

```dotenv
ENABLE_AUTH=1
AUTH_TYPE=internal
ENABLE_GUESTS=1
ENABLE_LOBBY=1
```

The installer generates the two internal service passwords automatically on a fresh deployment. Keep `.env` and its secrets when reinstalling or updating. The other defaults can remain as supplied.

## 7. Install Jitsi

From the project directory, run:

```bash
./scripts/install.sh
```

The installer prepares Docker and Compose if missing, validates the settings, creates private storage, generates missing service credentials, pulls the pinned images and starts the four services. The web service obtains a Let's Encrypt certificate when the domain and TCP port 80 are reachable. Keep TCP 80 reachable for renewal, too. See [Let's Encrypt IPv6 support](https://letsencrypt.org/docs/ipv6-support/).

## 8. Verify the containers and Docker IPv6 network

```bash
sudo docker compose ps
```

All four services should be running: `web`, `prosody`, `jicofo` and `jvb`.

Verify that the Compose network has IPv6 enabled:

```bash
sudo docker network inspect jitsi-linux-homelab_meet.jitsi \
  --format '{{.EnableIPv6}}'
```

Expected result:

```text
true
```

Inspect the logs if a container is restarting, exited or waiting for a certificate:

```bash
sudo docker compose logs --tail=80 web prosody jicofo jvb
```

Startup status alone does not establish that video calls work.

## 9. Test your public HTTPS address

On the new server:

```bash
curl -6 -I "https://$JITSI_DOMAIN"
```

Repeat from an IPv6-capable device on a different network (enter the domain variable again if needed). Open the actual Jitsi URL in a browser. The site should load over HTTPS with a valid, trusted certificate, without accepting a certificate warning.

A phone using mobile data with Wi-Fi disabled is a useful external test, provided the mobile network has IPv6.

## 10. Create your first meeting host

From the project directory, create a host account:

```bash
sudo docker compose exec prosody prosodyctl \
  --config /run/prosody/config/prosody.cfg.lua \
  adduser host@meet.jitsi
```

Choose a strong password at the interactive prompt. Replace `host` with your desired username. The internal domain `meet.jitsi` remains the same regardless of your public domain.

When Jitsi prompts you to sign in to start a meeting, use your host username and password. See [Security and host accounts](SECURITY.md) for account management and meeting protections.

## 11. Test an actual meeting

Use three participants, with at least one joining from an external IPv6-capable network. Use a new test room name so existing sessions do not affect the authentication test.

| Test | Expected result |
|---|---|
| Unauthenticated guest attempts to start a new room | Guest must wait for an authenticated host |
| Authenticated host starts a room | Room opens successfully |
| Guest joins the active room | Success after admission, if required |
| Three participants enable cameras | Everyone can see everyone else |
| Three participants enable microphones | Everyone can hear everyone else |
| Screen sharing | Shared content is visible to the other participants |
| Lobby admission | Moderator can admit intended guests |
| Existing MDAD Jitsi deployment, if present | Still works independently |

To monitor the Videobridge during the call:

```bash
sudo docker compose logs -f jvb
```

Press Ctrl+C to exit the live logs. Confirm actual bidirectional audio and video between participants. A successful website request or a two-person call alone is insufficient for validating a multi-party conference.

If the page works but calls fail, check the advertised public IPv6 address, UDP 10000 on the router and the IPv6 Docker network. See [Troubleshooting](TROUBLESHOOTING.md).

## 12. Test persistence and backup

End the test meeting before running maintenance. Create a backup:

```bash
./scripts/backup.sh
```

The backup briefly stops running Jitsi services and resumes them when finished. Check the archive:

```bash
ls -lh backups/
stat -c '%a %n' backups/*.tar.gz
```

Each backup archive should have mode `600`. Keep backups private because they contain secrets, certificate keys and meeting host account data.

Recreate the project containers:

```bash
sudo docker compose up -d --force-recreate
sudo docker compose ps
```

After startup, confirm that HTTPS still works, the existing host account still authenticates and a new multi-participant test meeting succeeds. Follow the [maintenance guide](CONFIGURATION.md) for restoring a backup, rehearsing recovery and applying future releases.

## Completion

The deployment passes manual acceptance when public DNS resolves correctly, trusted HTTPS works from an unrelated IPv6 network, authentication and guest access work, three participants can exchange audio/video and screen sharing, and credentials and TLS survive recreation. If applicable, verify both this and the existing MDAD deployment separately.

An IPv6-only deployment is accessible to IPv6-capable clients. Serving IPv4-only clients requires separately reachable dual-stack infrastructure for both web traffic and media.
