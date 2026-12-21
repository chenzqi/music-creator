"""v1.2 多版本接口 e2e 测试：POST/GET /api/projects/<id>/variants（full/simple/accompaniment/no_drums/climax）。

使用临时端口 + 临时 runtime（不占 8420/8421，不联网）；曲目 20 秒以控制耗时。
运行：$PY -m unittest tests.test_variants -v    （或 discover -s tests）
"""
from __future__ import annotations

import io
import json
import socket
import struct
import sys
import time
import unittest
import wave
import zipfile
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:  # discover -s tests 时以顶层模块导入；-m unittest tests.test_variants 时以包导入
    from test_server import ServerTestBase
except Exception:  # pragma: no cover
    from tests.test_server import ServerTestBase

VARIANT_IDS = ["full", "simple", "accompaniment", "no_drums", "climax"]


class VariantsTestBase(ServerTestBase):
    def make_project(self, params=None, message="请帮我做一首新歌。"):
        p = {
            "style_id": "celtic",
            "instruments": ["tin_whistle", "harp", "bodhran"],
            "mood": "雨夜、温暖",
            "duration_seconds": 20,
            "complexity": "standard",
            "seed": 20261218,
        }
        if params:
            p.update(params)
        job = self.run_agent({"message": message, "params": p, "project_id": None, "llm": None})
        self.assertEqual(job["status"], "done", job.get("error"))
        return job["result"]["project_id"]

    def project(self, pid):
        status, data, _ = self.get_json(f"/api/projects/{pid}")
        self.assertEqual(status, 200, data)
        return data["project"]

    def gen_variants(self, pid, body=None):
        if body is None:
            r = self.request("POST", f"/api/projects/{pid}/variants", timeout=200)
            data = json.loads(r["body"].decode("utf-8"))
            return r["status"], data
        return self.post_json(f"/api/projects/{pid}/variants", body)[:2]

    def wav_info(self, body: bytes) -> dict:
        with wave.open(io.BytesIO(body), "rb") as wf:
            return {
                "channels": wf.getnchannels(),
                "sampwidth": wf.getsampwidth(),
                "rate": wf.getframerate(),
                "frames": wf.getnframes(),
                "duration": wf.getnframes() / float(wf.getframerate()),
            }


class TestVariantsFull(VariantsTestBase):
    def test_celtic_five_versions_payload_urls_and_files(self):
        pid = self.make_project()
        project = self.project(pid)
        updated_at = project["updated_at"]
        enc = quote(updated_at, safe="")
        # 生成前：无 index → versions 为空（无 stale 标记）
        status, before, _ = self.get_json(f"/api/projects/{pid}/variants")
        self.assertEqual(status, 200)
        self.assertTrue(before["ok"])
        self.assertEqual(before["project_id"], pid)
        self.assertEqual(before["versions"], [])

        # 空 body（无 Content-Length）也应接受并生成；随后带 {} 再快速生成一次（验证连续重复生成）
        raw = self.request("POST", f"/api/projects/{pid}/variants", timeout=200)
        empty_status = raw["status"]
        empty_data = json.loads(raw["body"].decode("utf-8"))
        self.assertEqual(empty_status, 200, empty_data)
        self.assertEqual([v["id"] for v in empty_data["versions"]], VARIANT_IDS)
        self.assertTrue(all(v["available"] for v in empty_data["versions"]), empty_data)
        t1 = time.time()
        status, variants, _r = self.post_json(f"/api/projects/{pid}/variants", {})
        gen_secs = time.time() - t1
        self.assertEqual(status, 200, variants)
        self.assertTrue(variants["ok"])
        self.assertEqual(variants["project_id"], pid)
        self.assertTrue(variants.get("generated_at"))
        versions = variants["versions"]
        self.assertEqual([v["id"] for v in versions], VARIANT_IDS)
        for v in versions:
            self.assertEqual(v["available"], True, f"{v['id']} 应可用：{v.get('reason')}")
            self.assertTrue(v["name"])
            self.assertTrue(v["description"])
            self.assertNotIn("reason", v)
            self.assertGreater(v["duration_seconds"], 0)
            self.assertIsInstance(v["midi_files"], list)

        by_id = {v["id"]: v for v in versions}
        full, simple, acc, nod, climax = (by_id[k] for k in VARIANT_IDS)
        # URL 规则 + ?v=<encoded updated_at>
        self.assertEqual(full["url"], f"/files/{pid}/preview.wav?v={enc}")
        for kind, v in (("simple", simple), ("accompaniment", acc), ("no_drums", nod), ("climax", climax)):
            self.assertEqual(v["url"], f"/files/{pid}/variants/{kind}/preview.wav?v={enc}", kind)
        # 时长：full ≈ 工程时长；climax = B 起点 → A″ 终点
        self.assertAlmostEqual(full["duration_seconds"], project["duration_seconds"], delta=0.2)
        bb = next(s for s in project["form"] if s["id"] == "B")
        a3 = next(s for s in project["form"] if s["id"] == "A3")
        expected_climax = (a3["start_beat"] + a3["duration_beats"] - bb["start_beat"]) * 60.0 / project["bpm"]
        self.assertAlmostEqual(climax["duration_seconds"], expected_climax, delta=0.05)
        for kind, v in (("full", full), ("simple", simple), ("accompaniment", acc), ("no_drums", nod)):
            self.assertGreater(v["duration_seconds"], 0)
            self.assertLessEqual(abs(v["duration_seconds"] - project["target_duration"]) / project["target_duration"], 0.30, kind)
        # MIDI 清单
        tracks = project["tracks"]
        n_total = len(tracks)
        n_lead = sum(1 for t in tracks if t.get("role") == "lead")
        n_drums = sum(1 for t in tracks if t.get("kind") == "percussion" or t.get("instrument_id") == "timpani")
        self.assertEqual(len(full["midi_files"]), n_total)
        self.assertEqual(len(simple["midi_files"]), n_total, "simple 用同编制重编，分轨数应与原曲一致")
        self.assertEqual(len(acc["midi_files"]), n_total - n_lead)
        self.assertEqual(len(nod["midi_files"]), n_total - n_drums)
        self.assertEqual(climax["midi_files"], [])
        for v in (full, simple, acc, nod):
            for mf in v["midi_files"]:
                if v["id"] == "full":
                    self.assertTrue(mf["path"].startswith("tracks/"), mf)
                    self.assertTrue(mf["url"].startswith(f"/files/{pid}/tracks/") and mf["url"].endswith(f"?v={enc}"), mf)
                else:
                    self.assertTrue(mf["path"].startswith(f"variants/{v['id']}/tracks/"), mf)
                    self.assertTrue(mf["url"].startswith(f"/files/{pid}/variants/{v['id']}/tracks/"), mf)
                    self.assertTrue(mf["url"].endswith(f"?v={enc}"), mf)
        # 下载并校验 WAV
        for kind, v in (("full", full), ("simple", simple), ("accompaniment", acc), ("no_drums", nod), ("climax", climax)):
            url = v["url"]
            r = self.request("GET", url)
            self.assertEqual(r["status"], 200, kind)
            self.assertEqual(r["headers"].get("content-type"), "audio/wav", kind)
            self.assertIn("inline", r["headers"].get("content-disposition", ""), kind)
            self.assertEqual(r["body"][:4], b"RIFF", kind)
            info = self.wav_info(r["body"])
            self.assertEqual((info["channels"], info["sampwidth"], info["rate"]), (2, 2, 44100), kind)
            self.assertAlmostEqual(info["duration"], v["duration_seconds"], delta=0.08, msg=kind)
            r = self.request("GET", url + "&download=1")
            self.assertEqual(r["status"], 200, kind)
            self.assertIn("attachment", r["headers"].get("content-disposition", ""), kind)
        # climax 首尾采样被淡入淡出到接近 0
        body = self.request("GET", climax["url"])["body"]
        with wave.open(io.BytesIO(body), "rb") as wf:
            frames = wf.readframes(2)
        first_l, first_r, last_l, last_r = struct.unpack("<hhhh", frames)
        self.assertEqual((first_l, first_r), (0, 0), "淡入应从 0 开始")
        self.assertEqual((last_l, last_r), (0, 0), "淡出应回到 0")
        # simple 的分轨 MIDI 可下载
        midi_url = simple["midi_files"][0]["url"]
        r = self.request("GET", midi_url)
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["headers"].get("content-type"), "audio/midi")
        self.assertEqual(r["body"][:4], b"MThd")
        # index.json 落盘 + GET variants 返回同样的 versions
        d = self.runtime_root / "projects" / pid
        index = json.loads((d / "variants" / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(index["project_updated_at"], updated_at)
        self.assertEqual([v["id"] for v in index["versions"]], VARIANT_IDS)
        status, cached, _ = self.get_json(f"/api/projects/{pid}/variants")
        self.assertEqual(status, 200)
        self.assertEqual([v["id"] for v in cached["versions"]], VARIANT_IDS)
        self.assertTrue(cached.get("generated_at"))
        self.assertNotIn("stale", cached)
        self.assertEqual(
            [v["url"] for v in cached["versions"]],
            [v["url"] for v in versions],
        )
        # 版本文件不进 files 清单、不进 zip、不能直接读 index/隐藏状态
        detail = self.get_json(f"/api/projects/{pid}")[1]
        paths = [f["path"] for f in detail["files"]]
        self.assertFalse(any(p.startswith("variants/") or p.startswith("stems/") for p in paths), paths)
        self.assertNotIn("project.json", paths)
        with zipfile.ZipFile(d / "package.zip") as zf:
            names = zf.namelist()
        self.assertFalse(any(n.startswith("variants/") or n.startswith("stems/") for n in names), names)
        for bad in (
            f"/files/{pid}/variants/index.json",
            f"/files/{pid}/.audio_state.json",
            f"/files/{pid}/.stems_state.json",
            f"/files/{pid}/variants/../project.json",
            f"/files/{pid}/variants/simple/../../project.json",
            f"/files/{pid}/variants/simple/tracks/../preview.wav",
            f"/files/{pid}/variants/unknown/preview.wav",
            f"/files/{pid}/variants/simple/other.wav",
            f"/files/{pid}/variants/simple/tracks/evil.txt",
        ):
            with self.subTest(bad=bad):
                r = self.request("GET", bad)
                self.assertEqual(r["status"], 404, f"{bad} → {r['status']}")
        # 生成后工程本身不应被改动
        after = self.project(pid)
        self.assertEqual(after["updated_at"], updated_at)
        self.assertEqual(after["revision"]["count"], project["revision"]["count"])
        self.assertLess(gen_secs, 60.0)

    def test_regenerate_while_preview_download_open(self):
        """Windows 边界：旧 preview.wav 正被 /files 连接占用（客户端只读了一点）时立即重新生成，不应失败。"""
        pid = self.make_project()
        status, v1, _ = self.post_json(f"/api/projects/{pid}/variants", {})
        self.assertEqual(status, 200, v1)
        simple_url = next(v for v in v1["versions"] if v["id"] == "simple")["url"]
        path = simple_url.split("?")[0]
        # 原始 socket：只读响应头/一小段，不消费完整 body，保持连接（模拟前端未读完响应）
        conn = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        try:
            conn.sendall(
                f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nConnection: close\r\n\r\n".encode("ascii")
            )
            head = conn.recv(512)
            self.assertIn(b"200", head)
            # 立即重新生成（期间旧 preview.wav 仍被上面连接的响应占用/尚未完全写出）
            t0 = time.time()
            status2, v2, _ = self.post_json(f"/api/projects/{pid}/variants", {})
            self.assertEqual(status2, 200, v2)
            by_id = {v["id"]: v for v in v2["versions"]}
            self.assertTrue(by_id["simple"]["available"], f"simple 重新生成失败：{by_id['simple'].get('reason')}")
            self.assertTrue(by_id["full"]["available"])
            self.assertTrue(by_id["climax"]["available"])
            self.assertNotIn("reason", by_id["simple"])
        finally:
            try:
                conn.close()
            except OSError:
                pass
        # 再快速连续生成一次（所有连接已关闭）
        status3, v3, _ = self.post_json(f"/api/projects/{pid}/variants", {})
        self.assertEqual(status3, 200, v3)
        self.assertTrue(all(v["available"] for v in v3["versions"]), v3)

    def test_unavailable_no_drums_for_drumless_style(self):
        pid = self.make_project(
            {
                "style_id": "healing_piano",
                "instruments": ["piano", "strings", "cello", "harp"],
                "mood": "治愈",
                "duration_seconds": 20,
                "seed": 33,
            }
        )
        project = self.project(pid)
        self.assertFalse(any(t.get("kind") == "percussion" or t.get("instrument_id") == "timpani" for t in project["tracks"]), "healing_piano 不应有鼓/打击乐轨")
        status, data, _ = self.post_json(f"/api/projects/{pid}/variants", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"], "单个版本不可用不应导致整体失败")
        by_id = {v["id"]: v for v in data["versions"]}
        self.assertEqual([v["id"] for v in data["versions"]], VARIANT_IDS)
        nod = by_id["no_drums"]
        self.assertFalse(nod["available"])
        self.assertTrue(nod.get("reason"))
        self.assertIn("鼓", nod["reason"])
        self.assertEqual(nod["url"], "")
        self.assertEqual(nod["midi_files"], [])
        for kind in ("full", "simple", "accompaniment", "climax"):
            self.assertTrue(by_id[kind]["available"], f"{kind} 应可用：{by_id[kind].get('reason')}")
        # 不可用条目不产生可访问文件
        r = self.request("GET", f"/files/{pid}/variants/no_drums/preview.wav")
        self.assertEqual(r["status"], 404)
        # GET 缓存仍返回 5 条（含 unavailable 项）
        status, cached, _ = self.get_json(f"/api/projects/{pid}/variants")
        self.assertEqual(status, 200)
        self.assertEqual([v["id"] for v in cached["versions"]], VARIANT_IDS)
        self.assertFalse(next(v for v in cached["versions"] if v["id"] == "no_drums")["available"])


class TestVariantsStaleAndErrors(VariantsTestBase):
    def test_stale_after_notes_save_then_regenerate(self):
        pid = self.make_project()
        project = self.project(pid)
        status, data, _ = self.post_json(f"/api/projects/{pid}/variants", {})
        self.assertEqual(status, 200, data)
        status, cached, _ = self.get_json(f"/api/projects/{pid}/variants")
        self.assertEqual(len(cached["versions"]), 5)
        # 手写保存 → updated_at 变化 → 旧 index 自动 stale
        lead = next(t for t in project["tracks"] if t.get("role") == "lead")
        notes = [
            {"start": n["start"], "dur": n["dur"], "pitch": n["pitch"], "vel": 70 if i == 0 else int(n.get("vel", 90))}
            for i, n in enumerate(lead["notes"])
        ]
        status, saved, _ = self.post_json(f"/api/projects/{pid}/studio/notes", {"track_id": lead["id"], "notes": notes})
        self.assertEqual(status, 200, saved)
        self.assertNotEqual(saved["project"]["updated_at"], project["updated_at"])
        status, stale, _ = self.get_json(f"/api/projects/{pid}/variants")
        self.assertEqual(status, 200)
        self.assertTrue(stale.get("stale"), stale)
        self.assertEqual(stale["versions"], [])
        self.assertEqual(stale["project_id"], pid)
        # 重新生成后可再次取到；?v= 使用新的 updated_at
        status, regen, _ = self.post_json(f"/api/projects/{pid}/variants", {})
        self.assertEqual(status, 200, regen)
        enc_new = quote(saved["project"]["updated_at"], safe="")
        for v in regen["versions"]:
            self.assertTrue(v["available"], f"{v['id']} 应可用：{v.get('reason')}")
            self.assertTrue(v["url"].endswith(f"?v={enc_new}"), (v["id"], v["url"]))
        status, fresh, _ = self.get_json(f"/api/projects/{pid}/variants")
        self.assertEqual(status, 200)
        self.assertEqual([v["id"] for v in fresh["versions"]], VARIANT_IDS)
        self.assertNotIn("stale", fresh)
        index = json.loads((self.runtime_root / "projects" / pid / "variants" / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(index["project_updated_at"], saved["project"]["updated_at"])

    def test_stale_after_agent_modification(self):
        pid = self.make_project()
        status, data, _ = self.post_json(f"/api/projects/{pid}/variants", {})
        self.assertEqual(status, 200, data)
        # 自然语言修改（换标题）→ updated_at 变化 → 多版本 stale
        job = self.run_agent({"message": "换一个标题", "params": None, "project_id": pid, "llm": None})
        self.assertEqual(job["status"], "done", job.get("error"))
        status, stale, _ = self.get_json(f"/api/projects/{pid}/variants")
        self.assertEqual(status, 200)
        self.assertTrue(stale.get("stale"))
        self.assertEqual(stale["versions"], [])

    def test_missing_project_and_bad_requests(self):
        for method in ("GET", "POST"):
            with self.subTest(method=method):
                path = "/api/projects/20990101-000000-abcdef/variants"
                r = self.request(method, path, body=b"{}" if method == "POST" else None)
                self.assertEqual(r["status"], 404, f"{method} {r['status']} {r['body'][:80]!r}")
                data = json.loads(r["body"].decode("utf-8"))
                self.assertFalse(data["ok"])
                self.assertIn("作品不存在", data["error"])
        # 非法 id / 穿越
        for path in ("/api/projects/..%2f..%2fetc/variants", "/api/projects/..%2fetc/variants"):
            for method in ("GET", "POST"):
                r = self.request(method, path, body=b"{}" if method == "POST" else None)
                self.assertEqual(r["status"], 404, f"{method} {path} → {r['status']}")
        # 坏 JSON body → 400
        pid = self.make_project()
        r = self.request("POST", f"/api/projects/{pid}/variants", body="{not-json", headers={"Content-Type": "application/json"})
        self.assertEqual(r["status"], 400)
        data = json.loads(r["body"].decode("utf-8"))
        self.assertFalse(data["ok"])
        self.assertIn("JSON", data["error"])
        # 失败后没有 index（GET 返回空 versions、无 stale）
        status, data, _ = self.get_json(f"/api/projects/{pid}/variants")
        self.assertEqual(status, 200)
        self.assertEqual(data["versions"], [])
        self.assertNotIn("stale", data)
        # 未知子路径
        for path in (f"/api/projects/{pid}/variants/extra", f"/api/projects/{pid}/variantsx"):
            r = self.request("GET", path)
            self.assertEqual(r["status"], 404, path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
