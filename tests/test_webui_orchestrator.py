"""Tests for Code-Coder WebUI Orchestrator routes."""

import json
import pytest


@pytest.fixture
def client():
    """Create a test client for the Flask app."""
    from coder.webui.server import create_app

    app = create_app()
    app.config['TESTING'] = True
    app.config['DEBUG'] = False

    with app.test_client() as client:
        yield client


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
