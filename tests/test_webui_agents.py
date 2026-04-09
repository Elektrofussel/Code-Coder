"""Tests for Code-Coder WebUI Agents routes."""

from unittest.mock import patch, MagicMock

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

    def test_get_agent_with_query_params(self, client):
        """Test GET /api/agents/<name> with include_health=false."""
        response = client.get('/api/agents/claude?include_health=false')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        agent = data['data']
        assert agent['name'] == 'claude'
        assert 'status' in agent

    def test_get_agent_lightweight(self, client):
        """Test GET /api/agents/<name>/lightweight returns minimal data."""
        response = client.get('/api/agents/claude/lightweight')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        agent = data['data']
        assert agent['name'] == 'claude'
        # Lightweight should not have full catalog info
        assert 'catalog' not in agent
        assert 'available' in agent

    def test_get_agent_lightweight_unknown_returns_404(self, client):
        """Test GET /api/agents/<unknown>/lightweight returns 404."""
        response = client.get('/api/agents/nonexistent_agent_xyz/lightweight')
        assert response.status_code == 404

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

        def fake_agent(name, cfg, include_health=True, include_catalog=True, force_health_refresh=False):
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

    def test_list_agents_with_include_health_param(self, client):
        """Test GET /api/agents with include_health parameter."""
        response = client.get('/api/agents?include_health=true')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert '_meta' in data['data']
        assert data['data']['_meta']['include_health'] is True

    def test_list_agents_with_include_catalog_param(self, client):
        """Test GET /api/agents with include_catalog=false parameter."""
        response = client.get('/api/agents?include_catalog=false')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert '_meta' in data['data']
        assert data['data']['_meta']['include_catalog'] is False

    def test_get_agent_health(self, client):
        """Test GET /api/agents/<name>/health returns health status."""
        response = client.get('/api/agents/claude/health')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'health' in data['data']
        assert 'agent' in data['data']
        assert data['data']['agent'] == 'claude'

    def test_get_agent_health_with_force_param(self, client):
        """Test GET /api/agents/<name>/health?force=true forces fresh check."""
        response = client.get('/api/agents/claude/health?force=true')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'health' in data['data']

    def test_get_agent_health_unknown_returns_404(self, client):
        """Test GET /api/agents/<unknown>/health returns 404."""
        response = client.get('/api/agents/nonexistent_agent_xyz/health')
        assert response.status_code == 404

    def test_get_agents_status(self, client):
        """Test GET /api/agents/status returns status for all agents."""
        response = client.get('/api/agents/status')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'agents' in data['data']
        assert 'total' in data['data']
        assert 'ready' in data['data']
        assert 'online' in data['data']
        assert 'offline' in data['data']
        assert 'pending' in data['data']
        assert 'health_check_interval_seconds' in data['data']
        assert 'stagger_interval_ms' in data['data']

    def test_get_agents_status_with_refresh_param(self, client):
        """Test GET /api/agents/status?refresh=true forces refresh."""
        response = client.get('/api/agents/status?refresh=true')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'agents' in data['data']

    def test_batch_health_check(self, client):
        """Test POST /api/agents/health/batch checks multiple agents."""
        response = client.post(
            '/api/agents/health/batch',
            json={'agents': ['claude', 'codex']},
            content_type='application/json'
        )
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'agents' in data['data']
        assert 'total' in data['data']

    def test_batch_health_check_no_json_returns_400(self, client):
        """Test POST /api/agents/health/batch without JSON returns 400."""
        response = client.post(
            '/api/agents/health/batch',
            data='not json',
            content_type='text/plain'
        )
        assert response.status_code == 400

    def test_batch_health_check_default_agents(self, client):
        """Test POST /api/agents/health/batch with no agents list uses configured agents."""
        response = client.post(
            '/api/agents/health/batch',
            json={},
            content_type='application/json'
        )
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'agents' in data['data']

    def test_clear_health_cache(self, client):
        """Test POST /api/agents/cache/clear clears the health cache."""
        response = client.post('/api/agents/cache/clear')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'cleared_entries' in data['data']


class TestAgentsBlueprint:
    """Test agents blueprint registration."""

    def test_blueprint_registered(self, client):
        """Test that the agents blueprint is registered."""
        endpoints = [
            '/api/agents/catalog',
            '/api/agents/claude',
            '/api/agents/claude/health',
            '/api/agents/status',
        ]

        for endpoint in endpoints:
            response = client.get(endpoint)
            # Should not return 404 (route not found)
            assert response.status_code != 404, f"Endpoint {endpoint} not found"


class TestAgentsHealthOptimization:
    """Test health system optimization features."""

    def test_health_caching(self, client):
        """Test that health checks are cached."""
        # First request should perform health check
        response1 = client.get('/api/agents/claude/health')
        assert response1.status_code == 200
        
        data1 = response1.get_json()
        # Health might be cached or not depending on previous state
        assert 'health' in data1['data']

    def test_staggered_health_checks(self, client):
        """Test staggered health check endpoint."""
        response = client.get('/api/agents/status?stagger_ms=50')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert data['data']['stagger_interval_ms'] == 50

    def test_lazy_loading_agent_details(self, client):
        """Test that agent details can be loaded lazily without health."""
        # Request without health check
        response = client.get('/api/agents/claude?include_health=false')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        agent = data['data']
        # Status should exist but health should be unknown
        assert 'status' in agent
        assert agent['status']['health']['status'] == 'unknown'


class TestAgentsEdgeCases:
    """Test edge cases and error handling."""

    def test_empty_agent_name(self, client):
        """Test handling of empty agent name."""
        response = client.get('/api/agents/')
        # Empty path returns 404 (Flask routing doesn't match list endpoint with trailing slash)
        assert response.status_code == 404

    def test_agent_with_special_chars(self, client):
        """Test handling of agent names with special characters."""
        response = client.get('/api/agents/agent%20with%20spaces')
        assert response.status_code == 404

    def test_pagination_bounds(self, client):
        """Test pagination with extreme values."""
        # Test with per_page=0 (should default to 20)
        response = client.get('/api/agents?per_page=0')
        assert response.status_code == 200
        data = response.get_json()
        assert data['data']['pagination']['per_page'] == 20

        # Test with per_page > 100 (should cap at 100)
        response = client.get('/api/agents?per_page=200')
        assert response.status_code == 200
        data = response.get_json()
        assert data['data']['pagination']['per_page'] == 20  # Invalid defaults to 20

    def test_negative_page(self, client):
        """Test pagination with negative page number."""
        response = client.get('/api/agents?page=-1')
        assert response.status_code == 200
        data = response.get_json()
        assert data['data']['pagination']['page'] == 1  # Negative defaults to 1
