#!/usr/bin/env bash
set -Eeuo pipefail
# shellcheck source=scripts/operations.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/operations.sh"
[[ $# == 0 ]] || fail 'This check takes no arguments.'
report status
