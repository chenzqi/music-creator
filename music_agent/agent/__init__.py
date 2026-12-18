"""谱梦师 MuseSmith 的 Agent 运行时。

模块：
    tools         工具注册表与执行器（ToolContext / ToolRunner / validate_and_fix）
    intent        中文修改指令解析与新歌参数抽取
    local_planner 本地规则规划器（无需 API Key）
    llm           OpenAI 兼容 Chat Completions 客户端（urllib）
    llm_agent     大模型 tool-calling 循环 + 护栏
    prompts       系统提示词与工具 schema
    runtime       run_agent：路由、计划事件、模式选择、异常处理
"""
from __future__ import annotations

__all__ = ["run_agent"]


def run_agent(*args, **kwargs):
    """便捷入口：等价于 ``from music_agent.agent.runtime import run_agent``。"""
    from .runtime import run_agent as _run_agent

    return _run_agent(*args, **kwargs)
