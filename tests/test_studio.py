"""v1.2 编曲台接口 e2e 测试：GET /studio（stems 确保与缓存） + POST /studio/notes（手写乐谱保存/重渲染/校验）。

使用临时端口 + 临时 runtime（不占 8420/8421，不联网）；曲目 20 秒以控制耗时。
运行：$PY -m unittest tests.test_studio -v    （或 discover -s tests）
"""
from __future__ import annotations

import io
import json
import sys
import threading
import time
import unittest
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:  # discover -s tests 时以顶层模块导入；-m unittest tests.test_studio 时以包导入
    from test_server import ServerTestBase
except Exception:  # pragma: no cover
    from tests.test_server import ServerTestBase


class StudioTestBase(ServerTestBase):
    def make_project(self, params=None, message="请帮我做一首新歌。"):
        p = {
            "style_id": "celtic",
            "instruments": ["tin_whistle", "harp", "bodhran"],
            "mood": "雨夜、温暖",
            "duration_seconds": 20,
            "complexity": "simple",
            "seed": 20261218,
        }
        if params:
            p.update(params)
        job = self.run_agent({"message": message, "params": p, "project_id": None, "llm": None})
        self.assertEqual(job["status"], "done", job.get("error"))
        return job["result"]["project_id"], job

    def get_studio(self, pid):
        status, data, _r = self.get_json(f"/api/projects/{pid}/studio")
        return status, data

    def post_notes(self, pid, track_id, notes, timeout=120):
        return self.post_json(f"/api/projects/{pid}/studio/notes", {"track_id": track_id, "notes": notes})

    def project(self, pid):
        status, data, _ = self.get_json(f"/api/projects/{pid}")
        self.assertEqual(status, 200, data)
        return data["project"]

    def lead_track(self, project):
        return next(t for t in project["tracks"] if t.get("role") == "lead")

    def wav_info(self, body: bytes) -> dict:
        with wave.open(io.BytesIO(body), "rb") as wf:
            return {
                "channels": wf.getnchannels(),
                "sampwidth": wf.getsampwidth(),
                "rate": wf.getframerate(),
                "frames": wf.getnframes(),
                "duration": wf.getnframes() / float(wf.getframerate()),
            }


class TestStudioGet(StudioTestBase):
    def test_studio_ensures_stems_and_returns_payload(self):
        pid, _job = self.make_project()
        project = self.project(pid)
        self.assertGreaterEqual(len(project["tracks"]), 3)
        t0 = time.time()
        status, studio = self.get_studio(pid)
        first_secs = time.time() - t0
        self.assertEqual(status, 200, studio)
        self.assertTrue(studio["ok"])
        self.assertEqual(studio["project"]["id"], pid)
        # 结构：project / stems / master_url / zip_url / files / validation
        for key in ("ok", "project", "stems", "master_url", "zip_url", "files", "validation"):
            self.assertIn(key, studio)
        self.assertEqual(studio["project"]["updated_at"], project["updated_at"])
        self.assertEqual(len(studio["stems"]), len(project["tracks"]))
        v = studio["project"]["updated_at"]
        from urllib.parse import quote

        enc = quote(v, safe="")
        for stem, track in zip(studio["stems"], project["tracks"]):
            self.assertEqual(stem["track_id"], track["id"])
            self.assertEqual(stem["url"], f"/files/{pid}/stems/{track['id']}.wav?v={enc}")
            self.assertAlmostEqual(stem["duration_seconds"], project["duration_seconds"], delta=0.2)
        self.assertEqual(studio["master_url"], f"/files/{pid}/preview.wav?v={enc}")
        self.assertEqual(studio["zip_url"], f"/api/projects/{pid}/package.zip")
        # validation = validator.validate(project)
        self.assertTrue(studio["validation"]["passed"], studio["validation"])
        self.assertEqual(studio["validation"]["issues"], [])
        self.assertEqual(studio["validation"]["errors"], 0)
        self.assertEqual(studio["validation"]["warnings"], 0)
        self.assertIsInstance(studio["validation"]["passed"], bool)
        # files 与 /api/projects/<id> 的 files 一致（不含 stems/variants/隐藏状态）
        detail = self.get_json(f"/api/projects/{pid}")[1]
        self.assertEqual([f["path"] for f in studio["files"]], [f["path"] for f in detail["files"]])
        paths = [f["path"] for f in studio["files"]]
        self.assertFalse(any(p.startswith("stems/") or p.startswith("variants/") for p in paths), paths)
        # .stems_state.json 已写、隐藏文件不暴露
        state = json.loads((self.runtime_root / "projects" / pid / ".stems_state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["updated_at"], project["updated_at"])
        self.assertEqual(state["track_ids"], [t["id"] for t in project["tracks"]])
        for hidden in (".stems_state.json", ".audio_state.json", "variants/index.json", "project.json"):
            r = self.request("GET", f"/files/{pid}/{hidden}")
            self.assertEqual(r["status"], 404, f"{hidden} 不应可访问")
        # 第二次 GET 命中缓存（不重新渲染；.stems_state.json 不变）
        t0 = time.time()
        status2, studio2 = self.get_studio(pid)
        second_secs = time.time() - t0
        self.assertEqual(status2, 200)
        self.assertEqual([s["url"] for s in studio2["stems"]], [s["url"] for s in studio["stems"]])
        self.assertLess(second_secs, max(1.0, first_secs), "第二次 studio 应命中 stems 缓存")
        # stems 可下载（audio/wav，时长与工程一致）
        for stem in studio["stems"]:
            r = self.request("GET", stem["url"])
            self.assertEqual(r["status"], 200)
            self.assertEqual(r["headers"].get("content-type"), "audio/wav")
            self.assertIn("inline", r["headers"].get("content-disposition", ""))
            self.assertEqual(r["body"][:4], b"RIFF")
            info = self.wav_info(r["body"])
            self.assertEqual((info["channels"], info["sampwidth"], info["rate"]), (2, 2, 44100))
            self.assertAlmostEqual(info["duration"], project["duration_seconds"], delta=0.1)
        # 下载模式
        r = self.request("GET", studio["stems"][0]["url"] + "&download=1")
        self.assertEqual(r["status"], 200)
        self.assertIn("attachment", r["headers"].get("content-disposition", ""))
        # Range 仍工作
        r = self.request("GET", studio["stems"][0]["url"], headers={"Range": "bytes=0-99"})
        self.assertEqual(r["status"], 206)
        self.assertEqual(len(r["body"]), 100)
        # 隐藏/穿越
        for bad in (
            f"/files/{pid}/stems/../project.json",
            f"/files/{pid}/stems/sub/evil.wav",
            f"/files/{pid}/stems/evil.txt",
            f"/files/{pid}/..%2fstems%2fevil.wav",
        ):
            r = self.request("GET", bad)
            self.assertEqual(r["status"], 404, f"{bad} → {r['status']}")
        # GET studio 不应改动工程（updated_at / revision）
        after = self.project(pid)
        self.assertEqual(after["updated_at"], project["updated_at"])
        self.assertEqual(after["revision"]["count"], project["revision"]["count"])

    def test_studio_regenerates_missing_stems_for_old_project(self):
        pid, _job = self.make_project()
        d = self.runtime_root / "projects" / pid
        # 模拟旧作品：没有 stems/ 与 .stems_state.json
        import shutil

        shutil.rmtree(d / "stems", ignore_errors=True)
        (d / ".stems_state.json").unlink(missing_ok=True)
        self.assertFalse((d / "stems").exists())
        status, studio = self.get_studio(pid)
        self.assertEqual(status, 200, studio)
        self.assertEqual(len(studio["stems"]), studio["project"]["tracks"].__len__())
        for stem in studio["stems"]:
            self.assertTrue((d / "stems" / f"{stem['track_id']}.wav").is_file())
        self.assertTrue((d / ".stems_state.json").is_file())

    def test_studio_concurrent_gets_render_once(self):
        pid, _job = self.make_project()
        d = self.runtime_root / "projects" / pid
        import shutil

        shutil.rmtree(d / "stems", ignore_errors=True)
        (d / ".stems_state.json").unlink(missing_ok=True)
        results = []
        errors = []

        def worker():
            try:
                status, data, _r = self.get_json(f"/api/projects/{pid}/studio")
                results.append((status, len(data.get("stems") or []) if isinstance(data, dict) else -1))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=120)
        self.assertFalse(errors, errors)
        self.assertEqual([r[0] for r in results], [200, 200, 200], results)
        self.assertTrue(all(n == 3 for _s, n in results), results)

    def test_studio_missing_project(self):
        status, data, _ = self.get_json("/api/projects/20990101-000000-abcdef/studio")
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])
        self.assertIn("作品不存在", data["error"])
        status, data, _ = self.get_json("/api/projects/..%2f..%2fetc/studio")
        self.assertEqual(status, 404)


class TestStudioNotes(StudioTestBase):
    def _setup(self):
        pid, _job = self.make_project()
        status, studio = self.get_studio(pid)
        self.assertEqual(status, 200, studio)
        project = studio["project"]
        lead = self.lead_track(project)
        d = self.runtime_root / "projects" / pid
        return pid, project, lead, d, studio

    def test_notes_save_rerenders_everything(self):
        pid, project, lead, d, studio = self._setup()
        old_updated = project["updated_at"]
        old_rev = project["revision"]["count"]
        old_preview = (d / "preview.wav").read_bytes()
        old_stem = (d / "stems" / f"{lead['id']}.wav").read_bytes()
        old_zip_mtime = (d / "package.zip").stat().st_mtime_ns
        old_notes = lead["notes"]
        # 改动：把第一个音符的力度调低（音高/时间不变 → 校验仍通过，但音频应不同）
        edited = []
        for i, n in enumerate(old_notes):
            item = {"start": n["start"], "dur": n["dur"], "pitch": n["pitch"]}
            if "name" in n:
                item["name"] = n["name"]
            item["vel"] = 60 if i == 0 else int(n.get("vel", 90))
            if "section" in n:
                item["section"] = n["section"]
            edited.append(item)
        time.sleep(0.05)
        status, saved, _r = self.post_notes(pid, lead["id"], edited)
        self.assertEqual(status, 200, saved)
        self.assertTrue(saved["ok"])
        self.assertTrue(saved["saved"])
        self.assertTrue(saved.get("changed"))
        # 响应与 studio 同构
        for key in ("project", "stems", "master_url", "zip_url", "files", "validation"):
            self.assertIn(key, saved)
        project2 = saved["project"]
        self.assertNotEqual(project2["updated_at"], old_updated)
        self.assertEqual(project2["revision"]["count"], old_rev + 1)
        hist = project2["revision"]["history"][-1]
        self.assertEqual(hist["actions"], [{"type": "manual_edit", "track_id": lead["id"], "note_count": len(edited)}])
        self.assertIn("手动编辑", hist["summary"])
        self.assertIn("个音符", hist["summary"])
        self.assertTrue(hist.get("at"))
        # 写入后的 notes：按 start,pitch 排序、补齐 name/vel/section；其他轨不变
        lead2 = next(t for t in project2["tracks"] if t["id"] == lead["id"])
        self.assertEqual(len(lead2["notes"]), len(edited))
        self.assertEqual(lead2["notes"][0]["vel"], 60)
        starts = [(n["start"], n["pitch"]) for n in lead2["notes"]]
        self.assertEqual(starts, sorted(starts))
        for n in lead2["notes"]:
            self.assertIn("name", n)
            self.assertIn("section", n)
            self.assertIn("vel", n)
            self.assertTrue(any(sec["id"] == n["section"] and sec["start_beat"] <= n["start"] < sec["start_beat"] + sec["duration_beats"] for sec in project2["form"]))
        # 其他轨道保持不变
        for tid in [t["id"] for t in project["tracks"] if t["id"] != lead["id"]]:
            before_t = next(t for t in project["tracks"] if t["id"] == tid)
            after_t = next(t for t in project2["tracks"] if t["id"] == tid)
            self.assertEqual(before_t["notes"], after_t["notes"], f"手动编辑不应改动其他轨：{tid}")
        # 音频/stems 真的重渲染了；?v= 更新
        self.assertNotEqual((d / "preview.wav").read_bytes(), old_preview, "preview.wav 应重新渲染")
        self.assertNotEqual((d / "stems" / f"{lead['id']}.wav").read_bytes(), old_stem, "lead stem 应重新渲染")
        state = json.loads((d / ".stems_state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["updated_at"], project2["updated_at"])
        from urllib.parse import quote

        enc_new = quote(project2["updated_at"], safe="")
        self.assertTrue(all(s["url"].endswith(f"?v={enc_new}") for s in saved["stems"]))
        self.assertTrue(saved["master_url"].endswith(f"?v={enc_new}"))
        # package.zip 已重打（mtime 更新、project.json 是最新）
        self.assertNotEqual((d / "package.zip").stat().st_mtime_ns, old_zip_mtime)
        import zipfile

        with zipfile.ZipFile(d / "package.zip") as zf:
            pj = json.loads(zf.read("project.json").decode("utf-8"))
        self.assertEqual(pj["updated_at"], project2["updated_at"])
        self.assertEqual(pj["revision"]["count"], old_rev + 1)
        # 重新 GET studio 与保存响应一致（缓存已同步）
        status2, studio2 = self.get_studio(pid)
        self.assertEqual(status2, 200)
        self.assertEqual(studio2["project"]["updated_at"], project2["updated_at"])
        self.assertEqual([s["url"] for s in studio2["stems"]], [s["url"] for s in saved["stems"]])
        self.assertEqual(studio2["validation"], saved["validation"])
        # 再次 GET /api/projects 详情：文件可读、guide/score 已刷新
        detail = self.get_json(f"/api/projects/{pid}")[1]
        self.assertIn("手动编辑", detail["project"]["revision"]["history"][-1]["summary"])
        self.assertGreater(len(detail["score"]), 100)

    def test_notes_noop_does_not_count_or_rerender(self):
        pid, project, lead, d, studio = self._setup()
        old_updated = project["updated_at"]
        old_rev = project["revision"]["count"]
        old_preview_mtime = (d / "preview.wav").stat().st_mtime_ns
        notes = [
            {"start": n["start"], "dur": n["dur"], "pitch": n["pitch"], "vel": int(n.get("vel", 90))}
            for n in lead["notes"]
        ]
        # 打乱顺序也应是同一集合 → no-op（服务端排序后比较）
        notes = list(reversed(notes))
        time.sleep(0.05)
        status, data, _r = self.post_notes(pid, lead["id"], notes)
        self.assertEqual(status, 200, data)
        self.assertTrue(data["saved"])
        self.assertFalse(data.get("changed"))
        after = self.project(pid)
        self.assertEqual(after["revision"]["count"], old_rev)
        self.assertEqual(after["updated_at"], old_updated)
        self.assertEqual((d / "preview.wav").stat().st_mtime_ns, old_preview_mtime)

    def test_notes_validation_errors(self):
        pid, project, lead, d, _studio = self._setup()
        percussion = next((t for t in project["tracks"] if t.get("kind") == "percussion"), None)
        self.assertIsNotNone(percussion, "celtic 应有打击乐轨（bodhran）")
        total = project["total_beats"]
        first_sec = project["form"][0]
        lead_range = (74, 98)  # tin_whistle 音域
        cases = [
            ("missing track_id", {}, "track_id"),
            ("unknown track", {"track_id": "no_such_track", "notes": []}, "没有找到轨道"),
            ("percussion track", {"track_id": percussion["id"], "notes": [{"start": 0, "dur": 0.5, "pitch": 36}]}, "打击乐"),
            ("notes not list", {"track_id": lead["id"], "notes": {"a": 1}}, "数组"),
            ("notes missing", {"track_id": lead["id"]}, "数组"),
            ("too many notes", {"track_id": lead["id"], "notes": [{"start": 0, "dur": 0.1, "pitch": 76}] * 3001}, "太多"),
            ("item not dict", {"track_id": lead["id"], "notes": ["x"]}, "对象"),
            ("start not number", {"track_id": lead["id"], "notes": [{"start": "0", "dur": 0.5, "pitch": 76}]}, "数字"),
            ("dur<=0", {"track_id": lead["id"], "notes": [{"start": 0, "dur": 0, "pitch": 76}]}, "dur"),
            ("dur<0", {"track_id": lead["id"], "notes": [{"start": 1, "dur": -1, "pitch": 76}]}, "dur"),
            ("start<0", {"track_id": lead["id"], "notes": [{"start": -1, "dur": 0.5, "pitch": 76}]}, "start"),
            ("pitch not int", {"track_id": lead["id"], "notes": [{"start": 0, "dur": 0.5, "pitch": 76.5}]}, "整数"),
            ("pitch out of range", {"track_id": lead["id"], "notes": [{"start": 0, "dur": 0.5, "pitch": lead_range[1] + 5}]}, "音域"),
            ("pitch too low", {"track_id": lead["id"], "notes": [{"start": 0, "dur": 0.5, "pitch": lead_range[0] - 5}]}, "音域"),
            ("start beyond song", {"track_id": lead["id"], "notes": [{"start": total + 1, "dur": 0.5, "pitch": 76}]}, "段落"),
            (
                "cross section",
                {"track_id": lead["id"], "notes": [{"start": first_sec["start_beat"] + first_sec["duration_beats"] - 0.2, "dur": 1.0, "pitch": 76}]},
                "跨段",
            ),
            ("vel bad type", {"track_id": lead["id"], "notes": [{"start": 0, "dur": 0.5, "pitch": 76, "vel": "loud"}]}, "vel"),
        ]
        before = self.project(pid)
        for label, body, needle in cases:
            with self.subTest(label=label):
                if "track_id" not in body:
                    status, data, _ = self.post_json(f"/api/projects/{pid}/studio/notes", body)
                else:
                    status, data, _ = self.post_json(f"/api/projects/{pid}/studio/notes", body)
                self.assertEqual(status, 400, f"{label}: {status} {data}")
                self.assertFalse(data["ok"])
                self.assertIn(needle, data["error"], f"{label}: {data['error']}")
                self.assertTrue(data["error"])
        # 所有非法请求都不应改动工程
        after = self.project(pid)
        self.assertEqual(after["updated_at"], before["updated_at"])
        self.assertEqual(after["revision"]["count"], before["revision"]["count"])
        self.assertEqual(after["tracks"][0]["notes"], before["tracks"][0]["notes"])
        # 错误信息指出第几个音符
        status, data, _ = self.post_notes(pid, lead["id"], [{"start": 0, "dur": 0.5, "pitch": 76}, {"start": 0, "dur": 0, "pitch": 76}])
        self.assertEqual(status, 400)
        self.assertIn("第 2 个音符", data["error"])

    def test_notes_vel_clamped_and_optional_fields(self):
        pid, project, lead, _d, _studio = self._setup()
        # 只给 start/dur/pitch + 非法 vel（超范围）→ 缺省/夹取规则：vel clamp 1–127
        notes = [
            {"start": 0.0, "dur": 0.25, "pitch": 76},
            {"start": 0.25, "dur": 0.25, "pitch": 76, "vel": 999},
            {"start": 0.5, "dur": 0.25, "pitch": 76, "vel": 0},
        ]
        status, saved, _r = self.post_notes(pid, lead["id"], notes)
        self.assertEqual(status, 200, saved)
        self.assertTrue(saved["saved"])
        lead2 = next(t for t in saved["project"]["tracks"] if t["id"] == lead["id"])
        self.assertEqual([n["vel"] for n in lead2["notes"]], [88, 127, 1])
        self.assertEqual(lead2["notes"][0]["name"], "E5")
        self.assertEqual(lead2["notes"][0]["section"], "intro")
        # 空 notes 也允许（校验会提示空轨 warning，但照常保存）
        status, saved2, _r = self.post_notes(pid, lead["id"], [])
        self.assertEqual(status, 200, saved2)
        self.assertTrue(saved2["saved"])
        lead3 = next(t for t in saved2["project"]["tracks"] if t["id"] == lead["id"])
        self.assertEqual(lead3["notes"], [])
        self.assertFalse(saved2["validation"]["passed"], "空主旋律轨应产生校验问题")
        self.assertTrue(saved2["validation"]["issues"])

    def test_notes_warnings_are_preserved_not_fixed(self):
        pid, project, lead, _d, _studio = self._setup()
        # 加一个调外音（D#，MIDI 75；tin_whistle 音域 74–98）→ out_of_scale warning，但照常保存
        notes = [
            {"start": 0.0, "dur": 0.25, "pitch": 75},
            {"start": 1.0, "dur": 0.5, "pitch": 74},
        ]
        status, saved, _r = self.post_notes(pid, lead["id"], notes)
        self.assertEqual(status, 200, saved)
        self.assertTrue(saved["saved"])
        validation = saved["validation"]
        self.assertFalse(validation["passed"])
        codes = [i["code"] for i in validation["issues"]]
        self.assertIn("out_of_scale", codes, validation["issues"])
        for issue in validation["issues"]:
            for key in ("severity", "code", "message", "section", "track"):
                self.assertIn(key, issue)
            self.assertIn(issue["severity"], ("warning", "error"))
            self.assertTrue(issue["message"])
        # 不自动修复：保存后的 notes 就是手写的两个音（未被 fix_issues 改动）
        lead2 = next(t for t in saved["project"]["tracks"] if t["id"] == lead["id"])
        self.assertEqual([(n["start"], n["pitch"]) for n in lead2["notes"]], [(0.0, 75), (1.0, 74)])
        self.assertEqual(lead2["notes"][0]["name"], "D#5")
        # 重新 GET studio 仍显示同样的 warnings（说明没有偷偷修复）
        status2, studio2 = self.get_studio(pid)
        self.assertEqual(status2, 200)
        self.assertFalse(studio2["validation"]["passed"])
        self.assertIn("out_of_scale", [i["code"] for i in studio2["validation"]["issues"]])

    def test_notes_track_kind_and_timpani(self):
        # timpani 是 melodic 轨（kind != percussion），允许手写；这里用 epic 探针（含 timpani 与 fiddle lead）
        pid, _job = self.make_project(
            {
                "style_id": "epic",
                "instruments": ["fiddle", "strings", "choir", "timpani", "harp"],
                "mood": "史诗",
                "duration_seconds": 20,
                "seed": 33,
            }
        )
        status, studio = self.get_studio(pid)
        self.assertEqual(status, 200, studio)
        project = studio["project"]
        timpani = next((t for t in project["tracks"] if t.get("instrument_id") == "timpani"), None)
        perc = [t for t in project["tracks"] if t.get("kind") == "percussion"]
        self.assertIsNotNone(timpani, "epic 应包含 timpani 轨")
        self.assertEqual(perc, [], "epic 没有 kind=percussion 的轨（timpani 按有音高轨处理）")
        self.assertNotEqual(timpani.get("kind"), "percussion")
        # timpani 音域 38–57
        notes = [{"start": 0.0, "dur": 1.0, "pitch": 45}]
        status, saved, _r = self.post_notes(pid, timpani["id"], notes)
        self.assertEqual(status, 200, saved)
        self.assertTrue(saved["saved"])
        t2 = next(t for t in saved["project"]["tracks"] if t["id"] == timpani["id"])
        self.assertEqual([(n["start"], n["dur"], n["pitch"]) for n in t2["notes"]], [(0.0, 1.0, 45)])

    def test_notes_missing_project(self):
        status, data, _ = self.post_json("/api/projects/20990101-000000-abcdef/studio/notes", {"track_id": "x", "notes": []})
        self.assertEqual(status, 400, data)
        self.assertFalse(data["ok"])
        self.assertIn("作品不存在", data["error"])
        # id 不合法 → 404
        status, data, _ = self.post_json("/api/projects/..%2fetc/studio/notes", {"track_id": "x", "notes": []})
        self.assertEqual(status, 404, data)
        # 坏 JSON → 400
        r = self.request("POST", "/api/projects/20990101-000000-abcdef/studio/notes", body="{bad", headers={"Content-Type": "application/json"})
        self.assertEqual(r["status"], 400)
        self.assertFalse(json.loads(r["body"].decode("utf-8"))["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
