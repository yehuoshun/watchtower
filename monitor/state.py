"""状态读写：state/state.json 随仓库提交，记录每个目标的指纹与快照。"""

from __future__ import annotations

import json
from pathlib import Path

STATE_VERSION = 1


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"version": STATE_VERSION, "targets": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"状态文件损坏: {path}: {exc}") from exc
    if not isinstance(data, dict):
        data = {}
    data.setdefault("version", STATE_VERSION)
    if not isinstance(data.get("targets"), dict):
        data["targets"] = {}
    return data


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
