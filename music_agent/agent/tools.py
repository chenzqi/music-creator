"""Agent 工具注册表与统一执行器。

工具清单（docs/CONTRACT.md §6.1）：
    get_style_card, compose_song, validate_song, revise_song,
    render_preview, make_title_cover, export_package, get_music_terms

所有工具统一返回：
    成功 {"ok": true, "summary": "中文一句话", "data": {...}}
    失败 {"ok": false, "error": "中文错误", "data": {...}}

设计要点：
- 对 music / audio / knowledge 的 import 全部延迟到工具真正执行时，
  这样即便某个模块暂时不可用，server 与知识问答等其它功能也能正常工作；
  同时测试可以按需 monkeypatch。
- 工具内部负责调用 store 保存 project.json；渲染 / 封面 / 打包写文件到工程目录。
- ToolRunner.run() 负责发出 tool_start / tool_end（以及 validate_song 后的 validation）事件，
  并在 tool_end.detail 里放“摘要而不是巨量 notes”。
- validate_and_fix() 是新歌 / 修改 / LLM 护栏共用的“校验→修正→再校验”循环。
"""
from __future__ import annotations

import copy
import json
import os
import re
import time

from . import intent as intent_mod
from . import song_options

# ---------------------------------------------------------------------------
# 常量：工具标签、开始话术、错误前缀
# ---------------------------------------------------------------------------

TOOL_LABELS = {
    "get_style_card": "风格知识卡",
    "compose_song": "作曲引擎",
    "validate_song": "乐理校验",
    "revise_song": "修改谱面",
    "render_preview": "音频渲染",
    "make_title_cover": "封面与标题",
    "export_package": "制作包导出",
    "get_music_terms": "音乐小课堂",
}

TOOL_START_SUMMARIES = {
    "get_style_card": "翻一翻风格知识卡…",
    "compose_song": "正在编织动机与乐句…",
    "validate_song": "正在检查乐理：强拍和弦音、音域、调内音…",
    "revise_song": "正在修改谱面…",
    "render_preview": "正在合成试听音频、分轨 MIDI 与简谱…",
    "make_title_cover": "正在起标题、画封面…",
    "export_package": "正在整理文件并打包制作包…",
    "get_music_terms": "翻一翻音乐小课堂…",
}

TOOL_ERROR_PREFIX = {
    "get_style_card": "风格知识卡读取失败",
    "compose_song": "作曲引擎出错了",
    "validate_song": "乐理校验出错了",
    "revise_song": "修改没有成功",
    "render_preview": "音频渲染失败",
    "make_title_cover": "封面生成失败",
    "export_package": "制作包导出失败",
    "get_music_terms": "音乐小课堂读取失败",
}


class ToolFailure(Exception):
    """工具内部预期的失败（消息为面向用户的中文）。"""


# ---------------------------------------------------------------------------
# 延迟导入
# ---------------------------------------------------------------------------

def _knowledge():
    from .. import knowledge
    return knowledge


def _engine():
    from ..music import engine
    return engine


def _validator():
    from ..music import validator
    return validator


def _revise_module():
    from ..music import revise
    return revise


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _as_str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    return ""


def _as_int(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(round(value))
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"-?\d+", text):
            return int(text)
    return None


def _as_str_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in re.split(r"[,，、\s]+", value) if part.strip()]
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            if isinstance(item, dict):
                item = item.get("id") or item.get("name")
            text = _as_str(item)
            if text:
                out.append(text)
        return out
    return []


def _friendly(exc: Exception, default: str) -> str:
    """把异常转成一行中文错误；英文异常保留简短原文便于定位。"""
    msg = str(exc).strip().splitlines()[0][:300] if str(exc).strip() else ""
    if not msg:
        return default
    if re.search(r"[\u4e00-\u9fff]", msg):
        return msg
    return f"{default}：{msg}"


def _ok(summary: str, data: dict | None = None) -> dict:
    return {"ok": True, "summary": summary, "data": data or {}}


def _fail(error: str, data: dict | None = None) -> dict:
    return {"ok": False, "error": error, "data": data or {}}


def _jsonable(value, depth: int = 0):
    """把参数/详情转成可 JSON 序列化的精简结构（防超长）。"""
    if depth > 5:
        return str(value)[:200]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= 600 else value[:600] + "…"
    if isinstance(value, dict):
        return {str(k): _jsonable(v, depth + 1) for k, v in list(value.items())[:40]}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v, depth + 1) for v in list(value)[:40]]
    return str(value)[:200]


# ---------------------------------------------------------------------------
# 上下文与执行器
# ---------------------------------------------------------------------------

class ToolContext:
    """一次 Agent 运行的工具上下文：当前工程 + store + 事件发射器。"""

    def __init__(self, store, project_id: str | None = None, emit=None):
        self.store = store
        self.project_id = project_id
        self._emit = emit
        self.validation_attempt = 0
        self.mode = "local"
        self.names: dict[str, str] = {}

    # ---- 事件 ----
    def emit(self, event: dict) -> None:
        if not callable(self._emit):
            return
        try:
            self._emit(event)
        except Exception:  # 事件回调失败不应影响主流程
            pass

    # ---- 工程 ----
    def require_project(self) -> dict:
        if not self.project_id:
            raise ToolFailure("当前还没有作品：请先用 compose_song 生成一首，或带上已有工程的 project_id。")
        try:
            project = self.store.load(self.project_id)
        except FileNotFoundError:
            raise ToolFailure(f"没有找到作品「{self.project_id}」，可能已被删除。")
        except ValueError as exc:
            raise ToolFailure(_friendly(exc, "作品读取失败"))
        if not isinstance(project, dict):
            raise ToolFailure("作品文件格式异常。")
        return project

    def save(self, project: dict) -> dict:
        return self.store.save(project)

    def dir(self):
        if not self.project_id:
            raise ToolFailure("当前还没有作品目录。")
        return self.store.dir(self.project_id)


class ToolRunner:
    """统一的工具执行器：发事件、捕获异常、记录校验尝试次数。"""

    def __init__(self, ctx: ToolContext):
        self.ctx = ctx

    def emit(self, event: dict) -> None:
        self.ctx.emit(event)

    def run(self, name: str, args: dict | None = None) -> dict:
        label = TOOL_LABELS.get(name, name)
        raw_args = args if isinstance(args, dict) else {}
        started = time.time()
        self.emit(
            {
                "type": "tool_start",
                "tool": name,
                "label": label,
                "summary": self._start_summary(name, raw_args),
                "args": _jsonable(raw_args),
            }
        )
        try:
            fn = TOOLS.get(name)
            if fn is None:
                raise ToolFailure(f"没有叫「{name}」的工具。可用工具：{'、'.join(TOOLS.keys())}")
            result = fn(self.ctx, raw_args)
            if not isinstance(result, dict) or "ok" not in result:
                raise ToolFailure("工具返回格式异常")
        except ToolFailure as exc:
            result = _fail(str(exc))
        except ValueError as exc:
            result = _fail(_friendly(exc, TOOL_ERROR_PREFIX.get(name, "工具执行失败")))
        except Exception as exc:  # noqa: BLE001 - 工具边界必须兜住所有异常
            result = _fail(f"{TOOL_ERROR_PREFIX.get(name, '工具执行失败')}：{type(exc).__name__}: {str(exc).splitlines()[0][:200] if str(exc) else ''}")
        result.setdefault("data", {})
        is_ok = bool(result.get("ok"))
        if is_ok:
            result.setdefault("summary", "")
            summary = result.get("summary") or "完成"
        else:
            result.setdefault("error", "工具执行失败")
            summary = result.get("error") or "工具执行失败"
        detail = _brief_detail(name, result)
        self.emit(
            {
                "type": "tool_end",
                "tool": name,
                "ok": is_ok,
                "label": label,
                "summary": summary,
                "detail": detail,
                "elapsed_ms": int((time.time() - started) * 1000),
            }
        )
        if name == "validate_song" and is_ok:
            data = result.get("data") or {}
            self.ctx.validation_attempt += 1
            self.emit(
                {
                    "type": "validation",
                    "ok": bool(data.get("passed")),
                    "issues": data.get("issues") or [],
                    "attempt": self.ctx.validation_attempt,
                }
            )
        return result

    @staticmethod
    def _start_summary(name: str, args: dict) -> str:
        actions = args.get("actions") if isinstance(args, dict) else None
        if name == "revise_song" and isinstance(actions, list):
            types = [a.get("type") for a in actions if isinstance(a, dict)]
            if types and all(t == "fix_issues" for t in types):
                return "正在根据校验结果自动修正谱面…"
            if any(t == "regenerate_all" for t in types):
                return "正在重新生成整首谱面…"
            if any(t == "regenerate_section" for t in types):
                return "正在重新生成指定段落…"
            if any(t in ("add_instrument", "remove_instrument", "replace_instrument", "replace_lead") for t in types):
                return "正在调整配器并生成对应轨道…"
            if any(t == "set_bpm" for t in types):
                return "正在调整速度…"
            if any(t in ("set_title", "new_title") for t in types):
                return "正在调整标题…"
            return "正在按你的想法修改谱面…"
        if name == "compose_song":
            style_id = _as_str(args.get("style_id")) if isinstance(args, dict) else ""
            if style_id:
                try:
                    style = _knowledge().get_style(style_id)
                except Exception:
                    style = None
                if isinstance(style, dict) and style.get("name"):
                    return f"正在为「{style['name']}」编织动机与乐句…"
        return TOOL_START_SUMMARIES.get(name, "正在处理…")


# ---------------------------------------------------------------------------
# 工程摘要
# ---------------------------------------------------------------------------

def _inst_name(iid: str, names: dict | None = None) -> str:
    if names and names.get(iid):
        return str(names[iid])
    return intent_mod.INSTRUMENT_NAMES.get(iid, iid)


def instrument_names_map() -> dict[str, str]:
    """乐器 id → 中文名（优先取 knowledge 数据，失败回退静态表）。

    展示名去掉末尾括注（如“小提琴（民谣提琴）” → “小提琴”），
    避免在示例口令里出现“加一把小提琴（民谣提琴）”这种别扭文案。
    """
    try:
        instruments = _knowledge().get_instruments() or {}
    except Exception:
        instruments = {}
    out = dict(intent_mod.INSTRUMENT_NAMES)
    for iid, meta in instruments.items():
        if isinstance(meta, dict) and meta.get("name"):
            raw = str(meta["name"]).strip()
            clean = re.sub(r"\s*[（(][^（）()]*[）)]\s*$", "", raw).strip()
            out[iid] = clean or raw
    return out


def _safe_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def project_brief(project: dict) -> dict:
    """把完整工程压缩成给 LLM / 事件 / 交付说明用的摘要（不含 notes）。"""
    project = project or {}
    style = project.get("style") or {}
    form = project.get("form") or []
    tracks = project.get("tracks") or []
    instruments = project.get("instruments") or []
    motif = project.get("motif") or {}
    revision = project.get("revision") or {}
    bars = 0
    form_brief = []
    for sec in form:
        if not isinstance(sec, dict):
            continue
        bars += _safe_int(sec.get("bars"))
        form_brief.append(
            {
                "id": sec.get("id"),
                "name": sec.get("name"),
                "bars": _safe_int(sec.get("bars")),
                "energy": round(_safe_float(sec.get("energy")), 2),
            }
        )
    arc_raw = project.get("emotion_arc")
    if isinstance(arc_raw, dict) and arc_raw.get("id"):
        emotion_arc = {"id": str(arc_raw.get("id")), "name": str(arc_raw.get("name") or song_options.arc_name(str(arc_raw.get("id"))))}
    elif isinstance(arc_raw, str) and arc_raw.strip():
        emotion_arc = {"id": arc_raw.strip(), "name": song_options.arc_name(arc_raw.strip())}
    else:
        emotion_arc = {}
    return {
        "project_id": project.get("id"),
        "title": project.get("title") or "",
        "style_id": style.get("id") or "",
        "style_name": style.get("name") or "",
        "style_name_en": style.get("name_en") or "",
        "style_category": style.get("category") or "",
        "mood": project.get("mood") or "",
        "bpm": _safe_int(project.get("bpm")),
        "meter": project.get("meter") or "",
        "key": project.get("key") or "",
        "tonic": project.get("tonic") or "",
        "mode": project.get("mode") or "",
        "key_display": project.get("key_display") or "",
        "emotion_arc": emotion_arc,
        "target_duration": _safe_int(project.get("target_duration")),
        "duration_seconds": round(_safe_float(project.get("duration_seconds")), 1),
        "complexity": project.get("complexity") or "standard",
        "bars": bars,
        "form": form_brief,
        "instruments": [
            {"id": i.get("id"), "name": i.get("name"), "role": i.get("role")}
            for i in instruments
            if isinstance(i, dict)
        ],
        "instrument_names": [str(i.get("name") or i.get("id")) for i in instruments if isinstance(i, dict)],
        "tracks": [
            {
                "id": t.get("id"),
                "name": t.get("name"),
                "role": t.get("role"),
                "instrument": t.get("instrument"),
                "instrument_id": t.get("instrument_id"),
                "notes": len(t.get("notes") or []),
            }
            for t in tracks
            if isinstance(t, dict)
        ],
        "motif": {
            "name": motif.get("name") or "",
            "description": motif.get("description") or "",
            "notes": len(motif.get("notes") or []),
        }
        if isinstance(motif, dict)
        else {},
        "title_options": project.get("title_options") or [],
        "revision_count": _safe_int(revision.get("count")) if isinstance(revision, dict) else 0,
    }


def project_summary_text(project: dict) -> str:
    """给 LLM 系统/用户消息用的中文工程摘要（紧凑、不含完整 notes）。"""
    brief = project_brief(project)
    if not brief.get("project_id"):
        return "（当前没有工程）"
    arc = brief.get("emotion_arc") or {}
    key_text = brief["key"] + (f"（{brief['key_display']}）" if brief.get("key_display") and brief.get("key_display") != brief["key"] else "")
    lines = [
        f"工程 id：{brief['project_id']}",
        f"标题：《{brief['title']}》；曲风：{brief['style_name'] or brief['style_id']}（{brief['style_id']}）；情绪：{brief['mood']}",
        f"BPM：{brief['bpm']}；拍号：{brief['meter']}；调性：{key_text}；约 {brief['duration_seconds']} 秒；{brief['bars']} 小节；复杂度：{brief['complexity']}",
        f"情绪走向：{arc.get('name', '')}（{arc.get('id', '')}）" if arc else "情绪走向：平稳推进（steady）",
        "曲式：" + " → ".join(f"{s['name']}({s['id']}, {s['bars']}小节, 能量{s['energy']})" for s in brief["form"]),
        "配器：" + "、".join(f"{i['name']}({i['role']})" for i in brief["instruments"]),
        "轨道：" + "、".join(f"{t['name']}[{t['instrument_id']},{t['role']},{t['notes']}音]" for t in brief["tracks"]),
        f"动机：{brief['motif'].get('name', '')} —— {brief['motif'].get('description', '')}",
        f"标题备选：{'、'.join(brief['title_options'])}",
        f"已修改次数：{brief['revision_count']}",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 工具实现
# ---------------------------------------------------------------------------

def _require_project(ctx: ToolContext) -> dict:
    return ctx.require_project()


def tool_get_style_card(ctx: ToolContext, args: dict) -> dict:
    knowledge = _knowledge()
    style_id = _as_str(args.get("style_id") or args.get("style") or args.get("id"))
    styles = knowledge.get_styles() or []
    if not style_id:
        ids = "、".join(f"{s.get('id')}（{s.get('name')}）" for s in styles if isinstance(s, dict))
        raise ToolFailure(f"需要提供 style_id（曲风）。可选：{ids}")
    card = knowledge.get_style(style_id)
    if not isinstance(card, dict):
        ids = "、".join(f"{s.get('id')}（{s.get('name')}）" for s in styles if isinstance(s, dict))
        raise ToolFailure(f"没有找到曲风「{style_id}」。可选：{ids}")
    card = copy.deepcopy(card)
    card.pop("music", None)  # music 是引擎内部参数，不暴露给 LLM / 前端
    card.setdefault("id", style_id)
    summary = f"{card.get('name', style_id)}（{card.get('name_en', '')}）：{card.get('tagline') or card.get('description') or ''}"
    data = dict(card)
    data["style_id"] = style_id
    return _ok(summary, data)


def tool_compose_song(ctx: ToolContext, args: dict) -> dict:
    knowledge = _knowledge()
    engine = _engine()
    style_id = _as_str(args.get("style_id") or args.get("style") or args.get("styleId"))
    if not style_id:
        styles = knowledge.get_styles() or []
        ids = "、".join(f"{s.get('id')}（{s.get('name')}）" for s in styles if isinstance(s, dict))
        raise ToolFailure(f"缺少 style_id（曲风）。请从这些里选一个：{ids}")
    style = knowledge.get_style(style_id)
    if not isinstance(style, dict):
        styles = knowledge.get_styles() or []
        ids = "、".join(f"{s.get('id')}（{s.get('name')}）" for s in styles if isinstance(s, dict))
        raise ToolFailure(f"没有找到曲风「{style_id}」。可选：{ids}")

    request: dict = {"style_id": style_id, "draft": True}
    instruments = _as_str_list(args.get("instruments"))
    if instruments:
        request["instruments"] = instruments
    mood = _as_str(args.get("mood"))
    if mood:
        request["mood"] = mood
    duration = _as_int(args.get("duration_seconds") if args.get("duration_seconds") is not None else args.get("duration"))
    if duration is not None:
        if duration < 15 or duration > 180:
            raise ToolFailure("时长（duration_seconds）需要在 15–180 秒之间；常用 30 / 45 / 60 / 90 秒。")
        request["duration_seconds"] = duration
    complexity = _as_str(args.get("complexity")).lower()
    if complexity:
        if complexity not in ("simple", "standard"):
            raise ToolFailure("complexity 只能是 simple（简单版）或 standard（标准版）。")
        request["complexity"] = complexity
    bpm = _as_int(args.get("bpm"))
    if bpm is not None:
        if bpm < 50 or bpm > 180:
            raise ToolFailure("bpm 需要在 50–180 之间。")
        request["bpm"] = bpm
    title = _as_str(args.get("title"))
    if title:
        request["title"] = title
    seed = _as_int(args.get("seed"))
    if seed is not None:
        request["seed"] = seed
    # v1.2 进阶设定：key（主音/完整调性）/ mode / meter / emotion_arc。
    # 校验后透传给引擎；"auto"/None/"" 视为未指定；非法值返回中文错误让 LLM/规划器修正。
    advanced, errors = song_options.normalize_advanced(args, style)
    if errors:
        raise ToolFailure("；".join(errors))
    request.update(advanced)
    # 其它可选附带参数（比如界面传来的 mood_words 等）不透传，避免引擎校验报错。

    try:
        project = engine.compose_song(request)
    except ValueError as exc:
        raise ToolFailure(_friendly(exc, "作曲引擎没法按这些参数生成作品"))
    except TypeError as exc:
        # 引擎旧版本可能不认识新参数（正常情况下不会发生；按旧参数重试一次，保证服务可用）
        if not advanced:
            raise ToolFailure(_friendly(exc, "作曲引擎没法按这些参数生成作品"))
        for key in advanced:
            request.pop(key, None)
        try:
            project = engine.compose_song(request)
        except ValueError as exc2:
            raise ToolFailure(_friendly(exc2, "作曲引擎没法按这些参数生成作品"))
    if not isinstance(project, dict) or not project.get("tracks"):
        raise ToolFailure("作曲引擎没有返回有效工程，请检查乐风与乐器组合。")
    if not project.get("id"):
        project["id"] = ctx.store.new_project_id()
    ctx.store.save(project)
    ctx.project_id = project["id"]
    brief = project_brief(project)
    brief["project_id"] = project["id"]
    key_text = brief.get("key_display") or brief.get("key") or ""
    arc = brief.get("emotion_arc") or {}
    arc_text = f" / 情绪走向「{arc.get('name')}」" if arc.get("id") and arc.get("id") != "steady" else ""
    summary = (
        f"初稿完成：《{brief['title']}》 / {brief['style_name']} / {brief['bpm']} BPM / {brief['meter']} / "
        f"{key_text} / 约 {brief['duration_seconds']} 秒 / {brief['bars']} 小节{arc_text}"
    )
    return _ok(summary, brief)


def _normalize_issue(issue) -> dict:
    if not isinstance(issue, dict):
        return {"severity": "warning", "code": "unknown", "message": str(issue), "section": None, "track": None}
    return {
        "severity": issue.get("severity") if issue.get("severity") in ("warning", "error") else "warning",
        "code": str(issue.get("code") or "unknown"),
        "message": str(issue.get("message") or ""),
        "section": issue.get("section"),
        "track": issue.get("track"),
    }


def tool_validate_song(ctx: ToolContext, args: dict) -> dict:
    project = _require_project(ctx)
    validator = _validator()
    try:
        raw_issues = validator.validate(project)
    except ValueError as exc:
        raise ToolFailure(_friendly(exc, "乐理校验失败"))
    issues = [_normalize_issue(i) for i in (raw_issues or [])]
    errors = sum(1 for i in issues if i["severity"] == "error")
    warnings = sum(1 for i in issues if i["severity"] == "warning")
    passed = not issues
    data = {
        "issues": issues,
        "passed": passed,
        "errors": errors,
        "warnings": warnings,
        "project_id": ctx.project_id,
    }
    if passed:
        summary = "校验通过：没有发现乐理问题 ✓"
    else:
        summary = f"发现 {len(issues)} 个问题（{errors} 个错误，{warnings} 个可优化点）"
    return _ok(summary, data)


def _coerce_actions(raw) -> list:
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            raw = json.loads(text)
        except ValueError:
            raise ToolFailure("actions 不是合法的 JSON 列表。")
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raise ToolFailure("revise_song 需要 actions 列表，例如 [{\"type\": \"fix_issues\"}]。")
    out = []
    for item in raw:
        if isinstance(item, dict):
            out.append(item)
        elif isinstance(item, str):
            out.append({"type": item.strip()})
    return out


# 校验 issue code → 中文类别（与 music/revise.py 的 _CODE_CN 保持一致；仅在展示层兜底用）
_ISSUE_CODE_CN = {
    "strong_beat_non_chord": "强拍和弦音",
    "out_of_scale": "调外音",
    "out_of_range": "音域越界",
    "monophonic_overlap": "主旋律重叠",
    "bar_overrun": "音符越界",
    "unknown_instrument": "未知乐器",
    "invalid_form": "曲式时间",
    "empty_track": "空轨",
    "empty_section": "空段",
    "no_lead": "缺少主旋律",
    "missing_section": "缺少段落",
    "invalid_chords": "和弦配置",
}


def _fix_only_summary(before_issues: list, after_issues: list) -> str:
    """纯 fix_issues 动作没有 history 可读，这里自己算一句“修了什么”的摘要。"""
    if not before_issues:
        return "校验通过，无需修正"
    codes = sorted({str(i.get("code")) for i in before_issues if isinstance(i, dict) and i.get("code")})
    code_text = "、".join(_ISSUE_CODE_CN.get(c, c) for c in codes) or "校验问题"
    fixed_count = max(0, len(before_issues) - len(after_issues))
    text = f"自动修正 {fixed_count} 项校验问题（{code_text}）"
    if after_issues:
        text += f"，仍有 {len(after_issues)} 项待处理"
    return text


def tool_revise_song(ctx: ToolContext, args: dict) -> dict:
    project = _require_project(ctx)
    actions = _coerce_actions(args.get("actions"))
    if not actions:
        raise ToolFailure("revise_song 需要至少一个 action，例如 [{\"type\": \"fix_issues\"}]。")
    revise = _revise_module()
    before_history_len = len(((project.get("revision") or {}).get("history")) or [])
    fix_only = all(isinstance(a, dict) and a.get("type") == "fix_issues" for a in actions)
    before_issues: list = []
    if fix_only:
        try:
            from ..music import validator as validator_mod

            before_issues = [_normalize_issue(i) for i in (validator_mod.validate(project) or [])]
        except Exception:  # noqa: BLE001
            before_issues = []
    try:
        new_project = revise.apply_revision(project, actions)
    except ValueError as exc:
        raise ToolFailure(_friendly(exc, "这次修改没法应用"))
    if not isinstance(new_project, dict):
        raise ToolFailure("修改模块没有返回有效工程。")
    if not new_project.get("id"):
        new_project["id"] = ctx.project_id
    ctx.store.save(new_project)
    revision = new_project.get("revision") or {}
    history = revision.get("history") or []
    last = history[-1] if history and isinstance(history[-1], dict) else {}
    names = ctx.names or instrument_names_map()

    # 摘要来源优先级：
    # 1) 本次确实追加了 history（有实质修改）→ 用引擎写的 history 摘要（组合动作会含“自动修正 N 项…”）；
    # 2) 纯 fix_issues（不写 history）→ 自己对比修正前后的 issues 生成摘要（不能读旧 history，否则会显示上一次修改的摘要）；
    # 3) 兜底：按 actions 生成中文摘要 / “修改已应用”。
    history_summary = ""
    if len(history) > before_history_len and last:
        history_summary = str(last.get("summary") or "").strip()
    fix_summary = ""
    if not history_summary and fix_only:
        after_issues: list = []
        try:
            from ..music import validator as validator_mod

            after_issues = [_normalize_issue(i) for i in (validator_mod.validate(new_project) or [])]
        except Exception:  # noqa: BLE001
            after_issues = []
        fix_summary = _fix_only_summary(before_issues, after_issues)
    summary = history_summary or fix_summary or intent_mod.summary_for_actions(actions, names) or "修改已应用"
    brief = project_brief(new_project)
    data = {
        "project_id": ctx.project_id,
        "actions": _jsonable(actions),
        "applied": True,
        "revision_count": _safe_int(revision.get("count")),
        "summary": summary,
        "title": brief["title"],
        "bpm": brief["bpm"],
        "mood": brief["mood"],
        "instruments": brief["instrument_names"],
        "form": brief["form"],
        "revision_history": _jsonable(history[-5:]),
    }
    return _ok(summary, data)


def tool_render_preview(ctx: ToolContext, args: dict) -> dict:
    project = _require_project(ctx)
    out_dir = str(ctx.dir())
    os.makedirs(out_dir, exist_ok=True)
    # 先把最新工程落盘，audio 端若读取 project.json 能拿到当前版本。
    ctx.store.save(project)
    try:
        from ..audio import midi as midi_mod
        from ..audio import score as score_mod
        from ..audio import synth as synth_mod
    except Exception as exc:  # noqa: BLE001
        raise ToolFailure(f"音频模块暂时不可用：{type(exc).__name__}: {exc}")
    try:
        preview = synth_mod.render_preview(project, out_dir)
        midi_files = midi_mod.write_midis(project, out_dir) or []
        score_file = score_mod.write_score(project, out_dir)
    except ValueError as exc:
        raise ToolFailure(_friendly(exc, "音频渲染失败"))
    ctx.store.save(project)
    files: list[str] = []
    if preview:
        files.append(str(preview))
    files.extend(str(f) for f in midi_files)
    if score_file:
        files.append(str(score_file))
    tracks = project.get("tracks") or []
    data = {
        "project_id": ctx.project_id,
        "files": files,
        "preview": str(preview or "preview.wav"),
        "score": str(score_file or "score.md"),
        "midi_count": len(midi_files),
        "track_count": len(tracks),
        "duration_seconds": round(_safe_float(project.get("duration_seconds")), 1),
    }
    summary = (
        f"试听音频、{len(midi_files)} 条分轨 MIDI 与简谱已生成"
        f"（约 {data['duration_seconds']} 秒，共 {len(tracks)} 条轨）"
    )
    return _ok(summary, data)


def _ensure_title_cover_fields(project: dict) -> None:
    """确保 title_options（>=3）与 cover 字段齐全（不改已有效的值）。"""
    style = project.get("style") or {}
    cover = project.get("cover")
    if not isinstance(cover, dict):
        cover = {}
        project["cover"] = cover
    title = _as_str(project.get("title"))
    options: list[str] = []
    for item in project.get("title_options") or []:
        text = _as_str(item)
        if text and text not in options:
            options.append(text)
    if title and title not in options:
        options.insert(0, title)

    # 用封面标语 / 风格 tagline 生成候选标题
    candidates: list[str] = []
    for source in (_as_str(cover.get("tagline")), _as_str(style.get("tagline")), _as_str(style.get("name"))):
        for part in re.split(r"[，,。；;：:、！!？?\s]+", source):
            part = part.strip(" ·—-《》「」\"'“”")
            if 2 <= len(part) <= 12 and part not in candidates and part not in options and part != title:
                candidates.append(part)
    fallback = ["风的回信", "雨后的旋律", "未寄出的歌", "夜色回声", "远方的灯"]
    for name in fallback:
        if name not in options and name not in candidates and name != title:
            candidates.append(name)
    while len(options) < 3 and candidates:
        options.append(candidates.pop(0))
    project["title_options"] = options
    if not title and options:
        project["title"] = options[0]

    # cover 字段兜底
    if not _as_str(cover.get("image")):
        cover["image"] = "cover.png"
    if not _as_str(cover.get("prompt")):
        keywords = style.get("keywords") or []
        scene = _as_str(cover.get("scene")) or _as_str(style.get("cover_scene")) or _as_str(style.get("tagline"))
        mood = _as_str(project.get("mood"))
        parts = ["Square album cover", _as_str(style.get("name_en")) or _as_str(style.get("name"))]
        if mood:
            parts.append(mood)
        if keywords:
            parts.append(", ".join(str(k) for k in keywords[:6]))
        if scene:
            parts.append(scene)
        parts.append("instrumental music artwork, warm editorial design, no text, no watermark, no logo")
        cover["prompt"] = ", ".join(p for p in parts if p)
    if not _as_str(cover.get("tagline")):
        cover["tagline"] = _as_str(cover.get("scene")) or _as_str(style.get("tagline")) or f"一首关于{_as_str(project.get('mood')) or '此刻心情'}的歌"
    if not _as_str(cover.get("scene")):
        cover["scene"] = _as_str(style.get("cover_scene")) or _as_str(style.get("tagline")) or ""
    if not isinstance(cover.get("palette"), list) or not cover.get("palette"):
        cover["palette"] = list(style.get("palette") or ["#1d3b2f", "#e8d8b0", "#c9823b", "#7fb3a3"])


def tool_make_title_cover(ctx: ToolContext, args: dict) -> dict:
    project = _require_project(ctx)
    _ensure_title_cover_fields(project)
    out_dir = str(ctx.dir())
    os.makedirs(out_dir, exist_ok=True)
    try:
        from ..audio import cover as cover_mod
    except Exception as exc:  # noqa: BLE001
        raise ToolFailure(f"封面模块暂时不可用：{type(exc).__name__}: {exc}")
    try:
        image = cover_mod.generate_cover(project, out_dir)
    except ValueError as exc:
        raise ToolFailure(_friendly(exc, "封面生成失败"))
    ctx.store.save(project)
    cover = project.get("cover") or {}
    options = project.get("title_options") or []
    data = {
        "project_id": ctx.project_id,
        "title": project.get("title") or "",
        "title_options": options,
        "cover": {
            "image": str(image or cover.get("image") or "cover.png"),
            "prompt": cover.get("prompt") or "",
            "tagline": cover.get("tagline") or "",
            "scene": cover.get("scene") or "",
            "palette": cover.get("palette") or [],
        },
        "files": [str(image or "cover.png"), "cover_prompt.txt"],
    }
    summary = f"封面已生成，标题《{project.get('title') or ''}》，备选：{'、'.join(options[:3])}"
    return _ok(summary, data)


def tool_export_package(ctx: ToolContext, args: dict) -> dict:
    project = _require_project(ctx)
    out_dir = str(ctx.dir())
    os.makedirs(out_dir, exist_ok=True)
    ctx.store.save(project)
    try:
        from ..audio import package as package_mod
    except Exception as exc:  # noqa: BLE001
        raise ToolFailure(f"打包模块暂时不可用：{type(exc).__name__}: {exc}")
    try:
        result = package_mod.export_package(project, out_dir)
    except ValueError as exc:
        raise ToolFailure(_friendly(exc, "制作包导出失败"))
    if not isinstance(result, dict):
        result = {}
    zip_name = str(result.get("zip") or "package.zip")
    files = result.get("files") or []
    if not isinstance(files, list):
        files = []
    files = [
        {"path": str(f.get("path")), "label": str(f.get("label") or f.get("path"))}
        if isinstance(f, dict)
        else {"path": str(f), "label": str(f)}
        for f in files
        if (isinstance(f, dict) and f.get("path")) or (isinstance(f, str) and f)
    ]
    data = {
        "project_id": ctx.project_id,
        "zip": zip_name,
        "zip_url": f"/api/projects/{ctx.project_id}/package.zip",
        "files": files,
        "title": project.get("title") or "",
    }
    summary = f"制作包已打包：{len(files)} 个文件 + {zip_name}"
    return _ok(summary, data)


# 词条匹配时忽略的问句停用词
_TERM_STOP_RE = re.compile(
    r"是什么|什么是|为什么|怎么样|怎么|哪些|哪个|介绍|讲讲|讲一讲|说说|说一说|科普|一下|请问|知道|了解|关于|"
    r"这个|那个|音乐|风格|乐器|的|吗|呢|吧|啊|和|与|及|有|是|在|我|想|能|可以|请|了"
)


def _term_tokens(topic: str) -> list[str]:
    text = re.sub(r"[？?！!，,。；;：:\s]+", " ", topic or "")
    text = _TERM_STOP_RE.sub(" ", text)
    return [tok for tok in text.split() if len(tok) >= 1]


def tool_get_music_terms(ctx: ToolContext, args: dict) -> dict:
    knowledge = _knowledge()
    lexicon = knowledge.get_lexicon() or {}
    if not isinstance(lexicon, dict):
        lexicon = {}
    terms = lexicon.get("terms") or []
    if not isinstance(terms, list):
        terms = []
    topic = _as_str(args.get("topic") or args.get("query") or args.get("term"))
    matched: list[dict] = []
    if topic:
        tokens = _term_tokens(topic) or [topic]
        topic_l = topic.lower()
        strong: list[dict] = []
        weak: list[dict] = []
        for term in terms:
            if not isinstance(term, dict):
                continue
            hay = " ".join(str(term.get(k, "")) for k in ("id", "name", "name_en", "plain", "example", "in_this_app")).lower()
            name = str(term.get("name") or "").lower()
            if any(tok and (tok in name or name in tok) for tok in tokens) or (name and name in topic_l) or topic_l in hay:
                strong.append(term)
            elif any(tok and tok in hay for tok in tokens):
                weak.append(term)
        matched = (strong or weak)[:6]
    if topic and matched:
        data = {
            "topic": topic,
            "matched": True,
            "terms": matched,
            "lexicon": {"title": lexicon.get("title", ""), "intro": lexicon.get("intro", ""), "terms": matched},
            "map": lexicon.get("map") or [],
        }
        summary = f"找到 {len(matched)} 个相关词条：{'、'.join(str(t.get('name', '')) for t in matched)}"
    else:
        data = {
            "topic": topic,
            "matched": False,
            "terms": terms,
            "lexicon": lexicon,
            "map": lexicon.get("map") or [],
        }
        if topic:
            summary = f"词条里没有直接对应「{topic}」的，已返回全部 {len(terms)} 个词条供参考"
        else:
            summary = f"音乐小课堂共 {len(terms)} 个词条"
    return _ok(summary, data)


TOOLS = {
    "get_style_card": tool_get_style_card,
    "compose_song": tool_compose_song,
    "validate_song": tool_validate_song,
    "revise_song": tool_revise_song,
    "render_preview": tool_render_preview,
    "make_title_cover": tool_make_title_cover,
    "export_package": tool_export_package,
    "get_music_terms": tool_get_music_terms,
}


# ---------------------------------------------------------------------------
# tool_end.detail 摘要（不要把巨量 notes 塞进事件）
# ---------------------------------------------------------------------------

def _brief_detail(name: str, result: dict) -> dict:
    data = result.get("data") or {}
    if not result.get("ok"):
        detail = {"error": str(result.get("error") or "工具执行失败")[:300]}
        if isinstance(data, dict) and data.get("project_id"):
            detail["project_id"] = data.get("project_id")
        return detail
    if name == "get_style_card":
        return {
            "style_id": data.get("style_id") or data.get("id"),
            "name": data.get("name"),
            "bpm_range": data.get("bpm_range"),
            "default_instruments": data.get("default_instruments"),
        }
    if name == "compose_song":
        return {
            "project_id": data.get("project_id"),
            "title": data.get("title"),
            "style": data.get("style_name"),
            "bpm": data.get("bpm"),
            "meter": data.get("meter"),
            "key": data.get("key"),
            "key_display": data.get("key_display"),
            "mode": data.get("mode"),
            "emotion_arc": (data.get("emotion_arc") or {}).get("name"),
            "duration_seconds": data.get("duration_seconds"),
            "bars": data.get("bars"),
            "instruments": [i.get("name") for i in data.get("instruments", []) if isinstance(i, dict)],
            "motif": (data.get("motif") or {}).get("name"),
            "form": [f"{f.get('name')}({f.get('bars')}小节,能量{f.get('energy')})" for f in data.get("form", []) if isinstance(f, dict)],
        }
    if name == "validate_song":
        issues = data.get("issues") or []
        return {
            "passed": data.get("passed"),
            "errors": data.get("errors"),
            "warnings": data.get("warnings"),
            "issue_count": len(issues),
            "issues": [f"[{i.get('severity')}] {i.get('message')}" for i in issues[:8] if isinstance(i, dict)],
        }
    if name == "revise_song":
        return {
            "project_id": data.get("project_id"),
            "summary": data.get("summary"),
            "actions": [a.get("type") for a in data.get("actions", []) if isinstance(a, dict)],
            "revision_count": data.get("revision_count"),
            "title": data.get("title"),
            "bpm": data.get("bpm"),
            "instruments": data.get("instruments"),
        }
    if name == "render_preview":
        return {
            "files": data.get("files") or [],
            "preview": data.get("preview"),
            "duration_seconds": data.get("duration_seconds"),
        }
    if name == "make_title_cover":
        cover = data.get("cover") or {}
        return {
            "title": data.get("title"),
            "title_options": data.get("title_options") or [],
            "cover": cover.get("image"),
            "tagline": cover.get("tagline"),
            "files": data.get("files") or [],
        }
    if name == "export_package":
        return {
            "zip": data.get("zip"),
            "zip_url": data.get("zip_url"),
            "file_count": len(data.get("files") or []),
            "files": [f.get("path") for f in (data.get("files") or []) if isinstance(f, dict)],
        }
    if name == "get_music_terms":
        terms = data.get("terms") or []
        return {
            "matched": data.get("matched"),
            "topic": data.get("topic"),
            "terms": [t.get("name") for t in terms if isinstance(t, dict)],
        }
    # 通用兜底：浅拷贝 + 去掉巨量字段
    out = {}
    for key, value in (data or {}).items():
        if key in ("issue", "notes", "tracks", "project", "lexicon", "map"):
            continue
        out[key] = value
    return _jsonable(out)


# ---------------------------------------------------------------------------
# 校验 → 修正 → 再校验（最多 2 轮；有 error 则 regenerate_all 重试）
# ---------------------------------------------------------------------------

def validate_and_fix(runner: ToolRunner, max_fix_rounds: int = 2, max_regen: int = 1) -> dict:
    """新歌 / 修改 / LLM 护栏共用：validate → fix_issues → validate（≤2 轮）；error 则 regenerate_all 重试。

    事件由 runner 发出（tool_start/tool_end/validation），重生成时额外发 warning。
    返回：
        {"ok": bool, "issues": [...], "passed": bool, "error": str|None,
         "fix_rounds": int, "regen_count": int, "initial_issues": int,
         "initial_errors": int, "initial_warnings": int}
    """
    info = {
        "ok": False,
        "issues": [],
        "passed": False,
        "error": None,
        "fix_rounds": 0,
        "regen_count": 0,
        "initial_issues": 0,
        "initial_errors": 0,
        "initial_warnings": 0,
    }
    first = runner.run("validate_song", {})
    if not first.get("ok"):
        info["error"] = first.get("error") or "校验失败"
        return info
    issues = list((first.get("data") or {}).get("issues") or [])
    info["initial_issues"] = len(issues)
    info["initial_errors"] = sum(1 for i in issues if isinstance(i, dict) and i.get("severity") == "error")
    info["initial_warnings"] = sum(1 for i in issues if isinstance(i, dict) and i.get("severity") == "warning")
    regen_used = 0
    while issues:
        has_error = any(isinstance(i, dict) and i.get("severity") == "error" for i in issues)
        if has_error:
            if regen_used >= max_regen:
                break
            regen_used += 1
            runner.emit(
                {
                    "type": "warning",
                    "text": "校验发现结构性问题（错误级），正在重新生成整首谱面，再校验一遍。",
                }
            )
            rr = runner.run("revise_song", {"actions": [{"type": "regenerate_all"}]})
            if not rr.get("ok"):
                info["error"] = rr.get("error") or "重新生成失败"
                break
            info["regen_count"] += 1
        elif info["fix_rounds"] < max_fix_rounds:
            info["fix_rounds"] += 1
            rr = runner.run("revise_song", {"actions": [{"type": "fix_issues"}]})
            if not rr.get("ok"):
                if regen_used >= max_regen:
                    info["error"] = rr.get("error") or "自动修正失败"
                    break
                regen_used += 1
                runner.emit(
                    {
                        "type": "warning",
                        "text": f"自动修正没有成功（{rr.get('error') or '未知原因'}），已改为重新生成整首谱面再校验。",
                    }
                )
                rr2 = runner.run("revise_song", {"actions": [{"type": "regenerate_all"}]})
                if not rr2.get("ok"):
                    info["error"] = rr2.get("error") or "重新生成失败"
                    break
                info["regen_count"] += 1
        else:
            break
        check = runner.run("validate_song", {})
        if not check.get("ok"):
            info["error"] = check.get("error") or "校验失败"
            break
        issues = list((check.get("data") or {}).get("issues") or [])
    info["issues"] = issues
    info["passed"] = not issues
    info["ok"] = True
    return info
