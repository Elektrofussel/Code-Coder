import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from coder.wizard import (
    _fallback_choices,
    _install_bash_completion,
    _guarded_delete_path,
    _has_existing_setup,
    _preview_config_changes,
    _remove_agent_from_cfg,
    _test_zai_model,
    _validate_roles,
    ask,
    choose,
    run_wizard,
)


class WizardHelpersTest(unittest.TestCase):
    @patch('coder.wizard._completion_targets')
    @patch('coder.wizard._completion_hook_path')
    def test_install_bash_completion_writes_targets(self, hook_path_mock, targets_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'coder'
            bashrc = Path(tmp) / '.bashrc'
            targets_mock.return_value = [target]
            hook_path_mock.return_value = bashrc
            written = _install_bash_completion()
            self.assertEqual(written, [target])
            self.assertIn('complete -F _coder_completion coder', target.read_text(encoding='utf-8'))
            self.assertIn('coder managed coder-bash-completion', bashrc.read_text(encoding='utf-8'))

    def test_has_existing_setup_detects_agents(self) -> None:
        self.assertTrue(_has_existing_setup({'agents': {'claude': {}}}))

    def test_validate_roles_allows_zai_as_coder(self) -> None:
        agents = {'claude': {}, 'zai': {}, 'minimax': {}}
        roles = {'boss': 'claude', 'coder': 'zai', 'verifier': 'minimax'}
        self.assertIsNone(_validate_roles(roles, agents))

    def test_validate_roles_allows_experimental_provider_as_verifier(self) -> None:
        agents = {'claude': {}, 'codex': {}, 'openrouter': {}}
        roles = {'boss': 'claude', 'coder': 'codex', 'verifier': 'openrouter'}
        self.assertIsNone(_validate_roles(roles, agents))

    def test_fallback_choices_include_any_other_coder_capability(self) -> None:
        agents = {'claude': {}, 'codex': {}, 'zai': {}, 'openrouter': {}}
        self.assertEqual(_fallback_choices(agents, 'codex'), ['-', 'claude', 'zai', 'openrouter'])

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

    @patch('coder.wizard.shutil.rmtree')
    def test_guarded_delete_path_blocks_protected_workspace(self, rmtree_mock) -> None:
        repo_root = Path('/root/Code-Coder')
        deleted = _guarded_delete_path(Path('/root'), 'Workspace', repo_root)
        self.assertFalse(deleted)
        rmtree_mock.assert_not_called()

    @patch('coder.wizard.print_kv')
    @patch('coder.wizard.print_agent_table')
    @patch('coder.wizard.write_boss_role_brief', return_value=Path('/tmp/BOSS_ROLE.md'))
    @patch('coder.wizard.save_cfg')
    @patch('coder.wizard._install_bash_completion', return_value=[])
    @patch('coder.wizard._confirm_preview', return_value=True)
    @patch('coder.wizard.choose')
    @patch('coder.wizard.choose_many_with_arrows', return_value=['roles'])
    @patch('coder.wizard.ask_yes_no', return_value=True)
    @patch('coder.wizard.load_cfg')
    @patch('coder.wizard.print_header')
    def test_run_wizard_selective_edit_only_changes_roles(
        self,
        print_header_mock,
        load_cfg_mock,
        ask_yes_no_mock,
        choose_many_mock,
        choose_mock,
        confirm_mock,
        install_completion_mock,
        save_cfg_mock,
        write_brief_mock,
        print_agent_table_mock,
        print_kv_mock,
    ) -> None:
        cfg = {
            'workspace': '/work/demo',
            'agents': {
                'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6', 'oauthReady': True, 'available': True},
                'codex': {'cmd': 'codex', 'model': '', 'oauthReady': True, 'available': True},
                'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.1', 'oauthReady': True, 'available': True},
                'zai': {'cmd': 'codex', 'model': 'glm-4.7', 'oauthReady': True, 'available': True},
            },
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'fallbacks': {'coder': 'zai'},
        }
        load_cfg_mock.return_value = cfg
        choose_mock.side_effect = ['codex', 'zai', 'claude', '-']

        run_wizard(strict=True)

        save_cfg_mock.assert_called_once()
        saved_cfg = save_cfg_mock.call_args[0][0]
        self.assertEqual(saved_cfg['workspace'], '/work/demo')
        self.assertEqual(saved_cfg['roles'], {'boss': 'codex', 'coder': 'zai', 'verifier': 'claude'})
        self.assertEqual(saved_cfg['fallbacks'], {})
        self.assertEqual(saved_cfg['agents']['claude']['cmd'], 'claude')
        self.assertEqual(saved_cfg['agents']['codex']['cmd'], 'codex')
        self.assertEqual(saved_cfg['agents']['zai']['model'], 'glm-4.7')
        self.assertEqual(saved_cfg['agents']['minimax']['model'], 'MiniMax-M2.1')
        choose_many_mock.assert_called_once()
        confirm_mock.assert_called_once()

    @patch('coder.wizard._whiptail_capture', return_value='glm-4.7')
    @patch('coder.wizard.has_whiptail', return_value=True)
    def test_choose_uses_whiptail_capture(self, has_whiptail_mock, capture_mock) -> None:
        value = choose('Modell', ['glm-5', 'glm-4.7'], 'glm-5')
        self.assertEqual(value, 'glm-4.7')
        capture_mock.assert_called_once()

    @patch('coder.wizard._whiptail_capture', return_value='/opt/projects/demo')
    @patch('coder.wizard.has_whiptail', return_value=True)
    def test_ask_uses_whiptail_capture(self, has_whiptail_mock, capture_mock) -> None:
        value = ask('Workspace path', '/tmp/default')
        self.assertEqual(value, '/opt/projects/demo')
        capture_mock.assert_called_once()

    @patch('coder.wizard.subprocess.call', return_value=1)
    @patch('coder.wizard.has_whiptail', return_value=True)
    def test_ask_yes_no_respects_defaultno_in_whiptail(self, has_whiptail_mock, call_mock) -> None:
        from coder.wizard import ask_yes_no

        value = ask_yes_no('Boss Live-Session nach init öffnen?', False)

        self.assertFalse(value)
        args = call_mock.call_args[0][0]
        self.assertIn('--defaultno', args)

    @patch('coder.wizard.urllib.request.urlopen')
    def test_test_zai_model_accepts_reasoning_only_success_response(self, urlopen_mock) -> None:
        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return (
                    b'{"choices":[{"finish_reason":"length","index":0,"message":{"content":"",'
                    b'"reasoning_content":"thinking","role":"assistant"}}],"model":"glm-4.7"}'
                )

        urlopen_mock.return_value = FakeResponse()

        ok, status, detail = _test_zai_model('https://api.z.ai/api/coding/paas/v4', 'secret', 'glm-4.7')

        self.assertTrue(ok)
        self.assertEqual(status, 200)
        self.assertIn('reachability confirmed via reasoning-only response', detail)


if __name__ == '__main__':
    unittest.main()
