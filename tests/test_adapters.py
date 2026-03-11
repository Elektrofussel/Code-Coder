import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from coder.adapters import AgentSpec, _sanitize_prompt, _timeout_slices, build_cmd, run_agent, run_codex_agent, run_zai_agent


class AdapterHelpersTest(TestCase):
    def test_timeout_slices_split_budget_without_growth(self) -> None:
        self.assertEqual(_timeout_slices(5, 1), [5])
        self.assertEqual(sum(_timeout_slices(180, 3)), 180)
        self.assertEqual(_timeout_slices(180, 3), [90, 54, 36])
        self.assertEqual(sum(_timeout_slices(121, 2)), 121)

    def test_sanitize_prompt_removes_null_bytes(self) -> None:
        self.assertEqual(_sanitize_prompt('abc\x00def'), 'abcdef')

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

    @patch('coder.adapters.run_zai_agent')
    @patch('coder.adapters.run_codex_agent')
    def test_run_agent_zai_uses_api_runtime_even_with_codex_command(
        self,
        codex_mock,
        zai_mock,
    ) -> None:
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
        self.assertEqual(openai_request_mock.call_args_list[1].args[3], 2)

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
