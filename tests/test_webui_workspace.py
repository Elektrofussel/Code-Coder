"""Tests for Code-Coder WebUI Workspace routes."""

import json
import io
import pytest
from pathlib import Path


@pytest.fixture(autouse=True)
def reset_active_project():
    """Reset active project before each test."""
    from coder.webui.services.project_registry import get_registry
    registry = get_registry()
    registry.set_active_project(None)
    yield
    registry.set_active_project(None)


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
    """Register a temp project as active."""
    from coder.webui.services.project_registry import get_registry

    # Create project directory
    project_dir = tmp_path / "test_project"
    project_dir.mkdir()

    # Create test files
    (project_dir / "test.txt").write_text("Hello, World!")
    (project_dir / "sample.py").write_text("print('hello')\n")

    # Create subdirectory
    sub_dir = project_dir / "subdir"
    sub_dir.mkdir()
    (sub_dir / "nested.txt").write_text("nested content")

    registry = get_registry()
    project = registry.add_project("Test Project", str(project_dir))
    registry.set_active_project(project["id"])

    yield project["id"]

    # Cleanup
    try:
        registry.remove_project(project["id"])
    except Exception:
        pass


class TestWorkspaceAPI:
    """Test workspace API endpoints."""

    def test_list_workspace_no_project_returns_404(self, client):
        """Test GET /api/workspace without active project returns 404."""
        response = client.get('/api/workspace')
        assert response.status_code == 404

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data

    def test_get_file_content_no_project_returns_404(self, client):
        """Test GET /api/workspace/<path>/content without project returns 404."""
        response = client.get('/api/workspace/somefile.txt/content')
        assert response.status_code == 404

    def test_update_file_no_project_returns_404(self, client):
        """Test PUT /api/workspace/<path> without project returns 404."""
        response = client.put(
            '/api/workspace/somefile.txt',
            json={'content': 'new content'},
            content_type='application/json'
        )
        assert response.status_code == 404

    def test_create_file_no_project_returns_404(self, client):
        """Test POST /api/workspace/<path> without project returns 404."""
        response = client.post(
            '/api/workspace/newfile.txt',
            json={'content': ''},
            content_type='application/json'
        )
        assert response.status_code == 404

    def test_delete_file_no_project_returns_404(self, client):
        """Test DELETE /api/workspace/<path> without project returns 404."""
        response = client.delete('/api/workspace/somefile.txt')
        assert response.status_code == 404


class TestWorkspaceWithProject:
    """Test workspace API with an active project."""

    def test_list_workspace_root(self, client, registered_project):
        """Test GET /api/workspace lists project root."""
        response = client.get('/api/workspace')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'items' in data['data']
        assert isinstance(data['data']['items'], list)

    def test_list_workspace_subdirectory(self, client, registered_project):
        """Test GET /api/workspace/<path> lists subdirectory."""
        response = client.get('/api/workspace/subdir')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'items' in data['data']

    def test_get_file_content(self, client, registered_project):
        """Test GET /api/workspace/<path>/content returns file content."""
        response = client.get('/api/workspace/test.txt/content')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert data['data']['content'] == 'Hello, World!'

    def test_get_nonexistent_file_returns_404(self, client, registered_project):
        """Test GET /api/workspace/<nonexistent>/content returns 404."""
        response = client.get('/api/workspace/nonexistent_file_xyz.txt/content')
        assert response.status_code == 404

    def test_update_file_content(self, client, registered_project):
        """Test PUT /api/workspace/<path> updates file content."""
        response = client.put(
            '/api/workspace/test.txt',
            json={'content': 'Updated content'},
            content_type='application/json'
        )
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True

    def test_update_file_missing_content_returns_400(self, client, registered_project):
        """Test PUT /api/workspace/<path> without content returns 400."""
        response = client.put(
            '/api/workspace/test.txt',
            json={},
            content_type='application/json'
        )
        assert response.status_code == 400

    def test_create_new_file(self, client, registered_project):
        """Test POST /api/workspace/<path> creates new file."""
        response = client.post(
            '/api/workspace/brand_new_file.txt',
            json={'content': 'Brand new!'},
            content_type='application/json'
        )
        assert response.status_code == 201

        data = response.get_json()
        assert data['success'] is True

        created = client.get('/api/workspace/brand_new_file.txt/content')
        assert created.status_code == 200
        assert created.get_json()['data']['content'] == 'Brand new!'

    def test_create_duplicate_file_returns_409(self, client, registered_project):
        """Test POST /api/workspace/<existing> returns 409."""
        response = client.post(
            '/api/workspace/test.txt',
            json={'content': 'content'},
            content_type='application/json'
        )
        assert response.status_code == 409

    def test_delete_file(self, client, registered_project):
        """Test DELETE /api/workspace/<path> deletes file."""
        response = client.delete('/api/workspace/test.txt')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True

    def test_delete_nonexistent_returns_404(self, client, registered_project):
        """Test DELETE /api/workspace/<nonexistent> returns 404."""
        response = client.delete('/api/workspace/nonexistent_xyz.txt')
        assert response.status_code == 404

    def test_create_root_file_with_content(self, client, registered_project):
        """Root create endpoint should honor initial file content."""
        response = client.post(
            '/api/workspace',
            json={'name': 'root_created.txt', 'content': 'root content'},
            content_type='application/json'
        )
        assert response.status_code == 201

        content = client.get('/api/workspace/root_created.txt/content')
        assert content.status_code == 200
        assert content.get_json()['data']['content'] == 'root content'

    def test_upload_file_succeeds_without_name_error(self, client, registered_project):
        """Uploading a file should use the configured upload limit and succeed."""
        response = client.post(
            '/api/workspace/subdir/upload',
            data={'file': (io.BytesIO(b'hello upload'), 'hello.txt')},
            content_type='multipart/form-data'
        )
        assert response.status_code == 201

        uploaded = client.get('/api/workspace/subdir/hello.txt/content')
        assert uploaded.status_code == 200
        assert uploaded.get_json()['data']['content'] == 'hello upload'


class TestWorkspaceBlueprint:
    """Test workspace blueprint registration."""

    def test_blueprint_registered(self, client):
        """Test that the workspace blueprint is registered."""
        response = client.get('/api/workspace')
        # Should be 404 because no project, not 404 because route not found
        assert response.status_code == 404

        data = response.get_json()
        if 'Project not found' in data.get('error', '') or 'no active project' in data.get('error', '').lower():
            pass  # Route exists and is working correctly
        else:
            assert False, "Workspace route not properly registered"
