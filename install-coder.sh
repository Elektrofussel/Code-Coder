#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${CODER_REPO_URL:-https://git.ezzmor.cloud/ezzmor/Code-Coder.git}"
INSTALL_DIR="${CODER_INSTALL_DIR:-/opt/code-coder}"
BIN_LINK="${CODER_BIN_LINK:-/usr/local/bin/coder}"
BRANCH="${CODER_BRANCH:-main}"

if [ "${EUID}" -ne 0 ]; then
  SUDO="sudo"
else
  SUDO=""
fi

TARGET_USER="${SUDO_USER:-$(id -un)}"
TARGET_HOME="$(getent passwd "$TARGET_USER" 2>/dev/null | cut -d: -f6)"
if [ -z "$TARGET_HOME" ]; then
  TARGET_HOME="$HOME"
fi
BASHRC_TARGET="${TARGET_HOME}/.bashrc"

need_cmd() {
  command -v "$1" >/dev/null 2>&1 || { echo "Missing command: $1"; exit 1; }
}

write_managed_block() {
  local path="$1"
  local name="$2"
  local content="$3"
  local start="# >>> coder managed ${name} >>>"
  local end="# <<< coder managed ${name} <<<"
  local tmp=""

  mkdir -p "$(dirname "$path")"
  if [ -f "$path" ]; then
    tmp="$(mktemp)"
    awk -v start="$start" -v end="$end" '
      $0 == start { skip=1; next }
      $0 == end { skip=0; next }
      !skip { print }
    ' "$path" > "$tmp"
    mv "$tmp" "$path"
  fi

  if [ -s "$path" ]; then
    printf '\n' >> "$path"
  fi
  printf '%s\n%s\n%s\n' "$start" "$content" "$end" >> "$path"
}

need_cmd git
need_cmd python3
need_cmd curl

$SUDO mkdir -p "$(dirname "$INSTALL_DIR")"

if [ -d "$INSTALL_DIR/.git" ]; then
  echo "[coder-installer] Updating existing install at $INSTALL_DIR"
  # Check for local modifications before overwriting
  if ! $SUDO git -C "$INSTALL_DIR" diff --quiet 2>/dev/null; then
    echo "[coder-installer] WARNING: Local modifications detected in $INSTALL_DIR"
    echo "[coder-installer] Stashing changes before update..."
    $SUDO git -C "$INSTALL_DIR" stash --include-untracked || true
  fi
  $SUDO git -C "$INSTALL_DIR" fetch --all --prune
  $SUDO git -C "$INSTALL_DIR" checkout "$BRANCH"
  $SUDO git -C "$INSTALL_DIR" reset --hard "origin/$BRANCH"
else
  echo "[coder-installer] Fresh install to $INSTALL_DIR"
  $SUDO rm -rf "$INSTALL_DIR"
  $SUDO git clone --branch "$BRANCH" "$REPO_URL" "$INSTALL_DIR"
fi

$SUDO chmod +x "$INSTALL_DIR/coder.sh"

# best-effort runtime deps for TUI
if [ "${EUID}" -eq 0 ]; then
  export DEBIAN_FRONTEND=noninteractive
  export APT_LISTCHANGES_FRONTEND=none
  echo "[coder-installer] Installing runtime dependencies (tmux, python3-rich, python3-cryptography, bash-completion)..."
  if ! (apt-get -qq update && apt-get -o Dpkg::Use-Pty=0 -y -qq install tmux python3-rich python3-cryptography bash-completion) 2>&1; then
    echo "[coder-installer] WARNING: Some runtime dependencies could not be installed. TUI may not work correctly."
  fi
fi

# Install or update Claude Code
echo "[coder-installer] Installing/updating Claude Code via https://claude.ai/install.sh ..."
echo "[coder-installer] NOTE: This downloads and executes a remote script. Review at https://claude.ai/install.sh"
if curl -fsSL https://claude.ai/install.sh | bash; then
  echo "[coder-installer] Claude Code installed/updated successfully."
else
  echo "[coder-installer] WARNING: Claude Code install failed (continuing anyway)."
fi
$SUDO ln -sf "$INSTALL_DIR/coder.sh" "$BIN_LINK"
$SUDO chmod +x "$INSTALL_DIR/coder-control.sh"
$SUDO ln -sf "$INSTALL_DIR/coder-control.sh" "/usr/local/bin/code-coder-control"

# smoke check
if ! "$BIN_LINK" --help >/dev/null 2>&1; then
  echo "[coder-installer] ERROR: coder command not runnable"
  exit 2
fi

# best-effort bash completion
COMPLETION_SCRIPT="$("$BIN_LINK" completion bash 2>/dev/null || true)"
if [ -n "$COMPLETION_SCRIPT" ]; then
  if [ "${EUID}" -eq 0 ]; then
    COMPLETION_TARGETS=(
      "/usr/share/bash-completion/completions/coder"
      "/etc/bash_completion.d/coder"
    )
  else
    COMPLETION_TARGETS=(
      "$HOME/.local/share/bash-completion/completions/coder"
    )
  fi
  for target in "${COMPLETION_TARGETS[@]}"; do
    mkdir -p "$(dirname "$target")"
    printf '%s' "$COMPLETION_SCRIPT" > "$target"
  done
  COMPLETION_HOOK_CONTENT="$(cat <<'EOF'
# Load bash-completion and the coder completion script for interactive shells.
case $- in
  *i*) ;;
  *) return ;;
esac
if [ -f /usr/share/bash-completion/bash_completion ]; then
  . /usr/share/bash-completion/bash_completion
elif [ -f /etc/bash_completion ]; then
  . /etc/bash_completion
fi
if [ -f /usr/share/bash-completion/completions/coder ]; then
  . /usr/share/bash-completion/completions/coder
elif [ -f /etc/bash_completion.d/coder ]; then
  . /etc/bash_completion.d/coder
elif command -v coder >/dev/null 2>&1; then
  eval "$(coder completion bash 2>/dev/null)"
fi
EOF
)"
  write_managed_block "$BASHRC_TARGET" "coder-bash-completion" "$COMPLETION_HOOK_CONTENT"
fi

echo "[coder-installer] Done."
echo "- repo: $REPO_URL"
echo "- dir : $INSTALL_DIR"
echo "- bin : $BIN_LINK"
INSTALLED_COMMIT=$(git -C "$INSTALL_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown)
echo "- commit: $INSTALLED_COMMIT"
if [ -n "${COMPLETION_SCRIPT:-}" ]; then
  echo "- bash completion: installed (open a new shell or run: eval \"\$(coder completion bash)\")"
  echo "- bashrc hook: $BASHRC_TARGET"
fi
echo "Try: coder admin   (AI Control Center einrichten)"
