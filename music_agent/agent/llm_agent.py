"""大模型 tool-calling 循环 + 护栏（docs/CONTRACT.md §6.4）。

流程：
    system 提示词 + 用户消息（含界面参数/当前工程）→ 最多 12 轮 chat：
        - 模型返回 tool_calls → 逐个执行（ToolRunner 发 tool_start/tool_end/validation 事件）
          → 结果以 role:"tool" 回填 → 继续；
        - 模型返回纯文本且无 tool_calls → 作为最终回答。
    之后进入护栏：
        - 新歌 / 修改若还有未完成的校验、修复、渲染、封面、打包 → 自动补齐并发 warning；
        - 新歌若模型没创建工程、修改若模型没做任何谱面改动 → 抛 LLMAgentError，由 runtime 回退本地规划器；
        - 纯知识问答（没创建工程 / 就已有工程提问）→ 直接 result(project_id 视场景)。
    调用失败（LLMError）向上抛给 runtime，由 runtime 发 warning 并回退本地规划器。
"""
from __future__ import annotations

import json

from . import intent, prompts
from .llm import LLMClient, LLMError, build_client
from .local_planner import build_delivery_message
from .tools import (
    TOOL_LABELS,
    ToolContext,
    ToolRunner,
    instrument_names_map,
    validate_and_fix,
)

MAX_ROUNDS = 12


class LLMAgentError(Exception):
    """大模型没有按要求完成（参数无效 / 没建工程 / 没执行修改等），可回退本地规划器。"""


def _tool_message(result: dict) -> str:
    """把工具结果序列化回填给模型；过长时截断，避免撑爆上下文。"""
    try:
        text = json.dumps(result, ensure_ascii=False)
    except (TypeError, ValueError):
        text = json.dumps(
            {"ok": bool(result.get("ok")), "summary": str(result.get("summary") or result.get("error") or "")[:500]},
            ensure_ascii=False,
        )
    if len(text) > 9000:
        brief = {
            "ok": result.get("ok"),
            "summary": result.get("summary") or result.get("error"),
            "data": {"truncated": True, "preview": text[:7500]},
        }
        text = json.dumps(brief, ensure_ascii=False)
    return text


def _missing_deliverables(store, pid: str) -> list[str]:
    try:
        directory = store.dir(pid)
    except Exception:  # noqa: BLE001
        return []
    missing: list[str] = []
    if not (directory / "preview.wav").is_file():
        missing.append("preview.wav")
    tracks_dir = directory / "tracks"
    if not tracks_dir.is_dir() or not any(tracks_dir.glob("*.mid")):
        missing.append("tracks/*.mid")
    for name in ("score.md", "guide.md", "cover.png", "package.zip"):
        if not (directory / name).is_file():
            missing.append(name)
    return missing


def _val_info_from_state(state: dict) -> dict:
    """模型自己完成了校验/修复时，从状态里还原一份 val_info 供交付说明使用。"""
    if state.get("val_info"):
        return state["val_info"]
    validations = state.get("validations") or []
    if not validations:
        return {
            "ok": False,
            "passed": False,
            "initial_issues": 0,
            "initial_errors": 0,
            "initial_warnings": 0,
            "fix_rounds": state.get("fix_calls", 0),
            "regen_count": state.get("regen_calls", 0),
            "issues": state.get("issues") or [],
        }
    first = int(validations[0])
    return {
        "ok": True,
        "passed": not (state.get("issues") or []),
        "initial_issues": first,
        "initial_errors": 0,
        "initial_warnings": first,
        "fix_rounds": state.get("fix_calls", 0),
        "regen_count": state.get("regen_calls", 0),
        "issues": state.get("issues") or [],
    }


def run_llm_agent(
    message,
    params=None,
    project_id=None,
    store=None,
    emit=None,
    llm_config=None,
    client: LLMClient | None = None,
    max_rounds: int = MAX_ROUNDS,
) -> dict:
    """运行大模型 tool-calling 循环；返回 {"ok", "project_id", "message", "mode":"llm"}。

    可能抛：
        LLMError       —— 接口调用失败（消息已脱敏），runtime 会 warning + 回退本地；
        LLMAgentError  —— 模型没按要求完成，runtime 会 warning + 回退本地。
    """
    if store is None:
        from ..store import ProjectStore

        store = ProjectStore()
    if client is None:
        client = build_client(llm_config if isinstance(llm_config, dict) else None)
    if client is None:
        raise LLMError("没有配置大模型 API Key，无法使用大模型模式。")

    text = message if isinstance(message, str) else ""
    params = params if isinstance(params, dict) else None
    ctx = ToolContext(store, project_id, emit)
    ctx.mode = "llm"
    ctx.names = instrument_names_map()
    runner = ToolRunner(ctx)

    project = None
    if project_id:
        try:
            project = store.load(project_id)
        except Exception as exc:  # noqa: BLE001
            raise LLMAgentError(f"没有找到作品「{project_id}」，可能已被删除。") from exc

    messages: list[dict] = [
        {"role": "system", "content": prompts.build_system_prompt(project)},
        {"role": "user", "content": prompts.build_user_message(text, params, project)},
    ]

    state: dict = {
        "seq": 0,
        "validated_seq": -1,
        "rendered_seq": -1,
        "covered_seq": -1,
        "exported_seq": -1,
        "issues": [],
        "validations": [],
        "fix_calls": 0,
        "regen_calls": 0,
        "tool_calls": 0,
        "user_actions": [],
        "export_data": None,
        "val_info": None,
    }

    # ---- 工具执行 + 状态跟踪 ----
    def execute_tool(name: str, args: dict) -> dict:
        result = runner.run(name, args)
        state["tool_calls"] += 1
        if not result.get("ok"):
            return result
        data = result.get("data") or {}
        if name == "compose_song":
            state["seq"] += 1
            state["issues"] = []
            state["validated_seq"] = -1
            state["rendered_seq"] = -1
            state["covered_seq"] = -1
            state["exported_seq"] = -1
            state["validations"] = []
            state["fix_calls"] = 0
            state["regen_calls"] = 0
            state["val_info"] = None
        elif name == "revise_song":
            state["seq"] += 1
            raw_actions = args.get("actions")
            if isinstance(raw_actions, str):
                try:
                    raw_actions = json.loads(raw_actions)
                except ValueError:
                    raw_actions = []
            if isinstance(raw_actions, dict):
                raw_actions = [raw_actions]
            if not isinstance(raw_actions, list):
                raw_actions = []
            types = [str(a.get("type")) for a in raw_actions if isinstance(a, dict)]
            if "fix_issues" in types:
                state["fix_calls"] += 1
            if "regenerate_all" in types:
                state["regen_calls"] += 1
            non_fix = [a for a in raw_actions if isinstance(a, dict) and a.get("type") not in ("fix_issues",)]
            # 校验出现 error 时，模型调用 regenerate_all 属于自动修复兜底，不算“用户修改”，不发 revision 事件。
            auto_recovery = bool(non_fix) and all(a.get("type") == "regenerate_all" for a in non_fix) and any(
                isinstance(i, dict) and i.get("severity") == "error" for i in (state.get("issues") or [])
            )
            if non_fix and not auto_recovery:
                state["user_actions"].extend(non_fix)
                summary = str(data.get("summary") or "").strip() or intent.summary_for_actions(non_fix, ctx.names)
                runner.emit(
                    {
                        "type": "revision",
                        "summary": summary,
                        "actions": data.get("actions") or non_fix,
                        "ok": True,
                        "project_id": ctx.project_id,
                    }
                )
            state["issues"] = []
            state["validated_seq"] = -1
        elif name == "validate_song":
            issues = list(data.get("issues") or [])
            state["issues"] = issues
            state["validations"].append(len(issues))
            state["validated_seq"] = state["seq"] if not issues else -1
        elif name == "render_preview":
            state["rendered_seq"] = state["seq"]
        elif name == "make_title_cover":
            state["covered_seq"] = state["seq"]
        elif name == "export_package":
            state["exported_seq"] = state["seq"]
            state["export_data"] = data
        return result

    # ---- 主循环 ----
    final_text = ""
    hit_limit = False
    for round_index in range(max(1, int(max_rounds))):
        response = client.chat(messages, tools=prompts.TOOLS, tool_choice="auto")
        content = response.get("content") or ""
        tool_calls = response.get("tool_calls") or []
        if not tool_calls:
            final_text = content.strip()
            break
        if content.strip():
            runner.emit({"type": "narration", "text": content.strip()[:600]})
        assistant_calls = []
        for index, tc in enumerate(tool_calls):
            raw_args = tc.get("arguments")
            if isinstance(raw_args, dict):
                arg_text = json.dumps(raw_args, ensure_ascii=False)
            elif tc.get("arguments_error"):
                arg_text = tc.get("arguments_raw") or "{}"
            else:
                arg_text = "{}"
            assistant_calls.append(
                {
                    "id": tc.get("id") or f"call_{round_index}_{index}",
                    "type": "function",
                    "function": {"name": tc.get("name") or "", "arguments": arg_text},
                }
            )
        messages.append({"role": "assistant", "content": content or None, "tool_calls": assistant_calls})

        for index, tc in enumerate(tool_calls):
            name = str(tc.get("name") or "").strip()
            call_id = str(tc.get("id") or f"call_{round_index}_{index}")
            args = tc.get("arguments") if isinstance(tc.get("arguments"), dict) else {}
            if tc.get("arguments_error"):
                err_text = (
                    f"工具参数不是合法的 JSON 对象（{tc.get('arguments_error')}），本次没有执行。"
                    f"请把 {name or '工具'} 的参数改成合法 JSON 对象后重新调用。"
                )
                label = TOOL_LABELS.get(name, name or "工具")
                runner.emit(
                    {
                        "type": "tool_start",
                        "tool": name,
                        "label": label,
                        "summary": "参数解析失败，准备重试…",
                        "args": {},
                    }
                )
                runner.emit(
                    {
                        "type": "tool_end",
                        "tool": name,
                        "ok": False,
                        "label": label,
                        "summary": err_text,
                        "detail": {"error": err_text},
                    }
                )
                result = {"ok": False, "error": err_text, "data": {}}
            elif not name:
                err_text = "没有给出工具名，本次没有执行。请重新调用并填写 function.name。"
                result = {"ok": False, "error": err_text, "data": {}}
            else:
                result = execute_tool(name, args)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name or "tool",
                    "content": _tool_message(result),
                }
            )
        if round_index >= max_rounds - 1:
            hit_limit = True
            break

    # ---- 没有工程：知识问答 or 失败（回退本地）----
    creation_requested = bool(params) or intent.has_creation_intent(text)
    knowledge_like = intent.looks_like_knowledge_question(text, params)
    if ctx.project_id is None:
        if final_text and not (creation_requested and not knowledge_like):
            answer = final_text
            runner.emit({"type": "result", "project_id": None, "message": answer, "answer": answer})
            return {"ok": True, "project_id": None, "message": answer, "mode": "llm"}
        if creation_requested and not knowledge_like:
            raise LLMAgentError("大模型没有按流程创建工程，已切换本地规划模式完成制作。")
        raise LLMAgentError("大模型没有返回可用的回答，已切换本地规划模式。")

    # ---- 已有工程（或模型刚创建/修改了工程）----
    pid = ctx.project_id
    is_modify = project_id is not None
    try:
        current = store.load(pid)
    except Exception:  # noqa: BLE001
        current = project or {}

    if state["seq"] == 0:
        # 没有任何谱面改动：要么是就当前作品提问（知识问答），要么是模型偷懒。
        parsed_intent = intent.parse_intent(text, current, ctx.names)
        wants_change = bool(parsed_intent.get("actions")) or intent.has_modification_intent(text)
        if wants_change:
            raise LLMAgentError("大模型没有执行任何修改动作，已切换本地规划模式完成修改。")
        if final_text:
            answer = final_text
            runner.emit({"type": "result", "project_id": pid, "message": answer, "answer": answer})
            return {"ok": True, "project_id": pid, "message": answer, "mode": "llm"}
        raise LLMAgentError("大模型没有返回可用的回答，已切换本地规划模式。")

    # ---- 护栏：补齐未完成的 校验 → 修复 → 渲染 → 封面 → 打包 ----
    auto_notes: list[str] = []
    val_info: dict | None = None

    if state["validated_seq"] < state["seq"] or state["issues"]:
        auto_notes.append("校验与修正")
        val_info = validate_and_fix(runner, max_fix_rounds=2, max_regen=1)
        if val_info.get("ok"):
            if val_info.get("fix_rounds") or val_info.get("regen_count"):
                state["seq"] += 1
            state["issues"] = val_info.get("issues") or []
            state["validated_seq"] = state["seq"] if val_info.get("passed") else -1
        else:
            state["issues"] = []
            state["validated_seq"] = state["seq"]
        state["val_info"] = val_info

    if state["rendered_seq"] < state["seq"]:
        auto_notes.append("渲染试听")
        r = runner.run("render_preview", {})
        if not r.get("ok"):
            raise LLMAgentError(f"自动补齐渲染失败：{r.get('error') or '未知原因'}")
        state["rendered_seq"] = state["seq"]

    if state["covered_seq"] < state["seq"]:
        auto_notes.append("封面与标题")
        r = runner.run("make_title_cover", {})
        if not r.get("ok"):
            raise LLMAgentError(f"自动补齐封面失败：{r.get('error') or '未知原因'}")
        state["covered_seq"] = state["seq"]

    if state["exported_seq"] < state["seq"]:
        auto_notes.append("打包制作包")
        r = runner.run("export_package", {})
        if not r.get("ok"):
            raise LLMAgentError(f"自动补齐打包失败：{r.get('error') or '未知原因'}")
        state["exported_seq"] = state["seq"]
        state["export_data"] = r.get("data") or {}

    # ---- 最终说明 ----
    try:
        final_project = store.load(pid)
    except Exception:  # noqa: BLE001
        final_project = current
    if hit_limit:
        runner.emit({"type": "warning", "text": f"已达到最大工具调用轮数（{max_rounds}），剩余步骤由运行时自动补齐。"})
    if auto_notes:
        runner.emit(
            {
                "type": "warning",
                "text": "大模型还有步骤没完成，运行时已自动补齐：" + "、".join(auto_notes) + "。",
            }
        )

    if final_text and not auto_notes and not hit_limit:
        message_out = final_text
    else:
        if not final_text:
            runner.emit({"type": "warning", "text": "大模型没有给出文字交付说明，已自动生成交付说明。"})
        val_for_msg = val_info if val_info is not None else _val_info_from_state(state)
        if is_modify:
            summary = intent.summary_for_actions(state["user_actions"], ctx.names) if state["user_actions"] else ""
            if not summary:
                try:
                    parsed = intent.parse_intent(text, final_project, ctx.names)
                    summary = intent.summary_for_actions(parsed.get("actions") or [], ctx.names)
                except Exception:  # noqa: BLE001
                    summary = ""
            message_out = build_delivery_message(
                final_project or {},
                val_info=val_for_msg,
                warnings=auto_notes or None,
                is_modify=True,
                summary=summary or "已按你的要求更新谱面",
            )
        else:
            message_out = build_delivery_message(
                final_project or {},
                val_info=val_for_msg,
                warnings=auto_notes or None,
                is_modify=False,
            )

    runner.emit({"type": "result", "project_id": pid, "message": message_out})
    return {"ok": True, "project_id": pid, "message": message_out, "mode": "llm"}
