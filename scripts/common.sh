#!/usr/bin/env bash
# Shared operation scope, locking and consistent backups.
set -Eeuo pipefail
umask 077
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
PROJECT=jitsi-linux-homelab

# Surface expected operational failures without dumping configuration secrets.
fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }

# Keep the maintenance scripts running as the administrator; elevate only host operations.
as_root() {
    if (( EUID == 0 )); then "$@"; else sudo -- "$@"; fi
}

# The container user owns all bind sources; other host UIDs need elevation.
state_command() {
    if (( EUID == 1000 || EUID == 0 )); then "$@"; else as_root "$@"; fi
}

# Serialize install, update, recovery, backup, restore and uninstall against the same checkout.
# The file is retained so all processes lock the same inode.
lock_project() {
    [[ ! -L .jitsi.lock ]] || fail 'Project lock is a symbolic link.'
    exec 9>>.jitsi.lock
    flock -n 9 || fail 'Another Jitsi maintenance operation is running.'
}

# Do not inherit Compose overrides or a remote Docker context from the caller.
DOCKER=(docker --host unix:///var/run/docker.sock)
# A clean environment also prevents shell variables from overriding the private .env.
engine() { env -i PATH="$PATH" HOME="$HOME" "${DOCKER[@]}" "$@"; }

# Prefer the invoking account when it already has Docker access, then try sudo.
# Scripts intentionally manage only the local system Docker socket.
connect_docker() {
    if ! engine info >/dev/null 2>&1; then
        DOCKER=(sudo -- docker --host unix:///var/run/docker.sock)
        engine info >/dev/null || fail 'Cannot reach the local Docker daemon.'
    fi
    engine compose version >/dev/null || fail 'Docker Compose v2 plugin is required.'
}

# Resolve relative bind mounts against the requested checkout (or a restore staging directory).
# Explicit project, file and dotenv arguments override ambient Compose defaults.
compose_at() {
    local directory=$1
    shift
    engine compose --project-name "$PROJECT" --project-directory "$directory" \
        --env-file "$directory/.env" -f "$directory/compose.yaml" "$@"
}

# Normal operations always target this checkout; restore validation uses compose_at directly.
compose() { compose_at "$ROOT" "$@"; }

# A project name is host-wide, so identical names alone cannot establish ownership.
# Verify both Compose labels before touching containers owned by a previous checkout.
assert_scope() {
    local ids id directory files
    ids=$(engine ps -aq --filter "label=com.docker.compose.project=$PROJECT")
    for id in $ids; do
        directory=$(engine inspect --format '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$id")
        files=$(engine inspect --format '{{index .Config.Labels "com.docker.compose.project.config_files"}}' "$id")
        [[ "$directory" == "$ROOT" && "$files" == "$ROOT/compose.yaml" ]] || fail 'Another checkout owns this Compose project. Resolve the collision manually.'
    done
}

# Protect the actual dotenv from accidental links and overly permissive file modes.
# The example file is never used as live credentials during maintenance.
check_files() {
    [[ -f compose.yaml && ! -L compose.yaml ]] || fail 'Missing or linked compose.yaml.'
    [[ -f .env && ! -L .env && $(stat -c %h .env) == 1 ]] || fail 'Create a private .env from .env.example first.'
    chmod 600 .env
}

# Let Compose interpret dotenv and YAML; Python checks invariants on the resolved model.
# Only the access URL is returned, avoiding a resolved config containing passwords.
validate() {
    compose_at "$1" config --format json | state_command python3 "$ROOT/scripts/project.py" validate "$1"
}

# Upstream stable-11146+ containers are UID/GID 1000 with read-only root filesystems.
# Create every bind mount before Docker can create it as root; never recursively chown live data.
prepare_storage() {
    local paths path
    paths=$(compose config --format json | state_command python3 scripts/project.py dirs "$ROOT")
    [[ ! -L config ]] || fail 'config must be a real project directory.'
    install -d -m 700 config
    while IFS= read -r path; do
        [[ -n "$path" ]] || continue
        if [[ ! -d "$path" ]]; then
            state_command install -d -m 700 "$path"
        fi
        state_command chmod 700 "$path"
        if [[ $(state_command stat -c '%u:%g' "$path") != 1000:1000 ]]; then
            as_root chown 1000:1000 "$path"
        fi
    done <<< "$paths"
}

# Docker can reserve published ports even without visible docker-proxy listeners.
# Inspect container bindings as well as host listeners, excluding this project's own services.
check_ports() {
    local ids bindings
    ids=$(engine ps -q) || return 1
    bindings=''
    if [[ -n "$ids" ]]; then
        local -a containers
        readarray -t containers <<< "$ids"
        # Keep unrelated labels out of process arguments and support reports.
        local fields='[{{json (index .Config.Labels "com.docker.compose.project")}},{{json (index .Config.Labels "com.docker.compose.project.working_dir")}},{{json (index .Config.Labels "com.docker.compose.service")}},{{json .Name}},{{json .HostConfig.RestartPolicy.Name}},{{json .NetworkSettings.Ports}}]'
        bindings=$(engine inspect --format "$fields" "${containers[@]}") || return 1
    fi
    compose config --format json | python3 scripts/project.py ports "$ROOT" 3<<< "$bindings"
}

# Archives contain service credentials, TLS private keys and host account data.
backup_dir() {
    [[ ! -L backups ]] || fail 'backups must be a real project directory.'
    install -d -m 700 backups
    chmod 700 backups
}

# A subshell owns the cleanup trap so callers can reuse this transaction.
backup_project() (
    check_files
    [[ -d config && ! -L config ]] || fail 'No persistent configuration to back up.'
    backup_dir
    local temp archive running
    local -a services=()
    temp=$(mktemp "$ROOT/backups/.partial-XXXXXXXX")
    archive="$ROOT/backups/jitsi-$(date -u +%Y%m%d-%H%M%S)-${temp##*-}.tar.gz"
    # Resume exactly the previously running services on success or failure.
    # Publish an archive only after complete compression, and propagate restart failures.
    # shellcheck disable=SC2329 # invoked by the EXIT trap
    cleanup_backup() {
        local status=$?
        trap - EXIT
        rm -f -- "$temp" || status=1
        if ((${#services[@]})); then
            compose start "${services[@]}" >&2 || status=1
        fi
        exit "$status"
    }
    trap cleanup_backup EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    running=$(compose ps --status running --services)
    if [[ -n "$running" ]]; then
        readarray -t services <<< "$running"
        compose stop "${services[@]}" >&2
    fi
    state_command python3 scripts/archive.py create "$ROOT" > "$temp"
    mv -T -- "$temp" "$archive"
    printf 'Backup created: %s\n' "$archive"
)

# Compose --wait verifies internal health checks; an actual WebRTC meeting is still a manual check.
start_project() {
    check_ports
    compose pull
    compose up -d --wait --wait-timeout 120
    compose ps
}
