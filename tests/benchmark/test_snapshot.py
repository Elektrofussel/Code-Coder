from unittest.mock import MagicMock, patch

from coder.benchmark.snapshot import get_benchmark_snapshot


class TestBenchmarkSnapshot:
    @patch('coder.benchmark.snapshot.get_active_config')
    def test_snapshot_includes_roles_and_agents(self, mock_get_active_config):
        mock_config = MagicMock()
        mock_config.profile = 'test-profile'
        mock_config.active_roles = ['Coder', 'Verifier']
        mock_config.active_agents = ['zai', 'xyz']
        mock_config.source = 'test-config-file.json'

        mock_get_active_config.return_value = mock_config

        snapshot = get_benchmark_snapshot()

        assert snapshot['profile'] == 'test-profile'
        assert snapshot['active_roles'] == ['Coder', 'Verifier']
        assert snapshot['active_agents'] == ['zai', 'xyz']
        assert snapshot['metadata']['config_source'] == 'test-config-file.json'
        assert 'Benchmark snapshot' in snapshot['metadata']['description']
