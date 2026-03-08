from __future__ import annotations
import os, shutil
from .config import load_cfg, save_cfg

def ask(prompt: str, default: str=''):
    p = f"{prompt}" + (f" [{default}]" if default else '') + ': '
    v = input(p).strip()
    return v or default

def run_wizard():
    cfg = load_cfg()
    print('\n=== coder setup --wizard ===')
    workspace = ask('Workspace path', cfg.get('workspace', os.getcwd()))
    print('\nAuth setup (optional now, can do later):')
    claude_cmd = ask('Claude command', cfg.get('agents',{}).get('claude',{}).get('cmd','claude'))
    codex_cmd = ask('Codex command', cfg.get('agents',{}).get('codex',{}).get('cmd','codex'))
    minimax_cmd = ask('MiniMax command', cfg.get('agents',{}).get('minimax',{}).get('cmd','minimax'))
    print('\nRoles:')
    boss = ask('Boss/Planner agent (claude|codex|minimax)', cfg.get('roles',{}).get('boss','claude'))
    coder = ask('Coder agent (claude|codex|minimax)', cfg.get('roles',{}).get('coder','codex'))
    verifier = ask('Verifier agent (claude|codex|minimax)', cfg.get('roles',{}).get('verifier','minimax'))
    cfg.update({
        'workspace': workspace,
        'agents': {
            'claude': {'cmd': claude_cmd, 'available': bool(shutil.which(claude_cmd))},
            'codex': {'cmd': codex_cmd, 'available': bool(shutil.which(codex_cmd))},
            'minimax': {'cmd': minimax_cmd, 'available': bool(shutil.which(minimax_cmd))},
        },
        'roles': {'boss': boss, 'coder': coder, 'verifier': verifier},
    })
    save_cfg(cfg)
    print('\nSaved ~/.coder/config.json')
    print('Tip: coder run --project Projekt.md')
