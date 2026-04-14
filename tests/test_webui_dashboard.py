"""Tests for Code-Coder WebUI Dashboard routes."""

import json
import pytest
from pathlib import Path


@pytest.fixture
def client():
    """Create a test client for the Flask app."""
    from coder.webui.server import create_app
    
    app = create_app()
    app.config['TESTING'] = True
    app.config['DEBUG'] = False
    
    with app.test_client() as client:
        yield client


class TestDashboardAPI:
    """Test dashboard API endpoints."""
    
    def test_get_dashboard(self, client):
        """Test GET /api/dashboard endpoint."""
        response = client.get('/api/dashboard')
        assert response.status_code == 200
        
        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        
        # Check expected keys in response
        dashboard_data = data['data']
        assert 'active_project' in dashboard_data
        assert 'agent_status' in dashboard_data
        assert 'recent_activity' in dashboard_data
        assert 'system_stats' in dashboard_data
        assert 'summary' in dashboard_data
    
    def test_get_metrics(self, client):
        """Test GET /api/dashboard/metrics endpoint."""
        response = client.get('/api/dashboard/metrics')
        assert response.status_code == 200
        
        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        
        # Check expected keys in metrics
        metrics = data['data']
        assert 'timestamp' in metrics
        assert 'app' in metrics
        assert 'version' in metrics
        assert 'runtime' in metrics
        assert 'config' in metrics
    
    def test_get_metrics_with_project_root(self, client):
        """Test GET /api/dashboard/metrics with project_root parameter."""
        response = client.get('/api/dashboard/metrics?project_root=/tmp')
        assert response.status_code == 200
        
        data = response.get_json()
        assert data['success'] is True

    def test_get_metrics_surfaces_parallel_queue_breakdown(self, client, tmp_path, monkeypatch):
        from coder.parallel import write_parallel_json

        queue_dir = tmp_path / '.coder' / 'parallel'
        queue_dir.mkdir(parents=True)
        write_parallel_json(
            queue_dir / 'task_queue.json',
            {'tasks': [{'taskId': 'task-1', 'status': 'queued'}, {'taskId': 'task-2', 'status': 'running'}]},
        )
        write_parallel_json(
            queue_dir / 'coder_workers.json',
            {'workers': [{'id': 'coder-1', 'agent': 'codex', 'status': 'running', 'taskId': 'task-2'}]},
        )

        monkeypatch.setattr(
            'coder.metrics._get_cfg_cached',
            lambda: {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'parallel': {'enabled': True, 'maxWorkers': 2, 'workers': [{'agent': 'codex', 'count': 2}]},
            },
        )
        monkeypatch.setattr(
            'coder.metrics.get_state',
            lambda: {'status': 'running', 'projectRoot': str(tmp_path), 'runId': 'run-1', 'loop': 1},
        )

        response = client.get(f'/api/dashboard/metrics?project_root={tmp_path}')
        assert response.status_code == 200

        data = response.get_json()['data']
        assert data['parallel']['active_workers'] == 1
        assert data['parallel']['task_queue_pending'] == 1
        assert data['parallel']['task_queue_running'] == 1
    
    def test_get_system_info(self, client):
        """Test GET /api/system/info endpoint."""
        response = client.get('/api/system/info')
        assert response.status_code == 200
        
        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        
        # Check expected keys
        info = data['data']
        assert 'version' in info
        assert 'python_version' in info
        assert 'platform' in info
        assert 'installed_agents' in info
        assert 'available_agents' in info
        assert 'coder_home' in info
        assert 'config_file' in info
        assert 'log_file' in info
        assert 'server_time' in info
    
    def test_get_system_config(self, client):
        """Test GET /api/system/config endpoint."""
        response = client.get('/api/system/config')
        assert response.status_code == 200
        
        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
    
    def test_get_system_logs_json(self, client):
        """Test GET /api/system/logs/json endpoint."""
        response = client.get('/api/system/logs/json?lines=10')
        assert response.status_code == 200
        
        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        
        logs_data = data['data']
        assert 'entries' in logs_data
        assert 'total' in logs_data
        assert 'log_file' in logs_data
    
    def test_get_system_logs_json_default_lines(self, client):
        """Test GET /api/system/logs/json with default lines parameter."""
        response = client.get('/api/system/logs/json')
        assert response.status_code == 200
        
        data = response.get_json()
        assert data['success'] is True
    
    def test_get_system_logs_sse(self, client):
        """Test GET /api/system/logs endpoint (SSE stream)."""
        response = client.get('/api/system/logs?lines=5')
        assert response.status_code == 200
        assert 'text/event-stream' in response.content_type
    
    def test_get_system_logs_sse_follow(self, client):
        """Test GET /api/system/logs endpoint with follow parameter."""
        response = client.get('/api/system/logs?lines=5&follow=true')
        assert response.status_code == 200
        assert 'text/event-stream' in response.content_type


class TestDashboardHelpers:
    """Test dashboard helper functions."""
    
    def test_get_disk_usage(self):
        """Test _get_disk_usage helper function."""
        from coder.webui.routes.dashboard import _get_disk_usage
        
        # Test with existing path
        result = _get_disk_usage(Path.home())
        assert result is not None
        assert 'total' in result
        assert 'used' in result
        assert 'free' in result
        assert 'percent_used' in result
        assert isinstance(result['percent_used'], float)
    
    def test_get_memory_info(self):
        """Test _get_memory_info helper function."""
        from coder.webui.routes.dashboard import _get_memory_info
        
        # This may return None on non-Linux systems
        result = _get_memory_info()
        if result is not None:
            assert 'total' in result
            assert 'used' in result
            assert 'free' in result
            assert 'percent_used' in result
    
    def test_get_agent_status(self):
        """Test _get_agent_status helper function."""
        from coder.webui.routes.dashboard import _get_agent_status
        
        result = _get_agent_status()
        assert 'overall_status' in result
        assert 'agents' in result
        assert 'total_configured' in result
        assert 'total_online' in result
        assert isinstance(result['agents'], list)

    def test_get_agent_status_preserves_transitional_runtime_state(self, monkeypatch):
        """Dashboard status should preserve transitional runtime states like stopping."""
        from coder.webui.routes.dashboard import _get_agent_status

        monkeypatch.setattr(
            'coder.webui.routes.dashboard.load_cfg',
            lambda: {
                'agents': {'claude': {'model': 'sonnet'}},
                'roles': {'boss': 'claude'},
            },
        )
        monkeypatch.setattr(
            'coder.webui.routes.dashboard.get_state',
            lambda: {'status': 'stopping'},
        )

        result = _get_agent_status()
        assert result['overall_status'] == 'stopping'
    
    def test_get_recent_activity(self):
        """Test _get_recent_activity helper function."""
        from coder.webui.routes.dashboard import _get_recent_activity
        
        result = _get_recent_activity(limit=5)
        assert isinstance(result, list)
        assert len(result) <= 5


class TestDashboardBlueprint:
    """Test dashboard blueprint registration."""
    
    def test_blueprint_registered(self, client):
        """Test that the dashboard blueprint is registered."""
        # All dashboard endpoints should return 200 (not 404)
        endpoints = [
            '/api/dashboard',
            '/api/dashboard/metrics',
            '/api/system/info',
            '/api/system/config',
            '/api/system/logs/json',
        ]
        
        for endpoint in endpoints:
            response = client.get(endpoint)
            assert response.status_code != 404, f"Endpoint {endpoint} not found"
