"""大模型相关测试（不联网）：

1) llm.py：配置解析 / 脱敏 / urllib 客户端（用本地 HTTP mock 验证请求信封、tool_calls 解析、错误脱敏、test_connection）。
2) llm_agent.py + runtime：用 FakeClient 注入脚本，测试 tool-calling 循环、工具参数、护栏补齐、
   失败回退本地、知识问答、修改流程等（工具本身走真实 music/audio 模块，不 mock 作曲/音频）。

运行：$PY -m unittest tests.test_agent_llm -v
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent import config  # noqa: E402
from music_agent.agent import intent, prompts, runtime  # noqa: E402
from music_agent.agent.llm import (  # noqa: E402
    LLMClient,
    LLMError,
    redact,
    resolve_llm_config,
    test_llm_connection,
)
from music_agent.store import ProjectStore  # noqa: E402

FAKE_KEY = "sk-test-secret-99887766"


def _make_temp_dir(prefix: str) -> Path:
    """在系统临时目录下建一个普通目录。

    说明：不用 tempfile.mkdtemp / TemporaryDirectory —— 在部分受限 Windows 沙箱里，
    mkdtemp 创建的目录 ACL 会导致清理时 PermissionError；os.makedirs + shutil.rmtree 正常。
    """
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

ENV_KEYS = [
    "MUSIC_AGENT_LLM_API_KEY",
    "MUSIC_AGENT_LLM_BASE_URL",
    "MUSIC_AGENT_LLM_MODEL",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_MODEL",
]


# ---------------------------------------------------------------------------
# 本地 OpenAI 兼容 mock 服务
# ---------------------------------------------------------------------------

class _MockHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # noqa: D401
        return

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            body = {}
        self.server.requests.append(  # type: ignore[attr-defined]
            {"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body}
        )
        status, payload = self.server.scenario(self.path, body)  # type: ignore[attr-defined]
        if isinstance(payload, (bytes, bytearray)):
            data = bytes(payload)
            ctype = "text/plain; charset=utf-8"
        else:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            ctype = "application/json; charset=utf-8"
        self.send_response(int(status))
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True


class MockLLMServer:
    def __init__(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _MockHandler)
        self.server.requests = []  # type: ignore[attr-defined]
        self.server.scenario = lambda path, body: (200, {"choices": [{"message": {"role": "assistant", "content": "ok"}}]})  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}/v1"

    def set_scenario(self, fn):
        self.server.scenario = fn  # type: ignore[attr-defined]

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


def _completion(content="", tool_calls=None):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"id": "chatcmpl-test", "object": "chat.completion", "model": "mock-model", "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if tool_calls else "stop"}]}


def _raw_tool_call(name, arguments, call_id="call_1"):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


# ---------------------------------------------------------------------------
# 配置解析 / 脱敏
# ---------------------------------------------------------------------------

class TestResolveConfig(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ENV_KEYS:
            os.environ.pop(k, None)
        self._patch = mock.patch.object(config, "load_dotenv", lambda *a, **k: None)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_no_key_returns_none(self):
        self.assertIsNone(resolve_llm_config(None))
        self.assertIsNone(resolve_llm_config({}))
        self.assertIsNone(resolve_llm_config({"base_url": "https://x.test/v1", "model": "m"}))

    def test_env_config(self):
        os.environ["MUSIC_AGENT_LLM_API_KEY"] = "env-key"
        os.environ["MUSIC_AGENT_LLM_BASE_URL"] = "https://example.test/v1/"
        os.environ["MUSIC_AGENT_LLM_MODEL"] = "env-model"
        cfg = resolve_llm_config(None)
        self.assertEqual(cfg["api_key"], "env-key")
        self.assertEqual(cfg["base_url"], "https://example.test/v1")  # 去掉末尾 /
        self.assertEqual(cfg["model"], "env-model")

    def test_openai_fallback(self):
        os.environ["OPENAI_API_KEY"] = "openai-key"
        os.environ["OPENAI_BASE_URL"] = "https://openai.test/v1"
        os.environ["OPENAI_MODEL"] = "gpt-x"
        cfg = resolve_llm_config(None)
        self.assertEqual(cfg, {"api_key": "openai-key", "base_url": "https://openai.test/v1", "model": "gpt-x"})

    def test_music_agent_vars_win_over_openai(self):
        os.environ["OPENAI_API_KEY"] = "openai-key"
        os.environ["MUSIC_AGENT_LLM_API_KEY"] = "agent-key"
        self.assertEqual(resolve_llm_config(None)["api_key"], "agent-key")

    def test_request_override_wins(self):
        os.environ["MUSIC_AGENT_LLM_API_KEY"] = "env-key"
        os.environ["MUSIC_AGENT_LLM_BASE_URL"] = "https://env.test/v1"
        os.environ["MUSIC_AGENT_LLM_MODEL"] = "env-model"
        cfg = resolve_llm_config({"api_key": "req-key", "base_url": "https://req.test/v1/", "model": "req-model"})
        self.assertEqual(cfg, {"api_key": "req-key", "base_url": "https://req.test/v1", "model": "req-model"})
        # 只给 key 时，base/model 回退环境
        cfg2 = resolve_llm_config({"api_key": "req-key"})
        self.assertEqual(cfg2["base_url"], "https://env.test/v1")
        self.assertEqual(cfg2["model"], "env-model")

    def test_request_key_without_env(self):
        cfg = resolve_llm_config({"api_key": "req-key", "base_url": "https://req.test/v1", "model": "m1"})
        self.assertEqual(cfg["api_key"], "req-key")
        # 默认 base_url / model
        cfg2 = resolve_llm_config({"api_key": "req-key"})
        self.assertEqual(cfg2["base_url"], config.DEFAULT_LLM_BASE_URL)
        self.assertEqual(cfg2["model"], config.DEFAULT_LLM_MODEL)

    def test_test_llm_connection_input_errors(self):
        r = test_llm_connection("", "", "")
        self.assertFalse(r["ok"])
        self.assertIn("API Key", r["error"])
        r2 = test_llm_connection("ftp://bad", "some-key", "m")
        self.assertFalse(r2["ok"])
        self.assertNotIn("some-key", json.dumps(r2, ensure_ascii=False))


class TestRedact(unittest.TestCase):
    def test_redact_patterns(self):
        text = "Authorization: Bearer sk-abcdef1234567890 and key api_key=sk-zzzzzzzz9999"
        out = redact(text, "sk-abcdef1234567890")
        self.assertNotIn("sk-abcdef1234567890", out)
        self.assertNotIn("sk-zzzzzzzz9999", out)
        self.assertIn("***", out)

    def test_redact_exact_key_even_without_sk_prefix(self):
        out = redact("bad key KEY-12345 used", "KEY-12345")
        self.assertNotIn("KEY-12345", out)


# ---------------------------------------------------------------------------
# urllib 客户端（本地 mock HTTP）
# ---------------------------------------------------------------------------

class TestLLMClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mock = MockLLMServer()

    @classmethod
    def tearDownClass(cls):
        cls.mock.close()

    def setUp(self):
        self.mock.requests.clear()
        self.mock.set_scenario(lambda path, body: (200, _completion("hello")))

    def _client(self, **kw):
        return LLMClient(self.mock.base_url, kw.get("api_key", FAKE_KEY), kw.get("model", "mock-model"), timeout=kw.get("timeout", 10))

    def test_request_envelope_and_tool_calls_parsing(self):
        self.mock.set_scenario(
            lambda path, body: (
                200,
                _completion(
                    "先看看风格卡",
                    [_raw_tool_call("get_style_card", '{"style_id": "celtic"}', "call_a")],
                ),
            )
        )
        client = self._client()
        result = client.chat(
            [{"role": "user", "content": "hi"}],
            tools=[{"type": "function", "function": {"name": "get_style_card", "parameters": {"type": "object", "properties": {}}}}],
            tool_choice="auto",
        )
        # 请求信封
        req = self.mock.requests[-1]
        self.assertEqual(req["path"], "/v1/chat/completions")
        self.assertEqual(req["headers"].get("authorization"), f"Bearer {FAKE_KEY}")
        self.assertIn("application/json", req["headers"].get("content-type", ""))
        self.assertEqual(req["body"]["model"], "mock-model")
        self.assertEqual(req["body"]["tool_choice"], "auto")
        self.assertEqual(req["body"]["messages"][0]["content"], "hi")
        self.assertEqual(req["body"]["tools"][0]["function"]["name"], "get_style_card")
        # 响应解析
        self.assertEqual(result["content"], "先看看风格卡")
        self.assertEqual(len(result["tool_calls"]), 1)
        tc = result["tool_calls"][0]
        self.assertEqual(tc["name"], "get_style_card")
        self.assertEqual(tc["arguments"], {"style_id": "celtic"})
        self.assertIsNone(tc["arguments_error"])
        self.assertEqual(tc["id"], "call_a")

    def test_malformed_tool_arguments_tolerated(self):
        self.mock.set_scenario(
            lambda path, body: (
                200,
                _completion("", [_raw_tool_call("compose_song", '{"style_id": "celtic"', "call_bad")]),
            )
        )
        result = self._client().chat([{"role": "user", "content": "x"}], tools=[{"type": "function", "function": {"name": "compose_song", "parameters": {}}}])
        tc = result["tool_calls"][0]
        self.assertEqual(tc["name"], "compose_song")
        self.assertEqual(tc["arguments"], {})
        self.assertIsNotNone(tc["arguments_error"])
        self.assertIn("JSON", tc["arguments_error"])

    def test_json_array_arguments_marked_error(self):
        self.mock.set_scenario(lambda path, body: (200, _completion("", [_raw_tool_call("revise_song", "[1,2]", "c")])))
        result = self._client().chat([{"role": "user", "content": "x"}], tools=[{"type": "function", "function": {"name": "revise_song", "parameters": {}}}])
        self.assertIsNotNone(result["tool_calls"][0]["arguments_error"])
        self.assertEqual(result["tool_calls"][0]["arguments"], {})

    def test_content_list_segments(self):
        self.mock.set_scenario(
            lambda path, body: (200, {"choices": [{"message": {"role": "assistant", "content": [{"type": "text", "text": "你"}, {"type": "text", "text": "好"}]}}]})
        )
        result = self._client().chat([{"role": "user", "content": "x"}])
        self.assertEqual(result["content"], "你好")

    def test_http_401_error_redacts_key(self):
        def scenario(path, body):
            return 401, {"error": {"message": f"Incorrect API key provided: {FAKE_KEY}. You can find your API key at ..."}}

        self.mock.set_scenario(scenario)
        with self.assertRaises(LLMError) as ctx:
            self._client().chat([{"role": "user", "content": "x"}])
        msg = str(ctx.exception)
        self.assertIn("401", msg)
        self.assertIn("认证失败", msg)
        self.assertNotIn(FAKE_KEY, msg)

    def test_http_404_and_body_echo_key_redacted(self):
        def scenario(path, body):
            return 404, {"error": "model not found; auth used: Bearer " + FAKE_KEY}

        self.mock.set_scenario(scenario)
        with self.assertRaises(LLMError) as ctx:
            self._client().chat([{"role": "user", "content": "x"}])
        msg = str(ctx.exception)
        self.assertIn("404", msg)
        self.assertNotIn(FAKE_KEY, msg)

    def test_invalid_json_response(self):
        self.mock.set_scenario(lambda path, body: (200, b"<html>not json</html>"))
        with self.assertRaises(LLMError) as ctx:
            self._client().chat([{"role": "user", "content": "x"}])
        self.assertIn("JSON", str(ctx.exception))

    def test_missing_choices(self):
        self.mock.set_scenario(lambda path, body: (200, {"error": {"message": "bad model"}}))
        with self.assertRaises(LLMError) as ctx:
            self._client().chat([{"role": "user", "content": "x"}])
        self.assertIn("bad model", str(ctx.exception))

    def test_test_connection_success(self):
        self.mock.set_scenario(lambda path, body: (200, _completion("ok")))
        r = self._client().test_connection()
        self.assertTrue(r["ok"])
        self.assertEqual(r["message"], "连接成功：mock-model")
        body = self.mock.requests[-1]["body"]
        self.assertNotIn("tools", body)
        self.assertEqual(body["messages"][-1]["role"], "user")

    def test_test_connection_failure_redacts_key(self):
        def scenario(path, body):
            return 401, {"error": {"message": f"bad key {FAKE_KEY}"}}

        self.mock.set_scenario(scenario)
        r = self._client().test_connection()
        self.assertFalse(r["ok"])
        self.assertIn("401", r["error"])
        self.assertNotIn(FAKE_KEY, r["error"])

    def test_connection_refused(self):
        # 申请一个空闲端口后立刻释放，再连它 → 连接被拒绝（不会真的发请求）
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        client = LLMClient(f"http://127.0.0.1:{port}/v1", FAKE_KEY, "m", timeout=3)
        r = client.test_connection()
        self.assertFalse(r["ok"])
        self.assertNotIn(FAKE_KEY, r["error"])
        self.assertTrue(r["error"])

    def test_invalid_base_url(self):
        client = LLMClient("not-a-url", FAKE_KEY, "m")
        with self.assertRaises(LLMError) as ctx:
            client.chat([{"role": "user", "content": "x"}])
        self.assertIn("base_url", str(ctx.exception))


# ---------------------------------------------------------------------------
# FakeClient + 护栏 / 回退测试（真实工具链）
# ---------------------------------------------------------------------------

def _tool_call(name, args=None, call_id=None, arguments_error=None, raw=None):
    return {
        "id": call_id or f"call_{name}",
        "type": "function",
        "name": name,
        "arguments": args or {},
        "arguments_raw": raw,
        "arguments_error": arguments_error,
    }


def _call(*tool_calls, content=""):
    return {"content": content, "tool_calls": list(tool_calls)}


def _say(text):
    return {"content": text, "tool_calls": []}


class FakeClient:
    """按脚本依次返回响应；元素可为 dict 或 callable(messages) -> dict；也可为异常实例。"""

    def __init__(self, steps, api_key="sk-fake-llm-key-000"):
        self.steps = list(steps)
        self.api_key = api_key
        self.calls: list[dict] = []

    def chat(self, messages, tools=None, tool_choice=None, **kwargs):
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools, "tool_choice": tool_choice})
        if not self.steps:
            raise AssertionError("FakeClient 的脚本响应已用完（模型被调用了太多次）")
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        if callable(step):
            step = step(messages)
        return {
            "content": step.get("content", ""),
            "tool_calls": list(step.get("tool_calls") or []),
            "finish_reason": "tool_calls" if step.get("tool_calls") else "stop",
        }


def _last_tool(messages):
    """返回 (name, result_dict)：最近一次 tool 消息。"""
    for msg in reversed(messages):
        if msg.get("role") == "tool":
            try:
                data = json.loads(msg.get("content") or "{}")
            except ValueError:
                data = {}
            return msg.get("name"), data if isinstance(data, dict) else {}
    return None, {}


def _event_types(events):
    return [e.get("type") for e in events]


def _tool_sequence(events):
    return [e.get("tool") for e in events if e.get("type") == "tool_start"]


class _AgentTestBase(unittest.TestCase):
    def setUp(self):
        self.runtime_root = _make_temp_dir("musicsmith-llm-")
        self.store = ProjectStore(self.runtime_root)
        self.events: list[dict] = []

    def tearDown(self):
        _cleanup_dir(self.runtime_root)

    def emit(self, event):
        self.events.append(event)

    def run_llm(self, message, params=None, project_id=None, steps=None, client=None, **kw):
        self.events = []
        client = client or FakeClient(steps or [])
        result = runtime.run_agent(
            message,
            params,
            project_id,
            None,
            self.store,
            self.emit,
            llm_client=client,
            **kw,
        )
        return result, client

    def assert_terminal(self):
        self.assertTrue(self.events, "没有任何事件")
        self.assertEqual(self.events[0].get("type"), "plan", "第一个事件必须是 plan")
        self.assertIn(self.events[-1].get("type"), ("result", "error"), "最后一个事件必须是 result/error")
        # 每个 tool_start 都要有 tool_end
        starts = [e.get("tool") for e in self.events if e.get("type") == "tool_start"]
        ends = [e.get("tool") for e in self.events if e.get("type") == "tool_end"]
        self.assertEqual(starts, ends, "tool_start / tool_end 必须成对")

    def project_files(self, pid):
        d = self.store.dir(pid)
        return {
            "preview": (d / "preview.wav").is_file(),
            "cover": (d / "cover.png").is_file(),
            "zip": (d / "package.zip").is_file(),
            "guide": (d / "guide.md").is_file(),
            "score": (d / "score.md").is_file(),
            "tracks": len(list((d / "tracks").glob("*.mid"))) if (d / "tracks").is_dir() else 0,
        }


class TestLLMNewSong(_AgentTestBase):
    def _base_params(self):
        return {
            "style_id": "celtic",
            "instruments": ["tin_whistle", "harp"],
            "mood": "雨夜、温暖",
            "duration_seconds": 20,
            "complexity": "simple",
            # v1.2 进阶设定：经 UI 参数 → user 消息 → compose_song 工具 → project 贯通
            "mode": "dorian",
            "emotion_arc": "calm_to_burst",
        }

    def test_tool_loop_happy_path(self):
        final_text = "好了，歌已经做好并打包，亮点是… 想继续改可以说「B 段更活泼一点」。"

        # 动态脚本：validate 有 issues 才 fix，否则直接 render；对真实引擎的初稿状态保持鲁棒。
        def driver(messages):
            names = [m.get("name") for m in messages if m.get("role") == "tool"]
            _last_name, last = _last_tool(messages)
            if not names:
                return _call(
                    _tool_call(
                        "compose_song",
                        {
                            "style_id": "celtic",
                            "instruments": ["tin_whistle", "harp"],
                            "mood": "雨夜、温暖",
                            "duration_seconds": 20,
                            "complexity": "simple",
                            "mode": "dorian",
                            "emotion_arc": "calm_to_burst",
                            "seed": 20261218,
                        },
                    ),
                    content="好的，先把曲式和动机写出来。",
                )
            if names[-1] == "compose_song":
                return _call(_tool_call("validate_song"))
            if names[-1] == "validate_song":
                issues = (last.get("data") or {}).get("issues") or []
                if issues:
                    return _call(_tool_call("revise_song", {"actions": [{"type": "fix_issues"}]}))
                return _call(_tool_call("render_preview"))
            if names[-1] == "revise_song":
                return _call(_tool_call("validate_song"))
            if names[-1] == "render_preview":
                return _call(_tool_call("make_title_cover"))
            if names[-1] == "make_title_cover":
                return _call(_tool_call("export_package"))
            return _say(final_text)

        client = FakeClient([driver] * 12)
        result, client = self.run_llm("做一首雨夜凯尔特民谣", self._base_params(), None, client=client)
        self.assert_terminal()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mode"], "llm")
        self.assertIsNotNone(result["project_id"])
        self.assertEqual(self.events[-1]["type"], "result")
        self.assertEqual(result["message"], self.events[-1]["message"])
        self.assertEqual(result["message"], final_text)

        seq = _tool_sequence(self.events)
        self.assertEqual(seq[0], "compose_song")
        self.assertIn("validate_song", seq)
        self.assertIn("render_preview", seq)
        self.assertIn("make_title_cover", seq)
        self.assertIn("export_package", seq)
        self.assertEqual(seq[-1], "export_package")
        # 没有护栏 warning
        self.assertFalse([e for e in self.events if e.get("type") == "warning"], "模型自己走完流程时不应有 warning")
        # 校验事件存在
        validations = [e for e in self.events if e.get("type") == "validation"]
        self.assertGreaterEqual(len(validations), 2)
        self.assertTrue(validations[-1]["ok"])
        self.assertEqual(validations[-1]["attempt"], len(validations))
        # 至少一轮验证发现问题→修复→通过（真实引擎 draft 模式应带强拍提醒）
        if any(not v["ok"] for v in validations):
            first_bad = next(i for i, v in enumerate(validations) if not v["ok"])
            self.assertTrue(any(v["ok"] for v in validations[first_bad + 1:]))
            tool_ends = [e for e in self.events if e.get("type") == "tool_end" and e.get("tool") == "revise_song"]
            self.assertTrue(any("修正" in (e.get("summary") or "") or "修" in (e.get("summary") or "") for e in tool_ends))
        # 初始请求带上了 UI 参数
        first_user = client.calls[0]["messages"][1]["content"]
        self.assertIn("celtic", first_user)
        self.assertIn("tin_whistle", first_user)
        self.assertIn("雨夜、温暖", first_user)
        # v1.2 进阶参数也进入 user 消息，并由模型传给 compose_song
        self.assertIn("dorian", first_user)
        self.assertIn("calm_to_burst", first_user)
        compose_start = next(e for e in self.events if e.get("type") == "tool_start" and e.get("tool") == "compose_song")
        self.assertEqual(compose_start["args"].get("mode"), "dorian")
        self.assertEqual(compose_start["args"].get("emotion_arc"), "calm_to_burst")
        # 工具 schema 已发送
        self.assertIsNotNone(client.calls[0]["tools"])
        self.assertIn("compose_song", [t["function"]["name"] for t in client.calls[0]["tools"]])
        # 产物
        files = self.project_files(result["project_id"])
        self.assertTrue(files["preview"])
        self.assertTrue(files["cover"])
        self.assertTrue(files["zip"])
        self.assertTrue(files["guide"])
        self.assertTrue(files["score"])
        self.assertGreaterEqual(files["tracks"], 2)
        project = self.store.load(result["project_id"])
        self.assertTrue(project["title"])
        self.assertEqual(project["style"]["id"], "celtic")
        self.assertEqual(project["instruments"][0]["id"], "tin_whistle")
        self.assertEqual(project["revision"]["count"], 0, "新歌流程的自动修复不计入用户修改次数")
        # v1.2：调式/情绪走向真的应用到工程
        self.assertEqual(project["key"], "D dorian")
        self.assertEqual(project["mode"], "dorian")
        self.assertEqual(project["tonic"], "D")
        self.assertEqual(project["key_display"], "D 多利亚调式")
        self.assertEqual((project["emotion_arc"] or {}).get("id"), "calm_to_burst")
        self.assertEqual((project["emotion_arc"] or {}).get("name"), "安静→爆发")
        # 事件顺序：plan → narration → tool_start...
        self.assertEqual(self.events[0]["mode"], "llm")
        self.assertEqual(self.events[0]["steps"][0]["id"], "understand")
        self.assertTrue(any(e.get("type") == "narration" for e in self.events))

    def test_guardrail_autocompletes_when_model_stops_early(self):
        steps = [
            _call(
                _tool_call(
                    "compose_song",
                    {"style_id": "celtic", "instruments": ["tin_whistle", "harp"], "duration_seconds": 20, "seed": 7},
                )
            ),
            _call(_tool_call("validate_song")),
            _say("做好了，快去下载吧！"),
        ]
        result, client = self.run_llm("做一首凯尔特", {"style_id": "celtic", "instruments": ["tin_whistle", "harp"], "duration_seconds": 20}, None, steps=steps)
        self.assert_terminal()
        self.assertTrue(result["ok"], result)
        self.assertNotEqual(result["message"], "做好了，快去下载吧！", "漏步骤时不能用模型的原话当交付说明")
        self.assertIn("做好了", result["message"])
        self.assertIn("制作包", result["message"])
        warns = [e for e in self.events if e.get("type") == "warning"]
        self.assertTrue(any("自动补齐" in (w.get("text") or "") for w in warns), f"应发护栏 warning：{warns}")
        seq = _tool_sequence(self.events)
        self.assertIn("render_preview", seq)
        self.assertIn("make_title_cover", seq)
        self.assertIn("export_package", seq)
        files = self.project_files(result["project_id"])
        self.assertTrue(all([files["preview"], files["cover"], files["zip"], files["guide"], files["score"]]))
        self.assertGreaterEqual(files["tracks"], 1)
        # 护栏补齐后 revision.count 仍为 0（fix_issues 不算用户修改）
        self.assertEqual(self.store.load(result["project_id"])["revision"]["count"], 0)

    def test_model_returns_text_without_tools_falls_back_to_local(self):
        steps = [_say("好的，马上为你作曲！")]
        result, client = self.run_llm("做一首凯尔特民谣", self._base_params(), None, steps=steps)
        self.assert_terminal()
        self.assertTrue(result["ok"], result)
        warns = [e for e in self.events if e.get("type") == "warning"]
        self.assertTrue(any("已切换本地规划模式" in (w.get("text") or "") for w in warns), warns)
        # 回退后由本地规划器完成：有工具调用、有产物
        seq = _tool_sequence(self.events)
        self.assertIn("compose_song", seq)
        self.assertIn("export_package", seq)
        self.assertTrue(self.project_files(result["project_id"])["zip"])
        self.assertEqual(len(self.store.list()), 1, "只应留下一个完整工程")
        self.assertEqual(result["mode"], "local")

    def test_llm_error_falls_back_and_redacts_key(self):
        err = LLMError(f"大模型接口调用失败（HTTP 401）：认证失败；接口返回：{FAKE_KEY}")
        client = FakeClient([err], api_key=FAKE_KEY)
        result, client = self.run_llm("做一首凯尔特民谣", self._base_params(), None, client=client)
        self.assert_terminal()
        self.assertTrue(result["ok"])
        warnings = [e for e in self.events if e.get("type") == "warning"]
        self.assertTrue(any("已切换本地规划模式" in (w.get("text") or "") for w in warnings))
        self.assertNotIn(FAKE_KEY, json.dumps(self.events, ensure_ascii=False), "任何事件都不能泄露 API Key")
        self.assertTrue(self.project_files(result["project_id"])["zip"])
        self.assertEqual(result["mode"], "local")

    def test_llm_error_on_knowledge_falls_back_to_local_answer(self):
        client = FakeClient([LLMError("大模型接口连接失败：超时")])
        result, client = self.run_llm("什么是动机？", None, None, client=client)
        self.assert_terminal()
        self.assertTrue(result["ok"])
        self.assertIsNone(result["project_id"])
        self.assertIn("动机", result["message"])
        self.assertTrue(any("已切换本地规划模式" in (e.get("text") or "") for e in self.events if e.get("type") == "warning"))
        self.assertEqual(self.store.list(), [], "知识问答不应创建工程")

    def test_invalid_tool_args_are_passed_back_to_model(self):
        # 第一轮参数不合法（arguments_error）→ 工具不执行，错误回填给模型；第二轮改成合法参数继续。
        malformed = _call(
            _tool_call("compose_song", {}, arguments_error="arguments 不是合法的 JSON", raw='{"style_id": "celtic"')
        )
        valid = _call(
            _tool_call(
                "compose_song",
                {"style_id": "celtic", "instruments": ["tin_whistle", "harp"], "duration_seconds": 20, "seed": 3},
            )
        )

        def driver(messages):
            tool_msgs = [m for m in messages if m.get("role") == "tool"]
            if not tool_msgs:
                return malformed
            last_content = tool_msgs[-1].get("content") or ""
            if "不是合法的 JSON" in last_content:
                return valid
            last_name = tool_msgs[-1].get("name")
            if last_name == "compose_song":
                return _call(_tool_call("validate_song"))
            if last_name == "validate_song":
                # 直接结束，交给护栏补齐后续步骤
                return _say("初稿写好了。")
            return _say("好的")

        client = FakeClient([driver] * 10)
        result, client = self.run_llm("做一首凯尔特", {"style_id": "celtic", "instruments": ["tin_whistle", "harp"], "duration_seconds": 20}, None, client=client)
        self.assert_terminal()
        self.assertTrue(result["ok"], result)
        # 第一次 tool_end 是失败（参数不是合法 JSON）
        tool_ends = [e for e in self.events if e.get("type") == "tool_end"]
        self.assertFalse(tool_ends[0]["ok"])
        self.assertIn("JSON", tool_ends[0]["summary"])
        # 模型收到的 tool 消息里有错误说明
        second_call_messages = client.calls[1]["messages"]
        tool_msgs = [m for m in second_call_messages if m.get("role") == "tool"]
        self.assertTrue(tool_msgs)
        self.assertIn("不是合法的 JSON", tool_msgs[-1]["content"])
        # 最终有产物（护栏补齐了渲染/封面/打包）
        self.assertTrue(self.project_files(result["project_id"])["zip"])
        seq = _tool_sequence(self.events)
        self.assertEqual(seq[0], "compose_song")
        self.assertIn("export_package", seq)


class TestLLMKnowledge(_AgentTestBase):
    def test_pure_knowledge_returns_text_and_creates_no_project(self):
        steps = [_say("动机是 2–5 个音组成的记忆点，像一句话的开头。在 MuseSmith 里，Agent 先写一个 2 小节动机，再把它发展成整首歌。")]
        result, client = self.run_llm("什么是动机？", None, None, steps=steps)
        self.assert_terminal()
        self.assertTrue(result["ok"])
        self.assertIsNone(result["project_id"])
        self.assertEqual(result["mode"], "llm")
        self.assertIn("动机", result["message"])
        self.assertEqual(self.events[-1]["type"], "result")
        self.assertIsNone(self.events[-1]["project_id"])
        self.assertEqual(self.events[-1].get("answer"), result["message"])
        self.assertEqual(self.store.list(), [])
        # 计划是知识问答的三步
        self.assertEqual([s["id"] for s in self.events[0]["steps"]], ["understand", "lookup", "answer"])
        # 模型拿到了工具和知识问答提示
        self.assertIn("知识问答", client.calls[0]["messages"][1]["content"])
        self.assertEqual(len(client.calls), 1)

    def test_knowledge_may_call_style_card_tool(self):
        steps = [
            _call(_tool_call("get_style_card", {"style_id": "celtic"})),
            _say("凯尔特民谣的特点是锡笛与竖琴的对话，常用 6/8 拍。"),
        ]
        result, client = self.run_llm("凯尔特民谣有什么特点？", None, None, steps=steps)
        self.assert_terminal()
        self.assertTrue(result["ok"])
        self.assertIsNone(result["project_id"])
        self.assertEqual(_tool_sequence(self.events), ["get_style_card"])
        self.assertEqual(self.store.list(), [])
        # 工具结果回填给了模型
        tool_msgs = [m for m in client.calls[1]["messages"] if m.get("role") == "tool"]
        self.assertTrue(tool_msgs)
        self.assertIn("凯尔特", tool_msgs[-1]["content"])

    def test_knowledge_for_new_style_uses_style_card(self):
        # v1.2 新子风格（lofi）也能走知识问答 + get_style_card（带 category）
        steps = [
            _call(_tool_call("get_style_card", {"style_id": "lofi"})),
            _say("Lofi 低保真是松弛、温暖、带一点黑胶颗粒感的风格……"),
        ]
        result, client = self.run_llm("lofi 是什么风格？", None, None, steps=steps)
        self.assert_terminal()
        self.assertTrue(result["ok"])
        self.assertIsNone(result["project_id"])
        self.assertEqual(_tool_sequence(self.events), ["get_style_card"])
        self.assertEqual(self.store.list(), [])
        tool_msgs = [m for m in client.calls[1]["messages"] if m.get("role") == "tool"]
        self.assertTrue(tool_msgs)
        self.assertIn("Lofi", tool_msgs[-1]["content"])
        self.assertIn("电子", tool_msgs[-1]["content"], "风格卡应带 category 字段")


class TestLLMModify(_AgentTestBase):
    def _make_project(self):
        # 直接用本地规划器生成基线工程（不联网）
        self.events = []
        result = runtime.run_agent(
            "做一首凯尔特",
            {"style_id": "celtic", "instruments": ["tin_whistle", "harp"], "duration_seconds": 20, "seed": 20261218},
            None,
            None,
            self.store,
            self.emit,
            force_local=True,
        )
        self.assertTrue(result["ok"], result)
        self.events = []
        return result["project_id"]

    def test_modify_tool_loop(self):
        pid = self._make_project()
        before = self.store.load(pid)
        revision_before = before["revision"]["count"]

        def driver(messages):
            names = [m.get("name") for m in messages if m.get("role") == "tool"]
            last_name, last = _last_tool(messages)
            if not names:
                return _call(
                    _tool_call("revise_song", {"actions": [{"type": "set_bpm", "value": 104}, {"type": "add_instrument", "instrument_id": "fiddle"}]}),
                    content="好的，加快一点速度，再加一把小提琴。",
                )
            if names[-1] == "revise_song":
                return _call(_tool_call("validate_song"))
            if names[-1] == "validate_song":
                issues = (last.get("data") or {}).get("issues") or []
                if issues:
                    return _call(_tool_call("revise_song", {"actions": [{"type": "fix_issues"}]}))
                return _call(_tool_call("render_preview"))
            if names[-1] == "render_preview":
                return _call(_tool_call("make_title_cover"))
            if names[-1] == "make_title_cover":
                return _call(_tool_call("export_package"))
            return _say("改好了！速度提到 104 BPM，并加入小提琴，试听和制作包都已更新。")

        client = FakeClient([driver] * 15)
        result, client = self.run_llm("节奏快一点，再加一把小提琴", None, pid, client=client)
        self.assert_terminal()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["project_id"], pid)
        self.assertEqual(result["message"], self.events[-1]["message"])
        self.assertIn("改好了", result["message"])
        project = self.store.load(pid)
        self.assertEqual(project["bpm"], 104)
        ids = [i["id"] for i in project["instruments"]]
        self.assertIn("fiddle", ids)
        self.assertGreater(project["revision"]["count"], revision_before)
        # revision 事件：用户修改（set_bpm + add_instrument）发了 1 次；fix_issues 不发
        revisions = [e for e in self.events if e.get("type") == "revision"]
        self.assertEqual(len(revisions), 1, revisions)
        self.assertEqual({a["type"] for a in revisions[0]["actions"]}, {"set_bpm", "add_instrument"})
        self.assertTrue(revisions[0]["ok"])
        # 修改流程工具顺序
        seq = _tool_sequence(self.events)
        self.assertEqual(seq[0], "revise_song")
        self.assertEqual(seq[-1], "export_package")
        self.assertIn("validate_song", seq)
        self.assertIn("render_preview", seq)
        self.assertIn("make_title_cover", seq)
        # 用户消息与会话里带当前工程摘要
        user_msg = client.calls[0]["messages"][1]["content"]
        self.assertIn("当前工程", user_msg)
        self.assertIn(pid, user_msg)
        self.assertIn("锡笛", user_msg)
        self.assertFalse([e for e in self.events if e.get("type") == "warning"], "模型完整走完时不应有 warning")
        # 文件已更新
        files = self.project_files(pid)
        self.assertTrue(files["zip"] and files["preview"] and files["cover"])
        self.assertEqual(self.events[0]["steps"][0]["id"], "understand")
        self.assertEqual(self.events[0]["steps"][1]["id"], "edit")

    def test_modify_guardrail_when_model_stops_after_revise(self):
        pid = self._make_project()
        steps = [
            _call(_tool_call("revise_song", {"actions": [{"type": "set_bpm", "value": 88}]})),
            _say("改好了！"),
        ]
        result, client = self.run_llm("慢一点", None, pid, steps=steps)
        self.assert_terminal()
        self.assertTrue(result["ok"], result)
        self.assertNotEqual(result["message"], "改好了！")
        self.assertIn("88 BPM", result["message"])
        warns = [e for e in self.events if e.get("type") == "warning"]
        self.assertTrue(any("自动补齐" in (w.get("text") or "") for w in warns), warns)
        seq = _tool_sequence(self.events)
        self.assertIn("validate_song", seq)
        self.assertIn("render_preview", seq)
        self.assertIn("make_title_cover", seq)
        self.assertIn("export_package", seq)
        self.assertEqual(self.store.load(pid)["bpm"], 88)
        self.assertTrue(self.project_files(pid)["zip"])
        revisions = [e for e in self.events if e.get("type") == "revision"]
        self.assertEqual(len(revisions), 1)
        self.assertEqual(revisions[0]["actions"], [{"type": "set_bpm", "value": 88}])

    def test_modify_model_noop_falls_back_to_local(self):
        pid = self._make_project()
        before = self.store.load(pid)
        steps = [_say("好的，我把 B 段改得更活泼了！")]
        result, client = self.run_llm("B 段更活泼一点", None, pid, steps=steps)
        self.assert_terminal()
        self.assertTrue(result["ok"], result)
        warns = [e for e in self.events if e.get("type") == "warning"]
        self.assertTrue(any("已切换本地规划模式" in (w.get("text") or "") for w in warns), warns)
        after = self.store.load(pid)
        b_before = next(s["energy"] for s in before["form"] if s["id"] == "B")
        b_after = next(s["energy"] for s in after["form"] if s["id"] == "B")
        self.assertGreater(b_after, b_before)
        self.assertGreater(after["revision"]["count"], before["revision"]["count"])
        revisions = [e for e in self.events if e.get("type") == "revision"]
        self.assertEqual(len(revisions), 1)
        self.assertTrue(any(a.get("type") == "set_energy" and a.get("section") == "B" for a in revisions[0]["actions"]))
        self.assertEqual(result["mode"], "local")
        self.assertTrue(self.project_files(pid)["zip"])

    def test_modify_knowledge_question_keeps_project_untouched(self):
        pid = self._make_project()
        before = self.store.load(pid)
        steps = [_say("B 段就是副歌/高潮段，换和声、换音区，把能量推到高点。")]
        result, client = self.run_llm("B 段是什么？", None, pid, steps=steps)
        self.assert_terminal()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["project_id"], pid)
        self.assertIn("副歌", result["message"])
        self.assertFalse([e for e in self.events if e.get("type") == "tool_start"], "问知识不应调用修改工具")
        after = self.store.load(pid)
        self.assertEqual(after["revision"]["count"], before["revision"]["count"])
        self.assertEqual(after["title"], before["title"])
        self.assertEqual(after["updated_at"], before["updated_at"])

    def test_modify_nonexistent_project_errors(self):
        result = runtime.run_agent("B 段更活泼", None, "20990101-000000-abcdef", None, self.store, self.emit)
        self.assertEqual(self.events[-1].get("type"), "error")
        self.assertFalse(result["ok"])
        self.assertIn("没有找到作品", self.events[-1]["message"])


class TestPromptsAndSchemas(unittest.TestCase):
    def test_tool_schemas_match_tools(self):
        from music_agent.agent import tools

        names = [t["function"]["name"] for t in prompts.TOOLS]
        self.assertEqual(sorted(names), sorted(tools.TOOLS.keys()))
        for t in prompts.TOOLS:
            fn = t["function"]
            self.assertEqual(t["type"], "function")
            self.assertEqual(fn["parameters"]["type"], "object")
            self.assertIn("description", fn)
            self.assertTrue(fn["description"])
        compose = next(t["function"] for t in prompts.TOOLS if t["function"]["name"] == "compose_song")
        self.assertIn("style_id", compose["parameters"]["required"])
        for key in (
            "instruments", "mood", "duration_seconds", "complexity", "bpm", "title", "seed",
            # v1.2 进阶参数
            "key", "mode", "meter", "emotion_arc",
        ):
            self.assertIn(key, compose["parameters"]["properties"], f"compose_song schema 缺少 {key}")
        props = compose["parameters"]["properties"]
        # 曲风枚举来自 knowledge 的 24 个 id（不再是旧 8 个）
        self.assertEqual(len(props["style_id"]["enum"]), 24)
        for sid in ("pop", "lofi", "guofeng", "japanese", "arabic", "epic", "healing_piano", "baroque", "celtic"):
            self.assertIn(sid, props["style_id"]["enum"])
        self.assertIn("dorian", props["mode"]["enum"])
        self.assertIn("phrygian_dominant", props["mode"]["enum"])
        self.assertIn("auto", props["mode"]["enum"])
        self.assertIn("calm_to_burst", props["emotion_arc"]["enum"])
        self.assertIn("auto", props["emotion_arc"]["enum"])
        self.assertEqual(props["meter"]["enum"], ["auto", "4/4", "6/8", "3/4"])
        for key in ("key", "mode", "meter", "emotion_arc"):
            self.assertIn("description", props[key])
            self.assertTrue(props[key]["description"])
        revise = next(t["function"] for t in prompts.TOOLS if t["function"]["name"] == "revise_song")
        self.assertIn("actions", revise["parameters"]["required"])
        item = revise["parameters"]["properties"]["actions"]["items"]
        self.assertIn("fix_issues", item["properties"]["type"]["enum"])
        for action in ("set_energy", "add_instrument", "replace_lead", "new_title", "set_complexity", "regenerate_all", "fix_issues"):
            self.assertIn(action, item["properties"]["type"]["enum"])

    def test_system_prompt_contains_workflow_and_data(self):
        text = prompts.build_system_prompt(None)
        for key in (
            "谱梦师", "compose_song", "validate_song", "fix_issues", "regenerate_all", "render_preview",
            "make_title_cover", "export_package", "celtic", "baroque", "tin_whistle", "fiddle", "BandLab", "库乐队",
            # v1.2：24 风格 + 进阶选项
            "guofeng", "lofi", "japanese", "epic", "healing_piano", "dorian", "phrygian_dominant",
            "calm_to_burst", "emotion_arc", "3/4", "可用拍号",
        ):
            self.assertIn(key, text, f"系统提示词缺少 {key}")
        self.assertIn("知识问答", text)
        self.assertIn("情绪走向", text)
        user = prompts.build_user_message(
            "做一首凯尔特",
            {
                "style_id": "celtic",
                "instruments": ["tin_whistle"],
                "duration_seconds": 45,
                "key": "D",
                "mode": "dorian",
                "meter": "auto",
                "emotion_arc": "rise",
            },
            None,
        )
        self.assertIn("做一首凯尔特", user)
        self.assertIn("celtic", user)
        self.assertIn("45", user)
        self.assertIn("dorian", user)
        self.assertIn("emotion_arc", user)
        self.assertIn("rise", user)
        self.assertNotIn("meter：auto", user, "auto 值不应作为已选参数出现")


if __name__ == "__main__":
    unittest.main(verbosity=2)
