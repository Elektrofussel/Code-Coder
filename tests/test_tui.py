import unittest
import subprocess
from unittest.mock import patch

from coder.tui import _read_key, _run_bg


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


if __name__ == '__main__':
    unittest.main()
