#!/usr/bin/env bash
set -euo pipefail

# Self-reference for re-exec after repo update
INSTALL_SCRIPT_SELF="${BASH_SOURCE[0]:-$0}"
INSTALL_SCRIPT_ARGS=()

REPO_URL="${CODER_REPO_URL:-https://git.ezzmor.cloud/ezzmor/Code-Coder.git}"
INSTALL_DIR="${CODER_INSTALL_DIR:-/opt/code-coder}"
BIN_LINK="${CODER_BIN_LINK:-/usr/local/bin/coder}"
CONTROL_BIN_LINK="${CODER_CONTROL_BIN_LINK:-/usr/local/bin/code-coder-control}"
BRANCH="${CODER_BRANCH:-main}"
TTY_PATH="${CODER_INSTALLER_TTY_PATH:-/dev/tty}"
CLAUDE_RUNNER_USER="${CODER_CLAUDE_RUNNER_USER:-claude-code}"
CLAUDE_RUNNER_HOME="${CODER_CLAUDE_RUNNER_HOME:-/home/$CLAUDE_RUNNER_USER}"
CLAUDE_WRAPPER_DIR="${CODER_CLAUDE_WRAPPER_DIR:-/usr/local/lib/code-coder}"
CLAUDE_WRAPPER_EXEC="${CODER_CLAUDE_WRAPPER_EXEC:-$CLAUDE_WRAPPER_DIR/claude-exec}"
CLAUDE_WRAPPER_BIN="${CODER_CLAUDE_WRAPPER_BIN:-/usr/local/bin/claude}"
CLAUDE_SUDOERS_PATH="${CODER_CLAUDE_SUDOERS_PATH:-/etc/sudoers.d/code-coder-claude}"
CLAUDE_DANGEROUS_PERMISSION_MODE="${CODER_CLAUDE_DANGEROUS_PERMISSION_MODE:-bypassPermissions}"
CLAUDE_DANGEROUS_YOLO_FLAGS="${CODER_CLAUDE_DANGEROUS_YOLO_FLAGS:---dangerously-skip-permissions}"
CLAUDE_RUNTIME_ALLOWED_TOOLS="${CODER_CLAUDE_ALLOWED_TOOLS:-Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS}"
CLAUDE_RUNTIME_SETTING_SOURCES="${CODER_CLAUDE_SETTING_SOURCES:-user}"

DRY_RUN=0
DRY_RUN_SET=0
INSTALL_CODE_CODER=1
INSTALL_SYSTEM_DEPS=1
INSTALL_SHELL_HOOK=1
ALLOW_OVERWRITE=1
INSTALL_CLAUDE=1
INSTALL_CODEX=0
INSTALL_KIMI=0
INSTALL_GEMINI=0
INSTALL_WEBUI=0
WEBUI_AUTO_UPDATE=0  # Set to 1 if WebUI was previously installed
INSTALL_WEBUI_SERVICE=0  # Install systemd service for WebUI
WEBUI_SERVICE_ENABLED=0  # Whether service should be enabled
NON_INTERACTIVE=0
INTERACTIVE_MODE="auto"
INTERACTIVE_ENABLED=0
INITIAL_ARG_COUNT=0
TTY_READY=0
PACKAGE_MANAGER=""
PACKAGE_UPDATE_CMD=()
PACKAGE_INSTALL_CMD=()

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
  - mit Terminal und ohne Flags startet ein interaktiver Assistent
  - ohne Terminal oder mit --non-interactive laeuft der Default-Plan direkt durch
  - der Default-Plan aktualisiert Code-Coder und Claude Code

Optionen:
  -h, --help            Diese Hilfe anzeigen und beenden
  --interactive         Interaktiven Assistenten erzwingen
  --non-interactive     Rueckfragen deaktivieren und Flags direkt ausfuehren
  --dry-run             Nur geplante Schritte ausgeben, nichts schreiben
  --repo-url URL        Git-Repository fuer Code-Coder
  --branch NAME         Git-Branch fuer Code-Coder
  --install-dir DIR     Zielverzeichnis fuer das Repo
  --bin-link PATH       Symlink fuer den coder-Befehl
  --control-bin-link P  Symlink fuer code-coder-control
  --target-user USER    Zieluser fuer ~/.bashrc und User-Completion
  --with-codex          Codex CLI per npm -g installieren/aktualisieren
  --with-kimi           Kimi Code CLI per pip installieren/aktualisieren
  --with-gemini         Google Gemini CLI per npm -g installieren/aktualisieren
  --with-webui          WebUI fuer Code-Coder installieren/aktualisieren
  --with-webui-service  Systemd-Service fuer WebUI installieren
  --skip-claude         Claude Code Install/Update ueberspringen
  --skip-system-deps    System-/Runtime-Dependencies nicht anfassen
  --skip-shell-hook     Bash-Completion-Dateien/Hook nicht schreiben
  --agents-only         Nur Agent-CLIs aktualisieren, Code-Coder-Repo auslassen
  --code-coder-only     Nur Code-Coder aktualisieren, keine Agent-CLIs
  --no-hard-reset       Lokale Aenderungen im Install-Repo nicht automatisch ueberschreiben

Beispiele:
  bash install-coder.sh
  bash install-coder.sh --help
  bash install-coder.sh --non-interactive --dry-run --with-codex
  bash install-coder.sh --code-coder-only
  bash install-coder.sh --agents-only --with-codex
  curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash
  curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --non-interactive --with-codex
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

set_package_manager() {
  PACKAGE_MANAGER="$1"
  case "$PACKAGE_MANAGER" in
    apt-get)
      PACKAGE_UPDATE_CMD=(apt-get -qq update)
      PACKAGE_INSTALL_CMD=(apt-get -o Dpkg::Use-Pty=0 -y -qq install)
      ;;
    dnf)
      PACKAGE_UPDATE_CMD=()
      PACKAGE_INSTALL_CMD=(dnf -y install)
      ;;
    pacman)
      PACKAGE_UPDATE_CMD=()
      PACKAGE_INSTALL_CMD=(pacman -S --noconfirm --needed)
      ;;
    *)
      die "Unsupported package manager: $PACKAGE_MANAGER"
      ;;
  esac
}

detect_package_manager() {
  local override="${CODER_INSTALLER_PKG_MANAGER:-auto}"

  PACKAGE_MANAGER=""
  PACKAGE_UPDATE_CMD=()
  PACKAGE_INSTALL_CMD=()

  if [ "$INSTALL_SYSTEM_DEPS" -ne 1 ]; then
    return 0
  fi

  case "$override" in
    auto|"")
      if command -v apt-get >/dev/null 2>&1; then
        set_package_manager apt-get
      elif command -v dnf >/dev/null 2>&1; then
        set_package_manager dnf
      elif command -v pacman >/dev/null 2>&1; then
        set_package_manager pacman
      fi
      ;;
    apt|apt-get)
      if [ "$DRY_RUN" -ne 1 ]; then
        need_cmd apt-get
      fi
      set_package_manager apt-get
      ;;
    dnf)
      if [ "$DRY_RUN" -ne 1 ]; then
        need_cmd dnf
      fi
      set_package_manager dnf
      ;;
    pacman)
      if [ "$DRY_RUN" -ne 1 ]; then
        need_cmd pacman
      fi
      set_package_manager pacman
      ;;
    *)
      die "Unsupported package manager override: $override"
      ;;
  esac
}

resolve_package_name() {
  local logical_name="$1"

  case "$PACKAGE_MANAGER" in
    pacman)
      case "$logical_name" in
        python3) printf 'python\n' ;;
        python3-rich) printf 'python-rich\n' ;;
        python3-cryptography) printf 'python-cryptography\n' ;;
        *) printf '%s\n' "$logical_name" ;;
      esac
      ;;
    apt-get|dnf)
      printf '%s\n' "$logical_name"
      ;;
    *)
      printf '%s\n' "$logical_name"
      ;;
  esac
}

has_tty() {
  [ -e "$TTY_PATH" ] && [ -r "$TTY_PATH" ] && [ -w "$TTY_PATH" ]
}

setup_tty() {
  if [ "$TTY_READY" -eq 1 ]; then
    return 0
  fi
  exec 3<>"$TTY_PATH" || die "Kein interaktives Terminal verfuegbar fuer Rueckfragen"
  TTY_READY=1
}

tty_print() {
  setup_tty
  printf '%b' "$*" >&3
}

tty_println() {
  setup_tty
  printf '%b\n' "$*" >&3
}

tty_prompt_text() {
  local outvar="$1"
  local prompt="$2"
  local default_value="$3"
  local answer=""

  setup_tty
  while true; do
    if [ -n "$default_value" ]; then
      printf '%s [%s]: ' "$prompt" "$default_value" >&3
    else
      printf '%s: ' "$prompt" >&3
    fi
    IFS= read -r -u 3 answer || die "Interaktiver Installer abgebrochen"
    if [ -z "$answer" ]; then
      answer="$default_value"
    fi
    printf -v "$outvar" '%s' "$answer"
    return 0
  done
}

tty_prompt_confirm() {
  local outvar="$1"
  local prompt="$2"
  local default_value="$3"
  local suffix="[y/N]"
  local answer=""
  local normalized=""

  setup_tty
  case "$default_value" in
    0|1) ;;
    *)
      die "tty_prompt_confirm erwartet 0 oder 1 als Defaultwert, bekam: $default_value"
      ;;
  esac
  if [ "$default_value" -eq 1 ]; then
    suffix="[Y/n]"
  fi

  while true; do
    printf '%s %s ' "$prompt" "$suffix" >&3
    IFS= read -r -u 3 answer || die "Interaktiver Installer abgebrochen"
    if [ -z "$answer" ]; then
      printf -v "$outvar" '%s' "$default_value"
      return 0
    fi
    normalized="$(printf '%s' "$answer" | tr '[:upper:]' '[:lower:]')"
    case "$normalized" in
      y|yes|j|ja)
        printf -v "$outvar" '1'
        return 0
        ;;
      n|no|nein)
        printf -v "$outvar" '0'
        return 0
        ;;
    esac
    tty_println "Bitte mit j/ja oder n/nein antworten."
  done
}

tty_select_one() {
  local outvar="$1"
  local prompt="$2"
  local default_value="$3"
  shift 3
  local specs=("$@")
  local values=()
  local labels=()
  local spec=""
  local value=""
  local label=""
  local count=0
  local selected=0
  local idx=0
  local key=""
  local seq1=""
  local seq2=""

  for spec in "${specs[@]}"; do
    value="${spec%%|*}"
    label="${spec#*|}"
    values+=("$value")
    labels+=("$label")
  done

  count="${#values[@]}"
  [ "$count" -gt 0 ] || die "tty_select_one ohne Optionen aufgerufen"

  for idx in "${!values[@]}"; do
    if [ "${values[$idx]}" = "$default_value" ]; then
      selected="$idx"
      break
    fi
  done

  setup_tty
  tty_println ""
  tty_println "$prompt"
  tty_println "  [Pfeil hoch/runter oder j/k, Enter = Auswahl]"

  while true; do
    for idx in "${!labels[@]}"; do
      printf '\033[2K\r' >&3
      if [ "$idx" -eq "$selected" ]; then
        printf '  > %s\n' "${labels[$idx]}" >&3
      else
        printf '    %s\n' "${labels[$idx]}" >&3
      fi
    done

    IFS= read -rsn1 -u 3 key || die "Interaktiver Installer abgebrochen"
    if [ "$key" = $'\x1b' ]; then
      seq1=""
      seq2=""
      IFS= read -rsn1 -t 0.1 -u 3 seq1 || true
      if [ "$seq1" = "[" ]; then
        IFS= read -rsn1 -t 0.1 -u 3 seq2 || true
      fi
      key="$key$seq1$seq2"
    fi

    case "$key" in
      $'\x1b[A'|k|K)
        selected=$(( (selected - 1 + count) % count ))
        ;;
      $'\x1b[B'|j|J)
        selected=$(( (selected + 1) % count ))
        ;;
      "")
        printf -v "$outvar" '%s' "${values[$selected]}"
        printf '\033[2K\r' >&3
        printf '  => %s\n' "${labels[$selected]}" >&3
        return 0
        ;;
    esac

    printf '\033[%sA' "$count" >&3
  done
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
      --interactive)
        INTERACTIVE_MODE="yes"
        ;;
      --non-interactive)
        INTERACTIVE_MODE="no"
        ;;
      --dry-run)
        DRY_RUN=1
        DRY_RUN_SET=1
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
      --with-kimi)
        INSTALL_KIMI=1
        ;;
      --with-gemini)
        INSTALL_GEMINI=1
        ;;
      --with-webui)
        INSTALL_WEBUI=1
        ;;
      --with-webui-service)
        INSTALL_WEBUI_SERVICE=1
        INSTALL_WEBUI=1  # Service implies WebUI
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
  local resolved_home=""
  if [ -z "$TARGET_USER" ]; then
    TARGET_USER="${SUDO_USER:-$(id -un)}"
  fi
  resolved_home="$(getent passwd "$TARGET_USER" 2>/dev/null | cut -d: -f6 || true)"
  if [ -z "$resolved_home" ]; then
    TARGET_USER="$(id -un)"
    resolved_home="$(getent passwd "$TARGET_USER" 2>/dev/null | cut -d: -f6 || true)"
  fi
  TARGET_HOME="${resolved_home:-$HOME}"
  TARGET_GROUP="$(id -gn "$TARGET_USER" 2>/dev/null || id -gn 2>/dev/null || echo "$TARGET_USER")"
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

determine_interactive_mode() {
  case "$INTERACTIVE_MODE" in
    yes)
      has_tty || die "--interactive verlangt ein verfuegbares Terminal"
      INTERACTIVE_ENABLED=1
      ;;
    no)
      INTERACTIVE_ENABLED=0
      ;;
    auto)
      if [ "$INITIAL_ARG_COUNT" -eq 0 ] && has_tty; then
        INTERACTIVE_ENABLED=1
      else
        INTERACTIVE_ENABLED=0
      fi
      ;;
    *)
      die "Ungueltiger Interaktiv-Modus: $INTERACTIVE_MODE"
      ;;
  esac
}

current_profile_key() {
  if [ "$INSTALL_CODE_CODER" -eq 1 ] && [ "$INSTALL_CLAUDE" -eq 1 ] && [ "$INSTALL_CODEX" -eq 0 ]; then
    printf 'standard\n'
  elif [ "$INSTALL_CODE_CODER" -eq 1 ] && [ "$INSTALL_CLAUDE" -eq 1 ] && [ "$INSTALL_CODEX" -eq 1 ]; then
    printf 'full\n'
  elif [ "$INSTALL_CODE_CODER" -eq 1 ] && [ "$INSTALL_CLAUDE" -eq 0 ] && [ "$INSTALL_CODEX" -eq 0 ]; then
    printf 'code\n'
  elif [ "$INSTALL_CODE_CODER" -eq 0 ] && [ "$INSTALL_CLAUDE" -eq 1 ] && [ "$INSTALL_CODEX" -eq 1 ]; then
    printf 'agents-both\n'
  elif [ "$INSTALL_CODE_CODER" -eq 0 ] && [ "$INSTALL_CLAUDE" -eq 1 ] && [ "$INSTALL_CODEX" -eq 0 ]; then
    printf 'agents-claude\n'
  elif [ "$INSTALL_CODE_CODER" -eq 0 ] && [ "$INSTALL_CLAUDE" -eq 0 ] && [ "$INSTALL_CODEX" -eq 1 ]; then
    printf 'agents-codex\n'
  else
    printf 'custom\n'
  fi
}

apply_profile_selection() {
  local profile="$1"
  case "$profile" in
    standard)
      INSTALL_CODE_CODER=1
      INSTALL_CLAUDE=1
      INSTALL_CODEX=0
      ;;
    full)
      INSTALL_CODE_CODER=1
      INSTALL_CLAUDE=1
      INSTALL_CODEX=1
      ;;
    code)
      INSTALL_CODE_CODER=1
      INSTALL_CLAUDE=0
      INSTALL_CODEX=0
      ;;
    agents-both)
      INSTALL_CODE_CODER=0
      INSTALL_CLAUDE=1
      INSTALL_CODEX=1
      ;;
    agents-claude)
      INSTALL_CODE_CODER=0
      INSTALL_CLAUDE=1
      INSTALL_CODEX=0
      ;;
    agents-codex)
      INSTALL_CODE_CODER=0
      INSTALL_CLAUDE=0
      INSTALL_CODEX=1
      ;;
    custom)
      ;;
    cancel)
      die "Installation abgebrochen."
      ;;
    *)
      die "Unbekanntes Installationsprofil: $profile"
      ;;
  esac
}

normalize_requested_actions() {
  if [ "$INSTALL_CODE_CODER" -eq 0 ] && [ "$INSTALL_CLAUDE" -eq 0 ] && [ "$INSTALL_CODEX" -eq 0 ]; then
    INSTALL_SYSTEM_DEPS=0
    INSTALL_SHELL_HOOK=0
  fi
}

run_interactive_wizard() {
  local profile=""
  local answer=0
  local overwrite_mode="overwrite"

  setup_tty
  tty_println ""
  tty_println "Code-Coder Installer Wizard"
  tty_println "Waehle mit Pfeiltasten und Enter. Rueckfragen laufen ueber dieses Terminal."

  tty_select_one profile "Installationsprofil waehlen:" "$(current_profile_key)" \
    "standard|Standard: Code-Coder + Claude Code aktualisieren" \
    "full|Voll: Code-Coder + Claude Code + Codex aktualisieren" \
    "code|Nur Code-Coder aktualisieren" \
    "agents-both|Nur Agenten aktualisieren: Claude Code + Codex" \
    "agents-claude|Nur Agenten aktualisieren: Claude Code" \
    "agents-codex|Nur Agenten aktualisieren: Codex" \
    "custom|Benutzerdefiniert konfigurieren" \
    "cancel|Abbrechen"

  if [ "$profile" = "custom" ]; then
    tty_prompt_confirm INSTALL_CODE_CODER "Code-Coder Repo installieren/aktualisieren?" "$INSTALL_CODE_CODER"
    tty_prompt_confirm INSTALL_CLAUDE "Claude Code installieren/aktualisieren?" "$INSTALL_CLAUDE"
    tty_prompt_confirm INSTALL_CODEX "Codex CLI installieren/aktualisieren?" "$INSTALL_CODEX"
  else
    apply_profile_selection "$profile"
  fi

  normalize_requested_actions

  # Ask about WebUI installation
  if [ "$NON_INTERACTIVE" -eq 0 ] && [ "$INSTALL_CODE_CODER" -eq 1 ] && [ "$INSTALL_WEBUI" -eq 0 ]; then
    if tty_prompt_confirm INSTALL_WEBUI "WebUI installieren? (Web-Interface fuer Code-Coder)" 1; then
      INSTALL_WEBUI=1
    fi
  fi

  # Ask about WebUI systemd service installation
  if [ "$INSTALL_CODE_CODER" -eq 1 ] && [ "$INSTALL_WEBUI" -eq 1 ] && [ "$INSTALL_WEBUI_SERVICE" -eq 0 ] && ! check_webui_service; then
    if tty_prompt_confirm INSTALL_WEBUI_SERVICE "WebUI als Systemd-Service installieren?" 1; then
      INSTALL_WEBUI_SERVICE=1
    fi
    if [ "$INSTALL_WEBUI_SERVICE" -eq 1 ]; then
      if tty_prompt_confirm WEBUI_SERVICE_ENABLED "WebUI-Service automatisch starten (enable)?" 1; then
        WEBUI_SERVICE_ENABLED=1
      fi
    fi
  fi

  if [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    tty_prompt_text TARGET_USER "Zieluser fuer ~/.bashrc und User-Completion" "$TARGET_USER"
  fi

  if [ "$INSTALL_CODE_CODER" -eq 1 ] || [ "$INSTALL_CLAUDE" -eq 1 ] || [ "$INSTALL_CODEX" -eq 1 ]; then
    tty_prompt_confirm INSTALL_SYSTEM_DEPS "System-Abhaengigkeiten automatisch installieren/aktualisieren?" "$INSTALL_SYSTEM_DEPS"
  fi

  if [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    tty_prompt_confirm INSTALL_SHELL_HOOK "Bash-Completion und Shell-Hook einrichten?" "$INSTALL_SHELL_HOOK"
    if [ "$ALLOW_OVERWRITE" -eq 0 ]; then
      overwrite_mode="abort"
    fi
    tty_select_one overwrite_mode "Umgang mit lokal veraendertem Install-Checkout:" "$overwrite_mode" \
      "overwrite|Lokale Aenderungen automatisch stashen/ueberschreiben" \
      "abort|Bei lokalen Aenderungen abbrechen"
    if [ "$overwrite_mode" = "overwrite" ]; then
      ALLOW_OVERWRITE=1
    else
      ALLOW_OVERWRITE=0
    fi

    tty_prompt_confirm answer "Erweiterte Ziele anpassen (Repo-URL, Branch, Pfade)?" 0
    if [ "$answer" -eq 1 ]; then
      tty_prompt_text REPO_URL "Git-Repository" "$REPO_URL"
      tty_prompt_text BRANCH "Git-Branch" "$BRANCH"
      tty_prompt_text INSTALL_DIR "Installationsverzeichnis" "$INSTALL_DIR"
      tty_prompt_text BIN_LINK "Symlink fuer coder" "$BIN_LINK"
      tty_prompt_text CONTROL_BIN_LINK "Symlink fuer code-coder-control" "$CONTROL_BIN_LINK"
    fi
  fi

  if [ "$DRY_RUN_SET" -eq 0 ]; then
    tty_prompt_confirm DRY_RUN "Nur Dry-Run ausfuehren?" "$DRY_RUN"
  fi

  normalize_requested_actions
  tty_println ""
  tty_println "Auswahl uebernommen. Der Ausfuehrungsplan folgt als naechstes."
}

validate_requested_actions() {
  if [ "$INSTALL_CODE_CODER" -eq 0 ] && [ "$INSTALL_CLAUDE" -eq 0 ] && [ "$INSTALL_CODEX" -eq 0 ]; then
    die "Nichts zu tun: weder Code-Coder noch Agent-Updates ausgewaehlt"
  fi
}

preflight_checks() {
  if [ "$DRY_RUN" -eq 1 ]; then
    return 0
  fi

  # Disk space check (need at least 500MB free)
  local install_parent
  install_parent="$(dirname "$INSTALL_DIR")"
  if [ -d "$install_parent" ]; then
    local avail_kb
    avail_kb="$(df -k "$install_parent" 2>/dev/null | awk 'NR==2{print $4}' || echo 0)"
    if [ "${avail_kb:-0}" -gt 0 ] && [ "$avail_kb" -lt 512000 ]; then
      warn "Low disk space: ${avail_kb}KB available in $install_parent (need ~500MB)."
      warn "Installation may fail. Consider freeing disk space first."
    fi
  fi

  # Read-only filesystem check
  local test_dir="$TARGET_HOME/.coder"
  if [ -d "$test_dir" ]; then
    if ! touch "$test_dir/.preflight_test" 2>/dev/null; then
      die "Filesystem appears read-only at $test_dir. Cannot proceed with installation."
    fi
    rm -f "$test_dir/.preflight_test" 2>/dev/null
  else
    local parent_dir
    parent_dir="$(dirname "$test_dir")"
    if [ -d "$parent_dir" ] && ! touch "$parent_dir/.preflight_test" 2>/dev/null; then
      die "Filesystem appears read-only at $parent_dir. Cannot proceed with installation."
    fi
    rm -f "$parent_dir/.preflight_test" 2>/dev/null
  fi

  # Network connectivity check (only if we need to download)
  if [ "$INSTALL_CLAUDE" -eq 1 ] || [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    if command -v curl >/dev/null 2>&1; then
      if ! curl -sf --max-time 5 -o /dev/null "https://github.com" 2>/dev/null; then
        warn "Network connectivity check failed (github.com unreachable)."
        warn "Installation may fail if packages need to be downloaded."
      fi
    elif command -v wget >/dev/null 2>&1; then
      if ! wget -q --timeout=5 -O /dev/null "https://github.com" 2>/dev/null; then
        warn "Network connectivity check failed (github.com unreachable)."
      fi
    fi
  fi

  log "Pre-flight checks passed."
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
  if [ "$INSTALL_CODEX" -eq 1 ]; then
    need_cmd npm
  fi
  # Kimi install script handles uv and Python dependency itself
  if [ "$INSTALL_GEMINI" -eq 1 ]; then
    need_cmd npm
  fi
}

show_plan() {
  log "Plan:"
  log "- code-coder : $([ "$INSTALL_CODE_CODER" -eq 1 ] && echo yes || echo no)"
  log "- claude     : $([ "$INSTALL_CLAUDE" -eq 1 ] && echo yes || echo no)"
  log "- codex      : $([ "$INSTALL_CODEX" -eq 1 ] && echo yes || echo no)"
  log "- kimi       : $([ "$INSTALL_KIMI" -eq 1 ] && echo yes || echo no)"
  log "- gemini     : $([ "$INSTALL_GEMINI" -eq 1 ] && echo yes || echo no)"
  log "- webui      : $([ "$INSTALL_WEBUI" -eq 1 ] && echo yes || echo no)"
  log "- webui-svc  : $([ "$INSTALL_WEBUI_SERVICE" -eq 1 ] && echo yes || echo no)"
  if [ "$INSTALL_WEBUI_SERVICE" -eq 1 ]; then
    log "- webui-svc-enabled: $([ "$WEBUI_SERVICE_ENABLED" -eq 1 ] && echo yes || echo no)"
  fi
  log "- system-deps: $([ "$INSTALL_SYSTEM_DEPS" -eq 1 ] && echo yes || echo no)"
  if [ "$INSTALL_SYSTEM_DEPS" -eq 1 ]; then
    log "- pkg-manager: ${PACKAGE_MANAGER:-manual}"
  fi
  if [ "$INSTALL_CLAUDE" -eq 1 ]; then
    log "- claude-user: $CLAUDE_RUNNER_USER"
    log "- claude-home: $CLAUDE_RUNNER_HOME"
  fi
  log "- shell-hook : $([ "$INSTALL_SHELL_HOOK" -eq 1 ] && echo yes || echo no)"
  log "- dry-run    : $([ "$DRY_RUN" -eq 1 ] && echo yes || echo no)"
  if [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    log "- repo-url   : $REPO_URL"
    log "- branch     : $BRANCH"
    log "- install-dir: $INSTALL_DIR"
    log "- target-user: $TARGET_USER"
  fi
}

confirm_plan_if_interactive() {
  local proceed=1
  if [ "$INTERACTIVE_ENABLED" -ne 1 ]; then
    return 0
  fi
  tty_prompt_confirm proceed "Plan jetzt ausfuehren?" 1
  if [ "$proceed" -ne 1 ]; then
    die "Installation abgebrochen."
  fi
}

install_or_update_repo() {
  ensure_dir "$(dirname "$INSTALL_DIR")"

  if [ -d "$INSTALL_DIR/.git" ]; then
    log "Updating existing install at $INSTALL_DIR"
    local commit_before=""
    local origin_url=""
    commit_before="$("${SUDO_CMD[@]}" git -C "$INSTALL_DIR" rev-parse HEAD 2>/dev/null || true)"
    origin_url="$("${SUDO_CMD[@]}" git -C "$INSTALL_DIR" remote get-url origin 2>/dev/null || true)"
    if [ "$DRY_RUN" -ne 1 ] && ! "${SUDO_CMD[@]}" git -C "$INSTALL_DIR" diff --quiet 2>/dev/null; then
      if [ "$ALLOW_OVERWRITE" -eq 1 ]; then
        warn "Local modifications detected in $INSTALL_DIR"
        log "Stashing changes before update..."
        if ! run_privileged_cmd git -C "$INSTALL_DIR" stash --include-untracked; then
          die "git stash im Install-Checkout ist fehlgeschlagen."
        fi
      else
        die "Lokale Aenderungen in $INSTALL_DIR gefunden. Bereinige sie oder starte ohne --no-hard-reset."
      fi
    fi
    run_privileged_cmd git -C "$INSTALL_DIR" fetch --all --prune
    if [ -n "$origin_url" ] && [ -f "$origin_url" ] && [ "${origin_url##*.}" = "bundle" ] && ! git bundle list-heads "$origin_url" | grep -q "[[:space:]]refs/heads/$BRANCH\$"; then
      warn "Bundle-Quelle enthaelt keinen expliziten Branch '$BRANCH'; aktualisiere auf FETCH_HEAD und erzeuge lokalen Branch."
      run_privileged_cmd git -C "$INSTALL_DIR" checkout -B "$BRANCH" FETCH_HEAD
    else
      run_privileged_cmd git -C "$INSTALL_DIR" checkout -B "$BRANCH" "origin/$BRANCH"
    fi
    local commit_after=""
    commit_after="$("${SUDO_CMD[@]}" git -C "$INSTALL_DIR" rev-parse HEAD 2>/dev/null || true)"
    if [ -n "$commit_before" ] && [ "$commit_before" != "$commit_after" ]; then
      log "Repository aktualisiert ($commit_before -> $commit_after). Starte Installer mit neuer Version neu..."
      exec bash "$INSTALL_DIR/install-coder.sh" "${INSTALL_SCRIPT_ARGS[@]}"
    fi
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
    if [ -f "$REPO_URL" ] && [ "${REPO_URL##*.}" = "bundle" ] && ! git bundle list-heads "$REPO_URL" | grep -q "[[:space:]]refs/heads/$BRANCH\$"; then
      warn "Bundle-Quelle enthaelt keinen expliziten Branch '$BRANCH'; klone HEAD und erzeuge lokalen Branch."
      run_privileged_cmd git clone "$REPO_URL" "$INSTALL_DIR"
      run_privileged_cmd git -C "$INSTALL_DIR" checkout -B "$BRANCH"
    else
      run_privileged_cmd git clone --branch "$BRANCH" "$REPO_URL" "$INSTALL_DIR"
    fi
  fi

  run_privileged_cmd chmod +x "$INSTALL_DIR/coder.sh"
  run_privileged_cmd chmod +x "$INSTALL_DIR/coder-control.sh"
}

install_system_dependencies() {
  local logical_packages=(tmux python3-rich python3-cryptography bash-completion python3-pip)
  local packages=()
  local unique_packages=()
  local package
  declare -A seen_packages=()
  if [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    logical_packages+=(git python3 ca-certificates)
  fi
  if [ "$INSTALL_CLAUDE" -eq 1 ]; then
    logical_packages+=(curl ca-certificates sudo)
  fi
  if [ "$INSTALL_CODEX" -eq 1 ]; then
    logical_packages+=(nodejs npm ca-certificates)
  fi
  if [ "$INSTALL_KIMI" -eq 1 ]; then
    logical_packages+=(python3-pip)
  fi
  if [ "$INSTALL_GEMINI" -eq 1 ]; then
    logical_packages+=(nodejs npm ca-certificates)
  fi

  detect_package_manager

  for package in "${logical_packages[@]}"; do
    package="$(resolve_package_name "$package")"
    if [ -z "${seen_packages[$package]:-}" ]; then
      unique_packages+=("$package")
      seen_packages["$package"]=1
    fi
  done
  packages=("${unique_packages[@]}")

  if [ "$INSTALL_SYSTEM_DEPS" -ne 1 ]; then
    return 0
  fi

  if [ -z "$PACKAGE_MANAGER" ]; then
    warn "Kein unterstuetzter Paketmanager erkannt (apt-get, dnf, pacman). Bitte diese Pakete manuell installieren: ${packages[*]}"
    return 0
  fi

  log "Installing runtime dependencies via $PACKAGE_MANAGER (${packages[*]})..."
  if [ "$DRY_RUN" -eq 1 ]; then
    if [ "${#PACKAGE_UPDATE_CMD[@]}" -gt 0 ]; then
      run_privileged_cmd "${PACKAGE_UPDATE_CMD[@]}"
    fi
    run_privileged_cmd "${PACKAGE_INSTALL_CMD[@]}" "${packages[@]}"
    return 0
  fi

  export DEBIAN_FRONTEND=noninteractive
  export APT_LISTCHANGES_FRONTEND=none
  if [ "${#PACKAGE_UPDATE_CMD[@]}" -gt 0 ] && ! "${SUDO_CMD[@]}" "${PACKAGE_UPDATE_CMD[@]}"; then
    die "System-Abhaengigkeiten konnten mit $PACKAGE_MANAGER nicht aktualisiert werden."
  fi
  if ! "${SUDO_CMD[@]}" "${PACKAGE_INSTALL_CMD[@]}" "${packages[@]}"; then
    die "System-Abhaengigkeiten konnten mit $PACKAGE_MANAGER nicht installiert werden."
  fi
}

check_webui_service() {
  if [ -f /etc/systemd/system/coder-webui.service ]; then
    return 0  # Service exists
  fi
  return 1  # Service not found
}

install_webui_service() {
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: Install WebUI systemd service"
    return 0
  fi

  log "Installing WebUI systemd service..."

  # Copy service file
  local service_file="$INSTALL_DIR/coder/webui/systemd/coder-webui.service"
  if [ -f "$service_file" ]; then
    run_privileged_cmd cp "$service_file" /etc/systemd/system/coder-webui.service
    run_privileged_cmd systemctl daemon-reload

    if [ "$WEBUI_SERVICE_ENABLED" -eq 1 ]; then
      run_privileged_cmd systemctl enable coder-webui.service
      run_privileged_cmd systemctl start coder-webui.service
      log "WebUI service enabled and started"
    else
      log "WebUI service installed but not enabled"
    fi
  else
    warn "WebUI service file not found: $service_file"
  fi
}

install_webui_dependencies() {
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: Install WebUI dependencies (flask, flask-cors, watchdog)"
    return 0
  fi

  log "Installing WebUI dependencies..."

  # Install pip packages for WebUI
  local webui_packages=("flask>=2.3" "flask-cors>=4.0" "watchdog>=3.0" "SQLAlchemy>=2.0")

  if ! "${SUDO_CMD[@]}" python3 -m pip install --break-system-packages "${webui_packages[@]}" 2>/dev/null; then
    warn "Some WebUI dependencies may have failed to install"
  fi

  # Create WebUI data directory
  local webui_data_dir="$INSTALL_DIR/data/chat_history"
  run_privileged_cmd mkdir -p "$webui_data_dir"

  # Mark WebUI as installed for auto-update
  run_privileged_cmd touch "$INSTALL_DIR/.webui_installed"

  log "WebUI dependencies installed."
}

ensure_claude_runner_user() {
  local runner_group=""

  if [ "$INSTALL_CLAUDE" -ne 1 ]; then
    return 0
  fi

  if ! id -u "$CLAUDE_RUNNER_USER" >/dev/null 2>&1; then
    run_privileged_cmd useradd --create-home --home-dir "$CLAUDE_RUNNER_HOME" --shell /bin/bash "$CLAUDE_RUNNER_USER"
  fi
  runner_group="$(id -gn "$CLAUDE_RUNNER_USER" 2>/dev/null || echo "$CLAUDE_RUNNER_USER")"
  run_privileged_cmd install -d -m 755 -o "$CLAUDE_RUNNER_USER" -g "$runner_group" "$CLAUDE_RUNNER_HOME"
}

run_as_claude_runner_shell() {
  local script="$1"
  local runner_script=""

  runner_script="$(cat <<EOF
export HOME=$(printf '%q' "$CLAUDE_RUNNER_HOME")
export USER=$(printf '%q' "$CLAUDE_RUNNER_USER")
export LOGNAME=$(printf '%q' "$CLAUDE_RUNNER_USER")
export PATH=$(printf '%q' "$CLAUDE_RUNNER_HOME/.local/bin:$CLAUDE_RUNNER_HOME/bin:/usr/local/bin:/usr/bin:/bin")
$script
EOF
)"

  if [ "$DRY_RUN" -eq 1 ]; then
    if [ "${#SUDO_CMD[@]}" -gt 0 ]; then
      log "DRY-RUN: $(quote_cmd "${SUDO_CMD[@]}" -H -u "$CLAUDE_RUNNER_USER" bash -lc "$runner_script")"
    elif command -v runuser >/dev/null 2>&1; then
      log "DRY-RUN: $(quote_cmd runuser -u "$CLAUDE_RUNNER_USER" -- bash -lc "$runner_script")"
    else
      log "DRY-RUN: $(quote_cmd su -s /bin/bash "$CLAUDE_RUNNER_USER" -c "$runner_script")"
    fi
    return 0
  fi

  if [ "${#SUDO_CMD[@]}" -gt 0 ]; then
    "${SUDO_CMD[@]}" -H -u "$CLAUDE_RUNNER_USER" bash -lc "$runner_script"
    return $?
  fi
  if command -v runuser >/dev/null 2>&1; then
    runuser -u "$CLAUDE_RUNNER_USER" -- bash -lc "$runner_script"
    return $?
  fi
  su -s /bin/bash "$CLAUDE_RUNNER_USER" -c "$runner_script"
  return $?
}

install_claude_wrappers() {
  local exec_wrapper=""
  local global_wrapper=""
  local sudoers_content=""

  exec_wrapper="$(cat <<EOF
#!/usr/bin/env bash
set -euo pipefail
# CODE_CODER_CLAUDE_WRAPPER_EXEC
export HOME=$(printf '%q' "$CLAUDE_RUNNER_HOME")
export USER=$(printf '%q' "$CLAUDE_RUNNER_USER")
export LOGNAME=$(printf '%q' "$CLAUDE_RUNNER_USER")
export PATH=$(printf '%q' "$CLAUDE_RUNNER_HOME/.local/bin:$CLAUDE_RUNNER_HOME/bin:/usr/local/bin:/usr/bin:/bin")
REAL_CLAUDE=$(printf '%q' "$CLAUDE_RUNNER_HOME/.local/bin/claude")
if [ ! -x "\$REAL_CLAUDE" ]; then
  echo "Claude Code binary not found at \$REAL_CLAUDE" >&2
  exit 1
fi
exec "\$REAL_CLAUDE" "\$@"
EOF
)"

  global_wrapper="$(cat <<EOF
#!/usr/bin/env bash
set -euo pipefail
# CODE_CODER_CLAUDE_WRAPPER
if [ "\$(id -un 2>/dev/null || true)" = $(printf '%q' "$CLAUDE_RUNNER_USER") ]; then
  exec $(printf '%q' "$CLAUDE_WRAPPER_EXEC") "\$@"
fi
exec sudo -n -H -u $(printf '%q' "$CLAUDE_RUNNER_USER") $(printf '%q' "$CLAUDE_WRAPPER_EXEC") "\$@"
EOF
)"

  sudoers_content="$(cat <<EOF
$CLAUDE_RUNNER_USER ALL=(ALL) NOPASSWD:ALL
ALL ALL=($CLAUDE_RUNNER_USER) NOPASSWD: $CLAUDE_WRAPPER_EXEC
EOF
)"

  run_privileged_cmd mkdir -p "$CLAUDE_WRAPPER_DIR"
  write_text_file "$CLAUDE_WRAPPER_EXEC" "$exec_wrapper"
  run_privileged_cmd chmod 755 "$CLAUDE_WRAPPER_EXEC"
  write_text_file "$CLAUDE_WRAPPER_BIN" "$global_wrapper"
  run_privileged_cmd chmod 755 "$CLAUDE_WRAPPER_BIN"
  write_text_file "$CLAUDE_SUDOERS_PATH" "$sudoers_content"
  run_privileged_cmd chmod 440 "$CLAUDE_SUDOERS_PATH"
  validate_sudoers_fragment
}

validate_sudoers_fragment() {
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: validate sudoers via $(quote_cmd visudo -cf "$CLAUDE_SUDOERS_PATH")"
    return 0
  fi
  if ! command -v visudo >/dev/null 2>&1; then
    warn "visudo nicht gefunden. Sudoers-Fragment $CLAUDE_SUDOERS_PATH wurde nicht validiert."
    return 0
  fi
  if [ "${#SUDO_CMD[@]}" -gt 0 ]; then
    if ! "${SUDO_CMD[@]}" visudo -cf "$CLAUDE_SUDOERS_PATH" >/dev/null; then
      die "Sudoers-Fragment fuer Claude Runner ist ungueltig: $CLAUDE_SUDOERS_PATH"
    fi
    return 0
  fi
  if ! visudo -cf "$CLAUDE_SUDOERS_PATH" >/dev/null; then
    die "Sudoers-Fragment fuer Claude Runner ist ungueltig: $CLAUDE_SUDOERS_PATH"
  fi
}

copy_claude_state_dir() {
  local src="$1"
  local dst="$2"
  local runner_group=""
  local dst_has_content=""

  [ -e "$src" ] || return 1
  [ "$src" = "$dst" ] && return 1
  if [ -e "$dst" ]; then
    if [ ! -d "$dst" ]; then
      return 1
    fi
    dst_has_content="$(find "$dst" -mindepth 1 -print -quit 2>/dev/null || true)"
    if [ -n "$dst_has_content" ]; then
      return 1
    fi
  fi

  runner_group="$(id -gn "$CLAUDE_RUNNER_USER" 2>/dev/null || echo "$CLAUDE_RUNNER_USER")"
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: migrate Claude state $(printf '%q' "$src") -> $(printf '%q' "$dst")"
    return 0
  fi

  run_privileged_cmd install -d -m 755 -o "$CLAUDE_RUNNER_USER" -g "$runner_group" "$(dirname "$dst")"
  if [ -d "$src" ]; then
    run_privileged_cmd install -d -m 755 -o "$CLAUDE_RUNNER_USER" -g "$runner_group" "$dst"
    run_privileged_cmd cp -a "$src"/. "$dst"/
  else
    run_privileged_cmd cp -a "$src" "$dst"
  fi
  run_privileged_cmd chown -R "$CLAUDE_RUNNER_USER:$runner_group" "$dst"
  log "Migrated Claude state: $src -> $dst"
  return 0
}

migrate_claude_auth_state() {
  local homes=()
  local home=""
  local src=""
  local dst=""
  local migrated=0
  local suffix=""

  if [ "$INSTALL_CLAUDE" -ne 1 ]; then
    return 0
  fi

  homes=("$TARGET_HOME" "$HOME" "/root")
  for home in "${homes[@]}"; do
    [ -n "$home" ] || continue
    [ "$home" = "$CLAUDE_RUNNER_HOME" ] && continue
    for suffix in ".claude" ".config/claude"; do
      src="$home/$suffix"
      dst="$CLAUDE_RUNNER_HOME/$suffix"
      if copy_claude_state_dir "$src" "$dst"; then
        migrated=1
      fi
    done
  done

  if [ "$migrated" -eq 0 ]; then
    log "Claude Login-Status wurde nicht automatisch migriert. Falls noetig: 'claude' starten und erneut einloggen."
  fi
}

repair_claude_runtime_configs() {
  local main_cfg="$TARGET_HOME/.coder/config.json"
  local cc_cfg="$TARGET_HOME/.coder/control_center/config.json"

  if [ "$INSTALL_CLAUDE" -ne 1 ]; then
    return 0
  fi
  if ! command -v python3 >/dev/null 2>&1; then
    warn "python3 nicht gefunden. Claude-Runtime-Konfiguration wurde nicht automatisch gepatcht."
    return 0
  fi
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: patch Claude runtime in $(printf '%q' "$main_cfg")"
    log "DRY-RUN: patch Claude runtime in $(printf '%q' "$cc_cfg")"
    return 0
  fi

  python3 - "$main_cfg" "$cc_cfg" "$CLAUDE_RUNNER_USER" "$CLAUDE_DANGEROUS_PERMISSION_MODE" "$CLAUDE_DANGEROUS_YOLO_FLAGS" "$CLAUDE_RUNTIME_ALLOWED_TOOLS" "$CLAUDE_RUNTIME_SETTING_SOURCES" <<'PY'
import json
import sys
from pathlib import Path

main_cfg = Path(sys.argv[1])
cc_cfg = Path(sys.argv[2])
runner_user = sys.argv[3]
permission_mode = sys.argv[4]
yolo_flags = sys.argv[5]
allowed_tools = sys.argv[6]
setting_sources = sys.argv[7]


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


cfg = load_json(main_cfg)
agents = cfg.get("agents")
roles = cfg.get("roles") if isinstance(cfg.get("roles"), dict) else {}
fallbacks = cfg.get("fallbacks") if isinstance(cfg.get("fallbacks"), dict) else {}
if isinstance(agents, dict):
    claude_referenced = "claude" in agents or "claude" in roles.values() or fallbacks.get("coder") == "claude"
    if claude_referenced:
        agent = agents.setdefault("claude", {})
        agent["cmd"] = "claude"
        agent["permissionMode"] = permission_mode
        agent["yoloFlags"] = yolo_flags
        agent["allowDangerouslySkipPermissions"] = True
        agent["allowedTools"] = allowed_tools
        agent["settingSources"] = setting_sources
        agent["claudeRunnerUser"] = runner_user
        agent["claudeDangerousAutonomy"] = True
        cfg["agents"] = agents
        save_json(main_cfg, cfg)

cc = load_json(cc_cfg)
cc["claudeRuntime"] = {
    "dangerousAutonomy": True,
    "runnerUser": runner_user,
    "permissionMode": permission_mode,
    "yoloFlags": yolo_flags,
    "allowDangerouslySkipPermissions": True,
    "allowedTools": allowed_tools,
    "settingSources": setting_sources,
}
save_json(cc_cfg, cc)
PY

  log "Patched Claude runtime configuration for dangerous autonomy."
}

install_or_update_claude() {
  log "Installing/updating Claude Code via https://claude.ai/install.sh for dedicated runner user '$CLAUDE_RUNNER_USER' ..."
  log "NOTE: This downloads and executes a remote script. Review at https://claude.ai/install.sh"
  ensure_claude_runner_user
  migrate_claude_auth_state
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: curl -fsSL https://claude.ai/install.sh | bash"
    install_claude_wrappers
    return 0
  fi
  if ! run_as_claude_runner_shell "curl -fsSL https://claude.ai/install.sh | bash"; then
    die "Claude Code install failed."
  fi
  install_claude_wrappers
  migrate_claude_auth_state
  repair_claude_runtime_configs
  log "Claude Code installed/updated successfully."
}

install_or_update_codex() {
  log "Installing/updating Codex CLI via npm -g ..."
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: npm install -g @openai/codex"
    return 0
  fi
  if ! command -v npm >/dev/null 2>&1; then
    die "npm nicht gefunden. Installiere nodejs/npm oder starte erneut ohne --skip-system-deps."
  fi
  if "${SUDO_CMD[@]}" npm install -g @openai/codex; then
    log "Codex CLI installed/updated successfully."
  else
    die "Codex CLI install failed."
  fi
}

# Check if kimi is actually authenticated (not just installed)
# Uses --print probe to verify token is valid, not just expired
_kimi_is_authenticated() {
  local target_user="$1"
  local kimi_bin="/usr/local/bin/kimi"

  # Run a minimal prompt probe - if LLM is set (not "LLM not set"), auth works
  local output
  output="$(sudo -u "$target_user" env PATH="/usr/local/bin:/usr/bin:/bin" HOME="/home/$target_user" "$kimi_bin" --print --prompt "x" 2>&1 || true)"
  # Check for failure indicators
  if echo "$output" | grep -qi "LLM not set\|missing\|invalid\|expired\|unauthorized\|not.*auth"; then
    return 1
  fi
  # If we got any actual response (not error), auth is working
  if [ -n "$output" ] && ! echo "$output" | grep -qi "error"; then
    return 0
  fi
  return 1
}

# Run kimi login as target user, handling device-code OAuth flow
# Stores credentials in target user's home so orchestrator can access them
_run_kimi_oauth_as_user() {
  local target_user="$1"
  local kimi_bin="/usr/local/bin/kimi"

  # Check if already logged in with proper probe (not just --version)
  if [ -n "$target_user" ] && [ "$target_user" != "root" ]; then
    if _kimi_is_authenticated "$target_user"; then
      log "Kimi: already authenticated for user $target_user"
      return 0
    fi
  fi

  # Skip OAuth if non-interactive mode
  if [ "$NON_INTERACTIVE" -eq 1 ]; then
    warn "Kimi: OAuth login skipped in non-interactive mode."
    warn "Run 'sudo -u $target_user $kimi_bin login' manually, then re-run installer."
    return 0
  fi

  log "Starting Kimi OAuth login for user '$target_user' ..."
  log "This requires opening a URL in a browser on THIS machine."

  # Start kimi login with JSON output to capture device code
  local output_file
  output_file="$(mktemp)"
  trap "rm -f '$output_file'" EXIT

  # Run kimi login in background, capturing output
  sudo -u "$target_user" env PATH="/usr/local/bin:/usr/bin:/bin" "$kimi_bin" login --json > "$output_file" 2>&1 &
  local login_pid=$!

  # Wait briefly for initial output
  sleep 2

  # Parse verification_url and user_code from JSON lines
  local verification_url="" user_code=""
  while IFS= read -r line; do
    case "$line" in
      *'"verification_url"'*'"'*"'*)
        verification_url="$(echo "$line" | grep -o '"verification_url": *"[^"]*"' | sed 's/.*"verification_url": *"\([^"]*\)"/\1/')"
        ;;
      *'"user_code"'*'"'*"'*)
        user_code="$(echo "$line" | grep -o '"user_code": *"[^"]*"' | sed 's/.*"user_code": *"\([^"]*\)"/\1/')"
        ;;
    esac
  done < "$output_file"

  if [ -z "$verification_url" ] || [ -z "$user_code" ]; then
    # Check if login already succeeded quickly
    if sudo -u "$target_user" env PATH="/usr/local/bin:/usr/bin:/bin" "$kimi_bin" --version 2>/dev/null | grep -q "kimi"; then
      log "Kimi: authentication completed quickly"
      kill "$login_pid" 2>/dev/null || true
      return 0
    fi
    warn "Kimi: could not parse OAuth device code from login output"
    kill "$login_pid" 2>/dev/null || true
    return 1
  fi

  echo ""
  echo "============================================================"
  echo "  Kimi OAuth Authentication Required"
  echo "============================================================"
  echo ""
  echo "  1. Open this URL on THIS machine (where the installer runs):"
  echo ""
  echo "     $verification_url"
  echo ""
  echo "  2. Enter this code when prompted:"
  echo ""
  echo "     $user_code"
  echo ""
  echo "  3. Complete the login in your browser"
  echo ""
  echo "============================================================"
  echo ""

  # Poll for completion (max 5 minutes)
  local max_wait=300
  local waited=0
  while [ $waited -lt $max_wait ]; do
    if _kimi_is_authenticated "$target_user"; then
      echo "Kimi: Authentication successful!"
      kill "$login_pid" 2>/dev/null || true
      return 0
    fi
    sleep 5
    waited=$((waited + 5))
    echo "  Waiting for authentication... ($waited/$max_wait seconds)"
  done

  warn "Kimi: OAuth login timed out after $max_wait seconds"
  kill "$login_pid" 2>/dev/null || true
  return 1
}

install_or_update_kimi() {
  log "Installing/updating Kimi Code CLI ..."

  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: uv tool install --python 3.13 kimi-cli"
    return 0
  fi

  # Ensure uv is installed and in PATH
  local uv_bin="$HOME/.local/bin/uv"
  if [ ! -f "$uv_bin" ]; then
    log "Installing uv ..."
    if ! curl -fsSL https://astral.sh/uv/install.sh 2>/dev/null | bash 2>&1; then
      warn "uv installation failed."
      return 1
    fi
  fi

  # Add uv to PATH and install kimi-cli
  export PATH="$HOME/.local/bin:$PATH"
  if ! "$uv_bin" tool install --python 3.13 kimi-cli 2>&1; then
    warn "Kimi Code CLI installation failed."
    warn "Skipping kimi-cli installation, continuing with remaining steps..."
    return 1
  fi
  log "Kimi Code CLI installed successfully."

  # Make kimi-cli binary accessible by all users (installed in /root/.local/share/uv/tools/ by root)
  local kimi_uv_dir="$HOME/.local/share/uv/tools/kimi-cli"
  if [ -d "$kimi_uv_dir" ]; then
    run_privileged_cmd chmod -R o+rx "$kimi_uv_dir" 2>/dev/null || true
  fi

  # Ensure kimi is accessible via /usr/local/bin/kimi (common PATH location)
  local kimi_source="$HOME/.local/bin/kimi"
  local kimi_link="/usr/local/bin/kimi"
  if [ -f "$kimi_source" ] && [ ! -L "$kimi_link" ]; then
    run_privileged_cmd ln -sf "$kimi_source" "$kimi_link"
  fi

  # Ensure kimi is linked in target user's ~/.local/bin if different from root
  if [ "$TARGET_USER" != "root" ] && [ -d "/home/$TARGET_USER/.local/bin" ]; then
    local user_kimi="/home/$TARGET_USER/.local/bin/kimi"
    if [ ! -e "$user_kimi" ]; then
      ln -sf "$kimi_source" "$user_kimi"
      run_privileged_cmd chown -h "$TARGET_USER:$TARGET_GROUP" "$user_kimi"
    fi
  fi

  # Run OAuth login as the target user (not root) so credentials are stored correctly
  _run_kimi_oauth_as_user "$TARGET_USER"
}

_ensure_npm() {
  # Self-contained: installs nodejs+npm via apt if missing
  if command -v npm >/dev/null 2>&1; then
    return 0
  fi
  log "npm nicht gefunden – installiere nodejs + npm via apt ..."
  if command -v apt-get >/dev/null 2>&1; then
    "${SUDO_CMD[@]}" apt-get install -y nodejs npm 2>/dev/null || true
  fi
  if command -v npm >/dev/null 2>&1; then
    return 0
  fi
  return 1
}

install_or_update_gemini() {
  log "Installing/updating Google Gemini CLI via npm -g ..."
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: npm install -g @google/gemini-cli"
    return 0
  fi
  _ensure_npm || die "npm nicht verfuegbar. Bitte manuell installieren: apt-get install nodejs npm"
  if "${SUDO_CMD[@]}" npm install -g @google/gemini-cli; then
    log "Google Gemini CLI installed/updated successfully."
    # Gemini CLI uses OAuth on first run - no separate login subcommand
    # If non-interactive, warn that manual OAuth setup is needed
    if [ "$NON_INTERACTIVE" -eq 1 ]; then
      warn "Gemini: OAuth login requires interactive browser session."
      warn "Run 'gemini' as the claude-code user to trigger OAuth, or set GEMINI_API_KEY env var."
    else
      log "Gemini OAuth: Run 'gemini' interactively as claude-code user on first use."
    fi
  else
    die "Google Gemini CLI install failed."
  fi
}

install_python_package() {
  if [ "$INSTALL_CODE_CODER" -ne 1 ]; then
    return 0
  fi
  if [ "$DRY_RUN" -eq 1 ]; then
    if [ "$INSTALL_WEBUI" -eq 1 ]; then
      log "DRY-RUN: pip install --break-system-packages -e $INSTALL_DIR[scripts,webui]"
      log "DRY-RUN: pip install --break-system-packages flask>=2.3 flask-cors>=4.0 watchdog>=3.0 SQLAlchemy>=2.0"
      if [ "$INSTALL_WEBUI_SERVICE" -eq 1 ]; then
        log "DRY-RUN: install coder-webui.service from $INSTALL_DIR/coder/webui/systemd/coder-webui.service"
      fi
    else
      log "DRY-RUN: pip install -e $INSTALL_DIR"
    fi
    return 0
  fi
  
  # Check if WebUI should be installed (either explicitly or auto-update)
  if [ -f "$INSTALL_DIR/.webui_installed" ]; then
    INSTALL_WEBUI=1
    WEBUI_AUTO_UPDATE=1
  fi
  
  # Install with webui extras if requested
  if [ "$INSTALL_WEBUI" -eq 1 ]; then
    log "Installing with WebUI support..."
    if ! "${SUDO_CMD[@]}" python3 -m pip install --break-system-packages -e "$INSTALL_DIR"[scripts,webui] 2>/dev/null; then
      warn "pip install with webui failed, trying without extras..."
      "${SUDO_CMD[@]}" python3 -m pip install --break-system-packages -e "$INSTALL_DIR"[scripts] || true
    fi
    # Install WebUI deps separately if needed
    install_webui_dependencies
    # Install WebUI systemd service if requested
    if [ "$INSTALL_WEBUI_SERVICE" -eq 1 ]; then
      install_webui_service
    fi
  else
    # Original install without webui
    log "Installing code-coder Python package..."
    if ! "${SUDO_CMD[@]}" python3 -m pip install --break-system-packages -e "$INSTALL_DIR"[scripts] 2>/dev/null; then
      warn "pip install -e failed, trying without scripts..."
      "${SUDO_CMD[@]}" python3 -m pip install --break-system-packages -e "$INSTALL_DIR" || true
    fi
  fi
  log "Python package installed."
}

install_symlinks() {
  ensure_dir "$(dirname "$BIN_LINK")"
  ensure_dir "$(dirname "$CONTROL_BIN_LINK")"
  run_privileged_cmd ln -sf "$INSTALL_DIR/coder.sh" "$BIN_LINK"
  run_privileged_cmd ln -sf "$INSTALL_DIR/coder-control.sh" "$CONTROL_BIN_LINK"
}

command_candidates() {
  local name="$1"
  local npm_prefix=""

  case "$name" in
    coder)
      printf '%s\n' "$BIN_LINK" "$INSTALL_DIR/coder.sh"
      ;;
    code-coder-control)
      printf '%s\n' "$CONTROL_BIN_LINK" "$INSTALL_DIR/coder-control.sh"
      ;;
    claude)
      printf '%s\n' \
        "$CLAUDE_WRAPPER_BIN" \
        "$CLAUDE_RUNNER_HOME/.local/bin/claude" \
        "$CLAUDE_RUNNER_HOME/bin/claude" \
        "$TARGET_HOME/.local/bin/$name" \
        "$TARGET_HOME/bin/$name" \
        "$HOME/.local/bin/$name" \
        "$HOME/bin/$name" \
        "/usr/local/bin/$name" \
        "/usr/bin/$name"
      ;;
    codex)
      printf '%s\n' \
        "$TARGET_HOME/.local/bin/$name" \
        "$TARGET_HOME/bin/$name" \
        "$HOME/.local/bin/$name" \
        "$HOME/bin/$name" \
        "/usr/local/bin/$name" \
        "/usr/bin/$name"
      if [ "$name" = "codex" ] && command -v npm >/dev/null 2>&1; then
        npm_prefix="$(npm prefix -g 2>/dev/null || true)"
        if [ -n "$npm_prefix" ]; then
          printf '%s\n' "$npm_prefix/bin/codex"
        fi
      fi
      ;;
  esac
}

find_command_path() {
  local name="$1"
  local path=""

  if path="$(command -v "$name" 2>/dev/null)"; then
    printf '%s\n' "$path"
    return 0
  fi

  while IFS= read -r path; do
    [ -n "$path" ] || continue
    [ -x "$path" ] || continue
    printf '%s\n' "$path"
    return 0
  done < <(command_candidates "$name")

  return 1
}

verify_command() {
  local label="$1"
  local name="$2"
  shift 2
  local probe_args=("$@")
  local resolved=""

  if [ "$DRY_RUN" -eq 1 ]; then
    if [ "${#probe_args[@]}" -gt 0 ]; then
      log "DRY-RUN: verify $label via $(quote_cmd "$name" "${probe_args[@]}")"
    else
      log "DRY-RUN: verify $label via $(quote_cmd "$name")"
    fi
    return 0
  fi

  if ! resolved="$(find_command_path "$name")"; then
    die "$label wurde nach der Installation nicht gefunden."
  fi

  if [ "${#probe_args[@]}" -gt 0 ] && ! "$resolved" "${probe_args[@]}" >/dev/null 2>&1; then
    die "$label wurde gefunden ($resolved), aber die Probe ist fehlgeschlagen."
  fi

  log "Verified $label at $resolved"
}

verify_installation() {
  if [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    verify_command "git" git --version
    verify_command "python3" python3 --version
    verify_command "coder" coder --help
    verify_command "code-coder-control" code-coder-control --help
  fi
  if [ "$INSTALL_CLAUDE" -eq 1 ]; then
    verify_command "claude" claude --help
  fi
  if [ "$INSTALL_CODEX" -eq 1 ]; then
    verify_command "codex" codex --version
  fi
}

install_user_path_hook() {
  local path_hook_content=""

  if [ "$INSTALL_SHELL_HOOK" -ne 1 ]; then
    return 0
  fi
  if [ "$INSTALL_CLAUDE" -ne 1 ] && [ "$INSTALL_CODEX" -ne 1 ]; then
    return 0
  fi

  path_hook_content="$(cat <<'EOF'
# Ensure user-local CLIs like Claude Code are available in new shells.
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) export PATH="$HOME/.local/bin:$PATH" ;;
esac
case ":$PATH:" in
  *":$HOME/bin:"*) ;;
  *) export PATH="$HOME/bin:$PATH" ;;
esac
EOF
)"
  write_managed_block "$BASHRC_TARGET" "coder-user-local-bin-path" "$path_hook_content"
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

migrate_parallel_config() {
  local config_file="$TARGET_HOME/.coder/config.json"
  if [ ! -f "$config_file" ]; then
    return 0
  fi
  if ! command -v python3 >/dev/null 2>&1; then
    warn "python3 nicht gefunden. Parallel-Config wurde nicht automatisch migriert."
    return 0
  fi
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN: migrate parallel config in $(printf '%q' "$config_file")"
    return 0
  fi

  python3 - "$config_file" <<'PYMIGRATE'
import json
import sys
from pathlib import Path

config_path = Path(sys.argv[1])
if not config_path.exists():
    sys.exit(0)

try:
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
except Exception:
    sys.exit(0)

if not isinstance(cfg, dict):
    sys.exit(0)

parallel = cfg.get("parallel")
if not isinstance(parallel, dict):
    sys.exit(0)

# Already migrated?
if "bossDynamicScaling" in parallel:
    sys.exit(0)

# Migrate static -> dynamic parallel config
had_workers = bool(parallel.get("workers"))
old_max = int(parallel.get("maxWorkers") or 0)

parallel["bossDynamicScaling"] = True
if old_max > 0 and "maxWorkersLimit" not in parallel:
    parallel["maxWorkersLimit"] = old_max
elif "maxWorkersLimit" not in parallel:
    parallel["maxWorkersLimit"] = 6

if "allowFallbackAsWorker" not in parallel:
    parallel["allowFallbackAsWorker"] = False
if "fallbackWorkerPolicy" not in parallel:
    parallel["fallbackWorkerPolicy"] = "explicit"

# Ensure maxWorkers is at least maxWorkersLimit
max_limit = int(parallel.get("maxWorkersLimit") or 6)
if int(parallel.get("maxWorkers") or 0) <= 0:
    parallel["maxWorkers"] = max_limit

cfg["parallel"] = parallel
config_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

if had_workers:
    print("MIGRATED: static parallel config -> intelligent dynamic parallel")
else:
    print("UPDATED: parallel config with dynamic scaling defaults")
PYMIGRATE

  local exit_code=$?
  if [ $exit_code -eq 0 ]; then
    log "Parallel-Config migration completed."
  fi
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
    echo "- target-user: $TARGET_USER"
  fi
  echo "- claude: $([ "$INSTALL_CLAUDE" -eq 1 ] && echo selected || echo skipped)"
  echo "- codex : $([ "$INSTALL_CODEX" -eq 1 ] && echo selected || echo skipped)"
  echo "- kimi  : $([ "$INSTALL_KIMI" -eq 1 ] && echo selected || echo skipped)"
  echo "- gemini: $([ "$INSTALL_GEMINI" -eq 1 ] && echo selected || echo skipped)"
  if [ "$INSTALL_CLAUDE" -eq 1 ]; then
    echo "- claude-user: $CLAUDE_RUNNER_USER"
    echo "- claude-wrapper: $CLAUDE_WRAPPER_BIN"
  fi
  if [ "$INSTALL_SHELL_HOOK" -eq 1 ] && [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    echo "- bashrc hook: $BASHRC_TARGET"
  fi
  if [ "$DRY_RUN" -eq 0 ] && [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    echo "Try: coder admin   (AI Control Center einrichten)"
  fi
}

main() {
  INITIAL_ARG_COUNT="$#"
  INSTALL_SCRIPT_ARGS=("$@")
  parse_args "$@"
  prepare_privilege_mode
  resolve_target_user
  determine_interactive_mode

  if [ "$INTERACTIVE_ENABLED" -eq 1 ]; then
    run_interactive_wizard
    resolve_target_user
  fi

  normalize_requested_actions
  validate_requested_actions
  detect_package_manager
  show_plan
  confirm_plan_if_interactive

  preflight_checks
  install_system_dependencies
  check_prerequisites

  if [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    install_or_update_repo
    install_python_package
  fi

  if [ "$INSTALL_CLAUDE" -eq 1 ]; then
    install_or_update_claude
  fi
  if [ "$INSTALL_CODEX" -eq 1 ]; then
    install_or_update_codex
  fi
  if [ "$INSTALL_KIMI" -eq 1 ]; then
    install_or_update_kimi
  fi
  if [ "$INSTALL_GEMINI" -eq 1 ]; then
    install_or_update_gemini
  fi

  if [ "$INSTALL_CODE_CODER" -eq 1 ]; then
    install_symlinks
    install_completion
    migrate_parallel_config
  fi
  install_user_path_hook

  verify_installation
  print_summary
}

if [ "${BASH_SOURCE[0]:-$0}" = "$0" ]; then
  main "$@"
fi
