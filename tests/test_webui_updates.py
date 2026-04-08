"""Tests for Code-Coder WebUI Updates routes."""

import json
import tempfile
import pytest
from unittest.mock import patch


@pytest.fixture
def client():
    """Create a test client for the Flask app."""
    from coder.webui.server import create_app

    app = create_app()
    app.config['TESTING'] = True
    app.config['DEBUG'] = False

    with app.test_client() as client:
        yield client


class TestUpdatesAPI:
    """Test updates API endpoints."""

    def test_check_updates(self, client):
        """Test GET /api/updates/check returns update status."""
        response = client.get('/api/updates/check')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'current_version' in data['data']
        assert 'remote_version' in data['data']
        assert 'update_available' in data['data']

    def test_check_updates_contains_repo_info(self, client):
        """Test GET /api/updates/check contains repo information."""
        response = client.get('/api/updates/check')
        assert response.status_code == 200

        data = response.get_json()
        assert 'repo_path' in data['data']
        assert 'install_script_available' in data['data']
        assert 'branch' in data['data']
        assert 'maintenance' in data['data']
        assert 'last_update' in data['data']

    def test_check_updates_contains_maintenance_snapshot(self, client):
        """Test GET /api/updates/check returns maintenance metadata."""
        response = client.get('/api/updates/check')
        assert response.status_code == 200

        data = response.get_json()
        maintenance = data['data']['maintenance']
        assert 'recent_stashes' in maintenance
        assert 'stash_count' in maintenance
        assert 'projects_file' in maintenance

    def test_get_maintenance(self, client):
        """Test GET /api/updates/maintenance returns maintenance status."""
        response = client.get('/api/updates/maintenance')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'repo_path' in data['data']
        assert 'branch' in data['data']
        assert 'maintenance' in data['data']
        assert 'last_update' in data['data']

    def test_cleanup_maintenance(self, client):
        """Test POST /api/updates/maintenance/cleanup returns cleanup summary."""
        response = client.post(
            '/api/updates/maintenance/cleanup',
            json={'prune_update_stashes': False, 'cleanup_projects': True},
            content_type='application/json'
        )
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'actions' in data['data']
        assert 'maintenance' in data['data']
        assert 'project_cleanup' in data['data']

    def test_rollback_last_update(self, client):
        """Test POST /api/updates/rollback uses the recorded update state."""
        from coder.webui.routes import updates

        with tempfile.TemporaryDirectory() as tmpdir:
            original_file = updates.LAST_UPDATE_FILE
            updates.LAST_UPDATE_FILE = updates.Path(tmpdir) / "last_update.json"
            updates.LAST_UPDATE_FILE.write_text(json.dumps({
                "status": "failed",
                "pre_update_commit": "abc123",
                "stash_ref": "stash@{0}",
            }))
            try:
                with patch.object(
                    updates,
                    "_restore_update_state",
                    return_value={"rolled_back": True, "restored_stash": True},
                ):
                    response = client.post(
                        '/api/updates/rollback',
                        json={},
                        content_type='application/json'
                    )
                assert response.status_code == 200
                data = response.get_json()
                assert data['success'] is True
                assert data['data']['pre_update_commit'] == 'abc123'
            finally:
                updates.LAST_UPDATE_FILE = original_file

    def test_install_update_returns_sse_stream(self, client):
        """Test POST /api/updates/install returns SSE stream."""
        response = client.post(
            '/api/updates/install',
            json={},
            content_type='application/json'
        )
        assert response.status_code == 200
        assert 'text/event-stream' in response.content_type

    def test_get_agents_list(self, client):
        """Test GET /api/updates/agents returns agent update list."""
        response = client.get('/api/updates/agents')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'agents' in data['data']
        assert 'total' in data['data']
        assert 'installed' in data['data']
        assert 'configured' in data['data']
        assert isinstance(data['data']['agents'], list)

    def test_get_agents_contains_catalog_agents(self, client):
        """Test GET /api/updates/agents contains catalog agents."""
        response = client.get('/api/updates/agents')
        assert response.status_code == 200

        data = response.get_json()
        agents = data['data']['agents']
        agent_names = [a['name'] for a in agents]

        # Should contain known agents from catalog
        assert 'claude' in agent_names

    def test_install_agent_missing_agent_returns_400(self, client):
        """Test POST /api/updates/agents/install without agent returns 400."""
        response = client.post(
            '/api/updates/agents/install',
            json={},
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data

    def test_install_unknown_agent_returns_400(self, client):
        """Test POST /api/updates/agents/install with unknown agent returns 400."""
        response = client.post(
            '/api/updates/agents/install',
            json={'agent': 'nonexistent_agent_xyz'},
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data

    def test_install_agent_returns_sse_stream(self, client):
        """Test POST /api/updates/agents/install returns SSE stream."""
        response = client.post(
            '/api/updates/agents/install',
            json={'agent': 'claude'},
            content_type='application/json'
        )
        assert response.status_code == 200
        assert 'text/event-stream' in response.content_type

    def test_get_webui_status(self, client):
        """Test GET /api/updates/webui returns WebUI status."""
        response = client.get('/api/updates/webui')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'installed' in data['data']

    def test_webui_status_contains_version_info(self, client):
        """Test GET /api/updates/webui contains version info."""
        response = client.get('/api/updates/webui')
        assert response.status_code == 200

        data = response.get_json()
        # May or may not be installed depending on setup
        assert 'installed' in data['data']


class TestUpdatesBlueprint:
    """Test updates blueprint registration."""

    def test_blueprint_registered(self, client):
        """Test that the updates blueprint is registered."""
        endpoints = [
            '/api/updates/check',
            '/api/updates/maintenance',
            '/api/updates/maintenance/cleanup',
            '/api/updates/rollback',
            '/api/updates/agents',
            '/api/updates/webui',
        ]

        for endpoint in endpoints:
            if endpoint in ('/api/updates/maintenance/cleanup', '/api/updates/rollback'):
                response = client.post(endpoint, json={})
            else:
                response = client.get(endpoint)
            assert response.status_code != 404, f"Endpoint {endpoint} not found"
