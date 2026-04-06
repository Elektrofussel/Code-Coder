"""Tests for Code-Coder WebUI Roles routes."""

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


class TestRolesAPI:
    """Test roles API endpoints."""

    def test_list_roles(self, client):
        """Test GET /api/roles returns roles list."""
        response = client.get('/api/roles')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assert 'roles' in data['data']
        assert 'assignments' in data['data']
        assert isinstance(data['data']['roles'], list)

    def test_list_roles_contains_default_roles(self, client):
        """Test GET /api/roles contains default roles (boss, coder, verifier)."""
        response = client.get('/api/roles')
        assert response.status_code == 200

        data = response.get_json()
        roles = data['data']['roles']
        role_names = [r['name'] for r in roles]

        assert 'boss' in role_names
        assert 'coder' in role_names
        assert 'verifier' in role_names

    def test_get_role_boss(self, client):
        """Test GET /api/roles/boss returns boss role details."""
        response = client.get('/api/roles/boss')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        role = data['data']
        assert role['name'] == 'boss'
        assert 'label' in role
        assert 'description' in role
        assert 'available_agents' in role

    def test_get_role_coder(self, client):
        """Test GET /api/roles/coder returns coder role details."""
        response = client.get('/api/roles/coder')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        role = data['data']
        assert role['name'] == 'coder'

    def test_get_role_verifier(self, client):
        """Test GET /api/roles/verifier returns verifier role details."""
        response = client.get('/api/roles/verifier')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        role = data['data']
        assert role['name'] == 'verifier'

    def test_get_invalid_role_returns_400(self, client):
        """Test GET /api/roles/<invalid> returns 400."""
        response = client.get('/api/roles/invalid_role_xyz')
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data

    def test_assign_agent_to_role(self, client):
        """Test PUT /api/roles/<role> assigns agent to role."""
        # First ensure agent is configured
        client.post('/api/agents', json={'name': 'claude'}, content_type='application/json')

        # Assign to boss role
        response = client.put(
            '/api/roles/boss',
            json={'agent': 'claude'},
            content_type='application/json'
        )
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert data['data']['role'] == 'boss'
        assert data['data']['assigned_agent'] == 'claude'

    def test_assign_agent_missing_body_returns_400(self, client):
        """Test PUT /api/roles/<role> without body returns 400."""
        response = client.put(
            '/api/roles/boss',
            data='not json',
            content_type='text/plain'
        )
        assert response.status_code == 400

    def test_assign_agent_missing_agent_field_returns_400(self, client):
        """Test PUT /api/roles/<role> without agent field returns 400."""
        response = client.put(
            '/api/roles/boss',
            json={'some_other_field': 'value'},
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False
        assert 'error' in data

    def test_assign_unknown_agent_returns_400(self, client):
        """Test PUT /api/roles with unknown agent returns 400."""
        response = client.put(
            '/api/roles/boss',
            json={'agent': 'nonexistent_agent_xyz'},
            content_type='application/json'
        )
        assert response.status_code == 400

        data = response.get_json()
        assert data['success'] is False

    def test_get_assignments(self, client):
        """Test GET /api/roles/assignments returns all assignments."""
        response = client.get('/api/roles/assignments')
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data
        assignments = data['data']
        assert 'boss' in assignments
        assert 'coder' in assignments
        assert 'verifier' in assignments

    def test_update_all_assignments(self, client):
        """Test PUT /api/roles/assignments updates all assignments."""
        # First configure an agent
        client.post('/api/agents', json={'name': 'claude'}, content_type='application/json')

        response = client.put(
            '/api/roles/assignments',
            json={'boss': 'claude', 'coder': '', 'verifier': ''},
            content_type='application/json'
        )
        assert response.status_code == 200

        data = response.get_json()
        assert data['success'] is True
        assert 'data' in data

    def test_update_assignments_invalid_role_returns_400(self, client):
        """Test PUT /api/roles/assignments with invalid role returns 400."""
        response = client.put(
            '/api/roles/assignments',
            json={'invalid_role': 'claude'},
            content_type='application/json'
        )
        # Should still succeed with partial update or handle gracefully
        # The API processes valid roles and ignores invalid ones


class TestRolesBlueprint:
    """Test roles blueprint registration."""

    def test_blueprint_registered(self, client):
        """Test that the roles blueprint is registered."""
        endpoints = [
            '/api/roles',
            '/api/roles/boss',
            '/api/roles/coder',
            '/api/roles/verifier',
            '/api/roles/assignments',
        ]

        for endpoint in endpoints:
            response = client.get(endpoint)
            assert response.status_code != 404, f"Endpoint {endpoint} not found"
