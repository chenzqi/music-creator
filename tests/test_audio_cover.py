"""封面（cover.py）测试：PNG 尺寸 / 提示词 / 8 风格 / 字体与字段回退 / 生成速度。"""
from __future__ import annotations

import hashlib
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image

from test_audio_common import (
    STYLE_NAMES, STYLE_THEME_BY_ID, V12_NEW_STYLES, V12_STYLE_ORDER, load_v12_styles, make_project,
    v12_style_project, with_style, workspace,
)
from music_agent.audio import cover as cover_mod


def _file_hash(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


class CoverTest(unittest.TestCase):
    def test_cover_png_size_and_prompt(self):
        project = make_project()
        with workspace() as tmp:
            t0 = time.perf_counter()
            rel = cover_mod.generate_cover(project, tmp)
            elapsed = time.perf_counter() - t0
            self.assertEqual(rel, "cover.png")
            png = Path(tmp) / "cover.png"
            self.assertTrue(png.is_file())
            with Image.open(png) as img:
                self.assertEqual(img.format, "PNG")
                self.assertEqual(img.size, (1024, 1024))
                self.assertEqual(img.mode, "RGB")
            self.assertGreater(png.stat().st_size, 200_000)
            prompt = (Path(tmp) / "cover_prompt.txt").read_text(encoding="utf-8")
            self.assertIn(project["cover"]["prompt"], prompt)
            self.assertIn("雨落凯尔特", prompt)
            self.assertIn("标题", prompt)
            self.assertIn("no text", prompt.lower())
            self.assertIn("Negative", prompt)
            self.assertIn("#1d3b2f", prompt.lower())
        # 首次调用含字体加载；空闲机器约 1.5s，CI/并发环境可能到几秒——这里只做宽松防回归上限。
        self.assertLess(elapsed, 20.0)

    def test_cover_generation_fast(self):
        project = make_project()
        with workspace() as tmp:
            cover_mod.generate_cover(project, tmp)  # 预热字体缓存
            times = []
            cpu_times = []
            for i, title in enumerate(("雨夜回响", "雾谷锡笛")):
                variant = dict(project)
                variant["title"] = title
                variant["title_options"] = [title, "备选一", "备选二"]
                t0 = time.perf_counter()
                c0 = time.process_time()
                cover_mod.generate_cover(variant, tmp)
                times.append(time.perf_counter() - t0)
                cpu_times.append(time.process_time() - c0)
            # 性能监控：空闲机器墙钟约 0.6–1.5s（CPU 时间同量级）；全量并发/CI 慢机器上会明显变慢，
            # 所以这里只做「防性能灾难」的宽松上限，避免并发负载导致偶发红。
            self.assertLess(min(cpu_times), 6.0, f"封面 CPU 耗时（两次）{['%.2fs' % t for t in cpu_times]}；墙钟 {['%.2fs' % t for t in times]}")
            self.assertLess(max(times), 20.0, f"封面墙钟耗时（两次）{['%.2fs' % t for t in times]}；CPU {['%.2fs' % t for t in cpu_times]}")

    def test_all_8_styles_render_distinct_covers(self):
        base = make_project()
        hashes = {}
        with workspace() as tmp:
            for sid in STYLE_NAMES:
                project = with_style(base, sid)
                out = Path(tmp) / sid
                cover_mod.generate_cover(project, out)
                png = out / "cover.png"
                with Image.open(png) as img:
                    self.assertEqual(img.size, (1024, 1024), sid)
                    self.assertEqual(img.mode, "RGB", sid)
                hashes[sid] = _file_hash(png)
                prompt = (out / "cover_prompt.txt").read_text(encoding="utf-8")
                self.assertIn(project["cover"]["prompt"], prompt, sid)
        self.assertEqual(len(set(hashes.values())), 8, "8 个曲风的封面应各不相同")

    def test_title_robustness(self):
        base = make_project()
        titles = [
            "",
            "这是一个非常非常长的专辑标题用来测试自动换行与字号自适应是否可靠不会溢出",
            "Rainy Night in the Valley",
            "🎵 雨夜",
        ]
        with workspace() as tmp:
            for i, title in enumerate(titles):
                project = dict(base)
                project["title"] = title
                project["title_options"] = [title or "无题", "备选一", "备选二"]
                out = Path(tmp) / f"t{i}"
                cover_mod.generate_cover(project, out)
                with Image.open(out / "cover.png") as img:
                    self.assertEqual(img.size, (1024, 1024), repr(title))
                self.assertTrue((out / "cover_prompt.txt").is_file())

    def test_missing_fields_fall_back(self):
        with workspace() as tmp:
            # 极简工程：缺 cover / palette / style / instruments
            project = {"title": "只有标题", "bpm": 90, "meter": "4/4", "key": "C major", "seed": 3}
            cover_mod.generate_cover(project, Path(tmp) / "a")
            with Image.open(Path(tmp) / "a" / "cover.png") as img:
                self.assertEqual(img.size, (1024, 1024))
            prompt = (Path(tmp) / "a" / "cover_prompt.txt").read_text(encoding="utf-8")
            self.assertIn("只有标题", prompt)
            # 空工程
            cover_mod.generate_cover({}, Path(tmp) / "b")
            with Image.open(Path(tmp) / "b" / "cover.png") as img:
                self.assertEqual(img.size, (1024, 1024))
            # 调色板里混入非法值 + 未知曲风
            weird = make_project()
            weird["style"] = {"id": "unknown_style", "name": "未知曲风", "name_en": "Unknown"}
            weird["cover"] = {"palette": ["#zzzzzz", None, "#abc", "#123456"], "prompt": "", "scene": "", "tagline": ""}
            weird["instruments"] = []
            cover_mod.generate_cover(weird, Path(tmp) / "c")
            with Image.open(Path(tmp) / "c" / "cover.png") as img:
                self.assertEqual(img.size, (1024, 1024))
            self.assertTrue((Path(tmp) / "c" / "cover_prompt.txt").is_file())

    def test_v12_theme_resolution_24_styles(self):
        """v1.2：cover_theme 优先 → style.id → family → 24 风格 id 兜底 → pop。"""
        styles = load_v12_styles()
        self.assertEqual(len(V12_STYLE_ORDER), 24)
        for sid in V12_STYLE_ORDER:
            self.assertIn(sid, styles, f"styles 数据缺少 {sid}")
            project = v12_style_project(sid)
            expected = str(styles[sid].get("cover_theme") or STYLE_THEME_BY_ID[sid])
            self.assertEqual(cover_mod._theme_id(project), expected, sid)
            self.assertEqual(cover_mod._theme_id(project), STYLE_THEME_BY_ID[sid], sid)
        # cover_theme 显式给出时优先于 style.id
        p = make_project()
        p["style"] = {"id": "rock", "name": "摇滚", "name_en": "Rock", "cover_theme": "celtic", "family": "rock"}
        self.assertEqual(cover_mod._theme_id(p), "celtic")
        # 旧项目没有 cover_theme：用 style.id（与 v1 行为一致）
        p["style"] = {"id": "baroque", "name": "巴洛克", "name_en": "Baroque"}
        self.assertEqual(cover_mod._theme_id(p), "baroque")
        # 未知子风格但带 family → 用 family 主题
        p["style"] = {"id": "brand_new_substyle", "name": "新风格", "name_en": "New", "family": "egyptian"}
        self.assertEqual(cover_mod._theme_id(p), "egyptian")
        # 只有新风格 id（没有 cover_theme/family）→ 24 风格 id 兜底
        p["style"] = {"id": "lofi", "name": "Lofi 低保真", "name_en": "Lofi"}
        self.assertEqual(cover_mod._theme_id(p), "pop")
        p["style"] = {"id": "guofeng", "name": "古风", "name_en": "Guofeng"}
        self.assertEqual(cover_mod._theme_id(p), "fusion")
        # 完全未知 → 回退 pop
        p["style"] = {"id": "totally_unknown", "name": "未知", "name_en": "Unknown"}
        self.assertEqual(cover_mod._theme_id(p), "pop")
        self.assertEqual(cover_mod._theme_id({}), "pop")
        # 缺 palette 时按主题取默认调色板
        p2 = make_project()
        p2.pop("cover", None)
        p2["style"] = {"id": "lofi", "name": "Lofi 低保真", "name_en": "Lofi"}
        pal = cover_mod._palette(p2)
        self.assertEqual(len(pal), 4)

    def test_v12_new_styles_render_covers(self):
        """新子风格代表（8 个，覆盖 pop/fusion/celtic/egyptian/opera/baroque 主题）都能生成 1024×1024 封面且互不相同。

        其余新风格的封面主题解析在 test_v12_theme_resolution_24_styles 里全部 24 个验证；
        真实引擎的 24 风格封面在集成/手工联调中也会逐一生成。
        """
        new_reps = ["lofi", "synthwave", "ambient_electronic", "guofeng", "japanese", "arabic", "epic", "healing_piano"]
        self.assertTrue(all(s in V12_NEW_STYLES for s in new_reps))
        hashes = {}
        themes = {}
        with workspace() as tmp:
            for sid in new_reps:
                project = v12_style_project(sid)
                out = Path(tmp) / sid
                cover_mod.generate_cover(project, out)
                png = out / "cover.png"
                with Image.open(png) as img:
                    self.assertEqual(img.format, "PNG", sid)
                    self.assertEqual(img.size, (1024, 1024), sid)
                    self.assertEqual(img.mode, "RGB", sid)
                self.assertGreater(png.stat().st_size, 150_000, sid)
                h = _file_hash(png)
                self.assertNotIn(h, hashes, f"{sid} 与 {hashes.get(h)} 封面完全相同")
                hashes[sid] = h
                themes[sid] = cover_mod._theme_id(project)
                prompt = (out / "cover_prompt.txt").read_text(encoding="utf-8")
                self.assertIn(project["cover"]["prompt"], prompt, sid)
                self.assertIn(project["title"], prompt, sid)
                self.assertIn(project["style"]["name"], prompt, sid)
                # 主题覆盖 8 个构图（新风格复用了 pop/fusion/celtic/egyptian/opera/baroque 等）
                self.assertIn(themes[sid], cover_mod._COVER_THEMES, sid)
                # 调色板 hex 写进了提示词
                first_hex = "#%02x%02x%02x" % tuple(int(round(c * 255)) for c in cover_mod._palette(project)[0])
                self.assertIn(first_hex, prompt.lower(), sid)
        self.assertEqual(len(hashes), len(new_reps))
        self.assertGreaterEqual(len(set(themes.values())), 4, f"新风格应覆盖多种主题：{themes}")
        # 旧 8 风格在 test_all_8_styles_render_distinct_covers 中覆盖；主题解析覆盖全部 24 个
        self.assertEqual(len(V12_STYLE_ORDER), 24)

    def test_font_fallback_never_returns_none(self):
        for family in ("serif", "kai", "bold", "display", "sans", "en_serif", "en_sans", "no_such_family"):
            font = cover_mod._font(family, 40)
            self.assertIsNotNone(font, family)
            self.assertTrue(hasattr(font, "getlength"))

    def test_cover_fingerprint_changes_with_title(self):
        base = make_project()
        fp1 = cover_mod.cover_fingerprint(base)
        changed = dict(base)
        changed["title"] = "另一个标题"
        fp2 = cover_mod.cover_fingerprint(changed)
        self.assertNotEqual(fp1, fp2)
        self.assertEqual(fp1, cover_mod.cover_fingerprint(make_project()))


if __name__ == "__main__":
    unittest.main()
