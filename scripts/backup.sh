#!/usr/bin/env bash
set -Eeuo pipefail
# shellcheck source=scripts/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
# The shared transaction quiesces the running services, streams a private backup,
# then resumes the previous service set even if archiving fails.
lock_project
connect_docker
assert_scope
backup_project
