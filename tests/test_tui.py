import unittest
from unittest.mock import patch

from coder.tui import _read_key


class TuiHelpersTest(unittest.TestCase):
    @patch('coder.tui.os.read', side_effect=BlockingIOError(11, 'try again'))
    def test_read_key_handles_blockingioerror(self, read_mock) -> None:
        self.assertEqual(_read_key(0), '')


if __name__ == '__main__':
    unittest.main()
