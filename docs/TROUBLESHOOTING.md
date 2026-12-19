# Troubleshooting

## Quick checks

From the project directory:

```bash
sudo docker compose ps
sudo docker compose logs --tail=80 web prosody jicofo jvb
sudo ss -lntup
```

Logs may contain network addresses, names or meeting details. Redact before sharing.

| Symptom | Check |
|---|---|
| Installer cannot access Docker | Engine is running; correct local socket access; Compose plugin is available |
| Installer reports a port in use | Check existing listeners and containers; adjust this project's bind addresses or use the shared proxy setup |
| Docker fails to bind a `fe80:` IPv6 address, or the installer rejects a link-local address | Run `ip -6 address show scope global`; set both bind addresses and the advertised media address to a routable IP assigned to the server. Correct the AAAA record, router and firewall rules. |
| `dig +short AAAA` returns nothing | Check that the domain variable is set, compare the configured resolver with a public resolver, and verify the AAAA record. See [IPv6 DNS setup](IPV6-QUICK-START.md#2-configure-your-dns-provider). |
| HTTPS certificate issuance fails | Correct public A/AAAA records, router/cloud access to TCP 80, configured contact email and domain |
| Browser reports untrusted certificate | Actual public/trusted full chain and `PUBLIC_URL`; self-signed certificates are for local tests |
| Mobile client cannot connect | Verify trusted TLS, DNS and external reachability from the mobile network |
| Joining a room loops or authentication fails | Host account exists, correct internal credentials, Prosody/Jicofo logs and WebSocket proxy forwarding |
| Website works but calls lack media | UDP 10000 forwarding or IPv6 firewall allowance and correct `JVB_ADVERTISE_IPS` including mapped external ports |
| Works with two, fails with three | Verify JVB with three clients, especially if P2P was enabled |
| Works on LAN but not outside | Check public DNS, WAN IP/CGNAT, host/router firewalls and correct media route |
| IPv6 guests work but IPv4 guests cannot join | Check A/AAAA, actual IPv4 reachability and dual-stack media/TURN availability |
| Permission denied in Jitsi containers | Required bind mounts must be writable by UID/GID 1000; check ownership and rerun installer |

### Test addresses and TLS

From outside the LAN, resolve the hostname and check HTTPS over the configured address family using `dig` and `curl` (replace the example hostname):

```bash
dig +short A jitsi.example.com
dig +short AAAA jitsi.example.com
curl -4 -I https://jitsi.example.com
curl -6 -I https://jitsi.example.com
```

An unconfigured family is expected to fail. For an IPv6-only host, test from another IPv6 network. Check the actual WAN/global address, not the Docker container's private address. HTTP/HTTPS success alone does not validate UDP media. During a real three-client call, inspect JVB logs and the clients' connection statistics for actual audio/video packet flow.

## Acceptance checklist

Use a test room and fictional account names. From the machine where Jitsi is actually deployed:

- [ ] All four services are running and service logs are free of persistent startup failures.
- [ ] The configured domain resolves to the intended public IPv4 and/or IPv6 address. HTTPS succeeds without certificate errors on a separate device.
- [ ] The administrator creates a meeting host account and can authenticate.
- [ ] A guest in a separate browser session cannot start a new room before a host authenticates. After the host starts the room, invited guests can join. Test the lobby, room password and moderator actions.
- [ ] Three clients on separate devices or browser sessions can exchange bidirectional audio and video; screen sharing works. Check each client hears and sees the other two participants.
- [ ] At least one participant joins from a different network (for example, mobile data with Wi-Fi disabled). For dual stack, repeat with IPv4 and IPv6 clients. For IPv6-only, use a confirmed IPv6-capable remote client.
- [ ] Recreate containers during a maintenance window using `sudo docker compose up -d --force-recreate` and verify the host account and TLS certificate still work.
- [ ] Run the backup script. Verify the resulting archive exists with mode 600. Rehearse restoration of a test deployment before relying on the backup.
- [ ] If an existing Jitsi/MDAD server shares your network, verify both domains and both meetings independently.

CI checks configuration, scripts and simulated deployment/maintenance behavior. This acceptance checklist verifies real Docker startup, network routing, authentication and WebRTC on your host.
