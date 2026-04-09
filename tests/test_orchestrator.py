from pathlib import Path
import tempfile
import json
from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

from coder.orchestrator import (
    COMMAND_OPTIONS,
    apply_structured_coder_changes,
    _extract_focus_paths,
    agent_from_name,
    append_boss_chat_history,
    append_protocol,
    bash_completion_script,
    boss_recovery_policy,
    boss_fallback_agent,
    boss_runtime_agent,
    run_boss_stage_with_policy,
    boss_stage_timeout,
    _api_coder_timeout,
    build_verifier_prompt,
    build_boss_dispatch_prompt,
    build_boss_review_prompt,
    build_api_coder_prompt,
    build_coder_execution_prompt,
    build_warmup_prompt,
    build_parser,
    classify_provider_issue,
    collect_pending_items,
    coder_recovery_policy,
    _agent_spec_fingerprint,
    _configured_project_root,
    ensure_warmup_profiles,
    export_config_bundle,
    doctor,
    doctor_exit_code,
    doctor_suggestions,
    import_config_bundle,
    load_warmup_profile,
    load_warmup_profiles,
    load_current_run,
    load_recovery_history,
    load_resume_points_state,
    load_pause_request_state,
    load_supervisor_state,
    normalize_review_result,
    protocol_path,
    protocol_paths,
    prepare_run_workspace,
    provider_probe,
    recommend_runtime_recovery,
    reconcile_runtime_state,
    resolve_runtime_recovery_action,
    write_error_log,
    read_error_log,
    clear_error_log,
    check_and_resolve_error_log,
    error_log_path,
    render_warmup_record,
    run_verifier_with_retry,
    role_validation_error,
    stop_active_run,
    supervisor_snapshot,
    extract_json,
    record_resume_checkpoint,
    record_recovery_event,
    request_pause_run,
    runtime_support_profile,
    verifier_fallback_name,
    verifier_recovery_policy,
    validate_stage_payload,
    normalize_stage_payload,
    watchdog_snapshot,
    workspace_snapshot_text,
    boss_chat,
    global_warmup_dir,
    workspace_warmup_dir,
)
from coder.adapters import AgentSpec


class OrchestratorHelpersTest(TestCase):
    def test_append_boss_chat_history_writes_prefixed_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            coder_dir = root / '.coder'
            coder_dir.mkdir()

            append_boss_chat_history(root, 'Boss', 'Hallo\nWelt')

            history = (coder_dir / 'boss_chat_history.md').read_text(encoding='utf-8')

        self.assertIn('Boss: Hallo', history)
        self.assertIn('Boss: Welt', history)

    @patch('coder.orchestrator._start_boss_chat_agent')
    @patch('coder.orchestrator._stop_boss_chat_agent')
    @patch('coder.orchestrator.load_cfg')
    def test_boss_chat_returns_when_existing_pid_is_alive(self, load_cfg_mock, stop_mock, start_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            coder_dir = root / '.coder'
            coder_dir.mkdir()
            (coder_dir / 'boss_chat.pid').write_text('12345', encoding='utf-8')
            load_cfg_mock.return_value = {'roles': {}}

            with patch('coder.orchestrator.os.kill') as kill_mock:
                boss_chat(root)

        kill_mock.assert_called_once_with(12345, 0)
        start_mock.assert_not_called()
        stop_mock.assert_not_called()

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

    def test_agent_from_name_honors_execution_mode_override_and_cc_metadata(self) -> None:
        cfg = {
            'roles': {'boss': 'codex', 'coder': 'codex', 'verifier': 'minimax'},
            'agents': {
                'codex': {
                    'cmd': 'python3',
                    'executionMode': 'api_json_agent',
                    'providerBaseUrl': 'https://api.openai.com/v1',
                    'providerEnvKey': 'OPENAI_API_KEY',
                    'ccProviderId': 'openai',
                    'ccSubscriptionId': 'sub-openai',
                    'ccCredentialRef': 'cred-openai',
                },
            },
        }

        agent = agent_from_name(cfg, 'codex', role_key='coder')

        self.assertEqual(agent.execution_mode, 'api_json_agent')
        self.assertEqual(agent.provider_base_url, 'https://api.openai.com/v1')
        self.assertEqual(agent.provider_env_key, 'OPENAI_API_KEY')
        self.assertEqual(agent.cc_provider_id, 'openai')
        self.assertEqual(agent.cc_subscription_id, 'sub-openai')
        self.assertEqual(agent.cc_credential_ref, 'cred-openai')

    def test_bash_completion_script_lists_core_commands(self) -> None:
        script = bash_completion_script()
        self.assertIn('complete -F _coder_completion coder', script)
        self.assertIn('setup init run code recover pause resume retry restart-loop uninstall update config', script)
        self.assertIn('control', script)
        self.assertIn('admin', script)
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

        control_args = parser.parse_args(['control', '--status'])
        self.assertEqual(control_args.cmd, 'control')
        self.assertTrue(control_args.status)

        admin_args = parser.parse_args(['admin', '--status'])
        self.assertEqual(admin_args.cmd, 'admin')
        self.assertTrue(admin_args.status)

        boss_args = parser.parse_args(['boss', '--no-attach'])
        self.assertEqual(boss_args.cmd, 'boss')
        self.assertTrue(boss_args.no_attach)

        setup_help = parser._subparsers._group_actions[0].choices['setup'].format_help()
        self.assertIn('interaktiv ein', setup_help)
        self.assertIn('--wizard', setup_help)
        run_help = parser._subparsers._group_actions[0].choices['run'].format_help()
        self.assertIn('--warmup', run_help)
        self.assertIn('--warmup-refresh', run_help)
        config_help = parser._subparsers._group_actions[0].choices['config'].format_help()
        self.assertIn('Control-Center-Secrets', config_help)
        self.assertIn('master.key', config_help)
        self.assertIn('resume', help_text)
        self.assertIn('restart-loop', help_text)
        self.assertIn('recover', help_text)

    def test_command_options_include_recover_dry_run(self) -> None:
        self.assertIn('--dry-run', COMMAND_OPTIONS['recover'])

    def test_run_and_code_subcommands_expose_identical_flags(self) -> None:
        parser = build_parser()
        choices = parser._subparsers._group_actions[0].choices
        run_parser = choices['run']
        code_parser = choices['code']

        def option_map(target):
            return {
                tuple(action.option_strings): action.dest
                for action in target._actions
                if action.option_strings
            }

        self.assertEqual(option_map(run_parser), option_map(code_parser))

    def test_role_validation_allows_zai_coder(self) -> None:
        roles = {'boss': 'claude', 'coder': 'zai', 'verifier': 'minimax'}
        agents = {'claude': {}, 'zai': {}, 'minimax': {}}
        self.assertIsNone(role_validation_error(roles, agents))

    def test_role_validation_respects_allowed_roles_override_and_can_reuse_one_agent(self) -> None:
        roles = {'boss': 'minimax', 'coder': 'zai', 'verifier': 'zai'}
        agents = {
            'minimax': {'allowedRoles': ['boss', 'coder', 'verifier']},
            'zai': {'allowedRoles': ['coder', 'verifier']},
        }
        self.assertIsNone(role_validation_error(roles, agents))

    def test_runtime_support_profile_marks_stable_path(self) -> None:
        cfg = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'fallbacks': {'coder': 'zai'},
        }
        support = runtime_support_profile(cfg)
        self.assertEqual(support['status'], 'stable')
        self.assertEqual(support['label'], 'Stable Path')

    @patch('coder.orchestrator_defs._default_workspace_dir', return_value='/tmp/code-coder-workspace')
    def test_configured_project_root_uses_workspace_default_instead_of_root(self, default_workspace_mock) -> None:
        project_root = _configured_project_root({}, state={})

        self.assertEqual(project_root, Path('/tmp/code-coder-workspace'))

    def test_role_validation_rejects_invalid_verifier(self) -> None:
        # With free role choice, codex is now valid as verifier
        # Test that completely unknown agent is rejected
        roles = {'boss': 'claude', 'coder': 'claude', 'verifier': 'unknown_agent'}
        agents = {'claude': {}}
        self.assertEqual(role_validation_error(roles, agents), 'invalid role.verifier=unknown_agent')

    def test_validate_stage_payload_rejects_empty_dispatch(self) -> None:
        payload = normalize_stage_payload('dispatch', {'status': 'dispatch', 'summary': 'x'}, loop=2)
        issues = validate_stage_payload('dispatch', payload)
        self.assertIn('goal missing', issues)
        self.assertIn('coder_prompt missing', issues)

    def test_validate_stage_payload_accepts_parallel_dispatch_without_top_level_coder_prompt(self) -> None:
        payload = normalize_stage_payload(
            'dispatch',
            {
                'status': 'dispatch',
                'summary': 'parallel work',
                'goal': 'build two independent modules',
                'coding_tasks': [
                    {
                        'id': 'task-1',
                        'goal': 'one',
                        'coder_prompt': 'do one',
                        'done_when': ['done'],
                    },
                    {
                        'id': 'task-2',
                        'goal': 'two',
                        'coder_prompt': 'do two',
                        'done_when': ['done'],
                    },
                ],
            },
            loop=2,
        )
        issues = validate_stage_payload('dispatch', payload)
        self.assertEqual(issues, [])

    def test_normalize_stage_payload_backfills_verifier_risk(self) -> None:
        payload = normalize_stage_payload('verifier', {'status': 'accepted', 'summary': 'ok'}, loop=1)
        self.assertEqual(payload['risk_level'], 'medium')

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

    def test_build_warmup_prompt_mentions_read_only_handshake(self) -> None:
        prompt = build_warmup_prompt({'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}, 'coder', 'codex', 1)
        self.assertIn('WARM-UP HANDSHAKE', prompt)
        self.assertIn('Fuehre KEINE Shell-Kommandos aus', prompt)
        self.assertIn('"role": "coder"', prompt)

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

    @patch('coder.orchestrator.run_agent')
    def test_provider_probe_minimax_prefers_direct_credential_validation_when_key_present(self, run_agent_mock) -> None:
        from coder.control_center.credentials import CredentialStatus

        with patch('coder.adapters.build_env', return_value={'MINIMAX_API_KEY': 'mm-secret'}):
            with patch('coder.control_center.credentials.validate_credential_for_provider') as validate_mock:
                validate_mock.return_value = {'status': CredentialStatus.INVALID, 'error': 'Invalid API key'}
                ok, detail = provider_probe(AgentSpec(name='minimax', cmd='claude', model='MiniMax-M2.7'), Path('/tmp'))

        self.assertFalse(ok)
        self.assertIn('authentication failed', detail)
        validate_mock.assert_called_once_with('minimax', 'mm-secret', model='MiniMax-M2.7')
        run_agent_mock.assert_not_called()

    @patch('coder.orchestrator.run_agent')
    def test_provider_probe_zai_prefers_direct_model_validation_when_key_present(self, run_agent_mock) -> None:
        from coder.control_center.credentials import CredentialStatus

        with patch('coder.adapters.build_env', return_value={'ZAI_API_KEY': 'zai-secret'}):
            with patch('coder.control_center.credentials.validate_zai_model_access') as validate_mock:
                validate_mock.return_value = {
                    'status': CredentialStatus.VALID,
                    'error': 'Your current subscription plan does not yet include access to GLM-5',
                    'model_supported': False,
                }
                ok, detail = provider_probe(AgentSpec(name='zai', cmd='codex', model='glm-5'), Path('/tmp'))

        self.assertFalse(ok)
        self.assertIn('model not included in current plan', detail)
        validate_mock.assert_called_once_with('zai-secret', 'glm-5')
        run_agent_mock.assert_not_called()

    def test_doctor_suggestions_for_zai_plan_issue(self) -> None:
        hints = doctor_suggestions(
            ['provider.zai model not included in current plan | http=429 ...'],
            {'lastProjectFile': '/tmp/Projekt.md'},
        )
        self.assertIn('z.ai-Modell wechseln: `coder config --wizard` und `glm-4.7` statt `glm-5` wählen.', hints)

    def test_doctor_suggestions_for_openai_provider_issue(self) -> None:
        hints = doctor_suggestions(
            ['provider.openai missing api key | Agent codex failed: missing OPENAI_API_KEY'],
            {},
        )
        self.assertTrue(any('OpenAI' in h for h in hints))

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

    def test_boss_recovery_policy_retries_then_blocks(self) -> None:
        first = boss_recovery_policy('dispatch', 'timed out after 60 seconds', 1, 2)
        second = boss_recovery_policy('dispatch', 'timed out after 60 seconds', 2, 2)

        self.assertEqual(first['action'], 'retry')
        self.assertEqual(second['action'], 'block')

    def test_coder_recovery_policy_prefers_fallback_then_partial(self) -> None:
        fallback = coder_recovery_policy('codex', 'kein parsebares JSON', 1, 2, None)
        partial = coder_recovery_policy('zai', 'status=partial_success', 1, 1, {'status': 'partial_success'})

        self.assertEqual(fallback['action'], 'fallback')
        self.assertEqual(partial['action'], 'accept_partial')

    def test_verifier_recovery_policy_uses_retry_compact_then_block(self) -> None:
        retry = verifier_recovery_policy('timed out after 45 seconds', 1, 2)
        block = verifier_recovery_policy('timed out after 45 seconds', 2, 2)

        self.assertEqual(retry['action'], 'retry_compact')
        self.assertEqual(block['action'], 'block')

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
            (root / 'README.md').write_text('Hallo ' * 200, encoding='utf-8')
            (root / 'src').mkdir()
            (root / 'src' / 'app.py').write_text('print("ok")\n' * 80, encoding='utf-8')
            raw, parsed = run_verifier_with_retry(
                AgentSpec(name='minimax', cmd='claude', model='MiniMax-M2.1'),
                'PLAN\n' + ('Schritt\n' * 300),
                1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root,
                {'goal': 'goal', 'verifier_focus': ['focus'], 'done_when': ['done']},
                '{"status":"implemented"}',
                {'status': 'implemented', 'changes': ['created src/app.py']},
                ['open item'] * 12,
            )
        self.assertEqual(parsed['status'], 'accepted')
        self.assertIn('accepted', raw)
        self.assertEqual(run_agent_mock.call_count, 2)
        first_prompt = run_agent_mock.call_args_list[0].args[1]
        second_prompt = run_agent_mock.call_args_list[1].args[1]
        self.assertIn('FOKUS-DATEIEN', first_prompt)
        self.assertIn('src/app.py', first_prompt)
        self.assertLess(len(second_prompt), len(first_prompt))

    @patch('coder.orchestrator.run_agent', side_effect=RuntimeError('timed out after 75 seconds'))
    def test_verifier_retry_returns_blocked_json_when_all_attempts_fail(self, run_agent_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'README.md').write_text('Hallo', encoding='utf-8')
            raw, parsed = run_verifier_with_retry(
                AgentSpec(name='minimax', cmd='claude', model='MiniMax-M2.1'),
                'PLAN',
                2,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root,
                {'goal': 'goal', 'verifier_focus': ['focus'], 'done_when': ['done']},
                '{"status":"implemented"}',
                {'status': 'implemented'},
                ['open item'],
            )
        self.assertEqual(run_agent_mock.call_count, 2)
        self.assertEqual(parsed['status'], 'blocked')
        self.assertIn('Verifier konnte keinen verlässlichen Review liefern', parsed['summary'])
        self.assertIn('"status": "blocked"', raw)

    @patch('coder.orchestrator.run_agent')
    def test_verifier_retry_uses_warmup_timeout_hint(self, run_agent_mock) -> None:
        run_agent_mock.side_effect = [RuntimeError('timeout'), '{"status":"accepted","summary":"ok"}']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'src').mkdir()
            (root / 'src' / 'app.py').write_text('print("ok")\n', encoding='utf-8')
            raw, parsed = run_verifier_with_retry(
                AgentSpec(name='minimax', cmd='claude', model='MiniMax-M2.5'),
                'PLAN',
                1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root,
                {'goal': 'goal', 'verifier_focus': ['focus'], 'done_when': ['done']},
                '{"status":"implemented"}',
                {'status': 'implemented', 'changes': ['created src/app.py']},
                ['open item'],
                warmup_profiles={'verifier': {'handshake': {'suggested_timeout_sec': 120}}},
            )
        self.assertEqual(parsed['status'], 'accepted')
        self.assertIn('accepted', raw)
        self.assertEqual(run_agent_mock.call_args_list[0].kwargs['timeout'], 180)
        self.assertEqual(run_agent_mock.call_args_list[1].kwargs['timeout'], 135)

    @patch('coder.orchestrator.run_agent')
    def test_verifier_retry_uses_single_compact_prompt_for_append_only_protocol_loop(self, run_agent_mock) -> None:
        run_agent_mock.return_value = '{"status":"accepted","risk_level":"low","must_fix":[],"findings":[],"summary":"ok"}'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'Projekt-Plan.md'
            target.write_text('# Projekt-Plan\n' + ('Historie\n' * 400), encoding='utf-8')
            raw, parsed = run_verifier_with_retry(
                AgentSpec(name='minimax', cmd='claude', model='MiniMax-M2.5'),
                'PLAN\n1. Analyse',
                1,
                {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
                root,
                {'goal': 'goal', 'verifier_focus': ['focus'], 'done_when': ['done']},
                '{"status":"implemented"}',
                {
                    'status': 'implemented',
                    'changes': ['appended Projekt-Plan.md'],
                    'file_appends': [{'path': 'Projekt-Plan.md', 'content': '\n## Loop 1\nKonkrete Analyse\n'}],
                },
                [],
                warmup_profiles={'verifier': {'handshake': {'suggested_timeout_sec': 120}}},
            )

        self.assertEqual(parsed['status'], 'accepted')
        self.assertIn('accepted', raw)
        self.assertEqual(run_agent_mock.call_count, 1)
        prompt = run_agent_mock.call_args_list[0].args[1]
        self.assertIn('Konkrete Analyse', prompt)
        self.assertNotIn('### Projekt-Plan.md ...(Dateiende, Anfang gekuerzt)...', prompt)
        self.assertLess(len(prompt), 4200)
        self.assertEqual(run_agent_mock.call_args_list[0].kwargs['timeout'], 120)

    def test_build_verifier_prompt_prefers_focus_file_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'README.md').write_text('overview', encoding='utf-8')
            (root / 'src').mkdir()
            (root / 'src' / 'app.py').write_text('print("focused")\n', encoding='utf-8')

            prompt = build_verifier_prompt(
                'PLAN\n1. focused',
                2,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root,
                {'goal': 'goal', 'verifier_focus': ['focus'], 'done_when': ['done']},
                '{"status":"implemented"}',
                {'status': 'implemented', 'changes': ['created src/app.py']},
                [],
                compact=False,
                warmup_profiles={},
            )

        self.assertIn('DATEI-KONTEXT', prompt)
        self.assertIn('### src/app.py', prompt)
        self.assertIn('exists=yes', prompt)
        self.assertNotIn('README.md | overview', prompt)
        self.assertIn('print("focused")', prompt)

    def test_build_verifier_prompt_uses_tail_for_append_only_focus_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = '\n'.join(f'## [2026-03-11T00:{i:02d}:00] system | old-{i}' for i in range(120))
            target = '\n## [2026-03-11T23:59:59] coder | Loop-1 Fix: Codebase Analysis\nletzter abschnitt\n'
            (root / 'Projekt-Plan.md').write_text(old + target, encoding='utf-8')

            prompt = build_verifier_prompt(
                'PLAN\n1. focused',
                1,
                {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
                root,
                {'goal': 'goal', 'verifier_focus': ['focus'], 'done_when': ['done']},
                '{"status":"implemented"}',
                {
                    'status': 'implemented',
                    'changes': ['Projekt-Plan.md: header fix'],
                    'file_patches': [{'path': 'Projekt-Plan.md', 'search': 'old', 'replace': 'new'}],
                },
                [],
                compact=False,
                warmup_profiles={},
            )

        self.assertIn('### Projekt-Plan.md', prompt)
        self.assertIn('...(Dateiende, Anfang gekuerzt)...', prompt)
        self.assertIn('Projekt-Plan.md', prompt)
        self.assertIn('HINWEIS ZUR GEPLANTEN AENDERUNG', prompt)

    def test_build_verifier_prompt_trims_verifier_warmup_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'src').mkdir()
            (root / 'src' / 'app.py').write_text('print("ok")\n', encoding='utf-8')
            long_items = [f'punkt-{i:03d}' for i in range(200)]
            prompt = build_verifier_prompt(
                'PLAN',
                1,
                {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
                root,
                {'goal': 'goal', 'verifier_focus': ['focus'], 'done_when': ['done']},
                '{"status":"implemented"}',
                {'status': 'implemented', 'changes': ['created src/app.py']},
                [],
                compact=False,
                warmup_profiles={
                    'verifier': {
                        'handshake': {
                            'role': 'verifier',
                            'required_context': long_items,
                            'preferred_prompt_style': long_items,
                            'required_artifacts': long_items,
                            'output_contract': {'format': 'json', 'required_fields': long_items},
                            'flags_or_runtime': long_items,
                            'limitations': long_items,
                            'anti_patterns': long_items,
                        }
                    }
                },
            )

        self.assertIn('DEIN WARM-UP-PROFIL', prompt)
        self.assertNotIn('punkt-199', prompt)
        self.assertLess(len(prompt), 9000)

    def test_self_extension_prompts_include_reference_repo_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / 'workspace'
            workspace.mkdir()
            (workspace / '.coder').mkdir()
            (workspace / '.coder' / 'REQUIREMENTS.md').write_text(
                'Dieses Projekt erweitert das bestehende Code-Coder Repository.',
                encoding='utf-8',
            )
            repo = Path(tmp) / 'repo'
            (repo / 'coder').mkdir(parents=True)
            (repo / 'tests').mkdir(parents=True)
            (repo / 'README.md').write_text('# Code-Coder\n', encoding='utf-8')
            (repo / 'VERSION').write_text('1.0.0\n', encoding='utf-8')
            (repo / 'coder' / 'orchestrator.py').write_text('def main():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'adapters.py').write_text('class X:\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'tui.py').write_text('def tui():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'config.py').write_text('CFG={}\n', encoding='utf-8')
            (repo / 'tests' / 'test_orchestrator.py').write_text('def test_x():\n    pass\n', encoding='utf-8')
            (repo / 'tests' / 'test_adapters.py').write_text('def test_y():\n    pass\n', encoding='utf-8')

            with patch('coder.orchestrator._install_root', return_value=repo):
                dispatch_prompt = build_boss_dispatch_prompt(
                    'PLAN\n1. Analyse',
                    1,
                    {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
                    workspace,
                    'protocol',
                    [],
                    warmup_profiles={},
                )
                coder_prompt = build_coder_execution_prompt(
                    'PLAN\n1. Analyse',
                    1,
                    {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
                    workspace,
                    {'summary': 'sum', 'goal': 'goal', 'coder_prompt': 'do it', 'verifier_focus': ['f'], 'done_when': ['ok']},
                    [],
                    warmup_profiles={},
                )
                verifier_prompt = build_verifier_prompt(
                    'PLAN\n1. Analyse',
                    1,
                    {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
                    workspace,
                    {'goal': 'goal', 'verifier_focus': ['focus'], 'done_when': ['done']},
                    '{"status":"implemented"}',
                    {'status': 'implemented', 'changes': ['created docs/out.md']},
                    [],
                    compact=False,
                    warmup_profiles={},
                )
                review_prompt = build_boss_review_prompt(
                    'PLAN\n1. Analyse',
                    1,
                    {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
                    workspace,
                    '{"status":"dispatch"}',
                    '{"status":"implemented"}',
                    '{"status":"accepted"}',
                    '## [2026-03-12T00:00:00] boss | loop-1-review',
                    [],
                )

        for prompt in (dispatch_prompt, coder_prompt, verifier_prompt, review_prompt):
            self.assertIn('REFERENZ-REPO FUER PRODUKTARBEIT', prompt)
            self.assertIn(str(repo), prompt)
            self.assertIn('Orchestrierungs-/Laufzeit-Artefakte', prompt)
            self.assertIn('coder/orchestrator.py', prompt)

    def test_claude_boss_prompts_use_compact_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            protocol = 'x' * 20000
            dispatch_prompt = build_boss_dispatch_prompt(
                'PLAN\n' + ('A' * 8000),
                1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root,
                protocol,
                [],
                warmup_profiles={},
            )
            review_prompt = build_boss_review_prompt(
                'PLAN\n' + ('B' * 8000),
                1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root,
                'dispatch ' + ('D' * 12000),
                'coder ' + ('C' * 12000),
                'verifier ' + ('V' * 12000),
                protocol,
                [],
            )

        self.assertLess(len(dispatch_prompt), 8000)
        self.assertLess(len(review_prompt), 10000)

    def test_build_api_coder_prompt_is_shorter_than_full_prompt_for_self_extension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / 'workspace'
            workspace.mkdir()
            (workspace / '.coder').mkdir()
            (workspace / '.coder' / 'REQUIREMENTS.md').write_text(
                'Dieses Projekt erweitert das bestehende Code-Coder Repository.',
                encoding='utf-8',
            )
            repo = Path(tmp) / 'repo'
            (repo / 'coder').mkdir(parents=True)
            (repo / 'tests').mkdir(parents=True)
            (repo / 'README.md').write_text('# Code-Coder\n', encoding='utf-8')
            (repo / 'VERSION').write_text('1.0.0\n', encoding='utf-8')
            (repo / 'coder' / 'orchestrator.py').write_text('def main():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'adapters.py').write_text('class X:\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'tui.py').write_text('def tui():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'config.py').write_text('CFG={}\n', encoding='utf-8')
            (repo / 'tests' / 'test_orchestrator.py').write_text('def test_x():\n    pass\n', encoding='utf-8')
            (repo / 'tests' / 'test_adapters.py').write_text('def test_y():\n    pass\n', encoding='utf-8')
            dispatch = {
                'summary': 'Planpunkt 2 ist offen.',
                'goal': 'Eine repo-belegte Integrationsanalyse erstellen.',
                'coder_prompt': 'Arbeite nur an docs/repo-integrationsanalyse.md und Projekt-Plan.md. '
                                + ('Konkrete Pfade nennen. ' * 120),
                'verifier_focus': ['focus-a', 'focus-b', 'focus-c', 'focus-d', 'focus-e', 'focus-f'],
                'done_when': ['done-a', 'done-b', 'done-c', 'done-d', 'done-e', 'done-f'],
            }
            roles = {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'}
            with patch('coder.orchestrator._install_root', return_value=repo):
                full_prompt = build_coder_execution_prompt(
                    'PLAN\n1. Analyse',
                    1,
                    roles,
                    workspace,
                    dispatch,
                    ['item-a', 'item-b'],
                    warmup_profiles={},
                )
                api_prompt = build_api_coder_prompt(
                    1,
                    roles,
                    workspace,
                    dispatch,
                    ['item-a', 'item-b'],
                    warmup_profiles={},
                )

        self.assertIn('REFERENZ-REPO FUER PRODUKTARBEIT', api_prompt)
        self.assertIn(str(repo), api_prompt)
        self.assertIn('REFERENZ-REPO-ANALYSEREGEL', api_prompt)
        self.assertLess(len(api_prompt), len(full_prompt))
        self.assertLess(len(api_prompt), 7000)
        self.assertIn('Kein Markdown, keine Code-Fences', api_prompt)

    def test_build_api_coder_prompt_includes_target_file_context_for_unique_patches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / 'workspace'
            workspace.mkdir()
            (workspace / '.coder').mkdir()
            (workspace / '.coder' / 'REQUIREMENTS.md').write_text(
                'Dieses Projekt erweitert das bestehende Code-Coder Repository.',
                encoding='utf-8',
            )
            target = workspace / 'Projekt-Plan.md'
            target.write_text(
                '# Projekt-Plan\n\n### Loop 1\nFehlende Config- und Testkomponenten\n',
                encoding='utf-8',
            )
            repo = Path(tmp) / 'repo'
            (repo / 'coder').mkdir(parents=True)
            (repo / 'tests').mkdir(parents=True)
            (repo / 'README.md').write_text('# Code-Coder\n', encoding='utf-8')
            (repo / 'VERSION').write_text('1.0.0\n', encoding='utf-8')
            (repo / 'coder' / 'orchestrator.py').write_text('def main():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'adapters.py').write_text('class X:\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'tui.py').write_text('def tui():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'config.py').write_text('CFG={}\n', encoding='utf-8')
            (repo / 'tests' / 'test_orchestrator.py').write_text('def test_x():\n    pass\n', encoding='utf-8')
            (repo / 'tests' / 'test_adapters.py').write_text('def test_y():\n    pass\n', encoding='utf-8')
            dispatch = {
                'goal': 'Projekt-Plan bereinigen',
                'coder_prompt': 'Bearbeite ausschliesslich Projekt-Plan.md und korrigiere die fehlerhafte Formulierung.',
                'verifier_focus': ['Projekt-Plan.md enthaelt die Formulierung nicht mehr'],
                'done_when': ['Nur Projekt-Plan.md wurde geaendert'],
            }
            roles = {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'}
            with patch('coder.orchestrator._install_root', return_value=repo):
                prompt = build_api_coder_prompt(
                    1,
                    roles,
                    workspace,
                    dispatch,
                    [],
                    warmup_profiles={},
                )

        self.assertIn('Wenn ein Suchtext mehrfach vorkommt', prompt)
        self.assertIn('setze status=partial', prompt)
        self.assertIn('ZIELDATEIEN', prompt)
        self.assertIn('Projekt-Plan.md', prompt)
        self.assertIn('DATEI-KONTEXT', prompt)
        self.assertIn('file_appends', prompt)
        self.assertIn('fast immer besser geeignet', prompt)
        self.assertIn('historische Protokollbloecke nicht umschreiben', prompt)

    def test_boss_dispatch_prompt_is_compact_for_codex_self_extension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / 'workspace'
            workspace.mkdir()
            (workspace / '.coder').mkdir()
            (workspace / '.coder' / 'REQUIREMENTS.md').write_text(
                'Dieses Projekt erweitert das bestehende Code-Coder Repository.',
                encoding='utf-8',
            )
            (workspace / 'Projekt-Plan.md').write_text('## [2026-03-12T00:00:00] boss | note\n' + ('Eintrag\n' * 200), encoding='utf-8')
            repo = Path(tmp) / 'repo'
            (repo / 'coder').mkdir(parents=True)
            (repo / 'tests').mkdir(parents=True)
            (repo / 'README.md').write_text('# Code-Coder\n', encoding='utf-8')
            (repo / 'VERSION').write_text('1.0.0\n', encoding='utf-8')
            (repo / 'coder' / 'orchestrator.py').write_text('def main():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'adapters.py').write_text('class X:\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'tui.py').write_text('def tui():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'config.py').write_text('CFG={}\n', encoding='utf-8')
            (repo / 'tests' / 'test_orchestrator.py').write_text('def test_x():\n    pass\n', encoding='utf-8')
            (repo / 'tests' / 'test_adapters.py').write_text('def test_y():\n    pass\n', encoding='utf-8')
            plan = '## PLAN (Boss JSON)\n' + '\n'.join(f'{i}. Schritt {i}' for i in range(1, 15))
            protocol = '## [2026-03-12T00:00:00] system | loop-0\n' + ('Protokollzeile\n' * 400)
            with patch('coder.orchestrator._install_root', return_value=repo):
                prompt = build_boss_dispatch_prompt(
                    plan,
                    1,
                    {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
                    workspace,
                    protocol,
                    [],
                    warmup_profiles=None,
                )

        self.assertIn('Halte deinen Output und das Arbeitspaket bewusst kompakt.', prompt)
        self.assertIn('API-CODER-HINWEIS', prompt)
        self.assertIn('APPEND-ONLY-PROTOKOLLHINWEIS', prompt)
        self.assertLess(len(prompt), 4600)

    def test_boss_stage_timeout_uses_shorter_boss_defaults(self) -> None:
        self.assertEqual(boss_stage_timeout('codex', 'dispatch'), 240)
        self.assertEqual(boss_stage_timeout('codex', 'review'), 240)
        self.assertEqual(boss_stage_timeout('claude', 'dispatch'), 150)

    def test_boss_runtime_agent_strips_claude_tools_for_dispatch(self) -> None:
        cfg = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'agents': {
                'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6'},
            },
        }
        boss = agent_from_name(cfg, 'claude', role_key='boss')
        self.assertTrue(boss.allowed_tools)
        runtime = boss_runtime_agent(boss, 'dispatch')
        self.assertEqual(runtime.allowed_tools, '')
        self.assertEqual(runtime.permission_mode, '')

    def test_boss_fallback_agent_none_without_explicit_fallback(self) -> None:
        """No implicit boss fallback — if boss fails, run must terminate."""
        cfg = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'agents': {
                'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6'},
                'codex': {'cmd': 'codex'},
            },
        }
        fallback = boss_fallback_agent(cfg, Path('/tmp/demo'))
        self.assertIsNone(fallback)

    def test_boss_fallback_agent_returns_explicit_fallback(self) -> None:
        cfg = {
            'roles': {'boss': 'claude', 'coder': 'minimax', 'verifier': 'minimax'},
            'fallbacks': {'boss': 'codex'},
            'agents': {
                'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6'},
                'codex': {'cmd': 'codex'},
                'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.7'},
            },
        }
        fallback = boss_fallback_agent(cfg, Path('/tmp/demo'))
        self.assertIsNotNone(fallback)
        self.assertEqual(fallback.name, 'codex')

    @patch('coder.orchestrator.time.sleep', return_value=None)
    @patch('coder.orchestrator.run_agent')
    def test_run_boss_stage_with_policy_falls_back_to_codex_on_claude_limit(
        self,
        run_agent_mock,
        sleep_mock,
    ) -> None:
        run_agent_mock.side_effect = [
            RuntimeError("Agent claude failed: rc=1 You've hit your limit · resets 9pm (Europe/Berlin)"),
            '{"loop": 1, "status": "dispatch", "summary": "ok", "goal": "g", "coder_prompt": "do", "verifier_focus": [], "done_when": ["x"], "notes": ""}',
        ]
        boss = AgentSpec(name='claude', cmd='claude')
        fallback = AgentSpec(name='codex', cmd='codex')
        with tempfile.TemporaryDirectory() as tmp:
            project_root = Path(tmp)
            (project_root / '.coder').mkdir()
            raw, parsed = run_boss_stage_with_policy(
                boss,
                project_root,
                'claude',
                'dispatch',
                1,
                'prompt',
                [5, 5],
                boss_fallback=fallback,
            )

        self.assertEqual(parsed['status'], 'dispatch')
        self.assertEqual(run_agent_mock.call_args_list[1].args[0].name, 'codex')
        self.assertIn('"status": "dispatch"', raw)

    def test_api_coder_timeout_scales_with_prompt_length(self) -> None:
        self.assertEqual(_api_coder_timeout(180, 'x' * 1000), 180)
        self.assertEqual(_api_coder_timeout(180, 'x' * 3800), 240)
        self.assertEqual(_api_coder_timeout(180, 'x' * 5000), 270)
        self.assertEqual(
            _api_coder_timeout(
                180,
                'Arbeite im Produkt-Repo /opt/code-coder und implementiere ein Resolver-Modul unter src/benchmark/config/ plus Tests unter tests/benchmark/.',
            ),
            360,
        )

    def test_build_compact_verifier_prompt_stays_small_for_structured_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / 'workspace'
            workspace.mkdir()
            (workspace / '.coder').mkdir()
            (workspace / '.coder' / 'REQUIREMENTS.md').write_text(
                'Dieses Projekt erweitert das bestehende Code-Coder Repository.',
                encoding='utf-8',
            )
            (workspace / 'docs').mkdir()
            (workspace / 'docs' / 'repo-integrationsanalyse.md').write_text(
                '# Platzhalter\n' + ('Analyse\n' * 200),
                encoding='utf-8',
            )
            (workspace / 'Projekt-Plan.md').write_text(
                '# Projekt-Plan\n' + ('Eintrag\n' * 300),
                encoding='utf-8',
            )
            repo = Path(tmp) / 'repo'
            (repo / 'coder').mkdir(parents=True)
            (repo / 'tests').mkdir(parents=True)
            (repo / 'README.md').write_text('# Code-Coder\n', encoding='utf-8')
            (repo / 'VERSION').write_text('1.0.0\n', encoding='utf-8')
            (repo / 'coder' / 'orchestrator.py').write_text('def main():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'adapters.py').write_text('class X:\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'tui.py').write_text('def tui():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'config.py').write_text('CFG={}\n', encoding='utf-8')
            (repo / 'tests' / 'test_orchestrator.py').write_text('def test_x():\n    pass\n', encoding='utf-8')
            (repo / 'tests' / 'test_adapters.py').write_text('def test_y():\n    pass\n', encoding='utf-8')
            dispatch = {
                'goal': 'Repo-Integrationsanalyse ersetzen.',
                'verifier_focus': ['focus-a', 'focus-b', 'focus-c', 'focus-d', 'focus-e', 'focus-f'],
                'done_when': ['done-a', 'done-b', 'done-c', 'done-d', 'done-e', 'done-f'],
            }
            roles = {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'}
            coder_json = {
                'loop': 1,
                'status': 'implemented',
                'changes': ['modified docs/repo-integrationsanalyse.md', 'modified Projekt-Plan.md'],
                'summary': 'Analyse ersetzt',
                'file_writes': [
                    {'path': 'docs/repo-integrationsanalyse.md', 'content': '# Neu\n' + ('Analyse\n' * 300)},
                    {'path': 'Projekt-Plan.md', 'content': '# Projekt-Plan\n' + ('Loop\n' * 200)},
                ],
            }
            with patch('coder.orchestrator._install_root', return_value=repo):
                full_prompt = build_verifier_prompt(
                    'PLAN\n1. Analyse\n2. Umsetzung',
                    1,
                    roles,
                    workspace,
                    dispatch,
                    json.dumps(coder_json, ensure_ascii=False),
                    coder_json,
                    [],
                    compact=False,
                    warmup_profiles=None,
                )
                compact_prompt = build_verifier_prompt(
                    'PLAN\n1. Analyse\n2. Umsetzung',
                    1,
                    roles,
                    workspace,
                    dispatch,
                    json.dumps(coder_json, ensure_ascii=False),
                    coder_json,
                    [],
                    compact=True,
                    warmup_profiles=None,
                )

        self.assertLess(len(compact_prompt), len(full_prompt))
        self.assertLess(len(compact_prompt), 5200)
        self.assertIn('FOKUS-DATEIEN', compact_prompt)
        self.assertIn('DATEI-KONTEXT', compact_prompt)
        self.assertIn('APPEND-ONLY-PROTOKOLLREGEL', compact_prompt)

    def test_boss_review_prompt_mentions_append_only_protocol_history(self) -> None:
        prompt = build_boss_review_prompt(
            'PLAN\n1. Analyse',
            1,
            {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
            Path('/tmp/project'),
            '{"status":"dispatch"}',
            '{"status":"implemented"}',
            '{"status":"accepted"}',
            '## [2026-03-12T00:00:00] boss | loop-1-review',
            ['Projekt-Plan.md nur append-only erweitern'],
        )
        self.assertIn('APPEND-ONLY-PROTOKOLLREGEL', prompt)
        self.assertIn('Widersprueche werden durch neue klarstellende Eintraege aufgeloest', prompt)

    def test_apply_structured_coder_changes_writes_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = {
                'status': 'implemented',
                'changes': ['planned src/app.py'],
                'mkdirs': ['src'],
                'file_writes': [{'path': 'src/app.py', 'content': 'print("ok")\n'}],
                'file_deletes': [],
            }

            applied = apply_structured_coder_changes(root, payload)
            self.assertTrue((root / 'src' / 'app.py').exists())
            self.assertEqual((root / 'src' / 'app.py').read_text(encoding='utf-8'), 'print("ok")\n')

        self.assertIn('created src/', applied)
        self.assertIn('created src/app.py', applied)
        self.assertIn('created src/app.py', payload['changes'])

    def test_apply_structured_coder_changes_applies_compact_patches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'src'
            src.mkdir()
            target = src / 'app.py'
            target.write_text('VALUE = 1\nprint(VALUE)\n', encoding='utf-8')
            payload = {
                'status': 'implemented',
                'changes': [],
                'file_patches': [{'path': 'src/app.py', 'search': 'VALUE = 1', 'replace': 'VALUE = 2'}],
            }

            applied = apply_structured_coder_changes(root, payload)
            self.assertEqual(target.read_text(encoding='utf-8'), 'VALUE = 2\nprint(VALUE)\n')

        self.assertIn('modified src/app.py', applied)
        self.assertIn('modified src/app.py', payload['changes'])

    def test_apply_structured_coder_changes_appends_to_protocol_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'Projekt-Plan.md'
            target.write_text('bestehender inhalt\n', encoding='utf-8')
            payload = {
                'status': 'implemented',
                'changes': [],
                'file_appends': [{'path': 'Projekt-Plan.md', 'content': '\n## Neuer Eintrag\nAnalyse\n'}],
            }

            applied = apply_structured_coder_changes(root, payload)
            self.assertEqual(target.read_text(encoding='utf-8'), 'bestehender inhalt\n\n## Neuer Eintrag\nAnalyse\n')

        self.assertIn('appended Projekt-Plan.md', applied)
        self.assertIn('appended Projekt-Plan.md', payload['changes'])

    def test_apply_structured_coder_changes_can_write_into_reference_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / 'workspace'
            workspace.mkdir()
            (workspace / '.coder').mkdir()
            (workspace / '.coder' / 'REQUIREMENTS.md').write_text(
                'Dieses Projekt erweitert das bestehende Code-Coder Repository.',
                encoding='utf-8',
            )
            repo = Path(tmp) / 'repo'
            (repo / 'coder').mkdir(parents=True)
            (repo / 'tests').mkdir(parents=True)
            (repo / 'README.md').write_text('# Code-Coder\n', encoding='utf-8')
            (repo / 'VERSION').write_text('1.0.0\n', encoding='utf-8')
            (repo / 'coder' / 'orchestrator.py').write_text('def main():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'adapters.py').write_text('class X:\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'tui.py').write_text('def tui():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'config.py').write_text('CFG={}\n', encoding='utf-8')
            (repo / 'tests' / 'test_orchestrator.py').write_text('def test_x():\n    pass\n', encoding='utf-8')
            (repo / 'tests' / 'test_adapters.py').write_text('def test_y():\n    pass\n', encoding='utf-8')
            target = repo / 'coder' / 'benchmark_models.py'
            payload = {
                'status': 'implemented',
                'changes': [],
                'file_writes': [{'path': str(target), 'content': 'VALUE = 1\n'}],
            }

            with patch('coder.orchestrator._install_root', return_value=repo):
                applied = apply_structured_coder_changes(workspace, payload)
                self.assertEqual(target.read_text(encoding='utf-8'), 'VALUE = 1\n')
                self.assertIn(f'created {target}', applied)
                self.assertIn(f'created {target}', payload['changes'])

    def test_extract_focus_paths_prefers_real_reference_repo_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / 'workspace'
            workspace.mkdir()
            (workspace / '.coder').mkdir()
            (workspace / '.coder' / 'REQUIREMENTS.md').write_text(
                'Dieses Projekt erweitert das bestehende Code-Coder Repository.',
                encoding='utf-8',
            )
            repo = Path(tmp) / 'repo'
            (repo / 'coder').mkdir(parents=True)
            (repo / 'tests').mkdir(parents=True)
            (repo / 'README.md').write_text('# Code-Coder\n', encoding='utf-8')
            (repo / 'VERSION').write_text('1.0.0\n', encoding='utf-8')
            (repo / 'coder' / 'orchestrator.py').write_text('def main():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'adapters.py').write_text('class X:\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'tui.py').write_text('def tui():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'config.py').write_text('CFG={}\n', encoding='utf-8')
            (repo / 'tests' / 'test_orchestrator.py').write_text('def test_x():\n    pass\n', encoding='utf-8')
            (repo / 'tests' / 'test_adapters.py').write_text('def test_y():\n    pass\n', encoding='utf-8')
            target = repo / 'coder' / 'benchmark_models.py'
            target.write_text('VALUE = 1\n', encoding='utf-8')
            payload = {
                'status': 'implemented',
                'changes': [],
                'file_writes': [{'path': str(target), 'content': 'VALUE = 2\n'}],
            }

            with patch('coder.orchestrator._install_root', return_value=repo):
                focus = _extract_focus_paths(workspace, payload)
                prompt = build_verifier_prompt(
                    'PLAN\n1. Benchmark',
                    1,
                    {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
                    workspace,
                    {'goal': 'Update benchmark model', 'coder_prompt': 'write model', 'verifier_focus': [], 'done_when': []},
                    json.dumps(payload, ensure_ascii=False),
                    payload,
                    [],
                    compact=False,
                    warmup_profiles=None,
                )
                self.assertEqual(focus, [str(target)])
                self.assertIn(str(target), prompt)

    def test_apply_structured_coder_changes_maps_relative_product_paths_into_reference_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / 'workspace'
            workspace.mkdir()
            (workspace / '.coder').mkdir()
            (workspace / '.coder' / 'REQUIREMENTS.md').write_text(
                'Dieses Projekt erweitert das bestehende Code-Coder Repository.',
                encoding='utf-8',
            )
            repo = Path(tmp) / 'repo'
            (repo / 'coder').mkdir(parents=True)
            (repo / 'tests').mkdir(parents=True)
            (repo / 'README.md').write_text('# Code-Coder\n', encoding='utf-8')
            (repo / 'VERSION').write_text('1.0.0\n', encoding='utf-8')
            (repo / 'coder' / 'orchestrator.py').write_text('def main():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'adapters.py').write_text('class X:\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'tui.py').write_text('def tui():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'config.py').write_text('CFG={}\n', encoding='utf-8')
            (repo / 'tests' / 'test_orchestrator.py').write_text('def test_x():\n    pass\n', encoding='utf-8')
            (repo / 'tests' / 'test_adapters.py').write_text('def test_y():\n    pass\n', encoding='utf-8')
            payload = {
                'status': 'implemented',
                'changes': [],
                'mkdirs': ['coder/benchmark'],
                'file_writes': [{'path': 'coder/benchmark/config_discovery.py', 'content': 'VALUE = 1\n'}],
            }

            with patch('coder.orchestrator._install_root', return_value=repo):
                applied = apply_structured_coder_changes(workspace, payload)

            target = repo / 'coder' / 'benchmark' / 'config_discovery.py'
            self.assertTrue(target.exists())
            self.assertFalse((workspace / 'coder' / 'benchmark' / 'config_discovery.py').exists())
            self.assertIn(f'created {target.parent}', '\n'.join(applied))
            self.assertIn(f'created {target}', '\n'.join(applied))

    def test_apply_structured_coder_changes_keeps_workspace_protocol_paths_local(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / 'workspace'
            workspace.mkdir()
            (workspace / '.coder').mkdir()
            (workspace / '.coder' / 'REQUIREMENTS.md').write_text(
                'Dieses Projekt erweitert das bestehende Code-Coder Repository.',
                encoding='utf-8',
            )
            repo = Path(tmp) / 'repo'
            (repo / 'coder').mkdir(parents=True)
            (repo / 'tests').mkdir(parents=True)
            (repo / 'README.md').write_text('# Code-Coder\n', encoding='utf-8')
            (repo / 'VERSION').write_text('1.0.0\n', encoding='utf-8')
            (repo / 'coder' / 'orchestrator.py').write_text('def main():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'adapters.py').write_text('class X:\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'tui.py').write_text('def tui():\n    pass\n', encoding='utf-8')
            (repo / 'coder' / 'config.py').write_text('CFG={}\n', encoding='utf-8')
            (repo / 'tests' / 'test_orchestrator.py').write_text('def test_x():\n    pass\n', encoding='utf-8')
            (repo / 'tests' / 'test_adapters.py').write_text('def test_y():\n    pass\n', encoding='utf-8')
            payload = {
                'status': 'implemented',
                'changes': [],
                'file_appends': [{'path': 'Projekt-Plan.md', 'content': '\n## Loop 1\n'}],
            }

            with patch('coder.orchestrator._install_root', return_value=repo):
                apply_structured_coder_changes(workspace, payload)

            self.assertTrue((workspace / 'Projekt-Plan.md').exists())
            self.assertEqual((workspace / 'Projekt-Plan.md').read_text(encoding='utf-8'), '\n## Loop 1\n')
            self.assertFalse((repo / 'Projekt-Plan.md').exists())

    def test_apply_structured_coder_changes_blocks_when_requested_patch_cannot_apply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'Projekt-Plan.md'
            target.write_text('bestehender inhalt\n', encoding='utf-8')
            payload = {
                'status': 'implemented',
                'changes': ['Projekt-Plan.md: Added analysis section'],
                'summary': 'Added detailed analysis',
                'notes': '',
                'file_patches': [
                    {
                        'path': 'Projekt-Plan.md',
                        'search': 'nicht vorhanden',
                        'replace': 'ersetzt',
                    }
                ],
            }

            applied = apply_structured_coder_changes(root, payload)

        self.assertEqual(applied, [])
        self.assertEqual(payload['status'], 'blocked')
        self.assertIn('Keine strukturierten Änderungen konnten im Workspace angewendet werden.', payload['summary'])
        self.assertIn('patch search hits=0', payload['notes'])

    def test_validate_stage_payload_accepts_file_appends_as_structured_change(self) -> None:
        payload = normalize_stage_payload(
            'coder',
            {
                'loop': 1,
                'status': 'implemented',
                'changes': [],
                'tests': [],
                'summary': 'ok',
                'notes': '',
                'file_appends': [{'path': 'Projekt-Plan.md', 'content': '\n## Neuer Eintrag\n'}],
            },
            loop=1,
        )
        self.assertEqual(validate_stage_payload('coder', payload), [])

    def test_validate_stage_payload_accepts_file_patches_as_structured_change(self) -> None:
        payload = normalize_stage_payload(
            'coder',
            {
                'loop': 1,
                'status': 'implemented',
                'changes': [],
                'tests': [],
                'summary': 'ok',
                'notes': '',
                'file_patches': [{'path': 'src/app.py', 'search': 'old', 'replace': 'new'}],
            },
            loop=1,
        )
        self.assertEqual(validate_stage_payload('coder', payload), [])

    def test_extract_focus_paths_prefers_structured_file_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'Projekt-Plan.md'
            target.write_text('inhalt\n', encoding='utf-8')
            payload = {
                'status': 'implemented',
                'changes': ['generic summary'],
                'file_appends': [{'path': 'Projekt-Plan.md', 'content': '\n## Neuer Eintrag\n'}],
            }

            focus = _extract_focus_paths(root, payload)

        self.assertEqual(focus, ['Projekt-Plan.md'])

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

    def test_watchdog_snapshot_marks_slow_actor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            heartbeat = (datetime.now() - timedelta(seconds=25)).isoformat(timespec='seconds')
            (root / '.coder' / 'agent_watchdog.json').write_text(
                json.dumps(
                    {
                        'actors': {
                            'coder': {
                                'status': 'running',
                                'heartbeatAt': heartbeat,
                                'timeoutSec': 40,
                            }
                        }
                    }
                ),
                encoding='utf-8',
            )
            snap = watchdog_snapshot(root)

        self.assertEqual(snap['slowActors'], ['coder'])
        self.assertEqual(snap['stuckActors'], [])
        self.assertTrue(snap['actors']['coder']['slow'])

    @patch('coder.orchestrator_recovery.get_state')
    @patch('coder.orchestrator_recovery._pid_alive', return_value=False)
    def test_supervisor_snapshot_persists_resumeable_state(self, pid_alive_mock, get_state_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            (root / '.coder' / 'current_run.json').write_text(
                json.dumps(
                    {
                        'runId': 'run-1',
                        'pid': 999,
                        'status': 'running',
                        'projectRoot': str(root),
                        'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                    }
                ),
                encoding='utf-8',
            )
            (root / '.coder' / 'agent_watchdog.json').write_text(
                json.dumps(
                    {
                        'updatedAt': '',
                        'lastRecovery': '',
                        'actors': {
                            'coder': {
                                'status': 'running',
                                'phase': 'coder-loop-1',
                                'timeoutSec': 5,
                                'heartbeatAt': '2000-01-01T00:00:00',
                                'updatedAt': '2000-01-01T00:00:00',
                            }
                        },
                    }
                ),
                encoding='utf-8',
            )
            get_state_mock.return_value = {
                'status': 'running',
                'projectRoot': str(root),
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'runId': 'run-1',
                'runPid': 999,
            }

            snap = supervisor_snapshot(root, cfg={'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}}, persist=True)
            persisted = load_supervisor_state(root)
            resume_exists = (root / '.coder' / 'resume_points.json').exists()

        # With stuck actors, status should be recovering
        self.assertEqual(snap['state']['status'], 'recovering')
        self.assertTrue(snap['resume']['resumeable'])
        self.assertEqual(snap['resume']['runId'], 'run-1')
        self.assertIn('coder', snap['stuckActors'])
        self.assertEqual(persisted['state']['status'], 'recovering')
        self.assertTrue(resume_exists)

    def test_supervisor_snapshot_surfaces_slow_actor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            heartbeat = (datetime.now() - timedelta(seconds=25)).isoformat(timespec='seconds')
            (root / '.coder' / 'current_run.json').write_text(
                json.dumps(
                    {
                        'runId': 'run-2',
                        'pid': 123,
                        'status': 'running',
                        'projectRoot': str(root),
                        'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                    }
                ),
                encoding='utf-8',
            )
            (root / '.coder' / 'agent_watchdog.json').write_text(
                json.dumps(
                    {
                        'actors': {
                            'codex': {
                                'status': 'running',
                                'phase': 'coder-loop-1',
                                'timeoutSec': 40,
                                'heartbeatAt': heartbeat,
                                'updatedAt': heartbeat,
                            }
                        }
                    }
                ),
                encoding='utf-8',
            )
            with patch('coder.orchestrator.get_state', return_value={'status': 'running', 'projectRoot': str(root), 'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}, 'runId': 'run-2', 'runPid': 123}), \
                patch('coder.orchestrator._pid_alive', return_value=True):
                snap = supervisor_snapshot(root, cfg={'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}}, persist=True)

        self.assertEqual(snap['slowActors'], ['codex'])
        self.assertEqual(snap['actors']['codex']['supervisorStatus'], 'slow')

    def test_supervisor_snapshot_surfaces_paused_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            (root / '.coder' / 'current_run.json').write_text(
                json.dumps(
                    {
                        'runId': 'run-paused',
                        'pid': 123,
                        'status': 'paused',
                        'pausedAt': '2026-03-11T12:00:00',
                        'pauseReason': 'Testpause',
                        'projectRoot': str(root),
                        'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                    }
                ),
                encoding='utf-8',
            )
            with patch('coder.orchestrator.get_state', return_value={'status': 'paused', 'projectRoot': str(root), 'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}, 'runId': 'run-paused'}):
                snap = supervisor_snapshot(root, cfg={'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}}, persist=True)

        self.assertEqual(snap['state']['status'], 'paused')
        self.assertTrue(snap['pause']['requested'])
        self.assertEqual(snap['pause']['reason'], 'Testpause')

    def test_resume_checkpoints_survive_supervisor_persist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepare_run_workspace(root, {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}, 2)
            run_meta = load_current_run(root)

            record_resume_checkpoint(root, run_meta, 1, 'after_dispatch', status='ok', detail='dispatch ok')
            supervisor_snapshot(root, cfg={'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}}, persist=True)
            stored = load_resume_points_state(root)

        self.assertEqual(stored['safePoint'], 'after_dispatch')
        self.assertEqual(stored['checkpoints'][-1]['safePoint'], 'after_dispatch')

    def test_record_recovery_event_persists_last_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            event = record_recovery_event(root, 'minimax', 'verifier-loop-1-attempt-1', 'retry_compact', 'recovering', detail='timeout', retries=1, loop=1)
            history = load_recovery_history(root)

        self.assertEqual(history['lastEvent']['action'], 'retry_compact')
        self.assertEqual(history['lastEvent']['loop'], 1)
        self.assertEqual(event['outcome'], 'recovering')

    def test_request_pause_run_persists_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            (root / '.coder' / 'current_run.json').write_text(
                json.dumps({'runId': 'run-pause', 'status': 'running'}),
                encoding='utf-8',
            )

            request_pause_run(root, reason='Bitte kurz anhalten', requested_by='test')
            pause = load_pause_request_state(root)

        self.assertEqual(pause['runId'], 'run-pause')
        self.assertEqual(pause['requestedBy'], 'test')
        self.assertEqual(pause['reason'], 'Bitte kurz anhalten')

    def test_resolve_runtime_recovery_action_for_resume_after_coder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            (root / '.coder' / 'resume_points.json').write_text(
                json.dumps({'runId': 'run-1', 'latestLoop': 2, 'safePoint': 'after_coder', 'resumeable': True, 'pendingItems': ['fix tests'], 'lastReviewStatus': ''}),
                encoding='utf-8',
            )
            (root / '.coder' / 'loop_state.json').write_text(
                json.dumps({'last_loop': 1, 'pending_items': ['fix tests'], 'history': [{'loop': 1, 'coder': 'codex'}]}),
                encoding='utf-8',
            )
            (root / '.coder' / 'boss_dispatch_2.json').write_text('{"status":"dispatch","goal":"goal"}', encoding='utf-8')
            (root / '.coder' / 'boss_dispatch_2.md').write_text('{"status":"dispatch","goal":"goal"}', encoding='utf-8')
            (root / '.coder' / 'coder_loop_2.json').write_text('{"status":"implemented","summary":"ok"}', encoding='utf-8')
            (root / '.coder' / 'coder_loop_2.md').write_text('{"status":"implemented","summary":"ok"}', encoding='utf-8')

            plan = resolve_runtime_recovery_action(root, 'resume')

        self.assertTrue(plan['ok'])
        self.assertEqual(plan['resumeStage'], 'verifier')
        self.assertEqual(plan['startLoop'], 2)
        self.assertIn('dispatch_json', plan['cachedArtifacts'])
        self.assertIn('coder_json', plan['cachedArtifacts'])

    def test_resolve_runtime_recovery_action_restores_parallel_coder_task_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            coder_dir = root / '.coder'
            parallel_dir = coder_dir / 'parallel'
            parallel_dir.mkdir(parents=True)
            (coder_dir / 'resume_points.json').write_text(
                json.dumps({'runId': 'run-p', 'latestLoop': 2, 'safePoint': 'after_coder', 'resumeable': True, 'pendingItems': ['verify'], 'lastReviewStatus': ''}),
                encoding='utf-8',
            )
            (coder_dir / 'loop_state.json').write_text(
                json.dumps({'last_loop': 1, 'pending_items': ['verify'], 'history': [{'loop': 1, 'coder': 'codex'}]}),
                encoding='utf-8',
            )
            (coder_dir / 'boss_dispatch_2.json').write_text('{"status":"dispatch","goal":"goal"}', encoding='utf-8')
            (coder_dir / 'boss_dispatch_2.md').write_text('{"status":"dispatch","goal":"goal"}', encoding='utf-8')
            (coder_dir / 'coder_loop_2.json').write_text(
                json.dumps(
                    {
                        'status': 'partial',
                        'summary': 'parallel done',
                        'parallelTasks': [
                            {'taskId': 'task-1', 'workerId': 'coder-1', 'agent': 'codex', 'status': 'implemented', 'changedFiles': ['src/a.py']},
                            {'taskId': 'task-2', 'workerId': 'coder-2', 'agent': 'codex', 'status': 'blocked', 'changedFiles': ['src/b.py']},
                        ],
                    }
                ),
                encoding='utf-8',
            )
            (coder_dir / 'coder_loop_2.md').write_text('{"status":"partial","summary":"parallel done"}', encoding='utf-8')
            (parallel_dir / 'coder_task_2_task-1.json').write_text(
                json.dumps(
                    {
                        'dispatch': {'goal': 'subtask-a', 'coder_prompt': 'implement a'},
                        'result': {'status': 'implemented', 'summary': 'ok'},
                        'meta': {'taskId': 'task-1', 'workerId': 'coder-1', 'agent': 'codex', 'changedFiles': ['src/a.py'], 'deletedFiles': []},
                    }
                ),
                encoding='utf-8',
            )

            plan = resolve_runtime_recovery_action(root, 'resume')

        self.assertTrue(plan['ok'])
        self.assertEqual(plan['resumeStage'], 'verifier')
        merged = plan['cachedArtifacts'].get('merged_parallel_tasks') or []
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]['taskId'], 'task-1')
        self.assertEqual(merged[0]['dispatch']['goal'], 'subtask-a')
        self.assertEqual(merged[0]['json']['status'], 'implemented')

    @patch('coder.orchestrator.run_boss_stage_with_policy')
    @patch('coder.orchestrator.run_parallel_verifier_queue')
    @patch('coder.orchestrator.run_verifier_with_retry')
    @patch('coder.orchestrator.write_handoff')
    @patch('coder.orchestrator.build_boss_review_prompt', return_value='review')
    @patch('coder.orchestrator.build_boss_dispatch_prompt', return_value='dispatch')
    @patch('coder.orchestrator.build_coder_execution_prompt', return_value='coder')
    @patch('coder.orchestrator.agent_from_cfg')
    @patch('coder.orchestrator.open_boss_live')
    @patch('coder.orchestrator.load_warmup_profiles', return_value={})
    @patch('coder.orchestrator.record_resume_checkpoint')
    @patch('coder.orchestrator.supervisor_snapshot')
    @patch('coder.orchestrator.set_state')
    @patch('coder.orchestrator.clear_pause_request')
    @patch('coder.orchestrator.reconcile_runtime_state')
    @patch('coder.orchestrator._ensure_cc_gate')
    @patch('coder.orchestrator.save_cfg')
    @patch('coder.orchestrator.load_cfg')
    def test_run_resume_verifier_uses_parallel_queue_when_cached_tasks_exist(
        self,
        load_cfg_mock,
        save_cfg_mock,
        cc_gate_mock,
        reconcile_mock,
        clear_pause_mock,
        set_state_mock,
        supervisor_mock,
        checkpoint_mock,
        warmup_mock,
        open_boss_live_mock,
        agent_from_cfg_mock,
        coder_prompt_mock,
        dispatch_prompt_mock,
        review_prompt_mock,
        handoff_mock,
        serial_verifier_mock,
        parallel_verifier_mock,
        boss_stage_mock,
    ) -> None:
        from coder.orchestrator import run as orchestrator_run

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project_file = root / 'Projekt.md'
            project_file.write_text('# Project\n', encoding='utf-8')
            coder_dir = root / '.coder'
            coder_dir.mkdir()
            (coder_dir / 'PLAN.md').write_text('PLAN\n', encoding='utf-8')

            load_cfg_mock.return_value = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {
                    'claude': {'cmd': 'claude'},
                    'codex': {'cmd': 'codex'},
                    'minimax': {'cmd': 'minimax'},
                },
                'fallbacks': {},
                'parallel': {
                    'enabled': True,
                    'bossDynamicScaling': True,
                    'maxWorkers': 2,
                    'maxWorkersLimit': 2,
                    'workers': [{'agent': 'codex', 'count': 2}],
                },
                'lastProjectRoot': str(root),
                'lastProjectFile': str(project_file),
            }

            boss_agent = AgentSpec(name='claude', cmd='claude', model='claude')
            verifier_agent = AgentSpec(name='minimax', cmd='minimax', model='minimax')
            agent_from_cfg_mock.side_effect = [boss_agent, verifier_agent]
            parallel_verifier_mock.return_value = (
                '{"status":"accepted","summary":"ok"}',
                {'status': 'accepted', 'summary': 'ok', 'must_fix': [], 'findings': []},
            )
            serial_verifier_mock.return_value = (
                '{"status":"accepted","summary":"serial"}',
                {'status': 'accepted', 'summary': 'serial', 'must_fix': [], 'findings': []},
            )
            boss_stage_mock.return_value = (
                '{"status":"done","summary":"done"}',
                {'status': 'done', 'summary': 'done', 'changes_required': [], 'decision': 'done'},
            )

            cached_artifacts = {
                'dispatch_raw': '{"status":"dispatch","goal":"goal"}',
                'dispatch_json': {'status': 'dispatch', 'goal': 'goal', 'summary': 'goal', 'coding_tasks': [{'id': 'task-1', 'coder_prompt': 'do a', 'goal': 'a'}, {'id': 'task-2', 'coder_prompt': 'do b', 'goal': 'b'}]},
                'coder_raw': '{"status":"partial","summary":"parallel"}',
                'coder_json': {
                    'status': 'partial',
                    'summary': 'parallel',
                    'parallelTasks': [
                        {'taskId': 'task-1', 'status': 'implemented'},
                        {'taskId': 'task-2', 'status': 'implemented'},
                    ],
                },
                'coder_used': 'parallel',
                'merged_parallel_tasks': [
                    {'taskId': 'task-1', 'workerId': 'coder-1', 'agent': 'codex', 'raw': '{}', 'json': {'status': 'implemented'}, 'dispatch': {'goal': 'a', 'coder_prompt': 'do a'}},
                    {'taskId': 'task-2', 'workerId': 'coder-2', 'agent': 'codex', 'raw': '{}', 'json': {'status': 'implemented'}, 'dispatch': {'goal': 'b', 'coder_prompt': 'do b'}},
                ],
            }

            orchestrator_run(
                str(project_file),
                max_loops=1,
                live=False,
                start_loop=1,
                resume_stage='verifier',
                seed_loop_state={'last_loop': 0, 'pending_items': ['verify'], 'history': []},
                cached_artifacts=cached_artifacts,
            )

        parallel_verifier_mock.assert_called_once()
        serial_verifier_mock.assert_not_called()

    def test_resolve_runtime_recovery_action_for_restart_loop_filters_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            (root / '.coder' / 'resume_points.json').write_text(
                json.dumps({'runId': 'run-2', 'latestLoop': 3, 'safePoint': 'after_review', 'resumeable': True, 'pendingItems': ['x'], 'lastReviewStatus': 'continue'}),
                encoding='utf-8',
            )
            (root / '.coder' / 'loop_state.json').write_text(
                json.dumps({'last_loop': 3, 'pending_items': ['x'], 'history': [{'loop': 1}, {'loop': 2}, {'loop': 3}]}),
                encoding='utf-8',
            )

            plan = resolve_runtime_recovery_action(root, 'restart', loop=3)

        self.assertTrue(plan['ok'])
        self.assertEqual(plan['resumeStage'], 'dispatch')
        self.assertEqual(plan['seedLoopState']['history'], [{'loop': 1}, {'loop': 2}])

    def test_recommend_runtime_recovery_prefers_verifier_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            (root / '.coder' / 'resume_points.json').write_text(
                json.dumps({'runId': 'run-3', 'latestLoop': 2, 'safePoint': 'after_coder', 'resumeable': True, 'pendingItems': ['verify'], 'lastReviewStatus': ''}),
                encoding='utf-8',
            )
            (root / '.coder' / 'loop_state.json').write_text(
                json.dumps({'last_loop': 1, 'pending_items': ['verify'], 'history': [{'loop': 1, 'coder': 'codex'}]}),
                encoding='utf-8',
            )
            (root / '.coder' / 'current_run.json').write_text(
                json.dumps({'runId': 'run-3', 'status': 'blocked', 'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}}),
                encoding='utf-8',
            )
            (root / '.coder' / 'agent_watchdog.json').write_text(
                json.dumps({'actors': {'minimax': {'status': 'blocked', 'heartbeatAt': '2000-01-01T00:00:00', 'timeoutSec': 5}}}),
                encoding='utf-8',
            )

            recommendation = recommend_runtime_recovery(
                root,
                cfg={'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}, 'fallbacks': {}, 'agents': {}},
            )

        self.assertTrue(recommendation['ok'])
        self.assertEqual(recommendation['action'], 'retry')
        self.assertEqual(recommendation['actor'], 'verifier')

    def test_recommend_runtime_recovery_escalates_to_restart_after_repeated_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            (root / '.coder' / 'resume_points.json').write_text(
                json.dumps({'runId': 'run-4', 'latestLoop': 3, 'safePoint': 'after_dispatch', 'resumeable': True, 'pendingItems': ['fix'], 'lastReviewStatus': ''}),
                encoding='utf-8',
            )
            (root / '.coder' / 'current_run.json').write_text(
                json.dumps({'runId': 'run-4', 'status': 'blocked', 'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}}),
                encoding='utf-8',
            )
            (root / '.coder' / 'agent_watchdog.json').write_text(
                json.dumps({'actors': {'codex': {'status': 'blocked', 'heartbeatAt': '2000-01-01T00:00:00', 'timeoutSec': 5}}}),
                encoding='utf-8',
            )
            (root / '.coder' / 'recovery_history.json').write_text(
                json.dumps({'events': [
                    {'actor': 'codex', 'action': 'retry', 'outcome': 'blocked', 'loop': 3},
                    {'actor': 'codex', 'action': 'retry', 'outcome': 'recovering', 'loop': 3},
                ]}),
                encoding='utf-8',
            )

            recommendation = recommend_runtime_recovery(
                root,
                cfg={'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}, 'fallbacks': {}, 'agents': {}},
            )

        self.assertTrue(recommendation['ok'])
        self.assertEqual(recommendation['action'], 'restart')

    def test_recommend_runtime_recovery_restarts_api_coder_after_review_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.coder').mkdir()
            (root / '.coder' / 'resume_points.json').write_text(
                json.dumps({'runId': 'run-5', 'latestLoop': 1, 'safePoint': 'after_review', 'resumeable': True, 'pendingItems': ['fix'], 'lastReviewStatus': 'blocked'}),
                encoding='utf-8',
            )
            (root / '.coder' / 'current_run.json').write_text(
                json.dumps({'runId': 'run-5', 'status': 'blocked', 'roles': {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'}}),
                encoding='utf-8',
            )
            (root / '.coder' / 'agent_watchdog.json').write_text(
                json.dumps({'actors': {'zai': {'status': 'blocked', 'heartbeatAt': '2000-01-01T00:00:00', 'timeoutSec': 5}}}),
                encoding='utf-8',
            )

            recommendation = recommend_runtime_recovery(
                root,
                cfg={'roles': {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'}, 'fallbacks': {}, 'agents': {}},
            )

        self.assertTrue(recommendation['ok'])
        self.assertEqual(recommendation['action'], 'restart')
        self.assertEqual(recommendation['actor'], 'coder')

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

    def test_workspace_snapshot_prefers_changed_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'A.txt').write_text('A', encoding='utf-8')
            (root / 'src').mkdir()
            (root / 'src' / 'focus.py').write_text('print("focus")\n', encoding='utf-8')

            snapshot = workspace_snapshot_text(root, limit=2, preview_bytes=40, preferred_paths=['src/focus.py'])
            lines = snapshot.splitlines()

        self.assertTrue(lines[0].startswith('- src/focus.py'))

    @patch('coder.orchestrator_warmup.run_agent')
    def test_ensure_warmup_profiles_persists_global_and_workspace_records(self, run_agent_mock) -> None:
        run_agent_mock.side_effect = [
            json.dumps({
                'agent': 'codex',
                'role': 'coder',
                'role_understanding': 'Ich setze Code im Workspace um.',
                'required_context': ['Ziel', 'Akzeptanzkriterien'],
                'preferred_prompt_style': ['kurz', 'explizit'],
                'required_artifacts': ['geaenderte Dateien', 'relevante Tests'],
                'output_contract': {'format': 'json', 'required_fields': ['loop', 'status', 'changes', 'tests', 'summary', 'notes']},
                'flags_or_runtime': ['json only'],
                'limitations': ['keine vagen Ziele'],
                'anti_patterns': ['riesige Kontextmengen'],
                'suggested_timeout_sec': 120,
                'ready': True,
            }),
            json.dumps({
                'agent': 'minimax',
                'role': 'verifier',
                'role_understanding': 'Ich pruefe den echten Workspace.',
                'required_context': ['geaenderte Dateien', 'Akzeptanzkriterien'],
                'preferred_prompt_style': ['kompakt', 'dateifokussiert'],
                'required_artifacts': ['coder output', 'workspace snapshot'],
                'output_contract': {'format': 'json', 'required_fields': ['loop', 'status', 'must_fix', 'findings', 'risk_level', 'summary']},
                'flags_or_runtime': ['kurze Prompts'],
                'limitations': ['kein riesiger Snapshot'],
                'anti_patterns': ['volle Repo-Dumps'],
                'suggested_timeout_sec': 75,
                'ready': True,
            }),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            global_dir = root / 'global-handshakes'
            prepare_run_workspace(root, {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}, 1)
            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {
                    'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6'},
                    'codex': {'cmd': 'codex'},
                    'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.1'},
                },
            }
            with patch('coder.orchestrator_warmup.global_warmup_dir', return_value=global_dir):
                records = ensure_warmup_profiles(cfg, root, refresh=True)
                workspace_record = load_warmup_profile(root, cfg, 'coder')
                workspace_dir = workspace_warmup_dir(root)
                self.assertIn('coder', records)
                self.assertIn('verifier', records)
                self.assertIsNotNone(workspace_record)
                self.assertTrue((workspace_dir / 'coder__codex.json').exists())
                self.assertTrue((workspace_dir / 'verifier__minimax.json').exists())
                self.assertTrue((global_dir / 'coder__codex.json').exists())
                self.assertTrue((root / '.coder' / 'warmup_summary.json').exists())
                summary = render_warmup_record(records['coder'])
        self.assertIn('required_context', summary)
        self.assertEqual(run_agent_mock.call_count, 2)

    @patch('coder.orchestrator_warmup.run_agent')
    def test_ensure_warmup_profiles_retries_on_invalid_answer(self, run_agent_mock) -> None:
        run_agent_mock.side_effect = [
            '{"agent":"codex","role":"coder","ready":false}',
            json.dumps({
                'agent': 'codex',
                'role': 'coder',
                'role_understanding': 'Ich implementiere Aufgaben.',
                'required_context': ['Ziel'],
                'preferred_prompt_style': ['explizit'],
                'required_artifacts': ['Dateiliste'],
                'output_contract': {'format': 'json', 'required_fields': ['loop', 'status', 'changes', 'tests', 'summary', 'notes']},
                'flags_or_runtime': ['json only'],
                'limitations': ['keine unscharfen Ziele'],
                'anti_patterns': ['zu viel Kontext'],
                'suggested_timeout_sec': 90,
                'ready': True,
            }),
            json.dumps({
                'agent': 'minimax',
                'role': 'verifier',
                'role_understanding': 'Ich pruefe den Workspace.',
                'required_context': ['Workspace'],
                'preferred_prompt_style': ['kompakt'],
                'required_artifacts': ['geaenderte Dateien'],
                'output_contract': {'format': 'json', 'required_fields': ['loop', 'status', 'must_fix', 'findings', 'risk_level', 'summary']},
                'flags_or_runtime': ['kurz'],
                'limitations': ['kein Repo-Dump'],
                'anti_patterns': ['zu lange Prompts'],
                'suggested_timeout_sec': 75,
                'ready': True,
            }),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            global_dir = root / 'global-handshakes'
            prepare_run_workspace(root, {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}, 1)
            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {
                    'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6'},
                    'codex': {'cmd': 'codex'},
                    'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.1'},
                },
            }
            with patch('coder.orchestrator_warmup.global_warmup_dir', return_value=global_dir):
                ensure_warmup_profiles(cfg, root, refresh=True)
        self.assertEqual(run_agent_mock.call_count, 3)

    @patch('coder.orchestrator_warmup.run_agent')
    def test_ensure_warmup_profiles_refresh_falls_back_to_cache_after_timeout(self, run_agent_mock) -> None:
        run_agent_mock.side_effect = RuntimeError('timed out after 120 seconds')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            global_dir = root / 'global-handshakes'
            prepare_run_workspace(root, {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}, 1)
            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {
                    'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6'},
                    'codex': {'cmd': 'codex'},
                    'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.1'},
                },
            }
            workspace_dir = workspace_warmup_dir(root)
            workspace_dir.mkdir(parents=True, exist_ok=True)
            for role_key, agent_name, model in (
                ('coder', 'codex', ''),
                ('verifier', 'minimax', 'MiniMax-M2.1'),
            ):
                agent = agent_from_name(cfg, agent_name, project_root=root, role_key=role_key)
                payload = {
                    'roleKey': role_key,
                    'agentName': agent_name,
                    'model': model,
                    'cmd': agent.cmd,
                    'fingerprint': _agent_spec_fingerprint(agent, role_key),
                    'capturedAt': '2026-03-12T16:00:00',
                    'source': 'agent',
                    'handshake': {
                        'agent': agent_name,
                        'role': role_key,
                        'role_understanding': 'cached',
                        'required_context': ['ziel'],
                        'preferred_prompt_style': ['kompakt'],
                        'required_artifacts': ['dateien'],
                        'output_contract': {
                            'format': 'json',
                            'required_fields': ['loop', 'status', 'summary'],
                            'notes': 'cached',
                        },
                        'flags_or_runtime': ['kurz'],
                        'limitations': ['cached'],
                        'anti_patterns': ['lang'],
                        'suggested_timeout_sec': 90,
                        'ready': True,
                    },
                }
                (workspace_dir / f'{role_key}__{agent_name}.json').write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding='utf-8',
                )
            with patch('coder.orchestrator_warmup.global_warmup_dir', return_value=global_dir):
                records = ensure_warmup_profiles(cfg, root, refresh=True)
        self.assertEqual(run_agent_mock.call_count, 2)
        self.assertEqual(records['coder']['handshake']['role_understanding'], 'cached')
        self.assertEqual(records['verifier']['handshake']['role_understanding'], 'cached')

    def test_load_warmup_profiles_reads_matching_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            global_dir = root / 'global-handshakes'
            cfg = {
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {
                    'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6'},
                    'codex': {'cmd': 'codex'},
                    'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.1'},
                },
            }
            prepare_run_workspace(root, {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}, 1)
            workspace_dir = workspace_warmup_dir(root)
            workspace_dir.mkdir(parents=True, exist_ok=True)
            agent = agent_from_name(cfg, 'codex', project_root=root, role_key='coder')
            workspace_payload = {
                'roleKey': 'coder',
                'agentName': 'codex',
                'model': agent.model,
                'cmd': agent.cmd,
                'fingerprint': _agent_spec_fingerprint(agent, 'coder'),
                'capturedAt': '2026-03-11T01:00:00',
                'source': 'agent',
                'handshake': {
                    'agent': 'codex',
                    'role': 'coder',
                    'role_understanding': 'Ich implementiere Aufgaben.',
                    'required_context': ['Ziel'],
                    'preferred_prompt_style': ['explizit'],
                    'required_artifacts': ['Dateiliste'],
                    'output_contract': {'format': 'json', 'required_fields': ['loop', 'status', 'changes', 'tests', 'summary', 'notes']},
                    'flags_or_runtime': ['json only'],
                    'limitations': ['keine unscharfen Ziele'],
                    'anti_patterns': ['zu viel Kontext'],
                    'suggested_timeout_sec': 90,
                    'ready': True,
                },
            }
            (workspace_dir / 'coder__codex.json').write_text(json.dumps(workspace_payload, ensure_ascii=False, indent=2), encoding='utf-8')
            with patch('coder.orchestrator_warmup.global_warmup_dir', return_value=global_dir):
                loaded = load_warmup_profiles(root, cfg)
        self.assertIn('coder', loaded)

    def test_build_verifier_prompt_uses_changed_file_focus(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'README.md').write_text('readme\n', encoding='utf-8')
            (root / 'tests').mkdir()
            (root / 'tests' / 'test_focus.py').write_text('def test_ok():\n    assert True\n', encoding='utf-8')
            prompt = build_verifier_prompt(
                'PLAN\n1. tests\n',
                3,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root,
                {'goal': 'Tests prüfen', 'verifier_focus': ['tests'], 'done_when': ['tests passen']},
                '{"status":"implemented"}',
                {'status': 'implemented', 'changes': ['created tests/test_focus.py']},
                ['open item'],
                compact=False,
            )

        self.assertIn('FOKUS-DATEIEN', prompt)
        self.assertIn('tests/test_focus.py', prompt)

    @patch('coder.orchestrator.os.getpid', return_value=4242)
    def test_prepare_run_workspace_archives_legacy_runtime_and_sets_current_run(self, getpid_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            coder_dir = root / '.coder'
            coder_dir.mkdir()
            (root / 'Projekt-Plan.md').write_text('old protocol', encoding='utf-8')
            (coder_dir / 'coder_live.log').write_text('old coder log', encoding='utf-8')
            (coder_dir / 'boss_dispatch_3.json').write_text('{"status":"old"}', encoding='utf-8')

            meta = prepare_run_workspace(root, {'boss': 'claude'}, 2)

            archived = list((coder_dir / 'runs').glob('legacy-*'))
            current = load_current_run(root)
            coder_log_text = (coder_dir / 'coder_live.log').read_text(encoding='utf-8')
            protocol_text = (root / 'Projekt-Plan.md').read_text(encoding='utf-8')

            self.assertTrue(archived)
            self.assertEqual(meta['pid'], 4242)
            self.assertEqual(current['runId'], meta['runId'])
            self.assertEqual(protocol_text, 'old protocol')
            self.assertEqual(coder_log_text, '')

    @patch('coder.orchestrator.os.getpid', return_value=4242)
    def test_prepare_run_workspace_resets_parallel_runtime_state(self, getpid_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            coder_dir = root / '.coder'
            parallel_dir = coder_dir / 'parallel'
            parallel_dir.mkdir(parents=True)
            (parallel_dir / 'task_queue.json').write_text('{"tasks":[{"taskId":"task-1","status":"running"}]}', encoding='utf-8')
            (parallel_dir / 'verifier_queue.json').write_text('{"tasks":[{"taskId":"task-1","status":"needs_fix"}]}', encoding='utf-8')
            (parallel_dir / 'coder_workers.json').write_text('{"workers":[{"id":"coder-1","status":"running"}]}', encoding='utf-8')
            (parallel_dir / 'coder_task_1_task-1.json').write_text('{"status":"implemented"}', encoding='utf-8')

            meta = prepare_run_workspace(root, {'boss': 'claude'}, 2)

            archived = list((coder_dir / 'runs').glob(f'legacy-{meta["runId"]}/.coder/parallel/*'))
            self.assertTrue(archived)
            self.assertFalse((parallel_dir / 'task_queue.json').exists())
            self.assertFalse((parallel_dir / 'verifier_queue.json').exists())
            self.assertFalse((parallel_dir / 'coder_workers.json').exists())
            self.assertFalse((parallel_dir / 'coder_task_1_task-1.json').exists())

    def test_append_protocol_mirrors_into_current_run_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepare_run_workspace(root, {'boss': 'claude'}, 1)
            append_protocol(root, 'system', 'run-start', 'loops=1')
            run_meta = load_current_run(root)
            mirrored = root / '.coder' / 'runs' / run_meta['runId'] / 'Projekt-Plan.md'
            self.assertTrue(mirrored.exists())
            self.assertIn('run-start', mirrored.read_text(encoding='utf-8'))

    def test_protocol_rotation_keeps_existing_files_and_appends_to_next_segment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / 'Projekt-Plan.md'
            first.write_text('x' * 1_000_000, encoding='utf-8')

            append_protocol(root, 'system', 'milestone', 'done')

            files = protocol_paths(root)
            target = protocol_path(root)

            self.assertEqual([path.name for path in files], ['Projekt-Plan.md', 'Projekt-Plan-2.md'])
            self.assertEqual(target.name, 'Projekt-Plan-2.md')
            self.assertIn('milestone', (root / 'Projekt-Plan-2.md').read_text(encoding='utf-8'))

    @patch('coder.orchestrator_process.cleanup_orphan_agent_processes', return_value=[111, 222])
    @patch('coder.orchestrator_process._mark_watchdog_terminal')
    @patch('coder.config.set_state')
    @patch('coder.orchestrator_process._pid_alive', return_value=False)
    def test_reconcile_runtime_state_resets_missing_run_pid(
        self,
        pid_alive_mock,
        set_state_mock,
        mark_watchdog_mock,
        cleanup_mock,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch('coder.orchestrator_process.get_state', return_value={'status': 'running', 'projectRoot': str(root), 'roles': {'boss': 'claude'}}), patch(
                'coder.orchestrator_process.load_cfg',
                return_value={'workspace': str(root), 'roles': {'boss': 'claude'}},
            ), patch('coder.orchestrator_state.load_current_run', return_value={'pid': 999}):
                state = reconcile_runtime_state({'workspace': str(root), 'roles': {'boss': 'claude'}}, repair=True)

        self.assertEqual(state['status'], 'idle')
        self.assertTrue(state['staleRuntime'])
        set_state_mock.assert_called_once()
        cleanup_mock.assert_called_once()

    @patch('coder.orchestrator_process.cleanup_orphan_agent_processes', return_value=[111, 222])
    @patch('coder.orchestrator_process._mark_watchdog_terminal')
    @patch('coder.config.set_state')
    @patch('coder.orchestrator_process._pid_alive', return_value=False)
    def test_reconcile_runtime_state_clears_parallel_runtime_state(
        self,
        pid_alive_mock,
        set_state_mock,
        mark_watchdog_mock,
        cleanup_mock,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parallel_dir = root / '.coder' / 'parallel'
            parallel_dir.mkdir(parents=True)
            (parallel_dir / 'task_queue.json').write_text('{"tasks":[{"taskId":"task-1","status":"running"}]}', encoding='utf-8')
            (parallel_dir / 'coder_workers.json').write_text('{"workers":[{"id":"coder-1","status":"running"}]}', encoding='utf-8')
            (parallel_dir / 'coder_task_1_task-1.json').write_text('{"status":"implemented"}', encoding='utf-8')
            with patch('coder.orchestrator_process.get_state', return_value={'status': 'running', 'projectRoot': str(root), 'roles': {'boss': 'claude'}}), patch(
                'coder.orchestrator_process.load_cfg',
                return_value={'workspace': str(root), 'roles': {'boss': 'claude'}},
            ), patch('coder.orchestrator_state.load_current_run', return_value={'pid': 999}):
                state = reconcile_runtime_state({'workspace': str(root), 'roles': {'boss': 'claude'}}, repair=True)

        self.assertEqual(state['status'], 'idle')
        self.assertFalse((parallel_dir / 'task_queue.json').exists())
        self.assertFalse((parallel_dir / 'coder_workers.json').exists())
        self.assertFalse((parallel_dir / 'coder_task_1_task-1.json').exists())

    @patch('coder.orchestrator.has_tmux', return_value=False)
    @patch('coder.orchestrator_process._mark_watchdog_terminal')
    @patch('coder.config.set_state')
    @patch('coder.orchestrator_process.cleanup_orphan_agent_processes', return_value=[333])
    @patch('coder.orchestrator_process._terminate_pids', return_value=[444])
    @patch('coder.orchestrator_process._pid_alive', return_value=True)
    @patch('coder.orchestrator_process.get_state', return_value={'status': 'running', 'projectRoot': '/tmp/demo', 'roles': {'boss': 'claude'}, 'runPid': 777})
    @patch('coder.orchestrator_process.load_cfg', return_value={'workspace': '/tmp/demo', 'roles': {'boss': 'claude'}})
    def test_stop_active_run_sets_idle_state(
        self,
        load_cfg_mock,
        get_state_mock,
        pid_alive_mock,
        terminate_mock,
        cleanup_mock,
        set_state_mock,
        mark_watchdog_mock,
        has_tmux_mock,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch('coder.orchestrator_process._collect_descendants', return_value={777, 778}):
                result = stop_active_run(root, stop_boss=True)

        self.assertEqual(result['killedPids'], [333, 444])
        set_state_mock.assert_called_once()

    @patch('coder.orchestrator.has_tmux', return_value=False)
    @patch('coder.orchestrator_process._mark_watchdog_terminal')
    @patch('coder.config.set_state')
    @patch('coder.orchestrator_process.cleanup_orphan_agent_processes', return_value=[333])
    @patch('coder.orchestrator_process._terminate_pids', return_value=[444])
    @patch('coder.orchestrator_process._pid_alive', return_value=True)
    @patch('coder.orchestrator_process.get_state', return_value={'status': 'running', 'projectRoot': '/tmp/demo', 'roles': {'boss': 'claude'}, 'runPid': 777})
    @patch('coder.orchestrator_process.load_cfg', return_value={'workspace': '/tmp/demo', 'roles': {'boss': 'claude'}})
    def test_stop_active_run_clears_parallel_runtime_state(
        self,
        load_cfg_mock,
        get_state_mock,
        pid_alive_mock,
        terminate_mock,
        cleanup_mock,
        set_state_mock,
        mark_watchdog_mock,
        has_tmux_mock,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parallel_dir = root / '.coder' / 'parallel'
            parallel_dir.mkdir(parents=True)
            (parallel_dir / 'task_queue.json').write_text('{"tasks":[{"taskId":"task-1","status":"running"}]}', encoding='utf-8')
            (parallel_dir / 'verifier_queue.json').write_text('{"tasks":[{"taskId":"task-1","status":"needs_fix"}]}', encoding='utf-8')
            (parallel_dir / 'coder_workers.json').write_text('{"workers":[{"id":"coder-1","status":"running"}]}', encoding='utf-8')
            (parallel_dir / 'verifier_task_1_task-1.json').write_text('{"status":"accepted"}', encoding='utf-8')
            with patch('coder.orchestrator_state.load_current_run', return_value={'pid': 777, 'status': 'running'}), \
                patch('coder.orchestrator_process._collect_descendants', return_value={777, 778}):
                stop_active_run(root, stop_boss=True)

        self.assertFalse((parallel_dir / 'task_queue.json').exists())
        self.assertFalse((parallel_dir / 'verifier_queue.json').exists())
        self.assertFalse((parallel_dir / 'coder_workers.json').exists())
        self.assertFalse((parallel_dir / 'verifier_task_1_task-1.json').exists())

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

    @patch('coder.orchestrator.get_state', return_value={'status': 'idle'})
    @patch('coder.orchestrator.load_cfg', return_value={'workspace': '/tmp/demo', 'roles': {'boss': 'claude'}})
    def test_export_config_bundle_includes_control_center_secret_material(self, load_cfg_mock, get_state_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'coder-export.json'
            cc_base = root / 'control-center'
            providers = cc_base / 'providers.json'
            subscriptions = cc_base / 'subscriptions.json'
            agents = cc_base / 'agents.json'
            cc_config = cc_base / 'config.json'
            cc_secrets = cc_base / 'secrets.json'
            master_key = cc_base / 'master.key'

            cc_base.mkdir(parents=True, exist_ok=True)
            providers.write_text('{"providers":[]}', encoding='utf-8')
            subscriptions.write_text('{"subscriptions":[]}', encoding='utf-8')
            agents.write_text('{"agents":[]}', encoding='utf-8')
            cc_config.write_text('{"initialized":true}', encoding='utf-8')
            cc_secrets.write_text('{"credentials":[{"id":"cred-1"}]}', encoding='utf-8')
            master_key.write_text('test-master-key', encoding='utf-8')

            import coder.control_center.credentials as creds_mod
            import coder.control_center.registry as reg_mod

            with patch.object(reg_mod, 'CC_BASE', cc_base), \
                patch.object(reg_mod, 'CC_PROVIDERS', providers), \
                patch.object(reg_mod, 'CC_SUBSCRIPTIONS', subscriptions), \
                patch.object(reg_mod, 'CC_AGENTS', agents), \
                patch.object(reg_mod, 'CC_CONFIG', cc_config), \
                patch.object(reg_mod, 'is_control_center_initialized', return_value=True), \
                patch.object(creds_mod, 'SECRETS_FILE', cc_secrets), \
                patch.object(creds_mod, 'MASTER_KEY_FILE', master_key):
                export_config_bundle(str(target), with_secrets=True)

            payload = json.loads(target.read_text(encoding='utf-8'))

        self.assertEqual(payload['controlCenter']['secrets']['credentials'][0]['id'], 'cred-1')
        self.assertEqual(payload['controlCenter']['masterKey'], 'test-master-key')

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

    @patch('coder.orchestrator.set_state')
    @patch('coder.orchestrator.save_cfg')
    def test_import_config_bundle_can_restore_control_center_secret_material(self, save_cfg_mock, set_state_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'coder-export.json'
            source.write_text(
                json.dumps(
                    {
                        'config': {'workspace': '/tmp/demo'},
                        'state': {'status': 'idle'},
                        'controlCenter': {
                            'providers': {'providers': []},
                            'subscriptions': {'subscriptions': []},
                            'agents': {'agents': []},
                            'config': {'initialized': True},
                            'secrets': {'credentials': [{'id': 'cred-1'}]},
                            'masterKey': 'test-master-key',
                        },
                    }
                ),
                encoding='utf-8',
            )

            cc_base = root / 'control-center'
            providers = cc_base / 'providers.json'
            subscriptions = cc_base / 'subscriptions.json'
            agents = cc_base / 'agents.json'
            cc_config = cc_base / 'config.json'
            cc_secrets = cc_base / 'secrets.json'
            master_key = cc_base / 'master.key'

            import coder.control_center.credentials as creds_mod
            import coder.control_center.registry as reg_mod

            with patch.object(reg_mod, 'CC_BASE', cc_base), \
                patch.object(reg_mod, 'CC_PROVIDERS', providers), \
                patch.object(reg_mod, 'CC_SUBSCRIPTIONS', subscriptions), \
                patch.object(reg_mod, 'CC_AGENTS', agents), \
                patch.object(reg_mod, 'CC_CONFIG', cc_config), \
                patch.object(creds_mod, 'SECRETS_FILE', cc_secrets), \
                patch.object(creds_mod, 'MASTER_KEY_FILE', master_key):
                _, imported = import_config_bundle(str(source), with_secrets=True)

            secrets_payload = json.loads(cc_secrets.read_text(encoding='utf-8'))
            master_key_text = master_key.read_text(encoding='utf-8')

        save_cfg_mock.assert_called_once_with({'workspace': '/tmp/demo'})
        set_state_mock.assert_called_once_with({'status': 'idle'})
        self.assertTrue(imported)
        self.assertEqual(secrets_payload['credentials'][0]['id'], 'cred-1')
        self.assertEqual(master_key_text, 'test-master-key')


class DoctorParallelValidationTest(TestCase):
    def test_doctor_suggestions_parallel_worker_not_in_agents(self) -> None:
        hints = doctor_suggestions(['parallel.worker.zai not in agents'], {})
        self.assertTrue(any('zai' in h for h in hints))

    def test_doctor_suggestions_parallel_enabled_no_workers(self) -> None:
        hints = doctor_suggestions(['parallel.enabled but no workers configured'], {})
        self.assertTrue(any('Parallelbetrieb' in h for h in hints))

    def test_doctor_suggestions_parallel_unknown_issue_falls_through(self) -> None:
        hints = doctor_suggestions(['parallel.worker.codex not in agents'], {})
        self.assertTrue(any('codex' in h for h in hints))


class DoctorControlCenterSecretsTest(TestCase):
    def test_doctor_accepts_encrypted_control_center_credentials_payload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / 'workspace'
            workspace.mkdir()
            cc_base = root / 'control-center'
            cc_base.mkdir()
            providers = cc_base / 'providers.json'
            subscriptions = cc_base / 'subscriptions.json'
            agents = cc_base / 'agents.json'
            cc_config = cc_base / 'config.json'
            cc_secrets = cc_base / 'secrets.json'
            master_key = cc_base / 'master.key'

            providers.write_text('{"providers":[]}', encoding='utf-8')
            subscriptions.write_text('{"subscriptions":[]}', encoding='utf-8')
            agents.write_text('{"agents":[]}', encoding='utf-8')
            cc_config.write_text('{"initialized": true}', encoding='utf-8')
            cc_secrets.write_text(
                '{"credentials":[{"id":"cred-1","name":"zai-key","secret_value":"enc:v1:test-token"}]}',
                encoding='utf-8',
            )
            master_key.write_text('dummy', encoding='utf-8')

            cfg = {
                'workspace': str(workspace),
                'lastProjectRoot': str(root / 'missing-project-root'),
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'agents': {
                    'claude': {'cmd': 'sh', 'oauthReady': True},
                    'codex': {'cmd': 'sh', 'oauthReady': True},
                    'minimax': {'cmd': 'sh', 'oauthReady': True, 'providerBaseUrl': 'https://api.minimax.io/anthropic'},
                },
            }

            import coder.control_center.credentials as creds_mod
            import coder.control_center.registry as reg_mod
            from io import StringIO
            import sys

            with patch.object(reg_mod, 'CC_BASE', cc_base), \
                patch.object(reg_mod, 'CC_PROVIDERS', providers), \
                patch.object(reg_mod, 'CC_SUBSCRIPTIONS', subscriptions), \
                patch.object(reg_mod, 'CC_AGENTS', agents), \
                patch.object(reg_mod, 'CC_CONFIG', cc_config), \
                patch.object(reg_mod, 'is_control_center_initialized', return_value=True), \
                patch.object(creds_mod, 'SECRETS_FILE', cc_secrets), \
                patch.object(creds_mod, 'MASTER_KEY_FILE', master_key), \
                patch('coder.orchestrator.load_cfg', return_value=cfg), \
                patch('coder.orchestrator.reconcile_runtime_state', return_value={'status': 'idle'}), \
                patch('coder.orchestrator.provider_probe', return_value=(True, 'OK')), \
                patch('coder.orchestrator.has_tmux', return_value=False):
                buffer = StringIO()
                with patch.object(sys, 'stdout', buffer):
                    doctor()

            output = buffer.getvalue()

        self.assertIn('cc.secrets.encrypted: OK (1 Eintraege)', output)

    def test_doctor_reports_wrapped_control_center_registry_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cc_base = tmp_path / "cc"
            cc_base.mkdir()
            providers = cc_base / "providers.json"
            subscriptions = cc_base / "subscriptions.json"
            agents = cc_base / "agents.json"
            cc_config = cc_base / "config.json"
            cc_secrets = cc_base / "secrets.json"
            master_key = cc_base / "master.key"

            providers.write_text(
                json.dumps({"providers": [{"id": "anthropic"}, {"id": "openai"}]}),
                encoding="utf-8",
            )
            subscriptions.write_text(
                json.dumps({"subscriptions": [{"id": "sub-1"}, {"id": "sub-2"}, {"id": "sub-3"}]}),
                encoding="utf-8",
            )
            agents.write_text(
                json.dumps({"agents": [{"id": "agent-1"}, {"id": "agent-2"}]}),
                encoding="utf-8",
            )
            cc_config.write_text(json.dumps({"initialized": True}), encoding="utf-8")
            cc_secrets.write_text(json.dumps({"credentials": []}), encoding="utf-8")
            master_key.write_text("key", encoding="utf-8")

            cfg = {
                'configVersion': 2,
                'workspace': str(tmp_path / 'workspace'),
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'fallbacks': {'coder': 'zai'},
                'agents': {
                    'claude': {'cmd': 'sh', 'oauthReady': True},
                    'codex': {'cmd': 'sh', 'oauthReady': True},
                    'minimax': {'cmd': 'sh', 'oauthReady': True, 'providerBaseUrl': 'https://api.minimax.io/anthropic'},
                },
                '_cc_synced': True,
            }

            import coder.control_center.credentials as creds_mod
            import coder.control_center.registry as reg_mod
            from io import StringIO
            import sys

            with patch.object(reg_mod, 'CC_BASE', cc_base), \
                patch.object(reg_mod, 'CC_PROVIDERS', providers), \
                patch.object(reg_mod, 'CC_SUBSCRIPTIONS', subscriptions), \
                patch.object(reg_mod, 'CC_AGENTS', agents), \
                patch.object(reg_mod, 'CC_CONFIG', cc_config), \
                patch.object(reg_mod, 'is_control_center_initialized', return_value=True), \
                patch.object(creds_mod, 'SECRETS_FILE', cc_secrets), \
                patch.object(creds_mod, 'MASTER_KEY_FILE', master_key), \
                patch('coder.orchestrator.load_cfg', return_value=cfg), \
                patch('coder.orchestrator.reconcile_runtime_state', return_value={'status': 'idle'}), \
                patch('coder.orchestrator.provider_probe', return_value=(True, 'OK')), \
                patch('coder.orchestrator.has_tmux', return_value=False), \
                patch.object(reg_mod.ProviderRegistry, 'load_defaults'):
                buffer = StringIO()
                with patch.object(sys, 'stdout', buffer):
                    doctor()

            output = buffer.getvalue()

        self.assertIn('cc.providers: 2 Eintraege', output)
        self.assertIn('cc.subscriptions: 3 Eintraege', output)
        self.assertIn('cc.agents: 2 Eintraege', output)

    def test_doctor_reports_claude_dangerous_runtime_details(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "workspace"
            workspace.mkdir()
            wrapper = root / "bin" / "claude"
            wrapper.parent.mkdir(parents=True)
            wrapper.write_text(
                "#!/usr/bin/env bash\n"
                "# CODE_CODER_CLAUDE_WRAPPER\n"
                "exec sudo -n -H -u claude-code /tmp/claude-exec \"$@\"\n",
                encoding="utf-8",
            )
            wrapper.chmod(0o755)

            cfg = {
                "workspace": str(workspace),
                "roles": {"boss": "claude", "coder": "codex", "verifier": "minimax"},
                "agents": {
                    "claude": {
                        "cmd": str(wrapper),
                        "oauthReady": True,
                        "permissionMode": "bypassPermissions",
                        "yoloFlags": "--dangerously-skip-permissions",
                        "allowDangerouslySkipPermissions": True,
                    },
                    "codex": {"cmd": "sh", "oauthReady": True},
                    "minimax": {"cmd": "sh", "oauthReady": True, "providerBaseUrl": "https://api.minimax.io/anthropic"},
                },
            }

            from io import StringIO
            import sys

            with patch("coder.orchestrator.load_cfg", return_value=cfg), \
                patch("coder.orchestrator.reconcile_runtime_state", return_value={"status": "idle"}), \
                patch("coder.orchestrator.provider_probe", return_value=(True, "OK")), \
                patch("coder.orchestrator.has_tmux", return_value=False):
                buffer = StringIO()
                with patch.object(sys, "stdout", buffer):
                    doctor()

            output = buffer.getvalue()

        self.assertIn("dangerousSkip=True", output)
        self.assertIn("runnerUser=claude-code", output)


class ErrorLogHandlingTest(TestCase):
    def test_write_error_log_creates_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_error_log(root, 'worker_crash', 'Worker coder-2 crashed', {'worker_id': 'coder-2', 'last_action': 'compiling src/main.py'})
            log_file = error_log_path(root)
            self.assertTrue(log_file.exists())
            content = log_file.read_text()
            self.assertIn('worker_crash', content)
            self.assertIn('coder-2', content)

    def test_read_error_log_parses_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_error_log(root, 'boss_timeout', 'Boss timed out', {'loop': 3})
            write_error_log(root, 'worker_timeout', 'Worker timeout', {'worker_id': 'coder-1'})
            entries = read_error_log(root)
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0]['type'], 'boss_timeout')
            self.assertEqual(entries[1]['type'], 'worker_timeout')

    def test_read_error_log_returns_empty_when_no_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            entries = read_error_log(Path(tmp))
            self.assertEqual(entries, [])

    def test_clear_error_log_removes_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_error_log(root, 'test', 'test error')
            self.assertTrue(error_log_path(root).exists())
            cleared = clear_error_log(root)
            self.assertTrue(cleared)
            self.assertFalse(error_log_path(root).exists())

    def test_clear_error_log_returns_false_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cleared = clear_error_log(Path(tmp))
            self.assertFalse(cleared)

    def test_check_and_resolve_error_log_returns_and_clears(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_error_log(root, 'test', 'test error')
            entries = check_and_resolve_error_log(root)
            self.assertEqual(len(entries), 1)
            # After check, file should be cleared
            self.assertFalse(error_log_path(root).exists())
            # Second call should return empty
            entries2 = check_and_resolve_error_log(root)
            self.assertEqual(entries2, [])

    def test_boss_dispatch_prompt_includes_error_log_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_error_log(root, 'worker_crash', 'Worker crashed during compile', {'worker_id': 'coder-1', 'last_action': 'npm run build'})
            prompt = build_boss_dispatch_prompt(
                'plan', 1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root, '', [],
                error_log_entries=read_error_log(root),
            )
            self.assertIn('FEHLER-LOG', prompt)
            self.assertIn('worker_crash', prompt)
            self.assertIn('coder-1', prompt)
            self.assertIn('npm run build', prompt)

    def test_boss_dispatch_prompt_no_error_section_when_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prompt = build_boss_dispatch_prompt(
                'plan', 1,
                {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                root, '', [],
            )
            self.assertNotIn('FEHLER-LOG', prompt)

    # -- verifier_fallback_name ------------------------------------------------

    def test_verifier_fallback_name_none_when_no_fallback_configured(self) -> None:
        cfg = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'agents': {
                'claude': {'cmd': 'claude'},
                'codex': {'cmd': 'codex'},
                'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.7'},
            },
        }
        self.assertIsNone(verifier_fallback_name(cfg))

    def test_verifier_fallback_name_none_when_fallback_equals_current_verifier(self) -> None:
        cfg = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'fallbacks': {'verifier': 'minimax'},
            'agents': {
                'claude': {'cmd': 'claude'},
                'codex': {'cmd': 'codex'},
                'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.7'},
            },
        }
        self.assertIsNone(verifier_fallback_name(cfg))

    def test_verifier_fallback_name_none_when_fallback_not_in_agents(self) -> None:
        cfg = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'fallbacks': {'verifier': 'ghost-agent'},
            'agents': {
                'claude': {'cmd': 'claude'},
                'codex': {'cmd': 'codex'},
                'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.7'},
            },
        }
        self.assertIsNone(verifier_fallback_name(cfg))

    def test_verifier_fallback_name_returns_fallback_when_valid(self) -> None:
        cfg = {
            'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
            'fallbacks': {'verifier': 'claude'},
            'agents': {
                'claude': {'cmd': 'claude'},
                'codex': {'cmd': 'codex'},
                'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.7'},
            },
        }
        self.assertEqual(verifier_fallback_name(cfg), 'claude')


if __name__ == '__main__':
    import unittest

    unittest.main()
