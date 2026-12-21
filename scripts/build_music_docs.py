#!/usr/bin/env python3
"""从 data/*.json 生成 docs/music-basics.md（曲风图鉴 + 音乐元素 + 乐器表）。

用法：
    python scripts/build_music_docs.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent.knowledge import get_instruments, get_lexicon, get_options, get_styles  # noqa: E402

OUT = ROOT / "docs" / "music-basics.md"


def main() -> int:
    styles = get_styles()
    instruments = get_instruments()
    lexicon = get_lexicon()
    options = get_options()
    lines: list[str] = []
    add = lines.append

    add("# 音乐小课堂与曲风图鉴（MuseSmith 知识库）")
    add("")
    add("> 本文由 `data/styles.json`、`data/instruments.json`、`data/lexicon.json` 自动生成，和网页里的「风格图鉴」「音乐小课堂」是同一套内容。")
    add("> 面向零基础：先知道「每一种风格是什么感觉、用什么乐器、怎样律动」，再回到制作台选它、改它。")
    add("")

    add("## 一、先认识音乐里的「零件」")
    add("")
    add(lexicon.get("intro", ""))
    add("")
    for idx, term in enumerate(lexicon.get("terms", []), start=1):
        add(f"### {idx}. {term['name']}（{term['name_en']}）")
        add("")
        add(f"**大白话**：{term['plain']}")
        add("")
        add(f"- **听个例子**：{term.get('example', '')}")
        add(f"- **在 MuseSmith 里**：{term.get('in_this_app', '')}")
        add("")

    add("## 二、世界音乐地图")
    add("")
    for fam in lexicon.get("map", []):
        add(f"### {fam['family']}")
        add("")
        add("| 类型 | 一句话 |")
        add("|---|---|")
        for item in fam.get("items", []):
            add(f"| {item['name']} | {item.get('note', '')} |")
        add("")

    add("## 三、MuseSmith 精编的 24 个曲风（8 大类）")
    add("")
    add("> 每个曲风既能「讲给你听」，也能「直接拿来作曲」：BPM、调式、和弦进行、节奏型、推荐乐器都写进了风格卡。v1.2 起共 24 个曲风，分为 8 大类。")
    add("")
    add("### 可选的调式（9 种）")
    add("")
    for m in options.get("modes", []):
        add(f"- **{m.get('name')}**（`{m.get('id')}`，{m.get('name_en')}）：{m.get('mood', '')}")
    add("")
    add("### 情绪走向（6 种）")
    add("")
    for a in options.get("emotion_arcs", []):
        add(f"- **{a.get('name')}**（`{a.get('id')}`）：{a.get('description', '')}")
    add("")
    add("> 调号可选 12 个主音（C–B，升号侧）；拍号可选 4/4、6/8，`pop_ballad`、`healing_piano`、`baroque` 额外支持 3/4。")
    add("")
    for s in styles:
        add(f"### {s['name']}（{s['name_en']}） · {s.get('category', '')}")
        add("")
        add(f"> {s.get('tagline', '')}")
        add("")
        add(f"- **速览**：BPM {s.get('bpm_range', ['?', '?'])[0]}–{s.get('bpm_range', ['?', '?'])[1]}（默认 {s.get('default_bpm')}）· 拍号 {' / '.join(s.get('meters', []))}（默认 {s.get('default_meter')}）· 调 {s.get('default_key')}")
        add(f"- **一句话听感**：{s.get('description', '')}")
        add(f"- **历史与地域**：{s.get('history', '')}")
        add(f"- **音乐特征**：{s.get('sound', '')}")
        add(f"- **节奏与律动**：{s.get('rhythm', '')}")
        add(f"- **乐器与分工**：{s.get('instruments_guide', '')}")
        add(f"- **关键词**：{'、'.join(s.get('focus_terms', []))}")
        add(f"- **默认编制**：{' + '.join(instruments[i]['name'] for i in s.get('default_instruments', []) if i in instruments)}")
        add(f"- **可选乐器**：{'、'.join(instruments[i]['name'] for i in s.get('instruments', []) if i in instruments)}")
        if s.get("caveat"):
            add(f"- **注意 / 文化说明**：{s['caveat']}")
        if s.get("sources"):
            add(f"- **参考来源**：{'；'.join(s['sources'])}")
        add("")

    add("## 四、乐器小辞典")
    add("")
    add("| 乐器 | 英文 | 音色与角色 | 适合干什么 |")
    add("|---|---|---|---|")
    role_cn = {"lead": "主旋律", "harmony": "和声/伴奏", "bass": "低音", "rhythm": "节奏"}
    for inst in instruments.values():
        roles = " / ".join(role_cn.get(r, r) for r in inst.get("roles", []))
        add(f"| {inst['name']} | {inst.get('name_en', '')} | {roles} | {inst.get('description', '')} |")
    add("")
    add("> 说明：以上知识卡为教学性精选概述，目标是让零基础用户「听得懂、用得上」，不是学术百科；具体风格内部的子类型、地域差异远多于一张卡片。曲风卡中的 caveat 已标注争议与想象成分（如古埃及音乐无录音留存、中世纪演奏方式无定论等）。")
    add("")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"written {OUT} ({OUT.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
