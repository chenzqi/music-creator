"""单曲制作包导出：补全全部产物 + 文本索引 + zip。

export_package(project, out_dir) -> {"zip": "package.zip", "files": [{"path", "label"}, ...]}

保证 preview.wav、tracks/*.mid、cover.png、cover_prompt.txt、score.md、guide.md 已生成
（缺失、或与当前 project 不一致时自动补生成），再写：
    project.json（当前工程）、titles.txt、suno_prompt.txt、README.md
最后打 package.zip（包含全部业务文件，不含 package.zip 自身，也不含内部缓存 .audio_state.json）。
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from . import cover as cover_mod
from . import guide as guide_mod
from . import midi as midi_mod
from . import score as score_mod
from . import synth as synth_mod
from .state import read_state, update_state, write_bytes_atomic, write_text_atomic

PACKAGE_VERSION = 1

ROLE_CN = {"lead": "主旋律", "harmony": "和声 / 伴奏", "bass": "低音", "rhythm": "节奏"}


def _style_names(project: dict) -> tuple:
    project = project if isinstance(project, dict) else {}
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    name = str(style.get("name") or style.get("id") or "音乐").strip()
    name_en = str(style.get("name_en") or "").strip()
    return name, name_en


def _instrument_names(project: dict) -> list:
    names = []
    instruments = project.get("instruments") if isinstance(project.get("instruments"), list) else []
    for item in instruments:
        nm = item.get("name") if isinstance(item, dict) else item
        if nm and str(nm) not in names:
            names.append(str(nm))
    if not names:
        tracks = project.get("tracks") if isinstance(project.get("tracks"), list) else []
        for track in tracks:
            if isinstance(track, dict):
                nm = str(track.get("instrument") or "").strip()
                if nm and nm not in names:
                    names.append(nm)
    return names


def _titles(project: dict) -> list:
    out = []
    title = str(project.get("title") or "").strip()
    if title:
        out.append(title)
    options = project.get("title_options") if isinstance(project.get("title_options"), list) else []
    for item in options:
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def _suno_payload(project: dict) -> tuple:
    suno = project.get("suno") if isinstance(project.get("suno"), dict) else {}
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    style_name, style_en = _style_names(project)
    style_prompt = str(suno.get("style_prompt") or "").strip()
    if not style_prompt:
        insts = _instrument_names(project)
        bpm = project.get("bpm")
        parts = [style_en or style_name]
        parts.extend(insts[:4])
        if project.get("mood"):
            parts.append(str(project.get("mood")))
        if bpm not in (None, ""):
            parts.append(f"{bpm} BPM")
        parts.append("instrumental")
        style_prompt = ", ".join(p for p in parts if p)
    lyrics = str(suno.get("lyrics") or "").strip() or "[Instrumental]"
    exclude = str(suno.get("exclude") or "").strip()
    return style_prompt, lyrics, exclude


def _suno_text(project: dict) -> str:
    style_prompt, lyrics, exclude = _suno_payload(project)
    title = str(project.get("title") or "未命名作品")
    lines = [
        f"《{title}》· Suno 提示词 / Suno Prompt",
        "=" * 56,
        "",
        "使用方法（Suno，界面以当前版本为准）：",
        "1. 打开 Suno → Create → 切换到 Custom / Custom Mode（自定义模式）。",
        "2. 把下面「Style of Music」整段粘贴到风格提示框。",
        "3. 把「Lyrics」整段粘贴到歌词框（纯器乐就保留 [Instrumental]）。",
        "4. 若界面有 Exclude Styles / Negative Tags，粘贴「Exclude Styles」；没有就忽略",
        "   （或把其中关键词追加到风格提示末尾）。",
        "5. 点击 Create 生成，试听后挑选；想改感觉就改风格词再生成。",
        "注意：Suno 不会严格照本曲旋律演唱，它是另一个“制作人”；想保留本曲旋律，",
        "     请用 tracks/ 里的 MIDI 分轨自己录唱，或把 preview.wav 作为参考。",
        "",
        "=" * 56,
        "【Style of Music / 风格提示词】",
        "=" * 56,
        style_prompt,
        "",
        "=" * 56,
        "【Lyrics / 歌词】",
        "=" * 56,
        lyrics,
        "",
        "=" * 56,
        "【Exclude Styles / 排除风格】",
        "=" * 56,
        exclude or "(none)",
        "",
        "=" * 56,
        "提示：把 BPM、情绪、乐器换成你想要的词，可以生成不同版本；",
        "     一次只改一两个词，更容易比较效果。",
        "",
    ]
    return "\n".join(lines)


def _readme_text(project: dict, tracks_info: list, files: list, duration_s: float) -> str:
    project = project if isinstance(project, dict) else {}
    title = str(project.get("title") or "未命名作品")
    style_name, style_en = _style_names(project)
    mood = str(project.get("mood") or "—")
    bpm = project.get("bpm")
    meter = str(project.get("meter") or "—")
    key = str(project.get("key") or "—")
    instruments = _instrument_names(project)
    cover = project.get("cover") if isinstance(project.get("cover"), dict) else {}
    tagline = str(cover.get("tagline") or "").strip()
    titles = _titles(project)
    tracks = project.get("tracks") if isinstance(project.get("tracks"), list) else []
    form = project.get("form") if isinstance(project.get("form"), list) else []

    L = []
    add = L.append
    add(f"# 《{title}》单曲制作包")
    add("")
    add(f"> {style_name}{(' · ' + style_en) if style_en else ''} · {mood}")
    if tagline:
        add(">")
        add(f"> {tagline}")
    add("")
    add("这是谱梦师 MuseSmith 为你生成的「单曲制作包」：里面有能直接听的预览、能导入 DAW 的分轨 MIDI、能照着弹的简谱、能照着做的制作指南、现成的封面和标题，以及让 AI 唱出来的提示词。")
    add("")
    add("## 一、包里有什么")
    add("")
    add("| 文件 | 中文标签 | 说明 |")
    add("|---|---|---|")
    desc_map = {
        "preview.wav": "整曲试听音频（44.1 kHz / 16-bit / 立体声 WAV），先听这个。",
        "guide.md": "零基础制作指南：怎么用 BandLab / 库乐队从零做出自己的版本、录音混音、封面发布、AI 演唱。",
        "score.md": "简谱与和弦：1=D 的读法、每段每小节主旋律简谱、音名对照、和弦进行、动机与 B 段说明。",
        "cover.png": "1024×1024 专辑封面，可直接使用。",
        "cover_prompt.txt": "AI 出图提示词 + 标题后期叠加说明，可用于重新生成封面。",
        "suno_prompt.txt": "Suno 风格提示词 / 歌词 / 排除项，复制即可用。",
        "titles.txt": "标题备选（第一行是当前标题）。",
        "project.json": "完整工程数据：音符、段落、和弦、动机、封面与 Suno 字段等。",
        "README.md": "本说明。",
    }
    for item in files:
        path = item["path"]
        desc = desc_map.get(path)
        if desc is None and path.startswith("tracks/"):
            desc = "一条轨的 MIDI 分轨（format 0，含速度/拍号/段落标记），导入 DAW 后可换音色或作为演奏参考。"
        add(f"| `{path}` | {item['label']} | {desc or ''} |")
    add("")
    add("### 音频与曲目信息")
    add("")
    add("| 项目 | 内容 |")
    add("|---|---|")
    add(f"| 曲名 | {title} |")
    add(f"| 曲风 | {style_name}{('（' + style_en + '）') if style_en else ''} |")
    add(f"| 情绪 | {mood} |")
    add(f"| 速度 / 拍号 / 调性 | {bpm if bpm not in (None, '') else '—'} BPM · {meter} · {key} |")
    add(f"| 时长 | 约 {duration_s:.1f} 秒 |")
    add(f"| 曲式 | {' → '.join(str(s.get('name') or s.get('id') or '') for s in form if isinstance(s, dict)) or '—'} |")
    add(f"| 乐器 | {'、'.join(instruments) if instruments else '—'} |")
    add(f"| 标题备选 | {' / '.join(titles[:5]) if titles else '—'} |")
    add("")
    add("### MIDI 分轨清单")
    add("")
    if tracks_info:
        add("| 文件 | 轨道 | 乐器 | 角色 | 音符数 |")
        add("|---|---|---|---|---|")
        for info in tracks_info:
            add(f"| `{info['path']}` | {info['name']} | {info['instrument']} | {info['role']} | {info['notes']} |")
        add("")
    else:
        add("_本工程没有轨道数据。_")
        add("")
    add("## 二、5 分钟快速上手")
    add("")
    add("1. **先听**：打开 `preview.wav`，感受旋律、节奏和六个段落的能量变化。")
    add("2. **看封面和标题**：看 `cover.png`，从 `titles.txt` 里挑一个喜欢的名字（第一行是当前标题）。")
    add("3. **看简谱**：打开 `score.md`，从 A 段开始，对照第五节的简谱表格，试着哼一遍或弹一遍。")
    add("4. **去 DAW 做自己的版本**：打开 BandLab（网页/手机免费）或库乐队 GarageBand → 新建工程 → 先设速度 " + f"{bpm if bpm not in (None, '') else 90}" + " BPM → 把 `tracks/` 里的 MIDI 逐个导入 → 给每条轨换音色（鼓轨选鼓组）→ 调音量/声像 → 导出。详细步骤见 `guide.md`。")
    add("5. **进阶**：用手机/麦克风录一段真实乐器替换 MIDI；按 `guide.md` 第六节做混音；用 `suno_prompt.txt` 让 AI 唱一个版本。")
    add("")
    add("## 三、继续修改")
    add("")
    add("- **在谱梦师里改**：回到作品集打开这首歌，用一句话告诉制作人，例如：")
    add("  - “B 段更活泼一点” / “前奏温柔一点”")
    add("  - “节奏快一点” / “慢一点”")
    add("  - “加一把小提琴” / “把竖琴换成钢琴” / “主旋律换成小提琴”")
    add("  - “标题改成《……》” / “换一个标题” / “重新生成 B 段”")
    add("  修改完成后，预览音频、封面、简谱、制作包都会自动重新生成并覆盖本目录。")
    add("- **在 DAW 里改**：本包的 MIDI 是标准 MIDI 文件，可以在任何 DAW 里继续编辑；改完覆盖导出即可。")
    add("")
    add("## 四、技术参数")
    add("")
    add(f"- 预览音频：`preview.wav`，44.1 kHz、16-bit PCM、立体声；时长 = 总拍数 × 60 ÷ BPM（约 {duration_s:.2f} 秒）；峰值归一化到约 0.9，不削波。")
    add(f"- MIDI：每轨一个标准 MIDI format 0 文件，480 ticks/四分音符；含速度、拍号、调号、段落 marker、音轨名、Program Change、Note On/Off；打击乐轨在通道 9（第 10 通道）。")
    add("- 封面：`cover.png`，1024×1024 PNG，程序化生成（Pillow + numpy），按曲风调色板与场景构图。")
    add("- 简谱：由 lead 轨真实音符按小节生成，数字与音名一一对应；括号内为拍数。")
    add("- 所有文本文件为 UTF-8 编码；`project.json` 是当前工程的完整快照。")
    add(f"- 工程 id：`{project.get('id') or '—'}`；生成时间：{project.get('updated_at') or project.get('created_at') or '—'}；随机种子：{project.get('seed') if project.get('seed') is not None else '—'}。")
    add("")
    add("## 五、说明与版权")
    add("")
    add("- 本制作包由谱梦师 MuseSmith 自动生成：作曲与校验由 Agent 完成，供你继续创作、练习与学习使用。")
    add("- 预览音频使用程序合成音色，目的是听清旋律与结构；用 DAW 里的真实乐器/录音替换后会更有质感。")
    add("- 如果使用 AI 绘图或 Suno 等第三方工具，请遵守对应平台条款；课程作业或公开发布时建议注明 AI 使用方式。")
    add("- 不要使用未授权的采样、图片、歌词或他人作品。")
    add("")
    add("---")
    add("")
    add("*谱梦师 MuseSmith · AI 编曲制作陪练 · 把一句想法，做成一首属于你的歌*")
    add("")
    return "\n".join(L)


def _ensure_tracks_clean(out_dir: Path, expected: list) -> None:
    tracks_dir = out_dir / "tracks"
    if not tracks_dir.is_dir():
        return
    expected_set = {Path(p).name for p in expected}
    for path in tracks_dir.glob("*.mid"):
        if path.name not in expected_set:
            try:
                path.unlink()
            except OSError:
                pass


def _write_zip(out_dir: Path, rel_paths: list) -> None:
    """在内存里生成 zip，再用唯一临时名 + replace 重试落盘（Windows 句柄占用更稳）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel in rel_paths:
            src = out_dir / rel
            if not src.is_file():
                raise ValueError(f"打包失败：缺少文件 {rel}")
            zf.write(src, arcname=rel)
    write_bytes_atomic(out_dir / "package.zip", buf.getvalue())


def export_package(project: dict, out_dir) -> dict:
    """补全并打包制作包；返回 {"zip": "package.zip", "files": [{"path","label"}, ...]}。"""
    project = project if isinstance(project, dict) else {}
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    state = read_state(out_path)
    title = str(project.get("title") or "未命名作品")

    # 1) 预览音频：缺失或与当前工程不一致 → 重新渲染
    audio_fp = synth_mod.audio_fingerprint(project)
    preview_path = out_path / "preview.wav"
    if (not preview_path.is_file() or preview_path.stat().st_size <= 44) or state.get("preview") != audio_fp:
        synth_mod.render_preview(project, out_path)
        state = read_state(out_path)

    # 2) MIDI：每次都重写（很快），并清理已不存在的旧轨文件
    track_paths = midi_mod.write_midis(project, out_path)
    _ensure_tracks_clean(out_path, track_paths)

    # 3) 简谱与指南：文本，直接重写以保证与当前工程一致
    score_mod.write_score(project, out_path)
    guide_mod.write_guide(project, out_path)

    # 4) 封面与封面提示词：缺失或外观相关字段变化 → 重画
    cover_fp = cover_mod.cover_fingerprint(project)
    cover_path = out_path / "cover.png"
    prompt_path = out_path / "cover_prompt.txt"
    if (not cover_path.is_file() or cover_path.stat().st_size <= 0 or not prompt_path.is_file()) or state.get("cover") != cover_fp:
        cover_mod.generate_cover(project, out_path)
        state = read_state(out_path)

    # 5) 其他业务文件
    write_text_atomic(out_path / "project.json", json.dumps(project, ensure_ascii=False, indent=2))
    titles = _titles(project) or [title]
    write_text_atomic(out_path / "titles.txt", "\n".join(titles) + "\n")
    write_text_atomic(out_path / "suno_prompt.txt", _suno_text(project))

    tracks = project.get("tracks") if isinstance(project.get("tracks"), list) else []
    tracks_info = []
    files = []
    # 清单与 zip 都用同一顺序：试听 → 指南 → 简谱 → 封面 → 封面提示词 → Suno → MIDI 分轨 → 标题 → 工程 → README
    files.append({"path": "preview.wav", "label": "试听音频"})
    files.append({"path": "guide.md", "label": "制作指南"})
    files.append({"path": "score.md", "label": "简谱与和弦"})
    files.append({"path": "cover.png", "label": "封面"})
    files.append({"path": "cover_prompt.txt", "label": "封面提示词"})
    files.append({"path": "suno_prompt.txt", "label": "Suno 提示词"})
    for index, track in enumerate(t for t in tracks if isinstance(t, dict)):
        rel = track_paths[index] if index < len(track_paths) else midi_mod.track_filename(track, index)
        tname = str(track.get("name") or track.get("instrument") or track.get("id") or "轨道")
        role = ROLE_CN.get(str(track.get("role") or "").strip().lower(), str(track.get("role") or ""))
        inst = str(track.get("instrument") or track.get("instrument_id") or "—")
        notes = track.get("notes") if isinstance(track.get("notes"), list) else []
        tracks_info.append({"path": rel, "name": tname, "instrument": inst, "role": role or "—", "notes": len(notes)})
        files.append({"path": rel, "label": f"MIDI 分轨 · {tname}"})
    files.append({"path": "titles.txt", "label": "标题备选"})
    files.append({"path": "project.json", "label": "工程文件"})
    files.append({"path": "README.md", "label": "制作包说明"})

    duration_s = float(project.get("duration_seconds") or 0.0) if isinstance(project.get("duration_seconds"), (int, float)) else 0.0
    if duration_s <= 0:
        try:
            duration_s = synth_mod.analyze_wav(preview_path)["duration"]
        except Exception:
            duration_s = 0.0
    write_text_atomic(out_path / "README.md", _readme_text(project, tracks_info, files, duration_s))

    # 6) 打包（不含 package.zip 自身 / 内部状态文件）
    rel_paths = [item["path"] for item in files]
    _write_zip(out_path, rel_paths)

    # 7) 状态：记录最新指纹（此时 MIDI/简谱等已与当前工程一致）
    update_state(out_path, preview=audio_fp, cover=cover_fp, midi_tracks=track_paths, package=PACKAGE_VERSION)
    return {"zip": "package.zip", "files": files}


__all__ = ["export_package"]
