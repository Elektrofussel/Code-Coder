import unittest

from coder.wizard import _has_existing_setup, _preview_config_changes, _remove_agent_from_cfg, _validate_roles


class WizardHelpersTest(unittest.TestCase):
    def test_has_existing_setup_detects_agents(self) -> None:
        self.assertTrue(_has_existing_setup({'agents': {'claude': {}}}))

    def test_validate_roles_allows_zai_as_coder(self) -> None:
        agents = {'claude': {}, 'zai': {}, 'minimax': {}}
        roles = {'boss': 'claude', 'coder': 'zai', 'verifier': 'minimax'}
        self.assertIsNone(_validate_roles(roles, agents))

    def test_preview_config_changes_lists_roles_agents_and_secrets(self) -> None:
        before = {
            'workspace': '/old',
            'agents': {'claude': {'cmd': 'claude', 'model': 'claude-old'}},
            'roles': {'boss': 'claude', 'coder': 'claude', 'verifier': 'claude'},
            'fallbacks': {},
        }
        after = {
            'workspace': '/new',
            'agents': {
                'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6'},
                'zai': {'cmd': 'codex', 'model': 'glm-4.7'},
            },
            'roles': {'boss': 'claude', 'coder': 'zai', 'verifier': 'claude'},
            'fallbacks': {'coder': 'zai'},
        }
        rows = _preview_config_changes(before, after, {'workspace', 'roles', 'zai'}, ['ZAI_API_KEY'], ['MINIMAX_*'])
        self.assertIn(('Workspace', '/old -> /new'), rows)
        self.assertIn(('Agent zai', 'einrichten (cmd=codex, model=glm-4.7)'), rows)
        self.assertIn(('Rolle coder', 'claude -> zai'), rows)
        self.assertIn(('Coder Fallback', '- -> zai'), rows)
        self.assertIn(('Secret ZAI_API_KEY', 'neu setzen/aktualisieren'), rows)
        self.assertIn(('Secret MINIMAX_*', 'entfernen'), rows)

    def test_remove_agent_from_cfg_clears_role_and_fallback(self) -> None:
        cfg = {
            'agents': {'claude': {}, 'zai': {}, 'minimax': {}},
            'roles': {'boss': 'claude', 'coder': 'zai', 'verifier': 'minimax'},
            'fallbacks': {'coder': 'zai'},
        }
        updated = _remove_agent_from_cfg(cfg, 'zai')
        self.assertNotIn('zai', updated['agents'])
        self.assertEqual(updated['roles']['coder'], 'claude')
        self.assertEqual(updated['fallbacks'], {})


if __name__ == '__main__':
    unittest.main()
