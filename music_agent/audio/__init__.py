"""谱梦师 MuseSmith 的音频 / 封面 / 简谱 / 指南 / 制作包导出层。

对外接口（契约 §5 / v1.2 §4）：
    from music_agent.audio import (render_preview, render_stems, write_midis, generate_cover,
                                   write_score, write_guide, export_package)
"""
from __future__ import annotations

from .cover import cover_fingerprint, generate_cover
from .guide import write_guide
from .midi import write_midis
from .package import export_package
from .score import write_score
from .synth import analyze_wav, audio_fingerprint, render_preview, render_stems, synthesize_mix

__all__ = [
    "render_preview", "render_stems", "write_midis", "generate_cover", "write_score",
    "write_guide", "export_package", "analyze_wav", "synthesize_mix",
    "audio_fingerprint", "cover_fingerprint",
]
