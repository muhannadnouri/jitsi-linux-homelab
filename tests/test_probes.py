"""Deterministic network tests without public DNS, Docker or a live certificate."""
import io
import ssl
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import probes
import project


def services(address="127.0.0.1", **env):
    return {"web": {
        "environment": {"PUBLIC_URL": "https://meet.example.org", **env},
        "ports": [{"host_ip": address, "protocol": "tcp", "target": target, "published": port}
                  for target, port in ((8000, "80"), (8443, "443"))]
    }}


class ProbeTests(unittest.TestCase):
    @patch("probes.request")
    def test_redirect_and_proxy(self, request):
        request.side_effect = [301, 200, 200]
        self.assertTrue(probes.frontend(services("::", ENABLE_HTTP_REDIRECT="1")))
        self.assertEqual(request.call_args.args[:2], ("::1", 443))
        self.assertTrue(probes.frontend(services(DISABLE_HTTPS="1")))
        self.assertEqual(request.call_count, 3)

    @patch("probes.request")
    def test_both_refused_or_returning_errors(self, request):
        request.side_effect = [ConnectionRefusedError(), TimeoutError(), 500, 503]
        self.assertFalse(probes.frontend(services()))
        self.assertFalse(probes.frontend(services()))
        self.assertEqual(request.call_count, 4)

    @patch("probes.request")
    def test_acme_never_falls_back_to_insecure(self, request):
        request.side_effect = [200, ssl.SSLCertVerificationError("SECRET")]
        with redirect_stdout(io.StringIO()) as output:
            self.assertFalse(probes.frontend(services(ENABLE_LETSENCRYPT="1")))
        self.assertNotIn("SECRET", output.getvalue())
        self.assertEqual(request.call_count, 2)

    @patch("probes.socket.socket")
    def test_address_unavailable_then_ready(self, sock):
        bind = sock.return_value.__enter__.return_value.bind
        for address in ("192.0.2.1", "2001:db8::1"):
            bind.side_effect = [OSError(), None]
            with self.assertRaises(OSError):
                probes.addresses(services(address))
            self.assertTrue(probes.addresses(services(address)))
            bind.assert_called_with((address, 0))

    def test_malformed_tables_are_not_missing_ports(self):
        for entries in (False, "", {}, [{"HostIp": None, "HostPort": "80"}],
                        [{"HostIp": "127.0.0.1", "HostPort": "65536"}]):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                probes.mappings({"8000/tcp": entries})
        self.assertEqual(probes.mappings({"8000/tcp": None}), set())

    def test_missing_publications(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(probes.publication_status(services("2001:db8::2"), "web", {}, {}), 3)
        self.assertIn("IPv6 TCP 80 -> 8000", output.getvalue())
        self.assertIn("IPv6 TCP 443 -> 8443", output.getvalue())

    def test_active_and_saved_differ(self):
        bindings = {f"{target}/tcp": [{"HostIp": "2001:db8:0::2", "HostPort": port}]
                    for target, port in ((8000, "80"), (8443, "443"))}
        model = services("2001:db8::2")
        self.assertEqual(probes.publication_status(model, "web", bindings, bindings), 0)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(probes.publication_status(model, "web", None, bindings), 4)
        self.assertIn("container config=matches, active=missing", output.getvalue())
        partial = {"8000/tcp": bindings["8000/tcp"]}
        self.assertEqual(probes.publication_status(model, "web", partial, bindings), 4)
        self.assertEqual(probes.publication_status(model, "web", partial, partial), 3)
        extra = dict(bindings, **{"9000/tcp": [{"HostIp": "0.0.0.0", "HostPort": "9000"}]})
        self.assertEqual(probes.publication_status(model, "web", extra, bindings), 3)

    @patch("project.subprocess.check_output")
    def test_conflicting_process_is_local_only(self, ss):
        ss.side_effect = ['LISTEN 0 128 [::]:443 [::]:* users:(("nginx",pid=1234,fd=7))', ""]
        with redirect_stdout(io.StringIO()) as report, redirect_stderr(io.StringIO()) as local:
            with self.assertRaises(ValueError):
                project.preflight({"services": services("2001:db8::1")}, "/test", "")
        self.assertIn("Current conflict web IPv6 TCP 443", report.getvalue())
        self.assertNotIn("nginx", report.getvalue())
        self.assertIn("nginx", local.getvalue())
        self.assertIn("PID 1234", local.getvalue())

    def test_history_hides_address(self):
        with redirect_stdout(io.StringIO()) as output:
            probes.hints("Bind for [2001:db8::2]:443 failed: port is already allocated")
        self.assertIn("Historical bind error IPv6 port 443", output.getvalue())
        self.assertNotIn("2001:db8", output.getvalue())


if __name__ == "__main__":
    unittest.main()
