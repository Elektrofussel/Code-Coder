from __future__ import annotations
import json
from pathlib import Path

BASE = Path.home() / '.coder'
CFG = BASE / 'config.json'
LOG = BASE / 'runs.log'
STATE = BASE / 'state.json'


def ensure() -> None:
    BASE.mkdir(parents=True, exist_ok=True)


def load_cfg() -> dict:
    ensure()
    return json.loads(CFG.read_text(encoding='utf-8')) if CFG.exists() else {}


def save_cfg(cfg: dict) -> None:
    ensure()
    CFG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding='utf-8')


def append_log(line: str) -> None:
    ensure()
    with LOG.open('a', encoding='utf-8') as f:
        f.write(line.rstrip() + '\n')


def set_state(st: dict) -> None:
    ensure()
    STATE.write_text(json.dumps(st, indent=2, ensure_ascii=False), encoding='utf-8')


def get_state() -> dict:
    ensure()
    return json.loads(STATE.read_text(encoding='utf-8')) if STATE.exists() else {}
