#!/usr/bin/env bash
set -Eeuo pipefail
# Resolve the supplied archive before common.sh changes to the project directory.
if [[ $# != 1 ]]; then
    printf 'Usage: scripts/restore.sh PATH_TO_BACKUP.tar.gz\n' >&2
    exit 1
fi
source_archive=$(realpath -- "$1")
# shellcheck source=scripts/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ -f "$source_archive" ]] || fail 'Backup file does not exist.'
lock_project
connect_docker
assert_scope
backup_dir
stage=$(mktemp -d "$ROOT/backups/restore-XXXXXXXX")
# Keep staged files private for inspection if a later step fails.
trap 'printf "Restore stopped. Staged files are in %s\n" "$stage" >&2' ERR
# The running deployment remains untouched until every archive entry and the staged
# Compose configuration have passed validation and the administrator has confirmed.
python3 scripts/archive.py extract "$source_archive" "$stage"
validate "$stage" >/dev/null
if (( EUID != 1000 )); then
    as_root chown -R 1000:1000 "$stage/config"
    as_root chown "$EUID:$(id -g)" "$stage/config"
fi
printf 'Restore %s? Existing files will be retained in %s/previous and Jitsi will be stopped. Type restore to continue: ' "$source_archive" "$stage"
read -r answer
[[ "$answer" == restore ]] || fail 'Restore cancelled.'

# Remove existing containers before moving bind source directories: a stopped container
# can otherwise retain its original mount configuration and restart against stale state.
running=''
if [[ -n $(engine ps -aq --filter "label=com.docker.compose.project=$PROJECT") ]]; then
    check_files
    running=$(compose ps --status running --services)
    if ! compose down; then
        if [[ -n "$running" ]]; then
            readarray -t services <<< "$running"
            compose up -d --no-deps "${services[@]}" || true
        fi
        fail 'Could not stop the previous deployment.'
    fi
fi
# Keep the previous directory under backups/ as a recoverable snapshot. If replacement
# fails, the swap helper unwinds completed moves and we attempt to restore prior service.
if ! python3 scripts/archive.py swap "$ROOT" "$stage"; then
    if [[ -n "$running" ]]; then
        readarray -t services <<< "$running"
        compose up -d --no-deps "${services[@]}" || true
    fi
    fail "Restore could not replace files. Inspect $stage before retrying."
fi
printf 'Restore complete. Previous files: %s/previous\nRun ./scripts/install.sh to start the restored deployment.\n' "$stage"
