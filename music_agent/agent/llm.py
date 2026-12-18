"""OpenAI 兼容 Chat Completions 客户端（纯 urllib，无第三方依赖）。

契约要点（docs/CONTRACT.md §6.4）：
- 配置优先级：请求体 llm（仅本次请求）> 环境变量/.env 的 MUSIC_AGENT_LLM_* > OPENAI_* > 默认值
  （base_url=https://api.openai.com/v1，model=gpt-4o-mini）。
- POST {base_url}/chat/completions，header Authorization: Bearer <key>、Content-Type: application/json。
- 支持 tools / tool_choice:"auto" / messages；超时 60s；解析 choices[0].message 的 content 与 tool_calls
  （arguments 是 JSON 字符串，需容错）。
- **任何错误信息都不得包含 API Key**：统一走 redact()，并额外清洗 sk-… / Bearer … 形态。
- test_connection()：极短请求，超时 20s；失败信息同样脱敏。
"""
from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import urlparse

from .. import config

DEFAULT_TIMEOUT = 60.0
TEST_TIMEOUT = 20.0


class LLMError(Exception):
    """大模型调用失败（消息为中文、已脱敏，可安全展示给用户）。"""


def _clean(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def redact(text, api_key: str = "") -> str:
    """从错误/日志文本中清除 API Key（含 sk-…、Bearer … 形态）。"""
    if not isinstance(text, str):
        text = str(text)
    if api_key:
        text = text.replace(api_key, "***")
    text = re.sub(r"sk-[A-Za-z0-9_\-]{6,}", "sk-***", text)
    text = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{4,}", r"\1***", text)
    text = re.sub(r"(?i)((?:api[_-]?key|authorization)[\"'\s:=]+)[^\s\"',}]+", r"\1***", text)
    return text


def resolve_llm_config(override: dict | None = None) -> dict | None:
    """解析本次请求实际使用的 LLM 配置；没有可用 API Key 时返回 None。

    返回 {"api_key","base_url","model"}（api_key 只留在服务端内存，绝不返回前端/写日志）。
    请求 override 的字段逐项覆盖环境变量/.env。
    """
    env_cfg = config.env_llm_config()  # 内部会 load_dotenv()，并返回默认 base_url/model
    override = override if isinstance(override, dict) else {}
    api_key = _clean(override.get("api_key")) or _clean(env_cfg.get("api_key"))
    if not api_key:
        return None
    base_url = (_clean(override.get("base_url")) or _clean(env_cfg.get("base_url")) or config.DEFAULT_LLM_BASE_URL).rstrip("/")
    model = _clean(override.get("model")) or _clean(env_cfg.get("model")) or config.DEFAULT_LLM_MODEL
    return {"api_key": api_key, "base_url": base_url, "model": model}


def validate_base_url(base_url: str) -> str | None:
    """校验 base_url；合法返回 None，否则返回中文错误。"""
    value = _clean(base_url)
    if not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "接口地址（base_url）需要是 http:// 或 https:// 开头的完整地址，例如 https://api.openai.com/v1。"
    return None


class LLMClient:
    """最小可用的 OpenAI 兼容客户端。线程安全（每次请求独立）。"""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = DEFAULT_TIMEOUT):
        self.base_url = (_clean(base_url) or config.DEFAULT_LLM_BASE_URL).rstrip("/")
        self.api_key = _clean(api_key)
        self.model = _clean(model) or config.DEFAULT_LLM_MODEL
        self.timeout = float(timeout)

    # ---------- 请求 ----------
    def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        temperature: float = 0.3,
        max_tokens: int | None = None,
        timeout: float | None = None,
    ) -> dict:
        """发送一次对话请求；返回 {"content": str, "tool_calls": [...], "finish_reason": ...}。"""
        if not self.api_key:
            raise LLMError("没有配置 API Key，无法调用大模型。")
        err = validate_base_url(self.base_url)
        if err:
            raise LLMError(err)
        payload: dict = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=data,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "MuseSmith/1.0 (+https://localhost)",
            },
            method="POST",
        )
        wait = float(timeout) if timeout else self.timeout
        try:
            with urllib.request.urlopen(req, timeout=wait) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read()
            except Exception:  # noqa: BLE001
                pass
            raise LLMError(self._http_error_message(exc.code, body)) from None
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise LLMError("大模型接口响应超时，请稍后重试或检查网络与接口地址。") from None
            reason_text = redact(str(reason), self.api_key)[:200]
            raise LLMError(f"大模型接口连接失败：{reason_text}。请检查网络与 base_url 是否正确。") from None
        except (TimeoutError, socket.timeout):
            raise LLMError("大模型接口响应超时，请稍后重试或检查网络与接口地址。") from None
        except OSError as exc:
            raise LLMError(redact(f"大模型接口连接失败：{exc}。请检查网络与 base_url 是否正确。", self.api_key)) from None

        try:
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            raise LLMError("大模型接口返回的不是合法 JSON，请确认 base_url 指向 OpenAI 兼容接口（通常以 /v1 结尾）。") from None
        return self._parse_response(parsed)

    def _http_error_message(self, code: int, body: bytes) -> str:
        text = ""
        try:
            payload = json.loads((body or b"").decode("utf-8", errors="replace"))
            if isinstance(payload, dict):
                err = payload.get("error")
                if isinstance(err, dict):
                    text = str(err.get("message") or err.get("code") or "")
                elif err:
                    text = str(err)
                else:
                    text = str(payload.get("message") or payload.get("detail") or "")
        except Exception:  # noqa: BLE001
            text = (body or b"").decode("utf-8", errors="replace")
        text = redact(text.strip(), self.api_key).replace("\n", " ")[:240]
        hints = {
            400: "请求参数有误（可能是模型名不对，或该接口不支持 tools 调用）",
            401: "认证失败，请检查 API Key 是否正确或已过期",
            403: "没有权限，请检查 Key 的权限或该模型是否可用",
            404: "接口地址或模型不存在，请检查 base_url 与 model",
            408: "请求超时，请稍后重试",
            413: "请求内容过长，请减少上下文后重试",
            422: "请求参数无法处理，请检查模型名与参数",
            429: "请求太频繁或额度不足，请稍后再试",
            500: "服务端错误，请稍后再试",
            502: "网关错误，请稍后再试",
            503: "服务暂时不可用，请稍后再试",
            504: "网关超时，请稍后再试",
        }
        hint = hints.get(code, "请检查接口地址、API Key 与模型名")
        msg = f"大模型接口调用失败（HTTP {code}）：{hint}"
        if text:
            msg += f"；接口返回：{text}"
        return redact(msg, self.api_key)

    def _parse_response(self, data) -> dict:
        if not isinstance(data, dict):
            raise LLMError("大模型接口返回格式异常（不是 JSON 对象）。")
        if data.get("error"):
            err = data["error"]
            if isinstance(err, dict):
                emsg = str(err.get("message") or err.get("code") or "")
            else:
                emsg = str(err)
            raise LLMError(redact(f"大模型接口返回错误：{emsg[:300]}", self.api_key))
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMError("大模型接口没有返回 choices，请检查模型名与接口兼容性。")
        choice = choices[0] if isinstance(choices[0], dict) else {}
        message = choice.get("message")
        if not isinstance(message, dict):
            raise LLMError("大模型接口返回格式异常（缺少 message）。")

        content = message.get("content")
        if isinstance(content, list):  # 某些兼容接口把 content 分段返回
            parts = []
            for part in content:
                if isinstance(part, dict):
                    parts.append(str(part.get("text") or part.get("content") or ""))
                elif isinstance(part, str):
                    parts.append(part)
            content = "".join(parts)
        content = str(content) if content is not None else ""

        tool_calls: list[dict] = []
        raw_calls = message.get("tool_calls")
        if isinstance(raw_calls, list):
            for index, raw in enumerate(raw_calls):
                if not isinstance(raw, dict):
                    continue
                fn = raw.get("function") if isinstance(raw.get("function"), dict) else {}
                name = str(fn.get("name") or "").strip()
                raw_args = fn.get("arguments")
                args: dict = {}
                args_error = None
                if raw_args is None or raw_args == "":
                    args = {}
                elif isinstance(raw_args, dict):
                    args = raw_args
                elif isinstance(raw_args, str):
                    text = raw_args.strip()
                    if text:
                        try:
                            parsed_args = json.loads(text)
                        except ValueError:
                            parsed_args = None
                            args_error = "arguments 不是合法的 JSON"
                        if isinstance(parsed_args, dict):
                            args = parsed_args
                        elif parsed_args is not None:
                            args_error = "arguments 需要是 JSON 对象"
                else:
                    args_error = "arguments 类型不受支持"
                tool_calls.append(
                    {
                        "id": str(raw.get("id") or f"call_{index + 1}"),
                        "type": "function",
                        "name": name,
                        "arguments": args,
                        "arguments_raw": raw_args if isinstance(raw_args, str) else None,
                        "arguments_error": args_error,
                    }
                )
        return {
            "content": content,
            "tool_calls": tool_calls,
            "finish_reason": choice.get("finish_reason"),
            "model": data.get("model") or self.model,
            "usage": data.get("usage") if isinstance(data.get("usage"), dict) else None,
        }

    # ---------- 连接测试 ----------
    def test_connection(self) -> dict:
        """发一条极短请求测试连通性；返回 {"ok": True, "message": "连接成功：<model>"} 或 {"ok": False, "error": "..."}。"""
        try:
            result = self.chat(
                messages=[
                    {"role": "system", "content": "你是一个连接测试助手。"},
                    {"role": "user", "content": "请只回复：ok"},
                ],
                temperature=0.0,
                max_tokens=8,
                timeout=TEST_TIMEOUT,
            )
        except LLMError as exc:
            return {"ok": False, "error": redact(str(exc), self.api_key)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": redact(f"连接测试失败：{type(exc).__name__}: {exc}", self.api_key)}
        reply = (result.get("content") or "").strip()
        if not reply and not result.get("tool_calls"):
            # 有些推理模型 max_tokens 太小时只返回空 content；能拿到 200 响应即视为连通。
            reply = ""
        return {"ok": True, "message": f"连接成功：{self.model}", "model": self.model}


def build_client(resolved: dict | None, timeout: float = DEFAULT_TIMEOUT) -> LLMClient | None:
    """由 resolve_llm_config 的结果构造客户端；没有 key 返回 None。"""
    if not resolved or not resolved.get("api_key"):
        return None
    return LLMClient(resolved.get("base_url", ""), resolved.get("api_key", ""), resolved.get("model", ""), timeout=timeout)


def test_llm_connection(base_url: str = "", api_key: str = "", model: str = "") -> dict:
    """给 /api/config/test 用：校验输入 → 发极短请求 → 返回统一结果（不含 Key）。"""
    key = _clean(api_key)
    base = _clean(base_url) or config.DEFAULT_LLM_BASE_URL
    model_name = _clean(model) or config.DEFAULT_LLM_MODEL
    if not key:
        return {"ok": False, "error": "请先填写 API Key。"}
    err = validate_base_url(base)
    if err:
        return {"ok": False, "error": err}
    client = LLMClient(base, key, model_name, timeout=TEST_TIMEOUT)
    return client.test_connection()
