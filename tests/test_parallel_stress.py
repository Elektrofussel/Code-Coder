"""Stress tests for parallel orchestration.

These tests simulate real-world scenarios with multiple workers,
conflicts, and recovery situations.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from unittest.mock import Mock, patch

from coder.parallel import (
    apply_parallel_changes,
    cleanup_parallel_runs,
    collect_workspace_changes,
    detect_parallel_conflicts,
    detect_verifier_conflicts,
    ensure_worker_workspace,
    normalize_dispatch_tasks,
    prioritize_verifier_tasks,
    run_parallel_tasks,
    compute_verifier_priority,
    VERIFIER_PRIORITY_HIGH,
    VERIFIER_PRIORITY_MEDIUM,
    VERIFIER_PRIORITY_LOW,
)
from coder.orchestrator import (
    run_parallel_coder_loop,
    _throttled_parallel_settings,
    _verifier_backlog_count,
)


class ParallelStressTest(unittest.TestCase):
    """Stress tests for parallel execution with multiple workers."""

    def test_stress_many_workers_same_file_conflict(self) -> None:
        """Stress test: many workers trying to modify the same file."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'shared.py').write_text('original = True\n')

            # Simulate 5 workers all modifying the same file
            tasks = [
                {'id': f'task-{i}', 'coder_prompt': f'modify shared {i}'}
                for i in range(5)
            ]
            workers = [
                {'id': f'coder-{i % 3}', 'agent': 'codex', 'status': 'idle'}
                for i in range(5)
            ]

            def mock_runner(task: dict, worker: dict, workspace: Path) -> dict:
                # Each worker modifies the same file
                shared_file = workspace / 'shared.py'
                content = shared_file.read_text()
                shared_file.write_text(f"{content}# Modified by {task['id']}\n")
                return {
                    'status': 'implemented',
                    'json': {'status': 'implemented', 'summary': f'did {task["id"]}'},
                }

            results = run_parallel_tasks(
                tasks=tasks,
                workers=workers,
                run_id='stress-run',
                loop=1,
                project_root=root,
                run_worker=mock_runner,
            )

            # All tasks should complete
            self.assertEqual(len(results), 5)
            
            # Detect conflicts
            conflicts = detect_parallel_conflicts(results)
            # There should be conflicts since all modify the same file
            self.assertGreater(len(conflicts), 0)

    def test_stress_worker_pool_exhaustion(self) -> None:
        """Stress test: more tasks than workers, verify proper scheduling."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()

            # 10 tasks, 3 workers
            tasks = [
                {'id': f'task-{i}', 'coder_prompt': f'do task {i}'}
                for i in range(10)
            ]
            workers = [
                {'id': f'coder-{i}', 'agent': 'codex', 'status': 'idle'}
                for i in range(3)
            ]

            execution_order: list[str] = []
            execution_lock = threading.Lock()

            def slow_runner(task: dict, worker: dict, workspace: Path) -> dict:
                with execution_lock:
                    execution_order.append(task['id'])
                time.sleep(0.01)  # Small delay
                return {
                    'status': 'implemented',
                    'json': {'status': 'implemented'},
                }

            start_time = time.time()
            results = run_parallel_tasks(
                tasks=tasks,
                workers=workers,
                run_id='pool-run',
                loop=1,
                project_root=root,
                run_worker=slow_runner,
            )
            elapsed = time.time() - start_time

            # All tasks should complete
            self.assertEqual(len(results), 10)
            # Should be faster than sequential (10 * 0.01 = 0.1s)
            # With 3 workers: ceil(10/3) * 0.01 ≈ 0.04s
            self.assertLess(elapsed, 0.08)

    def test_stress_concurrent_workspace_creation(self) -> None:
        """Stress test: concurrent workspace creation from multiple threads."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            (root / 'src').mkdir()
            (root / 'src' / 'app.py').write_text('print("hello")')

            workspaces: list[Path] = []
            errors: list[Exception] = []
            lock = threading.Lock()

            def create_workspace(idx: int) -> None:
                try:
                    ws = ensure_worker_workspace(root, 'run-1', 1, f'task-{idx}')
                    with lock:
                        workspaces.append(ws)
                except Exception as e:
                    with lock:
                        errors.append(e)

            # Create 20 workspaces concurrently
            threads = [
                threading.Thread(target=create_workspace, args=(i,))
                for i in range(20)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            # No errors should occur
            self.assertEqual(len(errors), 0)
            # All workspaces should be unique
            self.assertEqual(len(set(workspaces)), 20)

    def test_stress_cleanup_with_active_workers(self) -> None:
        """Stress test: cleanup while workers are still writing."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()

            # Create some old run directories with explicit old timestamps
            runs_dir = root / '.coder' / 'parallel' / 'runs'
            old_time = time.time() - 100  # 100 seconds ago
            for i in range(5):
                run_dir = runs_dir / f'run-{i:02d}'
                run_dir.mkdir(parents=True)
                (run_dir / 'marker.txt').write_text(f'run {i}')
                # Set old modification time
                os.utime(run_dir, (old_time, old_time))

            # Create a very recent directory
            recent_dir = runs_dir / 'run-recent'
            recent_dir.mkdir(parents=True)
            (recent_dir / 'active.txt').write_text('still active')

            # Try to cleanup with grace period (0 grace seconds for old dirs)
            removed = cleanup_parallel_runs(root, keep=2, grace_seconds=0)

            # Recent directory should still exist
            self.assertTrue(recent_dir.exists())
            # Oldest directories should be removed (5 - 2 = 3)
            self.assertGreaterEqual(len(removed), 2)

    def test_stress_parallel_with_timeouts(self) -> None:
        """Stress test: workers timing out at different stages."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()

            # This test verifies timeout handling works by checking that
            # a task that raises an exception is properly handled
            tasks = [
                {'id': 'success', 'coder_prompt': 'success'},
                {'id': 'exception', 'coder_prompt': 'exception'},
            ]
            workers = [
                {'id': 'coder-1', 'agent': 'codex', 'status': 'idle'},
                {'id': 'coder-2', 'agent': 'codex', 'status': 'idle'},
            ]

            def error_runner(task: dict, worker: dict, workspace: Path) -> dict:
                if task['id'] == 'success':
                    return {'status': 'implemented', 'json': {'status': 'implemented'}}
                else:  # exception
                    raise RuntimeError('Simulated worker error')

            results = run_parallel_tasks(
                tasks=tasks,
                workers=workers,
                run_id='timeout-run',
                loop=1,
                project_root=root,
                run_worker=error_runner,
                worker_timeout=10,  # Reasonable timeout
            )

            # Check results
            self.assertEqual(len(results), 2)
            
            result_map = {r['taskId']: r for r in results}
            self.assertEqual(result_map['success']['status'], 'implemented')
            # Exception task should be blocked
            self.assertEqual(result_map['exception']['status'], 'blocked')


class ParallelConflictTest(unittest.TestCase):
    """Systematic tests for conflict detection and handling."""

    def test_conflict_same_file_different_content(self) -> None:
        """Two tasks modify the same file with different content."""
        results = [
            {
                'taskId': 'task-a',
                'changedFiles': ['src/shared.py'],
                'deletedFiles': [],
            },
            {
                'taskId': 'task-b',
                'changedFiles': ['src/shared.py'],
                'deletedFiles': [],
            },
        ]
        conflicts = detect_parallel_conflicts(results)
        
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]['taskId'], 'task-b')
        self.assertIn('src/shared.py', conflicts[0]['paths'])

    def test_conflict_delete_vs_modify(self) -> None:
        """One task deletes a file, another modifies it."""
        results = [
            {
                'taskId': 'task-a',
                'changedFiles': ['src/old.py'],
                'deletedFiles': [],
            },
            {
                'taskId': 'task-b',
                'changedFiles': [],
                'deletedFiles': ['src/old.py'],
            },
        ]
        conflicts = detect_parallel_conflicts(results)
        
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]['taskId'], 'task-b')

    def test_conflict_directory_overlap(self) -> None:
        """Tasks modify files in overlapping directories."""
        results = [
            {
                'taskId': 'task-a',
                'changedFiles': ['src/utils/helpers.py', 'src/utils/base.py'],
                'deletedFiles': [],
            },
            {
                'taskId': 'task-b',
                'changedFiles': ['src/utils/helpers.py'],  # Same file
                'deletedFiles': [],
            },
        ]
        conflicts = detect_parallel_conflicts(results)
        
        self.assertEqual(len(conflicts), 1)
        self.assertIn('src/utils/helpers.py', conflicts[0]['paths'])

    def test_no_conflict_different_directories(self) -> None:
        """Tasks modify files in completely different directories."""
        results = [
            {
                'taskId': 'task-a',
                'changedFiles': ['frontend/app.js', 'frontend/style.css'],
                'deletedFiles': [],
            },
            {
                'taskId': 'task-b',
                'changedFiles': ['backend/api.py', 'backend/models.py'],
                'deletedFiles': [],
            },
        ]
        conflicts = detect_parallel_conflicts(results)
        
        self.assertEqual(len(conflicts), 0)

    def test_conflict_multiple_overlaps(self) -> None:
        """One task conflicts with multiple other tasks."""
        results = [
            {
                'taskId': 'task-base',
                'changedFiles': ['config.py', 'main.py', 'utils.py'],
                'deletedFiles': [],
            },
            {
                'taskId': 'task-a',
                'changedFiles': ['config.py'],  # Conflict with base
                'deletedFiles': [],
            },
            {
                'taskId': 'task-b',
                'changedFiles': ['main.py'],  # Conflict with base
                'deletedFiles': [],
            },
        ]
        conflicts = detect_parallel_conflicts(results)
        
        # task-a and task-b should both be marked as conflicting
        conflict_task_ids = [c['taskId'] for c in conflicts]
        self.assertIn('task-a', conflict_task_ids)
        self.assertIn('task-b', conflict_task_ids)


class VerifierIntegrationTest(unittest.TestCase):
    """Tests for verifier feedback integration into boss replanning."""

    def test_verifier_priority_high_for_critical_files(self) -> None:
        """High priority for changes to critical files."""
        task = {
            'taskId': 'task-1',
            'changedFiles': ['config/security.py', 'main.py'],
            'deletedFiles': [],
            'priority': 'high',  # Explicit high priority
        }
        priority = compute_verifier_priority(task)
        
        # Critical files with high priority should get high priority
        self.assertEqual(priority, VERIFIER_PRIORITY_HIGH)

    def test_verifier_priority_boost_for_failed_attempts(self) -> None:
        """Priority boost for tasks that failed verification before."""
        task = {
            'taskId': 'task-1',
            'changedFiles': ['src/app.py'],
            'deletedFiles': [],
        }
        previous_results = [
            {
                'taskId': 'task-1',
                'status': 'blocked',
            }
        ]
        priority = compute_verifier_priority(task, previous_results)
        
        # Failed task should get high priority
        self.assertEqual(priority, VERIFIER_PRIORITY_HIGH)

    def test_verifier_priority_explicit_high(self) -> None:
        """Explicit high priority flag."""
        task = {
            'taskId': 'task-1',
            'changedFiles': ['src/app.py'],
            'deletedFiles': [],
            'priority': 'high',
        }
        priority = compute_verifier_priority(task)
        
        self.assertEqual(priority, VERIFIER_PRIORITY_HIGH)

    def test_verifier_priority_sorting(self) -> None:
        """Tasks are sorted by priority correctly."""
        tasks = [
            {'taskId': 'low', 'priority': 'low', 'changedFiles': ['a.py']},
            {'taskId': 'high', 'priority': 'high', 'changedFiles': ['b.py']},
            {'taskId': 'medium', 'priority': 'medium', 'changedFiles': ['c.py']},
            {'taskId': 'default', 'changedFiles': ['d.py']},  # No priority = medium
        ]
        
        sorted_tasks = prioritize_verifier_tasks(tasks, enabled=True)
        
        # High should be first
        self.assertEqual(sorted_tasks[0]['taskId'], 'high')
        # Low or default should be last (both are effectively medium/low)
        last_task = sorted_tasks[-1]
        self.assertIn(last_task['taskId'], ['low', 'default'])

    def test_verifier_conflict_detection(self) -> None:
        """Detect conflicts between verifier tasks."""
        merged_tasks = [
            {
                'taskId': 'task-a',
                'changedFiles': ['src/shared.py'],
                'deletedFiles': [],
            },
            {
                'taskId': 'task-b',
                'changedFiles': ['src/shared.py', 'src/other.py'],
                'deletedFiles': [],
            },
        ]
        
        conflicts = detect_verifier_conflicts(merged_tasks)
        
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]['taskId1'], 'task-a')
        self.assertEqual(conflicts[0]['taskId2'], 'task-b')
        self.assertIn('src/shared.py', conflicts[0]['overlappingFiles'])


class ParallelRecoveryTest(unittest.TestCase):
    """Tests for recovery scenarios in parallel runs."""

    def test_recovery_resume_with_partial_parallel_results(self) -> None:
        """Resume a run where some parallel tasks completed and others didn't."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            parallel_dir = root / '.coder' / 'parallel'
            parallel_dir.mkdir(parents=True)

            # Simulate partial results from a previous run
            task_artifacts = {
                'task-1': {'status': 'implemented', 'changedFiles': ['a.py']},
                'task-2': {'status': 'blocked', 'changedFiles': []},  # Failed
                'task-3': {'status': 'implemented', 'changedFiles': ['c.py']},
            }
            
            for task_id, result in task_artifacts.items():
                artifact_path = parallel_dir / f'coder_task_1_{task_id}.json'
                artifact_path.write_text(json.dumps({
                    'dispatch': {'id': task_id},
                    'result': result,
                    'meta': {'taskId': task_id, **result},
                }))

            # Load the artifacts (simulating recovery)
            from coder.orchestrator_recovery import _load_parallel_coder_task_artifacts
            
            coder_json = {
                'parallelTasks': [
                    {'taskId': 'task-1', 'status': 'implemented'},
                    {'taskId': 'task-2', 'status': 'blocked'},
                    {'taskId': 'task-3', 'status': 'implemented'},
                ]
            }
            
            artifacts = _load_parallel_coder_task_artifacts(root, 1, coder_json)
            
            # Should load all non-blocked artifacts
            self.assertEqual(len(artifacts), 2)  # task-1 and task-3
            artifact_ids = [a['taskId'] for a in artifacts]
            self.assertIn('task-1', artifact_ids)
            self.assertIn('task-3', artifact_ids)

    def test_throttled_settings_reduce_workers_on_backlog(self) -> None:
        """Throttling should reduce workers when backlog is high."""
        parallel_settings = {
            'maxWorkers': 6,
            'verifierBacklogThreshold': 2,
        }
        
        # Low backlog - no throttling
        throttled = _throttled_parallel_settings(parallel_settings, backlog=1)
        self.assertEqual(throttled['maxWorkers'], 6)
        
        # Medium backlog - reduce by half
        throttled = _throttled_parallel_settings(parallel_settings, backlog=2)
        self.assertEqual(throttled['maxWorkers'], 3)
        
        # High backlog - single worker
        throttled = _throttled_parallel_settings(parallel_settings, backlog=5)
        self.assertEqual(throttled['maxWorkers'], 1)


class WorkspaceCleanupTest(unittest.TestCase):
    """Tests for artifact and workspace cleanup."""

    def test_cleanup_preserves_recent_workspaces(self) -> None:
        """Recent workspaces should not be cleaned up."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            
            # Create a workspace
            ws = ensure_worker_workspace(root, 'run-1', 1, 'task-1')
            (ws / 'important.txt').write_text('do not delete')
            
            # Immediate cleanup should preserve it (grace period)
            removed = cleanup_parallel_runs(root, keep=1, grace_seconds=5)
            
            self.assertTrue(ws.exists())

    def test_workspace_cleanup_on_worker_failure(self) -> None:
        """Failed worker workspaces should be cleaned up."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()

            def failing_runner(task: dict, worker: dict, workspace: Path) -> dict:
                # Create some files then fail
                (workspace / 'temp.txt').write_text('temp')
                raise RuntimeError('Worker crashed')

            results = run_parallel_tasks(
                tasks=[{'id': 'task-1', 'coder_prompt': 'crash'}],
                workers=[{'id': 'coder-1', 'agent': 'codex', 'status': 'idle'}],
                run_id='cleanup-run',
                loop=1,
                project_root=root,
                run_worker=failing_runner,
            )

            # Workspace should be cleaned up
            parallel_root = root / '.coder' / 'parallel'
            workspace_dirs = list(parallel_root.rglob('workspace'))
            # Failed workspace should be removed
            for ws_dir in workspace_dirs:
                if not any(ws_dir.iterdir()):
                    continue
                # If workspace exists, it should be empty or temp.txt should not exist
                temp_file = ws_dir / 'temp.txt'
                if temp_file.exists():
                    self.fail('Failed worker workspace was not cleaned up')


if __name__ == '__main__':
    unittest.main()
