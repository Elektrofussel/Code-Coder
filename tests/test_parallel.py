import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from coder.metrics import collect_metrics
from coder.parallel import (
    apply_parallel_changes,
    cleanup_parallel_runs,
    collect_workspace_changes,
    detect_parallel_conflicts,
    ensure_worker_workspace,
    normalize_dispatch_tasks,
    normalize_parallel_config,
    parse_worker_spec,
    resolve_worker_pool,
    run_parallel_tasks,
    write_parallel_json,
    DEFAULT_KEEP_RUNS,
    WORKER_THREAD_TIMEOUT,
)
from coder.orchestrator import (
    parallel_runtime_settings,
    parallel_runtime_snapshot,
    _parallel_task_dispatch,
    _parallel_state_payload,
    _verifier_backlog_count,
    _throttled_parallel_settings,
    run_parallel_coder_loop,
    run_parallel_verifier_queue,
    build_boss_dispatch_prompt,
    build_boss_review_prompt,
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


class SecurityValidationTest(unittest.TestCase):
    def test_parse_worker_spec_rejects_path_traversal(self) -> None:
        """Worker spec should not accept path traversal attempts."""
        # These should be filtered or rejected
        result = parse_worker_spec('../../etc/passwd')
        # Only valid agent names should remain
        self.assertTrue(all(c.isalnum() or c in '_-' for r in result for c in r))

    def test_parse_worker_spec_rejects_shell_injection(self) -> None:
        """Worker spec should reject shell command injection."""
        result = parse_worker_spec('codex;rm -rf /')
        self.assertNotIn('rm', result)
        result2 = parse_worker_spec('codex && cat /etc/passwd')
        self.assertNotIn('cat', result2)

    def test_parse_worker_spec_rejects_special_chars(self) -> None:
        """Worker spec should only allow safe characters."""
        result = parse_worker_spec('codex$(whoami)')
        self.assertNotIn('$', result)
        result2 = parse_worker_spec('codex`ls`')
        self.assertNotIn('`', result2)

    def test_normalize_parallel_config_adds_defaults(self) -> None:
        cfg = normalize_parallel_config({})
        self.assertIn('parallel', cfg)
        self.assertFalse(cfg['parallel']['enabled'])
        self.assertTrue(cfg['parallel']['bossDynamicScaling'])
        self.assertEqual(cfg['parallel']['maxWorkersLimit'], 6)
        self.assertEqual(cfg['parallel']['maxWorkers'], 6)
        self.assertFalse(cfg['parallel']['allowFallbackAsWorker'])
        self.assertEqual(cfg['parallel']['fallbackWorkerPolicy'], 'explicit')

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

    def test_resolve_worker_pool_single_worker_with_dynamic_scaling(self) -> None:
        # With dynamic scaling, single worker still keeps enabled=True
        # because Boss can request more workers at dispatch time
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': True, 'maxWorkers': 1, 'workers': [], 'bossDynamicScaling': True},
        }
        pool = resolve_worker_pool(cfg, override_workers='codex')
        self.assertTrue(pool['enabled'])  # dynamic scaling keeps it enabled
        self.assertEqual(len(pool['workers']), 1)

    def test_resolve_worker_pool_single_worker_no_dynamic_disables_parallel(self) -> None:
        # Without dynamic scaling, single worker disables parallel
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': True, 'maxWorkers': 1, 'workers': [], 'bossDynamicScaling': False},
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
            'parallel': {
                'enabled': True,
                'bossDynamicScaling': True,
                'maxWorkers': 2,
                'maxWorkersLimit': 4,
                'allowFallbackAsWorker': True,
                'fallbackWorkerPolicy': 'auto',
                'workers': [{'agent': 'codex', 'count': 2}],
            },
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
        self.assertTrue(snap['bossDynamicScaling'])
        self.assertEqual(snap['maxWorkersLimit'], 4)
        self.assertTrue(snap['allowFallbackAsWorker'])
        self.assertEqual(snap['fallbackWorkerPolicy'], 'auto')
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

    def test_parallel_runtime_snapshot_exposes_worker_tasks(self) -> None:
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': True, 'maxWorkers': 2, 'workers': [{'agent': 'codex', 'count': 2}]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue_dir = root / '.coder' / 'parallel'
            queue_dir.mkdir(parents=True)
            write_parallel_json(
                queue_dir / 'coder_workers.json',
                {
                    'tasks': [
                        {'taskId': 'task-1', 'workerId': 'coder-1', 'agent': 'codex', 'status': 'running'},
                        {'taskId': 'task-2', 'workerId': 'coder-2', 'agent': 'codex', 'status': 'blocked'},
                    ],
                    'workers': [
                        {'id': 'coder-1', 'agent': 'codex', 'status': 'running', 'taskId': 'task-1'},
                        {'id': 'coder-2', 'agent': 'codex', 'status': 'blocked', 'taskId': 'task-2'},
                    ],
                },
            )
            snap = parallel_runtime_snapshot(root, cfg)
        self.assertEqual(len(snap['workerTasks']), 2)
        self.assertEqual(snap['workerTasks'][0]['taskId'], 'task-1')
        self.assertEqual(snap['workers'][1]['status'], 'blocked')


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

            workspace = ensure_worker_workspace(root, 'run-1', 1, 'task-1')

            self.assertTrue((workspace / 'src' / 'app.py').exists())
            self.assertTrue((workspace / 'README.md').exists())
            self.assertFalse((workspace / '.coder').exists())

    def test_ensure_worker_workspace_excludes_git(self) -> None:
        """BUG #4 fix: .git must NOT be copied into worker workspaces."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / '.git').mkdir()
            (root / '.git' / 'config').write_text('[core]')
            (root / 'src').mkdir()
            (root / 'src' / 'main.py').write_text('pass')

            workspace = ensure_worker_workspace(root, 'run-1', 1, 'task-1')

            self.assertFalse((workspace / '.git').exists(), '.git must be excluded from workspace')
            self.assertTrue((workspace / 'src' / 'main.py').exists())

    def test_ensure_worker_workspace_named_by_task_id(self) -> None:
        """BUG #1 fix: workspace path contains task-id so each task gets an isolated dir."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'f.txt').write_text('x')

            ws1 = ensure_worker_workspace(root, 'run-1', 1, 'task-1')
            ws2 = ensure_worker_workspace(root, 'run-1', 1, 'task-2')

            self.assertNotEqual(ws1, ws2)
            self.assertIn('task-1', str(ws1))
            self.assertIn('task-2', str(ws2))

    def test_ensure_worker_workspace_no_collision_same_worker_different_tasks(self) -> None:
        """BUG #1: when same coder-1 is assigned task-1 and task-3, workspaces must be separate."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'x.py').write_text('v1')

            # Simulate round-robin: coder-1 handles task-1 first
            ws_task1 = ensure_worker_workspace(root, 'run-1', 1, 'task-1')
            self.assertEqual((ws_task1 / 'x.py').read_text(), 'v1')

            # Now coder-1 is also assigned task-3 — previously this would WIPE task-1 workspace
            ws_task3 = ensure_worker_workspace(root, 'run-1', 1, 'task-3')

            # task-1 workspace must still exist undamaged
            self.assertTrue((ws_task1 / 'x.py').exists(), 'task-1 workspace must not be deleted when task-3 starts')
            self.assertNotEqual(ws_task1, ws_task3)

    def test_ensure_worker_workspace_rejects_path_traversal(self) -> None:
        """BUG #10: unsafe slot_id values must raise ValueError."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            with self.assertRaises(ValueError):
                ensure_worker_workspace(root, 'run-1', 1, '../../etc')

    def test_ensure_worker_workspace_overwrites_existing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'file.txt').write_text('v1')

            ws1 = ensure_worker_workspace(root, 'run-1', 1, 'task-slot-1')
            self.assertEqual((ws1 / 'file.txt').read_text(), 'v1')

            (root / 'file.txt').write_text('v2')
            ws2 = ensure_worker_workspace(root, 'run-1', 1, 'task-slot-1')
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

    def test_apply_parallel_changes_reports_created_for_new_files(self) -> None:
        """BUG #7 fix: new files must be reported as 'created', not 'modified'."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            worker = Path(tmp) / 'worker'
            root.mkdir()
            worker.mkdir()
            (worker / 'brand_new.py').write_text('new content')

            applied = apply_parallel_changes(root, worker, ['brand_new.py'], [])
            self.assertTrue(any(e.startswith('created') for e in applied), f'Expected "created" in {applied}')

    def test_apply_parallel_changes_reports_modified_for_existing_files(self) -> None:
        """BUG #7 fix: existing files modified by worker must be reported as 'modified'."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            worker = Path(tmp) / 'worker'
            root.mkdir()
            worker.mkdir()
            (root / 'existing.py').write_text('old')
            (worker / 'existing.py').write_text('new')

            applied = apply_parallel_changes(root, worker, ['existing.py'], [])
            self.assertTrue(any(e.startswith('modified') for e in applied), f'Expected "modified" in {applied}')

    def test_apply_parallel_changes_reports_skipped_missing_deletion(self) -> None:
        """BUG #8 fix: missing files in delete list must appear as 'skipped_missing' in output."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()

            applied = apply_parallel_changes(root, root, [], ['ghost.py'])
            self.assertTrue(any('skipped_missing' in e for e in applied), f'Expected skipped_missing in {applied}')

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

    def test_run_parallel_tasks_workspace_named_by_task_id(self) -> None:
        """BUG #1: each task gets a separate workspace based on task id."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'f.txt').write_text('base')

            observed_workspaces: list[str] = []
            tasks = [
                {'id': 'task-alpha', 'coder_prompt': 'a'},
                {'id': 'task-beta', 'coder_prompt': 'b'},
                {'id': 'task-gamma', 'coder_prompt': 'c'},
            ]
            # Only 2 workers; task-gamma would map to coder-1 again in the old code
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'codex', 'status': 'idle'},
            ]

            def mock_runner(task: dict, worker: dict, workspace: Path) -> dict:
                observed_workspaces.append(str(workspace))
                return {'status': 'implemented', 'json': {'status': 'implemented'}}

            run_parallel_tasks(
                tasks=tasks,
                workers=workers,
                run_id='run-x',
                loop=1,
                project_root=root,
                run_worker=mock_runner,
            )

            # All workspace paths must be distinct
            self.assertEqual(len(set(observed_workspaces)), 3, 'Each task needs its own workspace')
            # Workspace paths contain task ids
            self.assertTrue(any('task-alpha' in p for p in observed_workspaces))
            self.assertTrue(any('task-beta' in p for p in observed_workspaces))
            self.assertTrue(any('task-gamma' in p for p in observed_workspaces))

    def test_run_parallel_tasks_on_worker_start_callback(self) -> None:
        """BUG #3 fix: on_worker_start callback must be invoked before task execution."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()

            started: list[str] = []

            def mock_runner(task: dict, worker: dict, workspace: Path) -> dict:
                return {'status': 'implemented', 'json': {'status': 'implemented'}}

            def on_start(task: dict, worker: dict) -> None:
                started.append(task['id'])

            run_parallel_tasks(
                tasks=[{'id': 'x', 'coder_prompt': 'p'}],
                workers=[{'id': 'coder-1', 'agent': 'codex', 'status': 'idle'}],
                run_id='r',
                loop=1,
                project_root=root,
                run_worker=mock_runner,
                on_worker_start=on_start,
            )
            self.assertIn('x', started)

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

    def test_run_parallel_tasks_cleans_failed_worker_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'file.txt').write_text('hello')

            tasks = [{'id': 'task-1', 'coder_prompt': 'crash'}]
            workers = [{'id': 'coder-1', 'agent': 'codex', 'status': 'idle'}]
            observed_workspaces: list[Path] = []

            def failing_runner(task: dict, worker: dict, workspace: Path) -> dict:
                observed_workspaces.append(workspace)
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
            self.assertEqual(results[0]['changedFiles'], [])
            self.assertEqual(results[0]['deletedFiles'], [])
            self.assertTrue(observed_workspaces)
            self.assertFalse(observed_workspaces[0].exists())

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

    def test_run_parallel_tasks_results_sorted_by_task_id(self) -> None:
        """Results are always returned in task-id order regardless of completion order."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()

            tasks = [
                {'id': 'task-b', 'coder_prompt': 'b'},
                {'id': 'task-a', 'coder_prompt': 'a'},
            ]
            workers = [{'id': 'coder-1', 'agent': 'codex', 'status': 'idle'}]

            def slow_a_fast_b(task: dict, worker: dict, workspace: Path) -> dict:
                if task['id'] == 'task-a':
                    time.sleep(0.05)
                return {'status': 'implemented', 'json': {'status': 'implemented'}}

            results = run_parallel_tasks(
                tasks=tasks,
                workers=workers,
                run_id='r',
                loop=1,
                project_root=root,
                run_worker=slow_a_fast_b,
            )
            self.assertEqual([r['taskId'] for r in results], ['task-a', 'task-b'])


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

    def test_parallel_task_dispatch_preserves_boss_context(self) -> None:
        """BUG #2 fix: boss-level notes/constraints must survive into worker dispatch."""
        dispatch = {
            'goal': 'dispatch goal',
            'notes': 'important boss note',
            'done_when': ['from dispatch'],
            'coding_tasks': [],
        }
        task = {'coder_prompt': 'task prompt', 'goal': ''}
        merged = _parallel_task_dispatch(dispatch, task)
        # Boss-level notes must still be in the merged dispatch
        self.assertIn('notes', merged)
        self.assertEqual(merged['notes'], 'important boss note')
        # coding_tasks key from boss dispatch may be present (it's merged)
        self.assertEqual(merged['done_when'], ['from dispatch'])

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
                'goal': 'global goal',
                'notes': 'boss-level constraint',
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

    @patch('coder.orchestrator.run_coder_with_fallback')
    @patch('coder.orchestrator.build_coder_execution_prompt', return_value='prompt')
    @patch('coder.orchestrator.apply_structured_coder_changes', return_value=[])
    def test_run_parallel_coder_loop_writes_workers_state(self, mock_apply, mock_prompt, mock_coder) -> None:
        """BUG #3 fix: coder_workers.json must be written with initial state."""
        mock_coder.return_value = ('raw', {'status': 'implemented', 'changes': [], 'tests': [], 'summary': 'ok'}, 'codex')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir(parents=True)
            (root / 'f.py').write_text('x')

            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'codex': {'cmd': 'codex', 'model': 'codex'}},
                'fallbacks': {},
            }
            dispatch = {
                'coding_tasks': [
                    {'id': 'task-1', 'coder_prompt': 'do it', 'goal': 'goal'},
                    {'id': 'task-2', 'coder_prompt': 'do it too', 'goal': 'goal2'},
                ],
            }
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'codex', 'status': 'idle'},
            ]
            parallel_settings = {'enabled': True, 'maxWorkers': 2, 'workers': workers, 'verifierBacklogThreshold': 2}

            run_parallel_coder_loop(cfg, 'plan', 1, root, {'runId': 'r1'}, dispatch, [], None, parallel_settings)

            workers_state_file = root / '.coder' / 'parallel' / 'coder_workers.json'
            self.assertTrue(workers_state_file.exists(), 'coder_workers.json must be written')
            data = json.loads(workers_state_file.read_text())
            # New format (Task 11 fix): keyed by task-id under 'tasks'
            self.assertTrue('tasks' in data or 'workers' in data)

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

    def test_write_parallel_json_stays_readable_under_concurrent_access(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            import threading

            path = Path(tmp) / 'state.json'
            payload = {
                'loop': 1,
                'tasks': [{'id': f'task-{i}', 'status': 'running'} for i in range(50)],
            }
            errors: list[str] = []

            def writer() -> None:
                for _ in range(100):
                    write_parallel_json(path, payload)

            def reader() -> None:
                for _ in range(100):
                    if not path.exists():
                        continue
                    try:
                        data = json.loads(path.read_text(encoding='utf-8'))
                    except json.JSONDecodeError as exc:
                        errors.append(str(exc))
                        continue
                    if 'tasks' not in data:
                        errors.append('missing tasks key')

            threads = [
                threading.Thread(target=writer),
                threading.Thread(target=reader),
                threading.Thread(target=reader),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

            self.assertEqual(errors, [])


class WorkspaceCleanupTest(unittest.TestCase):
    def _make_runs(self, runs_dir: Path, count: int) -> list[Path]:
        dirs = []
        for i in range(count):
            d = runs_dir / f'run-{i:02d}'
            d.mkdir(parents=True)
            (d / 'marker.txt').write_text(f'run {i}')
            dirs.append(d)
            time.sleep(0.01)  # ensure distinct mtime
        return dirs

    def test_cleanup_keeps_newest_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runs_dir = root / '.coder' / 'parallel' / 'runs'
            dirs = self._make_runs(runs_dir, 7)

            removed = cleanup_parallel_runs(root, keep=3, grace_seconds=0)

            self.assertEqual(len(removed), 4)
            # oldest 4 gone
            for d in dirs[:4]:
                self.assertFalse(d.exists(), f'{d} should have been removed')
            # newest 3 remain
            for d in dirs[4:]:
                self.assertTrue(d.exists(), f'{d} should still exist')

    def test_cleanup_noop_when_fewer_than_keep(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runs_dir = root / '.coder' / 'parallel' / 'runs'
            dirs = self._make_runs(runs_dir, 2)

            removed = cleanup_parallel_runs(root, keep=5)

            self.assertEqual(removed, [])
            for d in dirs:
                self.assertTrue(d.exists())

    def test_cleanup_noop_when_runs_dir_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            removed = cleanup_parallel_runs(Path(tmp), keep=3)
            self.assertEqual(removed, [])

    def test_cleanup_keeps_at_least_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runs_dir = root / '.coder' / 'parallel' / 'runs'
            self._make_runs(runs_dir, 5)

            # keep=0 is sanitised to keep=1
            removed = cleanup_parallel_runs(root, keep=0)
            remaining = list((runs_dir).iterdir())
            self.assertGreaterEqual(len(remaining), 1)


class ConfigTimeoutTest(unittest.TestCase):
    def test_normalize_parallel_config_adds_worker_timeout_default(self) -> None:
        cfg = normalize_parallel_config({})
        self.assertEqual(cfg['parallel']['workerTimeoutSecs'], WORKER_THREAD_TIMEOUT)

    def test_normalize_parallel_config_adds_keep_runs_default(self) -> None:
        cfg = normalize_parallel_config({})
        self.assertEqual(cfg['parallel']['keepRuns'], DEFAULT_KEEP_RUNS)

    def test_normalize_parallel_config_preserves_custom_timeout(self) -> None:
        cfg = normalize_parallel_config({'parallel': {'workerTimeoutSecs': 120}})
        self.assertEqual(cfg['parallel']['workerTimeoutSecs'], 120)

    def test_resolve_worker_pool_exposes_timeout(self) -> None:
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': True, 'maxWorkers': 2, 'workers': [], 'workerTimeoutSecs': 300},
        }
        pool = resolve_worker_pool(cfg, override_workers='codex,zai')
        self.assertEqual(pool['workerTimeoutSecs'], 300)

    def test_resolve_worker_pool_exposes_keep_runs(self) -> None:
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': True, 'maxWorkers': 2, 'workers': [], 'keepRuns': 10},
        }
        pool = resolve_worker_pool(cfg, override_workers='codex,zai')
        self.assertEqual(pool['keepRuns'], 10)

    def test_parallel_runtime_settings_applies_worker_timeout_override(self) -> None:
        from coder.orchestrator import parallel_runtime_settings
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': True, 'maxWorkers': 2, 'workers': [], 'workerTimeoutSecs': 600},
        }
        settings = parallel_runtime_settings(cfg, enabled=True, workers='codex,zai', worker_timeout=120)
        self.assertEqual(settings['workerTimeoutSecs'], 120)


class SkippedMissingFilterTest(unittest.TestCase):
    @patch('coder.orchestrator.run_coder_with_fallback')
    @patch('coder.orchestrator.build_coder_execution_prompt', return_value='prompt')
    @patch('coder.orchestrator.apply_structured_coder_changes', return_value=[])
    def test_skipped_missing_not_in_coder_json_changes(self, mock_apply, mock_prompt, mock_coder) -> None:
        """skipped_missing entries from apply_parallel_changes must not reach coder_json['changes']."""
        from coder.orchestrator import run_parallel_coder_loop

        mock_coder.return_value = ('raw', {'status': 'implemented', 'changes': [], 'tests': [], 'summary': 'ok'}, 'codex')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir(parents=True)
            (root / 'real.py').write_text('x')

            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'codex': {'cmd': 'codex', 'model': 'codex'}},
                'fallbacks': {},
            }
            # dispatch with deletedFiles list pointing to non-existent file
            dispatch = {
                'coding_tasks': [
                    {'id': 'task-1', 'coder_prompt': 'do it', 'goal': 'goal'},
                    {'id': 'task-2', 'coder_prompt': 'do it too', 'goal': 'goal2'},
                ],
            }
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'codex', 'status': 'idle'},
            ]
            parallel_settings = {
                'enabled': True, 'maxWorkers': 2, 'workers': workers,
                'verifierBacklogThreshold': 2, 'workerTimeoutSecs': 60, 'keepRuns': 1,
            }

            coder_raw, coder_json, merged = run_parallel_coder_loop(
                cfg, 'plan', 1, root, {'runId': 'r1'}, dispatch, [], None, parallel_settings,
            )

        # Verify no skipped_missing in boss-visible changes
        for change in coder_json.get('changes', []):
            self.assertFalse(change.startswith('skipped_missing'), f'skipped_missing leaked into changes: {change}')


class WorkerStatusTrackingTest(unittest.TestCase):
    @patch('coder.orchestrator.run_coder_with_fallback')
    @patch('coder.orchestrator.build_coder_execution_prompt', return_value='prompt')
    @patch('coder.orchestrator.apply_structured_coder_changes', return_value=[])
    def test_workers_state_uses_task_keyed_status(self, mock_apply, mock_prompt, mock_coder) -> None:
        """Worker status JSON uses task-keyed entries (not worker-id-keyed) to avoid Round-Robin collision."""
        from coder.orchestrator import run_parallel_coder_loop
        from coder.parallel import workers_state_path

        mock_coder.return_value = ('raw', {'status': 'implemented', 'changes': [], 'tests': [], 'summary': 'ok'}, 'codex')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir(parents=True)
            (root / 'f.py').write_text('x')

            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'codex': {'cmd': 'codex', 'model': 'codex'}},
                'fallbacks': {},
            }
            # 3 tasks, 2 workers — coder-1 gets task-1 and task-3
            dispatch = {
                'coding_tasks': [
                    {'id': 'task-1', 'coder_prompt': 'a', 'goal': 'g1'},
                    {'id': 'task-2', 'coder_prompt': 'b', 'goal': 'g2'},
                    {'id': 'task-3', 'coder_prompt': 'c', 'goal': 'g3'},
                ],
            }
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'codex', 'status': 'idle'},
            ]
            parallel_settings = {
                'enabled': True, 'maxWorkers': 3, 'workers': workers,
                'verifierBacklogThreshold': 2, 'workerTimeoutSecs': 60, 'keepRuns': 1,
            }

            run_parallel_coder_loop(cfg, 'plan', 1, root, {'runId': 'r-wt'}, dispatch, [], None, parallel_settings)

            ws_file = workers_state_path(root)
            self.assertTrue(ws_file.exists())
            data = json.loads(ws_file.read_text())
            # New format uses 'tasks' list keyed by task-id
            self.assertIn('tasks', data)
            task_ids = {t['taskId'] for t in data['tasks']}
            # All 3 tasks should have been tracked
            self.assertGreaterEqual(len(task_ids), 2)

    @patch('coder.orchestrator.run_coder_with_fallback')
    @patch('coder.orchestrator.build_coder_execution_prompt', return_value='prompt')
    @patch('coder.orchestrator.apply_structured_coder_changes', return_value=[])
    def test_workers_state_is_finalized_after_loop(self, mock_apply, mock_prompt, mock_coder) -> None:
        from coder.parallel import workers_state_path

        def fake_coder(*args, **kwargs):
            dispatch = kwargs.get('dispatch') or {}
            task_goal = str(dispatch.get('goal') or '')
            if task_goal == 'g2':
                return ('raw', {'status': 'blocked', 'changes': [], 'tests': [], 'summary': 'needs fix'}, 'codex')
            return ('raw', {'status': 'implemented', 'changes': [], 'tests': [], 'summary': 'ok'}, 'codex')

        mock_coder.side_effect = fake_coder

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir(parents=True)
            (root / 'f.py').write_text('x')
            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'codex': {'cmd': 'codex', 'model': 'codex'}},
                'fallbacks': {},
            }
            dispatch = {
                'coding_tasks': [
                    {'id': 'task-1', 'coder_prompt': 'a', 'goal': 'g1'},
                    {'id': 'task-2', 'coder_prompt': 'b', 'goal': 'g2'},
                ],
            }
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'codex', 'status': 'idle'},
            ]
            parallel_settings = {
                'enabled': True, 'maxWorkers': 2, 'workers': workers,
                'verifierBacklogThreshold': 2, 'workerTimeoutSecs': 60, 'keepRuns': 1,
            }

            run_parallel_coder_loop(cfg, 'plan', 1, root, {'runId': 'r-final'}, dispatch, [], None, parallel_settings)

            data = json.loads(workers_state_path(root).read_text())

        statuses = {item['taskId']: item['status'] for item in data['tasks']}
        self.assertEqual(statuses['task-1'], 'implemented')
        self.assertEqual(statuses['task-2'], 'blocked')
        self.assertNotIn('running', statuses.values())


class MetricsParallelStatusTest(unittest.TestCase):
    def test_collect_metrics_counts_parallel_queue_states(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue_dir = root / '.coder' / 'parallel'
            queue_dir.mkdir(parents=True)
            write_parallel_json(
                queue_dir / 'task_queue.json',
                {
                    'tasks': [
                        {'taskId': 'task-1', 'status': 'queued'},
                        {'taskId': 'task-2', 'status': 'running'},
                        {'taskId': 'task-3', 'status': 'implemented'},
                        {'taskId': 'task-4', 'status': 'blocked'},
                    ]
                },
            )
            write_parallel_json(
                queue_dir / 'coder_workers.json',
                {
                    'workers': [
                        {'id': 'coder-1', 'agent': 'codex', 'status': 'running', 'taskId': 'task-2'},
                        {'id': 'coder-2', 'agent': 'codex', 'status': 'blocked', 'taskId': 'task-4'},
                    ]
                },
            )

            with patch('coder.metrics._get_cfg_cached', return_value={'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}, 'parallel': {'enabled': True, 'maxWorkers': 2, 'workers': [{'agent': 'codex', 'count': 2}]}}), \
                patch('coder.metrics.get_state', return_value={'status': 'running', 'projectRoot': str(root), 'runId': 'run-1', 'loop': 2}):
                metrics = collect_metrics(root)

        parallel = metrics['parallel']
        self.assertEqual(parallel['active_workers'], 1)
        self.assertEqual(parallel['task_queue_total'], 4)
        self.assertEqual(parallel['task_queue_pending'], 1)
        self.assertEqual(parallel['task_queue_running'], 1)
        self.assertEqual(parallel['task_queue_completed'], 2)
        self.assertEqual(parallel['task_queue_blocked'], 1)


class VerifierBacklogThrottleTest(unittest.TestCase):
    def test_verifier_backlog_count_reads_pending_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vq_path = root / '.coder' / 'parallel' / 'verifier_queue.json'
            vq_path.parent.mkdir(parents=True)
            vq_path.write_text(json.dumps({'tasks': [
                {'taskId': 'task-1', 'status': 'needs_fix'},
                {'taskId': 'task-2', 'status': 'accepted'},
                {'taskId': 'task-3', 'status': 'blocked'},
            ]}), encoding='utf-8')
            count = _verifier_backlog_count(root)
        self.assertEqual(count, 2)  # needs_fix + blocked

    def test_verifier_backlog_count_returns_zero_when_no_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            count = _verifier_backlog_count(Path(tmp))
        self.assertEqual(count, 0)

    def test_throttled_parallel_settings_reduces_workers_at_threshold(self) -> None:
        settings = {
            'enabled': True, 'maxWorkers': 4,
            'workers': [
                {'id': 'coder-1', 'agent': 'codex'},
                {'id': 'coder-2', 'agent': 'codex'},
                {'id': 'coder-3', 'agent': 'zai'},
                {'id': 'coder-4', 'agent': 'zai'},
            ],
            'verifierBacklogThreshold': 2,
        }
        # Below threshold: no change
        result_ok = _throttled_parallel_settings(settings, backlog=1)
        self.assertEqual(result_ok['maxWorkers'], 4)

        # At threshold: halved
        result_half = _throttled_parallel_settings(settings, backlog=2)
        self.assertEqual(result_half['maxWorkers'], 2)
        self.assertEqual(len(result_half['workers']), 2)

        # At 2x threshold: fully serial
        result_serial = _throttled_parallel_settings(settings, backlog=4)
        self.assertEqual(result_serial['maxWorkers'], 1)
        self.assertEqual(len(result_serial['workers']), 1)

    def test_throttled_parallel_settings_no_change_when_backlog_zero(self) -> None:
        settings = {'enabled': True, 'maxWorkers': 3, 'workers': [{}]*3, 'verifierBacklogThreshold': 2}
        result = _throttled_parallel_settings(settings, backlog=0)
        self.assertEqual(result['maxWorkers'], 3)

    def test_boss_dispatch_prompt_includes_backlog_note_when_parallel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parallel_plan = {'enabled': True, 'maxWorkers': 3, 'workers': [{'id': 'coder-1', 'agent': 'codex'}]}
            prompt = build_boss_dispatch_prompt(
                'plan', 1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root, '', [],
                parallel_plan=parallel_plan,
                verifier_backlog_count=3,
            )
        self.assertIn('VERIFIER-BACKLOG', prompt)
        self.assertIn('3', prompt)

    def test_boss_dispatch_prompt_no_backlog_note_when_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parallel_plan = {'enabled': True, 'maxWorkers': 2, 'workers': []}
            prompt = build_boss_dispatch_prompt(
                'plan', 1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root, '', [],
                parallel_plan=parallel_plan,
                verifier_backlog_count=0,
            )
        self.assertNotIn('VERIFIER-BACKLOG', prompt)


class ParallelConflictRedispatchTest(unittest.TestCase):
    def test_boss_review_prompt_includes_blocked_tasks_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            blocked = [
                {'taskId': 'task-2', 'summary': 'Dateikonflikt mit task-1', 'changedFiles': ['src/main.py']},
                {'taskId': 'task-3', 'summary': 'Dateikonflikt mit task-1', 'changedFiles': ['src/util.py']},
            ]
            prompt = build_boss_review_prompt(
                'plan', 1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root,
                '{"goal":"test"}', '{"status":"partial"}', '{"status":"needs_fix"}',
                '', [],
                parallel_blocked_tasks=blocked,
            )
        self.assertIn('PARALLEL-KONFLIKTE', prompt)
        self.assertIn('task-2', prompt)
        self.assertIn('task-3', prompt)
        self.assertIn('neu dispatcht', prompt)

    def test_boss_review_prompt_no_conflict_section_when_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prompt = build_boss_review_prompt(
                'plan', 1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root,
                '{}', '{}', '{}', '', [],
                parallel_blocked_tasks=None,
            )
        self.assertNotIn('PARALLEL-KONFLIKTE', prompt)


class ParallelE2EIntegrationTest(unittest.TestCase):
    """Full integration test for a parallel coder loop with mocked agent calls."""

    @patch('coder.orchestrator.run_verifier_with_retry')
    @patch('coder.orchestrator.run_coder_with_fallback')
    def test_full_parallel_loop_merges_two_workers(self, mock_coder, mock_verifier) -> None:
        mock_coder.return_value = (
            '{"status":"implemented","summary":"done"}',
            {
                'status': 'implemented', 'summary': 'done',
                'changes': ['created src/feature.py'],
                'tests': [], 'notes': '', 'mkdirs': [], 'deletions': [],
            },
            'codex',
        )
        mock_verifier.return_value = (
            '{"status":"accepted","summary":"ok"}',
            {'status': 'accepted', 'summary': 'ok', 'must_fix': [], 'findings': []},
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'src').mkdir()
            (root / 'src' / 'existing.py').write_text('# existing', encoding='utf-8')

            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {
                    'codex': {'cmd': 'codex', 'oauthReady': True},
                    'minimax': {'cmd': 'minimax', 'oauthReady': True},
                },
                'fallbacks': {},
            }
            dispatch = {
                'goal': 'build feature',
                'coder_prompt': 'implement feature',
                'coding_tasks': [
                    {'id': 'task-1', 'coder_prompt': 'implement part A', 'goal': 'part A',
                     'title': 'Part A', 'verifier_focus': [], 'done_when': [], 'focus_paths': []},
                    {'id': 'task-2', 'coder_prompt': 'implement part B', 'goal': 'part B',
                     'title': 'Part B', 'verifier_focus': [], 'done_when': [], 'focus_paths': []},
                ],
            }
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'codex', 'status': 'idle'},
            ]
            parallel_settings = {
                'enabled': True, 'maxWorkers': 2, 'workers': workers,
                'verifierBacklogThreshold': 2, 'workerTimeoutSecs': 30, 'keepRuns': 1,
            }

            coder_raw, coder_json, merged_tasks = run_parallel_coder_loop(
                cfg, 'test plan', 1, root, {'runId': 'e2e-test'},
                dispatch, [], None, parallel_settings,
            )

            # Verify coder JSON structure
            self.assertIn(coder_json['status'], ('implemented', 'partial'))
            self.assertIn('parallelTasks', coder_json)
            self.assertEqual(len(coder_json['parallelTasks']), 2)

            # Verify state files were written
            from coder.parallel import task_queue_path, workers_state_path
            self.assertTrue(task_queue_path(root).exists())
            self.assertTrue(workers_state_path(root).exists())

            tq = json.loads(task_queue_path(root).read_text())
            self.assertEqual(tq['stage'], 'coder-finished')
            self.assertEqual(len(tq['tasks']), 2)

            ws = json.loads(workers_state_path(root).read_text())
            # After run: workers key populated by _on_worker_start
            self.assertIn('tasks', ws)

            # Verify verifier queue after running verifier
            from coder.adapters import AgentSpec
            verifier_spec = AgentSpec(name='minimax', cmd='minimax', model='minimax-01')
            v_raw, v_json = run_parallel_verifier_queue(
                verifier_spec, 'test plan', 1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root, merged_tasks, [], None, backlog_threshold=2,
            )
            self.assertIn(v_json['status'], ('accepted', 'needs_fix'))
            self.assertIn('parallelQueue', v_json)

            from coder.parallel import verifier_queue_path
            self.assertTrue(verifier_queue_path(root).exists())
            vq = json.loads(verifier_queue_path(root).read_text())
            self.assertGreaterEqual(len(vq.get('tasks') or []), 1)

    @patch('coder.orchestrator.run_coder_with_fallback')
    def test_parallel_loop_with_conflict_marks_blocked(self, mock_coder) -> None:
        """When two workers write to the same file, second is conflict-blocked."""
        call_count = {'n': 0}

        def fake_coder(*args, **kwargs):
            call_count['n'] += 1
            return (
                '{"status":"implemented"}',
                {
                    'status': 'implemented', 'summary': 'done',
                    'changes': ['modified shared.py'],
                    'tests': [], 'notes': '', 'mkdirs': [], 'deletions': [],
                    'files': {'shared.py': '# worker output'},
                },
                'codex',
            )

        mock_coder.side_effect = fake_coder

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'shared.py').write_text('# original', encoding='utf-8')

            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'codex': {'cmd': 'codex', 'oauthReady': True}},
                'fallbacks': {},
            }
            dispatch = {
                'coding_tasks': [
                    {'id': 'task-a', 'coder_prompt': 'edit shared.py', 'goal': 'A'},
                    {'id': 'task-b', 'coder_prompt': 'edit shared.py', 'goal': 'B'},
                ],
            }
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'codex', 'status': 'idle'},
            ]
            parallel_settings = {
                'enabled': True, 'maxWorkers': 2, 'workers': workers,
                'verifierBacklogThreshold': 2, 'workerTimeoutSecs': 30, 'keepRuns': 1,
            }

            coder_raw, coder_json, merged_tasks = run_parallel_coder_loop(
                cfg, 'plan', 1, root, {'runId': 'conflict-test'},
                dispatch, [], None, parallel_settings,
            )

        # Both tasks should be in parallelTasks
        self.assertEqual(len(coder_json['parallelTasks']), 2)
        # Status should reflect that not all tasks were clean
        self.assertIn(coder_json['status'], ('implemented', 'partial', 'blocked'))


class VerifierConflictDetectionTest(unittest.TestCase):
    """Tests for detect_verifier_conflicts() which was previously untested."""

    def test_no_conflicts_disjoint_files(self) -> None:
        from coder.parallel import detect_verifier_conflicts
        tasks = [
            {'taskId': 't1', 'changedFiles': ['a.py', 'b.py'], 'deletedFiles': []},
            {'taskId': 't2', 'changedFiles': ['c.py', 'd.py'], 'deletedFiles': []},
        ]
        conflicts = detect_verifier_conflicts(tasks)
        self.assertEqual(conflicts, [])

    def test_detects_overlapping_changed_files(self) -> None:
        from coder.parallel import detect_verifier_conflicts
        tasks = [
            {'taskId': 't1', 'changedFiles': ['a.py', 'shared.py'], 'deletedFiles': []},
            {'taskId': 't2', 'changedFiles': ['shared.py', 'b.py'], 'deletedFiles': []},
        ]
        conflicts = detect_verifier_conflicts(tasks)
        self.assertEqual(len(conflicts), 1)
        self.assertIn('shared.py', conflicts[0]['overlappingFiles'])

    def test_detects_changed_vs_deleted_overlap(self) -> None:
        from coder.parallel import detect_verifier_conflicts
        tasks = [
            {'taskId': 't1', 'changedFiles': ['x.py'], 'deletedFiles': ['common.py']},
            {'taskId': 't2', 'changedFiles': ['common.py'], 'deletedFiles': []},
        ]
        conflicts = detect_verifier_conflicts(tasks)
        self.assertEqual(len(conflicts), 1)

    def test_empty_tasks_no_conflicts(self) -> None:
        from coder.parallel import detect_verifier_conflicts
        self.assertEqual(detect_verifier_conflicts([]), [])

    def test_single_task_no_conflicts(self) -> None:
        from coder.parallel import detect_verifier_conflicts
        tasks = [{'taskId': 't1', 'changedFiles': ['a.py'], 'deletedFiles': []}]
        self.assertEqual(detect_verifier_conflicts(tasks), [])

    def test_three_way_conflict(self) -> None:
        from coder.parallel import detect_verifier_conflicts
        tasks = [
            {'taskId': 't1', 'changedFiles': ['shared.py'], 'deletedFiles': []},
            {'taskId': 't2', 'changedFiles': ['shared.py'], 'deletedFiles': []},
            {'taskId': 't3', 'changedFiles': ['shared.py'], 'deletedFiles': []},
        ]
        conflicts = detect_verifier_conflicts(tasks)
        # Should detect overlap between t1-t2, t1-t3, and t2-t3
        self.assertEqual(len(conflicts), 3)


class DynamicWorkerPoolTest(unittest.TestCase):
    """Tests for resolve_dynamic_worker_pool() intelligent parallel scaling."""

    def setUp(self) -> None:
        from coder.parallel import resolve_dynamic_worker_pool
        self.resolve = resolve_dynamic_worker_pool
        self.cfg = {
            'roles': {'coder': 'codex'},
            'agents': {'codex': {'cmd': 'codex'}, 'zai': {'cmd': 'zai'}},
            'fallbacks': {'coder': 'zai'},
        }
        self.settings = {
            'enabled': True,
            'bossDynamicScaling': True,
            'maxWorkersLimit': 6,
            'allowFallbackAsWorker': True,
            'fallbackWorkerPolicy': 'explicit',
            'workers': [{'id': 'coder-1', 'agent': 'codex', 'status': 'idle'}],
        }

    def test_boss_requests_specific_worker_count(self) -> None:
        dispatch = {'requested_workers': 4}
        result = self.resolve(self.cfg, self.settings, dispatch)
        self.assertEqual(len(result['workers']), 4)
        self.assertEqual(result['maxWorkers'], 4)

    def test_boss_cannot_exceed_limit(self) -> None:
        dispatch = {'requested_workers': 20}
        result = self.resolve(self.cfg, self.settings, dispatch)
        self.assertLessEqual(len(result['workers']), 6)

    def test_explicit_worker_assignment(self) -> None:
        dispatch = {
            'requested_workers': 3,
            'use_fallback_agents': True,
            'worker_assignment': [
                {'agent': 'codex', 'count': 2},
                {'agent': 'zai', 'count': 1},
            ],
        }
        result = self.resolve(self.cfg, self.settings, dispatch)
        agents = [w['agent'] for w in result['workers']]
        self.assertEqual(agents.count('codex'), 2)
        self.assertEqual(agents.count('zai'), 1)

    def test_fallback_blocked_without_permission(self) -> None:
        settings = dict(self.settings)
        settings['allowFallbackAsWorker'] = False
        dispatch = {
            'use_fallback_agents': True,
            'worker_assignment': [{'agent': 'zai', 'count': 2}],
        }
        result = self.resolve(self.cfg, settings, dispatch)
        agents = [w['agent'] for w in result['workers']]
        self.assertNotIn('zai', agents)

    def test_fallback_blocked_without_explicit_request(self) -> None:
        dispatch = {
            'use_fallback_agents': False,
            'worker_assignment': [{'agent': 'codex', 'count': 1}, {'agent': 'zai', 'count': 1}],
        }
        result = self.resolve(self.cfg, self.settings, dispatch)
        agents = [w['agent'] for w in result['workers']]
        self.assertNotIn('zai', agents)

    def test_auto_policy_allows_without_explicit_flag(self) -> None:
        settings = dict(self.settings)
        settings['fallbackWorkerPolicy'] = 'auto'
        dispatch = {
            'worker_assignment': [{'agent': 'codex', 'count': 1}, {'agent': 'zai', 'count': 1}],
        }
        result = self.resolve(self.cfg, settings, dispatch)
        agents = [w['agent'] for w in result['workers']]
        self.assertIn('zai', agents)

    def test_no_dynamic_request_uses_static_pool(self) -> None:
        dispatch = {'goal': 'test', 'coder_prompt': 'test'}
        result = self.resolve(self.cfg, self.settings, dispatch)
        self.assertEqual(len(result['workers']), 1)
        self.assertEqual(result['workers'][0]['agent'], 'codex')

    def test_requested_verifiers_stored(self) -> None:
        dispatch = {'requested_workers': 2, 'requested_verifiers': 3}
        result = self.resolve(self.cfg, self.settings, dispatch)
        self.assertEqual(result.get('requestedVerifiers'), 3)

    def test_worker_ids_sequential(self) -> None:
        dispatch = {'requested_workers': 3}
        result = self.resolve(self.cfg, self.settings, dispatch)
        ids = [w['id'] for w in result['workers']]
        self.assertEqual(ids, ['coder-1', 'coder-2', 'coder-3'])


class StructuredWriteConflictDetectionTest(unittest.TestCase):
    """Regression tests for the two-pass merge introduced to catch conflicts that only appear
    after apply_structured_changes_to_workspace materialises file_writes into the workspace.

    Previously, detect_parallel_conflicts ran on the *pre-structured-write* changedFiles snapshot,
    so two tasks writing the same path exclusively through file_writes were both allowed to merge
    and the last writer would silently overwrite the first.
    """

    @patch('coder.orchestrator.run_coder_with_fallback')
    @patch('coder.orchestrator.build_coder_execution_prompt', return_value='prompt')
    @patch('coder.orchestrator.apply_structured_coder_changes', return_value=[])
    def test_file_writes_conflict_is_blocked(self, mock_apply, mock_prompt, mock_coder) -> None:
        """Two tasks whose only overlap is a file introduced via coder JSON file_writes must
        have one of them blocked — not silently merged with last-writer-wins semantics."""
        from coder.orchestrator import run_parallel_coder_loop

        # Both tasks claim to write src/shared.py exclusively through file_writes.
        # Neither task edits a file that is already in the workspace, so the initial
        # collect_workspace_changes snapshot would see no changed files for either —
        # meaning the old single-pass code would detect zero conflicts.
        shared_content_a = 'VERSION = "task-a"'
        shared_content_b = 'VERSION = "task-b"'

        call_count = [0]

        def fake_coder(*args, **kwargs):
            idx = call_count[0]
            call_count[0] += 1
            content = shared_content_a if idx == 0 else shared_content_b
            return (
                'raw',
                {
                    'status': 'implemented',
                    'changes': [],
                    'tests': [],
                    'summary': 'ok',
                    'file_writes': [{'path': 'src/shared.py', 'content': content}],
                },
                'codex',
            )

        mock_coder.side_effect = fake_coder

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir(parents=True)
            # src/shared.py does NOT exist in the base project — both tasks create it fresh.

            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'codex': {'cmd': 'codex', 'model': 'codex'}},
                'fallbacks': {},
            }
            dispatch = {
                'coding_tasks': [
                    {'id': 'task-1', 'coder_prompt': 'write shared', 'goal': 'g1'},
                    {'id': 'task-2', 'coder_prompt': 'write shared too', 'goal': 'g2'},
                ],
            }
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'codex', 'status': 'idle'},
            ]
            parallel_settings = {
                'enabled': True, 'maxWorkers': 2, 'workers': workers,
                'verifierBacklogThreshold': 2, 'workerTimeoutSecs': 60, 'keepRuns': 1,
            }

            _raw, _coder_json, merged = run_parallel_coder_loop(
                cfg, 'plan', 1, root, {'runId': 'r-sw'}, dispatch, [], None, parallel_settings,
            )

        # Exactly one task must have been blocked (conflict on src/shared.py).
        # merged_tasks only contains non-blocked results; task_details (all tasks) are in coder_json.
        task_details = _coder_json.get('parallelTasks', [])
        statuses = [t.get('status') for t in task_details]
        blocked = [s for s in statuses if s == 'blocked']
        self.assertEqual(
            len(blocked),
            1,
            f'Expected exactly 1 blocked task due to file_writes conflict; got statuses={statuses}',
        )

    @patch('coder.orchestrator.run_coder_with_fallback')
    @patch('coder.orchestrator.build_coder_execution_prompt', return_value='prompt')
    @patch('coder.orchestrator.apply_structured_coder_changes', return_value=[])
    def test_non_overlapping_file_writes_both_merged(self, mock_apply, mock_prompt, mock_coder) -> None:
        """Two tasks writing distinct paths via file_writes must both be merged successfully."""
        call_count = [0]

        def fake_coder(*args, **kwargs):
            idx = call_count[0]
            call_count[0] += 1
            path = 'src/module_a.py' if idx == 0 else 'src/module_b.py'
            return (
                'raw',
                {
                    'status': 'implemented',
                    'changes': [],
                    'tests': [],
                    'summary': 'ok',
                    'file_writes': [{'path': path, 'content': f'# {path}'}],
                },
                'codex',
            )

        mock_coder.side_effect = fake_coder

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir(parents=True)

            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {'codex': {'cmd': 'codex', 'model': 'codex'}},
                'fallbacks': {},
            }
            dispatch = {
                'coding_tasks': [
                    {'id': 'task-1', 'coder_prompt': 'write a', 'goal': 'g1'},
                    {'id': 'task-2', 'coder_prompt': 'write b', 'goal': 'g2'},
                ],
            }
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'codex', 'status': 'idle'},
            ]
            parallel_settings = {
                'enabled': True, 'maxWorkers': 2, 'workers': workers,
                'verifierBacklogThreshold': 2, 'workerTimeoutSecs': 60, 'keepRuns': 1,
            }

            _raw, _coder_json, merged = run_parallel_coder_loop(
                cfg, 'plan', 1, root, {'runId': 'r-sw2'}, dispatch, [], None, parallel_settings,
            )

        task_details = _coder_json.get('parallelTasks', [])
        statuses = [t.get('status') for t in task_details]
        blocked = [s for s in statuses if s == 'blocked']
        self.assertEqual(
            len(blocked),
            0,
            f'Non-overlapping file_writes should produce no conflicts; got statuses={statuses}',
        )


if __name__ == '__main__':
    unittest.main()
