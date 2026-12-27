#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
real_docker=$(command -v docker)
tmp=$(mktemp -d)
# CI runners may use a different UID than the Jitsi container; the fixture models ownership.
state_access() {
    if (( EUID == 1000 || EUID == 0 )); then "$@"; else sudo -- "$@"; fi
}
trap 'state_access rm -rf -- "$tmp"' EXIT
project="$tmp/project"
state="$tmp/state"
mkdir -p "$project" "$state" "$tmp/bin"
cp -R "$ROOT/scripts" "$project/"
cp "$ROOT/compose.yaml" "$ROOT/.env.example" "$project/"
printf '%s\n' "$real_docker" > "$state/real-docker"
cat > "$tmp/bin/docker" <<'MOCK'
#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")/.." && pwd)
state="$here/state"
if [[ ${1:-} == --host ]]; then shift 2; fi
case "$1" in
    info) if [[ -f "$state/offline" ]]; then exit 1; fi; exit 0 ;;
    ps) if [[ -f "$state/exists" ]]; then echo abc; fi; exit 0 ;;
    image)
        if [[ -f "$state/retagged" ]]; then echo other-image; else echo saved-image; fi; exit 0 ;;
    inspect)
        case "$3" in
            *config-hash*) echo "$(cat "$state/$4.hash") saved-image fixture:$4" ;;
            *State.Status*)
                if grep -Fxq "$4" "$state/running"; then echo 'running healthy 0 0'; else echo 'exited unchecked 1 1'; fi ;;
            *State.Error*) echo 'cannot assign requested address SECRET_CANARY' ;;
            *HostConfig.PortBindings*)
                table='{"8000/tcp":[{"HostIp":"127.0.0.1","HostPort":"8000"}],"8443/tcp":[{"HostIp":"127.0.0.1","HostPort":"8443"}]}'
                if [[ $4 == jvb ]]; then table='{"10000/udp":[{"HostIp":"127.0.0.1","HostPort":"10000"}]}'; fi
                active=$table
                if [[ -f "$state/drift-$4" ]]; then active='{}'; fi
                if [[ -f "$state/transient" && $4 == web ]]; then active='{}'; rm "$state/transient"; fi
                if [[ -f "$state/changed" ]]; then table='{}'; fi
                if [[ -f "$state/invalid" ]]; then active='invalid'; fi
                echo "[$active,$table]" ;;
            *RestartPolicy*)
                if [[ -f "$state/occupied" ]]; then
                    echo '["other","","","/SECRET_OWNER","always",{"80/tcp":[{"HostIp":"0.0.0.0","HostPort":"8000"}]}]'
                else
                    echo '["","","","","no",{}]'
                fi ;;
            *project.working_dir*) if [[ -f "$state/foreign" ]]; then echo /other; else echo "$here/project"; fi ;;
            *project.config_files*) echo "$here/project/compose.yaml" ;;
            *) printf '[{"com.docker.compose.project":"jitsi-linux-homelab","com.docker.compose.project.working_dir":"%s","com.docker.compose.service":"web"},{}]\n' "$here/project" ;;
        esac
        exit 0 ;;
    compose) shift ;;
    *) exit 1 ;;
esac
if [[ "$1" == version ]]; then exit 0; fi
args=("$@")
while [[ "$1" == --* || "$1" == -f ]]; do shift 2; done
case "$1" in
    config) exec "$(cat "$state/real-docker")" compose "${args[@]}" ;;
    logs) echo 'acme error SECRET_CANARY' ;;
    ps) if [[ ${2:-} == -aq ]]; then
            if [[ ! -f "$state/missing-$3" ]]; then echo "$3"; fi
        elif [[ "$*" == *'--status running'* && -f "$state/running" ]]; then cat "$state/running"; fi ;;
    pull) echo pull >> "$state/actions" ;;
    up) if [[ "$*" == *--force-recreate* ]]; then
            echo "$*" >> "$state/recreated"
            if [[ ! -f "$state/stuck" ]]; then
                for arg in "$@"; do
                    if [[ $arg == web || $arg == jvb ]]; then rm -f "$state/drift-$arg"; fi
                done
            fi
        elif [[ "$*" == *--no-recreate* ]]; then
            echo "$*" >> "$state/recovery"
            rm -f "$state/missing-web"
        fi
        touch "$state/exists"; printf '%s\n' web prosody jicofo jvb > "$state/running"; echo up >> "$state/actions" ;;
    stop) : > "$state/running"; echo stop >> "$state/actions" ;;
    start) shift; printf '%s\n' "$@" > "$state/running"; echo start >> "$state/actions" ;;
    down) rm -f "$state/exists"; : > "$state/running"; echo down >> "$state/actions" ;;
    *) echo "Unexpected mock command: $1" >&2; exit 1 ;;
esac
MOCK
cat > "$tmp/bin/ss" <<'MOCK'
#!/usr/bin/env bash
here=$(cd -- "$(dirname -- "$0")/.." && pwd)
if [[ "$2" == -ltn && -f "$here/state/conflict" ]]; then
    echo 'LISTEN 0 128 127.0.0.1:8443 0.0.0.0:*'
fi
MOCK
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH"
cd "$project"

# A real Compose parser is used; Docker daemon and sockets are mocked.
install -m 600 .env.example .env
# shellcheck disable=SC2016 # intentional literal hostile dotenv value
printf '\nUNTRUSTED=\x27$(touch executed)\x27\n' >> .env
./scripts/install.sh
[[ ! -e executed && $(stat -c %a .env) == 600 && $(stat -c %a config) == 700 ]]
first=$(sha256sum .env)
./scripts/install.sh
[[ $(sha256sum .env) == "$first" ]]
cp .env "$state/original.env"
for service in web jvb; do
    "$real_docker" compose config --hash "$service" | cut -d' ' -f2 > "$state/$service.hash"
done
# Missing service credentials on a deployed project must fail without rotation.
sed -i '/^JVB_AUTH_PASSWORD=/d' .env
missing=$(sha256sum .env)
if ./scripts/install.sh; then echo 'Expected missing credential failure' >&2; exit 1; fi
[[ $(sha256sum .env) == "$missing" ]]
cp "$state/original.env" .env
state_access test -d config/storage/prosody
state_access test -d config/storage/web
state_access test -d config/tmp/web-load-test
state_access test -d config/web/custom-ca
state_access test -d config/prosody/custom-ca
[[ $(state_access stat -c '%u:%g' config/storage/prosody) == 1000:1000 ]]

# Validate each public configuration with the actual Compose parser.
cp .env ipv4.env
cat >> ipv4.env <<'ENV'
PUBLIC_URL=https://jitsi.example.com
WEB_BIND_ADDRESS=192.168.50.10
HTTP_PORT=80
HTTPS_PORT=443
MEDIA_BIND_ADDRESS=192.168.50.10
JVB_ADVERTISE_IPS=203.0.113.10,192.168.50.10
ENABLE_LETSENCRYPT=1
LETSENCRYPT_DOMAIN=jitsi.example.com
LETSENCRYPT_EMAIL=host@example.com
ENV
# Validate the example using the real Compose parser without a Docker daemon.
validate_mode() {
    "$real_docker" compose --env-file "$1" config --format json |
        state_access python3 scripts/project.py validate "$project"
}
[[ $(validate_mode ipv4.env) == https://jitsi.example.com ]]
cp ipv4.env ipv6.env
cat >> ipv6.env <<'ENV'
WEB_BIND_ADDRESS=[2001:db8:50::10]
MEDIA_BIND_ADDRESS=[2001:db8:50::10]
JVB_ADVERTISE_IPS=2001:db8:50::10
DOCKER_IPV6=true
LETSENCRYPT_LISTEN_IPV6=1
ENV
[[ $(validate_mode ipv6.env) == https://jitsi.example.com ]]
# Exercise the resolved ACME flag rather than only the published IPv6 socket.
[[ $("$real_docker" compose --env-file ipv6.env config --format json |
    python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["web"]["environment"]["Le_Listen_V6"])') == 1 ]]
cp ipv6.env missing-acme-ipv6.env
printf '\nLETSENCRYPT_LISTEN_IPV6=\n' >> missing-acme-ipv6.env
if output=$(validate_mode missing-acme-ipv6.env 2>&1); then
    echo 'Expected missing IPv6 ACME listener failure' >&2; exit 1
fi
[[ "$output" == *'LETSENCRYPT_LISTEN_IPV6=1'* ]]

cp ipv6.env invalid-ipv6.env
printf '\nDOCKER_IPV6=false\n' >> invalid-ipv6.env
if validate_mode invalid-ipv6.env; then echo 'Expected disabled Docker IPv6 failure' >&2; exit 1; fi
# Link-local IPv6 cannot be a Docker host binding or an advertised media candidate.
for setting in WEB_BIND_ADDRESS MEDIA_BIND_ADDRESS JVB_ADVERTISE_IPS; do
    cp ipv6.env link-local.env
    value='[fe80::1234]'
    if [[ "$setting" == JVB_ADVERTISE_IPS ]]; then value='fe80::1234'; fi
    printf '\n%s=%s\n' "$setting" "$value" >> link-local.env
    if output=$(validate_mode link-local.env 2>&1); then
        echo "Expected link-local address rejection for $setting" >&2
        exit 1
    fi
    [[ "$output" == *"$setting"* && "$output" == *'link-local'* ]]
done
cp ipv4.env proxy.env
cat >> proxy.env <<'ENV'
WEB_BIND_ADDRESS=192.168.50.20
HTTP_PORT=8000
HTTPS_PORT=8443
MEDIA_BIND_ADDRESS=192.168.50.20
JVB_ADVERTISE_IPS='203.0.113.10#10001,192.168.50.20'
DISABLE_HTTPS=1
ENABLE_LETSENCRYPT=0
ENV
[[ $(validate_mode proxy.env) == https://jitsi.example.com ]]
cp ipv4.env dual.env
cat >> dual.env <<'ENV'
DOCKER_IPV6=true
LETSENCRYPT_LISTEN_IPV6=1
JVB_ADVERTISE_IPS=203.0.113.10,192.168.50.10,2001:db8:50::10
ENV
cp compose.yaml dual-compose.yaml
python3 - <<'PYDUAL'
from pathlib import Path
p = Path('dual-compose.yaml')
s = p.read_text().replace("        volumes:\n            - ./config/web:/config:Z", "            - '[2001:db8:50::10]:80:8000'\n            - '[2001:db8:50::10]:443:8443'\n        volumes:\n            - ./config/web:/config:Z").replace("        volumes:\n            - ./config/jvb:/config:Z", "            - '[2001:db8:50::10]:10000:10000/udp'\n        volumes:\n            - ./config/jvb:/config:Z")
p.write_text(s)
PYDUAL
"$real_docker" compose -f dual-compose.yaml --env-file dual.env config --format json |
    state_access python3 scripts/project.py validate "$project" >/dev/null

# Port conflicts and another checkout are rejected before changes to containers.
touch "$state/conflict"
if ./scripts/install.sh; then echo 'Expected port conflict failure' >&2; exit 1; fi
rm "$state/conflict"
touch "$state/foreign"
if ./scripts/uninstall.sh; then echo 'Expected checkout collision failure' >&2; exit 1; fi
rm "$state/foreign"
[[ -f "$state/exists" ]]

# Simulate a reachable frontend independently of CI host listeners.
cat > "$tmp/bin/timeout" <<'MOCK'
#!/usr/bin/env bash
shift
if [[ $3 == frontend ]]; then exit 0; fi
exec "$@"
MOCK
chmod +x "$tmp/bin/timeout"
sed -i '/^web$/d' "$state/running"
if ./scripts/status.sh; then exit 1; fi
./scripts/recover.sh --dry-run
[[ ! -e "$state/recovery" ]]
bundle=$(./scripts/diagnostics.sh)
[[ $(stat -c %a "$bundle") == 600 && $(tar -tzf "$bundle") == report.txt ]]
report=$(tar -xOzf "$bundle" report.txt)
[[ $report == *'web exited'* && $report == *'Check address'* && $report != *SECRET_CANARY* ]]
# Prevent a sudo fallback reaching the real CI daemon during the offline test.
printf '#!/bin/sh\nexit 1\n' > "$tmp/bin/sudo-offline"
chmod +x "$tmp/bin/sudo-offline"
for reason in conflict foreign offline; do
    touch "$state/$reason"
    if [[ $reason == offline ]]; then mv "$tmp/bin/sudo-offline" "$tmp/bin/sudo"; fi
    if ./scripts/recover.sh; then exit 1; fi
    rm "$state/$reason"
    if [[ $reason == offline ]]; then rm "$tmp/bin/sudo"; fi
done
mv .env hidden.env
if ./scripts/recover.sh; then exit 1; fi
mv hidden.env .env
[[ ! -e "$state/recovery" ]]
./scripts/recover.sh
./scripts/recover.sh
touch "$state/missing-web"
./scripts/recover.sh --boot
[[ $(wc -l < "$state/recovery") == 2 ]]
[[ $(grep -Fxc 'up -d --no-deps --no-recreate --pull never --no-build web' "$state/recovery") == 2 ]]
[[ $(sha256sum .env) == "$first" ]]
./scripts/doctor.sh
# Targeted repair requires a verified mismatch, an explicit service and free ports.
reject_repair() {
    if ./scripts/recover.sh "$@"; then echo "Unexpected repair success: $*" >&2; exit 1; fi
    [[ ! -e "$state/recreated" ]]
}
reject_repair --recreate web
reject_repair --recreate prosody
touch "$state/drift-web"
reject_repair
reject_repair --boot
reject_repair --boot --recreate web
reject_repair --recreate jvb
for reason in invalid conflict occupied; do
    touch "$state/$reason"
    reject_repair --recreate web
    rm "$state/$reason"
done
touch "$state/occupied"
bundle=$(./scripts/diagnostics.sh 2>"$state/local")
grep -F 'SECRET_OWNER' "$state/local"
report=$(tar -xOzf "$bundle" report.txt)
[[ $report == *'Current conflict'* && $report == *'restart policy always'* && $report != *SECRET* ]]
rm "$state/occupied"
plan=$(./scripts/recover.sh --dry-run --recreate web)
[[ $plan == *'TCP 8000'* && $plan == *'TCP 8443'* && ! -e "$state/recreated" ]]
./scripts/recover.sh --recreate web
touch "$state/drift-jvb"
./scripts/recover.sh --recreate jvb
[[ $(cat "$state/recreated") == $'up -d --no-deps --force-recreate --pull never --no-build web\nup -d --no-deps --force-recreate --pull never --no-build jvb' ]]
[[ $(sha256sum .env) == "$first" ]]

# Reproduce both stopped services starting without active publications.
mv "$state/recreated" "$state/manual"
printf '%s\n' prosody jicofo > "$state/running"
touch "$state/drift-web" "$state/drift-jvb"
./scripts/recover.sh --boot --repair-ports
[[ $(cat "$state/recreated") == 'up -d --no-deps --force-recreate --pull never --no-build web jvb' ]]
mv "$state/recreated" "$state/auto"
./scripts/recover.sh --repair-ports
touch "$state/transient"
./scripts/recover.sh --repair-ports
touch "$state/drift-web"
./scripts/recover.sh --dry-run --repair-ports
reject_repair --repair-ports --recreate web
# A pending non-port edit or a changed local image must not ride along on a boot repair.
printf '\nENABLE_HTTP_REDIRECT=1\n' >> .env
reject_repair --repair-ports --dry-run
cp "$state/original.env" .env
touch "$state/retagged"
reject_repair --repair-ports
rm "$state/retagged"
for reason in changed occupied invalid; do
    touch "$state/$reason"
    reject_repair --repair-ports
    rm "$state/$reason"
done
touch "$state/stuck"
if ./scripts/recover.sh --repair-ports; then exit 1; fi
[[ $(cat "$state/recreated") == 'up -d --no-deps --force-recreate --pull never --no-build web' ]]
rm "$state/stuck" "$state/drift-web"
[[ $(sha256sum .env) == "$first" ]]

# Exercise the actual installer handoff without giving tests access to systemd.
# Only the disposable fixture has its systemd helper replaced.
cat > scripts/boot.py <<'PYBOOT'
from pathlib import Path
import sys
Path("../state/boot-actions").open("a").write(sys.argv[1] + "\n")
PYBOOT
if ./scripts/boot-recovery.sh typo; then exit 1; fi
if ./scripts/install.sh --unknown; then exit 1; fi
./scripts/boot-recovery.sh status
if ((EUID == 1000)); then
    ./scripts/install.sh --enable-boot-recovery
    touch "$state/offline"
    if ./scripts/boot-recovery.sh enable; then exit 1; fi
    rm "$state/offline"
    [[ $(cat "$state/boot-actions") == $'status\nenable' ]]
else
    if ./scripts/install.sh --enable-boot-recovery; then exit 1; fi
    [[ $(cat "$state/boot-actions") == status ]]
fi
[[ $(sha256sum .env) == "$first" ]]

rm "$tmp/bin/timeout"

# Simulate Prosody and certificate data; capture the exact running subset.
printf 'account\n' | state_access tee config/storage/prosody/account >/dev/null
printf 'certificate\n' | state_access tee config/storage/web/certificate >/dev/null
printf '%s\n' web prosody > "$state/running"
./scripts/backup.sh
[[ $(cat "$state/running") == $'web\nprosody' ]]
shopt -s nullglob
archives=(backups/jitsi-*.tar.gz)
[[ ${#archives[@]} == 1 && $(stat -c %a "${archives[0]}") == 600 ]]
archive=${archives[0]}
tar -tzf "$archive" | grep -Fx 'config/storage/prosody/account' >/dev/null

# Backup rejects links, clears incomplete archives and resumes stopped services.
state_access ln -s /etc/passwd config/storage/prosody/unsafe
if ./scripts/backup.sh; then echo 'Expected unsafe archive failure' >&2; exit 1; fi
state_access rm config/storage/prosody/unsafe
[[ $(cat "$state/running") == $'web\nprosody' ]]
archives=(backups/jitsi-*.tar.gz)
partials=(backups/.partial-*)
[[ ${#archives[@]} == 1 && ${#partials[@]} == 0 ]]

# Reject path traversal before stopping or replacing an existing deployment.
python3 - <<'PY'
import io, tarfile
with tarfile.open('backups/invalid.tar.gz', 'w:gz') as archive:
    member = tarfile.TarInfo('../escape')
    member.size = 1
    archive.addfile(member, io.BytesIO(b'x'))
PY
if ./scripts/restore.sh backups/invalid.tar.gz; then echo 'Expected invalid archive failure' >&2; exit 1; fi
[[ ! -e escape && -f "$state/exists" && $(sha256sum .env) == "$first" ]]

printf 'changed\n' | state_access tee config/storage/prosody/account >/dev/null
printf 'restore\n' | ./scripts/restore.sh "$archive"
[[ ! -f "$state/exists" && $(sha256sum .env) == "$first" ]]
[[ $(state_access cat config/storage/prosody/account) == account ]]
previous=(backups/restore-*/previous/config/storage/prosody/account)
# The restore's previous state is private and recoverable.
if (( EUID == 1000 || EUID == 0 )); then
    [[ ${#previous[@]} == 1 && $(cat "${previous[0]}") == changed ]]
else
    [[ $(sudo find backups -path '*/previous/config/storage/prosody/account' -exec cat {} \;) == changed ]]
fi

./scripts/install.sh
./scripts/update.sh
./scripts/uninstall.sh
[[ ! -f "$state/exists" && $(sha256sum .env) == "$first" ]]
[[ $(state_access cat config/storage/web/certificate) == certificate ]]

# A backup can also seed a new checkout without starting containers.
mv config "$state/old-config"
mv .env "$state/old-env"
printf 'restore\n' | ./scripts/restore.sh "$archive"
[[ ! -f "$state/exists" && $(sha256sum .env) == "$first" ]]
[[ $(state_access cat config/storage/prosody/account) == account ]]

printf 'All installer and maintenance tests passed.\n'
