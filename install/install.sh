#!/usr/bin/env bash
# One-line installer for IIC-OSIC-TOOLS + the iic-osic-tools MCP server + skills (Linux, macOS).
#
#   quick (defaults):  curl -fsSL https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.sh | bash
#   step by step:      curl -fsSL https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.sh | bash -s -- --interactive
#   preview:           ... | bash -s -- --dry-run
#   Chinese messages:  ... | bash -s -- --lang zh      (default: IIC_LANG, then the system locale)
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

interactive=0; dry=0; engine=docker; lang=""
for a in "$@"; do
  case "$a" in
    --lang=*) lang="${a#--lang=}" ;;
    -i|--interactive) interactive=1 ;;
    --dry-run) dry=1 ;;
    --engine=podman) engine=podman ;;
    -h|--help) ;;
  esac
done
prev=""; for a in "$@"; do [ "$prev" = "--engine" ] && engine="$a"; [ "$prev" = "--lang" ] && lang="$a"; prev="$a"; done
# message language: --lang, then IIC_LANG, then the system locale (setup.py follows the same rule)
[ -z "$lang" ] && lang="${IIC_LANG:-}"
[ -z "$lang" ] && case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in zh*) lang=zh ;; esac
case "$lang" in zh*) lang=zh ;; *) lang=en ;; esac
export IIC_LANG="$lang"
t() { if [ "$lang" = zh ]; then printf '%s' "$2"; else printf '%s' "$1"; fi; }  # t "english" "中文"

say()  { printf '\033[1m==>\033[0m %s\n' "$*"; }
warn() { printf '  ! %s\n' "$*" >&2; }
ask_yn() {  # question default(y/n) -> 0 for yes
  local d=$2 ans=""
  if [ "$interactive" = 1 ] && [ -r /dev/tty ]; then
    printf '  ? %s [%s] ' "$1" "$([ "$d" = y ] && echo Y/n || echo y/N)" > /dev/tty
    read -r ans < /dev/tty || ans=""
  fi
  ans=${ans:-$d}; [[ "$ans" =~ ^[Yy] || "$ans" == 是* ]]
}

# --- python
PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
    PY=$(command -v "$c"); break
  fi
done
if [ -z "$PY" ]; then
  warn "$(t "Python 3.8+ is required (the MCP server uses only the standard library)." "需要 Python 3.8+（MCP 服务器只用标准库）。")"
  case "$(uname -s)" in
    Darwin) warn "$(t "install it with: xcode-select --install   (or: brew install python)" "安装方法：xcode-select --install（或：brew install python）")" ;;
    *)      warn "$(t "install it with your package manager, e.g. sudo apt install python3" "请用包管理器安装，例如 sudo apt install python3")" ;;
  esac
  exit 1
fi
say "python: $PY"

# --- container engine
engine_ok() { command -v "$engine" >/dev/null 2>&1 && "$engine" info >/dev/null 2>&1; }
if ! command -v "$engine" >/dev/null 2>&1; then
  warn "$(t "$engine is not installed." "$engine 未安装。")"
  if [ "$dry" = 1 ]; then
    warn "$(t "(dry run) would offer to run the official IIC-OSIC-TOOLS installer: curl -fsSL $UPSTREAM | bash" "（演练）将提供运行 IIC-OSIC-TOOLS 官方安装程序：curl -fsSL $UPSTREAM | bash")"
  elif [ -r /dev/tty ] && { [ "$interactive" = 0 ] || ask_yn "$(t "run the official IIC-OSIC-TOOLS prerequisites installer now?" "现在运行 IIC-OSIC-TOOLS 官方的前置条件安装程序？")" y; }; then
    say "$(t "running the official IIC-OSIC-TOOLS installer (it asks before each step)" "正在运行 IIC-OSIC-TOOLS 官方安装程序（每一步都会先征求同意，提示为英文）")"
    tmp=$(mktemp); curl -fsSL "$UPSTREAM" -o "$tmp"; bash "$tmp" < /dev/tty || true; rm -f "$tmp"
  fi
  if ! command -v "$engine" >/dev/null 2>&1; then
    warn "$(t "install Docker (or Podman), start it, then run this installer again." "请安装并启动 Docker（或 Podman），然后重新运行本安装程序。")"
    [ "$dry" = 1 ] || exit 1
  fi
fi
if command -v "$engine" >/dev/null 2>&1 && ! engine_ok; then
  if [ "$(uname -s)" = Darwin ] && [ "$engine" = docker ] && [ "$dry" = 0 ]; then
    say "$(t "starting Docker Desktop ..." "正在启动 Docker Desktop ……")"; open -a Docker || true
    for _ in $(seq 1 60); do engine_ok && break; sleep 3; done
  fi
  if ! engine_ok; then
    warn "$(t "$engine is installed but not reachable." "$engine 已安装，但无法连接。")"
    warn "$(t "Linux: sudo systemctl start docker; and if 'permission denied': sudo usermod -aG docker \$USER, then log out and in." "Linux：sudo systemctl start docker；如果提示 permission denied：sudo usermod -aG docker \$USER，然后注销并重新登录。")"
    [ "$dry" = 1 ] || exit 1
  fi
fi

# --- this repository
if [ -f "$(dirname "${BASH_SOURCE[0]:-$0}")/setup.py" ] && [ -z "${IIC_MCP_FORCE_CLONE:-}" ]; then
  SRC="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"     # run from a clone
  say "$(t "using the local repository $SRC" "使用本地仓库 $SRC")"
else
  SRC="$DEST"
  [ "$dry" = 1 ] && SRC="$(mktemp -d)/iic-osic-mcp"     # a dry run works on a temporary copy and leaves $DEST alone
  if [ -d "$DEST/.git" ] && [ "$dry" = 0 ]; then
    say "$(t "updating $DEST" "正在更新 $DEST")"
    if [ -n "$(git -C "$DEST" status --porcelain)" ]; then   # e.g. setup.py of another clone copied its server here
      warn "$(t "local changes in $DEST are kept in git stash" "$DEST 中的本地修改已保存到 git stash")"
      git -C "$DEST" -c user.name=iic-osic-mcp -c user.email=installer@localhost stash push -q -u || true
    fi
    git -C "$DEST" fetch -q --depth 1 origin "$REF" && git -C "$DEST" checkout -q FETCH_HEAD || warn "$(t "update failed, using the existing copy" "更新失败，使用现有副本")"
  elif command -v git >/dev/null 2>&1; then
    say "$(t "cloning $REPO_URL ($REF) into $SRC" "正在把 $REPO_URL（$REF）克隆到 $SRC")"
    rm -rf "$SRC.tmp"
    git clone -q --depth 1 --branch "$REF" "$REPO_URL" "$SRC.tmp" || { warn "$(t "git clone failed" "git clone 失败")"; exit 1; }
    [ -d "$SRC" ] && mv "$SRC" "$SRC.old.$(date +%s)"; mv "$SRC.tmp" "$SRC"
  else
    say "$(t "downloading $REPO_URL ($REF) into $SRC" "正在把 $REPO_URL（$REF）下载到 $SRC")"
    tmp=$(mktemp -d); curl -fsSL "$REPO_URL/archive/$REF.tar.gz" | tar xz -C "$tmp"
    [ -d "$SRC" ] && mv "$SRC" "$SRC.old.$(date +%s)"; mv "$tmp"/* "$SRC"; rmdir "$tmp"
  fi
fi

if [ ! -f "$SRC/install/setup.py" ]; then
  warn "$(t "could not get the repository from $REPO_URL ($REF): check the URL and network, set IIC_MCP_REPO/IIC_MCP_REF, or clone it and run install/install.sh from the clone" "无法从 $REPO_URL（$REF）获取仓库：请检查网址和网络，设置 IIC_MCP_REPO/IIC_MCP_REF，或者自己克隆后在克隆目录中运行 install/install.sh")"
  exit 1
fi

# --- the rest is the same on every platform
say "$(t "running setup" "正在运行安装程序")"
if [ "$interactive" = 1 ] && [ -r /dev/tty ]; then
  exec "$PY" "$SRC/install/setup.py" --home "$DEST" "$@" < /dev/tty
else
  exec "$PY" "$SRC/install/setup.py" --home "$DEST" "$@"
fi
