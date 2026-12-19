#!/usr/bin/env bash
set -Eeuo pipefail
# shellcheck source=scripts/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 0 ]] || fail 'Usage: scripts/uninstall.sh (persistent data is retained).'
# Compose down is scoped to the verified project. Bind-mounted state and backups
# remain available for reinstall; there is deliberately no global pruning or deletion.
lock_project
connect_docker
assert_scope
check_files
compose down
printf 'Jitsi containers and project network removed. Configuration, credentials and backups are retained.\n'
