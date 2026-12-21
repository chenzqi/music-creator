"""真实 engine 工程集成测试（v1.2；engine 未就绪时自动跳过）。

覆盖：
- 代表 8 风格（旧 4 + 新 4）音频渲染差异、时长/峰值/RMS/有限性、风格差异、主旋律靠前、能量曲线
- 60 秒 celtic 全流程（渲染/封面/文档/打包/标题与 BPM 修改后的增量刷新）+ 耗时
- 分轨 stems：celtic 60s + 5 轨新风格；相加≈master；耗时 ≤ 2× render
- 3/4 拍真实工程：渲染 + stems + 简谱（每小节 3 拍）+ 指南（3/4 怎么数）+ MIDI 拍号 + 封面
- 新调式/新风格：lofi(D dorian) / arabic(D phrygian_dominant) / ambient_electronic(C lydian) / epic(D minor)
- 全部可用风格（24）：score/guide/MIDI 冒烟
- emotion_arc：能量曲线与音频随 arc 变化
"""
from __future__ import annotations

import copy
import hashlib
import json
import struct
import time
import unittest
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

from test_audio_common import (
    ENGINE_READY, STYLE_NAMES, V12_STYLE_ORDER, compose_song, workspace,
)
from test_audio_midi import parse_smf
from test_audio_stems import read_wav
from music_agent.audio import package as package_mod
from music_agent.audio import synth as synth_mod
from music_agent.audio import cover as cover_mod
from music_agent.audio import guide as guide_mod
from music_agent.audio import midi as midi_mod
from music_agent.audio import score as score_mod
from music_agent.audio.synth import SAMPLE_RATE, analyze_wav, synthesize_mix
from music_agent.audio.score import lead_bar_data, scale_info, token_text

_OLD_REP = ["celtic", "baroque", "rock", "pop"]
_NEW_REP = ["guofeng", "lofi", "epic", "synthwave"]
_FALLBACK = ["medieval", "egyptian", "opera", "fusion", "japanese", "arabic", "healing_piano", "rnb"]


def _available_style_ids() -> list:
    try:
        from music_agent.knowledge import get_styles

        return [str(s["id"]) for s in get_styles() if isinstance(s, dict)]
    except Exception:  # noqa: BLE001
        return list(STYLE_NAMES)


def _representative_styles() -> list:
    """8 个代表风格（含新风格）；数据只有旧 8 个时自动回退为旧 8。"""
    avail = _available_style_ids()
    reps = [s for s in _OLD_REP + _NEW_REP if s in avail]
    for s in _FALLBACK:
        if len(reps) >= 8:
            break
        if s in avail and s not in reps:
            reps.append(s)
    return reps[:8]


REP_STYLES = _representative_styles()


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


def _sum_stems(out: Path, paths: list) -> dict:
    """读取 preview.wav 与 stems，返回 {rms_m, rms_s, peak_m, peak_s, corr, ratio}。"""
    master, fr, nch, bits = read_wav(out / "preview.wav")
    assert (fr, nch, bits) == (SAMPLE_RATE, 2, 16), (fr, nch, bits)
    total = np.zeros_like(master)
    for rel in paths:
        data, sfr, snch, sbits = read_wav(out / rel)
        assert (sfr, snch, sbits) == (SAMPLE_RATE, 2, 16), (rel, sfr, snch, sbits)
        total += data
    n = min(len(total), len(master))
    total, master = total[:n], master[:n]
    rms_m = float(np.sqrt(np.mean(master ** 2)))
    rms_s = float(np.sqrt(np.mean(total ** 2)))
    return {
        "rms_m": rms_m, "rms_s": rms_s, "ratio": rms_s / max(rms_m, 1e-12),
        "peak_m": float(np.max(np.abs(master))), "peak_s": float(np.max(np.abs(total))),
        "corr": float(np.corrcoef(total.mean(axis=1), master.mean(axis=1))[0, 1]),
    }


@unittest.skipUnless(ENGINE_READY, "music engine 尚未就绪，跳过真实工程集成测试")
class RealEngineAudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._cache = {}

    def _compose(self, style_id: str, duration: int = 24, seed: int = 20261218, **kwargs) -> dict:
        key = (style_id, duration, seed, tuple(sorted(kwargs.items())))
        if key not in self._cache:
            request = {"style_id": style_id, "duration_seconds": duration, "complexity": "standard",
                       "draft": False, "seed": seed}
            request.update(kwargs)
            project = compose_song(request)
            self.assertIsInstance(project, dict, style_id)
            self.assertIn("tracks", project)
            self.assertIn("form", project)
            self._cache[key] = project
        return copy.deepcopy(self._cache[key])

    # ------------------------------------------------------------------ 8 风格代表
    def test_eight_styles_render_distinct_and_balanced(self):
        self.assertEqual(len(REP_STYLES), 8, f"代表风格不足 8 个：{REP_STYLES}")
        hashes = {}
        centroids = {}
        render_times = {}
        for sid in REP_STYLES:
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
        self.assertEqual(len(set(hashes.values())), 8, "8 个代表风格的音频应各不相同")
        # 音色/配器不同 → 频谱重心（亮度）至少能分成 4 档
        self.assertGreaterEqual(len({round(c / 100.0) for c in centroids.values()}), 4,
                                f"各风格亮度过于接近：{centroids}")
        # 24 秒 × 8 风格总渲染时间应远小于 10 秒/首
        self.assertLess(sum(render_times.values()), 40.0, f"8 风格渲染总耗时 {sum(render_times.values()):.1f}s")
        RealEngineAudioTest._timings = getattr(RealEngineAudioTest, "_timings", {})
        RealEngineAudioTest._timings["render_8x24s"] = round(sum(render_times.values()), 2)

    # ------------------------------------------------------------------ 60s 全流程
    def test_full_pipeline_60s_and_refresh(self):
        project = self._compose("celtic", 60)
        expected = project["total_beats"] * 60.0 / project["bpm"]
        with workspace() as tmp:
            out = Path(tmp)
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
            t0 = time.perf_counter()
            result = package_mod.export_package(project, out)
            package_time = time.perf_counter() - t0
            self.assertLess(package_time, 15.0, f"导出耗时 {package_time:.2f}s")
            paths = [f["path"] for f in result["files"]]
            tracks = [t for t in project["tracks"] if isinstance(t, dict)]
            for must in ("preview.wav", "cover.png", "guide.md", "score.md", "README.md", "project.json"):
                self.assertIn(must, paths)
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
            self.assertIn(project["style"]["name"], guide_text)
            self.assertIn("Suno", guide_text)
            self.assertIn("BandLab", guide_text)
            # 只改标题：封面/文本刷新，音频不重渲染（preview 字节不变）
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
            # 再改 BPM：音频指纹变化 → 重新渲染，时长更新
            changed2 = copy.deepcopy(changed)
            changed2["bpm"] = max(50, changed["bpm"] - 8)
            changed2["duration_seconds"] = changed2["total_beats"] * 60.0 / changed2["bpm"]
            package_mod.export_package(changed2, out)
            info2 = analyze_wav(out / "preview.wav")
            self.assertAlmostEqual(info2["duration"], changed2["total_beats"] * 60.0 / changed2["bpm"], delta=0.05)
            RealEngineAudioTest._timings = getattr(RealEngineAudioTest, "_timings", {})
            RealEngineAudioTest._timings.update({"render_60s": round(render_time, 2), "package_60s": round(package_time, 2)})

    # ------------------------------------------------------------------ stems
    def test_real_engine_stems_match_master(self):
        # (1) celtic 60s（3 轨）
        project = self._compose("celtic", 60)
        expected = project["total_beats"] * 60.0 / project["bpm"]
        with workspace() as out:
            t0 = time.perf_counter()
            paths = synth_mod.render_stems(project, out)
            stems_time = time.perf_counter() - t0
            t0 = time.perf_counter()
            synth_mod.render_preview(project, out)
            render_time = time.perf_counter() - t0
            self.assertEqual(paths, [f"stems/{t['id']}.wav" for t in project["tracks"]])
            for rel in paths:
                p = out / rel
                self.assertTrue(p.is_file(), rel)
                info = analyze_wav(p)
                self.assertEqual((info["sample_rate"], info["channels"], info["sample_width_bits"]), (44100, 2, 16), rel)
                self.assertAlmostEqual(info["duration"], expected, delta=0.05, msg=rel)
                self.assertFalse(info["silent"], f"{rel} 静音")
                self.assertLess(info["peak"], 0.999, f"{rel} 削波")
                self.assertTrue(info["finite"], rel)
                self.assertGreater(info["rms"], 0.003, rel)
            cmp = _sum_stems(out, paths)
            self.assertGreater(cmp["corr"], 0.99, f"stems 相加与 master 相关性 {cmp['corr']:.4f}")
            self.assertGreaterEqual(cmp["ratio"], 0.90, f"stems 相加 RMS 比 {cmp['ratio']:.3f}")
            self.assertLessEqual(cmp["ratio"], 1.10, f"stems 相加 RMS 比 {cmp['ratio']:.3f}")
            self.assertLessEqual(cmp["peak_s"], 0.999, "stems 相加后不应削波")
            self.assertGreaterEqual(cmp["peak_m"], 0.86)
            # 性能：stems 尽量 ≤ 2× render
            self.assertLessEqual(stems_time, 2.0 * render_time + 1.0,
                                 f"stems {stems_time:.2f}s vs render {render_time:.2f}s（应 ≤ 2×）")
            timings = {"stems_60s_celtic": round(stems_time, 2), "render_60s_celtic": round(render_time, 2),
                       "stems_ratio": round(cmp["ratio"], 3), "stems_corr": round(cmp["corr"], 4)}
        # (2) 5 轨新风格（如 guofeng / epic / pop_ballad / rnb / lofi）
        avail = set(_available_style_ids())
        five = None
        for sid in ("guofeng", "epic", "pop_ballad", "rnb", "lofi"):
            if sid in avail:
                p5 = self._compose(sid, 20)
                if len(p5["tracks"]) >= 5:
                    five = (sid, p5)
                    break
        if five is None:
            self.skipTest("没有可用的 5 轨风格")
        sid5, p5 = five
        expected5 = p5["total_beats"] * 60.0 / p5["bpm"]
        with workspace() as out:
            t0 = time.perf_counter()
            paths5 = synth_mod.render_stems(p5, out)
            stems_time5 = time.perf_counter() - t0
            t0 = time.perf_counter()
            synth_mod.render_preview(p5, out)
            render_time5 = time.perf_counter() - t0
            self.assertEqual(len(paths5), len(p5["tracks"]))
            self.assertGreaterEqual(len(paths5), 5)
            for rel in paths5:
                info = analyze_wav(out / rel)
                self.assertAlmostEqual(info["duration"], expected5, delta=0.05, msg=f"{sid5} {rel}")
                self.assertFalse(info["silent"], f"{sid5} {rel} 静音")
                self.assertLess(info["peak"], 0.999, f"{sid5} {rel}")
            cmp5 = _sum_stems(out, paths5)
            self.assertGreater(cmp5["corr"], 0.99, f"{sid5} corr={cmp5['corr']:.4f}")
            self.assertGreaterEqual(cmp5["ratio"], 0.90, sid5)
            self.assertLessEqual(cmp5["ratio"], 1.10, sid5)
            self.assertLessEqual(cmp5["peak_s"], 0.999, sid5)
            self.assertLessEqual(stems_time5, 2.0 * render_time5 + 1.0,
                                 f"{sid5} stems {stems_time5:.2f}s vs render {render_time5:.2f}s")
            timings.update({"stems_5track_style": sid5, "stems_5track": round(stems_time5, 2),
                            "render_5track": round(render_time5, 2), "stems_5track_ratio": round(cmp5["ratio"], 3)})
        RealEngineAudioTest._timings = getattr(RealEngineAudioTest, "_timings", {})
        RealEngineAudioTest._timings.update(timings)

    # ------------------------------------------------------------------ 3/4
    def test_real_engine_three_four(self):
        avail = set(_available_style_ids())
        sid = next((s for s in ("baroque", "pop_ballad", "healing_piano") if s in avail), None)
        if sid is None:
            self.skipTest("没有支持 3/4 的风格")
        try:
            project = self._compose(sid, 24, meter="3/4")
        except (ValueError, TypeError) as exc:
            self.skipTest(f"engine 尚未支持 3/4：{exc}")
        if project.get("meter") != "3/4":
            self.skipTest(f"engine 未采用 3/4（得到 {project.get('meter')}）")
        self.assertEqual(project["meter"], "3/4")
        bpb = 3.0
        for sec in project["form"]:
            self.assertAlmostEqual(sec["duration_beats"], sec["bars"] * bpb, places=6, msg=sec["id"])
        expected = project["total_beats"] * 60.0 / project["bpm"]
        lead = next(t for t in project["tracks"] if str(t.get("role")) == "lead")
        with workspace() as out:
            synth_mod.render_preview(project, out)
            info = analyze_wav(out / "preview.wav")
            self.assertAlmostEqual(info["duration"], expected, delta=0.05)
            self.assertGreaterEqual(info["peak"], 0.86)
            self.assertLessEqual(info["peak"], 0.95)
            self.assertGreaterEqual(info["rms"], 0.06)
            self.assertLessEqual(info["rms"], 0.181)
            # 简谱：3/4 拍号说明 + 每小节 3 拍 + 主旋律按 3 拍切分
            score_mod.write_score(project, out)
            guide_mod.write_guide(project, out)
            score_text = (out / "score.md").read_text(encoding="utf-8")
            guide_text = (out / "guide.md").read_text(encoding="utf-8")
            for needle in ("3/4", "每小节 3 拍", "3/4 数", "圆舞曲", project["title"]):
                self.assertIn(needle, score_text, f"score.md 缺少 {needle}")
            key_display = project.get("key_display") or ""
            if key_display:
                self.assertIn(key_display, score_text)
                self.assertIn(key_display, guide_text)
            for needle in ("3/4 怎么数", "强—弱—弱", "每小节 3 拍", project["style"]["name"], project["title"]):
                self.assertIn(needle, guide_text, f"guide.md 缺少 {needle}")
            data = lead_bar_data(project)
            self.assertEqual(data["bpb"], 3.0)
            info_scale = scale_info(project)
            n_note_tokens = 0
            for sec in data["sections"]:
                for bar in sec["bars"]:
                    self.assertAlmostEqual(sum(t["beats"] for t in bar["tokens"]), 3.0, places=5,
                                           msg=f"第 {bar['bar'] + 1} 小节不是 3 拍")
                    cell = " ".join(token_text(t, info_scale["scale_pcs"], info_scale["tonic_pc"]) for t in bar["tokens"])
                    self.assertIn(cell, score_text)
                    n_note_tokens += len([t for t in bar["tokens"] if t["kind"] == "note"])
            self.assertEqual(n_note_tokens, len(lead["notes"]))
            # MIDI：3/4 拍号 meta (3, 2, 24, 8) + 段落 marker
            midi_paths = midi_mod.write_midis(project, out)
            lead_idx = project["tracks"].index(lead)
            parsed = parse_smf((out / midi_paths[lead_idx]).read_bytes())
            metas = [e for e in parsed["events"] if e["type"] == "meta"]
            self.assertEqual(tuple(next(e for e in metas if e["kind"] == 0x58)["data"]), (3, 2, 24, 8))
            markers = [e for e in metas if e["kind"] == 0x06]
            self.assertEqual(len(markers), len(project["form"]))
            # stems 相加 ≈ master
            paths = synth_mod.render_stems(project, out)
            self.assertEqual(len(paths), len(project["tracks"]))
            cmp = _sum_stems(out, paths)
            self.assertGreater(cmp["corr"], 0.99)
            self.assertGreaterEqual(cmp["ratio"], 0.90)
            self.assertLessEqual(cmp["ratio"], 1.10)
            self.assertLessEqual(cmp["peak_s"], 0.999)
            # 封面：主题按 style.cover_theme（回退 style.id）
            cover_mod.generate_cover(project, out)
            with Image.open(out / "cover.png") as img:
                self.assertEqual(img.size, (1024, 1024))
            expected_theme = str(project["style"].get("cover_theme") or project["style"]["id"])
            self.assertEqual(cover_mod._theme_id(project), expected_theme)

    # ------------------------------------------------------------------ 新调式/新风格
    def test_real_engine_new_modes_and_styles(self):
        avail = set(_available_style_ids())
        cases = [
            ("lofi", "dorian", "多利亚", (0, 0)),
            ("arabic", "phrygian_dominant", "弗里吉亚属", (-2, 1)),
            ("ambient_electronic", "lydian", "利底亚", (1, 0)),
            ("epic", None, None, None),
        ]
        checked = 0
        for sid, mode, keyword, keysig in cases:
            if sid not in avail:
                continue
            with self.subTest(style=sid), workspace() as out:
                project = self._compose(sid, 15)
                checked += 1
                key_display = str(project.get("key_display") or "")
                project_mode = project.get("mode")
                if mode is not None and project_mode is not None:
                    self.assertEqual(project_mode, mode, sid)
                if key_display:
                    self.assertIn(key_display, str(project.get("key") or "") + " " + key_display)
                self.assertTrue(project.get("scale_notes"), sid)
                if project.get("tonic"):
                    self.assertTrue(str(project["scale_notes"][0]).upper().startswith(str(project["tonic"]).upper()), sid)
                score_mod.write_score(project, out)
                guide_mod.write_guide(project, out)
                midi_paths = midi_mod.write_midis(project, out)
                score_text = (out / "score.md").read_text(encoding="utf-8")
                guide_text = (out / "guide.md").read_text(encoding="utf-8")
                self.assertIn(project["title"], score_text)
                self.assertIn("1=", score_text)
                self.assertIn(project["style"]["name"], guide_text)
                self.assertIn(project["title"], guide_text)
                self.assertIn("BandLab", guide_text)
                if key_display:
                    self.assertIn(key_display, score_text, sid)
                    self.assertIn(key_display, guide_text, sid)
                if keyword:
                    self.assertIn(keyword, score_text, sid)
                    self.assertIn(keyword, guide_text, sid)
                    self.assertIn("调式提示", score_text, sid)
                    self.assertIn("本曲用的是", guide_text, sid)
                if project_mode is not None and project_mode not in ("major", "minor"):
                    self.assertIn("调式提示", score_text)
                    self.assertIn("本曲用的是", guide_text)
                # MIDI 调号
                lead = next(t for t in project["tracks"] if str(t.get("role")) == "lead")
                parsed = parse_smf((out / midi_paths[project["tracks"].index(lead)]).read_bytes())
                metas = [e for e in parsed["events"] if e["type"] == "meta"]
                ks = next(e for e in metas if e["kind"] == 0x59)["data"]
                sf, mi = struct.unpack(">bB", ks)
                if keysig is not None and project_mode == mode:
                    self.assertEqual((sf, mi), keysig, sid)
                if project.get("meter"):
                    num, den = (int(x) for x in project["meter"].split("/"))
                    self.assertEqual(tuple(next(e for e in metas if e["kind"] == 0x58)["data"])[:2], (num, {2: 1, 4: 2, 8: 3, 16: 4}[den]), sid)
                # 封面：主题 = cover_theme（新风格同样 1024×1024）
                cover_mod.generate_cover(project, out)
                with Image.open(out / "cover.png") as img:
                    self.assertEqual(img.size, (1024, 1024), sid)
                expected_theme = str(project["style"].get("cover_theme") or project["style"].get("family") or project["style"]["id"])
                self.assertEqual(cover_mod._theme_id(project), expected_theme, sid)
        if checked == 0:
            self.skipTest("没有可用的新风格（数据只有旧 8 个）")

    # ------------------------------------------------------------------ 24 风格文档/MIDI 冒烟
    def test_all_available_styles_score_guide_midi_smoke(self):
        avail = set(_available_style_ids())
        ids = [s for s in V12_STYLE_ORDER if s in avail] or _available_style_ids()
        self.assertGreaterEqual(len(ids), 8)
        with workspace() as tmp:
            for sid in ids:
                with self.subTest(style=sid):
                    project = self._compose(sid, 15)
                    out = Path(tmp) / sid
                    out.mkdir()
                    t0 = time.perf_counter()
                    score_mod.write_score(project, out)
                    guide_mod.write_guide(project, out)
                    self.assertLess(time.perf_counter() - t0, 2.0, sid)
                    score_text = (out / "score.md").read_text(encoding="utf-8")
                    guide_text = (out / "guide.md").read_text(encoding="utf-8")
                    self.assertIn(project["title"], score_text, sid)
                    self.assertIn("1=", score_text, sid)
                    self.assertIn(project["title"], guide_text, sid)
                    self.assertIn(project["style"]["name"], guide_text, sid)
                    self.assertIn("BandLab", guide_text, sid)
                    self.assertGreater(len(guide_text), 7000, sid)
                    self.assertIn(str(project["bpm"]), score_text, sid)
                    self.assertIn(project["meter"], score_text, sid)
                    self.assertIn(project["key"], score_text, sid)
                    if project.get("key_display"):
                        self.assertIn(project["key_display"], score_text, sid)
                        self.assertIn(project["key_display"], guide_text, sid)
                    if project.get("style", {}).get("category"):
                        self.assertIn(project["style"]["category"], guide_text, sid)
                    paths = midi_mod.write_midis(project, out)
                    self.assertEqual(len(paths), len(project["tracks"]), sid)
                    for rel in paths:
                        parsed = parse_smf((out / rel).read_bytes())
                        self.assertEqual(parsed["format"], 0, sid)
                        self.assertTrue(parsed["ended"], sid)
                    # 曲式行数与 form 一致；每段都有小节范围
                    for sec in project["form"]:
                        self.assertIn(str(sec["name"]), score_text, f"{sid} 缺少段落名 {sec['name']}")

    # ------------------------------------------------------------------ emotion_arc
    def test_emotion_arc_changes_energy_and_audio(self):
        avail = _available_style_ids()
        sid = "rock" if "rock" in avail else (avail[0] if avail else None)
        if sid is None:
            self.skipTest("没有可用风格")
        try:
            steady = self._compose(sid, 20, emotion_arc="steady")
            calm = self._compose(sid, 20, emotion_arc="calm_to_burst")
        except (ValueError, TypeError) as exc:
            self.skipTest(f"engine 尚未支持 emotion_arc：{exc}")
        e_s = [round(float(f["energy"]), 4) for f in steady["form"]]
        e_c = [round(float(f["energy"]), 4) for f in calm["form"]]
        self.assertNotEqual(e_s, e_c, "不同情绪走向的能量曲线应不同")
        by_id_s = {f["id"]: float(f["energy"]) for f in steady["form"]}
        by_id_c = {f["id"]: float(f["energy"]) for f in calm["form"]}
        self.assertLess(by_id_c["intro"], by_id_s["intro"], "calm_to_burst 前奏应更低")
        self.assertGreater(by_id_c["B"], by_id_s["B"], "calm_to_burst 的 B 段应更高")
        self.assertGreater(by_id_c["A3"], by_id_s["A3"] * 0.999, "calm_to_burst 的 A3 应更高或持平")
        a_s = synthesize_mix(steady)["audio"]
        a_c = synthesize_mix(calm)["audio"]
        self.assertNotEqual(_audio_hash(a_s), _audio_hash(a_c), "不同情绪走向的音频应不同")
        # 音频能量跟随：前奏/尾奏更低（段落能量已进入渲染）
        def sec_rms(audio, project, sid_):
            sec = next(f for f in project["form"] if f["id"] == sid_)
            bpm = project["bpm"]
            return _seg_rms(audio, sec["start_beat"] * 60.0 / bpm, (sec["start_beat"] + sec["duration_beats"]) * 60.0 / bpm)

        self.assertLess(sec_rms(a_c, calm, "intro"), sec_rms(a_s, steady, "intro"))
        self.assertLess(sec_rms(a_c, calm, "outro"), sec_rms(a_s, steady, "outro"))


if __name__ == "__main__":
    unittest.main()
