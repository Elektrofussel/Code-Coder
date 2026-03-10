import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from coder.adapters import AgentSpec, build_cmd, run_codex_agent


class AdapterHelpersTest(TestCase):
    def test_build_cmd_keeps_claude_bypass_flags_and_system_prompt_file(self) -> None:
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
            )
            cmd = build_cmd(agent)

        self.assertIn('--dangerously-skip-permissions', cmd)
        self.assertIn('--permission-mode', cmd)
        self.assertIn('bypassPermissions', cmd)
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


if __name__ == '__main__':
    import unittest

    unittest.main()
