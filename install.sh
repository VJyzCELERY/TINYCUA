#!/bin/sh
# TinyCUA installer for Linux and macOS.
#
# Linux: installs TinyCUA on this computer, with `tinycua-server` and `tinycua`
# on your PATH. macOS cannot run TinyCUA directly (it needs bubblewrap and
# Xvfb), so there it is built and started in Docker instead.
# Run it again to update; your data and settings are kept.
#
#   curl -fsSL https://raw.githubusercontent.com/VJyzCELERY/TINYCUA/main/install.sh | sh
#
# Environment:
#   TINYCUA_HOME  Folder for the TinyCUA source
#                 (default: ~/.local/share/tinycua/app on Linux, ~/tinycua on macOS).
#   TINYCUA_REF   Branch, tag or commit to install (default: main).
set -eu

REPO=VJyzCELERY/TINYCUA
REF=${TINYCUA_REF:-main}
PORT=48765

fail() {
    echo "install: $*" >&2
    exit 1
}

# need TOOL HINT: stop with HINT unless TOOL is on the PATH.
need() {
    command -v "$1" >/dev/null 2>&1 || fail "$1 is required but was not found. $2"
}

# ask QUESTION: true only when the user answers yes on the terminal.
ask() {
    { printf '%s [y/N] ' "$1" >/dev/tty; } 2>/dev/null || return 1
    read -r reply </dev/tty || return 1
    case $reply in y | Y | yes) return 0 ;; esac
    return 1
}

# setting KEY: print the last value of KEY in .env, or nothing.
setting() {
    sed -n "s/^$1=//p" .env | tail -n 1
}

# download DIR: unpack the TinyCUA source into DIR and change into it.
download() {
    need curl "Install curl with your package manager."
    need tar "Install tar with your package manager."
    mkdir -p "$1"
    cd "$1"
    echo "Downloading TinyCUA ($REF) into $(pwd)"
    archive=$(mktemp)
    trap 'rm -f "$archive"' EXIT
    curl -fsSL "https://github.com/$REPO/archive/$REF.tar.gz" -o "$archive" ||
        fail "could not download $REF from github.com/$REPO"
    tar -xzf "$archive" --strip-components=1
}

# Install bubblewrap and Xvfb if they are missing, after asking.
system_packages() {
    missing=
    command -v bwrap >/dev/null 2>&1 || missing="$missing bubblewrap"
    command -v Xvfb >/dev/null 2>&1 || missing="$missing xvfb"
    [ -n "$missing" ] || return 0
    command -v apt-get >/dev/null 2>&1 ||
        fail "missing system packages:$missing. Install them with your package manager, then run this again."
    ask "TinyCUA needs$missing. Install with sudo apt-get?" ||
        fail "install them with: sudo apt-get install -y$missing"
    # shellcheck disable=SC2086  # one word per package
    sudo apt-get install -y $missing
}

# Install on this computer: build the web UI, then install the server and CLI.
install_native() {
    need uv "Install it with: curl -LsSf https://astral.sh/uv/install.sh | sh"
    need npm "Install Node.js from https://nodejs.org/en/download"
    system_packages
    download "${TINYCUA_HOME:-$HOME/.local/share/tinycua/app}"

    echo "Building the web UI"
    (cd src/tinycua-web && npm ci && npm run build)
    echo "Installing tinycua-server and tinycua"
    # Editable, so the server finds the web UI built next to it.
    uv tool install --force --editable ./src/tinycua-backend

    echo
    echo "TinyCUA is installed. Start it with: tinycua-server"
    echo "Then open http://127.0.0.1:$PORT"
    command -v tinycua-server >/dev/null 2>&1 ||
        echo "tinycua-server is not on your PATH yet: run 'uv tool update-shell' and open a new terminal."
}

# Build and start the Docker container (macOS).
install_docker() {
    need docker "Install Docker Desktop from https://docs.docker.com/get-docker/"
    docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 is required (docker compose)"
    docker info >/dev/null 2>&1 || fail "Docker is not running. Start Docker Desktop and try again."
    download "${TINYCUA_HOME:-$HOME/tinycua}"

    if [ ! -f .env ]; then
        cp .env.example .env
        # macOS folders cannot hold the sandbox data, so the Docker volume is used.
        printf '\n# Set by install.sh.\nTINYCUA_DATA=tinycua-data\n' >>.env
    fi
    workspace=$(setting TINYCUA_WORKSPACE)
    workspace=${workspace:-$(pwd)/workspace}
    mkdir -p "$workspace"

    docker compose up --build -d

    port=$(setting TINYCUA_PORT)
    echo "TinyCUA is running at http://127.0.0.1:${port:-$PORT}"
    echo "Use a workdir under $workspace"
    echo "Stop it with: cd \"$(pwd)\" && docker compose down"
}

case $(uname -s) in
Linux) install_native ;;
Darwin) install_docker ;;
*) fail "this system is not supported. On Windows use install.ps1." ;;
esac
