import io
import subprocess
from unittest import TestCase
from unittest.mock import patch

from scripts.claude_mm_prompt import main


class ClaudeMmPromptScriptTest(TestCase):
    @patch("scripts.claude_mm_prompt.subprocess.run")
    def test_main_runs_host_wrapper_with_joined_prompt(self, run_mock) -> None:
        run_mock.return_value = subprocess.CompletedProcess(
            ["/usr/local/sbin/claude-minimax.sh", "-p", "hello world"],
            0,
            "OK\n",
            "",
        )

        stdout = io.StringIO()
        with patch("sys.stdout", stdout):
            rc = main(["hello", "world"])

        self.assertEqual(rc, 0)
        self.assertEqual(run_mock.call_args.args[0], ["/usr/local/sbin/claude-minimax.sh", "-p", "hello world"])
        self.assertEqual(stdout.getvalue(), "OK\n")

    @patch("scripts.claude_mm_prompt.subprocess.run")
    def test_main_reads_prompt_from_stdin(self, run_mock) -> None:
        run_mock.return_value = subprocess.CompletedProcess(["cmd"], 0, "done", "")

        with patch("sys.stdin", io.StringIO("stdin prompt")), \
            patch("sys.stdin.isatty", return_value=False):
            rc = main([])

        self.assertEqual(rc, 0)
        self.assertEqual(run_mock.call_args.args[0][-1], "stdin prompt")

    def test_main_requires_prompt_when_stdin_is_tty(self) -> None:
        stderr = io.StringIO()
        with patch("sys.stdin.isatty", return_value=True), \
            patch("sys.stderr", stderr):
            rc = main([])

        self.assertEqual(rc, 2)
        self.assertIn("No prompt provided.", stderr.getvalue())
