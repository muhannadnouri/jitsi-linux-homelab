#!/usr/bin/env bash
set -Eeuo pipefail
# shellcheck source=scripts/operations.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/operations.sh"
case "$#:${1:-}" in
    0:|1:--boot) lock_project ;;
    1:--dry-run) echo 'Preview only. No services will change.' ;;
    *) fail 'Usage: scripts/recover.sh [--dry-run | --boot]' ;;
esac
open_deployment
inventory
((found)) || fail 'No containers remain. Verify the deployment and use install.sh explicitly.'
probe storage || fail 'Check existing config directories and UID/GID 1000 permissions.'
if [[ ${1:-} == --boot ]]; then
    for attempt in {1..30}; do
        if probe addresses; then break; fi
        echo "Waiting for configured addresses ($attempt/30)"
        sleep 2
    done
fi
probe addresses || fail 'Check WEB_BIND_ADDRESS and MEDIA_BIND_ADDRESS against ip -br address.'
check_ports
if ((${#pending[@]})); then
    echo "Start or create from local images: ${pending[*]}"
else
    echo 'No stopped or missing services.'
fi
if [[ ${1:-} == --dry-run ]]; then
    if ((blocked)); then echo "Some containers are not ready. Review doctor.sh."; fi
    if ((!${#pending[@]})); then probe frontend || fail "Frontend unavailable. Check web logs."; fi
    exit 0
fi
if ((${#pending[@]})); then
    compose up -d --no-deps --no-recreate --pull never --no-build "${pending[@]}" ||
        fail 'Startup failed. Check cached images and Docker errors with doctor.sh.'
fi
# Existing containers may predate health checks. Always verify the published frontend.
for attempt in {1..12}; do
    if ((attempt > 1 || ${#pending[@]})); then inventory; fi
    if ((!blocked && !${#pending[@]})) && probe frontend; then
        echo 'Local services ready. Verify public access and media separately.'
        exit 0
    fi
    echo "Waiting for services ($attempt/12)"
    sleep 3
done
fail 'Services did not become ready. Run ./scripts/doctor.sh and inspect web logs.'
