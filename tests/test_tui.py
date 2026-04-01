import unittest
import subprocess
import tempfile
import io
from pathlib import Path
from unittest.mock import patch

from rich.console import Console

from coder.tui import (
    _activate_live_match,
    _agent_led_state,
    _agent_table,
    _build_auth_url,
    _find_live_matches,
    _git_pull_action,
    _highlight_text,
    _live_actor_lines,
    _meta_table,
    _humanize_coder,
    _humanize_protocol,
    _humanize_verifier,
    _mask_token,
    _parse_boss_chat_history_line,
    _parse_code_run_args,
    _parse_palette_command,
    _pipeline_snapshot,
    _prompt_secret,
    _read_key,
    _request_pause_run,
    _run_bg,
    _save_git_cfg,
    _start_auto_recover,
    _start_code_run,
    _start_restart_loop,
    _start_resume_run,
    _start_retry_actor,
    _watchdog_snapshot,
    _windowed_tail,
    build_layout,
)


class TuiHelpersTest(unittest.TestCase):
    def test_prompt_secret_reads_masked_tty_input_without_getpass(self) -> None:
        class FakeStdin:
            def __init__(self, chars: list[str]) -> None:
                self._chars = iter(chars)

            def isatty(self) -> bool:
                return True

            def fileno(self) -> int:
                return 0

            def read(self, _count: int = 1) -> str:
                return next(self._chars, '')

        class FakeStdout(io.StringIO):
            def isatty(self) -> bool:
                return True

        fake_in = FakeStdin(['s', 'e', 'c', 'r', 'e', 't', '\n'])
        fake_out = FakeStdout()

        with patch('coder.tui.sys.stdin', fake_in), \
            patch('coder.tui.sys.stdout', fake_out), \
            patch('coder.tui.termios.tcgetattr', return_value=('old',)), \
            patch('coder.tui.termios.tcsetattr') as tcset_mock, \
            patch('coder.tui.tty.setraw') as setraw_mock:
            value = _prompt_secret('Token')

        self.assertEqual(value, 'secret')
        self.assertIn('Token: ******', fake_out.getvalue())
        setraw_mock.assert_called_once_with(0)
        tcset_mock.assert_called_once()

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
        self.assertTrue(kwargs['start_new_session'])

    def test_parse_palette_command_supports_aliases_and_args(self) -> None:
        self.assertEqual(_parse_palette_command('run 2'), ('code', '2'))
        self.assertEqual(_parse_palette_command('setup'), ('setup', ''))
        self.assertEqual(_parse_palette_command('focus verifier'), ('focus', 'verifier'))
        self.assertEqual(_parse_palette_command('restart 2'), ('restart-loop', '2'))

    def test_parse_code_run_args_understands_warmup_modes(self) -> None:
        self.assertEqual(_parse_code_run_args('2'), (2, 'off', False, 0, '', False))
        self.assertEqual(_parse_code_run_args('warmup 3'), (3, 'warmup', False, 0, '', False))
        self.assertEqual(_parse_code_run_args('warmup-refresh 1'), (1, 'refresh', False, 0, '', False))
        self.assertEqual(_parse_code_run_args('refresh 4'), (4, 'refresh', False, 0, '', False))

    def test_parse_code_run_args_understands_parallel_options(self) -> None:
        self.assertEqual(
            _parse_code_run_args('2 parallel max-parallel=3 workers=codex,zai'),
            (2, 'off', True, 3, 'codex,zai', False),
        )

    def test_parse_boss_chat_history_line_supports_timestamp_prefix(self) -> None:
        self.assertEqual(
            _parse_boss_chat_history_line('[2026-04-01 12:00:00] Boss: Hallo Welt'),
            ('Boss', 'Hallo Welt'),
        )
        self.assertEqual(_parse_boss_chat_history_line('User: Cursor-Test'), ('User', 'Cursor-Test'))

    def test_parse_code_run_args_understands_dry_run(self) -> None:
        self.assertEqual(_parse_code_run_args('2 dry-run'), (2, 'off', False, 0, '', True))
        self.assertEqual(_parse_code_run_args('2 parallel dryrun'), (2, 'off', True, 0, '', True))

    @patch('coder.tui._run_bg', return_value=('started', None))
    def test_start_code_run_uses_no_live_command(self, run_bg_mock) -> None:
        msg, rc = _start_code_run(2)

        self.assertEqual((msg, rc), ('started', None))
        cmd = run_bg_mock.call_args.args[0]
        self.assertEqual(cmd, ['python3', '-m', 'coder.orchestrator', 'code', '--no-live', '--max-loops', '2'])

    @patch('coder.tui._run_bg', return_value=('started', None))
    def test_start_code_run_supports_warmup_modes(self, run_bg_mock) -> None:
        _start_code_run(1, warmup_mode='warmup')
        warmup_cmd = run_bg_mock.call_args.args[0]
        self.assertIn('--warmup', warmup_cmd)

        _start_code_run(1, warmup_mode='refresh')
        refresh_cmd = run_bg_mock.call_args.args[0]
        self.assertIn('--warmup-refresh', refresh_cmd)

    @patch('coder.tui._run_bg', return_value=('started', None))
    def test_start_code_run_supports_parallel_flags(self, run_bg_mock) -> None:
        _start_code_run(2, parallel_enabled=True, max_parallel=3, workers='codex,zai')
        cmd = run_bg_mock.call_args.args[0]
        self.assertIn('--parallel', cmd)
        self.assertEqual(cmd[-4:], ['--max-parallel', '3', '--workers', 'codex,zai'])

    @patch('coder.tui._run_bg', return_value=('started', None))
    def test_start_resume_run_builds_resume_command(self, run_bg_mock) -> None:
        _start_resume_run(2)
        cmd = run_bg_mock.call_args.args[0]
        self.assertEqual(cmd, ['python3', '-m', 'coder.orchestrator', 'resume', '--no-live', '--max-loops', '2'])

    @patch('coder.tui._run_capture', return_value=(0, 'Pause angefordert'))
    def test_request_pause_run_builds_pause_command(self, run_capture_mock) -> None:
        msg, rc = _request_pause_run('Bitte warten')

        self.assertEqual((msg, rc), ('Pause angefordert', 0))
        cmd = run_capture_mock.call_args.args[0]
        self.assertEqual(cmd, ['python3', '-m', 'coder.orchestrator', 'pause', '--reason', 'Bitte warten'])

    @patch('coder.tui._run_bg', return_value=('started', None))
    def test_start_auto_recover_builds_recover_command(self, run_bg_mock) -> None:
        _start_auto_recover(2)
        cmd = run_bg_mock.call_args.args[0]
        self.assertEqual(cmd, ['python3', '-m', 'coder.orchestrator', 'recover', '--no-live', '--max-loops', '2'])

    @patch('coder.tui._run_bg', return_value=('started', None))
    def test_start_retry_actor_builds_retry_command(self, run_bg_mock) -> None:
        _start_retry_actor('verifier', loop=3, max_loops=1)
        cmd = run_bg_mock.call_args.args[0]
        self.assertEqual(cmd, ['python3', '-m', 'coder.orchestrator', 'retry', 'verifier', '--no-live', '--max-loops', '1', '--loop', '3'])

    @patch('coder.tui._run_bg', return_value=('started', None))
    def test_start_restart_loop_builds_restart_command(self, run_bg_mock) -> None:
        _start_restart_loop(loop=4, max_loops=1)
        cmd = run_bg_mock.call_args.args[0]
        self.assertEqual(cmd, ['python3', '-m', 'coder.orchestrator', 'restart-loop', '--no-live', '--max-loops', '1', '--loop', '4'])

    def test_build_auth_url_injects_oauth2_token(self) -> None:
        url = _build_auth_url('https://git.example.com/user/repo.git', 'secret-token')
        self.assertEqual(url, 'https://oauth2:secret-token@git.example.com/user/repo.git')

    def test_mask_token_hides_secret(self) -> None:
        self.assertEqual(_mask_token('token=secret-token', 'secret-token'), 'token=***')

    def test_live_actor_lines_show_missing_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lines = _live_actor_lines(root, 'boss', 5)

        self.assertIn('Kein Live-Log fuer boss vorhanden.', lines[0])

    def test_windowed_tail_supports_scrolling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'live.log'
            path.write_text('\n'.join(f'line {idx}' for idx in range(1, 11)), encoding='utf-8')

            latest = _windowed_tail(path, 4, 0)
            older = _windowed_tail(path, 4, 3)

        self.assertIn('line 10', '\n'.join(latest))
        self.assertIn('line 7', '\n'.join(latest))
        self.assertIn('line 7', '\n'.join(older))
        self.assertIn('line 4', '\n'.join(older))
        self.assertIn('neuere Zeilen danach', older[-1])

    def test_find_live_matches_and_activate_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            coder_dir = root / '.coder'
            coder_dir.mkdir()
            (coder_dir / 'boss_live.log').write_text('alpha\nboss needle\nomega\n', encoding='utf-8')
            (coder_dir / 'coder_live.log').write_text('coder needle\n', encoding='utf-8')
            (coder_dir / 'verifier_live.log').write_text('clean\n', encoding='utf-8')

            hits = _find_live_matches(root, 'all', 'needle')
            focus, scroll, hit_idx, total = _activate_live_match(root, 5, 'all', 'needle', 1)

        self.assertEqual(hits, [('boss', 1), ('coder', 0)])
        self.assertEqual((focus, hit_idx, total), (2, 1, 2))
        self.assertEqual(scroll, 0)

    def test_highlight_text_marks_matches(self) -> None:
        rendered = _highlight_text(['first needle', 'second'], 'needle')

        self.assertIn('needle', rendered.plain)
        self.assertGreater(len(rendered.spans), 0)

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

    @patch('coder.tui.load_cfg', return_value={})
    def test_meta_table_shows_support_path(self, load_cfg_mock) -> None:
        table = _meta_table(
            {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'fallbacks': {'coder': 'zai'},
            },
            Path('/tmp/project'),
            {'status': 'idle'},
        )
        rendered = ''.join(str(cell) for column in table.columns for cell in column.cells)
        self.assertIn('Support', rendered)
        self.assertIn('Stable Path (stable)', rendered)

    def test_agent_led_state_marks_active_waiting_and_unused(self) -> None:
        cfg = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'agents': {
                'claude': {'available': True, 'oauthReady': True},
                'codex': {'available': True, 'oauthReady': True},
                'minimax': {'available': True, 'oauthReady': True},
                'zai': {'available': True, 'oauthReady': True},
            },
            'fallbacks': {},
        }
        watchdog = {
            'active': ['claude'],
            'starting': [],
            'slow': [],
            'stuck': [],
            'recovering': [],
            'degraded': [],
            'pause': {'requested': False},
        }

        self.assertEqual(_agent_led_state('claude', cfg, watchdog, {'status': 'running'})[1:], ('green', 'arbeitet'))
        self.assertEqual(_agent_led_state('codex', cfg, watchdog, {'status': 'running'})[1:], ('yellow', 'bereit/wartet'))
        self.assertEqual(_agent_led_state('zai', cfg, watchdog, {'status': 'running'})[1:], ('red', 'nicht benutzt'))

    def test_agent_table_renders_led_and_status_columns(self) -> None:
        cfg = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'agents': {
                'claude': {'cmd': 'claude', 'available': True, 'oauthReady': True},
                'codex': {'cmd': 'codex', 'available': True, 'oauthReady': True},
                'minimax': {'cmd': 'claude', 'available': True, 'oauthReady': True},
            },
            'fallbacks': {},
        }
        table = _agent_table(
            cfg,
            {'active': ['claude'], 'starting': [], 'slow': [], 'stuck': [], 'recovering': [], 'degraded': [], 'pause': {'requested': False}},
            {'status': 'running'},
        )
        rendered = ''.join(str(cell) for column in table.columns for cell in column.cells)
        self.assertIn('arbeitet', rendered)
        self.assertIn('bereit/wartet', rendered)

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

    def test_humanize_protocol_reads_rotated_protocol_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'Projekt-Plan.md').write_text(
                '\n## [2026-03-10T12:00:00] system | init\nStart\n',
                encoding='utf-8',
            )
            (root / 'Projekt-Plan-2.md').write_text(
                '\n## [2026-03-10T12:05:00] boss | loop-1-review\n{"summary":"Segment 2"}\n',
                encoding='utf-8',
            )

            protocol_lines = _humanize_protocol(root)

        self.assertIn('Segment 2', ' '.join(protocol_lines))

    def test_watchdog_snapshot_exposes_last_recovery_decision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch('coder.tui.load_cfg', return_value={}):
                with patch(
                    'coder.orchestrator.supervisor_snapshot',
                    return_value={
                        'activeActors': [],
                        'startingActors': [],
                        'slowActors': ['claude'],
                        'stuckActors': [],
                        'recoveringActors': ['minimax'],
                        'degradedActors': [],
                        'actors': {},
                        'watchdog': {'lastRecovery': 'retry'},
                        'recovery': {'lastDecision': {'actor': 'minimax', 'action': 'retry_compact', 'outcome': 'recovering'}},
                        'pause': {'requested': True, 'reason': 'Bitte warten'},
                    },
                ):
                    snap = _watchdog_snapshot(root)

        self.assertEqual(snap['recovering'], ['minimax'])
        self.assertEqual(snap['slow'], ['claude'])
        self.assertTrue(snap['pause']['requested'])
        self.assertEqual(snap['lastDecision']['action'], 'retry_compact')

    @patch('coder.tui._yes', return_value=False)
    @patch('coder.tui._git_status_snapshot', return_value={'dirty': True, 'inside': True, 'branch': 'main', 'remote': 'origin', 'changes': [' M README.md']})
    @patch('coder.tui._is_git_repo', return_value=True)
    @patch('coder.tui.load_cfg', return_value={'git': {'repoUrl': 'https://git.example.com/repo.git', 'branch': 'main', 'remoteName': 'origin'}})
    def test_git_pull_action_aborts_on_dirty_tree(self, load_cfg_mock, is_git_repo_mock, status_mock, yes_mock) -> None:
        msg, rc = _git_pull_action(Path('/tmp/demo'))

        self.assertEqual((msg, rc), ('git pull abgebrochen (dirty tree)', 1))
        yes_mock.assert_called_once()

    @patch('coder.tui._viewport', return_value=(180, 48))
    @patch('coder.tui._runtime_state', return_value={'status': 'running'})
    def test_build_layout_live_page_renders_live_monitors(self, runtime_state_mock, viewport_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            coder_dir = root / '.coder'
            coder_dir.mkdir()
            (coder_dir / 'boss_live.log').write_text('boss line 1\nboss line 2\n', encoding='utf-8')
            (coder_dir / 'coder_live.log').write_text('coder line 1\n', encoding='utf-8')
            (coder_dir / 'verifier_live.log').write_text('verifier line 1\n', encoding='utf-8')

            cfg = {
                'lastProjectRoot': str(root),
                'workspace': str(root),
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'claude': {}, 'codex': {}, 'minimax': {}},
            }

            with patch('coder.tui.load_cfg', return_value=cfg):
                layout = build_layout(page='live', live_focus=0, tail=10)

            console = Console(record=True, width=160, file=io.StringIO())
            console.print(layout)
            rendered = console.export_text()

        self.assertIn('Live Monitor', rendered)
        self.assertIn('Boss Live', rendered)
        self.assertIn('Coder Live', rendered)
        self.assertIn('Verifier Live', rendered)

    @patch('coder.tui._artifact_lines', return_value=['boss_dispatch_1.json | 12:00:00'])
    @patch('coder.tui._git_diff_lines', return_value=['README.md | 3 ++'])
    @patch('coder.tui._changed_file_lines', return_value=['README.md'])
    @patch('coder.tui._viewport', return_value=(180, 48))
    @patch('coder.tui._runtime_state', return_value={'status': 'running'})
    def test_build_layout_review_page_renders_review_panels(
        self,
        runtime_state_mock,
        viewport_mock,
        changed_mock,
        diff_mock,
        artifact_mock,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = {
                'lastProjectRoot': str(root),
                'workspace': str(root),
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'claude': {}, 'codex': {}, 'minimax': {}},
            }

            with patch('coder.tui.load_cfg', return_value=cfg):
                layout = build_layout(page='review', focus=0, tail=10)

            console = Console(record=True, width=160, file=io.StringIO())
            console.print(layout)
            rendered = console.export_text()

        self.assertIn('Review / Diff', rendered)
        self.assertIn('Changed Files', rendered)
        self.assertIn('Diff / History', rendered)
        self.assertIn('Artifacts', rendered)

    @patch('coder.tui._artifact_lines', return_value=['boss_dispatch_1.json | 12:00:00'])
    @patch('coder.tui._git_diff_lines', return_value=['README.md | 3 ++'])
    @patch('coder.tui._changed_file_lines', return_value=['README.md'])
    @patch('coder.tui._viewport', return_value=(96, 30))
    @patch('coder.tui._runtime_state', return_value={'status': 'running'})
    def test_build_layout_compact_mode_renders_combined_snapshot(
        self,
        runtime_state_mock,
        viewport_mock,
        changed_mock,
        diff_mock,
        artifact_mock,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            coder_dir = root / '.coder'
            coder_dir.mkdir()
            (coder_dir / 'boss_live.log').write_text('boss line\n', encoding='utf-8')
            (coder_dir / 'coder_live.log').write_text('coder line\n', encoding='utf-8')
            (coder_dir / 'verifier_live.log').write_text('verifier line\n', encoding='utf-8')

            cfg = {
                'lastProjectRoot': str(root),
                'workspace': str(root),
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'claude': {}, 'codex': {}, 'minimax': {}},
            }

            with patch('coder.tui.load_cfg', return_value=cfg):
                layout = build_layout(page='review', focus=0, tail=10)

            console = Console(record=True, width=96, file=io.StringIO())
            console.print(layout)
            rendered = console.export_text()

        self.assertIn('Compact Overview', rendered)
        self.assertIn('Review Snapshot', rendered)
        self.assertIn('Changed Files', rendered)
        self.assertNotIn('Control Plane', rendered)


class ParallelTuiTest(unittest.TestCase):
    def test_meta_table_shows_worker_summary_when_parallel_enabled(self) -> None:
        import tempfile, io
        from rich.console import Console

        cfg = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'agents': {'claude': {}, 'codex': {}, 'minimax': {}},
        }
        parallel_snapshot = {
            'enabled': True,
            'maxWorkers': 2,
            'workers': [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'running'},
                {'id': 'coder-2', 'agent': 'zai', 'status': 'idle'},
            ],
            'taskQueue': [{'id': 'task-1', 'stage': 'running'}],
            'verifierQueue': [{'id': 'vtask-1'}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch('coder.tui.load_cfg', return_value=cfg):
                with patch('coder.tui._meta_table.__module__', create=True):
                    from coder.orchestrator import runtime_support_profile
                    with patch('coder.orchestrator.runtime_support_profile', return_value={'label': 'Stable', 'status': 'ok'}):
                        with patch('coder.orchestrator.parallel_runtime_snapshot', return_value=parallel_snapshot):
                            t = _meta_table(cfg, root, {'status': 'running'})
            console = Console(record=True, width=120, file=io.StringIO())
            console.print(t)
            rendered = console.export_text()
        self.assertIn('Parallel', rendered)
        self.assertIn('2 Worker', rendered)

    def test_project_status_panel_shows_per_worker_status(self) -> None:
        import tempfile, io
        from rich.console import Console
        from coder.tui import _project_status_panel

        cfg = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'agents': {'claude': {}, 'codex': {}, 'minimax': {}},
        }
        parallel_snapshot = {
            'enabled': True,
            'maxWorkers': 2,
            'workers': [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'running', 'taskId': 'task-1'},
                {'id': 'coder-2', 'agent': 'zai', 'status': 'blocked', 'taskId': 'task-2'},
            ],
            'taskQueue': [{'id': 'task-1'}, {'id': 'task-2'}],
            'verifierQueue': [{'id': 'vtask-1'}, {'id': 'vtask-2'}, {'id': 'vtask-3'}],
        }
        state = {'status': 'running'}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch('coder.tui.load_cfg', return_value=cfg):
                with patch('coder.orchestrator.runtime_support_profile', return_value={'label': 'Stable', 'status': 'ok'}):
                    with patch('coder.orchestrator.parallel_runtime_snapshot', return_value=parallel_snapshot):
                        with patch('coder.orchestrator.supervisor_snapshot', return_value={
                            'activeActors': [], 'startingActors': [], 'slowActors': [], 'stuckActors': [],
                            'recoveringActors': [], 'degradedActors': [], 'actors': {}, 'watchdog': {},
                            'recovery': {}, 'pause': {'requested': False},
                        }):
                            panel = _project_status_panel(root, cfg, state)
            console = Console(record=True, width=120, file=io.StringIO())
            console.print(panel)
            rendered = console.export_text()
        self.assertIn('coder-1', rendered)
        self.assertIn('coder-2', rendered)
        # verifier queue >= 2: should show backlog
        self.assertIn('Verifier-Queue', rendered)


if __name__ == '__main__':
    unittest.main()
