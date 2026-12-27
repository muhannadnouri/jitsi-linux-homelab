"""Local checks. Never print environment, log lines, hostnames or exception text."""
from contextlib import closing
import http.client
import ipaddress
import json
import re
import socket
import ssl
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from project import configured_ports, mounts


def storage(services):
    for path in mounts(services, Path.cwd()):
        info = path.stat()
        if (not path.is_dir() or (info.st_uid, info.st_gid) != (1000, 1000)
                or info.st_mode & 0o700 != 0o700):
            return False
    return True


def mappings(bindings):
    """Normalize Docker's host bindings, ignoring unexposed container ports."""
    if bindings is None:
        return set()
    if not isinstance(bindings, dict):
        raise ValueError("Invalid port table")
    result = set()
    for key, entries in bindings.items():
        target, protocol = key.split("/")
        if protocol not in {"tcp", "udp", "sctp"} or not 1 <= int(target) <= 65535:
            raise ValueError("Invalid Docker target")
        if entries is None:
            continue  # Docker lists exposed but unpublished ports as null.
        if not isinstance(entries, list):
            raise ValueError("Invalid bindings")
        for item in entries:
            host, port = item["HostIp"], item["HostPort"]
            if not isinstance(host, str) or not isinstance(port, str) or not 1 <= int(port) <= 65535:
                raise ValueError("Invalid host binding")
            result.add((int(target), protocol, ipaddress.ip_address(host or "0.0.0.0"), int(port)))
    return result


def publication_status(services, name, active, configured):
    expected = {(target, proto, ipaddress.ip_address(address), port)
                for service, proto, address, port, target in configured_ports(services)
                if service == name}
    actual = mappings(active)
    requested = mappings(configured)
    for target, proto, address, port in sorted(expected, key=str):
        entry = target, proto, address, port
        def describe(table):
            if entry in table:
                return "matches"
            if any(row[:2] == entry[:2] for row in table):
                return "different bind or port"
            return "missing"

        print("OK" if entry in actual else "FAIL", name, f"IPv{address.version}",
              f"{proto.upper()} {port} -> {target}",
              f"container config={describe(requested)}, active={describe(actual)}")
    for target, proto, address, port in sorted(actual - expected, key=str):
        print("FAIL", name, "unexpected active mapping", f"IPv{address.version}",
              f"{proto.upper()} {port} -> {target}")
    if requested != expected:
        print("WARN", name, "Docker creation settings differ from Compose. Review configuration changes.")
    if actual == expected:
        return 0
    # A strict subset excludes unexpected bindings and changes of address/port.
    if requested == expected and actual < expected:
        return 4
    return 3


def addresses(services):
    # Binding an ephemeral port checks usability even during IPv6 DAD.
    for address in {p[2] for p in configured_ports(services)}:
        ip = ipaddress.ip_address(address)
        with socket.socket(socket.AF_INET6 if ip.version == 6 else socket.AF_INET) as sock:
            sock.bind((address, 0))
    return True


def dns(services):
    host = urlsplit(services["web"]["environment"]["PUBLIC_URL"]).hostname
    resolved = {ipaddress.ip_address(r[4][0]) for r in socket.getaddrinfo(host, None)}
    for version, record in ((4, "A"), (6, "AAAA")):
        ips = {ip for ip in resolved if ip.version == version}
        bound = {ipaddress.ip_address(p[2]) for p in configured_ports(services) if p[0] == "web"}
        if ips:
            match = ips <= bound or any(ip.version == version and ip.is_unspecified for ip in bound)
            print(record, "matches bind" if match else "differs from bind (check NAT/proxy)")
        else:
            print(record, "absent")
    return True


def request(address, port, origin, tls, verify=True):
    # Connect only to the published address. Preserve Host and TLS SNI, never follow redirects.
    with closing(http.client.HTTPConnection(address, port, timeout=3)) as conn:
        conn.connect()
        if tls:
            context = ssl.create_default_context()
            if not verify:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            conn.sock = context.wrap_socket(conn.sock, server_hostname=origin.hostname)
            if verify:
                expiry = ssl.cert_time_to_seconds(conn.sock.getpeercert()["notAfter"])
                print("Trusted TLS certificate, days remaining:", int((expiry - time.time()) / 86400))
        conn.request("GET", "/", headers={"Host": origin.netloc})
        with conn.getresponse() as response:
            return response.status


def frontend(services):
    env = services["web"]["environment"]
    origin = urlsplit(env["PUBLIC_URL"])
    proxy = env.get("DISABLE_HTTPS") == "1"
    healthy = True
    for service, _, address, port, target in configured_ports(services):
        if service != "web":
            continue
        tls = target == 8443
        if tls and proxy:
            print("SKIP HTTPS terminated by external proxy")
            continue
        ip = ipaddress.ip_address(address)
        if ip.is_unspecified:
            address = "::1" if ip.version == 6 else "127.0.0.1"
        label = f"{'HTTPS' if tls else 'HTTP'} IPv{ip.version} port {port}"
        try:
            try:
                status = request(address, port, origin, tls)
            except ssl.SSLCertVerificationError:
                if env.get("ENABLE_LETSENCRYPT") == "1":
                    print("FAIL", label, "check ACME, trust, name and expiry")
                    healthy = False
                    continue
                print("WARN TLS unverified (expected for self-signed tests), check trust and expiry")
                status = request(address, port, origin, tls, verify=False)
            redirect = not tls and env.get("ENABLE_HTTP_REDIRECT") == "1"
            ok = status in (301, 302, 307, 308) if redirect else status == 200
            print("OK" if ok else "FAIL", label, status)
            healthy &= ok
        except (OSError, http.client.HTTPException) as error:
            print("FAIL", label, type(error).__name__, "check web logs and published ports")
            healthy = False
    return healthy


def hints(text):
    for pattern, advice in (
        ("cannot assign requested address|address not available", "Check address availability at boot"),
        ("address already in use|port is already allocated", "Check conflicting listeners"),
        ("permission denied", "Check storage and socket permissions"),
        ("rate limit|too many certificates", "Check ACME retry time before restarting"),
        ("authorization failed|invalid response from|acme.*error|certificat.*fail",
         "Check certificate authorization, DNS and public TCP 80"),
        ("no space left", "Check free disk space"),
    ):
        if re.search(pattern, text, re.I):
            print("Historical hint:", advice)
    # Only report the numeric host port from recognizable Docker bind errors.
    seen = set()
    for match in re.finditer(
            r"(?:bind for|failed to bind host port(?: for)?|listen (?:tcp|udp)6?) "
            r"(\[[0-9a-f:]+\]|[0-9.]+):(\d{1,5})\b", text, re.I):
        try:
            address = ipaddress.ip_address(match[1].strip("[]"))
        except ValueError:
            continue
        key = (address.version, int(match[2]))
        if key not in seen:
            seen.add(key)
            print("Historical bind error", f"IPv{key[0]}", "port", key[1])


if __name__ == "__main__":
    try:
        action = sys.argv[1]
        if action == "hints":
            hints(sys.stdin.read())
        else:
            services = json.load(sys.stdin)["services"]
            if action == "published":
                active, configured = json.loads(sys.argv[3])
                # Only a completed comparison can authorize a targeted repair.
                sys.exit(publication_status(services, sys.argv[2], active, configured))
            checks = {"storage": storage, "addresses": addresses, "dns": dns, "frontend": frontend}
            sys.exit(0 if checks[action](services) else 1)
    except (OSError, ValueError, KeyError, TypeError):
        sys.exit(1)
