from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from coder.orchestrator import (
    agent_from_name,
    bash_completion_script,
    build_parser,
    classify_provider_issue,
    collect_pending_items,
    export_config_bundle,
    doctor_exit_code,
    doctor_suggestions,
    import_config_bundle,
    normalize_review_result,
    provider_probe,
    run_verifier_with_retry,
    role_validation_error,
    extract_json,
    watchdog_snapshot,
    workspace_snapshot_text,
)
from coder.adapters import AgentSpec


class OrchestratorHelpersTest(TestCase):
    @patch('coder.orchestrator.os.geteuid', return_value=0)
    def test_agent_from_name_sets_root_claude_autonomy_defaults_for_boss(self, geteuid_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {
                    'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6'},
                },
            }
            agent = agent_from_name(cfg, 'claude', project_root=root, role_key='boss')
            boss_file_exists = (root / '.coder' / 'BOSS_ROLE.md').exists()

        self.assertEqual(agent.permission_mode, 'acceptEdits')
        self.assertEqual(agent.allowed_tools, 'Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS')
        self.assertEqual(agent.setting_sources, 'user')
        self.assertEqual(agent.yolo_flags, '')
        self.assertTrue(agent.append_system_prompt_file.endswith('BOSS_ROLE.md'))
        self.assertTrue(boss_file_exists)

    def test_bash_completion_script_lists_core_commands(self) -> None:
        script = bash_completion_script()
        self.assertIn('complete -F _coder_completion coder', script)
        self.assertIn('setup init run code uninstall update config', script)
        self.assertIn('completion)', script)

    def test_build_parser_help_explains_completion_and_setup(self) -> None:
        parser = build_parser()
        help_text = parser.format_help()
        self.assertIn('Rollenbasierter CLI-Orchestrator', help_text)
        self.assertIn('coder completion bash', help_text)
        self.assertIn('setup', help_text)

        args = parser.parse_args(['completion'])
        self.assertEqual(args.cmd, 'completion')
        self.assertEqual(args.shell, 'bash')

        boss_args = parser.parse_args(['boss', '--no-attach'])
        self.assertEqual(boss_args.cmd, 'boss')
        self.assertTrue(boss_args.no_attach)

        setup_help = parser._subparsers._group_actions[0].choices['setup'].format_help()
        self.assertIn('interaktiv ein', setup_help)
        self.assertIn('--wizard', setup_help)

    def test_role_validation_allows_zai_coder(self) -> None:
        roles = {'boss': 'claude', 'coder': 'zai', 'verifier': 'minimax'}
        agents = {'claude': {}, 'zai': {}, 'minimax': {}}
        self.assertIsNone(role_validation_error(roles, agents))

    def test_role_validation_rejects_invalid_verifier(self) -> None:
        roles = {'boss': 'claude', 'coder': 'codex', 'verifier': 'codex'}
        agents = {'claude': {}, 'codex': {}}
        self.assertEqual(role_validation_error(roles, agents), 'invalid role.verifier=codex')

    def test_extract_json_repairs_multiline_string_values(self) -> None:
        text = """Now I have a clear picture.

```json
{
  "loop": 1,
  "status": "dispatch",
  "coder_prompt": "line 1
line 2",
  "done_when": ["ok"]
}
```
"""
        parsed = extract_json(text)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed['status'], 'dispatch')
        self.assertEqual(parsed['coder_prompt'], 'line 1\nline 2')

    def test_extract_json_handles_prose_before_object(self) -> None:
        text = 'Reasoning first.\n\n{"loop":1,"status":"done","summary":"ok"}'
        parsed = extract_json(text)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed['status'], 'done')

    def test_classify_provider_issue_handles_plan_restriction(self) -> None:
        msg = 'Agent zai failed: http=429 Your current subscription plan does not yet include access to GLM-5'
        self.assertEqual(classify_provider_issue(msg), 'model not included in current plan')

    @patch('coder.orchestrator.run_agent', return_value='OK')
    def test_provider_probe_success(self, run_agent_mock) -> None:
        ok, detail = provider_probe(AgentSpec(name='zai', cmd='codex', model='glm-4.7'), Path('/tmp'))
        self.assertTrue(ok)
        self.assertEqual(detail, 'OK')
        run_agent_mock.assert_called_once()

    @patch('coder.orchestrator.run_agent', side_effect=RuntimeError('http=404 model not found'))
    def test_provider_probe_wraps_errors(self, run_agent_mock) -> None:
        ok, detail = provider_probe(AgentSpec(name='minimax', cmd='claude', model='MiniMax-M2.1'), Path('/tmp'))
        self.assertFalse(ok)
        self.assertIn('model or endpoint not found', detail)
        run_agent_mock.assert_called_once()

    def test_doctor_suggestions_for_zai_plan_issue(self) -> None:
        hints = doctor_suggestions(
            ['provider.zai model not included in current plan | http=429 ...'],
            {'lastProjectFile': '/tmp/Projekt.md'},
        )
        self.assertIn('z.ai-Modell wechseln: `coder config --wizard` und `glm-4.7` statt `glm-5` wählen.', hints)

    def test_doctor_suggestions_for_role_issue(self) -> None:
        hints = doctor_suggestions(['invalid role.coder=minimax'], {})
        self.assertIn('Rollen neu setzen: `coder config --wizard` und Boss/Coder/Verifier neu wählen.', hints)

    def test_doctor_exit_code_uses_warning_level(self) -> None:
        self.assertEqual(doctor_exit_code([], ['missing protocol']), 1)
        self.assertEqual(doctor_exit_code(['workspace missing'], []), 2)
        self.assertEqual(doctor_exit_code([], []), 0)

    def test_doctor_suggestions_for_watchdog_issue(self) -> None:
        hints = doctor_suggestions(['watchdog.coder stuck'], {})
        self.assertIn('Watchdog prüfen', hints[0])

    def test_normalize_review_result_overrides_done_when_verifier_needs_fix(self) -> None:
        normalized = normalize_review_result(
            {'status': 'done', 'decision': 'done'},
            {'status': 'needs_fix'},
            {'status': 'implemented'},
        )
        self.assertEqual(normalized['status'], 'continue')

    def test_collect_pending_items_clears_on_done(self) -> None:
        items = collect_pending_items(
            {'done_when': ['x']},
            {'status': 'needs_fix', 'must_fix': ['README ergänzen'], 'findings': ['Detail']},
            {'status': 'done', 'changes_required': ['ignored']},
        )
        self.assertEqual(items, [])

    @patch('coder.orchestrator.run_agent')
    def test_verifier_retry_uses_compact_second_prompt(self, run_agent_mock) -> None:
        run_agent_mock.side_effect = [RuntimeError('timeout'), '{"status":"accepted","summary":"ok"}']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'README.md').write_text('Hallo', encoding='utf-8')
            raw, parsed = run_verifier_with_retry(
                AgentSpec(name='minimax', cmd='claude', model='MiniMax-M2.1'),
                'PLAN',
                1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root,
                {'goal': 'goal', 'verifier_focus': ['focus'], 'done_when': ['done']},
                '{"status":"implemented"}',
                {'status': 'implemented'},
                ['open item'],
            )
        self.assertEqual(parsed['status'], 'accepted')
        self.assertIn('accepted', raw)
        self.assertEqual(run_agent_mock.call_count, 2)

    def test_watchdog_snapshot_marks_stale_actor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            (root / '.coder' / 'agent_watchdog.json').write_text(
                '{"actors":{"coder":{"status":"running","heartbeatAt":"2000-01-01T00:00:00","timeoutSec":5}}}',
                encoding='utf-8',
            )
            snap = watchdog_snapshot(root)

        self.assertEqual(snap['activeActors'], ['coder'])
        self.assertEqual(snap['stuckActors'], ['coder'])

    def test_workspace_snapshot_skips_binary_cache_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / 'coder' / '__pycache__'
            cache.mkdir(parents=True)
            (root / 'README.md').write_text('Hallo', encoding='utf-8')
            (cache / 'module.cpython-311.pyc').write_bytes(b'\x00\x01binary')

            snapshot = workspace_snapshot_text(root, limit=10, preview_bytes=40)

        self.assertIn('README.md', snapshot)
        self.assertNotIn('__pycache__', snapshot)
        self.assertNotIn('\x00', snapshot)

    @patch('coder.orchestrator.get_state', return_value={'status': 'idle'})
    @patch('coder.orchestrator.load_cfg', return_value={'roles': {'boss': 'claude'}})
    def test_export_config_bundle_can_include_secrets(self, load_cfg_mock, get_state_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'coder-export.json'
            secrets = root / 'secrets.env'
            secrets.write_text('TOKEN=abc\n', encoding='utf-8')
            with patch('coder.orchestrator.SECRETS_FILE', secrets):
                export_config_bundle(str(target), with_secrets=True)
            payload = target.read_text(encoding='utf-8')

        self.assertIn('"config"', payload)
        self.assertIn('"secretsEnv"', payload)
        self.assertIn('TOKEN=abc', payload)

    @patch('coder.orchestrator.set_state')
    @patch('coder.orchestrator.save_cfg')
    def test_import_config_bundle_can_restore_secrets(self, save_cfg_mock, set_state_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'coder-export.json'
            source.write_text(
                '{"config":{"workspace":"/tmp/demo"},"state":{"status":"idle"},"secretsEnv":"TOKEN=abc\\n"}',
                encoding='utf-8',
            )
            secrets = root / 'secrets.env'
            with patch('coder.orchestrator.SECRETS_FILE', secrets):
                _, imported = import_config_bundle(str(source), with_secrets=True)
                secrets_text = secrets.read_text(encoding='utf-8')

        save_cfg_mock.assert_called_once_with({'workspace': '/tmp/demo'})
        set_state_mock.assert_called_once_with({'status': 'idle'})
        self.assertTrue(imported)
        self.assertEqual(secrets_text, 'TOKEN=abc\n')


if __name__ == '__main__':
    import unittest

    unittest.main()
