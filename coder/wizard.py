from __future__ import annotations
import os
from pathlib import Path
from .config import load_cfg, save_cfg
from .adapters import is_available, login_hint


def ask(prompt: str, default: str = '') -> str:
    p = f"{prompt}" + (f" [{default}]" if default else '') + ': '
    v = input(p).strip()
    return v or default


def run_wizard() -> None:
    cfg = load_cfg()
    print('\n=== coder setup --wizard ===')
    workspace = ask('Workspace path', cfg.get('workspace', os.getcwd()))

    print('\nCommands:')
    claude_cmd = ask('Claude command', cfg.get('agents', {}).get('claude', {}).get('cmd', 'claude'))
    codex_cmd = ask('Codex command', cfg.get('agents', {}).get('codex', {}).get('cmd', 'codex'))
    minimax_cmd = ask('MiniMax command', cfg.get('agents', {}).get('minimax', {}).get('cmd', 'minimax'))

    print('\nYOLO Flags (für Boss Live-CLI & noninteractive Aufrufe):')
    claude_yolo = ask('Claude YOLO flags', cfg.get('agents', {}).get('claude', {}).get('yoloFlags', ''))
    codex_yolo = ask('Codex YOLO flags', cfg.get('agents', {}).get('codex', {}).get('yoloFlags', '--yolo'))
    minimax_yolo = ask('MiniMax YOLO flags', cfg.get('agents', {}).get('minimax', {}).get('yoloFlags', ''))

    print('\nRoles:')
    boss = ask('Boss/Planner (claude|codex|minimax)', cfg.get('roles', {}).get('boss', 'claude'))
    coder = ask('Coder (claude|codex|minimax)', cfg.get('roles', {}).get('coder', 'codex'))
    verifier = ask('Verifier (claude|codex|minimax)', cfg.get('roles', {}).get('verifier', 'minimax'))

    agents = {
        'claude': {'cmd': claude_cmd, 'yoloFlags': claude_yolo, 'available': is_available(claude_cmd), 'loginHint': login_hint('claude', claude_cmd)},
        'codex': {'cmd': codex_cmd, 'yoloFlags': codex_yolo, 'available': is_available(codex_cmd), 'loginHint': login_hint('codex', codex_cmd)},
        'minimax': {'cmd': minimax_cmd, 'yoloFlags': minimax_yolo, 'available': is_available(minimax_cmd), 'loginHint': login_hint('minimax', minimax_cmd)},
    }

    cfg.update({'workspace': str(Path(workspace).expanduser()), 'agents': agents, 'roles': {'boss': boss, 'coder': coder, 'verifier': verifier}})
    save_cfg(cfg)

    print('\nGespeichert: ~/.coder/config.json')
    print('Login-Hinweise:')
    for k, v in agents.items():
        print(f"- {k}: {'OK' if v['available'] else 'MISSING'} | {v['loginHint']} | yolo='{v['yoloFlags']}'")
    print('\nWeiter mit: coder init Projekt.md')
