import json
import os
import pty
import pwd
import subprocess
import tempfile
import time
from pathlib import Path
from unittest import TestCase


REPO_ROOT = Path(__file__).resolve().parents[1]
INSTALLER = REPO_ROOT / "install-coder.sh"


class InstallerScriptTest(TestCase):
    def _build_env(
        self,
        root: Path,
        *,
        env_extra: dict[str, str] | None = None,
        path_prefix: Path | None = None,
    ) -> dict[str, str]:
        home = root / "home"
        home.mkdir(exist_ok=True)

        env = os.environ.copy()
        env["HOME"] = str(home)
        env["SUDO_USER"] = "codex-test-user"
        env["CODER_INSTALL_DIR"] = str(root / "opt" / "code-coder")
        env["CODER_BIN_LINK"] = str(root / "bin" / "coder")
        env["CODER_CONTROL_BIN_LINK"] = str(root / "bin" / "code-coder-control")
        env["CODER_REPO_URL"] = "https://example.invalid/Code-Coder.git"
        if path_prefix is not None:
            env["PATH"] = f"{path_prefix}:{env.get('PATH', '')}"
        if env_extra:
            env.update(env_extra)
        return env

    def _run_installer(
        self,
        *args: str,
        env_extra: dict[str, str] | None = None,
        path_prefix: Path | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], Path]:
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        root = Path(tmpdir.name)
        env = self._build_env(root, env_extra=env_extra, path_prefix=path_prefix)

        result = subprocess.run(
            ["bash", str(INSTALLER), *args],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        return result, root

    def _write_executable(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        path.chmod(0o755)

    def test_help_prints_usage_without_side_effects(self) -> None:
        result, root = self._run_installer("--help")

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Usage: install-coder.sh", result.stdout)
        self.assertIn("--with-codex", result.stdout)
        self.assertIn("--dry-run", result.stdout)
        self.assertIn("--interactive", result.stdout)
        self.assertFalse((root / "opt" / "code-coder").exists())

    def test_help_works_in_bash_s_mode(self) -> None:
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        root = Path(tmpdir.name)
        home = root / "home"
        home.mkdir()

        env = os.environ.copy()
        env["HOME"] = str(home)
        env["SUDO_USER"] = "codex-test-user"

        result = subprocess.run(
            ["bash", "-lc", f"sed -n '1,$p' {INSTALLER} | bash -s -- --help"],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Usage: install-coder.sh", result.stdout)

    def test_dry_run_can_plan_repo_and_agent_updates(self) -> None:
        result, _ = self._run_installer("--non-interactive", "--dry-run", "--with-codex")

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        stdout = result.stdout

        self.assertIn("DRY-RUN: sudo apt-get -o Dpkg::Use-Pty=0 -y -qq install", stdout)
        self.assertIn(" git ", f" {stdout} ")
        self.assertIn(" python3 ", f" {stdout} ")
        self.assertIn(" curl ", f" {stdout} ")
        self.assertIn(" ca-certificates ", f" {stdout} ")
        self.assertIn(" nodejs ", f" {stdout} ")
        self.assertIn(" npm ", f" {stdout} ")
        self.assertIn("DRY-RUN: sudo git clone --branch main https://example.invalid/Code-Coder.git", stdout)
        self.assertIn("DRY-RUN: curl -fsSL https://claude.ai/install.sh | bash", stdout)
        self.assertIn("DRY-RUN: npm install -g @openai/codex", stdout)
        self.assertIn("DRY-RUN: refresh bash completion via", stdout)
        self.assertIn("coder-user-local-bin-path", stdout)
        self.assertIn("- claude-user: claude-code", stdout)
        self.assertIn("DRY-RUN: write /usr/local/bin/claude", stdout)
        self.assertIn("DRY-RUN: validate sudoers via visudo -cf /etc/sudoers.d/code-coder-claude", stdout)
        self.assertLess(
            stdout.index("DRY-RUN: sudo apt-get -o Dpkg::Use-Pty=0 -y -qq install"),
            stdout.index("DRY-RUN: sudo git clone --branch main https://example.invalid/Code-Coder.git"),
        )
        self.assertIn("DRY-RUN: verify coder via coder --help", stdout)
        self.assertIn("DRY-RUN: verify claude via claude --help", stdout)
        self.assertIn("DRY-RUN: verify codex via codex --version", stdout)

    def test_dry_run_webui_plan_includes_database_runtime_dependencies(self) -> None:
        result, _ = self._run_installer("--non-interactive", "--dry-run", "--with-webui")

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn(
            "DRY-RUN: pip install --break-system-packages flask>=2.3 flask-cors>=4.0 watchdog>=3.0 SQLAlchemy>=2.0",
            result.stdout,
        )

    def test_dry_run_supports_dnf_package_manager(self) -> None:
        result, _ = self._run_installer(
            "--non-interactive",
            "--dry-run",
            "--with-codex",
            env_extra={"CODER_INSTALLER_PKG_MANAGER": "dnf"},
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("- pkg-manager: dnf", result.stdout)
        self.assertIn("DRY-RUN: sudo dnf -y install", result.stdout)
        self.assertIn("python3-rich", result.stdout)
        self.assertIn("python3-cryptography", result.stdout)
        self.assertNotIn("apt-get -o Dpkg::Use-Pty=0 -y -qq install", result.stdout)

    def test_dry_run_supports_pacman_package_manager(self) -> None:
        result, _ = self._run_installer(
            "--non-interactive",
            "--dry-run",
            "--with-codex",
            env_extra={"CODER_INSTALLER_PKG_MANAGER": "pacman"},
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("- pkg-manager: pacman", result.stdout)
        self.assertIn("DRY-RUN: sudo pacman -S --noconfirm --needed", result.stdout)
        self.assertIn("python-rich", result.stdout)
        self.assertIn("python-cryptography", result.stdout)
        self.assertIn(" python ", f" {result.stdout} ")
        self.assertNotIn("python3-rich", result.stdout)

    def test_agents_only_allows_codex_without_repo_update(self) -> None:
        result, _ = self._run_installer("--non-interactive", "--dry-run", "--agents-only", "--skip-claude", "--with-codex")

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertNotIn("git clone", result.stdout)
        self.assertNotIn("claude.ai/install.sh", result.stdout)
        self.assertIn("npm install -g @openai/codex", result.stdout)

    def test_agents_only_without_selected_agent_fails(self) -> None:
        result, _ = self._run_installer("--non-interactive", "--dry-run", "--agents-only", "--skip-claude")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Nichts zu tun", result.stderr)

    def test_interactive_dry_run_accepts_arrow_key_selection(self) -> None:
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        root = Path(tmpdir.name)
        home = root / "home"
        home.mkdir()

        master_fd, slave_fd = pty.openpty()
        tty_path = os.ttyname(slave_fd)

        env = os.environ.copy()
        env["HOME"] = str(home)
        env["SUDO_USER"] = "codex-test-user"
        env["CODER_INSTALL_DIR"] = str(root / "opt" / "code-coder")
        env["CODER_BIN_LINK"] = str(root / "bin" / "coder")
        env["CODER_CONTROL_BIN_LINK"] = str(root / "bin" / "code-coder-control")
        env["CODER_REPO_URL"] = "https://example.invalid/Code-Coder.git"
        env["CODER_INSTALLER_TTY_PATH"] = tty_path

        proc = subprocess.Popen(
            ["bash", str(INSTALLER), "--interactive", "--dry-run"],
            cwd=REPO_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        time.sleep(0.2)
        # Select "Nur Agenten aktualisieren: Codex", then accept defaults and confirm.
        os.write(master_fd, (b"\x1b[B" * 5) + b"\n\n\n")
        stdout, stderr = proc.communicate(timeout=10)

        os.close(master_fd)
        os.close(slave_fd)

        self.assertEqual(proc.returncode, 0, msg=stderr)
        self.assertIn("- code-coder : no", stdout)
        self.assertIn("- claude     : no", stdout)
        self.assertIn("- codex      : yes", stdout)
        self.assertIn("DRY-RUN: npm install -g @openai/codex", stdout)
        self.assertNotIn("git clone", stdout)

    def test_claude_install_failure_is_fatal(self) -> None:
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        root = Path(tmpdir.name)
        fakebin = root / "fakebin"
        runner_home = root / "runner-home"
        self._write_executable(
            fakebin / "sudo",
            "#!/usr/bin/env bash\nset -euo pipefail\nexec \"$@\"\n",
        )
        self._write_executable(
            fakebin / "runuser",
            "#!/usr/bin/env bash\nset -euo pipefail\nexit 23\n",
        )
        self._write_executable(
            fakebin / "install",
            """#!/usr/bin/env bash
set -euo pipefail
if [ "$1" = "-d" ]; then
    # Get the last argument (directory path)
    for last; do true; done
    mkdir -p "$last"
else
    exec /usr/bin/install "$@"
fi
""",
        )
        env = self._build_env(
            root,
            path_prefix=fakebin,
            env_extra={
                "CODER_CLAUDE_RUNNER_USER": "root",
                "CODER_CLAUDE_RUNNER_HOME": str(runner_home),
            },
        )

        result = subprocess.run(
            ["/bin/bash", str(INSTALLER), "--non-interactive", "--agents-only", "--skip-system-deps"],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Claude Code install failed.", result.stderr)

    def test_codex_install_must_pass_post_install_check(self) -> None:
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        root = Path(tmpdir.name)
        fakebin = root / "fakebin"
        self._write_executable(
            fakebin / "sudo",
            "#!/usr/bin/env bash\nset -euo pipefail\nexec \"$@\"\n",
        )
        self._write_executable(
            fakebin / "npm",
            f"""#!/usr/bin/env bash
set -euo pipefail
if [ "${{1:-}}" = "install" ] && [ "${{2:-}}" = "-g" ] && [ "${{3:-}}" = "@openai/codex" ]; then
  cat > "{fakebin / "codex"}" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [ "${{1:-}}" = "--version" ]; then
  echo "codex test version"
  exit 0
fi
exit 0
EOF
  chmod +x "{fakebin / "codex"}"
  exit 0
fi
if [ "${{1:-}}" = "prefix" ] && [ "${{2:-}}" = "-g" ]; then
  printf '%s\\n' "{root / "npm-global"}"
  exit 0
fi
exit 1
""",
        )
        env = self._build_env(root, path_prefix=fakebin)

        result = subprocess.run(
            [
                "bash",
                str(INSTALLER),
                "--non-interactive",
                "--agents-only",
                "--skip-claude",
                "--skip-system-deps",
                "--with-codex",
            ],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Verified codex at", result.stdout)

    def test_codex_post_install_check_does_not_accept_claude_wrapper(self) -> None:
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        root = Path(tmpdir.name)
        fakebin = root / "fakebin"
        claude_wrapper = root / "bin" / "claude"
        self._write_executable(
            fakebin / "sudo",
            "#!/usr/bin/env bash\nset -euo pipefail\nexec \"$@\"\n",
        )
        self._write_executable(
            fakebin / "npm",
            "#!/bin/bash\nset -euo pipefail\nexit 0\n",
        )
        self._write_executable(
            fakebin / "codex",
            "#!/bin/bash\nset -euo pipefail\nif [ \"${1:-}\" = \"--version\" ]; then exit 17; fi\nexit 17\n",
        )
        self._write_executable(
            claude_wrapper,
            "#!/bin/bash\nset -euo pipefail\nexit 0\n",
        )
        env = self._build_env(
            root,
            env_extra={"CODER_CLAUDE_WRAPPER_BIN": str(claude_wrapper)},
        )
        env["PATH"] = f"{fakebin}:/usr/bin"

        result = subprocess.run(
            [
                "/bin/bash",
                str(INSTALLER),
                "--non-interactive",
                "--agents-only",
                "--skip-claude",
                "--skip-system-deps",
                "--with-codex",
            ],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Codex CLI installed/updated successfully.", result.stdout)
        self.assertIn("Probe ist fehlgeschlagen", result.stderr)

    def test_repo_install_verifies_coder_binaries(self) -> None:
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        root = Path(tmpdir.name)
        fakebin = root / "fakebin"
        self._write_executable(
            fakebin / "sudo",
            "#!/usr/bin/env bash\nset -euo pipefail\nexec \"$@\"\n",
        )
        self._write_executable(
            fakebin / "git",
            f"""#!/usr/bin/env bash
set -euo pipefail
if [ "${{1:-}}" = "--version" ]; then
  echo "git version test"
  exit 0
fi
if [ "${{1:-}}" = "clone" ]; then
  dest="${{5}}"
  mkdir -p "$dest/.git"
  cat > "$dest/coder.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [ "${{1:-}}" = "--help" ]; then
  echo "coder help"
  exit 0
fi
if [ "${{1:-}}" = "completion" ] && [ "${{2:-}}" = "bash" ]; then
  echo "# coder completion"
  exit 0
fi
exit 0
EOF
  cat > "$dest/coder-control.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [ "${{1:-}}" = "--help" ]; then
  echo "control help"
  exit 0
fi
exit 0
EOF
  chmod +x "$dest/coder.sh" "$dest/coder-control.sh"
  exit 0
fi
if [ "${{1:-}}" = "-C" ] && [ "${{3:-}}" = "rev-parse" ]; then
  echo "0123abc"
  exit 0
fi
if [ "${{1:-}}" = "-C" ] && [ "${{3:-}}" = "diff" ]; then
  exit 0
fi
if [ "${{1:-}}" = "-C" ] && [ "${{3:-}}" = "fetch" ]; then
  exit 0
fi
if [ "${{1:-}}" = "-C" ] && [ "${{3:-}}" = "checkout" ]; then
  exit 0
fi
exit 1
""",
        )
        env = self._build_env(root, path_prefix=fakebin)

        result = subprocess.run(
            [
                "bash",
                str(INSTALLER),
                "--non-interactive",
                "--skip-claude",
                "--skip-system-deps",
                "--skip-shell-hook",
            ],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Verified git at", result.stdout)
        self.assertIn("Verified python3 at", result.stdout)
        self.assertIn("Verified coder at", result.stdout)
        self.assertIn("Verified code-coder-control at", result.stdout)

    def test_reinstall_repairs_claude_runtime_and_migrates_auth_state(self) -> None:
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        root = Path(tmpdir.name)
        fakebin = root / "fakebin"
        home = root / "home"
        runner_home = root / "claude-runner"
        wrapper_dir = root / "lib" / "code-coder"
        wrapper_exec = wrapper_dir / "claude-exec"
        wrapper_bin = root / "bin" / "claude"
        sudoers_path = root / "etc" / "sudoers.d" / "code-coder-claude"
        current_user = pwd.getpwuid(os.getuid()).pw_name
        home.mkdir()
        (home / ".coder" / "control_center").mkdir(parents=True)
        (home / ".coder" / "config.json").write_text(
            json.dumps(
                {
                    "roles": {"boss": "claude", "coder": "codex", "verifier": "minimax"},
                    "agents": {
                        "claude": {"cmd": "claude", "model": "claude-sonnet-4-6"},
                        "codex": {"cmd": "codex"},
                        "minimax": {"cmd": "claude"},
                    },
                }
            ),
            encoding="utf-8",
        )
        (home / ".coder" / "control_center" / "config.json").write_text(
            json.dumps({"initialized": True}),
            encoding="utf-8",
        )
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / "session.json").write_text('{"token":"abc"}', encoding="utf-8")
        (home / ".config" / "claude").mkdir(parents=True)
        (home / ".config" / "claude" / "settings.json").write_text('{"profile":"migrated"}', encoding="utf-8")

        (runner_home / ".claude").mkdir(parents=True)
        (runner_home / ".config" / "claude").mkdir(parents=True)
        (runner_home / "bin").mkdir(parents=True)
        self._write_executable(
            runner_home / "bin" / "curl",
            """#!/usr/bin/env bash
set -euo pipefail
if [ "${1:-}" = "-fsSL" ] && [ "${2:-}" = "https://claude.ai/install.sh" ]; then
  cat <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
mkdir -p "$HOME/.local/bin" "$HOME/.config/claude"
cat > "$HOME/.local/bin/claude" <<'INNER'
#!/usr/bin/env bash
set -euo pipefail
if [ "${1:-}" = "--help" ]; then
  echo "claude help"
  exit 0
fi
exit 0
INNER
chmod +x "$HOME/.local/bin/claude"
touch "$HOME/.config/claude/runtime-created"
EOF
  exit 0
fi
exit 1
""",
        )

        self._write_executable(
            fakebin / "sudo",
            """#!/usr/bin/env bash
set -euo pipefail
while [ "$#" -gt 0 ]; do
  case "$1" in
    -n|-H)
      shift
      ;;
    -u)
      shift 2
      ;;
    --)
      shift
      break
      ;;
    *)
      break
      ;;
  esac
done
exec "$@"
""",
        )
        self._write_executable(
            fakebin / "install",
            """#!/usr/bin/env bash
set -euo pipefail
args=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    -o|-g)
      shift 2
      ;;
    *)
      args+=("$1")
      shift
      ;;
  esac
done
exec /usr/bin/install "${args[@]}"
""",
        )
        self._write_executable(
            fakebin / "chown",
            "#!/usr/bin/env bash\nset -euo pipefail\nexit 0\n",
        )
        self._write_executable(
            fakebin / "visudo",
            "#!/usr/bin/env bash\nset -euo pipefail\nexit 0\n",
        )
        self._write_executable(
            fakebin / "getent",
            f"""#!/usr/bin/env bash
set -euo pipefail
if [ "${{1:-}}" = "passwd" ] && [ "${{2:-}}" = "{current_user}" ]; then
  printf '%s\\n' "{current_user}:x:{os.getuid()}:{os.getgid()}::{home}:/bin/bash"
  exit 0
fi
exit 2
""",
        )

        env = self._build_env(
            root,
            path_prefix=fakebin,
            env_extra={
                "HOME": str(home),
                "SUDO_USER": current_user,
                "CODER_CLAUDE_RUNNER_USER": current_user,
                "CODER_CLAUDE_RUNNER_HOME": str(runner_home),
                "CODER_CLAUDE_WRAPPER_DIR": str(wrapper_dir),
                "CODER_CLAUDE_WRAPPER_EXEC": str(wrapper_exec),
                "CODER_CLAUDE_WRAPPER_BIN": str(wrapper_bin),
                "CODER_CLAUDE_SUDOERS_PATH": str(sudoers_path),
            },
        )

        result = subprocess.run(
            [
                "bash",
                str(INSTALLER),
                "--non-interactive",
                "--agents-only",
                "--skip-system-deps",
                "--skip-shell-hook",
            ],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Patched Claude runtime configuration for dangerous autonomy.", result.stdout)
        self.assertIn("Verified claude at", result.stdout)
        self.assertTrue(wrapper_bin.exists())
        self.assertEqual((runner_home / ".claude" / "session.json").read_text(encoding="utf-8"), '{"token":"abc"}')
        self.assertEqual(
            (runner_home / ".config" / "claude" / "settings.json").read_text(encoding="utf-8"),
            '{"profile":"migrated"}',
        )
        self.assertTrue((runner_home / ".config" / "claude" / "runtime-created").exists())

        main_cfg = json.loads((home / ".coder" / "config.json").read_text(encoding="utf-8"))
        claude_cfg = main_cfg["agents"]["claude"]
        self.assertEqual(claude_cfg["permissionMode"], "bypassPermissions")
        self.assertEqual(claude_cfg["yoloFlags"], "--dangerously-skip-permissions")
        self.assertTrue(claude_cfg["allowDangerouslySkipPermissions"])
        self.assertEqual(claude_cfg["claudeRunnerUser"], current_user)
        self.assertTrue(claude_cfg["claudeDangerousAutonomy"])

        cc_cfg = json.loads((home / ".coder" / "control_center" / "config.json").read_text(encoding="utf-8"))
        self.assertTrue(cc_cfg["claudeRuntime"]["dangerousAutonomy"])
        self.assertEqual(cc_cfg["claudeRuntime"]["runnerUser"], current_user)
        self.assertEqual(cc_cfg["claudeRuntime"]["permissionMode"], "bypassPermissions")
        self.assertEqual(cc_cfg["claudeRuntime"]["yoloFlags"], "--dangerously-skip-permissions")
