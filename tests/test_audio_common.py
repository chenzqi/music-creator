"""音频测试共用夹具（不是测试用例文件本身：没有 TestCase）。

- make_project(): 符合契约 §2 的手工工程（6 段、4 轨、12 秒，渲染很快）。
- tiny_project(): 极简工程，用于合成/MIDI 的定点测试。
- 真实引擎（music_agent.music.engine.compose_song）可用时导出 ENGINE_READY，
  集成测试据此决定是否运行。
"""
from __future__ import annotations

import contextlib
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


_TEMP_BASE = None


def _temp_base() -> Path:
    """测试临时文件根目录：优先 repo 内 runtime/_audio_test_tmp（不受系统 TEMP 沙箱 ACL 影响），
    失败再退回系统临时目录。runtime/ 已在 .gitignore 里，测试结束会清理。"""
    global _TEMP_BASE
    if _TEMP_BASE is not None:
        return _TEMP_BASE
    candidates = [ROOT / "runtime" / "_audio_test_tmp", Path(tempfile.gettempdir()) / "musicsmith-audio-tests"]
    for base in candidates:
        try:
            base.mkdir(parents=True, exist_ok=True)
            probe = base / f".probe-{secrets.token_hex(3)}"
            probe.write_bytes(b"ok")
            probe.unlink()
            _TEMP_BASE = base
            return base
        except OSError:
            continue
    _TEMP_BASE = candidates[-1]
    return _TEMP_BASE


@contextlib.contextmanager
def workspace(prefix: str = "audio-"):
    """临时工作目录（不用 tempfile.mkdtemp/TemporaryDirectory）。

    在受限 Windows 沙箱里，mkdtemp 创建的目录 ACL 会导致写入/清理 PermissionError；
    改用 os.makedirs + shutil.rmtree（与 tests/test_agent_*.py 的做法一致），
    并优先放在 repo-local 的 runtime/_audio_test_tmp 下，保证本机任何环境直接可跑。
    """
    base = _temp_base()
    path = base / f"{prefix}{secrets.token_hex(5)}"
    path.mkdir(parents=True, exist_ok=True)
    try:
        yield path
    finally:
        import gc

        removed = False
        for _ in range(6):
            gc.collect()  # 让 Image/zip/wave 等对象先释放文件句柄（Windows 文件锁）
            try:
                shutil.rmtree(path, ignore_errors=False)
                removed = True
                break
            except OSError:
                time.sleep(0.12)
        if not removed:
            shutil.rmtree(path, ignore_errors=True)
        try:
            base.rmdir()  # 空了就顺手删掉，保持 runtime 干净
        except OSError:
            pass

D_MAJOR = ["D", "E", "F#", "G", "A", "B", "C#"]

STYLE_PALETTES = {
    "celtic": ["#1d3b2f", "#e8d8b0", "#c9823b", "#7fb3a3"],
    "medieval": ["#3d3326", "#cdb78f", "#8a5a2b", "#6b7a5a"],
    "baroque": ["#3a1f1a", "#d9b26f", "#7a2e2a", "#f0e2c0"],
    "egyptian": ["#3b2a1a", "#d9a441", "#1f4e5a", "#e8d6a8"],
    "opera": ["#4a1420", "#e3c37a", "#8e2f3a", "#2c1b2e"],
    "rock": ["#1a1a1a", "#d94f2b", "#f2c14e", "#7a1f1f"],
    "pop": ["#f3d9c9", "#d96c5f", "#f2b84b", "#4a6b8a"],
    "fusion": ["#102a3a", "#e07a5f", "#f2cc8f", "#3d9970"],
}

STYLE_NAMES = {
    "celtic": ("凯尔特民谣", "Celtic Folk"), "medieval": ("中世纪", "Medieval"),
    "baroque": ("巴洛克", "Baroque"), "egyptian": ("古埃及风格", "Egyptian"),
    "opera": ("歌剧", "Opera"), "rock": ("摇滚", "Rock"), "pop": ("流行", "Pop"),
    "fusion": ("现代融合", "Modern Fusion"),
}

SECTION_NAMES = {"intro": "前奏", "A": "A 段", "A2": "A′ 段", "B": "B 段", "A3": "A″ 段", "outro": "尾奏"}


def make_project() -> dict:
    """手工构造的契约工程：D 大调、120 BPM、4/4、6 段 × 1 小节 = 24 拍 = 12 秒。"""
    bpm = 120
    total_beats = 24.0
    energy = {"intro": 0.42, "A": 0.68, "A2": 0.76, "B": 0.88, "A3": 0.92, "outro": 0.40}
    form = []
    for i, sid in enumerate(["intro", "A", "A2", "B", "A3", "outro"]):
        form.append({
            "id": sid, "name": SECTION_NAMES[sid], "bars": 1, "start_bar": i,
            "start_beat": float(i * 4), "duration_beats": 4.0, "energy": energy[sid],
            "description": f"{SECTION_NAMES[sid]}：测试用段落说明（{sid}）。",
        })

    progression = [("D", [50, 54, 57]), ("G", [43, 47, 50]), ("D", [50, 54, 57]),
                   ("A", [45, 49, 52]), ("Bm", [47, 50, 54]), ("G", [43, 47, 50])]
    chord_names = {"D": "D 大三和弦", "G": "G 大三和弦", "A": "A 大三和弦", "Bm": "B 小三和弦"}
    chords = [
        {"bar": i, "beat": float(i * 4), "duration_beats": 4.0, "symbol": sym, "name": chord_names[sym], "notes": list(notes)}
        for i, (sym, notes) in enumerate(progression)
    ]

    lead_patterns = {
        "intro": [74, 76, 78, 79, 81, 79, 78, 76],
        "A": [74, 76, 78, 81, 83, 81, 78, 76],
        "A2": [78, 81, 83, 86, 85, 83, 81, 78],
        "B": [83, 81, 79, 78, 76, 78, 79, 81],
        "A3": [74, 78, 81, 86, 85, 83, 81, 78],
        "outro": [76, 78, 74, 74],
    }
    lead_notes = []
    for sec in form:
        pat = lead_patterns[sec["id"]]
        n = len(pat)
        dur = 4.0 / n
        for j, pitch in enumerate(pat):
            lead_notes.append({"start": sec["start_beat"] + j * dur, "dur": dur, "pitch": pitch,
                               "name": "", "vel": 92, "section": sec["id"]})

    harp_notes = []
    for bar_i, (_sym, triad) in enumerate(progression):
        seq = [triad[0] + 12, triad[1] + 12, triad[2] + 12, triad[0] + 24, triad[2] + 12, triad[1] + 12, triad[0] + 12, triad[1] + 12]
        for j, pitch in enumerate(seq):
            harp_notes.append({"start": bar_i * 4.0 + j * 0.5, "dur": 0.5, "pitch": pitch, "name": "",
                               "vel": 68, "section": form[bar_i]["id"]})

    bass_notes = []
    for bar_i, (_sym, triad) in enumerate(progression):
        for j, beat in enumerate((0.0, 2.0)):
            bass_notes.append({"start": bar_i * 4.0 + beat, "dur": 1.6, "pitch": triad[0] - 12, "name": "",
                               "vel": 84, "section": form[bar_i]["id"]})

    drum_notes = []
    for bar_i in range(6):
        base = bar_i * 4.0
        for beat in (0.0, 2.0):
            drum_notes.append({"start": base + beat, "dur": 0.25, "pitch": 36, "name": "kick", "vel": 101, "section": form[bar_i]["id"]})
        for beat in (1.0, 3.0):
            drum_notes.append({"start": base + beat, "dur": 0.25, "pitch": 38, "name": "snare", "vel": 90, "section": form[bar_i]["id"]})
        for k in range(8):
            drum_notes.append({"start": base + k * 0.5, "dur": 0.25, "pitch": 42, "name": "closed_hat", "vel": 62, "section": form[bar_i]["id"]})

    instruments = [
        {"id": "tin_whistle", "name": "锡笛", "name_en": "Tin Whistle", "role": "lead", "icon": "🪈"},
        {"id": "harp", "name": "竖琴", "name_en": "Harp", "role": "harmony", "icon": "🪕"},
        {"id": "bass", "name": "贝斯", "name_en": "Bass", "role": "bass", "icon": "🎸"},
        {"id": "bodhran", "name": "宝思兰鼓", "name_en": "Bodhrán", "role": "rhythm", "icon": "🥁"},
    ]
    tracks = [
        {"id": "lead_tin_whistle", "name": "主旋律 · 锡笛", "role": "lead", "instrument_id": "tin_whistle",
         "instrument": "锡笛", "kind": "melodic", "channel": 0, "program": 78, "gain": 0.92, "pan": 0.04, "notes": lead_notes},
        {"id": "harmony_harp", "name": "和声 · 竖琴", "role": "harmony", "instrument_id": "harp",
         "instrument": "竖琴", "kind": "melodic", "channel": 1, "program": 46, "gain": 0.62, "pan": -0.22, "notes": harp_notes},
        {"id": "bass_bass", "name": "低音 · 贝斯", "role": "bass", "instrument_id": "bass",
         "instrument": "贝斯", "kind": "melodic", "channel": 2, "program": 33, "gain": 0.78, "pan": 0.0, "notes": bass_notes},
        {"id": "rhythm_bodhran", "name": "节奏 · 宝思兰鼓", "role": "rhythm", "instrument_id": "bodhran",
         "instrument": "宝思兰鼓", "kind": "percussion", "channel": 9, "program": 0, "gain": 0.70, "pan": 0.12, "notes": drum_notes},
    ]

    motif_pitches = [74, 76, 78, 79, 81, 79, 78, 76, 74, 78, 81, 83, 81, 79, 78, 74]
    motif = {
        "name": "雨后初晴",
        "description": "两小节的核心记忆点：先上行再回落，像雨停后探出头的光。",
        "notes": [{"pitch": p, "name": f"P{p}", "beats": 0.5} for p in motif_pitches],
    }

    return {
        "schema_version": 1,
        "id": "20261218-120000-audio1",
        "created_at": "2026-12-18T12:00:00+08:00",
        "updated_at": "2026-12-18T12:00:00+08:00",
        "title": "雨落凯尔特",
        "title_options": ["雨落凯尔特", "雾谷锡笛", "风从海上来"],
        "style": {"id": "celtic", "name": "凯尔特民谣", "name_en": "Celtic Folk", "tagline": "风从海上来，锡笛与竖琴的对话"},
        "mood": "雨夜、温暖、怀旧",
        "keywords": ["celtic folk", "tin whistle", "harp", "bodhran", "warm", "rainy night"],
        "bpm": bpm,
        "meter": "4/4",
        "key": "D major",
        "scale_notes": list(D_MAJOR),
        "target_duration": 12,
        "duration_seconds": total_beats * 60.0 / bpm,
        "complexity": "standard",
        "seed": 20261218,
        "instruments": instruments,
        "form": form,
        "total_beats": total_beats,
        "motif": motif,
        "rhythm_pattern": {"name": "轻快八分音符", "description": "八分音符为主的流动节奏", "pattern": ["0.5", "0.5", "0.5", "0.5", "1.0", "1.0"]},
        "chords": chords,
        "tracks": tracks,
        "cover": {
            "image": "cover.png",
            "prompt": "Square album cover, Celtic folk, misty green hills, rain, warm lantern, celtic knot motif, no text, no watermark",
            "palette": STYLE_PALETTES["celtic"],
            "scene": "misty green hills, rain, warm lantern",
            "tagline": "雨的尽头，是一支锡笛",
        },
        "suno": {
            "style_prompt": "Celtic folk, tin whistle, harp, bodhran, warm, nostalgic, 120 BPM, instrumental",
            "lyrics": "[Instrumental]",
            "exclude": "vocals, heavy drums, distorted guitar",
        },
        "revision": {"count": 0, "history": []},
    }


def with_style(project: dict, style_id: str, title: str = "") -> dict:
    """把工程换成某个曲风的标题/调色板/场景（用于封面与指南测试）。"""
    p = dict(project)
    name, name_en = STYLE_NAMES.get(style_id, ("测试风格", "Test Style"))
    p["style"] = {"id": style_id, "name": name, "name_en": name_en, "tagline": f"{name}的测试标语"}
    p["title"] = title or f"{name}测试曲"
    p["title_options"] = [p["title"], "备选一", "备选二"]
    palette = STYLE_PALETTES.get(style_id, STYLE_PALETTES["celtic"])
    p["cover"] = dict(project["cover"])
    p["cover"].update({
        "palette": palette,
        "scene": f"{name_en} scene",
        "prompt": f"Square album cover, {name_en}, atmospheric scene, no text, no watermark",
        "tagline": f"{name}的测试标语",
    })
    p["cover"]["tagline"] = f"{name}的测试标语"
    p["suno"] = dict(project.get("suno") or {})
    return p


def tiny_project(tracks: list, bpm: float = 120.0, total_beats: float = 8.0, meter: str = "4/4",
                 seed: int = 7, title: str = "微型测试", form: list = None) -> dict:
    """极简工程：给合成/MIDI 单点测试用（form 可与 total_beats 对齐）。"""
    if form is None:
        form = [{"id": "A", "name": "A 段", "bars": 2, "start_bar": 0, "start_beat": 0.0,
                 "duration_beats": total_beats, "energy": 0.7, "description": "测试段落"}]
    return {
        "id": "tiny", "title": title, "title_options": [title, "备选一", "备选二"],
        "style": {"id": "celtic", "name": "凯尔特民谣", "name_en": "Celtic Folk", "tagline": "测试"},
        "mood": "测试", "bpm": bpm, "meter": meter, "key": "D major", "scale_notes": list(D_MAJOR),
        "total_beats": total_beats, "duration_seconds": total_beats * 60.0 / bpm,
        "form": form, "tracks": tracks, "seed": seed, "instruments": [],
        "chords": [], "motif": {"name": "测试动机", "description": "", "notes": []},
        "cover": {"prompt": "test cover prompt, no text", "palette": STYLE_PALETTES["celtic"], "scene": "test scene", "tagline": "测试标语"},
        "suno": {"style_prompt": "test style", "lyrics": "[Instrumental]", "exclude": ""},
    }


def melodic_track(timbre: str, notes: list, role: str = "lead", gain: float = 0.9, pan: float = 0.0,
                  channel: int = 0, program: int = 0, kind: str = "melodic") -> dict:
    return {"id": f"{role}_{timbre}", "name": f"{role} · {timbre}", "role": role, "instrument_id": timbre,
            "instrument": timbre, "kind": kind, "channel": channel, "program": program, "gain": gain,
            "pan": pan, "notes": notes}


def perc_track(timbre: str, notes: list, gain: float = 0.7, pan: float = 0.0) -> dict:
    return {"id": f"rhythm_{timbre}", "name": f"节奏 · {timbre}", "role": "rhythm", "instrument_id": timbre,
            "instrument": timbre, "kind": "percussion", "channel": 9, "program": 0, "gain": gain,
            "pan": pan, "notes": notes}


try:  # 真实引擎就绪才跑集成测试
    from music_agent.music.engine import compose_song as _compose_song

    ENGINE_READY = callable(_compose_song)
    compose_song = _compose_song
except Exception:  # noqa: BLE001
    ENGINE_READY = False
    compose_song = None


# ---------------------------------------------------------------------------
# v1.2 夹具：24 风格 / 3/4 / 新调式
# ---------------------------------------------------------------------------

# 16 个新子风格（CONTRACT_V1_2 §2.1）：id -> (名称, 英文名, 类别, family, cover_theme)
V12_NEW_STYLES = {
    "pop_ballad": ("抒情流行", "Pop Ballad", "流行", "pop", "pop"),
    "pop_healing": ("治愈流行", "Pop Healing", "流行", "pop", "pop"),
    "pop_retro": ("复古流行", "Pop Retro", "流行", "pop", "pop"),
    "lofi": ("Lofi 低保真", "Lofi", "电子", "pop", "pop"),
    "synthwave": ("Synthwave 合成器浪潮", "Synthwave", "电子", "fusion", "fusion"),
    "ambient_electronic": ("氛围电子", "Ambient Electronic", "电子", "fusion", "fusion"),
    "guofeng": ("古风", "Guofeng", "国风与融合", "fusion", "fusion"),
    "ink_ambient": ("水墨空灵", "Ink Ambient", "国风与融合", "fusion", "fusion"),
    "newfolk": ("新民乐", "New Folk", "国风与融合", "fusion", "fusion"),
    "japanese": ("和风", "Japanese", "世界民族", "medieval", "celtic"),
    "arabic": ("阿拉伯/中东", "Arabic", "世界民族", "egyptian", "egyptian"),
    "britpop": ("英伦摇滚", "Britpop", "摇滚与独立", "rock", "rock"),
    "postrock": ("后摇", "Post-rock", "摇滚与独立", "rock", "rock"),
    "rnb": ("舒缓 R&B", "R&B", "嘻哈/R&B", "pop", "pop"),
    "healing_piano": ("治愈钢琴", "Healing Piano", "纯音乐与氛围", "pop", "baroque"),
    "epic": ("史诗管弦", "Epic Orchestral", "纯音乐与氛围", "opera", "opera"),
}

# 24 风格 id -> 封面主题（与 CONTRACT_V1_2 §2.1 一致；旧 8 风格的主题=自身 id）
STYLE_THEME_BY_ID = {
    "pop": "pop", "pop_ballad": "pop", "pop_healing": "pop", "pop_retro": "pop",
    "lofi": "pop", "synthwave": "fusion", "ambient_electronic": "fusion",
    "fusion": "fusion", "guofeng": "fusion", "ink_ambient": "fusion", "newfolk": "fusion",
    "celtic": "celtic", "egyptian": "egyptian", "japanese": "celtic", "arabic": "egyptian",
    "rock": "rock", "britpop": "rock", "postrock": "rock",
    "rnb": "pop", "healing_piano": "baroque", "epic": "opera",
    "medieval": "medieval", "baroque": "baroque", "opera": "opera",
}

# 24 个风格展示顺序（CONTRACT_V1_2）
V12_STYLE_ORDER = [
    "pop", "pop_ballad", "pop_healing", "pop_retro", "lofi", "synthwave", "ambient_electronic",
    "fusion", "guofeng", "ink_ambient", "newfolk", "celtic", "egyptian", "japanese", "arabic",
    "rock", "britpop", "postrock", "rnb", "healing_piano", "epic", "medieval", "baroque", "opera",
]


def load_v12_styles() -> dict:
    """读取 data/styles.json 的 24 风格；数据尚未就绪时用内嵌的最小定义补齐（保证测试可独立运行）。"""
    import json

    out = {}
    try:
        raw = json.loads((ROOT / "data" / "styles.json").read_text(encoding="utf-8"))
        if isinstance(raw, list):
            for st in raw:
                if isinstance(st, dict) and st.get("id"):
                    out[str(st["id"])] = st
    except Exception:  # noqa: BLE001
        pass
    for sid, (name, name_en, cat, fam, theme) in V12_NEW_STYLES.items():
        if sid not in out:
            out[sid] = {"id": sid, "name": name, "name_en": name_en, "category": cat, "family": fam,
                        "cover_theme": theme, "tagline": f"{name}的测试标语",
                        "palette": list(STYLE_PALETTES[theme]), "cover_scene": f"{name_en} scene",
                        "default_instruments": [], "instruments": []}
    return out


def load_instrument_names() -> dict:
    import json

    try:
        raw = json.loads((ROOT / "data" / "instruments.json").read_text(encoding="utf-8"))
        return {str(k): str(v.get("name") or k) for k, v in raw.items() if isinstance(v, dict)}
    except Exception:  # noqa: BLE001
        return {}


def v12_style_project(style_id: str, title: str = "") -> dict:
    """封面/文档测试用：style 使用真实数据（含 category/family/cover_theme/palette），
    音乐骨架沿用 make_project()（D 大调 4/4 12 秒）。"""
    styles = load_v12_styles()
    if style_id not in styles:
        raise KeyError(style_id)
    st = styles[style_id]
    p = make_project()
    theme = str(st.get("cover_theme") or STYLE_THEME_BY_ID.get(style_id, "pop"))
    palette = st.get("palette") or STYLE_PALETTES.get(theme, STYLE_PALETTES["celtic"])
    p["style"] = {k: st.get(k) for k in ("id", "name", "name_en", "tagline", "category", "family", "cover_theme")}
    p["title"] = title or f"{st.get('name') or style_id}测试曲"
    p["title_options"] = [p["title"], "备选一", "备选二"]
    p["cover"] = dict(p["cover"])
    p["cover"].update({
        "palette": list(palette),
        "scene": str(st.get("cover_scene") or f"{st.get('name_en') or style_id} scene"),
        "prompt": f"Square album cover, {st.get('name_en') or st.get('name')}, {st.get('cover_scene') or 'atmospheric scene'}, no text, no watermark",
        "tagline": str(st.get("tagline") or f"{st.get('name')}的测试标语"),
    })
    names = load_instrument_names()
    ids = st.get("default_instruments") or []
    if not ids:
        ids = ["tin_whistle", "harp", "bodhran"]
    p["instruments"] = [{"id": i, "name": names.get(i, i)} for i in ids[:5]]
    return p


def with_lead_notes(project: dict, tracks: list) -> dict:
    p = dict(project)
    p["tracks"] = tracks
    return p


def make_three_four_project() -> dict:
    """3/4 拍、D 大调、100 BPM、6 段（1/2/2/2/2/1 小节）= 10 小节 = 30 拍 = 18 秒。"""
    p = make_project()
    bpm = 100
    specs = [("intro", "前奏", 1, 0.40), ("A", "A 段", 2, 0.68), ("A2", "A′ 段", 2, 0.76),
             ("B", "B 段", 2, 0.88), ("A3", "A″ 段", 2, 0.92), ("outro", "尾奏", 1, 0.40)]
    form = []
    bar = 0
    for sid, name, bars, energy in specs:
        form.append({"id": sid, "name": name, "bars": bars, "start_bar": bar, "start_beat": float(bar * 3),
                     "duration_beats": float(bars * 3), "energy": energy, "description": f"{name}：三拍子测试段落。"})
        bar += bars
    total_bars = bar
    total_beats = float(total_bars * 3)
    progression = [("D", [50, 54, 57]), ("G", [43, 47, 50]), ("D", [50, 54, 57]), ("A", [45, 49, 52]),
                   ("Bm", [47, 50, 54]), ("G", [43, 47, 50]), ("D", [50, 54, 57]), ("A", [45, 49, 52]),
                   ("D", [50, 54, 57]), ("G", [43, 47, 50])]
    chord_names = {"D": "D 大三和弦", "G": "G 大三和弦", "A": "A 大三和弦", "Bm": "B 小三和弦"}
    chords = [{"bar": i, "beat": float(i * 3), "duration_beats": 3.0, "symbol": sym, "name": chord_names[sym], "notes": list(notes)}
              for i, (sym, notes) in enumerate(progression)]
    lead_pat = {"intro": [74, 76, 78, 81, 79, 78], "A": [74, 76, 78, 81, 83, 81], "A2": [78, 81, 83, 86, 85, 83],
                "B": [83, 81, 79, 78, 76, 78], "A3": [74, 78, 81, 86, 85, 83], "outro": [76, 78, 74, 74, 74, 74]}
    lead_notes = []
    harp_notes = []
    bass_notes = []
    drum_notes = []
    for sec in form:
        s0 = sec["start_beat"]
        pat = lead_pat[sec["id"]]
        for b in range(sec["bars"]):
            bar_start = s0 + b * 3.0
            for j in range(6):
                lead_notes.append({"start": bar_start + j * 0.5, "dur": 0.5, "pitch": pat[(j + b) % 6],
                                   "name": "", "vel": 93, "section": sec["id"]})
                harp_notes.append({"start": bar_start + j * 0.5, "dur": 0.5, "pitch": 57 + [0, 4, 7, 12, 7, 4][j],
                                   "name": "", "vel": 66, "section": sec["id"]})
            for beat in (0.0, 2.0):
                drum_notes.append({"start": bar_start + beat, "dur": 0.25, "pitch": 36, "name": "kick", "vel": 100, "section": sec["id"]})
            drum_notes.append({"start": bar_start + 1.0, "dur": 0.25, "pitch": 38, "name": "snare", "vel": 88, "section": sec["id"]})
            for j in range(6):
                drum_notes.append({"start": bar_start + j * 0.5, "dur": 0.25, "pitch": 42, "name": "closed_hat", "vel": 60, "section": sec["id"]})
    # bass: 每个小节 root/fifth
    for bar_i, (_sym, triad) in enumerate(progression):
        bar_start = bar_i * 3.0
        bass_notes.append({"start": bar_start, "dur": 2.0, "pitch": triad[0] - 12, "name": "", "vel": 84, "section": form[0]["id"]})
        bass_notes.append({"start": bar_start + 2.0, "dur": 0.8, "pitch": triad[0] - 5, "name": "", "vel": 78, "section": form[0]["id"]})
    # 修正 bass 的 section 归属
    for note in bass_notes:
        for sec in form:
            if sec["start_beat"] <= note["start"] < sec["start_beat"] + sec["duration_beats"]:
                note["section"] = sec["id"]
    tracks = [
        {"id": "lead_tin_whistle", "name": "主旋律 · 锡笛", "role": "lead", "instrument_id": "tin_whistle", "instrument": "锡笛",
         "kind": "melodic", "channel": 0, "program": 78, "gain": 0.92, "pan": 0.04, "notes": lead_notes},
        {"id": "harmony_harp", "name": "和声 · 竖琴", "role": "harmony", "instrument_id": "harp", "instrument": "竖琴",
         "kind": "melodic", "channel": 1, "program": 46, "gain": 0.62, "pan": -0.22, "notes": harp_notes},
        {"id": "bass_bass", "name": "低音 · 贝斯", "role": "bass", "instrument_id": "bass", "instrument": "贝斯",
         "kind": "melodic", "channel": 2, "program": 33, "gain": 0.78, "pan": 0.0, "notes": bass_notes},
        {"id": "rhythm_bodhran", "name": "节奏 · 宝思兰鼓", "role": "rhythm", "instrument_id": "bodhran", "instrument": "宝思兰鼓",
         "kind": "percussion", "channel": 9, "program": 0, "gain": 0.70, "pan": 0.12, "notes": drum_notes},
    ]
    motif_pitches = [74, 76, 78, 81, 79, 78, 74, 79, 81, 83, 81, 79]
    p.update({
        "id": "20261218-120000-audio34", "title": "三拍圆舞曲", "title_options": ["三拍圆舞曲", "转圈的风", "三拍心跳"],
        "bpm": bpm, "meter": "3/4", "key": "D major", "mode": "major", "tonic": "D", "key_display": "D 大调",
        "scale_notes": list(D_MAJOR), "total_beats": total_beats, "duration_seconds": total_beats * 60.0 / bpm,
        "target_duration": 18, "form": form, "chords": chords, "tracks": tracks,
        "motif": {"name": "三拍摇摆", "description": "三拍子的核心动机：强—弱—弱地摇摆。",
                  "notes": [{"pitch": pitch, "name": "", "beats": 0.5} for pitch in motif_pitches]},
        "rhythm_pattern": {"name": "圆舞曲摇摆", "description": "3/4 拍的强—弱—弱律动", "pattern": ["1.0", "0.5", "0.5", "1.0"]},
        "cover": dict(p["cover"], scene="waltz under warm lights", tagline="三拍一步，转个圈就好"),
        "suno": dict(p["suno"], style_prompt="Celtic waltz, tin whistle, harp, bodhran, 100 BPM, 3/4, instrumental"),
    })
    return p


def make_dorian_project() -> dict:
    """D 多利亚调式（D E F G A B C）、4/4、120 BPM、6 段 × 1 小节 = 24 拍 = 12 秒。"""
    p = make_project()
    styles = load_v12_styles()
    lofi = styles.get("lofi") or {"id": "lofi", "name": "Lofi 低保真", "name_en": "Lofi", "category": "电子",
                                  "family": "pop", "cover_theme": "pop", "tagline": "深夜耳机里的暖色"}
    p["style"] = {k: lofi.get(k) for k in ("id", "name", "name_en", "tagline", "category", "family", "cover_theme")}
    theme = str(lofi.get("cover_theme") or "pop")
    palette = lofi.get("palette") or STYLE_PALETTES.get(theme, STYLE_PALETTES["celtic"])
    p["cover"] = dict(p["cover"], palette=list(palette), scene=str(lofi.get("cover_scene") or "lofi room at night"),
                      tagline=str(lofi.get("tagline") or "深夜耳机里的暖色"),
                      prompt="Square album cover, Lofi, cozy room at night, no text, no watermark")
    p["title"] = "夜行多利亚"
    p["title_options"] = ["夜行多利亚", "深夜耳机", "暖色房间"]
    p["key"] = "D dorian"
    p["mode"] = "dorian"
    p["tonic"] = "D"
    p["key_display"] = "D 多利亚调式"
    p["scale_notes"] = ["D", "E", "F", "G", "A", "B", "C"]
    progression = [("Dm", [50, 53, 57]), ("G", [43, 47, 50]), ("Dm", [50, 53, 57]),
                   ("C", [48, 52, 55]), ("Am", [45, 48, 52]), ("G", [43, 47, 50])]
    chord_names = {"Dm": "D 小三和弦", "G": "G 大三和弦", "C": "C 大三和弦", "Am": "A 小三和弦"}
    p["chords"] = [{"bar": i, "beat": float(i * 4), "duration_beats": 4.0, "symbol": sym, "name": chord_names[sym],
                    "notes": list(notes)} for i, (sym, notes) in enumerate(progression)]
    lead_pat = {"intro": [74, 76, 77, 79, 81, 79, 77, 76], "A": [74, 76, 77, 81, 83, 81, 77, 76],
                "A2": [77, 81, 83, 86, 84, 83, 81, 77], "B": [83, 81, 79, 77, 76, 77, 79, 81],
                "A3": [74, 77, 81, 86, 84, 83, 81, 77], "outro": [76, 77, 74, 74]}
    lead_notes = []
    for sec in p["form"]:
        pat = lead_pat[sec["id"]]
        dur = 4.0 / len(pat)
        for j, pitch in enumerate(pat):
            lead_notes.append({"start": sec["start_beat"] + j * dur, "dur": dur, "pitch": pitch,
                               "name": "", "vel": 92, "section": sec["id"]})
    p["tracks"][0].update({"id": "lead_piano", "name": "主旋律 · 钢琴", "instrument_id": "piano", "instrument": "钢琴",
                           "program": 0, "notes": lead_notes})
    p["tracks"][1]["notes"] = [dict(n) for n in p["tracks"][1]["notes"]]
    p["tracks"][2]["notes"] = [dict(n) for n in p["tracks"][2]["notes"]]
    # 和声/低音音高也换成 D 多利亚音阶内（避免歧义），仅测试用
    p["motif"] = {"name": "夜色动机", "description": "多利亚调式的核心动机：小调色彩里带一点明亮的 6 级。",
                  "notes": [{"pitch": pitch, "name": "", "beats": 0.5} for pitch in
                            [74, 76, 77, 79, 81, 79, 77, 76, 74, 77, 81, 83, 81, 79, 76, 74]]}
    p["instruments"] = [
        {"id": "piano", "name": "钢琴", "name_en": "Piano", "role": "lead", "icon": "🎹"},
        {"id": "harp", "name": "竖琴", "name_en": "Harp", "role": "harmony", "icon": "🪕"},
        {"id": "bass", "name": "贝斯", "name_en": "Bass", "role": "bass", "icon": "🎸"},
        {"id": "bodhran", "name": "宝思兰鼓", "name_en": "Bodhrán", "role": "rhythm", "icon": "🥁"},
    ]
    p["suno"] = dict(p["suno"], style_prompt="Lofi, piano, warm, D dorian, 120 BPM, instrumental")
    return p


def without_lead(project: dict) -> dict:
    """去掉 role=="lead" 的轨（模拟 accompaniment 变体，用于 score/guide/audio 的健壮性测试）。"""
    p = dict(project)
    p["tracks"] = [t for t in project.get("tracks", []) if str(t.get("role") or "").strip().lower() != "lead"]
    return p
