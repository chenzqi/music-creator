"""预览音频合成（synth.py）测试：WAV 规格 / 时长 / 峰值 / RMS / 音色 / 打击乐 / 定点时序 / 兜底。"""
from __future__ import annotations

import hashlib
import os
import tempfile
import time
import unittest
import wave
from pathlib import Path

import numpy as np

from test_audio_common import (
    make_project, melodic_track, perc_track, tiny_project,
    workspace,
)
from music_agent.audio import synth
from music_agent.audio.synth import (
    PERCUSSION_IDS, SAMPLE_RATE, TIMBRES, analyze_wav, midi_to_hz, render_preview,
    resolve_timbre, synthesize_mix,
)


def _hash_audio(audio) -> str:
    return hashlib.sha1(np.ascontiguousarray(audio).tobytes()).hexdigest()


def _seg_rms(audio, a: float, b: float) -> float:
    sr = SAMPLE_RATE
    seg = audio[:, max(0, int(a * sr)):min(audio.shape[1], int(b * sr))].astype(np.float64)
    if seg.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(seg * seg)))


def _centroid(audio) -> float:
    mono = audio.mean(axis=0).astype(np.float64)
    spec = np.abs(np.fft.rfft(mono * np.hanning(mono.size)))
    freqs = np.fft.rfftfreq(mono.size, 1.0 / SAMPLE_RATE)
    return float((spec * freqs).sum() / (spec.sum() + 1e-12))


class SynthWavTest(unittest.TestCase):
    def test_wav_format_duration_peak_rms(self):
        project = make_project()
        expected_duration = project["total_beats"] * 60.0 / project["bpm"]
        with workspace() as tmp:
            t0 = time.perf_counter()
            rel = render_preview(project, tmp)
            elapsed = time.perf_counter() - t0
            self.assertEqual(rel, "preview.wav")
            path = Path(tmp) / "preview.wav"
            self.assertTrue(path.is_file())
            # 直接解析 WAV 头
            with wave.open(str(path), "rb") as wav:
                self.assertEqual(wav.getnchannels(), 2)
                self.assertEqual(wav.getsampwidth(), 2)
                self.assertEqual(wav.getframerate(), 44100)
                frames = wav.getnframes()
            self.assertAlmostEqual(frames / 44100.0, expected_duration, delta=0.05)
            info = analyze_wav(path)
            self.assertEqual(info["sample_rate"], 44100)
            self.assertEqual(info["channels"], 2)
            self.assertEqual(info["sample_width_bits"], 16)
            self.assertAlmostEqual(info["duration"], expected_duration, delta=0.05)
            self.assertGreaterEqual(info["peak"], 0.86)
            self.assertLessEqual(info["peak"], 0.95)
            self.assertGreaterEqual(info["rms"], 0.06)
            self.assertLessEqual(info["rms"], 0.18)
            self.assertFalse(info["silent"])
            self.assertFalse(info["clipped"])
            self.assertTrue(info["finite"])
            self.assertGreater(info["max_step"], 0.002)
            self.assertLess(info["max_step"], 0.7)
            # 状态缓存文件（不进入 package）
            self.assertTrue((Path(tmp) / ".audio_state.json").is_file())
        self.assertLess(elapsed, 8.0)

    def test_audio_edges_are_quiet_and_no_nan(self):
        project = make_project()
        result = synthesize_mix(project)
        audio = result["audio"]
        self.assertEqual(audio.dtype, np.float32)
        self.assertEqual(audio.shape[0], 2)
        self.assertTrue(np.all(np.isfinite(audio)))
        # 淡入/淡出：首尾采样接近 0，避免咔哒声
        self.assertLess(float(np.max(np.abs(audio[:, 0]))), 0.01)
        self.assertLess(float(np.max(np.abs(audio[:, -1]))), 0.01)
        self.assertLess(float(np.max(np.abs(np.diff(audio, axis=1)))), 0.7)

    def test_deterministic(self):
        project = make_project()
        a = synthesize_mix(project)["audio"]
        b = synthesize_mix(project)["audio"]
        self.assertEqual(_hash_audio(a), _hash_audio(b))

    def test_timing_uses_beats_not_seconds(self):
        """回归：note.start 单位是拍；120 BPM 下第 6 拍 = 3.0 秒才开始发声。"""
        form = [{"id": "A", "name": "A 段", "bars": 2, "start_bar": 0, "start_beat": 0.0,
                 "duration_beats": 8.0, "energy": 0.7, "description": "x"}]
        notes = [{"start": 6.0, "dur": 1.5, "pitch": 62, "vel": 100, "section": "A"}]
        project = tiny_project([melodic_track("piano", notes)], bpm=120, total_beats=8, form=form)
        audio = synthesize_mix(project)["audio"]
        # 3.0 秒之前应是静音（音符还没开始）
        self.assertLess(_seg_rms(audio, 0.2, 2.6), 0.002)
        # 3.0 秒之后应有明显声音
        self.assertGreater(_seg_rms(audio, 3.05, 3.5), 0.01)
        # 同样的“第 6 拍”，60 BPM 时应出现在 6.0 秒
        project60 = tiny_project([melodic_track("piano", notes)], bpm=60, total_beats=8, form=form)
        audio60 = synthesize_mix(project60)["audio"]
        self.assertLess(_seg_rms(audio60, 0.2, 5.6), 0.002)
        self.assertGreater(_seg_rms(audio60, 6.05, 6.5), 0.01)

    def test_meters_and_arbitrary_bpm_duration(self):
        note = [{"start": 0.0, "dur": 1.0, "pitch": 69, "vel": 90, "section": "A"}]
        cases = [("6/8", 96, 12.0, 7.5), ("4/4", 137, 16.0, 16.0 * 60.0 / 137.0), ("3/4", 60, 12.0, 12.0), ("4/4", 73, 20.0, 20.0 * 60.0 / 73.0)]
        with workspace() as tmp:
            for i, (meter, bpm, beats, expected) in enumerate(cases):
                form = [{"id": "A", "name": "A 段", "bars": 4, "start_bar": 0, "start_beat": 0.0,
                         "duration_beats": beats, "energy": 0.7, "description": "x"}]
                project = tiny_project([melodic_track("flute", note)], bpm=bpm, total_beats=beats, meter=meter, form=form)
                out = Path(tmp) / f"case{i}"
                render_preview(project, out)
                info = analyze_wav(out / "preview.wav")
                self.assertAlmostEqual(info["duration"], expected, delta=0.05, msg=f"{meter} {bpm} BPM")
                self.assertGreaterEqual(info["peak"], 0.86)
                self.assertGreater(info["rms"], 0.02)

    def test_sections_follow_energy_arc(self):
        project = make_project()
        audio = synthesize_mix(project)["audio"]
        bpm = project["bpm"]
        rms = {}
        for sec in project["form"]:
            a = sec["start_beat"] * 60.0 / bpm
            b = (sec["start_beat"] + sec["duration_beats"]) * 60.0 / bpm
            rms[sec["id"]] = _seg_rms(audio, a, b)
        # 前奏/尾奏应明显低于最饱满的 A″ 段
        self.assertLess(rms["intro"], rms["A3"] * 0.85)
        self.assertLess(rms["outro"], rms["A3"] * 0.85)
        self.assertGreater(rms["B"], rms["A"] * 0.95)


class SynthTimbresTest(unittest.TestCase):
    def test_all_25_timbres_audible_and_distinct(self):
        self.assertEqual(len(TIMBRES), 25)
        pitches = {"bass": 40, "cello": 48, "timpani": 45}
        hashes = {}
        for timbre in TIMBRES:
            if timbre in PERCUSSION_IDS:
                notes = [
                    {"start": 0.0, "dur": 0.25, "pitch": 36, "name": "kick", "vel": 100, "section": "A"},
                    {"start": 0.5, "dur": 0.25, "pitch": 38, "name": "snare", "vel": 88, "section": "A"},
                    {"start": 1.0, "dur": 0.25, "pitch": 42, "name": "closed_hat", "vel": 70, "section": "A"},
                    {"start": 1.5, "dur": 0.25, "pitch": 36, "name": "kick", "vel": 95, "section": "A"},
                ]
                track = perc_track(timbre, notes)
            else:
                pitch = pitches.get(timbre, 72)
                notes = [{"start": 0.0, "dur": 1.0, "pitch": pitch, "name": "", "vel": 100, "section": "A"}]
                role = "rhythm" if timbre == "timpani" else "lead"
                track = melodic_track(timbre, notes, role=role)
            project = tiny_project([track], bpm=120, total_beats=4.0)
            result = synthesize_mix(project)
            audio = result["audio"]
            self.assertTrue(np.all(np.isfinite(audio)), timbre)
            self.assertGreaterEqual(result["peak"], 0.86, timbre)
            self.assertGreater(result["rms"], 0.02, f"{timbre} 几乎静音")
            h = _hash_audio(audio)
            self.assertNotIn(h, hashes, f"{timbre} 与 {hashes.get(h)} 完全同音")
            hashes[h] = timbre
        self.assertEqual(len(hashes), 25)

    def test_timbre_character_sanity(self):
        """粗粒度音色特征：低音区 / 明亮区应落在合理范围（不刺耳、不跑偏）。"""
        def render_one(timbre, pitch=69):
            notes = [{"start": 0.0, "dur": 1.5, "pitch": pitch, "vel": 100, "section": "A"}]
            project = tiny_project([melodic_track(timbre, notes)], bpm=120, total_beats=4.0)
            return synthesize_mix(project)["audio"]

        bass_c = _centroid(render_one("bass", 40))
        cello_c = _centroid(render_one("cello", 48))
        whistle_c = _centroid(render_one("tin_whistle", 72))
        flute_c = _centroid(render_one("flute", 72))
        pad_c = _centroid(render_one("synth_pad", 60))
        self.assertLess(bass_c, 1200)
        self.assertLess(cello_c, 3000)
        self.assertGreater(whistle_c, 1500)
        self.assertGreater(whistle_c, flute_c * 0.9)  # 锡笛比长笛更亮/更气
        self.assertLess(pad_c, 3500)

    def test_percussion_instruments_differ(self):
        notes = [
            {"start": 0.0, "dur": 0.25, "pitch": 36, "name": "dum", "vel": 100, "section": "A"},
            {"start": 0.5, "dur": 0.25, "pitch": 38, "name": "tek", "vel": 90, "section": "A"},
            {"start": 1.0, "dur": 0.25, "pitch": 42, "name": "tip", "vel": 70, "section": "A"},
        ]
        hashes = {}
        for timbre in ("drum_kit", "bodhran", "frame_drum"):
            project = tiny_project([perc_track(timbre, notes)], bpm=120, total_beats=4.0)
            audio = synthesize_mix(project)["audio"]
            self.assertGreater(_seg_rms(audio, 0.0, 0.4), 0.01)
            hashes[timbre] = _hash_audio(audio)
        self.assertEqual(len(set(hashes.values())), 3)

    def test_percussion_not_truncated_by_short_note_duration(self):
        """"打击乐按固定衰减包络，不会被 0.25 拍的 dur 截断：底鼓在音符结束后仍有尾音。"""
        notes = [{"start": 0.0, "dur": 0.25, "pitch": 36, "name": "kick", "vel": 110, "section": "A"}]
        project = tiny_project([perc_track("drum_kit", notes)], bpm=120, total_beats=4.0)
        audio = synthesize_mix(project)["audio"]
        # 音符 0.125s 就“结束”了；0.2~0.35s 仍应有底鼓余音
        self.assertGreater(_seg_rms(audio, 0.2, 0.35), 0.01)

    def test_timpani_pitched(self):
        def render(pitch):
            notes = [{"start": 0.0, "dur": 2.0, "pitch": pitch, "vel": 110, "section": "A"}]
            project = tiny_project([melodic_track("timpani", notes, role="rhythm")], bpm=60, total_beats=4.0)
            return synthesize_mix(project)["audio"]

        a = render(45)  # A2 ≈ 110 Hz
        b = render(50)  # D3 ≈ 147 Hz
        self.assertEqual(_hash_audio(a) != _hash_audio(b), True)

        def peak_freq(audio):
            mono = audio.mean(axis=0).astype(np.float64)[: int(1.0 * SAMPLE_RATE)]
            spec = np.abs(np.fft.rfft(mono * np.hanning(mono.size)))
            freqs = np.fft.rfftfreq(mono.size, 1.0 / SAMPLE_RATE)
            band = (freqs > 70) & (freqs < 500)
            return float(freqs[band][np.argmax(spec[band])])

        self.assertAlmostEqual(peak_freq(a), 110.0, delta=12.0)
        self.assertAlmostEqual(peak_freq(b), 146.8, delta=12.0)

    def test_unknown_timbre_falls_back(self):
        track = {"id": "lead_x", "name": "主旋律 · 未知乐器", "role": "lead", "instrument_id": "kazoo_unknown",
                 "instrument": "未知乐器", "kind": "melodic", "channel": 0, "program": 0, "gain": 0.9,
                 "pan": 0.0, "notes": [{"start": 0.0, "dur": 2.0, "pitch": 69, "vel": 95, "section": "A"}]}
        self.assertEqual(resolve_timbre(track), "generic")
        project = tiny_project([track], bpm=120, total_beats=4.0)
        audio = synthesize_mix(project)["audio"]
        self.assertGreater(_seg_rms(audio, 0.0, 0.6), 0.01)

    def test_lead_is_louder_than_accompaniment(self):
        project = make_project()
        result = synthesize_mix(project, collect_stats=True)
        stats = {s["role"]: s["rms"] for s in result["stats"]}
        self.assertIn("lead", stats)
        for role in ("harmony", "bass", "rhythm"):
            if role in stats:
                self.assertGreater(stats["lead"], stats[role] * 1.15, f"lead 不应被 {role} 盖过")
        self.assertGreater(stats["lead"], 0.05)


class SynthFallbackTest(unittest.TestCase):
    def test_dense_and_sparse_mixes_stay_in_range(self):
        base = make_project()
        variants = {
            "lead_only": [base["tracks"][0]],
            "harmony_only": [base["tracks"][1]],
            "drums_only": [base["tracks"][3]],
            "no_tracks": [],
            "no_lead": base["tracks"][1:],
        }
        for name, tracks in variants.items():
            project = dict(base)
            project["tracks"] = tracks
            result = synthesize_mix(project)
            self.assertAlmostEqual(result["duration"], 12.0, delta=1e-6, msg=name)
            self.assertGreaterEqual(result["peak"], 0.85, msg=name)
            self.assertLessEqual(result["peak"], 0.95, msg=name)
            self.assertGreaterEqual(result["rms"], 0.055, msg=name)
            self.assertLessEqual(result["rms"], 0.181, msg=name)
            self.assertTrue(np.all(np.isfinite(result["audio"])), msg=name)

    def test_empty_notes_do_not_crash_or_silence(self):
        project = make_project()
        for track in project["tracks"]:
            track["notes"] = []
        result = synthesize_mix(project)
        self.assertFalse(bool(np.all(result["audio"] == 0)))
        self.assertGreater(result["rms"], 0.04)

    def test_bad_data_is_tolerated(self):
        project = make_project()
        project["tracks"][0]["notes"].extend([
            {"start": "oops", "dur": 1},
            {"start": 0.0, "dur": 0.0, "pitch": 60},
            {"start": 1.0, "dur": 1.0, "pitch": 999},
            {"start": 2.0, "dur": 1.0, "pitch": "not-a-note"},
            {"start": -3.0, "dur": 1.0, "pitch": 62},
            "not a dict",
        ])
        project["tracks"].append({"id": "muted", "role": "harmony", "instrument_id": "harp", "kind": "melodic",
                                  "gain": 0.0, "pan": 0.0, "notes": [{"start": 0.0, "dur": 1.0, "pitch": 62, "vel": 80}]})
        project["tracks"].append("not a track")
        result = synthesize_mix(project)
        self.assertTrue(np.all(np.isfinite(result["audio"])))
        self.assertAlmostEqual(result["duration"], 12.0, delta=1e-6)
        self.assertGreater(result["peak"], 0.8)

    def test_missing_total_beats_derives_from_form(self):
        project = tiny_project([melodic_track("piano", [{"start": 0.0, "dur": 2.0, "pitch": 60, "vel": 90, "section": "A"}])],
                               bpm=120, total_beats=8.0)
        project.pop("total_beats")
        project.pop("duration_seconds")
        result = synthesize_mix(project)
        self.assertAlmostEqual(result["duration"], 4.0, delta=0.02)


if __name__ == "__main__":
    unittest.main()
