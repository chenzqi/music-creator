"""乐理小工具：音名 / MIDI / 音阶 / 调式 / 和弦 / 拍号。

全部是纯函数、纯标准库，供 engine / validator / revise 共用。
项目中所有时间单位都是「四分音符拍」，音高用 MIDI 号（C4 = 60）。

约定：本应用的调性使用升号侧拼写（D major、E minor、B minor……），
音名一律用 `C, C#, D, D#, E, F, F#, G, G#, A, A#, B` 这组拼写，避免
同一个音在不同地方出现升/降两种写法。
"""
from __future__ import annotations

import math
import re

# ---------------------------------------------------------------------------
# 音名与 MIDI
# ---------------------------------------------------------------------------

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
NOTE_TO_PC = {
    "C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5,
    "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11,
}
PC_TO_SHARP_NAME = {pc: NOTE_NAMES[pc] for pc in range(12)}

# 调式音阶（半音偏移表，相对主音）
SCALES: dict[str, list[int]] = {
    "major": [0, 2, 4, 5, 7, 9, 11],
    "minor": [0, 2, 3, 5, 7, 8, 10],       # 自然小调
    "dorian": [0, 2, 3, 5, 7, 9, 10],
    "phrygian": [0, 1, 3, 5, 7, 8, 10],
    "lydian": [0, 2, 4, 6, 7, 9, 11],
    "mixolydian": [0, 2, 4, 5, 7, 9, 10],
    "aeolian": [0, 2, 3, 5, 7, 8, 10],
    "ionian": [0, 2, 4, 5, 7, 9, 11],
    # v1.2 新增调式
    "locrian": [0, 1, 3, 5, 6, 8, 10],
    "harmonic_minor": [0, 2, 3, 5, 7, 8, 11],
    "phrygian_dominant": [0, 1, 4, 5, 7, 8, 10],  # Hijaz / 木卡姆色彩
}

MODE_ALIASES = {
    "major": "major", "maj": "major", "ionian": "ionian", "大调": "major", "大调（伊奥尼亚）": "major",
    "minor": "minor", "min": "minor", "aeolian": "aeolian", "小调": "minor", "小调（爱奥尼亚 / 自然小调）": "minor",
    "dorian": "dorian", "多利亚": "dorian", "多利亚调式": "dorian",
    "phrygian": "phrygian", "弗里吉亚": "phrygian", "弗里吉亚调式": "phrygian",
    "lydian": "lydian", "利底亚": "lydian", "利底亚调式": "lydian",
    "mixolydian": "mixolydian", "混合利底亚": "mixolydian", "混合利底亚调式": "mixolydian",
    "locrian": "locrian", "洛克里亚": "locrian", "洛克里亚调式": "locrian",
    "harmonic_minor": "harmonic_minor", "harmonicminor": "harmonic_minor",
    "和声小调": "harmonic_minor",
    "phrygian_dominant": "phrygian_dominant", "phrygiandominant": "phrygian_dominant",
    "hijaz": "phrygian_dominant", "弗里吉亚属": "phrygian_dominant", "弗里吉亚属调式": "phrygian_dominant",
}

MODE_CN = {
    "major": "大调", "ionian": "大调", "minor": "小调", "aeolian": "小调",
    "dorian": "多利亚调式", "phrygian": "弗里吉亚调式",
    "lydian": "利底亚调式", "mixolydian": "混合利底亚调式",
    "locrian": "洛克里亚调式", "harmonic_minor": "和声小调",
    "phrygian_dominant": "弗里吉亚属",
}

#: v1.2 可选的 9 种调式（与 data/options.json 的 modes[].id 一致）
MODE_IDS = ["major", "minor", "dorian", "phrygian", "lydian", "mixolydian", "locrian", "harmonic_minor", "phrygian_dominant"]
#: 12 个主音（升号侧拼写，与 data/options.json 的 keys 一致）
KEY_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# 常用时值（拍）
HALF = 2.0
QUARTER = 1.0
EIGHTH = 0.5
DOTTED_QUARTER = 1.5
EPS = 1e-6


def midi_to_name(midi: int | float) -> str:
    """MIDI 号 → 音名，如 74 → 'D5'（C4 = 60）。"""
    m = int(round(float(midi)))
    return f"{NOTE_NAMES[m % 12]}{m // 12 - 1}"


def name_to_midi(name: str) -> int:
    """音名 → MIDI 号，如 'D5' → 74。支持 'C#4'、'Db4'。"""
    match = re.match(r"^\s*([A-Ga-g][#b]?)(-?\d+)\s*$", str(name))
    if not match:
        raise ValueError(f"无法识别的音名：{name!r}")
    pc = NOTE_TO_PC[match.group(1).capitalize()]
    octave = int(match.group(2))
    return (octave + 1) * 12 + pc


def pitch_class(pitch: int | float) -> int:
    return int(round(float(pitch))) % 12


def pc_name(pc: int) -> str:
    """音级 → 升号拼写音名（不带八度）。"""
    return PC_TO_SHARP_NAME[int(pc) % 12]


# ---------------------------------------------------------------------------
# 调性 / 音阶
# ---------------------------------------------------------------------------

_KEY_RE = re.compile(r"^\s*([A-Ga-g][#b]?)\s*(.*?)\s*$")


def parse_key(key: str) -> tuple[int, str, str]:
    """解析 'D major'、'E minor'、'D 大调' 等写法。

    返回 (主音 pitch class, 调式 key, 主音拼写)。无法识别时抛 ValueError。
    """
    match = _KEY_RE.match(str(key or ""))
    if not match:
        raise ValueError(f"无法识别的调性：{key!r}（应形如 'D major'）")
    root_raw = match.group(1)
    root = root_raw[0].upper() + root_raw[1:]
    mode_raw = (match.group(2) or "major").strip().lower()
    mode = MODE_ALIASES.get(mode_raw)
    if mode is None:
        for variant in (mode_raw.replace(" ", ""), mode_raw.replace(" ", "_"), mode_raw.replace("-", "_"), mode_raw.replace("-", "")):
            mode = MODE_ALIASES.get(variant)
            if mode is not None:
                break
    if mode is None:
        raise ValueError(f"无法识别的调式：{mode_raw!r}（可用 {'/'.join(MODE_IDS)} 等）")
    if root not in NOTE_TO_PC:
        raise ValueError(f"无法识别的调性主音：{root!r}")
    root_pc = NOTE_TO_PC[root]
    return root_pc, mode, root


def key_display_cn(key: str) -> str:
    """把 'D major' 写成中文友好的 'D 大调'；解析失败则原样返回。"""
    try:
        root_pc, mode, _ = parse_key(key)
    except ValueError:
        return str(key)
    return f"{pc_name(root_pc)} {MODE_CN.get(mode, mode)}"


def scale_pcs(key: str) -> list[int]:
    """调性对应的 7 个音级（按主音向上排列）。"""
    root_pc, mode, _ = parse_key(key)
    return [(root_pc + step) % 12 for step in SCALES[mode]]


def scale_notes(key: str) -> list[str]:
    """调性音阶的音名列表，如 D major → ['D','E','F#','G','A','B','C#']。"""
    return [pc_name(pc) for pc in scale_pcs(key)]


def scale_degree_pitches(scale_pcs_list: list[int], lo: int, hi: int) -> list[int]:
    """某个音阶在 [lo, hi] 内的全部 MIDI 音高（升序）。"""
    pcs = set(scale_pcs_list)
    return [m for m in range(int(lo), int(hi) + 1) if m % 12 in pcs]


def nearest_with_pcs(pitch: int | float, pcs: set[int] | list[int] | tuple[int, ...],
                     lo: int, hi: int) -> int | None:
    """在 [lo, hi] 内找 pitch class 属于 pcs 且离 pitch 最近的 MIDI 音高（并列取较低者）。"""
    pcs = set(pcs)
    target = float(pitch)
    best: int | None = None
    best_key: tuple[float, int] | None = None
    for midi in range(int(lo), int(hi) + 1):
        if midi % 12 not in pcs:
            continue
        key = (abs(midi - target), midi)
        if best_key is None or key < best_key:
            best, best_key = midi, key
    return best


# ---------------------------------------------------------------------------
# 和弦
# ---------------------------------------------------------------------------

_CHORD_RE = re.compile(r"^\s*([A-Ga-g][#b]?)(.*?)\s*$")
CHORD_INTERVALS: dict[str, list[int]] = {
    "": [0, 4, 7],          # 大三和弦
    "m": [0, 3, 7],         # 小三和弦
    "dim": [0, 3, 6],
    "aug": [0, 4, 8],
    "7": [0, 4, 7, 10],
    "m7": [0, 3, 7, 10],
    "maj7": [0, 4, 7, 11],
    "sus4": [0, 5, 7],
    "sus2": [0, 2, 7],
}
CHORD_NAMES_CN = {
    "": "大三和弦", "m": "小三和弦", "dim": "减三和弦", "aug": "增三和弦",
    "7": "属七和弦", "m7": "小七和弦", "maj7": "大七和弦", "sus4": "挂四和弦", "sus2": "挂二和弦",
}


def parse_chord(symbol: str) -> tuple[int, str, str]:
    """解析和弦记号（如 'D'、'Bm'、'F#m'、'G7'）。

    返回 (根音 pitch class, 根音拼写, 后缀 quality)。
    """
    match = _CHORD_RE.match(str(symbol or ""))
    if not match:
        raise ValueError(f"无法识别的和弦记号：{symbol!r}")
    root_raw = match.group(1)
    root = root_raw[0].upper() + root_raw[1:]
    suffix = match.group(2)
    if suffix not in CHORD_INTERVALS:
        raise ValueError(f"不支持的和弦类型：{symbol!r}（后缀 {suffix!r} 未知）")
    if root not in NOTE_TO_PC:
        raise ValueError(f"无法识别的和弦根音：{symbol!r}")
    return NOTE_TO_PC[root], root, suffix


def chord_pcs(symbol: str) -> list[int]:
    """和弦包含的音级（按根音向上排列）。"""
    root_pc, _, suffix = parse_chord(symbol)
    return [(root_pc + step) % 12 for step in CHORD_INTERVALS[suffix]]


def chord_name_cn(symbol: str) -> str:
    """中文说明，如 'D 大三和弦'、'Bm 小三和弦'。"""
    _, root, suffix = parse_chord(symbol)
    return f"{root} {CHORD_NAMES_CN[suffix]}"


def chord_voicing(symbol: str, root_octave: int = 3) -> list[int]:
    """和弦的根位置排列（三/七和弦），根音落在指定八度附近。

    例：D → [50, 54, 57]（D3 F#3 A3）；root_octave=3 表示根音落在 C3–B3 这一组。
    返回的 MIDI 音高升序排列。
    """
    root_pc, _, suffix = parse_chord(symbol)
    base = (root_octave + 1) * 12  # C3 = 48
    root_midi = base + ((root_pc - base) % 12)
    notes = sorted(root_midi + step for step in CHORD_INTERVALS[suffix])
    return notes


def is_diatonic_chord(symbol: str, scale_pcs_list: list[int]) -> bool:
    """和弦的所有音级是否都在给定音阶内。"""
    pcs = set(scale_pcs_list)
    return all(pc in pcs for pc in chord_pcs(symbol))


def remap_progression_symbols(symbols: list[str], from_key: str, to_key: str) -> list[str]:
    """把一串和弦记号从 from_key 的调内进行映射到 to_key 的调内进行。

    规则（契约 V1.2 §3.1）：保留和弦在原调中的级数（根音在音阶中的位置），
    再按目标音阶在该级数上「叠三度」构造三和弦，自动得出大三 / 小三 / 减三 / 增三；
    少数无法归类的情况退化为大三和弦。例如 D major 的 [D, G, D, A] 映射到 D dorian
    得到 [Dm, G, Dm, Am]。
    """
    from_pcs = scale_pcs(from_key)
    to_pcs = scale_pcs(to_key)
    out: list[str] = []
    for symbol in symbols:
        root_pc, _, _ = parse_chord(symbol)
        if root_pc not in from_pcs:
            raise ValueError(f"和弦 {symbol!r} 的根音不在原调 {from_key} 的音阶内，无法重映射")
        degree = from_pcs.index(root_pc)
        new_root = to_pcs[degree]
        third = (to_pcs[(degree + 2) % 7] - new_root) % 12
        fifth = (to_pcs[(degree + 4) % 7] - new_root) % 12
        if (third, fifth) == (4, 7):
            suffix = ""
        elif (third, fifth) == (3, 7):
            suffix = "m"
        elif (third, fifth) == (3, 6):
            suffix = "dim"
        elif (third, fifth) == (4, 8):
            suffix = "aug"
        else:  # 极少见的叠置（如减五度+大三度），按大三和弦兜底，保证调内可用
            suffix = ""
        out.append(f"{pc_name(new_root)}{suffix}")
    return out


# ---------------------------------------------------------------------------
# 拍号 / 节拍
# ---------------------------------------------------------------------------

def meter_beats_per_bar(meter: str) -> float:
    """拍号 → 每小节拍数（四分音符拍）。4/4→4，6/8→3，3/4→3。"""
    try:
        num_s, den_s = str(meter).split("/")
        num, den = int(num_s), int(den_s)
    except Exception as exc:  # noqa: BLE001 - 给出友好错误
        raise ValueError(f"无法识别的拍号：{meter!r}（应形如 '4/4' 或 '6/8'）") from exc
    if num <= 0 or den <= 0:
        raise ValueError(f"拍号不合法：{meter!r}")
    return num * 4.0 / den


def strong_beat_offsets(meter: str) -> list[float]:
    """每小节的「强拍」位置（相对小节起点的拍偏移）。

    契约 §4.3：4/4 取第 0、2 拍；6/8 取第 0、1.5 拍；3/4 取第 0、2 拍；
    其它拍号退化为第 0 拍与中点。
    """
    num_s, den_s = str(meter).split("/")
    num, den = int(num_s), int(den_s)
    if num == 4 and den == 4:
        return [0.0, 2.0]
    if num == 6 and den == 8:
        return [0.0, 1.5]
    if num == 3 and den == 4:
        return [0.0, 2.0]
    bpb = meter_beats_per_bar(meter)
    return [0.0, bpb / 2.0] if bpb >= 2 else [0.0]


def bar_index(beat: float, beats_per_bar: float) -> int:
    """全曲拍位置 → 小节序号（0 起）。"""
    return int(math.floor((float(beat) + EPS) / beats_per_bar))


def beat_in_bar(beat: float, beats_per_bar: float) -> float:
    """全曲拍位置 → 小节内偏移（0 ≤ 偏移 < beats_per_bar）。"""
    bar = bar_index(beat, beats_per_bar)
    return float(beat) - bar * beats_per_bar


def is_strong_beat(beat: float, meter: str) -> bool:
    """该拍位置是否落在小节强拍上。"""
    bpb = meter_beats_per_bar(meter)
    offset = beat_in_bar(beat, bpb)
    return any(abs(offset - strong) < 1e-6 for strong in strong_beat_offsets(meter))


def normalize_meter(meter: str) -> str:
    """规整拍号字符串，如 '4 / 4' → '4/4'。"""
    num_s, den_s = str(meter).replace(" ", "").split("/")
    return f"{int(num_s)}/{int(den_s)}"


__all__ = [
    "NOTE_NAMES", "NOTE_TO_PC", "PC_TO_SHARP_NAME", "SCALES", "MODE_CN", "MODE_IDS", "KEY_NAMES", "EPS",
    "midi_to_name", "name_to_midi", "pitch_class", "pc_name",
    "parse_key", "key_display_cn", "scale_pcs", "scale_notes",
    "scale_degree_pitches", "nearest_with_pcs",
    "parse_chord", "chord_pcs", "chord_name_cn", "chord_voicing", "is_diatonic_chord",
    "remap_progression_symbols",
    "meter_beats_per_bar", "strong_beat_offsets", "bar_index", "beat_in_bar",
    "is_strong_beat", "normalize_meter",
]
