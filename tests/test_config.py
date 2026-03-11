from unittest import TestCase

from coder.config import _migrate_cfg, _migrate_state
from coder.release import APP_VERSION, CONFIG_VERSION, STATE_VERSION


class ConfigMigrationTest(TestCase):
    def test_migrate_cfg_backfills_versions_defaults_and_roles(self) -> None:
        cfg, changed = _migrate_cfg(
            {
                'agents': {
                    'claude': {'cmd': 'claude'},
                    'openrouter': {'cmd': 'python3', 'providerBaseUrl': 'https://openrouter.ai/api/v1'},
                },
                'roles': {'boss': 'claude', 'coder': 'minimax', 'verifier': 'openrouter'},
                'fallbacks': {'coder': 'minimax'},
            }
        )

        self.assertTrue(changed)
        self.assertEqual(cfg['configVersion'], CONFIG_VERSION)
        self.assertEqual(cfg['appVersion'], APP_VERSION)
        self.assertEqual(cfg['agents']['claude']['model'], 'claude-opus-4-6')
        self.assertEqual(cfg['roles']['coder'], 'claude')
        self.assertEqual(cfg['roles']['verifier'], 'openrouter')
        self.assertEqual(cfg['fallbacks'], {})

    def test_migrate_state_backfills_versions(self) -> None:
        state, changed = _migrate_state({'status': 'idle'})

        self.assertTrue(changed)
        self.assertEqual(state['stateVersion'], STATE_VERSION)
        self.assertEqual(state['appVersion'], APP_VERSION)
