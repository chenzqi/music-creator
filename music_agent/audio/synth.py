"""预览音频合成器（numpy 加法/减法混合合成）。

render_preview(project, out_dir) -> "preview.wav"
    - 44.1 kHz / 16-bit / 立体声 WAV
    - 时长 = total_beats * 60 / bpm（误差 < 1 个采样）
    - 25 种乐器 timbre + 3 种打击乐 + timpani；未知 timbre 回退到通用音色
    - 旋律靠前、伴奏从属；轻混响、声像、力度、段落能量、淡入淡出
    - 峰值归一化到约 0.9，整体 RMS 落在合理区间，不削波、不静音、无 NaN

只依赖 numpy + 标准库，不依赖 soundfont / ffmpeg / 网络。
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
import wave
from pathlib import Path

import numpy as np

from .state import update_state, write_bytes_atomic

SAMPLE_RATE = 44100
TARGET_PEAK = 0.9
RENDER_VERSION = 6
PI2 = 2.0 * math.pi

# ---------------------------------------------------------------------------
# 乐器表 / 别名
# ---------------------------------------------------------------------------

PERCUSSION_IDS = ("drum_kit", "bodhran", "frame_drum")
TIMBRES = (
    "tin_whistle", "flute", "recorder", "ney", "dizi",
    "fiddle", "cello", "harp", "lyre", "acoustic_guitar", "electric_guitar",
    "bass", "piano", "harpsichord", "guzheng", "erhu", "choir", "voice",
    "strings", "timpani", "synth_pad", "synth_lead",
    "drum_kit", "bodhran", "frame_drum",
)

# 中文名 / 英文名 -> timbre id（instrument_id 缺失或异常时兜底）
_ALIASES = {
    "锡笛": "tin_whistle", "tin whistle": "tin_whistle", "whistle": "tin_whistle",
    "长笛": "flute", "flute": "flute", "竖笛": "recorder", "recorder": "recorder",
    "奈伊笛": "ney", "奈伊": "ney", "ney": "ney", "笛子": "dizi", "竹笛": "dizi", "dizi": "dizi",
    "小提琴": "fiddle", "fiddle": "fiddle", "violin": "fiddle",
    "大提琴": "cello", "cello": "cello", "竖琴": "harp", "harp": "harp",
    "里拉琴": "lyre", "lyre": "lyre", "木吉他": "acoustic_guitar", "原声吉他": "acoustic_guitar",
    "acoustic guitar": "acoustic_guitar", "电吉他": "electric_guitar", "electric guitar": "electric_guitar",
    "贝斯": "bass", "贝司": "bass", "bass": "bass", "钢琴": "piano", "piano": "piano",
    "羽管键琴": "harpsichord", "harpsichord": "harpsichord", "古筝": "guzheng", "guzheng": "guzheng",
    "二胡": "erhu", "erhu": "erhu", "合唱": "choir", "choir": "choir", "人声": "voice", "voice": "voice",
    "弦乐": "strings", "strings": "strings", "定音鼓": "timpani", "timpani": "timpani",
    "合成器铺底": "synth_pad", "synth pad": "synth_pad", "合成器主音": "synth_lead", "synth lead": "synth_lead",
    "架子鼓": "drum_kit", "爵士鼓": "drum_kit", "drum kit": "drum_kit",
    "宝思兰鼓": "bodhran", "bodhran": "bodhran", "bodhrán": "bodhran",
    "框鼓": "frame_drum", "手鼓": "frame_drum", "frame drum": "frame_drum",
}

# 各 timbre 的基础响度（再乘以 力度 * 段落能量 * 角色权重 * 轨道 gain）
_LEVELS = {
    "tin_whistle": 0.80, "flute": 0.78, "recorder": 0.72, "ney": 0.74, "dizi": 0.78,
    "fiddle": 0.78, "cello": 0.88, "erhu": 0.78, "strings": 0.62,
    "choir": 0.62, "voice": 0.78,
    "harp": 0.84, "lyre": 0.80, "acoustic_guitar": 0.86, "electric_guitar": 0.80,
    "bass": 1.00, "piano": 0.88, "harpsichord": 0.82, "guzheng": 0.86,
    "timpani": 1.00, "synth_pad": 0.58, "synth_lead": 0.70,
    "drum_kit": 1.00, "bodhran": 1.00, "frame_drum": 0.95,
    "generic": 0.74,
}

# 角色权重：保证主旋律清晰靠前、伴奏/低音/鼓从属
# （数值经 4 轨 fixture 实测校准：lead 的 RMS 约为每件伴奏的 1.8~2.5 倍，而不是碾压）
_ROLE_WEIGHT = {"lead": 0.76, "harmony": 1.00, "bass": 1.00, "rhythm": 1.25}
_DEFAULT_GAIN = {"lead": 0.90, "harmony": 0.62, "bass": 0.78, "rhythm": 0.68}
_ROLE_SEND = {"lead": 0.24, "harmony": 0.32, "bass": 0.04, "rhythm": 0.09}
_TIMBRE_SEND_BONUS = {"synth_pad": 0.12, "choir": 0.12, "strings": 0.06, "timpani": 0.12}
_WET_GAIN = 0.85

# ---------------------------------------------------------------------------
# 持续音音色配置（吹奏 / 拉弦 / 人声 / 合成器）
#   harms 谐波幅度（1,2,3...）；formants: [(中心Hz, 增益, 带宽Hz)]
#   vib: (深度比例, 速率Hz, 延迟s, 渐入s)
#   voices: 合奏失谐（音分）；breath: 气声/弓噪 RMS；chiff: 起音噪声
#   flutter: (Hz, 深度) 幅度颤音（笛膜等）；slide: (起始音分, 衰减s)
#   rolloff: 高频滚降（Hz），保证不刺耳；同时所有谐波限制在 0.45*Nyquist 内
# ---------------------------------------------------------------------------
_SUSTAINED = {
    # ---- 吹奏 ----
    "tin_whistle": dict(
        harms=[1.0, 0.45, 0.28, 0.14, 0.07, 0.035], attack=0.020, release=0.045, decay=0.12, sustain=0.82,
        breath=0.085, breath_band=(1800.0, 6800.0), chiff=0.22, chiff_band=(2200.0, 7600.0), chiff_tau=0.022,
        vib=(0.0055, 5.7, 0.11, 0.16), rolloff=8500.0, voices=[0.0]),
    "flute": dict(
        harms=[1.0, 0.24, 0.085, 0.035, 0.015], attack=0.050, release=0.09, decay=0.15, sustain=0.8,
        breath=0.15, breath_band=(1100.0, 4800.0), chiff=0.10, chiff_band=(1500.0, 5000.0), chiff_tau=0.03,
        vib=(0.0045, 5.0, 0.16, 0.20), rolloff=6000.0, voices=[0.0]),
    "recorder": dict(
        harms=[1.0, 0.34, 0.14, 0.05, 0.02], attack=0.014, release=0.04, decay=0.1, sustain=0.84,
        breath=0.055, breath_band=(1500.0, 5500.0), chiff=0.12, chiff_band=(1800.0, 6000.0), chiff_tau=0.016,
        vib=(0.0025, 5.2, 0.16, 0.20), rolloff=6000.0, voices=[0.0]),
    "ney": dict(
        harms=[1.0, 0.30, 0.34, 0.14, 0.10, 0.05, 0.03], attack=0.040, release=0.085, decay=0.15, sustain=0.8,
        breath=0.20, breath_band=(700.0, 4200.0), chiff=0.08, chiff_band=(900.0, 4500.0), chiff_tau=0.04,
        vib=(0.0060, 4.6, 0.14, 0.22), rolloff=5000.0, voices=[0.0]),
    "dizi": dict(
        harms=[1.0, 0.52, 0.46, 0.32, 0.25, 0.16, 0.11, 0.07, 0.05, 0.03], attack=0.018, release=0.045, decay=0.12, sustain=0.82,
        breath=0.075, breath_band=(2000.0, 7000.0), chiff=0.20, chiff_band=(2500.0, 8000.0), chiff_tau=0.018,
        vib=(0.0050, 5.6, 0.10, 0.15), rolloff=9500.0, voices=[0.0], flutter=(40.0, 0.06)),
    # ---- 拉弦 ----
    "fiddle": dict(
        harms=[1.0, 0.58, 0.46, 0.36, 0.28, 0.21, 0.16, 0.12, 0.09, 0.065, 0.045, 0.03],
        attack=0.045, release=0.08, decay=0.18, sustain=0.78,
        breath=0.028, breath_band=(1600.0, 5200.0), vib=(0.0060, 5.8, 0.10, 0.15), rolloff=6000.0, voices=[0.0]),
    "cello": dict(
        harms=[1.0, 0.72, 0.52, 0.38, 0.27, 0.19, 0.13, 0.09, 0.06, 0.04],
        attack=0.065, release=0.11, decay=0.2, sustain=0.8,
        breath=0.022, breath_band=(900.0, 3500.0), vib=(0.0050, 4.8, 0.14, 0.18), rolloff=4200.0, voices=[0.0]),
    "erhu": dict(
        harms=[1.0, 0.62, 0.64, 0.50, 0.36, 0.26, 0.17, 0.10, 0.06, 0.03],
        attack=0.048, release=0.075, decay=0.16, sustain=0.8,
        breath=0.035, breath_band=(1400.0, 4800.0), vib=(0.0075, 6.2, 0.09, 0.14), rolloff=5500.0,
        voices=[0.0], slide=(-35.0, 0.05)),
    "strings": dict(
        harms=[1.0, 0.55, 0.40, 0.30, 0.22, 0.16, 0.11, 0.08, 0.055, 0.035],
        attack=0.15, release=0.30, decay=0.3, sustain=0.8,
        breath=0.018, breath_band=(800.0, 3200.0), vib=(0.0025, 4.8, 0.25, 0.40), rolloff=3800.0,
        voices=[-6.0, 0.0, 5.0]),
    # ---- 人声（共振峰合成）----
    "choir": dict(
        formants=[(650.0, 0.90, 150.0), (1080.0, 0.55, 170.0), (2600.0, 0.20, 240.0), (3400.0, 0.07, 320.0)],
        max_harm=36, formant_top=5200.0,
        attack=0.20, release=0.36, decay=0.3, sustain=0.86,
        breath=0.045, breath_band=(900.0, 4500.0), vib=(0.0025, 4.6, 0.30, 0.30), rolloff=6500.0,
        voices=[-7.0, 0.0, 7.0]),
    "voice": dict(
        formants=[(800.0, 1.00, 110.0), (1200.0, 0.60, 130.0), (2800.0, 0.20, 200.0), (3600.0, 0.07, 300.0)],
        max_harm=30, formant_top=5200.0,
        attack=0.060, release=0.10, decay=0.15, sustain=0.82,
        breath=0.05, breath_band=(1000.0, 5000.0), vib=(0.0065, 5.8, 0.12, 0.16), rolloff=7000.0,
        voices=[-3.0, 3.0]),
    # ---- 合成器 ----
    "synth_pad": dict(
        harms=[1.0, 0.50, 0.33, 0.22, 0.15, 0.10, 0.07, 0.045, 0.03],
        attack=0.26, release=0.42, decay=0.35, sustain=0.85,
        vib=(0.0015, 4.2, 0.40, 0.30), rolloff=2400.0, voices=[-9.0, -3.0, 4.0, 9.0]),
    "synth_lead": dict(
        harms=[1.0, 0.62, 0.45, 0.33, 0.25, 0.19, 0.14, 0.10, 0.075, 0.05],
        attack=0.015, release=0.075, decay=0.18, sustain=0.78,
        vib=(0.0040, 5.4, 0.08, 0.14), rolloff=4800.0, voices=[-5.0, 0.0, 5.0]),
    # ---- 未知 timbre 的通用音色 ----
    "generic": dict(
        harms=[1.0, 0.40, 0.20, 0.10, 0.05], attack=0.030, release=0.09, decay=0.15, sustain=0.82,
        breath=0.03, breath_band=(1000.0, 4500.0), vib=(0.0030, 5.2, 0.14, 0.18), rolloff=5200.0, voices=[0.0]),
}

# ---------------------------------------------------------------------------
# 拨弦 / 击弦音色（加法衰减谐波 + 噪声起音；部分带音高滑入/揉弦/轻过载）
#   t60: 基频衰减到 -60dB 的时间；tail: 音符结束后的余音；
#   decay_slope: 高次谐波衰减更快；inharm: 钢琴非谐性；
#   scoop: (起始音分, 衰减s)；vib: (深度, Hz, 延迟s)；sat: 软削波驱动
# ---------------------------------------------------------------------------
_PLUCK = {
    "harp": dict(
        harms=[1.0, 0.46, 0.28, 0.16, 0.10, 0.06, 0.035, 0.02], t60=1.5, tail=0.55, attack=0.003,
        rolloff=6500.0, noise=0.10, noise_band=(1200.0, 6000.0), noise_tau=0.012, decay_slope=0.45),
    "lyre": dict(
        harms=[1.0, 0.52, 0.36, 0.24, 0.16, 0.10, 0.06, 0.035, 0.02], t60=1.0, tail=0.42, attack=0.002,
        rolloff=8000.0, noise=0.14, noise_band=(1800.0, 7500.0), noise_tau=0.010, decay_slope=0.55),
    "acoustic_guitar": dict(
        harms=[1.0, 0.55, 0.35, 0.21, 0.14, 0.09, 0.055, 0.03], t60=1.15, tail=0.40, attack=0.002,
        rolloff=6000.0, noise=0.16, noise_band=(1500.0, 6500.0), noise_tau=0.010, decay_slope=0.50),
    "electric_guitar": dict(
        harms=[1.0, 0.60, 0.44, 0.33, 0.24, 0.18, 0.13, 0.095, 0.07, 0.05, 0.035],
        t60=1.9, tail=0.50, attack=0.002, rolloff=4500.0, noise=0.12, noise_band=(1200.0, 5000.0),
        noise_tau=0.012, decay_slope=0.30, vib=(0.0035, 5.5, 0.16), sat=1.9),
    "bass": dict(
        harms=[1.0, 0.62, 0.42, 0.24, 0.14, 0.08, 0.04], t60=1.6, tail=0.28, attack=0.006,
        rolloff=1600.0, noise=0.05, noise_band=(300.0, 1800.0), noise_tau=0.015, decay_slope=0.55, sat=1.3),
    "piano": dict(
        harms=[1.0, 0.50, 0.34, 0.22, 0.15, 0.10, 0.07, 0.05, 0.035, 0.022], t60=2.1, tail=0.55, attack=0.0025,
        rolloff=5500.0, noise=0.06, noise_band=(700.0, 4200.0), noise_tau=0.008, decay_slope=0.42, inharm=0.00035),
    "harpsichord": dict(
        harms=[1.0, 0.70, 0.56, 0.44, 0.34, 0.26, 0.19, 0.14, 0.10, 0.07, 0.045], t60=0.95, tail=0.32, attack=0.0015,
        rolloff=9000.0, noise=0.16, noise_band=(2200.0, 9000.0), noise_tau=0.006, decay_slope=0.50, choir=(0.0, 7.0)),
    "guzheng": dict(
        harms=[1.0, 0.56, 0.40, 0.28, 0.20, 0.14, 0.10, 0.07, 0.045], t60=1.7, tail=0.55, attack=0.002,
        rolloff=7500.0, noise=0.14, noise_band=(1600.0, 7000.0), noise_tau=0.010, decay_slope=0.45,
        scoop=(22.0, 0.035), vib=(0.0040, 5.6, 0.14)),
}

# 打击乐：GM 鼓键 -> 鼓件（说明用，实际由 _drum_kit 分发）
_GM_DRUMS = {
    35: "kick", 36: "kick", 37: "side_stick", 38: "snare", 39: "clap", 40: "snare",
    41: "tom", 42: "closed_hat", 43: "tom", 44: "closed_hat", 45: "tom", 46: "open_hat",
    47: "tom", 48: "tom", 49: "crash", 50: "tom", 51: "ride", 52: "china", 53: "ride_bell",
    54: "tambourine", 55: "splash", 56: "cowbell", 57: "crash", 59: "ride",
    60: "bongo", 61: "bongo", 62: "conga", 63: "conga", 64: "conga", 70: "maracas",
    75: "claves", 76: "woodblock", 77: "woodblock", 82: "shaker",
}
_DRUM_NAMES = {
    "kick": 36, "kick_drum": 36, "bd": 36, "snare": 38, "snare_drum": 38, "sd": 38,
    "rim": 37, "rimshot": 37, "side_stick": 37, "clap": 39, "handclap": 39,
    "hat": 42, "hihat": 42, "closed_hat": 42, "chh": 42, "tom": 45, "tom_low": 45,
    "tom_mid": 47, "tom_high": 50, "open_hat": 46, "ohh": 46, "crash": 49, "ride": 51,
    "ride_bell": 53, "tambourine": 54, "tamb": 54, "cowbell": 56, "shaker": 82,
    "maracas": 70, "claves": 75, "woodblock": 76, "conga": 63, "bongo": 60,
}

_BODHRAN_LOW = {35: 80.0, 36: 86.0, 41: 68.0, 43: 74.0, 45: 94.0, 47: 102.0, 48: 108.0, 50: 116.0}
_FRAME_LOW = {35: 72.0, 36: 80.0, 41: 62.0, 43: 68.0, 45: 88.0, 47: 96.0, 48: 102.0, 50: 110.0}
_TOM_FREQ = {41: 70.0, 43: 85.0, 45: 100.0, 47: 120.0, 48: 140.0, 50: 165.0}


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def _as_float(value, default: float = 0.0) -> float:
    try:
        out = float(value)
        if math.isfinite(out):
            return out
    except (TypeError, ValueError):
        pass
    return default


def _as_int(value, default: int = 0) -> int:
    try:
        out = int(round(float(value)))
        return out
    except (TypeError, ValueError):
        return default


def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else hi if value > hi else value


def midi_to_hz(pitch: float) -> float:
    """MIDI 音高 -> 频率（A4 = 440Hz）。"""
    return 440.0 * (2.0 ** ((float(pitch) - 69.0) / 12.0))


def _parse_melodic_pitch(value, default=None):
    """把 pitch 转成 0..127 的数值；支持 "D5"/"F#4" 之类字符串。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        p = _as_int(value, -1)
        return p if 0 <= p <= 127 else default
    if isinstance(value, str):
        text = value.strip()
        try:
            p = _as_int(float(text), -1)
            return p if 0 <= p <= 127 else default
        except (TypeError, ValueError):
            pass
        import re
        m = re.match(r"^([A-Ga-g])([#b]?)(-?\d+)$", text)
        if m:
            base = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[m.group(1).upper()]
            acc = 1 if m.group(2) == "#" else (-1 if m.group(2) == "b" else 0)
            octave = int(m.group(3))
            p = (octave + 1) * 12 + base + acc
            return p if 0 <= p <= 127 else default
    return default


def _parse_perc_pitch(value) -> int:
    if isinstance(value, str):
        key = value.strip().lower().replace(" ", "_")
        if key in _DRUM_NAMES:
            return _DRUM_NAMES[key]
    p = _parse_melodic_pitch(value, default=None)
    if p is not None:
        return p
    return 47


def _track_energy(project: dict) -> dict:
    energy = {}
    form = project.get("form")
    if isinstance(form, list):
        for section in form:
            if not isinstance(section, dict):
                continue
            sid = section.get("id")
            if sid is None:
                continue
            energy[str(sid)] = _clamp(_as_float(section.get("energy"), 0.65), 0.2, 1.0)
    return energy


def _note_energy(note: dict, energy_map: dict, form: list, default: float = 0.65) -> float:
    sid = note.get("section")
    if sid is not None and str(sid) in energy_map:
        return energy_map[str(sid)]
    # 没有 section 或 section 不认识：按起拍时间落在哪一段判断
    start = _as_float(note.get("start"), 0.0)
    for section in form:
        if not isinstance(section, dict):
            continue
        s0 = _as_float(section.get("start_beat"), 0.0)
        s1 = s0 + _as_float(section.get("duration_beats"), 0.0)
        if s0 - 1e-6 <= start < s1 - 1e-6:
            return _clamp(_as_float(section.get("energy"), default), 0.2, 1.0)
    return default


def _velocity_gain(vel) -> float:
    v = _clamp(_as_float(vel, 90.0), 1.0, 127.0) / 127.0
    return 0.16 + 0.84 * (v ** 1.15)


def _energy_gain(energy: float) -> float:
    return 0.76 + 0.36 * _clamp(energy, 0.2, 1.0)


# ---------------------------------------------------------------------------
# 噪声与包络
# ---------------------------------------------------------------------------

_NOISE_POOL_SECONDS = 2.0
_NOISE_POOLS: dict = {}
_NOISE_POOL_SEED = 0x9E3779B9


def _filtered_noise(n: int, rng, lo: float, hi: float) -> np.ndarray:
    """带通噪声（频域塑形），输出 RMS 归一化为 1；低/高频段均有平滑边缘。"""
    nz = rng.standard_normal(n)
    if n < 64:
        return nz
    hi = min(float(hi), SAMPLE_RATE * 0.47)
    lo = max(0.0, float(lo))
    if hi <= lo:
        return nz
    spec = np.fft.rfft(nz)
    freqs = np.fft.rfftfreq(n, 1.0 / SAMPLE_RATE)
    edge = max(40.0, 0.25 * (hi - lo))
    weight = np.clip((freqs - (lo - edge * 0.5)) / edge, 0.0, 1.0) * np.clip(((hi + edge * 0.5) - freqs) / edge, 0.0, 1.0)
    weight = 0.5 - 0.5 * np.cos(np.pi * weight)
    spec *= weight
    out = np.fft.irfft(spec, n)
    rms = float(np.sqrt(np.mean(out * out)))
    if rms > 1e-12:
        out *= 1.0 / rms
    return out


def _noise_pool(lo: float, hi: float) -> np.ndarray:
    """每个频段只做一次 FFT 滤波，生成 2 秒噪声池，之后按音符随机切片复用（省时）。"""
    key = (round(float(lo), 1), round(float(hi), 1))
    pool = _NOISE_POOLS.get(key)
    if pool is None:
        n = int(_NOISE_POOL_SECONDS * SAMPLE_RATE)
        rng = np.random.default_rng([_NOISE_POOL_SEED, int(lo * 10) & 0x7FFFFFFF, int(hi * 10) & 0x7FFFFFFF])
        pool = _filtered_noise(n, rng, lo, hi)
        _NOISE_POOLS[key] = pool
    return pool


def _noise(n: int, rng, lo: float, hi: float) -> np.ndarray:
    """从带通噪声池中随机切一段（RMS=1）；同一音符内位置随机、每次渲染确定。"""
    n = int(n)
    if n <= 0:
        return np.zeros(0, dtype=np.float64)
    pool = _noise_pool(lo, hi)
    if n > pool.size:
        reps = int(math.ceil(n / pool.size)) + 1
        big = np.tile(pool, reps)
        offset = int(rng.integers(0, pool.size))
        return big[offset: offset + n]
    offset = int(rng.integers(0, pool.size - n + 1))
    return pool[offset: offset + n]


def _sustain_env(n: int, dur: float, attack: float, decay: float, sustain: float, release: float) -> np.ndarray:
    """ADSR 包络：余弦起音、衰减到 sustain、音符结束余弦释放到 0。"""
    env = np.ones(n, dtype=np.float64)
    na = int(max(attack, 1e-4) * SAMPLE_RATE)
    na = max(1, min(na, n))
    env[:na] = 0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, na))
    if sustain < 1.0 and decay > 0:
        nd = int(decay * SAMPLE_RATE)
        i0 = na
        i1 = min(n, i0 + nd)
        if i1 > i0:
            env[i0:i1] = 1.0 - (1.0 - sustain) * (0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, i1 - i0)))
        if i1 < n:
            env[i1:] = sustain
    i0 = min(n, int(dur * SAMPLE_RATE))
    if i0 < n:
        env[i0:] *= 0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, n - i0))
    return env


def _finish(sig: np.ndarray, fade_out: float = 0.02) -> np.ndarray:
    """峰值归一化到 1 + 尾部淡出（去掉可能的咔哒声）。"""
    sig = np.nan_to_num(np.asarray(sig, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    peak = float(np.max(np.abs(sig))) if sig.size else 0.0
    if peak <= 1e-9:
        return sig
    sig = sig / peak
    n = sig.size
    nf = min(n, max(1, int(fade_out * SAMPLE_RATE)))
    sig[-nf:] *= 0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, nf))
    return sig


# ---------------------------------------------------------------------------
# 持续音合成
# ---------------------------------------------------------------------------

def _harmonic_amps(cfg: dict, f: float) -> list:
    if "harms" in cfg:
        return list(cfg["harms"])
    max_k = int(cfg.get("max_harm", 32))
    max_k = max(1, min(max_k, int(cfg.get("formant_top", 5200.0) / max(f, 1.0))))
    amps = []
    for k in range(1, max_k + 1):
        fk = k * f
        env = 0.0
        for formant, gain, bandwidth in cfg["formants"]:
            env += gain * math.exp(-0.5 * ((fk - formant) / bandwidth) ** 2)
        amps.append(0.05 / (k ** 1.3) + (1.0 / (k ** 0.9)) * env)
    return amps


def _render_sustained(f: float, dur: float, timbre: str, rng, cache=None) -> np.ndarray:
    """吹奏/拉弦/人声/合成器：加法谐波 + 气声 + 颤音 + 合奏失谐 + 起音噪声。

    同 (timbre, 音高, 时值) 的音符会复用已合成波形（cache），大幅减少重复计算。
    """
    key = None
    if cache is not None:
        key = ("s", timbre, round(float(f), 2), round(float(dur), 4))
        hit = cache.get(key)
        if hit is not None:
            return hit
    cfg = _SUSTAINED[timbre]
    attack = float(cfg["attack"])
    release = float(cfg["release"])
    total = max(dur + release, 0.04)
    n = max(int(round(total * SAMPLE_RATE)), 32)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE

    vib_depth, vib_rate, vib_delay, vib_ramp = cfg.get("vib", (0.0, 0.0, 0.0, 0.0))
    depth = vib_depth * min(1.0, max(0.0, dur / 0.35))  # 短音颤音浅一点
    slide_cents, slide_tau = cfg.get("slide", (0.0, 0.05))
    slope = None
    if depth > 0.0:
        ramp = np.clip((t - vib_delay) / max(vib_ramp, 1e-3), 0.0, 1.0)
        slope = ramp * ramp * (3.0 - 2.0 * ramp)
    slide = None
    if abs(slide_cents) > 1e-6:
        slide = (2.0 ** (slide_cents * np.exp(-t / max(slide_tau, 1e-3)) / 1200.0)) - 1.0

    amps = _harmonic_amps(cfg, f)
    k_cap = min(len(amps), int(0.45 * SAMPLE_RATE / max(f, 1.0)))
    k_cap = max(1, k_cap)
    amps = amps[:k_cap]
    norm = sum(abs(a) for a in amps) or 1.0
    rolloff = float(cfg.get("rolloff", 7000.0))
    voices = cfg.get("voices", [0.0]) or [0.0]

    ks = np.arange(1, len(amps) + 1, dtype=np.float64)
    amp_arr = np.asarray(amps, dtype=np.float64)
    sig = np.zeros(n, dtype=np.float64)
    for cents in voices:
        f_voice = f * (2.0 ** (float(cents) / 1200.0))
        mult = np.ones(n, dtype=np.float64)
        if slide is not None:
            mult *= 1.0 + slide
        if depth > 0.0 and slope is not None:
            phase0 = rng.uniform(0.0, PI2)
            # 每个合奏声部颤音速率/相位略有差异，更自然
            rate = vib_rate * (1.0 + rng.uniform(-0.03, 0.03))
            mult *= 1.0 + depth * slope * np.sin(PI2 * rate * t + phase0)
        phase = PI2 * np.cumsum(f_voice * mult) / SAMPLE_RATE
        fk = ks * f_voice
        a_eff = amp_arr / (1.0 + (fk / rolloff) ** 2)
        if float(np.max(a_eff)) < 1e-4:
            continue
        phases = rng.uniform(0.0, PI2, size=ks.size)
        voice_sig = np.empty(n, dtype=np.float64)
        # 一次算完所有谐波的外积（分块限制内存），比逐谐波 Python 循环快很多
        chunk = max(2048, int(2_000_000 // max(ks.size, 1)))
        for i0 in range(0, n, chunk):
            i1 = min(n, i0 + chunk)
            voice_sig[i0:i1] = np.sin(np.outer(phase[i0:i1], ks) + phases[None, :]) @ a_eff
        sig += voice_sig
    sig /= norm * math.sqrt(len(voices))

    env = _sustain_env(n, dur, attack, decay=float(cfg.get("decay", 0.1)), sustain=float(cfg.get("sustain", 0.9)), release=release)
    sig *= env

    flutter = cfg.get("flutter", (0.0, 0.0))
    if flutter[1] > 0.0:
        sig *= 1.0 + flutter[1] * np.sin(PI2 * flutter[0] * t + rng.uniform(0.0, PI2))

    breath = float(cfg.get("breath", 0.0))
    if breath > 0.0:
        band = cfg.get("breath_band", (1000.0, 5000.0))
        sig += breath * _noise(n, rng, band[0], band[1]) * env

    chiff = float(cfg.get("chiff", 0.0))
    if chiff > 0.0:
        band = cfg.get("chiff_band", (2000.0, 7000.0))
        tau = float(cfg.get("chiff_tau", 0.02))
        m = min(n, int(0.22 * SAMPLE_RATE))
        burst = _noise(m, rng, band[0], band[1]) * np.exp(-t[:m] / tau) * (1.0 - np.exp(-t[:m] / 0.003))
        sig[:m] += chiff * burst
    if cache is not None and key is not None:
        if len(cache) >= 200:
            cache.clear()
        cache[key] = sig
    return sig


# ---------------------------------------------------------------------------
# 拨弦 / 击弦合成
# ---------------------------------------------------------------------------

def _render_pluck(f: float, dur: float, timbre: str, rng, cache=None) -> np.ndarray:
    key = None
    if cache is not None:
        key = ("p", timbre, round(float(f), 2), round(float(dur), 4))
        hit = cache.get(key)
        if hit is not None:
            return hit
    cfg = _PLUCK[timbre]
    tail = float(cfg["tail"])
    t60 = float(cfg["t60"])
    total = min(dur + tail, 3.4)
    total = max(total, 0.09)
    n = max(int(round(total * SAMPLE_RATE)), 64)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE

    mult = np.ones(n, dtype=np.float64)
    scoop = cfg.get("scoop")
    if scoop:
        mult *= 2.0 ** (float(scoop[0]) * np.exp(-t / max(float(scoop[1]), 1e-3)) / 1200.0)
    vib = cfg.get("vib")
    if vib:
        vd, vr, vstart = float(vib[0]), float(vib[1]), float(vib[2])
        ramp = np.clip((t - vstart) / 0.14, 0.0, 1.0)
        mult *= 1.0 + vd * ramp * np.sin(PI2 * vr * t + rng.uniform(0.0, PI2))

    harms = cfg["harms"]
    rolloff = float(cfg["rolloff"])
    slope = float(cfg.get("decay_slope", 0.45))
    tau0 = t60 / 6.9078
    inharm = float(cfg.get("inharm", 0.0))
    norm = sum(abs(a) for a in harms) or 1.0
    # 每个延音弦组（羽管键琴有两排弦）
    choir = [0.0] + list(cfg.get("choir", ()))
    ks = np.arange(1, len(harms) + 1, dtype=np.float64)
    amp_arr = np.asarray(harms, dtype=np.float64)
    ratios = ks * np.sqrt(1.0 + inharm * ks * ks)
    sig = np.zeros(n, dtype=np.float64)
    for cents in choir:
        det = 2.0 ** (float(cents) / 1200.0)
        phase = PI2 * np.cumsum(f * det * mult) / SAMPLE_RATE
        fks = f * det * ratios
        valid = (fks <= 0.45 * SAMPLE_RATE) & (fks <= 18000.0)
        if not np.any(valid):
            continue
        fkv = fks[valid]
        a_eff = amp_arr[valid] / (1.0 + (fkv / rolloff) ** 2)
        taus = tau0 / (1.0 + slope * (ks[valid] - 1.0))
        phases = rng.uniform(0.0, PI2, size=fkv.size)
        decay = np.exp(-t[:, None] * (1.0 / taus)[None, :])
        osc = np.sin(np.outer(phase, ratios[valid]) + phases[None, :])
        osc *= a_eff[None, :]
        sig += np.sum(decay * osc, axis=1)
    sig /= norm * math.sqrt(len(choir))

    attack = float(cfg.get("attack", 0.002))
    sig *= 1.0 - np.exp(-t / max(attack, 1e-4))

    noise = float(cfg.get("noise", 0.0))
    if noise > 0.0:
        band = cfg.get("noise_band", (1200.0, 6000.0))
        ntau = float(cfg.get("noise_tau", 0.012))
        # 起音噪声只在最开始的一小段有能量，不必为整颗音符生成
        m = min(n, max(64, int(min(0.12, ntau * 8.0 + 0.02) * SAMPLE_RATE)))
        nz = _noise(m, rng, band[0], band[1]) * np.exp(-t[:m] / ntau) * (1.0 - np.exp(-t[:m] / 0.0008))
        sig[:m] += noise * nz

    sat = float(cfg.get("sat", 0.0))
    if sat > 0.0:
        sig = np.tanh(sig * sat) / sat

    # 音符结束后的释放（余音从 1 收到 0）
    i0 = min(n, int(dur * SAMPLE_RATE))
    if i0 < n:
        sig[i0:] *= 0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, n - i0))
    out = _finish(sig, 0.05)
    if cache is not None and key is not None:
        if len(cache) >= 450:
            cache.clear()
        cache[key] = out
    return out


# ---------------------------------------------------------------------------
# 定音鼓
# ---------------------------------------------------------------------------

def _render_timpani(f: float, dur: float, rng, cache=None) -> np.ndarray:
    key = None
    if cache is not None:
        key = ("t", round(float(f), 2), round(float(dur), 4))
        hit = cache.get(key)
        if hit is not None:
            return hit
    tau0 = float(_clamp(1.55 * (100.0 / max(f, 30.0)) ** 0.45, 0.9, 2.4))
    total = min(dur + 0.9, 3.8)
    total = max(total, 0.25)
    n = max(int(round(total * SAMPLE_RATE)), 64)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    # 起音瞬间音高略高，很快落到音高
    f_inst = f * (1.0 + 0.014 * np.exp(-t / 0.045))
    phase = PI2 * np.cumsum(f_inst) / SAMPLE_RATE
    ratios = (1.0, 1.50, 1.99, 2.44, 2.90, 3.38, 3.90, 4.42)
    amps = (1.0, 0.55, 0.40, 0.26, 0.18, 0.12, 0.08, 0.05)
    sig = np.zeros(n, dtype=np.float64)
    for j, (ratio, amp) in enumerate(zip(ratios, amps)):
        if ratio * f > 0.45 * SAMPLE_RATE:
            break
        tau = tau0 / (1.0 + 0.55 * j)
        sig += amp * np.exp(-t / tau) * np.sin(ratio * phase + rng.uniform(0.0, PI2))
    sig /= sum(amps)
    thump = _noise(n, rng, 80.0, 520.0) * np.exp(-t / 0.03)
    sig += 0.55 * thump
    sig *= 1.0 - np.exp(-t / 0.004)
    i0 = min(n, int(dur * SAMPLE_RATE))
    if i0 < n:
        sig[i0:] *= 0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, n - i0))
    out = _finish(sig, 0.05)
    if cache is not None and key is not None:
        if len(cache) >= 64:
            cache.clear()
        cache[key] = out
    return out


# ---------------------------------------------------------------------------
# 打击乐：鼓组 / 宝思兰鼓 / 框鼓
# ---------------------------------------------------------------------------

def _d_kick(rng, base: float = 47.0, sweep: float = 125.0, decay: float = 0.22, click: float = 0.28) -> np.ndarray:
    n = int(0.75 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    f = base + (sweep - base) * np.exp(-t / 0.035)
    body = np.sin(PI2 * np.cumsum(f) / SAMPLE_RATE) * np.exp(-t / decay)
    body = np.tanh(body * 1.5) / 1.5
    sig = body + click * _noise(n, rng, 1500.0, 8000.0) * np.exp(-t / 0.0035) + 0.10 * _noise(n, rng, 120.0, 700.0) * np.exp(-t / 0.02)
    sig *= 1.0 - np.exp(-t / 0.0012)
    return _finish(sig, 0.03)


def _d_snare(rng) -> np.ndarray:
    n = int(0.45 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    tone = np.sin(PI2 * np.cumsum(170.0 + 70.0 * np.exp(-t / 0.02)) / SAMPLE_RATE) * np.exp(-t / 0.055)
    body = _noise(n, rng, 900.0, 6500.0) * np.exp(-t / 0.075) + 0.55 * _noise(n, rng, 3200.0, 9500.0) * np.exp(-t / 0.035)
    sig = 0.5 * tone + 0.95 * body + 0.10 * _noise(n, rng, 150.0, 500.0) * np.exp(-t / 0.05)
    sig *= 1.0 - np.exp(-t / 0.001)
    return _finish(sig, 0.03)


def _d_stick(rng) -> np.ndarray:
    n = int(0.12 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    sig = _noise(n, rng, 1600.0, 4500.0) * np.exp(-t / 0.012) + 0.6 * np.sin(PI2 * 760.0 * t) * np.exp(-t / 0.010)
    sig *= 1.0 - np.exp(-t / 0.0006)
    return _finish(sig, 0.01)


def _d_clap(rng) -> np.ndarray:
    n = int(0.36 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    sig = np.zeros(n, dtype=np.float64)
    for offset, gain, tau in ((0.0, 0.8, 0.012), (0.011, 0.7, 0.014), (0.023, 0.85, 0.016), (0.036, 1.0, 0.085)):
        i0 = int(offset * SAMPLE_RATE)
        seg = _noise(n - i0, rng, 900.0, 4000.0) * np.exp(-t[: n - i0] / tau)
        sig[i0:] += gain * seg
    sig *= 1.0 - np.exp(-t / 0.0008)
    return _finish(sig, 0.02)


def _d_hat(rng, decay: float = 0.035) -> np.ndarray:
    dur = min(1.3, decay * 5.5 + 0.06)
    n = int(dur * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    sig = _noise(n, rng, 6500.0, 13000.0) * np.exp(-t / decay)
    sig += 0.35 * _noise(n, rng, 9000.0, 14500.0) * np.exp(-t / (decay * 0.5))
    sig += 0.12 * _noise(n, rng, 3500.0, 7000.0) * np.exp(-t / decay)
    sig *= 1.0 - np.exp(-t / 0.0008)
    return _finish(sig, 0.01)


def _d_tom(pitch: int, rng) -> np.ndarray:
    target = _TOM_FREQ.get(int(pitch), 110.0)
    n = int(0.55 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    f = target + target * 0.9 * np.exp(-t / 0.035)
    body = np.sin(PI2 * np.cumsum(f) / SAMPLE_RATE) * np.exp(-t / 0.16)
    body = np.tanh(body * 1.4) / 1.4
    sig = body + 0.32 * _noise(n, rng, 140.0, 900.0) * np.exp(-t / 0.025) + 0.10 * _noise(n, rng, 1500.0, 5000.0) * np.exp(-t / 0.004)
    sig *= 1.0 - np.exp(-t / 0.0015)
    return _finish(sig, 0.03)


def _d_crash(rng, length: float = 1.5, decay: float = 0.36) -> np.ndarray:
    n = int(length * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    f0 = rng.uniform(300.0, 420.0)
    metal = np.zeros(n, dtype=np.float64)
    for j, ratio in enumerate((1.0, 1.47, 2.09, 2.56, 3.13, 3.74, 4.45, 5.20)):
        metal += (1.0 / (1.0 + 0.45 * j)) * np.sin(PI2 * f0 * ratio * t + rng.uniform(0.0, PI2)) * np.exp(-t / (0.28 / (1.0 + 0.25 * j)))
    sig = 0.55 * _noise(n, rng, 4500.0, 13000.0) * np.exp(-t / decay)
    sig += 0.40 * _noise(n, rng, 8000.0, 14500.0) * np.exp(-t / (decay * 0.6))
    sig += 0.35 * metal
    sig *= 1.0 - np.exp(-t / 0.002)
    return _finish(sig, 0.06)


def _d_ride(rng, bell: bool = False) -> np.ndarray:
    n = int(1.0 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    f0 = rng.uniform(430.0, 520.0)
    ping = np.zeros(n, dtype=np.float64)
    for j, ratio in enumerate((1.0, 1.48, 2.05, 2.62, 3.37, 4.10, 4.90, 5.70, 6.60)):
        tau = (0.16 if bell else 0.26) / (1.0 + 0.22 * j)
        amp = 1.0 / (1.0 + 0.35 * j)
        if bell and j == 0:
            amp = 1.6
        ping += amp * np.sin(PI2 * f0 * ratio * t + rng.uniform(0.0, PI2)) * np.exp(-t / tau)
    sig = 0.55 * ping
    sig += (0.22 if bell else 0.45) * _noise(n, rng, 5500.0, 12500.0) * np.exp(-t / (0.22 if bell else 0.10))
    sig *= 1.0 - np.exp(-t / 0.001)
    return _finish(sig, 0.05)


def _d_tambourine(rng) -> np.ndarray:
    n = int(0.42 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    jingle = _noise(n, rng, 6000.0, 13500.0) * np.exp(-t / 0.07) * (0.72 + 0.28 * np.sin(PI2 * 27.0 * t))
    metal = np.zeros(n, dtype=np.float64)
    for f0 in (4600.0, 5600.0, 6900.0, 8100.0):
        metal += np.sin(PI2 * f0 * t + rng.uniform(0.0, PI2)) * np.exp(-t / 0.055)
    sig = jingle + 0.16 * metal
    sig *= 1.0 - np.exp(-t / 0.001)
    return _finish(sig, 0.02)


def _d_cowbell(rng) -> np.ndarray:
    n = int(0.35 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    sig = np.zeros(n, dtype=np.float64)
    for f0, amp, tau in ((540.0, 1.0, 0.11), (800.0, 0.8, 0.10), (1080.0, 0.35, 0.07), (1610.0, 0.2, 0.05)):
        sig += amp * np.sin(PI2 * f0 * t + rng.uniform(0.0, PI2)) * np.exp(-t / tau)
    sig += 0.18 * _noise(n, rng, 1500.0, 5000.0) * np.exp(-t / 0.012)
    sig *= 1.0 - np.exp(-t / 0.001)
    return _finish(sig, 0.02)


def _d_conga(pitch: int, rng) -> np.ndarray:
    base = {60: 330.0, 61: 300.0, 62: 240.0, 63: 215.0, 64: 190.0}.get(int(pitch), 240.0)
    n = int(0.35 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    f = base + base * 0.25 * np.exp(-t / 0.025)
    sig = np.sin(PI2 * np.cumsum(f) / SAMPLE_RATE) * np.exp(-t / 0.085)
    sig += 0.25 * _noise(n, rng, 500.0, 3200.0) * np.exp(-t / 0.018)
    sig *= 1.0 - np.exp(-t / 0.0015)
    return _finish(sig, 0.02)


def _d_shaker(rng) -> np.ndarray:
    n = int(0.18 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    sig = _noise(n, rng, 5000.0, 12500.0) * np.exp(-t / 0.032) * (1.0 - np.exp(-t / 0.006))
    return _finish(sig, 0.015)


def _d_claves(rng) -> np.ndarray:
    n = int(0.2 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    sig = np.sin(PI2 * 2400.0 * t) * np.exp(-t / 0.012) + 0.35 * _noise(n, rng, 2000.0, 6500.0) * np.exp(-t / 0.004)
    sig *= 1.0 - np.exp(-t / 0.0006)
    return _finish(sig, 0.012)


def _d_woodblock(rng) -> np.ndarray:
    n = int(0.22 * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    f = 880.0 + 70.0 * np.exp(-t / 0.012)
    sig = np.sin(PI2 * np.cumsum(f) / SAMPLE_RATE) * np.exp(-t / 0.022) + 0.3 * _noise(n, rng, 1100.0, 5000.0) * np.exp(-t / 0.005)
    sig *= 1.0 - np.exp(-t / 0.0008)
    return _finish(sig, 0.012)


def _drum_kit(pitch, rng) -> np.ndarray:
    p = _parse_perc_pitch(pitch)
    if p in (35, 36):
        return _d_kick(rng)
    if p in (38, 40):
        return _d_snare(rng)
    if p == 37:
        return _d_stick(rng)
    if p == 39:
        return _d_clap(rng)
    if p in _TOM_FREQ:
        return _d_tom(p, rng)
    if p in (42, 44):
        return _d_hat(rng, 0.035)
    if p == 46:
        return _d_hat(rng, 0.20)
    if p in (49, 57):
        return _d_crash(rng)
    if p in (52, 55):
        return _d_crash(rng, 0.6, 0.16)
    if p in (51, 59):
        return _d_ride(rng)
    if p == 53:
        return _d_ride(rng, bell=True)
    if p == 54:
        return _d_tambourine(rng)
    if p == 56:
        return _d_cowbell(rng)
    if p in (60, 61, 62, 63, 64):
        return _d_conga(p, rng)
    if p in (70, 82):
        return _d_shaker(rng)
    if p == 75:
        return _d_claves(rng)
    if p in (76, 77):
        return _d_woodblock(rng)
    # 未知鼓键：按音高挑一个通鼓
    nearest = min(_TOM_FREQ, key=lambda key: abs(key - p)) if _TOM_FREQ else 47
    return _d_tom(nearest, rng)


def _frame_thump(rng, base: float, decay: float, sweep: float = 1.8, attack: float = 0.004,
                 skin: float = 0.45, wood: float = 0.20, jingle: float = 0.0) -> np.ndarray:
    n = int(min(1.8, decay * 4.4 + 0.14) * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    f = base + base * (sweep - 1.0) * np.exp(-t / 0.04)
    body = np.sin(PI2 * np.cumsum(f) / SAMPLE_RATE) * np.exp(-t / decay)
    body = np.tanh(body * 1.4) / 1.4
    sig = body + skin * _noise(n, rng, 100.0, 700.0) * np.exp(-t / 0.05) + wood * _noise(n, rng, 800.0, 2800.0) * np.exp(-t / 0.010)
    if jingle > 0.0:
        sig += jingle * _noise(n, rng, 5000.0, 11500.0) * np.exp(-t / 0.045)
    sig *= 1.0 - np.exp(-t / max(attack, 1e-3))
    return _finish(sig, 0.045)


def _bodhran(pitch, rng) -> np.ndarray:
    p = _parse_perc_pitch(pitch)
    if p in _BODHRAN_LOW:
        return _frame_thump(rng, _BODHRAN_LOW[p], 0.21, sweep=1.9, attack=0.002, skin=0.55, wood=0.30)
    if p in (37, 38, 40):
        # 鼓边 / 掌击：木质 + 皮面
        n = int(0.36 * SAMPLE_RATE)
        t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
        tone = np.sin(PI2 * np.cumsum(190.0 + 40.0 * np.exp(-t / 0.02)) / SAMPLE_RATE) * np.exp(-t / 0.05)
        sig = 0.55 * tone + 0.85 * _noise(n, rng, 700.0, 3500.0) * np.exp(-t / 0.05) + 0.40 * _noise(n, rng, 2200.0, 6500.0) * np.exp(-t / 0.012)
        sig *= 1.0 - np.exp(-t / 0.0012)
        return _finish(sig, 0.02)
    if p in (42, 44, 46):
        # 鼓槌双击的"嗒"声
        n = int(0.16 * SAMPLE_RATE)
        t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
        sig = _noise(n, rng, 2400.0, 6500.0) * np.exp(-t / 0.012) + 0.5 * _noise(n, rng, 1200.0, 3000.0) * np.exp(-t / 0.008)
        sig += 0.35 * np.sin(PI2 * 1100.0 * t) * np.exp(-t / 0.008)
        sig *= 1.0 - np.exp(-t / 0.0008)
        return _finish(sig, 0.012)
    if p in (49, 51, 52, 54, 55, 57):
        n = int(0.5 * SAMPLE_RATE)
        t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
        sig = _noise(n, rng, 3500.0, 9500.0) * np.exp(-t / 0.11) * (0.72 + 0.28 * np.sin(PI2 * 24.0 * t))
        sig += 0.15 * _noise(n, rng, 7000.0, 13000.0) * np.exp(-t / 0.05)
        sig *= 1.0 - np.exp(-t / 0.001)
        return _finish(sig, 0.03)
    return _frame_thump(rng, 100.0, 0.21, sweep=1.9, attack=0.002, skin=0.55, wood=0.30)


def _frame_drum(pitch, rng) -> np.ndarray:
    p = _parse_perc_pitch(pitch)
    if p in _FRAME_LOW:
        # 手鼓：更软、余音更长，带一点铃片沙沙
        return _frame_thump(rng, _FRAME_LOW[p], 0.40, sweep=1.7, attack=0.008, skin=0.38, wood=0.06, jingle=0.05)
    if p in (37, 38, 40):
        n = int(0.42 * SAMPLE_RATE)
        t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
        tone = np.sin(PI2 * np.cumsum(150.0 + 40.0 * np.exp(-t / 0.02)) / SAMPLE_RATE) * np.exp(-t / 0.07)
        sig = 0.55 * tone + 0.8 * _noise(n, rng, 400.0, 2600.0) * np.exp(-t / 0.06)
        sig *= 1.0 - np.exp(-t / 0.003)
        return _finish(sig, 0.03)
    if p in (42, 44, 46):
        # 指钹 / 铃片
        n = int(0.42 * SAMPLE_RATE)
        t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
        sig = _noise(n, rng, 5500.0, 13000.0) * np.exp(-t / 0.09) * (0.72 + 0.28 * np.sin(PI2 * 13.0 * t))
        for f0 in (4200.0, 5600.0, 7300.0):
            sig += 0.10 * np.sin(PI2 * f0 * t + rng.uniform(0.0, PI2)) * np.exp(-t / 0.12)
        sig *= 1.0 - np.exp(-t / 0.002)
        return _finish(sig, 0.03)
    if p in (49, 51, 52, 54, 55, 57):
        n = int(0.55 * SAMPLE_RATE)
        t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
        sig = _noise(n, rng, 5000.0, 12000.0) * np.exp(-t / 0.16) * (0.7 + 0.3 * np.sin(PI2 * 17.0 * t))
        sig += 0.25 * _noise(n, rng, 2500.0, 6000.0) * np.exp(-t / 0.07)
        sig *= 1.0 - np.exp(-t / 0.002)
        return _finish(sig, 0.04)
    return _frame_thump(rng, 105.0, 0.40, sweep=1.7, attack=0.008, skin=0.38, wood=0.06, jingle=0.05)


def _render_drum(timbre: str, pitch, rng, cache=None) -> np.ndarray:
    p = _parse_perc_pitch(pitch)
    key = None
    if cache is not None:
        key = ("d", timbre, int(p))
        hit = cache.get(key)
        if hit is not None:
            return hit
    if timbre == "bodhran":
        out = _bodhran(p, rng)
    elif timbre == "frame_drum":
        out = _frame_drum(p, rng)
    else:
        out = _drum_kit(p, rng)
    if cache is not None and key is not None:
        if len(cache) >= 96:
            cache.clear()
        cache[key] = out
    return out


# ---------------------------------------------------------------------------
# 轨道 -> timbre 解析
# ---------------------------------------------------------------------------

def resolve_timbre(track: dict) -> str:
    """根据 track 字段确定合成音色 id；未知音色按角色回退。"""
    kind = str(track.get("kind") or "").strip().lower()
    inst = str(track.get("instrument_id") or track.get("timbre") or "").strip()
    inst_key = inst.lower()
    alias = _ALIASES.get(inst) or _ALIASES.get(inst_key)
    if kind == "percussion" or inst_key in PERCUSSION_IDS or alias in PERCUSSION_IDS:
        if inst_key in PERCUSSION_IDS:
            return inst_key
        if alias in PERCUSSION_IDS:
            return alias
        return "drum_kit"
    if inst_key in TIMBRES:
        return inst_key
    if alias in TIMBRES:
        return alias
    # 尝试用轨道名/乐器中文名再猜一次
    for field in ("instrument", "name"):
        raw = str(track.get(field) or "").strip()
        if raw in _ALIASES:
            cand = _ALIASES[raw]
            if cand in TIMBRES:
                return cand
        for key, value in _ALIASES.items():
            if key and key in raw and value in TIMBRES:
                return value
    role = str(track.get("role") or "").strip().lower()
    if role == "bass":
        return "bass"
    if role == "rhythm" and kind != "melodic":
        return "drum_kit"
    return "generic"


# ---------------------------------------------------------------------------
# 混响
# ---------------------------------------------------------------------------

def _make_reverb_ir(rng, length: float = 1.25, decay: float = 0.17) -> list:
    """合成混响脉冲响应：扩散噪声 + 早期反射，左右声道不同，能量归一化。"""
    n = int(length * SAMPLE_RATE)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    pre = int(0.018 * SAMPLE_RATE)
    window = np.hanning(96)
    window = window / window.sum()
    irs = []
    for ch in range(2):
        noise = rng.standard_normal(n)
        smooth = np.convolve(noise, window, mode="same")
        diffuse = 0.72 * smooth + 0.28 * noise
        env = np.exp(-t / decay) * (1.0 - np.exp(-t / 0.004))
        base = diffuse * env
        pre_pad = np.zeros(n, dtype=np.float64)
        pre_pad[pre:] = base[: n - pre]
        ir = pre_pad.copy()
        for j, (delay, gain) in enumerate(((0.011 + 0.003 * ch, 0.55), (0.019 + 0.004 * ch, -0.42),
                                            (0.031 - 0.002 * ch, 0.34), (0.043 + 0.002 * ch, 0.26),
                                            (0.061 - 0.003 * ch, -0.20))):
            idx = pre + int((delay + 0.009 * j) * SAMPLE_RATE)
            if idx < n:
                ir[idx] += gain * 1.6
        fade = int(0.09 * SAMPLE_RATE)
        ir[-fade:] *= np.linspace(1.0, 0.0, fade) ** 2
        energy = float(np.sqrt(np.sum(ir * ir))) + 1e-12
        irs.append(ir / energy)
    return irs


def _reverb_prepare(irs: list, n: int) -> tuple:
    """预计算混响 IR 的频谱（供 master 与 stems 复用；同一 seed → 同一 IR）。"""
    nfft = 1 << (n + len(irs[0]) - 1).bit_length()
    specs = [np.fft.rfft(ir.astype(np.float32), nfft) for ir in irs]
    return nfft, specs


def _reverb_apply(send_mono: np.ndarray, nfft: int, ir_specs: list, n: int) -> np.ndarray:
    """用预计算好的 IR 频谱做 FFT 卷积：单声道发送 → (2, n) float32 立体声湿声。"""
    out = np.zeros((2, n), dtype=np.float32)
    spec_send = np.fft.rfft(np.asarray(send_mono, dtype=np.float32), nfft)
    for ch in range(2):
        out[ch] = np.fft.irfft(spec_send * ir_specs[ch], nfft)[:n].astype(np.float32)
    return out


def _reverb(send_mono: np.ndarray, rng) -> np.ndarray:
    """FFT 卷积混响：单声道发送 × 立体声脉冲响应 → (2, N) float32。"""
    n = send_mono.shape[0]
    out = np.zeros((2, n), dtype=np.float32)
    if n < 4096:
        return out
    irs = _make_reverb_ir(rng)
    nfft, specs = _reverb_prepare(irs, n)
    return _reverb_apply(send_mono, nfft, specs, n)


# ---------------------------------------------------------------------------
# 自动混音平衡：主旋律优先，伴奏/低音/鼓从属
# ---------------------------------------------------------------------------

_BALANCE_TARGET = {"harmony": 0.62, "bass": 0.66, "rhythm": 0.58}


def _auto_balance(entries: list) -> list:
    """根据每轨实际合成 RMS 求增益系数（仅调整非 lead 角色，必要时抬 lead）。

    entries: [{"role": 规范化角色, "rms": 实际贡献 RMS}]，返回等长系数列表。
    目标：lead 为 1 倍基准；harmony ≈ 0.62、bass ≈ 0.66、rhythm ≈ 0.58（RMS）。
    这样即使编曲里伴奏音符更密（如摇滚节奏吉他、融合铺底），主旋律也始终最靠前。
    """
    adj = [1.0] * len(entries)
    lead_idxs = [i for i, e in enumerate(entries) if e.get("role") == "lead" and e.get("rms", 0.0) > 1e-9]
    if not lead_idxs or len(lead_idxs) == len(entries):
        return adj
    lead_rms = math.sqrt(sum(entries[i]["rms"] ** 2 for i in lead_idxs))
    if lead_rms <= 1e-9:
        return adj
    for role, ratio in _BALANCE_TARGET.items():
        idxs = [i for i, e in enumerate(entries) if e.get("role") == role and e.get("rms", 0.0) > 1e-9]
        if not idxs:
            continue
        grp = math.sqrt(sum(entries[i]["rms"] ** 2 for i in idxs))
        if grp <= 1e-9:
            continue
        a = _clamp(ratio * lead_rms / grp, 0.32, 2.0)
        for i in idxs:
            adj[i] = a
    others = [entries[i]["rms"] * adj[i] for i in range(len(entries)) if entries[i].get("role") != "lead" and entries[i].get("rms", 0.0) > 1e-9]
    if others:
        top = max(others)
        if top > 1.05 * lead_rms:
            boost = _clamp(top * 1.12 / lead_rms, 1.0, 1.6)
            for i in lead_idxs:
                adj[i] = boost
    return adj


# ---------------------------------------------------------------------------
# 母带处理：淡入淡出、软限幅、峰值归一化 ~0.9、RMS 控制
# ---------------------------------------------------------------------------

_LAST_MASTER: dict = {}


def _finalize(mix: np.ndarray) -> tuple:
    x = np.array(mix, dtype=np.float64, copy=True)
    x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
    n = x.shape[1]
    raw_peak = float(np.max(np.abs(x))) if x.size else 0.0
    raw_rms = float(np.sqrt(np.mean(x * x))) if x.size else 0.0
    # 淡入 10ms / 淡出 0.65s（避免开头结尾咔哒声与混响尾巴被硬切）
    fade_in = min(n, int(0.010 * SAMPLE_RATE))
    if fade_in > 1:
        x[:, :fade_in] *= (0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, fade_in)))[None, :]
    fade_out = min(n, int(0.65 * SAMPLE_RATE))
    if fade_out > 1:
        x[:, -fade_out:] *= (0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, fade_out)))[None, :]
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak <= 1e-9:
        return np.zeros((2, n), dtype=np.float32), 0.0
    x /= peak
    # 很轻的软限幅：只把偶发的重合峰值圆一下（不压动态），避免削波同时保留力度层次
    drive = 0.60
    x = np.tanh(x * drive) / math.tanh(drive)
    x *= TARGET_PEAK / float(np.max(np.abs(x)))
    rms = float(np.sqrt(np.mean(x * x)))
    raw_crest = raw_peak / raw_rms if raw_rms > 1e-12 else 0.0
    capped = False
    dense = False
    expanded = 1.0
    if rms > 0.176:
        # 持续音很密（例如整首只有铺底）：用温和的幂次扩展拉开峰值与平均电平，
        # 让峰值保持 0.9 的同时尽量把 RMS 拉回 0.06~0.18；只在这种少见情况下启用。
        lo_p, hi_p = 1.0, 1.75
        best = None
        for _ in range(9):
            mid = (lo_p + hi_p) / 2.0
            y = np.sign(x) * np.power(np.abs(x) / TARGET_PEAK, mid) * TARGET_PEAK
            yrms = float(np.sqrt(np.mean(y * y)))
            if yrms <= 0.170:
                best = (y, yrms, mid)
                hi_p = mid
            else:
                lo_p = mid
        if best is None:
            # 极端情况（几乎全是持续音、没有任何瞬态）：不牺牲峰值，允许 RMS 略高于 0.18
            dense = True
        else:
            x, rms, expanded = best
    elif rms < 0.065:
        # 极端稀疏/瞬态主导：再压一次峰值，把整体托起来
        y = np.tanh(x / TARGET_PEAK * 2.4) / math.tanh(2.4)
        y *= TARGET_PEAK / float(np.max(np.abs(y)))
        yrms = float(np.sqrt(np.mean(y * y)))
        x, rms = y, yrms
    _LAST_MASTER.clear()
    _LAST_MASTER.update({
        "raw_peak": raw_peak, "raw_rms": raw_rms, "raw_crest": raw_crest,
        "rms": rms, "peak": float(np.max(np.abs(x))), "capped": capped, "dense": dense, "expanded": expanded,
    })
    return x.astype(np.float32), rms


# ---------------------------------------------------------------------------
# 兜底：没有任何可用音符时的柔和琶音（防止静音）
# ---------------------------------------------------------------------------

def _fallback_mix(n: int, total_beats: float, bpm: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng((abs(int(seed)) + 0xFA11) & 0x7FFFFFFF)
    mix = np.zeros((2, n), dtype=np.float64)
    beat_s = 60.0 / max(bpm, 30.0)
    step = max(0.18, beat_s * 0.5)
    pitches = [62, 66, 69, 74, 69, 66, 62, 57]
    pluck_cache: dict = {}
    t = 0.0
    i = 0
    while t < n / SAMPLE_RATE - 0.15:
        sig = _render_pluck(midi_to_hz(pitches[i % len(pitches)]), step * 0.92, "harp", rng, cache=pluck_cache) * 0.55
        s = int(t * SAMPLE_RATE)
        e = min(n, s + sig.size)
        if e > s:
            mix[0, s:e] += sig[: e - s] * 0.62
            mix[1, s:e] += sig[: e - s] * 0.62
        t += step
        i += 1
    return mix


# ---------------------------------------------------------------------------
# 主合成
# ---------------------------------------------------------------------------

def _resolve_duration(project: dict, tracks: list) -> tuple:
    bpm = _clamp(_as_float(project.get("bpm"), 90.0), 20.0, 320.0)
    form = project.get("form") if isinstance(project.get("form"), list) else []
    total_beats = _as_float(project.get("total_beats"), 0.0)
    if total_beats <= 0.0:
        for section in form:
            if isinstance(section, dict):
                total_beats = max(total_beats, _as_float(section.get("start_beat"), 0.0) + _as_float(section.get("duration_beats"), 0.0))
    if total_beats <= 0.0:
        for track in tracks:
            if not isinstance(track, dict):
                continue
            for note in track.get("notes") or []:
                if isinstance(note, dict):
                    total_beats = max(total_beats, _as_float(note.get("start"), 0.0) + _as_float(note.get("dur", note.get("duration")), 0.0))
    if total_beats <= 0.0:
        fallback_s = _as_float(project.get("duration_seconds"), 0.0)
        total_beats = max(4.0, fallback_s * bpm / 60.0) if fallback_s > 0 else 8.0
    return bpm, total_beats


def _render_track_buffers(project: dict) -> dict:
    """逐轨合成 mono 缓冲（已按自动平衡缩放），供 synthesize_mix / render_stems 共用。

    返回 {"project", "form", "bpm", "total_beats", "duration_s", "n", "seed", "track_bufs"}；
    track_bufs 每项含 buf(float32, n)、role、pan_l/pan_r、send_amt、timbre、gain、pan 等。
    """
    project = project if isinstance(project, dict) else {}
    tracks = project.get("tracks") if isinstance(project.get("tracks"), list) else []
    tracks = [t for t in tracks if isinstance(t, dict)]
    form = project.get("form") if isinstance(project.get("form"), list) else []
    form = [s for s in form if isinstance(s, dict)] if form else []
    bpm, total_beats = _resolve_duration(project, tracks)
    duration_s = total_beats * 60.0 / bpm
    n = max(1, int(round(duration_s * SAMPLE_RATE)))
    seed = _as_int(project.get("seed"), 20261218)
    seed = abs(seed) & 0x7FFFFFFF
    energy_map = _track_energy(project)

    track_bufs: list = []
    # 同音符缓存：同一首歌里大量重复的 (音色, 音高, 时值) 只合成一次
    pluck_cache: dict = {}
    sustain_cache: dict = {}
    drum_cache: dict = {}
    timpani_cache: dict = {}

    for t_idx, track in enumerate(tracks):
        notes = track.get("notes") if isinstance(track.get("notes"), list) else []
        timbre = resolve_timbre(track)
        is_perc = timbre in PERCUSSION_IDS
        role = str(track.get("role") or ("rhythm" if is_perc else "harmony")).strip().lower()
        norm_role = role if role in ("lead", "harmony", "bass", "rhythm") else "harmony"
        role_weight = _ROLE_WEIGHT.get(role, 0.72)
        gain = _clamp(_as_float(track.get("gain"), _DEFAULT_GAIN.get(role, 0.65)), 0.0, 1.6)
        pan = _clamp(_as_float(track.get("pan"), 0.0), -1.0, 1.0)
        angle = (pan + 1.0) * math.pi / 4.0
        pan_l = math.cos(angle) * math.sqrt(2.0)
        pan_r = math.sin(angle) * math.sqrt(2.0)
        send_amt = _ROLE_SEND.get(role, 0.25) + _TIMBRE_SEND_BONUS.get(timbre, 0.0)
        level = _LEVELS.get(timbre, 0.7)
        track_energy_sum = 0.0
        buf = np.zeros(n, dtype=np.float32)

        for n_idx, note in enumerate(notes):
            if not isinstance(note, dict):
                continue
            start = _as_float(note.get("start"), 0.0)
            dur = _as_float(note.get("dur", note.get("duration")), 0.0)
            start_s = start * 60.0 / bpm  # 拍 -> 秒（注意：note.start 单位是“拍”，不是秒）
            if start < 0.0 or start_s >= duration_s - 1e-4:
                continue
            if not is_perc and dur <= 0.0:
                continue
            if is_perc:
                pitch = _parse_perc_pitch(note.get("pitch", note.get("name", 47)))
                dur = max(dur, 0.1)
            else:
                pitch = _parse_melodic_pitch(note.get("pitch"), None)
                if pitch is None:
                    continue
            vel = _as_float(note.get("vel"), 90.0)
            energy = _note_energy(note, energy_map, form)
            amp = level * role_weight * gain * _velocity_gain(vel) * _energy_gain(energy)
            if amp <= 1e-6:
                continue
            rng = np.random.default_rng([seed, t_idx + 1, n_idx + 1, int(pitch) & 0xFFFF, 0xA11CE])
            if timbre == "timpani":
                sig = _render_timpani(midi_to_hz(pitch), dur, rng, cache=timpani_cache)
            elif is_perc:
                sig = _render_drum(timbre, pitch, rng, cache=drum_cache)
            elif timbre in _SUSTAINED:
                sig = _render_sustained(midi_to_hz(pitch), dur, timbre, rng, cache=sustain_cache)
            elif timbre in _PLUCK:
                sig = _render_pluck(midi_to_hz(pitch), dur, timbre, rng, cache=pluck_cache)
            else:
                sig = _render_sustained(midi_to_hz(pitch), dur, "generic", rng, cache=sustain_cache)

            s = int(round(start_s * SAMPLE_RATE))
            if s >= n:
                continue
            avail = n - s
            if sig.size > avail:
                sig = sig[:avail].copy()
                if sig.size > 2:
                    nf = min(sig.size, max(1, int(0.01 * SAMPLE_RATE)))
                    sig[-nf:] *= np.linspace(1.0, 0.0, nf)
            if sig.size == 0:
                continue
            mono = sig * amp
            e = s + mono.size
            buf[s:e] += mono.astype(np.float32)
            track_energy_sum += float(np.sum(mono * mono))
        rms_i = math.sqrt(max(track_energy_sum, 0.0) / max(n, 1))
        track_bufs.append({
            "buf": buf, "role": role, "norm_role": norm_role, "rms": rms_i,
            "timbre": timbre, "gain": gain, "pan": pan, "pan_l": pan_l, "pan_r": pan_r,
            "send_amt": send_amt, "track": track,
            "note_count": len([x for x in notes if isinstance(x, dict)]),
        })

    # 自动混音平衡：以实际合成的 RMS 为准，让主旋律最靠前、伴奏/低音/鼓从属
    adj_list = _auto_balance([{"role": b["norm_role"], "rms": b["rms"]} for b in track_bufs])
    for b, a in zip(track_bufs, adj_list):
        g = float(a)
        b["buf"] *= g  # 原地缩放，省内存
        b["adj"] = g
        b["rms_adj"] = b["rms"] * g
    return {
        "project": project, "form": form, "bpm": bpm, "total_beats": total_beats,
        "duration_s": duration_s, "n": n, "seed": seed, "track_bufs": track_bufs,
    }


def synthesize_mix(project: dict, collect_stats: bool = False) -> dict:
    """把 project 合成为立体声浮点音频（已做母带归一化）。

    返回 {"audio": float32 (2, N), "sample_rate", "duration", "peak", "rms", "stats"}。
    collect_stats=True 时 stats 含每条轨的合成贡献 RMS（相对值，便于调音/测试）。
    """
    info = _render_track_buffers(project if isinstance(project, dict) else {})
    form = info["form"]
    bpm = info["bpm"]
    total_beats = info["total_beats"]
    n = info["n"]
    seed = info["seed"]
    track_bufs = info["track_bufs"]
    stats = []
    mix = np.zeros((2, n), dtype=np.float32)
    send_mono = np.zeros(n, dtype=np.float32)
    tmp = np.empty(n, dtype=np.float32)
    for b in track_bufs:
        buf = b["buf"]
        if b["send_amt"] > 0.0:
            np.multiply(buf, b["send_amt"], out=tmp)
            send_mono += tmp
        np.multiply(buf, b["pan_l"], out=tmp)
        mix[0] += tmp
        np.multiply(buf, b["pan_r"], out=tmp)
        mix[1] += tmp
        if collect_stats:
            stats.append({
                "id": b["track"].get("id"),
                "name": b["track"].get("name"),
                "role": b["role"],
                "timbre": b["timbre"],
                "notes": b["note_count"],
                "rms": b["rms_adj"],
                "gain": b["gain"],
                "pan": b["pan"],
                "adj": b["adj"],
            })
    track_bufs.clear()

    # 轻混响（FFT 卷积，单声道发送 → 立体声湿声）
    if float(np.max(np.abs(send_mono))) > 1e-7:
        rev_rng = np.random.default_rng((seed ^ 0x5EED) & 0x7FFFFFFF)
        wet = _reverb(send_mono, rev_rng)
        mix += wet * _WET_GAIN
        del wet
    del send_mono, tmp

    # 空工程兜底：柔和琶音，绝不输出静音
    if float(np.max(np.abs(mix))) < 1e-6:
        mix = _fallback_mix(n, total_beats, bpm, seed).astype(np.float32)

    audio, rms = _finalize(mix)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    result = {
        "audio": audio,
        "sample_rate": SAMPLE_RATE,
        "duration": n / SAMPLE_RATE,
        "peak": peak,
        "rms": rms,
        "total_beats": total_beats,
        "bpm": bpm,
    }
    if collect_stats:
        result["stats"] = stats
    return result


# ---------------------------------------------------------------------------
# 写 WAV / 自检
# ---------------------------------------------------------------------------

def _write_wav(path: Path, audio: np.ndarray, sample_rate: int = SAMPLE_RATE) -> None:
    """把 (2, N) float32 立体声写成 16-bit PCM WAV。"""
    data = np.asarray(audio, dtype=np.float64)
    if data.ndim == 1:
        data = np.stack([data, data], axis=0)
    if data.shape[0] != 2:
        data = data[:2] if data.shape[0] > 2 else np.vstack([data, data[:1]])
    data = np.nan_to_num(data, nan=0.0, posinf=0.0, neginf=0.0)
    pcm = np.clip(data, -1.0, 1.0)
    pcm = np.round(pcm * 32767.0).astype("<i2")
    interleaved = np.ascontiguousarray(pcm.T.reshape(-1))
    # 先写进内存，再用「唯一临时名 + replace 重试」落盘：避免并发写撞同一个 .tmp，
    # 也避免 Windows 上旧 preview.wav 仍被响应/播放器句柄占用时替换失败。
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(int(sample_rate))
        wav.writeframes(interleaved.tobytes())
    write_bytes_atomic(path, buf.getvalue())


def audio_fingerprint(project: dict) -> str:
    """与音频渲染有关的 project 字段的稳定指纹（用于判断 preview.wav 是否需要重渲染）。"""
    project = project if isinstance(project, dict) else {}
    form = project.get("form") if isinstance(project.get("form"), list) else []
    tracks = project.get("tracks") if isinstance(project.get("tracks"), list) else []
    payload = {
        "v": RENDER_VERSION,
        "bpm": project.get("bpm"),
        "meter": project.get("meter"),
        "total_beats": project.get("total_beats"),
        "seed": project.get("seed"),
        "form": [
            [s.get("id"), s.get("start_beat"), s.get("duration_beats"), s.get("energy")]
            for s in form if isinstance(s, dict)
        ],
        "tracks": [],
    }
    for track in tracks:
        if not isinstance(track, dict):
            continue
        notes = track.get("notes") if isinstance(track.get("notes"), list) else []
        payload["tracks"].append({
            "id": track.get("id"),
            "kind": track.get("kind"),
            "instrument_id": track.get("instrument_id"),
            "timbre": track.get("timbre"),
            "role": track.get("role"),
            "gain": track.get("gain"),
            "pan": track.get("pan"),
            "notes": [
                [
                    round(_as_float(note.get("start"), 0.0), 4),
                    round(_as_float(note.get("dur", note.get("duration")), 0.0), 4),
                    note.get("pitch"),
                    _as_float(note.get("vel"), 90.0),
                    note.get("section"),
                ]
                for note in notes if isinstance(note, dict)
            ],
        })
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:20]


def analyze_wav(path) -> dict:
    """自检 WAV：采样率/声道/位深/时长/峰值/RMS/是否静音/是否削波/最大相邻跳变。"""
    path = Path(path)
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        rate = wav.getframerate()
        frames = wav.getnframes()
        raw = wav.readframes(frames)
    if width != 2:
        raise ValueError("只支持 16-bit PCM WAV")
    data = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels)
    peak = float(np.max(np.abs(data))) if data.size else 0.0
    rms = float(np.sqrt(np.mean(data * data))) if data.size else 0.0
    if data.ndim == 2:
        step = float(np.max(np.abs(np.diff(data, axis=0)))) if data.shape[0] > 1 else 0.0
    else:
        step = float(np.max(np.abs(np.diff(data)))) if data.size > 1 else 0.0
    return {
        "path": str(path),
        "channels": channels,
        "sample_width_bits": width * 8,
        "sample_rate": rate,
        "frames": frames,
        "duration": frames / float(rate) if rate else 0.0,
        "peak": peak,
        "rms": rms,
        "silent": bool(rms < 1e-4),
        "clipped": bool(peak >= 0.999),
        "max_step": step,
        "finite": bool(np.all(np.isfinite(data))),
    }


def render_preview(project: dict, out_dir) -> str:
    """合成全曲 → <out_dir>/preview.wav；返回相对文件名 "preview.wav"。"""
    out_path_dir = Path(out_dir)
    out_path_dir.mkdir(parents=True, exist_ok=True)
    result = synthesize_mix(project)
    _write_wav(out_path_dir / "preview.wav", result["audio"])
    update_state(out_path_dir, preview=audio_fingerprint(project))
    return "preview.wav"


def _fade_vector(n: int) -> np.ndarray:
    """与 _finalize 相同的淡入(10ms)/淡出(0.65s) 包络，供 stems 逐轨使用。"""
    f = np.ones(n, dtype=np.float32)
    fi = min(n, int(0.010 * SAMPLE_RATE))
    if fi > 1:
        f[:fi] *= (0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, fi))).astype(np.float32)
    fo = min(n, int(0.65 * SAMPLE_RATE))
    if fo > 1:
        f[-fo:] *= (0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, fo))).astype(np.float32)
    return f


def _stem_id(track: dict, index: int, used: set) -> str:
    """stem 文件名用的安全 id（stems/<track_id>.wav 的 <track_id>）。"""
    raw = str(track.get("id") or track.get("name") or f"track_{index + 1:02d}").strip()
    safe = re.sub(r"[^A-Za-z0-9_\-]+", "_", raw).strip("_") or f"track_{index + 1:02d}"
    safe = safe[:80]
    base = safe
    k = 2
    while safe.lower() in used:
        safe = f"{base}_{k}"
        k += 1
    used.add(safe.lower())
    return safe


def render_stems(project: dict, out_dir) -> list:
    """为每条轨写 <out_dir>/stems/<track_id>.wav（44.1kHz/16bit/立体声）。

    每轨 stem = 该轨在最终混音里的实际贡献：自身 gain、声像、自动平衡、混响发送
    （每轨各自与同一 IR 卷积，线性叠加 = master 的混响）以及开头/结尾的淡入淡出。
    所有 stems 以单位增益相加 ≈ pre-master 混音（与 master preview 只差母带软限幅/
    归一化带来的微小差异）。不写 preview.wav、不改 project、不写 .audio_state.json。
    返回相对路径列表（按 tracks 顺序，如 "stems/lead_tin_whistle.wav"）。
    """
    project = project if isinstance(project, dict) else {}
    out_path = Path(out_dir)
    stems_dir = out_path / "stems"
    stems_dir.mkdir(parents=True, exist_ok=True)

    info = _render_track_buffers(project)
    n = info["n"]
    seed = info["seed"]
    track_bufs = info["track_bufs"]
    if not track_bufs:
        return []

    # 1) 逐轨干声 + 各自的混响湿声 → 累加成 pre-master 混音；同时暂存 stems
    rev_prepared = None
    mix = np.zeros((2, n), dtype=np.float32)
    stems = []
    stem_peak = 0.0
    for b in track_bufs:
        buf = b["buf"]
        stem = np.empty((2, n), dtype=np.float32)
        np.multiply(buf, b["pan_l"], out=stem[0])
        np.multiply(buf, b["pan_r"], out=stem[1])
        if b["send_amt"] > 0.0 and float(np.max(np.abs(buf))) > 1e-7:
            if rev_prepared is None:
                rev_rng = np.random.default_rng((seed ^ 0x5EED) & 0x7FFFFFFF)
                rev_prepared = _reverb_prepare(_make_reverb_ir(rev_rng), n)
            nfft, specs = rev_prepared
            wet = _reverb_apply(buf * b["send_amt"], nfft, specs, n)
            wet *= _WET_GAIN
            stem += wet
            del wet
        stem_peak = max(stem_peak, float(np.max(np.abs(stem))))
        mix += stem
        stems.append(stem)
        b["buf"] = None  # 释放 mono 缓冲，降低峰值内存

    # 2) 用与 render_preview 相同的母带链算 master，并求全局标量 g：
    #    使 stems 相加的 RMS 尽量贴近 master，同时保证相加后的峰值 ≤ 0.995（不削波）。
    master_audio, master_rms = _finalize(mix)
    del master_audio
    fade = _fade_vector(n)
    mix[0] *= fade
    mix[1] *= fade
    faded_peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    faded_rms = float(np.sqrt(np.mean(mix.astype(np.float64) ** 2))) if mix.size else 0.0
    del mix
    g = 0.0
    if master_rms > 1e-9 and faded_peak > 1e-9 and faded_rms > 1e-9 and stem_peak > 1e-9:
        g = min(0.995 / faded_peak, master_rms / faded_rms, 0.995 / stem_peak)

    # 3) 逐轨写 16-bit WAV
    used: set = set()
    paths = []
    for index, (b, stem) in enumerate(zip(track_bufs, stems)):
        stem[0] *= fade
        stem[1] *= fade
        if g > 0.0:
            stem *= g
        np.clip(stem, -0.999, 0.999, out=stem)
        rel = "stems/" + _stem_id(b["track"], index, used) + ".wav"
        _write_wav(out_path / rel, stem)
        paths.append(rel)
    return paths


__all__ = [
    "SAMPLE_RATE", "TARGET_PEAK", "TIMBRES", "PERCUSSION_IDS",
    "render_preview", "render_stems", "synthesize_mix", "analyze_wav", "audio_fingerprint",
    "resolve_timbre", "midi_to_hz",
]
