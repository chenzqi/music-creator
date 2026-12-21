"""本地规则规划器（无需 API Key 的“制作人脑”）。

负责三条路径（docs/CONTRACT.md §6.3）：
- 新歌：合并 params 与 message 里的曲风/乐器/情绪/时长/复杂度 → 标准流程
  compose → validate → (fix_issues → validate，≤2 轮；有 error 则 regenerate_all 重试)
  → render_preview → make_title_cover → export_package → 交付说明。
- 修改：intent 解析 → 预检/适配 → revise_song → validate → fix → validate
  → render → make_title_cover → export → 修改说明。
- 知识问答：无工程且是介绍/术语/风格问题 → 用 knowledge/lexicon（可调工具）回答
  → result(project_id=None, message=answer)。

设计：流程中每一步都通过 ToolRunner 发 tool_start / tool_end / validation 事件，
阶段之间用制作人口吻的 narration 串起来（不是隐藏思维链）；异常统一转成 error 事件，
绝不会无限循环或返回“成功但缺少文件”的结果。
"""
from __future__ import annotations

import re

from . import intent, song_options
from .tools import (
    ToolContext,
    ToolFailure,
    ToolRunner,
    _as_int,
    _as_str,
    _as_str_list,
    instrument_names_map,
    project_brief,
    validate_and_fix,
)

PERC_IDS = {"drum_kit", "bodhran", "frame_drum"}
ROLE_ZH = {"lead": "主旋律", "harmony": "和声", "bass": "低音", "rhythm": "节奏"}
_BA_CLASSIFIER = {
    "fiddle", "cello", "tin_whistle", "flute", "recorder", "ney", "dizi", "erhu",
    "harp", "lyre", "acoustic_guitar", "electric_guitar", "bass", "guzheng", "strings",
}


def _knowledge():
    from .. import knowledge

    return knowledge


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def run_local_planner(message, params=None, project_id=None, store=None, emit=None, llm_config=None):
    """本地规划器主入口。返回 {"ok", "project_id", "message", ...}。

    注意：plan 事件由 runtime 统一发出；本函数只发 narration / tool_* / validation /
    revision / warning / result / error。
    """
    if store is None:
        from ..store import ProjectStore

        store = ProjectStore()
    ctx = ToolContext(store, project_id, emit)
    ctx.mode = "local"
    ctx.names = instrument_names_map()
    runner = ToolRunner(ctx)
    text = message if isinstance(message, str) else ""
    params = params if isinstance(params, dict) else None

    if project_id:
        try:
            project = ctx.require_project()
        except ToolFailure as exc:
            return _fail(runner, str(exc))
        return _run_modify(runner, ctx, text, project)

    if intent.looks_like_knowledge_question(text, params):
        return _run_knowledge(runner, ctx, text, project=None, project_id=None)
    return _run_new_song(runner, ctx, text, params)


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _fail(runner: ToolRunner, message: str, project_id=None) -> dict:
    runner.emit({"type": "error", "message": message})
    return {"ok": False, "project_id": project_id, "message": "", "error": message}


def _result(runner: ToolRunner, project_id, message: str, **extra) -> dict:
    event = {"type": "result", "project_id": project_id, "message": message}
    event.update({k: v for k, v in extra.items() if k in ("answer", "title")})
    runner.emit(event)
    return {"ok": True, "project_id": project_id, "message": message, "mode": runner.ctx.mode}


def _role_zh(role) -> str:
    return ROLE_ZH.get(str(role), str(role or "声部"))


def _is_auto_value(value) -> bool:
    """v1.2 进阶参数的“未指定”写法：None / "" / "auto" / "自动" 等。"""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in ("", "auto", "自动", "随曲风", "ai", "none", "null")
    return False


def _advance_summary(adv: dict, project: dict | None = None) -> str:
    """把进阶设定（key/mode/meter/emotion_arc）拼成一句中文；优先用 project 里的最终值。"""
    project = project if isinstance(project, dict) else {}
    bits: list[str] = []
    key_display = project.get("key_display") or ""
    key = project.get("key") or ""
    if key_display:
        bits.append(f"调性 {key_display}" + (f"（{key}）" if key and key != key_display else ""))
    elif key:
        bits.append(f"调性 {key}")
    meter = project.get("meter") or adv.get("meter") or ""
    if meter:
        bits.append(f"{meter} 拍")
    arc = adv.get("emotion_arc")
    if isinstance(project.get("emotion_arc"), dict) and project["emotion_arc"].get("name"):
        arc = project["emotion_arc"].get("name")
    elif arc:
        arc = song_options.arc_name(arc)
    if arc:
        bits.append(f"情绪走向「{arc}」")
    return "、".join(bits)


def _display_name(name) -> str:
    """展示名去掉末尾括注：如“小提琴（民谣提琴）” → “小提琴”（避免“小提琴（民谣提琴）（和声）”这种叠括号）。"""
    text = str(name or "").strip()
    return re.sub(r"\s*[（(][^（）()]*[）)]\s*$", "", text).strip() or text


def _inst_meta(knowledge, iid: str) -> dict:
    try:
        meta = knowledge.get_instrument(iid)
    except Exception:  # noqa: BLE001
        meta = None
    return meta if isinstance(meta, dict) else {}


def _can_lead(knowledge, iid: str) -> bool:
    meta = _inst_meta(knowledge, iid)
    roles = meta.get("roles")
    if isinstance(roles, list):
        return "lead" in roles
    return iid in intent.LEAD_CAPABLE


def _is_perc(knowledge, iid: str) -> bool:
    meta = _inst_meta(knowledge, iid)
    return meta.get("family") == "percussion" or iid in PERC_IDS


def _names_of(ids, names: dict) -> str:
    return "、".join(names.get(i, i) for i in ids)


# ---------------------------------------------------------------------------
# 新歌
# ---------------------------------------------------------------------------

def _run_new_song(runner: ToolRunner, ctx: ToolContext, message: str, params: dict | None) -> dict:
    knowledge = _knowledge()
    store = ctx.store
    names = ctx.names
    params = params if isinstance(params, dict) else {}
    parsed = intent.extract_song_params(message or "")
    warnings: list[str] = []

    # ---- 曲风 ----
    style_candidates = []
    for cand in (parsed.get("style_id"), _as_str(params.get("style_id") or params.get("style"))):
        if cand and cand not in style_candidates:
            style_candidates.append(cand)
    style = None
    style_id = None
    for cand in style_candidates:
        st = knowledge.get_style(cand)
        if isinstance(st, dict):
            style = st
            style_id = st.get("id") or cand
            break
        warnings.append(f"曲风「{cand}」暂不支持，已改用凯尔特民谣来做。")
    if style is None:
        style = knowledge.get_style("celtic")
        if not isinstance(style, dict):
            return _fail(runner, "风格数据暂时不可用，没法开始作曲。请检查 data/styles.json。")
        style_id = style.get("id") or "celtic"
        if not style_candidates:
            warnings.append("没指定曲风，我先按凯尔特民谣来写；想换风格随时告诉我。")
    style_name = style.get("name") or style_id

    # ---- 乐器 ----
    inst_meta_all = knowledge.get_instruments() or {}
    allowed = [str(x) for x in (style.get("instruments") or [])]
    defaults = [str(x) for x in (style.get("default_instruments") or [])]
    if not allowed:
        allowed = list(inst_meta_all.keys())
    if not defaults:
        defaults = [i for i in allowed if _can_lead(knowledge, i)][:1] + [
            i for i in allowed if not _can_lead(knowledge, i)
        ][:2]
    param_inst = _as_str_list(
        params.get("instruments") if params.get("instruments") is not None else params.get("instrument")
    )
    msg_inst = list(parsed.get("instruments") or [])
    requested: list[str] = []
    for iid in list(param_inst) + list(msg_inst):
        if iid not in requested:
            requested.append(iid)

    instruments: list[str] = []
    dropped: list[str] = []
    if requested:
        for iid in requested:
            if iid not in inst_meta_all:
                dropped.append(iid)
                continue
            if iid not in allowed:
                dropped.append(iid)
                continue
            if iid not in instruments:
                instruments.append(iid)
        if dropped:
            avail = _names_of(allowed, names) or "风格默认乐器"
            warnings.append(
                f"「{style_name}」里没有 {_names_of(dropped, names)}，已跳过；这个风格可以选：{avail}。"
            )
        if not instruments:
            instruments = list(defaults)
            warnings.append("没有可用的乐器选择，已改用该风格的默认编制。")
    else:
        instruments = list(defaults)

    if not any(_can_lead(knowledge, i) for i in instruments):
        lead_candidates = [i for i in defaults if _can_lead(knowledge, i)] or [
            i for i in allowed if _can_lead(knowledge, i)
        ]
        if lead_candidates:
            lead = lead_candidates[0]
            if lead not in instruments:
                instruments.insert(0, lead)
            warnings.append(f"你选的乐器里没有能当主旋律的，我按风格默认补了一件{names.get(lead, lead)}。")
        else:
            warnings.append("没有找到能当主旋律的乐器，我先让作曲引擎用现有乐器写主旋律。")

    # ---- 情绪 ----
    mood_parts: list[str] = []
    for source in (_as_str(params.get("mood")), _as_str(parsed.get("mood"))):
        for part in re.split(r"[、,，/|]+", source):
            part = part.strip()
            if part and part not in mood_parts:
                mood_parts.append(part)
    mood = "、".join(mood_parts)

    # ---- 时长 ----
    raw_duration = parsed.get("duration_seconds")
    if raw_duration is None:
        raw_duration = _as_int(
            params.get("duration_seconds") if params.get("duration_seconds") is not None else params.get("duration")
        )
    if raw_duration is None:
        raw_duration = 60
    duration = int(raw_duration)
    if duration < 15 or duration > 180:
        clamped = max(15, min(180, duration))
        warnings.append(f"时长 {duration} 秒超出支持范围（15–180 秒），已按 {clamped} 秒来做。")
        duration = clamped

    # ---- 复杂度 / BPM / 标题 / 种子 ----
    complexity = parsed.get("complexity") or _as_str(params.get("complexity")).lower() or "standard"
    if complexity not in ("simple", "standard"):
        warnings.append(f"复杂度「{complexity}」不认识，已按标准版来做。")
        complexity = "standard"

    bpm = parsed.get("bpm")
    if bpm is None:
        bpm = _as_int(params.get("bpm"))
    if bpm is not None and not (50 <= bpm <= 180):
        warnings.append(f"速度 {bpm} BPM 超出 50–180 的范围，已忽略，用风格默认速度。")
        bpm = None

    title = parsed.get("title") or _as_str(params.get("title")) or None
    seed = _as_int(params.get("seed"))

    # ---- v1.2 进阶设定：key / mode / meter / emotion_arc ----
    # UI 的 params 为主；params 未指定（auto/空）时才采用消息里解析出的值。
    # 非法值不传给引擎：给中文 warning 并回退到该风格默认（不崩）。
    adv_raw: dict = {}
    for field in ("key", "mode", "meter", "emotion_arc"):
        pv = params.get(field)
        if pv is not None and not _is_auto_value(pv):
            adv_raw[field] = pv
        elif parsed.get(field):
            adv_raw[field] = parsed[field]
    adv_clean, adv_errors = song_options.normalize_advanced(adv_raw, style)
    for err in adv_errors:
        warnings.append(f"{err.rstrip('。')}，已改用该风格默认。")

    # ---- 开场旁白 ----
    mood_text = mood or "风格默认情绪"
    complexity_text = "简单版" if complexity == "simple" else "标准版"
    adv_bits: list[str] = []
    if "key" in adv_clean:
        adv_bits.append(f"主音 {adv_clean['key']}")
    if "mode" in adv_clean:
        adv_bits.append(f"调式「{song_options.mode_name(adv_clean['mode'])}」")
    if "meter" in adv_clean:
        adv_bits.append(f"{adv_clean['meter']} 拍")
    if "emotion_arc" in adv_clean:
        adv_bits.append(f"情绪走向「{song_options.arc_name(adv_clean['emotion_arc'])}」")
    adv_text = ("；进阶设定：" + "、".join(adv_bits)) if adv_bits else ""
    runner.emit(
        {
            "type": "narration",
            "text": (
                f"收到！这次做一首「{style_name}」：{mood_text}，约 {duration} 秒，{complexity_text}编配，"
                f"乐器用 {_names_of(instruments, names)}{adv_text}。我先把动机和六段曲式写出来，再交给乐理校验挑毛病。"
            ),
        }
    )
    for text in warnings:
        runner.emit({"type": "warning", "text": text})

    # ---- 1) compose ----
    compose_args = {
        "style_id": style_id,
        "instruments": instruments,
        "duration_seconds": duration,
        "complexity": complexity,
    }
    if mood:
        compose_args["mood"] = mood
    if bpm is not None:
        compose_args["bpm"] = bpm
    if title:
        compose_args["title"] = title
    if seed is not None:
        compose_args["seed"] = seed
    compose_args.update(adv_clean)

    res = runner.run("compose_song", compose_args)
    if not res.get("ok"):
        return _fail(runner, f"作曲引擎没能开始：{res.get('error') or '未知原因'}")
    pid = ctx.project_id
    try:
        project = store.load(pid)
    except Exception as exc:  # noqa: BLE001
        return _fail(runner, f"作品保存后读取失败：{type(exc).__name__}")
    brief = project_brief(project)
    arc_brief = brief.get("emotion_arc") or {}
    key_text = brief.get("key_display") or brief.get("key") or ""
    arc_sentence = f"，情绪走向「{arc_brief.get('name')}」" if arc_brief.get("name") else ""
    runner.emit(
        {
            "type": "narration",
            "text": (
                f"初稿出来了：《{brief['title']}》，{brief['bars']} 小节，{brief['bpm']} BPM，{brief['meter']}，"
                f"{key_text}{arc_sentence}。接下来做乐理校验：强拍是否踩在和弦音上、音域和调内音是否合格。"
            ),
        }
    )

    # ---- 2) validate → fix → validate ----
    val_info = validate_and_fix(runner, max_fix_rounds=2, max_regen=1)
    _narrate_validation(runner, val_info, is_modify=False)

    # ---- 3) render → 4) cover → 5) export ----
    delivery = _render_cover_export(runner, ctx, is_modify=False)
    if not delivery.get("ok"):
        return _fail(runner, delivery.get("error") or "交付环节失败", project_id=pid)

    # ---- 6) 交付说明 ----
    try:
        project = store.load(pid)
        style_now = knowledge.get_style((project.get("style") or {}).get("id")) or style
    except Exception:  # noqa: BLE001
        project, style_now = project, style
    msg = build_delivery_message(project, val_info=val_info, warnings=warnings, is_modify=False, style=style_now)
    return _result(runner, pid, msg)


def _narrate_validation(runner: ToolRunner, val_info: dict, is_modify: bool) -> None:
    """把“发现 → 修正 → 通过”的结果用制作人口吻说一句。"""
    if not val_info.get("ok"):
        runner.emit(
            {
                "type": "narration",
                "text": "乐理校验这一步没跑通（不是谱面的问题），我先继续往下做；交付说明里会标注，你也可以稍后让我「修复一下」。",
            }
        )
        return
    initial = val_info.get("initial_issues", 0)
    if initial == 0:
        text = "改完复检：乐理上没有问题 ✓" if is_modify else "乐理校验一次通过 ✓ 强拍和弦音、音域、调内音都没问题，不用修。"
    else:
        prefix = "改完复检" if is_modify else "校验"
        text = (
            f"{prefix}发现 {initial} 处可优化点（{val_info.get('initial_warnings', 0)} 个提醒、"
            f"{val_info.get('initial_errors', 0)} 个错误）。"
        )
        if val_info.get("regen_count"):
            text += "先重新生成了一遍整首谱面，再"
        if val_info.get("fix_rounds"):
            text += f"让修改引擎自动修了 {val_info.get('fix_rounds')} 轮，"
        if val_info.get("passed"):
            text += "复检通过 ✓。"
        else:
            text += f"复检后还剩 {len(val_info.get('issues') or [])} 个提醒没清掉（不影响试听）。"
    runner.emit({"type": "narration", "text": text})


def _render_cover_export(runner: ToolRunner, ctx: ToolContext, *, is_modify: bool) -> dict:
    """渲染试听 → 标题封面 → 打包；返回 {"ok", ...}，失败时带中文 error。"""
    if is_modify:
        runner.emit(
            {
                "type": "narration",
                "text": "谱面改好了，重新渲染试听音频、分轨 MIDI 和简谱，让修改立刻能听到。",
            }
        )
    else:
        runner.emit(
            {
                "type": "narration",
                "text": "谱面定稿了，开始渲染试听音频、分轨 MIDI 和简谱；这一步把音符变成真正能听的声音。",
            }
        )
    render_res = runner.run("render_preview", {})
    if not render_res.get("ok"):
        return {"ok": False, "stage": "render", "error": f"试听渲染没成功：{render_res.get('error') or '未知原因'}"}

    runner.emit(
        {
            "type": "narration",
            "text": "试听和分轨出来了。接着起标题、画封面——封面会按曲风色板和场景来设计。",
        }
    )
    cover_res = runner.run("make_title_cover", {})
    if not cover_res.get("ok"):
        runner.emit(
            {
                "type": "warning",
                "text": f"封面这一步没成功（{cover_res.get('error') or '未知原因'}），我在打包时会再补一次。",
            }
        )
    runner.emit(
        {
            "type": "narration",
            "text": "所有文件都齐了，正在打包成「单曲制作包」：试听 + 分轨 MIDI + 简谱 + 制作指南 + 封面 + Suno 提示词。",
        }
    )
    export_res = runner.run("export_package", {})
    if not export_res.get("ok"):
        return {
            "ok": False,
            "stage": "export",
            "error": f"制作包打包没成功：{export_res.get('error') or '未知原因'}",
        }
    return {"ok": True, "render": render_res, "cover": cover_res, "export": export_res}


# ---------------------------------------------------------------------------
# 修改
# ---------------------------------------------------------------------------

def _norm_section(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text in intent.SECTIONS:
        return text
    if text.lower() in ("all", "整首", "全曲", "全部", "整首歌"):
        return "all"
    found = intent.find_sections(text)
    if found:
        return found[0]
    key = intent._SECTION_LOOKUP.get(text.lower())  # noqa: SLF001 - 同包复用词表
    return key


def _hints(project: dict | None) -> str:
    examples = [
        "「B 段更活泼一点」",
        "「节奏快一点」",
        "「加一把小提琴」",
        "「把竖琴换成小提琴」",
        "「主旋律换成小提琴」",
        "「去掉竖琴」",
        "「重新生成 B 段」",
        "「换一个标题」",
        "「标题改成《雨夜》」",
        "「情绪改成忧伤」",
        "「改成简单版」",
    ]
    return "可以试试这样说：\n" + "\n".join("• " + e for e in examples)


def _run_modify(runner: ToolRunner, ctx: ToolContext, message: str, project: dict) -> dict:
    knowledge = _knowledge()
    store = ctx.store
    names = ctx.names
    pid = project.get("id") or ctx.project_id
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    style_id = style.get("id") or ""
    style_card = knowledge.get_style(style_id) if style_id else None
    if not isinstance(style_card, dict):
        style_card = style if style else {}
    style_name = style_card.get("name") or style.get("name") or style_id or "这首作品"

    intent_result = intent.parse_intent(message, project, names)
    actions = intent_result.get("actions") or []

    if not actions:
        # 纯知识问题（例如“B 段是什么”“为什么小调忧伤”）：回答但不改工程，保留当前工程 id。
        if intent.looks_like_knowledge_question(message, None):
            return _run_knowledge(runner, ctx, message, project=project, project_id=pid)
        notes = list(intent_result.get("notes") or [])
        lines = []
        if notes:
            lines.append("\n".join(notes))
        lines.append("这句话我还没完全听懂，所以没有改动《%s》。" % (project.get("title") or "这首作品"))
        lines.append(_hints(project))
        msg = "\n\n".join(lines)
        runner.emit(
            {
                "type": "narration",
                "text": "我试着理解了一下，不过这次没抓到可以执行的修改，先跟你说说怎么改。",
            }
        )
        return _result(runner, pid, msg)

    old_title = project.get("title") or ""
    allowed = [str(x) for x in (style_card.get("instruments") or [])]

    # fix_issues 是内部自动修复动作：本地流程本来就会 validate → fix → validate，
    # 不把它当作“用户谱面修改”传给 revise（有 error 时它会抛错，交给 validate_and_fix 走 regenerate_all）。
    fix_requested = any(isinstance(a, dict) and a.get("type") == "fix_issues" for a in actions)
    non_fix_actions = [a for a in actions if not (isinstance(a, dict) and a.get("type") == "fix_issues")]
    adapt_notes: list[str] = []
    if fix_requested and not non_fix_actions:
        valid_actions, skipped = [], []
        force_fix = True
    else:
        valid_actions, skipped, adapt_notes = _precheck_actions(
            non_fix_actions, project, style_card, names, knowledge, allowed
        )
        force_fix = False
    notes = list(intent_result.get("notes") or []) + adapt_notes

    if not valid_actions and not force_fix:
        lines = ["这次没有改动谱面，因为："]
        for item in skipped:
            lines.append(f"• {item['summary'] or item['action'].get('type')}：{item['reason']}")
        if notes:
            lines.append("\n".join(notes))
        lines.append(_hints(project))
        runner.emit(
            {
                "type": "narration",
                "text": "这几条改动目前做不了，我把原因和可以怎么改告诉你。",
            }
        )
        return _result(runner, pid, "\n\n".join(lines))

    if force_fix and not valid_actions:
        requested_summary = "把校验发现的小问题修掉"
        runner.emit({"type": "narration", "text": "好，我重新校验一遍，把能自动修的小问题都修掉，然后重新渲染、打包。"})
    else:
        requested_summary = intent_result.get("summary") or intent.summary_for_actions(valid_actions, names)
        runner.emit(
            {
                "type": "narration",
                "text": f"明白：{requested_summary}。我先改谱面，然后重新做乐理校验、渲染试听、更新封面和打包。",
            }
        )
    for text in notes:
        runner.emit({"type": "warning", "text": text})

    # ---- 应用修改（批量失败时逐条重试，尽量多做成）----
    applied: list[dict] = []
    applied_summary = ""
    if valid_actions:
        res = runner.run("revise_song", {"actions": valid_actions})
        if res.get("ok"):
            applied = list(valid_actions)
            applied_summary = str((res.get("data") or {}).get("summary") or "").strip()
        else:
            runner.emit(
                {
                    "type": "warning",
                    "text": f"这批修改一次没应用成功（{res.get('error') or '未知原因'}），我逐条再试一次。",
                }
            )
            for action in valid_actions:
                one = runner.run("revise_song", {"actions": [action]})
                if one.get("ok"):
                    applied.append(action)
                else:
                    skipped.append(
                        {
                            "action": action,
                            "summary": intent.summary_for_actions([action], names),
                            "reason": one.get("error") or "应用失败",
                        }
                    )
            if not applied:
                lines = ["这次修改没能应用成功，谱面保持原样："]
                for item in skipped:
                    lines.append(f"• {item['summary'] or item['action'].get('type')}：{item['reason']}")
                lines.append(_hints(project))
                runner.emit(
                    {
                        "type": "narration",
                        "text": "修改引擎没有接受这批改动，我把原因告诉你，谱面保持原样。",
                    }
                )
                return _result(runner, pid, "\n\n".join(lines))

    if not applied_summary:
        if applied:
            applied_summary = intent.summary_for_actions(applied, names) or requested_summary
        else:
            applied_summary = requested_summary
    # 展示用摘要：没有跳过/适配说明时优先用简洁的指令摘要（如“把 B 段改得更活泼；加入小提琴”）；
    # 有跳过或适配（例如“不要鼓了”适配到宝思兰鼓）时用引擎写进 history 的精确摘要，避免文案与实际不符。
    if requested_summary and not skipped and not notes:
        display_summary = requested_summary
    else:
        display_summary = applied_summary or requested_summary
    # 用户修改被应用：revision 事件（fix_issues 自动修复不发）
    user_actions = [a for a in applied if a.get("type") not in ("fix_issues",)]
    if user_actions:
        runner.emit(
            {
                "type": "revision",
                "summary": display_summary,
                "actions": applied,
                "ok": True,
                "project_id": pid,
            }
        )

    try:
        project = store.load(pid)
    except Exception as exc:  # noqa: BLE001
        return _fail(runner, f"修改后读取作品失败：{type(exc).__name__}", project_id=pid)

    # ---- 重新校验 / 修复 / 复检 ----
    val_info = validate_and_fix(runner, max_fix_rounds=2, max_regen=1)
    _narrate_validation(runner, val_info, is_modify=True)

    # ---- 重新渲染 / 封面 / 打包 ----
    delivery = _render_cover_export(runner, ctx, is_modify=True)
    if not delivery.get("ok"):
        return _fail(runner, delivery.get("error") or "交付环节失败", project_id=pid)

    try:
        project = store.load(pid)
        style_now = knowledge.get_style((project.get("style") or {}).get("id")) or style_card
    except Exception:  # noqa: BLE001
        style_now = style_card

    msg = _build_revision_message(
        project,
        style_now,
        applied=applied,
        applied_summary=display_summary,
        val_info=val_info,
        skipped=skipped,
        notes=notes,
        old_title=old_title,
    )
    return _result(runner, pid, msg)


# ---------------------------------------------------------------------------
# 修改动作预检（把明显做不了的挑出来，给友好中文原因）
# ---------------------------------------------------------------------------

def _precheck_actions(actions, project, style_card, names, knowledge, allowed):
    """返回 (valid_actions, skipped, notes)。

    - skipped: [{"action", "summary", "reason"}]
    - notes: 自动适配说明（例如“加个鼓”在这首曲子里映射到宝思兰鼓）
    """
    inst_map = knowledge.get_instruments() or {}
    allowed_ids = list(allowed) if allowed else list(inst_map.keys())
    style_name = style_card.get("name") or (project.get("style") or {}).get("name") or "这个风格"
    current_entries = [i for i in (project.get("instruments") or []) if isinstance(i, dict)]
    current = [str(i.get("id")) for i in current_entries if i.get("id")]
    roles = {str(i.get("id")): str(i.get("role") or "") for i in current_entries if i.get("id")}
    energies = {
        str(sec.get("id")): float(sec.get("energy") or 0.5)
        for sec in (project.get("form") or [])
        if isinstance(sec, dict)
    }
    title_options = [str(t) for t in (project.get("title_options") or []) if t]
    valid: list[dict] = []
    skipped: list[dict] = []
    notes: list[str] = []

    def name(iid: str) -> str:
        meta = _inst_meta(knowledge, iid)
        return str(names.get(iid) or meta.get("name") or intent.INSTRUMENT_NAMES.get(iid) or iid)

    def skip(action, reason):
        skipped.append(
            {
                "action": action,
                "summary": intent.summary_for_actions([action], names) or str(action.get("type") or "修改"),
                "reason": reason,
            }
        )

    def lead_ids():
        return [i for i in current if roles.get(i) == "lead"]

    def lead_capable_allowed():
        return [i for i in allowed_ids if _can_lead(knowledge, i)]

    for raw in actions:
        if not isinstance(raw, dict):
            continue
        t = str(raw.get("type") or "")

        if t == "fix_issues":
            # 本地流程会自动 validate → fix → validate，这里不把 fix_issues 当用户修改传入。
            continue

        if t == "set_bpm":
            value = _as_int(raw.get("value"))
            action = dict(raw)
            if value is None:
                skip(action, "没看出想调到多少 BPM，可以说「速度调到 110」。")
                continue
            clamped = max(50, min(180, value))
            if clamped != value:
                notes.append(f"BPM {value} 超出 50–180，已调整到 {clamped}。")
            cur = _as_int(project.get("bpm"))
            if cur is not None and clamped == cur:
                skip(action, f"速度已经是 {cur} BPM 了。")
                continue
            action["value"] = clamped
            valid.append(action)
            continue

        if t == "set_energy":
            section = _norm_section(raw.get("section"))
            if not section:
                skip(raw, "没看出要改哪一段的能量，可以说「B 段更活泼一点」。")
                continue
            try:
                delta = float(raw.get("delta"))
            except (TypeError, ValueError):
                delta = 0.0
            delta = max(-0.35, min(0.35, round(delta, 2)))
            if abs(delta) < 1e-9:
                skip(raw, "能量变化量是 0，没什么可改的。")
                continue
            targets = [s for s in intent.SECTIONS if s in energies] if section == "all" else [section]
            if section != "all" and section not in energies:
                # 工程里没有这一段（例如数据异常）：按标准六段处理
                targets = [section]
            added = False
            for sid in targets:
                old = energies.get(sid, 0.5)
                new = max(0.2, min(1.0, round(old + delta, 3)))
                if abs(new - old) < 1e-6:
                    continue
                valid.append({"type": "set_energy", "section": sid, "delta": delta})
                energies[sid] = new
                added = True
            if not added:
                target_name = "整首" if section == "all" else intent.SECTION_NAMES.get(section, section)
                skip(raw, f"{target_name}的能量已经{'到顶' if delta > 0 else '很低'}了，再调也听不出变化。")
            continue

        if t == "regenerate_section":
            section = _norm_section(raw.get("section"))
            if section == "all":
                valid.append({"type": "regenerate_all"})
                continue
            if not section:
                skip(raw, "没看出要重做哪一段，可以说「重新生成 B 段」。")
                continue
            action = {"type": "regenerate_section", "section": section}
            if raw.get("seed") is not None:
                action["seed"] = raw.get("seed")
            valid.append(action)
            continue

        if t == "regenerate_all":
            action = {"type": "regenerate_all"}
            if raw.get("seed") is not None:
                action["seed"] = raw.get("seed")
            valid.append(action)
            continue

        if t == "add_instrument":
            iid = _as_str(raw.get("instrument_id") or raw.get("instrument") or raw.get("id"))
            action = {"type": "add_instrument", "instrument_id": iid}
            if not iid or iid not in inst_map:
                skip(action, f"我还不认识「{iid or '这件乐器'}」；可以说「加一把小提琴」「加入长笛」「来点鼓」。")
                continue
            # 打击乐泛称适配：曲子里只有一种打击乐时，“加个鼓”自动落到它身上。
            if iid in PERC_IDS and iid not in allowed_ids and iid not in current:
                percs = [p for p in allowed_ids if _is_perc(knowledge, p)]
                if len(percs) == 1:
                    target = percs[0]
                    notes.append(f"这首《{style_name}》里用的是{name(target)}，我按它来处理。")
                    iid = target
                    action = {"type": "add_instrument", "instrument_id": iid}
            if iid in current:
                skip(action, f"「{name(iid)}」已经在编制里了。")
                continue
            if iid not in allowed_ids:
                skip(action, f"《{style_name}》里没有{name(iid)}；这个风格可以选：{_names_of(allowed_ids, names)}。")
                continue
            action = {"type": "add_instrument", "instrument_id": iid}
            valid.append(action)
            current.append(iid)
            role = ""
            meta_roles = _inst_meta(knowledge, iid).get("roles") or []
            if "lead" in meta_roles and not lead_ids():
                role = "lead"
            elif "harmony" in meta_roles:
                role = "harmony"
            elif "bass" in meta_roles:
                role = "bass"
            elif "rhythm" in meta_roles:
                role = "rhythm"
            else:
                role = "harmony"
            roles[iid] = role
            continue

        if t == "remove_instrument":
            iid = _as_str(raw.get("instrument_id") or raw.get("instrument") or raw.get("id"))
            action = {"type": "remove_instrument", "instrument_id": iid}
            if not iid or iid not in inst_map:
                skip(action, f"我还不认识「{iid or '这件乐器'}」；可以说「去掉竖琴」「不要鼓了」。")
                continue
            if iid not in current and iid in PERC_IDS:
                present_percs = [p for p in current if _is_perc(knowledge, p)]
                if len(present_percs) == 1:
                    target = present_percs[0]
                    notes.append(f"这首里的打击乐是{name(target)}，我按它来处理。")
                    iid = target
                    action = {"type": "remove_instrument", "instrument_id": iid}
            if iid not in current:
                present = _names_of(current, names) or "无"
                skip(action, f"编制里没有「{name(iid)}」（当前：{present}）。")
                continue
            if roles.get(iid) == "lead" and len(lead_ids()) <= 1:
                skip(
                    action,
                    f"「{name(iid)}」是目前唯一的主旋律乐器，去掉就没有主旋律了；"
                    f"可以改成「把{name(iid)}换成小提琴」或「主旋律换成小提琴」。",
                )
                continue
            valid.append(action)
            current.remove(iid)
            roles.pop(iid, None)
            continue

        if t == "replace_instrument":
            from_id = _as_str(raw.get("from") or raw.get("from_id") or raw.get("old"))
            to_id = _as_str(raw.get("to") or raw.get("to_id") or raw.get("new"))
            action = {"type": "replace_instrument", "from": from_id, "to": to_id}
            if not from_id or from_id not in inst_map or to_id not in inst_map:
                skip(action, "没认出要替换的两件乐器；可以说「把竖琴换成小提琴」或「用小提琴代替竖琴」。")
                continue
            if from_id == to_id:
                skip(action, f"本来就是{name(from_id)}，不用换。")
                continue
            if from_id not in current:
                present = _names_of(current, names) or "无"
                skip(action, f"编制里没有「{name(from_id)}」（当前：{present}），没法替换。")
                continue
            if to_id in current:
                skip(action, f"「{name(to_id)}」已经在编制里了，不用再换一次。")
                continue
            if to_id not in allowed_ids:
                skip(action, f"《{style_name}》里没有{name(to_id)}；这个风格可以选：{_names_of(allowed_ids, names)}。")
                continue
            if roles.get(from_id) == "lead" and not _can_lead(knowledge, to_id):
                leads = [i for i in lead_capable_allowed() if i not in current]
                hint = _names_of(leads[:4], names) or "小提琴/竖琴/钢琴等"
                skip(action, f"「{name(to_id)}」不能当主旋律；想换主奏可以试试：{hint}。")
                continue
            valid.append(action)
            old_role = roles.get(from_id, "harmony")
            current.remove(from_id)
            roles.pop(from_id, None)
            current.append(to_id)
            roles[to_id] = old_role
            continue

        if t == "replace_lead":
            to_id = _as_str(raw.get("instrument_id") or raw.get("instrument") or raw.get("to") or raw.get("id"))
            action = {"type": "replace_lead", "instrument_id": to_id}
            if not to_id or to_id not in inst_map:
                skip(action, f"我还不认识「{to_id or '这件乐器'}」；可以说「主旋律换成小提琴」。")
                continue
            if to_id not in allowed_ids:
                skip(action, f"《{style_name}》里没有{name(to_id)}；这个风格可以选：{_names_of(allowed_ids, names)}。")
                continue
            if not _can_lead(knowledge, to_id):
                leads = [i for i in lead_capable_allowed() if i not in current] or lead_capable_allowed()
                skip(action, f"「{name(to_id)}」不能当主旋律；可以换成：{_names_of(leads[:5], names)}。")
                continue
            if roles.get(to_id) == "lead":
                skip(action, f"主旋律已经是「{name(to_id)}」了。")
                continue
            valid.append(action)
            old_leads = lead_ids()
            for old in old_leads:
                if old != to_id:
                    current.remove(old)
                    roles.pop(old, None)
            if to_id not in current:
                current.append(to_id)
            roles[to_id] = "lead"
            continue

        if t == "set_mood":
            value = _as_str(raw.get("value"))
            action = {"type": "set_mood", "value": value}
            if not value:
                skip(action, "想换成什么情绪呢？可以说「情绪改成忧伤」或「氛围换成雨夜的温暖」。")
                continue
            if value == _as_str(project.get("mood")):
                skip(action, f"情绪已经是「{value}」了。")
                continue
            valid.append(action)
            continue

        if t == "set_title":
            value = _as_str(raw.get("value"))
            action = {"type": "set_title", "value": value}
            if not value:
                skip(action, "想改成什么标题呢？可以说「标题改成《雨夜》」。")
                continue
            if value == _as_str(project.get("title")):
                skip(action, f"标题已经是《{value}》了，想换一个可以说「换一个标题」。")
                continue
            valid.append(action)
            continue

        if t == "new_title":
            if len(title_options) <= 1:
                skip(raw, "标题备选不太够，先直接告诉我新标题吧，比如「标题改成《雨夜》」。")
                continue
            valid.append({"type": "new_title"})
            continue

        if t == "set_complexity":
            value = _as_str(raw.get("value")).lower()
            action = {"type": "set_complexity", "value": value}
            if value not in ("simple", "standard"):
                skip(action, "复杂度只能是「简单」或「标准」。")
                continue
            if value == _as_str(project.get("complexity") or "standard"):
                label = "简单版" if value == "simple" else "标准版"
                skip(action, f"现在已经是{label}编配了。")
                continue
            valid.append(action)
            continue

        skip(raw, f"我还不认识这种修改（{t or '空动作'}）；可以试试改配器、速度、段落能量、标题、情绪或复杂度。")

    return valid, skipped, notes


# ---------------------------------------------------------------------------
# 交付 / 修改说明
# ---------------------------------------------------------------------------

def _examples_for_project(project: dict, names: dict | None = None) -> list[str]:
    knowledge = _knowledge()
    names = names or instrument_names_map()
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    style_id = style.get("id") or ""
    card = knowledge.get_style(style_id) if style_id else None
    allowed = [str(x) for x in ((card or {}).get("instruments") or [])]
    entries = [i for i in (project.get("instruments") or []) if isinstance(i, dict)]
    current = [str(i.get("id")) for i in entries if i.get("id")]
    available = [i for i in allowed if i not in current]
    non_leads = [i for i in entries if i.get("role") != "lead" and str(i.get("id")) in allowed]

    examples = ["B 段更活泼一点"]
    if non_leads and available:
        old = str(non_leads[0].get("id"))
        new = "fiddle" if "fiddle" in available else available[0]
        examples.append(f"把{names.get(old, old)}换成{names.get(new, new)}")
    elif available:
        new = "fiddle" if "fiddle" in available else available[0]
        classifier = "把" if new in _BA_CLASSIFIER else "个"
        examples.append(f"加一{classifier}{names.get(new, new)}")
    elif non_leads:
        old = str(non_leads[0].get("id"))
        examples.append(f"去掉{names.get(old, old)}")
    else:
        examples.append("节奏快一点")
    examples.append("换一个标题")
    return examples[:3]


def _form_chain(brief: dict, with_energy: bool = False) -> str:
    parts = []
    for sec in brief.get("form") or []:
        label = sec.get("name") or sec.get("id") or ""
        if with_energy:
            parts.append(f"{label}（{sec.get('energy')}）")
        else:
            parts.append(str(label))
    return " → ".join(parts)


def _validation_sentence(val_info: dict | None) -> str:
    if not val_info:
        return "乐理校验：本次没有记录（可能跳过了校验）。"
    if not val_info.get("ok"):
        return "乐理校验这一步没跑通（不是谱面的问题），作品照常做完了；你可以再让我「修复一下」。"
    initial = val_info.get("initial_issues", 0)
    if initial == 0:
        return "初稿就很干净，乐理校验一次通过：强拍和弦音、音域、调内音全部合格。"
    if val_info.get("passed"):
        extra = "（中间还重新生成过一次整首谱面）" if val_info.get("regen_count") else ""
        return (
            f"初稿有 {initial} 处可优化点（主要是强拍上的非和弦音），我自动修了 "
            f"{val_info.get('fix_rounds', 0)} 轮、复检通过 ✓{extra}。"
        )
    return (
        f"初稿有 {initial} 处可优化点，自动修正后还剩 {len(val_info.get('issues') or [])} 个提醒没清掉，"
        "不影响试听；你可以再对我说「修复一下」。"
    )


def build_delivery_message(
    project: dict,
    val_info: dict | None = None,
    warnings: list[str] | None = None,
    *,
    is_modify: bool = False,
    style: dict | None = None,
    summary: str | None = None,
) -> str:
    """新歌交付说明（也是 LLM 护栏补齐后的权威说明）。"""
    names = instrument_names_map()
    brief = project_brief(project)
    knowledge = _knowledge()
    if style is None:
        style = knowledge.get_style((project.get("style") or {}).get("id")) or (project.get("style") or {})
    style_name = brief.get("style_name") or style.get("name") or ""
    style_en = brief.get("style_name_en") or style.get("name_en") or ""
    mood = brief.get("mood") or ""
    form = brief.get("form") or []
    b_energy = next((s["energy"] for s in form if s.get("id") == "B"), None)
    a3_energy = next((s["energy"] for s in form if s.get("id") == "A3"), None)
    inst_text = "、".join(f"{_display_name(i['name'])}（{_role_zh(i['role'])}）" for i in brief.get("instruments") or [])
    tracks = brief.get("tracks") or []
    track_names = "、".join(_display_name(t.get("name")) for t in tracks)
    title = brief.get("title") or "未命名作品"
    examples = _examples_for_project(project, names)
    key_text = brief.get("key_display") or brief.get("key") or ""
    arc = brief.get("emotion_arc") or {}
    arc_sentence = f"；情绪走向「{arc.get('name')}」" if arc.get("name") else ""

    if is_modify:
        head = f"调整完成！{summary or '已按你的要求更新谱面'}。"
        lines = [head]
        lines.append(
            f"现在《{title}》是 {style_name}、{brief['bpm']} BPM、{key_text}、{brief['meter']}、约 "
            f"{brief['duration_seconds']} 秒；情绪「{mood}」{arc_sentence}；配器：{inst_text or '（无）'}。"
        )
        if b_energy is not None and a3_energy is not None:
            lines.append(f"整首能量起伏：{_form_chain(brief, with_energy=True)}。")
        if val_info is not None:
            if not val_info.get("ok"):
                lines.append("乐理复检这一步没跑通（不是谱面的问题），作品已照常更新；需要的话可以让我「修复一下」。")
            elif val_info.get("initial_issues", 0) == 0:
                lines.append("改完之后乐理复检通过 ✓ 强拍和弦音、音域、调内音都没有问题。")
            elif val_info.get("passed"):
                lines.append(
                    f"改完复检时发现 {val_info.get('initial_issues', 0)} 个可优化点，已自动修正并复检通过 ✓。"
                )
            else:
                lines.append(
                    f"改完复检还剩 {len(val_info.get('issues') or [])} 个提醒没清掉，不影响试听；你可以再说一次「修复一下」。"
                )
        lines.append("试听（preview.wav）、分轨 MIDI、简谱、封面和 package.zip 都已重新生成，下载「完整制作包」就是最新版本。")
        if warnings:
            lines.append("🔧 我还顺手调整了：" + "；".join(warnings))
        lines.append("还想继续改的话，可以试试：" + "、".join(f"「{e}」" for e in examples) + "。")
        return "\n\n".join(lines)

    val_sentence = _validation_sentence(val_info)
    lines: list[str] = []
    lines.append(f"🎉 你的歌《{title}》做好了！")
    mood_phrase = f"「{mood}」的" if mood else ""
    lines.append(
        f"这是一首{mood_phrase}{style_name}（{style_en}）：{brief['bpm']} BPM · {key_text} · {brief['meter']} · "
        f"约 {brief['duration_seconds']} 秒（{brief['bars']} 小节）{arc_sentence}。"
        + (f"\n{style.get('tagline')}" if style.get("tagline") else "")
    )

    motif = brief.get("motif") or {}
    highlights = ["✨ 作品亮点"]
    motif_name = str(motif.get("name") or "").strip()
    motif_desc = str(motif.get("description") or "").strip()
    if motif_desc:
        if motif_name and motif_name in motif_desc:
            # 引擎的 description 常以“两小节动机「X」：…”开头，直接引用，避免“动机「X」：两小节动机「X」：…”重复。
            highlights.append(f"• {motif_desc}")
        elif motif_name:
            highlights.append(f"• 动机「{motif_name}」：{motif_desc}")
        else:
            highlights.append(f"• 动机：{motif_desc}")
    elif motif_name:
        highlights.append(f"• 动机「{motif_name}」")
    form_line = f"• 曲式：{_form_chain(brief)}"
    if b_energy is not None and a3_energy is not None:
        form_line += f"；B 段把能量推到 {b_energy}，A″ 段最饱满（{a3_energy}）"
    highlights.append(form_line)
    # v1.2：进阶设定与风格默认不同时，明确告诉用户最终调性/拍号/情绪走向
    default_key = str(style.get("default_key") or "")
    default_meter = str(style.get("default_meter") or "")
    custom_bits: list[str] = []
    if default_key and brief.get("key") and brief["key"] != default_key:
        custom_bits.append(f"调性 {key_text}（风格默认 {default_key}）")
    if default_meter and brief.get("meter") and brief["meter"] != default_meter:
        custom_bits.append(f"拍号 {brief['meter']}（风格默认 {default_meter}）")
    if arc and arc.get("id") and arc["id"] != "steady":
        custom_bits.append(f"情绪走向「{arc.get('name')}」")
    if custom_bits:
        highlights.append("• 进阶设定：" + "；".join(custom_bits) + "——旋律、和弦与各段能量曲线都按你的选择来写")
    highlights.append(
        f"• 配器：{inst_text or '（由引擎自动决定）'}，共 {len(tracks)} 条轨；每条轨都单独导出了 MIDI，方便你替换成真实乐器"
    )
    highlights.append(f"• 乐理校验：{val_sentence}")
    lines.append("\n".join(highlights))

    package_lines = ["📦 制作包里有什么"]
    package_lines.append(
        f"• preview.wav — {brief['duration_seconds']} 秒试听音频；tracks/ 下 {len(tracks)} 条分轨 MIDI：{track_names}"
    )
    package_lines.append(
        f"• cover.png 专辑封面 + cover_prompt.txt；标题备选：{'、'.join('《' + t + '》' for t in (brief.get('title_options') or [])[:4])}"
    )
    package_lines.append("• score.md 简谱与和弦、guide.md 零基础制作指南、README.md 制作包索引、suno_prompt.txt（让 AI 唱出来的提示词）")
    package_lines.append("• package.zip — 一键下载完整制作包")
    lines.append("\n".join(package_lines))

    next_lines = ["🎧 下一步：去 DAW 做你自己的版本"]
    next_lines.append(
        f"1. 打开 BandLab（网页/手机，免费）或库乐队 GarageBand，新建工程：{brief['bpm']} BPM、{brief['meter']}、{brief['key']}。"
    )
    next_lines.append(
        "2. 把 tracks/ 里的分轨 MIDI 拖进工程，或照着 score.md 的简谱自己弹/录；想换真乐器、加人声、调平衡，guide.md 里一步步写好了。"
    )
    next_lines.append("3. 想让 AI 唱出来？把 suno_prompt.txt 里的提示词贴到 Suno 试试（纯音乐可以不加歌词）。")
    lines.append("\n".join(next_lines))

    if warnings:
        lines.append("🔧 我还顺手调整了：" + "；".join(warnings))

    lines.append(
        "✍️ 想继续改？直接对我说：\n" + "\n".join(f"• 「{e}」" for e in examples)
        + "\n也可以说「重新生成 B 段」「节奏快一点」「改成简单版」或「把竖琴换成小提琴」。"
    )
    return "\n\n".join(lines)


def _build_revision_message(
    project: dict,
    style: dict,
    *,
    applied: list[dict],
    applied_summary: str,
    val_info: dict,
    skipped: list[dict],
    notes: list[str],
    old_title: str,
) -> str:
    names = instrument_names_map()
    brief = project_brief(project)
    title = brief.get("title") or "未命名作品"
    form = brief.get("form") or []
    b_energy = next((s["energy"] for s in form if s.get("id") == "B"), None)
    a3_energy = next((s["energy"] for s in form if s.get("id") == "A3"), None)
    inst_text = "、".join(f"{_display_name(i['name'])}（{_role_zh(i['role'])}）" for i in brief.get("instruments") or [])
    examples = _examples_for_project(project, names)
    style_name = brief.get("style_name") or style.get("name") or ""

    summary = applied_summary or intent.summary_for_actions(applied, names) or "已按你的要求调整"
    lines: list[str] = [f"改好了！这次我做了这些调整：{summary}。"]
    if old_title and title and old_title != title:
        lines.append(
            f"标题从《{old_title}》换成了《{title}》，备选还有：{'、'.join('《' + t + '》' for t in (brief.get('title_options') or [])[:4])}。"
        )
    key_text2 = brief.get("key_display") or brief.get("key") or ""
    arc2 = brief.get("emotion_arc") or {}
    arc_sentence2 = f"；情绪走向「{arc2.get('name')}」" if arc2.get("name") else ""
    lines.append(
        f"现在《{title}》是 {style_name}、{brief['bpm']} BPM、{key_text2}、{brief['meter']}、约 {brief['duration_seconds']} 秒；"
        f"情绪「{brief['mood']}」{arc_sentence2}；配器：{inst_text or '（无）'}。"
    )
    if b_energy is not None and a3_energy is not None:
        lines.append(f"整首能量起伏：{_form_chain(brief, with_energy=True)}。")

    if val_info.get("ok"):
        initial = val_info.get("initial_issues", 0)
        if initial == 0:
            lines.append("改完之后乐理复检通过 ✓ 强拍和弦音、音域、调内音都没有问题。")
        elif val_info.get("passed"):
            lines.append(
                f"改完复检时发现 {initial} 个可优化点，已经自动修正（{val_info.get('fix_rounds', 0)} 轮）并复检通过 ✓。"
            )
        else:
            lines.append(
                f"改完复检还剩 {len(val_info.get('issues') or [])} 个提醒没清掉，不影响试听；你可以再说一次「修复一下」。"
            )
    else:
        lines.append("乐理复检这一步没跑通（不是谱面的问题），作品已照常更新；需要的话可以让我「修复一下」。")

    lines.append("试听（preview.wav）、分轨 MIDI、简谱、封面和 package.zip 都已重新生成，下载「完整制作包」就是最新版本。")
    if skipped:
        detail = "；".join(f"{s.get('summary') or s.get('action', {}).get('type')}（{s.get('reason')}）" for s in skipped)
        lines.append(f"另外这几条这次没做成：{detail}。")
    if notes:
        lines.append("🔧 小提示：" + "；".join(notes))
    lines.append("还想继续改的话，可以试试：" + "、".join(f"「{e}」" for e in examples) + "。")
    return "\n\n".join(lines)


# ---------------------------------------------------------------------------
# 知识问答
# ---------------------------------------------------------------------------

def _is_greeting_message(message: str) -> bool:
    return intent.is_greeting(message)


def _asks_style_list(message: str) -> bool:
    norm = message.lower()
    if re.search(
        r"(哪些|哪几种|有什么|几个|多少种|列出|列表|所有|全部).{0,6}(曲风|风格)|"
        r"(曲风|风格).{0,6}(有哪些|有什么|哪几种|列表|大全)|"
        r"24\s*种|二十四|八种|8\s*种|风格图鉴|曲风图鉴",
        norm,
    ):
        return True
    return False


def _asks_instrument_list(message: str) -> bool:
    norm = message.lower()
    return bool(
        re.search(
            r"(哪些|有什么|多少种|列出|支持|所有|全部).{0,6}乐器|乐器.{0,6}(有哪些|有什么|列表|清单|大全)|乐器表|支持的乐器",
            norm,
        )
    )


def _style_answer(card: dict) -> str:
    lines = [f"{card.get('icon', '')} {card.get('name', '')}（{card.get('name_en', '')}）".strip()]
    if card.get("category"):
        lines.append(f"所属类别：{card['category']}")
    if card.get("tagline"):
        lines.append(f"一句话：{card['tagline']}")
    if card.get("description"):
        lines.append(str(card["description"]))
    if card.get("sound"):
        lines.append(f"🎧 听感：{card['sound']}")
    if card.get("rhythm"):
        lines.append(f"🥁 节奏：{card['rhythm']}")
    if card.get("instruments_guide"):
        lines.append(f"🎻 乐器与分工：{card['instruments_guide']}")
    if card.get("history"):
        lines.append(f"📜 起源与背景：{card['history']}")
    focus = card.get("focus_terms") or []
    if focus:
        lines.append("👀 听的时候可以留意：" + "、".join(str(f) for f in focus))
    bpm_range = card.get("bpm_range")
    if isinstance(bpm_range, (list, tuple)) and len(bpm_range) >= 2:
        meters = "/".join(str(m) for m in (card.get("meters") or [])) or "4/4"
        lines.append(
            f"⏱ 常见速度 {bpm_range[0]}–{bpm_range[1]} BPM，常用拍号 {meters}，默认调性 {card.get('default_key', '')}；"
            f"代表乐器：{'、'.join(str(i) for i in (card.get('default_instruments') or [])) or '见风格卡'}。"
        )
    if card.get("caveat"):
        lines.append(f"⚠️ 小提醒：{card['caveat']}")
    sources = card.get("sources") or []
    if sources:
        lines.append("📚 参考：" + "；".join(str(s) for s in sources))
    lines.append(
        f"想试试这种风格？在制作台选「{card.get('name', '')}」，或直接对我说「用{card.get('name', '')}做一首 60 秒的歌」。"
    )
    return "\n".join(lines)


def _term_answer(term: dict) -> str:
    name = term.get("name") or ""
    en = term.get("name_en") or ""
    lines = [f"【{name}{' · ' + en if en else ''}】"]
    if term.get("plain"):
        lines.append(str(term["plain"]))
    if term.get("example"):
        lines.append(f"🌰 例子：{term['example']}")
    if term.get("in_this_app"):
        lines.append(f"🎼 在 MuseSmith 里：{term['in_this_app']}")
    return "\n".join(lines)


def _instrument_answer(iid: str, project: dict | None = None) -> str:
    knowledge = _knowledge()
    meta = knowledge.get_instrument(iid) or {}
    if not isinstance(meta, dict) or not meta:
        return ""
    name = meta.get("name") or intent.INSTRUMENT_NAMES.get(iid, iid)
    en = meta.get("name_en") or ""
    lines = [f"【{meta.get('icon', '')} {name}{' · ' + en if en else ''}】".strip()]
    if meta.get("description"):
        lines.append(str(meta["description"]))
    roles = [ROLE_ZH.get(r, str(r)) for r in (meta.get("roles") or [])]
    if roles:
        lines.append("在 MuseSmith 里，它可以担任：" + "、".join(roles) + "。")
    rng = meta.get("range")
    if isinstance(rng, (list, tuple)) and len(rng) == 2:
        lines.append(f"音域大约是 MIDI {rng[0]}–{rng[1]}。")
    if project:
        used = [i for i in (project.get("instruments") or []) if isinstance(i, dict) and i.get("id") == iid]
        if used:
            lines.append(f"你这首《{project.get('title') or ''}》里已经在用它了（{_role_zh(used[0].get('role'))}）。")
    return "\n".join(lines)


def _section_answer(project: dict | None, message: str) -> str:
    lines = ["在这首歌的六段曲式里，每一段都有明确分工："]
    lines.append("• 前奏（intro）：先把氛围铺出来，能量最低，像推开门前的一口气；")
    lines.append("• A 段（主歌）：第一次亮出主题动机，像开口说的第一句话；")
    lines.append("• A′ 段（A2）：主题换一点花样、加入更多配器，让耳朵继续跟着走；")
    lines.append("• B 段（副歌/高潮/桥段）：换和声、换音区、把能量推到高点，是最抓耳的一段；")
    lines.append("• A″ 段（A3）：主题回归并加厚，情绪最饱满，像把话说得更用力；")
    lines.append("• 尾奏（outro）：收束、渐弱，把余味留下。")
    if project:
        brief = project_brief(project)
        form = brief.get("form") or []
        if form:
            lines.append(
                "你现在这首《" + str(brief.get("title") or "") + "》的能量分布："
                + "、".join(f"{s.get('name')} {s.get('energy')}" for s in form)
                + "。"
            )
        asked = intent.find_sections(message)
        raw_form = project.get("form") or []
        for sid in asked:
            if sid == "all":
                continue
            sec = next((s for s in raw_form if isinstance(s, dict) and s.get("id") == sid), None)
            if sec:
                lines.append(
                    f"你问的 {sec.get('name') or sid}：{sec.get('bars')} 小节，能量 {sec.get('energy')}；"
                    f"这一段的音乐安排是：{sec.get('description') or '（引擎没有写描述）'}。"
                )
    lines.append(
        "想改某一段？可以直接说「B 段更活泼一点」「重新生成 B 段」「把副歌收一点」；想重来整首就说「重新生成整首」。"
    )
    return "\n".join(lines)


def _style_list_answer() -> str:
    knowledge = _knowledge()
    cards = [c for c in (knowledge.get_styles() or []) if isinstance(c, dict)]
    by_id = {c.get("id"): c for c in cards}
    categories = None
    try:
        fn = getattr(knowledge, "get_style_categories", None)
        if callable(fn):
            categories = fn()
    except Exception:  # noqa: BLE001
        categories = None
    if isinstance(categories, list) and categories:
        lines = [f"MuseSmith 目前有 {len(cards)} 种曲风、{len(categories)} 大类（在「风格图鉴」里可以看每种的完整知识卡）："]
        for cat in categories:
            if not isinstance(cat, dict):
                continue
            ids = [str(i) for i in (cat.get("style_ids") or []) if i in by_id]
            if not ids:
                continue
            lines.append(f"【{cat.get('name', '')}】")
            for sid in ids:
                card = by_id[sid]
                lines.append(
                    f"• {card.get('icon', '')} {card.get('name', '')}（{card.get('name_en', '')}）— {card.get('tagline', '')}"
                )
    else:
        lines = [f"MuseSmith 目前有 {len(cards)} 种曲风（在「风格图鉴」里可以看每种的完整知识卡）："]
        for card in cards:
            lines.append(
                f"• {card.get('icon', '')} {card.get('name', '')}（{card.get('name_en', '')}）— {card.get('tagline', '')}"
            )
    first = cards[0].get("name") if cards else "凯尔特民谣"
    lines.append(
        f"想试哪一种？在制作台选中它，或直接对我说「用{first}做一首 60 秒的歌」；"
        "还可以加进阶设定，比如「D 多利亚、3/4 拍、情绪走向安静→爆发」。"
    )
    return "\n".join(lines)


def _instrument_list_answer() -> str:
    knowledge = _knowledge()
    instruments = knowledge.get_instruments() or {}
    lines = [f"MuseSmith 支持 {len(instruments)} 件乐器（括号里是它能担任的角色）："]
    for iid, meta in instruments.items():
        if not isinstance(meta, dict):
            continue
        roles = "、".join(ROLE_ZH.get(r, str(r)) for r in (meta.get("roles") or []))
        lines.append(
            f"• {meta.get('icon', '')} {meta.get('name', iid)}（{meta.get('name_en', '')}）— {roles or '声部'}"
        )
    lines.append("挑乐器小建议：先保证有一件能当主旋律的乐器（笛、提琴、钢琴、吉他等），再加和声、低音或节奏乐器。")
    return "\n".join(lines)


def _map_answer() -> str:
    knowledge = _knowledge()
    lex = knowledge.get_lexicon() or {}
    families = lex.get("map") or []
    lines = ["🗺️ 音乐地图（按脉络看风格）："]
    for fam in families:
        if not isinstance(fam, dict):
            continue
        items = fam.get("items") or []
        item_text = "；".join(
            f"{it.get('name', '')}：{it.get('note', '')}" for it in items if isinstance(it, dict)
        )
        lines.append(f"【{fam.get('family', '')}】{item_text}")
    return "\n".join(lines)


def _project_facts(message: str, project: dict | None) -> str:
    if not project:
        return ""
    norm = message.lower()
    brief = project_brief(project)
    lines: list[str] = []
    if re.search(r"标题|歌名|名字", norm):
        lines.append(
            f"现在的标题是《{brief.get('title')}》，备选标题有："
            + "、".join("《" + str(t) + "》" for t in (brief.get("title_options") or [])[:5])
            + "。想换的话可以说「换一个标题」或「标题改成《…》」。"
        )
    key_text = brief.get("key_display") or brief.get("key") or ""
    key_pair = f"{brief.get('key')}（{brief.get('key_display')}）" if brief.get("key_display") and brief.get("key_display") != brief.get("key") else str(brief.get("key") or "")
    arc = brief.get("emotion_arc") or {}
    arc_text = f"；情绪走向「{arc.get('name')}」" if arc.get("name") else ""
    if re.search(r"bpm|速度|多快|每分钟|节拍", norm):
        lines.append(
            f"这首歌是 {brief.get('bpm')} BPM、{brief.get('meter')} 拍，{key_text}，全长约 {brief.get('duration_seconds')} 秒{arc_text}。"
        )
    if re.search(r"什么调|调性|调式|音阶|key", norm):
        scales = project.get("scale_notes") or []
        lines.append(
            f"调性是 {key_pair}，用到的音阶音：{'、'.join(str(s) for s in scales) or '（见谱面）'}{arc_text}。"
        )
    if re.search(r"多长|时长|多少秒|几秒|几分钟|几分钟", norm):
        lines.append(
            f"目前全长约 {brief.get('duration_seconds')} 秒（目标 {brief.get('target_duration')} 秒），共 {brief.get('bars')} 小节。"
        )
    if re.search(r"曲式|结构|几段|段落|多少小节|小节", norm):
        lines.append(
            "曲式："
            + " → ".join(f"{s.get('name')}（{s.get('bars')} 小节，能量 {s.get('energy')}）" for s in (brief.get("form") or []))
            + "。"
        )
    if re.search(r"乐器|配器|几轨|轨道|几条轨", norm):
        inst_text = "、".join(f"{_display_name(i['name'])}（{_role_zh(i['role'])}）" for i in (brief.get("instruments") or []))
        lines.append(f"配器：{inst_text}，共 {len(brief.get('tracks') or [])} 条轨。")
    if re.search(r"动机|主题", norm):
        motif = brief.get("motif") or {}
        lines.append(f"这首歌的动机叫「{motif.get('name', '')}」：{motif.get('description', '')}。")
    if re.search(r"情绪|氛围", norm):
        lines.append(
            f"情绪是「{brief.get('mood')}」，关键词：{'、'.join(str(k) for k in (project.get('keywords') or []))}。"
        )
    if re.search(r"改了几次|修改次数|几次|改过", norm):
        lines.append(f"目前为止一共修改了 {brief.get('revision_count')} 次。")
    if not lines:
        return ""
    return f"关于你现在这首《{brief.get('title')}》：\n" + "\n".join("• " + line for line in lines)


def _find_terms(question: str):
    knowledge = _knowledge()
    lex = knowledge.get_lexicon() or {}
    terms = lex.get("terms") or []
    norm = question.lower()
    tokens = [t for t in re.split(r"[\s，,。；;！!？?：:、\"“”'‘’《》「」]+", norm) if t]
    # 先去掉常见问句词再切成候选 token
    stop = re.compile(r"是什么|什么是|为什么|怎么样|怎么|哪些|哪个|介绍|讲讲|讲一讲|说说|说一说|科普|一下|请问|知道|了解|关于|的|吗|呢|吧|啊|和|与|及|有|是|在|我|想|能|可以|请|了")
    cands: list[str] = []
    for tok in tokens:
        for piece in stop.sub(" ", tok).split():
            if len(piece) >= 2 and piece not in cands:
                cands.append(piece)
    # 强匹配：词条名/英文名/id 出现在问题里，或问题里的候选词就是词条名的一部分；
    # 弱匹配：候选词只出现在词条解释文字里（例如“动机”出现在“曲式”的解释中）→ 仅在没有强匹配时使用。
    strong: list[dict] = []
    weak: list[dict] = []
    for term in terms:
        if not isinstance(term, dict):
            continue
        name = str(term.get("name") or "").lower()
        en = str(term.get("name_en") or "").lower()
        tid = str(term.get("id") or "").lower()
        hay = " ".join(str(term.get(k, "")) for k in ("name", "name_en", "plain", "example", "in_this_app")).lower()
        hit_strong = False
        if name and name in norm:
            hit_strong = True
        elif en and en in norm:
            hit_strong = True
        elif tid and re.search(rf"(?<![a-z]){re.escape(tid)}(?![a-z])", norm):
            hit_strong = True
        else:
            for cand in cands:
                if cand in name or name in cand:
                    hit_strong = True
                    break
        if hit_strong:
            strong.append(term)
            continue
        for cand in cands:
            if len(cand) >= 2 and cand in hay:
                weak.append(term)
                break
    matched = strong if strong else weak
    return matched, lex


def _needs_terms(message: str) -> bool:
    topics = ("动机", "乐句", "节奏型", "拍号", "节拍", "速度", "bpm", "音阶", "调式", "和弦", "和声",
              "曲式", "配器", "织体", "音色", "旋律", "力度", "能量", "前奏", "尾奏", "主歌", "副歌",
              "小节", "调性", "简谱", "五线谱", "编曲", "混音", "母带", "录音", "装饰音", "乐理")
    norm = message.lower()
    return any(word in norm for word in topics) or bool(intent.find_instruments(message, skip_negated=False))


def build_knowledge_answer(message: str, project: dict | None = None) -> str:
    """用 knowledge / lexicon 生成中文知识问答回答（不创建工程）。"""
    knowledge = _knowledge()
    text = message if isinstance(message, str) else ""
    norm = text.lower()
    parts: list[str] = []

    # 寒暄 / 自我介绍
    if intent.is_greeting(text) or re.search(r"你是谁|你能做什么|你会什么|怎么用|使用说明|帮助|help", norm):
        if re.search(r"谢谢|感谢|辛苦", norm):
            return "不客气～ 想继续改歌或聊音乐，随时叫我。"
        return (
            "嗨，我是谱梦师 MuseSmith 的制作人 🎼 我负责把一句想法变成一首能听、能改、能带走的歌："
            "先定曲风、乐器和情绪，再用作曲、校验、渲染、封面、打包这些工具做成「单曲制作包」。\n\n"
            "你可以这样用我：\n"
            "• 在「制作台」选曲风、乐器、情绪和时长，点「生成我的歌」；\n"
            "• 生成后直接对我说「B 段更活泼一点」「加一把小提琴」「换一个标题」来局部修改；\n"
            "• 也可以问我音乐知识，比如「什么是动机？」「凯尔特民谣有什么特点？」「锡笛是什么乐器？」。"
        )
    if re.fullmatch(r"(谢谢|感谢|辛苦了|多谢)[!！。,.，~～\s]*", norm):
        return "不客气～ 想继续改歌或聊音乐，随时叫我。"

    styles = intent.find_styles(text)
    instruments = intent.find_instruments(text, skip_negated=False)
    # 问“为什么/什么是”时里可能提到某件乐器，也按乐器讲解；但风格名优先展示。
    inst_ids: list[str] = []
    for _s, _e, iid in instruments:
        if iid not in inst_ids:
            inst_ids.append(iid)

    # 1) 曲风卡
    for sid in styles[:2]:
        card = knowledge.get_style(sid)
        if isinstance(card, dict):
            parts.append(_style_answer(card))

    # 2) 词条
    terms, _lex = _find_terms(text)
    for term in terms[:3]:
        parts.append(_term_answer(term))

    # 3) 乐器
    for iid in inst_ids[:2]:
        answer = _instrument_answer(iid, project)
        if answer:
            parts.append(answer)

    # 4) 段落问题（B 段是什么 / 副歌是什么 / 前奏怎么用…）
    sections = intent.find_sections(text)
    if sections and re.search(r"段|副歌|主歌|前奏|尾奏|高潮|桥段|尾声|引子|结尾", norm):
        parts.append(_section_answer(project, text))

    # 5) 列表类问题
    if _asks_style_list(text):
        parts.append(_style_list_answer())
    if "地图" in norm and re.search(r"音乐地图|流派|风格地图|类型地图", norm):
        parts.append(_map_answer())
    if _asks_instrument_list(text) and not inst_ids:
        parts.append(_instrument_list_answer())

    # 6) 当前作品信息
    facts = _project_facts(text, project)
    if facts:
        parts.append(facts)

    if parts:
        return "\n\n".join(parts)

    # 7) 兜底：跟着音乐小课堂引导
    lex = knowledge.get_lexicon() or {}
    intro = lex.get("intro") or "欢迎来到音乐小课堂。"
    fallback = (
        f"🎼 {lex.get('title') or '音乐小课堂'}\n{intro}\n\n"
        "这个问题我暂时没有找到现成的讲解。你可以这样问我：\n"
        "• 「什么是动机？」（也可以问乐句、节奏型、拍号、和弦、曲式、配器、音色、旋律、力度……）\n"
        "• 「凯尔特民谣有什么特点？」（还有中世纪、巴洛克、古埃及、歌剧、摇滚、流行、现代融合）\n"
        "• 「锡笛是什么乐器？」「宝思兰鼓怎么用？」\n"
        "• 「8 种曲风有哪些？」「音乐地图是什么样的？」"
    )
    return fallback


def _run_knowledge(runner: ToolRunner, ctx: ToolContext, message: str, project=None, project_id=None) -> dict:
    """知识问答：按需调 get_style_card / get_music_terms 留痕，再给出回答。"""
    styles = intent.find_styles(message)
    greeting = intent.is_greeting(message) or bool(re.search(r"你是谁|你能做什么|你会什么|怎么用|使用说明|帮助|help", (message or "").lower()))
    if not greeting:
        if styles:
            runner.emit({"type": "narration", "text": "这个问题和曲风有关，我先翻翻风格卡，再讲给你听。"})
            runner.run("get_style_card", {"style_id": styles[0]})
        elif _needs_terms(message):
            runner.emit({"type": "narration", "text": "我翻一下音乐小课堂的词条，再给你讲清楚。"})
            runner.run("get_music_terms", {"topic": message})
    else:
        runner.emit({"type": "narration", "text": "你好呀，我是你的制作人，先自我介绍一下。"})
    answer = build_knowledge_answer(message, project=project)
    return _result(runner, project_id, answer, answer=answer)
