"""分轨 WAV（synth.render_stems，v1.2 §4.2）测试。

验证：文件命名/规格/时长、每轨非静音且不削波、所有 stems 相加 ≈ master、
4/4 / 6/8 / 3/4 / 任意 BPM、打击乐与 timpani、空轨/无轨不崩、确定性、不改 project、
不写 preview.wav、从 music_agent.audio 导出。
"""
from __future__ import annotations

import copy
import hashlib
import unittest
import wave
from pathlib import Path

import numpy as np

from test_audio_common import (
    make_dorian_project, make_project, make_three_four_project, melodic_track, perc_track,
    tiny_project, workspace,
)
from music_agent.audio import render_preview, render_stems
from music_agent.audio.synth import analyze_wav, synthesize_mix

SR = 44100


def read_wav(path):
    """读取 16-bit PCM WAV -> (float64 array (frames, channels), rate, channels, bits)。"""
    with wave.open(str(path), "rb") as w:
        nch, sw, fr, nf = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(nf)
    data = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    return data.reshape(-1, nch), fr, nch, sw * 8


def audio_hash(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


class StemsTest(unittest.TestCase):
    def _sum_and_compare(self, out: Path, paths: list, project: dict):
        master, fr, nch, bits = read_wav(out / "preview.wav")
        self.assertEqual((fr, nch, bits), (SR, 2, 16))
        total = np.zeros_like(master)
        for rel in paths:
            data, sfr, snch, sbits = read_wav(out / rel)
            self.assertEqual((sfr, snch, sbits), (SR, 2, 16), rel)
            total += data
        n = min(len(total), len(master))
        total, master = total[:n], master[:n]
        rms_m = float(np.sqrt(np.mean(master ** 2)))
        rms_s = float(np.sqrt(np.mean(total ** 2)))
        corr = float(np.corrcoef(total.mean(axis=1), master.mean(axis=1))[0, 1])
        return {
            "master": master, "sum": total, "rms_m": rms_m, "rms_s": rms_s,
            "peak_m": float(np.max(np.abs(master))), "peak_s": float(np.max(np.abs(total))),
            "corr": corr, "ratio": rms_s / max(rms_m, 1e-12),
        }

    def test_fixture_stems_files_and_sum_matches_master(self):
        project = make_project()
        snapshot = copy.deepcopy(project)
        expected_duration = project["total_beats"] * 60.0 / project["bpm"]
        with workspace() as out:
            t0 = __import__("time").perf_counter()
            paths = render_stems(project, out)
            stems_time = __import__("time").perf_counter() - t0
            self.assertEqual(paths, [
                "stems/lead_tin_whistle.wav", "stems/harmony_harp.wav",
                "stems/bass_bass.wav", "stems/rhythm_bodhran.wav",
            ])
            # 不写 preview.wav、不改 project、不写 audio 状态文件
            self.assertFalse((out / "preview.wav").exists())
            self.assertFalse((out / ".audio_state.json").exists())
            self.assertEqual(project, snapshot)
            # 每轨：规格、时长、非静音、不削波、有限
            for rel, track in zip(paths, project["tracks"]):
                p = out / rel
                self.assertTrue(p.is_file(), rel)
                self.assertGreater(p.stat().st_size, 44 + 1000, rel)
                info = analyze_wav(p)
                self.assertEqual(info["sample_rate"], SR)
                self.assertEqual(info["channels"], 2)
                self.assertEqual(info["sample_width_bits"], 16)
                self.assertAlmostEqual(info["duration"], expected_duration, delta=0.02, msg=rel)
                self.assertFalse(info["silent"], f"{rel} 是静音")
                self.assertLess(info["peak"], 0.999, f"{rel} 削波")
                self.assertTrue(info["finite"], rel)
                self.assertGreater(info["rms"], 0.005, rel)
            # master + 相加对比
            rms_mix = synthesize_mix(project)
            render_preview(project, out)
            cmp = self._sum_and_compare(out, paths, project)
            self.assertGreater(cmp["corr"], 0.99, f"stems 相加与 master 相关性过低：{cmp['corr']:.4f}")
            self.assertGreaterEqual(cmp["ratio"], 0.90)
            self.assertLessEqual(cmp["ratio"], 1.10)
            self.assertLessEqual(cmp["peak_s"], 0.999, "stems 相加后不应削波")
            self.assertGreaterEqual(cmp["peak_m"], 0.86)
            self.assertAlmostEqual(cmp["rms_m"], rms_mix["rms"], delta=0.002)
            # 相同工程重复渲染 → 字节一致（确定性）
            with workspace() as out2:
                paths2 = render_stems(project, out2)
                self.assertEqual(paths, paths2)
                for rel in paths:
                    self.assertEqual(audio_hash(out / rel), audio_hash(out2 / rel), rel)
        self.assertLess(stems_time, 10.0)

    def test_stems_cover_44_68_34_and_arbitrary_bpm(self):
        # 6/8（fixture 改 6/8：用 tiny 工程）、3/4（合成圆舞曲）、4/4 任意 BPM、以及 1 个 5 轨风格
        six_eight_form = [
            {"id": "intro", "name": "前奏", "bars": 1, "start_bar": 0, "start_beat": 0.0, "duration_beats": 3.0, "energy": 0.4, "description": "x"},
            {"id": "A", "name": "A 段", "bars": 2, "start_bar": 1, "start_beat": 3.0, "duration_beats": 6.0, "energy": 0.7, "description": "x"},
            {"id": "A2", "name": "A′ 段", "bars": 2, "start_bar": 3, "start_beat": 9.0, "duration_beats": 6.0, "energy": 0.78, "description": "x"},
            {"id": "B", "name": "B 段", "bars": 2, "start_bar": 5, "start_beat": 15.0, "duration_beats": 6.0, "energy": 0.88, "description": "x"},
            {"id": "A3", "name": "A″ 段", "bars": 2, "start_bar": 7, "start_beat": 21.0, "duration_beats": 6.0, "energy": 0.92, "description": "x"},
            {"id": "outro", "name": "尾奏", "bars": 1, "start_bar": 9, "start_beat": 27.0, "duration_beats": 3.0, "energy": 0.38, "description": "x"},
        ]
        lead = []
        for bar in range(10):
            for j in range(6):
                lead.append({"start": bar * 3.0 + j * 0.5, "dur": 0.5, "pitch": [76, 78, 79, 81, 79, 78][j],
                             "vel": 92, "section": "A"})
        for note in lead:  # 修正 section
            for sec in six_eight_form:
                if sec["start_beat"] <= note["start"] < sec["start_beat"] + sec["duration_beats"]:
                    note["section"] = sec["id"]
        harp = [{"start": bar * 3.0 + j * 0.5, "dur": 0.5, "pitch": 57 + [0, 4, 7, 12, 7, 4][j], "vel": 66, "section": "A"} for bar in range(10) for j in range(6)]
        for note in harp:
            for sec in six_eight_form:
                if sec["start_beat"] <= note["start"] < sec["start_beat"] + sec["duration_beats"]:
                    note["section"] = sec["id"]
        drums = []
        for bar in range(10):
            drums.append({"start": bar * 3.0, "dur": 0.25, "pitch": 36, "name": "kick", "vel": 98, "section": "A"})
            drums.append({"start": bar * 3.0 + 1.5, "dur": 0.25, "pitch": 38, "name": "snare", "vel": 85, "section": "A"})
            drums.append({"start": bar * 3.0 + 0.5, "dur": 0.25, "pitch": 42, "name": "closed_hat", "vel": 60, "section": "A"})
            drums.append({"start": bar * 3.0 + 2.5, "dur": 0.25, "pitch": 42, "name": "closed_hat", "vel": 58, "section": "A"})
        for note in drums:
            for sec in six_eight_form:
                if sec["start_beat"] <= note["start"] < sec["start_beat"] + sec["duration_beats"]:
                    note["section"] = sec["id"]
        p68 = tiny_project(
            [melodic_track("tin_whistle", lead), melodic_track("harp", harp, role="harmony", gain=0.62, pan=-0.2, channel=1, program=46),
             perc_track("bodhran", drums)],
            bpm=96, total_beats=30.0, meter="6/8", form=six_eight_form, title="六八拍测试",
        )
        p34 = make_three_four_project()
        p44 = make_project()
        p44["bpm"] = 137
        p44["duration_seconds"] = p44["total_beats"] * 60.0 / 137.0
        cases = [("6/8 @96", p68, 30.0 * 60.0 / 96.0, 3), ("3/4 @100", p34, 30.0 * 60.0 / 100.0, 4),
                 ("4/4 @137", p44, 24.0 * 60.0 / 137.0, 4), ("dorian @120", make_dorian_project(), 12.0, 4)]
        for name, project, expected_dur, n_tracks in cases:
            with self.subTest(case=name), workspace() as out:
                paths = render_stems(project, out)
                self.assertEqual(len(paths), n_tracks, name)
                render_preview(project, out)
                for rel in paths:
                    info = analyze_wav(out / rel)
                    self.assertAlmostEqual(info["duration"], expected_dur, delta=0.02, msg=f"{name} {rel}")
                    self.assertFalse(info["silent"], f"{name} {rel}")
                    self.assertLess(info["peak"], 0.999, f"{name} {rel}")
                cmp = self._sum_and_compare(out, paths, project)
                self.assertGreater(cmp["corr"], 0.99, f"{name} corr={cmp['corr']:.4f}")
                self.assertGreaterEqual(cmp["ratio"], 0.90, name)
                self.assertLessEqual(cmp["ratio"], 1.10, name)
                self.assertLessEqual(cmp["peak_s"], 0.999, name)

    def test_timpani_and_percussion_in_five_track_stems(self):
        """5 轨 + 打击乐 + timpani（melodic 定音鼓）都能拿到各自 stem，且相加≈master。"""
        form = [{"id": "A", "name": "A 段", "bars": 2, "start_bar": 0, "start_beat": 0.0,
                 "duration_beats": 8.0, "energy": 0.72, "description": "x"}]
        lead = [{"start": i * 0.5, "dur": 0.5, "pitch": [74, 76, 78, 81][i % 4], "vel": 95, "section": "A"} for i in range(16)]
        strings = [{"start": 0.0, "dur": 4.0, "pitch": p, "vel": 62, "section": "A"} for p in (50, 57, 62)] + \
                  [{"start": 4.0, "dur": 4.0, "pitch": p, "vel": 64, "section": "A"} for p in (52, 59, 64)]
        harp = [{"start": i * 0.5, "dur": 0.5, "pitch": 62 + [0, 4, 7, 12][i % 4], "vel": 66, "section": "A"} for i in range(16)]
        timp = [{"start": 0.0, "dur": 0.5, "pitch": 50, "vel": 100, "section": "A"},
                {"start": 4.0, "dur": 0.5, "pitch": 45, "vel": 96, "section": "A"}]
        drums = [{"start": i * 1.0, "dur": 0.25, "pitch": 36, "name": "kick", "vel": 100, "section": "A"} for i in range(8)] + \
                [{"start": i * 1.0 + 0.5, "dur": 0.25, "pitch": 42, "name": "closed_hat", "vel": 62, "section": "A"} for i in range(8)]
        project = tiny_project(
            [melodic_track("tin_whistle", lead),
             melodic_track("strings", strings, role="harmony", gain=0.55, pan=0.2, channel=1, program=48),
             melodic_track("harp", harp, role="harmony", gain=0.6, pan=-0.25, channel=2, program=46),
             melodic_track("timpani", timp, role="rhythm", gain=0.74, pan=0.25, channel=3, program=47),
             perc_track("drum_kit", drums)],
            bpm=120, total_beats=8.0, form=form, title="五轨定音鼓测试",
        )
        with workspace() as out:
            paths = render_stems(project, out)
            self.assertEqual(len(paths), 5)
            self.assertIn("stems/lead_tin_whistle.wav", paths)
            self.assertEqual(paths[-2], "stems/rhythm_timpani.wav")
            self.assertEqual(paths[-1], "stems/rhythm_drum_kit.wav")
            timp_info = analyze_wav(out / "stems/rhythm_timpani.wav")
            self.assertFalse(timp_info["silent"], "timpani stem 应有声音")
            self.assertGreater(timp_info["rms"], 0.005)
            drum_info = analyze_wav(out / "stems/rhythm_drum_kit.wav")
            self.assertFalse(drum_info["silent"])
            render_preview(project, out)
            cmp = self._sum_and_compare(out, paths, project)
            self.assertGreater(cmp["corr"], 0.99)
            self.assertGreaterEqual(cmp["ratio"], 0.90)
            self.assertLessEqual(cmp["ratio"], 1.10)

    def test_empty_tracks_and_no_tracks(self):
        # 空轨：仍为每条轨写静音 stem（不崩、时长正确），返回路径齐全
        project = make_project()
        for track in project["tracks"]:
            track["notes"] = []
        with workspace() as out:
            paths = render_stems(project, out)
            self.assertEqual(len(paths), 4)
            for rel in paths:
                info = analyze_wav(out / rel)
                self.assertAlmostEqual(info["duration"], 12.0, delta=0.02)
                self.assertTrue(info["silent"], f"{rel} 应为静音")
                self.assertLess(info["peak"], 0.01)
        # 无轨：返回 []，不崩；stems 目录存在
        project2 = make_project()
        project2["tracks"] = []
        with workspace() as out:
            self.assertEqual(render_stems(project2, out), [])
            self.assertTrue((out / "stems").is_dir())
        # 空 dict 也不崩
        with workspace() as out:
            self.assertEqual(render_stems({}, out), [])

    def test_stem_ids_are_sanitized_and_unique(self):
        notes = [{"start": 0.0, "dur": 2.0, "pitch": 60, "vel": 90, "section": "A"}]
        tracks = [
            {"id": "../evil path", "name": "怪 1", "role": "lead", "instrument_id": "piano", "kind": "melodic", "gain": 0.9, "pan": 0.0, "notes": notes},
            {"id": "../evil path", "name": "怪 2", "role": "harmony", "instrument_id": "piano", "kind": "melodic", "gain": 0.6, "pan": 0.2, "notes": notes},
            {"id": "", "name": "无 id", "role": "harmony", "instrument_id": "harp", "kind": "melodic", "gain": 0.5, "pan": -0.2, "notes": notes},
        ]
        project = tiny_project(tracks, bpm=120, total_beats=4.0)
        with workspace() as out:
            paths = render_stems(project, out)
            self.assertEqual(len(paths), 3)
            self.assertTrue(all(p.startswith("stems/") and p.endswith(".wav") for p in paths))
            self.assertEqual(len(set(paths)), 3, "重复/非法 id 应自动去重")
            for rel in paths:
                self.assertNotIn("..", rel)
                self.assertNotIn(" ", rel)
                self.assertTrue((out / rel).is_file())
                # 文件必须落在 stems/ 目录内
                self.assertEqual((out / rel).resolve().parent, (out / "stems").resolve())

    def test_stems_module_export_and_no_preview_side_effect(self):
        # 从包顶层导出
        import music_agent.audio as audio_pkg

        self.assertTrue(callable(getattr(audio_pkg, "render_stems", None)))
        self.assertIn("render_stems", audio_pkg.__all__)
        project = make_project()
        with workspace() as out:
            render_preview(project, out)
            before = audio_hash(out / "preview.wav")
            before_state = (out / ".audio_state.json").read_text(encoding="utf-8")
            render_stems(project, out)
            self.assertEqual(audio_hash(out / "preview.wav"), before, "stems 不应改动 preview.wav")
            self.assertEqual((out / ".audio_state.json").read_text(encoding="utf-8"), before_state,
                             "stems 不应写 .audio_state.json")


if __name__ == "__main__":
    unittest.main()
