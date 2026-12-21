"""v1.2 多版本生成：同一首曲子的 完整版 / 精简版 / 纯伴奏 / 无鼓版。

接口（契约 V1.2 §3.4）：
    make_variant_project(project, kind="full") -> dict

- full：完整版，返回 project 的深拷贝（不改原 project）；
- simple：精简版，用同一 style / instruments / mood / target_duration / bpm / key / mode /
  meter / emotion_arc / title / seed 重新 compose（complexity="simple"、draft=True），
  再 apply fix_issues 得到干净版本；
- accompaniment：纯伴奏，去掉所有 role=="lead" 的轨道，其余轨（含鼓、低音、和声）原样保留；
- no_drums：无鼓版，去掉所有打击乐轨（kind=="percussion"）与定音鼓轨，其余轨原样保留。

所有版本都返回新的 dict，不修改入参 project；非法 kind / 无法生成时抛中文 ValueError。
"""
from __future__ import annotations

import copy

from ..knowledge import get_style
from . import engine
from .revise import fix_issues
from .validator import validate

VARIANT_KINDS = ["full", "simple", "accompaniment", "no_drums"]
VARIANT_LABELS = {
    "full": "完整版",
    "simple": "精简版",
    "accompaniment": "纯伴奏",
    "no_drums": "无鼓版",
}


def _normalize_kind(kind) -> str:
    if not isinstance(kind, str) or not kind.strip():
        raise ValueError(f"未知的版本类型：{kind!r}；可用：{' / '.join(VARIANT_KINDS)}")
    value = kind.strip().lower()
    aliases = {
        "simple": "simple", "精简版": "simple", "精简": "simple", "basic": "simple",
        "accompaniment": "accompaniment", "纯伴奏": "accompaniment", "伴奏": "accompaniment", "instrumental": "accompaniment",
        "no_drums": "no_drums", "无鼓版": "no_drums", "无鼓": "no_drums", "nodrums": "no_drums",
        "full": "full", "完整版": "full", "完整": "full",
    }
    if value not in aliases:
        raise ValueError(f"未知的版本类型：{kind!r}；可用：{' / '.join(VARIANT_KINDS)}")
    return aliases[value]


def _build_simple(project: dict) -> dict:
    """精简版：用同样的设定重新 compose（simple + draft），再 fix_issues 得到干净版本。"""
    style_id = (project.get("style") or {}).get("id")
    style = get_style(style_id) if style_id else None
    if style is None:
        raise ValueError("工程缺少有效的曲风信息，无法生成精简版")
    instruments = [e.get("id") for e in (project.get("instruments") or []) if isinstance(e, dict) and e.get("id")]
    request = {
        "style_id": style["id"],
        "instruments": instruments,
        "mood": project.get("mood"),
        "duration_seconds": project.get("target_duration", 60),
        "complexity": "simple",
        "bpm": project.get("bpm"),
        "title": project.get("title"),
        "seed": project.get("seed", 0),
        "draft": True,
        "key": project.get("tonic") or "auto",
        "mode": project.get("mode") or "auto",
        "meter": project.get("meter") or "auto",
        "emotion_arc": (project.get("emotion_arc") or {}).get("id") or "auto",
    }
    variant = engine.compose_song(request)
    # draft=True 会产生可修复 warning；fix_issues 不计数、不加 history，返回 validate==[] 的版本
    variant = fix_issues(variant)
    if validate(variant):
        # 理论上 fix_issues 已清空；兜底提示，避免把带问题的版本交给音频渲染
        variant = fix_issues(variant)
    return variant


def _drop_tracks(project: dict, predicate, empty_message: str) -> dict:
    """删除满足 predicate 的轨道，保留其余轨道与音符；同步 project.instruments 编制列表。

    若没有任何轨道满足 predicate，则原样保留全部轨道（返回深拷贝）；若删完没有剩余轨，
    抛 empty_message（中文 ValueError）。
    """
    variant = copy.deepcopy(project)
    tracks = [t for t in (variant.get("tracks") or []) if isinstance(t, dict)]
    removed = [t for t in tracks if predicate(t)]
    if not removed:
        return variant
    removed_ids = {t.get("id") for t in removed}
    kept = [t for t in tracks if t.get("id") not in removed_ids]
    if not kept:
        raise ValueError(empty_message)
    variant["tracks"] = kept
    present = []
    for t in kept:
        iid = t.get("instrument_id")
        if iid and iid not in present:
            present.append(iid)
    order = [e.get("id") for e in (variant.get("instruments") or []) if isinstance(e, dict) and e.get("id") in present]
    engine.rebuild_project_instruments(variant, order + [i for i in present if i not in order])
    engine.reassign_channels(kept)
    return variant


def make_variant_project(project: dict, kind: str = "full") -> dict:
    """按 kind 生成同一首曲子的不同版本（返回值是新 dict，不修改原 project）。

    kind ∈ {"full", "simple", "accompaniment", "no_drums"}（也接受中文「完整版 / 精简版 / 纯伴奏 / 无鼓版」）。
    - full：深拷贝；
    - simple：complexity="simple" 重新 compose（同 style/instruments/mood/duration/bpm/key/mode/meter/
      emotion_arc/title/seed），draft→fix_issues 后 validate 为空；
    - accompaniment：删除 role=="lead" 的轨道；
    - no_drums：删除 kind=="percussion" 的轨道与定音鼓轨。
    非法 kind、工程无法生成对应版本时抛中文 ValueError。
    """
    if not isinstance(project, dict):
        raise ValueError("project 必须是对象（dict）")
    kind_id = _normalize_kind(kind)
    if kind_id == "full":
        return copy.deepcopy(project)
    if kind_id == "simple":
        return _build_simple(project)

    def is_lead(track: dict) -> bool:
        return track.get("role") == "lead"

    def is_drum(track: dict) -> bool:
        return track.get("kind") == "percussion" or track.get("instrument_id") == "timpani"

    if kind_id == "accompaniment":
        variant = _drop_tracks(
            project, is_lead,
            "这首曲子没有可用的伴奏轨（除主旋律外没有其它轨道），无法生成纯伴奏版",
        )
        variant["variant_kind"] = "accompaniment"
        return variant

    # no_drums
    if not any(is_drum(t) for t in (project.get("tracks") or []) if isinstance(t, dict)):
        raise ValueError("本曲没有鼓/打击乐轨，无法生成无鼓版")
    variant = _drop_tracks(
        project, is_drum,
        "本曲除鼓/打击乐轨外没有其它轨道，无法生成无鼓版",
    )
    variant["variant_kind"] = "no_drums"
    return variant


__all__ = ["make_variant_project", "VARIANT_KINDS", "VARIANT_LABELS"]
