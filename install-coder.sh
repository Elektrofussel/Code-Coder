#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${CODER_REPO_URL:-https://git.ezzmor.cloud/ezzmor/Code-Coder.git}"
INSTALL_DIR="${CODER_INSTALL_DIR:-/opt/code-coder}"
BIN_LINK="${CODER_BIN_LINK:-/usr/local/bin/coder}"
CONTROL_BIN_LINK="${CODER_CONTROL_BIN_LINK:-/usr/local/bin/code-coder-control}"
BRANCH="${CODER_BRANCH:-main}"

DRY_RUN=0
INSTALL_CODE_CODER=1
INSTALL_SYSTEM_DEPS=1
INSTALL_SHELL_HOOK=1
ALLOW_OVERWRITE=1
INSTALL_CLAUDE=1
INSTALL_CODEX=0

SUDO_CMD=()
TARGET_USER=""
TARGET_HOME=""
TARGET_GROUP=""
BASHRC_TARGET=""

log() {
  echo "[coder-installer] $*"
}

warn() {
  echo "[coder-installer] WARNING: $*" >&2
}

die() {
  echo "[coder-installer] ERROR: $*" >&2
  exit 1
}

print_help() {
  cat <<'EOF'
Usage: install-coder.sh [options]

Installiert oder aktualisiert Code-Coder und optional die lokalen Agent-CLIs.

Standardverhalten:
  - aktualisiert/klont Code-Coder nach /opt/code-coder
  - installiert/aktualisiert Claude Code
  - richtet Symlinks und Bash-Completion ein

Optionen:
  -h, --help            Diese Hilfe anzeigen und beenden
  --dry-run             Nur geplante Schritte ausgeben, nichts schreiben
  --repo-url URL        Git-Repository fuer Code-Coder
  --branch NAME         Git-Branch fuer Code-Coder
  --install-dir DIR     Zielverzeichnis fuer das Repo
  --bin-link PATH       Symlink fuer den coder-Befehl
  --control-bin-link P  Symlink fuer code-coder-control
  --target-user USER    Zieluser fuer ~/.bashrc und User-Completion
  --with-codex          Codex CLI per npm -g installieren/aktualisieren
  --skip-claude         Claude Code Install/Update ueberspringen
  --skip-system-deps    apt Runtime-Dependencies nicht anfassen
  --skip-shell-hook     Bash-Completion-Dateien/Hook nicht schreiben
  --agents-only         Nur Agent-CLIs aktualisieren, Code-Coder-Repo auslassen
  --code-coder-only     Nur Code-Coder aktualisieren, keine Agent-CLIs
  --no-hard-reset       Lokale Aenderungen im Install-Repo nicht automatisch ueberschreiben

Beispiele:
  bash install-coder.sh
  bash install-coder.sh --help
  bash install-coder.sh --dry-run --with-codex
  bash install-coder.sh --code-coder-only
  bash install-coder.sh --agents-only --with-codex
  curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --with-codex
EOF
}

quote_cmd() {
  local quoted=()
  local arg=""
  for arg in "$@"; do
    quoted+=("$(printf '%q' "$arg")")
  done
  printf '%s\n' "${quoted[*]}"
}

run_cmd() {
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: $(quote_cmd "$@")"
    return 0
  fi
  "$@"
}

run_privileged_cmd() {
  run_cmd "${SUDO_CMD[@]}" "$@"
}

need_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "Missing command: $1"
}

is_target_home_path() {
  local path="$1"
  case "$path" in
    "$TARGET_HOME"|"$TARGET_HOME"/*) return 0 ;;
    *) return 1 ;;
  esac
}

ensure_dir() {
  local dir="$1"
  if is_target_home_path "$dir"; then
    if [ "$DRY_RUN" -eq 1 ]; then
      log "DRY-RUN: mkdir -p $(printf '%q' "$dir")"
    elif [ "${EUID}" -eq 0 ]; then
      install -d -m 755 -o "$TARGET_USER" -g "$TARGET_GROUP" "$dir"
    else
      mkdir -p "$dir"
    fi
  else
    run_privileged_cmd mkdir -p "$dir"
  fi
}

chown_target_path_if_needed() {
  local path="$1"
  if [ "${EUID}" -eq 0 ] && is_target_home_path "$path"; then
    chown "$TARGET_USER:$TARGET_GROUP" "$path"
  fi
}

write_managed_block() {
  local path="$1"
  local name="$2"
  local content="$3"
  local start="# >>> coder managed ${name} >>>"
  local end="# <<< coder managed ${name} <<<"
  local tmp=""

  ensure_dir "$(dirname "$path")"
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: update managed block '$name' in $(printf '%q' "$path")"
    return 0
  fi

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
  chown_target_path_if_needed "$path"
}

write_text_file() {
  local path="$1"
  local content="$2"

  ensure_dir "$(dirname "$path")"
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: write $(printf '%q' "$path")"
    return 0
  fi

  if is_target_home_path "$path"; then
    printf '%s' "$content" > "$path"
    chown_target_path_if_needed "$path"
    return 0
  fi

  if [ "${#SUDO_CMD[@]}" -gt 0 ]; then
    printf '%s' "$content" | "${SUDO_CMD[@]}" tee "$path" >/dev/null
  else
    printf '%s' "$content" > "$path"
  fi
}

parse_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      -h|--help)
        print_help
        exit 0
        ;;
      --dry-run)
        DRY_RUN=1
        ;;
      --repo-url)
        shift
        [ "$#" -gt 0 ] || die "--repo-url erwartet einen Wert"
        REPO_URL="$1"
        ;;
      --branch)
        shift
        [ "$#" -gt 0 ] || die "--branch erwartet einen Wert"
        BRANCH="$1"
        ;;
      --install-dir)
        shift
        [ "$#" -gt 0 ] || die "--install-dir erwartet einen Wert"
        INSTALL_DIR="$1"
        ;;
      --bin-link)
        shift
        [ "$#" -gt 0 ] || die "--bin-link erwartet einen Wert"
        BIN_LINK="$1"
        ;;
      --control-bin-link)
        shift
        [ "$#" -gt 0 ] || die "--control-bin-link erwartet einen Wert"
        CONTROL_BIN_LINK="$1"
        ;;
      --target-user)
        shift
        [ "$#" -gt 0 ] || die "--target-user erwartet einen Wert"
        TARGET_USER="$1"
        ;;
      --with-codex)
        INSTALL_CODEX=1
        ;;
      --skip-claude)
        INSTALL_CLAUDE=0
        ;;
      --skip-system-deps)
        INSTALL_SYSTEM_DEPS=0
        ;;
      --skip-shell-hook)
        INSTALL_SHELL_HOOK=0
        ;;
      --agents-only)
        INSTALL_CODE_CODER=0
        ;;
      --code-coder-only|--skip-agents)
        INSTALL_CLAUDE=0
        INSTALL_CODEX=0
        ;;
      --no-hard-reset)
        ALLOW_OVERWRITE=0
        ;;
      *)
        die "Unknown option: $1 (nutze --help)"
        ;;
    esac
    shift
  done
}

resolve_target_user() {
  if [ -z "$TARGET_USER" ]; then
    TARGET_USER="${SUDO_USER:-$(id -un)}"
  fi
  TARGET_HOME="$(getent passwd "$TARGET_USER" 2>/dev/null | cut -d: -f6 || true)"
  if [ -z "$TARGET_HOME" ]; then
    TARGET_HOME="$HOME"
  fi
  TARGET_GROUP="$(id -gn "$TARGET_USER" 2>/dev/null || echo "$TARGET_USER")"
  BASHRC_TARGET="${TARGET_HOME}/.bashrc"
}

prepare_privilege_mode() {
  if [ "${EUID}" -ne 0 ]; then
    SUDO_CMD=(sudo)
    if [ "$DRY_RUN" -ne 1 ]; then
      need_cmd sudo
    fi
  else
    SUDO_CMD=()
  fi
}

validate_requested_actions() {
  if [ "$INSTALL_CODE_CODER" -eq 0 ] && [ "$INSTALL_CLAUDE" -eq 0 ] && [ "$INSTALL_CODEX" -eq 0 ]; then
    die "Nichts zu tun: weder Code-Coder noch Agent-Updates ausgewaehlt"
  fi
}

check_prerequisites() {
  if [ "$DRY_RUN" -eq 1 ]; then
    return 0
  fi

  if [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    need_cmd git
    need_cmd python3
  fi
  if [ "$INSTALL_CLAUDE" -eq 1 ]; then
    need_cmd curl
  fi
}

show_plan() {
  log "Plan:"
  log "- code-coder : $([ "$INSTALL_CODE_CODER" -eq 1 ] && echo yes || echo no)"
  log "- claude     : $([ "$INSTALL_CLAUDE" -eq 1 ] && echo yes || echo no)"
  log "- codex      : $([ "$INSTALL_CODEX" -eq 1 ] && echo yes || echo no)"
  log "- system-deps: $([ "$INSTALL_SYSTEM_DEPS" -eq 1 ] && echo yes || echo no)"
  log "- shell-hook : $([ "$INSTALL_SHELL_HOOK" -eq 1 ] && echo yes || echo no)"
  log "- dry-run    : $([ "$DRY_RUN" -eq 1 ] && echo yes || echo no)"
}

install_or_update_repo() {
  ensure_dir "$(dirname "$INSTALL_DIR")"

  if [ -d "$INSTALL_DIR/.git" ]; then
    log "Updating existing install at $INSTALL_DIR"
    if [ "$DRY_RUN" -ne 1 ] && ! "${SUDO_CMD[@]}" git -C "$INSTALL_DIR" diff --quiet 2>/dev/null; then
      if [ "$ALLOW_OVERWRITE" -eq 1 ]; then
        warn "Local modifications detected in $INSTALL_DIR"
        log "Stashing changes before update..."
        run_privileged_cmd git -C "$INSTALL_DIR" stash --include-untracked
      else
        die "Lokale Aenderungen in $INSTALL_DIR gefunden. Bereinige sie oder starte ohne --no-hard-reset."
      fi
    fi
    run_privileged_cmd git -C "$INSTALL_DIR" fetch --all --prune
    run_privileged_cmd git -C "$INSTALL_DIR" checkout -B "$BRANCH" "origin/$BRANCH"
  else
    if [ -e "$INSTALL_DIR" ]; then
      if [ "$ALLOW_OVERWRITE" -eq 1 ]; then
        warn "$INSTALL_DIR existiert, ist aber kein Git-Checkout. Verzeichnis wird ersetzt."
        run_privileged_cmd rm -rf "$INSTALL_DIR"
      else
        die "$INSTALL_DIR existiert bereits und wuerde ueberschrieben. Entferne es manuell oder starte ohne --no-hard-reset."
      fi
    fi
    log "Fresh install to $INSTALL_DIR"
    run_privileged_cmd git clone --branch "$BRANCH" "$REPO_URL" "$INSTALL_DIR"
  fi

  run_privileged_cmd chmod +x "$INSTALL_DIR/coder.sh"
  run_privileged_cmd chmod +x "$INSTALL_DIR/coder-control.sh"
}

install_system_dependencies() {
  local packages=(tmux python3-rich python3-cryptography bash-completion)
  if [ "$INSTALL_CODEX" -eq 1 ]; then
    packages+=(nodejs npm)
  fi

  if [ "$INSTALL_SYSTEM_DEPS" -ne 1 ]; then
    return 0
  fi

  if ! command -v apt-get >/dev/null 2>&1; then
    warn "apt-get nicht gefunden. Runtime-Dependencies bitte manuell installieren: ${packages[*]}"
    return 0
  fi

  log "Installing runtime dependencies (${packages[*]})..."
  if [ "$DRY_RUN" -eq 1 ]; then
    run_privileged_cmd apt-get -qq update
    run_privileged_cmd apt-get -o Dpkg::Use-Pty=0 -y -qq install "${packages[@]}"
    return 0
  fi

  export DEBIAN_FRONTEND=noninteractive
  export APT_LISTCHANGES_FRONTEND=none
  if ! "${SUDO_CMD[@]}" apt-get -qq update || ! "${SUDO_CMD[@]}" apt-get -o Dpkg::Use-Pty=0 -y -qq install "${packages[@]}"; then
    warn "Einige Runtime-Dependencies konnten nicht installiert werden. TUI oder Agent-CLIs koennten fehlen."
  fi
}

install_or_update_claude() {
  log "Installing/updating Claude Code via https://claude.ai/install.sh ..."
  log "NOTE: This downloads and executes a remote script. Review at https://claude.ai/install.sh"
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: curl -fsSL https://claude.ai/install.sh | bash"
    return 0
  fi
  if curl -fsSL https://claude.ai/install.sh | bash; then
    log "Claude Code installed/updated successfully."
  else
    warn "Claude Code install failed (continuing anyway)."
  fi
}

install_or_update_codex() {
  log "Installing/updating Codex CLI via npm -g ..."
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: npm install -g @openai/codex"
    return 0
  fi
  if ! command -v npm >/dev/null 2>&1; then
    warn "npm nicht gefunden. Installiere nodejs/npm oder starte erneut ohne --skip-system-deps."
    return 0
  fi
  if "${SUDO_CMD[@]}" npm install -g @openai/codex; then
    log "Codex CLI installed/updated successfully."
  else
    warn "Codex CLI install failed (continuing anyway)."
  fi
}

install_symlinks() {
  run_privileged_cmd ln -sf "$INSTALL_DIR/coder.sh" "$BIN_LINK"
  run_privileged_cmd ln -sf "$INSTALL_DIR/coder-control.sh" "$CONTROL_BIN_LINK"
}

smoke_check() {
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: smoke-check $(printf '%q' "$BIN_LINK") --help"
    return 0
  fi
  if ! "$BIN_LINK" --help >/dev/null 2>&1; then
    die "coder command not runnable"
  fi
}

install_completion() {
  local completion_script=""
  local completion_hook_content=""
  local target=""

  if [ "$INSTALL_SHELL_HOOK" -ne 1 ]; then
    return 0
  fi

  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: refresh bash completion via $BIN_LINK completion bash"
    write_managed_block "$BASHRC_TARGET" "coder-bash-completion" "<bash completion hook>"
    return 0
  fi

  completion_script="$("$BIN_LINK" completion bash 2>/dev/null || true)"
  if [ -z "$completion_script" ]; then
    warn "Konnte keine Bash-Completion von $BIN_LINK erzeugen."
    return 0
  fi

  if [ "${EUID}" -eq 0 ]; then
    write_text_file "/usr/share/bash-completion/completions/coder" "$completion_script"
    write_text_file "/etc/bash_completion.d/coder" "$completion_script"
  else
    target="$TARGET_HOME/.local/share/bash-completion/completions/coder"
    write_text_file "$target" "$completion_script"
  fi

  completion_hook_content="$(cat <<'EOF'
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
elif [ -f "$HOME/.local/share/bash-completion/completions/coder" ]; then
  . "$HOME/.local/share/bash-completion/completions/coder"
elif command -v coder >/dev/null 2>&1; then
  eval "$(coder completion bash 2>/dev/null)"
fi
EOF
)"
  write_managed_block "$BASHRC_TARGET" "coder-bash-completion" "$completion_hook_content"
}

print_summary() {
  local installed_commit="unknown"
  if [ "$INSTALL_CODE_CODER" -eq 1 ] && [ "$DRY_RUN" -ne 1 ]; then
    installed_commit="$("${SUDO_CMD[@]}" git -C "$INSTALL_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown)"
  fi

  log "$([ "$DRY_RUN" -eq 1 ] && echo "Dry-run complete." || echo "Done.")"
  echo "- repo: $REPO_URL"
  echo "- dir : $INSTALL_DIR"
  echo "- bin : $BIN_LINK"
  echo "- control bin: $CONTROL_BIN_LINK"
  if [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    echo "- commit: $installed_commit"
  fi
  echo "- claude: $([ "$INSTALL_CLAUDE" -eq 1 ] && echo selected || echo skipped)"
  echo "- codex : $([ "$INSTALL_CODEX" -eq 1 ] && echo selected || echo skipped)"
  if [ "$INSTALL_SHELL_HOOK" -eq 1 ] && [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    echo "- bashrc hook: $BASHRC_TARGET"
  fi
  if [ "$DRY_RUN" -eq 0 ] && [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    echo "Try: coder admin   (AI Control Center einrichten)"
  fi
}

main() {
  parse_args "$@"
  prepare_privilege_mode
  resolve_target_user
  validate_requested_actions
  check_prerequisites
  show_plan

  if [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    install_or_update_repo
  fi

  install_system_dependencies

  if [ "$INSTALL_CLAUDE" -eq 1 ]; then
    install_or_update_claude
  fi
  if [ "$INSTALL_CODEX" -eq 1 ]; then
    install_or_update_codex
  fi

  if [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    install_symlinks
    smoke_check
    install_completion
  fi

  print_summary
}

if [ "${BASH_SOURCE[0]:-$0}" = "$0" ]; then
  main "$@"
fi
