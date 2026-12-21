"""谱梦师 MuseSmith 音乐引擎（v1.2）。

对外常用入口（接口见 docs/CONTRACT.md §4 与 docs/CONTRACT_V1_2.md §3）：

- `compose_song(request)`       生成一首歌的完整 project（music/engine.py）
- `validate(project)`           校验工程，返回 issue 列表（music/validator.py）
- `apply_revision(project, actions)`  局部修改 / 自动修复，返回新工程（music/revise.py）
- `fix_issues(project)`         自动修复全部 warning（不计数，music/revise.py）
- `resolve_section_id(name)`    中文段名别名 → 标准 id
- `make_variant_project(project, kind)`  多版本：full / simple / accompaniment / no_drums（music/variants.py）
- `apply_emotion_arc(curve, arc_id)`     情绪走向 → 六段能量曲线

也可以直接 `from music_agent.music.engine import ...` / `.validator` / `.revise` / `.variants`。
"""
from .engine import (
    DRAFT_CHORD_PREFERENCE,
    EMOTION_ARC_DELTAS,
    MAIN_SECTIONS,
    SECTION_ALIASES,
    SECTION_CN,
    SECTION_ORDER,
    apply_emotion_arc,
    build_context,
    compose_song,
    default_mood,
    refresh_derived,
    resolve_section_id,
)
from .revise import apply_revision, fix_issues
from .validator import validate
from .variants import VARIANT_KINDS, VARIANT_LABELS, make_variant_project

__all__ = [
    "compose_song",
    "validate",
    "apply_revision",
    "fix_issues",
    "resolve_section_id",
    "refresh_derived",
    "build_context",
    "default_mood",
    "apply_emotion_arc",
    "EMOTION_ARC_DELTAS",
    "make_variant_project",
    "VARIANT_KINDS",
    "VARIANT_LABELS",
    "SECTION_ORDER",
    "SECTION_CN",
    "SECTION_ALIASES",
    "MAIN_SECTIONS",
    "DRAFT_CHORD_PREFERENCE",
]
