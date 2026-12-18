"""封面（cover.py）测试：PNG 尺寸 / 提示词 / 8 风格 / 字体与字段回退 / 生成速度。"""
from __future__ import annotations

import hashlib
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image

from test_audio_common import STYLE_NAMES, make_project, with_style, workspace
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
        # 首次调用含字体加载，也应在 2 秒左右；留一点余量
        self.assertLess(elapsed, 4.0)

    def test_cover_generation_fast(self):
        project = make_project()
        with workspace() as tmp:
            cover_mod.generate_cover(project, tmp)  # 预热字体缓存
            project = dict(project)
            project["title"] = "雨夜回响"
            project["title_options"] = ["雨夜回响", "雾谷锡笛", "风从海上来"]
            t0 = time.perf_counter()
            cover_mod.generate_cover(project, tmp)
            elapsed = time.perf_counter() - t0
            self.assertLess(elapsed, 2.0, f"封面生成耗时 {elapsed:.2f}s")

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
