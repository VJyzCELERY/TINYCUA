#!/bin/sh
# TinyCUA installer for Linux and macOS.
#
# Downloads the TinyCUA source, writes .env from .env.example and starts the
# Docker container. Run it again to update; .env and your data are kept.
#
#   curl -fsSL https://raw.githubusercontent.com/VJyzCELERY/TINYCUA/main/install.sh | sh
#
# Environment:
#   TINYCUA_HOME  Install folder (default: ~/tinycua).
#   TINYCUA_REF   Branch, tag or commit to install (default: main).
set -eu

REPO=VJyzCELERY/TINYCUA
REF=${TINYCUA_REF:-main}
DIR=${TINYCUA_HOME:-$HOME/tinycua}

fail() {
    echo "install: $*" >&2
    exit 1
}

# Print the last value of KEY in .env, or nothing.
setting() {
    sed -n "s/^$1=//p" .env | tail -n 1
}

for tool in curl tar docker; do
    command -v "$tool" >/dev/null 2>&1 || fail "$tool is required but was not found"
done
docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 is required (docker compose)"
docker info >/dev/null 2>&1 || fail "Docker is not running, or this user may not use it"

mkdir -p "$DIR"
cd "$DIR"

echo "Downloading TinyCUA ($REF) into $(pwd)"
archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
curl -fsSL "https://github.com/$REPO/archive/$REF.tar.gz" -o "$archive" ||
    fail "could not download $REF from github.com/$REPO"
tar -xzf "$archive" --strip-components=1

if [ ! -f .env ]; then
    cp .env.example .env
    # The data folder needs a Linux filesystem owned by the container's user
    # (id 1000); anywhere else the Docker volume is used.
    if [ "$(uname -s)" != Linux ] || [ "$(id -u)" != 1000 ]; then
        printf '\n# Set by install.sh: this computer needs the Docker volume.\nTINYCUA_DATA=tinycua-data\n' >>.env
    fi
fi

# Docker would create missing folders as root, which the container cannot write.
data=$(setting TINYCUA_DATA)
case $data in */*) mkdir -p "$data" ;; esac
workspace=$(setting TINYCUA_WORKSPACE)
mkdir -p "${workspace:-workspace}"

docker compose up --build -d

port=$(setting TINYCUA_PORT)
echo "TinyCUA is running at http://127.0.0.1:${port:-8765}"
echo "Stop it with: cd \"$(pwd)\" && docker compose down"
