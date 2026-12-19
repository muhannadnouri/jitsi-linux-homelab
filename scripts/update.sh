#!/usr/bin/env bash
set -Eeuo pipefail
# shellcheck source=scripts/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
# Release selection is explicit in compose.yaml so a mutable tag cannot silently upgrade Jitsi.
# Back up before pulling; docs explain why a pre-edit archive is required for rollback.
lock_project
connect_docker
assert_scope
check_files
url=$(validate "$ROOT")
check_ports
backup_project
prepare_storage
compose pull
compose up -d --wait --wait-timeout 120
compose ps
printf 'Jitsi URL: %s\nVerify an authenticated multi-client meeting.\n' "$url"
