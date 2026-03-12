import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from coder.parallel import (
    apply_parallel_changes,
    collect_workspace_changes,
    detect_parallel_conflicts,
    ensure_worker_workspace,
    normalize_dispatch_tasks,
    normalize_parallel_config,
    parse_worker_spec,
    resolve_worker_pool,
    run_parallel_tasks,
    write_parallel_json,
)
from coder.orchestrator import (
    parallel_runtime_settings,
    parallel_runtime_snapshot,
    _parallel_task_dispatch,
    _parallel_state_payload,
    run_parallel_coder_loop,
    run_parallel_verifier_queue,
)


class ParallelHelpersTest(unittest.TestCase):
    def test_parse_worker_spec_supports_count_prefix(self) -> None:
        self.assertEqual(parse_worker_spec('3xcodex,2xzai'), ['codex', 'codex', 'codex', 'zai', 'zai'])

    def test_parse_worker_spec_handles_empty_and_whitespace(self) -> None:
        self.assertEqual(parse_worker_spec(''), [])
        self.assertEqual(parse_worker_spec('  ,  , '), [])
        self.assertEqual(parse_worker_spec(None), [])

    def test_parse_worker_spec_single_agents(self) -> None:
        self.assertEqual(parse_worker_spec('codex'), ['codex'])
        self.assertEqual(parse_worker_spec('codex,zai'), ['codex', 'zai'])

    def test_parse_worker_spec_caps_count_at_five(self) -> None:
        result = parse_worker_spec('10xcodex')
        self.assertEqual(len(result), 5)

    def test_normalize_parallel_config_adds_defaults(self) -> None:
        cfg = normalize_parallel_config({})
        self.assertIn('parallel', cfg)
        self.assertFalse(cfg['parallel']['enabled'])
        self.assertEqual(cfg['parallel']['maxWorkers'], 1)

    def test_normalize_parallel_config_preserves_existing(self) -> None:
        cfg = normalize_parallel_config({
            'parallel': {
                'enabled': True,
                'maxWorkers': 3,
                'workers': [{'agent': 'codex', 'count': 2}],
                'verifierBacklogThreshold': 5,
            }
        })
        self.assertTrue(cfg['parallel']['enabled'])
        self.assertEqual(cfg['parallel']['maxWorkers'], 3)
        self.assertEqual(cfg['parallel']['verifierBacklogThreshold'], 5)

    def test_resolve_worker_pool_uses_override_and_enables_multi_worker(self) -> None:
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': True, 'maxWorkers': 4, 'workers': []},
        }
        pool = resolve_worker_pool(cfg, override_workers='codex,zai,codex', override_max=3)
        self.assertTrue(pool['enabled'])
        self.assertEqual([item['agent'] for item in pool['workers']], ['codex', 'zai', 'codex'])

    def test_resolve_worker_pool_single_worker_disables_parallel(self) -> None:
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': True, 'maxWorkers': 1, 'workers': []},
        }
        pool = resolve_worker_pool(cfg, override_workers='codex')
        self.assertFalse(pool['enabled'])
        self.assertEqual(len(pool['workers']), 1)

    def test_resolve_worker_pool_falls_back_to_role_coder(self) -> None:
        cfg = {
            'roles': {'coder': 'zai'},
            'parallel': {'enabled': True, 'maxWorkers': 1, 'workers': []},
        }
        pool = resolve_worker_pool(cfg)
        self.assertEqual(pool['workers'][0]['agent'], 'zai')

    def test_normalize_dispatch_tasks_prefers_parallel_tasks(self) -> None:
        dispatch = {
            'goal': 'fallback',
            'coder_prompt': 'single',
            'coding_tasks': [
                {'id': 'a', 'title': 'A', 'coder_prompt': 'do a'},
                {'id': 'b', 'title': 'B', 'coder_prompt': 'do b'},
            ],
        }
        tasks = normalize_dispatch_tasks(dispatch, 2)
        self.assertEqual([item['id'] for item in tasks], ['a', 'b'])
        self.assertEqual(tasks[0]['coder_prompt'], 'do a')

    def test_normalize_dispatch_tasks_falls_back_to_single_task(self) -> None:
        dispatch = {
            'goal': 'build it',
            'coder_prompt': 'implement feature',
            'summary': 'summary text',
        }
        tasks = normalize_dispatch_tasks(dispatch, 2)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]['id'], 'task-1')
        self.assertEqual(tasks[0]['coder_prompt'], 'implement feature')

    def test_normalize_dispatch_tasks_limits_to_worker_count(self) -> None:
        dispatch = {
            'coding_tasks': [
                {'id': f't-{i}', 'coder_prompt': f'do {i}'} for i in range(5)
            ],
        }
        tasks = normalize_dispatch_tasks(dispatch, 2)
        self.assertEqual(len(tasks), 2)

    def test_normalize_dispatch_tasks_skips_empty_prompts(self) -> None:
        dispatch = {
            'coding_tasks': [
                {'id': 'a', 'coder_prompt': 'do a'},
                {'id': 'b', 'coder_prompt': ''},
                {'id': 'c', 'coder_prompt': '   '},
            ],
        }
        tasks = normalize_dispatch_tasks(dispatch, 5)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]['id'], 'a')

    def test_detect_parallel_conflicts_marks_overlapping_paths(self) -> None:
        results = [
            {'taskId': 'a', 'changedFiles': ['coder/orchestrator.py'], 'deletedFiles': []},
            {'taskId': 'b', 'changedFiles': ['README.md', 'coder/orchestrator.py'], 'deletedFiles': []},
        ]
        conflicts = detect_parallel_conflicts(results)
        self.assertEqual(conflicts[0]['taskId'], 'b')
        self.assertIn('coder/orchestrator.py', conflicts[0]['paths'])

    def test_detect_parallel_conflicts_no_overlap(self) -> None:
        results = [
            {'taskId': 'a', 'changedFiles': ['src/a.py'], 'deletedFiles': []},
            {'taskId': 'b', 'changedFiles': ['src/b.py'], 'deletedFiles': []},
        ]
        conflicts = detect_parallel_conflicts(results)
        self.assertEqual(conflicts, [])

    def test_detect_parallel_conflicts_includes_deleted_files(self) -> None:
        results = [
            {'taskId': 'a', 'changedFiles': ['src/shared.py'], 'deletedFiles': []},
            {'taskId': 'b', 'changedFiles': [], 'deletedFiles': ['src/shared.py']},
        ]
        conflicts = detect_parallel_conflicts(results)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]['taskId'], 'b')

    def test_parallel_runtime_snapshot_reads_queue_files(self) -> None:
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': True, 'maxWorkers': 2, 'workers': [{'agent': 'codex', 'count': 2}]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue_dir = root / '.coder' / 'parallel'
            queue_dir.mkdir(parents=True)
            write_parallel_json(queue_dir / 'task_queue.json', {'tasks': [{'id': 'task-1'}]})
            write_parallel_json(queue_dir / 'verifier_queue.json', {'tasks': [{'id': 'task-1'}]})
            write_parallel_json(queue_dir / 'coder_workers.json', {'workers': [{'id': 'coder-1', 'agent': 'codex'}]})
            snap = parallel_runtime_snapshot(root, cfg)

        self.assertTrue(snap['enabled'])
        self.assertEqual(len(snap['taskQueue']), 1)
        self.assertEqual(len(snap['verifierQueue']), 1)
        self.assertEqual(snap['workers'][0]['agent'], 'codex')

    def test_parallel_runtime_snapshot_handles_missing_files(self) -> None:
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': True, 'maxWorkers': 2, 'workers': [{'agent': 'codex', 'count': 2}]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            snap = parallel_runtime_snapshot(Path(tmp), cfg)
        self.assertEqual(snap['taskQueue'], [])
        self.assertEqual(snap['verifierQueue'], [])


class WorkspaceIsolationTest(unittest.TestCase):
    def test_ensure_worker_workspace_copies_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'src').mkdir()
            (root / 'src' / 'app.py').write_text('print("hello")')
            (root / 'README.md').write_text('# Readme')
            (root / '.coder').mkdir()
            (root / '.coder' / 'state.json').write_text('{}')

            workspace = ensure_worker_workspace(root, 'run-1', 1, 'coder-1')

            self.assertTrue((workspace / 'src' / 'app.py').exists())
            self.assertTrue((workspace / 'README.md').exists())
            self.assertFalse((workspace / '.coder').exists())

    def test_ensure_worker_workspace_overwrites_existing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'file.txt').write_text('v1')

            ws1 = ensure_worker_workspace(root, 'run-1', 1, 'coder-1')
            self.assertEqual((ws1 / 'file.txt').read_text(), 'v1')

            (root / 'file.txt').write_text('v2')
            ws2 = ensure_worker_workspace(root, 'run-1', 1, 'coder-1')
            self.assertEqual(ws2, ws1)
            self.assertEqual((ws2 / 'file.txt').read_text(), 'v2')

    def test_collect_workspace_changes_detects_modifications(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / 'base'
            worker = Path(tmp) / 'worker'
            base.mkdir()
            worker.mkdir()
            (base / 'a.py').write_text('original')
            (worker / 'a.py').write_text('modified')
            (base / 'b.py').write_text('same')
            (worker / 'b.py').write_text('same')

            changes = collect_workspace_changes(base, worker)
            self.assertIn('a.py', changes['changed'])
            self.assertNotIn('b.py', changes['changed'])
            self.assertEqual(changes['deleted'], [])

    def test_collect_workspace_changes_detects_deletions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / 'base'
            worker = Path(tmp) / 'worker'
            base.mkdir()
            worker.mkdir()
            (base / 'old.py').write_text('content')
            (base / 'keep.py').write_text('keep')
            (worker / 'keep.py').write_text('keep')

            changes = collect_workspace_changes(base, worker)
            self.assertIn('old.py', changes['deleted'])
            self.assertNotIn('keep.py', changes['deleted'])

    def test_collect_workspace_changes_detects_new_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / 'base'
            worker = Path(tmp) / 'worker'
            base.mkdir()
            worker.mkdir()
            (worker / 'new.py').write_text('brand new')

            changes = collect_workspace_changes(base, worker)
            self.assertIn('new.py', changes['changed'])

    def test_apply_parallel_changes_copies_modified_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            worker = Path(tmp) / 'worker'
            root.mkdir()
            worker.mkdir()
            (root / 'src').mkdir()
            (worker / 'src').mkdir()
            (root / 'src' / 'app.py').write_text('old')
            (worker / 'src' / 'app.py').write_text('new')

            applied = apply_parallel_changes(root, worker, ['src/app.py'], [])
            self.assertEqual((root / 'src' / 'app.py').read_text(), 'new')
            self.assertTrue(len(applied) > 0)

    def test_apply_parallel_changes_deletes_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'trash.py').write_text('old')

            applied = apply_parallel_changes(root, root, [], ['trash.py'])
            self.assertFalse((root / 'trash.py').exists())
            self.assertIn('deleted trash.py', applied)

    def test_apply_parallel_changes_creates_parent_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            worker = Path(tmp) / 'worker'
            root.mkdir()
            worker.mkdir()
            (worker / 'new_dir').mkdir()
            (worker / 'new_dir' / 'module.py').write_text('content')

            applied = apply_parallel_changes(root, worker, ['new_dir/module.py'], [])
            self.assertTrue((root / 'new_dir' / 'module.py').exists())


class RunParallelTasksTest(unittest.TestCase):
    def test_run_parallel_tasks_executes_all_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'file.txt').write_text('hello')

            tasks = [
                {'id': 'task-1', 'coder_prompt': 'do a'},
                {'id': 'task-2', 'coder_prompt': 'do b'},
            ]
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'zai', 'status': 'idle'},
            ]

            def mock_runner(task: dict, worker: dict, workspace: Path) -> dict:
                (workspace / 'file.txt').write_text(f'modified by {task["id"]}')
                return {
                    'status': 'implemented',
                    'json': {'status': 'implemented', 'summary': f'did {task["id"]}'},
                }

            results = run_parallel_tasks(
                tasks=tasks,
                workers=workers,
                run_id='test-run',
                loop=1,
                project_root=root,
                run_worker=mock_runner,
            )

            self.assertEqual(len(results), 2)
            task_ids = [r['taskId'] for r in results]
            self.assertIn('task-1', task_ids)
            self.assertIn('task-2', task_ids)
            for r in results:
                self.assertIn('file.txt', r['changedFiles'])

    def test_run_parallel_tasks_handles_worker_exception(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'file.txt').write_text('hello')

            tasks = [{'id': 'task-1', 'coder_prompt': 'crash'}]
            workers = [{'id': 'coder-1', 'agent': 'codex', 'status': 'idle'}]

            def failing_runner(task: dict, worker: dict, workspace: Path) -> dict:
                raise RuntimeError('provider timeout')

            results = run_parallel_tasks(
                tasks=tasks,
                workers=workers,
                run_id='test-run',
                loop=1,
                project_root=root,
                run_worker=failing_runner,
            )

            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]['status'], 'blocked')
            self.assertIn('provider timeout', results[0]['raw'])

    def test_run_parallel_tasks_empty_returns_empty(self) -> None:
        results = run_parallel_tasks(
            tasks=[],
            workers=[{'id': 'coder-1', 'agent': 'codex', 'status': 'idle'}],
            run_id='test-run',
            loop=1,
            project_root=Path('/tmp'),
            run_worker=lambda t, w, ws: {},
        )
        self.assertEqual(results, [])


class OrchestratorParallelTest(unittest.TestCase):
    def test_parallel_runtime_settings_enables_with_flags(self) -> None:
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': False, 'maxWorkers': 1, 'workers': []},
        }
        settings = parallel_runtime_settings(cfg, enabled=True, max_parallel=2, workers='codex,zai')
        self.assertTrue(settings['enabled'])
        self.assertEqual(len(settings['workers']), 2)
        self.assertEqual(settings['workers'][0]['agent'], 'codex')
        self.assertEqual(settings['workers'][1]['agent'], 'zai')

    def test_parallel_runtime_settings_disabled_by_default(self) -> None:
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': False, 'maxWorkers': 1, 'workers': []},
        }
        settings = parallel_runtime_settings(cfg)
        self.assertFalse(settings['enabled'])

    def test_parallel_task_dispatch_merges_task_into_dispatch(self) -> None:
        dispatch = {'goal': 'original', 'summary': 'orig summary', 'coder_prompt': 'orig prompt'}
        task = {'goal': 'task goal', 'coder_prompt': 'task prompt', 'done_when': ['criterion']}
        merged = _parallel_task_dispatch(dispatch, task)
        self.assertEqual(merged['goal'], 'task goal')
        self.assertEqual(merged['coder_prompt'], 'task prompt')
        self.assertEqual(merged['done_when'], ['criterion'])

    def test_parallel_task_dispatch_falls_back_to_dispatch_values(self) -> None:
        dispatch = {'goal': 'dispatch goal', 'done_when': ['from dispatch']}
        task = {'coder_prompt': 'task prompt'}
        merged = _parallel_task_dispatch(dispatch, task)
        self.assertEqual(merged['goal'], 'dispatch goal')
        self.assertEqual(merged['done_when'], ['from dispatch'])

    def test_parallel_state_payload_structure(self) -> None:
        tasks = [{'id': 'task-1', 'status': 'queued'}]
        workers = [{'id': 'coder-1', 'agent': 'codex'}]
        payload = _parallel_state_payload(1, tasks, workers, stage='queued')
        self.assertEqual(payload['loop'], 1)
        self.assertEqual(payload['stage'], 'queued')
        self.assertEqual(payload['tasks'], tasks)
        self.assertEqual(payload['workers'], workers)
        self.assertIn('updatedAt', payload)

    @patch('coder.orchestrator.run_coder_with_fallback')
    @patch('coder.orchestrator.build_coder_execution_prompt', return_value='prompt')
    @patch('coder.orchestrator.apply_structured_coder_changes', return_value=[])
    def test_run_parallel_coder_loop_produces_merged_results(self, mock_apply, mock_prompt, mock_coder) -> None:
        mock_coder.return_value = ('raw output', {'status': 'implemented', 'changes': ['added file'], 'tests': ['test1'], 'summary': 'done'}, 'codex')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir(parents=True)
            (root / 'src').mkdir()
            (root / 'src' / 'app.py').write_text('print("hello")')

            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'codex': {'cmd': 'codex', 'model': 'codex'}},
                'fallbacks': {},
            }
            dispatch = {
                'coding_tasks': [
                    {'id': 'task-1', 'title': 'First', 'coder_prompt': 'do first', 'goal': 'first goal'},
                    {'id': 'task-2', 'title': 'Second', 'coder_prompt': 'do second', 'goal': 'second goal'},
                ],
            }
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'codex', 'status': 'idle'},
            ]
            parallel_settings = {'enabled': True, 'maxWorkers': 2, 'workers': workers, 'verifierBacklogThreshold': 2}
            run_meta = {'runId': 'test-run-001'}

            coder_raw, coder_json, merged = run_parallel_coder_loop(
                cfg, 'plan text', 1, root, run_meta, dispatch, [], None, parallel_settings,
            )

        self.assertIn('parallelTasks', coder_json)
        self.assertEqual(len(coder_json['parallelTasks']), 2)
        self.assertIn(coder_json['status'], ('implemented', 'partial'))

    @patch('coder.orchestrator.run_verifier_with_retry')
    def test_run_parallel_verifier_queue_processes_tasks(self, mock_verifier) -> None:
        mock_verifier.return_value = (
            '{"status":"accepted","summary":"ok"}',
            {'status': 'accepted', 'summary': 'ok', 'must_fix': [], 'findings': []},
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder' / 'parallel').mkdir(parents=True)
            from coder.adapters import AgentSpec
            verifier = AgentSpec(name='minimax', cmd='minimax', model='minimax-01')
            merged_tasks = [
                {
                    'taskId': 'task-1',
                    'workerId': 'coder-1',
                    'agent': 'codex',
                    'raw': 'coder output',
                    'json': {'status': 'implemented', 'summary': 'done'},
                    'dispatch': {'goal': 'goal', 'coder_prompt': 'prompt'},
                },
            ]

            v_raw, v_json = run_parallel_verifier_queue(
                verifier, 'plan', 1, {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root, merged_tasks, [], None, backlog_threshold=2,
            )

        self.assertEqual(v_json['status'], 'accepted')
        self.assertIn('parallelQueue', v_json)
        self.assertEqual(len(v_json['parallelQueue']), 1)

    @patch('coder.orchestrator.run_verifier_with_retry')
    def test_run_parallel_verifier_queue_detects_backlog(self, mock_verifier) -> None:
        mock_verifier.return_value = (
            '{"status":"accepted"}',
            {'status': 'accepted', 'summary': 'ok', 'must_fix': [], 'findings': []},
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder' / 'parallel').mkdir(parents=True)
            from coder.adapters import AgentSpec
            verifier = AgentSpec(name='minimax', cmd='minimax', model='minimax-01')
            merged_tasks = [
                {
                    'taskId': f'task-{i}',
                    'workerId': f'coder-{i}',
                    'agent': 'codex',
                    'raw': 'out',
                    'json': {'status': 'implemented'},
                    'dispatch': {'goal': 'g', 'coder_prompt': 'p'},
                }
                for i in range(4)
            ]

            v_raw, v_json = run_parallel_verifier_queue(
                verifier, 'plan', 1, {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root, merged_tasks, [], None, backlog_threshold=2,
            )

        self.assertIn('Verifier-Backlog hoch', ' '.join(v_json.get('findings') or []))


class WriteParallelJsonTest(unittest.TestCase):
    def test_write_parallel_json_creates_parent_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'deep' / 'nested' / 'file.json'
            write_parallel_json(path, {'key': 'value'})
            self.assertTrue(path.exists())
            data = json.loads(path.read_text())
            self.assertEqual(data['key'], 'value')


if __name__ == '__main__':
    unittest.main()
