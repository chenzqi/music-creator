"""标准 MIDI 文件导出（只用标准库手写 SMF format 0）。

write_midis(project, out_dir) -> ["tracks/01_lead_tin_whistle.mid", ...]

每轨一个 .mid 文件：
    MThd（format 0, 1 track, 480 ticks/quarter）
    - 速度 meta（FF 51）、拍号 meta（FF 58）、调号 meta（FF 59）
    - 音轨名（FF 03，UTF-8）、段落标记（FF 06，方便在 DAW 里对齐段落）
    - Program Change（0xC0|ch）
    - Note On / Note Off（按通道；打击乐 channel = 9）
    - End of Track（FF 2F 00）
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

DIVISION = 480  # ticks per quarter note

_GM_PROGRAMS = {
    "tin_whistle": 78, "flute": 73, "recorder": 74, "ney": 75, "dizi": 72,
    "fiddle": 40, "cello": 42, "harp": 46, "lyre": 45,
    "acoustic_guitar": 24, "electric_guitar": 30, "bass": 33,
    "piano": 0, "harpsichord": 6, "guzheng": 106, "erhu": 110,
    "choir": 52, "voice": 53, "strings": 48, "timpani": 47,
    "synth_pad": 89, "synth_lead": 81,
    "drum_kit": 0, "bodhran": 0, "frame_drum": 0,
}
_PERCUSSION_IDS = {"drum_kit", "bodhran", "frame_drum"}
_PERC_NAMES = {
    "kick": 36, "kick_drum": 36, "bd": 36, "snare": 38, "snare_drum": 38, "sd": 38,
    "rim": 37, "rimshot": 37, "side_stick": 37, "clap": 39, "handclap": 39,
    "hat": 42, "hihat": 42, "closed_hat": 42, "chh": 42, "open_hat": 46, "ohh": 46,
    "crash": 49, "ride": 51, "ride_bell": 53, "tambourine": 54, "tamb": 54,
    "cowbell": 56, "shaker": 82, "maracas": 70, "claves": 75, "woodblock": 76,
    "tom": 45, "tom_low": 45, "tom_mid": 47, "tom_high": 50, "conga": 63, "bongo": 60,
}

_MAJOR_KEYS = {"C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5, "F#": 6, "C#": 7,
               "F": -1, "Bb": -2, "Eb": -3, "Ab": -4, "Db": -5, "Gb": -6, "Cb": -7}
_MINOR_KEYS = {"A": 0, "E": 1, "B": 2, "F#": 3, "C#": 4, "G#": 5, "D#": 6, "A#": 7,
               "D": -1, "G": -2, "C": -3, "F": -4, "Bb": -5, "Eb": -6, "Ab": -7}


def _vlq(value: int) -> bytes:
    """可变长度数量（VLQ）编码。"""
    value = int(max(0, value))
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(out))


def _meta(kind: int, data: bytes) -> bytes:
    return bytes((0xFF, kind)) + _vlq(len(data)) + data


def _text_meta(kind: int, text: str) -> bytes:
    return _meta(kind, str(text).encode("utf-8", errors="replace"))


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


def _clamp(value: int, lo: int, hi: int) -> int:
    return lo if value < lo else hi if value > hi else value


def _parse_meter(project: dict) -> tuple:
    """返回 (numerator, denominator)；解析失败回退 4/4。"""
    meter = str(project.get("meter") or "").strip()
    m = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", meter)
    if m:
        num, den = int(m.group(1)), int(m.group(2))
        if 1 <= num <= 16 and den in (2, 4, 8, 16):
            return num, den
    # 从 form[0] 推算
    form = project.get("form")
    if isinstance(form, list) and form and isinstance(form[0], dict):
        bars = _as_int(form[0].get("bars"), 0)
        beats = _as_float(form[0].get("duration_beats"), 0.0)
        if bars > 0:
            bpb = beats / bars
            if abs(bpb - 3.0) < 0.01:
                return 6, 8
            if abs(bpb - 2.0) < 0.01:
                return 2, 4
    return 4, 4


def _parse_key(project: dict) -> tuple:
    """返回 (sf, mi) 或 None。sf: -7..7；mi: 0 大调 / 1 小调。"""
    key = str(project.get("key") or "").strip()
    if not key:
        return None
    text = key.replace("♯", "#").replace("♭", "b")
    m = re.match(r"^\s*([A-Ga-g])([#b]?)\s*(major|minor|maj|min|大调|小调|m|M)?", text)
    if not m:
        return None
    note = m.group(1).upper() + m.group(2)
    mode_text = (m.group(3) or "").lower()
    is_minor = mode_text in ("minor", "min", "小调", "m")
    table = _MINOR_KEYS if is_minor else _MAJOR_KEYS
    if note not in table:
        return None
    return table[note], (1 if is_minor else 0)


def _track_is_percussion(track: dict) -> bool:
    kind = str(track.get("kind") or "").strip().lower()
    inst = str(track.get("instrument_id") or "").strip().lower()
    return kind == "percussion" or inst in _PERCUSSION_IDS or _as_int(track.get("channel"), 0) == 9


def _track_channel(track: dict) -> int:
    if _track_is_percussion(track):
        return 9
    ch = _as_int(track.get("channel"), 0)
    if ch == 9 or ch < 0 or ch > 15:
        ch = 0
    return ch


def _track_program(track: dict) -> int:
    program = track.get("program")
    if program is not None:
        p = _as_int(program, -1)
        if 0 <= p <= 127:
            return p
    inst = str(track.get("instrument_id") or "").strip().lower()
    return _GM_PROGRAMS.get(inst, 0)


def _note_pitch(note: dict, perc: bool):
    raw = note.get("pitch")
    if perc:
        if isinstance(raw, str):
            key = raw.strip().lower().replace(" ", "_")
            if key in _PERC_NAMES:
                return _PERC_NAMES[key]
        if raw is not None:
            p = _as_int(raw, -1)
            if 0 <= p <= 127:
                return p
        name = str(note.get("name") or "").strip().lower().replace(" ", "_")
        if name in _PERC_NAMES:
            return _PERC_NAMES[name]
        return None
    if raw is None:
        return None
    if isinstance(raw, str):
        try:
            raw = float(raw)
        except ValueError:
            return None
    p = _as_int(raw, -1)
    return p if 0 <= p <= 127 else None


def _track_name(track: dict) -> str:
    name = str(track.get("name") or "").strip()
    if not name:
        name = str(track.get("instrument") or "").strip() or str(track.get("id") or "track")
    return name[:120]


def build_midi_bytes(project: dict, track: dict, track_index: int = 0) -> bytes:
    """把一条轨编码成标准 MIDI 文件字节串（format 0）。"""
    project = project if isinstance(project, dict) else {}
    track = track if isinstance(track, dict) else {}
    bpm = min(max(_as_float(project.get("bpm"), 90.0), 20.0), 320.0)
    num, den = _parse_meter(project)
    keysig = _parse_key(project)
    channel = _track_channel(track)
    perc = _track_is_percussion(track)
    program = _track_program(track)

    events = []  # (tick, order, bytes)

    def add(tick: int, order: int, payload: bytes) -> None:
        events.append((max(0, int(tick)), order, payload))

    name = _track_name(track)
    add(0, 1, _text_meta(0x03, name))
    add(0, 2, _meta(0x51, struct.pack(">I", int(round(60_000_000 / bpm)))[1:]))
    dd = {2: 1, 4: 2, 8: 3, 16: 4}.get(den, 2)
    add(0, 3, _meta(0x58, bytes((num, dd, 24, 8))))
    if keysig is not None:
        sf, mi = keysig
        add(0, 4, _meta(0x59, struct.pack(">bB", sf, mi)))
    add(0, 5, bytes((0xC0 | channel, program)))

    # 段落标记（DAW 里显示为 marker）
    form = project.get("form")
    if isinstance(form, list):
        for section in form:
            if not isinstance(section, dict):
                continue
            label = str(section.get("name") or section.get("id") or "").strip()
            start = _as_float(section.get("start_beat"), 0.0)
            if label and start >= 0:
                add(int(round(start * DIVISION)), 0, _text_meta(0x06, label))

    notes = track.get("notes") if isinstance(track.get("notes"), list) else []
    for note in notes:
        if not isinstance(note, dict):
            continue
        pitch = _note_pitch(note, perc)
        if pitch is None:
            continue
        start = _as_float(note.get("start"), -1.0)
        dur = _as_float(note.get("dur", note.get("duration")), 0.0)
        if start < 0:
            start = 0.0
        if dur <= 0:
            dur = 0.1
        vel = _clamp(_as_int(note.get("vel"), 90), 1, 127)
        on_tick = int(round(start * DIVISION))
        off_tick = max(on_tick + 1, int(round((start + dur) * DIVISION)))
        add(on_tick, 7, bytes((0x90 | channel, pitch, vel)))
        add(off_tick, 6, bytes((0x80 | channel, pitch, 0)))

    events.sort(key=lambda item: (item[0], item[1]))

    body = bytearray()
    last_tick = 0
    for tick, _order, payload in events:
        body += _vlq(tick - last_tick)
        body += payload
        last_tick = tick
    body += _vlq(0) + b"\xff\x2f\x00"  # End of Track

    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, DIVISION)
    return header + b"MTrk" + struct.pack(">I", len(body)) + bytes(body)


def _safe_id(track: dict, index: int) -> str:
    raw = str(track.get("id") or "").strip()
    if not raw:
        raw = str(track.get("role") or "track")
    safe = re.sub(r"[^A-Za-z0-9_\-]+", "_", raw).strip("_")
    if not safe:
        safe = "track"
    return safe[:60]


def track_filename(track: dict, index: int) -> str:
    """tracks/NN_<track.id>.mid（NN 从 01 开始）。"""
    return f"tracks/{index + 1:02d}_{_safe_id(track, index)}.mid"


def write_midis(project: dict, out_dir) -> list:
    """每轨写一个 MIDI 文件到 <out_dir>/tracks/；返回相对路径列表（按 tracks 顺序）。"""
    project = project if isinstance(project, dict) else {}
    out_path = Path(out_dir)
    tracks_dir = out_path / "tracks"
    tracks_dir.mkdir(parents=True, exist_ok=True)
    tracks = project.get("tracks") if isinstance(project.get("tracks"), list) else []
    paths = []
    for index, track in enumerate(tracks):
        if not isinstance(track, dict):
            continue
        rel = track_filename(track, index)
        data = build_midi_bytes(project, track, index)
        (out_path / rel).write_bytes(data)
        paths.append(rel)
    return paths


__all__ = ["write_midis", "build_midi_bytes", "track_filename", "DIVISION"]
