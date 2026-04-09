"""Tests for refined orchestrator state model.

These tests cover the canonical state transitions and
integration with the WebUI and Supervisor.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from coder.orchestrator_status import (
    OrchestratorState,
    normalize_state,
    is_valid_transition,
    get_state_metadata,
    determine_state_from_runtime,
    CONTROLLABLE_STATES,
    ACTIVE_STATES,
    RESUMABLE_STATES,
)


class OrchestratorStateModelTest(unittest.TestCase):
    """Tests for the canonical state model."""

    def test_normalize_state_basic(self) -> None:
        """Test basic state normalization."""
        self.assertEqual(normalize_state("running"), OrchestratorState.RUNNING)
        self.assertEqual(normalize_state("RUNNING"), OrchestratorState.RUNNING)
        self.assertEqual(normalize_state(" Running "), OrchestratorState.RUNNING)

    def test_normalize_state_variants(self) -> None:
        """Test various status string variants."""
        # Running variants
        self.assertEqual(normalize_state("dispatch"), OrchestratorState.RUNNING)
        self.assertEqual(normalize_state("warmup"), OrchestratorState.STARTING)
        
        # Terminal variants
        self.assertEqual(normalize_state("finished"), OrchestratorState.COMPLETED)
        self.assertEqual(normalize_state("done"), OrchestratorState.COMPLETED)
        self.assertEqual(normalize_state("stopped"), OrchestratorState.IDLE)

    def test_normalize_state_empty(self) -> None:
        """Test empty/None input."""
        self.assertEqual(normalize_state(None), OrchestratorState.IDLE)
        self.assertEqual(normalize_state(""), OrchestratorState.IDLE)
        self.assertEqual(normalize_state("  "), OrchestratorState.IDLE)

    def test_normalize_state_unknown(self) -> None:
        """Test unknown status defaults to idle."""
        self.assertEqual(normalize_state("unknown_status"), OrchestratorState.IDLE)
        self.assertEqual(normalize_state("random"), OrchestratorState.IDLE)


class StateTransitionTest(unittest.TestCase):
    """Tests for valid state transitions."""

    def test_idle_to_starting(self) -> None:
        """Can transition from idle to starting."""
        self.assertTrue(is_valid_transition(
            OrchestratorState.IDLE, 
            OrchestratorState.STARTING
        ))

    def test_running_to_paused(self) -> None:
        """Can pause a running run."""
        self.assertTrue(is_valid_transition(
            OrchestratorState.RUNNING,
            OrchestratorState.PAUSED
        ))

    def test_paused_to_running(self) -> None:
        """Can resume a paused run."""
        self.assertTrue(is_valid_transition(
            OrchestratorState.PAUSED,
            OrchestratorState.RUNNING
        ))

    def test_running_to_completed(self) -> None:
        """Can complete a running run."""
        self.assertTrue(is_valid_transition(
            OrchestratorState.RUNNING,
            OrchestratorState.COMPLETED
        ))

    def test_terminal_states_no_auto_transition(self) -> None:
        """Terminal states don't auto-transition."""
        # From completed, can only go to idle (reset)
        self.assertFalse(is_valid_transition(
            OrchestratorState.COMPLETED,
            OrchestratorState.RUNNING
        ))
        self.assertTrue(is_valid_transition(
            OrchestratorState.COMPLETED,
            OrchestratorState.IDLE
        ))

    def test_same_state_is_valid(self) -> None:
        """Staying in the same state is always valid."""
        for state in OrchestratorState:
            self.assertTrue(is_valid_transition(state, state))


class StateMetadataTest(unittest.TestCase):
    """Tests for state metadata."""

    def test_running_metadata(self) -> None:
        """Running state has correct metadata."""
        meta = get_state_metadata(OrchestratorState.RUNNING)
        
        self.assertEqual(meta['label'], 'Aktiv')
        self.assertEqual(meta['color'], 'green')
        self.assertTrue(meta['canStop'])
        self.assertTrue(meta['canPause'])
        self.assertFalse(meta['canStart'])
        self.assertFalse(meta['canResume'])

    def test_paused_metadata(self) -> None:
        """Paused state has correct metadata."""
        meta = get_state_metadata(OrchestratorState.PAUSED)
        
        self.assertEqual(meta['label'], 'Pausiert')
        self.assertEqual(meta['color'], 'yellow')
        self.assertFalse(meta['canPause'])
        self.assertTrue(meta['canResume'])
        self.assertTrue(meta['canStop'])

    def test_failed_metadata(self) -> None:
        """Failed state has correct metadata."""
        meta = get_state_metadata(OrchestratorState.FAILED)
        
        self.assertEqual(meta['label'], 'Fehlgeschlagen')
        self.assertEqual(meta['color'], 'red')
        self.assertTrue(meta['canStart'])
        self.assertTrue(meta['canResume'])


class StateDeterminationTest(unittest.TestCase):
    """Tests for determining state from runtime info."""

    def test_determine_idle_no_runtime(self) -> None:
        """No runtime info means idle."""
        state = determine_state_from_runtime(None, None, False)
        self.assertEqual(state, OrchestratorState.IDLE)

    def test_determine_running_from_process(self) -> None:
        """Active process means running."""
        run_meta = {'status': 'running'}
        state = determine_state_from_runtime(run_meta, {}, True)
        self.assertEqual(state, OrchestratorState.RUNNING)

    def test_determine_starting(self) -> None:
        """Starting status is recognized."""
        run_meta = {'status': 'starting'}
        state = determine_state_from_runtime(run_meta, {}, True)
        self.assertEqual(state, OrchestratorState.STARTING)

    def test_determine_paused_explicit(self) -> None:
        """Explicit paused status."""
        run_meta = {'status': 'paused'}
        state = determine_state_from_runtime(run_meta, {}, False)
        self.assertEqual(state, OrchestratorState.PAUSED)

    def test_determine_resumeable_from_supervisor(self) -> None:
        """Resumeable from supervisor resume info."""
        run_meta = {}
        supervisor = {
            'resume': {'resumeable': True}
        }
        state = determine_state_from_runtime(run_meta, supervisor, False)
        self.assertEqual(state, OrchestratorState.RESUMABLE)

    def test_determine_recovering(self) -> None:
        """Recovering status from supervisor."""
        run_meta = {}
        supervisor = {
            'resume': {'resumeable': True},
            'state': {'status': 'recovering'}
        }
        state = determine_state_from_runtime(run_meta, supervisor, False)
        self.assertEqual(state, OrchestratorState.RECOVERING)

    def test_determine_from_actors(self) -> None:
        """Determine state from actor states."""
        run_meta = {}
        supervisor = {
            'actors': {
                'coder': {'status': 'running'},
                'verifier': {'status': 'idle'},
            }
        }
        state = determine_state_from_runtime(run_meta, supervisor, False)
        self.assertEqual(state, OrchestratorState.RUNNING)


class StateSetsTest(unittest.TestCase):
    """Tests for predefined state sets."""

    def test_controllable_states(self) -> None:
        """Controllable states are correct."""
        expected = {
            OrchestratorState.STARTING,
            OrchestratorState.RUNNING,
            OrchestratorState.RECOVERING,
        }
        self.assertEqual(CONTROLLABLE_STATES, expected)

    def test_active_states(self) -> None:
        """Active states are correct."""
        expected = {
            OrchestratorState.STARTING,
            OrchestratorState.RUNNING,
            OrchestratorState.STOPPING,
            OrchestratorState.RECOVERING,
        }
        self.assertEqual(ACTIVE_STATES, expected)

    def test_resumable_states(self) -> None:
        """Resumable states are correct."""
        expected = {
            OrchestratorState.PAUSED,
            OrchestratorState.RESUMABLE,
        }
        self.assertEqual(RESUMABLE_STATES, expected)


class StateIntegrationTest(unittest.TestCase):
    """Integration tests for state model with actual components."""

    def test_state_with_runtime_error(self) -> None:
        """State correctly identifies failed runs."""
        run_meta = {
            'status': 'error',
            'lastError': 'Connection timeout',
        }
        state = determine_state_from_runtime(run_meta, {}, False)
        self.assertEqual(state, OrchestratorState.FAILED)

    def test_state_with_completed_review(self) -> None:
        """State correctly identifies completed runs."""
        run_meta = {
            'status': 'finished',
        }
        supervisor = {
            'resume': {
                'lastReviewStatus': 'done',
                'safePoint': 'after_review',
            }
        }
        state = determine_state_from_runtime(run_meta, supervisor, False)
        self.assertEqual(state, OrchestratorState.COMPLETED)

    def test_metadata_for_all_states(self) -> None:
        """All states have metadata."""
        for state in OrchestratorState:
            meta = get_state_metadata(state)
            self.assertIn('label', meta)
            self.assertIn('color', meta)
            self.assertIn('icon', meta)
            self.assertIn('canStart', meta)
            self.assertIn('canStop', meta)
            self.assertIn('canPause', meta)
            self.assertIn('canResume', meta)


if __name__ == '__main__':
    unittest.main()
