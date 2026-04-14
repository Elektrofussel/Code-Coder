"""Tests for Code-Coder WebUI Orchestrator routes."""

import json
from pathlib import Path
from unittest.mock import Mock, patch
import pytest


@pytest.fixture
def client():
    """Create a test client for the Flask app."""
    from coder.webui.server import create_app
    from coder.webui.routes.orchestrator import _invalidate_supervisor_status_cache, _run_state

    app = create_app()
    app.config['TESTING'] = True
    app.config['DEBUG'] = False

    _run_state.reset_state()
    _invalidate_supervisor_status_cache()
    with app.test_client() as client:
        yield client
    _run_state.reset_state()
    _invalidate_supervisor_status_cache()


@pytest.fixture
def registered_project(tmp_path):
    """Register a temp project as active."""
    from coder.webui.services.project_registry import get_registry

    project_dir = tmp_path / "orch_project"
    project_dir.mkdir()
    (project_dir / "Projekt.md").write_text("# Test Project\n", encoding="utf-8")

    registry = get_registry()
    project = registry.add_project("Orchestrator Project", str(project_dir))
    registry.set_active_project(project["id"])

    yield project

    try:
        registry.remove_project(project["id"])
    except Exception:
        pass
    registry.set_active_project(None)


class TestOrchestratorAPI:
    """Test orchestrator API endpoints."""

    def test_get_status_idle(self, client):
        """Test GET /api/orchestrator/status returns idle status."""
        response = client.get('/api/orchestrator/status')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'status' in data['data']

    def test_run_without_project_returns_400(self, client):
        """Test POST /api/orchestrator/run without project returns 400."""
        response = client.post('/api/orchestrator/run')
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data

    def test_get_logs(self, client):
        """Test GET /api/orchestrator/logs returns logs."""
        response = client.get('/api/orchestrator/logs')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'logs' in data['data']

    def test_get_logs_with_lines_param(self, client):
        """Test GET /api/orchestrator/logs with lines parameter."""
        response = client.get('/api/orchestrator/logs?lines=50')
        assert response.status_code == 200

    def test_get_history_without_project_returns_400(self, client):
        """Test GET /api/orchestrator/history without project returns 400."""
        response = client.get('/api/orchestrator/history')
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False

    @patch('coder.webui.routes.orchestrator._pid_alive', return_value=True)
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_get_status_uses_supervisor_state(self, snapshot_mock, reconcile_mock, pid_alive_mock, client, registered_project):
        """Status should reflect persisted supervisor/runtime state."""
        snapshot_mock.return_value = {
            'state': {'status': 'running', 'runPid': 1234, 'runId': 'run-1'},
            'run': {'startedAt': '2026-04-08T12:00:00', 'runId': 'run-1'},
            'pause': {},
        }

        response = client.get(f"/api/orchestrator/status?project={registered_project['id']}")
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert data['data']['status'] == 'running'
        assert data['data']['source'] == 'supervisor'
        assert data['data']['projectId'] == registered_project['id']

    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_get_status_caches_supervisor_state(self, snapshot_mock, reconcile_mock, client, registered_project):
        """Repeated status polls should reuse a short-lived supervisor cache."""
        snapshot_mock.return_value = {
            'state': {'status': 'idle', 'runPid': 0, 'runId': 'run-cache'},
            'run': {'runId': 'run-cache'},
            'pause': {},
        }

        first = client.get(f"/api/orchestrator/status?project={registered_project['id']}")
        second = client.get(f"/api/orchestrator/status?project={registered_project['id']}")

        assert first.status_code == 200
        assert second.status_code == 200
        reconcile_mock.assert_not_called()
        snapshot_mock.assert_called_once()

    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_get_status_prefers_live_memory_state(self, snapshot_mock, client, registered_project):
        """Live WebUI-run state should override stale supervisor idle snapshots."""
        from coder.webui.routes.orchestrator import _run_state, OrchestratorStatus

        process = Mock()
        process.poll.return_value = None
        _run_state.reset_state()
        _run_state.set_running(registered_project['id'], registered_project['path'], 123.0)
        _run_state.set_process(process)

        snapshot_mock.return_value = {
            'state': {'status': 'idle', 'runPid': 0},
            'run': {},
            'pause': {},
        }
        response = client.get(f"/api/orchestrator/status?project={registered_project['id']}")
        data = response.get_json()

        assert response.status_code == 200
        assert data['data']['status'] == OrchestratorStatus.RUNNING.value
        assert data['data']['source'] == 'memory'
        snapshot_mock.assert_not_called()

    def test_get_logs_reads_runtime_log_files(self, client, registered_project):
        """Logs endpoint should fall back to persisted runtime logs."""
        root = Path(registered_project["path"])
        coder_dir = root / ".coder"
        coder_dir.mkdir(parents=True, exist_ok=True)
        (coder_dir / "boss_live.log").write_text("boss line\n", encoding="utf-8")
        (coder_dir / "coder_live.log").write_text("coder line\n", encoding="utf-8")
        (coder_dir / "verifier_live.log").write_text("verifier line\n", encoding="utf-8")

        response = client.get(f"/api/orchestrator/logs?project={registered_project['id']}&lines=10")
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert data['data']['source'] == 'runtime'
        assert any('boss line' in line for line in data['data']['logs'])
        assert any('coder line' in line for line in data['data']['logs'])

    @patch('coder.webui.routes.orchestrator.threading.Thread')
    @patch('coder.webui.routes.orchestrator._run_coder_process')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    def test_start_run_builds_default_cli_args(
        self,
        reconcile_mock,
        snapshot_mock,
        run_process_mock,
        thread_mock,
        client,
        registered_project,
    ):
        """WebUI start should launch a concrete `coder run` command, not bare `coder`."""
        snapshot_mock.return_value = {
            'state': {'status': 'idle', 'runPid': 0},
            'run': {},
            'pause': {},
        }
        process = Mock()
        process.poll.return_value = None
        process.stdout = None
        run_process_mock.return_value = process
        thread_mock.return_value.start = Mock()

        response = client.post(
            f"/api/orchestrator/run?project={registered_project['id']}",
            json={'maxLoops': 2, 'parallel': True, 'maxParallel': 3, 'workers': 'codex,zai'},
        )
        assert response.status_code == 201

        run_process_mock.assert_called_once()
        args = run_process_mock.call_args.args[1]
        assert args[:2] == ['run', '--no-live']
        assert '--project' in args
        assert '--max-loops' in args
        assert '2' in args
        assert '--parallel' in args
        assert '--max-parallel' in args
        assert '3' in args
        assert '--workers' in args
        assert 'codex,zai' in args
        snapshot_mock.assert_called()

    @patch('coder.webui.routes.orchestrator.threading.Thread')
    @patch('coder.webui.routes.orchestrator._run_coder_process')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    def test_start_run_persists_supervisor_state(
        self,
        reconcile_mock,
        snapshot_mock,
        run_process_mock,
        thread_mock,
        client,
        registered_project,
    ):
        """Starting via WebUI should persist supervisor state immediately."""
        snapshot_mock.return_value = {
            'state': {'status': 'idle', 'runPid': 0},
            'run': {},
            'pause': {},
        }
        process = Mock()
        process.poll.return_value = None
        process.stdout = None
        run_process_mock.return_value = process
        thread_mock.return_value.start = Mock()

        response = client.post(f"/api/orchestrator/run?project={registered_project['id']}", json={})
        assert response.status_code == 201
        assert snapshot_mock.call_count >= 2

    @patch('coder.webui.routes.orchestrator._capture_startup_failure')
    @patch('coder.webui.routes.orchestrator._start_monitor_thread')
    @patch('coder.webui.routes.orchestrator._run_coder_process')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    def test_start_run_surfaces_immediate_bootstrap_failure(
        self,
        reconcile_mock,
        snapshot_mock,
        run_process_mock,
        monitor_mock,
        capture_failure_mock,
        client,
        registered_project,
    ):
        """Immediate child-process failures should not be reported as successful starts."""
        snapshot_mock.return_value = {
            'state': {'status': 'idle', 'runPid': 0},
            'run': {},
            'pause': {},
        }
        process = Mock()
        process.stdout = None
        run_process_mock.return_value = process
        capture_failure_mock.return_value = (
            True,
            {
                'success': False,
                'error': 'AI Control Center nicht eingerichtet.',
                'data': {'status': 'error', 'logs': ['AI Control Center nicht eingerichtet.']},
            },
        )

        response = client.post(f"/api/orchestrator/run?project={registered_project['id']}", json={})
        assert response.status_code == 500
        data = response.get_json()
        assert data['success'] is False
        assert 'AI Control Center' in data['error']

    @patch('coder.webui.routes.orchestrator._pid_alive', return_value=True)
    @patch('coder.webui.routes.orchestrator.request_pause_run')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_pause_run_uses_persisted_runtime(self, snapshot_mock, reconcile_mock, pause_mock, pid_alive_mock, client, registered_project):
        """Pause should use persisted runtime state instead of only in-memory state."""
        snapshot_mock.return_value = {
            'state': {'status': 'running', 'runPid': 2222},
            'run': {'runId': 'run-2'},
            'pause': {},
        }
        pause_mock.return_value = {'requestedAt': 'now', 'reason': 'pause requested via webui'}

        response = client.post(f"/api/orchestrator/pause?project={registered_project['id']}")
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert data['data']['status'] == 'pause-requested'
        pause_mock.assert_called_once()

    @patch('coder.webui.routes.orchestrator.threading.Thread')
    @patch('coder.webui.routes.orchestrator._run_coder_process')
    @patch('coder.webui.routes.orchestrator.load_current_run')
    @patch('coder.webui.routes.orchestrator.clear_pause_request')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_resume_run_starts_resume_process(
        self,
        snapshot_mock,
        reconcile_mock,
        clear_pause_mock,
        load_current_mock,
        run_process_mock,
        thread_mock,
        client,
        registered_project,
    ):
        """Resume should spawn a real `coder resume` process for paused runtime."""
        snapshot_mock.return_value = {
            'state': {'status': 'paused', 'runPid': 0},
            'run': {'runId': 'run-3'},
            'pause': {'requested': True},
        }
        load_current_mock.return_value = {'maxLoops': 2}
        process = Mock()
        process.poll.return_value = None
        process.stdout = None
        run_process_mock.return_value = process
        thread_mock.return_value.start = Mock()

        response = client.post(f"/api/orchestrator/resume?project={registered_project['id']}")
        assert response.status_code == 200

        run_process_mock.assert_called_once_with(registered_project['path'], ['resume', '--no-live', '--max-loops', '2'])

    @patch('coder.webui.routes.orchestrator.threading.Thread')
    @patch('coder.webui.routes.orchestrator._run_coder_process')
    @patch('coder.webui.routes.orchestrator.load_current_run')
    @patch('coder.webui.routes.orchestrator.clear_pause_request')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_resumeable_run_starts_recover_process(
        self,
        snapshot_mock,
        reconcile_mock,
        clear_pause_mock,
        load_current_mock,
        run_process_mock,
        thread_mock,
        client,
        registered_project,
    ):
        """Resumeable runtimes should use the recover CLI path."""
        snapshot_mock.return_value = {
            'state': {'status': 'resumeable', 'runPid': 0},
            'run': {'runId': 'run-3'},
            'pause': {'requested': False},
            'resume': {'resumeable': True},
        }
        load_current_mock.return_value = {'maxLoops': 2}
        process = Mock()
        process.poll.return_value = None
        process.stdout = None
        run_process_mock.return_value = process
        thread_mock.return_value.start = Mock()

        response = client.post(f"/api/orchestrator/resume?project={registered_project['id']}")
        assert response.status_code == 200

        payload = response.get_json()
        assert payload['message'] == 'Orchestrator recovery started'
        run_process_mock.assert_called_once_with(registered_project['path'], ['recover', '--no-live', '--max-loops', '2'])

    @patch('coder.webui.routes.orchestrator._pid_alive', return_value=True)
    @patch('coder.webui.routes.orchestrator.stop_active_run')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_stop_run_uses_runtime_cleanup_when_no_local_process(self, snapshot_mock, reconcile_mock, stop_mock, pid_alive_mock, client, registered_project):
        """Stop should terminate active runtime even if Flask did not start it."""
        snapshot_mock.return_value = {
            'state': {'status': 'running', 'runPid': 9999},
            'run': {'runId': 'run-4'},
            'pause': {},
        }

        response = client.post(f"/api/orchestrator/stop?project={registered_project['id']}")
        assert response.status_code == 200
        payload = response.get_json()
        assert payload['data']['status'] == 'stopping'
        assert payload['data']['stopRequested'] is True
        assert payload['data']['previousStatus'] == 'running'
        stop_mock.assert_called_once()

    @patch('coder.webui.routes.orchestrator._pid_alive', return_value=True)
    @patch('coder.webui.routes.orchestrator.load_current_run')
    @patch('coder.webui.routes.orchestrator.clear_pause_request')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    @patch('coder.webui.routes.orchestrator._run_coder_process')
    def test_resume_run_does_not_spawn_new_process_when_pid_alive(
        self,
        run_process_mock,
        snapshot_mock,
        reconcile_mock,
        clear_pause_mock,
        load_current_mock,
        pid_alive_mock,
        client,
        registered_project,
    ):
        """Resume should only clear pause when the original runtime PID is still alive."""
        snapshot_mock.return_value = {
            'state': {'status': 'paused', 'runPid': 3210},
            'run': {'runId': 'run-live'},
            'pause': {'requested': True},
        }
        load_current_mock.return_value = {'pid': 3210, 'maxLoops': 2}

        response = client.post(f"/api/orchestrator/resume?project={registered_project['id']}")
        assert response.status_code == 200
        run_process_mock.assert_not_called()

    @patch('coder.webui.routes.orchestrator.threading.Thread')
    @patch('coder.webui.routes.orchestrator._run_coder_process', side_effect=OSError('resume spawn failed'))
    @patch('coder.webui.routes.orchestrator.load_current_run')
    @patch('coder.webui.routes.orchestrator.clear_pause_request')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_resume_run_process_spawn_failure_resets_state(
        self,
        snapshot_mock,
        reconcile_mock,
        clear_pause_mock,
        load_current_mock,
        run_process_mock,
        thread_mock,
        client,
        registered_project,
    ):
        from coder.webui.routes.orchestrator import OrchestratorStatus, _run_state

        snapshot_mock.return_value = {
            'state': {'status': 'paused', 'runPid': 0},
            'run': {'runId': 'run-fail'},
            'pause': {'requested': True},
        }
        load_current_mock.return_value = {'pid': 0, 'maxLoops': 2}

        response = client.post(f"/api/orchestrator/resume?project={registered_project['id']}")

        assert response.status_code == 500
        payload = response.get_json()
        assert payload['success'] is False
        assert 'Failed to resume orchestrator' in payload['error']
        assert _run_state.status == OrchestratorStatus.ERROR
        assert _run_state.process is None
        thread_mock.assert_not_called()

    @patch('coder.webui.routes.orchestrator._pid_alive', return_value=True)
    @patch('coder.webui.routes.orchestrator.time.sleep', return_value=None)
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_stream_logs_uses_runtime_fallback(self, snapshot_mock, reconcile_mock, sleep_mock, pid_alive_mock, client, registered_project):
        """SSE log stream should fall back to persisted runtime logs for non-local runs."""
        root = Path(registered_project["path"])
        coder_dir = root / ".coder"
        coder_dir.mkdir(parents=True, exist_ok=True)
        (coder_dir / "boss_live.log").write_text("boss line\n", encoding="utf-8")

        calls = {"count": 0}

        def snapshot_side_effect(*args, **kwargs):
            calls["count"] += 1
            status = 'running' if calls["count"] == 1 else 'idle'
            return {
                'state': {'status': status, 'runPid': 4321 if status == 'running' else 0},
                'run': {'runId': 'run-stream'},
                'pause': {},
            }

        snapshot_mock.side_effect = snapshot_side_effect

        response = client.get(
            f"/api/orchestrator/logs/stream?project={registered_project['id']}",
            buffered=False,
        )

        chunks: list[str] = []
        for chunk in response.response:
            text = chunk.decode('utf-8')
            chunks.append(text)
            if '[DONE]' in text:
                break

        payload = ''.join(chunks)
        assert 'boss line' in payload
        assert '"type": "status"' in payload
        assert '[DONE]' in payload

    @patch('coder.webui.routes.orchestrator.subprocess.Popen')
    def test_run_coder_process_uses_orchestrator_module(self, popen_mock):
        """WebUI should spawn the repo-local orchestrator module directly."""
        from coder.webui.routes.orchestrator import _run_coder_process

        process = Mock()
        popen_mock.return_value = process

        _run_coder_process('/tmp/project', ['run', '--no-live'])

        cmd = popen_mock.call_args.args[0]
        assert cmd[:3] == [__import__('sys').executable, '-m', 'coder.orchestrator']

    @patch('coder.webui.routes.orchestrator.time.sleep', return_value=None)
    def test_capture_startup_failure_returns_error_payload(self, sleep_mock):
        """Immediate process exits should produce an error payload without deadlocking."""
        from coder.webui.routes.orchestrator import _capture_startup_failure, _run_state, OrchestratorStatus

        _run_state.reset_state()
        _run_state.status = OrchestratorStatus.ERROR
        _run_state.error_message = 'bootstrap failed'
        _run_state.add_log('bootstrap failed')

        process = Mock()
        process.poll.return_value = 1
        process.returncode = 1

        failed, payload = _capture_startup_failure(process)
        assert failed is True
        assert payload is not None
        assert payload['success'] is False
        assert 'bootstrap failed' in payload['error']

    @patch('coder.webui.routes.orchestrator.time.sleep', return_value=None)
    def test_capture_startup_failure_ignores_fast_success(self, sleep_mock):
        """A process that exits quickly with code 0 should not be treated as a startup failure."""
        from coder.webui.routes.orchestrator import _capture_startup_failure, _run_state

        _run_state.reset_state()
        process = Mock()
        process.poll.return_value = 0
        process.returncode = 0

        failed, payload = _capture_startup_failure(process)
        assert failed is False
        assert payload is None


class TestOrchestratorBlueprint:
    """Test orchestrator blueprint registration."""

    def test_blueprint_registered(self, client):
        """Test that the orchestrator blueprint is registered."""
        endpoints = [
            ('/api/orchestrator/status', 'GET'),
            ('/api/orchestrator/logs', 'GET'),
        ]

        for endpoint, method in endpoints:
            if method == 'GET':
                response = client.get(endpoint)
            else:
                response = client.post(endpoint)

            # Route should exist (not 404 from Flask routing)
            assert response.status_code != 404, f"Endpoint {endpoint} not found"
