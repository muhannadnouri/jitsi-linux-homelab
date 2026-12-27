"""Exercise the unit manager in a private directory without touching the host manager."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import boot


class BootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name) / boot.UNIT
        self.calls = []
        self.dropins = ""
        for mocked in (
            patch.object(boot, "DEST", self.dest),
            patch.object(boot.os, "getuid", return_value=1000),
            patch.object(boot.pwd, "getpwuid", return_value=type("Account", (), {"pw_name": "lab"})),
            patch.object(boot.subprocess, "run", side_effect=self.run_command),
        ):
            mocked.start()
            self.addCleanup(mocked.stop)

    def run_command(self, args, **options):
        self.calls.append(args)
        out = ""
        if args[:2] == ["sudo", "--"]:
            command = args[2:]
            if command[0] == "mktemp":
                out = str(self.dest.parent / ".stage")
            elif command[0] == "install":
                Path(command[-1]).write_bytes(Path(command[-2]).read_bytes())
            elif command[0] == "ln":
                Path(command[-1]).hardlink_to(command[-2])
            elif command[0] == "unlink":
                Path(command[1]).unlink()
            elif command[0] != "systemctl":
                self.fail(command)
        elif args[:2] == ["systemctl", "show"]:
            if "FragmentPath" in args and self.dest.exists():
                out = str(self.dest)
            if "DropInPaths" in args:
                out = self.dropins
        return subprocess.CompletedProcess(args, 0, stdout=out)

    def test_lifecycle(self):
        boot.manage("status")
        boot.manage("enable")
        content = self.dest.read_text()
        self.assertIn("User=lab\n", content)
        self.assertIn(f"WorkingDirectory={boot.ROOT}\n", content)
        self.assertIn(f"ExecStart={boot.ROOT}/scripts/recover.sh --boot\n", content)
        self.assertIn("NoNewPrivileges=yes", content)
        self.assertNotIn(".env", content)
        boot.manage("enable")
        self.assertEqual(sum("install" in args for args in self.calls), 1)
        self.assertFalse(any("start" in args for args in self.calls))
        boot.manage("status")
        boot.manage("test")
        self.assertIn(["sudo", "--", "systemctl", "start", boot.UNIT], self.calls)
        boot.manage("disable")
        boot.manage("disable")
        self.assertFalse(self.dest.exists())
        self.assertIn(["sudo", "--", "systemctl", "disable", boot.UNIT], self.calls)

    def test_foreign_or_linked(self):
        self.dest.write_text("manual unit")
        for action in ("enable", "disable", "test"):
            with self.assertRaises(ValueError):
                boot.manage(action)
        self.dest.unlink()
        self.dest.symlink_to("other")
        with self.assertRaises(ValueError):
            boot.manage("enable")
        self.assertFalse(self.calls)

    def test_drop_in(self):
        self.dropins = "/etc/override.conf"
        with self.assertRaises(ValueError):
            boot.manage("enable")
        self.assertFalse(self.dest.exists())

    def test_verification_failure(self):
        with patch.object(boot.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "verify")):
            with self.assertRaises(subprocess.CalledProcessError):
                boot.publish("broken")
        self.assertFalse(self.dest.exists())

    def test_invalid_path_and_account(self):
        for path in ("/tmp/lab", "/var/tmp/lab", "/opt/a%b", "/opt/lab\nUser=root"):
            with self.assertRaises(ValueError):
                boot.render(Path(path), "lab")
        with self.assertRaises(ValueError):
            boot.render(boot.ROOT, "lab\nUser=root")

    def test_wrong_uid(self):
        with patch.object(boot.os, "getuid", return_value=0):
            with self.assertRaises(ValueError):
                boot.manage("enable")
        self.assertFalse(self.calls)


if __name__ == "__main__":
    unittest.main()
