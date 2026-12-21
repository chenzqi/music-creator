"""简谱与和弦说明（score.md）——与 project 的实际音符严格对应，零基础也能读懂。

write_score(project, out_dir) -> "score.md"

内容：
- 基本信息（曲风 / 情绪 / BPM / 拍号 / 调号 / 时长 / 乐器）
- 曲式表 + 每段说明
- 简谱读法（调号、拍号、速度、音区、拍数、延音）
- 音名对照表（1=D 之类）
- 主旋律按段、按小节的简谱表格（数字谱 + 音名 + 拍数），由 lead 轨真实音符生成
- 动机与节奏型说明、和弦进行、B 段说明
"""
from __future__ import annotations

import re
from pathlib import Path

from .state import write_text_atomic

SECTION_NAMES = {
    "intro": "前奏", "A": "A 段", "A2": "A′ 段", "B": "B 段", "A3": "A″ 段", "outro": "尾奏",
}
SECTION_ORDER = ["intro", "A", "A2", "B", "A3", "outro"]

_NOTE_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_NOTE_FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
_NOTE_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

_MAJOR_OFFSETS = [0, 2, 4, 5, 7, 9, 11]
_MINOR_OFFSETS = [0, 2, 3, 5, 7, 8, 10]
_MAJOR_SCALES = {
    0: ["C", "D", "E", "F", "G", "A", "B"], 2: ["D", "E", "F#", "G", "A", "B", "C#"],
    4: ["E", "F#", "G#", "A", "B", "C#", "D#"], 5: ["F", "G", "A", "Bb", "C", "D", "E"],
    7: ["G", "A", "B", "C", "D", "E", "F#"], 9: ["A", "B", "C#", "D", "E", "F#", "G#"],
    11: ["B", "C#", "D#", "E", "F#", "G#", "A#"], 1: ["Db", "Eb", "F", "Gb", "Ab", "Bb", "C"],
    3: ["Eb", "F", "G", "Ab", "Bb", "C", "D"], 6: ["F#", "G#", "A#", "B", "C#", "D#", "E#"],
    8: ["Ab", "Bb", "C", "Db", "Eb", "F", "G"], 10: ["Bb", "C", "D", "Eb", "F", "G", "A"],
}
_MINOR_SCALES = {
    9: ["A", "B", "C", "D", "E", "F", "G"], 4: ["E", "F#", "G", "A", "B", "C", "D"],
    11: ["B", "C#", "D", "E", "F#", "G", "A"], 6: ["F#", "G#", "A", "B", "C#", "D", "E"],
    1: ["C#", "D#", "E", "F#", "G#", "A", "B"], 8: ["G#", "A#", "B", "C#", "D#", "E", "F#"],
    3: ["D#", "E#", "F#", "G#", "A#", "B", "C#"], 0: ["C", "D", "Eb", "F", "G", "Ab", "Bb"],
    2: ["D", "E", "F", "G", "A", "Bb", "C"], 7: ["G", "A", "Bb", "C", "D", "Eb", "F"],
    5: ["F", "G", "Ab", "Bb", "C", "Db", "Eb"], 10: ["Bb", "C", "Db", "Eb", "F", "Gb", "Ab"],
}

_FRACTIONS = {
    0.125: "⅛", 0.25: "¼", 0.375: "⅜", 0.5: "½", 0.625: "⅝", 0.75: "¾", 0.875: "⅞",
    1.25: "1¼", 1.5: "1½", 1.75: "1¾", 2.5: "2½", 3.5: "3½", 4.5: "4½",
}


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def _as_float(value, default=0.0) -> float:
    try:
        out = float(value)
        return out if out == out and abs(out) != float("inf") else default
    except (TypeError, ValueError):
        return default


def _as_int(value, default=0) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def note_name(pitch: int, flats: bool = False) -> str:
    """MIDI 音高 -> 音名（默认升号拼写，如 D5 / F#4）。"""
    try:
        p = int(round(float(pitch)))
    except (TypeError, ValueError):
        return "?"
    names = _NOTE_FLAT if flats else _NOTE_SHARP
    return f"{names[p % 12]}{p // 12 - 1}"


def _pc_of(name: str):
    """音名（D / F# / Bb / C#）-> pitch class。"""
    text = str(name or "").strip().replace("♯", "#").replace("♭", "b")
    m = re.match(r"^([A-Ga-g])([#b]?)$", text)
    if not m:
        return None
    pc = _NOTE_PC[m.group(1).upper()]
    if m.group(2) == "#":
        pc += 1
    elif m.group(2) == "b":
        pc -= 1
    return pc % 12


# ---------------------------------------------------------------------------
# v1.2 调式支持（major / minor / dorian / phrygian / lydian / mixolydian /
# locrian / harmonic_minor / phrygian_dominant）
# ---------------------------------------------------------------------------

_MODE_TEXT_CN = {
    "major": "大调", "minor": "小调", "dorian": "多利亚调式", "phrygian": "弗里吉亚调式",
    "lydian": "利底亚调式", "mixolydian": "混合利底亚调式", "locrian": "洛克里亚调式",
    "harmonic_minor": "和声小调", "phrygian_dominant": "弗里吉亚属",
}
_MODE_INTERVALS = {
    "major": [0, 2, 4, 5, 7, 9, 11],
    "minor": [0, 2, 3, 5, 7, 8, 10],
    "dorian": [0, 2, 3, 5, 7, 9, 10],
    "phrygian": [0, 1, 3, 5, 7, 8, 10],
    "lydian": [0, 2, 4, 6, 7, 9, 11],
    "mixolydian": [0, 2, 4, 5, 7, 9, 10],
    "locrian": [0, 1, 3, 5, 6, 8, 10],
    "harmonic_minor": [0, 2, 3, 5, 7, 8, 11],
    "phrygian_dominant": [0, 1, 4, 5, 7, 8, 10],
}
_MODE_MOOD_CN = {
    "major": "明亮、阳光、治愈、积极",
    "minor": "忧伤、安静、低沉、温柔伤感",
    "dorian": "温柔小调、带希望、民谣、治愈、空灵",
    "phrygian": "异域、紧张、神秘、暗黑、中东感",
    "lydian": "梦幻、漂浮、奇幻、空灵",
    "mixolydian": "复古、松弛、慵懒、摇滚、乡村",
    "locrian": "诡异、悬疑（极少用）",
    "harmonic_minor": "戏剧、古典、异域",
    "phrygian_dominant": "阿拉伯、埃及、西域、神秘",
}
_MODE_ALIASES = {
    "major": "major", "maj": "major", "ionian": "major", "大调": "major",
    "minor": "minor", "min": "minor", "aeolian": "minor", "小调": "minor",
    "dorian": "dorian", "多利亚": "dorian", "多利亚调式": "dorian",
    "phrygian": "phrygian", "弗里吉亚": "phrygian", "弗里吉亚调式": "phrygian",
    "lydian": "lydian", "利底亚": "lydian", "利底亚调式": "lydian",
    "mixolydian": "mixolydian", "混合利底亚": "mixolydian", "混合利底亚调式": "mixolydian",
    "locrian": "locrian", "洛克里亚": "locrian", "洛克里亚调式": "locrian",
    "harmonic_minor": "harmonic_minor", "harmonic minor": "harmonic_minor", "和声小调": "harmonic_minor",
    "phrygian_dominant": "phrygian_dominant", "phrygian dominant": "phrygian_dominant",
    "hijaz": "phrygian_dominant", "弗里吉亚属": "phrygian_dominant",
}
_MINORISH_MODES = ("minor", "harmonic_minor", "phrygian_dominant", "dorian", "phrygian", "locrian")


def _mode_from_text(text: str) -> str:
    """mode / key 后缀文本 → 调式 id；不认识返回空串。"""
    t = re.sub(r"\s+", " ", str(text or "").strip().lower().replace("-", "_"))
    if t in _MODE_ALIASES:
        return _MODE_ALIASES[t]
    t2 = t.replace(" ", "_")
    if t2 in _MODE_ALIASES:
        return _MODE_ALIASES[t2]
    return ""


def _parse_key(project: dict):
    """解析 project.key / project.mode -> (tonic_pc, mode_id) 或 None。"""
    key = str(project.get("key") or "").strip()
    text = key.replace("♯", "#").replace("♭", "b")
    mode_hint = str(project.get("mode") or "").strip().lower()
    mode = _mode_from_text(mode_hint) if mode_hint and mode_hint != "auto" else ""
    m = re.match(r"^\s*([A-Ga-g])([#b]?)\s*(.*)$", text)
    pc = None
    rest = ""
    if m:
        pc = _pc_of(m.group(1) + m.group(2))
        rest = (m.group(3) or "").strip()
    if not mode:
        mode = _mode_from_text(rest)
    if pc is None:
        return None
    if mode not in _MODE_INTERVALS:
        mode = "major"
    return pc, mode


def _infer_mode(pcs: list) -> str:
    """由音阶音级相对主音的间隔推断调式（scale_notes 在、但 key/mode 缺失时兜底）。"""
    if not pcs:
        return "major"
    tonic = pcs[0]
    intervals = [(pc - tonic) % 12 for pc in pcs]
    for mode, pattern in _MODE_INTERVALS.items():
        if intervals == pattern:
            return mode
    if len(intervals) >= 3:
        return "minor" if intervals[2] == 3 else "major"
    return "major"


def scale_info(project: dict) -> dict:
    """调性与音阶信息（支持 v1.2 全部调式；1=主音规则对任何 7 声调式都成立）。

    返回 {"scale_pcs", "scale_names", "tonic_pc", "is_minor", "mode", "mode_text",
          "tonic_name", "key_text", "key_display", "key_label", "tonic_ref_midi",
          "mode_mood", "full_label", "display_label"}。
    """
    project = project if isinstance(project, dict) else {}
    raw = project.get("scale_notes")
    names = [str(x).strip() for x in raw] if isinstance(raw, list) else []
    names = [x for x in names if _pc_of(x) is not None]
    parsed = _parse_key(project)
    if parsed is not None:
        tonic_pc, mode = parsed
        if len(names) == 7 and tonic_pc not in [(_pc_of(n) or 0) for n in names]:
            # key 与 scale_notes 冲突（极少见）：以 scale_notes 的第一个音为主音，按音阶推断调式
            tonic_pc = _pc_of(names[0]) or 0
            mode = _mode_from_text(str(project.get("mode") or "")) or _infer_mode([(_pc_of(n) or 0) for n in names])
    elif names:
        tonic_pc = _pc_of(names[0]) or 0
        mode = _mode_from_text(str(project.get("mode") or "")) or _infer_mode([(_pc_of(n) or 0) for n in names])
    else:
        tonic_pc, mode = 0, "major"
    if mode not in _MODE_INTERVALS:
        mode = "major"
    if len(names) != 7:
        names = [_NOTE_SHARP[(tonic_pc + off) % 12] for off in _MODE_INTERVALS[mode]]
    pcs = [(_pc_of(n) or 0) for n in names]
    # 保证以主音开始（若 scale_notes 顺序异常）
    if tonic_pc in pcs:
        idx = pcs.index(tonic_pc)
        pcs = pcs[idx:] + pcs[:idx]
        names = names[idx:] + names[:idx]
    else:
        pcs = [tonic_pc] + pcs[:6]
        names = [_NOTE_SHARP[tonic_pc]] + names[:6]
    if len(set(pcs)) != 7:
        # scale_notes 不是合法 7 声：回退到调式标准音阶
        pcs = [(tonic_pc + off) % 12 for off in _MODE_INTERVALS[mode]]
        names = [_NOTE_SHARP[pc] for pc in pcs]
    tonic_ref = 60 + ((tonic_pc - 60) % 12)  # 无点 1 所在的 MIDI 音（C4..B4 之间）
    tonic_name = note_name(tonic_ref)[:-1]
    mode_text = _MODE_TEXT_CN.get(mode, "大调")
    is_minor = mode in _MINORISH_MODES
    key_label = f"1={tonic_name}"
    key_text_value = str(project.get("key") or f"{tonic_name} {mode}").strip()
    key_display = str(project.get("key_display") or "").strip() or f"{tonic_name} {mode_text}"
    if key_text_value and key_text_value != key_display:
        display_label = f"{key_display}（{key_text_value}，{key_label}）"
    else:
        display_label = f"{key_display}（{key_label}）"
    return {
        "scale_pcs": pcs, "scale_names": names, "tonic_pc": tonic_pc, "is_minor": is_minor,
        "mode": mode, "mode_text": mode_text, "mode_mood": _MODE_MOOD_CN.get(mode, ""),
        "key_text": key_text_value, "key_display": key_display,
        "tonic_ref_midi": tonic_ref, "key_label": key_label, "tonic_name": tonic_name,
        "full_label": f"{key_display}（{key_label}）", "display_label": display_label,
    }


def _degree_ref(scale_pcs: list, tonic_pc: int, degree_idx: int, octave_offset: int = 0) -> int:
    """第 degree_idx 级（0-based）在某个八度上的参考 MIDI。"""
    tonic_ref = 60 + ((tonic_pc - 60) % 12)
    offset = (scale_pcs[degree_idx] - tonic_pc) % 12
    return tonic_ref + offset + 12 * octave_offset


def jianpu_pitch(pitch: int, scale_pcs: list, tonic_pc: int) -> str:
    """MIDI 音高 -> 简谱音级记号（含音区点/升降号），如 5、1'、3,、#4。"""
    try:
        p = int(round(float(pitch)))
    except (TypeError, ValueError):
        return "?"
    pc = p % 12
    if pc in scale_pcs:
        deg = scale_pcs.index(pc)
        ref = _degree_ref(scale_pcs, tonic_pc, deg)
        diff = int(round((p - ref) / 12.0))
        digit = str(deg + 1)
        mark = "'" * diff if diff > 0 else "," * (-diff)
        return digit + mark
    # 调外音：找最近的调内音，用 # / b 标记
    if (pc - 1) % 12 in scale_pcs:
        deg = scale_pcs.index((pc - 1) % 12)
        ref = _degree_ref(scale_pcs, tonic_pc, deg) + 1
        diff = int(round((p - ref) / 12.0))
        mark = "'" * diff if diff > 0 else "," * (-diff)
        return "#" + str(deg + 1) + mark
    if (pc + 1) % 12 in scale_pcs:
        deg = scale_pcs.index((pc + 1) % 12)
        ref = _degree_ref(scale_pcs, tonic_pc, deg) - 1
        diff = int(round((p - ref) / 12.0))
        mark = "'" * diff if diff > 0 else "," * (-diff)
        return "b" + str(deg + 1) + mark
    # 实在对不上：按半音数硬映射到最近音级
    deg = min(range(len(scale_pcs)), key=lambda i: min((pc - scale_pcs[i]) % 12, (scale_pcs[i] - pc) % 12))
    ref = _degree_ref(scale_pcs, tonic_pc, deg)
    diff = int(round((p - ref) / 12.0))
    mark = "'" * diff if diff > 0 else "," * (-diff)
    return str(deg + 1) + mark


# 兼容命名
def jianpu_token(pitch: int, scale_pcs: list, tonic_pc: int = 0) -> str:
    return jianpu_pitch(pitch, scale_pcs, tonic_pc)


def fmt_beats(beats: float) -> str:
    """拍数 -> 可读字符串：1 -> "1"，0.5 -> "½"，1.5 -> "1½"，0.3 -> "0.3"。"""
    b = _as_float(beats, 0.0)
    if abs(b - round(b)) < 1e-6:
        return str(int(round(b)))
    for val, text in _FRACTIONS.items():
        if abs(b - val) < 1e-6:
            return text
    return f"{b:.3f}".rstrip("0").rstrip(".")


def _beats_per_bar(project: dict, form: list) -> float:
    meter = str(project.get("meter") or "").strip()
    m = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", meter)
    if m:
        num, den = int(m.group(1)), int(m.group(2))
        if num > 0 and den > 0:
            return num * 4.0 / den
    for section in form:
        bars = _as_int(section.get("bars"), 0)
        beats = _as_float(section.get("duration_beats"), 0.0)
        if bars > 0 and beats > 0:
            return beats / bars
    return 4.0


def _section_label(section: dict) -> str:
    sid = str(section.get("id") or "")
    return str(section.get("name") or SECTION_NAMES.get(sid) or sid or "段落")


def _lead_track(project: dict):
    """主旋律轨：只认 role=="lead"；没有 lead 时仅在轨道完全没标 role 的旧数据里兜底，
    绝不把 accompaniment 变体里的 harmony 轨误当成主旋律。"""
    tracks = project.get("tracks") if isinstance(project.get("tracks"), list) else []
    tracks = [t for t in tracks if isinstance(t, dict)]
    for track in tracks:
        if str(track.get("role") or "").strip().lower() == "lead":
            return track
    for track in tracks:
        role = str(track.get("role") or "").strip().lower()
        if role == "" and str(track.get("kind") or "melodic").strip().lower() != "percussion":
            return track
    return None


def _track_notes(track) -> list:
    if not isinstance(track, dict):
        return []
    notes = track.get("notes") if isinstance(track.get("notes"), list) else []
    out = []
    for note in notes:
        if not isinstance(note, dict):
            continue
        try:
            pitch = int(round(float(note.get("pitch"))))
        except (TypeError, ValueError):
            continue
        start = _as_float(note.get("start"), 0.0)
        dur = _as_float(note.get("dur", note.get("duration")), 0.0)
        if dur <= 0:
            continue
        out.append({"start": start, "dur": dur, "pitch": pitch, "name": str(note.get("name") or "").strip(),
                    "vel": _as_int(note.get("vel"), 90), "section": note.get("section")})
    out.sort(key=lambda n: (n["start"], n["pitch"]))
    return out


def _energy_bar(energy: float) -> str:
    n = max(1, min(10, int(round(_as_float(energy, 0.6) * 10))))
    return "●" * n + "○" * (10 - n)


# ---------------------------------------------------------------------------
# 主旋律按小节切分（纯数据，供 score.md 与测试复用）
# ---------------------------------------------------------------------------

def lead_bar_data(project: dict) -> dict:
    """把 lead 轨音符按段、按小节切分。

    返回 {"available": bool, "bpb": float, "lead": dict|None,
          "sections": [{"id","name","start_bar","bars","start_beat","beats_per_bar","bars":[
              {"bar": 全局小节号(0-based), "section_bar": 段内小节号(0-based),
               "tokens": [{"kind":"note"|"rest", "pitch": int|None, "beats": float,
                           "tie_in": bool, "tie_out": bool, "raw_start": float}],
               "notes": [...]
          ]}]}
    """
    project = project if isinstance(project, dict) else {}
    form = project.get("form") if isinstance(project.get("form"), list) else []
    form = [s for s in form if isinstance(s, dict)]
    bpb = _beats_per_bar(project, form)
    lead = _lead_track(project)
    result = {"available": False, "bpb": bpb, "lead": lead, "sections": []}
    if not form:
        # 没有 form 时按 lead 音符总长生成一个虚拟段
        notes = _track_notes(lead)
        if not notes:
            return result
        total = max(n["start"] + n["dur"] for n in notes)
        bars = max(1, int(round(total / bpb + 1e-9)))
        form = [{"id": "A", "name": "全曲", "bars": bars, "start_bar": 0, "start_beat": 0.0,
                 "duration_beats": bars * bpb, "energy": 0.7}]
    notes = _track_notes(lead)
    if not notes:
        return result
    result["available"] = True

    for section in form:
        sid = str(section.get("id") or "")
        s_start = _as_float(section.get("start_beat"), 0.0)
        s_beats = _as_float(section.get("duration_beats"), 0.0)
        bars = _as_int(section.get("bars"), 0)
        if bars <= 0:
            bars = max(1, int(round(s_beats / bpb))) if s_beats > 0 else 0
        s_start_bar = _as_int(section.get("start_bar"), int(round(s_start / bpb)))
        sec_out = {"id": sid, "name": _section_label(section), "start_bar": s_start_bar, "n_bars": bars,
                   "start_beat": s_start, "beats_per_bar": bpb, "bars": []}
        for bi in range(bars):
            bar_start = s_start + bi * bpb
            bar_end = bar_start + bpb
            tokens = []
            bar_notes = []
            cursor = bar_start
            for note in notes:
                n_start, n_end = note["start"], note["start"] + note["dur"]
                if n_end <= bar_start + 1e-6 or n_start >= bar_end - 1e-6:
                    continue
                seg_start = max(n_start, bar_start)
                seg_end = min(n_end, bar_end)
                seg_dur = seg_end - seg_start
                if seg_dur <= 1e-6:
                    continue
                if seg_start > cursor + 1e-6:
                    tokens.append({"kind": "rest", "pitch": None, "beats": round(seg_start - cursor, 6),
                                   "tie_in": False, "tie_out": False, "raw_start": cursor})
                tokens.append({
                    "kind": "note", "pitch": note["pitch"], "beats": round(seg_dur, 6),
                    "tie_in": n_start < bar_start - 1e-6, "tie_out": n_end > bar_end + 1e-6,
                    "raw_start": n_start, "vel": note["vel"],
                })
                bar_notes.append(note)
                cursor = max(cursor, seg_end)
            if cursor < bar_end - 1e-6:
                tokens.append({"kind": "rest", "pitch": None, "beats": round(bar_end - cursor, 6),
                               "tie_in": False, "tie_out": False, "raw_start": cursor})
            sec_out["bars"].append({"bar": s_start_bar + bi, "section_bar": bi, "tokens": tokens,
                                    "notes": bar_notes, "start_beat": bar_start})
        result["sections"].append(sec_out)
    return result


def token_text(token: dict, scale_pcs: list, tonic_pc: int, with_beats: bool = True) -> str:
    """单个 token -> 文本，如 5(1)、0(½)、~2'(½)~。"""
    beats = fmt_beats(token.get("beats", 0.0))
    if token.get("kind") == "rest":
        return f"0({beats})" if with_beats else "0"
    p = token.get("pitch")
    digit = jianpu_pitch(p, scale_pcs, tonic_pc)
    body = f"{digit}({beats})" if with_beats else digit
    if token.get("tie_in"):
        body = "~" + body
    if token.get("tie_out"):
        body = body + "~"
    return body


def token_note_name(token: dict, with_beats: bool = True) -> str:
    beats = fmt_beats(token.get("beats", 0.0))
    if token.get("kind") == "rest":
        return "—" if not with_beats else f"—({beats})"
    name = note_name(token.get("pitch"))
    body = f"{name}({beats})" if with_beats else name
    if token.get("tie_in"):
        body = "~" + body
    if token.get("tie_out"):
        body = body + "~"
    return body


# ---------------------------------------------------------------------------
# 文本生成
# ---------------------------------------------------------------------------

def _build_score(project: dict) -> str:
    project = project if isinstance(project, dict) else {}
    form = project.get("form") if isinstance(project.get("form"), list) else []
    form = [s for s in form if isinstance(s, dict)]
    info = scale_info(project)
    scale_pcs, tonic_pc = info["scale_pcs"], info["tonic_pc"]
    bpb = _beats_per_bar(project, form)
    title = str(project.get("title") or "未命名作品")
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    style_name = str(style.get("name") or style.get("id") or "—")
    style_en = str(style.get("name_en") or "").strip()
    bpm = _as_float(project.get("bpm"), 90.0)
    meter = str(project.get("meter") or "").strip()
    if not meter:
        # 由 bpb 反推一个合理拍号（缺 meter 时；3 拍默认按 6/8 处理——正常工程都会显式带 meter）
        meter = "4/4" if abs(bpb - 4) < 0.01 else ("6/8" if abs(bpb - 3) < 0.01 else "4/4")
    total_beats = _as_float(project.get("total_beats"), 0.0)
    if total_beats <= 0:
        total_beats = sum(_as_float(s.get("duration_beats"), 0.0) for s in form)
    duration_s = _as_float(project.get("duration_seconds"), total_beats * 60.0 / bpm if bpm else 0.0)
    key_text = info["key_text"]
    instruments = project.get("instruments") if isinstance(project.get("instruments"), list) else []
    inst_names = []
    for item in instruments:
        nm = item.get("name") if isinstance(item, dict) else item
        if nm and str(nm) not in inst_names:
            inst_names.append(str(nm))
    tracks = project.get("tracks") if isinstance(project.get("tracks"), list) else []
    lead = _lead_track(project)
    lead_name = str((lead or {}).get("name") or (lead or {}).get("instrument") or "主旋律")
    lead_inst = str((lead or {}).get("instrument") or (lead or {}).get("instrument_id") or "—")
    lead_notes = _track_notes(lead)
    data = lead_bar_data(project)
    chords = project.get("chords") if isinstance(project.get("chords"), list) else []
    chord_by_bar = {}
    for chord in chords:
        if isinstance(chord, dict):
            chord_by_bar[_as_int(chord.get("bar"), -1)] = chord
    motif = project.get("motif") if isinstance(project.get("motif"), dict) else {}
    rhythm = project.get("rhythm_pattern") if isinstance(project.get("rhythm_pattern"), dict) else {}

    L = []
    add = L.append

    add(f"# 《{title}》简谱与和弦")
    if style_en:
        add(f"> {style_name} · {style_en} · 谱梦师 MuseSmith 自动生成")
    else:
        add("> 谱梦师 MuseSmith 自动生成")
    add("")
    add("## 一、基本信息")
    add("")
    add("| 项目 | 内容 |")
    add("|---|---|")
    add(f"| 曲名 | {title} |")
    add(f"| 曲风 | {style_name}{('（' + style_en + '）') if style_en else ''} |")
    add(f"| 情绪 | {project.get('mood') or '—'} |")
    add(f"| 速度 | {bpm:g} BPM（每分钟 {bpm:g} 拍，一拍 = 一个四分音符） |")
    add(f"| 拍号 | {meter}（每小节 {fmt_beats(bpb)} 拍） |")
    add(f"| 调号 | {info['display_label']} |")
    add(f"| 音阶 | {' '.join(info['scale_names'])} |")
    add(f"| 时长 / 曲式 | 约 {duration_s:.0f} 秒 · 共 {int(round(total_beats / bpb)) if bpb else 0} 小节 / {len(form)} 段 |")
    add(f"| 乐器 | {'、'.join(inst_names) if inst_names else '—'} |")
    add(f"| 主旋律轨 | {lead_name}（{lead_inst}） |")
    add("")
    if not lead_notes:
        add("> ⚠️ 当前工程里没有找到可用的主旋律音符（lead 轨可能为空），下面的简谱表格会尽量留空；请检查工程数据。")
        add("")

    # ---- 曲式表 ----
    add("## 二、曲式表（这首歌的“路线图”）")
    add("")
    add("| 段落 | 名称 | 小节 | 起点拍 | 拍数 | 能量 | 说明 |")
    add("|---|---|---|---|---|---|---|")
    for section in form:
        sid = str(section.get("id") or "")
        name = _section_label(section)
        bars = _as_int(section.get("bars"), 0)
        start_bar = _as_int(section.get("start_bar"), 0)
        s_start = _as_float(section.get("start_beat"), 0.0)
        s_beats = _as_float(section.get("duration_beats"), 0.0)
        energy = _as_float(section.get("energy"), 0.6)
        bar_range = f"第 {start_bar + 1}–{start_bar + bars} 小节" if bars > 0 else "—"
        desc = str(section.get("description") or "").replace("|", "／").strip() or "—"
        add(f"| {sid or '—'} | {name} | {bar_range} | {fmt_beats(s_start)} | {fmt_beats(s_beats)} | {energy:.2f} {_energy_bar(energy)} | {desc} |")
    add("")
    add("> 曲式 = 歌曲的段落安排。这首歌是「前奏 → A → A′ → B → A″ → 尾奏」的经典结构：先亮出主题，再重复加强，中间换一个对比段，最后回到主题并收尾。")
    add("")

    # ---- 读谱说明 ----
    add("## 三、简谱怎么读（30 秒上手）")
    add("")
    add(f"1. **调号 `{info['key_label']}`**：数字 `1` 就唱音名 **{note_name(info['tonic_ref_midi'])[:-1]}**（首调唱名 do），`2` 唱它上方第二个音级，依此类推。本谱音名对照见第四节。")
    meter_clean = meter.replace(" ", "")
    if "3/4" in meter_clean or (abs(bpb - 3.0) < 0.01 and "4" in meter_clean):
        beat_text = "3/4 数“1、2、3”，第 1 拍最重，像圆舞曲/华尔兹那样有摇摆感；本文件按四分音符拍来标拍数。"
    elif "6/8" in meter_clean or abs(bpb - 3.0) < 0.01:
        beat_text = "6/8 通常按“1-2-3、2-2-3”两个大拍来律动（每小节 6 个八分音符 = 3 拍），本文件仍然按四分音符拍来标拍数。"
    else:
        beat_text = "4/4 数“1、2、3、4”，第 1 拍最重、第 3 拍次重；本文件按四分音符拍来标拍数。"
    add(f"2. **拍号 {meter}**：以四分音符为一拍，每小节 {fmt_beats(bpb)} 拍。{beat_text}")
    add(f"3. **速度 {bpm:g} BPM**：一分钟有 {bpm:g} 拍；一拍大约 {60.0 / bpm if bpm else 0:.2f} 秒。")
    add("4. **音区**：数字右上角加 `'` 表示高八度（`1'` 比 `1` 高一个八度），加两个 `''` 再高八度；加 `,` 表示低八度（`1,` 比 `1` 低一个八度）。没有符号就是中音区。")
    add("5. **时值（拍数）**：本文件在每个数字后面的括号里直接写拍数，例如 `5(1)` = 四分音符（1 拍）、`5(½)` = 八分音符（半拍）、`5(¼)` = 十六分音符、`5(2)` = 二分音符。括号里的数字就是“这个音要保持几拍”。")
    add("6. **休止**：`0(½)` 表示停半拍，`0(1)` 表示停一拍。")
    add("7. **延音线 `~`**：`~5(½)` 表示这个音是上一小节/上一个音延续过来的，不重新起音；`5(2)~` 表示这个音要延续到下一小节。")
    add("8. **临时升降**：`#4` 表示把第 4 级升高半音，`b7` 表示把第 7 级降低半音。本曲主旋律基本都在调内，偶有出现也按这个读。")
    add("9. 数字唱名对应：1 do、2 re、3 mi、4 fa、5 sol、6 la、7 si（首调唱名，随调号移动）。")
    add("")
    add(f"**无点的 `1` 在本谱里是 {note_name(info['tonic_ref_midi'])}（MIDI {info['tonic_ref_midi']}）。** 在钢琴上找到这个音，右侧就是 2、3……，左侧就是低音。")
    add("")
    if info["mode"] not in ("major", "minor"):
        add(f"> **调式提示**：本曲用的是 **{info['key_display']}**（{info['key_text']}），不是普通大调或小调。它的音阶是 **{' '.join(info['scale_names'])}**，听感关键词：{info.get('mode_mood') or '—'}。简谱的 `1` 仍然代表主音 **{info['tonic_name']}**，`2`–`7` 按这条音阶往上排，所以某些音级（如 3、6、7 级）与常见大小调不一样；照着本谱唱/弹就是对的。")
        add("")

    # ---- 音名对照 ----
    add(f"## 四、音名对照（{info['key_label']}）")
    add("")
    add("| 简谱 | 唱名 | 音名（中音区） | 高八度 | 低八度 |")
    add("|---|---|---|---|---|")
    solfege = ["do", "re", "mi", "fa", "sol", "la", "si"]
    for i in range(7):
        ref = _degree_ref(scale_pcs, tonic_pc, i)
        add(f"| {i + 1} | {solfege[i]} | {note_name(ref)} | {jianpu_pitch(ref + 12, scale_pcs, tonic_pc)} = {note_name(ref + 12)} | {jianpu_pitch(ref - 12, scale_pcs, tonic_pc)} = {note_name(ref - 12)} |")
    add("")
    ref5 = _degree_ref(scale_pcs, tonic_pc, 4)
    add(f"> 上表的“高八度”写法就是数字后加 `'`，“低八度”写法是数字后加 `,`。比如在 {info['key_label']} 时，`5'` 就是 {note_name(ref5 + 12)}，`5,` 就是 {note_name(ref5 - 12)}。")
    add("")

    # ---- 主旋律简谱 ----
    add("## 五、主旋律简谱（按段、按小节）")
    add("")
    add(f"> 对应音频里的 **{lead_name}** 轨（{lead_inst}）。表格每行一小节；「简谱」列的数字与括号是“音级 + 拍数”，「音名」列是与之一一对应的音名 + 拍数。`0` 是休止，`~` 是延音。")
    add("")
    if not data["available"]:
        add("_（没有可用的主旋律音符。）_")
        add("")
    else:
        for sec in data["sections"]:
            add(f"### {sec['name']}（第 {sec['start_bar'] + 1}–{sec['start_bar'] + sec['n_bars']} 小节）")
            add("")
            add("| 小节 | 简谱（音级 + 拍数） | 音名（音名 + 拍数） |")
            add("|---|---|---|")
            for bar in sec["bars"]:
                jp = " ".join(token_text(t, scale_pcs, tonic_pc) for t in bar["tokens"]) or "—"
                nm = " ".join(token_note_name(t) for t in bar["tokens"]) or "—"
                add(f"| 第 {bar['bar'] + 1} 小节 | {jp} | {nm} |")
            add("")

    # ---- 每段说明 ----
    add("## 六、每段在做什么（动机 / 乐句 / 前奏尾奏）")
    add("")
    motif_name = str(motif.get("name") or "核心动机")
    for section in form:
        sid = str(section.get("id") or "")
        name = _section_label(section)
        s_start = _as_float(section.get("start_beat"), 0.0)
        s_beats = _as_float(section.get("duration_beats"), 0.0)
        s_end = s_start + s_beats
        energy = _as_float(section.get("energy"), 0.6)
        desc = str(section.get("description") or "").strip()
        own = [n for n in lead_notes if n["start"] >= s_start - 1e-6 and n["start"] < s_end - 1e-6]
        add(f"### {name}（能量 {energy:.2f}）")
        add("")
        if desc:
            add(f"- **编曲意图**：{desc}")
        if own:
            lo = min(n["pitch"] for n in own)
            hi = max(n["pitch"] for n in own)
            add(f"- **主旋律**：{len(own)} 个音，音域 {note_name(lo)}–{note_name(hi)}；最高音出现在第 {_highest_bar(own, bpb) + 1} 小节附近。")
            if sid in ("intro",):
                add("- **听感**：前奏把主题动机的片段先“露一点”，通常能量较低，给听众一个进入的入口。")
            elif sid == "outro":
                add("- **听感**：尾奏回到熟悉的材料并慢慢收束，像把话说完后轻轻合上书。")
            elif sid in ("A", "A2"):
                add(f"- **听感**：以动机「{motif_name}」为种子展开——先说出记忆点，再用重复和变化补成完整乐句。")
            elif sid == "B":
                add("- **听感**：对比段，通常换了和声走向/音区/节奏，情绪被推高，是整首歌的“转折点”。")
            elif sid == "A3":
                add(f"- **听感**：主题最后一次回归，动机「{motif_name}」被加厚、推到最饱满。")
        elif sid == "intro":
            add("- **主旋律**：本段还没有 lead 进入，主要由伴奏/节奏铺垫氛围。")
        elif sid == "outro":
            add("- **主旋律**：本段没有新的 lead 音符，由伴奏收尾、留白。")
        else:
            add("- **主旋律**：本段 lead 轨没有音符（可能交给其他乐器/伴奏承担）。")
        add("")

    add("> **动机**（motif）：2–5 个音组成、让人一听就记住的“音乐种子”，像一句话的开头。")
    add("> **乐句**（phrase）：由几个动机/音型拼成的一小段旋律，通常 2–4 小节，像一句话的长度。")
    add("> **曲式**（form）：整首歌的段落安排（前奏—A—A′—B—A″—尾奏），决定“什么时候重复、什么时候换新”。")
    add("")

    # ---- 动机 / 节奏型 ----
    add("## 七、动机与节奏型")
    add("")
    add(f"- **动机名称**：{motif_name}")
    mdesc = str(motif.get("description") or "").strip()
    if mdesc:
        add(f"- **动机说明**：{mdesc}")
    mnotes = motif.get("notes") if isinstance(motif.get("notes"), list) else []
    if mnotes:
        parts_jp = []
        parts_nm = []
        total_m = 0.0
        for note in mnotes:
            if not isinstance(note, dict):
                continue
            try:
                p = int(round(float(note.get("pitch"))))
            except (TypeError, ValueError):
                continue
            b = _as_float(note.get("beats", note.get("dur")), 0.0)
            if b <= 0:
                continue
            total_m += b
            parts_jp.append(f"{jianpu_pitch(p, scale_pcs, tonic_pc)}({fmt_beats(b)})")
            parts_nm.append(f"{note_name(p)}({fmt_beats(b)})")
        if parts_jp:
            add(f"- **动机简谱**：{' '.join(parts_jp)}")
            add(f"- **动机音名**：{' '.join(parts_nm)}（共 {fmt_beats(total_m)} 拍 = {fmt_beats(total_m / bpb if bpb else 0)} 小节）")
            add("- **怎么用**：A 段把动机说完整；A′ 段重复并做变化（加花、换尾音）；B 段换新材料制造对比；A″ 段让动机回归并加厚。")
    else:
        add("- 本工程未提供动机音符数据；可以在 A 段主旋律开头找到这首歌的记忆点。")
    if rhythm:
        rname = str(rhythm.get("name") or "").strip()
        rdesc = str(rhythm.get("description") or "").strip()
        pat = rhythm.get("pattern") if isinstance(rhythm.get("pattern"), list) else []
        if rname:
            add(f"- **节奏型**：{rname}" + (f"——{rdesc}" if rdesc else ""))
        if pat:
            add(f"- **节奏型时值序列**：{' '.join(str(x) for x in pat[:16])}（单位：拍）")
    add("")

    # ---- 和弦 ----
    add("## 八、和弦进行")
    add("")
    if chords:
        add("| 小节 | 段落 | 和弦标记 | 和弦名称 | 和弦音（音名） |")
        add("|---|---|---|---|---|")
        for chord in chords:
            if not isinstance(chord, dict):
                continue
            bar = _as_int(chord.get("bar"), -1)
            sec_name = _section_name_for_bar(form, bar, bpb)
            symbol = str(chord.get("symbol") or "—")
            cname = str(chord.get("name") or "—")
            cnotes = chord.get("notes") if isinstance(chord.get("notes"), list) else []
            names = []
            for p in cnotes:
                try:
                    names.append(note_name(int(round(float(p)))))
                except (TypeError, ValueError):
                    continue
            add(f"| 第 {bar + 1} 小节 | {sec_name} | {symbol} | {cname} | {' · '.join(names) if names else '—'} |")
        add("")
        add("**按段速览：**")
        add("")
        for section in form:
            s_start_bar = _as_int(section.get("start_bar"), 0)
            bars = _as_int(section.get("bars"), 0)
            syms = []
            for b in range(s_start_bar, s_start_bar + bars):
                c = chord_by_bar.get(b)
                syms.append(str(c.get("symbol") or "—") if c else "—")
            add(f"- {_section_label(section)}：{' | '.join(syms)}")
        add("")
        add("> **和弦标记怎么读**：`D` = D 大三和弦（D–F#–A）；`Bm` = B 小三和弦（B–D–F#）；`dim` = 减三和弦（根音 + 小三度 + 减五度）；`aug` = 增三和弦；`G`、`A` 同理；带有 `7` 的是七和弦（多一个七度音）；`sus4` 是把三度音换成四度音。伴奏乐器（竖琴/钢琴/吉他）一般把和弦音拆开依次弹（琶音），不一定同时按下去。")
        add("> 主旋律在强拍上多落在对应小节的和弦音上，这样听起来稳定、不打架；经过音、弱拍音可以不在和弦里。")
    else:
        add("_本工程未提供和弦数据。_")
    add("")

    # ---- B 段说明 ----
    add("## 九、B 段说明（对比段）")
    add("")
    bsec = next((s for s in form if str(s.get("id") or "") == "B"), None)
    if bsec is None:
        add("_本工程曲式中没有 B 段。_")
    else:
        b_start = _as_float(bsec.get("start_beat"), 0.0)
        b_beats = _as_float(bsec.get("duration_beats"), 0.0)
        b_end = b_start + b_beats
        b_notes = [n for n in lead_notes if n["start"] >= b_start - 1e-6 and n["start"] < b_end - 1e-6]
        b_chords = []
        s_start_bar = _as_int(bsec.get("start_bar"), 0)
        for b in range(s_start_bar, s_start_bar + _as_int(bsec.get("bars"), 0)):
            c = chord_by_bar.get(b)
            if c:
                b_chords.append(str(c.get("symbol") or "—"))
        add(f"- **段落位置**：第 {s_start_bar + 1}–{s_start_bar + _as_int(bsec.get('bars'), 0)} 小节，能量 {_as_float(bsec.get('energy'), 0.8):.2f}（全曲通常最高）。")
        bdesc = str(bsec.get("description") or "").strip()
        add(f"- **编曲意图**：{bdesc or '换和声走向 / 音区 / 节奏，把情绪推到高点。'}")
        if b_chords:
            add(f"- **B 段和弦进行**：{' | '.join(b_chords)}。")
        if b_notes:
            lo = min(n["pitch"] for n in b_notes)
            hi = max(n["pitch"] for n in b_notes)
            add(f"- **B 段主旋律**：{len(b_notes)} 个音，音域 {note_name(lo)}–{note_name(hi)}。")
        add("- **和 A 段比**：A 段负责把动机（记忆点）说清楚，B 段负责“换个说法”制造新鲜感和高点；听的时候留意旋律音区、节奏密度和伴奏织体的变化。")
        add("- **演奏/编曲提示**：B 段可以把鼓/低音做得更满、和声铺得更厚，但要给主旋律留出位置；如果加了新乐器，记得在 B 段进入、A″ 段延续。")
    add("")

    # ---- 统计 / 练习 ----
    add("## 十、主旋律小统计与练习建议")
    add("")
    if lead_notes:
        lo = min(n["pitch"] for n in lead_notes)
        hi = max(n["pitch"] for n in lead_notes)
        add(f"- 主旋律共 **{len(lead_notes)}** 个音，最低 {note_name(lo)}，最高 {note_name(hi)}，音域约 {hi - lo} 个半音。")
        add(f"- 平均每小节约 {len(lead_notes) / max(1, int(round(total_beats / bpb))) :.1f} 个音。")
        add("- **练习顺序**：先只唱/弹 A 段前两小节（动机），熟练后接上 A 段剩下的小节 → A′ 段 → B 段 → A″ 段 → 尾奏。")
        add("- **慢练**：把速度降到 60–70 BPM 跟节拍器；八分音符先两两合并成“长—短”的感觉，再逐渐提速。")
        add("- **唱名**：用“do re mi fa sol la si”唱数字；`1'` 是高音 do，`1,` 是低音 do。")
        add("- **和声意识**：唱/弹到小节线附近的音时，对照第八节的和弦，感受“旋律落在和弦音上”的稳定感。")
    else:
        add("- 暂无主旋律统计。")
    add("")
    add("---")
    add("")
    add("*本文件由谱梦师 MuseSmith 根据工程 project.json 自动生成；简谱数字与 lead 轨音符一一对应。*")
    add("")
    return "\n".join(L) + "\n"


def _section_name_for_bar(form: list, bar: int, bpb: float) -> str:
    for section in form:
        start_bar = _as_int(section.get("start_bar"), int(_as_float(section.get("start_beat"), 0.0) / bpb) if bpb else 0)
        bars = _as_int(section.get("bars"), 0)
        if start_bar <= bar < start_bar + bars:
            return _section_label(section)
    return "—"


def _highest_bar(notes: list, bpb: float) -> int:
    if not notes or bpb <= 0:
        return 0
    hi = max(notes, key=lambda n: n["pitch"])
    return int(hi["start"] // bpb)


def write_score(project: dict, out_dir) -> str:
    """写 <out_dir>/score.md；返回 "score.md"。"""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    path = out_path / "score.md"
    write_text_atomic(path, _build_score(project))
    return "score.md"


__all__ = ["write_score", "jianpu_pitch", "jianpu_token", "note_name", "scale_info", "lead_bar_data",
           "token_text", "token_note_name", "fmt_beats"]
