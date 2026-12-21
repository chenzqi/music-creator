"""v1.2 进阶作曲选项：keys / modes / emotion_arcs 的读取与校验。

数据来源（按优先级）：
1. `knowledge.get_options()`（music-engine 在 v1.2 新增的接口，读 data/options.json）；
2. 直接读 `data/options.json`（兼容接口尚未落盘的中间状态）；
3. 内置回退表（与 CONTRACT_V1_2 §2.2 一致，仅在数据文件/接口都缺失时使用，保证服务可用）。

提供：
    load_song_options() -> {"keys": [...], "modes": [...], "emotion_arcs": [...]}
    normalize_advanced(args, style=None) -> (clean, errors)
        clean 里只包含**有效且非 auto** 的 key/mode/meter/emotion_arc，可直接传给
        engine.compose_song 的 request；errors 为中文错误列表（供工具报错 / 本地规划器降级提示）。
"""
from __future__ import annotations

import json
from pathlib import Path

from .. import config

# 与 CONTRACT_V1_2 §2.2 一致的回退表（仅当 knowledge/data 暂不可用时使用）
_FALLBACK_KEYS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_FALLBACK_MODES = [
    {"id": "major", "name": "大调（伊奥尼亚）", "name_en": "Ionian / Major", "mood": "明亮、阳光、治愈、积极"},
    {"id": "minor", "name": "小调（爱奥尼亚 / 自然小调）", "name_en": "Aeolian / Natural Minor", "mood": "忧伤、安静、低沉、温柔伤感"},
    {"id": "dorian", "name": "多利亚调式", "name_en": "Dorian", "mood": "温柔小调、带希望、民谣、治愈、空灵"},
    {"id": "phrygian", "name": "弗里吉亚调式", "name_en": "Phrygian", "mood": "异域、紧张、神秘、暗黑、中东感"},
    {"id": "lydian", "name": "利底亚调式", "name_en": "Lydian", "mood": "梦幻、漂浮、奇幻、空灵"},
    {"id": "mixolydian", "name": "混合利底亚调式", "name_en": "Mixolydian", "mood": "复古、松弛、慵懒、摇滚、乡村"},
    {"id": "locrian", "name": "洛克里亚调式", "name_en": "Locrian", "mood": "诡异、悬疑（极少用）"},
    {"id": "harmonic_minor", "name": "和声小调", "name_en": "Harmonic Minor", "mood": "戏剧、古典、异域"},
    {"id": "phrygian_dominant", "name": "弗里吉亚属（Hijaz / 木卡姆色彩）", "name_en": "Phrygian Dominant", "mood": "阿拉伯、埃及、西域、神秘"},
]
_FALLBACK_ARCS = [
    {"id": "steady", "name": "平稳推进", "description": "默认：前奏轻 → A/A′ 逐步加厚 → B 推高 → A″ 最饱满 → 尾奏收束"},
    {"id": "rise", "name": "平淡→渐燃", "description": "前半克制，后半逐渐升温"},
    {"id": "calm_to_burst", "name": "安静→爆发", "description": "低能量开场，B 段起明显爆发"},
    {"id": "sad_to_relief", "name": "忧伤→释然", "description": "低回开场，后段转暖升华、轻轻放下"},
    {"id": "happy_to_soft", "name": "欢快→温柔收尾", "description": "中段热闹，后段回柔、温暖结束"},
    {"id": "intense_to_calm", "name": "热烈→平静", "description": "开场饱满，后段逐步收束"},
]

# "auto" 的各种写法：都视为“未指定/随曲风”
_AUTO_TEXTS = {"", "auto", "自动", "随曲风", "ai", "none", "null"}

# 完整调性字符串（如 "D dorian"）里可接受的调式后缀别名
_MODE_SUFFIX_ALIASES = {
    "major": "major",
    "ionian": "major",
    "大调": "major",
    "minor": "minor",
    "aeolian": "minor",
    "natural minor": "minor",
    "natural_minor": "minor",
    "自然小调": "minor",
    "小调": "minor",
    "dorian": "dorian",
    "多利亚": "dorian",
    "多利亚调式": "dorian",
    "phrygian": "phrygian",
    "弗里吉亚": "phrygian",
    "弗里吉亚调式": "phrygian",
    "lydian": "lydian",
    "利底亚": "lydian",
    "利底亚调式": "lydian",
    "mixolydian": "mixolydian",
    "混合利底亚": "mixolydian",
    "混合利底亚调式": "mixolydian",
    "locrian": "locrian",
    "洛克里亚": "locrian",
    "洛克里亚调式": "locrian",
    "harmonic_minor": "harmonic_minor",
    "harmonic minor": "harmonic_minor",
    "和声小调": "harmonic_minor",
    "phrygian_dominant": "phrygian_dominant",
    "phrygian dominant": "phrygian_dominant",
    "hijaz": "phrygian_dominant",
    "弗里吉亚属": "phrygian_dominant",
    "弗里吉亚属调式": "phrygian_dominant",
}

STANDARD_METERS = ["4/4", "6/8", "3/4"]


def _fallback_options() -> dict:
    return {
        "keys": list(_FALLBACK_KEYS),
        "modes": [dict(m) for m in _FALLBACK_MODES],
        "emotion_arcs": [dict(a) for a in _FALLBACK_ARCS],
    }


def load_song_options() -> dict:
    """读取 keys/modes/emotion_arcs（优先 knowledge.get_options，其次 data/options.json，最后回退表）。"""
    raw = None
    try:
        from .. import knowledge

        fn = getattr(knowledge, "get_options", None)
        if callable(fn):
            raw = fn()
    except Exception:  # noqa: BLE001
        raw = None
    if not (isinstance(raw, dict) and raw.get("keys") and raw.get("modes")):
        try:
            path = Path(config.DATA_DIR) / "options.json"
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            raw = None
    if not isinstance(raw, dict) or not raw.get("keys") or not raw.get("modes"):
        return _fallback_options()
    keys = [str(k) for k in raw.get("keys") or [] if isinstance(k, (str, int, float))]
    modes = [dict(m) for m in (raw.get("modes") or []) if isinstance(m, dict) and m.get("id")]
    arcs = [dict(a) for a in (raw.get("emotion_arcs") or []) if isinstance(a, dict) and a.get("id")]
    if not keys or not modes:
        return _fallback_options()
    return {"keys": keys, "modes": modes, "emotion_arcs": arcs or [dict(a) for a in _FALLBACK_ARCS]}


def mode_ids() -> list[str]:
    return [str(m.get("id")) for m in load_song_options()["modes"]]


def arc_ids() -> list[str]:
    return [str(a.get("id")) for a in load_song_options()["emotion_arcs"]]


def key_ids() -> list[str]:
    return list(load_song_options()["keys"])


def mode_name(mode_id: str) -> str:
    for m in load_song_options()["modes"]:
        if str(m.get("id")) == str(mode_id):
            return str(m.get("name") or mode_id)
    return str(mode_id or "")


def arc_name(arc_id: str) -> str:
    for a in load_song_options()["emotion_arcs"]:
        if str(a.get("id")) == str(arc_id):
            return str(a.get("name") or arc_id)
    return str(arc_id or "")


def _is_auto(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in _AUTO_TEXTS
    return False


def _norm_tonic(text: str) -> str:
    """把 'd'/'D'/'f#'/'F#' 归一成 keys 里的写法；无法识别返回 ''. """
    t = str(text or "").strip()
    if not t:
        return ""
    t = t[0].upper() + t[1:]
    return t


def normalize_advanced(args: dict | None, style: dict | None = None) -> tuple[dict, list[str]]:
    """校验并归一 compose 的 key/mode/meter/emotion_arc。

    - "auto"/None/""/"自动" 视为未指定（不进入 clean，也不报错）；
    - 合法值进入 clean；非法值进入 errors（中文），clean 不含该字段；
    - `style` 用于校验 meter（须在 style["meters"] 内）；缺失时按 4/4、6/8、3/4 校验。
    """
    args = args if isinstance(args, dict) else {}
    options = load_song_options()
    keys = options["keys"]
    modes = [str(m.get("id")) for m in options["modes"]]
    arcs = [str(a.get("id")) for a in options["emotion_arcs"]]
    clean: dict = {}
    errors: list[str] = []

    # ---- mode ----
    raw_mode = args.get("mode")
    mode: str | None = None
    if not _is_auto(raw_mode):
        if not isinstance(raw_mode, str) or raw_mode.strip().lower() not in modes:
            errors.append(f"不支持的调式「{raw_mode}」；可选：{'、'.join(modes)}。")
        else:
            mode = raw_mode.strip().lower()
            clean["mode"] = mode

    # ---- key（主音或完整调性，如 "D" / "D major" / "D dorian"）----
    raw_key = args.get("key")
    if not _is_auto(raw_key):
        key_text = str(raw_key).strip() if isinstance(raw_key, (str, int, float)) else ""
        parts = key_text.replace("_", " ").split()
        tonic = _norm_tonic(parts[0]) if parts else ""
        if not tonic or tonic not in keys:
            errors.append(f"不支持的调号/主音「{raw_key}」；可选：{'、'.join(keys)}（升号侧写法，如 A# 而不是 Bb）。")
        else:
            clean["key"] = tonic
            suffix = " ".join(parts[1:]).strip().lower()
            if suffix:
                parsed_mode = _MODE_SUFFIX_ALIASES.get(suffix)
                if parsed_mode is None:
                    errors.append(
                        f"调性「{raw_key}」里的调式后缀「{' '.join(parts[1:])}」不认识；可选：{'、'.join(modes)}。"
                    )
                elif mode is None:
                    # 没显式给 mode → 采用 key 里的调式；显式 mode 优先（契约 §3.1）
                    mode = parsed_mode
                    clean["mode"] = mode
    # 只给 mode 不给 key：保持风格默认主音，engine 会组合成 "<默认主音> <mode>"

    # ---- meter ----
    raw_meter = args.get("meter")
    if not _is_auto(raw_meter):
        style = style if isinstance(style, dict) else {}
        allowed = [str(m) for m in (style.get("meters") or [])] or list(STANDARD_METERS)
        val = str(raw_meter).strip() if isinstance(raw_meter, (str, int, float)) else ""
        if val not in allowed:
            style_name = str(style.get("name") or "这个曲风")
            errors.append(f"拍号「{raw_meter}」不适用于{style_name}；可选：{'、'.join(allowed)}。")
        else:
            clean["meter"] = val

    # ---- emotion_arc ----
    raw_arc = args.get("emotion_arc")
    if not _is_auto(raw_arc):
        if not isinstance(raw_arc, str) or raw_arc.strip().lower() not in arcs:
            errors.append(f"不支持的情绪走向「{raw_arc}」；可选：{'、'.join(arcs)}。")
        else:
            clean["emotion_arc"] = raw_arc.strip().lower()

    return clean, errors


__all__ = [
    "load_song_options",
    "normalize_advanced",
    "mode_ids",
    "arc_ids",
    "key_ids",
    "mode_name",
    "arc_name",
    "STANDARD_METERS",
]
