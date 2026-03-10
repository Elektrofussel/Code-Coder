import unittest
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from coder.tui import (
    _build_auth_url,
    _humanize_coder,
    _humanize_protocol,
    _humanize_verifier,
    _mask_token,
    _parse_palette_command,
    _pipeline_snapshot,
    _read_key,
    _run_bg,
    _save_git_cfg,
    _start_code_run,
)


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

    def test_build_auth_url_injects_oauth2_token(self) -> None:
        url = _build_auth_url('https://git.example.com/user/repo.git', 'secret-token')
        self.assertEqual(url, 'https://oauth2:secret-token@git.example.com/user/repo.git')

    def test_mask_token_hides_secret(self) -> None:
        self.assertEqual(_mask_token('token=secret-token', 'secret-token'), 'token=***')

    @patch('coder.tui.save_cfg')
    @patch('coder.tui.load_cfg', return_value={})
    def test_save_git_cfg_persists_repo_settings(self, load_cfg_mock, save_cfg_mock) -> None:
        _save_git_cfg('https://git.example.com/user/repo.git', 'main', 'origin')

        load_cfg_mock.assert_called_once()
        save_cfg_mock.assert_called_once_with(
            {
                'git': {
                    'repoUrl': 'https://git.example.com/user/repo.git',
                    'branch': 'main',
                    'remoteName': 'origin',
                }
            }
        )

    def test_pipeline_snapshot_detects_done_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            coder_dir = root / '.coder'
            coder_dir.mkdir()
            (coder_dir / 'boss_review_2.json').write_text('{"status":"done","summary":"fertig"}', encoding='utf-8')
            (coder_dir / 'loop_state.json').write_text('{"last_loop":2,"pending_items":[]}', encoding='utf-8')
            snap = _pipeline_snapshot(
                root,
                {'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}},
                {'status': 'idle'},
            )

        self.assertEqual(snap['state'], 'done')
        self.assertIn('abgeschlossen', snap['activity'])

    def test_human_views_summarize_latest_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            coder_dir = root / '.coder'
            coder_dir.mkdir()
            (coder_dir / 'coder_loop_1.json').write_text(
                '{"status":"implemented","summary":"README erstellt","changes":["README.md: hinzugefuegt"]}',
                encoding='utf-8',
            )
            (coder_dir / 'verifier_loop_1.json').write_text(
                '{"status":"accepted","summary":"passt","must_fix":[],"findings":[],"risk_level":"low"}',
                encoding='utf-8',
            )
            (root / 'Projekt-Plan.md').write_text(
                '\n## [2026-03-10T12:00:00] boss | loop-1-review\n{"summary":"Loop ok"}\n',
                encoding='utf-8',
            )

            coder_lines = _humanize_coder(root)
            verifier_lines = _humanize_verifier(root)
            protocol_lines = _humanize_protocol(root)

        self.assertIn('README erstellt', ' '.join(coder_lines))
        self.assertIn('accepted', ' '.join(verifier_lines))
        self.assertIn('Loop ok', ' '.join(protocol_lines))


if __name__ == '__main__':
    unittest.main()
