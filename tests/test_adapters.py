import subprocess
import tempfile
import time
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from coder.adapters import AgentSpec, _remaining_attempt_timeout, _sanitize_prompt, _timeout_slices, build_cmd, build_env, run_agent, run_codex_agent, run_zai_agent


class AdapterHelpersTest(TestCase):
    def test_timeout_slices_split_budget_without_growth(self) -> None:
        self.assertEqual(_timeout_slices(5, 1), [5])
        self.assertEqual(sum(_timeout_slices(180, 3)), 180)
        self.assertEqual(_timeout_slices(180, 3), [90, 54, 36])
        self.assertEqual(sum(_timeout_slices(121, 2)), 121)

    def test_sanitize_prompt_removes_null_bytes(self) -> None:
        self.assertEqual(_sanitize_prompt('abc\x00def'), 'abcdef')

    def test_remaining_attempt_timeout_reuses_leftover_budget(self) -> None:
        started = time.monotonic() - 2
        timeout = _remaining_attempt_timeout(
            total_timeout=360,
            planned_timeout=108,
            started_at=started,
            remaining_attempts_after_current=1,
        )
        self.assertGreaterEqual(timeout, 108)

    def test_remaining_attempt_timeout_keeps_reserve_for_future_attempts(self) -> None:
        started = time.monotonic() - 340
        timeout = _remaining_attempt_timeout(
            total_timeout=360,
            planned_timeout=180,
            started_at=started,
            remaining_attempts_after_current=1,
        )
        self.assertGreaterEqual(timeout, 1)
        self.assertLess(timeout, 20)

    @patch('coder.adapters.os.geteuid', return_value=0)
    def test_build_cmd_makes_claude_root_compatible_and_keeps_system_prompt_file(self, geteuid_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prompt_file = Path(tmp) / 'boss.txt'
            prompt_file.write_text('boss context', encoding='utf-8')
            agent = AgentSpec(
                name='claude',
                cmd='claude',
                yolo_flags='--dangerously-skip-permissions',
                model='claude-opus-4-6',
                permission_mode='bypassPermissions',
                append_system_prompt_file=str(prompt_file),
                allowed_tools='Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS',
                setting_sources='user',
            )
            cmd = build_cmd(agent)

        self.assertNotIn('--dangerously-skip-permissions', cmd)
        self.assertIn('--permission-mode', cmd)
        self.assertIn('acceptEdits', cmd)
        self.assertIn('--allowedTools', cmd)
        self.assertIn('Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS', cmd)
        self.assertIn('--setting-sources', cmd)
        self.assertIn('user', cmd)
        self.assertIn('--append-system-prompt-file', cmd)
        self.assertIn(str(prompt_file), cmd)

    @patch('coder.adapters.os.geteuid', return_value=0)
    def test_build_cmd_preserves_dangerous_permissions_for_installer_wrapper(self, geteuid_mock) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wrapper = Path(tmp) / 'claude'
            wrapper.write_text(
                '#!/usr/bin/env bash\n'
                '# CODE_CODER_CLAUDE_WRAPPER\n'
                'exit 0\n',
                encoding='utf-8',
            )
            wrapper.chmod(0o755)
            agent = AgentSpec(
                name='claude',
                cmd=str(wrapper),
                yolo_flags='--dangerously-skip-permissions',
                permission_mode='bypassPermissions',
                allow_dangerously_skip_permissions=True,
            )

            cmd = build_cmd(agent)

        self.assertIn('--dangerously-skip-permissions', cmd)
        self.assertIn('--permission-mode', cmd)
        self.assertIn('bypassPermissions', cmd)
        self.assertIn('--allow-dangerously-skip-permissions', cmd)

    @patch('coder.adapters._load_control_center_secret', return_value='mm-secret')
    def test_build_env_minimax_uses_control_center_secret(self, cc_secret_mock) -> None:
        agent = AgentSpec(
            name='minimax',
            cmd='claude',
            provider_base_url='https://api.minimax.io/anthropic',
            cc_provider_id='minimax',
            cc_subscription_id='sub-1',
            cc_credential_ref='cred-1',
        )

        env = build_env(agent)

        self.assertEqual(env['ANTHROPIC_BASE_URL'], 'https://api.minimax.io/anthropic')
        self.assertEqual(env['MINIMAX_BASE_URL'], 'https://api.minimax.io/anthropic')
        self.assertEqual(env['ANTHROPIC_API_KEY'], 'mm-secret')
        self.assertEqual(env['ANTHROPIC_AUTH_TOKEN'], 'mm-secret')
        self.assertEqual(env['MINIMAX_API_KEY'], 'mm-secret')

    @patch('coder.adapters._load_control_center_secret', return_value='zai-secret')
    def test_build_env_openai_compatible_provider_uses_control_center_secret(self, cc_secret_mock) -> None:
        agent = AgentSpec(
            name='codex',
            cmd='python3',
            execution_mode='api_json_agent',
            provider_base_url='https://api.openai.com/v1',
            provider_env_key='OPENAI_API_KEY',
            cc_provider_id='openai',
            cc_subscription_id='sub-openai',
            cc_credential_ref='cred-openai',
        )

        env = build_env(agent)

        self.assertEqual(env['OPENAI_API_KEY'], 'zai-secret')

    @patch('coder.adapters.build_cmd', return_value=['codex'])
    @patch('coder.adapters.build_env', return_value={})
    @patch('coder.adapters.subprocess.run')
    def test_run_codex_agent_returns_synthesized_result_after_timeout_with_changes(
        self,
        run_mock,
        build_env_mock,
        build_cmd_mock,
    ) -> None:
        def fake_run(*args, **kwargs):
            workdir = Path(kwargs['cwd'])
            (workdir / 'README.md').write_text('Hallo', encoding='utf-8')
            raise subprocess.TimeoutExpired(cmd=kwargs.get('args', ['codex']), timeout=kwargs.get('timeout', 1))

        run_mock.side_effect = fake_run

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent = AgentSpec(name='codex', cmd='codex')
            out = run_codex_agent(agent, 'write file', root, timeout=1)

        self.assertIn('"status": "implemented"', out)
        self.assertIn('created README.md', out)

    @patch('coder.adapters.build_cmd', return_value=['claude'])
    @patch('coder.adapters.build_env', return_value={})
    @patch('coder.adapters.subprocess.run')
    def test_run_agent_claude_stays_non_interactive(
        self,
        run_mock,
        build_env_mock,
        build_cmd_mock,
    ) -> None:
        run_mock.side_effect = [
            subprocess.CompletedProcess(['claude', '-p', 'prompt'], 1, '', 'bad flag'),
            subprocess.CompletedProcess(['claude', '--print', 'prompt'], 1, '', 'bad flag'),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent = AgentSpec(name='claude', cmd='claude')
            with self.assertRaises(RuntimeError):
                run_agent(agent, 'pro\x00mpt', root, timeout=1)

        self.assertEqual(run_mock.call_count, 2)
        first_cmd = run_mock.call_args_list[0].args[0]
        self.assertEqual(first_cmd[-1], 'prompt')

    @patch('coder.adapters.build_cmd', return_value=['claude'])
    @patch('coder.adapters.build_env', return_value={})
    @patch('coder.adapters.subprocess.run')
    def test_run_agent_surfaces_stdout_for_nonzero_exit(
        self,
        run_mock,
        build_env_mock,
        build_cmd_mock,
    ) -> None:
        run_mock.side_effect = [
            subprocess.CompletedProcess(['claude', '--print', 'prompt'], 1, "You've hit your limit", ''),
            subprocess.CompletedProcess(['claude', '-p', 'prompt'], 1, "You've hit your limit", ''),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent = AgentSpec(name='claude', cmd='claude')
            with self.assertRaises(RuntimeError) as ctx:
                run_agent(agent, 'prompt', root, timeout=1)

        self.assertIn("You've hit your limit", str(ctx.exception))

    @patch('coder.adapters.run_codex_agent')
    def test_run_agent_zai_uses_api_runtime_even_with_codex_command(
        self,
        codex_mock,
    ) -> None:
        # Test that zai uses API runtime, not codex CLI
        # We patch run_zai_agent inline since it's called by name check in run_agent
        from unittest.mock import patch as unittest_patch
        with unittest_patch('coder.adapters.run_zai_agent') as zai_mock:
            zai_mock.return_value = '{"status":"implemented"}'
            agent = AgentSpec(name='zai', cmd='codex', profile='zai', model='glm-4.7')

            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                out = run_agent(agent, 'prompt', root, timeout=3)

            self.assertEqual(out, '{"status":"implemented"}')
            zai_mock.assert_called_once()
            codex_mock.assert_not_called()

    @patch('coder.adapters.build_env', return_value={'ZAI_API_KEY': 'token'})
    @patch('coder.adapters._openai_request')
    def test_run_zai_agent_retries_after_reasoning_only_response(
        self,
        openai_request_mock,
        build_env_mock,
    ) -> None:
        openai_request_mock.side_effect = [
            (
                '{"choices":[{"finish_reason":"length","message":{"content":"","reasoning_content":"thinking"}}]}'
            ),
            (
                '{"choices":[{"finish_reason":"stop","message":{"content":"{\\"status\\":\\"implemented\\"}"}}]}'
            ),
        ]

        agent = AgentSpec(
            name='zai',
            cmd='python-zai',
            model='glm-4.7',
            provider_base_url='https://api.z.ai/api/coding/paas/v4',
            provider_env_key='ZAI_API_KEY',
        )
        out = run_zai_agent(agent, 'Reply with JSON', timeout=5)

        self.assertEqual(out, '{"status":"implemented"}')
        self.assertEqual(openai_request_mock.call_count, 2)
        self.assertEqual(openai_request_mock.call_args_list[0].args[3], 3)
        self.assertEqual(openai_request_mock.call_args_list[1].args[3], 4)

    @patch('coder.adapters.build_env', return_value={'ZAI_API_KEY': 'token'})
    @patch('coder.adapters._openai_request')
    def test_run_zai_agent_retries_after_incomplete_json_content(
        self,
        openai_request_mock,
        build_env_mock,
    ) -> None:
        openai_request_mock.side_effect = [
            (
                '{"choices":[{"finish_reason":"length","message":{"content":"{\\"loop\\":1,\\"status\\":\\"implemented\\",\\"changes\\":[\\"created README.md\\"],\\"tests\\":[\\"pytest\\"],\\"summary\\":\\"ok\\",\\"notes\\":\\"truncated"}}]}'
            ),
            (
                '{"choices":[{"finish_reason":"stop","message":{"content":"{\\"loop\\":1,\\"status\\":\\"implemented\\",\\"changes\\":[\\"created README.md\\"],\\"tests\\":[\\"pytest\\"],\\"summary\\":\\"ok\\",\\"notes\\":\\"done\\"}"}}]}'
            ),
        ]

        agent = AgentSpec(
            name='zai',
            cmd='python-zai',
            model='glm-4.7',
            execution_mode='api_structured_coder',
            provider_base_url='https://api.z.ai/api/coding/paas/v4',
            provider_env_key='ZAI_API_KEY',
        )
        out = run_zai_agent(agent, 'Reply with JSON', timeout=5)

        self.assertEqual(out, '{"loop":1,"status":"implemented","changes":["created README.md"],"tests":["pytest"],"summary":"ok","notes":"done"}')
        self.assertEqual(openai_request_mock.call_count, 2)
        self.assertEqual(openai_request_mock.call_args_list[0].args[3], 2)
        self.assertEqual(openai_request_mock.call_args_list[1].args[3], 1)

    @patch('coder.adapters.build_env', return_value={'ZAI_API_KEY': 'token'})
    @patch('coder.adapters._openai_request')
    @patch('coder.adapters.time.monotonic')
    def test_run_zai_agent_gives_retry_access_to_remaining_total_budget(
        self,
        monotonic_mock,
        openai_request_mock,
        build_env_mock,
    ) -> None:
        monotonic_mock.side_effect = [100.0, 100.0, 102.0]
        openai_request_mock.side_effect = [
            '{"choices":[{"finish_reason":"length","message":{"content":"","reasoning_content":"thinking"}}]}',
            '{"choices":[{"finish_reason":"stop","message":{"content":"{\\"status\\":\\"implemented\\"}"}}]}',
        ]

        agent = AgentSpec(
            name='zai',
            cmd='python-zai',
            model='glm-4.7',
            execution_mode='api_structured_coder',
            provider_base_url='https://api.z.ai/api/coding/paas/v4',
            provider_env_key='ZAI_API_KEY',
        )
        out = run_zai_agent(agent, 'Reply with JSON', timeout=360)

        self.assertEqual(out, '{"status":"implemented"}')
        self.assertEqual(openai_request_mock.call_count, 2)
        self.assertEqual(openai_request_mock.call_args_list[0].args[3], 300)
        self.assertGreater(openai_request_mock.call_args_list[1].args[3], 108)

    @patch('coder.adapters.build_env', return_value={'ZAI_API_KEY': 'token'})
    @patch('coder.adapters._openai_request')
    def test_run_zai_agent_unwraps_complete_markdown_fenced_json(
        self,
        openai_request_mock,
        build_env_mock,
    ) -> None:
        openai_request_mock.return_value = (
            '{"choices":[{"finish_reason":"stop","message":{"content":"```json\\n{\\"status\\":\\"implemented\\"}\\n```"}}]}'
        )

        agent = AgentSpec(
            name='zai',
            cmd='python-zai',
            model='glm-4.7',
            provider_base_url='https://api.z.ai/api/coding/paas/v4',
            provider_env_key='ZAI_API_KEY',
        )
        out = run_zai_agent(agent, 'Reply with JSON', timeout=5)

        self.assertEqual(out, '{"status":"implemented"}')
        self.assertEqual(openai_request_mock.call_count, 1)

    @patch('coder.adapters.build_env', return_value={'ZAI_API_KEY': 'token'})
    @patch('coder.adapters._openai_request')
    def test_run_zai_agent_retries_after_incomplete_markdown_fenced_json(
        self,
        openai_request_mock,
        build_env_mock,
    ) -> None:
        openai_request_mock.side_effect = [
            (
                '{"choices":[{"finish_reason":"length","message":{"content":"```json\\n{\\"status\\":\\"implemented\\""}}]}'
            ),
            (
                '{"choices":[{"finish_reason":"stop","message":{"content":"{\\"status\\":\\"implemented\\"}"}}]}'
            ),
        ]

        agent = AgentSpec(
            name='zai',
            cmd='python-zai',
            model='glm-4.7',
            provider_base_url='https://api.z.ai/api/coding/paas/v4',
            provider_env_key='ZAI_API_KEY',
        )
        out = run_zai_agent(agent, 'Reply with JSON', timeout=5)

        self.assertEqual(out, '{"status":"implemented"}')
        self.assertEqual(openai_request_mock.call_count, 2)


if __name__ == '__main__':
    import unittest

    unittest.main()
