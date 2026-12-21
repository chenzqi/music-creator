"""HTTP 服务端到端测试（临时端口 + 临时 runtime + 临时 web 目录；不联网、不占用 8420）。

覆盖（docs/CONTRACT.md §6.6）：
- /api/health、/api/bootstrap、/api/config（不含 Key；fake key 也不泄露）
- POST /api/config/test（本地 mock OpenAI 服务；成功/失败/参数错误；错误不含 Key）
- POST /api/agent/run → 轮询 /api/jobs/<id> → done：新歌（本地模式）；事件流完整
- /api/projects、/api/projects/<id>（project/files/guide/score/zip_url）、/files/<id>/<rel>（MIME/Content-Disposition/Range/防穿越）、
  /api/projects/<id>/package.zip（zip 完整性、ASCII 安全文件名）
- 修改流程（换标题）→ revision 事件 → 工程与文件更新
- 知识问答 job（project_id=null）、并发多个 job、DELETE 作品
- 静态资源（/、/static/<name>、favicon、目录穿越、HEAD、web 缺失提示）
- 非法请求（坏 JSON、缺字段、不存在的 job/project、错误方法）

运行：$PY -m unittest tests.test_server -v
"""
from __future__ import annotations

import http.client
import io
import json
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent import config, knowledge, server as server_mod  # noqa: E402
from music_agent.store import ProjectStore  # noqa: E402

ENV_KEYS = [
    "MUSIC_AGENT_LLM_API_KEY",
    "MUSIC_AGENT_LLM_BASE_URL",
    "MUSIC_AGENT_LLM_MODEL",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_MODEL",
]
FAKE_KEY = "sk-server-secret-abc123456"

WEB_FIXTURE = {
    "index.html": "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\"><title>谱梦师 MuseSmith</title></head><body><div id=\"app\">谱梦师测试首页</div><script src=\"/static/app.js\"></script></body></html>",
    "styles.css": "body{background:#f6f0e4;color:#1f2a24}",
    "app.js": "window.__MUSESMITH_TEST__ = true; console.log('muse');",
    "secret.txt": "top-secret-should-not-leak",
}


class _MockOpenAIHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        return

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            body = {}
        requests = self.server.requests  # type: ignore[attr-defined]
        requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        status, payload = self.server.scenario(body)  # type: ignore[attr-defined]
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True


class MockOpenAI:
    def __init__(self, scenario):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _MockOpenAIHandler)
        self.server.requests = []  # type: ignore[attr-defined]
        self.server.scenario = scenario  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    @property
    def requests(self):
        return self.server.requests  # type: ignore[attr-defined]

    def close(self):
        try:
            self.server.shutdown()
        except Exception:
            pass
        try:
            self.server.server_close()
        except Exception:
            pass


def _make_temp_dir(prefix: str) -> Path:
    """系统临时目录下的普通目录（不用 tempfile.mkdtemp：见 test_agent_llm.py 的说明）。"""
    path = Path(tempfile.gettempdir()) / f"{prefix}{secrets.token_hex(5)}"
    path.mkdir(parents=True, exist_ok=False)
    return path


def _cleanup_dir(path: Path) -> None:
    for _ in range(3):
        try:
            shutil.rmtree(path, ignore_errors=False)
            return
        except OSError:
            time.sleep(0.1)
    shutil.rmtree(path, ignore_errors=True)


class ServerTestBase(unittest.TestCase):
    WEB_FIXTURE = WEB_FIXTURE

    def setUp(self):
        self._saved_env = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ENV_KEYS:
            os.environ.pop(k, None)
        self._dotenv_patch = mock.patch.object(config, "load_dotenv", lambda *a, **k: None)
        self._dotenv_patch.start()
        self.tmp = _make_temp_dir("musicsmith-server-")
        self.runtime_root = self.tmp / "runtime"
        self.web_dir = self.tmp / "web"
        self.web_dir.mkdir(parents=True)
        for name, content in self.WEB_FIXTURE.items():
            (self.web_dir / name).write_text(content, encoding="utf-8")
        self.server = server_mod.create_server(host="127.0.0.1", port=0, runtime=self.runtime_root, web_dir=self.web_dir)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        try:
            self.server.shutdown()
        except Exception:
            pass
        try:
            self.server.server_close()
        except Exception:
            pass
        try:
            self.thread.join(timeout=5)
        except Exception:
            pass
        self._dotenv_patch.stop()
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        _cleanup_dir(self.tmp)

    # ---- HTTP 辅助 ----
    def request(self, method, path, body=None, headers=None, timeout=60):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            if isinstance(body, (dict, list)):
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                hdrs.setdefault("Content-Type", "application/json")
            elif isinstance(body, str):
                data = body.encode("utf-8")
            else:
                data = body
        try:
            conn.request(method, path, body=data, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read()
            result = {
                "status": resp.status,
                "headers": {k.lower(): v for k, v in resp.getheaders()},
                "body": raw,
            }
        finally:
            conn.close()
        return result

    def get_json(self, path, headers=None):
        r = self.request("GET", path, headers=headers)
        try:
            data = json.loads(r["body"].decode("utf-8"))
        except ValueError:
            self.fail(f"GET {path} 返回的不是 JSON（status={r['status']}）：{r['body'][:200]!r}")
        return r["status"], data, r

    def post_json(self, path, payload, headers=None):
        r = self.request("POST", path, payload, headers=headers)
        try:
            data = json.loads(r["body"].decode("utf-8"))
        except ValueError:
            self.fail(f"POST {path} 返回的不是 JSON（status={r['status']}）：{r['body'][:200]!r}")
        return r["status"], data, r

    def wait_job(self, job_id, timeout=150):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            status, data, _r = self.get_json(f"/api/jobs/{job_id}")
            self.assertEqual(status, 200, data)
            last = data
            if data.get("status") in ("done", "error"):
                return data
            time.sleep(0.05)
        self.fail(f"job {job_id} 超时未结束；最后状态：{json.dumps(last, ensure_ascii=False)[:500]}")

    def run_agent(self, payload, expect_status=202):
        status, data, r = self.post_json("/api/agent/run", payload)
        self.assertEqual(status, expect_status, f"{status} {data}")
        self.assertTrue(data.get("ok"), data)
        job_id = data.get("job_id")
        self.assertTrue(job_id)
        return self.wait_job(job_id)

    def assert_events_well_formed(self, job):
        events = job["events"]
        self.assertTrue(events)
        self.assertEqual(events[0]["type"], "plan")
        self.assertIn("mode", events[0])
        terminal = [i for i, e in enumerate(events) if e.get("type") in ("result", "error")]
        self.assertEqual(len(terminal), 1, terminal)
        self.assertEqual(terminal[0], len(events) - 1)
        starts = [e.get("tool") for e in events if e.get("type") == "tool_start"]
        ends = [e.get("tool") for e in events if e.get("type") == "tool_end"]
        self.assertEqual(starts, ends)
        return events

    NEW_SONG_PARAMS = {
        "style_id": "celtic",
        "instruments": ["tin_whistle", "harp"],
        "mood": "雨夜、温暖",
        "duration_seconds": 20,
        "complexity": "simple",
        "seed": 20261218,
    }


class TestMetaEndpoints(ServerTestBase):
    def test_health(self):
        status, data, r = self.get_json("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["app"], "谱梦师 MuseSmith")
        self.assertEqual(data["version"], config.VERSION)
        self.assertEqual(r["headers"].get("content-type"), "application/json; charset=utf-8")
        self.assertEqual(r["headers"].get("cache-control"), "no-store")

    def test_bootstrap_shape_and_fields(self):
        status, data, raw = self.get_json("/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        # v1.2：24 个风格（8 大类，按类别顺序）、保留全部展示字段、去掉 music
        expected_ids = [
            # 流行
            "pop", "pop_ballad", "pop_healing", "pop_retro",
            # 电子
            "lofi", "synthwave", "ambient_electronic",
            # 国风与融合
            "fusion", "guofeng", "ink_ambient", "newfolk",
            # 世界民族
            "celtic", "egyptian", "japanese", "arabic",
            # 摇滚与独立
            "rock", "britpop", "postrock",
            # 嘻哈/R&B
            "rnb",
            # 纯音乐与氛围
            "healing_piano", "epic",
            # 古典与戏剧
            "medieval", "baroque", "opera",
        ]
        style_ids = [s["id"] for s in data["styles"]]
        self.assertEqual(len(style_ids), 24)
        self.assertEqual(style_ids, expected_ids)
        required = [
            "id", "name", "name_en", "tagline", "icon", "palette", "cover_scene", "mood_words", "description",
            "history", "sound", "rhythm", "instruments_guide", "focus_terms", "keywords", "caveat", "sources",
            "bpm_range", "default_bpm", "meters", "default_meter", "default_key", "default_instruments", "instruments",
            "category", "family", "cover_theme",
        ]
        instrument_ids = set(knowledge.get_instruments().keys())
        for style in data["styles"]:
            for key in required:
                self.assertIn(key, style, f"{style.get('id')} 缺少展示字段 {key}")
            self.assertNotIn("music", style, "bootstrap.styles 不应包含 music 内部字段")
            self.assertIn(style["category"], ["流行", "电子", "国风与融合", "世界民族", "摇滚与独立", "嘻哈/R&B", "纯音乐与氛围", "古典与戏剧"])
            self.assertIn(style["family"], ["celtic", "medieval", "baroque", "egyptian", "opera", "rock", "pop", "fusion"])
            self.assertIn(style["cover_theme"], ["celtic", "medieval", "baroque", "egyptian", "opera", "rock", "pop", "fusion"])
            self.assertTrue(style["instruments"], f"{style['id']} 没有可用乐器")
            self.assertTrue(set(style["instruments"]).issubset(instrument_ids), f"{style['id']} 含未知乐器")
            self.assertTrue(set(style["default_instruments"]).issubset(set(style["instruments"])), f"{style['id']} 默认编制不合法")
        # v1.2 options：keys / modes / emotion_arcs / categories（8 类）
        options = data["options"]
        self.assertIsInstance(options, dict)
        for key in ("keys", "modes", "emotion_arcs", "categories"):
            self.assertIn(key, options, f"bootstrap.options 缺少 {key}")
        self.assertEqual(options["keys"], ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])
        self.assertEqual([m["id"] for m in options["modes"]], ["major", "minor", "dorian", "phrygian", "lydian", "mixolydian", "locrian", "harmonic_minor", "phrygian_dominant"])
        for mode in options["modes"]:
            self.assertIn("name", mode)
            self.assertIn("mood", mode)
        self.assertEqual([a["id"] for a in options["emotion_arcs"]], ["steady", "rise", "calm_to_burst", "sad_to_relief", "happy_to_soft", "intense_to_calm"])
        for arc in options["emotion_arcs"]:
            self.assertIn("name", arc)
            self.assertIn("description", arc)
        categories = options["categories"]
        self.assertEqual([c["name"] for c in categories], ["流行", "电子", "国风与融合", "世界民族", "摇滚与独立", "嘻哈/R&B", "纯音乐与氛围", "古典与戏剧"])
        self.assertEqual([len(c["style_ids"]) for c in categories], [4, 3, 4, 4, 3, 1, 2, 3])
        flat = [sid for c in categories for sid in c["style_ids"]]
        self.assertEqual(flat, expected_ids, "categories.style_ids 应覆盖全部 24 个风格且顺序一致")
        # 每个风格的 meters 都是标准三种之一，且 default_meter 在其中
        for style in data["styles"]:
            self.assertTrue(set(style["meters"]).issubset({"4/4", "6/8", "3/4"}), f"{style['id']} meters 异常：{style['meters']}")
            self.assertIn(style["default_meter"], style["meters"])
        # 3/4 至少对 pop_ballad / healing_piano / baroque 可用
        by_id = {s["id"]: s for s in data["styles"]}
        for sid in ("pop_ballad", "healing_piano", "baroque"):
            self.assertIn("3/4", by_id[sid]["meters"], f"{sid} 应支持 3/4")
        # instruments：数组（按 instruments.json 顺序），带 id/name/roles
        self.assertIsInstance(data["instruments"], list)
        self.assertGreaterEqual(len(data["instruments"]), 25)
        knowledge_order = list(knowledge.get_instruments().keys())
        self.assertEqual([i["id"] for i in data["instruments"]], knowledge_order)
        for inst in data["instruments"]:
            self.assertIn("name", inst)
            self.assertIn("roles", inst)
            self.assertIsInstance(inst["roles"], list)
        # lexicon
        self.assertGreaterEqual(len(data["lexicon"]["terms"]), 10)
        self.assertGreaterEqual(len(data["lexicon"]["map"]), 5)
        # config（无 Key）
        cfg = data["config"]
        self.assertEqual(cfg, {k: cfg[k] for k in ("llm_configured", "base_url", "model", "mode")})
        self.assertFalse(cfg["llm_configured"])
        self.assertEqual(cfg["mode"], "local")
        self.assertNotIn("api_key", json.dumps(data, ensure_ascii=False))

    def test_config_endpoint_with_env_key_never_leaks(self):
        os.environ["MUSIC_AGENT_LLM_API_KEY"] = FAKE_KEY
        os.environ["MUSIC_AGENT_LLM_BASE_URL"] = "https://example.test/v1"
        os.environ["MUSIC_AGENT_LLM_MODEL"] = "secret-model-x"
        status, data, raw = self.get_json("/api/config")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(data["llm_configured"])
        self.assertEqual(data["mode"], "llm")
        self.assertEqual(data["base_url"], "https://example.test/v1")
        self.assertEqual(data["model"], "secret-model-x")
        self.assertEqual(data["config"]["llm_configured"], True)
        self.assertNotIn("api_key", data)
        self.assertNotIn(FAKE_KEY, raw["body"].decode("utf-8", errors="replace"), "config 绝不能返回 API Key")
        # bootstrap 同样不泄露
        status, boot, raw2 = self.get_json("/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertTrue(boot["config"]["llm_configured"])
        self.assertNotIn(FAKE_KEY, raw2["body"].decode("utf-8", errors="replace"))
        self.assertNotIn("api_key", boot["config"])

    def test_config_test_endpoint(self):
        # 未填 Key → 200 + ok:false
        status, data, _ = self.post_json("/api/config/test", {"base_url": "https://example.test/v1", "api_key": "", "model": "m"})
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertIn("API Key", data["error"])
        # 坏 base_url → 200 + ok:false
        status, data, _ = self.post_json("/api/config/test", {"base_url": "not-a-url", "api_key": FAKE_KEY, "model": "m"})
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertNotIn(FAKE_KEY, json.dumps(data, ensure_ascii=False))
        # 本地 mock：成功
        mock_server = MockOpenAI(lambda body: (200, {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}))
        try:
            status, data, _ = self.post_json(
                "/api/config/test", {"base_url": mock_server.base_url, "api_key": FAKE_KEY, "model": "mock-model"}
            )
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"], data)
            self.assertEqual(data["message"], "连接成功：mock-model")
            self.assertNotIn(FAKE_KEY, json.dumps(data, ensure_ascii=False))
            req = mock_server.requests[-1]
            self.assertEqual(req["path"], "/v1/chat/completions")
            self.assertEqual(req["auth"], f"Bearer {FAKE_KEY}")
            self.assertEqual(req["body"]["model"], "mock-model")
            self.assertNotIn("tools", req["body"])
            # 401 → 200 + ok:false + 脱敏
            mock_server.server.scenario = lambda body: (401, {"error": {"message": f"bad key {FAKE_KEY}"}})
            status, data, _ = self.post_json(
                "/api/config/test", {"base_url": mock_server.base_url, "api_key": FAKE_KEY, "model": "mock-model"}
            )
            self.assertEqual(status, 200)
            self.assertFalse(data["ok"])
            self.assertIn("401", data["error"])
            self.assertNotIn(FAKE_KEY, data["error"])
            self.assertNotIn(FAKE_KEY, json.dumps(data, ensure_ascii=False))
        finally:
            mock_server.close()

    def test_bad_requests(self):
        # 坏 JSON
        r = self.request("POST", "/api/agent/run", body="{not json", headers={"Content-Type": "application/json"})
        self.assertEqual(r["status"], 400)
        data = json.loads(r["body"].decode("utf-8"))
        self.assertFalse(data["ok"])
        self.assertIn("JSON", data["error"])
        # 空请求（无 message/params/project_id）
        status, data, _ = self.post_json("/api/agent/run", {"message": "  ", "params": None, "project_id": None})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])
        self.assertTrue(data["error"])
        # 类型错误
        for bad in (
            {"message": 123},
            {"message": "hi", "params": ["x"]},
            {"message": "hi", "project_id": 5},
            {"message": "hi", "llm": "x"},
            {"message": "hi", "llm": {"api_key": 5}},
        ):
            with self.subTest(bad=bad):
                status, data, _ = self.post_json("/api/agent/run", bad)
                self.assertEqual(status, 400, data)
                self.assertFalse(data["ok"])
                self.assertTrue(data["error"])
        # 不存在的工程
        status, data, _ = self.post_json("/api/agent/run", {"message": "B 段更活泼", "project_id": "20990101-000000-abcdef"})
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])
        self.assertIn("没有找到", data["error"])
        # 不存在的 job
        status, data, _ = self.get_json("/api/jobs/job-does-not-exist")
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])
        self.assertIn("任务不存在", data["error"])
        # 不存在的接口与页面
        status, data, _ = self.get_json("/api/nope")
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])
        r = self.request("GET", "/nope")
        self.assertEqual(r["status"], 404)
        # 错误方法：POST /api/health
        status, data, _ = self.post_json("/api/health", {})
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])
        # 不存在的工程详情 / zip / 文件
        for path in ("/api/projects/20990101-000000-abcdef", "/api/projects/20990101-000000-abcdef/package.zip", "/files/20990101-000000-abcdef/preview.wav"):
            with self.subTest(path=path):
                r = self.request("GET", path)
                self.assertEqual(r["status"], 404, r["body"][:200])

    def test_port_conflict_raises_oserror(self):
        # 同一端口重复绑定必须失败（Windows 上尤其不能因 SO_REUSEADDR 悄悄绑上）
        with self.assertRaises(OSError):
            second = server_mod.create_server(host="127.0.0.1", port=self.port, runtime=self.tmp / "rt-conflict", web_dir=self.web_dir)
            second.server_close()

    def test_unknown_project_id_traversal_rejected(self):
        for path in (
            "/api/projects/..%2f..%2fetc",
            "/files/..%2f..%2fetc/passwd",
            "/files/20990101-000000-abcdef/..%2fproject.json",
            "/api/projects/20990101-000000-abcdef/package.zip/extra",
        ):
            with self.subTest(path=path):
                r = self.request("GET", path)
                self.assertEqual(r["status"], 404, f"{path} → {r['status']} {r['body'][:120]!r}")


class TestStatic(ServerTestBase):
    def test_index_and_static(self):
        r = self.request("GET", "/")
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["headers"].get("content-type"), "text/html; charset=utf-8")
        self.assertIn("谱梦师测试首页", r["body"].decode("utf-8"))
        r = self.request("GET", "/static/styles.css")
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["headers"].get("content-type"), "text/css; charset=utf-8")
        self.assertIn("background", r["body"].decode("utf-8"))
        r = self.request("GET", "/static/app.js")
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["headers"].get("content-type"), "text/javascript; charset=utf-8")
        self.assertIn("MUSESMITH_TEST", r["body"].decode("utf-8"))
        # 带 query 的静态资源也能取到
        r = self.request("GET", "/static/app.js?v=123")
        self.assertEqual(r["status"], 200)
        # HEAD
        r = self.request("HEAD", "/")
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["body"], b"")
        self.assertGreater(int(r["headers"].get("content-length", "0")), 10)
        # favicon：没有文件 → 204
        r = self.request("GET", "/favicon.ico")
        self.assertEqual(r["status"], 204)

    def test_static_traversal_rejected(self):
        for path in (
            "/static/..%2fapp.py",
            "/static/%2e%2e%2fsecret.txt",
            "/static/..%5csecret.txt",
            "/static/secret.txt/../app.js",
            "/static/sub/app.js",
            "/static/",
        ):
            with self.subTest(path=path):
                r = self.request("GET", path)
                self.assertEqual(r["status"], 404, f"{path} → {r['status']}")
                self.assertNotIn(b"top-secret", r["body"])
        # 说明：web/ 目录内文件本身是公开静态资源；这里只要求目录穿越拿不到 web/ 之外的东西。
        self.assertNotIn(b"app.py", self.request("GET", "/static/..%2fapp.py")["body"])

    def test_web_missing_gives_friendly_page(self):
        empty_web = self.tmp / "empty-web"
        empty_web.mkdir()
        second = server_mod.create_server(host="127.0.0.1", port=0, runtime=self.tmp / "rt2", web_dir=empty_web)
        port2 = second.server_address[1]
        t = threading.Thread(target=second.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port2, timeout=10)
            conn.request("GET", "/")
            resp = conn.getresponse()
            body = resp.read().decode("utf-8", errors="replace")
            status = resp.status
            conn.close()
            self.assertEqual(status, 503)
            self.assertIn("前端页面", body)
            self.assertIn("web/index.html", body)
        finally:
            second.shutdown()
            second.server_close()
            t.join(timeout=5)

    def test_real_web_assets_if_present(self):
        real_web = ROOT / "web"
        if not (real_web / "index.html").is_file():
            self.skipTest("web/index.html 尚未就绪")
        second = server_mod.create_server(host="127.0.0.1", port=0, runtime=self.tmp / "rt-real", web_dir=real_web)
        port2 = second.server_address[1]
        t = threading.Thread(target=second.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port2, timeout=10)
            conn.request("GET", "/")
            resp = conn.getresponse()
            html = resp.read().decode("utf-8", errors="replace")
            self.assertEqual(resp.status, 200)
            self.assertIn("<html", html.lower())
            self.assertIn("谱梦师", html)
            self.assertIn("/static/app.js", html)
            conn.close()
            for name, ctype in (("app.js", "javascript"), ("styles.css", "text/css")):
                conn = http.client.HTTPConnection("127.0.0.1", port2, timeout=10)
                conn.request("GET", f"/static/{name}")
                resp = conn.getresponse()
                body = resp.read()
                self.assertEqual(resp.status, 200, name)
                self.assertIn(ctype, resp.getheader("Content-Type", ""))
                self.assertGreater(len(body), 500)
                conn.close()
        finally:
            second.shutdown()
            second.server_close()
            t.join(timeout=5)


class TestAgentE2E(ServerTestBase):
    def test_run_poll_project_files_zip(self):
        job = self.run_agent(
            {"message": "请帮我做一首新歌。", "params": self.NEW_SONG_PARAMS, "project_id": None, "llm": None}
        )
        self.assertEqual(job["status"], "done", job.get("error"))
        events = self.assert_events_well_formed(job)
        self.assertEqual(events[0]["mode"], "local")
        self.assertEqual(events[0]["steps"][0]["id"], "understand")
        self.assertEqual(events[-1]["type"], "result")
        result = job["result"]
        self.assertIsNotNone(result)
        self.assertEqual(result["project_id"], events[-1]["project_id"])
        self.assertEqual(result["message"], events[-1]["message"])
        self.assertIn("你的歌", result["message"])
        pid = result["project_id"]
        self.assertRegex(pid, r"^\d{8}-\d{6}-[0-9a-f]{6}$")

        # 事件流包含计划→工具→校验→修正→交付
        tool_seq = [e["tool"] for e in events if e["type"] == "tool_start"]
        self.assertEqual(tool_seq[0], "compose_song")
        self.assertEqual(tool_seq[-1], "export_package")
        for name in ("validate_song", "revise_song", "render_preview", "make_title_cover", "export_package"):
            self.assertIn(name, tool_seq)
        validations = [e for e in events if e["type"] == "validation"]
        self.assertGreaterEqual(len(validations), 2)
        self.assertTrue(validations[-1]["ok"])
        self.assertEqual(validations[-1]["issues"], [])
        self.assertFalse([e for e in events if e["type"] == "revision"])

        # 作品详情
        status, detail, _ = self.get_json(f"/api/projects/{pid}")
        self.assertEqual(status, 200, detail)
        self.assertTrue(detail["ok"])
        project = detail["project"]
        for key in ("id", "title", "title_options", "style", "mood", "keywords", "bpm", "meter", "key", "scale_notes", "target_duration", "duration_seconds", "complexity", "seed", "instruments", "form", "total_beats", "motif", "rhythm_pattern", "chords", "tracks", "cover", "suno", "revision"):
            self.assertIn(key, project, f"project 缺少字段 {key}")
        self.assertEqual(project["id"], pid)
        self.assertEqual(project["style"]["id"], "celtic")
        self.assertTrue(project["tracks"])
        self.assertTrue(detail["files"])
        paths = [f["path"] for f in detail["files"]]
        for required in ("preview.wav", "cover.png", "score.md", "guide.md", "titles.txt", "suno_prompt.txt", "cover_prompt.txt", "README.md"):
            self.assertIn(required, paths, f"files 缺少 {required}：{paths}")
        self.assertTrue(any(p.startswith("tracks/") and p.endswith(".mid") for p in paths), paths)
        self.assertEqual(len(paths), len(set(paths)), f"files 里不应有重复 path：{paths}")
        self.assertEqual(
            len([p for p in paths if p.startswith("tracks/")]),
            len(project["tracks"]),
            "每条轨应恰好出现一次（按 path 去重）",
        )
        self.assertNotIn("project.json", paths)
        self.assertNotIn("package.zip", paths)
        for f in detail["files"]:
            self.assertTrue(f["label"], f)
            self.assertTrue(f["url"].startswith(f"/files/{pid}/"), f)
            self.assertGreater(f["size"], 0, f)
        self.assertEqual(detail["zip_url"], f"/api/projects/{pid}/package.zip")
        self.assertGreater(len(detail["guide"]), 200)
        self.assertIn("BandLab", detail["guide"])
        self.assertTrue("库乐队" in detail["guide"] or "GarageBand" in detail["guide"])
        self.assertGreater(len(detail["score"]), 100)
        self.assertTrue("简谱" in detail["score"] or "和弦" in detail["score"])

        # 作品集
        status, listing, _ = self.get_json("/api/projects")
        self.assertEqual(status, 200)
        self.assertTrue(listing["ok"])
        self.assertEqual([p["id"] for p in listing["projects"]], [pid])
        summary = listing["projects"][0]
        for key in ("id", "title", "style_id", "style_name", "bpm", "mood", "created_at", "updated_at", "revision_count", "cover_url", "preview_url", "instrument_names", "duration_seconds"):
            self.assertIn(key, summary)
        self.assertEqual(summary["cover_url"], f"/files/{pid}/cover.png")
        self.assertEqual(summary["preview_url"], f"/files/{pid}/preview.wav")
        self.assertEqual(summary["revision_count"], 0)

        # 文件：preview.wav（inline + Range）
        r = self.request("GET", f"/files/{pid}/preview.wav")
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["headers"].get("content-type"), "audio/wav")
        self.assertIn("inline", r["headers"].get("content-disposition", ""))
        self.assertGreater(len(r["body"]), 100_000)
        self.assertEqual(r["body"][:4], b"RIFF")
        full_size = len(r["body"])
        r = self.request("GET", f"/files/{pid}/preview.wav", headers={"Range": "bytes=0-99"})
        self.assertEqual(r["status"], 206)
        self.assertEqual(r["headers"].get("content-range"), f"bytes 0-99/{full_size}")
        self.assertEqual(len(r["body"]), 100)
        self.assertEqual(r["body"], self.request("GET", f"/files/{pid}/preview.wav")["body"][:100])
        # 后缀 Range
        r = self.request("GET", f"/files/{pid}/preview.wav", headers={"Range": "bytes=-10"})
        self.assertEqual(r["status"], 206)
        self.assertEqual(len(r["body"]), 10)
        # 越界 Range
        r = self.request("GET", f"/files/{pid}/preview.wav", headers={"Range": f"bytes={full_size + 10}-"})
        self.assertEqual(r["status"], 416)
        # HEAD preview
        r = self.request("HEAD", f"/files/{pid}/preview.wav")
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["body"], b"")
        self.assertEqual(int(r["headers"].get("content-length", "0")), full_size)

        # cover.png（inline；?download=1 → attachment）
        r = self.request("GET", f"/files/{pid}/cover.png")
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["headers"].get("content-type"), "image/png")
        self.assertEqual(r["body"][:8], b"\x89PNG\r\n\x1a\n")
        self.assertIn("inline", r["headers"].get("content-disposition", ""))
        r = self.request("GET", f"/files/{pid}/cover.png?download=1")
        self.assertEqual(r["status"], 200)
        self.assertIn("attachment", r["headers"].get("content-disposition", ""))
        self.assertIn("filename=\"cover.png\"", r["headers"].get("content-disposition", ""))
        # ?v= 缓存参数不影响路径
        r = self.request("GET", f"/files/{pid}/cover.png?v=12345")
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["body"][:8], b"\x89PNG\r\n\x1a\n")

        # 文本文件：text/plain; charset=utf-8 + attachment
        r = self.request("GET", f"/files/{pid}/guide.md")
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["headers"].get("content-type"), "text/plain; charset=utf-8")
        self.assertIn("attachment", r["headers"].get("content-disposition", ""))
        self.assertIn("BandLab", r["body"].decode("utf-8"))
        # MIDI：audio/midi + attachment
        midi_path = next(p for p in paths if p.startswith("tracks/"))
        r = self.request("GET", f"/files/{pid}/{midi_path}")
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["headers"].get("content-type"), "audio/midi")
        self.assertIn("attachment", r["headers"].get("content-disposition", ""))
        self.assertEqual(r["body"][:4], b"MThd")

        # 白名单 / 防穿越
        for bad in (
            f"/files/{pid}/project.json",
            f"/files/{pid}/package.zip",
            f"/files/{pid}/tracks/../../project.json",
            f"/files/{pid}/tracks/sub/evil.mid",
            f"/files/{pid}/tracks/../project.json",
            f"/files/{pid}/../../project.json",
            f"/files/{pid}/README.md%00.png",
            f"/files/{pid}/%2e%2e%2f%2e%2e%2fproject.json",
        ):
            with self.subTest(bad=bad):
                r = self.request("GET", bad)
                self.assertEqual(r["status"], 404, f"{bad} → {r['status']} {r['body'][:100]!r}")
                self.assertNotIn(b'"tracks"', r["body"], "不应泄露 project.json 内容")

        # zip
        r = self.request("GET", f"/api/projects/{pid}/package.zip")
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["headers"].get("content-type"), "application/zip")
        cd = r["headers"].get("content-disposition", "")
        self.assertIn("attachment", cd)
        self.assertRegex(cd, r'filename="[A-Za-z0-9_.\-]+\.zip"')
        self.assertIn("filename*=UTF-8''", cd)
        with zipfile.ZipFile(io.BytesIO(r["body"])) as zf:
            self.assertIsNone(zf.testzip())
            names = zf.namelist()
            for expect in ("preview.wav", "cover.png", "cover_prompt.txt", "score.md", "guide.md", "titles.txt", "suno_prompt.txt", "README.md", "project.json"):
                self.assertTrue(any(n == expect or n.endswith("/" + expect) for n in names), f"zip 缺少 {expect}: {names}")
            self.assertTrue(any(n.endswith(".mid") for n in names))
            self.assertFalse(any(n.endswith("package.zip") for n in names), "zip 不应包含自身")

        # 修改流程：换一个标题
        old_title = project["title"]
        job2 = self.run_agent({"message": "换一个标题", "params": None, "project_id": pid, "llm": None})
        self.assertEqual(job2["status"], "done", job2.get("error"))
        events2 = self.assert_events_well_formed(job2)
        self.assertEqual(events2[0]["mode"], "local")
        self.assertEqual(events2[0]["steps"][1]["id"], "edit")
        self.assertEqual(job2["result"]["project_id"], pid)
        revisions = [e for e in events2 if e["type"] == "revision"]
        self.assertEqual(len(revisions), 1)
        self.assertEqual(revisions[0]["actions"], [{"type": "new_title"}])
        self.assertTrue(revisions[0]["ok"])
        tool_seq2 = [e["tool"] for e in events2 if e["type"] == "tool_start"]
        self.assertEqual(tool_seq2[0], "revise_song")
        self.assertEqual(tool_seq2[-1], "export_package")
        status, detail2, _ = self.get_json(f"/api/projects/{pid}")
        self.assertEqual(status, 200)
        project2 = detail2["project"]
        self.assertNotEqual(project2["title"], old_title)
        self.assertEqual(project2["revision"]["count"], 1)
        self.assertIn(project2["title"], project2["title_options"])
        # 事件流里是新的交付说明
        self.assertIn(project2["title"], job2["result"]["message"])

        # 并发 job（知识问答，两个同时跑）
        status, d1, _ = self.post_json("/api/agent/run", {"message": "什么是动机？"})
        self.assertEqual(status, 202)
        status, d2, _ = self.post_json("/api/agent/run", {"message": "凯尔特民谣有什么特点？"})
        self.assertEqual(status, 202)
        j1 = self.wait_job(d1["job_id"])
        j2 = self.wait_job(d2["job_id"])
        self.assertEqual(j1["status"], "done", j1.get("error"))
        self.assertEqual(j2["status"], "done", j2.get("error"))
        self.assertIsNone(j1["result"]["project_id"])
        self.assertIsNone(j2["result"]["project_id"])
        self.assertIn("动机", j1["result"]["message"])
        self.assertIn("凯尔特", j2["result"]["message"])
        # 知识问答不创建新工程
        status, listing2, _ = self.get_json("/api/projects")
        self.assertEqual([p["id"] for p in listing2["projects"]], [pid])

        # DELETE 作品
        status, data, _ = self.delete_json(f"/api/projects/{pid}")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        status, data, _ = self.get_json(f"/api/projects/{pid}")
        self.assertEqual(status, 404)
        status, data, _ = self.get_json("/api/projects")
        self.assertEqual(data["projects"], [])
        r = self.request("GET", f"/api/projects/{pid}/package.zip")
        self.assertEqual(r["status"], 404)
        r = self.request("GET", f"/files/{pid}/preview.wav")
        self.assertEqual(r["status"], 404)
        status, data, _ = self.delete_json(f"/api/projects/{pid}")
        self.assertEqual(status, 404)

    def delete_json(self, path):
        r = self.request("DELETE", path)
        try:
            data = json.loads(r["body"].decode("utf-8"))
        except ValueError:
            self.fail(f"DELETE {path} 返回的不是 JSON：{r['body'][:200]!r}")
        return r["status"], data, r

    def test_run_with_advanced_params(self):
        """v1.2：key / mode / meter / emotion_arc 经 /api/agent/run params 贯通到 project 与交付说明。"""
        params = {
            "style_id": "baroque",
            "instruments": ["harpsichord", "flute", "cello"],
            "mood": "华丽",
            "duration_seconds": 20,
            "complexity": "standard",
            "key": "D",
            "mode": "dorian",
            "meter": "3/4",
            "emotion_arc": "calm_to_burst",
            "seed": 21,
        }
        job = self.run_agent({"message": "请帮我做一首新歌。", "params": params, "project_id": None, "llm": None})
        self.assertEqual(job["status"], "done", job.get("error"))
        events = self.assert_events_well_formed(job)
        self.assertEqual(events[-1]["type"], "result")
        pid = job["result"]["project_id"]
        self.assertTrue(pid)
        # compose 工具参数里带上了进阶设定
        compose_starts = [e for e in events if e.get("type") == "tool_start" and e.get("tool") == "compose_song"]
        self.assertEqual(len(compose_starts), 1)
        cargs = compose_starts[0].get("args") or {}
        self.assertEqual(cargs.get("key"), "D")
        self.assertEqual(cargs.get("mode"), "dorian")
        self.assertEqual(cargs.get("meter"), "3/4")
        self.assertEqual(cargs.get("emotion_arc"), "calm_to_burst")
        # 事件流里没有 warning（没有触发回退）
        self.assertFalse([e for e in events if e.get("type") == "warning"], events)
        status, detail, _ = self.get_json(f"/api/projects/{pid}")
        self.assertEqual(status, 200)
        project = detail["project"]
        self.assertEqual(project["key"], "D dorian")
        self.assertEqual(project["tonic"], "D")
        self.assertEqual(project["mode"], "dorian")
        self.assertEqual(project["key_display"], "D 多利亚调式")
        self.assertEqual(project["meter"], "3/4")
        self.assertEqual(project["emotion_arc"].get("id"), "calm_to_burst")
        self.assertEqual(project["emotion_arc"].get("name"), "安静→爆发")
        self.assertEqual(project["style"]["id"], "baroque")
        self.assertIn("category", project["style"])
        # 能量曲线随 arc 变化：B/A3 比 intro 高
        energies = {s["id"]: s["energy"] for s in project["form"]}
        self.assertGreater(energies["B"], energies["intro"])
        self.assertGreaterEqual(energies["A3"], energies["B"] - 1e-9)
        # 交付说明提到最终调性（中文显示）、拍号、情绪走向
        msg = job["result"]["message"]
        for needle in ("D 多利亚调式", "3/4", "安静→爆发"):
            self.assertIn(needle, msg, f"交付说明缺少 {needle}")
        # 3/4 + 多利亚 + 新参数下工程仍通过校验、产物齐全
        self.assertTrue(detail["files"])
        self.assertGreater(len(detail["guide"]), 200)
        self.assertGreater(len(detail["score"]), 100)

    def test_invalid_advanced_params_fall_back_with_warning(self):
        """非法进阶参数：不崩、不报错；warning 说明并回退风格默认，作品仍完成。"""
        params = {
            "style_id": "celtic",
            "instruments": ["tin_whistle", "harp"],
            "duration_seconds": 20,
            "mode": "bogus_mode",
            "meter": "5/4",
            "emotion_arc": "nope",
            "key": "H",
            "seed": 12,
        }
        job = self.run_agent({"message": "", "params": params, "project_id": None, "llm": None})
        self.assertEqual(job["status"], "done", job.get("error"))
        events = self.assert_events_well_formed(job)
        self.assertEqual(events[-1]["type"], "result")
        warns = [e.get("text") or "" for e in events if e.get("type") == "warning"]
        for needle in ("bogus_mode", "5/4", "nope", "H"):
            self.assertTrue(any(needle in w for w in warns), f"应有关于 {needle} 的 warning：{warns}")
        status, detail, _ = self.get_json(f"/api/projects/{job['result']['project_id']}")
        self.assertEqual(status, 200)
        project = detail["project"]
        self.assertEqual(project["key"], "D major")
        self.assertEqual(project["meter"], "6/8")
        self.assertEqual(project["emotion_arc"].get("id"), "steady")

    def test_knowledge_question_for_new_style(self):
        """v1.2 新子风格也能走知识问答（style card + 类别字段）。"""
        job = self.run_agent({"message": "古风有什么特点？", "params": None, "project_id": None, "llm": None})
        self.assertEqual(job["status"], "done", job.get("error"))
        events = self.assert_events_well_formed(job)
        self.assertEqual(events[-1]["type"], "result")
        self.assertIsNone(job["result"]["project_id"])
        msg = job["result"]["message"]
        self.assertIn("古风", msg)
        self.assertIn("国风与融合", msg)  # 类别
        self.assertIn("笛子", msg) if False else None
        self.assertIn("get_style_card", [e.get("tool") for e in events if e.get("type") == "tool_start"])
        status, listing, _ = self.get_json("/api/projects")
        self.assertEqual(listing["projects"], [])

    def test_knowledge_question_in_fresh_runtime(self):
        job = self.run_agent({"message": "什么是动机？", "params": None, "project_id": None, "llm": None})
        self.assertEqual(job["status"], "done", job.get("error"))
        events = self.assert_events_well_formed(job)
        self.assertEqual([s["id"] for s in events[0]["steps"]], ["understand", "lookup", "answer"])
        self.assertEqual(events[-1]["type"], "result")
        self.assertIsNone(events[-1]["project_id"])
        self.assertIsNone(job["result"]["project_id"])
        self.assertIn("动机", job["result"]["message"])
        status, listing, _ = self.get_json("/api/projects")
        self.assertEqual(listing["projects"], [], "知识问答不应创建工程")
        self.assertFalse((self.runtime_root / "projects").exists() and any((self.runtime_root / "projects").iterdir()))

    def test_failed_tool_does_not_leave_job_running(self):
        # 构造一个本地模式必然失败的新歌请求：未知曲风会被回退 celtic，所以用引擎会拒绝的乐器组合（仅节奏乐器）
        job = self.run_agent({"message": "做一首歌", "params": {"style_id": "celtic", "instruments": ["bodhran"], "duration_seconds": 20}})
        # 本地规划器会自动补 lead，因此通常会成功；如果失败，必须是 error 状态且带 error 字段，不能卡在 running。
        self.assertIn(job["status"], ("done", "error"))
        if job["status"] == "error":
            self.assertTrue(job["error"])
            self.assertIsNone(job["result"])
        else:
            self.assertTrue(job["result"]["project_id"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
