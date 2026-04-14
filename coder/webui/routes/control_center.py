"""Control Center API routes for Code-Coder WebUI."""

from __future__ import annotations

import logging
import os
import pty
import re
import select
import shlex
import signal
import shutil
import subprocess
import threading
import time
import uuid
import urllib.parse
import urllib.request
from typing import Any

from flask import Blueprint, current_app, jsonify, request

from coder.control_center import credentials as credentials_mod
from coder.control_center.bridge import sync_cc_to_config
from coder.control_center.credentials import (
    SECRETS_FILE,
    get_credential_store,
)
from coder.control_center.models import DEFAULT_PROVIDERS
from coder.control_center.registry import (
    CC_AGENTS,
    CC_BASE,
    CC_CONFIG,
    CC_PROVIDERS,
    CC_SUBSCRIPTIONS,
    AgentRegistry,
    ProviderRegistry,
    SubscriptionRegistry,
    set_control_center_initialized,
)
from coder.control_center.setup import (
    _default_claude_runner_user,
    _oauth_login_commands,
    _resolve_cli_path,
    get_setup_status,
    probe_oauth_login,
    run_setup_wizard,
)

bp = Blueprint("control_center", __name__, url_prefix="/api/control-center")

_oauth_sessions: dict[str, dict[str, Any]] = {}
_oauth_sessions_lock = threading.Lock()
_OAUTH_SESSION_TTL_SECONDS = 1800
_OAUTH_MAX_INPUT_BYTES = 1024
_URL_RE = re.compile(r"https?://[^\s<>'\"\\]+")
_MENU_OPTION_RE = re.compile(r"^\s*(?:[>❯●*]+\s*)?(\d+)\.\s+(.+?)\s*$")
_ARROW_MENU_RE = re.compile(r"^\s*([>❯●*])\s+(.+?)\s*$")
_REDIRECT_URI_RE = re.compile(
    r"redirect_uri=(http(?:s)?(?:%3A|:)(?:%2F%2F|//)(?:127\.0\.0\.1|localhost)[^\s&]*)"
)
_CODE_RE = re.compile(r"\b[A-Z0-9]{4,}(?:-[A-Z0-9]{4,})+\b")
_ANSI_ESCAPE_RE = re.compile(
    r"\x1B(?:"
    r"\[[0-?]*[ -/]*[@-~]|"
    r"\][^\x07\x1B]*(?:\x07|\x1B\\)|"
    r"[@-Z\\-_]"
    r")"
)


class _TerminalScreen:
    """Minimal VT screen model for OAuth CLIs with full-screen TUIs."""

    def __init__(self, rows: int = 80, cols: int = 220) -> None:
        self.rows = rows
        self.cols = cols
        self.main = [list(" " * cols) for _ in range(rows)]
        self.alt = [list(" " * cols) for _ in range(rows)]
        self.use_alt = False
        self.row = 0
        self.col = 0
        self.saved: tuple[int, int] = (0, 0)
        self._state = "normal"
        self._csi = ""
        self._osc = ""

    @property
    def buffer(self) -> list[list[str]]:
        return self.alt if self.use_alt else self.main

    def reset(self) -> None:
        self.main = [list(" " * self.cols) for _ in range(self.rows)]
        self.alt = [list(" " * self.cols) for _ in range(self.rows)]
        self.use_alt = False
        self.row = 0
        self.col = 0
        self.saved = (0, 0)
        self._state = "normal"
        self._csi = ""
        self._osc = ""

    def feed(self, text: str) -> None:
        for ch in text:
            self._feed_char(ch)

    def _feed_char(self, ch: str) -> None:
        if self._state == "normal":
            if ch == "\x1b":
                self._state = "esc"
                return
            if ch == "\n":
                self.row = min(self.rows - 1, self.row + 1)
                return
            if ch == "\r":
                self.col = 0
                return
            if ch == "\b":
                self.col = max(0, self.col - 1)
                return
            if ch == "\t":
                self.col = min(self.cols - 1, ((self.col // 8) + 1) * 8)
                return
            if ord(ch) < 32:
                return
            self._put(ch)
            return

        if self._state == "esc":
            if ch == "[":
                self._state = "csi"
                self._csi = ""
                return
            if ch == "]":
                self._state = "osc"
                self._osc = ""
                return
            if ch == "7":
                self.saved = (self.row, self.col)
            elif ch == "8":
                self.row, self.col = self.saved
            elif ch == "c":
                self.reset()
            self._state = "normal"
            return

        if self._state == "osc":
            if ch == "\x07":
                self._state = "normal"
                self._osc = ""
                return
            if ch == "\x1b":
                self._state = "osc_esc"
                return
            self._osc += ch
            return

        if self._state == "osc_esc":
            self._state = "normal"
            self._osc = ""
            return

        if self._state == "csi":
            self._csi += ch
            if "@" <= ch <= "~":
                self._apply_csi(self._csi)
                self._csi = ""
                self._state = "normal"

    def _put(self, ch: str) -> None:
        if 0 <= self.row < self.rows and 0 <= self.col < self.cols:
            self.buffer[self.row][self.col] = ch
        self.col += 1
        if self.col >= self.cols:
            self.col = 0
            self.row = min(self.rows - 1, self.row + 1)

    def _clear_line(self, mode: int) -> None:
        if mode == 0:
            start, end = self.col, self.cols
        elif mode == 1:
            start, end = 0, self.col + 1
        else:
            start, end = 0, self.cols
        for idx in range(max(0, start), min(self.cols, end)):
            self.buffer[self.row][idx] = " "

    def _clear_screen(self, mode: int) -> None:
        if mode == 2:
            for row in range(self.rows):
                for col in range(self.cols):
                    self.buffer[row][col] = " "
            self.row = 0
            self.col = 0
            return
        if mode == 0:
            self._clear_line(0)
            for row in range(self.row + 1, self.rows):
                for col in range(self.cols):
                    self.buffer[row][col] = " "
        elif mode == 1:
            self._clear_line(1)
            for row in range(0, self.row):
                for col in range(self.cols):
                    self.buffer[row][col] = " "

    def _apply_csi(self, seq: str) -> None:
        final = seq[-1]
        raw = seq[:-1]
        private = raw.startswith("?")
        if private:
            raw = raw[1:]
        if raw and not re.fullmatch(r"[0-9;]*", raw):
            return
        params = [int(part) if part else 0 for part in raw.split(";")] if raw else [0]

        if final in ("H", "f"):
            row = (params[0] if len(params) > 0 and params[0] else 1) - 1
            col = (params[1] if len(params) > 1 and params[1] else 1) - 1
            self.row = min(max(row, 0), self.rows - 1)
            self.col = min(max(col, 0), self.cols - 1)
        elif final == "A":
            self.row = max(0, self.row - (params[0] or 1))
        elif final == "B":
            self.row = min(self.rows - 1, self.row + (params[0] or 1))
        elif final == "C":
            self.col = min(self.cols - 1, self.col + (params[0] or 1))
        elif final == "D":
            self.col = max(0, self.col - (params[0] or 1))
        elif final == "J":
            self._clear_screen(params[0] if params else 0)
        elif final == "K":
            self._clear_line(params[0] if params else 0)
        elif final == "m":
            return
        elif final == "s":
            self.saved = (self.row, self.col)
        elif final == "u":
            self.row, self.col = self.saved
        elif final == "h" and private and params and params[0] == 1049:
            self.use_alt = True
            self._clear_screen(2)
        elif final == "l" and private and params and params[0] == 1049:
            self.use_alt = False
            self.row = 0
            self.col = 0

    def render(self) -> str:
        lines = ["".join(row).rstrip() for row in self.buffer]
        while lines and not lines[-1]:
            lines.pop()
        return "\n".join(lines)


def _serialize_catalog_providers() -> list[dict[str, Any]]:
    providers: list[dict[str, Any]] = []
    for provider in DEFAULT_PROVIDERS:
        providers.append({
            "id": provider.id,
            "name": provider.name,
            "display_name": provider.display_name,
            "auth_types": [auth.value for auth in provider.auth_types],
            "supported_roles": [role.value for role in provider.supported_roles],
            "api_base_url": provider.api_base_url,
        })
    return providers


def _sanitize_oauth_output(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _ANSI_ESCAPE_RE.sub("", text)
    return "".join(ch for ch in text if ch in ("\n", "\t") or ord(ch) >= 32)


def _rebuild_wrapped_urls(lines: list[str]) -> list[str]:
    rebuilt: list[str] = []
    current_url = ""
    for line in lines:
        stripped = line.strip()
        if current_url:
            if stripped and " " not in stripped and not stripped.startswith(("Enter ", "Paste ", "Authorization ", "Verification ", "Browser ")):
                current_url += stripped
                continue
            rebuilt.append(current_url)
            current_url = ""
        if stripped.startswith("http://") or stripped.startswith("https://"):
            current_url = stripped
        else:
            # Also handle URLs that appear mid-line (e.g. "visit: https://...")
            url_match = _URL_RE.search(stripped)
            if url_match:
                prefix = stripped[: url_match.start()]
                current_url = stripped[url_match.start():]
                if prefix.strip():
                    rebuilt.append(prefix.rstrip())
            else:
                rebuilt.append(line)
    if current_url:
        rebuilt.append(current_url)
    return rebuilt


def _extract_oauth_ui_state(provider_id: str, output: str, raw_output: str = "") -> dict[str, Any]:
    source_text = raw_output or output
    lines = _rebuild_wrapped_urls([line.rstrip() for line in source_text.splitlines()])
    nonempty_lines = [line.strip() for line in lines if line.strip()]
    lower_text = source_text.lower()

    urls: list[str] = []
    for match in _URL_RE.finditer("\n".join(lines)):
        url = match.group(0).rstrip(").,")
        if url not in urls:
            urls.append(url)

    callback_port = 0
    callback_base_url = ""
    for url in urls:
        m = _REDIRECT_URI_RE.search(url)
        if m:
            raw = urllib.parse.unquote(m.group(1))
            callback_base_url = raw
            try:
                parsed = urllib.parse.urlparse(raw)
                callback_port = parsed.port or 0
            except Exception:
                pass
            break

    choices: list[dict[str, str]] = []
    seen_choice_values: set[str] = set()
    in_choice_block = False
    for line in lines[-80:]:
        lowered_line = line.lower()
        if any(marker in lowered_line for marker in (
            "how would you like to authenticate",
            "do you trust the files in this folder",
            "select login method",
            "enter to confirm",
            "use enter to select",
        )):
            in_choice_block = True
        match = _MENU_OPTION_RE.match(line)
        if not match and in_choice_block:
            arrow_match = _ARROW_MENU_RE.match(line)
            if arrow_match:
                match = arrow_match
        if not match or not in_choice_block:
            continue
        value, label = match.groups()
        label = " ".join(label.split())
        if not label:
            continue
        # For arrow menus without numbers, synthesize sequential values
        if value in (">", "❯", "●", "*"):
            value = str(len(seen_choice_values) + 1)
        if value in seen_choice_values:
            continue
        seen_choice_values.add(value)
        choices.append({"value": value, "label": label})

    prompt = ""
    input_required = False
    input_label = ""
    input_placeholder = ""
    code = ""
    instructions: list[str] = []

    def add_instruction(text: str) -> None:
        if text and text not in instructions:
            instructions.append(text)

    if provider_id == "anthropic":
        add_instruction("Choose the theme and login method inside the wizard.")
        add_instruction("Open the displayed Claude URL in your browser.")
        add_instruction("Paste the returned code here only if Claude asks for it.")
        _anthropic_input_phrases = (
            "paste code here",
            "paste the code",
            "enter the code",
            "enter code",
            "paste your code",
            "authorization code",
            "one-time code",
            "one time code",
        )
        if any(p in lower_text for p in _anthropic_input_phrases):
            prompt = "Paste the returned Claude code if prompted."
            input_required = True
            input_label = "Claude code"
            input_placeholder = "Paste code here"
        if callback_port:
            instructions.clear()
            add_instruction("Open the displayed Claude URL in your browser and log in.")
            add_instruction("After login, your browser may show 'connection refused' - this is expected on remote servers.")
            add_instruction("Copy the ENTIRE URL from your browser's address bar and paste it below.")
    elif provider_id == "openai":
        add_instruction("Choose the device-auth login option if Codex asks.")
        add_instruction("Open the displayed device URL in your browser and enter the one-time code there.")
        prompt = "Complete the browser login and then click Verify Login."
    elif provider_id == "kimi":
        add_instruction("Open the displayed Kimi verification URL in your browser.")
        add_instruction("Wait until Kimi confirms authorization, then click Verify Login.")
        prompt = "Kimi waits for browser authorization automatically."
    elif provider_id == "gemini":
        add_instruction("Choose the trust/authentication options in the wizard below.")
        add_instruction("Open the displayed Google URL in your browser.")
        add_instruction("Paste the authorization code here when Gemini asks for it.")
        if "enter the authorization code" in lower_text:
            prompt = "Paste the Google authorization code that Gemini asks for."
            input_required = True
            input_label = "Authorization code"
            input_placeholder = "Paste authorization code"
        elif "how would you like to authenticate" in lower_text:
            prompt = "Choose an authentication method."
        elif "do you trust the files in this folder" in lower_text:
            prompt = "Choose the trust level for this folder."
        else:
            choices = []

    if not code:
        code_matches = _CODE_RE.findall(source_text)
        if code_matches:
            code = code_matches[-1]

    if not prompt and choices:
        prompt = "Choose one of the available options."
    if not prompt and urls:
        prompt = "Open the detected browser URL and complete the login flow."

    return {
        "provider_id": provider_id,
        "prompt": prompt,
        "browser_url": urls[-1] if urls else "",
        "browser_urls": urls,
        "user_code": code,
        "choices": choices,
        "input_required": input_required,
        "input_label": input_label,
        "input_placeholder": input_placeholder,
        "instructions": instructions,
        "callback_port": callback_port,
        "callback_base_url": callback_base_url,
    }


def _cleanup_oauth_sessions() -> None:
    cutoff = time.time() - _OAUTH_SESSION_TTL_SECONDS
    expired_sessions: list[dict[str, Any]] = []
    with _oauth_sessions_lock:
        for session_id, session in list(_oauth_sessions.items()):
            if session.get("created_at", 0) >= cutoff:
                continue
            expired_sessions.append(dict(session))
            _oauth_sessions.pop(session_id, None)
    for session in expired_sessions:
        _terminate_oauth_process(session)


def _terminate_oauth_process(session: dict[str, Any]) -> None:
    if session.get("transport") == "tmux":
        session_name = session.get("tmux_session")
        if session_name and shutil.which("tmux"):
            subprocess.run(["tmux", "kill-session", "-t", str(session_name)], check=False)
        return
    process = session.get("process")
    if process and process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=5)
        except Exception:
            logger.debug("SIGTERM failed for OAuth process %s, trying SIGKILL", process.pid)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except Exception:
                logger.debug("SIGKILL also failed for OAuth process %s", process.pid, exc_info=True)
    try:
        os.close(session["master_fd"])
    except (KeyError, OSError, TypeError):
        pass


def _build_oauth_session(provider_id: str) -> tuple[dict[str, Any] | None, str | None]:
    commands = _oauth_login_commands(provider_id)
    if not commands:
        return None, f"OAuth login not supported for provider: {provider_id}"

    cli_path = _resolve_cli_path(commands["cli"])
    if not cli_path:
        return None, f"CLI not found: {commands['cli']}"

    runner_user = _default_claude_runner_user() if provider_id in ("kimi", "gemini") else None
    login_args = list(commands["login_args"])
    command_env = {}
    if runner_user:
        env_args = [f"{key}={value}" for key, value in command_env.items()]
        command = ["sudo", "-u", runner_user]
        if env_args:
            command.extend(["env", *env_args])
        command.extend([cli_path, *login_args])
        display_command = [cli_path, *login_args]
        if env_args:
            command_display = f"sudo -u {runner_user} env {' '.join(env_args)} {shlex.join(display_command)}"
        else:
            command_display = f"sudo -u {runner_user} {shlex.join(display_command)}"
    else:
        command = [cli_path, *login_args]
        command_display = shlex.join(command)

    return {
        "provider_id": provider_id,
        "hint": commands["hint"],
        "command": command,
        "command_display": command_display,
        "runner_user": runner_user,
        "env": command_env,
    }, None


def _oauth_uses_tmux(provider_id: str) -> bool:
    return provider_id in ("anthropic",)


def _tmux_shell_command(session_plan: dict[str, Any]) -> str:
    command = list(session_plan["command"])
    return shlex.join(command)


def _tmux_session_alive(session_name: str) -> bool:
    if not shutil.which("tmux"):
        return False
    result = subprocess.run(
        ["tmux", "has-session", "-t", session_name],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def _capture_tmux_output(session_name: str, lines: int = 240) -> str:
    if not _tmux_session_alive(session_name):
        return ""
    result = subprocess.run(
        ["tmux", "capture-pane", "-p", "-S", f"-{lines}", "-t", session_name],
        capture_output=True,
        text=True,
        check=False,
    )
    return _sanitize_oauth_output(result.stdout or result.stderr or "")


def _cleanup_orphan_tmux_sessions(provider_id: str) -> None:
    """Kill tmux sessions for this provider that are not tracked in memory."""
    if not shutil.which("tmux"):
        return
    result = subprocess.run(
        ["tmux", "list-sessions", "-F", "#{session_name}"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        return
    prefix = f"cc-oauth-{provider_id}-"
    known: set[str] = set()
    with _oauth_sessions_lock:
        for sess in _oauth_sessions.values():
            tmux_session = sess.get("tmux_session")
            if tmux_session:
                known.add(str(tmux_session))
    for line in result.stdout.splitlines():
        name = line.strip()
        if name.startswith(prefix) and name not in known:
            subprocess.run(["tmux", "kill-session", "-t", name], check=False)


def _start_tmux_oauth_session(session_id: str, session_plan: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    if not shutil.which("tmux"):
        return None, "tmux not found"
    _cleanup_orphan_tmux_sessions(session_plan["provider_id"])
    session_name = f"cc-oauth-{session_plan['provider_id']}-{session_id[:8]}"
    tmux_cmd = _tmux_shell_command(session_plan)
    result = subprocess.run(
        ["tmux", "new-session", "-d", "-x", "220", "-y", "50", "-s", session_name, tmux_cmd],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None, (result.stderr or result.stdout or "failed to start tmux session").strip()
    time.sleep(0.35)
    return {
        "transport": "tmux",
        "tmux_session": session_name,
        "output": _capture_tmux_output(session_name),
        "running": _tmux_session_alive(session_name),
        "process": None,
        "master_fd": None,
    }, None


def _oauth_reader(session_id: str) -> None:
    master_fd = None
    try:
        while True:
            with _oauth_sessions_lock:
                session = _oauth_sessions.get(session_id)
                if not session:
                    return
                master_fd = session["master_fd"]
                process = session["process"]
            try:
                ready, _, _ = select.select([master_fd], [], [], 0.5)
            except (OSError, ValueError):
                ready = []
            if ready:
                _drain_oauth_output(session_id, master_fd)
            return_code = process.poll()
            if return_code is not None:
                with _oauth_sessions_lock:
                    live = _oauth_sessions.get(session_id)
                    if not live:
                        return
                    live["running"] = False
                    live["returncode"] = return_code
                    live["updated_at"] = time.time()
                deadline = time.time() + 1.0
                while time.time() < deadline:
                    if not _drain_oauth_output(session_id, master_fd):
                        break
                    time.sleep(0.05)
                return
    finally:
        if master_fd is not None:
            try:
                os.close(master_fd)
            except OSError:
                pass


def _drain_oauth_output(session_id: str, master_fd: int) -> bool:
    drained_any = False
    while True:
        try:
            ready, _, _ = select.select([master_fd], [], [], 0)
        except (OSError, ValueError):
            return drained_any
        if not ready:
            return drained_any
        try:
            chunk = os.read(master_fd, 4096)
        except BlockingIOError:
            return drained_any
        except OSError:
            return drained_any
        if not chunk:
            return drained_any
        drained_any = True
        decoded = chunk.decode("utf-8", errors="replace")
        with _oauth_sessions_lock:
            live = _oauth_sessions.get(session_id)
            if not live:
                return drained_any
            raw_text = _sanitize_oauth_output(decoded)
            if raw_text:
                live["raw_output"] = (live.get("raw_output", "") + raw_text)[-120000:]
            screen = live.get("screen")
            if screen is not None:
                screen.feed(decoded)
                rendered = screen.render()
                live["output"] = rendered[-50000:]
            else:
                if not raw_text:
                    continue
                live["output"] = (live.get("output", "") + raw_text)[-50000:]
            live["updated_at"] = time.time()


def _start_oauth_session(provider_id: str) -> tuple[dict[str, Any] | None, str | None]:
    _cleanup_oauth_sessions()
    _cleanup_orphan_tmux_sessions(provider_id)
    session_id = str(uuid.uuid4())
    session = {
        "id": session_id,
        "provider_id": provider_id,
        "hint": "Starting OAuth login...",
        "command_display": "",
        "runner_user": None,
        "process": None,
        "master_fd": None,
        "created_at": time.time(),
        "updated_at": time.time(),
        "running": True,
        "returncode": None,
        "verified": False,
        "output": "",
        "raw_output": "",
        "screen": None,
        "_pending": True,
    }
    # Kill any existing running sessions for this provider
    stale_sessions: list[dict[str, Any]] = []
    with _oauth_sessions_lock:
        for sid, existing in list(_oauth_sessions.items()):
            if existing.get("provider_id") == provider_id and existing.get("running"):
                stale_sessions.append(_oauth_sessions.pop(sid))
        _oauth_sessions[session_id] = session
    for stale in stale_sessions:
        _terminate_oauth_process(stale)
    session_plan, error = _build_oauth_session(provider_id)
    if error:
        with _oauth_sessions_lock:
            _oauth_sessions.pop(session_id, None)
        return None, error

    process = None
    master_fd = None
    transport = "pty"
    tmux_session = None
    initial_output = ""
    if _oauth_uses_tmux(provider_id):
        tmux_data, error = _start_tmux_oauth_session(session_id, session_plan)
        if error:
            with _oauth_sessions_lock:
                _oauth_sessions.pop(session_id, None)
            return None, error
        transport = "tmux"
        tmux_session = tmux_data["tmux_session"]
        initial_output = tmux_data.get("output", "")
    else:
        master_fd, slave_fd = pty.openpty()
        try:
            process = subprocess.Popen(
                session_plan["command"],
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                close_fds=True,
                start_new_session=True,
            )
        except Exception as exc:
            os.close(master_fd)
            os.close(slave_fd)
            with _oauth_sessions_lock:
                _oauth_sessions.pop(session_id, None)
            return None, str(exc)
        os.close(slave_fd)
        os.set_blocking(master_fd, False)

    with _oauth_sessions_lock:
        live = _oauth_sessions.get(session_id)
        if not live:
            _terminate_oauth_process({"process": process, "master_fd": master_fd, "transport": transport, "tmux_session": tmux_session})
            return None, "OAuth session startup aborted"
        live.update({
            "hint": session_plan["hint"],
            "command_display": session_plan["command_display"],
            "runner_user": session_plan["runner_user"],
            "transport": transport,
            "tmux_session": tmux_session,
            "process": process,
            "master_fd": master_fd,
            "output": initial_output,
            "raw_output": initial_output,
            "screen": _TerminalScreen() if transport == "pty" and provider_id in ("anthropic", "gemini") else None,
            "updated_at": time.time(),
            "_pending": False,
        })
        session = dict(live)

    if transport == "pty":
        reader = threading.Thread(target=_oauth_reader, args=(session_id,), daemon=True)
        reader.start()
        with _oauth_sessions_lock:
            live = _oauth_sessions.get(session_id)
            if live:
                live["reader"] = reader
                session = dict(live)
    elif transport == "tmux" and tmux_session:
        # Start auto-verify monitor for tmux sessions (handles CLI that polls automatically)
        auto_verify = threading.Thread(
            target=_tmux_auto_verify_monitor,
            args=(session_id, tmux_session, provider_id),
            daemon=True,
        )
        auto_verify.start()
    return session, None


def _serialize_oauth_session(session: dict[str, Any]) -> dict[str, Any]:
    if session.get("transport") == "tmux":
        session_name = str(session.get("tmux_session") or "")
        if session_name:
            session["output"] = _capture_tmux_output(session_name)
            session["running"] = _tmux_session_alive(session_name)
    output = session.get("output", "")
    raw_output = session.get("raw_output", "")
    ui = _extract_oauth_ui_state(str(session.get("provider_id") or ""), output, raw_output)
    # Persist callback_port to session once discovered
    if ui.get("callback_port") and not session.get("callback_port"):
        with _oauth_sessions_lock:
            live = _oauth_sessions.get(session.get("id", ""))
            if live:
                live["callback_port"] = ui["callback_port"]
                live["callback_base_url"] = ui.get("callback_base_url", "")
        session["callback_port"] = ui["callback_port"]
        session["callback_base_url"] = ui.get("callback_base_url", "")
    elif session.get("callback_port") and not ui.get("callback_port"):
        ui["callback_port"] = session["callback_port"]
        ui["callback_base_url"] = session.get("callback_base_url", "")
    return {
        "id": session["id"],
        "provider_id": session["provider_id"],
        "hint": session.get("hint", ""),
        "command_display": session.get("command_display", ""),
        "runner_user": session.get("runner_user"),
        "running": bool(session.get("running")),
        "returncode": session.get("returncode"),
        "verified": bool(session.get("verified")),
        "output": output,
        "ui": ui,
        "created_at": session.get("created_at"),
        "updated_at": session.get("updated_at"),
    }


def _get_oauth_session(session_id: str) -> dict[str, Any] | None:
    _cleanup_oauth_sessions()
    with _oauth_sessions_lock:
        session = _oauth_sessions.get(session_id)
        return dict(session) if session else None


def _tmux_auto_verify_monitor(session_id: str, session_name: str, provider_id: str) -> None:
    """Background thread: auto-verify tmux OAuth sessions without requiring user input.

    For providers like Anthropic where the CLI handles the OAuth flow automatically
    (polling platform.claude.com), this monitor detects when the CLI process finishes
    and runs the verification probe automatically.
    """
    from coder.control_center.setup import probe_oauth_login

    # Watch for session exit (max 10 minutes)
    deadline = time.time() + 600
    was_alive = True
    while time.time() < deadline:
        alive = _tmux_session_alive(session_name)
        if was_alive and not alive:
            break  # session just exited
        was_alive = alive
        time.sleep(2.0)

    # Grace period: let claude flush .claude.json
    time.sleep(3.0)

    # Capture final output
    final_output = _capture_tmux_output(session_name) or ""

    with _oauth_sessions_lock:
        live = _oauth_sessions.get(session_id)
        if not live:
            return
        if final_output:
            live["output"] = final_output
        live["running"] = False
        live["updated_at"] = time.time()

    # Retry probe up to 3 times with backoff
    for attempt in range(3):
        if attempt > 0:
            time.sleep(3.0 * attempt)
        try:
            ok, detail = probe_oauth_login(provider_id)
        except Exception as exc:
            _oauth_logger().debug("Auto-verify probe attempt %d failed: %s", attempt + 1, exc)
            continue
        with _oauth_sessions_lock:
            live = _oauth_sessions.get(session_id)
            if not live:
                return
            live["verification_detail"] = detail
            live["updated_at"] = time.time()
            if ok:
                live["verified"] = True
                return


def _tmux_post_submit_monitor(session_id: str, session_name: str) -> None:
    """Background thread: watch tmux session after token submission, auto-verify on exit."""
    from coder.control_center.setup import probe_oauth_login
    deadline = time.time() + 90  # max 90s watch window
    was_alive = True
    while time.time() < deadline:
        alive = _tmux_session_alive(session_name)
        if was_alive and not alive:
            break  # session just exited
        was_alive = alive
        time.sleep(1.0)

    # Grace period: give claude time to flush .claude.json
    time.sleep(2.0)

    # Capture whatever output remains
    final_output = _capture_tmux_output(session_name) or ""

    with _oauth_sessions_lock:
        live = _oauth_sessions.get(session_id)
        if not live:
            return
        if final_output:
            live["output"] = final_output
        live["running"] = False
        live["updated_at"] = time.time()

    # Retry probe up to 3 times
    for attempt in range(3):
        if attempt > 0:
            time.sleep(3.0)
        try:
            with _oauth_sessions_lock:
                provider_id = (_oauth_sessions.get(session_id) or {}).get("provider_id", "")
            ok, detail = probe_oauth_login(provider_id)
        except Exception as exc:
            _oauth_logger().debug("Post-submit probe attempt %d failed: %s", attempt + 1, exc)
            continue
        with _oauth_sessions_lock:
            live = _oauth_sessions.get(session_id)
            if not live:
                return
            live["verification_detail"] = detail
            live["updated_at"] = time.time()
            if ok:
                live["verified"] = True
                return


def _get_descendant_pids(root_pid: int) -> list[int]:
    """Return all descendant PIDs of root_pid by walking /proc PPid links."""
    try:
        all_pids = [int(p) for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return []

    parent_map: dict[int, list[int]] = {}
    for pid in all_pids:
        try:
            with open(f"/proc/{pid}/status", "rb") as f:
                for line in f:
                    if line.startswith(b"PPid:"):
                        ppid = int(line.split()[1])
                        parent_map.setdefault(ppid, []).append(pid)
                        break
        except (OSError, ValueError):
            continue

    pids: list[int] = []
    queue = [root_pid]
    while queue:
        current = queue.pop(0)
        if current != root_pid:
            pids.append(current)
        queue.extend(parent_map.get(current, []))
    return pids


def _pts_number(path: str) -> int:
    try:
        return int(path.rsplit("/", 1)[-1])
    except ValueError:
        return -1


def _find_inner_pty_master_fd(tmux_session: str) -> tuple[str | None, str | None]:
    """
    Find the inner PTY fd path for a tmux+sudo use_pty session.

    sudo's use_pty wraps the command in a new PTY (e.g. pts/4). tmux send-keys
    only reaches pts/3 (the outer tmux PTY), but the actual command (claude)
    reads from the inner PTY. Writing directly to the inner PTY slave bypasses
    the broken sudo relay.

    Algorithm:
      1. Determine outer PID (tmux pane) and its TTY.
      2. Collect descendant PIDs via BFS.
      3. Lab1-style: look for a descendant that holds BOTH the outer PTY and
         a different pts. Prefer the pts with the smallest number distance.
      4. Lab2-style: if no descendant holds both, look for any descendant
         that holds a pts != outer_dev.
      5. Fallback: repeat steps 3+4 across all system PIDs.

    Returns (path_to_fd, error_string).
    """
    pane_result = subprocess.run(
        ["tmux", "display-message", "-t", tmux_session, "-p", "#{pane_pid}"],
        capture_output=True, text=True, check=False,
    )
    if pane_result.returncode != 0:
        return None, "tmux display-message failed"
    outer_pid_str = pane_result.stdout.strip()
    if not outer_pid_str.isdigit():
        return None, f"unexpected pane_pid: {outer_pid_str!r}"
    outer_pid = int(outer_pid_str)

    outer_tty_result = subprocess.run(
        ["ps", "-p", outer_pid_str, "-o", "tty="],
        capture_output=True, text=True, check=False,
    )
    outer_tty = outer_tty_result.stdout.strip()
    outer_dev = f"/dev/{outer_tty}" if outer_tty else ""

    def _scan(pids: list[int], require_outer_dev: bool) -> str | None:
        """Return the best fd path for the given PID list."""
        for pid in pids:
            fd_dir = f"/proc/{pid}/fd"
            try:
                fds = os.listdir(fd_dir)
            except (OSError, PermissionError):
                continue
            targets: dict[str, str] = {}
            for fd in fds:
                t = _safe_readlink(f"{fd_dir}/{fd}")
                if t:
                    targets[fd] = t

            if require_outer_dev and outer_dev and outer_dev not in targets.values():
                continue

            inner_candidates: list[tuple[int, str]] = []
            for fd, target in targets.items():
                if not target.startswith("/dev/pts/"):
                    continue
                if target == outer_dev:
                    continue
                inner_candidates.append((
                    abs(_pts_number(target) - _pts_number(outer_dev)),
                    f"{fd_dir}/{fd}",
                ))

            if inner_candidates:
                inner_candidates.sort()
                _, path = inner_candidates[0]
                mode = "Lab1" if require_outer_dev else "Lab2"
                _oauth_logger().info(
                    "OAuth PTY: %s-style match pid=%s path=%s outer_dev=%s",
                    mode, pid, path, outer_dev,
                )
                return path
        return None

    all_pids: list[int] = []
    try:
        all_pids = [int(p) for p in os.listdir("/proc") if p.isdigit()]
    except OSError as exc:
        _oauth_logger().warning("OAuth PTY: cannot list /proc: %s", exc)

    descendant_pids = _get_descendant_pids(outer_pid)

    if descendant_pids:
        path = _scan(descendant_pids, require_outer_dev=True)
        if path:
            return path, None

        path = _scan(descendant_pids, require_outer_dev=False)
        if path:
            return path, None

    path = _scan(all_pids, require_outer_dev=True)
    if path:
        _oauth_logger().warning("OAuth PTY: global Lab1-style fallback matched")
        return path, None

    path = _scan(all_pids, require_outer_dev=False)
    if path:
        _oauth_logger().warning("OAuth PTY: global Lab2-style fallback matched")
        return path, None

    return None, "inner PTY not found"


def _safe_readlink(path: str) -> str:
    try:
        return os.readlink(path)
    except OSError:
        return ""


def _oauth_logger():
    """Return a logger that works inside and outside the Flask app context."""
    try:
        return current_app.logger
    except RuntimeError:
        import logging
        return logging.getLogger(__name__)


def _send_oauth_session_input(session_id: str, text: str) -> tuple[bool, str | None]:
    with _oauth_sessions_lock:
        session = _oauth_sessions.get(session_id)
        if not session:
            return False, "OAuth session not found"
        if not session.get("running"):
            return False, "OAuth session is no longer running"
        if session.get("transport") == "tmux":
            session_name = session.get("tmux_session")
            if not session_name or not _tmux_session_alive(str(session_name)):
                return False, "OAuth session is no longer running"
            try:
                payload = (text.rstrip("\n") + "\r\n").encode("utf-8")
                master_path, err = _find_inner_pty_master_fd(str(session_name))
                if master_path:
                    _oauth_logger().info("OAuth direct PTY write to %s", master_path)
                    with open(master_path, "wb") as _mf:
                        _mf.write(payload)
                        _mf.flush()
                else:
                    _oauth_logger().warning(
                        "OAuth direct PTY write failed (%s), falling back to tmux send-keys", err
                    )
                    text_only = text.rstrip("\n")
                    if text_only:
                        subprocess.run(["tmux", "send-keys", "-t", str(session_name), "-l", text_only], check=False)
                    subprocess.run(["tmux", "send-keys", "-t", str(session_name), "Enter"], check=False)
                live = _oauth_sessions.get(session_id)
                if live:
                    live["output"] = _capture_tmux_output(str(session_name))
                    live["updated_at"] = time.time()
                threading.Thread(
                    target=_tmux_post_submit_monitor,
                    args=(session_id, str(session_name)),
                    daemon=True,
                ).start()
                return True, None
            except (OSError, PermissionError, ValueError) as exc:
                return False, str(exc)
        master_fd = session["master_fd"]
    try:
        # Send text with newline (Enter) to submit the input
        os.write(master_fd, (text + "\r").encode("utf-8"))
        with _oauth_sessions_lock:
            live = _oauth_sessions.get(session_id)
            if live:
                live["updated_at"] = time.time()
        return True, None
    except (BlockingIOError, OSError) as exc:
        return False, str(exc)


def _extract_oauth_code_from_input(text: str) -> str | None:
    """Extract an OAuth authorization code from user input.

    The user might paste a full callback URL, a partial URL, or just the raw code.
    """
    text = text.strip()
    if not text:
        return None

    # Try to parse as URL with code parameter
    if text.startswith("http://") or text.startswith("https://"):
        try:
            parsed = urllib.parse.urlparse(text)
            params = urllib.parse.parse_qs(parsed.query)
            if "code" in params:
                return params["code"][0]
        except Exception:
            pass

    # Check if it contains code= (e.g. query string fragment)
    if "code=" in text:
        try:
            fake_url = "http://x/?" + text if not text.startswith("http") else text
            parsed = urllib.parse.urlparse(fake_url)
            params = urllib.parse.parse_qs(parsed.query)
            if "code" in params:
                return params["code"][0]
        except Exception:
            pass

    # Otherwise treat entire input as the code
    return text


def _relay_oauth_callback(session_id: str, code: str) -> tuple[bool, str | None]:
    """Relay an OAuth authorization code to the CLI's local callback server.

    When the browser redirect fails (remote server scenario), this makes the
    HTTP callback request locally on behalf of the user.
    """
    with _oauth_sessions_lock:
        session = _oauth_sessions.get(session_id)
        if not session:
            return False, "OAuth session not found"
        if not session.get("running"):
            return False, "OAuth session is no longer running"
        callback_port = session.get("callback_port", 0)
        callback_base_url = session.get("callback_base_url", "")
        tmux_session = session.get("tmux_session")

    if not callback_port:
        return False, "No callback port detected in OAuth URL"

    # Build callback URL from the stored redirect_uri base
    if callback_base_url:
        sep = "&" if "?" in callback_base_url else "?"
        callback_url = f"{callback_base_url}{sep}code={urllib.parse.quote(code, safe='')}"
    else:
        callback_url = f"http://127.0.0.1:{callback_port}/callback?code={urllib.parse.quote(code, safe='')}"

    try:
        req = urllib.request.Request(callback_url, method="GET")
        with urllib.request.urlopen(req, timeout=10) as resp:
            _oauth_logger().info(
                "OAuth callback relay to port %d returned status=%d", callback_port, resp.status
            )
    except Exception as exc:
        _oauth_logger().warning("OAuth callback relay failed: %s", exc)
        return False, f"Callback relay failed: {exc}"

    with _oauth_sessions_lock:
        live = _oauth_sessions.get(session_id)
        if live:
            live["updated_at"] = time.time()

    # Start post-submit monitor
    if tmux_session:
        threading.Thread(
            target=_tmux_post_submit_monitor,
            args=(session_id, str(tmux_session)),
            daemon=True,
        ).start()

    return True, None


def _verify_oauth_session(session_id: str) -> tuple[dict[str, Any] | None, str | None]:
    session = _get_oauth_session(session_id)
    if not session:
        return None, "OAuth session not found"
    ok, detail = probe_oauth_login(session["provider_id"])
    with _oauth_sessions_lock:
        live = _oauth_sessions.get(session_id)
        if not live:
            return None, "OAuth session not found"
        if ok:
            live["verified"] = True
        live["verification_detail"] = detail
        live["updated_at"] = time.time()
        return dict(live), None


def _terminate_oauth_session(session_id: str) -> bool:
    with _oauth_sessions_lock:
        session = _oauth_sessions.pop(session_id, None)
    if not session:
        return False
    _terminate_oauth_process(session)
    return True


def _purge_cc_runtime_refs(
    *,
    provider_ids: set[str] | None = None,
    subscription_ids: set[str] | None = None,
    agent_names: set[str] | None = None,
    full_reset: bool = False,
) -> dict[str, Any]:
    from coder.config import load_cfg, save_cfg

    provider_ids = provider_ids or set()
    subscription_ids = subscription_ids or set()
    agent_names = agent_names or set()

    cfg = load_cfg()
    agents = dict(cfg.get("agents") or {})
    roles = dict(cfg.get("roles") or {})
    fallbacks = dict(cfg.get("fallbacks") or {})

    removed_agent_names: set[str] = set()
    if full_reset:
        for name, entry in list(agents.items()):
            if entry.get("_cc_managed") or entry.get("ccProviderId") or entry.get("ccSubscriptionId") or entry.get("ccCredentialRef"):
                removed_agent_names.add(name)
                agents.pop(name, None)
    else:
        for name, entry in list(agents.items()):
            if name in agent_names:
                removed_agent_names.add(name)
                agents.pop(name, None)
                continue
            if provider_ids and str(entry.get("ccProviderId") or "") in provider_ids:
                removed_agent_names.add(name)
                agents.pop(name, None)
                continue
            if subscription_ids and str(entry.get("ccSubscriptionId") or "") in subscription_ids:
                removed_agent_names.add(name)
                agents.pop(name, None)

    if full_reset:
        roles = {}
        fallbacks = {}
    else:
        roles = {key: value for key, value in roles.items() if value not in removed_agent_names}
        fallbacks = {key: value for key, value in fallbacks.items() if value not in removed_agent_names}

    cfg["agents"] = agents
    cfg["roles"] = roles
    cfg["fallbacks"] = fallbacks
    if full_reset:
        cfg.pop("_cc_synced", None)
    save_cfg(cfg)
    return cfg


def _delete_subscription_cascade(subscription_id: str) -> tuple[bool, str | None]:
    subscription_registry = SubscriptionRegistry()
    agent_registry = AgentRegistry()
    store = get_credential_store()

    subscription = subscription_registry.get(subscription_id)
    if not subscription:
        return False, "Subscription not found"

    agent_names = set()
    for agent in agent_registry.list_by_subscription(subscription_id):
        agent_names.add(agent.name)
        agent_registry.remove(agent.id)

    credential_ref = str(subscription.credential_ref or "").strip()
    if credential_ref:
        store.delete_secret(credential_ref)
    else:
        credential = store.get_by_subscription(subscription_id)
        if credential:
            store.delete_secret(credential.id)

    subscription_registry.remove(subscription_id)
    _purge_cc_runtime_refs(subscription_ids={subscription_id}, agent_names=agent_names)
    return True, None


def _delete_provider_cascade(provider_id: str) -> tuple[bool, str | None]:
    provider_registry = ProviderRegistry()
    subscription_registry = SubscriptionRegistry()
    agent_registry = AgentRegistry()
    store = get_credential_store()

    provider = provider_registry.get(provider_id)
    if not provider:
        return False, "Provider not found"

    subscription_ids = {subscription.id for subscription in subscription_registry.list_by_provider(provider_id)}
    agent_names = set()
    for subscription_id in subscription_ids:
        for agent in agent_registry.list_by_subscription(subscription_id):
            agent_names.add(agent.name)
            agent_registry.remove(agent.id)

    for credential in store.get_by_provider(provider_id):
        store.delete_secret(credential.id)

    for subscription_id in subscription_ids:
        subscription_registry.remove(subscription_id)

    provider_registry.remove(provider_id)
    _purge_cc_runtime_refs(provider_ids={provider_id}, subscription_ids=subscription_ids, agent_names=agent_names)
    return True, None


logger = logging.getLogger(__name__)


def _reset_control_center_state() -> dict[str, Any]:
    for session_id in list(_oauth_sessions.keys()):
        _terminate_oauth_session(session_id)

    _purge_cc_runtime_refs(full_reset=True)

    for path in (CC_PROVIDERS, CC_SUBSCRIPTIONS, CC_AGENTS, CC_CONFIG, SECRETS_FILE):
        try:
            path.unlink(missing_ok=True)
        except Exception:
            logger.warning("Failed to unlink %s during CC reset", path, exc_info=True)

    credentials_mod._credential_store = None
    try:
        CC_BASE.mkdir(parents=True, exist_ok=True)
    except Exception:
        logger.warning("Failed to recreate CC_BASE during reset", exc_info=True)
    set_control_center_initialized(False)
    return get_setup_status()


@bp.route("/status", methods=["GET"])
def control_center_status() -> Any:
    """Return Control Center status and current entities for the WebUI."""
    status = get_setup_status()
    provider_registry = ProviderRegistry()
    subscription_registry = SubscriptionRegistry()
    agent_registry = AgentRegistry()
    all_subscriptions = subscription_registry.list_all()
    subscribed_provider_ids = {s.provider_id for s in all_subscriptions}
    providers_detail = [
        p.to_dict() for p in provider_registry.list_all()
        if p.id in subscribed_provider_ids
    ]
    subscriptions_detail = [s.to_dict() for s in all_subscriptions]
    agents_detail = [agent.to_dict() for agent in agent_registry.list_all()]

    return jsonify({
        "success": True,
        "data": {
            **status,
            "providers_detail": providers_detail,
            "subscriptions_detail": subscriptions_detail,
            "agents_detail": agents_detail,
            "catalog": {
                "providers": _serialize_catalog_providers(),
                "roles": ["boss", "coder", "verifier", "fallback"],
            },
        },
    })


@bp.route("/catalog", methods=["GET"])
def control_center_catalog() -> Any:
    """Return static provider/role catalog data used by the setup UI."""
    return jsonify({
        "success": True,
        "data": {
            "providers": _serialize_catalog_providers(),
            "roles": ["boss", "coder", "verifier", "fallback"],
        },
    })


@bp.route("/setup", methods=["POST"])
def setup_control_center() -> Any:
    """Create or update a minimal Control Center setup via WebUI."""
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400

    data = request.get_json() or {}
    provider_id = str(data.get("provider_id") or "").strip()
    agent_name = str(data.get("agent_name") or "").strip()
    agent_role = str(data.get("agent_role") or "").strip()
    subscription_name = str(data.get("subscription_name") or "default").strip() or "default"
    model = str(data.get("model") or "")
    api_key = str(data.get("api_key") or "")
    oauth_session_id = str(data.get("oauth_session_id") or "").strip()
    oauth_verified = False
    strict = bool(data.get("strict", False))

    if not provider_id:
        return jsonify({"success": False, "error": "Missing required field: provider_id"}), 400
    if not agent_name:
        return jsonify({"success": False, "error": "Missing required field: agent_name"}), 400
    if not agent_role:
        return jsonify({"success": False, "error": "Missing required field: agent_role"}), 400

    if oauth_session_id:
        session = _get_oauth_session(oauth_session_id)
        if not session:
            return jsonify({"success": False, "error": "OAuth session not found"}), 400
        if session.get("provider_id") != provider_id:
            return jsonify({"success": False, "error": "OAuth session provider mismatch"}), 400
        oauth_verified = bool(session.get("verified"))
        if not oauth_verified:
            return jsonify({"success": False, "error": "OAuth session not verified yet"}), 400

    result = run_setup_wizard(
        interactive=False,
        provider_id=provider_id,
        subscription_name=subscription_name,
        agent_name=agent_name,
        agent_role=agent_role,
        model=model or None,
        api_key=api_key or None,
        oauth_verified=oauth_verified,
        strict=strict,
    )
    if result.get("success") and oauth_session_id:
        _terminate_oauth_session(oauth_session_id)
    status_code = 200 if result.get("success") else 400
    return jsonify({
        "success": bool(result.get("success")),
        "data": result,
        "message": "Control Center configured" if result.get("success") else "Control Center setup failed",
    }), status_code


@bp.route("/sync", methods=["POST"])
def sync_control_center() -> Any:
    """Force a Control Center to main config sync."""
    config = sync_cc_to_config()
    return jsonify({
        "success": True,
        "data": {
            "roles": config.get("roles", {}),
            "agents": sorted((config.get("agents") or {}).keys()),
        },
    })


@bp.route("/agents/<agent_id>", methods=["DELETE"])
def delete_control_center_agent(agent_id: str) -> Any:
    agent_registry = AgentRegistry()
    agent = agent_registry.get(agent_id)
    if not agent:
        return jsonify({"success": False, "error": "Agent not found"}), 404
    agent_registry.remove(agent_id)
    _purge_cc_runtime_refs(agent_names={agent.name})
    return jsonify({"success": True, "message": f"Removed agent '{agent.name}'"})


@bp.route("/subscriptions/<subscription_id>", methods=["DELETE"])
def delete_control_center_subscription(subscription_id: str) -> Any:
    ok, error = _delete_subscription_cascade(subscription_id)
    if not ok:
        return jsonify({"success": False, "error": error}), 404
    return jsonify({"success": True, "message": "Removed subscription and dependent agents"})


@bp.route("/providers/<provider_id>", methods=["DELETE"])
def delete_control_center_provider(provider_id: str) -> Any:
    ok, error = _delete_provider_cascade(provider_id)
    if not ok:
        return jsonify({"success": False, "error": error}), 404
    return jsonify({"success": True, "message": "Removed provider and dependent subscriptions/agents"})


@bp.route("/reset", methods=["POST"])
def reset_control_center() -> Any:
    if not request.is_json or not bool((request.get_json() or {}).get("confirm")):
        return jsonify({"success": False, "error": "Reset requires explicit confirmation"}), 400
    status = _reset_control_center_state()
    return jsonify({
        "success": True,
        "message": "Control Center has been reset",
        "data": status,
    })


@bp.route("/oauth/start", methods=["POST"])
def start_oauth_login() -> Any:
    if not request.is_json:
        return jsonify({"success": False, "error": "Content-Type must be application/json"}), 400
    provider_id = str((request.get_json() or {}).get("provider_id") or "").strip()
    if not provider_id:
        return jsonify({"success": False, "error": "Missing required field: provider_id"}), 400

    session, error = _start_oauth_session(provider_id)
    if error:
        return jsonify({"success": False, "error": error}), 400
    return jsonify({"success": True, "data": _serialize_oauth_session(session)})


@bp.route("/oauth/<session_id>", methods=["GET"])
def oauth_session_status(session_id: str) -> Any:
    session = _get_oauth_session(session_id)
    if not session:
        return jsonify({"success": False, "error": "OAuth session not found"}), 404
    return jsonify({"success": True, "data": _serialize_oauth_session(session)})


@bp.route("/oauth/<session_id>/input", methods=["POST"])
def oauth_session_input(session_id: str) -> Any:
    if not request.is_json:
        return jsonify({"success": False, "error": "Content-Type must be application/json"}), 400
    text = str((request.get_json() or {}).get("text") or "")
    if not text:
        return jsonify({"success": False, "error": "Missing required field: text"}), 400
    if len(text.encode("utf-8")) > _OAUTH_MAX_INPUT_BYTES:
        return jsonify({"success": False, "error": "Input too long"}), 400
    ok, error = _send_oauth_session_input(session_id, text)
    if not ok:
        status = 404 if error == "OAuth session not found" else 400
        return jsonify({"success": False, "error": error}), status
    session = _get_oauth_session(session_id)
    return jsonify({"success": True, "data": _serialize_oauth_session(session)})


@bp.route("/oauth/<session_id>/token", methods=["POST"])
def oauth_session_token(session_id: str) -> Any:
    """Submit an OAuth code/token - tries local callback relay first, falls back to stdin."""
    if not request.is_json:
        return jsonify({"success": False, "error": "Content-Type must be application/json"}), 400
    text = str((request.get_json() or {}).get("text") or "").strip()
    if not text:
        return jsonify({"success": False, "error": "Missing required field: text"}), 400
    if len(text.encode("utf-8")) > 2048:
        return jsonify({"success": False, "error": "Input too long"}), 400

    code = _extract_oauth_code_from_input(text)
    if not code:
        return jsonify({"success": False, "error": "Could not extract OAuth code from input"}), 400

    # Strategy 1: Try local callback relay
    relay_ok, relay_error = _relay_oauth_callback(session_id, code)
    if relay_ok:
        session = _get_oauth_session(session_id)
        if session:
            return jsonify({"success": True, "data": _serialize_oauth_session(session), "method": "callback_relay"})
        return jsonify({"success": True, "method": "callback_relay"})

    _oauth_logger().info("OAuth callback relay failed (%s), falling back to stdin", relay_error)

    # Strategy 2: Fall back to stdin/tmux forwarding
    ok, error = _send_oauth_session_input(session_id, code)
    if not ok:
        status = 404 if error == "OAuth session not found" else 400
        return jsonify({"success": False, "error": error, "relay_error": relay_error}), status

    session = _get_oauth_session(session_id)
    if session:
        return jsonify({"success": True, "data": _serialize_oauth_session(session), "method": "stdin_fallback"})
    return jsonify({"success": True, "method": "stdin_fallback"})


@bp.route("/oauth/<session_id>/verify", methods=["POST"])
def oauth_session_verify(session_id: str) -> Any:
    session, error = _verify_oauth_session(session_id)
    if error:
        return jsonify({"success": False, "error": error}), 404
    return jsonify({
        "success": True,
        "data": {
            **_serialize_oauth_session(session),
            "verification_detail": session.get("verification_detail", ""),
        },
    })


@bp.route("/oauth/<session_id>", methods=["DELETE"])
def oauth_session_cancel(session_id: str) -> Any:
    terminated = _terminate_oauth_session(session_id)
    return jsonify({
        "success": True,
        "message": "OAuth session terminated" if terminated else "OAuth session already gone",
        "data": {
            "terminated": bool(terminated),
            "session_id": session_id,
        },
    })
