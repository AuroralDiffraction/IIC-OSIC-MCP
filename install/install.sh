#!/usr/bin/env bash
# One-line installer for IIC-OSIC-TOOLS + the iic-osic-tools MCP server + skills (Linux, macOS).
#
#   quick (defaults):  curl -fsSL https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.sh | bash
#   step by step:      curl -fsSL https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.sh | bash -s -- --interactive
#   preview:           ... | bash -s -- --dry-run
#   more options:      ... | bash -s -- --help     (all options are passed to install/setup.py)
#
# What it does
#   1. checks for python3 and Docker/Podman; if Docker is missing, offers to run the official
#      IIC-OSIC-TOOLS prerequisites installer (https://osic.tools/install.sh, asks before each step)
#   2. clones or updates this repository into $IIC_MCP_HOME (default ~/.iic-osic-mcp)
#   3. runs install/setup.py: pulls and starts the container, registers the MCP server with
#      Claude Desktop / Claude Code, packages and installs the skills, runs a self-check
#
# Environment: IIC_MCP_HOME, IIC_MCP_REPO (git URL), IIC_MCP_REF (branch/tag, default main)
set -euo pipefail

REPO_URL="${IIC_MCP_REPO:-https://github.com/AuroralDiffraction/IIC-OSIC-MCP}"
REF="${IIC_MCP_REF:-main}"
DEST="${IIC_MCP_HOME:-$HOME/.iic-osic-mcp}"
UPSTREAM="https://osic.tools/install.sh"

interactive=0; dry=0; engine=docker
for a in "$@"; do
  case "$a" in
    -i|--interactive) interactive=1 ;;
    --dry-run) dry=1 ;;
    --engine=podman) engine=podman ;;
    -h|--help) ;;
  esac
done
prev=""; for a in "$@"; do [ "$prev" = "--engine" ] && engine="$a"; prev="$a"; done

say()  { printf '\033[1m==>\033[0m %s\n' "$*"; }
warn() { printf '  ! %s\n' "$*" >&2; }
ask_yn() {  # question default(y/n) -> 0 for yes
  local d=$2 ans=""
  if [ "$interactive" = 1 ] && [ -r /dev/tty ]; then
    printf '  ? %s [%s] ' "$1" "$([ "$d" = y ] && echo Y/n || echo y/N)" > /dev/tty
    read -r ans < /dev/tty || ans=""
  fi
  ans=${ans:-$d}; [[ "$ans" =~ ^[Yy] ]]
}

# --- python
PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
    PY=$(command -v "$c"); break
  fi
done
if [ -z "$PY" ]; then
  warn "Python 3.8+ is required (the MCP server uses only the standard library)."
  case "$(uname -s)" in
    Darwin) warn "install it with: xcode-select --install   (or: brew install python)" ;;
    *)      warn "install it with your package manager, e.g. sudo apt install python3" ;;
  esac
  exit 1
fi
say "python: $PY"

# --- container engine
engine_ok() { command -v "$engine" >/dev/null 2>&1 && "$engine" info >/dev/null 2>&1; }
if ! command -v "$engine" >/dev/null 2>&1; then
  warn "$engine is not installed."
  if [ "$dry" = 1 ]; then
    warn "(dry run) would offer to run the official IIC-OSIC-TOOLS installer: curl -fsSL $UPSTREAM | bash"
  elif [ -r /dev/tty ] && { [ "$interactive" = 0 ] || ask_yn "run the official IIC-OSIC-TOOLS prerequisites installer now?" y; }; then
    say "running the official IIC-OSIC-TOOLS installer (it asks before each step)"
    tmp=$(mktemp); curl -fsSL "$UPSTREAM" -o "$tmp"; bash "$tmp" < /dev/tty || true; rm -f "$tmp"
  fi
  if ! command -v "$engine" >/dev/null 2>&1; then
    warn "install Docker (or Podman), start it, then run this installer again."
    [ "$dry" = 1 ] || exit 1
  fi
fi
if command -v "$engine" >/dev/null 2>&1 && ! engine_ok; then
  if [ "$(uname -s)" = Darwin ] && [ "$engine" = docker ] && [ "$dry" = 0 ]; then
    say "starting Docker Desktop ..."; open -a Docker || true
    for _ in $(seq 1 60); do engine_ok && break; sleep 3; done
  fi
  if ! engine_ok; then
    warn "$engine is installed but not reachable."
    warn "Linux: sudo systemctl start docker; and if 'permission denied': sudo usermod -aG docker \$USER, then log out and in."
    [ "$dry" = 1 ] || exit 1
  fi
fi

# --- this repository
if [ -f "$(dirname "${BASH_SOURCE[0]:-$0}")/setup.py" ] && [ -z "${IIC_MCP_FORCE_CLONE:-}" ]; then
  SRC="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"     # run from a clone
  say "using the local repository $SRC"
else
  SRC="$DEST"
  if [ -d "$DEST/.git" ]; then
    say "updating $DEST"
    git -C "$DEST" fetch -q --depth 1 origin "$REF" && git -C "$DEST" checkout -q FETCH_HEAD || warn "update failed, using the existing copy"
  elif command -v git >/dev/null 2>&1; then
    say "cloning $REPO_URL ($REF) into $DEST"
    rm -rf "$DEST.tmp"
    git clone -q --depth 1 --branch "$REF" "$REPO_URL" "$DEST.tmp" || { warn "git clone failed"; exit 1; }
    [ -d "$DEST" ] && mv "$DEST" "$DEST.old.$(date +%s)"; mv "$DEST.tmp" "$DEST"
  else
    say "downloading $REPO_URL ($REF) into $DEST"
    tmp=$(mktemp -d); curl -fsSL "$REPO_URL/archive/$REF.tar.gz" | tar xz -C "$tmp"
    [ -d "$DEST" ] && mv "$DEST" "$DEST.old.$(date +%s)"; mv "$tmp"/* "$DEST"; rmdir "$tmp"
  fi
fi

if [ ! -f "$SRC/install/setup.py" ]; then
  warn "could not get the repository from $REPO_URL ($REF): check the URL and network, set IIC_MCP_REPO/IIC_MCP_REF, or clone it and run install/install.sh from the clone"
  exit 1
fi

# --- the rest is the same on every platform
say "running setup"
if [ "$interactive" = 1 ] && [ -r /dev/tty ]; then
  exec "$PY" "$SRC/install/setup.py" --home "$DEST" "$@" < /dev/tty
else
  exec "$PY" "$SRC/install/setup.py" --home "$DEST" "$@"
fi
