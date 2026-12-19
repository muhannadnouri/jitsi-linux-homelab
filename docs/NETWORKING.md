# Networking, ports and TLS

Choose one public address family before setting up the server. These examples use reserved documentation IPs and domains; replace them with your own values.

## Public IPv6 (including IPv6-only internet)

For the complete setup sequence and a real meeting test, see [Public IPv6 installation and manual testing](IPV6-QUICK-START.md).

1. Get the server's stable global IPv6 address with `ip -6 address show scope global`. Use a globally routable address assigned to the server, rather than an address beginning with `fe80:` or a private `fd` prefix. Prefer a stable server address over a temporary privacy address.
2. At your DNS provider, create an **AAAA** record for `jitsi.example.com` pointing directly to that address (for example, `2001:db8:50::10`). On Cloudflare, use DNS only (gray cloud) for this direct deployment. If you have no reachable public IPv4, omit the A record.
3. On your router, add inbound IPv6 firewall allowances, sometimes called IPv6 pinholes or IPv6 port sharing, to the server's exact global IPv6 address. Normal IPv6 routing uses firewall allowances without IPv4-style NAT port forwarding.
4. Set the host firewall rules below and configure `.env`.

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

Use brackets on the IPv6 host bindings. The advertised media IP has no brackets. The optional `#port` suffix belongs inside a quoted dotenv value, such as `JVB_ADVERTISE_IPS='2001:db8:50::10#10001'`.

The Compose project enables IPv6 on its bridge network when `DOCKER_IPV6=true`. Make sure the host and Docker Engine support IPv6. Modern Docker Engine can allocate a private IPv6 subnet for this bridge automatically. If changing the network's IPv6 setting on an existing installation, run `./scripts/uninstall.sh` first, then install again with the updated configuration. The uninstall retains state.

An IPv6-only server is publicly reachable by clients with working IPv6. IPv4-only guests may need a dual-stack server, or an explicitly configured dual-stack HTTPS and WebRTC media/TURN relay. A web-only reverse proxy does not make IPv6-only UDP media reachable by IPv4-only clients. Test on each network type you intend to support.

If your ISP changes the IPv6 prefix, update your server address/binding, router rule, AAAA record and advertised media address. Dynamic DNS alone does not update JVB configuration.

## Public IPv4

Use a reserved LAN address for the server, for example `192.168.50.10`. At the DNS provider, create an **A** record for `jitsi.example.com` pointing to your public WAN IPv4 address (example `203.0.113.10`). Use DNS only for the direct setup. Omit an AAAA record unless you also configure IPv6. See the README for the full [IPv4 configuration](../README.md#quick-start--public-https).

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

The router forwards external TCP 80 and 443 and UDP 10000 to the corresponding ports on the LAN address. Verify you have a reachable public WAN IPv4. If the router reports an address in `100.64.0.0/10` or a private address, you may be behind carrier-grade NAT or double NAT. Use a reachable IPv6 address, a public/dual-stack host or an appropriate tunnel that supports both web and UDP media. Router rules alone cannot solve upstream NAT. For home clients, split-horizon DNS pointing the same hostname to the LAN IP can help if the router lacks NAT loopback.

## Firewall and router

### Public rule table

| Protocol | Port | IPv4 router | IPv6 router |
|---|---:|---|---|
| TCP | 80 | Forward to server LAN IP port 80 | Allow inbound to server global IPv6 port 80 |
| TCP | 443 | Forward to server LAN IP port 443 | Allow inbound to server global IPv6 port 443 |
| UDP | 10000 | Forward to server LAN IP port 10000 | Allow inbound to server global IPv6 port 10000 |

No public rules are needed for Prosody, Jicofo management or Videobridge management. Preserve your existing router rules, including any external SSH access you intentionally use. For IPv6, allow necessary ICMPv6 traffic for normal networking and path MTU discovery.

### UFW — IPv4 only

```bash
sudo ufw allow proto tcp from 0.0.0.0/0 to 192.168.50.10 port 80
sudo ufw allow proto tcp from 0.0.0.0/0 to 192.168.50.10 port 443
sudo ufw allow proto udp from 0.0.0.0/0 to 192.168.50.10 port 10000
sudo ufw status numbered
```

### UFW — IPv6 only

Ensure `/etc/default/ufw` contains `IPV6=yes`. If you change that setting, reload the enabled firewall from a session with safe access (keep existing SSH rules). Apply destination-specific rules:

```bash
sudo ufw allow proto tcp from ::/0 to 2001:db8:50::10 port 80
sudo ufw allow proto tcp from ::/0 to 2001:db8:50::10 port 443
sudo ufw allow proto udp from ::/0 to 2001:db8:50::10 port 10000
sudo ufw status numbered
```

### UFW — both families

If you deliberately publish both address families and have IPv6 enabled in UFW, generic rules apply to both:

```bash
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow 10000/udp
sudo ufw status numbered
```

Confirm the expected IPv4 and `(v6)` entries. See the [UFW manual](https://manpages.ubuntu.com/manpages/noble/man8/ufw.8.html).

### Docker-aware filtering

Docker-published bridge ports can bypass ordinary UFW INPUT rules. The UFW commands above document the host firewall allowance, but Docker's published port and upstream router/cloud rules also determine reachability. Never assume a normal UFW deny rule alone blocks a Docker-published port.

For source-restricted deployment, use the host's Docker-aware firewall, such as the `DOCKER-USER` chain with Docker's iptables backend, or the equivalent forwarding filter for an nftables backend. Match the original destination and port when traffic is already DNATed. Do not flush existing Docker or MDAD firewall rules. For example, to permit a remote HTTPS proxy at `192.168.50.10` to access only the new server at `192.168.50.20` on backend port 8000, block other sources:

```bash
sudo iptables -I DOCKER-USER -p tcp -m conntrack --ctdir ORIGINAL \
  --ctorigdst 192.168.50.20 --ctorigdstport 8000 ! --ctorigsrc 192.168.50.10 -j DROP
```

Use the analogous `ip6tables` rule for an IPv6 LAN backend on the iptables backend. For example, with a private IPv6 proxy and backend:

```bash
sudo ip6tables -I DOCKER-USER -p tcp -m conntrack --ctdir ORIGINAL \
  --ctorigdst fd00:50::20 --ctorigdstport 8000 ! --ctorigsrc fd00:50::10 -j DROP
```

Use your normal firewall management to persist appropriate rules across reboots. Restrict a LAN-only deployment to trusted source subnets in the same way. Test from an allowed and disallowed client. For a public deployment, no source restriction is necessary on the three public service ports, but only those ports should be published or permitted upstream. See [Docker firewall behavior](https://docs.docker.com/engine/network/packet-filtering-firewalls/).

## Running beside an existing Jitsi or MDAD installation

Two hosts can use the same local port numbers independently. The issue is how external requests reach the intended host.

| Network | Existing server | New server | Can both use standard public ports? |
|---|---|---|---|
| Distinct public IPv6 | `jitsi-a.example.com` → `2001:db8:50::10` | `jitsi-b.example.com` → `2001:db8:50::20` | Yes. Allow TCP 80/443 and UDP 10000 to each IPv6 destination. |
| Shared public IPv4 NAT | `jitsi-a.example.com` → `203.0.113.10` | `jitsi-b.example.com` → `203.0.113.10` | Use one HTTPS reverse proxy and different external UDP media ports. |

### Shared IPv4 reverse proxy example

If MDAD already owns the router's TCP 80/443 and UDP 10000, leave those existing rules in place. Configure its existing reverse proxy (or another shared proxy) to terminate TLS for `jitsi-b.example.com` and route it to the new server's private HTTP backend at `192.168.50.20:8000`, including WebSocket signaling. Configure the new router UDP rule as external port **10001** → `192.168.50.20:10000`. The original Jitsi keeps UDP 10000.

New server `.env` settings:

```dotenv
PUBLIC_URL=https://jitsi-b.example.com
WEB_BIND_ADDRESS=192.168.50.20
HTTP_PORT=8000
HTTPS_PORT=8443
DISABLE_HTTPS=1
ENABLE_LETSENCRYPT=0
ENABLE_HTTP_REDIRECT=0
MEDIA_BIND_ADDRESS=192.168.50.20
JVB_PORT=10000
JVB_ADVERTISE_IPS='203.0.113.10#10001,192.168.50.20'
```

The new server's host firewall allows UDP 10000 and TCP 8000 from the proxy only (example UFW rules shown below). Use the Docker-aware source restriction above on the backend listener. No direct router rule should expose the backend HTTP port.

```bash
sudo ufw allow proto tcp from 192.168.50.10 to 192.168.50.20 port 8000
sudo ufw allow proto udp from 0.0.0.0/0 to 192.168.50.20 port 10000
```

A trusted private network or protected transport between proxy and backend is required when using HTTP. On the shared proxy, an Nginx HTTPS virtual host could use these location blocks (adapt to the existing MDAD proxy configuration and TLS settings):

```nginx
location / {
    proxy_pass http://192.168.50.20:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
}
location /xmpp-websocket {
    proxy_pass http://192.168.50.20:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_read_timeout 900s;
}
```

For a proxy on the Jitsi host itself, bind the web addresses to `127.0.0.1` and use `http://127.0.0.1:8000` as the upstream. The proxy needs its own trusted certificate and the domain should resolve to the proxy. UDP media goes to the new JVB directly via its proper router rule.

## Dual stack (IPv4 and IPv6)

Configure both the A and AAAA records and both sets of router/firewall rules. Use the public IPv4 example with `DOCKER_IPV6=true` and `LETSENCRYPT_LISTEN_IPV6=1` (for built-in ACME) and add the IPv6 bindings to each service's `ports` list in `compose.yaml` so the two web TCP ports and JVB UDP port are published on both host addresses:

```yaml
# Append these two entries under web.ports:
- '[2001:db8:50::10]:${HTTP_PORT:-8000}:8000'
- '[2001:db8:50::10]:${HTTPS_PORT:-8443}:8443'
# Append this entry under jvb.ports:
- '[2001:db8:50::10]:${JVB_PORT:-10000}:${JVB_PORT:-10000}/udp'
```

Set `JVB_ADVERTISE_IPS=203.0.113.10,192.168.50.10,2001:db8:50::10`. The installer validates that each published media address family has an advertised candidate. Verify HTTPS and media independently over both IPv4 and IPv6 before publishing both DNS records. If switching an existing bridge to IPv6, uninstall the project containers/network and reinstall with the updated config.

## Trusted LAN

Use a stable LAN address and a DNS name that resolves locally to it. For example:

```dotenv
PUBLIC_URL=https://jitsi.example.com:8443
WEB_BIND_ADDRESS=192.168.50.10
MEDIA_BIND_ADDRESS=192.168.50.10
JVB_ADVERTISE_IPS=192.168.50.10
ENABLE_LETSENCRYPT=0
```

Allow TCP 8443 and UDP 10000 from your trusted LAN. TCP 8000 is optional for HTTP redirects. Example UFW rules:

```bash
sudo ufw allow proto tcp from 192.168.50.0/24 to 192.168.50.10 port 8443
sudo ufw allow proto udp from 192.168.50.0/24 to 192.168.50.10 port 10000
```

Apply the corresponding Docker-aware forwarding restrictions and leave router WAN rules absent. For trusted LAN IPv6, use a stable ULA/global LAN address, brackets in bindings, `DOCKER_IPV6=true`, a local AAAA record, and restrict source rules to your trusted IPv6 prefix.

Use a certificate trusted by the connecting browsers and mobile clients. A private CA trusted on every client or a certificate obtained by DNS challenge can serve the internal hostname. Place real certificate files at `config/web/keys/cert.crt` (full chain) and `config/web/keys/cert.key`, with permissions allowing only the container UID 1000 to read them. Create the directory and files as needed before running the installer, and keep them private. The image copies the certificate material into its storage on startup. Self-signed certificates are for local smoke testing; mobile apps require trusted TLS.

## Certificate and media notes

Built-in ACME requires the public DNS name and reachable TCP port 80. With IPv6 web bindings, `LETSENCRYPT_LISTEN_IPV6=1` forces the bundled standalone ACME client to use an IPv6 listener; omit it on IPv4-only deployments. Use TCP 443 for the actual meetings. Preserve `config/storage/web` across deployments and avoid repeatedly requesting certificates. Test the DNS name from a different network before installation. The `LETSENCRYPT_USE_STAGING=1` option can help with initial ACME debugging; staging certificates are not trusted. Follow the upstream procedure for switching back to production certificates.

If direct UDP is blocked by a guest's network, consider configuring an external TURN relay that is reachable by those clients and by the server. TURN is optional and not included in the core stack. See the [official Jitsi Docker guide](https://jitsi.github.io/handbook/docs/devops-guide/devops-guide-docker/) for current TURN and NAT settings, and [Docker IPv6 networking](https://docs.docker.com/engine/daemon/ipv6/) for bridge support.
