import tempfile
import unittest
from pathlib import Path

from coder.parallel import (
    detect_parallel_conflicts,
    normalize_dispatch_tasks,
    normalize_parallel_config,
    parse_worker_spec,
    resolve_worker_pool,
    write_parallel_json,
)
from coder.orchestrator import parallel_runtime_snapshot


class ParallelHelpersTest(unittest.TestCase):
    def test_parse_worker_spec_supports_count_prefix(self) -> None:
        self.assertEqual(parse_worker_spec('3xcodex,2xzai'), ['codex', 'codex', 'codex', 'zai', 'zai'])

    def test_normalize_parallel_config_adds_defaults(self) -> None:
        cfg = normalize_parallel_config({})
        self.assertIn('parallel', cfg)
        self.assertFalse(cfg['parallel']['enabled'])
        self.assertEqual(cfg['parallel']['maxWorkers'], 1)

    def test_resolve_worker_pool_uses_override_and_enables_multi_worker(self) -> None:
        cfg = {
            'roles': {'coder': 'codex'},
            'parallel': {'enabled': True, 'maxWorkers': 4, 'workers': []},
        }
        pool = resolve_worker_pool(cfg, override_workers='codex,zai,codex', override_max=3)
        self.assertTrue(pool['enabled'])
        self.assertEqual([item['agent'] for item in pool['workers']], ['codex', 'zai', 'codex'])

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

    def test_detect_parallel_conflicts_marks_overlapping_paths(self) -> None:
        results = [
            {'taskId': 'a', 'changedFiles': ['coder/orchestrator.py'], 'deletedFiles': []},
            {'taskId': 'b', 'changedFiles': ['README.md', 'coder/orchestrator.py'], 'deletedFiles': []},
        ]
        conflicts = detect_parallel_conflicts(results)
        self.assertEqual(conflicts[0]['taskId'], 'b')
        self.assertIn('coder/orchestrator.py', conflicts[0]['paths'])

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


if __name__ == '__main__':
    unittest.main()
