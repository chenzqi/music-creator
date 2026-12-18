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
