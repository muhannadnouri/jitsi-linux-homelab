#!/usr/bin/env bash
set -Eeuo pipefail
# shellcheck source=scripts/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
usage() { fail 'Usage: scripts/boot-recovery.sh enable|status|test|disable'; }
[[ $# == 1 ]] || usage
case "$1" in
    enable)
        lock_project
        # The unit cannot use sudo under NoNewPrivileges. Check the real socket.
        ((EUID == 1000)) || fail 'Boot recovery requires the deployment account with UID 1000. Run without sudo.'
        engine info >/dev/null 2>&1 || fail 'Direct access to the local Docker socket is required for unattended recovery.'
        ./scripts/recover.sh --dry-run
        ;;
    disable) lock_project ;;
    status|test) ;; # The test starts recover.sh, which acquires the maintenance lock.
    *) usage ;;
esac
exec python3 scripts/boot.py "$1"
