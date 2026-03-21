import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch


class EndToEndFlowTest(TestCase):
    def test_init_and_run_multi_loop_handoffs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_root = Path(tmp) / 'demo'
            project_root.mkdir(parents=True, exist_ok=True)
            project_file = project_root / 'Projekt.md'
            project_file.write_text('Baue eine kleine Demo-App.', encoding='utf-8')

            cfg = {
                'workspace': str(project_root),
                'lastProjectRoot': str(project_root),
                'lastProjectFile': str(project_file),
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'fallbacks': {'coder': 'zai'},
                'agents': {
                    'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6', 'oauthReady': True, 'available': True},
                    'codex': {'cmd': 'codex', 'model': '', 'oauthReady': True, 'available': True},
                    'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.1', 'oauthReady': True, 'available': True},
                    'zai': {'cmd': 'codex', 'model': 'glm-4.7', 'oauthReady': True, 'available': True},
                },
            }

            prompts: list[str] = []
            dispatch_count = {'value': 0}

            def fake_run_agent(agent, prompt, workdir, timeout=600):
                prompts.append(prompt)
                text = str(prompt)
                if '# DU BIST DER BOSS/ORCHESTRATOR' in text:
                    return json.dumps({
                        'summary': 'Plan erstellt',
                        'project_name': 'demo',
                        'structure': ['src', 'README.md'],
                        'plan_steps': [{'id': 'S1', 'title': 'Erste Version bauen', 'goal': 'Grundgerüst erstellen'}],
                        'init_commands': [],
                    })
                if '# LOOP 1 - BOSS DISPATCH' in text:
                    dispatch_count['value'] = 1
                    return json.dumps({
                        'loop': 1,
                        'status': 'dispatch',
                        'summary': 'Erste Implementierung',
                        'goal': 'README und App-Datei anlegen',
                        'coder_prompt': 'Erstelle README.md und src/app.txt',
                        'verifier_focus': ['README vorhanden', 'src/app.txt vorhanden'],
                        'done_when': ['README.md existiert', 'src/app.txt existiert'],
                        'notes': '',
                    })
                if '# LOOP 2 - BOSS DISPATCH' in text:
                    dispatch_count['value'] = 2
                    self.assertIn('README ergänzen', text)
                    return json.dumps({
                        'loop': 2,
                        'status': 'dispatch',
                        'summary': 'Offene Fixes schließen',
                        'goal': 'README verbessern',
                        'coder_prompt': 'Ergänze README.md um Installationshinweis',
                        'verifier_focus': ['Installationshinweis vorhanden'],
                        'done_when': ['README.md enthält Installation'],
                        'notes': '',
                    })
                if '# LOOP 1 - CODER EXECUTION' in text:
                    (workdir / 'src').mkdir(exist_ok=True)
                    (workdir / 'README.md').write_text('Demo\n', encoding='utf-8')
                    (workdir / 'src' / 'app.txt').write_text('hello\n', encoding='utf-8')
                    return json.dumps({
                        'loop': 1,
                        'status': 'implemented',
                        'changes': ['README.md: erstellt', 'src/app.txt: erstellt'],
                        'tests': ['none'],
                        'summary': 'Basisdateien erstellt',
                        'notes': '',
                    })
                if '# LOOP 2 - CODER EXECUTION' in text:
                    readme = workdir / 'README.md'
                    readme.write_text(readme.read_text(encoding='utf-8') + '\nInstallation: npm install\n', encoding='utf-8')
                    return json.dumps({
                        'loop': 2,
                        'status': 'implemented',
                        'changes': ['README.md: Installation ergänzt'],
                        'tests': ['none'],
                        'summary': 'README nachgebessert',
                        'notes': '',
                    })
                if '# LOOP 1 - VERIFIER REVIEW' in text:
                    return json.dumps({
                        'loop': 1,
                        'status': 'needs_fix',
                        'must_fix': ['README ergänzen'],
                        'findings': ['Installationshinweis fehlt'],
                        'risk_level': 'medium',
                        'summary': 'README zu knapp',
                    })
                if '# LOOP 2 - VERIFIER REVIEW' in text:
                    return json.dumps({
                        'loop': 2,
                        'status': 'accepted',
                        'must_fix': [],
                        'findings': [],
                        'risk_level': 'low',
                        'summary': 'Akzeptiert',
                    })
                if '# LOOP 1 - BOSS REVIEW' in text:
                    return json.dumps({
                        'loop': 1,
                        'status': 'done',
                        'summary': 'Sieht fertig aus',
                        'decision': 'done',
                        'changes_required': [],
                        'next_goal': '',
                        'notes': '',
                    })
                if '# LOOP 2 - BOSS REVIEW' in text:
                    return json.dumps({
                        'loop': 2,
                        'status': 'done',
                        'summary': 'Projekt abgeschlossen',
                        'decision': 'done',
                        'changes_required': [],
                        'next_goal': '',
                        'notes': '',
                    })
                raise AssertionError(f'Unexpected prompt:\n{text[:400]}')

            with patch('coder.orchestrator._ensure_cc_gate'), \
                patch('coder.orchestrator.load_cfg', side_effect=lambda: cfg), \
                patch('coder.orchestrator.save_cfg', side_effect=lambda new_cfg: cfg.update(new_cfg)), \
                patch('coder.orchestrator.set_state'), \
                patch('coder.orchestrator.append_log'), \
                patch('coder.orchestrator.open_boss_live'), \
                patch('coder.orchestrator.run_agent', side_effect=fake_run_agent):
                from coder.orchestrator import init_project, run

                init_project(str(project_file), no_agents=False, live=False)
                run(str(project_file), max_loops=2, no_agents=False, live=False)

            self.assertTrue((project_root / '.coder' / 'boss_init.json').exists())
            self.assertTrue((project_root / '.coder' / 'codex_handoff_1.md').exists())
            self.assertTrue((project_root / '.coder' / 'minimax_handoff_1.md').exists())
            self.assertTrue((project_root / '.coder' / 'claude_handoff_1.md').exists())

            review_one = json.loads((project_root / '.coder' / 'boss_review_1.json').read_text(encoding='utf-8'))
            review_two = json.loads((project_root / '.coder' / 'boss_review_2.json').read_text(encoding='utf-8'))
            self.assertEqual(review_one['status'], 'continue')
            self.assertEqual(review_two['status'], 'done')

            loop_state = json.loads((project_root / '.coder' / 'loop_state.json').read_text(encoding='utf-8'))
            self.assertEqual(loop_state['last_loop'], 2)
            self.assertEqual(loop_state['pending_items'], [])
            self.assertEqual(loop_state['history'][-1]['review_status'], 'done')
            self.assertEqual(dispatch_count['value'], 2)

    def test_run_auto_recovers_blocked_boss_review_inline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_root = Path(tmp) / 'demo'
            project_root.mkdir(parents=True, exist_ok=True)
            project_file = project_root / 'Projekt.md'
            project_file.write_text('Baue eine kleine Demo-App.', encoding='utf-8')

            cfg = {
                'workspace': str(project_root),
                'lastProjectRoot': str(project_root),
                'lastProjectFile': str(project_file),
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'fallbacks': {'coder': 'zai'},
                'agents': {
                    'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6', 'oauthReady': True, 'available': True},
                    'codex': {'cmd': 'codex', 'model': '', 'oauthReady': True, 'available': True},
                    'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.1', 'oauthReady': True, 'available': True},
                    'zai': {'cmd': 'codex', 'model': 'glm-4.7', 'oauthReady': True, 'available': True},
                },
            }

            review_calls = {'value': 0}

            def fake_run_agent(agent, prompt, workdir, timeout=600):
                text = str(prompt)
                if '# DU BIST DER BOSS/ORCHESTRATOR' in text:
                    return json.dumps({
                        'summary': 'Plan erstellt',
                        'project_name': 'demo',
                        'structure': ['src', 'README.md'],
                        'plan_steps': [{'id': 'S1', 'title': 'Erste Version bauen', 'goal': 'Grundgerüst erstellen'}],
                        'init_commands': [],
                    })
                if '# LOOP 1 - BOSS DISPATCH' in text:
                    return json.dumps({
                        'loop': 1,
                        'status': 'dispatch',
                        'summary': 'Erste Implementierung',
                        'goal': 'README und App-Datei anlegen',
                        'coder_prompt': 'Erstelle README.md und src/app.txt',
                        'verifier_focus': ['README vorhanden', 'src/app.txt vorhanden'],
                        'done_when': ['README.md existiert', 'src/app.txt existiert'],
                        'notes': '',
                    })
                if '# LOOP 1 - CODER EXECUTION' in text:
                    (workdir / 'src').mkdir(exist_ok=True)
                    (workdir / 'README.md').write_text('Demo\n', encoding='utf-8')
                    (workdir / 'src' / 'app.txt').write_text('hello\n', encoding='utf-8')
                    return json.dumps({
                        'loop': 1,
                        'status': 'implemented',
                        'changes': ['README.md: erstellt', 'src/app.txt: erstellt'],
                        'tests': ['none'],
                        'summary': 'Basisdateien erstellt',
                        'notes': '',
                    })
                if '# LOOP 1 - VERIFIER REVIEW' in text:
                    return json.dumps({
                        'loop': 1,
                        'status': 'accepted',
                        'must_fix': [],
                        'findings': [],
                        'risk_level': 'low',
                        'summary': 'Akzeptiert',
                    })
                if '# LOOP 1 - BOSS REVIEW' in text:
                    review_calls['value'] += 1
                    if review_calls['value'] == 1:
                        return json.dumps({
                            'loop': 1,
                            'status': 'blocked',
                            'summary': 'Boss-Review braucht Retry',
                            'decision': 'blocked',
                            'changes_required': [],
                            'next_goal': '',
                            'notes': 'Temporärer Boss-Blocker',
                        })
                    return json.dumps({
                        'loop': 1,
                        'status': 'done',
                        'summary': 'Projekt abgeschlossen',
                        'decision': 'done',
                        'changes_required': [],
                        'next_goal': '',
                        'notes': '',
                    })
                raise AssertionError(f'Unexpected prompt:\n{text[:400]}')

            with patch('coder.orchestrator._ensure_cc_gate'), \
                patch('coder.orchestrator.load_cfg', side_effect=lambda: cfg), \
                patch('coder.orchestrator.save_cfg', side_effect=lambda new_cfg: cfg.update(new_cfg)), \
                patch('coder.orchestrator.set_state'), \
                patch('coder.orchestrator.append_log'), \
                patch('coder.orchestrator.open_boss_live'), \
                patch('coder.orchestrator.run_agent', side_effect=fake_run_agent):
                from coder.orchestrator import init_project, run

                init_project(str(project_file), no_agents=False, live=False)
                run(str(project_file), max_loops=1, no_agents=False, live=False)

            review_one = json.loads((project_root / '.coder' / 'boss_review_1.json').read_text(encoding='utf-8'))
            self.assertEqual(review_one['status'], 'done')
            self.assertEqual(review_calls['value'], 2)

            protocol = (project_root / 'Projekt-Plan.md').read_text(encoding='utf-8')
            self.assertIn('loop-1-auto-recover', protocol)

            recovery = json.loads((project_root / '.coder' / 'recovery_history.json').read_text(encoding='utf-8'))
            actions = [str(event.get('action') or '') for event in recovery.get('events') or []]
            self.assertIn('auto_retry', actions)

    def test_run_skips_real_verifier_call_when_coder_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_root = Path(tmp) / 'demo'
            project_root.mkdir(parents=True, exist_ok=True)
            project_file = project_root / 'Projekt.md'
            project_file.write_text('Erstelle einen append-only Analyse-Eintrag.', encoding='utf-8')

            cfg = {
                'workspace': str(project_root),
                'lastProjectRoot': str(project_root),
                'lastProjectFile': str(project_file),
                'roles': {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
                'fallbacks': {},
                'agents': {
                    'codex': {'cmd': 'codex', 'model': '', 'oauthReady': True, 'available': True},
                    'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.1', 'oauthReady': True, 'available': True},
                    'zai': {'cmd': 'codex', 'model': 'glm-4.7', 'oauthReady': True, 'available': True},
                },
            }

            verifier_called = {'value': 0}

            def fake_run_agent(agent, prompt, workdir, timeout=600):
                text = str(prompt)
                if '# DU BIST DER BOSS/ORCHESTRATOR' in text:
                    return json.dumps({
                        'summary': 'Plan erstellt',
                        'project_name': 'demo',
                        'structure': ['Projekt-Plan.md'],
                        'plan_steps': [{'id': 'S1', 'title': 'Analyse', 'goal': 'Append-only Eintrag ergaenzen'}],
                        'init_commands': [],
                    })
                if '# LOOP 1 - BOSS DISPATCH' in text:
                    return json.dumps({
                        'loop': 1,
                        'status': 'dispatch',
                        'summary': 'Analyse protokollieren',
                        'goal': 'Append-only Eintrag in Projekt-Plan.md',
                        'coder_prompt': 'Ergaenze Projekt-Plan.md um einen Analyseblock am Ende.',
                        'verifier_focus': ['Projekt-Plan.md wurde nur angehaengt'],
                        'done_when': ['Projekt-Plan.md hat einen neuen Append-only Block'],
                        'notes': '',
                    })
                if '# LOOP 1 - API CODER EXECUTION' in text:
                    return json.dumps({
                        'loop': 1,
                        'status': 'implemented',
                        'changes': ['Projekt-Plan.md: Analyse ergaenzt'],
                        'tests': [],
                        'summary': 'Analyse notiert',
                        'notes': 'Patch konnte nicht angewendet werden.',
                        'file_patches': [{'path': 'Projekt-Plan.md', 'search': 'nicht vorhanden', 'replace': 'ersetzt'}],
                    })
                if '# LOOP 1 - VERIFIER REVIEW' in text:
                    verifier_called['value'] += 1
                    raise AssertionError('Verifier sollte bei blockiertem Coder nicht real aufgerufen werden')
                if '# LOOP 1 - BOSS REVIEW' in text:
                    self.assertIn('Verifier uebersprungen, weil der Coder technisch blockiert war', text)
                    return json.dumps({
                        'loop': 1,
                        'status': 'continue',
                        'summary': 'Coder-Blocker erkannt',
                        'decision': 'continue',
                        'changes_required': ['Append-only Dateioperation berichtigen'],
                        'next_goal': 'Nutze file_appends statt fehlerhaftem Patch',
                        'notes': '',
                    })
                raise AssertionError(f'Unexpected prompt:\n{text[:400]}')

            with patch('coder.orchestrator._ensure_cc_gate'), \
                patch('coder.orchestrator.load_cfg', side_effect=lambda: cfg), \
                patch('coder.orchestrator.save_cfg', side_effect=lambda new_cfg: cfg.update(new_cfg)), \
                patch('coder.orchestrator.set_state'), \
                patch('coder.orchestrator.append_log'), \
                patch('coder.orchestrator.open_boss_live'), \
                patch('coder.orchestrator.run_agent', side_effect=fake_run_agent):
                from coder.orchestrator import init_project, run

                init_project(str(project_file), no_agents=False, live=False)
                run(str(project_file), max_loops=1, no_agents=False, live=False)

            self.assertEqual(verifier_called['value'], 0)
            verifier = json.loads((project_root / '.coder' / 'verifier_loop_1.json').read_text(encoding='utf-8'))
            self.assertEqual(verifier['status'], 'blocked')
            self.assertIn('Verifier uebersprungen', verifier['summary'])

    def test_run_normalizes_missing_coder_json_to_blocked_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_root = Path(tmp) / 'demo'
            project_root.mkdir(parents=True, exist_ok=True)
            project_file = project_root / 'Projekt.md'
            project_file.write_text('Erstelle eine Benchmark-Konfigdatei.', encoding='utf-8')

            cfg = {
                'workspace': str(project_root),
                'lastProjectRoot': str(project_root),
                'lastProjectFile': str(project_file),
                'roles': {'boss': 'codex', 'coder': 'zai', 'verifier': 'minimax'},
                'fallbacks': {},
                'agents': {
                    'codex': {'cmd': 'codex', 'model': '', 'oauthReady': True, 'available': True},
                    'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.1', 'oauthReady': True, 'available': True},
                    'zai': {'cmd': 'codex', 'model': 'glm-4.7', 'oauthReady': True, 'available': True},
                },
            }

            verifier_called = {'value': 0}

            def fake_run_agent(agent, prompt, workdir, timeout=600):
                text = str(prompt)
                if '# DU BIST DER BOSS/ORCHESTRATOR' in text:
                    return json.dumps({
                        'summary': 'Plan erstellt',
                        'project_name': 'demo',
                        'structure': ['README.md'],
                        'plan_steps': [{'id': 'S1', 'title': 'Benchmark', 'goal': 'Neue Datei anlegen'}],
                        'init_commands': [],
                    })
                if '# LOOP 1 - BOSS DISPATCH' in text:
                    return json.dumps({
                        'loop': 1,
                        'status': 'dispatch',
                        'summary': 'Neue Benchmark-Datei vorbereiten',
                        'goal': 'Benchmark-Konfigdatei anlegen',
                        'coder_prompt': 'Erstelle eine Benchmark-Konfigdatei.',
                        'verifier_focus': ['Datei vorhanden'],
                        'done_when': ['Datei vorhanden'],
                        'notes': '',
                    })
                if '# LOOP 1 - API CODER EXECUTION' in text:
                    raise RuntimeError('Agent zai failed: timed out after 81 seconds')
                if '# LOOP 1 - VERIFIER REVIEW' in text:
                    verifier_called['value'] += 1
                    raise AssertionError('Verifier sollte bei fehlendem Coder-JSON nicht real aufgerufen werden')
                if '# LOOP 1 - BOSS REVIEW' in text:
                    self.assertIn('Coder konnte kein verlässliches Ergebnis liefern', text)
                    return json.dumps({
                        'loop': 1,
                        'status': 'continue',
                        'summary': 'Coder-Timeout erkannt',
                        'decision': 'continue',
                        'changes_required': ['Coder erneut mit kleinerem Paket fahren'],
                        'next_goal': 'Kleineres Paket dispatchen',
                        'notes': '',
                    })
                raise AssertionError(f'Unexpected prompt:\n{text[:400]}')

            with patch('coder.orchestrator._ensure_cc_gate'), \
                patch('coder.orchestrator.load_cfg', side_effect=lambda: cfg), \
                patch('coder.orchestrator.save_cfg', side_effect=lambda new_cfg: cfg.update(new_cfg)), \
                patch('coder.orchestrator.set_state'), \
                patch('coder.orchestrator.append_log'), \
                patch('coder.orchestrator.open_boss_live'), \
                patch('coder.orchestrator.run_agent', side_effect=fake_run_agent):
                from coder.orchestrator import init_project, run

                init_project(str(project_file), no_agents=False, live=False)
                run(str(project_file), max_loops=1, no_agents=False, live=False)

            self.assertEqual(verifier_called['value'], 0)
            coder = json.loads((project_root / '.coder' / 'coder_loop_1.json').read_text(encoding='utf-8'))
            verifier = json.loads((project_root / '.coder' / 'verifier_loop_1.json').read_text(encoding='utf-8'))
            self.assertEqual(coder['status'], 'blocked')
            self.assertIn('timed out after 81 seconds', coder['summary'])
            self.assertEqual(verifier['status'], 'blocked')

    def test_run_applies_pause_request_on_safe_stage_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_root = Path(tmp) / 'demo'
            project_root.mkdir(parents=True, exist_ok=True)
            project_file = project_root / 'Projekt.md'
            project_file.write_text('Baue eine kleine Demo-App.', encoding='utf-8')

            cfg = {
                'workspace': str(project_root),
                'lastProjectRoot': str(project_root),
                'lastProjectFile': str(project_file),
                'roles': {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'},
                'fallbacks': {'coder': 'zai'},
                'agents': {
                    'claude': {'cmd': 'claude', 'model': 'claude-opus-4-6', 'oauthReady': True, 'available': True},
                    'codex': {'cmd': 'codex', 'model': '', 'oauthReady': True, 'available': True},
                    'minimax': {'cmd': 'claude', 'model': 'MiniMax-M2.1', 'oauthReady': True, 'available': True},
                    'zai': {'cmd': 'codex', 'model': 'glm-4.7', 'oauthReady': True, 'available': True},
                },
            }

            def fake_run_agent(agent, prompt, workdir, timeout=600):
                text = str(prompt)
                if '# DU BIST DER BOSS/ORCHESTRATOR' in text:
                    return json.dumps({
                        'summary': 'Plan erstellt',
                        'project_name': 'demo',
                        'structure': ['src', 'README.md'],
                        'plan_steps': [{'id': 'S1', 'title': 'Erste Version bauen', 'goal': 'Grundgerüst erstellen'}],
                        'init_commands': [],
                    })
                if '# LOOP 1 - BOSS DISPATCH' in text:
                    return json.dumps({
                        'loop': 1,
                        'status': 'dispatch',
                        'summary': 'Erste Implementierung',
                        'goal': 'README und App-Datei anlegen',
                        'coder_prompt': 'Erstelle README.md und src/app.txt',
                        'verifier_focus': ['README vorhanden', 'src/app.txt vorhanden'],
                        'done_when': ['README.md existiert', 'src/app.txt existiert'],
                        'notes': '',
                    })
                if '# LOOP 1 - CODER EXECUTION' in text:
                    from coder.orchestrator import request_pause_run
                    (workdir / 'src').mkdir(exist_ok=True)
                    (workdir / 'README.md').write_text('Demo\n', encoding='utf-8')
                    (workdir / 'src' / 'app.txt').write_text('hello\n', encoding='utf-8')
                    request_pause_run(workdir, reason='Testpause', requested_by='test')
                    return json.dumps({
                        'loop': 1,
                        'status': 'implemented',
                        'changes': ['README.md: erstellt', 'src/app.txt: erstellt'],
                        'tests': ['none'],
                        'summary': 'Basisdateien erstellt',
                        'notes': '',
                    })
                raise AssertionError(f'Unexpected prompt:\n{text[:400]}')

            with patch('coder.orchestrator._ensure_cc_gate'), \
                patch('coder.orchestrator.load_cfg', side_effect=lambda: cfg), \
                patch('coder.orchestrator.save_cfg', side_effect=lambda new_cfg: cfg.update(new_cfg)), \
                patch('coder.orchestrator.open_boss_live'), \
                patch('coder.orchestrator.append_log'), \
                patch('coder.orchestrator.run_agent', side_effect=fake_run_agent):
                from coder.orchestrator import init_project, load_current_run, load_pause_request_state, run

                init_project(str(project_file), no_agents=False, live=False)
                run(str(project_file), max_loops=1, no_agents=False, live=False)
                current = load_current_run(project_root)
                pause_state = load_pause_request_state(project_root)

            self.assertEqual(current['status'], 'paused')
            self.assertEqual(current['pauseReason'], 'Testpause')
            self.assertFalse(pause_state['requestedAt'])
            self.assertFalse((project_root / '.coder' / 'verifier_loop_1.json').exists())
            protocol = (project_root / 'Projekt-Plan.md').read_text(encoding='utf-8')
            self.assertIn('run-paused', protocol)


if __name__ == '__main__':
    import unittest

    unittest.main()
