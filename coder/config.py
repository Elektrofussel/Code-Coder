from __future__ import annotations
import json
from pathlib import Path
BASE = Path.home()/'.coder'
CFG = BASE/'config.json'
LOG = BASE/'runs.log'
STATE = BASE/'state.json'

def ensure():
    BASE.mkdir(parents=True, exist_ok=True)

def load_cfg():
    ensure()
    return json.loads(CFG.read_text()) if CFG.exists() else {}

def save_cfg(cfg: dict):
    ensure()
    CFG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))

def append_log(line: str):
    ensure()
    with LOG.open('a', encoding='utf-8') as f:
        f.write(line.rstrip()+'\n')

def set_state(st: dict):
    ensure()
    STATE.write_text(json.dumps(st, indent=2, ensure_ascii=False))

def get_state():
    ensure()
    return json.loads(STATE.read_text()) if STATE.exists() else {}
