"""Tests for Code-Coder WebUI Git routes."""

import json
import pytest
import subprocess
from pathlib import Path


@pytest.fixture(autouse=True)
def reset_active_project():
    """Reset active project before and after each test to avoid state leakage."""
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
def registered_git_project(tmp_path):
    """Create a temp Git repo and register it as active project."""
    from coder.webui.services.project_registry import get_registry

    # Create git repository
    repo_dir = tmp_path / "git_test_project"
    repo_dir.mkdir()

    # Initialize git repo
    result = subprocess.run(["git", "init"], cwd=repo_dir, capture_output=True, text=True)
    if result.returncode != 0:
        pytest.skip(f"Git init failed: {result.stderr}")

    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo_dir, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_dir, capture_output=True)

    # Create initial commit
    readme = repo_dir / "README.md"
    readme.write_text("# Test Project\n")
    subprocess.run(["git", "add", "."], cwd=repo_dir, capture_output=True)
    result = subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=repo_dir, capture_output=True, text=True)
    if result.returncode != 0:
        pytest.skip(f"Git commit failed: {result.stderr}")

    # Register project
    registry = get_registry()
    project = registry.add_project("Git Test Project", str(repo_dir))
    registry.set_active_project(project["id"])

    yield project["id"]

    # Cleanup
    try:
        registry.remove_project(project["id"])
    except Exception:
        pass


@pytest.fixture
def registered_git_project_with_stash(registered_git_project):
    """Create a stash in the registered git project."""
    from coder.webui.services.project_registry import get_registry

    project = get_registry().get_active_project()
    repo_dir = Path(project["path"])
    (repo_dir / "scratch.txt").write_text("stash me\n")
    subprocess.run(["git", "add", "scratch.txt"], cwd=repo_dir, capture_output=True, check=False)
    result = subprocess.run(
        ["git", "stash", "push", "--include-untracked", "-m", "test stash"],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"Git stash failed: {result.stderr}")

    return registered_git_project


class TestGitAPI:
    """Test git API endpoints."""

    def test_git_status_no_project_returns_empty_state(self, client):
        """Test GET /api/git/status without project returns an empty-state payload."""
        response = client.get('/api/git/status')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert data['data']['available'] is False
        assert data['data']['reason'] == 'no_project'
        assert data['data']['branch'] == ''
        assert data['data']['project'] is None

    def test_git_branches_no_project_returns_empty_state(self, client):
        """Test GET /api/git/branches without project returns an empty-state payload."""
        response = client.get('/api/git/branches')
        assert response.status_code == 200
        data = response.get_json()
        assert data['success'] is True
        assert data['data']['available'] is False
        assert data['data']['branches'] == []

    def test_git_log_no_project_returns_empty_state(self, client):
        """Test GET /api/git/log without project returns an empty-state payload."""
        response = client.get('/api/git/log')
        assert response.status_code == 200
        data = response.get_json()
        assert data['success'] is True
        assert data['data']['available'] is False
        assert data['data']['commits'] == []

    def test_git_branch_no_project_returns_empty_state(self, client):
        """Test GET /api/git/branch without project returns an empty-state payload."""
        response = client.get('/api/git/branch')
        assert response.status_code == 200
        data = response.get_json()
        assert data['success'] is True
        assert data['data']['available'] is False
        assert data['data']['branch'] == ''

    def test_git_diff_no_project_returns_404(self, client):
        """Test GET /api/git/diff without project returns 404."""
        response = client.get('/api/git/diff')
        assert response.status_code == 404

    def test_git_commit_no_project_returns_404(self, client):
        """Test POST /api/git/commit without project returns 404."""
        response = client.post(
            '/api/git/commit',
            json={'message': 'test commit'},
            content_type='application/json'
        )
        assert response.status_code == 404

    def test_git_stage_no_project_returns_404(self, client):
        """Test POST /api/git/stage without project returns 404."""
        response = client.post(
            '/api/git/stage',
            json={'files': []},
            content_type='application/json'
        )
        assert response.status_code == 404

    def test_git_push_no_project_returns_404(self, client):
        """Test POST /api/git/push without project returns 404."""
        response = client.post('/api/git/push', json={}, content_type='application/json')
        assert response.status_code == 404

    def test_git_pull_no_project_returns_404(self, client):
        """Test POST /api/git/pull without project returns 404."""
        response = client.post('/api/git/pull', json={}, content_type='application/json')
        assert response.status_code == 404

    def test_git_checkout_no_project_returns_404(self, client):
        """Test POST /api/git/checkout without project returns 404."""
        response = client.post(
            '/api/git/checkout',
            json={'branch': 'main'},
            content_type='application/json'
        )
        assert response.status_code == 404

    def test_git_remote_no_project_returns_404(self, client):
        """Test GET /api/git/remote without project returns 404."""
        response = client.get('/api/git/remote')
        assert response.status_code == 404


class TestGitWithProject:
    """Test git API with an active project."""

    def test_git_status_success(self, client, registered_git_project):
        """Test GET /api/git/status returns git status."""
        response = client.get('/api/git/status')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'branch' in data['data']
        assert 'isClean' in data['data']

    def test_git_branches_success(self, client, registered_git_project):
        """Test GET /api/git/branches returns branch list."""
        response = client.get('/api/git/branches')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'branches' in data['data']
        assert 'current' in data['data']

    def test_git_log_success(self, client, registered_git_project):
        """Test GET /api/git/log returns commit log."""
        response = client.get('/api/git/log')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'commits' in data['data']

    def test_git_diff_success(self, client, registered_git_project):
        """Test GET /api/git/diff returns diff output."""
        response = client.get('/api/git/diff')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'raw' in data['data']
        assert 'files' in data['data']

    def test_git_commit_no_message_returns_400(self, client, registered_git_project):
        """Test POST /api/git/commit without message returns 400."""
        response = client.post(
            '/api/git/commit',
            json={},
            content_type='application/json'
        )
        assert response.status_code == 400

    def test_git_stage_success(self, client, registered_git_project):
        """Test POST /api/git/stage stages files."""
        response = client.post(
            '/api/git/stage',
            json={'files': []},
            content_type='application/json'
        )
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True

    def test_git_checkout_missing_branch_returns_400(self, client, registered_git_project):
        """Test POST /api/git/checkout without branch returns 400."""
        response = client.post(
            '/api/git/checkout',
            json={},
            content_type='application/json'
        )
        assert response.status_code == 400

    def test_git_remote_success(self, client, registered_git_project):
        """Test GET /api/git/remote returns remotes."""
        response = client.get('/api/git/remote')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'remotes' in data['data']

    def test_git_stash_endpoints(self, client, registered_git_project_with_stash):
        """Test stash list/show/drop endpoints."""
        list_response = client.get('/api/git/stash')
        assert list_response.status_code == 200
        list_data = list_response.get_json()
        assert list_data['success'] is True
        assert list_data['data']['stashes']

        ref = list_data['data']['stashes'][0]['ref']

        show_response = client.get(f'/api/git/stash/show?ref={ref}')
        assert show_response.status_code == 200
        show_data = show_response.get_json()
        assert show_data['success'] is True
        assert show_data['data']['ref'] == ref

        drop_response = client.post(
            '/api/git/stash/drop',
            json={'ref': ref},
            content_type='application/json'
        )
        assert drop_response.status_code == 200
        drop_data = drop_response.get_json()
        assert drop_data['success'] is True


class TestGitBlueprint:
    """Test git blueprint registration."""

    def test_blueprint_registered(self, client):
        """Test that the git blueprint is registered."""
        # Check that the route exists and is handled by the git blueprint.
        response = client.get('/api/git/status')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert data['data']['available'] is False
        assert data['data']['reason'] == 'no_project'
