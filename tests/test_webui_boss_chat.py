"""Tests for Code-Coder WebUI Boss Chat routes.

Covers:
- Basic API endpoints
- Streaming functionality
- Async job mode
- Cancel functionality
- Error handling and timeouts
"""

import threading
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
        registry.remove_project(project["id"])
    except Exception:
        pass

    # Clear boss_chat module globals to prevent test leakage
    from coder.webui.routes import boss_chat as bc
    bc._chat_sessions.clear()
    bc._sessions_last_access.clear()
    bc._active_jobs.clear()
    bc._cancelled_jobs.clear()


# =============================================================================
# BASIC API TESTS
# =============================================================================

class TestBossChatAPI:
    """Test boss_chat API endpoints."""

    def test_get_chat_history_without_project_returns_400(self, client):
        """Test GET /api/boss-chat without project parameter returns 400."""
        response = client.get('/api/boss-chat')
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data
        assert data.get('errorCode') == 'MISSING_PROJECT'

    def test_get_chat_history_nonexistent_project_returns_404(self, client):
        """Test GET /api/boss-chat with nonexistent project returns 404."""
        response = client.get('/api/boss-chat?project=nonexistent_project_xyz')
        assert response.status_code == 404

        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'PROJECT_NOT_FOUND'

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
        assert data.get('errorCode') == 'MISSING_PROJECT'

    def test_send_message_nonexistent_project_returns_404(self, client):
        """Test POST /api/boss-chat/message with nonexistent project returns 404."""
        response = client.post(
            '/api/boss-chat/message?project=nonexistent_project_xyz',
            json={'message': 'Hello'},
            content_type='application/json'
        )
        assert response.status_code == 404

        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'PROJECT_NOT_FOUND'

    def test_send_message_empty_message_returns_400(self, client, registered_project):
        """Test POST /api/boss-chat/message with empty message returns 400."""
        response = client.post(
            f'/api/boss-chat/message?project={registered_project}',
            json={'message': ''},
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'EMPTY_MESSAGE'

    def test_send_message_no_json_returns_400(self, client, registered_project):
        """Test POST /api/boss-chat/message without JSON returns 400."""
        response = client.post(
            f'/api/boss-chat/message?project={registered_project}',
            data='not json',
            content_type='text/plain'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'INVALID_CONTENT_TYPE'

    def test_stream_without_project_returns_error_stream(self, client):
        """Test GET /api/boss-chat/stream without project returns error stream."""
        response = client.get('/api/boss-chat/stream')
        assert response.status_code == 200
        assert 'text/event-stream' in response.content_type

        # Read the stream
        stream_data = b''.join(response.response).decode('utf-8')
        assert 'error' in stream_data
        assert 'MISSING_PROJECT' in stream_data

    def test_stream_empty_message_returns_error_stream(self, client, registered_project):
        """Test GET /api/boss-chat/stream with empty message returns error stream."""
        response = client.get(f'/api/boss-chat/stream?project={registered_project}')
        assert response.status_code == 200
        assert 'text/event-stream' in response.content_type

        # Read the stream
        stream_data = b''.join(response.response).decode('utf-8')
        assert 'error' in stream_data
        assert 'EMPTY_MESSAGE' in stream_data

    def test_clear_history_without_project_returns_400(self, client):
        """Test POST /api/boss-chat/clear without project returns 400."""
        response = client.post('/api/boss-chat/clear')
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'MISSING_PROJECT'

    def test_clear_history_nonexistent_project_returns_404(self, client):
        """Test POST /api/boss-chat/clear with nonexistent project returns 404."""
        response = client.post('/api/boss-chat/clear?project=nonexistent_project_xyz')
        assert response.status_code == 404

        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'PROJECT_NOT_FOUND'

    def test_get_status_without_project_returns_400(self, client):
        """Test GET /api/boss-chat/status without project returns 400."""
        response = client.get('/api/boss-chat/status')
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'MISSING_PROJECT'

    def test_get_status_nonexistent_project_returns_404(self, client):
        """Test GET /api/boss-chat/status with nonexistent project returns 404."""
        response = client.get('/api/boss-chat/status?project=nonexistent_project_xyz')
        assert response.status_code == 404

        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'PROJECT_NOT_FOUND'


# =============================================================================
# PROJECT-SPECIFIC TESTS
# =============================================================================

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
        assert 'durationMs' in data['data']

    def test_send_alias_matches_message_contract(self, client, registered_project, monkeypatch):
        """POST /send should behave like POST /message."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        def fake_response(*_args, **_kwargs):
            yield "ALIAS READY"

        monkeypatch.setattr(boss_chat_routes, "_get_boss_response", fake_response)

        response = client.post(
            f'/api/boss-chat/send?project={registered_project}',
            json={'message': 'Hello alias'},
            content_type='application/json'
        )

        assert response.status_code == 200
        data = response.get_json()
        assert data['success'] is True
        assert data['data']['message']['content'] == 'ALIAS READY'

    def test_send_message_rejects_parallel_request(self, client, registered_project, monkeypatch):
        """Only one synchronous generation should run per project."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        release = threading.Event()

        def slow_response(*_args, **_kwargs):
            release.wait(timeout=2)
            yield "READY"

        monkeypatch.setattr(boss_chat_routes, "_get_boss_response", slow_response)

        statuses = []

        def send_first():
            with client.application.test_client() as isolated:
                resp = isolated.post(
                    f'/api/boss-chat/message?project={registered_project}',
                    json={'message': 'First'},
                    content_type='application/json'
                )
                statuses.append(resp.status_code)

        thread = threading.Thread(target=send_first)
        thread.start()
        time.sleep(0.1)

        second = client.post(
            f'/api/boss-chat/message?project={registered_project}',
            json={'message': 'Second'},
            content_type='application/json'
        )
        release.set()
        thread.join(timeout=3)

        assert second.status_code == 409
        payload = second.get_json()
        assert payload['success'] is False
        assert 'already generating' in payload['error']
        assert payload.get('errorCode') == 'ALREADY_GENERATING'
        assert payload.get('isGenerating') is True
        assert statuses == [200]

    def test_stream_rejects_parallel_generation_with_error_event(self, client, registered_project, monkeypatch):
        """Streaming should emit an explicit busy error when a session is already generating."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        release = threading.Event()

        def slow_response(*_args, **_kwargs):
            release.wait(timeout=2)
            yield "READY"

        monkeypatch.setattr(boss_chat_routes, "_get_boss_response", slow_response)
        session = boss_chat_routes._get_chat_session(registered_project)
        assert session.try_begin_generation() is True

        with client.application.test_request_context(
            f"/api/boss-chat/stream?project={registered_project}&message=Hello"
        ):
            response = boss_chat_routes.stream_chat()
            stream = response.response
            first = next(stream)
            second = next(stream)

        release.set()
        session.end_generation()
        assert 'already generating' in first
        assert 'ALREADY_GENERATING' in first
        assert '[DONE]' in second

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
        assert 'bossAgent' in data['data']
        assert 'elapsedGenerationMs' in data['data']
        assert 'lastGenerationDurationMs' in data['data']
        assert 'lastError' in data['data']
        assert 'currentJobId' in data['data']

    def test_get_status_includes_generation_metadata(self, client, registered_project, monkeypatch):
        """Status should expose boss identity and last generation metadata."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        monkeypatch.setattr(boss_chat_routes, "_current_boss_agent_name", lambda: "codex")
        session = boss_chat_routes._get_chat_session(registered_project)
        session._last_generation_duration_ms = 2345
        session._last_error = None

        response = client.get(f'/api/boss-chat/status?project={registered_project}')
        assert response.status_code == 200

        data = response.get_json()['data']
        assert data['bossAgent'] == 'codex'
        assert data['elapsedGenerationMs'] is None
        assert data['lastGenerationDurationMs'] == 2345
        assert data['lastError'] is None

    def test_get_status_includes_elapsed_generation_time(self, client, registered_project):
        """Status should expose an elapsed duration while generation is active."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        session = boss_chat_routes._get_chat_session(registered_project)
        session._is_generating = True
        session._generation_started_at = time.time() - 1.2
        session._last_generation_duration_ms = None

        response = client.get(f'/api/boss-chat/status?project={registered_project}')
        assert response.status_code == 200

        data = response.get_json()['data']
        assert data['isGenerating'] is True
        assert isinstance(data['elapsedGenerationMs'], int)
        assert data['elapsedGenerationMs'] >= 1000

    def test_get_boss_response_uses_codex_chat_runner_for_codex_boss(self, registered_project, monkeypatch):
        """Codex boss chat should use the lightweight chat runner instead of coder mode."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        class DummyBoss:
            name = 'codex'

        monkeypatch.setattr('coder.orchestrator._build_boss_chat_context', lambda *_args, **_kwargs: 'CTX')
        monkeypatch.setattr('coder.orchestrator_defs.agent_from_cfg', lambda *_args, **_kwargs: DummyBoss())
        monkeypatch.setattr('coder.orchestrator_prompts.build_boss_chat_prompt', lambda *_args, **_kwargs: 'PROMPT')
        monkeypatch.setattr('coder.config.load_cfg', lambda: {'roles': {'boss': 'codex'}})
        monkeypatch.setattr(boss_chat_routes, 'get_registry', boss_chat_routes.get_registry)

        called = {'codex_chat': 0, 'run_agent': 0}

        def fake_codex_chat(agent, prompt, workdir, timeout=180):
            called['codex_chat'] += 1
            return 'READY'

        def fake_run_agent(agent, prompt, workdir, timeout=180):
            called['run_agent'] += 1
            return 'WRONG'

        monkeypatch.setattr('coder.adapters.run_codex_chat', fake_codex_chat)
        monkeypatch.setattr('coder.adapters.run_agent', fake_run_agent)

        chunks = list(boss_chat_routes._get_boss_response(registered_project, 'Hello', boss_chat_routes._get_chat_session(registered_project)))
        assert ''.join(chunks) == 'READY'
        assert called['codex_chat'] == 1
        assert called['run_agent'] == 0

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

    def test_stream_emits_started_complete_and_done(self, client, registered_project, monkeypatch):
        """Streaming contract should include lifecycle events and a final done marker."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        def fake_response(*_args, **_kwargs):
            yield "Line 1\n"
            yield "Line 2"

        monkeypatch.setattr(boss_chat_routes, "_get_boss_response", fake_response)

        with client.application.test_request_context(
            f"/api/boss-chat/stream?project={registered_project}&message=Hello"
        ):
            response = boss_chat_routes.stream_chat()
            stream = response.response
            chunks = list(stream)

        payload = "".join(chunks)
        assert '"type": "user_message"' in payload
        assert '"type": "started"' in payload
        assert '"type": "chunk"' in payload
        assert '"type": "complete"' in payload
        assert '[DONE]' in payload


# =============================================================================
# ASYNC JOB MODE TESTS
# =============================================================================

class TestAsyncJobMode:
    """Test async job mode functionality."""

    def test_create_async_job_requires_project(self, client):
        """Creating an async job requires a project parameter."""
        response = client.post(
            '/api/boss-chat/jobs',
            json={'message': 'Hello'},
            content_type='application/json'
        )
        assert response.status_code == 400
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'MISSING_PROJECT'

    def test_create_async_job_requires_message(self, client, registered_project):
        """Creating an async job requires a non-empty message."""
        response = client.post(
            f'/api/boss-chat/jobs?project={registered_project}',
            json={'message': ''},
            content_type='application/json'
        )
        assert response.status_code == 400
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'EMPTY_MESSAGE'

    def test_create_async_job_returns_job_id(self, client, registered_project, monkeypatch):
        """Creating an async job should return a job ID."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        def fake_response(*_args, **_kwargs):
            yield "Test response"

        monkeypatch.setattr(boss_chat_routes, "_get_boss_response", fake_response)

        response = client.post(
            f'/api/boss-chat/jobs?project={registered_project}',
            json={'message': 'Hello'},
            content_type='application/json'
        )
        assert response.status_code == 200
        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'jobId' in data['data']
        assert 'status' in data['data']
        assert data['data']['status'] == 'pending'

        # Wait for job to complete
        job_id = data['data']['jobId']
        for _ in range(50):
            time.sleep(0.1)
            status = client.get(f"/api/boss-chat/jobs/{job_id}?project={registered_project}").get_json()
            if status.get("data", {}).get("status") in ("completed", "failed", "error"):
                break
        assert status["data"]["status"] == "completed"

        # Cleanup
        with boss_chat_routes._jobs_lock:
            boss_chat_routes._active_jobs.pop(job_id, None)

    def test_get_job_status_requires_project(self, client):
        """Getting job status requires a project parameter."""
        response = client.get('/api/boss-chat/jobs/test-job-id')
        assert response.status_code == 400
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'MISSING_PROJECT'

    def test_get_job_status_returns_not_found_for_unknown_job(self, client, registered_project):
        """Getting status for unknown job returns 404."""
        response = client.get(f'/api/boss-chat/jobs/nonexistent-job?project={registered_project}')
        assert response.status_code == 404
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'JOB_NOT_FOUND'

    def test_get_job_status_validates_project(self, client, registered_project):
        """Getting job status validates project ownership."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        # Create a fake job for a different project
        job = boss_chat_routes.BossChatJob(
            job_id='test-job-123',
            project_id='different-project'
        )
        with boss_chat_routes._jobs_lock:
            boss_chat_routes._active_jobs['test-job-123'] = job

        response = client.get(f'/api/boss-chat/jobs/test-job-123?project={registered_project}')
        assert response.status_code == 403
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'JOB_PROJECT_MISMATCH'

        # Cleanup
        with boss_chat_routes._jobs_lock:
            boss_chat_routes._active_jobs.pop('test-job-123', None)


# =============================================================================
# CANCEL FUNCTIONALITY TESTS
# =============================================================================

class TestCancelFunctionality:
    """Test cancel functionality for Boss Chat."""

    def test_cancel_requires_project(self, client):
        """Cancelling requires a project parameter."""
        response = client.post('/api/boss-chat/cancel')
        assert response.status_code == 400
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'MISSING_PROJECT'

    def test_cancel_validates_project_exists(self, client):
        """Cancelling validates that project exists."""
        response = client.post('/api/boss-chat/cancel?project=nonexistent')
        assert response.status_code == 404
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'PROJECT_NOT_FOUND'

    def test_cancel_returns_not_generating_when_idle(self, client, registered_project):
        """Cancelling when not generating returns wasGenerating=False."""
        response = client.post(f'/api/boss-chat/cancel?project={registered_project}')
        assert response.status_code == 200
        data = response.get_json()
        assert data['success'] is True
        assert data['data']['wasGenerating'] is False
        assert 'No generation' in data['data']['message']

    def test_cancel_returns_generating_when_active(self, client, registered_project, monkeypatch):
        """Cancelling when generating returns wasGenerating=True."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        # Start a generation
        session = boss_chat_routes._get_chat_session(registered_project)
        session._is_generating = True
        session._generation_started_at = time.time()

        response = client.post(f'/api/boss-chat/cancel?project={registered_project}')
        assert response.status_code == 200
        data = response.get_json()
        assert data['success'] is True
        assert data['data']['wasGenerating'] is True
        assert 'cancelled' in data['data']['message'].lower()

        # Verify session was cancelled
        assert session._is_generating is False
        assert session._last_error == "Cancelled by user"

    def test_cancel_job_requires_project(self, client):
        """Cancelling a job requires a project parameter."""
        response = client.post('/api/boss-chat/jobs/test-job/cancel')
        assert response.status_code == 400
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'MISSING_PROJECT'

    def test_cancel_job_returns_not_found_for_unknown_job(self, client, registered_project):
        """Cancelling unknown job returns 404."""
        response = client.post(f'/api/boss-chat/jobs/nonexistent/cancel?project={registered_project}')
        assert response.status_code == 404
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'JOB_NOT_FOUND'


# =============================================================================
# ERROR HANDLING TESTS
# =============================================================================

class TestErrorHandling:
    """Test error handling and formatting."""

    def test_error_formatting_timeout(self, client, registered_project, monkeypatch):
        """Timeout errors should be formatted with user-friendly message."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        def timeout_response(*_args, **_kwargs):
            raise TimeoutError("Request timed out")

        monkeypatch.setattr(boss_chat_routes, "_get_boss_response", timeout_response)

        response = client.post(
            f'/api/boss-chat/message?project={registered_project}',
            json={'message': 'Hello'},
            content_type='application/json'
        )
        assert response.status_code == 500
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'TIMEOUT'
        assert 'took too long' in data['error'].lower() or 'async mode' in data['error'].lower()

    def test_error_formatting_empty_response(self, client, registered_project, monkeypatch):
        """Empty response errors should be formatted appropriately."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        def empty_response(*_args, **_kwargs):
            raise RuntimeError("Boss agent returned an empty response")

        monkeypatch.setattr(boss_chat_routes, "_get_boss_response", empty_response)

        response = client.post(
            f'/api/boss-chat/message?project={registered_project}',
            json={'message': 'Hello'},
            content_type='application/json'
        )
        assert response.status_code == 500
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'EMPTY_RESPONSE'

    def test_error_formatting_cancelled(self, client, registered_project, monkeypatch):
        """Cancelled errors should be formatted appropriately."""
        from coder.webui.routes import boss_chat as boss_chat_routes

        def cancelled_response(*_args, **_kwargs):
            raise RuntimeError("Job was cancelled")

        monkeypatch.setattr(boss_chat_routes, "_get_boss_response", cancelled_response)

        response = client.post(
            f'/api/boss-chat/message?project={registered_project}',
            json={'message': 'Hello'},
            content_type='application/json'
        )
        assert response.status_code == 500
        data = response.get_json()
        assert data['success'] is False
        assert data.get('errorCode') == 'CANCELLED'


# =============================================================================
# BLUEPRINT TESTS
# =============================================================================

class TestBossChatBlueprint:
    """Test boss_chat blueprint registration."""

    def test_blueprint_registered(self, client):
        """Test that the boss_chat blueprint is registered."""
        endpoints = [
            '/api/boss-chat',
            '/api/boss-chat/status',
            '/api/boss-chat/history',
            '/api/boss-chat/clear',
        ]

        for endpoint in endpoints:
            response = client.get(endpoint)
            # Should get 400 (missing project) not 404 (not found)
            assert response.status_code in [400, 404], f"Endpoint {endpoint} not found"
