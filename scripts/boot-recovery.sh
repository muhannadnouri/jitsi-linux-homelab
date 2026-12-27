#!/usr/bin/env bash
set -Eeuo pipefail
# shellcheck source=scripts/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
usage() { fail 'Usage: boot-recovery.sh enable [--repair-ports] | migrate [--dry-run] [--repair-ports] | status | test | disable'; }
action=${1:-}
[[ $# -gt 0 ]] || usage
shift
preview=0
policy=()
for option in "$@"; do
    case "$action:$option" in
        migrate:--dry-run) preview=1 ;;
        migrate:--repair-ports|enable:--repair-ports) policy=(--repair-ports) ;;
        *) usage ;;
    esac
done
case "$action" in
    enable|migrate)
        if ((!preview)); then lock_project; fi
        ((EUID == 1000)) || fail 'Boot recovery requires the deployment account with UID 1000. Run without sudo.'
        engine info >/dev/null 2>&1 || fail 'Direct access to the local Docker socket is required for unattended recovery.'
        ./scripts/recover.sh --dry-run "${policy[@]}"
        ;;
    disable) lock_project ;;
    status|test) ;; # The test starts recover.sh, which acquires the maintenance lock.
    *) usage ;;
esac
exec python3 scripts/boot.py "$action" "$@"
