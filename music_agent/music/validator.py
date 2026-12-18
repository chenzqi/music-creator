"""工程校验器：把 project 的硬约束（error）与可修复的软约束（warning）找出来。

`validate(project) -> list[issue]`，issue 结构见 docs/CONTRACT.md §4.3：

    {"severity": "error" | "warning", "code": "...", "message": "中文、可行动",
     "section": "B" | None, "track": "lead_tin_whistle" | None}

检查项：
- error：`no_sections`、`missing_section`、`no_lead`、`empty_track`、`empty_section`、
  `unknown_instrument`、`invalid_form`，以及额外补充的 `invalid_chords`（和弦覆盖/调内检查）。
- warning：`bar_overrun`、`out_of_scale`、`out_of_range`、`monophonic_overlap`、
  `strong_beat_non_chord`（由 revise.fix_issues 自动修正）。

纪律：本模块只读 project，不修改入参；对畸形数据尽量返回可读 issue 而不是抛异常。
"""
from __future__ import annotations

import math

from ..knowledge import get_instruments, get_style
from .theory import (
    NOTE_TO_PC,
    bar_index,
    chord_pcs,
    is_strong_beat,
    key_display_cn,
    meter_beats_per_bar,
    midi_to_name,
    normalize_meter,
    parse_key,
    pc_name,
    scale_pcs,
)

# 固定曲式与展示名（契约 §2.1-1 / §2.2）
SECTION_ORDER = ["intro", "A", "A2", "B", "A3", "outro"]
SECTION_CN = {"intro": "前奏", "A": "A 段", "A2": "A′ 段", "B": "B 段", "A3": "A″ 段", "outro": "尾奏"}
MAIN_SECTIONS = ["A", "A2", "B", "A3"]

_EPS = 1e-6


def _make_issue(severity: str, code: str, message: str, section=None, track=None) -> dict:
    return {"severity": severity, "code": code, "message": message, "section": section, "track": track}


def _as_number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _scale_pc_set(project: dict) -> tuple[set[int] | None, list[str]]:
    """从 project 的 scale_notes / key 推导调内音级集合；返回 (集合, 音名列表)。"""
    raw = project.get("scale_notes")
    names: list[str] = []
    pcs: set[int] = set()
    if isinstance(raw, list):
        for item in raw:
            text = str(item).strip()
            key = text[0].upper() + text[1:] if text else ""
            if key in NOTE_TO_PC:
                pcs.add(NOTE_TO_PC[key] % 12)
                names.append(key)
    if pcs:
        return pcs, names
    try:
        pcs = set(scale_pcs(project.get("key", "")))
        names = [pc_name(pc) for pc in sorted(pcs)]
        return pcs, names
    except Exception:  # noqa: BLE001 - 调性缺失时静默跳过相关检查
        return None, []


def validate(project: dict) -> list[dict]:
    """校验工程，返回按「结构 error → 软约束 warning」排序的 issue 列表。

    契约判定标准：返回空列表 = 工程通过校验。
    """
    if not isinstance(project, dict):
        return [_make_issue("error", "no_sections", "工程数据不是对象，无法校验；请重新生成工程。")]

    errors: list[dict] = []
    w_bar: list[dict] = []
    w_scale: list[dict] = []
    w_range: list[dict] = []
    w_overlap: list[dict] = []
    w_strong: list[dict] = []

    def err(code: str, message: str, section=None, track=None) -> None:
        errors.append(_make_issue("error", code, message, section, track))

    # ------------------------------------------------------------------
    # 1. 曲式（form）结构
    # ------------------------------------------------------------------
    form = project.get("form")
    if not isinstance(form, list) or not form:
        err("no_sections", "工程没有任何曲式段落（form 为空或缺失）；请重新生成工程，至少需要 前奏/A/A′/B/A″/尾奏 六段。")
        return errors

    form_sections = [sec for sec in form if isinstance(sec, dict)]
    sec_by_id: dict[str, dict] = {}
    raw_ids: list = []
    for sec in form:
        if isinstance(sec, dict):
            sid = sec.get("id")
            raw_ids.append(sid)
            if sid not in sec_by_id:
                sec_by_id[sid] = sec
        else:
            raw_ids.append(None)
    missing = [sid for sid in SECTION_ORDER if sid not in sec_by_id]
    for sid in missing:
        err(
            "missing_section",
            f"缺少「{SECTION_CN[sid]}」段落（id={sid}）；六段曲式必须齐全，可重新生成整首或补齐该段。",
            section=sid,
        )
    if not missing and raw_ids != SECTION_ORDER:
        err(
            "invalid_form",
            "曲式段落顺序或数量不正确：必须依次为 intro、A、A2、B、A3、outro；"
            f"当前为 {'、'.join(str(x) for x in raw_ids)}。",
        )

    # 拍号 / BPM
    meter: str | None = None
    bpb: float | None = None
    try:
        meter = normalize_meter(project.get("meter", ""))
        bpb = meter_beats_per_bar(meter)
    except Exception:  # noqa: BLE001
        err("invalid_form", f"拍号 {project.get('meter')!r} 无法识别（应形如 '4/4' 或 '6/8'）。")

    bpm = _as_number(project.get("bpm"))
    bpm_ok = bpm is not None and 50 <= bpm <= 180
    if bpm is None:
        err("invalid_form", f"BPM {project.get('bpm')!r} 不合法：应为 50–180 的数字。")
    elif not bpm_ok:
        err("invalid_form", f"BPM {bpm:g} 超出 50–180 的范围；请把速度调到 50–180 之间。")

    # 曲式时间连续性
    sec_range: dict[str, tuple[float, float]] = {}
    sec_bars_ok = True
    for sid in SECTION_ORDER:
        sec = sec_by_id.get(sid)
        if sec is None:
            sec_bars_ok = False
            continue
        start = _as_number(sec.get("start_beat"))
        dur = _as_number(sec.get("duration_beats"))
        if start is not None and dur is not None:
            sec_range[sid] = (start, start + dur)

    form_problems: list[str] = []
    total_bars: int | None = 0
    if bpb is not None:
        exp_bar, exp_beat = 0, 0.0
        for sid in SECTION_ORDER:
            sec = sec_by_id.get(sid)
            if sec is None:
                total_bars = None
                continue
            bars = _as_number(sec.get("bars"))
            if bars is None or bars < 1 or abs(bars - round(bars)) > 1e-9:
                form_problems.append(f"{SECTION_CN[sid]} bars={sec.get('bars')!r} 不合法（应为 ≥1 的整数）")
                total_bars = None
                continue
            bars_i = int(round(bars))
            if total_bars is not None:
                total_bars += bars_i
            sb = _as_number(sec.get("start_bar"))
            if sb is None or abs(sb - exp_bar) > 1e-9:
                form_problems.append(f"{SECTION_CN[sid]} start_bar 应为 {exp_bar}，实际为 {sec.get('start_bar')!r}")
            st = _as_number(sec.get("start_beat"))
            if st is None or abs(st - exp_beat) > _EPS:
                form_problems.append(f"{SECTION_CN[sid]} start_beat 应为 {exp_beat:g}，实际为 {sec.get('start_beat')!r}")
            want = bars_i * bpb
            dur = _as_number(sec.get("duration_beats"))
            if dur is None or abs(dur - want) > _EPS:
                form_problems.append(
                    f"{SECTION_CN[sid]} duration_beats 应为 {want:g}（{bars_i} 小节 × {bpb:g} 拍），实际为 {sec.get('duration_beats')!r}"
                )
            exp_bar += bars_i
            exp_beat += want
        total_beats = _as_number(project.get("total_beats"))
        if total_beats is None or abs(total_beats - exp_beat) > _EPS:
            form_problems.append(f"total_beats 应为 {exp_beat:g}，实际为 {project.get('total_beats')!r}")
        if bpm_ok:
            want_seconds = round(exp_beat * 60.0 / float(bpm), 2)
            ds = _as_number(project.get("duration_seconds"))
            if ds is None or abs(ds - want_seconds) > 0.15:
                form_problems.append(
                    f"duration_seconds 应为 {want_seconds:g} 秒（total_beats×60÷BPM），实际为 {project.get('duration_seconds')!r}"
                )
    if form_problems:
        err("invalid_form", "曲式时间/小节数不一致：" + "；".join(form_problems) + "。可用 regenerate_all 重建工程。")

    # ------------------------------------------------------------------
    # 2. 调内音级 & 和弦
    # ------------------------------------------------------------------
    scale_set, scale_names = _scale_pc_set(project)
    if scale_set is None:
        err("invalid_form", "缺少可用的调性/音阶（key 与 scale_notes 都不可解析）；请重新生成工程。")
    key_cn = key_display_cn(str(project.get("key", "")))
    if not key_cn:
        key_cn = "当前调性"

    chords = project.get("chords")
    chord_by_bar: dict[int, dict] = {}
    chord_pcs_by_bar: dict[int, set[int]] = {}
    if bpb is not None:
        chord_problems: list[str] = []
        if not isinstance(chords, list):
            chord_problems.append("缺少和弦列表 chords")
        else:
            for idx, ch in enumerate(chords):
                if not isinstance(ch, dict):
                    chord_problems.append(f"chords[{idx}] 不是对象")
                    continue
                bar = _as_number(ch.get("bar"))
                if bar is None or bar < 0 or abs(bar - round(bar)) > 1e-9:
                    chord_problems.append(f"chords[{idx}] 的 bar={ch.get('bar')!r} 不合法")
                    continue
                bar_i = int(round(bar))
                if bar_i in chord_by_bar:
                    chord_problems.append(f"第 {bar_i + 1} 小节出现了多个和弦")
                    continue
                chord_by_bar[bar_i] = ch
                sym = str(ch.get("symbol") or "?")
                notes = ch.get("notes")
                pcs: set[int] = set()
                if isinstance(notes, list):
                    for n in notes:
                        nv = _as_number(n)
                        if nv is not None:
                            pcs.add(int(round(nv)) % 12)
                if pcs:
                    chord_pcs_by_bar[bar_i] = pcs
            if total_bars is not None:
                for bar_i in range(total_bars):
                    ch = chord_by_bar.get(bar_i)
                    if ch is None:
                        chord_problems.append(f"第 {bar_i + 1} 小节缺少和弦")
                        continue
                    sym = str(ch.get("symbol") or "?")
                    beat = _as_number(ch.get("beat"))
                    if beat is None or abs(beat - bar_i * bpb) > _EPS:
                        chord_problems.append(f"第 {bar_i + 1} 小节和弦 beat 应为 {bar_i * bpb:g}，实际为 {ch.get('beat')!r}")
                    dur = _as_number(ch.get("duration_beats"))
                    if dur is None or abs(dur - bpb) > _EPS:
                        chord_problems.append(f"第 {bar_i + 1} 小节和弦 duration_beats 应为 {bpb:g}，实际为 {ch.get('duration_beats')!r}")
                    notes = ch.get("notes")
                    if not isinstance(notes, list) or len(notes) < 3:
                        chord_problems.append(f"第 {bar_i + 1} 小节 {sym} 和弦至少要有 3 个和弦音")
                        continue
                    bad_names: list[str] = []
                    for n in notes:
                        nv = _as_number(n)
                        if nv is None:
                            bad_names.append(repr(n))
                        elif scale_set is not None and int(round(nv)) % 12 not in scale_set:
                            bad_names.append(midi_to_name(nv))
                    if bad_names:
                        chord_problems.append(
                            f"第 {bar_i + 1} 小节 {sym} 和弦含调外音 {'/'.join(bad_names)}（{key_cn} 音阶：{'/'.join(scale_names)}）"
                        )
                extra_bars = sorted(b for b in chord_by_bar if b >= total_bars)
                if extra_bars:
                    chord_problems.append(f"chords 含有超出曲式范围的小节：{'、'.join(str(b + 1) for b in extra_bars)}")
        if chord_problems:
            err("invalid_chords", "和弦配置有问题：" + "；".join(chord_problems) + "。")

    # ------------------------------------------------------------------
    # 3. 轨道 / 乐器 / 音符
    # ------------------------------------------------------------------
    instruments_data = get_instruments()
    style_obj = project.get("style")
    style = get_style(style_obj.get("id")) if isinstance(style_obj, dict) else None
    allowed = set(style.get("instruments") or []) if style else None
    style_name = style.get("name") if style else None

    # 编制清单里的未知乐器
    proj_instruments = project.get("instruments")
    if isinstance(proj_instruments, list):
        for entry in proj_instruments:
            if not isinstance(entry, dict):
                continue
            iid = entry.get("id")
            if iid not in instruments_data:
                err(
                    "unknown_instrument",
                    f"编制列表里的乐器 {iid!r} 不存在；请从 instruments.json 的乐器中选择，或重新生成工程。",
                )

    tracks = project.get("tracks")
    if not isinstance(tracks, list):
        tracks = []

    lead_id: str | None = None
    lead_tracks: list[dict] = []

    def section_name(sid: str | None) -> str:
        if sid in sec_by_id:
            name = sec_by_id[sid].get("name")
            if isinstance(name, str) and name.strip():
                return name.strip()
        return SECTION_CN.get(sid or "", str(sid or "未知段落"))

    def locate(beat: float) -> str | None:
        for sid in SECTION_ORDER:
            rng = sec_range.get(sid)
            if rng is None:
                continue
            start, end = rng
            if start - _EPS <= beat < end - _EPS:
                return sid
        return None

    def pos_text(sid: str | None, beat: float | None) -> str:
        base = section_name(sid)
        if sid is None or beat is None or bpb is None:
            return base
        sec = sec_by_id.get(sid) or {}
        sb = _as_number(sec.get("start_bar"))
        if sb is None:
            return base
        local = bar_index(beat, bpb) - int(round(sb)) + 1
        return f"{base}第 {max(local, 1)} 小节"

    # 各段是否被音符覆盖、主旋律是否出现
    present_sections = [sid for sid in SECTION_ORDER if sid in sec_by_id]
    covered = {sid: False for sid in present_sections}
    lead_in = {sid: False for sid in present_sections}

    track_entries: list[dict] = []
    for idx, track in enumerate(tracks):
        if not isinstance(track, dict):
            continue
        tid = track.get("id") or f"track-{idx}"
        role = track.get("role")
        kind = track.get("kind", "melodic")
        is_perc = kind == "percussion"
        iid = track.get("instrument_id")
        inst = instruments_data.get(iid) if isinstance(iid, str) else None
        tname = track.get("name") or tid
        if iid not in instruments_data:
            err(
                "unknown_instrument",
                f"轨道「{tname}」使用了不存在的乐器 {iid!r}；请改用 instruments.json 中存在的乐器，或替换/删除该轨。",
                track=tid,
            )
        elif allowed is not None and iid not in allowed:
            available_text = "、".join(instruments_data[x]["name"] + f"（{x}）" for x in style["instruments"] if x in instruments_data)
            err(
                "unknown_instrument",
                f"乐器「{inst['name']}」（{iid}）不在「{style_name}」的可用乐器里；该曲风可用：{available_text}。",
                track=tid,
            )
        notes = track.get("notes")
        if not isinstance(notes, list):
            notes = []
        if not notes:
            err("empty_track", f"轨道「{tname}」没有任何音符；请删除该轨或为它生成音符（regenerate_all / add_instrument 可重建）。", track=tid)

        is_lead = role == "lead" and not is_perc and iid in instruments_data
        if is_lead:
            lead_tracks.append({"track": track, "tid": tid, "inst": inst, "notes": notes})
            if lead_id is None:
                lead_id = tid

        inst_name = inst.get("name") if inst else str(iid)
        valid_notes: list[dict] = []  # 供 lead 重叠/强拍检查使用的已解析音符

        for nidx, note in enumerate(notes):
            if not isinstance(note, dict):
                w_bar.append(_make_issue("warning", "bar_overrun", f"轨道「{tname}」第 {nidx + 1} 个音符不是对象，建议删除该音符。", None, tid))
                continue
            start = _as_number(note.get("start"))
            dur = _as_number(note.get("dur"))
            pitch = _as_number(note.get("pitch"))
            if start is None or dur is None or pitch is None:
                w_bar.append(
                    _make_issue(
                        "warning",
                        "bar_overrun",
                        f"轨道「{tname}」第 {nidx + 1} 个音符数据不完整（start/dur/pitch 需为数字），建议删除或重新生成。",
                        note.get("section") if note.get("section") in sec_by_id else None,
                        tid,
                    )
                )
                continue
            sid_found = locate(start)
            sid_label = sid_found if sid_found is not None else (note.get("section") if note.get("section") in sec_by_id else None)
            note_section = note.get("section")
            ptext = pos_text(sid_label, start)

            # 覆盖统计（按音符实际位置，而不是只信 section 字段）
            if sid_found is not None:
                covered[sid_found] = True
                if is_lead:
                    lead_in[sid_found] = True

            # --- bar_overrun 系列 -------------------------------------------------
            if dur <= 0:
                w_bar.append(
                    _make_issue(
                        "warning",
                        "bar_overrun",
                        f"{ptext}音符时值为 {dur:g} 拍（必须 > 0）；请缩短/延长到段内正时值，或删除该音符。",
                        sid_label,
                        tid,
                    )
                )
            if sid_found is None:
                if sec_range:
                    w_bar.append(
                        _make_issue(
                            "warning",
                            "bar_overrun",
                            f"音符起点 {start:g} 拍不在六段曲式的任何段落内（全曲 0–{max(e for _, e in sec_range.values()):g} 拍）；请把它移回段内或删除。",
                            sid_label,
                            tid,
                        )
                    )
            else:
                s_start, s_end = sec_range[sid_found]
                if note_section != sid_found:
                    w_bar.append(
                        _make_issue(
                            "warning",
                            "bar_overrun",
                            f"{ptext}音符的 section 标注为 {note_section!r}，但起点实际落在「{section_name(sid_found)}」；请把 section 改为 {sid_found!r}。",
                            sid_found,
                            tid,
                        )
                    )
                if start + dur > s_end + _EPS:
                    w_bar.append(
                        _make_issue(
                            "warning",
                            "bar_overrun",
                            f"{ptext}音符越过「{section_name(sid_found)}」结尾：结束于 {start + dur:g} 拍，而该段结束于 {s_end:g} 拍；请截短到段内或移回段内。",
                            sid_found,
                            tid,
                        )
                    )
                if start < s_start - _EPS:
                    w_bar.append(
                        _make_issue(
                            "warning",
                            "bar_overrun",
                            f"{ptext}音符起点 {start:g} 拍早于「{section_name(sid_found)}」起点 {s_start:g} 拍；请移回段内。",
                            sid_found,
                            tid,
                        )
                    )
            # --- 旋律轨音域 / 音阶（打击乐轨跳过） --------------------------------
            if not is_perc:
                if inst is not None:
                    lo, hi = inst.get("range", [0, 127])
                    if pitch < lo - _EPS or pitch > hi + _EPS:
                        w_range.append(
                            _make_issue(
                                "warning",
                                "out_of_range",
                                f"{ptext}{inst_name}音符 {midi_to_name(pitch)} 超出音域 {midi_to_name(lo)}–{midi_to_name(hi)}；可整体移八度或夹回音域内。",
                                sid_label,
                                tid,
                            )
                        )
                if scale_set is not None and int(round(pitch)) % 12 not in scale_set:
                    w_scale.append(
                        _make_issue(
                            "warning",
                            "out_of_scale",
                            f"{ptext}{inst_name}音符 {pc_name(int(round(pitch)))} 不在 {key_cn} 音阶内（可用音：{'/'.join(scale_names)}）；请改成最近的调内音。",
                            sid_label,
                            tid,
                        )
                    )
            valid_notes.append({"start": start, "dur": dur, "pitch": pitch, "section": sid_label, "raw": note})

        # --- lead 专属：重叠 + 强拍和弦音 -----------------------------------------
        if is_lead:
            ordered = sorted(valid_notes, key=lambda x: (x["start"], x["dur"], x["pitch"]))
            for a, b in zip(ordered, ordered[1:]):
                if a["dur"] <= 0:
                    continue
                a_end = a["start"] + a["dur"]
                if b["start"] < a_end - _EPS:
                    sec_b = b["section"] or locate(b["start"])
                    bar_txt = pos_text(sec_b, b["start"])
                    w_overlap.append(
                        _make_issue(
                            "warning",
                            "monophonic_overlap",
                            f"{bar_txt}主旋律音符重叠：{pc_name(int(round(a['pitch'])))}（{a['start']:g}–{a_end:g} 拍）还没结束，"
                            f"{pc_name(int(round(b['pitch'])))} 已在 {b['start']:g} 拍开始；请截短前一个音或删掉重叠音。",
                            sec_b,
                            tid,
                        )
                    )
            if meter is not None and bpb is not None and chord_by_bar:
                for n in valid_notes:
                    if not is_strong_beat(n["start"], meter):
                        continue
                    bar_i = bar_index(n["start"], bpb)
                    ch = chord_by_bar.get(bar_i)
                    pcs = chord_pcs_by_bar.get(bar_i)
                    if ch is None or not pcs:
                        continue
                    pc = int(round(n["pitch"])) % 12
                    if pc in pcs:
                        continue
                    sec_s = n["section"] or locate(n["start"])
                    bar_txt = pos_text(sec_s, n["start"])
                    sym = str(ch.get("symbol") or "?")
                    chord_tones = "/".join(pc_name(p) for p in sorted(pcs))
                    w_strong.append(
                        _make_issue(
                            "warning",
                            "strong_beat_non_chord",
                            f"{bar_txt}强拍音 {pc_name(pc)} 不是 {sym} 和弦的和弦音（{sym} 和弦音：{chord_tones}）；请移到最近的和弦音。",
                            sec_s,
                            tid,
                        )
                    )

    if not lead_tracks:
        err("no_lead", "缺少主旋律轨（role='lead' 的旋律轨）：请至少选择一件有主旋律能力的乐器，或重新生成工程。")

    # 录音/音符覆盖率：每段至少一条轨有音符；A/A2/B/A3 必须有 lead 音符
    for sid in present_sections:
        if not covered[sid]:
            err(
                "empty_section",
                f"「{section_name(sid)}」没有任何音符；请为该段安排至少一条轨演奏（前奏/尾奏也要有和声或节奏铺底）。",
                section=sid,
            )
        elif sid in MAIN_SECTIONS and lead_id is not None and not lead_in[sid]:
            err(
                "empty_section",
                f"「{section_name(sid)}」缺少主旋律：lead 轨在 A/A2/B/A3 必须有音符；可调用 regenerate_section 重新生成该段。",
                section=sid,
                track=lead_id,
            )

    warnings = w_bar + w_scale + w_range + w_overlap + w_strong
    return errors + warnings


__all__ = ["validate", "SECTION_ORDER", "SECTION_CN", "MAIN_SECTIONS"]
