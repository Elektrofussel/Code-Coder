import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from coder import benchmark
from coder.release import STATE_VERSION


class BenchmarkTest(TestCase):
    @patch('coder.benchmark.load_cfg')
    def test_collect_config_snapshot_structure(self, load_cfg_mock) -> None:
        load_cfg_mock.return_value = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'fallbacks': {'coder': 'zai'},
            'agents': {
                'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6'},
                'codex': {'cmd': 'codex', 'model': ''},
                'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.1'},
            },
        }

        snapshot = benchmark.collect_config_snapshot('/tmp/demo-project')

        self.assertEqual(snapshot['workspace_root'], str(Path('/tmp/demo-project').resolve()))
        self.assertEqual(sorted(snapshot['roles'].keys()), ['boss', 'coder', 'verifier'])
        self.assertIn('agents', snapshot)
        self.assertIn('fallbacks', snapshot)
        self.assertIn('support_profile', snapshot)
        self.assertIn('timestamp', snapshot)

    def test_run_benchmark_quick_score(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_snapshot = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'claude': {}, 'codex': {}, 'minimax': {}},
                'support_profile': {'official': True},
                'workspace_root': str(root),
            }
            probes = [
                {'role': 'boss', 'agent': 'claude', 'cmd_found': True},
                {'role': 'coder', 'agent': 'codex', 'cmd_found': True},
                {'role': 'verifier', 'agent': 'minimax', 'cmd_found': True},
            ]
            state_path = root / 'state.json'
            state_path.write_text('{}', encoding='utf-8')
            cfg_path = root / 'config.json'
            cfg_path.write_text('{}', encoding='utf-8')

            with patch('coder.benchmark._state_path', return_value=state_path), patch('coder.benchmark.CFG', cfg_path):
                result = benchmark.run_benchmark(cfg_snapshot, probes, mode='quick')

        self.assertEqual(result['mode'], 'quick')
        self.assertEqual(result['score'], 100)
        self.assertEqual(result['max_score'], 100)
        self.assertEqual(len(result['checks']), 5)

    def test_run_benchmark_full_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            coder_dir = root / '.coder'
            coder_dir.mkdir()
            runs_dir = coder_dir / benchmark.RUNS_DIR_NAME
            runs_dir.mkdir()
            supervisor = coder_dir / benchmark.SUPERVISOR_STATE_NAME
            supervisor.write_text('{}', encoding='utf-8')
            warmup = coder_dir / benchmark.WARMUP_DIR_NAME
            warmup.mkdir()
            recovery = coder_dir / benchmark.RECOVERY_HISTORY_NAME
            recovery.write_text('{}', encoding='utf-8')
            state_path = root / 'state.json'
            state_path.write_text(json.dumps({'stateVersion': STATE_VERSION, 'projectRoot': str(root)}), encoding='utf-8')
            log_path = root / 'runs.log'
            log_path.write_text('', encoding='utf-8')
            cfg_path = root / 'config.json'
            cfg_path.write_text('{}', encoding='utf-8')

            cfg_snapshot = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'claude': {}, 'codex': {}, 'minimax': {}},
                'support_profile': {'official': True},
                'workspace_root': str(root),
            }
            probes = [
                {'role': 'boss', 'agent': 'claude', 'cmd_found': True},
                {'role': 'coder', 'agent': 'codex', 'cmd_found': True},
                {'role': 'verifier', 'agent': 'minimax', 'cmd_found': True},
            ]

            with patch('coder.benchmark._state_path', return_value=state_path), \
                patch('coder.benchmark.LOG', log_path), \
                patch('coder.benchmark.CFG', cfg_path):
                quick = benchmark.run_benchmark(cfg_snapshot, probes, mode='quick')
                full = benchmark.run_benchmark(cfg_snapshot, probes, mode='full')

        self.assertGreater(len(full['checks']), len(quick['checks']))
        self.assertGreaterEqual(len(full['checks']) - len(quick['checks']), 3)
        self.assertGreater(full['max_score'], quick['max_score'])

    def test_save_result_creates_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp) / 'benchmarks'
            result = {
                'mode': 'quick',
                'timestamp': '2026-03-12T10:00:00',
                'score': 80,
                'max_score': 100,
                'duration_ms': 12.5,
                'config': {'workspace_root': '/tmp/demo', 'roles': {}, 'support_profile': {}},
                'checks': [],
                'probes': [],
            }

            output = benchmark.save_result(result, output_dir)

            self.assertTrue(output.exists())
            self.assertTrue(output.with_suffix('.md').exists())
            self.assertTrue((output_dir / 'latest.json').exists())

    def test_render_markdown_contains_sections(self) -> None:
        rendered = benchmark.render_markdown(
            {
                'timestamp': '2026-03-12T10:00:00',
                'mode': 'quick',
                'score': 80,
                'max_score': 100,
                'duration_ms': 15.0,
                'config': {
                    'workspace_root': '/tmp/demo',
                    'app_version': '1.0.0',
                    'config_version': 2,
                    'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                    'support_profile': {'label': 'Stable Path', 'status': 'stable'},
                },
                'checks': [{'name': 'config_valid', 'ok': True}],
                'probes': [{'role': 'coder', 'agent': 'codex', 'cmd_found': True, 'response_time_ms': 5.2, 'error': None}],
            }
        )

        self.assertIn('Timestamp', rendered)
        self.assertIn('Score', rendered)
        self.assertIn('## Checks', rendered)
        self.assertIn('## Agent Probes', rendered)

    def test_benchmark_status_for_doctor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bench_dir = base / 'benchmarks'
            bench_dir.mkdir()
            (bench_dir / 'latest.json').write_text(
                json.dumps({'score': 72, 'max_score': 100, 'timestamp': '2026-03-12T10:00:00'}),
                encoding='utf-8',
            )

            with patch('coder.benchmark.BASE', base):
                status = benchmark.benchmark_status_for_doctor()

        self.assertEqual(status['status'], 'warn')
        self.assertEqual(status['last_score'], 72)
        self.assertEqual(status['last_timestamp'], '2026-03-12T10:00:00')
        self.assertIn('summary_line', status)

    @patch('coder.benchmark.save_result', return_value=Path('/tmp/benchmark.json'))
    @patch('coder.benchmark._print_pretty')
    @patch('coder.benchmark.run_benchmark')
    @patch('coder.benchmark.probe_agents')
    @patch('coder.benchmark.collect_config_snapshot')
    def test_main_returns_exit_code(
        self,
        collect_config_snapshot_mock,
        probe_agents_mock,
        run_benchmark_mock,
        print_pretty_mock,
        save_result_mock,
    ) -> None:
        collect_config_snapshot_mock.return_value = {'workspace_root': '/tmp/demo'}
        probe_agents_mock.return_value = []
        run_benchmark_mock.return_value = {
            'mode': 'quick',
            'score': 60,
            'max_score': 100,
            'checks': [],
            'probes': [],
            'config': {'workspace_root': '/tmp/demo'},
            'timestamp': '2026-03-12T10:00:00',
        }

        rc = benchmark.main(SimpleNamespace(full=False, quick=True, json=False, project='/tmp/demo', no_probe=False))

        self.assertEqual(rc, 0)
        collect_config_snapshot_mock.assert_called_once_with(project_root='/tmp/demo')
        probe_agents_mock.assert_called_once()
        run_benchmark_mock.assert_called_once_with({'workspace_root': '/tmp/demo'}, [], mode='quick')
        print_pretty_mock.assert_called_once()
