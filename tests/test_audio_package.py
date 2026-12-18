"""制作包导出（package.py）测试：文件齐全、zip 可解压、标签中文、缺失补生成、修改后自动刷新。"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

from test_audio_common import make_project, tiny_project, workspace
from music_agent.audio import package as package_mod
from music_agent.audio.synth import analyze_wav

CJK = re.compile(r"[\u4e00-\u9fff]")
EXPECTED_PATHS = [
    "preview.wav", "guide.md", "score.md", "cover.png", "cover_prompt.txt", "suno_prompt.txt",
    "tracks/01_lead_tin_whistle.mid", "tracks/02_harmony_harp.mid", "tracks/03_bass_bass.mid",
    "tracks/04_rhythm_bodhran.mid", "titles.txt", "project.json", "README.md",
]


def _hash(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


class PackageTest(unittest.TestCase):
    def test_export_package_files_labels_and_zip(self):
        project = make_project()
        with workspace() as tmp:
            out = Path(tmp) / "proj"
            out.mkdir()
            # 模拟 agent-backend 已保存一份旧 project.json，导出时应覆盖为当前版本
            (out / "project.json").write_text(json.dumps({"title": "旧版本"}, ensure_ascii=False), encoding="utf-8")
            result = package_mod.export_package(project, out)
            self.assertEqual(result["zip"], "package.zip")
            files = result["files"]
            paths = [f["path"] for f in files]
            self.assertEqual(paths, EXPECTED_PATHS)
            labels = {f["path"]: f["label"] for f in files}
            for f in files:
                self.assertTrue(CJK.search(f["label"]), f"label 应为中文：{f['path']} -> {f['label']}")
                self.assertTrue((out / f["path"]).is_file(), f"{f['path']} 未生成")
                self.assertGreater((out / f["path"]).stat().st_size, 0, f["path"])
            self.assertEqual(labels["preview.wav"], "试听音频")
            self.assertEqual(labels["guide.md"], "制作指南")
            self.assertEqual(labels["score.md"], "简谱与和弦")
            self.assertEqual(labels["cover.png"], "封面")
            self.assertEqual(labels["cover_prompt.txt"], "封面提示词")
            self.assertIn("Suno 提示词", labels["suno_prompt.txt"])
            self.assertEqual(labels["titles.txt"], "标题备选")
            self.assertEqual(labels["project.json"], "工程文件")
            for p in paths:
                if p.startswith("tracks/"):
                    self.assertIn("MIDI 分轨", labels[p])
                    self.assertTrue(p.endswith(".mid"))
            # zip：存在、完整、内容 = 文件清单，不含自身 / 隐藏状态
            zip_path = out / "package.zip"
            self.assertTrue(zip_path.is_file())
            with zipfile.ZipFile(zip_path) as zf:
                self.assertIsNone(zf.testzip())
                names = zf.namelist()
                self.assertEqual(sorted(names), sorted(paths))
                self.assertNotIn("package.zip", names)
                self.assertNotIn(".audio_state.json", names)
                self.assertEqual(len(names), len(set(names)))
                # 解压到新目录，文件齐全且大小一致
                extract = Path(tmp) / "extract"
                zf.extractall(extract)
            for p in paths:
                self.assertTrue((extract / p).is_file(), f"解压后缺少 {p}")
                self.assertEqual((extract / p).stat().st_size, (out / p).stat().st_size, p)
            info = analyze_wav(extract / "preview.wav")
            self.assertAlmostEqual(info["duration"], 12.0, delta=0.05)
            self.assertGreaterEqual(info["peak"], 0.86)
            self.assertFalse(info["silent"])
            with Image.open(extract / "cover.png") as img:
                self.assertEqual(img.size, (1024, 1024))
            # project.json = 当前 project（覆盖旧版）
            saved = json.loads((out / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["title"], "雨落凯尔特")
            self.assertEqual(saved["tracks"][0]["notes"][0]["pitch"], 74)
            self.assertEqual(saved["bpm"], 120)
            # titles.txt
            lines = [l for l in (out / "titles.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertEqual(lines[0], "雨落凯尔特")
            for opt in project["title_options"]:
                self.assertIn(opt, lines)
            # suno_prompt.txt
            suno = (out / "suno_prompt.txt").read_text(encoding="utf-8")
            self.assertIn(project["suno"]["style_prompt"], suno)
            self.assertIn(project["suno"]["exclude"], suno)
            self.assertIn("[Instrumental]", suno)
            # README.md
            readme = (out / "README.md").read_text(encoding="utf-8")
            for needle in ("雨落凯尔特", "BandLab", "库乐队", "preview.wav", "tracks/01_lead_tin_whistle.mid",
                           "cover.png", "score.md", "guide.md", "Suno", "谱梦师 MuseSmith", "试听音频"):
                self.assertIn(needle, readme, f"README 缺少 {needle}")
            # 隐藏状态文件不进入业务清单，但存在于工程目录
            self.assertTrue((out / ".audio_state.json").is_file())
            self.assertNotIn(".audio_state.json", paths)

    def test_export_regenerates_missing_artifacts(self):
        project = make_project()
        with workspace() as tmp:
            out = Path(tmp)
            first = package_mod.export_package(project, out)
            paths = [f["path"] for f in first["files"]]
            # 删掉除 tracks 外的全部业务文件（含故意只删 cover_prompt 看看是否连带重画）
            for p in paths:
                (out / p).unlink()
            (out / "tracks").rmdir()
            second = package_mod.export_package(project, out)
            self.assertEqual([f["path"] for f in second["files"]], paths)
            for p in paths:
                self.assertTrue((out / p).is_file(), f"缺失文件未补生成：{p}")
                self.assertGreater((out / p).stat().st_size, 0, p)
            with zipfile.ZipFile(out / "package.zip") as zf:
                self.assertIsNone(zf.testzip())
                self.assertEqual(sorted(zf.namelist()), sorted(paths))

    def test_export_refreshes_after_project_change(self):
        project = make_project()
        with workspace() as tmp:
            out = Path(tmp)
            first = package_mod.export_package(project, out)
            hash_preview = _hash(out / "preview.wav")
            hash_cover = _hash(out / "cover.png")
            hash_midi = _hash(out / "tracks/01_lead_tin_whistle.mid")
            # 修改工程：标题、BPM（时长随之变化）、主旋律一个音
            changed = json.loads(json.dumps(project))
            changed["title"] = "雨后新标题"
            changed["title_options"] = ["雨后新标题"] + project["title_options"]
            changed["bpm"] = 132
            changed["total_beats"] = 24.0
            changed["duration_seconds"] = 24.0 * 60.0 / 132.0
            changed["tracks"][0]["notes"][0]["pitch"] = 76
            second = package_mod.export_package(changed, out)
            self.assertEqual([f["path"] for f in second["files"]], [f["path"] for f in first["files"]])
            # 预览音频被重新渲染：时长变化、内容变化
            info = analyze_wav(out / "preview.wav")
            self.assertAlmostEqual(info["duration"], 24.0 * 60.0 / 132.0, delta=0.05)
            self.assertNotEqual(_hash(out / "preview.wav"), hash_preview)
            self.assertGreaterEqual(info["peak"], 0.86)
            # 封面因标题变化而重画
            self.assertNotEqual(_hash(out / "cover.png"), hash_cover)
            # MIDI 因 BPM/音符变化而重写
            self.assertNotEqual(_hash(out / "tracks/01_lead_tin_whistle.mid"), hash_midi)
            # 文本与 project.json 同步
            self.assertEqual(json.loads((out / "project.json").read_text(encoding="utf-8"))["title"], "雨后新标题")
            self.assertIn("雨后新标题", (out / "README.md").read_text(encoding="utf-8"))
            self.assertIn("雨后新标题", (out / "score.md").read_text(encoding="utf-8"))
            self.assertIn("雨后新标题", (out / "guide.md").read_text(encoding="utf-8"))
            self.assertEqual((out / "titles.txt").read_text(encoding="utf-8").splitlines()[0], "雨后新标题")
            # zip 也是新的
            with zipfile.ZipFile(out / "package.zip") as zf:
                self.assertIsNone(zf.testzip())
                readme_in_zip = zf.read("README.md").decode("utf-8")
                self.assertIn("雨后新标题", readme_in_zip)
                self.assertNotIn("雨落凯尔特》单曲制作包", readme_in_zip)

    def test_export_handles_project_without_tracks(self):
        project = tiny_project([], bpm=120, total_beats=8.0, title="空轨测试")
        project["title_options"] = ["空轨测试", "备选一", "备选二"]
        with workspace() as tmp:
            out = Path(tmp)
            result = package_mod.export_package(project, out)
            paths = [f["path"] for f in result["files"]]
            self.assertEqual(paths, ["preview.wav", "guide.md", "score.md", "cover.png", "cover_prompt.txt",
                                     "suno_prompt.txt", "titles.txt", "project.json", "README.md"])
            self.assertFalse(any(p.startswith("tracks/") for p in paths))
            info = analyze_wav(out / "preview.wav")
            self.assertAlmostEqual(info["duration"], 4.0, delta=0.05)
            self.assertFalse(info["silent"])
            with zipfile.ZipFile(out / "package.zip") as zf:
                self.assertIsNone(zf.testzip())
                self.assertEqual(sorted(zf.namelist()), sorted(paths))
            self.assertIn("空轨测试", (out / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
