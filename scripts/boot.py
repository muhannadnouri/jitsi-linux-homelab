"""Manage only the systemd unit rendered for the current Jitsi checkout."""
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import tempfile

UNIT = "jitsi-homelab.service"
DEST = Path("/etc/systemd/system") / UNIT
ROOT = Path(__file__).resolve().parents[1]
SAMPLE_ROOT = Path("/opt/jitsi-linux-homelab")


def render(root, username, repair=False):
    # Literal systemd values only. Reject specifiers, variables and line injection.
    path = str(root)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", username):
        raise ValueError("Unsupported systemd account name.")
    if not re.fullmatch(r"/[A-Za-z0-9_./+@ -]+", path) or path.endswith(" "):
        raise ValueError("Unsupported checkout path. Use ordinary letters, digits and path separators.")
    if root == Path("/") or root.parts[1] == "tmp" or root.parts[1:3] == ("var", "tmp"):
        raise ValueError("PrivateTmp hides this checkout. Use a persistent installation directory.")
    template = "# Managed by scripts/boot-recovery.sh\n" + (root / "systemd" / UNIT).read_text()
    command = f"{path}/scripts/recover.sh"
    if " " in command:
        command = f'"{command}"'
    if repair:
        template = template.replace(" --boot\n", " --boot --repair-ports\n")
    return (template.replace("User=jitsi-admin", f"User={username}")
            .replace("ExecStart=/opt/jitsi-linux-homelab/scripts/recover.sh", f"ExecStart={command}")
            .replace("WorkingDirectory=/opt/jitsi-linux-homelab", f"WorkingDirectory={path}"))


def admin(*args, capture=False):
    return subprocess.run(["sudo", "--", *args], check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def property_value(key):
    result = subprocess.run(["systemctl", "show", UNIT, "--property", key, "--value"],
                            text=True, stdout=subprocess.PIPE)
    # Some versions return the LSB unknown-unit code for an absent fragment.
    if result.returncode == 4 and not DEST.exists() and not result.stdout.strip():
        return ""
    result.check_returncode()
    return result.stdout.strip()


def publish(content, previous=None):
    # Verify first, then atomically link a root-owned file without replacing a
    # unit that another checkout might have installed since the ownership check.
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / UNIT
        source.write_text(content)
        subprocess.run(["systemd-analyze", "verify", str(source)], check=True)
        stage = admin("mktemp", str(DEST.parent / ".jitsi-unit.XXXXXXXX"), capture=True).strip()
        try:
            admin("install", "-o", "root", "-g", "root", "-m", "0644", str(source), stage)
            if previous is None:
                admin("ln", "-T", stage, str(DEST))
            else:
                # Keep backups outside systemd's unit search path, never in
                # the Jitsi state archive or a user-selected destination.
                backup = admin("mktemp", str(DEST.parent.parent / (UNIT + ".backup.XXXXXXXX")),
                               capture=True).strip()
                if DEST.is_symlink() or DEST.read_bytes() != previous:
                    raise ValueError("Unit changed during migration. Retry after review.")
                admin("install", "-o", "root", "-g", "root", "-m", "0600", str(DEST), backup)
                print("Original unit backed up at", backup, flush=True)
                admin("cmp", "--", backup, str(DEST))
                if DEST.is_symlink() or DEST.read_bytes() != previous:
                    raise ValueError("Unit changed during backup. Refusing replacement.")
                admin("mv", "-T", stage, str(DEST))
                stage = None
        finally:
            if stage:
                admin("unlink", stage)


def check_fragment():
    if not DEST.is_file() or property_value("FragmentPath") != str(DEST) or property_value("DropInPaths"):
        raise ValueError("Expected the unmodified unit for this checkout. Check systemctl cat " + UNIT)


def check_legacy_sample(original, username):
    # The old manual instructions required replacing both account and path.
    # Never adopt a different checkout solely because it happens to be offline.
    sample = (ROOT / "systemd" / UNIT).read_bytes()
    if original not in (sample, sample.replace(b"User=jitsi-admin", f"User={username}".encode())):
        raise ValueError("Custom or foreign unit. Review systemctl cat " + UNIT + " manually.")
    if SAMPLE_ROOT == ROOT:
        return
    print(f"Unit points to the sample directory {SAMPLE_ROOT}. Current checkout: {ROOT}")
    try:
        SAMPLE_ROOT.lstat()
    except FileNotFoundError:
        if property_value("UnitFileState") == "disabled":
            return
    raise ValueError("Sample path exists or unit is not disabled. Verify the old deployment manually.")


def migrate(original, plain, automatic, desired, preview, username):
    if original is None:
        raise ValueError("No unit to migrate. Use enable instead.")
    check_fragment()
    if property_value("ActiveState") not in {"inactive", "failed"}:
        raise ValueError("Wait for the running unit to finish.")
    legacy = plain.partition("\n")[2].encode()
    if original not in (plain.encode(), automatic.encode(), legacy):
        check_legacy_sample(original, username)
    if original == desired.encode():
        print("Managed unit already matches. No migration needed.")
        return
    print("Compatible unit. Migration backs it up and preserves current enablement.")
    if not preview:
        publish(desired, original)
        admin("systemctl", "daemon-reload")
        check_fragment()
        print("Unit migrated. Check status and enable if disabled.")


def manage(action, repair=False, preview=False):
    if action == "status":
        if not DEST.exists() and not DEST.is_symlink():
            print("Boot recovery is not installed by this manager.")
            return
        policy = "unverified"
        if DEST.is_file() and not DEST.is_symlink():
            installed = DEST.read_bytes()
            user = pwd.getpwuid(os.getuid()).pw_name
            if (property_value("FragmentPath") == str(DEST) and not property_value("DropInPaths")
                    and property_value("NeedDaemonReload") == "no"):
                if installed == render(ROOT, user, repair=True).encode():
                    policy = "yes"
                elif installed == render(ROOT, user).encode():
                    policy = "no"
        print("RepairMissingPorts=" + policy, flush=True)
        subprocess.run(["systemctl", "show", UNIT, "--property",
                        "FragmentPath,UnitFileState,ActiveState,Result,ExecMainStatus"], check=True)
        return

    if action not in {"enable", "disable", "test", "migrate"} or os.getuid() != 1000:
        raise ValueError("Use the deployment account (UID 1000) without sudo.")
    username = pwd.getpwuid(os.getuid()).pw_name
    plain = render(ROOT, username)
    automatic = render(ROOT, username, repair=True)
    content = automatic if repair else plain
    if DEST.is_symlink() or (DEST.exists() and (not DEST.is_file() or DEST.stat().st_nlink != 1)):
        raise ValueError("Linked or irregular unit. Review manually.")
    original = DEST.read_bytes() if DEST.exists() else None
    if action == "migrate":
        migrate(original, plain, automatic, content, preview, username)
        return
    if original is not None and original not in (plain.encode(), automatic.encode()):
        raise ValueError("Unmanaged unit. Preview migrate --dry-run before adoption.")
    if action == "enable" and original is not None and original != content.encode():
        raise ValueError("Different repair policy. Use migrate to change it explicitly.")
    if not DEST.exists() and action == "disable":
        print("Boot recovery is already absent.")
        return
    if action == "enable":
        if not DEST.exists():
            if property_value("FragmentPath") or property_value("DropInPaths"):
                raise ValueError("Another systemd unit or override exists. Review it manually.")
            publish(content)
        admin("systemctl", "daemon-reload")
    check_fragment()
    if action == "disable":
        admin("systemctl", "disable", UNIT)
        admin("unlink", str(DEST))
        admin("systemctl", "daemon-reload")
        print("Boot recovery disabled and unit removed. Containers unchanged.")
    elif action == "enable":
        admin("systemctl", "enable", UNIT)
        subprocess.run(["systemctl", "is-enabled", "--quiet", UNIT], check=True)
        print("Boot recovery enabled. Run ./scripts/boot-recovery.sh test before rebooting.")
    else:
        if property_value("NeedDaemonReload") != "no":
            raise ValueError("systemd has stale settings. Review the unit and run sudo systemctl daemon-reload.")
        admin("systemctl", "start", UNIT)
        print("Boot recovery completed. Run ./scripts/doctor.sh to check the deployment.")


if __name__ == "__main__":
    try:
        manage(sys.argv[1], repair="--repair-ports" in sys.argv, preview="--dry-run" in sys.argv)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Boot recovery error: {exc}. Check systemd and docs/RECOVERY.md.")
