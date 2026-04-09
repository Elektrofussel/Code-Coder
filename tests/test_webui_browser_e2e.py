"""Optional browser-based smoke tests for the WebUI."""

from __future__ import annotations

import contextlib
import socket
import threading

import pytest
from werkzeug.serving import make_server


playwright = pytest.importorskip("playwright.sync_api")


def _free_port() -> int:
    with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def live_server():
    from coder.webui.server import create_app

    app = create_app()
    app.config["TESTING"] = True
    port = _free_port()
    server = make_server("127.0.0.1", port, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)


@pytest.fixture
def page():
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        try:
            yield page
        finally:
            browser.close()


def test_git_view_renders_empty_state(page, live_server):
    """The Git tab should render an actionable empty state without an active project."""
    page.goto(live_server)
    page.evaluate("window.router.navigate('git')")
    page.wait_for_selector("#git-workspace-name")
    page.wait_for_selector("#git-changes .empty-state")
    assert "No active workspace" in page.locator("#git-changes").inner_text()


def test_updates_view_renders_codecoder_status(page, live_server):
    """The Updates tab should render the code-coder update card."""
    page.goto(live_server)
    page.evaluate("window.router.navigate('updates')")
    page.wait_for_selector("#codecoder-update-card .update-status")
    assert page.locator("#codecoder-update-card").inner_text()


def test_agents_view_opens_detail_panel(page, live_server):
    """The Agents tab should open a usable detail panel for a real agent."""
    page.goto(live_server)
    page.evaluate("window.router.navigate('agents')")
    page.wait_for_selector("#agents-grid .agent-card .btn-details")
    page.locator("#agents-grid .agent-card .btn-details").first.click()
    page.wait_for_selector("#agent-detail-panel.active")
    page.wait_for_selector("#agent-detail-content .detail-section")
    assert "Configuration" in page.locator("#agent-detail-content").inner_text()


def test_boss_chat_view_renders_controls(page, live_server):
    """The Boss Chat tab should render its core controls without crashing."""
    page.goto(live_server)
    page.evaluate("window.router.navigate('boss-chat')")
    page.wait_for_selector("#boss-chat-input")
    page.wait_for_selector("#boss-chat-send")
    assert page.locator("#boss-chat-send").inner_text()
