"""音乐知识数据访问层。

负责读取 `data/` 下的知识数据，并对外提供**深拷贝**结果，避免调用方
无意间改到全局缓存：

- `data/styles.json`     24 个曲风知识卡（8 大类）+ 引擎用 music 参数
- `data/instruments.json` 25 件乐器
- `data/lexicon.json`     音乐小课堂词条 + 音乐地图
- `data/options.json`     调号 / 调式 / 情绪走向选项

接口见 docs/CONTRACT.md §4.1 与 docs/CONTRACT_V1_2.md §2.4。本模块只依赖标准库。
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

# 8 大类的固定展示顺序（契约 V1.2 §2.1）
CATEGORY_ORDER = ["流行", "电子", "国风与融合", "世界民族", "摇滚与独立", "嘻哈/R&B", "纯音乐与氛围", "古典与戏剧"]

# 24 个曲风的固定展示顺序（按类别顺序；契约 V1.2 §2.1）
STYLE_ORDER = [
    # 流行
    "pop", "pop_ballad", "pop_healing", "pop_retro",
    # 电子
    "lofi", "synthwave", "ambient_electronic",
    # 国风与融合
    "fusion", "guofeng", "ink_ambient", "newfolk",
    # 世界民族
    "celtic", "egyptian", "japanese", "arabic",
    # 摇滚与独立
    "rock", "britpop", "postrock",
    # 嘻哈/R&B
    "rnb",
    # 纯音乐与氛围
    "healing_piano", "epic",
    # 古典与戏剧
    "medieval", "baroque", "opera",
]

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
    """返回全部 24 个曲风（含 music 字段），顺序固定为 STYLE_ORDER。"""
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


def get_style_categories() -> list[dict]:
    """返回 8 大类：[{"name": 类别, "style_ids": [...]}, ...]，按 CATEGORY_ORDER 排列。"""
    styles = get_styles()
    by_id = {s["id"]: s for s in styles if isinstance(s, dict) and s.get("id")}
    result: list[dict] = []
    for category in CATEGORY_ORDER:
        ids = [s["id"] for s in styles if s.get("category") == category]
        result.append({"name": category, "style_ids": ids})
    # 数据里若出现未知类别，也追加在最后，避免丢信息
    for s in styles:
        cat = s.get("category")
        if cat and cat not in CATEGORY_ORDER:
            found = next((c for c in result if c["name"] == cat), None)
            if found is None:
                result.append({"name": cat, "style_ids": [s["id"]]})
            elif s["id"] not in found["style_ids"]:
                found["style_ids"].append(s["id"])
    return result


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


def get_options() -> dict:
    """返回 v1.2 进阶设定选项：keys / modes / emotion_arcs（data/options.json）。"""
    raw = _read_json("options.json")
    if not isinstance(raw, dict):
        raise ValueError("options.json 顶层必须是对象")
    return copy.deepcopy(raw)


def get_mode_options() -> list[dict]:
    """返回可选调式（9 种）：id / name / name_en / mood。"""
    return get_options().get("modes", [])


def get_key_options() -> list[str]:
    """返回可选主音（12 个，升号侧音名）。"""
    return get_options().get("keys", [])


def get_emotion_arc_options() -> list[dict]:
    """返回可选情绪走向：id / name / description。"""
    return get_options().get("emotion_arcs", [])
