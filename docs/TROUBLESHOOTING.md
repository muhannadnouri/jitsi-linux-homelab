# Troubleshooting

If HTTP and HTTPS both refuse connections after a reboot, [check all four services and preview recovery](RECOVERY.md) before changing anything.

## Quick checks

From the project directory:

```bash
sudo docker compose ps -a
sudo docker compose logs --tail=80 web prosody jicofo jvb
sudo ss -lntup
```

Logs may contain network addresses, names or meeting details. Redact before sharing.

| Symptom | Check |
|---|---|
| Both services started but Docker shows saved ports matching and active ports missing | [Preview bounded automatic repair](RECOVERY.md#automatic-repair-of-missing-publications) |
| Existing systemd unit differs | [Check compatibility and preview migration](RECOVERY.md#adopt-an-older-unit-and-enable-port-repair) |
| Running web or JVB with missing or different active port mappings | [Check conflicts and preview targeted recreation](RECOVERY.md#repair-a-running-container-with-incorrect-published-ports) |
| Installer cannot access Docker | Engine is running; correct local socket access; Compose plugin is available |
| Installer reports a port in use | Check existing listeners and containers; adjust this project's bind addresses or use the shared proxy setup |
| Docker fails to bind a `fe80:` IPv6 address, or the installer rejects a link-local address | Run `ip -6 address show scope global`; set both bind addresses and the advertised media address to a routable IP assigned to the server. Correct the AAAA record, router and firewall rules. |
| `dig +short AAAA` returns nothing | Check that the domain variable is set, compare the configured resolver with a public resolver, and verify the AAAA record. See [IPv6 DNS setup](IPV6-QUICK-START.md#2-configure-your-dns-provider). |
| HTTPS certificate issuance fails | Correct public A/AAAA records, router/cloud access to TCP 80, configured contact email and domain |
| ACME reports `Connection refused` on the public IPv6 address | Verify external TCP 80 with a temporary HTTP listener and confirm `LETSENCRYPT_LISTEN_IPV6=1` so the ACME listener inside the web container uses IPv6 |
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

## Diagnose failed certificate authorization

The web container can restart if certificate issuance fails. Stop just that service during diagnosis to avoid repeated production authorization failures:

```bash
sudo docker compose stop web
```

If Let's Encrypt reports a rate limit, observe the specified retry time. Verify the router and host IPv6 firewall independently of Docker using a temporary HTTP listener on the server's actual public address:

```bash
read -rp "Public IPv6 address: " probe_ipv6
probe_dir=$(mktemp -d)
printf 'Jitsi IPv6 probe OK\n' > "$probe_dir/probe.txt"
sudo python3 -m http.server 80 --bind "$probe_ipv6" --directory "$probe_dir"
```

Visit `http://jitsi.example.com/probe.txt` from a separate IPv6-capable network. Replace the hostname with yours. A successful test verifies inbound TCP 80 to the host; it does not verify the container listener. Press Ctrl+C to stop the probe before restarting Jitsi. For IPv6-only deployments with built-in ACME, verify `LETSENCRYPT_LISTEN_IPV6=1` in `.env`. If necessary, use the Let's Encrypt [staging environment](https://letsencrypt.org/docs/staging-environment/) while troubleshooting. Preserve existing certificate state.

If the probe succeeds on LAN but fails externally, check the router's actual rule for the server's non-temporary address. Some routers populate their destination dropdown from recently seen client addresses. See the [IPv6 networking guide](IPV6-QUICK-START.md) for selecting the correct address. For dedicated servers managed by NetworkManager, disabling temporary addresses in the server's wired profile and reapplying it can help; reconnect only that machine if its router registration remains stale.

## Acceptance checklist

Include the [reboot acceptance test](RECOVERY.md#reboot-acceptance-test) during scheduled maintenance.

Use a test room and fictional account names. Run the server checks on the
deployment host. Keep all three clients in the room at the same time for
the media test. Two clients can connect directly and bypass the video
bridge. Opening the site over HTTPS alone cannot verify UDP media.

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
