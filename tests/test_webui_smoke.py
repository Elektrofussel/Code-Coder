"""Small WebUI smoke suite covering key browser-facing surfaces."""

from pathlib import Path

import pytest


@pytest.fixture
def client():
    from coder.webui.server import create_app

    app = create_app()
    app.config["TESTING"] = True
    app.config["DEBUG"] = False

    with app.test_client() as client:
        yield client


def test_index_serves_git_updates_and_control_center_shell(client):
    """The SPA shell should expose the core Git, Updates and Control Center anchors."""
    response = client.get("/")
    assert response.status_code == 200

    html = response.get_data(as_text=True)
    assert 'id="view-git"' in html
    assert 'id="view-updates"' in html
    assert 'id="settings-controlCenter"' in html
    assert 'id="cc-setup-form"' in html
    assert 'id="git-workspace-name"' in html
    assert 'id="codecoder-update-card"' in html


def test_static_frontend_modules_are_served(client):
    """Critical WebUI modules should be directly available."""
    for path in (
        "/static/js/api.js",
        "/static/js/git.js",
        "/static/js/updates.js",
    ):
        response = client.get(path)
        assert response.status_code == 200, path


def test_git_and_update_empty_state_contracts(client):
    """Read-only git endpoints and update check should expose browser-safe payloads."""
    git_status = client.get("/api/git/status")
    git_branches = client.get("/api/git/branches")
    git_log = client.get("/api/git/log")
    updates = client.get("/api/updates/check")

    assert git_status.status_code == 200
    assert git_status.get_json()["data"]["reason"] in {"no_project", "not_git_repo"}

    assert git_branches.status_code == 200
    assert git_branches.get_json()["data"]["branches"] == []

    assert git_log.status_code == 200
    assert git_log.get_json()["data"]["commits"] == []

    assert updates.status_code == 200
    update_data = updates.get_json()["data"]
    assert "maintenance" in update_data
    assert "last_update" in update_data
