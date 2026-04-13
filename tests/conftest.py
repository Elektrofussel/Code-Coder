"""Shared pytest fixtures for Code-Coder test suite."""
import pytest


@pytest.fixture
def webui_app():
    """Create a Flask test app from the WebUI factory."""
    from coder.webui.server import create_app
    app = create_app()
    app.config["TESTING"] = True
    return app


@pytest.fixture
def webui_client(webui_app):
    """Flask test client for WebUI route tests."""
    return webui_app.test_client()


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    """Isolate config/CC paths to a temp directory.

    Sets coder.config.BASE and coder.control_center.registry.CC_BASE
    to tmp_path subdirectories so tests don't touch the real ~/.coder/.
    """
    home = tmp_path / "coder-home"
    home.mkdir()
    cc_base = tmp_path / "control_center"
    cc_base.mkdir()

    import coder.config as cfg_mod
    import coder.control_center.registry as reg_mod

    monkeypatch.setattr(cfg_mod, "BASE", home)
    monkeypatch.setattr(reg_mod, "CC_BASE", cc_base)

    return {"home": home, "cc_base": cc_base}
