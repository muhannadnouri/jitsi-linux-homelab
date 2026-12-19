#!/usr/bin/env python3
"""Write and restore private project archives using only regular files and directories."""
import os
import shutil
import sys
import tarfile
from pathlib import Path, PurePosixPath

ROOTS = (".env", "compose.yaml", "config")


def check_member(member):
    """Allow only project state; links and special files could escape a restore boundary."""
    name = PurePosixPath(member.name)
    if (name.is_absolute() or ".." in name.parts or not name.parts or name.parts[0] not in ROOTS
            or name.parts[0] != "config" and len(name.parts) != 1):
        raise ValueError("Archive contains a path outside the expected project files.")
    if not (member.isdir() or member.isfile()):
        raise ValueError("Archive contains a link or special file; use real files inside config/.")
    if str(name) in (".env", "compose.yaml") and not member.isfile():
        raise ValueError("Expected regular configuration files in the archive.")
    if str(name) == "config" and not member.isdir():
        raise ValueError("Expected a config directory in the archive.")
    return member


def create(root):
    """Stream a consistent archive to the caller, which owns the private destination file."""
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|gz") as archive:
        for name in ROOTS:
            path = root / name
            if path.is_symlink() or not path.exists():
                raise ValueError(f"Missing or unsafe backup input: {name}")
            archive.add(path, arcname=name, filter=check_member)


def extract(source, stage):
    """Validate every header before extraction into a new private staging directory.

    Do not trust archive ownership or modes. Preserve only the owner execute bit on
    files and never follow links or overwrite an existing staged file.
    """
    with tarfile.open(source, mode="r:gz") as archive:
        members = archive.getmembers()
        paths = set()
        for member in members:
            check_member(member)
            relative = PurePosixPath(member.name)
            if relative in paths:
                raise ValueError("Archive contains a duplicate path.")
            paths.add(relative)
        if not all(PurePosixPath(name) in paths for name in ROOTS):
            raise ValueError("Archive is missing required project files.")
        for member in members:
            path = stage.joinpath(*PurePosixPath(member.name).parts)
            if member.isdir():
                path.mkdir(parents=True, exist_ok=True, mode=0o700)
            else:
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with archive.extractfile(member) as data, path.open("xb") as output:
                    shutil.copyfileobj(data, output)
                path.chmod(0o600 | (member.mode & 0o100))


def swap(root, stage):
    """Retain old files and swap on the same filesystem; unwind completed renames if a move fails."""
    previous = stage / "previous"
    previous.mkdir(mode=0o700)
    moves = []
    try:
        for name in ROOTS:
            old = root / name
            if old.exists() or old.is_symlink():
                if old.is_symlink():
                    raise ValueError(f"Refusing to replace linked {name}.")
                old.rename(previous / name)
                moves.append((previous / name, old))
            (stage / name).rename(old)
            moves.append((old, stage / name))
    except BaseException:
        for source, target in reversed(moves):
            source.rename(target)
        raise


if __name__ == "__main__":
    os.umask(0o077)
    try:
        command, *args = sys.argv[1:]
        paths = [Path(arg) for arg in args]
        if command == "create":
            create(*paths)
        elif command == "extract":
            extract(*paths)
        elif command == "swap":
            swap(*paths)
        else:
            raise ValueError("Unknown archive command.")
    except (ValueError, OSError, tarfile.TarError) as exc:
        print(f"Archive error: {exc}", file=sys.stderr)
        sys.exit(1)
