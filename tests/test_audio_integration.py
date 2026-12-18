"""真实 engine 工程集成测试（engine 未就绪时自动跳过）。

覆盖：8 风格渲染、时长/峰值/RMS/有限性、风格差异、主旋律靠前、段落能量曲线、
60 秒整曲渲染耗时、完整制作包导出与标题修改后的增量刷新。
"""
from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

from test_audio_common import ENGINE_READY, STYLE_NAMES, compose_song, workspace
from music_agent.audio import package as package_mod
from music_agent.audio import synth as synth_mod
from music_agent.audio.synth import SAMPLE_RATE, analyze_wav, synthesize_mix

STYLES = ["celtic", "medieval", "baroque", "egyptian", "opera", "rock", "pop", "fusion"]


def _audio_hash(audio) -> str:
    return hashlib.sha1(np.ascontiguousarray(audio).tobytes()).hexdigest()


def _seg_rms(audio, a: float, b: float) -> float:
    seg = audio[:, max(0, int(a * SAMPLE_RATE)):min(audio.shape[1], int(b * SAMPLE_RATE))].astype(np.float64)
    if seg.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(seg * seg)))


def _centroid(audio) -> float:
    mono = audio.mean(axis=0).astype(np.float64)
    mono = mono[: min(mono.size, SAMPLE_RATE * 10)]
    spec = np.abs(np.fft.rfft(mono * np.hanning(mono.size)))
    freqs = np.fft.rfftfreq(mono.size, 1.0 / SAMPLE_RATE)
    return float((spec * freqs).sum() / (spec.sum() + 1e-12))


@unittest.skipUnless(ENGINE_READY, "music engine 尚未就绪，跳过真实工程集成测试")
class RealEngineAudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._cache = {}

    def _compose(self, style_id: str, duration: int = 24, seed: int = 20261218) -> dict:
        key = (style_id, duration, seed)
        if key not in self._cache:
            project = compose_song({"style_id": style_id, "duration_seconds": duration, "complexity": "standard",
                                    "draft": False, "seed": seed})
            self.assertIsInstance(project, dict, style_id)
            self.assertIn("tracks", project)
            self.assertIn("form", project)
            self._cache[key] = project
        return copy.deepcopy(self._cache[key])

    def test_eight_styles_render_distinct_and_balanced(self):
        hashes = {}
        centroids = {}
        render_times = {}
        for sid in STYLES:
            with self.subTest(style=sid):
                project = self._compose(sid, 24)
                expected = project["total_beats"] * 60.0 / project["bpm"]
                self.assertAlmostEqual(project["duration_seconds"], expected, delta=0.2)
                t0 = time.perf_counter()
                result = synthesize_mix(project, collect_stats=True)
                elapsed = time.perf_counter() - t0
                render_times[sid] = elapsed
                audio = result["audio"]
                self.assertEqual(audio.shape[0], 2)
                self.assertAlmostEqual(audio.shape[1] / SAMPLE_RATE, expected, delta=0.02)
                self.assertTrue(np.all(np.isfinite(audio)), sid)
                self.assertGreaterEqual(result["peak"], 0.86, sid)
                self.assertLessEqual(result["peak"], 0.95, sid)
                self.assertGreaterEqual(result["rms"], 0.06, f"{sid} RMS 过低")
                self.assertLessEqual(result["rms"], 0.181, f"{sid} RMS 过高")
                self.assertLess(elapsed, 10.0, f"{sid} 24 秒渲染耗时 {elapsed:.2f}s")
                # 主旋律靠前：lead 的 RMS 至少是任意单条伴奏的 1.2 倍
                leads = [s["rms"] for s in result["stats"] if s["role"] == "lead" and s["rms"] > 1e-9]
                others = [s["rms"] for s in result["stats"] if s["role"] != "lead" and s["rms"] > 1e-9]
                self.assertTrue(leads, f"{sid} 缺少 lead 轨")
                self.assertTrue(others, f"{sid} 缺少伴奏轨")
                self.assertGreater(max(leads), max(others) * 1.2,
                                   f"{sid} lead={max(leads):.3f} 被伴奏 {max(others):.3f} 盖过")
                # 能量曲线：前奏/尾奏明显低于 A″ 段（最饱满）
                bpm = project["bpm"]
                sec_rms = {}
                for sec in project["form"]:
                    a = sec["start_beat"] * 60.0 / bpm
                    b = (sec["start_beat"] + sec["duration_beats"]) * 60.0 / bpm
                    sec_rms[sec["id"]] = _seg_rms(audio, a, b)
                self.assertIn("A3", sec_rms)
                self.assertLess(sec_rms.get("intro", 0.0), sec_rms["A3"] * 0.9, f"{sid} 前奏不够轻")
                self.assertLess(sec_rms.get("outro", 0.0), sec_rms["A3"] * 0.9, f"{sid} 尾奏没收住")
                self.assertGreater(sec_rms.get("B", 0.0), sec_rms.get("A", 0.0) * 0.85, f"{sid} B 段不够突出")
                hashes[sid] = _audio_hash(audio)
                centroids[sid] = _centroid(audio)
        self.assertEqual(len(set(hashes.values())), 8, "8 个风格的音频应各不相同")
        # 音色/配器不同 → 频谱重心（亮度）至少能分成 4 档
        self.assertGreaterEqual(len({round(c / 100.0) for c in centroids.values()}), 4,
                                f"各风格亮度过于接近：{centroids}")
        # 24 秒全 8 风格总渲染时间应远小于 10 秒/首
        self.assertLess(sum(render_times.values()), 40.0, f"8 风格渲染总耗时 {sum(render_times.values()):.1f}s")

    def test_full_pipeline_60s_and_refresh(self):
        project = self._compose("celtic", 60)
        expected = project["total_beats"] * 60.0 / project["bpm"]
        with workspace() as tmp:
            out = Path(tmp)
            # 1) 60 秒整曲渲染 < 10 秒
            t0 = time.perf_counter()
            synth_mod.render_preview(project, out)
            render_time = time.perf_counter() - t0
            self.assertLess(render_time, 10.0, f"60 秒渲染耗时 {render_time:.2f}s（应 < 10s）")
            info = analyze_wav(out / "preview.wav")
            self.assertEqual(info["sample_rate"], 44100)
            self.assertEqual(info["channels"], 2)
            self.assertEqual(info["sample_width_bits"], 16)
            self.assertAlmostEqual(info["duration"], expected, delta=0.05)
            self.assertGreaterEqual(info["peak"], 0.86)
            self.assertLessEqual(info["peak"], 0.95)
            self.assertGreaterEqual(info["rms"], 0.06)
            self.assertLessEqual(info["rms"], 0.181)
            self.assertFalse(info["silent"])
            self.assertTrue(info["finite"])
            # 2) 制作包导出（预览已是最新 → 不重复渲染）
            t0 = time.perf_counter()
            result = package_mod.export_package(project, out)
            package_time = time.perf_counter() - t0
            self.assertLess(package_time, 15.0, f"导出耗时 {package_time:.2f}s")
            paths = [f["path"] for f in result["files"]]
            tracks = [t for t in project["tracks"] if isinstance(t, dict)]
            self.assertIn("preview.wav", paths)
            self.assertIn("cover.png", paths)
            self.assertIn("guide.md", paths)
            self.assertIn("score.md", paths)
            self.assertIn("README.md", paths)
            self.assertEqual(len([p for p in paths if p.startswith("tracks/")]), len(tracks))
            for p in paths:
                self.assertTrue((out / p).is_file(), f"缺少 {p}")
                self.assertGreater((out / p).stat().st_size, 0, p)
            with zipfile.ZipFile(out / "package.zip") as zf:
                self.assertIsNone(zf.testzip())
                self.assertEqual(sorted(zf.namelist()), sorted(paths))
            with Image.open(out / "cover.png") as img:
                self.assertEqual(img.size, (1024, 1024))
            score_text = (out / "score.md").read_text(encoding="utf-8")
            guide_text = (out / "guide.md").read_text(encoding="utf-8")
            self.assertIn(project["title"], score_text)
            self.assertIn(project["title"], guide_text)
            self.assertTrue(project["style"]["name"] in guide_text)
            self.assertIn("Suno", guide_text)
            self.assertIn("BandLab", guide_text)
            # 3) 只改标题：封面/文本刷新，音频不重渲染（preview 字节不变）
            preview_before = hashlib.sha1((out / "preview.wav").read_bytes()).hexdigest()
            cover_before = hashlib.sha1((out / "cover.png").read_bytes()).hexdigest()
            changed = copy.deepcopy(project)
            new_title = project["title"] + "·新"
            changed["title"] = new_title
            changed["title_options"] = [new_title] + [t for t in project.get("title_options", []) if t != new_title]
            package_mod.export_package(changed, out)
            preview_after = hashlib.sha1((out / "preview.wav").read_bytes()).hexdigest()
            cover_after = hashlib.sha1((out / "cover.png").read_bytes()).hexdigest()
            self.assertEqual(preview_before, preview_after, "仅改标题不应重渲染音频")
            self.assertNotEqual(cover_before, cover_after, "改标题后封面应重画")
            self.assertIn(new_title, (out / "README.md").read_text(encoding="utf-8"))
            self.assertIn(new_title, (out / "score.md").read_text(encoding="utf-8"))
            self.assertIn(new_title, (out / "guide.md").read_text(encoding="utf-8"))
            saved = json.loads((out / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["title"], new_title)
            with zipfile.ZipFile(out / "package.zip") as zf:
                self.assertIn(new_title, zf.read("README.md").decode("utf-8"))
            # 4) 再改音符：音频指纹变化 → 重新渲染，时长/内容更新
            changed2 = copy.deepcopy(changed)
            changed2["bpm"] = max(50, changed["bpm"] - 8)
            changed2["duration_seconds"] = changed2["total_beats"] * 60.0 / changed2["bpm"]
            package_mod.export_package(changed2, out)
            info2 = analyze_wav(out / "preview.wav")
            self.assertAlmostEqual(info2["duration"], changed2["total_beats"] * 60.0 / changed2["bpm"], delta=0.05)
            self.assertAlmostEqual(analyze_wav(out / "preview.wav")["duration"], info2["duration"], delta=0.01)
            # 保存到属性里供汇报（不算断言）
            self.__class__._timings = {"render_60s": render_time, "package": package_time,
                                       "preview_first_hash": preview_before[:10]}

    def test_all_eight_styles_score_and_guide_smoke(self):
        """8 个真实工程各生成一次简谱 + 指南（封面在 test_audio_cover 里用 8 风格调色板测过）。"""
        from music_agent.audio import guide as guide_mod
        from music_agent.audio import score as score_mod
        with workspace() as tmp:
            for sid in STYLES:
                with self.subTest(style=sid):
                    project = self._compose(sid, 15)
                    out = Path(tmp) / sid
                    out.mkdir()
                    t0 = time.perf_counter()
                    score_mod.write_score(project, out)
                    guide_mod.write_guide(project, out)
                    self.assertLess(time.perf_counter() - t0, 2.0)
                    score_text = (out / "score.md").read_text(encoding="utf-8")
                    guide_text = (out / "guide.md").read_text(encoding="utf-8")
                    self.assertIn(project["title"], score_text)
                    self.assertIn("1=", score_text)
                    self.assertIn(project["title"], guide_text)
                    self.assertIn(project["style"]["name"], guide_text)
                    self.assertGreater(len(guide_text), 7000)
                    # 曲式名、调式、BPM 与工程一致
                    self.assertIn(str(project["bpm"]), score_text)
                    self.assertIn(project["meter"], score_text)
                    self.assertIn(project["key"], score_text)


if __name__ == "__main__":
    unittest.main()
