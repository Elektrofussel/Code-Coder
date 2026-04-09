"""Tests for Code-Coder WebUI Agents routes."""

from unittest.mock import patch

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


class TestAgentsAPI:
    """Test agents API endpoints."""

    def test_get_catalog(self, client):
        """Test GET /api/agents/catalog returns catalog - basic test."""
        response = client.get('/api/agents/catalog')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert isinstance(data['data'], list)

    def test_catalog_contains_agents(self, client):
        """Test GET /api/agents/catalog contains known agents."""
        response = client.get('/api/agents/catalog')
        assert response.status_code == 200

        data = response.get_json()
        agents = data['data']
        agent_names = [a['name'] for a in agents]

        # Should contain known catalog agents
        assert 'claude' in agent_names

    def test_get_agent_claude(self, client):
        """Test GET /api/agents/claude returns agent details."""
        response = client.get('/api/agents/claude')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        agent = data['data']
        assert agent['name'] == 'claude'
        assert 'status' in agent

    def test_get_unknown_agent_returns_404(self, client):
        """Test GET /api/agents/<unknown> returns 404."""
        response = client.get('/api/agents/nonexistent_agent_xyz')
        assert response.status_code == 404

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data

    def test_add_agent_missing_name_returns_400(self, client):
        """Test POST /api/agents without name returns 400."""
        response = client.post(
            '/api/agents',
            json={'model': 'some-model'},
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data
        assert 'name' in data['error'].lower()

    def test_add_agent_unknown_catalog_returns_400(self, client):
        """Test POST /api/agents with unknown agent name returns 400."""
        response = client.post(
            '/api/agents',
            json={'name': 'invalid_agent_name'},
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data

    def test_add_agent_no_json_returns_400(self, client):
        """Test POST /api/agents without JSON returns 400."""
        response = client.post(
            '/api/agents',
            data='not json',
            content_type='text/plain'
        )
        assert response.status_code == 400

    def test_test_agent_connectivity(self, client):
        """Test POST /api/agents/<name>/test tests agent connectivity."""
        response = client.post('/api/agents/claude/test')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'tests' in data['data']
        assert 'command' in data['data']['tests']

    def test_test_unknown_agent_returns_404(self, client):
        """Test POST /api/agents/<unknown>/test returns 404."""
        response = client.post('/api/agents/unknown_agent_test/test')
        assert response.status_code == 404

    @patch('coder.webui.routes.agents._get_agent_config_with_defaults')
    @patch('coder.webui.routes.agents.load_cfg')
    def test_list_agents_paginates_before_building_status(self, load_cfg_mock, config_with_defaults_mock, client):
        """Listing should only build the requested page instead of every catalog entry."""
        load_cfg_mock.return_value = {
            'agents': {
                'claude': {'cmd': 'claude'},
                'codex': {'cmd': 'codex'},
            }
        }

        def fake_agent(name, cfg, include_health=True):
            return {'name': name, 'status': {}, 'cmd': cfg.get('cmd', ''), 'model': ''}

        config_with_defaults_mock.side_effect = fake_agent

        response = client.get('/api/agents?page=1&per_page=2')
        assert response.status_code == 200

        payload = response.get_json()['data']
        assert payload['pagination']['page'] == 1
        assert payload['pagination']['per_page'] == 2
        assert len(payload['agents']) == 2
        assert payload['configured'] == 2
        assert config_with_defaults_mock.call_count == 2


class TestAgentsBlueprint:
    """Test agents blueprint registration."""

    def test_blueprint_registered(self, client):
        """Test that the agents blueprint is registered."""
        endpoints = [
            '/api/agents/catalog',
            '/api/agents/claude',
        ]

        for endpoint in endpoints:
            response = client.get(endpoint)
            # Should not return 404 (route not found)
            assert response.status_code != 404, f"Endpoint {endpoint} not found"
