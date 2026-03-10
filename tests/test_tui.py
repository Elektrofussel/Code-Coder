import unittest
import subprocess
from unittest.mock import patch

from coder.tui import _parse_palette_command, _read_key, _run_bg, _start_code_run


class TuiHelpersTest(unittest.TestCase):
    @patch('coder.tui.os.read', side_effect=BlockingIOError(11, 'try again'))
    def test_read_key_handles_blockingioerror(self, read_mock) -> None:
        self.assertEqual(_read_key(0), '')

    @patch('coder.tui.subprocess.Popen')
    def test_run_bg_detaches_stdin(self, popen_mock) -> None:
        popen_mock.return_value = type('P', (), {'pid': 1234})()

        msg, rc = _run_bg(['python3', '-m', 'coder.orchestrator', 'boss', '--no-attach'])

        self.assertIsNone(rc)
        self.assertIn('started pid=1234', msg)
        kwargs = popen_mock.call_args.kwargs
        self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)

    def test_parse_palette_command_supports_aliases_and_args(self) -> None:
        self.assertEqual(_parse_palette_command('run 2'), ('code', '2'))
        self.assertEqual(_parse_palette_command('setup'), ('setup', ''))
        self.assertEqual(_parse_palette_command('focus verifier'), ('focus', 'verifier'))

    @patch('coder.tui._run_bg', return_value=('started', None))
    def test_start_code_run_uses_no_live_command(self, run_bg_mock) -> None:
        msg, rc = _start_code_run(2)

        self.assertEqual((msg, rc), ('started', None))
        cmd = run_bg_mock.call_args.args[0]
        self.assertEqual(cmd, ['python3', '-m', 'coder.orchestrator', 'code', '--no-live', '--max-loops', '2'])


if __name__ == '__main__':
    unittest.main()
