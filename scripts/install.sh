#!/usr/bin/env bash
set -Eeuo pipefail
# shellcheck source=scripts/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

case "$#:${1:-}" in
    0:) ;;
    1:--enable-boot-recovery)
        ((EUID == 1000)) || fail 'Boot recovery requires UID 1000. Run without sudo or omit the flag.'
        ;;
    *) fail 'Usage: scripts/install.sh [--enable-boot-recovery]' ;;
esac

# shellcheck source=/dev/null
source /etc/os-release
case "${ID:-} ${ID_LIKE:-}" in
    *arch*) family=arch ;;
    *debian*|*ubuntu*) family=debian ;;
    *) fail "Unsupported Linux distribution: ${ID:-unknown}." ;;
esac

# Apt reports candidate versions even when the Compose package name differs across distros.
# Filter out unavailable packages before deciding which repository to use.
apt_candidate() {
    LC_ALL=C apt-cache policy "$1" | awk '/Candidate:/ && $2 != "(none)" {print $2}'
}

# Prefer distribution packages and preserve existing Docker installations. The upstream
# signed repository is a fallback for known base releases; apt must not remove other packages.
install_debian_docker() {
    local package version base suite repo key
    local -a engine_packages=()
    as_root apt-get update
    if ! command -v docker >/dev/null; then engine_packages=(docker.io); fi
    for package in docker-compose-v2 docker-compose docker-compose-plugin; do
        version=$(apt_candidate "$package")
        if [[ -z "$version" ]] || ! dpkg --compare-versions "$version" ge 2; then continue; fi
        if ((${#engine_packages[@]})) && [[ "$package" == docker-compose-plugin && -n $(apt_candidate docker-ce) ]]; then
            engine_packages=(docker-ce docker-ce-cli containerd.io)
        fi
        if ((${#engine_packages[@]} == 0)) || [[ -n $(apt_candidate "${engine_packages[0]}") ]]; then
            as_root apt-get install --no-remove -y "${engine_packages[@]}" "$package"
            return
        fi
    done

    base=${ID:-}
    suite=${VERSION_CODENAME:-}
    if [[ "$base" == linuxmint ]]; then
        if [[ -n ${UBUNTU_CODENAME:-} ]]; then
            base=ubuntu
            suite=$UBUNTU_CODENAME
        elif [[ -r /etc/debian_version ]]; then
            base=debian
            case $(cat /etc/debian_version) in
                12.*) suite=bookworm ;;
                13.*) suite=trixie ;;
            esac
        fi
    fi
    case "$base/$suite" in
        debian/bullseye|debian/bookworm|debian/trixie|ubuntu/jammy|ubuntu/noble|ubuntu/resolute|ubuntu/stonking) ;;
        *) fail "Install Docker and Compose manually for ${ID:-unknown} ($suite)." ;;
    esac
    # Keep the fallback source and key scoped to this installation. Duplicate entries
    # with different signing keys can make apt fail, so leave existing repo setup to its owner.
    repo="https://download.docker.com/linux/$base"
    if grep -Rsq 'download.docker.com/linux/' /etc/apt/sources.list /etc/apt/sources.list.d 2>/dev/null; then
        fail 'A Docker repository already exists. Repair its configuration before installing Compose.'
    fi
    as_root apt-get install --no-remove -y ca-certificates curl
    as_root install -d -m 0755 /etc/apt/keyrings
    key=$(mktemp)
    if ! curl -fsSL "$repo/gpg" -o "$key"; then
        rm -f -- "$key"
        fail 'Could not download Docker signing key.'
    fi
    as_root install -m 0644 "$key" /etc/apt/keyrings/jitsi-homelab-docker.asc
    rm -f -- "$key"
    printf 'deb [arch=%s signed-by=/etc/apt/keyrings/jitsi-homelab-docker.asc] %s %s stable\n' \
        "$(dpkg --print-architecture)" "$repo" "$suite" |
        as_root tee /etc/apt/sources.list.d/jitsi-homelab-docker.list >/dev/null
    as_root apt-get update
    if ((${#engine_packages[@]})); then engine_packages=(docker-ce docker-ce-cli containerd.io); fi
    as_root apt-get install --no-remove -y "${engine_packages[@]}" docker-compose-plugin
}

# Install only missing host tools first; full OS updates are an administrator task.
packages=()
if [[ "$family" == arch ]]; then
    command -v python3 >/dev/null || packages+=(python)
    command -v flock >/dev/null || packages+=(util-linux)
else
    command -v python3 >/dev/null || packages+=(python3)
    command -v flock >/dev/null || packages+=(util-linux)
fi
command -v ss >/dev/null || packages+=(iproute2)
if ((${#packages[@]})); then
    if [[ "$family" == arch ]]; then
        as_root pacman -S --needed "${packages[@]}"
    else
        as_root apt-get update
        as_root apt-get install --no-remove -y "${packages[@]}"
    fi
fi
lock_project

# Once the tools are available, lock all project-specific changes and reuse Docker if possible.
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
    if [[ "$family" == arch ]]; then
        packages=(docker-compose)
        command -v docker >/dev/null || packages+=(docker)
        as_root pacman -S --needed "${packages[@]}"
    else
        install_debian_docker
    fi
fi
if ! engine info >/dev/null 2>&1 && ! as_root systemctl is-active --quiet docker; then
    as_root systemctl enable --now docker
fi
connect_docker
assert_scope
if [[ ! -e .env && ! -L .env ]]; then
    install -m 600 .env.example .env
fi
check_files
# Existing Prosody data depends on its original service passwords even if containers are gone.
# Missing secrets in that situation must be recovered from a backup rather than regenerated.
existing=no
if [[ -n $(engine ps -aq --filter "label=com.docker.compose.project=$PROJECT") ]] ||
    state_command test -d "$ROOT/config/storage/prosody/data"; then
    existing=yes
fi
# Compose resolves the dotenv without invoking a shell. Generate secrets only on first setup.
compose config --format json | python3 scripts/project.py secrets "$ROOT" "$existing"
url=$(validate "$ROOT")
prepare_storage
start_project
printf 'Jitsi URL: %s\nCreate a meeting host account using docs/SECURITY.md.\n' "$url"
if [[ ${1:-} == --enable-boot-recovery ]]; then
    # Installation succeeded. Release the install lock before the manager takes it.
    exec 9>&-
    exec ./scripts/boot-recovery.sh enable
fi
