"""Agent 运行时：run_agent —— 路由、计划事件、模式选择、LLM 失败回退、异常兜底。

对外唯一入口：
    run_agent(message, params, project_id, llm_config, store, emit) -> {"ok", "project_id", "message", "mode"}

事件流（docs/CONTRACT.md §6.2）：
    第一个事件一定是 plan（含 steps 与 mode）；之后是 narration / tool_start / tool_end /
    validation / revision / warning；最后一个事件一定是 result（成功）或 error（失败）。
- 本地模式：直接交给 local_planner。
- 大模型模式（请求 override 或环境/.env 配了 Key，或测试注入 client）：
  交给 llm_agent；若接口调用失败 / 模型没按要求完成 → emit warning 后回退本地规划器，
  保证用户仍能拿到完整作品；新歌回退时清理模型留下的半成品工程。
"""
from __future__ import annotations

import traceback

from . import intent
from .intent import looks_like_knowledge_question
from .llm import LLMError, build_client, resolve_llm_config
from .llm_agent import LLMAgentError, run_llm_agent
from .local_planner import run_local_planner

PLAN_STEPS = {
    "new": [
        ("understand", "理解你的想法"),
        ("compose", "定曲式、写动机"),
        ("validate", "乐理校验与修正"),
        ("render", "渲染试听与分轨"),
        ("cover", "设计封面与标题"),
        ("package", "打包单曲制作包"),
        ("deliver", "交付并聊聊下一步"),
    ],
    "modify": [
        ("understand", "读懂你的修改指令"),
        ("edit", "调整谱面"),
        ("validate", "重新校验乐理"),
        ("render", "重新渲染试听"),
        ("cover", "更新封面与标题"),
        ("package", "重新打包交付"),
        ("deliver", "交付并聊聊下一步"),
    ],
    "knowledge": [
        ("understand", "理解你的问题"),
        ("lookup", "翻一翻风格卡与音乐小课堂"),
        ("answer", "讲给你听"),
    ],
}


def plan_steps(route: str) -> list[dict]:
    steps = PLAN_STEPS.get(route, PLAN_STEPS["new"])
    return [{"id": step_id, "label": label} for step_id, label in steps]


class _EventSink:
    """包装 emit 回调：记录终端事件与本次运行中新创建的工程（用于失败回退清理）。"""

    def __init__(self, emit=None):
        self._emit = emit
        self.terminal: str | None = None
        self.composed_ids: list[str] = []
        self.events: list[dict] = []

    def emit(self, event: dict) -> None:
        if not isinstance(event, dict):
            return
        self.events.append(event)
        kind = event.get("type")
        if kind in ("result", "error"):
            self.terminal = kind
        if kind == "tool_end" and event.get("tool") == "compose_song" and event.get("ok"):
            project_id = (event.get("detail") or {}).get("project_id")
            if project_id and project_id not in self.composed_ids:
                self.composed_ids.append(str(project_id))
        if callable(self._emit):
            try:
                self._emit(event)
            except Exception:  # noqa: BLE001 - 事件回调失败不影响主流程
                pass


def _safe_reason(exc: Exception, api_key: str = "") -> str:
    """把异常转成简短中文原因（绝不泄露 Key）。"""
    from .llm import redact

    text = redact(str(exc), api_key).strip().splitlines()[0][:200] if str(exc).strip() else ""
    if text:
        if not text.endswith(("。", "！", "？", ".", "!", "?")):
            text += "。"
        return text
    return f"{type(exc).__name__}。"


def _detect_route(message: str, params: dict | None, project_id: str | None, store) -> str:
    if project_id:
        project = store.try_load(project_id) or {}
        if looks_like_knowledge_question(message, None):
            parsed = intent.parse_intent(message, project)
            if not parsed.get("actions") and not parsed.get("notes"):
                return "knowledge"
        return "modify"
    if looks_like_knowledge_question(message, params):
        return "knowledge"
    return "new"


def run_agent(
    message=None,
    params=None,
    project_id=None,
    llm_config=None,
    store=None,
    emit=None,
    *,
    force_local: bool = False,
    llm_client=None,
):
    """统一 Agent 入口（见模块说明）。返回 {"ok", "project_id", "message", "mode"}。"""
    if store is None:
        from ..store import ProjectStore

        store = ProjectStore()
    message = message if isinstance(message, str) else ""
    params = params if isinstance(params, dict) else None
    project_id = project_id if isinstance(project_id, str) and project_id.strip() else None
    emitter = _EventSink(emit)

    # ---- 工程存在性 ----
    if project_id and not store.exists(project_id):
        err = f"没有找到作品「{project_id}」，可能已被删除；请刷新作品集，或重新生成一首。"
        emitter.emit({"type": "plan", "steps": plan_steps("modify"), "mode": "local"})
        emitter.emit({"type": "error", "message": err})
        return {"ok": False, "project_id": None, "message": "", "error": err, "mode": "local"}

    # ---- 空请求：给引导，不空转 ----
    if not message.strip() and not params and not project_id:
        emitter.emit({"type": "plan", "steps": plan_steps("knowledge"), "mode": "local"})
        guide = (
            "想做什么样的歌呢？在左边选好曲风、乐器、情绪和时长，点「生成我的歌」；"
            "也可以直接告诉我，比如「做一首雨夜的凯尔特民谣，60 秒」。"
            "想问音乐知识也可以，比如「什么是动机？」。"
        )
        emitter.emit({"type": "result", "project_id": None, "message": guide})
        return {"ok": True, "project_id": None, "message": guide, "mode": "local"}

    # ---- 路由（决定计划清单）----
    try:
        route = _detect_route(message, params, project_id, store)
    except Exception:  # noqa: BLE001 - 路由失败不阻塞，按新歌/修改处理
        route = "modify" if project_id else "new"

    # ---- 解析 LLM 配置 ----
    client = None
    config_warning = None
    if not force_local:
        if llm_client is not None:
            client = llm_client
        else:
            try:
                resolved = resolve_llm_config(llm_config if isinstance(llm_config, dict) else None)
            except Exception as exc:  # noqa: BLE001
                resolved = None
                config_warning = f"大模型配置解析失败（{type(exc).__name__}），已使用本地规划模式。"
            if resolved:
                client = build_client(resolved)
    mode = "llm" if client is not None else "local"

    # ---- 第一个事件：计划 ----
    emitter.emit({"type": "plan", "steps": plan_steps(route), "mode": mode})
    if config_warning:
        emitter.emit({"type": "warning", "text": config_warning})

    result: dict = {"ok": False, "project_id": project_id, "message": "", "mode": mode}

    # ---- 运行 ----
    if client is not None:
        try:
            result = run_llm_agent(
                message,
                params,
                project_id,
                store,
                emitter.emit,
                llm_config,
                client=client,
            )
        except (LLMError, LLMAgentError) as exc:
            reason = _safe_reason(exc, getattr(client, "api_key", ""))
            emitter.emit({"type": "warning", "text": f"大模型调用失败：{reason}已切换本地规划模式。"})
            # 新歌回退：清理模型刚创建但未交付的工程，避免作品集出现半成品。
            if not project_id:
                for orphan in emitter.composed_ids:
                    try:
                        store.delete(orphan)
                    except Exception:  # noqa: BLE001
                        pass
            try:
                result = run_local_planner(message, params, project_id, store, emitter.emit)
                result["mode"] = "local"
            except Exception as exc2:  # noqa: BLE001
                traceback.print_exc()
                err = f"本地规划器执行失败：{type(exc2).__name__}。请稍后重试，或换一种说法。"
                emitter.emit({"type": "error", "message": err})
                result = {"ok": False, "project_id": None, "message": "", "error": err, "mode": "local"}
        except Exception as exc:  # noqa: BLE001 - LLM 路径任何意外都回退本地
            reason = _safe_reason(exc, getattr(client, "api_key", ""))
            emitter.emit({"type": "warning", "text": f"大模型处理出错：{reason}已切换本地规划模式。"})
            if not project_id:
                for orphan in emitter.composed_ids:
                    try:
                        store.delete(orphan)
                    except Exception:  # noqa: BLE001
                        pass
            try:
                result = run_local_planner(message, params, project_id, store, emitter.emit)
                result["mode"] = "local"
            except Exception as exc2:  # noqa: BLE001
                traceback.print_exc()
                err = f"本地规划器执行失败：{type(exc2).__name__}。请稍后重试，或换一种说法。"
                emitter.emit({"type": "error", "message": err})
                result = {"ok": False, "project_id": None, "message": "", "error": err, "mode": "local"}
    else:
        try:
            result = run_local_planner(message, params, project_id, store, emitter.emit)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            err = f"制作过程中出了点问题（{type(exc).__name__}）。请稍后重试，或换一种说法；如果一直失败，请检查 data/ 与音乐/音频模块是否完整。"
            emitter.emit({"type": "error", "message": err})
            result = {"ok": False, "project_id": None, "message": "", "error": err, "mode": "local"}

    # ---- 兜底：保证一定有终端事件（job 才能结束）----
    if emitter.terminal is None:
        if result.get("ok") and result.get("message"):
            emitter.emit(
                {
                    "type": "result",
                    "project_id": result.get("project_id"),
                    "message": result.get("message") or "",
                }
            )
        else:
            err = result.get("error") or "处理结束但没有得到结果，请换个说法再试一次。"
            emitter.emit({"type": "error", "message": err})

    out = {
        "ok": bool(result.get("ok")),
        "project_id": result.get("project_id"),
        "message": result.get("message") or "",
        "mode": result.get("mode") or mode,
    }
    if result.get("error"):
        out["error"] = result["error"]
    return out
