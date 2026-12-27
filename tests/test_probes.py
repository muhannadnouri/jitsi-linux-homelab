"""Deterministic network tests without public DNS, Docker or a live certificate."""
import io
import ssl
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import probes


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

    def test_missing_publication(self):
        self.assertFalse(probes.published(services(), "web", {}))


if __name__ == "__main__":
    unittest.main()
