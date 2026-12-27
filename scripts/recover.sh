#!/usr/bin/env bash
set -Eeuo pipefail
# shellcheck source=scripts/operations.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/operations.sh"
usage() { fail 'Usage: scripts/recover.sh [--dry-run] [--repair-ports | --recreate web|jvb] or scripts/recover.sh --boot [--repair-ports]'; }
# Automatic recreation must not silently apply pending edits or a retagged image.
verify_repair_inputs() {
    local service id recorded expected image ref cached
    for service in "${repairable[@]}"; do
        id=${affected_ids[$service]}
        [[ $(compose ps -aq "$service") == "$id" ]] || fail "$service changed during recovery."
        expected=$(compose config --hash "$service") || fail 'Cannot verify Compose service settings.'
        recorded=$(engine inspect --format '{{index .Config.Labels "com.docker.compose.config-hash"}} {{.Image}} {{.Config.Image}}' "$id")
        read -r recorded image ref <<< "$recorded"
        [[ -n $recorded && $expected == "$service $recorded" ]] ||
            fail "$service settings differ or cannot be verified. Review changes before manual recreation."
        cached=$(engine image inspect --format '{{.Id}}' "$ref") || fail "$service image unavailable."
        [[ -n $image && $image == "$cached" ]] || fail "$service image changed. Review before manual recreation."
    done
}

repair_publications() {
    local previous stable attempt
    # Require three identical observations of the affected containers. Reset
    # the window when bindings or container IDs change. Never loop on repair.
    ((repair && ${#mismatches[@]})) || return 0
    previous=$publication_snapshot
    stable=1
    for attempt in {1..5}; do
        echo "Waiting for Docker port publications ($attempt/5)"
        sleep 3
        inventory
        if ((! ${#mismatches[@]})); then break; fi
        if [[ $previous == "$publication_snapshot" ]]; then
            ((stable+=1))
        else
            previous=$publication_snapshot
            stable=1
        fi
        if ((stable >= 3)); then break; fi
    done
    if ((${#mismatches[@]})); then
        ((stable >= 3 && ! ${#pending[@]} && ${#repairable[@]} == ${#mismatches[@]})) ||
            fail 'Unstable or changed bindings. Refusing automatic replacement.'
        assert_scope
        [[ $(compose config --format json) == "$model" ]] || fail 'Compose changed during recovery.'
        probe storage || fail 'Storage changed during recovery.'
        probe addresses || fail 'Bind addresses changed during recovery.'
        check_ports
        verify_repair_inputs
        replaced=("${repairable[@]}")
        echo "Repairing missing publications once for: ${replaced[*]}"
        compose up -d --no-deps --force-recreate --pull never --no-build "${replaced[@]}" ||
            fail 'Port repair failed. Inspect Docker errors and run doctor.sh.'
    fi
}

preview=0
repair=0
boot=0
target=''
while (($#)); do
    case "$1" in
        --dry-run) preview=1 ;;
        --boot) boot=1 ;;
        --repair-ports) repair=1 ;;
        --recreate)
            [[ -z $target && ( ${2:-} == web || ${2:-} == jvb ) ]] || usage
            target=$2
            shift ;;
        *) usage ;;
    esac
    shift
done
if ((boot)) && [[ $preview == 1 || -n $target ]]; then usage; fi
if ((repair)) && [[ -n $target ]]; then usage; fi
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
    # Docker can finish restoring containers while the network comes up.
    if ((attempt > 1)); then inventory; fi
fi
probe addresses || fail 'Check WEB_BIND_ADDRESS and MEDIA_BIND_ADDRESS against ip -br address.'
check_ports
replaced=()
if [[ -n $target ]]; then
    [[ " ${mismatches[*]} " == *" $target "* ]] ||
        fail "No verified running $target publication mismatch. Refusing recreation."
    echo "Recreate only $target from the cached image. This interrupts service and applies current Compose settings."
    echo 'Persistent mounts are retained. Other containers will not be changed.'
    if ((preview)); then exit 0; fi
    compose up -d --no-deps --force-recreate --pull never --no-build "$target" ||
        fail 'Recreation failed. Inspect Docker errors and run doctor.sh.'
    replaced=("$target")
else
    if ((${#mismatches[@]})); then
        ((repair && ${#repairable[@]} == ${#mismatches[@]})) ||
            fail 'Review the targeted preview. Missing-only repairs require --repair-ports and matching saved settings.'
        if ((preview)); then verify_repair_inputs; fi
        echo "If still missing after rechecks, recreate: ${repairable[*]}"
    fi
    if ((${#pending[@]})); then
        echo "Start or create from local images: ${pending[*]}"
    else
        echo 'No stopped or missing services.'
    fi
    if ((preview)); then
        if ((blocked)); then echo 'Some containers are not ready. Review doctor.sh.'; fi
        if ((repair)); then echo 'Missing publications after startup will also be checked for repair.'; fi
        if ((! ${#pending[@]} && ! ${#mismatches[@]})); then probe frontend || fail 'Frontend unavailable. Check web logs.'; fi
        exit 0
    fi
    if ((${#pending[@]})); then
        compose up -d --no-deps --no-recreate --pull never --no-build "${pending[@]}" ||
            fail 'Startup failed. Check cached images and Docker errors with doctor.sh.'
        inventory
    fi

    repair_publications
fi
# Existing containers may predate health checks. Always verify the published frontend.
for attempt in {1..12}; do
    if ((attempt > 1 || ${#replaced[@]})); then inventory; fi
    if ((attempt == 1)); then
        for service in "${replaced[@]}"; do
            if [[ " ${mismatches[*]} ${pending[*]} " != *" $service "* ]]; then
                echo "$service recreation completed. Checking overall deployment readiness."
            fi
        done
    fi
    if ((${#mismatches[@]} || ${#pending[@]})); then
        if ((attempt < 3 && ${#replaced[@]})); then sleep 3; continue; fi
        fail 'Deployment still needs attention. Run doctor.sh before another repair.'
    fi
    if ((!blocked)) && probe frontend; then
        echo 'Local services ready. Verify public access and media separately.'
        exit 0
    fi
    echo "Waiting for services ($attempt/12)"
    sleep 3
done
fail 'Services did not become ready. Run ./scripts/doctor.sh and inspect web logs.'
