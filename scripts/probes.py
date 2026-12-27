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


def published(services, name, bindings):
    for service, protocol, address, port, target in configured_ports(services):
        if service != name:
            continue
        mappings = bindings.get(f"{target}/{protocol}") or []
        if not any(int(item["HostPort"]) == port and
                   ipaddress.ip_address(item["HostIp"]) == ipaddress.ip_address(address)
                   for item in mappings):
            print("FAIL", name, protocol, port, "publication differs from configuration")
            return False
    return True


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
            print("Recent log hint:", advice)


if __name__ == "__main__":
    try:
        action = sys.argv[1]
        if action == "hints":
            hints(sys.stdin.read())
        else:
            services = json.load(sys.stdin)["services"]
            if action == "published":
                sys.exit(0 if published(services, sys.argv[2], json.loads(sys.argv[3])) else 1)
            checks = {"storage": storage, "addresses": addresses, "dns": dns, "frontend": frontend}
            sys.exit(0 if checks[action](services) else 1)
    except (OSError, ValueError, KeyError, TypeError):
        sys.exit(1)
