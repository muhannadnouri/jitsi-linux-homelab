#!/usr/bin/env bash
set -Eeuo pipefail
# shellcheck source=scripts/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 0 ]] || fail 'Usage: scripts/diagnostics.sh'
[[ ! -L diagnostics ]] || fail 'Refusing linked diagnostics directory.'
mkdir -p -m 700 diagnostics
temp=$(mktemp -d)
trap 'rm -f -- "$temp/report.txt"; rmdir "$temp"' EXIT
# Collect only controlled stdout, even when Docker or configuration checks fail.
if ! ./scripts/doctor.sh > "$temp/report.txt"; then
    echo 'Checks failed or incomplete. Run doctor.sh locally for details.' >> "$temp/report.txt"
fi
archive=$(mktemp "diagnostics/jitsi-$(date -u +%Y%m%d-%H%M%S)-XXXXXXXX.tar.gz")
tar -czf "$archive" -C "$temp" report.txt
echo "$archive"
