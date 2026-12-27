#!/usr/bin/env python3
"""Validate Compose's resolved configuration without evaluating dotenv as shell."""
import ipaddress
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

SERVICES = {"web", "prosody", "jicofo", "jvb"}
PASSWORDS = ("JICOFO_AUTH_PASSWORD", "JVB_AUTH_PASSWORD")


def require(condition, message):
    """Turn failed invariants into a concise error without printing the resolved model."""
    if not condition:
        raise ValueError(message)


def get_passwords(services):
    """Read the authoritative service credentials from Prosody's resolved environment."""
    env = services["prosody"]["environment"]
    return {key: env.get(key) or "" for key in PASSWORDS}


def generate_passwords(config, root, existing):
    """Generate only missing credentials on fresh installs and replace dotenv atomically."""
    passwords = get_passwords(config["services"])
    missing = [key for key, value in passwords.items() if not value]
    if not missing:
        return
    require(not existing, "Existing deployment has missing service passwords. Restore its original .env.")
    env_path = root / ".env"
    text = env_path.read_text()
    for key in missing:
        # Compose already established that this variable is empty. Append an
        # overriding assignment without interpreting any other dotenv syntax.
        text += f"\n{key}={secrets.token_hex(32)}\n"
    with tempfile.NamedTemporaryFile(mode="w", dir=root, prefix=".env.", delete=False) as temp:
        try:
            temp.write(text)
            temp.close()
            os.replace(temp.name, env_path)
        finally:
            Path(temp.name).unlink(missing_ok=True)


def mounts(services, root):
    """Constrain all persistent bind mounts to real directories within this checkout."""
    config_dir = root / "config"
    require(config_dir.resolve() == config_dir, "config must be a real project directory.")
    paths = set()
    for service in services.values():
        for mount in service.get("volumes", []):
            require(mount["type"] == "bind", "Expected project-local bind mounts only.")
            source = Path(mount["source"])
            require(config_dir in source.parents and source.resolve() == source,
                    "All mounts must be real directories beneath config/.")
            paths.add(source)
            paths.update(p for p in source.parents if config_dir in p.parents)
    return sorted(paths, key=lambda p: (len(p.parts), str(p)))


def configured_ports(services):
    """Use normalized Compose mappings so IPv4 and bracketed IPv6 share one representation."""
    return [(name, port["protocol"], port["host_ip"], int(port["published"]), int(port["target"]))
            for name, service in services.items() for port in service.get("ports", [])]


def validate(config, root):
    """Check version, security, media and storage assumptions before any service is changed.

    Web TLS terminates in Jitsi or an explicitly bound private proxy backend; media is
    independent of HTTP and needs an advertised candidate for each enabled address family.
    """
    services = config["services"]
    require(set(services) == SERVICES, "Expected exactly the four Jitsi services.")
    tags = set()
    for name, service in services.items():
        match = re.fullmatch(rf"ghcr\.io/jitsi/{name}:(stable-\d+(?:-\d+)?)", service["image"])
        require(match, "Every service must use a pinned official Jitsi stable image.")
        tags.add(match[1])
        require(service.get("read_only") is True, "Expected read-only Jitsi containers.")
    require(len(tags) == 1, "All four Jitsi images must use the same release.")
    require(set(name for name, *_ in configured_ports(services)) == {"web", "jvb"},
            "Only web and JVB may publish ports.")
    ports = configured_ports(services)
    web_ports = [p for p in ports if p[0] == "web"]
    media_ports = [p for p in ports if p[0] == "jvb"]
    web_targets = {(p[1], p[4]) for p in web_ports}
    require(web_targets == {("tcp", 8000), ("tcp", 8443)}
            and len({p[3] for p in web_ports if p[4] == 8000}) == 1
            and len({p[3] for p in web_ports if p[4] == 8443}) == 1
            and all(sum(1 for p in web_ports if p[2] == address) == 2 for address in {p[2] for p in web_ports})
            and all(p[1] == "udp" for p in media_ports)
            and len({(p[3], p[4]) for p in media_ports}) == 1,
            "Publish the two web TCP ports and one JVB UDP port on each configured address.")
    require(len(set(ports)) == len(ports), "Duplicate published port.")
    for name, _, address, port, target in ports:
        bind = ipaddress.ip_address(address)
        setting = "WEB_BIND_ADDRESS" if name == "web" else "MEDIA_BIND_ADDRESS"
        # Docker cannot publish an unscoped IPv6 link-local address; public traffic
        # also cannot route to it. Keep loopback and private LAN addresses supported.
        require(not (bind.version == 6 and bind.is_link_local),
                f"{setting} is an IPv6 link-local address (fe80::/10). Use a routable address assigned to this host; see docs/IPV6-QUICK-START.md.")
        require(1 <= port <= 65535 and 1 <= target <= 65535, "Invalid published port.")
    mounts(services, root)

    web = services["web"]["environment"]
    prosody = services["prosody"]["environment"]
    focus = services["jicofo"]["environment"]
    require(web.get("ENABLE_AUTH") == prosody.get("ENABLE_AUTH") == focus.get("ENABLE_AUTH") == "1"
            and prosody.get("AUTH_TYPE") == "internal"
            and (prosody.get("PROSODY_AUTH_TYPE") or "internal") == "internal"
            and (focus.get("JICOFO_AUTH_TYPE") or "internal") == "internal"
            and (focus.get("JICOFO_ENABLE_AUTH") or "1") == "1", "Internal host authentication is required.")
    require(web.get("ENABLE_GUESTS") == prosody.get("ENABLE_GUESTS")
            and web.get("ENABLE_GUESTS") in {"0", "1"}, "ENABLE_GUESTS must be 0 or 1.")
    passwords = get_passwords(services)
    require(all(len(value) >= 16 for value in passwords.values())
            and len(set(passwords.values())) == 2,
            "Configure two distinct service passwords of at least 16 characters.")
    for service, key in (("jicofo", PASSWORDS[0]), ("jvb", PASSWORDS[1])):
        require(services[service]["environment"].get(key) == passwords[key], "Service passwords do not match.")

    url = urlsplit(web.get("PUBLIC_URL") or "")
    require(url.scheme == "https" and url.hostname and not url.username and not url.password
            and url.path in {"", "/"} and not url.query and not url.fragment, "Set PUBLIC_URL to an HTTPS origin.")
    # The public origin differs from the backend port only when a proxy terminates TLS.
    https_port = next(p[3] for p in web_ports if p[4] == 8443)
    if web.get("DISABLE_HTTPS") == "1":
        private_networks = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")]
        require(all(ipaddress.ip_address(p[2]).is_loopback or any(ipaddress.ip_address(p[2]) in n for n in private_networks) for p in web_ports),
                "With proxy TLS, bind web ports to loopback or an explicitly filtered private LAN IP.")
        require(web.get("ENABLE_LETSENCRYPT") != "1", "Proxy TLS and built-in ACME cannot both be enabled.")
    else:
        require((url.port or 443) == https_port, "PUBLIC_URL must include the published HTTPS port.")
    acme_ipv6 = web.get("Le_Listen_V6") or ""
    require(acme_ipv6 in {"", "1"}, "LETSENCRYPT_LISTEN_IPV6 must be 1 or empty.")
    if web.get("ENABLE_LETSENCRYPT") == "1":
        require(web.get("LETSENCRYPT_DOMAIN") == url.hostname and web.get("LETSENCRYPT_EMAIL")
                and {p[3] for p in web_ports} == {80, 443}, "ACME requires matching DNS, email and TCP 80/443.")
        # acme.sh 3.0.7 defaults to socat's socket family unless explicitly told to
        # listen on IPv6. Docker's IPv6 publish mapping targets the container IPv6.
        ipv6_web = any(ipaddress.ip_address(p[2]).version == 6 for p in web_ports)
        require(not ipv6_web or acme_ipv6 == "1",
                "Set LETSENCRYPT_LISTEN_IPV6=1 for built-in ACME with IPv6 web bindings.")
        require(ipv6_web or not acme_ipv6,
                "Leave LETSENCRYPT_LISTEN_IPV6 empty for IPv4-only web bindings.")
    jvb = services["jvb"]["environment"]
    advertised = (jvb.get("JVB_ADVERTISE_IPS") or "").split(",")
    for candidate in advertised:
        address, sep, port = candidate.strip().partition("#")
        ip = ipaddress.ip_address(address)
        require(not (ip.version == 6 and ip.is_link_local),
                "JVB_ADVERTISE_IPS contains an IPv6 link-local address (fe80::/10). Advertise a routable address reachable by participants.")
        require(not sep or port.isdigit() and 1 <= int(port) <= 65535, "Invalid advertised media port.")
    addresses = [ipaddress.ip_address(c.strip().partition("#")[0]) for c in advertised]
    for media_port in media_ports:
        bind = ipaddress.ip_address(media_port[2])
        if not bind.is_loopback:
            require(any(not ip.is_loopback and ip.version == bind.version for ip in addresses),
                    "Advertise a reachable media IP for each published address family.")
    # The upstream JVB derives its IPv6 local address inside the container for static ICE mappings.
    # Publishing an IPv6 host port alone is insufficient without a container IPv6 network.
    if any(ipaddress.ip_address(p[2]).version == 6 for p in ports):
        require(config["networks"]["meet.jitsi"].get("enable_ipv6") is True,
                "Set DOCKER_IPV6=true for IPv6 bindings.")
    return web["PUBLIC_URL"]


def overlapping(a, b):
    """Conservatively treat an unspecified IPv6 listener as possibly dual-stack."""
    if a in {"*", "::", ""} or b in {"*", "::", ""}:
        return True
    left, right = ipaddress.ip_address(a), ipaddress.ip_address(b)
    return left.version == right.version and (left == right or left.is_unspecified or right.is_unspecified)


def preflight(config, root, containers):
    """Compare every published host port. Owner identifiers stay on local stderr."""
    current = []
    for line in containers.splitlines():
        if not line.strip():
            continue
        project, directory, service, name, policy, bindings = json.loads(line)
        own = directory == str(root) and project == "jitsi-linux-homelab"
        for target, published in (bindings or {}).items():
            for binding in published or []:
                if binding["HostPort"]:
                    current.append((target.split("/")[1], binding["HostIp"], int(binding["HostPort"]),
                                    service if own else None, name, policy))
    sockets = []
    for protocol, flag in (("tcp", "-ltn"), ("udp", "-lun")):
        command = ["ss", "-H", flag, "-p"]
        lines = subprocess.check_output(command, text=True)
        for line in lines.splitlines():
            address, port = line.split()[3].rsplit(":", 1)
            if port.isdigit():
                owners = re.findall(r'"([\w.+-]+)",pid=(\d+)', line)
                sockets.append((protocol, address.strip("[]").split("%")[0], int(port), owners))
    conflicts = False
    for service, protocol, address, port, _ in configured_ports(config["services"]):
        label = f"{service} IPv{ipaddress.ip_address(address).version} {protocol.upper()} {port}"
        docker_binding = False
        for proto, ip, number, owner, name, policy in current:
            if (proto, number) != (protocol, port) or not overlapping(address, ip):
                continue
            docker_binding = True
            if owner != service:
                conflicts = True
                restart = policy if policy in {"always", "unless-stopped", "on-failure"} else "no"
                print("FAIL Current conflict", label, "another container, restart policy", restart)
                print("Local Docker owner", label, ascii(name), file=sys.stderr)
        if docker_binding:
            continue  # docker-proxy may implement the publication we just checked.
        for proto, ip, number, owners in sockets:
            if (proto, number) == (protocol, port) and overlapping(address, ip):
                conflicts = True
                print("FAIL Current conflict", label, "host listener")
                for process, pid in owners:
                    print("Local listener", label, ascii(process), "PID", pid, file=sys.stderr)
                if not owners:
                    print("Owner unavailable. Check sudo ss -lntup locally.")
    require(not conflicts, "Resolve current port conflicts before starting or recreating services.")


def main():
    """Dispatch small operations over the Compose JSON model received privately on stdin."""
    command, directory, *args = sys.argv[1:]
    root = Path(directory).resolve()
    config = json.load(sys.stdin)
    if command == "secrets":
        generate_passwords(config, root, args[0] == "yes")
    elif command == "validate":
        print(validate(config, root))
    elif command == "dirs":
        for path in mounts(config["services"], root):
            print(path)
    elif command == "ports":
        with os.fdopen(3) as bindings:
            preflight(config, root, bindings.read())
    else:
        raise ValueError("Unknown project command.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        # Configuration errors must not dump the Compose JSON or passwords.
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
