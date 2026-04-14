from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


def resolve_cli_path(cmd: str) -> str | None:
    resolved = shutil.which(cmd)
    if resolved:
        return resolved
    candidates = []
    if cmd == 'claude':
        wrapper_override = os.environ.get('CODER_CLAUDE_WRAPPER_BIN', '').strip()
        if wrapper_override:
            candidates.append(Path(wrapper_override).expanduser())
    candidates.extend([
        Path.home() / '.local' / 'bin' / cmd,
        Path.home() / 'bin' / cmd,
        Path('/usr/local/bin') / cmd,
        Path('/usr/bin') / cmd,
    ])
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def installer_script(repo_root: Path) -> Path:
    return repo_root / 'install-coder.sh'


def run_agent_installer(
    script: Path,
    title: str,
    *,
    run_with_loader_fn,
    install_claude: bool = True,
    install_codex: bool = False,
) -> int:
    if not script.exists():
        print(f'Installer nicht gefunden: {script}')
        return 1
    cmd = ['bash', str(script), '--non-interactive', '--agents-only']
    if not install_claude:
        cmd.append('--skip-claude')
    if install_codex:
        cmd.append('--with-codex')
    return run_with_loader_fn(cmd, title)


def ensure_cli(
    agent: str,
    cmd: str,
    auto_install: bool,
    *,
    resolve_cli_path_fn,
    run_agent_installer_fn,
) -> tuple[bool, str]:
    if resolve_cli_path_fn(cmd):
        return True, 'already-installed'
    if not auto_install:
        return False, 'missing'
    if agent == 'claude':
        rc = run_agent_installer_fn('Installing claude CLI (silent)', install_claude=True, install_codex=False)
    elif agent == 'codex':
        rc = run_agent_installer_fn('Installing codex CLI (silent)', install_claude=False, install_codex=True)
    elif agent == 'kimi':
        # kimi-cli requires Python >= 3.12
        py_cmd = next((p for p in ('python3.12', 'python3.13') if shutil.which(p)), None) or 'python3'
        pip_cmd = [py_cmd, '-m', 'pip', 'install', '--quiet', 'kimi-cli']
        if os.environ.get('CODER_ALLOW_BREAK_SYSTEM_PACKAGES') == '1':
            pip_cmd.append('--break-system-packages')
        rc = subprocess.call(pip_cmd)
    elif agent == 'gemini':
        rc = subprocess.call(['npm', 'install', '-g', '--silent', '@google/gemini-cli'])
    else:
        return False, 'no-installer'
    return (rc == 0 and resolve_cli_path_fn(cmd) is not None), ('installed' if rc == 0 else 'install-failed')


def interactive_login(
    agent: str,
    login_cmd: str,
    *,
    ask_yes_no_fn,
    call_fn=subprocess.call,
    printer=print,
) -> tuple[bool, str]:
    printer(f"\n--- {agent} login ---")
    cmd = login_cmd
    if agent == 'claude' and login_cmd.strip() in ('claude', 'claude login', 'claude auth login'):
        cmd = 'claude'
        printer("Claude: bitte in der UI '/login' ausführen, danach Ctrl+D zurück.")
    printer(f"Command: {cmd}")
    if not ask_yes_no_fn(f"{agent}: Login jetzt starten?", True):
        return False, 'user-skipped'
    rc = call_fn(['bash', '-lc', cmd])
    ok = ask_yes_no_fn(f"{agent}: Login erfolgreich abgeschlossen?", rc == 0)
    return ok, f'rc={rc}'


def default_probe(agent: str, cmd: str, model: str = '') -> str:
    if agent == 'claude':
        model_flag = f" --model {model}" if model else ''
        return f"{cmd}{model_flag} -p 'Reply exactly: OK'"
    if agent == 'codex':
        return f"tmp=$(mktemp -d); cd $tmp; git init -q; timeout 25 {cmd} exec 'Reply exactly: OK'"
    if agent in ('kimi', 'gemini'):
        model_flag = f" --model {model}" if model else ''
        return f"{cmd}{model_flag} -p 'Reply exactly: OK'"
    return 'echo OK'


def auth_probe(cmd: str, *, run_shell_fn, timeout: int = 45) -> tuple[bool, str]:
    rc, out = run_shell_fn(cmd, timeout=timeout)
    low = out.lower()
    bad = any(x in low for x in ['unauthorized', 'not logged', 'authentication', 'expired'])
    timeout_hit = rc == 124 or '[timeout]' in low
    return (rc == 0 and not bad and len(out.strip()) > 0 and not timeout_hit), out[-1500:]
