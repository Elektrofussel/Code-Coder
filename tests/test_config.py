import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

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
        # Roles are user-controlled and preserved as-is (no auto-repair)
        self.assertEqual(cfg['roles']['coder'], 'minimax')
        self.assertEqual(cfg['roles']['verifier'], 'openrouter')
        # Dangling fallback (minimax not in agents) gets cleaned up
        self.assertEqual(cfg['fallbacks'], {})

    def test_migrate_state_backfills_versions(self) -> None:
        state, changed = _migrate_state({'status': 'idle'})

        self.assertTrue(changed)
        self.assertEqual(state['stateVersion'], STATE_VERSION)
        self.assertEqual(state['appVersion'], APP_VERSION)

    def test_migrate_cfg_repairs_identical_roles_and_root_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'home'
            home.mkdir()
            workspace = home / 'code-coder-workspace'
            with patch('coder.config.Path.home', return_value=home):
                cfg, changed = _migrate_cfg(
                    {
                        'agents': {
                            'claude': {'cmd': 'claude'},
                            'codex': {'cmd': 'codex'},
                            'minimax': {'cmd': 'claude'},
                        },
                        'roles': {'boss': 'claude', 'coder': 'claude', 'verifier': 'claude'},
                        'workspace': '/root',
                        'lastProjectRoot': '/root',
                    }
                )

        self.assertTrue(changed)
        # Roles are user-controlled: identical roles are preserved (no auto-spread)
        self.assertEqual(cfg['roles']['boss'], 'claude')
        self.assertEqual(cfg['roles']['coder'], 'claude')
        self.assertEqual(cfg['roles']['verifier'], 'claude')
        self.assertEqual(cfg['workspace'], str(workspace))
        self.assertEqual(cfg['lastProjectRoot'], str(workspace))
