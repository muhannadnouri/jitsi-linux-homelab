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


def render(root, username):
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


def publish(content):
    # Verify first, then atomically link a root-owned file without replacing a
    # unit that another checkout might have installed since the ownership check.
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / UNIT
        source.write_text(content)
        subprocess.run(["systemd-analyze", "verify", str(source)], check=True)
        stage = admin("mktemp", str(DEST.parent / ".jitsi-unit.XXXXXXXX"), capture=True).strip()
        try:
            admin("install", "-o", "root", "-g", "root", "-m", "0644", str(source), stage)
            admin("ln", "-T", stage, str(DEST))
        finally:
            admin("unlink", stage)


def manage(action):
    if action == "status":
        if not DEST.exists() and not DEST.is_symlink():
            print("Boot recovery is not installed by this manager.")
            return
        subprocess.run(["systemctl", "show", UNIT, "--property",
                        "FragmentPath,UnitFileState,ActiveState,Result,ExecMainStatus"], check=True)
        return

    if action not in {"enable", "disable", "test"} or os.getuid() != 1000:
        raise ValueError("Use the deployment account (UID 1000) without sudo.")
    content = render(ROOT, pwd.getpwuid(os.getuid()).pw_name)
    if DEST.is_symlink() or (DEST.exists() and
                            (not DEST.is_file() or DEST.read_bytes() != content.encode())):
        raise ValueError("Existing unit differs or is linked. Review it manually before continuing.")
    if not DEST.exists() and action == "disable":
        print("Boot recovery is already absent.")
        return
    if action == "enable":
        if not DEST.exists():
            if property_value("FragmentPath") or property_value("DropInPaths"):
                raise ValueError("Another systemd unit or override exists. Review it manually.")
            publish(content)
        admin("systemctl", "daemon-reload")
    if not DEST.is_file() or property_value("FragmentPath") != str(DEST) or property_value("DropInPaths"):
        raise ValueError("Expected the unmodified unit for this checkout. Check systemctl cat " + UNIT)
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
        admin("systemctl", "start", UNIT)
        print("Boot recovery completed. Run ./scripts/doctor.sh to check the deployment.")


if __name__ == "__main__":
    try:
        manage(sys.argv[1])
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Boot recovery error: {exc}. Check systemd and docs/RECOVERY.md.")
