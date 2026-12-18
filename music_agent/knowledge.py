"""音乐知识数据访问层。

负责读取 `data/` 下的三份知识数据，并对外提供**深拷贝**结果，避免调用方
无意间改到全局缓存：

- `data/styles.json`     8 个曲风知识卡 + 引擎用 music 参数
- `data/instruments.json` 25 件乐器
- `data/lexicon.json`     音乐小课堂词条 + 音乐地图

接口见 docs/CONTRACT.md §4.1。本模块只依赖标准库。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

try:  # 正常情况下作为包内模块导入
    from .config import DATA_DIR
except ImportError:  # 允许脚本方式直接运行/测试
    from music_agent.config import DATA_DIR

# 8 个曲风的固定展示顺序（契约 §2.1-12 / §3.1）
STYLE_ORDER = ["celtic", "medieval", "baroque", "egyptian", "opera", "rock", "pop", "fusion"]

_DATA_DIR = Path(DATA_DIR)
_CACHE: dict[str, Any] = {}


def _read_json(filename: str) -> Any:
    """读取 data/ 下的 JSON 文件（结果按文件名缓存原始对象）。"""
    if filename not in _CACHE:
        path = _DATA_DIR / filename
        if not path.exists():
            raise FileNotFoundError(f"缺少知识数据文件：{path}")
        with path.open("r", encoding="utf-8") as fh:
            _CACHE[filename] = json.load(fh)
    return _CACHE[filename]


def clear_cache() -> None:
    """清空缓存（修改数据文件后或测试中需要重新加载时调用）。"""
    _CACHE.clear()


def get_styles() -> list[dict]:
    """返回全部 8 个曲风（含 music 字段），顺序固定为 STYLE_ORDER。"""
    raw = _read_json("styles.json")
    if not isinstance(raw, list):
        raise ValueError("styles.json 顶层必须是数组")
    by_id = {item.get("id"): item for item in raw if isinstance(item, dict)}
    ordered = [by_id[sid] for sid in STYLE_ORDER if sid in by_id]
    # 数据里若出现 STYLE_ORDER 之外的曲风，追加在后面，保证不丢数据
    ordered.extend(item for item in raw if isinstance(item, dict) and item.get("id") not in STYLE_ORDER)
    return copy.deepcopy(ordered)


def get_style(style_id: str) -> dict | None:
    """按 id 取一个曲风知识卡；不存在返回 None。"""
    if not isinstance(style_id, str):
        return None
    for style in get_styles():
        if style.get("id") == style_id:
            return style
    return None


def get_instruments() -> dict[str, dict]:
    """返回全部乐器：id -> 乐器信息（保持 instruments.json 中的顺序）。"""
    raw = _read_json("instruments.json")
    if not isinstance(raw, dict):
        raise ValueError("instruments.json 顶层必须是对象")
    return copy.deepcopy(raw)


def get_instrument(instrument_id: str) -> dict | None:
    """按 id 取一件乐器；不存在返回 None。"""
    if not isinstance(instrument_id, str):
        return None
    return get_instruments().get(instrument_id)


def get_lexicon() -> dict:
    """返回音乐小课堂：title / intro / terms / map。"""
    return copy.deepcopy(_read_json("lexicon.json"))
