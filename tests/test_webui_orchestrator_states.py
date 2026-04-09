"""Tests for WebUI Orchestrator routes with refined state model.

These tests verify that the WebUI correctly handles the canonical
orchestrator states and transitions.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock, patch
import pytest

from coder.orchestrator_status import (
    OrchestratorState,
    CONTROLLABLE_STATES,
    ACTIVE_STATES,
    RESUMABLE_STATES,
)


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


class TestOrchestratorStates:
    """Test canonical state handling in WebUI."""

    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    @patch('coder.webui.routes.orchestrator._pid_alive', return_value=True)
    def test_status_returns_canonical_state(self, pid_mock, snapshot_mock, reconcile_mock, client, registered_project):
        """Status should return canonical state with metadata."""
        snapshot_mock.return_value = {
            'state': {'status': 'running', 'runPid': 1234, 'runId': 'run-1'},
            'run': {'startedAt': '2026-04-08T12:00:00', 'runId': 'run-1', 'pid': 1234},
            'pause': {},
            'resume': {'resumeable': False},
        }

        response = client.get(f"/api/orchestrator/status?project={registered_project['id']}")
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        
        # Check for canonical state fields
        response_data = data['data']
        assert 'canonicalState' in response_data
        assert 'stateMetadata' in response_data
        assert response_data['canonicalState'] == 'running'
        
        # Check metadata
        meta = response_data['stateMetadata']
        assert 'label' in meta
        assert 'color' in meta
        assert 'canStart' in meta
        assert 'canStop' in meta
        assert 'canPause' in meta
        assert 'canResume' in meta

    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_status_resumable_state(self, snapshot_mock, reconcile_mock, client, registered_project):
        """Status should correctly identify resumable state."""
        snapshot_mock.return_value = {
            'state': {'status': 'stale', 'runPid': 0, 'runId': 'run-2'},
            'run': {'runId': 'run-2'},
            'pause': {},
            'resume': {'resumeable': True, 'safePoint': 'after_coder'},
        }

        response = client.get(f"/api/orchestrator/status?project={registered_project['id']}")
        assert response.status_code == 200

        data = response.get_json()
        response_data = data['data']
        
        # Should be resumeable
        assert response_data['canonicalState'] == 'resumeable'
        assert response_data['isResumable'] is True
        
        # Metadata should reflect this
        meta = response_data['stateMetadata']
        assert meta['canResume'] is True

    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_status_paused_state(self, snapshot_mock, reconcile_mock, client, registered_project):
        """Status should correctly identify paused state."""
        snapshot_mock.return_value = {
            'state': {'status': 'paused', 'runPid': 1234, 'runId': 'run-3'},
            'run': {'runId': 'run-3', 'pausedAt': '2026-04-08T12:00:00'},
            'pause': {'requested': True, 'requestedAt': '2026-04-08T12:00:00'},
            'resume': {'resumeable': True},
        }

        response = client.get(f"/api/orchestrator/status?project={registered_project['id']}")
        assert response.status_code == 200

        data = response.get_json()
        response_data = data['data']
        
        # Should be paused
        assert response_data['canonicalState'] == 'paused'
        assert response_data['isResumable'] is True
        
        # Check metadata
        meta = response_data['stateMetadata']
        assert meta['label'] == 'Pausiert'
        assert meta['canResume'] is True

    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    @patch('coder.webui.routes.orchestrator._pid_alive', return_value=True)
    def test_status_starting_state(self, pid_mock, snapshot_mock, reconcile_mock, client, registered_project):
        """Status should correctly identify starting state."""
        snapshot_mock.return_value = {
            'state': {'status': 'starting', 'runPid': 1234, 'runId': 'run-4'},
            'run': {'runId': 'run-4', 'startedAt': '2026-04-08T12:00:00', 'pid': 1234},
            'pause': {},
            'resume': {},
        }

        response = client.get(f"/api/orchestrator/status?project={registered_project['id']}")
        assert response.status_code == 200

        data = response.get_json()
        response_data = data['data']
        
        # Should be starting
        assert response_data['canonicalState'] == 'starting'
        assert response_data['isRunning'] is True
        assert response_data['isControllable'] is True

    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_status_completed_state(self, snapshot_mock, reconcile_mock, client, registered_project):
        """Status should correctly identify completed state."""
        snapshot_mock.return_value = {
            'state': {'status': 'finished', 'runPid': 0, 'runId': 'run-5'},
            'run': {
                'runId': 'run-5',
                'startedAt': '2026-04-08T12:00:00',
                'finishedAt': '2026-04-08T12:30:00',
                'status': 'finished',
            },
            'pause': {},
            'resume': {'lastReviewStatus': 'done'},
        }

        response = client.get(f"/api/orchestrator/status?project={registered_project['id']}")
        assert response.status_code == 200

        data = response.get_json()
        response_data = data['data']
        
        # Should be completed
        assert response_data['canonicalState'] == 'completed'
        assert response_data['isRunning'] is False
        
        # Metadata
        meta = response_data['stateMetadata']
        assert meta['canStart'] is True

    @patch('coder.webui.routes.orchestrator.request_pause_run')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    @patch('coder.webui.routes.orchestrator._pid_alive', return_value=True)
    def test_pause_transitions_to_paused(self, pid_mock, snapshot_mock, reconcile_mock, pause_mock, client, registered_project):
        """Pause should transition to paused state."""
        snapshot_mock.return_value = {
            'state': {'status': 'running', 'runPid': 1234, 'runId': 'run-6'},
            'run': {'runId': 'run-6', 'pid': 1234},
            'pause': {},
        }
        pause_mock.return_value = {'requestedAt': 'now', 'reason': 'test pause'}

        response = client.post(f"/api/orchestrator/pause?project={registered_project['id']}")
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert data['data']['status'] == 'pause-requested'

    @patch('coder.webui.routes.orchestrator.threading.Thread')
    @patch('coder.webui.routes.orchestrator._run_coder_process')
    @patch('coder.webui.routes.orchestrator.load_current_run')
    @patch('coder.webui.routes.orchestrator.clear_pause_request')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_resume_from_paused(self, snapshot_mock, reconcile_mock, clear_mock, load_mock, run_mock, thread_mock, client, registered_project):
        """Resume from paused should use resume command."""
        snapshot_mock.return_value = {
            'state': {'status': 'paused', 'runPid': 0, 'runId': 'run-7'},
            'run': {'runId': 'run-7'},
            'pause': {'requested': True},
        }
        load_mock.return_value = {'maxLoops': 3}
        
        process = Mock()
        process.poll.return_value = None
        process.stdout = None
        run_mock.return_value = process
        thread_mock.return_value.start = Mock()

        response = client.post(f"/api/orchestrator/resume?project={registered_project['id']}")
        assert response.status_code == 200

        # Should use 'resume' command for paused state
        run_mock.assert_called_once()
        args = run_mock.call_args.args[1]
        assert 'resume' in args

    @patch('coder.webui.routes.orchestrator.threading.Thread')
    @patch('coder.webui.routes.orchestrator._run_coder_process')
    @patch('coder.webui.routes.orchestrator.load_current_run')
    @patch('coder.webui.routes.orchestrator.clear_pause_request')
    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_resume_from_resumeable(self, snapshot_mock, reconcile_mock, clear_mock, load_mock, run_mock, thread_mock, client, registered_project):
        """Resume from resumeable should use recover command."""
        snapshot_mock.return_value = {
            'state': {'status': 'stale', 'runPid': 0, 'runId': 'run-8'},
            'run': {'runId': 'run-8'},
            'pause': {},
            'resume': {'resumeable': True},
        }
        load_mock.return_value = {'maxLoops': 3}
        
        process = Mock()
        process.poll.return_value = None
        process.stdout = None
        run_mock.return_value = process
        thread_mock.return_value.start = Mock()

        response = client.post(f"/api/orchestrator/resume?project={registered_project['id']}")
        assert response.status_code == 200

        # Should use 'recover' command for resumeable state
        run_mock.assert_called_once()
        args = run_mock.call_args.args[1]
        assert 'recover' in args


class TestOrchestratorStateTransitions:
    """Test state transitions via API."""

    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_cannot_resume_when_running(self, snapshot_mock, reconcile_mock, client, registered_project):
        """Cannot resume when already running."""
        snapshot_mock.return_value = {
            'state': {'status': 'running', 'runPid': 1234, 'runId': 'run-9'},
            'run': {'runId': 'run-9'},
            'pause': {},
        }

        response = client.post(f"/api/orchestrator/resume?project={registered_project['id']}")
        assert response.status_code == 409

        data = response.get_json()
        assert 'not resumable' in data['error'].lower()

    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_cannot_pause_when_idle(self, snapshot_mock, reconcile_mock, client, registered_project):
        """Cannot pause when idle."""
        snapshot_mock.return_value = {
            'state': {'status': 'idle', 'runPid': 0, 'runId': ''},
            'run': {},
            'pause': {},
        }

        response = client.post(f"/api/orchestrator/pause?project={registered_project['id']}")
        assert response.status_code == 409

        data = response.get_json()
        assert 'not running' in data['error'].lower()

    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_cannot_stop_when_idle(self, snapshot_mock, reconcile_mock, client, registered_project):
        """Cannot stop when idle."""
        snapshot_mock.return_value = {
            'state': {'status': 'idle', 'runPid': 0, 'runId': ''},
            'run': {},
            'pause': {},
        }

        response = client.post(f"/api/orchestrator/stop?project={registered_project['id']}")
        assert response.status_code == 409

        data = response.get_json()
        assert 'not running' in data['error'].lower()


class TestOrchestratorStateMetadata:
    """Test that state metadata is properly returned."""

    def test_all_canonical_states_have_metadata(self, client):
        """All canonical states should have complete metadata."""
        from coder.orchestrator_status import OrchestratorState, get_state_metadata
        
        required_fields = {
            'label', 'color', 'icon', 'description',
            'canStart', 'canStop', 'canPause', 'canResume'
        }
        
        for state in OrchestratorState:
            meta = get_state_metadata(state)
            missing = required_fields - set(meta.keys())
            assert not missing, f"State {state.value} missing metadata fields: {missing}"

    @patch('coder.webui.routes.orchestrator.reconcile_runtime_state')
    @patch('coder.webui.routes.orchestrator.supervisor_snapshot')
    def test_status_metadata_consistency(self, snapshot_mock, reconcile_mock, client, registered_project):
        """Status response metadata should be consistent with state."""
        snapshot_mock.return_value = {
            'state': {'status': 'running', 'runPid': 1234, 'runId': 'run-10'},
            'run': {'runId': 'run-10'},
            'pause': {},
        }

        response = client.get(f"/api/orchestrator/status?project={registered_project['id']}")
        assert response.status_code == 200

        data = response.get_json()
        response_data = data['data']
        
        # isRunning should match ACTIVE_STATES
        assert response_data['isRunning'] == (response_data['canonicalState'] in [s.value for s in ACTIVE_STATES])
        
        # isControllable should match CONTROLLABLE_STATES
        assert response_data['isControllable'] == (response_data['canonicalState'] in [s.value for s in CONTROLLABLE_STATES])
        
        # isResumable should match RESUMABLE_STATES
        assert response_data['isResumable'] == (response_data['canonicalState'] in [s.value for s in RESUMABLE_STATES])
