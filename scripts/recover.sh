#!/usr/bin/env bash
set -Eeuo pipefail
# shellcheck source=scripts/operations.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/operations.sh"
usage() { fail 'Usage: scripts/recover.sh [--dry-run] [--recreate web|jvb] or scripts/recover.sh --boot'; }
preview=0
boot=0
target=''
while (($#)); do
    case "$1" in
        --dry-run) preview=1 ;;
        --boot) boot=1 ;;
        --recreate)
            [[ -z $target && ( ${2:-} == web || ${2:-} == jvb ) ]] || usage
            target=$2
            shift ;;
        *) usage ;;
    esac
    shift
done
if ((boot)) && [[ $preview == 1 || -n $target ]]; then usage; fi
if ((preview)); then
    echo 'Preview only. No services will change.'
else
    lock_project
fi
open_deployment
inventory
((found)) || fail 'No containers remain. Verify the deployment and use install.sh explicitly.'
probe storage || fail 'Check existing config directories and UID/GID 1000 permissions.'
if ((boot)); then
    for attempt in {1..30}; do
        if probe addresses; then break; fi
        echo "Waiting for configured addresses ($attempt/30)"
        sleep 2
    done
fi
probe addresses || fail 'Check WEB_BIND_ADDRESS and MEDIA_BIND_ADDRESS against ip -br address.'
check_ports
if [[ -n $target ]]; then
    [[ " ${mismatches[*]} " == *" $target "* ]] ||
        fail "No verified running $target publication mismatch. Refusing recreation."
    echo "Recreate only $target from the cached image. This interrupts service and applies current Compose settings."
    echo 'Persistent mounts are retained. Other containers will not be changed.'
    if ((preview)); then exit 0; fi
    compose up -d --no-deps --force-recreate --pull never --no-build "$target" ||
        fail 'Recreation failed. Inspect Docker errors and run doctor.sh.'
elif ((${#mismatches[@]})); then
    fail 'Review the targeted preview above. Automatic recovery never replaces running containers.'
else
    if ((${#pending[@]})); then
        echo "Start or create from local images: ${pending[*]}"
    else
        echo 'No stopped or missing services.'
    fi
    if ((preview)); then
        if ((blocked)); then echo 'Some containers are not ready. Review doctor.sh.'; fi
        if ((! ${#pending[@]})); then probe frontend || fail 'Frontend unavailable. Check web logs.'; fi
        exit 0
    fi
    if ((${#pending[@]})); then
        compose up -d --no-deps --no-recreate --pull never --no-build "${pending[@]}" ||
            fail 'Startup failed. Check cached images and Docker errors with doctor.sh.'
    fi
fi
# Existing containers may predate health checks. Always verify the published frontend.
for attempt in {1..12}; do
    if [[ -n $target ]] || ((attempt > 1 || ${#pending[@]})); then inventory; fi
    if ((${#mismatches[@]} || ${#pending[@]})); then
        fail 'Services still need attention. Review doctor.sh before another repair.'
    fi
    if ((!blocked && !${#pending[@]})) && probe frontend; then
        echo 'Local services ready. Verify public access and media separately.'
        exit 0
    fi
    echo "Waiting for services ($attempt/12)"
    sleep 3
done
fail 'Services did not become ready. Run ./scripts/doctor.sh and inspect web logs.'
