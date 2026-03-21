import os
import pty
import subprocess
import tempfile
import time
from pathlib import Path
from unittest import TestCase


REPO_ROOT = Path(__file__).resolve().parents[1]
INSTALLER = REPO_ROOT / "install-coder.sh"


class InstallerScriptTest(TestCase):
    def _run_installer(self, *args: str) -> tuple[subprocess.CompletedProcess[str], Path]:
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        root = Path(tmpdir.name)
        home = root / "home"
        home.mkdir()

        env = os.environ.copy()
        env["HOME"] = str(home)
        env["SUDO_USER"] = "codex-test-user"
        env["CODER_INSTALL_DIR"] = str(root / "opt" / "code-coder")
        env["CODER_BIN_LINK"] = str(root / "bin" / "coder")
        env["CODER_CONTROL_BIN_LINK"] = str(root / "bin" / "code-coder-control")
        env["CODER_REPO_URL"] = "https://example.invalid/Code-Coder.git"

        result = subprocess.run(
            ["bash", str(INSTALLER), *args],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        return result, root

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

        self.assertIn("DRY-RUN: apt-get -o Dpkg::Use-Pty=0 -y -qq install", stdout)
        self.assertIn(" git ", f" {stdout} ")
        self.assertIn(" python3 ", f" {stdout} ")
        self.assertIn(" curl ", f" {stdout} ")
        self.assertIn(" ca-certificates ", f" {stdout} ")
        self.assertIn(" nodejs ", f" {stdout} ")
        self.assertIn(" npm ", f" {stdout} ")
        self.assertIn("DRY-RUN: git clone --branch main https://example.invalid/Code-Coder.git", stdout)
        self.assertIn("DRY-RUN: curl -fsSL https://claude.ai/install.sh | bash", stdout)
        self.assertIn("DRY-RUN: npm install -g @openai/codex", stdout)
        self.assertIn("DRY-RUN: refresh bash completion via", stdout)
        self.assertLess(
            stdout.index("DRY-RUN: apt-get -o Dpkg::Use-Pty=0 -y -qq install"),
            stdout.index("DRY-RUN: git clone --branch main https://example.invalid/Code-Coder.git"),
        )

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
