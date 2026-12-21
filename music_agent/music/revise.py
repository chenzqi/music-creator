"""局部修改与自动修复：`apply_revision(project, actions)` 与 `fix_issues(project)`。

设计要点（契约 §4.4 + Lead 补充约定）：

- `apply_revision` 永远返回**新的 project**（深拷贝，不改入参）；支持：
  fix_issues / set_bpm / set_energy / regenerate_section / regenerate_all /
  add_instrument / remove_instrument / replace_instrument / replace_lead /
  set_mood / set_title / new_title / set_complexity。
- **计数语义**（Lead 更新后的 §2.1.13）：`fix_issues` 属于内部自动修复——只修音符、
  只更新 updated_at，**不增加** revision.count、**不写** history；只有用户发起的实质修改
  才 count+1 并追加一条 history；一条指令里同时含 fix_issues 与实质修改时总共只 +1。
- 局部修改尽量「只动该动的」：set_energy / regenerate_section 只替换目标段的音符；
  add / remove / replace_instrument / replace_lead 只动受影响轨道；其它段、其它轨保持逐音符一致。
- 所有动作执行后都会 `refresh_derived`：duration_seconds、total_beats、keywords、suno、
  cover.prompt/tagline、form 描述全部同步。
- 随机性来自 project.seed / section_seeds / revision.count 的确定性派生；同工程同 actions 结果一致
  （除时间戳与 history.at 外）。
- 非法输入一律抛中文 ValueError；未知 action 也抛 ValueError。
"""
from __future__ import annotations

import copy
import math
from datetime import datetime

from ..knowledge import get_instruments, get_style
from . import engine
from .theory import (
    NOTE_TO_PC,
    bar_index,
    is_strong_beat,
    meter_beats_per_bar,
    midi_to_name,
    nearest_with_pcs,
    normalize_meter,
    scale_pcs,
)
from .validator import MAIN_SECTIONS, SECTION_ORDER, validate

_EPS = 1e-6

_ROLE_CN = {"lead": "主旋律", "harmony": "和声/伴奏", "bass": "低音", "rhythm": "节奏"}
_CODE_CN = {
    "strong_beat_non_chord": "强拍和弦音",
    "out_of_scale": "调外音",
    "out_of_range": "音域越界",
    "monophonic_overlap": "主旋律重叠",
    "bar_overrun": "音符越界",
    "invalid_chords": "和弦配置",
    "invalid_form": "曲式时间",
    "empty_track": "空轨",
    "empty_section": "空段",
    "no_lead": "缺少主旋律",
    "unknown_instrument": "未知乐器",
    "missing_section": "缺少段落",
    "no_sections": "缺少曲式",
}


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _as_int(value, name: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} 应为整数")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 应为整数") from exc
    if not math.isfinite(num) or abs(num - round(num)) > 1e-6:
        raise ValueError(f"{name} 应为整数")
    return int(round(num))


def _as_float(value, name: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} 应为数字")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 应为数字") from exc
    if not math.isfinite(num):
        raise ValueError(f"{name} 应为有限数字")
    return num


def _resolve_section(project: dict, name) -> str:
    """中文别名/标准 id → 段落 id；无法识别或工程里没有该段时抛中文 ValueError。"""
    sid = engine.resolve_section_id(name)
    if sid is None:
        raise ValueError(
            f"未找到段落「{name}」；可用：前奏、A 段/A/主歌、A′ 段/A2、B 段/B/副歌/高潮/桥段、A″ 段/A3、尾奏"
        )
    if not any(isinstance(sec, dict) and sec.get("id") == sid for sec in project.get("form") or []):
        raise ValueError(f"工程里没有「{engine.SECTION_CN.get(sid, sid)}」段落（id={sid}），无法修改")
    return sid


def _section(project: dict, sid: str) -> dict:
    for sec in project.get("form") or []:
        if isinstance(sec, dict) and sec.get("id") == sid:
            return sec
    raise ValueError(f"工程里没有段落 {sid}")


def _lead_track(project: dict) -> dict:
    for track in project.get("tracks") or []:
        if isinstance(track, dict) and track.get("role") == "lead" and track.get("kind") != "percussion":
            return track
    raise ValueError("工程缺少主旋律轨（role='lead'），无法继续；请使用 regenerate_all 或重新生成工程")


def _lead_by_section(project: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {sid: [] for sid in SECTION_ORDER}
    try:
        lead = _lead_track(project)
    except ValueError:
        return out
    for n in lead.get("notes") or []:
        if isinstance(n, dict) and n.get("section") in out:
            out[n["section"]].append(n)
    return out


def _track_notes_for_section(track: dict, sid: str) -> list[dict]:
    return [n for n in (track.get("notes") or []) if isinstance(n, dict) and n.get("section") == sid]


def _activity_from_notes(track: dict) -> set[str]:
    return {n.get("section") for n in (track.get("notes") or []) if isinstance(n, dict) and n.get("section") in SECTION_ORDER}


def _scale_set(project: dict) -> set[int]:
    pcs: set[int] = set()
    for item in project.get("scale_notes") or []:
        text = str(item).strip()
        key = text[0].upper() + text[1:] if text else ""
        if key in NOTE_TO_PC:
            pcs.add(NOTE_TO_PC[key] % 12)
    if pcs:
        return pcs
    try:
        return set(scale_pcs(project.get("key", "")))
    except ValueError:
        return set()


def _replace_section_notes(track: dict, target_sids: set[str], new_notes: list[dict]) -> list[dict]:
    """只替换目标段落的音符：其它段落的音符对象与顺序保持原样。"""
    old = [n for n in (track.get("notes") or []) if isinstance(n, dict)]
    buckets: dict[str, list[dict]] = {}
    extra: list[dict] = []
    for n in old:
        sid = n.get("section")
        if sid in target_sids:
            continue
        if sid in SECTION_ORDER:
            buckets.setdefault(sid, []).append(n)
        else:
            extra.append(n)
    for n in new_notes:
        sid = n.get("section")
        if sid in SECTION_ORDER:
            buckets.setdefault(sid, []).append(n)
        else:
            extra.append(n)
    ordered: list[dict] = []
    for sid in SECTION_ORDER:
        ordered.extend(buckets.get(sid, []))
    ordered.extend(extra)
    return ordered


def _unique_track_id(base: str, used: set[str]) -> str:
    tid = base
    n = 2
    while tid in used:
        tid = f"{base}_{n}"
        n += 1
    return tid


def _track_dict(spec: dict, notes: list[dict] | None = None) -> dict:
    return {
        "id": spec["id"],
        "name": spec["name"],
        "role": spec["role"],
        "instrument_id": spec["instrument_id"],
        "instrument": spec["instrument"],
        "kind": spec["kind"],
        "channel": 0,
        "program": int(spec["program"]),
        "gain": float(spec["gain"]),
        "pan": float(spec["pan"]),
        "notes": list(notes or []),
    }


def _new_tracks_from_specs(specs: list[dict], used_ids: set[str]) -> list[dict]:
    tracks: list[dict] = []
    for spec in specs:
        tid = _unique_track_id(spec["id"], used_ids)
        used_ids.add(tid)
        track = _track_dict(spec)
        track["id"] = tid
        tracks.append(track)
    return tracks


# ===========================================================================
# 自动修复
# ===========================================================================


def _fix_warnings(project: dict) -> None:
    """就地修复 warning：越界裁剪/归位、超音域折八度、调外音改最近调内音、
    lead 重叠截短、强拍对齐最近和弦音。"""
    form = [sec for sec in (project.get("form") or []) if isinstance(sec, dict)]
    sec_ranges: list[tuple[str, float, float]] = []
    for sec in form:
        try:
            start = float(sec["start_beat"])
            dur = float(sec["duration_beats"])
        except (KeyError, TypeError, ValueError):
            continue
        sec_ranges.append((sec["id"], start, start + dur))

    meter = project.get("meter")
    bpb: float | None = None
    try:
        bpb = meter_beats_per_bar(normalize_meter(meter))
    except Exception:  # noqa: BLE001
        meter = None
    chords_by_bar: dict[int, dict] = {}
    for ch in project.get("chords") or []:
        if isinstance(ch, dict):
            try:
                chords_by_bar[int(ch["bar"])] = ch
            except (KeyError, TypeError, ValueError):
                continue
    scale = _scale_set(project)
    instruments = get_instruments()
    tracks = [t for t in (project.get("tracks") or []) if isinstance(t, dict)]

    def locate(beat: float) -> tuple[str, float, float] | None:
        for sid, start, end in sec_ranges:
            if start - _EPS <= beat < end - _EPS:
                return sid, start, end
        return None

    # ---- 1. 逐轨：定位/裁剪/音域/音阶；lead 顺带处理重叠 ---------------------
    for track in tracks:
        notes = track.get("notes")
        if not isinstance(notes, list):
            continue
        is_perc = track.get("kind") == "percussion"
        is_lead = track.get("role") == "lead" and not is_perc
        inst = instruments.get(track.get("instrument_id"))
        cleaned: list[dict] = []
        for note in notes:
            if not isinstance(note, dict):
                continue
            try:
                start = float(note["start"])
                dur = float(note["dur"])
                pitch = float(note["pitch"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (math.isfinite(start) and math.isfinite(dur) and math.isfinite(pitch)):
                continue
            if dur <= 0:
                continue  # 非正时值：直接删除
            found = locate(start)
            if found is None:
                continue  # 起点不在任何段落内：删除
            sid, sec_start, sec_end = found
            if start < sec_start:
                start = sec_start  # 极小的浮点误差：归位到段首
            max_dur = sec_end - start
            if max_dur <= _EPS:
                continue
            if dur > max_dur:
                dur = max_dur  # 越过段尾：截短
            if dur <= _EPS:
                continue
            note["start"] = round(start, 6)
            note["dur"] = round(dur, 6)
            note["section"] = sid
            pitch_int = int(round(pitch))
            if not is_perc and inst is not None:
                lo, hi = int(inst["range"][0]), int(inst["range"][1])
                p = pitch_int
                while p < lo:
                    p += 12
                while p > hi:
                    p -= 12
                if p < lo or p > hi:  # 音域不足一个八度时，夹到最近端点
                    p = lo if abs(p - lo) <= abs(p - hi) else hi
                if scale and p % 12 not in scale:
                    snapped = nearest_with_pcs(p, scale, lo, hi)
                    if snapped is not None:
                        p = snapped
                pitch_int = p
                note["name"] = midi_to_name(pitch_int)
            note["pitch"] = int(pitch_int)
            cleaned.append(note)

        if is_lead:
            # 主旋律单音：按时间排序，把与前一个音重叠的部分截短或删掉
            cleaned.sort(key=lambda n: (n["start"], n["dur"], n["pitch"]))
            mono: list[dict] = []
            for n in cleaned:
                while mono and mono[-1]["start"] + mono[-1]["dur"] > n["start"] + _EPS:
                    new_dur = n["start"] - mono[-1]["start"]
                    if new_dur > _EPS:
                        mono[-1]["dur"] = round(new_dur, 6)
                        break
                    mono.pop()
                mono.append(n)
            cleaned = mono
        track["notes"] = cleaned

    # ---- 2. lead 强拍对齐和弦音（放在音阶/音域修复之后，保证结果仍在调内、音域内） ----
    if meter is not None and bpb is not None:
        for track in tracks:
            if track.get("role") != "lead" or track.get("kind") == "percussion":
                continue
            inst = instruments.get(track.get("instrument_id"))
            if inst is None:
                continue
            lo, hi = int(inst["range"][0]), int(inst["range"][1])
            for note in track.get("notes") or []:
                if not isinstance(note, dict):
                    continue
                try:
                    start = float(note["start"])
                    pitch = float(note["pitch"])
                except (KeyError, TypeError, ValueError):
                    continue
                if not is_strong_beat(start, meter):
                    continue
                chord = chords_by_bar.get(bar_index(start, bpb))
                if not chord:
                    continue
                pcs = {int(round(x)) % 12 for x in chord.get("notes", []) if isinstance(x, (int, float))}
                if not pcs:
                    continue
                p = int(round(pitch))
                if p % 12 in pcs:
                    continue
                snapped = nearest_with_pcs(p, pcs, lo, hi)
                if snapped is None:
                    continue
                note["pitch"] = int(snapped)
                note["name"] = midi_to_name(snapped)


def fix_issues(project: dict) -> dict:
    """自动修复当前工程的所有 warning，返回新工程（深拷贝，不改入参、不动 revision 计数）。

    - 无 warning：原样返回深拷贝；
    - 存在无法自动修复的 error（结构损坏、缺主旋律、缺段、空轨等）：抛中文 ValueError；
    - 修完保证 validate() 为空（否则抛 ValueError）。
    """
    if not isinstance(project, dict):
        raise ValueError("工程数据必须是对象")
    fixed = copy.deepcopy(project)
    for _ in range(6):
        issues = validate(fixed)
        errors = [i for i in issues if i.get("severity") == "error"]
        if errors:
            messages = "；".join(str(i.get("message") or i.get("code")) for i in errors[:5])
            more = "…" if len(errors) > 5 else ""
            raise ValueError(f"工程存在无法自动修复的结构问题（{len(errors)} 项）：{messages}{more}；请使用 regenerate_all 重新生成")
        if not issues:
            break
        _fix_warnings(fixed)
    remaining = validate(fixed)
    if remaining:
        messages = "；".join(str(i.get("message") or i.get("code")) for i in remaining[:5])
        raise ValueError(f"仍有 {len(remaining)} 项校验问题无法自动修复：{messages}；请使用 regenerate_all 重新生成")
    engine.refresh_derived(fixed)
    return fixed


# ===========================================================================
# 段落/全曲重新生成
# ===========================================================================


def _regenerate_sections(project: dict, context: dict, target_sids: set[str],
                         force_intro_variation: bool = False) -> None:
    """只重新生成目标段的音符：保持各轨在该段的「演奏/休止」状态；其它段音符原样保留。

    lead 在 A/A2/B/A3 必定重新生成（即便此前缺失）；对位/和声轨按更新后的 lead 派生。
    `force_intro_variation=True`（仅 regenerate_section 使用）：重做前奏时让主旋律以
    「动机变体」进入前奏（即使原本前奏没有主旋律），保证重新生成前奏一定有可见变化。
    """
    lead_track = _lead_track(project)
    active_by_track: dict[str, set[str]] = {}
    for track in project.get("tracks") or []:
        if not isinstance(track, dict):
            continue
        act = {sid for sid in target_sids if any(n.get("section") == sid for n in track.get("notes") or [])}
        if track is lead_track:
            act |= target_sids & set(MAIN_SECTIONS)
            if force_intro_variation and "intro" in target_sids:
                act.add("intro")
        active_by_track[track.get("id")] = act
    if force_intro_variation and "intro" in target_sids:
        context["regenerate_intro"] = True

    lead_new = engine.generate_track_notes(context, lead_track, active_by_track.get(lead_track.get("id"), set()), {}, 1.0)
    lead_track["notes"] = _replace_section_notes(lead_track, active_by_track.get(lead_track.get("id"), set()), lead_new)
    lead_by_section = _lead_by_section(project)

    for track in project.get("tracks") or []:
        if not isinstance(track, dict) or track is lead_track:
            continue
        act = active_by_track.get(track.get("id")) or set()
        if not act:
            continue
        new_notes = engine.generate_track_notes(context, track, act, lead_by_section, 1.0)
        track["notes"] = _replace_section_notes(track, act, new_notes)


def _rebuild_all_notes(project: dict, context: dict, lead_track: dict) -> None:
    """重新生成全曲所有轨道的音符（regenerate_all / set_complexity 用）。

    保持每轨原有的演奏段落；对没有音符的轨（异常的「空轨」）按曲风默认编配补全；
    保证每个段落至少有一条轨演奏、lead 在 A/A2/B/A3 有音符（修好可恢复的 error）。
    """
    style = context["style"]
    active_by_track: dict[str, set[str]] = {}
    for track in project.get("tracks") or []:
        if not isinstance(track, dict):
            continue
        act = _activity_from_notes(track)
        if not act:
            try:
                spec = engine.make_track_spec(track.get("role", "harmony"), track.get("instrument_id"))
                act = engine.role_activity(style, spec["role"], spec["comp"])
            except Exception:  # noqa: BLE001 - 未知乐器无法补全，留给校验报错
                act = set()
        if track is lead_track:
            act |= set(MAIN_SECTIONS)
        active_by_track[track.get("id")] = act
    covered: set[str] = set()
    for act in active_by_track.values():
        covered |= act
    missing = [sid for sid in SECTION_ORDER if sid not in covered]
    if missing:
        active_by_track[lead_track["id"]] = active_by_track.get(lead_track["id"], set()) | set(missing)

    lead_notes = engine.generate_track_notes(context, lead_track, active_by_track[lead_track["id"]], {}, 1.0)
    lead_track["notes"] = lead_notes
    lead_by_section = _lead_by_section(project)
    for track in project.get("tracks") or []:
        if not isinstance(track, dict) or track is lead_track:
            continue
        act = active_by_track.get(track.get("id")) or set()
        if not act:
            continue
        track["notes"] = engine.generate_track_notes(context, track, act, lead_by_section, 1.0)


# ===========================================================================
# 各 action 的处理函数：返回 (summary, 是否为实质修改)
# ===========================================================================


def _h_fix_issues(project: dict, action: dict):
    before = validate(project)
    errors = [i for i in before if i.get("severity") == "error"]
    if errors:
        messages = "；".join(str(i.get("message") or i.get("code")) for i in errors[:3])
        raise ValueError(f"存在无法自动修复的结构问题：{messages}；请改用 regenerate_all 重新生成")
    warnings = [i for i in before if i.get("severity") == "warning"]
    if not warnings:
        return "校验通过，无需修正", False
    fixed = fix_issues(project)
    project.clear()
    project.update(fixed)
    codes = sorted({str(i.get("code")) for i in warnings})
    code_text = "、".join(_CODE_CN.get(c, c) for c in codes)
    return f"自动修正 {len(warnings)} 项校验问题（{code_text}）", False


def _h_set_bpm(project: dict, action: dict):
    value = _as_int(action.get("value"), "set_bpm 的 value")
    if not 50 <= value <= 180:
        raise ValueError("set_bpm 的 value 需在 50–180 之间")
    if project.get("bpm") == value:
        return f"速度已是 {value} BPM，未改动", True
    project["bpm"] = value
    engine.refresh_derived(project)
    return f"速度调整为 {value} BPM（时长约 {project.get('duration_seconds', 0):.1f} 秒，音符位置不变）", True


def _prepare_section_regen(project: dict, context: dict, sid: str, count: int) -> str:
    """为「只重新生成某一段（或改变某段能量）」准备上下文，返回给用户看的追加说明。

    - A 段只有 2 小节时，A 段本身就是动机：必须同时换掉动机，A 开头才会与 motif 一起变化；
    - A″ 段只有 2 小节时，原本是动机复制：改用倒影变奏重写，保证确有变化；
    - 4 小节以上的主段：应答句循环错开 + 轮廓即兴 + 首句轮廓变体，让旋律与之前明显不同。
    """
    extra_note = ""
    bars = _section(project, sid).get("bars")
    if sid == "A" and bars == 2:
        lead_track = _lead_track(project)
        lead_inst = context["instruments"].get(lead_track.get("instrument_id"))
        if lead_inst is not None:
            motif_base = project.get("motif_seed", project.get("seed", 0))
            new_motif_seed = engine.derive_seed(
                motif_base, "motif-regen", project["section_seeds"][sid], count
            )
            kind = "answer"  # 2 小节 A 段重新生成：用动机的倒影轮廓重写，变化足够明显
            motif = engine.make_motif(
                context["style"], lead_inst, new_motif_seed, project.get("complexity", "standard"),
                context["meter"], context["bpb"], context["scale_pcs"], contour_kind=kind,
                chords=context.get("motif_chords"),
            )
            project["motif"] = motif
            project["motif_seed"] = new_motif_seed
            context["motif"] = motif
            extra_note = "（A 段即动机，动机已一并重写）"
    elif sid == "A3" and bars == 2:
        # 2 小节的 A″ 段原本就是动机的复制；重新生成时改用「倒影变奏」，让它确实换一句
        context["lead_variation_sections"] = {"A3"}
        extra_note = "（以动机的倒影变奏重写 2 小节回归段）"
    if sid in MAIN_SECTIONS and bars >= 4:
        # 4 小节以上的段落：应答句循环错开 + 首句变体 + 轮廓即兴，让重新生成后的旋律与之前明显不同
        context["lead_response_shift"] = {sid}
    return extra_note


def _h_set_energy(project: dict, action: dict):
    sid = _resolve_section(project, action.get("section"))
    delta = _as_float(action.get("delta"), "set_energy 的 delta")
    if delta < -0.35 - 1e-9 or delta > 0.35 + 1e-9:
        raise ValueError("set_energy 的 delta 需在 -0.35 到 0.35 之间")
    sec = _section(project, sid)
    old = float(sec.get("energy", 0.6))
    new_energy = round(engine._clamp(old + delta, 0.2, 1.0), 4)
    label = engine.SECTION_CN.get(sid, sid)
    if abs(new_energy - old) < 1e-9:
        return f"「{label}」能量已是 {old:g}（范围 0.2–1.0），未改动音符", True
    sec["energy"] = new_energy
    # 关键：能量变化时同时换该段的 section_seed，让旋律轮廓、加花、织体与鼓点一起变——
    # 否则「更活泼」只会变成音量变大，旋律还是原样。旧段音符因此被真正重新编排。
    count = int((project.get("revision") or {}).get("count", 0) or 0)
    project.setdefault("section_seeds", {})[sid] = engine.derive_seed(
        project.get("seed", 0), "energy", sid, f"{new_energy:g}", count
    )
    context = engine.build_context(project)
    if sid in MAIN_SECTIONS:
        # 与 regenerate_section 相同的可见变化保障：2 小节 A 段换动机 / 2 小节 A″ 段用倒影 /
        # 4 小节以上主段错开应答循环。保证「更活泼一点」真的改旋律与节奏，而不只是改音量。
        _prepare_section_regen(project, context, sid, count)
    _regenerate_sections(project, context, {sid})
    engine.refresh_derived(project)
    return f"「{label}」能量 {old:g} → {new_energy:g}：重新编排该段旋律、加花、伴奏与鼓点（其他段落保持逐音符不变）", True


def _h_regenerate_section(project: dict, action: dict):
    sid = _resolve_section(project, action.get("section"))
    count = int((project.get("revision") or {}).get("count", 0) or 0)
    raw_seed = action.get("seed")
    section_seeds = project.setdefault("section_seeds", {})
    if raw_seed is not None:
        seed_val = _as_int(raw_seed, "regenerate_section 的 seed")
        section_seeds[sid] = engine.derive_seed(project.get("seed", 0), "section-regen", sid, seed_val)
    else:
        section_seeds[sid] = engine.derive_seed(project.get("seed", 0), "section-regen", sid, "auto", count)
    context = engine.build_context(project)
    label = engine.SECTION_CN.get(sid, sid)
    extra_note = _prepare_section_regen(project, context, sid, count)
    _regenerate_sections(project, context, {sid}, force_intro_variation=(sid == "intro"))
    engine.refresh_derived(project)
    return f"重新生成「{label}」：该段旋律/伴奏已焕新{extra_note}，其他段落保持不变", True


def _h_regenerate_all(project: dict, action: dict):
    count = int((project.get("revision") or {}).get("count", 0) or 0)
    raw_seed = action.get("seed")
    if raw_seed is not None:
        new_seed = _as_int(raw_seed, "regenerate_all 的 seed")
    else:
        new_seed = engine.derive_seed(project.get("seed", 0), "regen-all", count)
    lead_track = _lead_track(project)
    project["seed"] = new_seed
    project["motif_seed"] = new_seed
    project["section_seeds"] = {sid: engine.derive_seed(new_seed, "section", sid) for sid in SECTION_ORDER}
    context = engine.build_context(project)
    lead_inst = context["instruments"].get(lead_track.get("instrument_id"))
    if lead_inst is None:
        raise ValueError("主旋律轨使用了未知乐器，无法重新生成；请先 replace_lead 或重新作曲")
    motif_kind = ["base", "calm", "answer", "reverse"][engine.derive_seed(new_seed, "motif-kind") % 4]
    motif = engine.make_motif(
        context["style"], lead_inst, new_seed, project.get("complexity", "standard"),
        context["meter"], context["bpb"], context["scale_pcs"], contour_kind=motif_kind,
        chords=context.get("motif_chords"),
    )
    project["motif"] = motif
    context["motif"] = motif
    _rebuild_all_notes(project, context, lead_track)
    engine.refresh_derived(project)
    return f"整首重新生成（seed {new_seed}）：动机、主旋律与所有伴奏均已焕新；风格/乐器/速度/曲式/能量保持不变", True


def _h_set_complexity(project: dict, action: dict):
    raw = action.get("value")
    mapping = {"simple": "simple", "简单": "simple", "standard": "standard", "标准": "standard"}
    value = mapping.get(raw.strip().lower() if isinstance(raw, str) else raw)
    if value is None:
        raise ValueError("set_complexity 的 value 只能是 'simple' 或 'standard'")
    if project.get("complexity") == value:
        return f"复杂度已是 {'simple（简单）' if value == 'simple' else 'standard（标准）'}，未改动", True
    project["complexity"] = value
    lead_track = _lead_track(project)
    base_seed = int(project.get("seed", 0) or 0)
    motif_base = int(project.get("motif_seed", base_seed) or base_seed)
    project["section_seeds"] = {sid: engine.derive_seed(base_seed, "section", sid, value) for sid in SECTION_ORDER}
    context = engine.build_context(project)
    lead_inst = context["instruments"].get(lead_track.get("instrument_id"))
    if lead_inst is None:
        raise ValueError("主旋律轨使用了未知乐器，无法切换复杂度；请先 replace_lead")
    motif = engine.make_motif(
        context["style"], lead_inst, motif_base, value, context["meter"], context["bpb"], context["scale_pcs"],
        chords=context.get("motif_chords"),
    )
    project["motif"] = motif
    context["motif"] = motif
    _rebuild_all_notes(project, context, lead_track)
    engine.refresh_derived(project)
    if value == "simple":
        return "复杂度改为「简单」：重写全部音符，旋律跳进收窄、伴奏与鼓点减密、动机保留", True
    return "复杂度改为「标准」：重写全部音符，恢复完整伴奏织体与加花", True


def _h_add_instrument(project: dict, action: dict):
    iid = action.get("instrument_id")
    if not isinstance(iid, str) or not iid.strip():
        raise ValueError("add_instrument 需要 instrument_id（乐器 id）")
    iid = iid.strip()
    instruments = get_instruments()
    inst = instruments.get(iid)
    if inst is None:
        raise ValueError(f"未知乐器：{iid!r}；请从乐器列表中选择")
    style = get_style((project.get("style") or {}).get("id"))
    if style is None:
        raise ValueError("工程缺少有效的曲风信息，无法加入乐器")
    if iid not in (style.get("instruments") or []):
        names = "、".join(instruments[x]["name"] for x in style["instruments"] if x in instruments)
        raise ValueError(f"乐器「{inst['name']}」不能用于「{style['name']}」曲风；可用乐器：{names}")
    old_ids = [e.get("id") for e in project.get("instruments") or [] if isinstance(e, dict)]
    tracks = [t for t in project.get("tracks") or [] if isinstance(t, dict)]
    if iid in old_ids or any(t.get("instrument_id") == iid for t in tracks):
        return f"「{inst['name']}」已在编制中，未重复添加（其余内容保持不变）", True

    roles = inst.get("roles") or []
    existing_roles = {t.get("role") for t in tracks}
    new_roles: list[str] = []
    if "bass" in roles and "bass" not in existing_roles:
        new_roles.append("bass")
    elif "harmony" in roles or "lead" in roles:
        # 已有 lead 时，lead 能力的乐器作为和声/对位轨（Lead 约定）；只擅长 lead 的笛类则作对位旋律
        new_roles.append("harmony")
    if "rhythm" in roles:
        new_roles.append("rhythm")
    if not new_roles:
        new_roles = ["harmony"]

    specs = [engine.make_track_spec(role, iid) for role in new_roles]
    used_ids = {t.get("id") for t in tracks}
    new_tracks = _new_tracks_from_specs(specs, used_ids)
    melodic_now = sum(1 for t in tracks if t.get("kind") != "percussion")
    melodic_add = sum(1 for t in new_tracks if t.get("kind") != "percussion")
    if melodic_now + melodic_add > 9:
        raise ValueError("旋律轨最多 9 条（MIDI 通道 0–8），无法再加入会新增旋律轨的乐器；请先移除一件旋律乐器")

    context = engine.build_context(project)
    lead_by_section = _lead_by_section(project)
    for spec, track in zip(specs, new_tracks):
        act = engine.role_activity(context["style"], spec["role"], spec["comp"])
        track["notes"] = engine.generate_track_notes(context, track, act, lead_by_section, 1.0)
    project["tracks"] = tracks + new_tracks
    engine.reassign_channels(project["tracks"])
    engine.rebuild_project_instruments(project, old_ids + [iid])
    engine.refresh_derived(project)
    track_names = "、".join(t["name"] for t in new_tracks)
    return f"加入{inst['name']}：新增「{track_names}」，已生成全曲声部；其余轨道保持不变", True


def _h_remove_instrument(project: dict, action: dict):
    iid = action.get("instrument_id")
    if not isinstance(iid, str) or not iid.strip():
        raise ValueError("remove_instrument 需要 instrument_id（乐器 id）")
    iid = iid.strip()
    instruments = get_instruments()
    inst = instruments.get(iid)
    name = inst["name"] if inst else iid
    old_ids = [e.get("id") for e in project.get("instruments") or [] if isinstance(e, dict)]
    tracks = [t for t in project.get("tracks") or [] if isinstance(t, dict)]
    mine = [t for t in tracks if t.get("instrument_id") == iid]
    if iid not in old_ids and not mine:
        return f"编制中没有「{name}」，未做改动", True
    if any(t.get("role") == "lead" for t in mine):
        raise ValueError(f"「{name}」是主旋律乐器，不能直接移除；请先用 replace_lead 把主旋律换成别的乐器")
    project["tracks"] = [t for t in tracks if t.get("instrument_id") != iid]
    engine.reassign_channels(project["tracks"])
    engine.rebuild_project_instruments(project, [x for x in old_ids if x != iid])

    # 如果移除后某些段落没有任何音符（常见于前奏/尾奏的和声轨被删），让主旋律补上这些段落
    context = engine.build_context(project)
    lead_track = _lead_track(project)
    covered = {n.get("section") for t in project["tracks"] for n in (t.get("notes") or []) if isinstance(n, dict)}
    missing = [sid for sid in SECTION_ORDER if sid not in covered]
    if missing:
        new_notes = engine.generate_track_notes(context, lead_track, set(missing), {}, 1.0)
        lead_track["notes"] = _replace_section_notes(lead_track, set(missing), new_notes)
    engine.refresh_derived(project)
    if missing:
        labels = "、".join(engine.SECTION_CN.get(sid, sid) for sid in missing)
        return f"移除{name}并删除其轨道；为避免「{labels}」空段，已让主旋律补上相应段落", True
    return f"移除{name}：其全部轨道已删除，其余内容保持不变", True


def _role_compatible(track_role: str, to_roles: list[str]) -> bool:
    if track_role == "lead":
        return "lead" in to_roles
    if track_role == "bass":
        return "bass" in to_roles
    if track_role == "rhythm":
        return "rhythm" in to_roles
    if track_role == "harmony":
        return "harmony" in to_roles or "lead" in to_roles
    return False


def _h_replace_instrument(project: dict, action: dict):
    from_id = action.get("from")
    to_id = action.get("to")
    if not isinstance(from_id, str) or not from_id.strip() or not isinstance(to_id, str) or not to_id.strip():
        raise ValueError("replace_instrument 需要 from 与 to 两个乐器 id")
    from_id, to_id = from_id.strip(), to_id.strip()
    instruments = get_instruments()
    from_inst, to_inst = instruments.get(from_id), instruments.get(to_id)
    if from_inst is None:
        raise ValueError(f"未知乐器：{from_id!r}")
    if to_inst is None:
        raise ValueError(f"未知乐器：{to_id!r}")
    style = get_style((project.get("style") or {}).get("id"))
    if style is None:
        raise ValueError("工程缺少有效的曲风信息，无法替换乐器")
    if to_id not in (style.get("instruments") or []):
        names = "、".join(instruments[x]["name"] for x in style["instruments"] if x in instruments)
        raise ValueError(f"乐器「{to_inst['name']}」不能用于「{style['name']}」曲风；可用乐器：{names}")
    if from_id == to_id:
        raise ValueError("from 与 to 不能是同一件乐器；如果只是想重新生成，请用 regenerate_section")
    old_ids = [e.get("id") for e in project.get("instruments") or [] if isinstance(e, dict)]
    tracks = [t for t in project.get("tracks") or [] if isinstance(t, dict)]
    from_tracks = [t for t in tracks if t.get("instrument_id") == from_id]
    if not from_tracks:
        raise ValueError(f"编制中没有「{from_inst['name']}」，无法替换")
    if to_id in old_ids or any(t.get("instrument_id") == to_id for t in tracks):
        raise ValueError(f"「{to_inst['name']}」已在编制中，不能重复替换；请换一件未使用的乐器")

    to_roles = to_inst.get("roles") or []
    for t in from_tracks:
        if not _role_compatible(t.get("role"), to_roles):
            raise ValueError(
                f"乐器「{to_inst['name']}」不能担任「{_ROLE_CN.get(t.get('role'), t.get('role'))}」角色，"
                f"无法替换「{from_inst['name']}」；请换一件有相应能力的乐器"
            )

    # 记录每轨原来的演奏段落（之后按「新轨 id」索引，供重新生成时保持该轨的演奏段落不变）
    active_map: dict[str, set[str]] = {}
    used_ids = {t.get("id") for t in tracks if t not in from_tracks}
    lead_changed = False
    for t in from_tracks:
        role = t.get("role")
        act = _activity_from_notes(t)
        if not act:
            try:
                spec_old = engine.make_track_spec(role, from_id)
                act = engine.role_activity(style, spec_old["role"], spec_old["comp"])
            except Exception:  # noqa: BLE001
                act = set()
        spec = engine.make_track_spec(role, to_id)
        new_id = _unique_track_id(spec["id"], used_ids)
        used_ids.add(new_id)
        active_map[new_id] = act
        t["id"] = new_id
        t["name"] = spec["name"]
        t["instrument_id"] = to_id
        t["instrument"] = to_inst["name"]
        t["program"] = int(spec["program"])
        t["kind"] = spec["kind"]
        t["gain"] = float(spec["gain"])
        t["pan"] = float(spec["pan"])
        if role == "lead":
            lead_changed = True

    order = [to_id if x == from_id else x for x in old_ids]
    if to_id not in order:
        order.append(to_id)
    engine.rebuild_project_instruments(project, order)

    context = engine.build_context(project)
    if lead_changed:
        lead_track = _lead_track(project)
        base_seed = int(project.get("motif_seed", project.get("seed", 0)) or 0)
        complexity = project.get("complexity", "standard")
        motif = engine.make_motif(
            context["style"], to_inst, base_seed, complexity, context["meter"], context["bpb"], context["scale_pcs"],
            chords=context.get("motif_chords"),
        )
        project["motif"] = motif
        context["motif"] = motif
        active_map.setdefault(lead_track["id"], set(MAIN_SECTIONS))
    lead_by_section = _lead_by_section(project)

    # 先重生成 lead（若被替换），再用更新后的 lead 生成其它被替换轨（对位等）
    for t in from_tracks:
        if t.get("role") != "lead":
            continue
        act = active_map.get(t["id"]) or set(MAIN_SECTIONS)
        new_notes = engine.generate_track_notes(context, t, act, {}, 1.0)
        t["notes"] = _replace_section_notes(t, act, new_notes)
    lead_by_section = _lead_by_section(project)
    for t in from_tracks:
        if t.get("role") == "lead":
            continue
        act = active_map.get(t["id"]) or set()
        if not act:
            continue
        new_notes = engine.generate_track_notes(context, t, act, lead_by_section, 1.0)
        t["notes"] = _replace_section_notes(t, act, new_notes)

    engine.reassign_channels(project["tracks"])
    engine.refresh_derived(project)
    if lead_changed:
        return f"把{from_inst['name']}换成{to_inst['name']}：角色保留，主旋律与动机已按新乐器重写，其余轨道不变", True
    return f"把{from_inst['name']}换成{to_inst['name']}：原有角色保留，仅重新生成被替换轨道，其余轨道与段落保持不变", True


def _h_replace_lead(project: dict, action: dict):
    iid = action.get("instrument_id")
    if not isinstance(iid, str) or not iid.strip():
        raise ValueError("replace_lead 需要 instrument_id（新主旋律乐器的 id）")
    iid = iid.strip()
    instruments = get_instruments()
    inst = instruments.get(iid)
    if inst is None:
        raise ValueError(f"未知乐器：{iid!r}")
    style = get_style((project.get("style") or {}).get("id"))
    if style is None:
        raise ValueError("工程缺少有效的曲风信息，无法更换主旋律")
    if iid not in (style.get("instruments") or []):
        names = "、".join(instruments[x]["name"] for x in style["instruments"] if x in instruments)
        raise ValueError(f"乐器「{inst['name']}」不能用于「{style['name']}」曲风；可用乐器：{names}")
    if "lead" not in (inst.get("roles") or []):
        names = "、".join(
            instruments[x]["name"] for x in style["instruments"]
            if x in instruments and "lead" in (instruments[x].get("roles") or [])
        )
        raise ValueError(f"「{inst['name']}」不能担任主旋律；可选的主旋律乐器：{names}")
    tracks = [t for t in project.get("tracks") or [] if isinstance(t, dict)]
    lead_tracks = [t for t in tracks if t.get("role") == "lead" and t.get("kind") != "percussion"]
    if not lead_tracks:
        raise ValueError("工程缺少主旋律轨（role='lead'），无法更换；请重新生成工程")
    current = lead_tracks[0]
    old_iid = current.get("instrument_id")
    old_inst = instruments.get(old_iid) or {"name": old_iid or "原主旋律"}
    if old_iid == iid:
        return f"主旋律已经是「{inst['name']}」，无需更换", True
    old_ids = [e.get("id") for e in project.get("instruments") or [] if isinstance(e, dict)]
    lead_act = _activity_from_notes(current) | set(MAIN_SECTIONS)

    # 删除所有 lead 轨与目标乐器现有轨（目标乐器的和声/对位轨之后按需重建）
    kept_tracks = [
        t for t in tracks
        if not (t.get("role") == "lead" and t.get("kind") != "percussion") and t.get("instrument_id") != iid
    ]
    used_ids = {t.get("id") for t in kept_tracks}
    lead_spec = engine.make_track_spec("lead", iid)
    new_lead = _new_tracks_from_specs([lead_spec], used_ids)[0]
    new_tracks: list[dict] = [new_lead]
    has_harmony = any(t.get("role") == "harmony" for t in kept_tracks)
    if not has_harmony and "harmony" in (inst.get("roles") or []):
        h_spec = engine.make_track_spec("harmony", iid)
        h_track = _new_tracks_from_specs([h_spec], used_ids)[0]
        new_tracks.append(h_track)
    project["tracks"] = new_tracks[:1] + kept_tracks + new_tracks[1:]
    engine.reassign_channels(project["tracks"])

    order = [iid] + [x for x in old_ids if x != iid]
    engine.rebuild_project_instruments(project, order)

    context = engine.build_context(project)
    base_seed = int(project.get("motif_seed", project.get("seed", 0)) or 0)
    complexity = project.get("complexity", "standard")
    motif = engine.make_motif(
        context["style"], inst, base_seed, complexity, context["meter"], context["bpb"], context["scale_pcs"],
        chords=context.get("motif_chords"),
    )
    project["motif"] = motif
    context["motif"] = motif

    new_lead["notes"] = engine.generate_track_notes(context, new_lead, lead_act, {}, 1.0)
    lead_by_section = _lead_by_section(project)
    if len(new_tracks) > 1:
        h_track = new_tracks[1]
        act = engine.role_activity(context["style"], "harmony", engine.make_track_spec("harmony", iid)["comp"])
        h_track["notes"] = engine.generate_track_notes(context, h_track, act, lead_by_section, 1.0)

    engine.refresh_derived(project)
    return f"主旋律由{old_inst['name']}换成{inst['name']}：已按新乐器的音域重写动机与主旋律，其余轨道保持不变", True


def _h_set_mood(project: dict, action: dict):
    raw = action.get("value")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("set_mood 的 value 应为非空的中文情绪描述，例如「雨夜、温暖、怀旧」")
    mood = raw.strip()[:60]
    if mood == project.get("mood"):
        return f"情绪已是「{mood}」，未改动", True
    project["mood"] = mood
    engine.refresh_derived(project)
    return f"情绪改为「{mood}」：keywords、封面提示词与 Suno 提示词已同步（音符不变）", True


def _ensure_title_options(project: dict, style: dict | None) -> None:
    """保证 title_options 至少有 3 个不重复的中文标题，且第一项等于当前标题。"""
    title = project.get("title") or "未命名"
    opts: list[str] = []
    for t in [title] + list(project.get("title_options") or []):
        if isinstance(t, str) and t.strip() and t not in opts:
            opts.append(t.strip())
    if style is not None:
        for t in engine.title_pool_for(style):
            if len(opts) >= 4:
                break
            if t not in opts:
                opts.append(t)
    n = 1
    while len(opts) < 3:
        extra = f"未命名的旋律 {n}"
        n += 1
        if extra not in opts:
            opts.append(extra)
    project["title_options"] = opts[:5] if len(opts) > 5 else opts


def _h_set_title(project: dict, action: dict):
    raw = action.get("value")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("set_title 的 value 应为非空标题")
    title = raw.strip()[:40]
    old = project.get("title")
    project["title"] = title
    opts = [title] + [t for t in (project.get("title_options") or []) if t != title]
    project["title_options"] = opts
    used = list(project.get("used_titles") or [])
    for t in (old, title):
        if isinstance(t, str) and t and t not in used:
            used.append(t)
    project["used_titles"] = used
    _ensure_title_options(project, get_style((project.get("style") or {}).get("id")))
    engine.refresh_derived(project)
    return f"标题改为《{title}》：标题选项首项与封面提示词已同步", True


def _h_new_title(project: dict, action: dict):
    style = get_style((project.get("style") or {}).get("id"))
    title = project.get("title") or "未命名"
    opts = [t for t in (project.get("title_options") or []) if isinstance(t, str) and t.strip()]
    if not opts:
        opts = [title]
    used = list(project.get("used_titles") or [])
    if title not in used:
        used.append(title)
    used_set = set(used)
    candidate = None
    for t in opts:
        if t != title and t not in used_set:
            candidate = t
            break
    if candidate is None and style is not None:
        for t in engine.title_pool_for(style):
            if t != title and t not in used_set and t not in opts:
                candidate = t
                break
    if candidate is None:
        n = 1
        while True:
            cand = f"{title}·变奏{n}"
            if cand not in used_set:
                candidate = cand
                break
            n += 1
    new_opts = [candidate] + [t for t in opts if t != candidate]
    shown: list[str] = []
    for t in new_opts:
        if t not in shown:
            shown.append(t)
    project["title"] = candidate
    project["title_options"] = shown[:6]
    used.append(candidate)
    project["used_titles"] = used
    _ensure_title_options(project, style)
    engine.refresh_derived(project)
    return f"标题换成《{candidate}》：标题选项首项与封面提示词已同步", True


#: 动作类型 → 处理函数
_HANDLERS = {
    "fix_issues": _h_fix_issues,
    "set_bpm": _h_set_bpm,
    "set_energy": _h_set_energy,
    "regenerate_section": _h_regenerate_section,
    "regenerate_all": _h_regenerate_all,
    "add_instrument": _h_add_instrument,
    "remove_instrument": _h_remove_instrument,
    "replace_instrument": _h_replace_instrument,
    "replace_lead": _h_replace_lead,
    "set_mood": _h_set_mood,
    "set_title": _h_set_title,
    "new_title": _h_new_title,
    "set_complexity": _h_set_complexity,
}

_ACTION_LIST_TEXT = (
    "fix_issues / set_bpm / set_energy / regenerate_section / regenerate_all / "
    "add_instrument / remove_instrument / replace_instrument / replace_lead / "
    "set_mood / set_title / new_title / set_complexity"
)


# ===========================================================================
# 对外入口
# ===========================================================================


def apply_revision(project: dict, actions: list[dict]) -> dict:
    """应用一组修改动作，返回新工程（深拷贝，不改入参）。

    - `actions` 必须是非空 list[dict]，每个 dict 至少含 `type`；未知 type 抛中文 ValueError；
    - 一个 action 失败时整个调用失败（不返回半成品）；
    - `fix_issues` 只修音符、只更新 updated_at，不增加 revision.count、不写 history；
    - 含实质修改时 revision.count += 1 并追加一条 history（含中文摘要与原始 actions），
      同一调用里即使附带 fix_issues 也只 +1。
    """
    if not isinstance(project, dict):
        raise ValueError("工程数据必须是对象（dict）")
    if not isinstance(actions, list) or not actions:
        raise ValueError("没有可执行的修改动作：actions 应为非空列表")
    new_project = copy.deepcopy(project)
    summaries: list[str] = []
    substantive = False
    for idx, action in enumerate(actions):
        if not isinstance(action, dict):
            raise ValueError(f"第 {idx + 1} 个修改动作必须是对象（dict）")
        atype = action.get("type")
        if not isinstance(atype, str) or not atype.strip():
            raise ValueError(f"第 {idx + 1} 个修改动作缺少 type 字段")
        atype = atype.strip()
        handler = _HANDLERS.get(atype)
        if handler is None:
            raise ValueError(f"不支持的修改动作：{atype!r}；可用动作：{_ACTION_LIST_TEXT}")
        summary, is_substantive = handler(new_project, action)
        if summary:
            summaries.append(summary)
        if is_substantive:
            substantive = True

    now = _now_iso()
    new_project["updated_at"] = now
    if substantive:
        revision = new_project.get("revision")
        if not isinstance(revision, dict):
            revision = {"count": 0, "history": []}
            new_project["revision"] = revision
        revision["count"] = int(revision.get("count", 0) or 0) + 1
        history = revision.get("history")
        if not isinstance(history, list):
            history = []
            revision["history"] = history
        history.append({
            "at": now,
            "summary": "；".join(summaries) if summaries else "修改工程",
            "actions": copy.deepcopy(actions),
        })
    engine.refresh_derived(new_project)
    return new_project


__all__ = ["apply_revision", "fix_issues"]
