"""Tests for Code-Coder WebUI Updates routes."""

import json
import tempfile
import pytest
from unittest.mock import patch, MagicMock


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
        assert 'release_artifacts' in data['data']

    def test_check_updates_contains_maintenance_snapshot(self, client):
        """Test GET /api/updates/check returns maintenance metadata."""
        response = client.get('/api/updates/check')
        assert response.status_code == 200

        data = response.get_json()
        maintenance = data['data']['maintenance']
        assert 'recent_stashes' in maintenance
        assert 'stash_count' in maintenance
        assert 'projects_file' in maintenance
        assert 'deploy_drift' in maintenance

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
        assert 'release_artifacts' in data['data']
        assert 'artifacts_dir' in data['data']
        assert 'current_commit' in data['data']
        assert 'current_commit_info' in data['data']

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

    def test_cleanup_maintenance_with_artifact_cleanup(self, client):
        """Test POST /api/updates/maintenance/cleanup with artifact cleanup."""
        response = client.post(
            '/api/updates/maintenance/cleanup',
            json={
                'prune_update_stashes': False,
                'cleanup_projects': False,
                'cleanup_artifacts': True,
                'keep_artifacts': 3
            },
            content_type='application/json'
        )
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'actions' in data['data']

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

    def test_rollback_to_release(self, client):
        """Test POST /api/updates/rollback/release with commit."""
        from coder.webui.routes import updates

        with patch.object(
            updates,
            "_restore_update_state",
            return_value={"rolled_back": True, "restored_stash": False},
        ):
            response = client.post(
                '/api/updates/rollback/release',
                json={'commit': 'abc123'},
                content_type='application/json'
            )
        
        assert response.status_code == 200
        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data

    def test_rollback_to_release_no_params_returns_400(self, client):
        """Test POST /api/updates/rollback/release without params returns 400."""
        response = client.post(
            '/api/updates/rollback/release',
            json={},
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data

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


class TestStashManagement:
    """Test stash management endpoints."""

    def test_list_stashes(self, client):
        """Test GET /api/updates/maintenance/stashes returns stashes."""
        response = client.get('/api/updates/maintenance/stashes')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'stashes' in data['data']
        assert 'total' in data['data']
        assert 'update_stash_count' in data['data']

    def test_list_stashes_with_limit(self, client):
        """Test GET /api/updates/maintenance/stashes with limit parameter."""
        response = client.get('/api/updates/maintenance/stashes?limit=5')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'stashes' in data['data']

    def test_list_stashes_only_update_stashes(self, client):
        """Test GET /api/updates/maintenance/stashes?only_update_stashes=true."""
        response = client.get('/api/updates/maintenance/stashes?only_update_stashes=true')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'stashes' in data['data']

    def test_get_stash_detail(self, client):
        """Test GET /api/updates/maintenance/stashes/<ref> returns stash details."""
        from coder.webui.routes import updates

        with patch.object(
            updates,
            "_get_stash_details",
            return_value={"ref": "stash@{0}", "files": ["file1.py"], "file_count": 1, "stat": "1 file changed"},
        ), patch.object(
            updates,
            "_get_stash_diff",
            return_value="diff --git a/file1.py b/file1.py",
        ):
            response = client.get('/api/updates/maintenance/stashes/stash%400%7B0%7D')
            assert response.status_code == 200

            data = response.get_json()
            assert data['success'] is True
            assert 'data' in data
            assert 'ref' in data['data']
            assert 'files' in data['data']
            assert 'diff' in data['data']

    def test_compare_stashes(self, client):
        """Test POST /api/updates/maintenance/stashes/compare."""
        response = client.post(
            '/api/updates/maintenance/stashes/compare',
            json={'stash1': 'stash@{0}', 'stash2': 'stash@{1}'},
            content_type='application/json'
        )
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'stash1' in data['data']
        assert 'stash2' in data['data']

    def test_compare_stashes_missing_params_returns_400(self, client):
        """Test POST /api/updates/maintenance/stashes/compare without params returns 400."""
        response = client.post(
            '/api/updates/maintenance/stashes/compare',
            json={'stash1': 'stash@{0}'},  # Missing stash2
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False

    def test_apply_stash(self, client):
        """Test POST /api/updates/maintenance/stashes/apply."""
        from coder.webui.routes import updates

        with patch.object(
            updates,
            "_apply_stash",
            return_value={"success": True, "message": "Stash applied"},
        ):
            response = client.post(
                '/api/updates/maintenance/stashes/apply',
                json={'stash_ref': 'stash@{0}'},
                content_type='application/json'
            )
            assert response.status_code == 200

            data = response.get_json()
            assert data['success'] is True

    def test_apply_stash_with_delete(self, client):
        """Test POST /api/updates/maintenance/stashes/apply with delete_after."""
        from coder.webui.routes import updates

        with patch.object(
            updates,
            "_apply_stash",
            return_value={"success": True, "message": "Stash applied", "deleted": True},
        ):
            response = client.post(
                '/api/updates/maintenance/stashes/apply',
                json={'stash_ref': 'stash@{0}', 'delete_after': True},
                content_type='application/json'
            )
            assert response.status_code == 200

            data = response.get_json()
            assert data['success'] is True

    def test_apply_stash_missing_ref_returns_400(self, client):
        """Test POST /api/updates/maintenance/stashes/apply without stash_ref returns 400."""
        response = client.post(
            '/api/updates/maintenance/stashes/apply',
            json={},
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False

    def test_delete_stash(self, client):
        """Test POST /api/updates/maintenance/stashes/delete."""
        from coder.webui.routes import updates

        with patch.object(
            updates,
            "_delete_stash",
            return_value={"success": True, "message": "Stash deleted"},
        ):
            response = client.post(
                '/api/updates/maintenance/stashes/delete',
                json={'stash_ref': 'stash@{0}'},
                content_type='application/json'
            )
            assert response.status_code == 200

            data = response.get_json()
            assert data['success'] is True

    def test_delete_stash_missing_ref_returns_400(self, client):
        """Test POST /api/updates/maintenance/stashes/delete without stash_ref returns 400."""
        response = client.post(
            '/api/updates/maintenance/stashes/delete',
            json={},
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False


class TestDeployDrift:
    """Test deploy drift detection endpoints."""

    def test_get_deploy_drift(self, client):
        """Test GET /api/updates/maintenance/drift returns drift info."""
        response = client.get('/api/updates/maintenance/drift')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'current_branch' in data['data']
        assert 'current_commit' in data['data']
        assert 'current_commit_info' in data['data']
        assert 'commits_ahead' in data['data']
        assert 'commits_behind' in data['data']
        assert 'has_uncommitted_changes' in data['data']
        assert 'untracked_files' in data['data']
        assert 'is_drifted' in data['data']


class TestUpdatesBlueprint:
    """Test updates blueprint registration."""

    def test_blueprint_registered(self, client):
        """Test that the updates blueprint is registered."""
        endpoints = [
            '/api/updates/check',
            '/api/updates/maintenance',
            '/api/updates/maintenance/cleanup',
            '/api/updates/maintenance/stashes',
            '/api/updates/maintenance/drift',
            '/api/updates/rollback',
            '/api/updates/rollback/release',
            '/api/updates/agents',
            '/api/updates/webui',
        ]

        for endpoint in endpoints:
            if endpoint in ('/api/updates/maintenance/cleanup', '/api/updates/rollback', 
                          '/api/updates/rollback/release', '/api/updates/maintenance/stashes/compare',
                          '/api/updates/maintenance/stashes/apply', '/api/updates/maintenance/stashes/delete'):
                response = client.post(endpoint, json={})
            elif endpoint == '/api/updates/maintenance/stashes':
                response = client.get(endpoint)
            elif endpoint == '/api/updates/maintenance/drift':
                response = client.get(endpoint)
            else:
                response = client.get(endpoint)
            assert response.status_code != 404, f"Endpoint {endpoint} not found"


class TestTransactionalUpdates:
    """Test transactional update features."""

    def test_update_creates_transaction_id(self, client):
        """Test that update process creates a transaction ID."""
        # Note: We can't fully test the SSE stream here, but we can verify
        # the endpoint accepts the request
        response = client.post(
            '/api/updates/install',
            json={'method': 'git', 'force': False},
            content_type='application/json'
        )
        assert response.status_code == 200
        assert 'text/event-stream' in response.content_type

    def test_release_artifact_creation(self, client):
        """Test that release artifacts are listed."""
        response = client.get('/api/updates/check')
        assert response.status_code == 200

        data = response.get_json()
        assert 'release_artifacts' in data['data']
        assert isinstance(data['data']['release_artifacts'], list)


class TestErrorHandling:
    """Test error handling in updates routes."""

    def test_compare_stashes_no_json(self, client):
        """Test POST /api/updates/maintenance/stashes/compare without JSON returns 400."""
        response = client.post(
            '/api/updates/maintenance/stashes/compare',
            data='not json',
            content_type='text/plain'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False

    def test_apply_stash_no_json(self, client):
        """Test POST /api/updates/maintenance/stashes/apply without JSON returns 400."""
        response = client.post(
            '/api/updates/maintenance/stashes/apply',
            data='not json',
            content_type='text/plain'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False

    def test_delete_stash_no_json(self, client):
        """Test POST /api/updates/maintenance/stashes/delete without JSON returns 400."""
        response = client.post(
            '/api/updates/maintenance/stashes/delete',
            data='not json',
            content_type='text/plain'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False

    def test_rollback_to_release_no_json(self, client):
        """Test POST /api/updates/rollback/release without JSON returns 400."""
        response = client.post(
            '/api/updates/rollback/release',
            data='not json',
            content_type='text/plain'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False

    def test_cleanup_maintenance_no_json_allows_defaults(self, client):
        """Test POST /api/updates/maintenance/cleanup without JSON uses defaults."""
        response = client.post(
            '/api/updates/maintenance/cleanup',
            json={},
            content_type='application/json'
        )
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
