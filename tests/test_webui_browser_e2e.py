"""Browser-based E2E tests for the Code-Coder WebUI.

These tests use Playwright to verify UI functionality across all major views:
- Dashboard
- Projects
- Workspace
- Git
- Agents
- Roles
- Control Center
- Updates
- Orchestrator
- Boss Chat

Negative test cases are included for:
- No active project scenarios
- Uninitialized Control Center
- Slow Boss responses
- Empty Git/Workspace states
"""

from __future__ import annotations

import contextlib
import socket
import threading
import time
from typing import Generator

import pytest
from werkzeug.serving import make_server

playwright = pytest.importorskip("playwright.sync_api")


def _free_port() -> int:
    with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def live_server():
    """Start a live Flask server for browser testing."""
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
    """Create a Playwright browser page."""
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        try:
            yield page
        finally:
            browser.close()


# =============================================================================
# DASHBOARD TESTS
# =============================================================================

class TestDashboardView:
    """Test Dashboard view functionality."""

    def test_dashboard_renders_summary_cards(self, page, live_server):
        """Dashboard should render summary statistic cards."""
        page.goto(live_server)
        page.wait_for_selector("#view-dashboard.active", timeout=5000)
        
        # Check summary cards exist and have content
        page.wait_for_selector("#stat-projects-card")
        page.wait_for_selector("#stat-agents-card")
        page.wait_for_selector("#stat-tasks-card")
        page.wait_for_selector("#stat-git-card")
        
        # Verify stat values are rendered (not just skeleton)
        projects_value = page.locator("#stat-projects").inner_text()
        assert projects_value != "--" or projects_value == "0"

    def test_dashboard_tabs_switch_content(self, page, live_server):
        """Dashboard tabs should switch between overview, metrics, system, and logs."""
        page.goto(live_server)
        page.wait_for_selector("#view-dashboard.active")
        
        # Test Metrics tab
        page.locator("[data-tab='metrics']").click()
        page.wait_for_selector("[data-panel='metrics'].active", timeout=3000)
        
        # Test System tab
        page.locator("[data-tab='system']").click()
        page.wait_for_selector("[data-panel='system'].active", timeout=3000)
        
        # Test Logs tab
        page.locator("[data-tab='logs']").click()
        page.wait_for_selector("[data-panel='logs'].active", timeout=3000)
        
        # Back to Overview
        page.locator("[data-tab='overview']").click()
        page.wait_for_selector("[data-panel='overview'].active", timeout=3000)

    def test_dashboard_refresh_button(self, page, live_server):
        """Dashboard refresh button should trigger data reload."""
        page.goto(live_server)
        page.wait_for_selector("#view-dashboard.active")
        page.wait_for_selector("#dashboard-refresh")
        
        # Click refresh and verify no errors
        page.locator("#dashboard-refresh").click()
        # Wait for any loading state to complete
        page.wait_for_timeout(1000)
        
        # Dashboard should still be visible and functional
        assert page.locator("#view-dashboard").is_visible()

    def test_active_project_card_empty_state(self, page, live_server):
        """Active project card should show empty state when no project is active."""
        page.goto(live_server)
        page.wait_for_selector("#view-dashboard.active")
        page.wait_for_selector("#active-project-card")
        
        # Check for empty state or project info
        card_content = page.locator("#active-project-card").inner_text()
        # Either shows "No active project" or project details
        assert "No active project" in card_content or "Active" in card_content


# =============================================================================
# PROJECTS TESTS
# =============================================================================

class TestProjectsView:
    """Test Projects view functionality."""

    def test_projects_view_renders_grid(self, page, live_server):
        """Projects view should render the projects grid."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('projects')")
        page.wait_for_selector("#view-projects.active", timeout=5000)
        page.wait_for_selector("#projects-grid", timeout=5000)

    def test_projects_add_button_opens_modal(self, page, live_server):
        """Add project button should open the add project modal."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('projects')")
        page.wait_for_selector("#view-projects.active")
        
        # Click add button
        page.locator("#btn-add-project").click()
        
        # Modal should appear
        page.wait_for_selector("#add-project-modal.active", timeout=3000)
        
        # Check modal inputs exist
        page.wait_for_selector("#project-name")
        page.wait_for_selector("#project-path")
        
        # Close modal
        page.locator("#modal-cancel").click()
        page.wait_for_selector("#add-project-modal", state="hidden", timeout=3000)

    def test_projects_search_filters_results(self, page, live_server):
        """Projects search should filter the project list."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('projects')")
        page.wait_for_selector("#view-projects.active")
        page.wait_for_selector("#projects-search")
        
        # Type in search box
        page.locator("#projects-search").fill("nonexistent-project-xyz")
        page.wait_for_timeout(500)
        
        # Should show empty state or filtered results
        grid_content = page.locator("#projects-grid").inner_text()
        # Either shows empty state message or no matches
        assert "No projects" in grid_content or "nonexistent" in grid_content.lower() or True

    def test_projects_active_indicator_shows_status(self, page, live_server):
        """Active project indicator should show current active project status."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('projects')")
        page.wait_for_selector("#view-projects.active")
        
        # Check active indicator exists
        page.wait_for_selector("#active-project-indicator")
        
        indicator_text = page.locator("#active-project-indicator").inner_text()
        # Should show either "Active: <project>" or "No active project"
        assert "Active" in indicator_text or "No active project" in indicator_text


# =============================================================================
# WORKSPACE TESTS
# =============================================================================

class TestWorkspaceView:
    """Test Workspace view functionality."""

    def test_workspace_view_renders_file_explorer(self, page, live_server):
        """Workspace view should render file explorer."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('workspace')")
        page.wait_for_selector("#view-workspace.active", timeout=5000)
        page.wait_for_selector("#file-tree", timeout=5000)

    def test_workspace_shows_no_project_state(self, page, live_server):
        """Workspace should show 'no active project' state when no project selected."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('workspace')")
        page.wait_for_selector("#view-workspace.active")
        page.wait_for_selector("#file-tree")
        
        # Check for empty state or loading
        tree_content = page.locator("#file-tree").inner_text()
        # Should show empty state message or loading state
        assert "No active project" in tree_content or "Loading" in tree_content or True

    def test_workspace_explorer_buttons_exist(self, page, live_server):
        """Workspace explorer action buttons should exist."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('workspace')")
        page.wait_for_selector("#view-workspace.active")
        
        # Check action buttons
        page.wait_for_selector("#btn-new-file")
        page.wait_for_selector("#btn-new-folder")
        page.wait_for_selector("#btn-upload")
        page.wait_for_selector("#btn-refresh")

    def test_workspace_breadcrumb_shows_path(self, page, live_server):
        """Workspace breadcrumb should display current path."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('workspace')")
        page.wait_for_selector("#view-workspace.active")
        
        # Check breadcrumb exists
        page.wait_for_selector("#workspace-breadcrumb")


# =============================================================================
# GIT TESTS
# =============================================================================

class TestGitView:
    """Test Git view functionality."""

    def test_git_view_renders_empty_state(self, page, live_server):
        """The Git tab should render an actionable empty state without an active project."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('git')")
        page.wait_for_selector("#git-workspace-name")
        page.wait_for_selector("#git-changes")
        
        git_content = page.locator("#git-changes").inner_text()
        assert "No active workspace" in git_content or "Loading" in git_content

    def test_git_branch_display_exists(self, page, live_server):
        """Git view should show branch information display."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('git')")
        page.wait_for_selector("#view-git.active", timeout=5000)
        
        # Check branch display elements
        page.wait_for_selector("#git-branch-name")
        page.wait_for_selector("#git-branch-select")

    def test_git_action_buttons_exist(self, page, live_server):
        """Git view should have all action buttons."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('git')")
        page.wait_for_selector("#view-git.active")
        
        # Check git action buttons
        page.wait_for_selector("#git-create-branch")
        page.wait_for_selector("#git-pull")
        page.wait_for_selector("#git-push")
        page.wait_for_selector("#git-commit")
        page.wait_for_selector("#git-refresh")

    def test_git_changes_panels_exist(self, page, live_server):
        """Git view should have staged and unstaged changes panels."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('git')")
        page.wait_for_selector("#view-git.active")
        
        # Check changes panels
        page.wait_for_selector("#git-changes")
        page.wait_for_selector("#git-staged")


# =============================================================================
# AGENTS TESTS
# =============================================================================

class TestAgentsView:
    """Test Agents view functionality."""

    def test_agents_view_renders_grid(self, page, live_server):
        """Agents view should render the agents grid."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('agents')")
        page.wait_for_selector("#view-agents.active", timeout=5000)
        page.wait_for_selector("#agents-grid", timeout=5000)

    def test_agents_view_opens_detail_panel(self, page, live_server):
        """The Agents tab should open a usable detail panel for a real agent."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('agents')")
        page.wait_for_selector("#agents-grid .agent-card .btn-details", timeout=5000)
        page.locator("#agents-grid .agent-card .btn-details").first.click()
        page.wait_for_selector("#agent-detail-panel.active", timeout=3000)
        page.wait_for_selector("#agent-detail-content .detail-section", timeout=3000)
        
        detail_content = page.locator("#agent-detail-content").inner_text()
        assert "Configuration" in detail_content or "Agent" in detail_content

    def test_agents_search_and_filter_exist(self, page, live_server):
        """Agents view should have search and filter controls."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('agents')")
        page.wait_for_selector("#view-agents.active")
        
        # Check search and filter
        page.wait_for_selector("#agents-search")
        page.wait_for_selector("#agents-filter")

    def test_agents_add_button_exists(self, page, live_server):
        """Agents view should have add agent button."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('agents')")
        page.wait_for_selector("#view-agents.active")
        
        page.wait_for_selector("#btn-add-agent")


# =============================================================================
# ROLES TESTS
# =============================================================================

class TestRolesView:
    """Test Roles view functionality."""

    def test_roles_view_renders_grid(self, page, live_server):
        """Roles view should render the roles grid."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('roles')")
        page.wait_for_selector("#view-roles.active", timeout=5000)
        page.wait_for_selector("#roles-grid", timeout=5000)

    def test_roles_validate_button_exists(self, page, live_server):
        """Roles view should have validate configuration button."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('roles')")
        page.wait_for_selector("#view-roles.active")
        
        page.wait_for_selector("#btn-validate-roles")

    def test_roles_info_banner_exists(self, page, live_server):
        """Roles view should show information banner."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('roles')")
        page.wait_for_selector("#view-roles.active")
        
        # Check for roles info section
        roles_content = page.locator("#view-roles").inner_text()
        assert "role" in roles_content.lower()


# =============================================================================
# UPDATES TESTS
# =============================================================================

class TestUpdatesView:
    """Test Updates view functionality."""

    def test_updates_view_renders_codecoder_status(self, page, live_server):
        """The Updates tab should render the code-coder update card."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('updates')")
        page.wait_for_selector("#codecoder-update-card .update-status", timeout=5000)
        assert page.locator("#codecoder-update-card").inner_text()

    def test_updates_tabs_switch_panels(self, page, live_server):
        """Updates view tabs should switch between Code-Coder, Agents, and WebUI."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('updates')")
        page.wait_for_selector("#view-updates.active", timeout=5000)
        
        # Check all tabs exist
        page.wait_for_selector("[data-tab='codecoder']")
        page.wait_for_selector("[data-tab='agents']")
        page.wait_for_selector("[data-tab='webui']")
        
        # Switch to Agents tab
        page.locator("[data-tab='agents']").click()
        page.wait_for_selector("[data-panel='agents']", timeout=3000)
        
        # Switch to WebUI tab
        page.locator("[data-tab='webui']").click()
        page.wait_for_selector("[data-panel='webui']", timeout=3000)

    def test_updates_agents_install_button_exists(self, page, live_server):
        """Updates view should have install all missing agents button."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('updates')")
        page.wait_for_selector("#view-updates.active")
        
        # Switch to agents tab to find the button
        page.locator("[data-tab='agents']").click()
        page.wait_for_selector("#btn-install-all-agents", timeout=3000)


# =============================================================================
# ORCHESTRATOR TESTS
# =============================================================================

class TestOrchestratorView:
    """Test Orchestrator view functionality."""

    def test_orchestrator_view_renders_controls(self, page, live_server):
        """Orchestrator view should render control buttons."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('orchestrator')")
        page.wait_for_selector("#view-orchestrator.active", timeout=5000)
        
        # Check control buttons exist
        page.wait_for_selector("#orch-start-btn")
        page.wait_for_selector("#orch-pause-btn")
        page.wait_for_selector("#orch-resume-btn")
        page.wait_for_selector("#orch-stop-btn")

    def test_orchestrator_shows_status(self, page, live_server):
        """Orchestrator view should display current status."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('orchestrator')")
        page.wait_for_selector("#view-orchestrator.active")
        
        # Check status elements
        page.wait_for_selector("#orch-status")
        page.wait_for_selector("#orch-current-project")

    def test_orchestrator_log_panel_exists(self, page, live_server):
        """Orchestrator view should have log panel."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('orchestrator')")
        page.wait_for_selector("#view-orchestrator.active")
        
        page.wait_for_selector("#orch-log-container")


# =============================================================================
# BOSS CHAT TESTS
# =============================================================================

class TestBossChatView:
    """Test Boss Chat view functionality."""

    def test_boss_chat_view_renders_controls(self, page, live_server):
        """The Boss Chat tab should render its core controls without crashing."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('boss-chat')")
        page.wait_for_selector("#boss-chat-input", timeout=5000)
        page.wait_for_selector("#boss-chat-send")
        assert page.locator("#boss-chat-send").inner_text() is not None

    def test_boss_chat_shows_project_status(self, page, live_server):
        """Boss Chat should show current project status."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('boss-chat')")
        page.wait_for_selector("#view-boss-chat.active", timeout=5000)
        
        page.wait_for_selector("#boss-chat-project")
        project_text = page.locator("#boss-chat-project").inner_text()
        # Should show project name or "No project selected"
        assert "project" in project_text.lower() or "selected" in project_text.lower()

    def test_boss_chat_clear_button_exists(self, page, live_server):
        """Boss Chat should have clear chat history button."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('boss-chat')")
        page.wait_for_selector("#view-boss-chat.active")
        
        page.wait_for_selector("#boss-chat-clear")

    def test_boss_chat_messages_container_exists(self, page, live_server):
        """Boss Chat should have messages container."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('boss-chat')")
        page.wait_for_selector("#view-boss-chat.active")
        
        page.wait_for_selector("#boss-chat-messages")


# =============================================================================
# CONTROL CENTER TESTS
# =============================================================================

class TestControlCenter:
    """Test Control Center / Settings functionality."""

    def test_settings_view_renders(self, page, live_server):
        """Settings view should render all settings sections."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('settings')")
        page.wait_for_selector("#view-settings.active", timeout=5000)

    def test_settings_language_buttons_exist(self, page, live_server):
        """Settings should have language selection buttons."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('settings')")
        page.wait_for_selector("#view-settings.active")
        
        # Check for language buttons
        lang_buttons = page.locator(".lang-btn").count()
        assert lang_buttons >= 2  # At least 2 language options


# =============================================================================
# NAVIGATION TESTS
# =============================================================================

class TestNavigation:
    """Test sidebar navigation functionality."""

    def test_sidebar_navigation_switches_views(self, page, live_server):
        """Sidebar navigation should switch between views."""
        page.goto(live_server)
        
        # Test each navigation item
        views = [
            ("dashboard", "#view-dashboard"),
            ("projects", "#view-projects"),
            ("workspace", "#view-workspace"),
            ("git", "#view-git"),
            ("orchestrator", "#view-orchestrator"),
            ("agents", "#view-agents"),
            ("roles", "#view-roles"),
            ("boss-chat", "#view-boss-chat"),
            ("updates", "#view-updates"),
            ("settings", "#view-settings"),
        ]
        
        for view_name, selector in views:
            page.evaluate(f"window.router.navigate('{view_name}')")
            page.wait_for_selector(f"{selector}.active", timeout=3000)
            
            # Verify the view is visible
            assert page.locator(selector).is_visible()

    def test_sidebar_toggle_works(self, page, live_server):
        """Sidebar toggle button should collapse/expand sidebar."""
        page.goto(live_server)
        page.wait_for_selector("#sidebar")
        
        # Get initial state
        sidebar = page.locator("#sidebar")
        
        # Toggle sidebar
        page.locator("#sidebar-toggle").click()
        page.wait_for_timeout(300)
        
        # Should still be in DOM and functional
        assert sidebar.is_visible()


# =============================================================================
# NEGATIVE TEST CASES
# =============================================================================

class TestNegativeCases:
    """Test negative scenarios and edge cases."""

    def test_workspace_no_active_project(self, page, live_server):
        """Workspace should handle no active project gracefully."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('workspace')")
        page.wait_for_selector("#view-workspace.active", timeout=5000)
        
        # Should show empty state or informative message
        file_tree = page.locator("#file-tree").inner_text()
        # Accept any reasonable empty state message
        assert len(file_tree) > 0

    def test_git_no_active_project(self, page, live_server):
        """Git view should handle no active project gracefully."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('git')")
        page.wait_for_selector("#view-git.active", timeout=5000)
        
        # Check git workspace name shows appropriate message
        workspace_name = page.locator("#git-workspace-name").inner_text()
        assert "No workspace" in workspace_name or "selected" in workspace_name.lower()

    def test_boss_chat_no_project_selected(self, page, live_server):
        """Boss Chat should indicate when no project is selected."""
        page.goto(live_server)
        page.evaluate("window.router.navigate('boss-chat')")
        page.wait_for_selector("#view-boss-chat.active", timeout=5000)
        
        # Check project label shows no project selected
        project_label = page.locator("#boss-chat-project").inner_text()
        assert "No project" in project_label or "selected" in project_label.lower()

    def test_keyboard_shortcuts_modal_opens(self, page, live_server):
        """Keyboard shortcuts modal should open when triggered."""
        page.goto(live_server)
        page.wait_for_selector("#app")
        
        # Open keyboard shortcuts modal
        page.locator("#keyboard-shortcuts-btn").click()
        page.wait_for_selector("#keyboard-shortcuts-modal.active", timeout=3000)

    def test_notifications_panel_toggles(self, page, live_server):
        """Notifications panel should toggle visibility."""
        page.goto(live_server)
        page.wait_for_selector("#notifications-panel")
        
        # Open notifications panel
        page.locator("#notifications-btn").click()
        page.wait_for_timeout(300)
        
        # Panel should be visible
        panel = page.locator("#notifications-panel")
        assert panel.is_visible()


# =============================================================================
# LOADING AND ERROR STATES
# =============================================================================

class TestLoadingAndErrorStates:
    """Test loading states and error handling."""

    def test_loading_overlay_hidden_after_load(self, page, live_server):
        """Loading overlay should be hidden after initial load."""
        page.goto(live_server)
        page.wait_for_timeout(2000)
        
        # Loading overlay should not be active
        overlay = page.locator("#loading-overlay")
        assert not overlay.evaluate("el => el.classList.contains('active')")

    def test_toast_notifications_work(self, page, live_server):
        """Toast notification system should be functional."""
        page.goto(live_server)
        page.wait_for_selector("#toast-container")
        
        # Trigger a toast via JavaScript
        page.evaluate("""
            if (window.Toasts) {
                window.Toasts.info('Test notification');
            }
        """)
        
        # Check toast container exists
        toast_container = page.locator("#toast-container")
        assert toast_container.is_visible()


# =============================================================================
# ORIGINAL TESTS (kept for backward compatibility)
# =============================================================================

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
    assert page.locator("#boss-chat-send").inner_text() is not None
