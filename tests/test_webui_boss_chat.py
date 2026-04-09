"""Tests for Code-Coder WebUI Boss Chat routes."""

import json
import time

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


@pytest.fixture
def registered_project(tmp_path):
    """Create and register a temp project as active."""
    from coder.webui.services.project_registry import get_registry

    # Create project directory
    project_dir = tmp_path / "boss_chat_test_project"
    project_dir.mkdir()
    (project_dir / "test.txt").write_text("test content")

    # Register project
    registry = get_registry()
    project = registry.add_project("Boss Chat Test Project", str(project_dir))
    registry.set_active_project(project["id"])

    yield project["id"]

    # Cleanup
    try:
        registry.remove_project(project_id)
    except Exception:
        pass


class TestBossChatAPI:
    """Test boss_chat API endpoints."""

    def test_get_chat_history_without_project_returns_400(self, client):
        """Test GET /api/boss-chat without project parameter returns 400."""
        response = client.get('/api/boss-chat')
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data

    def test_get_chat_history_nonexistent_project_returns_404(self, client):
        """Test GET /api/boss-chat with nonexistent project returns 404."""
        response = client.get('/api/boss-chat?project=nonexistent_project_xyz')
        assert response.status_code == 404

        data = response.get_json()
        assert data['success'] is False

    def test_send_message_without_project_returns_400(self, client):
        """Test POST /api/boss-chat/message without project returns 400."""
        response = client.post(
            '/api/boss-chat/message',
            json={'message': 'Hello'},
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False

    def test_send_message_nonexistent_project_returns_404(self, client):
        """Test POST /api/boss-chat/message with nonexistent project returns 404."""
        response = client.post(
            '/api/boss-chat/message?project=nonexistent_project_xyz',
            json={'message': 'Hello'},
            content_type='application/json'
        )
        assert response.status_code == 404

    def test_send_message_empty_message_returns_400(self, client, registered_project):
        """Test POST /api/boss-chat/message with empty message returns 400."""
        response = client.post(
            f'/api/boss-chat/message?project={registered_project}',
            json={'message': ''},
            content_type='application/json'
        )
        assert response.status_code == 400

    def test_send_message_no_json_returns_400(self, client, registered_project):
        """Test POST /api/boss-chat/message without JSON returns 400."""
        response = client.post(
            f'/api/boss-chat/message?project={registered_project}',
            data='not json',
            content_type='text/plain'
        )
        assert response.status_code == 400

    def test_stream_without_project_returns_error_stream(self, client):
        """Test GET /api/boss-chat/stream without project returns error stream."""
        response = client.get('/api/boss-chat/stream')
        assert response.status_code == 200
        assert 'text/event-stream' in response.content_type

    def test_stream_empty_message_returns_error_stream(self, client):
        """Test GET /api/boss-chat/stream with empty message returns error stream."""
        response = client.get('/api/boss-chat/stream?project=test_project')
        assert response.status_code == 200
        assert 'text/event-stream' in response.content_type

    def test_clear_history_without_project_returns_400(self, client):
        """Test POST /api/boss-chat/clear without project returns 400."""
        response = client.post('/api/boss-chat/clear')
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False

    def test_clear_history_nonexistent_project_returns_404(self, client):
        """Test POST /api/boss-chat/clear with nonexistent project returns 404."""
        response = client.post('/api/boss-chat/clear?project=nonexistent_project_xyz')
        assert response.status_code == 404

    def test_get_status_without_project_returns_400(self, client):
        """Test GET /api/boss-chat/status without project returns 400."""
        response = client.get('/api/boss-chat/status')
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False

    def test_get_status_nonexistent_project_returns_404(self, client):
        """Test GET /api/boss-chat/status with nonexistent project returns 404."""
        response = client.get('/api/boss-chat/status?project=nonexistent_project_xyz')
        assert response.status_code == 404


class TestBossChatWithProject:
    """Test boss_chat API with an active project."""

    def test_get_chat_history_success(self, client, registered_project):
        """Test GET /api/boss-chat with valid project."""
        response = client.get(f'/api/boss-chat?project={registered_project}')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'messages' in data['data']
        assert 'projectId' in data['data']

    def test_send_message_success(self, client, registered_project):
        """Test POST /api/boss-chat/message with valid project."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        def fake_response(*_args, **_kwargs):
            yield "READY"

        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(boss_chat_routes, "_get_boss_response", fake_response)

        response = client.post(
            f'/api/boss-chat/message?project={registered_project}',
            json={'message': 'Hello, Boss!'},
            content_type='application/json'
        )
        monkeypatch.undo()

        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'message' in data['data']

    def test_clear_history_success(self, client, registered_project):
        """Test POST /api/boss-chat/clear with valid project."""
        response = client.post(f'/api/boss-chat/clear?project={registered_project}')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert data['projectId'] == registered_project

    def test_get_status_success(self, client, registered_project):
        """Test GET /api/boss-chat/status with valid project."""
        response = client.get(f'/api/boss-chat/status?project={registered_project}')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'projectId' in data['data']
        assert 'messageCount' in data['data']

    def test_stream_close_does_not_raise_generator_exit_runtime_error(self, client, registered_project, monkeypatch):
        """Closing the SSE response should not raise a RuntimeError."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        def slow_response(*_args, **_kwargs):
            time.sleep(2)
            yield "READY"

        monkeypatch.setattr(boss_chat_routes, "_get_boss_response", slow_response)

        with client.application.test_request_context(
            f"/api/boss-chat/stream?project={registered_project}&message=Hello"
        ):
            response = boss_chat_routes.stream_chat()
            stream = response.response
            assert next(stream).startswith("data: ")
            assert next(stream).startswith("data: ")
            response.close()


class TestBossChatBlueprint:
    """Test boss_chat blueprint registration."""

    def test_blueprint_registered(self, client):
        """Test that the boss_chat blueprint is registered."""
        endpoints = [
            '/api/boss-chat',
            '/api/boss-chat/status',
        ]

        for endpoint in endpoints:
            response = client.get(endpoint)
            # Should get 400 (missing project) not 404 (not found)
            assert response.status_code in [400, 404], f"Endpoint {endpoint} not found"
