"""音频输出目录里的轻量状态文件（.audio_state.json）。

用途：记录「当前磁盘上的 preview / midi / cover 是根据哪一版 project 生成的」，
这样 export_package 可以在工程被修改后自动判断哪些产物过期并补生成，
而不必无条件重渲染（重渲染一次 60 秒歌曲要几秒）。

该文件是内部缓存：不进入 package.zip，也不出现在对用户的文件清单里。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

STATE_FILE = ".audio_state.json"


def read_state(out_dir) -> dict:
    """读取状态；任何异常都视为「没有状态」。"""
    path = Path(out_dir) / STATE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def update_state(out_dir, **updates) -> dict:
    """合并写入状态（原子替换，失败静默——状态只是缓存，不影响正确性）。"""
    path = Path(out_dir) / STATE_FILE
    state = read_state(out_dir)
    state.update(updates)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass
    return state
