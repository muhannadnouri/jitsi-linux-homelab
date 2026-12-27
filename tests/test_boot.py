"""Exercise the unit manager in a private directory without touching the host manager."""
from contextlib import redirect_stdout
from io import StringIO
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
        self.fail_backup = False
        self.backup = self.dest.parent / "saved-unit"
        self.dropins = ""
        self.stale = "no"
        self.enabled = "disabled"
        self.sample = self.dest.parent / "old-path"
        for mocked in (
            patch.object(boot, "DEST", self.dest),
            patch.object(boot, "SAMPLE_ROOT", self.sample),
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
                out = str(self.backup if ".backup." in command[1] else self.dest.parent / ".stage")
            elif command[0] == "cmp":
                self.assertEqual(self.backup.read_bytes(), self.dest.read_bytes())
            elif command[0] == "mv":
                Path(command[-2]).replace(command[-1])
            elif command[0] == "install":
                if Path(command[-1]) == self.backup:
                    self.assertIn("0600", command)
                    if self.fail_backup:
                        raise subprocess.CalledProcessError(1, command)
                Path(command[-1]).write_bytes(Path(command[-2]).read_bytes())
            elif command[0] == "ln":
                Path(command[-1]).hardlink_to(command[-2])
            elif command[0] == "unlink":
                Path(command[1]).unlink()
            elif command[0] != "systemctl":
                self.fail(command)
        elif args[:2] == ["systemctl", "show"]:
            if "NeedDaemonReload" in args:
                out = self.stale
            if "UnitFileState" in args:
                out = self.enabled
            if "ActiveState" in args:
                out = "inactive"
            if "FragmentPath" in args and self.dest.exists():
                out = str(self.dest)
            if "DropInPaths" in args:
                out = self.dropins
        return subprocess.CompletedProcess(args, 0, stdout=out)

    def test_migrate_legacy(self):
        old = boot.render(boot.ROOT, "lab").partition("\n")[2]
        self.dest.write_text(old)
        boot.manage("migrate", repair=True, preview=True)
        self.assertEqual(self.dest.read_text(), old)
        self.assertFalse(any("sudo" in cmd for cmd in self.calls))
        boot.manage("migrate", repair=True)
        self.assertEqual(self.backup.read_text(), old)
        self.assertIn(" --boot --repair-ports\n", self.dest.read_text())
        self.assertFalse(any("enable" in cmd or "start" in cmd for cmd in self.calls))
        boot.manage("migrate", repair=True)
        self.assertEqual(sum("mv" in cmd for cmd in self.calls), 1)
        boot.manage("enable", repair=True)
        boot.manage("test")
        boot.manage("disable")

    def test_migrate_policy_requires_explicit_action(self):
        boot.manage("enable")
        with self.assertRaises(ValueError):
            boot.manage("enable", repair=True)
        boot.manage("migrate", repair=True)
        self.assertEqual(self.backup.read_text(), boot.render(boot.ROOT, "lab"))
        boot.manage("migrate")
        self.assertEqual(self.dest.read_text(), boot.render(boot.ROOT, "lab"))

    def test_migrate_refuses_custom_units_and_overrides(self):
        template = boot.render(boot.ROOT, "lab")
        for altered in (template + "Environment=KEY=value\n", template.replace("User=lab", "User=root")):
            self.dest.write_text(altered)
            with self.assertRaises(ValueError):
                boot.manage("migrate")
            self.assertEqual(self.dest.read_text(), altered)
        self.dest.write_text(template)
        self.dropins = "/etc/override.conf"
        with self.assertRaises(ValueError):
            boot.manage("migrate", repair=True)
        self.assertFalse(self.backup.exists())

    def test_migrate_backup_failure(self):
        original = (boot.ROOT / "systemd" / boot.UNIT).read_text()
        self.dest.write_text(original)
        self.fail_backup = True
        with self.assertRaises(subprocess.CalledProcessError):
            boot.manage("migrate", repair=True)
        self.assertEqual(self.dest.read_text(), original)
        self.assertFalse(any("mv" in cmd for cmd in self.calls))

    def test_only_disabled_abandoned_sample_can_move(self):
        original = (boot.ROOT / "systemd" / boot.UNIT).read_text().replace("User=jitsi-admin", "User=lab")
        self.dest.write_text(original)
        self.enabled = "enabled"
        with self.assertRaises(ValueError):
            boot.manage("migrate")
        self.enabled = "disabled"
        self.sample.symlink_to("missing")
        with self.assertRaises(ValueError):
            boot.manage("migrate")
        self.sample.unlink()
        self.assertFalse(self.backup.exists())
        boot.manage("migrate", repair=True)
        self.assertEqual(self.backup.read_text(), original)
        self.assertEqual(self.dest.read_text(), boot.render(boot.ROOT, "lab", repair=True))

    def test_stale_unit_does_not_claim_or_run_repair(self):
        boot.manage("enable", repair=True)
        self.stale = "yes"
        with redirect_stdout(StringIO()) as output:
            boot.manage("status")
        self.assertIn("RepairMissingPorts=unverified", output.getvalue())
        with self.assertRaises(ValueError):
            boot.manage("test")
        self.assertFalse(any("start" in cmd for cmd in self.calls))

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
