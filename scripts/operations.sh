#!/usr/bin/env bash
# Shared by read-only reports and recovery. Keep stdout safe for support bundles.
# shellcheck source=scripts/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

open_deployment() {
    [[ -f .env && ! -L .env && $(stat -c '%h:%a' .env) == 1:600 ]] ||
        fail 'Restore the original .env as a private regular file (mode 600).'
    [[ -f compose.yaml && ! -L compose.yaml ]] || fail 'Missing or linked compose.yaml.'
    connect_docker
    assert_scope
    unset model
    model=$(compose config --format json) || fail 'Cannot resolve Compose configuration.'
    state_command python3 scripts/project.py validate "$ROOT" <<< "$model" >/dev/null ||
        fail 'Invalid deployment. Check .env and compose.yaml.'
}

probe() {
    if [[ $1 == storage ]]; then
        state_command python3 scripts/probes.py storage <<< "$model"
    else
        timeout 20 python3 scripts/probes.py "$@" <<< "$model"
    fi
}

probe_publication() {
    probe published "$1" "$2" && return 0
    case $? in
        4) repairable+=("$1") ;;
        3) ;; # Unexpected mappings or changed settings need manual review.
        *) fail 'Could not verify Docker mappings. No repair authorized.' ;;
    esac
    return 1
}

# Never pass container error text or application logs through to the report.
inventory() {
    local name id details state health restarts code bindings
    pending=()
    mismatches=()
    repairable=()
    publication_snapshot=""
    declare -gA affected_ids=()
    blocked=0
    # shellcheck disable=SC2034 # read by recover.sh
    found=0
    for name in web prosody jicofo jvb; do
        id=$(compose ps -aq "$name") || fail 'Cannot list containers.'
        if [[ -z $id ]]; then
            echo "$name missing"
            pending+=("$name")
            continue
        fi
        [[ $id != *$'\n'* ]] || fail 'Multiple containers for one service. Inspect Compose manually.'
        # shellcheck disable=SC2034 # read by recover.sh
        found=1
        details=$(engine inspect --format '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}unchecked{{end}} {{.RestartCount}} {{.State.ExitCode}}' "$id") ||
            fail 'Cannot inspect container.'
        read -r state health restarts code <<< "$details"
        [[ $details =~ ^(running|exited|created|dead|restarting|paused|removing)\ (healthy|unhealthy|starting|unchecked)\ [0-9]+\ [0-9]+$ ]] ||
            fail 'Unexpected container state.'
        echo "$name $state $health restarts=$restarts exit=$code"
        case $state in
            created|exited) pending+=("$name") ;;
            running) if [[ $health == unhealthy || $health == starting ]]; then blocked=1; fi ;;
            *) blocked=1 ;;
        esac
        if [[ $state == running && ( $name == web || $name == jvb ) ]]; then
            bindings=$(engine inspect --format '[{{json .NetworkSettings.Ports}},{{json .HostConfig.PortBindings}}]' "$id") ||
                fail 'Cannot inspect published ports.'
            if ! probe_publication "$name" "$bindings"; then
                mismatches+=("$name")
                publication_snapshot+="$id $bindings;"
                # shellcheck disable=SC2034 # read by recover.sh
                affected_ids[$name]=$id
                echo "Review the mapping and preview with ./scripts/recover.sh --dry-run --recreate $name"
            fi
        fi
        if [[ $state != running ]]; then
            engine inspect --format '{{.State.Error}}' "$id" | python3 scripts/probes.py hints
        fi
    done
}

report_checks() {
    local failed=0
    open_deployment
    echo 'OK Docker, Compose, checkout and configuration'
    inventory
    if ((blocked || ${#pending[@]} || ${#mismatches[@]})); then failed=1; fi
    if ! probe addresses; then
        echo 'FAIL Check WEB_BIND_ADDRESS and MEDIA_BIND_ADDRESS against ip -br address'
        failed=1
    elif ! probe frontend; then
        echo 'FAIL Frontend check'
        failed=1
    fi
    if [[ $1 == doctor ]]; then
        if ! probe storage; then echo 'FAIL Check config mounts and UID/GID 1000 permissions'; failed=1; fi
        if check_ports; then
            echo 'OK No current conflict detected on configured ports'
        else
            echo 'FAIL Resolve conflicts or inspection errors before recovery. Check sudo ss -lntup and docker ps.'
            failed=1
        fi
        probe dns || echo 'WARN Check PUBLIC_URL DNS records'
        systemctl is-enabled --quiet docker 2>/dev/null || echo 'WARN Check Docker boot enablement'
        df -Pk . | awk 'END {print "Available KiB:", $4+0}'
        if command -v ufw >/dev/null; then
            as_root ufw status 2>/dev/null | grep '^Status: active' >/dev/null &&
                echo 'UFW active, verify inbound rules and Docker filtering' || echo 'WARN Check UFW status'
        fi
        compose logs --no-color --tail=100 2>&1 | python3 scripts/probes.py hints || echo 'WARN Service logs unavailable'
        journalctl -b -u docker -n 200 --no-pager 2>/dev/null | python3 scripts/probes.py hints ||
            echo 'WARN Docker journal unavailable'
    fi
    if ((failed)); then echo 'UNHEALTHY. Review doctor.sh and recover.sh --dry-run.'; return 1; fi
    echo 'Local checks passed. Verify external access and media separately.'
}


report() {
    report_checks "$1" | awk '!/^Historical / || !seen[$0]++'
}
