import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from coder.adapters import AgentSpec, run_codex_agent


class AdapterHelpersTest(TestCase):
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
