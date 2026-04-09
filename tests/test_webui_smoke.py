"""Small WebUI smoke suite covering key browser-facing surfaces."""

from pathlib import Path

import pytest
from bs4 import BeautifulSoup


@pytest.fixture
def client():
    from coder.webui.server import create_app

    app = create_app()
    app.config["TESTING"] = True
    app.config["DEBUG"] = False

    with app.test_client() as client:
        yield client


def test_index_serves_core_shells_for_git_updates_control_center_and_boss_chat(client):
    """The SPA shell should expose the core Git, Updates, Control Center, Boss Chat and Workspace anchors."""
    response = client.get("/")
    assert response.status_code == 200

    html = response.get_data(as_text=True)
    assert 'id="view-git"' in html
    assert 'id="view-updates"' in html
    assert 'id="settings-controlCenter"' in html
    assert 'id="cc-setup-form"' in html
    assert 'id="git-workspace-name"' in html
    assert 'id="codecoder-update-card"' in html
    assert 'id="boss-chat-project"' in html
    assert 'id="boss-chat-send"' in html
    assert 'id="btn-upload"' in html
    assert 'id="workspace-up-btn"' in html


def test_static_frontend_modules_are_served(client):
    """Critical WebUI modules should be directly available."""
    for path in (
        "/static/js/api.js",
        "/static/js/git.js",
        "/static/js/updates.js",
    ):
        response = client.get(path)
        assert response.status_code == 200, path


def test_interactive_shell_controls_are_wired():
    """Visible controls in the SPA shell should not be left completely unwired."""
    html = Path("coder/webui/static/index.html").read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")
    js_bundle = "\n".join(
        path.read_text(encoding="utf-8")
        for path in Path("coder/webui/static/js").glob("*.js")
    )

    missing_ids = []
    for tag in soup.find_all(["button", "input", "select", "textarea"]):
        element_id = tag.get("id")
        if not element_id:
            continue
        if element_id not in js_bundle and "onclick" not in tag.attrs:
            missing_ids.append(element_id)

    assert missing_ids == []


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


def test_primary_tab_endpoints_return_browser_safe_payloads(client):
    """Each main tab should have at least one browser-safe backend contract."""
    endpoints = {
        "/api/dashboard": {200},
        "/api/dashboard/metrics": {200},
        "/api/system/info": {200},
        "/api/system/config": {200},
        "/api/system/logs/json?lines=5": {200},
        "/api/projects": {200},
        "/api/projects/active": {200, 404},
        "/api/workspace": {200, 404},
        "/api/git/status": {200},
        "/api/git/branches": {200},
        "/api/orchestrator/status": {200},
        "/api/agents": {200},
        "/api/agents/catalog": {200},
        "/api/roles": {200},
        "/api/boss-chat/status": {400, 200},
        "/api/updates/check": {200},
        "/api/updates/agents": {200},
        "/api/updates/webui": {200},
        "/api/control-center/status": {200},
        "/api/control-center/catalog": {200},
    }

    for endpoint, expected_statuses in endpoints.items():
        response = client.get(endpoint)
        assert response.status_code in expected_statuses, endpoint

    workspace_response = client.get("/api/workspace")
    workspace_payload = workspace_response.get_json()
    if workspace_response.status_code == 404:
        assert workspace_payload["success"] is False
        assert "project" in workspace_payload["error"].lower()
    else:
        assert workspace_payload["success"] is True

    active_project_response = client.get("/api/projects/active")
    active_project_payload = active_project_response.get_json()
    if active_project_response.status_code == 404:
        assert active_project_payload["success"] is False
    else:
        assert active_project_payload["success"] is True
        assert active_project_payload["data"]["id"]

    boss_response = client.get("/api/boss-chat/status")
    boss_payload = boss_response.get_json()
    if boss_response.status_code == 400:
        assert boss_payload["success"] is False
        assert "project" in boss_payload["error"].lower()
    else:
        assert boss_payload["success"] is True


def test_system_logs_json_returns_empty_state_when_log_file_missing(client, monkeypatch, tmp_path):
    """Dashboard logs should degrade to an empty state on fresh hosts."""
    import coder.webui.routes.dashboard as dashboard_routes

    monkeypatch.setattr(dashboard_routes, "LOG", tmp_path / "missing.log")
    response = client.get("/api/system/logs/json?lines=5")
    assert response.status_code == 200

    payload = response.get_json()
    assert payload["success"] is True
    assert payload["data"]["entries"] == []
    assert payload["data"]["total"] == 0
    assert payload["data"]["missing"] is True
