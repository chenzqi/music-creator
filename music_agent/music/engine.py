"""作曲引擎：把「曲风 + 乐器 + 情绪 + 时长」变成一份完整的 project。

设计思路（就像一位编曲人）：

1. **定框架**：按曲风选调性/拍号/速度，按目标时长算出六段曲式各几小节。
2. **铺和声**：按曲风的和弦进行，给每一小节排好一个和弦（全部取自调内音）。
3. **写动机**：用曲风自带的节奏型 + 旋律轮廓，在 A 段前两小节写一个 2 小节动机。
4. **长成歌**：A = 动机 + 应答句；A′ = 动机变奏；B = 换和声、换节奏的新动机；
   A″ = 动机回归 + 加花；前奏/尾奏用动机片段与和声铺底。
5. **配器**：主旋律之外，按乐器能力生成伴奏（琶音/柱式/扫弦/强力和弦/阿尔贝蒂低音/
   长音铺底）、低音与打击乐；能量越高，声部越密、力度越大。
6. **初稿模式（刻意保留可修复问题，用于演示「校验 → 修复」闭环）**：
   `draft=True` 时，A 应答句 / A′ / B / A″ 的强拍音以 55% 概率落在和弦音上、其余落在
   调内非和弦音上（动机、句尾收束音与前奏/尾奏保持干净），因此校验器会报出一批
   `strong_beat_non_chord` warning，供 Agent 调 `fix_issues` 修正。`_ensure_draft_warnings`
   还会兜底保证初稿至少留下 2 个这样的 warning（极短歌曲随机没抽中时也不会「白初稿」）。
   `draft=False` 时强拍 100% 对齐和弦音，直接生成接近修完的版本。
   注意：这些 warning 是**故意保留**的教学/流程设计，不是生成器的缺陷；`fix_issues`
   之后强拍 100% 为和弦音、`validate()` 为空，且 A 段开头两小节仍与 `motif` 完全一致。

所有随机性都来自 `seed` 的确定性派生（sha256），同一 seed + 同一请求 = 同一首歌；
不同 seed 会改变旋律轮廓的小变异（`_jitter_contour`）、起音、装饰音与伴奏织体细节。
本模块只依赖标准库。对外接口见 docs/CONTRACT.md §4.2；修改动作见 revise.py。
"""
from __future__ import annotations

import copy
import hashlib
import math
import random
import re
import secrets
import time
import unicodedata
from datetime import datetime

from ..knowledge import (
    get_emotion_arc_options,
    get_instruments,
    get_key_options,
    get_mode_options,
    get_style,
    get_styles,
)
from .theory import (
    KEY_NAMES,
    MODE_IDS,
    NOTE_TO_PC,
    bar_index,
    chord_name_cn,
    chord_voicing,
    is_strong_beat,
    key_display_cn,
    meter_beats_per_bar,
    midi_to_name,
    nearest_with_pcs,
    normalize_meter,
    parse_key,
    pc_name,
    remap_progression_symbols,
    scale_notes,
    scale_pcs,
)

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

SECTION_ORDER = ["intro", "A", "A2", "B", "A3", "outro"]
SECTION_CN = {"intro": "前奏", "A": "A 段", "A2": "A′ 段", "B": "B 段", "A3": "A″ 段", "outro": "尾奏"}
MAIN_SECTIONS = ["A", "A2", "B", "A3"]

#: 强拍和弦音偏好：非初稿 100% 对齐；初稿约 55%（契约建议 50–65%）
DRAFT_CHORD_PREFERENCE = 0.55

#: 各段在「主旋律音域」里的音区偏移（半音）：A 略高、A′ 再高一点、B 压低对比、A″ 回到 A 附近（靠配器加厚）
SECTION_ANCHOR_OFFSET = {"intro": 0, "A": 2, "A2": 4, "B": -2, "A3": 3, "outro": 0}

# 角色优先级（同一件乐器可能同时有 lead / harmony 两条轨时，编制卡里显示哪个角色）
ROLE_PRIORITY = {"lead": 0, "bass": 1, "rhythm": 2, "harmony": 3}

#: 段落中文别名（契约 §2.2）；键为「小写 + 去空格 + 撇号统一」后的形式
SECTION_ALIASES = {
    "intro": "intro", "前奏": "intro", "序曲": "intro",
    "a": "A", "a段": "A", "主歌": "A", "第一段": "A",
    "a2": "A2", "a2段": "A2", "a'": "A2", "a'段": "A2",
    "b": "B", "b段": "B", "副歌": "B", "高潮": "B", "桥段": "B",
    "a3": "A3", "a3段": "A3", "a''": "A3", "a''段": "A3",
    "outro": "outro", "尾奏": "outro", "尾声": "outro",
}

#: 中文情绪词 → 英文关键词（写进 keywords / Suno 提示词 / 封面提示词）
MOOD_EN = {
    "温暖": "warm", "怀旧": "nostalgic", "辽阔": "expansive", "雨夜": "rainy night", "自由": "free",
    "乡愁": "homesick", "古朴": "ancient", "庄严": "majestic", "神秘": "mysterious", "悠远": "distant",
    "虔诚": "reverent", "荒凉": "desolate", "华丽": "ornate", "典雅": "elegant", "明快": "bright",
    "庄重": "solemn", "精致": "delicate", "戏剧性": "dramatic", "苍凉": "bleak", "古老": "ancient",
    "沙漠": "desert", "深情": "tender", "史诗": "epic", "悲壮": "tragic", "浪漫": "romantic",
    "热血": "passionate", "不羁": "wild", "有力": "powerful", "燃烧": "fiery", "叛逆": "rebellious",
    "释放": "liberating", "青春": "youthful", "治愈": "healing", "轻快": "lighthearted", "都市": "urban",
    "新潮": "modern", "包容": "inclusive", "律动": "groovy", "梦幻": "dreamy", "探索": "exploratory",
    "宁静": "calm", "欢快": "cheerful", "忧伤": "melancholic", "空灵": "ethereal", "温柔": "gentle",
    "活泼": "lively", "安静": "quiet", "激昂": "uplifting", "清新": "fresh", "慵懒": "laid-back",
    "孤独": "lonely", "希望": "hopeful", "夜晚": "night", "晨曦": "dawn", "海洋": "ocean",
    "星空": "starry", "冒险": "adventure", "甜蜜": "sweet", "硬核": "hardcore",
}

# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------


def _clamp(value, lo, hi):
    return lo if value < lo else hi if value > hi else value


def derive_seed(*parts) -> int:
    """把任意若干部分确定性地派生为一个 64 位整数种子（跨进程稳定）。"""
    text = "|".join(str(p) for p in parts)
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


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


def _new_project_id() -> str:
    """生成形如 20261218-143512-a1b2c3 的工程 id。"""
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _norm_section_token(name) -> str:
    text = str(name or "").strip()
    text = text.replace(" ", "").replace("　", "")
    text = text.replace("′", "'").replace("’", "'").replace("‘", "'").replace("´", "'")
    text = text.replace("″", "''").replace("”", "''").replace("“", "''")
    return text.lower()


def resolve_section_id(name) -> str | None:
    """把中文段名/别名解析为标准段落 id（intro/A/A2/B/A3/outro）；无法识别返回 None。

    支持契约 §2.2 的全部别名，也接受标准 id 本身（大小写不敏感）。
    """
    if name is None:
        return None
    return SECTION_ALIASES.get(_norm_section_token(name))


def _section_display(sid: str) -> str:
    return SECTION_CN.get(sid, sid)


def default_mood(style: dict) -> str:
    """曲风的默认情绪串（取前三个情绪词，用顿号连接）。"""
    words = style.get("mood_words") or []
    return "、".join(str(w) for w in words[:3])


def _split_mood(mood) -> list[str]:
    return [tok for tok in re.split(r"[、,，/;；|｜\s]+", str(mood or "")) if tok]


def mood_keywords(mood) -> list[str]:
    """中文情绪里能识别的词 → 英文关键词（去重、保序）。"""
    out: list[str] = []
    for token in _split_mood(mood):
        en = MOOD_EN.get(token)
        if en and en not in out:
            out.append(en)
        else:
            low = token.lower()
            if low and low not in out and re.fullmatch(r"[a-zA-Z][a-zA-Z \-]*", token) and len(token) <= 24:
                out.append(low)
    return out


def mood_phrase_en(mood) -> str:
    kws = mood_keywords(mood)
    return ", ".join(kws) if kws else "expressive"


def _ascii_lower(text) -> str:
    norm = unicodedata.normalize("NFKD", str(text))
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).lower()


def _instrument_keyword(inst: dict) -> str:
    return _ascii_lower(inst.get("name_en") or inst.get("id", ""))


def _scale_pcs_from_project(project: dict) -> set[int]:
    """从 project.scale_notes 推导调内音级；缺失时回退到 key。"""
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


# ---------------------------------------------------------------------------
# v1.2：调式 / 调号 / 拍号 / 情绪走向
# ---------------------------------------------------------------------------

#: 情绪走向对六段能量的增量（相对曲风默认能量曲线；结果 clamp 到 0.25–1.0）。
#: steady 与旧版默认曲线完全一致；其余走向体现各自的方向，且彼此不同。
EMOTION_ARC_DELTAS: dict[str, dict[str, float]] = {
    "steady": {"intro": 0.0, "A": 0.0, "A2": 0.0, "B": 0.0, "A3": 0.0, "outro": 0.0},
    "rise": {"intro": -0.06, "A": -0.04, "A2": -0.01, "B": 0.04, "A3": 0.07, "outro": -0.06},
    "calm_to_burst": {"intro": -0.10, "A": -0.10, "A2": -0.06, "B": 0.06, "A3": 0.10, "outro": -0.10},
    "sad_to_relief": {"intro": -0.04, "A": -0.06, "A2": -0.07, "B": 0.03, "A3": 0.09, "outro": -0.06},
    "happy_to_soft": {"intro": 0.04, "A": 0.06, "A2": 0.06, "B": 0.04, "A3": -0.04, "outro": -0.08},
    "intense_to_calm": {"intro": 0.04, "A": 0.08, "A2": 0.07, "B": 0.05, "A3": -0.07, "outro": -0.10},
}

_WHITESPACE_RE = re.compile(r"\s+")


def _is_auto(value) -> bool:
    """判断请求参数是否表示「自动 / 不指定」。"""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in ("", "auto", "自动", "随曲风", "默认")
    return False


def _tonic_from_text(text: str) -> str | None:
    """把裸主音（'D'、'd'、'Db'、'bb'、'F#'）规整成升号侧音名；无法识别返回 None。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    root = raw[0].upper() + raw[1:].lower()
    if root not in NOTE_TO_PC:
        return None
    return pc_name(NOTE_TO_PC[root])


def _resolve_mode_id(raw) -> str:
    """把请求里的 mode 规整成 options 中的调式 id；非法值抛中文 ValueError。"""
    valid = [m["id"] for m in get_mode_options()] or list(MODE_IDS)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"mode 应为 'auto' 或调式 id；可选：{'、'.join(valid)}")
    text = raw.strip()
    try:
        _, mode, _ = parse_key("C " + text)
    except ValueError:
        raise ValueError(f"未知的调式：{raw!r}；可选：{'、'.join(valid)}") from None
    mode = {"ionian": "major", "aeolian": "minor"}.get(mode, mode)
    if mode not in valid:
        raise ValueError(f"未知的调式：{raw!r}；可选：{'、'.join(valid)}")
    return mode


def _resolve_key_mode(style: dict, request: dict) -> tuple[str, str, str]:
    """解析 key / mode 两个参数，返回 (规范调性 'D dorian', 主音 'D', 调式 id)。

    - key 可为 auto、裸主音（D / Db / F#）、或完整调性（'D dorian' / 'D 多利亚调式'）；
    - mode 可为 auto 或调式 id（也接受常见别名，如 hijaz / 和声小调）；
    - 只给主音时沿用曲风默认调式；只给调式时沿用曲风默认主音；都不给则完全沿用曲风默认。
    """
    style_key = style.get("default_key", "D major")
    s_root_pc, s_mode, _ = parse_key(style_key)
    root_pc = s_root_pc
    key_mode: str | None = None
    raw_key = request.get("key")
    if not _is_auto(raw_key):
        if not isinstance(raw_key, str):
            raise ValueError("key 应为 'auto'、主音（如 'D'）或完整调性（如 'D dorian'）")
        text = raw_key.strip()
        if re.match(r"^[A-Ga-g][#b]?$", text):
            tonic = _tonic_from_text(text)
            if tonic is None:  # 理论上不会发生，兜底为友好错误
                raise ValueError(f"未知的调/调号：{raw_key!r}；可用主音：{'、'.join(KEY_NAMES)}")
            root_pc = NOTE_TO_PC[tonic]
        else:
            try:
                root_pc, key_mode, _ = parse_key(text)
            except ValueError:
                raise ValueError(
                    f"未知的调/调号：{raw_key!r}；可用主音：{'、'.join(KEY_NAMES)}，"
                    "或完整调性（如 'D dorian'、'F# harmonic_minor'）"
                ) from None
    mode: str | None = None
    raw_mode = request.get("mode")
    if not _is_auto(raw_mode):
        mode = _resolve_mode_id(raw_mode)
    if mode is None:
        mode = key_mode or s_mode
    mode = {"ionian": "major", "aeolian": "minor"}.get(mode, mode)
    tonic = pc_name(root_pc)
    return f"{tonic} {mode}", tonic, mode


def _resolve_meter(style: dict, request: dict) -> str:
    """解析 meter 参数：auto → 曲风默认拍号；否则必须在该曲风 meters 列表内。"""
    allowed = []
    for item in style.get("meters") or [style.get("default_meter", "4/4")]:
        try:
            m = normalize_meter(item)
        except Exception:  # noqa: BLE001
            continue
        if m not in allowed:
            allowed.append(m)
    default_meter = normalize_meter(style.get("default_meter", allowed[0] if allowed else "4/4"))
    raw = request.get("meter")
    if _is_auto(raw):
        return default_meter
    if not isinstance(raw, str):
        raise ValueError("meter 应为 'auto' 或拍号（如 '4/4'、'3/4'、'6/8'）")
    try:
        meter = normalize_meter(raw.strip())
    except Exception:  # noqa: BLE001
        raise ValueError(
            f"未知的拍号：{raw!r}；「{style['name']}」可用：{'、'.join(allowed)}"
        ) from None
    if meter not in allowed:
        raise ValueError(f"「{style['name']}」不支持拍号 {meter}；可用：{'、'.join(allowed)}")
    return meter


def _resolve_emotion_arc(request: dict) -> dict:
    """解析 emotion_arc 参数，返回 {"id", "name"}；auto → steady。非法值抛中文 ValueError。"""
    arcs = get_emotion_arc_options()
    if not arcs:
        arcs = [{"id": "steady", "name": "平稳推进"}]
    by_id = {a["id"]: a for a in arcs}
    raw = request.get("emotion_arc")
    if _is_auto(raw):
        return {"id": "steady", "name": by_id.get("steady", {"name": "平稳推进"})["name"]}
    if not isinstance(raw, str):
        raise ValueError(f"emotion_arc 应为 'auto' 或情绪走向 id；可选：{'、'.join(by_id)}")
    text = raw.strip()
    if text in by_id:
        return {"id": text, "name": by_id[text]["name"]}
    for arc in arcs:
        if text == arc.get("name"):
            return {"id": arc["id"], "name": arc["name"]}
    raise ValueError(
        f"未知的情绪走向：{raw!r}；可选："
        + "、".join(f"{a['id']}（{a['name']}）" for a in arcs)
    )


def apply_emotion_arc(energy_curve: dict, arc_id: str = "steady") -> dict:
    """把曲风默认六段能量曲线按情绪走向调整；结果 clamp 到 0.25–1.0。"""
    deltas = EMOTION_ARC_DELTAS.get(arc_id) or EMOTION_ARC_DELTAS["steady"]
    out: dict[str, float] = {}
    for sid in SECTION_ORDER:
        base = float((energy_curve or {}).get(sid, 0.6))
        out[sid] = round(float(_clamp(base + deltas.get(sid, 0.0), 0.25, 1.0)), 4)
    return out


def _adapt_rhythm(rhythm: list[float], old_total: float, new_total: float) -> list[float]:
    """把一个 2 小节节奏型从 old_total 拍缩放到 new_total 拍（用于换拍号，如 4/4 → 3/4）。

    起音位置按比例缩放后对齐到 0.5 拍网格并去重，最后补足到 new_total；结果全部为正时值。
    """
    old_total = float(old_total)
    new_total = float(new_total)
    if not rhythm or old_total <= 0 or abs(old_total - new_total) < 1e-9:
        return [round(float(d), 6) for d in rhythm]
    scale = new_total / old_total
    t = 0.0
    snapped: set[float] = {0.0}
    for d in rhythm:
        t += float(d)
        pos = round(t * scale * 2.0) / 2.0
        if 1e-6 < pos < new_total - 1e-6:
            snapped.add(round(pos, 4))
    onsets = sorted(snapped)
    durs: list[float] = []
    for i, on in enumerate(onsets):
        nxt = onsets[i + 1] if i + 1 < len(onsets) else new_total
        dur = round(nxt - on, 4)
        if dur > 1e-6:
            durs.append(dur)
    if not durs:
        durs = [round(new_total, 4)]
    if abs(sum(durs) - new_total) > 1e-4:
        durs[-1] = round(durs[-1] + (new_total - sum(durs)), 4)
    return durs


def _fit_contour(contour: list[int], length: int) -> list[int]:
    """把旋律轮廓重采样到指定长度（保留首尾，首音保持 0）。"""
    length = int(length)
    if length <= 0:
        return []
    if not contour:
        return [0] * length
    if len(contour) == length:
        return [int(x) for x in contour]
    if length == 1:
        return [0]
    last = len(contour) - 1
    out = [int(contour[int(round(i * last / (length - 1)))]) for i in range(length)]
    out[0] = 0
    return out


def _style_for_meter(style: dict, meter: str, bpb: float) -> dict:
    """返回适配目标拍号的曲风副本（节奏型/轮廓按拍号缩放；其它字段不变）。

    默认拍号与目标一致时直接返回原对象（零开销，保证旧 8 风格默认不变）。
    """
    default_meter = style.get("default_meter", "4/4")
    try:
        old_bpb = meter_beats_per_bar(default_meter)
    except ValueError:
        old_bpb = bpb
    if abs(old_bpb - bpb) < 1e-9:
        return style
    eff = copy.deepcopy(style)
    music = eff.get("music") or {}
    for key in ("motif_rhythm", "b_rhythm"):
        rhythm = [float(d) for d in (music.get(key) or [])]
        if not rhythm:
            continue
        adapted = _adapt_rhythm(rhythm, 2.0 * old_bpb, 2.0 * bpb)
        music[key] = adapted
        contour_key = "motif_contour" if key == "motif_rhythm" else "b_contour"
        music[contour_key] = _fit_contour([int(x) for x in (music.get(contour_key) or [])], len(adapted))
    eff["music"] = music
    return eff


# ---------------------------------------------------------------------------
# 速度/时长 → 曲式规划
# ---------------------------------------------------------------------------


#: 主段（A/A2/B/A3）可用的小节数：一律偶数；较长的歌曲优先 4 的倍数，短歌可用 2 小节
MAIN_BAR_OPTIONS = (2, 4, 8, 12, 16, 20, 24)
#: 前奏/尾奏小节数：固定 2 小节（保证六段全部为偶数小节，曲式更整齐）
EDGE_BAR_OPTIONS = (2,)


def _best_form(target: float, bpm: float, bpb: float) -> dict | None:
    """在给定 BPM 下，为「intro/A/A2/B/A3/outro」选小节数与段落配比。

    结构约定（保证乐句对称、不靠奇数小节硬凑时长）：
    - 所有段落小节数都是偶数；前奏、尾奏固定 2 小节。
    - A、A2 小节数相同（m），A3 通常等于 m、高潮回归时也可以扩展为 2m；
      三者都 ∈ {2,4,8,12,16,20,24}；B 可取同集合里的另一个值
      （常见 2+4+4+8+4+2、2+8+8+4+8+2、2+8+8+8+8+2、2+4+4+8+8+2 等组合）。
    评分 = 相对时长误差 + 偏好项（主段别太短、A3 尽量不单独拉长、贴合理想长度）。
    只接受误差 ≤ 27.5%（给 ±28% 硬约束留 0.5% 余量）的方案；找不到返回 None，由上层调 BPM。
    """
    aim = target * bpm / 60.0 / bpb
    ideal = _clamp((aim - 4.0) / 4.0, 1.0, 24.0)
    best = None
    for m in MAIN_BAR_OPTIONS:
        for a3 in (m, 2 * m) if 2 * m <= 24 and m != 2 else (m,):
            for b in MAIN_BAR_OPTIONS:
                total = 2 * m + a3 + b + 4  # 前奏 2 + 尾奏 2
                duration = total * bpb * 60.0 / bpm
                err = abs(duration - target) / target
                if err > 0.275:
                    continue
                score = err + 0.01 * abs(m - ideal) + 0.006 * abs(b - ideal)
                if m == 2:  # 短歌才用 2 小节主段
                    score += 0.06
                if b == 2:
                    score += 0.05
                if a3 != m:  # 只有需要更长的高潮段时才把 A″ 拉长
                    score += 0.02
                key = (round(score, 9), total, m, a3, b)
                if best is None or key < best[0]:
                    best = (key, {
                        "intro": 2, "m": m, "a3": a3, "b": b, "outro": 2, "bars": total,
                        "bpm": float(bpm), "duration": duration, "error": err,
                    })
    return best[1] if best else None


def _plan_form(style: dict, target: int, default_bpm: int, bpb: float, bpm_explicit: bool, explicit_bpm: int | None) -> dict:
    """确定最终 BPM 与曲式（intro=2 / A、A2、A3 小节数 m / B 小节数 b / outro=2）。

    - 先按默认（或用户指定）BPM 找「偶数主段 + 2 小节首尾」的组合；
    - 用户没指定 BPM 时，若默认速度下没有误差 ≤27.5% 的组合，则在曲风 bpm_range 内微调速度，
      仍不行再放宽到 50–180（主要用于 15 秒这种极短时长）；
    - 用户指定了 BPM 且确实放不下时，抛中文 ValueError（说明可行范围）。
    """
    bpm0 = int(explicit_bpm) if bpm_explicit else int(default_bpm)
    plan = _best_form(target, bpm0, bpb)
    if plan is None and not bpm_explicit:
        lo, hi = style.get("bpm_range") or [50, 180]
        style_candidates = [b for b in range(max(50, int(lo)), min(180, int(hi)) + 1) if b != bpm0]
        other_candidates = [b for b in range(50, 181) if b != bpm0 and b not in style_candidates]
        ordered = sorted(style_candidates, key=lambda b: (abs(b - bpm0), b)) + sorted(other_candidates, key=lambda b: (abs(b - bpm0), b))
        for bpm_try in ordered:
            candidate = _best_form(target, bpm_try, bpb)
            if candidate is not None:
                plan = candidate
                break
    if plan is None:
        min_dur = (2 * 2 + 2 + 2 + 4) * bpb * 60.0 / bpm0
        max_dur = (2 * 24 + 24 + 24 + 4) * bpb * 60.0 / bpm0
        raise ValueError(
            f"在 {bpm0} BPM 下无法把时长控制在 {target} 秒的 ±28% 内（完整六段曲式大约需要 {min_dur:.1f}–{max_dur:.1f} 秒）；"
            "请调整速度或时长后重试。"
        )
    return plan


def _section_chord_symbols(style: dict, sid: str, bars: int) -> list[str]:
    """给某一段的每一小节安排和弦记号（按曲风进行循环，A″/尾奏收在主和弦上）。"""
    music = style["music"]
    prog_a = list(music["progression"]["A"])
    prog_b = list(music["progression"]["B"])
    if sid in ("intro", "A", "A2"):
        source = prog_a
        symbols = [source[i % len(source)] for i in range(bars)]
    elif sid == "B":
        source = prog_b
        symbols = [source[i % len(source)] for i in range(bars)]
    elif sid == "A3":
        source = prog_a
        symbols = [source[i % len(source)] for i in range(bars)]
        if bars >= 4:  # 最后两小节改成「属 → 主」式的收束，但不动前两小节（动机所在处）
            symbols[-2:] = [source[3 % len(source)], source[0]]
    elif sid == "outro":
        source = prog_a
        symbols = [source[i % len(source)] for i in range(bars)]
        if bars >= 2:
            symbols[-2:] = [source[3 % len(source)], source[0]]
    else:
        raise ValueError(f"未知段落：{sid}")
    return symbols


def _virtual_chord(symbol: str, bar: int = 0, bpb: float = 4.0) -> dict:
    return {
        "bar": bar,
        "beat": bar * bpb,
        "duration_beats": bpb,
        "symbol": symbol,
        "name": chord_name_cn(symbol),
        "notes": chord_voicing(symbol),
    }


# ---------------------------------------------------------------------------
# 标题 / 关键词 / 封面 / Suno / 段落描述（派生字段刷新）
# ---------------------------------------------------------------------------


def _mood_title(style: dict, mood: str) -> str | None:
    tokens = _split_mood(mood)
    if not tokens:
        return None
    noun = style.get("music", {}).get("title_noun") or "旋律"
    return f"{tokens[0][:8]}·{noun}"


def title_pool_for(style: dict) -> list[str]:
    music = style.get("music", {})
    pool = [str(t) for t in (music.get("title_pool") or []) if str(t).strip()]
    if not pool:
        pool = [f"{style.get('name', '新歌')}之歌", f"{style.get('name', '新歌')}小调", "未命名的旋律"]
    return pool


def build_title_options(style: dict, mood: str, seed: int, custom_title: str | None = None) -> list[str]:
    """生成 4 个中文标题选项（第一个就是当前标题）：贴合曲风 + 情绪、互不重复。"""
    rng = random.Random(derive_seed(seed, "titles", style["id"]))
    pool = title_pool_for(style)
    pool_shuffled = pool[:]
    rng.shuffle(pool_shuffled)
    candidates: list[str] = []
    mood_title = _mood_title(style, mood)
    if mood_title:
        candidates.append(mood_title)
    for t in pool_shuffled:
        if t not in candidates:
            candidates.append(t)
    options: list[str] = []
    if custom_title:
        options.append(custom_title)
    for t in candidates:
        if len(options) >= 4:
            break
        if t == custom_title or t in options:
            continue
        options.append(t)
    n = 1
    while len(options) < 3:
        extra = f"{style.get('name', '新歌')}小调 {n}"
        n += 1
        if extra not in options:
            options.append(extra)
    return options[:4]


def _refresh_keywords(project: dict, style: dict) -> None:
    """keywords = 曲风关键词（过滤掉未选中的乐器词）+ 情绪英文词 + 已选乐器英文名。

    顺序上让「曲风 + 情绪」优先保留（Suno 提示词最看重这两类），乐器词随后；最多 16 个。
    """
    instruments = get_instruments()
    selected: list[str] = []
    for entry in project.get("instruments") or []:
        if isinstance(entry, dict) and entry.get("id") in instruments and entry["id"] not in selected:
            selected.append(entry["id"])
    selected_set = set(selected)
    kw_to_iid = {}
    for iid in style.get("instruments", []):
        if iid in instruments:
            kw_to_iid[_instrument_keyword(instruments[iid])] = iid
    kws: list[str] = []

    def add(kw) -> None:
        if kw and kw not in kws:
            kws.append(kw)

    for kw in style.get("keywords", []):
        iid = kw_to_iid.get(_ascii_lower(kw))
        if iid is not None and iid not in selected_set:
            continue  # 没选的乐器就不写进关键词
        add(kw)
    for mk in mood_keywords(project.get("mood", "")):
        add(mk)  # 情绪英文词优先于乐器词，保证 Suno / 封面提示词里一定有情绪
    for iid in selected:
        add(_instrument_keyword(instruments[iid]))
    project["keywords"] = kws[:16]


def _refresh_cover(project: dict, style: dict) -> None:
    title = project.get("title") or "未命名"
    mood = project.get("mood") or ""
    tagline = style.get("tagline", "")
    if mood and mood != default_mood(style):
        tagline = f"{mood}。{tagline}"
    prompt = (
        f"Square album cover art, {style.get('name_en', '')}, {style.get('cover_scene', '')}, "
        f"{mood_phrase_en(mood)} atmosphere, inspired by the title \"{title}\", "
        "cinematic lighting, rich texture, high detail, no text, no letters, no watermark"
    )
    project["cover"] = {
        "image": "cover.png",
        "prompt": prompt,
        "palette": list(style.get("palette", [])),
        "scene": style.get("cover_scene", ""),
        "tagline": tagline,
    }


def _refresh_suno(project: dict, style: dict) -> None:
    kws = list(project.get("keywords") or [])
    if kws:
        kws[0] = kws[0][:1].upper() + kws[0][1:]
    bpm = project.get("bpm")
    suffix = f", {int(bpm)} BPM, instrumental" if isinstance(bpm, (int, float)) and bpm else ", instrumental"
    project["suno"] = {
        "style_prompt": ", ".join(kws) + suffix,
        "lyrics": "[Instrumental]",
        "exclude": style.get("music", {}).get("suno_exclude", ""),
    }


def _refresh_form_descriptions(project: dict, style: dict) -> None:
    """按「每段实际有哪些轨在响」生成中文段落说明，保证描述与实际编排一致。"""
    tracks = project.get("tracks") or []
    form = project.get("form") or []
    chords_by_bar = {}
    for ch in project.get("chords") or []:
        if isinstance(ch, dict) and isinstance(ch.get("bar"), (int, float)):
            chords_by_bar[int(ch["bar"])] = ch

    def insts_in(sid: str, roles: set[str]) -> list[str]:
        out: list[str] = []
        for t in tracks:
            if not isinstance(t, dict) or t.get("role") not in roles:
                continue
            if any(isinstance(n, dict) and n.get("section") == sid for n in t.get("notes") or []):
                name = t.get("instrument") or t.get("instrument_id") or "乐器"
                if name not in out:
                    out.append(name)
        return out

    for sec in form:
        if not isinstance(sec, dict):
            continue
        sid = sec.get("id")
        try:
            start_bar = int(round(float(sec.get("start_bar", 0))))
            bars = int(round(float(sec.get("bars", 0))))
        except (TypeError, ValueError):
            continue
        lead = insts_in(sid, {"lead"})
        harm = insts_in(sid, {"harmony"})
        bass = insts_in(sid, {"bass"})
        rhy = insts_in(sid, {"rhythm"})
        lead_s = "、".join(lead)
        harm_s = "、".join(harm)
        bass_s = "、".join(bass)
        rhy_s = "、".join(rhy)

        if sid == "intro":
            parts = []
            if lead:
                parts.append(f"{lead_s}先奏出动机片段")
            if harm:
                parts.append(f"{harm_s}铺底")
            if bass:
                parts.append(f"{bass_s}低音轻轻进入")
            if rhy:
                parts.append(f"{rhy_s}轻点节奏")
            desc = "渐入：" + "，".join(parts) + "。" if parts else "渐入：安静地铺开和声，为动机做铺垫。"
        elif sid == "A":
            parts = [f"{lead_s}奏出两小节动机" if lead else "主旋律奏出两小节动机"]
            if harm:
                parts.append(f"{harm_s}伴奏")
            if bass:
                parts.append(f"{bass_s}低音进入")
            if rhy:
                parts.append(f"{rhy_s}加入")
            desc = "，".join(parts) + "。"
        elif sid == "A2":
            parts = [f"动机变奏：{lead_s or '主旋律'}抬高音区、加花回应"]
            if harm:
                parts.append(f"{harm_s}保持伴奏")
            if bass:
                parts.append(f"{bass_s}低音继续推进")
            if rhy:
                parts.append(f"{rhy_s}节奏加密")
            desc = "，".join(parts) + "。"
        elif sid == "B":
            symbols = []
            for k in range(min(4, bars)):
                ch = chords_by_bar.get(start_bar + k)
                if ch and ch.get("symbol"):
                    symbols.append(str(ch["symbol"]))
            chord_text = "–".join(symbols)
            parts = [f"对比段：和声转为 {chord_text}" if chord_text else "对比段：和声换新"]
            if lead:
                parts.append(f"{lead_s}换用新动机，音区与节奏形成对比")
            else:
                parts.append("主旋律换用新动机")
            if harm:
                parts.append(f"{harm_s}把和声铺满")
            if rhy:
                parts.append(f"{rhy_s}推到最饱满")
            desc = "；".join(parts) + "。"
        elif sid == "A3":
            parts = [f"回归段：{lead_s or '主旋律'}再现动机，全编制加厚"]
            if harm:
                parts.append(f"{harm_s}叠加声部")
            if bass:
                parts.append(f"{bass_s}低音收束")
            if rhy:
                parts.append(f"{rhy_s}最饱满")
            desc = "，".join(parts) + "。"
        elif sid == "outro":
            last = chords_by_bar.get(start_bar + max(bars - 1, 0))
            sym = str(last.get("symbol")) if last and last.get("symbol") else "主"
            parts = []
            if lead:
                parts.append(f"{lead_s}以动机片段收束在 {sym} 和弦")
            if harm:
                parts.append(f"{harm_s}渐弱")
            if bass:
                parts.append(f"{bass_s}低音收住")
            if rhy:
                parts.append(f"{rhy_s}轻轻收尾")
            desc = "尾奏：" + "，".join(parts) + "。" if parts else f"尾奏：在 {sym} 和弦上淡出。"
        else:
            desc = ""
        if desc:
            sec["description"] = desc


def refresh_derived(project: dict) -> None:
    """同步所有派生字段：total_beats、duration_seconds、keywords、suno、cover、form 描述。

    任何修改音符/速度/标题/情绪/乐器/段落后都应调用它（compose 与 revise 已自动调用）。
    """
    form = project.get("form") or []
    total = 0.0
    for sec in form:
        if isinstance(sec, dict):
            try:
                total += float(sec.get("duration_beats", 0.0))
            except (TypeError, ValueError):
                pass
    total = round(total, 6)
    project["total_beats"] = total
    bpm = project.get("bpm")
    if isinstance(bpm, (int, float)) and not isinstance(bpm, bool) and bpm:
        project["duration_seconds"] = round(total * 60.0 / float(bpm), 2)
    # v1.2 调性字段回填（旧工程没有 tonic/mode/key_display 时补上，不覆盖已有值）
    if project.get("key"):
        try:
            root_pc, key_mode, _ = parse_key(project["key"])
            key_mode = {"ionian": "major", "aeolian": "minor"}.get(key_mode, key_mode)
            project.setdefault("tonic", pc_name(root_pc))
            project.setdefault("mode", key_mode)
            project.setdefault("key_display", key_display_cn(project["key"]))
        except ValueError:
            pass
    style = get_style((project.get("style") or {}).get("id"))
    if style is None:
        return
    _refresh_keywords(project, style)
    _refresh_cover(project, style)
    _refresh_suno(project, style)
    _refresh_form_descriptions(project, style)


# ---------------------------------------------------------------------------
# 轨道编制（哪些乐器 → 哪些轨）
# ---------------------------------------------------------------------------


def _default_arrangement(style: dict) -> dict:
    raw = (style.get("music") or {}).get("arrangement") or {}
    defaults = {
        "lead_intro": False, "lead_outro": True,
        "bass_intro": False, "bass_outro": True,
        "perc_intro": False, "perc_outro": False,
    }
    return {key: bool(raw.get(key, default)) for key, default in defaults.items()}


def _track_gain(role: str, comp: str) -> float:
    if role == "lead":
        return 0.92
    if role == "bass":
        return 0.78
    if role == "rhythm":
        return 0.74 if comp == "timpani" else 0.70
    return {"arp": 0.62, "alberti": 0.62, "counter": 0.66, "comp": 0.62, "strum": 0.64, "power": 0.66, "pad": 0.58}.get(comp, 0.62)


def _track_display_name(role: str, comp: str, inst: dict) -> str:
    name = inst.get("name", inst.get("id", "乐器"))
    if role == "lead":
        return f"主旋律 · {name}"
    if role == "bass":
        return f"低音 · {name}"
    if role == "rhythm":
        return f"节奏 · {name}"
    if comp == "counter":
        return f"对位 · {name}"
    return f"伴奏 · {name}"


def make_track_spec(role: str, instrument_id: str) -> dict:
    """由「角色 + 乐器」构造轨道规格（供 compose / add_instrument 使用）。"""
    instruments = get_instruments()
    inst = instruments.get(instrument_id)
    if inst is None:
        raise ValueError(f"未知乐器：{instrument_id!r}")
    comp = inst.get("comp", "counter")
    if role == "bass":
        comp = "bass"
    elif role == "rhythm":
        comp = "timpani" if inst.get("family") == "tuned_percussion" else "perc"
    elif role == "lead":
        comp = "lead"
    return {
        "id": f"{role}_{instrument_id}",
        "name": _track_display_name(role, comp, inst),
        "role": role,
        "instrument_id": instrument_id,
        "instrument": inst["name"],
        "name_en": inst.get("name_en", instrument_id),
        "kind": "percussion" if inst.get("family") == "percussion" else "melodic",
        "program": int(inst.get("gm_program", 0)),
        "gain": _track_gain(role, comp),
        "pan": float(inst.get("pan", 0.0)),
        "comp": comp,
    }


def plan_track_specs(style: dict, instrument_ids: list[str], lead_id: str) -> list[dict]:
    """给「已选乐器 + 主旋律乐器」排轨道：

    - 主旋律乐器：1 条 lead 轨（最先）。
    - 其余乐器：能当低音且还没有低音 → bass；能打节奏 → rhythm；
      其余一律 harmony（lead 能力的乐器此时作和声/对位；只擅长 lead 的笛类则作对位旋律）。
    - 若一条和声轨都没有、而主旋律乐器本身能弹和声（竖琴/钢琴/吉他/弦乐等）→ 给它加一条自伴奏轨。
    """
    instruments = get_instruments()
    lead_inst = instruments.get(lead_id)
    if lead_inst is None:
        raise ValueError(f"未知乐器：{lead_id!r}")
    specs: list[dict] = [make_track_spec("lead", lead_id)]
    has_bass = False
    for iid in instrument_ids:
        if iid == lead_id:
            continue
        inst = instruments.get(iid)
        if inst is None:
            raise ValueError(f"未知乐器：{iid!r}")
        roles = inst.get("roles") or []
        if "bass" in roles and not has_bass:
            specs.append(make_track_spec("bass", iid))
            has_bass = True
        elif "rhythm" in roles:
            specs.append(make_track_spec("rhythm", iid))
        elif "harmony" in roles or "lead" in roles:
            specs.append(make_track_spec("harmony", iid))
        else:
            specs.append(make_track_spec("harmony", iid))
    if not any(s["role"] == "harmony" for s in specs) and "harmony" in (lead_inst.get("roles") or []):
        specs.append(make_track_spec("harmony", lead_id))
    return specs


def role_activity(style: dict, role: str, comp: str) -> set[str]:
    """某个角色的轨在哪些段落演奏（由曲风 arrangement 决定）。"""
    arr = _default_arrangement(style)
    if role == "lead":
        act = set(MAIN_SECTIONS)
        if arr["lead_intro"]:
            act.add("intro")
        if arr["lead_outro"]:
            act.add("outro")
        return act
    if role == "harmony":
        return set(SECTION_ORDER)
    if role == "bass":
        act = set(MAIN_SECTIONS)
        if arr["bass_intro"]:
            act.add("intro")
        if arr["bass_outro"]:
            act.add("outro")
        return act
    # rhythm
    act = {"B", "A3"} if comp == "timpani" else set(MAIN_SECTIONS)
    if arr["perc_intro"]:
        act.add("intro")
    if arr["perc_outro"]:
        act.add("outro")
    return act


def _activity_for_specs(style: dict, specs: list[dict]) -> dict[str, set[str]]:
    """compose 时各轨的演奏段落；如果没有任何和声轨，保证前奏/尾奏也有 lead 顶上。"""
    activity = {spec["id"]: role_activity(style, spec["role"], spec["comp"]) for spec in specs}
    has_harmony = any(spec["role"] == "harmony" for spec in specs)
    if not has_harmony and specs:
        lead_spec = specs[0]
        for sid in ("intro", "outro"):
            covered = any(sid in activity[s["id"]] for s in specs[1:])
            if not covered:
                activity[lead_spec["id"]].add(sid)
    return activity


def reassign_channels(tracks: list[dict]) -> None:
    """旋律轨（含定音鼓）按顺序用 0–8 通道；打击乐轨统一 channel=9。"""
    melodic = 0
    for track in tracks:
        if not isinstance(track, dict):
            continue
        if track.get("kind") == "percussion":
            track["channel"] = 9
        else:
            track["channel"] = melodic
            melodic += 1


def project_instruments(selected_ids: list[str], tracks: list[dict]) -> list[dict]:
    """根据乐器顺序与轨道角色，生成 project.instruments 展示列表。"""
    instruments = get_instruments()
    role_by_iid: dict[str, str] = {}
    for t in tracks:
        iid = t.get("instrument_id")
        role = t.get("role")
        if iid not in role_by_iid or ROLE_PRIORITY.get(role, 9) < ROLE_PRIORITY.get(role_by_iid[iid], 9):
            role_by_iid[iid] = role
    entries: list[dict] = []
    seen: set[str] = set()
    for iid in selected_ids:
        inst = instruments.get(iid)
        if inst is None or iid in seen:
            continue
        seen.add(iid)
        entries.append({
            "id": iid,
            "name": inst["name"],
            "name_en": inst["name_en"],
            "role": role_by_iid.get(iid, "harmony"),
            "icon": inst.get("icon", "🎵"),
        })
    return entries


def rebuild_project_instruments(project: dict, preferred_order: list[str] | None = None) -> None:
    """根据当前轨道重建 project.instruments（保留 preferred_order 里的先后顺序）。"""
    tracks = project.get("tracks") or []
    present: list[str] = []
    for t in tracks:
        iid = t.get("instrument_id") if isinstance(t, dict) else None
        if iid and iid not in present:
            present.append(iid)
    order: list[str] = []
    for iid in preferred_order or []:
        if iid in present and iid not in order:
            order.append(iid)
    for iid in present:
        if iid not in order:
            order.append(iid)
    project["instruments"] = project_instruments(order, tracks)


# ---------------------------------------------------------------------------
# 旋律生成：音域、音阶行走、强拍对齐
# ---------------------------------------------------------------------------


def _lead_range(inst: dict) -> tuple[int, int]:
    """主旋律的「舒服音区」：在乐器真实音域内取约 64–86 的中高音区。"""
    lo, hi = [int(v) for v in inst.get("range", [48, 84])]
    low = max(lo, min(64, hi - 14))
    high = min(hi, max(low + 12, 86))
    return low, high


def _section_anchor(lead_inst: dict, sid: str) -> int:
    lo, hi = _lead_range(lead_inst)
    base = _clamp(73, lo, hi - 6)
    return int(_clamp(base + SECTION_ANCHOR_OFFSET.get(sid, 0), lo, hi))


def _fold_into_range(pitch: int, lo: int, hi: int) -> int:
    p = int(pitch)
    while p < lo:
        p += 12
    while p > hi:
        p -= 12
    if p < lo:
        p = int(lo)
    elif p > hi:
        p = int(hi)
    return p


def _all_scale_pitches(scale_set: set[int]) -> list[int]:
    return [m for m in range(0, 128) if m % 12 in scale_set]


def _walk_scale(pitch: int, delta: int, scale_set: set[int], lo: int, hi: int) -> int:
    """沿音阶走 delta 个音级（正=上行、负=下行），越界时反向折回，再折进音域。"""
    all_pitches = _all_scale_pitches(scale_set)
    if not all_pitches:
        return int(_clamp(pitch, lo, hi))
    target_pitch = int(round(pitch))
    if target_pitch in all_pitches:
        idx = all_pitches.index(target_pitch)
    else:
        idx = min(range(len(all_pitches)), key=lambda i: (abs(all_pitches[i] - target_pitch), all_pitches[i]))
    steps = int(delta)
    if steps == 0:
        result = all_pitches[idx]
    else:
        target_idx = idx + steps
        if target_idx < 0 or target_idx >= len(all_pitches):
            steps = -steps
            target_idx = idx + steps
        target_idx = max(0, min(len(all_pitches) - 1, target_idx))
        result = all_pitches[target_idx]
    while result < lo:
        result += 12
    while result > hi:
        result -= 12
    if result < lo or result > hi:
        candidates = [m for m in range(int(lo), int(hi) + 1) if m % 12 in scale_set]
        if candidates:
            result = min(candidates, key=lambda m: (abs(m - result), m))
        else:
            result = int(_clamp(result, lo, hi))
    return int(result)


def _diatonic_shift(pitch: int, steps: int, scale_set: set[int]) -> int:
    """把音高沿音阶移 steps 个音级（不限音域），用于对位声部的三度/六度平行。"""
    all_pitches = _all_scale_pitches(scale_set)
    if not all_pitches:
        return int(round(pitch))
    target = int(round(pitch))
    if target in all_pitches:
        idx = all_pitches.index(target)
    else:
        idx = min(range(len(all_pitches)), key=lambda i: (abs(all_pitches[i] - target), all_pitches[i]))
    idx = max(0, min(len(all_pitches) - 1, idx + int(steps)))
    return all_pitches[idx]


def _reduce_leap(pitch: int, prev: int, lo: int, hi: int) -> int:
    """旋律跳进超过纯八度时，把后一个音折回八度，避免失控的大跳。"""
    p = int(pitch)
    while p - prev > 12 and p - 12 >= lo:
        p -= 12
    while prev - p > 12 and p + 12 <= hi:
        p += 12
    return p


def _final_pitch(desired: int, chord: dict | None, lo: int, hi: int, prefer_root: bool = True) -> int | None:
    """乐句收束音：落在当前和弦的稳定音（优先根音；太远时取最近和弦音）。"""
    if not chord:
        return None
    notes = sorted(int(round(n)) for n in chord.get("notes", []))
    if not notes:
        return None
    pcs = {n % 12 for n in notes}
    candidates = [m for m in range(int(lo), int(hi) + 1) if m % 12 in pcs]
    if not candidates:
        return None
    if prefer_root:
        root_pc = notes[0] % 12
        roots = [m for m in candidates if m % 12 == root_pc]
        if roots:
            nearest_root = min(roots, key=lambda m: (abs(m - desired), m))
            if abs(nearest_root - desired) <= 7:
                return nearest_root
    return min(candidates, key=lambda m: (abs(m - desired), m))


def _chord_at(ctx: dict, beat: float) -> dict | None:
    return ctx["chords_by_bar"].get(bar_index(beat, ctx["bpb"]))


def _effective_contour(contour, complexity: str) -> list[int]:
    values = [int(round(float(x))) for x in contour]
    if complexity == "simple":
        values = [int(round(v * 0.65)) for v in values]
    if values:
        values[0] = 0
    return values


def _variant_contour(base: list[int], kind: str) -> list[int]:
    """旋律轮廓变体：原形 / 反向应答 / 收窄 / 倒影。"""
    if kind in ("base", "motif", "variation"):
        return list(base)
    if kind == "answer":
        return [-x for x in base]
    if kind == "calm":
        return [int(round(x * 0.6)) for x in base]
    if kind == "reverse":
        return list(reversed(base))
    return list(base)


def _jitter_contour(contour: list[int], rng: random.Random, probability: float = 0.4, max_abs_delta: int = 3) -> list[int]:
    """给旋律轮廓做一点「种子相关的即兴」：把若干相邻音之间的音级步长 ±1。

    这是「同一曲风不同 seed / 重新生成一段」时旋律确有变化的关键（否则只有起音和
    装饰音会变，很容易撞回同一句）。至少会改动一个步长（在可改的步长里），
    且保持最后一步的收束方向、单步不超过 max_abs_delta，避免旋律失控。
    """
    n = len(contour)
    if n < 3:
        return list(contour)
    deltas = [int(contour[i]) - int(contour[i - 1]) for i in range(1, n)]
    eligible = [i for i, d in enumerate(deltas) if i < n - 2 and abs(d) <= 2]
    if not eligible:
        eligible = [i for i, d in enumerate(deltas) if abs(d) <= 2]
    if not eligible:
        return list(contour)
    applied = False
    for i in eligible:
        if rng.random() < probability:
            step = 1 if rng.random() < 0.5 else -1
            candidate = deltas[i] + step
            if abs(candidate) <= max_abs_delta:
                deltas[i] = candidate
                applied = True
    if not applied:
        i = eligible[rng.randrange(len(eligible))]
        step = 1 if rng.random() < 0.5 else -1
        candidate = deltas[i] + step
        if abs(candidate) <= max_abs_delta:
            deltas[i] = candidate
    out = [int(contour[0])]
    for d in deltas:
        out.append(out[-1] + d)
    return out


def _split_rhythm(rhythm, bpb: float) -> list[list[float]]:
    """把 2 小节节奏型拆成按小节分组的若干段（每段合计 bpb 拍）。"""
    bars: list[list[float]] = []
    current: list[float] = []
    acc = 0.0
    for d in rhythm:
        current.append(float(d))
        acc += float(d)
        if acc >= bpb - 1e-6:
            bars.append(current)
            current = []
            acc = 0.0
    if current:
        bars.append(current)
    return bars


def _make_phrase(ctx: dict, start_beat: float, phrase_bars: int, rhythm: list[float], contour: list[int],
                 anchor: int, lead_inst: dict, rng: random.Random, p_chord: float, ornaments: bool,
                 final_root: bool, prev_pitch: int | None = None,
                 chords_override: list[dict] | None = None) -> list[dict]:
    """生成一个乐句（1–2 小节）的旋律。

    - 音高沿 contour（音阶级数累计）行走，强拍默认吸附到当前和弦的和弦音；
    - `p_chord < 1` 的初稿模式下，强拍以该概率选和弦音、否则选最近的非和弦调内音（制造可修复 warning）；
    - 句尾落在和弦稳定音上；`ornaments` 为真时把长音拆成「主音 + 邻音」的加花。
    返回带 start/dur/pitch/name/strong/final/ornament 的音符列表。
    """
    lo, hi = _lead_range(lead_inst)
    bpb = ctx["bpb"]
    meter = ctx["meter"]
    scale_set: set[int] = ctx["scale_pcs"]
    rhythm = [float(d) for d in rhythm]
    if not rhythm:
        return []
    start_beat = float(start_beat)

    def chord_for(beat: float) -> dict | None:
        local_bar = int(math.floor((beat - start_beat + 1e-6) / bpb))
        if chords_override is not None:
            if 0 <= local_bar < len(chords_override):
                return chords_override[local_bar]
            return None
        return ctx["chords_by_bar"].get(bar_index(beat, bpb))

    # --- 起始音：第 1 小节和弦音里，挑一个靠近 anchor / 上一句收尾音的 ---
    first_chord = chord_for(start_beat)
    first_pcs = {int(round(n)) % 12 for n in (first_chord or {}).get("notes", [])}
    candidates0 = [m for m in range(lo, hi + 1) if m % 12 in first_pcs]
    if not candidates0:
        candidates0 = [m for m in range(lo, hi + 1) if m % 12 in scale_set]
    if not candidates0:
        candidates0 = [int(_clamp(anchor, lo, hi))]
    target = float(anchor)
    if prev_pitch is not None:
        # 让新乐句的起点靠近上一句的尾音（限幅在 anchor ±5 半音内），避免句间大跳
        target = float(min(max(float(prev_pitch), anchor - 5.0), anchor + 5.0))
    candidates0.sort(key=lambda m: (abs(m - target), m))
    start_pitch = candidates0[1] if (len(candidates0) >= 2 and rng.random() < 0.3) else candidates0[0]

    # --- 逐音生成 ---
    starts: list[float] = []
    t = start_beat
    for d in rhythm:
        starts.append(t)
        t += d
    total = len(rhythm)
    phrase_notes: list[dict] = []
    prev = int(start_pitch)
    for i, (t, d) in enumerate(zip(starts, rhythm)):
        chord = chord_for(t)
        cpcs = {int(round(n)) % 12 for n in (chord or {}).get("notes", [])}
        strong = is_strong_beat(t, meter)
        is_last = i == total - 1
        if i == 0:
            desired = int(start_pitch)
        else:
            delta = contour[i] - contour[i - 1]
            desired = _walk_scale(prev, delta, scale_set, lo, hi)
        pitch = desired
        if is_last:
            cadence = _final_pitch(desired, chord, lo, hi, prefer_root=final_root)
            if cadence is not None:
                pitch = cadence
        elif strong and cpcs:
            if rng.random() < p_chord:
                snapped = nearest_with_pcs(desired, cpcs, lo, hi)
                if snapped is not None:
                    pitch = snapped
            else:
                # 初稿的「可修复错误」：强拍选一个调内、但不是和弦音的音（离期望音最近）
                non_chord = [m for m in range(lo, hi + 1) if m % 12 in scale_set and m % 12 not in cpcs]
                if non_chord:
                    pitch = min(non_chord, key=lambda m: (abs(m - desired), m))
                else:
                    snapped = nearest_with_pcs(desired, cpcs, lo, hi)
                    if snapped is not None:
                        pitch = snapped
        if abs(pitch - prev) > 12:
            pitch = _reduce_leap(pitch, prev, lo, hi)
        pitch = int(_clamp(pitch, lo, hi))
        phrase_notes.append({
            "start": round(float(t), 6), "dur": round(float(d), 6), "pitch": pitch,
            "name": midi_to_name(pitch), "strong": strong, "final": is_last, "ornament": False,
        })
        prev = pitch

    # --- 加花：把长音拆成「主音 + 邻音」，让高能量段落更灵动（落在强拍上的邻音会跳过） ---
    if ornaments:
        decorated: list[dict] = []
        for i, n in enumerate(phrase_notes):
            if i == len(phrase_notes) - 1 or n["dur"] < 1.0:
                decorated.append(n)
                continue
            second_start = n["start"] + n["dur"] - 0.5
            if is_strong_beat(second_start, meter):
                decorated.append(n)
                continue
            nxt_pitch = phrase_notes[i + 1]["pitch"]
            direction = 1 if nxt_pitch >= n["pitch"] else -1
            neighbor = _walk_scale(n["pitch"], direction, scale_set, lo, hi)
            if neighbor == n["pitch"]:
                decorated.append(n)
                continue
            first = dict(n)
            first["dur"] = round(n["dur"] - 0.5, 6)
            decorated.append(first)
            decorated.append({
                "start": round(second_start, 6), "dur": 0.5, "pitch": neighbor,
                "name": midi_to_name(neighbor), "strong": False, "final": False, "ornament": True,
            })
        phrase_notes = decorated
    return phrase_notes


def _motif_note_list(motif_notes: list[dict], start_beat: float, meter: str) -> list[dict]:
    """把 project.motif.notes（pitch/name/beats）铺成带 start/strong 标记的音符列表。"""
    out: list[dict] = []
    t = float(start_beat)
    for mn in motif_notes or []:
        try:
            dur = float(mn.get("beats", 0.5))
            pitch = int(mn.get("pitch"))
        except (TypeError, ValueError):
            continue
        if dur <= 0:
            continue
        out.append({
            "start": round(t, 6), "dur": round(dur, 6), "pitch": pitch,
            "name": mn.get("name") or midi_to_name(pitch), "strong": is_strong_beat(t, meter),
            "final": False, "ornament": False,
        })
        t += dur
    return out


def _make_motif_dict(phrase_notes: list[dict], style: dict, seed: int) -> dict:
    """把动机乐句整理成 project.motif 结构（name/description/notes[{pitch,name,beats}]）。"""
    music = style.get("music", {})
    names = [str(n) for n in (music.get("motif_names") or []) if str(n).strip()] or ["记忆点"]
    rng = random.Random(derive_seed(seed, "motif-name", style["id"]))
    name = names[rng.randrange(len(names))]
    notes = [{"pitch": int(n["pitch"]), "name": n["name"], "beats": round(float(n["dur"]), 4)} for n in phrase_notes]
    preview = "、".join(n["name"] for n in notes[:6]) + ("…" if len(notes) > 6 else "")
    rhythm_text = "-".join(f"{float(n['dur']):g}" for n in phrase_notes)
    total = round(sum(float(n["dur"]) for n in phrase_notes), 4)
    description = (
        f"两小节动机「{name}」：{preview}，节奏为 {rhythm_text}（共 {len(notes)} 个音、{total:g} 拍）。"
        "A 段以它开头，A′ 段变奏，B 段另起新动机，A″ 段回归加厚。"
    )
    return {"name": name, "description": description, "notes": notes}


def make_motif(style: dict, lead_inst: dict, base_seed: int, complexity: str, meter: str, bpb: float,
               scale_set: set[int], contour_kind: str = "base",
               chords: list[dict] | None = None) -> dict:
    """生成 2 小节动机（强拍全部对齐和弦音、调内、在主旋律乐器音域内）。

    `contour_kind` 可取 base / calm / answer / reverse：regenerate_all 用它换一个轮廓
    变体（避免「重生成整首」时动机几乎原样）；A 段 2 小节段重新生成时也用它。
    `chords` 可传入 A 段前两小节的实际和弦（换调/换调式/换拍号后的 project 和弦）；
    不传时退回曲风默认进行的前两个和弦。`style` 应是已按目标拍号适配过的曲风
    （由 `_style_for_meter` 生成），保证动机节奏与拍号一致。
    """
    music = style["music"]
    prog_a = list(music["progression"]["A"])
    rhythm = [float(d) for d in music["motif_rhythm"]]
    contour = _effective_contour(music["motif_contour"], complexity)
    contour = _variant_contour(contour, contour_kind)
    rng = random.Random(derive_seed(base_seed, "motif", complexity, lead_inst["id"]))
    contour = _jitter_contour(contour, rng)  # 让不同 seed 的动机确有不同（轮廓小变异）
    if chords and len(chords) >= 2:
        chords = [dict(chords[0]), dict(chords[1])]
    else:
        chords = [_virtual_chord(prog_a[0], 0, bpb), _virtual_chord(prog_a[1 % len(prog_a)], 1, bpb)]
    mini_ctx = {"meter": meter, "bpb": bpb, "scale_pcs": scale_set, "chords_by_bar": {0: chords[0], 1: chords[1]}}
    phrase = _make_phrase(
        mini_ctx, 0.0, 2, rhythm, contour, _section_anchor(lead_inst, "A"), lead_inst, rng,
        1.0, False, True, None, chords_override=chords,
    )
    return _make_motif_dict(phrase, style, base_seed)


# ---------------------------------------------------------------------------
# 主旋律：A / A′ / B / A″
# ---------------------------------------------------------------------------


def _lead_main_notes(ctx: dict, sid: str, section: dict, lead_inst: dict, energy: float, draft_p: float) -> list[dict]:
    """生成 A / A2 / B / A3 段的主旋律（带 strong/final/ornament 标记，稍后统一转成 project 音符）。"""
    style = ctx["style"]
    music = style["music"]
    bpb = ctx["bpb"]
    meter = ctx["meter"]
    complexity = ctx["complexity"]
    base_seed = ctx["base_seed"]
    sec_seed = ctx["section_seeds"].get(sid, 0)
    m = int(section["bars"])
    start = float(section["start_beat"])
    is_b = sid == "B"

    base_rhythm = [float(d) for d in (music["b_rhythm"] if is_b else music["motif_rhythm"])]
    base_contour = _effective_contour(music["b_contour"] if is_b else music["motif_contour"], complexity)
    rhythm_bars = _split_rhythm(base_rhythm, bpb)
    bar0_rhythm = rhythm_bars[0] if rhythm_bars else base_rhythm
    bar0_contour = base_contour[: len(bar0_rhythm)]

    anchor = _section_anchor(lead_inst, sid)
    ornaments_on = complexity == "standard" and energy >= 0.72
    rng = random.Random(derive_seed(base_seed, sec_seed, "lead", sid, complexity, lead_inst["id"]))
    # 重新生成 A″ 这类 2 小节回归段时，让它在轮廓上做一次「变奏」而不是原样复制动机（否则重新生成看不到变化）
    force_variation = sid in set(ctx.get("lead_variation_sections") or ())
    # 重新生成某段时，应答句的变体循环整体错开两格（answer→reverse→calm 轮换），让旋律轮廓确实换新
    response_shift = 2 if sid in set(ctx.get("lead_response_shift") or ()) else 0

    # 极短歌曲（主段只有 1 小节）：用一个 1 小节乐句，仍保持 A/A′/B/A″ 的性格差别
    if m == 1:
        if is_b:
            contour = list(bar0_contour)
        elif sid == "A2":
            contour = [-x for x in bar0_contour]
        else:
            contour = list(bar0_contour)
        return _make_phrase(ctx, start, 1, list(bar0_rhythm), contour, anchor, lead_inst, rng,
                            draft_p, ornaments_on, True, None)

    # 乐句规划：(起始小节偏移, 小节数, 变体)
    phrases: list[tuple[int, int, str]] = []
    if is_b:
        # 重新生成 B 段时，第一句也换成应答轮廓（answer），保证 4 小节 B 段也有明显新旋律
        phrases.append((0, 2, "answer" if response_shift else "base"))
        cycle = ["answer", "calm", "reverse"]
    elif sid == "A":
        phrases.append((0, 2, "motif"))
        cycle = ["answer", "calm", "reverse"]
    elif sid == "A2":
        # 重新生成 A′ 段时，第一句从「动机变奏（同轮廓）」换成倒影轮廓，变化更明显
        phrases.append((0, 2, "reverse" if response_shift else "variation"))
        cycle = ["reverse", "answer", "calm"]
    else:  # A3：动机回归（与 A 用同一套应答句，保证回归时“似曾相识”）
        phrases.append((0, 2, "motif"))
        cycle = ["answer", "calm", "reverse"]
    offset = 2
    remaining = m - 2
    ci = 0
    while remaining >= 2:
        phrases.append((offset, 2, cycle[(ci + response_shift) % len(cycle)]))
        offset += 2
        remaining -= 2
        ci += 1
    if remaining == 1:
        phrases.append((offset, 1, "tag"))

    notes: list[dict] = []
    prev_pitch: int | None = None
    motif_notes = (ctx.get("motif") or {}).get("notes") or []
    for (off, bars, variant) in phrases:
        p_start = start + off * bpb
        if variant == "motif" and motif_notes and not force_variation:
            # A / A3 的开头两小节直接使用已保存的动机（保证动机可识别、且修完仍与动机一致）
            copied = _motif_note_list(motif_notes, p_start, meter)
            notes.extend(copied)
            prev_pitch = copied[-1]["pitch"] if copied else None
            continue
        if variant == "motif":
            # 仅用于「重新生成 2 小节的 A″ 段」：对动机轮廓做倒影变奏
            variant = "reverse"
        # 重新生成时让应答句的音区也上下浮动 1–2 个半音，旋律换新更明显
        phrase_anchor = anchor + (rng.choice((-2, -1, 1, 2)) if response_shift else 0)
        if variant == "tag":
            rhythm = list(bar0_rhythm)
            if is_b:
                contour = list(bar0_contour)
            elif sid == "A2":
                contour = [-x for x in bar0_contour]
            else:
                contour = list(bar0_contour)
            contour = _jitter_contour(contour, rng)
            phrase = _make_phrase(ctx, p_start, 1, rhythm, contour, phrase_anchor, lead_inst, rng,
                                  draft_p, False, True, prev_pitch)
        else:
            contour = _variant_contour(base_contour, variant)
            contour = _jitter_contour(contour, rng)  # 种子相关的即兴，避免不同 seed 生成同一句
            phrase = _make_phrase(ctx, p_start, 2, list(base_rhythm), contour, phrase_anchor, lead_inst, rng,
                                  draft_p, ornaments_on, True, prev_pitch)
        if phrase:
            notes.extend(phrase)
            prev_pitch = phrase[-1]["pitch"]
    if notes:
        notes[-1]["final"] = True
    return notes


def _lead_intro_notes(ctx: dict, section: dict, lead_inst: dict, energy: float) -> list[dict]:
    """前奏主旋律：动机片段（前两小节）+ 长音铺陈（如有更多小节）。总是干净（强拍对齐和弦音）。"""
    style = ctx["style"]
    music = style["music"]
    bpb = ctx["bpb"]
    meter = ctx["meter"]
    complexity = ctx["complexity"]
    m = int(section["bars"])
    start = float(section["start_beat"])
    anchor = _section_anchor(lead_inst, "intro")
    lo, hi = _lead_range(lead_inst)
    motif_rhythm = [float(d) for d in music["motif_rhythm"]]
    motif_contour = _effective_contour(music["motif_contour"], complexity)
    rhythm_bars = _split_rhythm(motif_rhythm, bpb)
    bar0_rhythm = rhythm_bars[0] if rhythm_bars else motif_rhythm
    bar0_contour = motif_contour[: len(bar0_rhythm)]
    rng = random.Random(derive_seed(ctx["base_seed"], ctx["section_seeds"].get("intro", 0), "lead", "intro", complexity, lead_inst["id"]))
    motif_notes = (ctx.get("motif") or {}).get("notes") or []

    if m == 1:
        contour = _jitter_contour(list(bar0_contour), rng)
        return _make_phrase(ctx, start, 1, list(bar0_rhythm), contour, anchor, lead_inst, rng,
                            1.0, False, True, None)

    notes: list[dict] = []
    if ctx.get("regenerate_intro") and m >= 2:
        # 「重新生成前奏」：不再照抄动机，而是用动机的变体（收窄/倒影）+ 即兴重写前奏旋律
        variant = "calm" if rng.randrange(2) == 0 else "answer"
        contour = _jitter_contour(_variant_contour(motif_contour, variant), rng)
        notes.extend(_make_phrase(ctx, start, 2, list(motif_rhythm), contour, anchor, lead_inst, rng,
                                  1.0, False, True, None))
    elif motif_notes:
        notes.extend(_motif_note_list(motif_notes, start, meter))
    else:
        contour = _jitter_contour(list(motif_contour), rng)
        notes.extend(_make_phrase(ctx, start, 2, list(motif_rhythm), contour, anchor, lead_inst, rng,
                                  1.0, False, True, None))
    prev = notes[-1]["pitch"] if notes else anchor
    for k in range(2, m):
        beat = start + k * bpb
        chord = ctx["chords_by_bar"].get(bar_index(beat, bpb))
        pitch = _final_pitch(prev, chord, lo, hi, prefer_root=True)
        if pitch is None:
            pitch = int(_clamp(prev, lo, hi))
        notes.append({
            "start": round(beat, 6), "dur": round(bpb, 6), "pitch": int(pitch), "name": midi_to_name(pitch),
            "strong": is_strong_beat(beat, meter), "final": False, "ornament": False,
        })
        prev = pitch
    if notes:
        notes[-1]["final"] = True
    return notes


def _lead_outro_notes(ctx: dict, section: dict, lead_inst: dict, energy: float) -> list[dict]:
    """尾奏主旋律：2 小节收束乐句（或 1 小节小尾句）+ 长音收在主和弦上。总是干净。"""
    style = ctx["style"]
    music = style["music"]
    bpb = ctx["bpb"]
    meter = ctx["meter"]
    complexity = ctx["complexity"]
    m = int(section["bars"])
    start = float(section["start_beat"])
    anchor = _section_anchor(lead_inst, "outro")
    lo, hi = _lead_range(lead_inst)
    motif_rhythm = [float(d) for d in music["motif_rhythm"]]
    motif_contour = _effective_contour(music["motif_contour"], complexity)
    rhythm_bars = _split_rhythm(motif_rhythm, bpb)
    bar0_rhythm = rhythm_bars[0] if rhythm_bars else motif_rhythm
    bar0_contour = motif_contour[: len(bar0_rhythm)]
    rng = random.Random(derive_seed(ctx["base_seed"], ctx["section_seeds"].get("outro", 0), "lead", "outro", complexity, lead_inst["id"]))
    notes: list[dict] = []
    if m == 1:
        contour = _jitter_contour(list(bar0_contour), rng)
        notes = _make_phrase(ctx, start, 1, list(bar0_rhythm), contour, anchor, lead_inst, rng,
                             1.0, False, True, None)
    else:
        cadence_contour = _jitter_contour(_variant_contour(motif_contour, "calm"), rng)
        notes = _make_phrase(ctx, start, 2, list(motif_rhythm), cadence_contour, anchor, lead_inst, rng,
                             1.0, False, True, None)
        prev = notes[-1]["pitch"] if notes else anchor
        for k in range(2, m):
            beat = start + k * bpb
            chord = ctx["chords_by_bar"].get(bar_index(beat, bpb))
            pitch = _final_pitch(prev, chord, lo, hi, prefer_root=True)
            if pitch is None:
                pitch = int(_clamp(prev, lo, hi))
            notes.append({
                "start": round(beat, 6), "dur": round(bpb, 6), "pitch": int(pitch), "name": midi_to_name(pitch),
                "strong": is_strong_beat(beat, meter), "final": False, "ornament": False,
            })
            prev = pitch
    if notes:
        notes[-1]["final"] = True
    return notes


def _finish_lead(phrase_notes: list[dict], energy: float, sid: str) -> list[dict]:
    """把乐句音符转成 project 音符（补 vel / section，去掉内部标记）。"""
    base = 64.0 + 44.0 * energy
    out: list[dict] = []
    for n in sorted(phrase_notes, key=lambda x: x["start"]):
        vel = base + (3.0 if n.get("strong") else 0.0) - (6.0 if n.get("ornament") else 0.0)
        if n.get("final"):
            vel += 2.0
        out.append({
            "start": round(float(n["start"]), 4),
            "dur": round(float(n["dur"]), 4),
            "pitch": int(n["pitch"]),
            "name": n.get("name") or midi_to_name(n["pitch"]),
            "vel": int(round(_clamp(vel, 46, 118))),
            "section": sid,
        })
    return out


# ---------------------------------------------------------------------------
# 伴奏织体：琶音 / 柱式 / 扫弦 / 强力和弦 / 长音
# ---------------------------------------------------------------------------

#: 各曲风主伴奏的琶音型：meter → (每小节起音位置列表, 和弦池索引列表)
#: 和弦池 = [根音, 三音, 五音, 高八度根音]（根音在 C3–B3 一带，见 theory.chord_voicing）
ARP_PATTERNS: dict[str, dict[str, tuple[list[float], list[int]]]] = {
    "arpeggio_8": {  # 凯尔特竖琴：连续八分音符上下流动
        "6/8": ([0.0, 0.5, 1.0, 1.5, 2.0, 2.5], [0, 1, 2, 3, 2, 1]),
        "4/4": ([0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5], [0, 1, 2, 3, 2, 1, 2, 1]),
    },
    "arpeggio_sparse": {  # 中世纪竖琴/里拉：五度与三音交替，留白更多
        "6/8": ([0.0, 0.5, 1.0, 1.5, 2.0, 2.5], [0, 2, 1, 2, 1, 2]),
        "4/4": ([0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5], [0, 2, 1, 2, 1, 2, 1, 2]),
    },
    "ostinato_arp": {  # 古埃及里拉：固定低音音型循环
        "6/8": ([0.0, 0.5, 1.0, 1.5, 2.0, 2.5], [0, 2, 1, 2, 0, 2]),
        "4/4": ([0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5], [0, 2, 1, 2, 0, 2, 1, 2]),
    },
    "alberti": {  # 巴洛克阿尔贝蒂低音：根—五—三—五
        "4/4": ([0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5], [0, 2, 1, 2, 0, 2, 1, 2]),
        "6/8": ([0.0, 0.5, 1.0, 1.5, 2.0, 2.5], [0, 2, 1, 2, 0, 2]),
    },
    "generic": {
        "4/4": ([0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5], [0, 1, 2, 3, 2, 1, 2, 1]),
        "6/8": ([0.0, 0.5, 1.0, 1.5, 2.0, 2.5], [0, 1, 2, 3, 2, 1]),
    },
}

#: 低音型：每小节 (起音, 时值, 音级) —— 音级 0=根音 1=五音 2=高八度根音
BASS_PATTERNS: dict[str, list[tuple[float, float, int]]] = {
    # 6/8 一小节是 3 拍（不是 6 拍）：onset 落在 0–3 拍内
    "folk_root_fifth": [(0.0, 1.0, 0), (1.5, 0.5, 1), (2.0, 1.0, 0)],
    "medieval_drone": [(0.0, 1.5, 0), (1.5, 1.5, 1)],
    "baroque_walk": [(0.0, 1.0, 0), (1.0, 1.0, 1), (2.0, 1.0, 0), (3.0, 1.0, 1)],
    "egyptian_drone": [(0.0, 2.0, 0), (2.0, 2.0, 1)],
    "opera_long": [(0.0, 2.0, 0), (2.0, 1.0, 1), (3.0, 1.0, 0)],
    "rock_eighths": [(0.0, 0.5, 0), (0.5, 0.5, 0), (1.0, 0.5, 0), (1.5, 0.5, 0), (2.0, 0.5, 0), (2.5, 0.5, 1), (3.0, 0.5, 0), (3.5, 0.5, 2)],
    "pop_syncopated": [(0.0, 1.0, 0), (1.5, 0.5, 0), (2.0, 1.0, 0), (3.0, 0.5, 1), (3.5, 0.5, 0)],
    "fusion_syncopated": [(0.0, 0.5, 0), (0.5, 0.5, 0), (1.5, 0.5, 0), (2.0, 0.5, 1), (2.5, 0.5, 0), (3.0, 0.5, 0), (3.5, 0.5, 2)],
    # v1.2 新风格低音型（均为 4/4 一小节内）
    "ballad_long": [(0.0, 2.0, 0), (2.0, 1.0, 1), (3.0, 1.0, 0)],
    "lofi_root": [(0.0, 1.5, 0), (1.5, 0.5, 0), (2.0, 1.0, 0), (3.0, 1.0, 1)],
    "synthwave_drive": [(0.0, 0.5, 0), (0.5, 0.5, 0), (1.0, 0.5, 0), (1.5, 0.5, 0), (2.0, 0.5, 0), (2.5, 0.5, 0), (3.0, 0.5, 0), (3.5, 0.5, 2)],
    "britpop_root": [(0.0, 1.0, 0), (1.0, 1.0, 0), (2.0, 1.0, 0), (3.0, 1.0, 1)],
    "postrock_long": [(0.0, 2.0, 0), (2.0, 2.0, 0)],
    "rnb_sync": [(0.0, 1.0, 0), (1.5, 0.5, 0), (2.0, 1.25, 0), (3.5, 0.5, 1)],
    "healing_long": [(0.0, 2.0, 0), (2.0, 2.0, 1)],
    "epic_long": [(0.0, 2.0, 0), (2.0, 1.5, 1), (3.5, 0.5, 0)],
    "guofeng_root": [(0.0, 1.5, 0), (1.5, 0.5, 1), (2.0, 1.0, 0), (3.0, 1.0, 0)],
    "newfolk_bounce": [(0.0, 1.0, 0), (1.5, 0.5, 0), (2.0, 1.0, 0), (3.0, 1.0, 1)],
}

#: 打击乐型：每小节 (起音, GM 键位, 层级)；层级 0 永远响、1 在能量≥0.60 时加入、2 在能量≥0.82 时加入
PERC_PATTERNS: dict[str, list[tuple[float, int, int]]] = {
    # 6/8 一小节是 3 拍：L0 两记「咚」（0、1.5 拍），L1 加「嗒」，L2 再加连击
    "bodhran_lilt": [
        (0.0, 36, 0), (1.5, 36, 0),
        (0.5, 38, 1), (2.5, 38, 1),
        (1.0, 38, 2), (2.0, 38, 2),
    ],
    "medieval_frame": [
        (0.0, 36, 0), (1.5, 36, 0),
        (2.5, 38, 1),
        (0.5, 38, 2), (1.0, 38, 2), (2.0, 38, 2),
    ],
    "frame_egyptian": [
        (0.0, 36, 0), (2.0, 36, 0),
        (1.0, 38, 1), (3.0, 38, 1),
        (0.5, 38, 2), (1.5, 38, 2), (2.5, 38, 2), (3.5, 38, 2),
    ],
    "fusion_frame": [
        (0.0, 36, 0), (2.0, 36, 0),
        (1.0, 38, 1), (3.0, 38, 1), (1.5, 38, 1),
        (0.5, 38, 2), (2.5, 38, 2), (3.5, 38, 2),
    ],
    "rock_beat": [
        (0.0, 36, 0), (1.0, 38, 0), (2.0, 36, 0), (3.0, 38, 0),
        (0.0, 42, 1), (0.5, 42, 1), (1.0, 42, 1), (1.5, 42, 1), (2.0, 42, 1), (2.5, 42, 1), (3.0, 42, 1), (3.5, 42, 1),
        (2.5, 36, 2), (3.5, 38, 2),
    ],
    "pop_beat": [
        (0.0, 36, 0), (1.0, 38, 0), (2.0, 36, 0), (3.0, 38, 0),
        (0.0, 42, 1), (0.5, 42, 1), (1.0, 42, 1), (1.5, 42, 1), (2.0, 42, 1), (2.5, 42, 1), (3.0, 42, 1), (3.5, 42, 1),
        (1.0, 39, 2), (3.0, 39, 2), (2.5, 36, 2), (3.5, 36, 2),
    ],
    "fusion_beat": [
        (0.0, 36, 0), (1.0, 38, 0), (2.0, 36, 0), (3.0, 38, 0),
        (0.0, 42, 1), (0.5, 42, 1), (1.0, 42, 1), (1.5, 42, 1), (2.0, 42, 1), (2.5, 42, 1), (3.0, 42, 1), (3.5, 42, 1),
        (1.5, 36, 2), (2.5, 36, 2), (3.5, 38, 2), (2.0, 46, 2),
    ],
    # v1.2 新风格鼓型（4/4 一小节内；3/4 下会自然裁掉第 4 拍及以后的起音）
    "ballad_beat": [
        (0.0, 36, 0), (1.0, 38, 0), (2.0, 36, 0), (3.0, 38, 0),
        (0.0, 42, 1), (0.5, 42, 1), (1.0, 42, 1), (1.5, 42, 1), (2.0, 42, 1), (2.5, 42, 1), (3.0, 42, 1), (3.5, 42, 1),
        (2.5, 36, 2),
    ],
    "lofi_beat": [
        (0.0, 36, 0), (2.5, 36, 0), (1.0, 38, 0), (3.0, 38, 0),
        (0.0, 42, 1), (1.0, 42, 1), (2.0, 42, 1), (3.0, 42, 1),
        (1.5, 42, 2), (3.5, 42, 2), (2.0, 36, 2),
    ],
    "synthwave_beat": [
        (0.0, 36, 0), (1.0, 36, 0), (2.0, 36, 0), (3.0, 36, 0),
        (1.0, 38, 0), (3.0, 38, 0),
        (0.5, 42, 1), (1.5, 42, 1), (2.5, 42, 1), (3.5, 42, 1),
        (1.5, 46, 2), (3.5, 46, 2),
    ],
    "britpop_beat": [
        (0.0, 36, 0), (1.0, 38, 0), (2.0, 36, 0), (3.0, 38, 0),
        (0.0, 42, 1), (0.5, 42, 1), (1.0, 42, 1), (1.5, 42, 1), (2.0, 42, 1), (2.5, 42, 1), (3.0, 42, 1), (3.5, 42, 1),
        (2.5, 45, 2), (3.5, 38, 2),
    ],
    "rnb_beat": [
        (0.0, 36, 0), (2.5, 36, 0), (1.0, 38, 0), (3.0, 38, 0),
        (0.0, 42, 1), (0.5, 42, 1), (1.0, 42, 1), (1.5, 42, 1), (2.0, 42, 1), (2.5, 42, 1), (3.0, 42, 1), (3.5, 42, 1),
        (1.0, 39, 2), (3.0, 39, 2), (3.5, 36, 2),
    ],
    "newfolk_beat": [
        (0.0, 36, 0), (1.0, 38, 0), (2.0, 36, 0), (3.0, 38, 0),
        (0.0, 42, 1), (0.5, 42, 1), (1.0, 42, 1), (1.5, 42, 1), (2.0, 42, 1), (2.5, 42, 1), (3.0, 42, 1), (3.5, 42, 1),
        (2.5, 45, 2), (3.5, 38, 2),
    ],
}

DRUM_NAMES = {
    36: "kick", 38: "snare", 39: "clap", 42: "closed_hat", 46: "open_hat", 49: "crash",
    45: "tom_low", 47: "tom_mid", 50: "tom_high", 51: "ride", 54: "tambourine",
}


def _arp_pattern(style: dict, meter: str) -> tuple[list[float], list[int]]:
    name = (style.get("music") or {}).get("accompaniment", "")
    table = ARP_PATTERNS.get(name) or ARP_PATTERNS["generic"]
    return table.get(meter) or table.get("4/4") or ARP_PATTERNS["generic"]["4/4"]


def _arp_section_notes(ctx: dict, inst: dict, section: dict, energy: float) -> list[dict]:
    style = ctx["style"]
    meter = ctx["meter"]
    bpb = ctx["bpb"]
    sid = section["id"]
    start_bar = int(section["start_bar"])
    start_beat = float(section["start_beat"])
    bars = int(section["bars"])
    lo, hi = [int(v) for v in inst.get("range", [36, 96])]
    onsets, indexes = _arp_pattern(style, meter)
    sparse = energy < 0.58 or ctx["complexity"] == "simple"
    # 段落 seed 决定每个小节的琶音变体（第三个音或倒数第二个音换成高八度根音）：
    # 同一 seed 稳定，换 seed / 重新生成该段时会有新的流动感；draw 次数与 energy 无关。
    rng = random.Random(derive_seed(ctx["base_seed"], ctx["section_seeds"].get(sid, 0), "arp", sid, inst.get("id", "")))
    out: list[dict] = []
    for k in range(bars):
        variant = rng.randrange(3)
        chord = ctx["chords_by_bar"].get(start_bar + k)
        if not chord:
            continue
        base = sorted(int(round(n)) for n in chord.get("notes", []))
        if not base:
            continue
        pool = [m for m in base + [base[0] + 12] if lo <= m <= hi]
        if not pool:
            continue
        if sparse:
            use_onsets = [0.0, bpb / 2.0]
            use_idx = [0, 2]
        else:
            use_onsets = list(onsets)
            use_idx = list(indexes)
            if len(use_idx) >= 3:
                if variant == 1:
                    use_idx[2] = 3
                elif variant == 2:
                    use_idx[-2] = 3
        for j, (on, ix) in enumerate(zip(use_onsets, use_idx)):
            nxt = use_onsets[j + 1] if j + 1 < len(use_onsets) else bpb
            dur = nxt - on
            if dur <= 0 or on >= bpb - 1e-6:
                continue
            pitch = pool[ix % len(pool)]
            gstart = start_beat + k * bpb + on
            strong = is_strong_beat(gstart, meter)
            vel = int(round(_clamp(52 + 30 * energy + (4 if strong else -3), 44, 96)))
            out.append({
                "start": round(gstart, 4), "dur": round(dur, 4), "pitch": int(pitch),
                "name": midi_to_name(pitch), "vel": vel, "section": sid,
            })
    return out


def _comp_section_notes(ctx: dict, inst: dict, section: dict, energy: float, mode: str) -> list[dict]:
    """柱式和弦/扫弦/强力和弦：按曲风 chord_hits 的和弦击点弹和弦。"""
    style = ctx["style"]
    meter = ctx["meter"]
    bpb = ctx["bpb"]
    sid = section["id"]
    start_bar = int(section["start_bar"])
    start_beat = float(section["start_beat"])
    bars = int(section["bars"])
    lo, hi = [int(v) for v in inst.get("range", [40, 88])]
    raw_hits = (style.get("music") or {}).get("chord_hits") or [[0.0, bpb / 2.0], [bpb / 2.0, bpb / 2.0]]
    hits = [(float(o), float(d)) for o, d in raw_hits]
    simple = ctx["complexity"] == "simple"

    def keep(onset: float) -> bool:
        if simple or energy < 0.58:
            return abs(onset) < 1e-6 or abs(onset - bpb / 2.0) < 1e-6
        if energy < 0.74:
            return abs(onset - round(onset)) < 1e-6 or abs(onset - bpb / 2.0) < 1e-6
        return True

    use_hits = [(o, d) for o, d in hits if keep(o)]
    if not use_hits:
        use_hits = [(0.0, bpb / 2.0)]
    # 段落 seed 决定每个小节是否加厚：comp/strum 加高八度根音，power 加高八度五音
    rng = random.Random(derive_seed(ctx["base_seed"], ctx["section_seeds"].get(sid, 0), "comp", sid, inst.get("id", "")))
    out: list[dict] = []
    for k in range(bars):
        variant = rng.random() < 0.55
        chord = ctx["chords_by_bar"].get(start_bar + k)
        if not chord:
            continue
        base = sorted(int(round(n)) for n in chord.get("notes", []))
        if not base:
            continue
        if mode == "power":
            root_pc = base[0] % 12
            root_low = 40 + ((root_pc - 40) % 12)
            fifth_pc = base[2] % 12 if len(base) > 2 else root_pc
            fifth = root_low + ((fifth_pc - root_pc) % 12)
            pool = [root_low, fifth, root_low + 12]
            if variant and not simple and energy >= 0.62:
                extra = fifth + 12
                if lo <= extra <= hi and extra not in pool:
                    pool.append(extra)
        else:
            pool = list(base)
            if mode in ("comp", "strum") and base[0] + 12 <= hi:
                if energy >= 0.80 or (variant and not simple and energy >= 0.62):
                    pool = base + [base[0] + 12]
        pool = [m for m in pool if lo <= m <= hi]
        if not pool:
            continue
        for (on, dur) in use_hits:
            if on >= bpb - 1e-6:
                continue
            dur = min(dur, bpb - on)
            if dur <= 0:
                continue
            gstart = start_beat + k * bpb + on
            strong = is_strong_beat(gstart, meter)
            for p in pool:
                vel = int(round(_clamp(50 + 28 * energy + (4 if strong else -2), 42, 96)))
                out.append({
                    "start": round(gstart, 4), "dur": round(dur, 4), "pitch": int(p),
                    "name": midi_to_name(p), "vel": vel, "section": sid,
                })
    return out


def _pad_section_notes(ctx: dict, inst: dict, section: dict, energy: float) -> list[dict]:
    """长音铺底（弦乐/合唱/合成器 pad/大提琴和声）：每小节（或半小节）一个和弦。"""
    meter = ctx["meter"]
    bpb = ctx["bpb"]
    sid = section["id"]
    start_bar = int(section["start_bar"])
    start_beat = float(section["start_beat"])
    bars = int(section["bars"])
    lo, hi = [int(v) for v in inst.get("range", [36, 96])]
    shift = 0 if hi <= 72 else 12  # 低音乐器原位，中高音乐器整体抬高一个八度
    simple = ctx["complexity"] == "simple"
    rng = random.Random(derive_seed(ctx["base_seed"], ctx["section_seeds"].get(sid, 0), "pad", sid, inst.get("id", "")))
    out: list[dict] = []
    for k in range(bars):
        variant = rng.random() < 0.6
        chord = ctx["chords_by_bar"].get(start_bar + k)
        if not chord:
            continue
        base = sorted(int(round(n)) for n in chord.get("notes", []))
        if not base:
            continue
        pool = [n + shift for n in base if lo <= n + shift <= hi]
        if not pool:
            continue
        add_octave = (energy >= 0.80) or (variant and not simple and energy >= 0.62)
        if add_octave and lo <= pool[0] + 12 <= hi and pool[0] + 12 not in pool:
            pool = pool + [pool[0] + 12]
        if simple or energy < 0.58:
            use_hits = [(0.0, bpb)]
        elif bpb >= 3.9:
            use_hits = [(0.0, 2.0), (2.0, 2.0)] if energy >= 0.68 else [(0.0, bpb)]
        else:
            use_hits = [(0.0, 1.5), (1.5, 1.5)] if energy >= 0.72 else [(0.0, bpb)]
        for (on, dur) in use_hits:
            gstart = start_beat + k * bpb + on
            strong = is_strong_beat(gstart, meter)
            for p in pool:
                vel = int(round(_clamp(48 + 26 * energy + (3 if strong else -2), 40, 92)))
                out.append({
                    "start": round(gstart, 4), "dur": round(dur, 4), "pitch": int(p),
                    "name": midi_to_name(p), "vel": vel, "section": sid,
                })
    return out


def _bass_section_notes(ctx: dict, inst: dict, section: dict, energy: float) -> list[dict]:
    """低音：按曲风低音型走根音/五音/高八度根音。"""
    style = ctx["style"]
    meter = ctx["meter"]
    bpb = ctx["bpb"]
    sid = section["id"]
    start_bar = int(section["start_bar"])
    start_beat = float(section["start_beat"])
    bars = int(section["bars"])
    lo, hi = [int(v) for v in inst.get("range", [28, 67])]
    name = (style.get("music") or {}).get("bass_pattern", "folk_root_fifth")
    pattern = BASS_PATTERNS.get(name) or BASS_PATTERNS["folk_root_fifth"]
    simple = ctx["complexity"] == "simple"
    # 段落 seed 决定每个小节是否把五音/高八度根音对调，让低音线条有变化（draw 与 energy 无关）
    rng = random.Random(derive_seed(ctx["base_seed"], ctx["section_seeds"].get(sid, 0), "bass", sid, inst.get("id", "")))
    out: list[dict] = []
    for k in range(bars):
        swap_degrees = rng.random() < 0.7
        chord = ctx["chords_by_bar"].get(start_bar + k)
        if not chord:
            continue
        base = sorted(int(round(n)) for n in chord.get("notes", []))
        if not base:
            continue
        root_pc = base[0] % 12
        fifth_pc = base[2] % 12 if len(base) > 2 else root_pc
        root_midi = 36 + ((root_pc - 36) % 12)
        fifth_midi = root_midi + ((fifth_pc - root_pc) % 12)
        degrees = {0: root_midi, 1: fifth_midi, 2: root_midi + 12}
        for (on, dur_pat, degree) in pattern:
            if simple or energy < 0.58:
                if not (abs(on) < 1e-6 or abs(on - bpb / 2.0) < 1e-6):
                    continue
            elif energy < 0.74:
                if not (abs(on - round(on)) < 1e-6 or abs(on - bpb / 2.0) < 1e-6):
                    continue
            if on >= bpb - 1e-6:
                continue
            use_degree = degree
            if swap_degrees and not simple and on > 1e-6:
                use_degree = {1: 2, 2: 1}.get(degree, degree)
            pitch = degrees.get(use_degree, root_midi)
            if not (lo <= pitch <= hi):
                pitch = _fold_into_range(pitch, lo, hi)
            if (lo <= pitch <= hi) and pitch % 12 not in ctx["scale_pcs"]:
                fixed = nearest_with_pcs(pitch, ctx["scale_pcs"], lo, hi)
                if fixed is not None:
                    pitch = fixed
            dur = min(float(dur_pat), bpb - on)
            if dur <= 0:
                continue
            gstart = start_beat + k * bpb + on
            strong = is_strong_beat(gstart, meter)
            vel = int(round(_clamp(58 + 30 * energy + (5 if abs(on) < 1e-6 else 0), 46, 104)))
            out.append({
                "start": round(gstart, 4), "dur": round(dur, 4), "pitch": int(pitch),
                "name": midi_to_name(pitch), "vel": vel, "section": sid,
            })
    return out


def _timpani_section_notes(ctx: dict, inst: dict, section: dict, energy: float) -> list[dict]:
    """定音鼓：有固定音高的节奏轨，用和弦根音与五音在强拍/句尾滚奏。"""
    meter = ctx["meter"]
    bpb = ctx["bpb"]
    sid = section["id"]
    start_bar = int(section["start_bar"])
    start_beat = float(section["start_beat"])
    bars = int(section["bars"])
    lo, hi = [int(v) for v in inst.get("range", [38, 57])]
    simple = ctx["complexity"] == "simple"
    roll_on = (not simple) and energy >= 0.85 and bpb >= 3.9
    out: list[dict] = []
    for k in range(bars):
        chord = ctx["chords_by_bar"].get(start_bar + k)
        if not chord:
            continue
        base = sorted(int(round(n)) for n in chord.get("notes", []))
        if not base:
            continue
        root_pc = base[0] % 12
        fifth_pc = base[2] % 12 if len(base) > 2 else root_pc
        root = 38 + ((root_pc - 38) % 12)
        fifth = root + ((fifth_pc - root_pc) % 12)
        if fifth > hi:
            fifth -= 12
        if not (lo <= root <= hi):
            root = _fold_into_range(root, lo, hi)
        if not (lo <= fifth <= hi):
            fifth = _fold_into_range(fifth, lo, hi)
        if root % 12 not in ctx["scale_pcs"]:
            fixed = nearest_with_pcs(root, ctx["scale_pcs"], lo, hi)
            if fixed is not None:
                root = fixed
        if fifth % 12 not in ctx["scale_pcs"]:
            fixed = nearest_with_pcs(fifth, ctx["scale_pcs"], lo, hi)
            if fixed is not None:
                fifth = fixed
        is_last = k == bars - 1

        def add(offset: float, dur: float, pitch: int, weight: float = 0.0) -> None:
            gs = start_beat + k * bpb + offset
            strong = is_strong_beat(gs, meter)
            vel = int(round(_clamp(68 + 28 * energy + weight + (3 if strong else 0), 52, 112)))
            out.append({
                "start": round(gs, 4), "dur": round(dur, 4), "pitch": int(pitch),
                "name": midi_to_name(pitch), "vel": vel, "section": sid,
            })

        if is_last:
            add(0.0, bpb, root, 4)
        elif bpb >= 3.9:
            if roll_on:
                add(0.0, 2.0, root, 4)
                add(2.0, 1.0, fifth)
                add(3.0, 0.5, root, -4)
                add(3.5, 0.5, root, -4)
            else:
                add(0.0, bpb / 2.0, root, 4)
                add(bpb / 2.0, bpb / 2.0, fifth)
        else:
            add(0.0, bpb / 2.0, root, 4)
            add(bpb / 2.0, bpb / 2.0, fifth)
    return out


def _perc_pattern_name(style: dict, instrument_id: str) -> str:
    music = style.get("music") or {}
    name = music.get("percussion_pattern") or "pop_beat"
    if instrument_id == "drum_kit":
        return name if name in PERC_PATTERNS else "pop_beat"
    if instrument_id == "bodhran":
        return "bodhran_lilt"
    if instrument_id == "frame_drum":
        if style.get("id") == "fusion":
            return "fusion_frame"
        return name if name in PERC_PATTERNS else "frame_egyptian"
    return "pop_beat"


def _perc_name(instrument_id: str, key: int) -> str:
    if instrument_id == "bodhran":
        return {36: "dum", 38: "tek", 42: "tip"}.get(key, "hit")
    if instrument_id == "frame_drum":
        return {36: "dum", 38: "tek", 42: "slap"}.get(key, "hit")
    return DRUM_NAMES.get(key, f"drum_{key}")


def _perc_section_notes(ctx: dict, inst: dict, section: dict, energy: float) -> list[dict]:
    """打击乐：按曲风 pattern 的层级（能量阈值）叠加；鼓组在高能量段加镲片与过门。"""
    style = ctx["style"]
    sid = section["id"]
    start_beat = float(section["start_beat"])
    bpb = ctx["bpb"]
    bars = int(section["bars"])
    iid = inst.get("id", "drum_kit")
    simple = ctx["complexity"] == "simple"
    pattern = PERC_PATTERNS.get(_perc_pattern_name(style, iid), PERC_PATTERNS["pop_beat"])
    level_limit = 0
    if energy >= 0.60:
        level_limit = 1
    if energy >= 0.82 and not simple:
        level_limit = 2
    # 段落 seed 决定最后一小节是否加一个小过门（轻巧的「嗒」/军鼓），让重复段也有呼吸
    rng = random.Random(derive_seed(ctx["base_seed"], ctx["section_seeds"].get(sid, 0), "perc", sid, iid))
    fill_roll = rng.random() < 0.8
    out: list[dict] = []
    seen: set[tuple[float, int]] = set()

    def add(gstart: float, key: int, level: int, weight: float = 0.0, dur: float = 0.25) -> None:
        onset_key = round(gstart, 4)
        if (onset_key, key) in seen:
            return
        seen.add((onset_key, key))
        vel = int(round(_clamp(64 + 34 * energy + {0: 6, 1: -8, 2: 0}.get(level, 0) + weight, 42, 116)))
        out.append({
            "start": round(gstart, 4), "dur": round(dur, 4), "pitch": int(key),
            "name": _perc_name(iid, key), "vel": vel, "section": sid,
        })

    for k in range(bars):
        base = start_beat + k * bpb
        for (on, key, level) in pattern:
            if level > level_limit or on >= bpb - 1e-6:
                continue
            add(base + on, key, level)

    if level_limit >= 1 and fill_roll and bars >= 1:
        # 小过门：4/4 在最后一小节的第 4 拍后半拍加一记军鼓/「嗒」；6/8 在最后一小节第 2 拍加一记
        last_base = start_beat + (bars - 1) * bpb
        fill_on = (bpb - 0.5) if bpb >= 3.9 else (bpb - 1.0)
        add(last_base + fill_on, 38, 1, weight=-4)

    if iid == "drum_kit" and level_limit >= 2:
        # 高能量段：B/A3 开头加一记吊镲；B/A3 最后一小节加军鼓+通鼓过门
        if sid in ("B", "A3"):
            add(start_beat, 49, 2, weight=6, dur=0.5)
            last_base = start_beat + (bars - 1) * bpb
            add(last_base + bpb - 1.0, 38, 2, weight=2)
            add(last_base + bpb - 0.5, 45, 2, weight=2)
    return out


# ---------------------------------------------------------------------------
# 对位声部（由主旋律派生）
# ---------------------------------------------------------------------------


def _counter_section_notes(ctx: dict, inst: dict, section: dict, energy: float, lead_notes: list[dict]) -> list[dict]:
    """对位/和声旋律：从主旋律取音，沿音阶下行 2–3 个音级（三度/六度），强拍对齐和弦音。

    如果该段主旋律没有音符（例如主旋律在前奏休止），则改为长音和弦铺底，保证段落不空。
    """
    meter = ctx["meter"]
    bpb = ctx["bpb"]
    sid = section["id"]
    start_bar = int(section["start_bar"])
    bars = int(section["bars"])
    start_beat = float(section["start_beat"])
    lo, hi = [int(v) for v in inst.get("range", [55, 96])]
    complexity = ctx["complexity"]
    scale_set: set[int] = ctx["scale_pcs"]
    out: list[dict] = []

    if lead_notes:
        ordered = sorted((n for n in lead_notes if isinstance(n, dict)), key=lambda n: n.get("start", 0))
        selected: list[dict] = []
        total = len(ordered)
        for i, ln in enumerate(ordered):
            strong = is_strong_beat(float(ln.get("start", 0.0)), meter)
            if complexity == "simple":
                keep = strong or i == 0 or i == total - 1
            elif energy >= 0.82:
                keep = True
            else:
                keep = strong or (i % 2 == 0)
            if keep:
                selected.append(ln)
        interval = -3 if inst.get("id") == "voice" else -2
        for ln in selected:
            start = float(ln.get("start", 0.0))
            dur = float(ln.get("dur", 0.5))
            pitch_in = int(round(float(ln.get("pitch", 60))))
            candidate = _diatonic_shift(pitch_in, interval, scale_set)
            candidate = _fold_into_range(candidate, lo, hi)
            if candidate % 12 not in scale_set:
                fixed = nearest_with_pcs(candidate, scale_set, lo, hi)
                if fixed is not None:
                    candidate = fixed
            strong = is_strong_beat(start, meter)
            chord = ctx["chords_by_bar"].get(bar_index(start, bpb))
            if strong and chord:
                cpcs = {int(round(n)) % 12 for n in chord.get("notes", [])}
                snapped = nearest_with_pcs(candidate, cpcs, lo, hi)
                if snapped is not None:
                    candidate = snapped
            vel = int(round(_clamp(56 + 30 * energy + (3 if strong else 0), 42, 108)))
            out.append({
                "start": round(start, 4), "dur": round(dur, 4), "pitch": int(candidate),
                "name": midi_to_name(candidate), "vel": vel, "section": sid,
            })
        return out

    # 主旋律休止：长音铺底（根音/五音，靠近乐器音域中心）
    center = (lo + hi) / 2.0
    for k in range(bars):
        chord = ctx["chords_by_bar"].get(start_bar + k)
        if not chord:
            continue
        base = sorted(int(round(n)) for n in chord.get("notes", []))
        if not base:
            continue
        root_pc = base[0] % 12
        fifth_pc = base[2] % 12 if len(base) > 2 else root_pc
        cands = [m for m in range(lo, hi + 1) if m % 12 in (root_pc, fifth_pc)]
        if not cands:
            cands = [m for m in range(lo, hi + 1) if m % 12 in scale_set]
        if not cands:
            continue
        pitch = min(cands, key=lambda m: (abs(m - center), m))
        beat = start_beat + k * bpb
        vel = int(round(_clamp(50 + 26 * energy, 40, 100)))
        out.append({
            "start": round(beat, 4), "dur": round(bpb, 4), "pitch": int(pitch),
            "name": midi_to_name(pitch), "vel": vel, "section": sid,
        })
    return out


# ---------------------------------------------------------------------------
# 轨道分派 / 生成上下文
# ---------------------------------------------------------------------------


def _category(role: str, inst: dict) -> str:
    """把轨道归到一种生成方式：lead/bass/timpani/perc/arp/alberti/comp/strum/power/pad/counter。"""
    if role == "lead":
        return "lead"
    if role == "bass":
        return "bass"
    if role == "rhythm":
        if inst.get("comp") == "timpani" or inst.get("family") == "tuned_percussion":
            return "timpani"
        return "perc"
    comp = inst.get("comp", "counter")
    if comp in ("arp", "alberti", "comp", "strum", "power", "pad", "counter"):
        return comp
    return "arp"


def generate_track_notes(ctx: dict, track: dict, active_sections, lead_notes_by_section: dict | None = None,
                         draft_p: float = 1.0) -> list[dict]:
    """为一条轨生成指定段落的全部音符。

    `track` 可以是含 role / instrument_id / kind 的 project 轨或 track spec；
    `active_sections` 为需要生成的段落 id 集合（按 SECTION_ORDER 顺序生成）；
    `lead_notes_by_section` 供对位轨派生使用（键为段 id，值为该段 lead 音符列表）。
    """
    instruments = ctx["instruments"]
    iid = track.get("instrument_id")
    inst = instruments.get(iid)
    if inst is None:
        raise ValueError(f"未知乐器：{iid!r}")
    category = _category(track.get("role", "harmony"), inst)
    lead_notes_by_section = lead_notes_by_section or {}
    active = set(active_sections or [])
    notes: list[dict] = []
    for sid in SECTION_ORDER:
        if sid not in active:
            continue
        section = ctx["section_by_id"].get(sid)
        if section is None:
            continue
        energy = float(section.get("energy", 0.6))
        if category == "lead":
            if sid in MAIN_SECTIONS:
                chunk = _lead_main_notes(ctx, sid, section, inst, energy, draft_p)
            elif sid == "intro":
                chunk = _lead_intro_notes(ctx, section, inst, energy)
            else:
                chunk = _lead_outro_notes(ctx, section, inst, energy)
            chunk = _finish_lead(chunk, energy, sid)
        elif category == "bass":
            chunk = _bass_section_notes(ctx, inst, section, energy)
        elif category == "timpani":
            chunk = _timpani_section_notes(ctx, inst, section, energy)
        elif category == "perc":
            chunk = _perc_section_notes(ctx, inst, section, energy)
        elif category == "counter":
            chunk = _counter_section_notes(ctx, inst, section, energy, lead_notes_by_section.get(sid) or [])
        elif category in ("arp", "alberti"):
            chunk = _arp_section_notes(ctx, inst, section, energy)
        elif category == "pad":
            chunk = _pad_section_notes(ctx, inst, section, energy)
        elif category in ("comp", "strum", "power"):
            chunk = _comp_section_notes(ctx, inst, section, energy, category)
        else:
            chunk = []
        notes.extend(chunk)
    return notes


def build_context(project: dict) -> dict:
    """从已有 project 构造生成上下文（供 revise / 测试使用）。"""
    style = get_style((project.get("style") or {}).get("id"))
    if style is None:
        raise ValueError("工程缺少有效的曲风信息，无法重新生成音符")
    instruments = get_instruments()
    meter = normalize_meter(project.get("meter", "4/4"))
    bpb = meter_beats_per_bar(meter)
    effective_style = _style_for_meter(style, meter, bpb)
    form = [sec for sec in (project.get("form") or []) if isinstance(sec, dict)]
    chords_by_bar = {}
    for ch in project.get("chords") or []:
        if isinstance(ch, dict) and isinstance(ch.get("bar"), (int, float)):
            chords_by_bar[int(ch["bar"])] = ch
    # 动机重写时使用「project 里 A 段前两小节的实际和弦」，这样换调/换调式/换拍号后
    # 新动机的强拍仍对齐实际和弦、仍落在当前调内。
    motif_chords = None
    a_sec = next((sec for sec in form if sec.get("id") == "A"), None)
    if a_sec is not None:
        try:
            a_start = int(a_sec.get("start_bar", 0))
        except (TypeError, ValueError):
            a_start = 0
        c0 = chords_by_bar.get(a_start)
        c1 = chords_by_bar.get(a_start + 1)
        if c0 is not None and c1 is not None:
            motif_chords = [c0, c1]
    return {
        "style": effective_style,
        "instruments": instruments,
        "meter": meter,
        "bpb": bpb,
        "key": project.get("key", ""),
        "scale_pcs": _scale_pcs_from_project(project),
        "chords_by_bar": chords_by_bar,
        "motif": project.get("motif") or {},
        "motif_chords": motif_chords,
        "complexity": project.get("complexity", "standard"),
        "section_seeds": dict(project.get("section_seeds") or {}),
        "base_seed": project.get("seed", 0),
        "form": form,
        "section_by_id": {sec["id"]: sec for sec in form if "id" in sec},
        "tracks": project.get("tracks") or [],
    }


def _ensure_draft_warnings(project: dict, lead_track: dict, lead_inst: dict, ctx: dict) -> None:
    """保证初稿至少留下 2 个「强拍非和弦音」可供校验器发现、由 fix_issues 修复。

    初稿的强拍本就有约 55% 概率落在非和弦音上；但极短歌曲里随机采样可能一次都没中，
    或只剩 1 个 warning。这里在「不属于动机、不是段落收束音」的强拍音里做一次兜底，
    把它们改成最近的非和弦调内音（保持旋律走向与音域，不破坏任何硬约束）。
    """
    notes = lead_track.get("notes") or []
    if not notes:
        return
    meter = ctx["meter"]
    bpb = ctx["bpb"]
    chords = ctx["chords_by_bar"]
    sections = ctx["section_by_id"]
    lo, hi = _lead_range(lead_inst)
    scale = ctx["scale_pcs"]

    def chord_pcs_at(beat: float) -> set[int] | None:
        ch = chords.get(bar_index(beat, bpb))
        if not ch:
            return None
        return {int(round(n)) % 12 for n in ch.get("notes", [])}

    def is_non_chord(note: dict) -> bool:
        pcs = chord_pcs_at(note["start"])
        return bool(pcs) and note["pitch"] % 12 not in pcs

    strong_notes = [
        n for n in notes
        if n.get("section") in MAIN_SECTIONS and is_strong_beat(n["start"], meter)
    ]
    warning_count = sum(1 for n in strong_notes if is_non_chord(n))
    if warning_count >= 2:
        return
    last_start: dict[str, float] = {}
    for sid in MAIN_SECTIONS:
        starts = [n["start"] for n in notes if n.get("section") == sid]
        if starts:
            last_start[sid] = max(starts)
    for n in strong_notes:
        if warning_count >= 2:
            break
        sid = n["section"]
        sec = sections.get(sid) or {}
        bars = int(sec.get("bars", 0))
        sec_start = float(sec.get("start_beat", 0.0))
        # 不动动机（A / A3 前两小节）与各段收束音
        if sid in ("A", "A3") and bars >= 2 and n["start"] < sec_start + 2 * bpb - 1e-6:
            continue
        if abs(n["start"] - last_start.get(sid, -1.0)) < 1e-6:
            continue
        if is_non_chord(n):
            continue
        pcs = chord_pcs_at(n["start"])
        if not pcs:
            continue
        non_chord_pitches = [m for m in range(lo, hi + 1) if m % 12 in scale and m % 12 not in pcs]
        if not non_chord_pitches:
            continue
        new_pitch = min(non_chord_pitches, key=lambda m: (abs(m - n["pitch"]), m))
        n["pitch"] = int(new_pitch)
        n["name"] = midi_to_name(new_pitch)
        warning_count += 1


# ---------------------------------------------------------------------------
# 组装 project 的字段
# ---------------------------------------------------------------------------


def _build_form(style: dict, plan: dict, bpb: float, energy_curve: dict | None = None) -> list[dict]:
    m = int(plan["m"])
    b_bars = int(plan.get("b", m))
    a3_bars = int(plan.get("a3", m))
    intro_bars = int(plan["intro"])
    outro_bars = int(plan["outro"])
    layout = [
        ("intro", intro_bars, "前奏"),
        ("A", m, "A 段"),
        ("A2", m, "A′ 段"),
        ("B", b_bars, "B 段"),
        ("A3", a3_bars, "A″ 段"),
        ("outro", outro_bars, "尾奏"),
    ]
    curve = energy_curve if energy_curve is not None else ((style.get("music") or {}).get("energy_curve") or {})
    form: list[dict] = []
    start_bar = 0
    for sid, bars, display in layout:
        form.append({
            "id": sid,
            "name": display,
            "bars": int(bars),
            "start_bar": start_bar,
            "start_beat": round(start_bar * bpb, 6),
            "duration_beats": round(bars * bpb, 6),
            "energy": float(curve.get(sid, 0.6)),
            "description": "",
        })
        start_bar += bars
    return form


def _build_chords(style: dict, form: list[dict], bpb: float) -> list[dict]:
    chords: list[dict] = []
    for sec in form:
        symbols = _section_chord_symbols(style, sec["id"], int(sec["bars"]))
        for k, symbol in enumerate(symbols):
            bar = int(sec["start_bar"]) + k
            chords.append({
                "bar": bar,
                "beat": round(bar * bpb, 6),
                "duration_beats": round(bpb, 6),
                "symbol": symbol,
                "name": chord_name_cn(symbol),
                "notes": chord_voicing(symbol),
            })
    return chords


def _resolve_style_instruments(style: dict, raw) -> list[str]:
    instruments = get_instruments()
    style_ids = list(style.get("instruments") or [])
    if raw is None:
        selected = list(style.get("default_instruments") or style_ids[:1])
    elif isinstance(raw, str):
        selected = [raw]
    elif isinstance(raw, (list, tuple)):
        selected = []
        for item in raw:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("instruments 应为乐器 id 字符串列表")
            selected.append(item.strip())
        if not selected:
            selected = list(style.get("default_instruments") or style_ids[:1])
    else:
        raise ValueError("instruments 应为乐器 id 字符串列表")
    deduped: list[str] = []
    for iid in selected:
        if iid not in deduped:
            deduped.append(iid)
    for iid in deduped:
        inst = instruments.get(iid)
        if inst is None:
            raise ValueError(f"未知乐器：{iid!r}；请从乐器列表中选择")
        if style_ids and iid not in style_ids:
            names = "、".join(instruments[x]["name"] for x in style_ids if x in instruments)
            raise ValueError(f"乐器「{inst['name']}」不能用于「{style['name']}」曲风；该曲风可用乐器：{names}")
    return deduped


# ---------------------------------------------------------------------------
# 作曲入口
# ---------------------------------------------------------------------------


def compose_song(request: dict) -> dict:
    """根据请求生成一首完整的歌（project dict），见 docs/CONTRACT.md §4.2。

    request 字段：style_id（必填）、instruments、mood、duration_seconds、complexity、
    bpm、title、seed、draft（默认 True）。未知曲风/非法乐器/没有主旋律乐器等会抛中文 ValueError。
    """
    if not isinstance(request, dict):
        raise ValueError("请求参数必须是对象（dict）")

    # ---- 1. 请求解析与校验 -------------------------------------------------
    style_id = request.get("style_id")
    if style_id is None or (isinstance(style_id, str) and not style_id.strip()):
        raise ValueError("缺少 style_id：请先选择一种曲风")
    if not isinstance(style_id, str):
        raise ValueError("style_id 应为字符串")
    style = get_style(style_id.strip())
    if style is None:
        all_styles = get_styles()
        raise ValueError(f"未知的曲风：{style_id!r}；可选：{'、'.join(s['id'] for s in all_styles)}")
    style_id = style["id"]

    instruments_data = get_instruments()
    selected = _resolve_style_instruments(style, request.get("instruments"))
    lead_id = next((iid for iid in selected if "lead" in (instruments_data[iid].get("roles") or [])), None)
    if lead_id is None:
        lead_hint = "、".join(
            f"{instruments_data[x]['name']}（{x}）" for x in style["instruments"]
            if x in instruments_data and "lead" in instruments_data[x].get("roles", [])
        )
        raise ValueError(f"请选择至少一件旋律乐器（能担任主旋律的乐器）；{style['name']} 可选：{lead_hint}")

    raw_duration = request.get("duration_seconds", 60)
    if raw_duration is None:
        raw_duration = 60
    target_duration = int(_clamp(_as_int(raw_duration, "duration_seconds"), 15, 180))

    raw_complexity = request.get("complexity", "standard")
    complexity_map = {"simple": "simple", "简单": "simple", "standard": "standard", "标准": "standard", "": "standard", None: "standard"}
    complexity = complexity_map.get(raw_complexity.strip().lower() if isinstance(raw_complexity, str) else raw_complexity)
    if complexity is None:
        raise ValueError("complexity 只能是 'simple' 或 'standard'")

    raw_bpm = request.get("bpm")
    bpm_explicit = raw_bpm is not None
    explicit_bpm: int | None = None
    if bpm_explicit:
        explicit_bpm = int(_clamp(_as_int(raw_bpm, "bpm"), 50, 180))
        default_bpm = explicit_bpm
    else:
        default_bpm = int(style.get("default_bpm", 100))

    raw_seed = request.get("seed")
    seed = int(time.time()) if raw_seed is None else _as_int(raw_seed, "seed")

    raw_title = request.get("title")
    custom_title = raw_title.strip() if isinstance(raw_title, str) and raw_title.strip() else None
    if custom_title is not None:
        custom_title = custom_title[:40]

    raw_mood = request.get("mood")
    if isinstance(raw_mood, str) and raw_mood.strip():
        mood = raw_mood.strip()[:60]
    else:
        mood = default_mood(style)

    raw_draft = request.get("draft", True)
    if isinstance(raw_draft, str):
        draft = raw_draft.strip().lower() not in ("false", "0", "no", "off", "否")
    else:
        draft = bool(raw_draft)
    draft_p = DRAFT_CHORD_PREFERENCE if draft else 1.0

    # ---- 2. 拍号 / 调性 / 调式 / 情绪走向 / 曲式 / 和弦 --------------------
    meter = _resolve_meter(style, request)
    bpb = meter_beats_per_bar(meter)
    key, tonic, mode = _resolve_key_mode(style, request)
    emotion_arc = _resolve_emotion_arc(request)
    scale_set = set(scale_pcs(key))

    # 拍号与曲风默认不同时：把动机/乐句节奏型按拍号缩放（旧 8 风格默认拍号下不触发）
    style_eff = _style_for_meter(style, meter, bpb)
    # 目标调性/调式与曲风默认不同时：把和声进行按「级数」重映射到目标调式（默认下不触发，旧 8 风格和弦不变）
    try:
        default_root_pc, default_mode, _ = parse_key(style.get("default_key", "D major"))
        default_mode = {"ionian": "major", "aeolian": "minor"}.get(default_mode, default_mode)
        is_default_key = (pc_name(default_root_pc) == tonic and default_mode == mode)
    except ValueError:
        default_root_pc, default_mode, is_default_key = None, None, False
    if not is_default_key:
        prog = (style_eff.get("music") or {}).get("progression") or {}
        if prog.get("A") and prog.get("B"):
            style_eff["music"]["progression"] = {
                "A": remap_progression_symbols(list(prog["A"]), style.get("default_key", "D major"), key),
                "B": remap_progression_symbols(list(prog["B"]), style.get("default_key", "D major"), key),
            }

    plan = _plan_form(style, target_duration, default_bpm, bpb, bpm_explicit, explicit_bpm)
    bpm = int(plan["bpm"])
    energy_curve = apply_emotion_arc((style.get("music") or {}).get("energy_curve") or {}, emotion_arc["id"])
    form = _build_form(style_eff, plan, bpb, energy_curve=energy_curve)
    total_beats = round(sum(sec["duration_beats"] for sec in form), 6)
    chords = _build_chords(style_eff, form, bpb)

    # ---- 3. 标题 / 编制 / 轨道规划 -----------------------------------------
    title_options = build_title_options(style, mood, seed, custom_title)
    title = title_options[0]
    specs = plan_track_specs(style, selected, lead_id)
    activity = _activity_for_specs(style, specs)
    tracks: list[dict] = []
    for spec in specs:
        tracks.append({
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
            "notes": [],
        })

    section_seeds = {sid: derive_seed(seed, "section", sid) for sid in SECTION_ORDER}
    now = _now_iso()

    project: dict = {
        "schema_version": 1,
        "id": _new_project_id(),
        "created_at": now,
        "updated_at": now,
        "title": title,
        "title_options": title_options,
        "style": {
            "id": style["id"],
            "name": style["name"],
            "name_en": style["name_en"],
            "tagline": style["tagline"],
            "category": style.get("category", ""),
            "family": style.get("family", style["id"]),
            "cover_theme": style.get("cover_theme", style.get("family", style["id"])),
        },
        "mood": mood,
        "keywords": [],
        "bpm": bpm,
        "meter": meter,
        "key": key,
        "tonic": tonic,
        "mode": mode,
        "key_display": key_display_cn(key),
        "emotion_arc": {"id": emotion_arc["id"], "name": emotion_arc["name"]},
        "scale_notes": scale_notes(key),
        "target_duration": target_duration,
        "duration_seconds": 0.0,
        "complexity": complexity,
        "seed": seed,
        "instruments": [],
        "form": form,
        "total_beats": total_beats,
        "motif": {},
        "rhythm_pattern": {
            "name": (style.get("music") or {}).get("rhythm_name", "基础节奏"),
            "description": (
                (style.get("music") or {}).get("rhythm_description", "")
                if meter == normalize_meter(style.get("default_meter", "4/4"))
                else f"按 {meter} 拍适配的节奏型（该曲风默认 {style.get('default_meter', '4/4')}）："
                     + (style.get("music") or {}).get("rhythm_description", "")
            ),
            "pattern": [f"{float(d):.1f}" for d in (style_eff.get("music") or {}).get("motif_rhythm", [])],
        },
        "chords": chords,
        "tracks": tracks,
        "cover": {},
        "suno": {},
        "revision": {"count": 0, "history": []},
        # 引擎内部字段（契约允许额外字段）：
        "section_seeds": section_seeds,
        "motif_seed": seed,   # 当前动机所用的种子；regenerate_section(A, 2 小节段) 等会更新它
        "used_titles": [title],
    }

    # ---- 4. 动机 → 各轨音符 ------------------------------------------------
    lead_inst = instruments_data[lead_id]
    ctx = {
        "style": style_eff,
        "instruments": instruments_data,
        "meter": meter,
        "bpb": bpb,
        "key": key,
        "scale_pcs": scale_set,
        "chords_by_bar": {ch["bar"]: ch for ch in chords},
        "motif": {},
        "complexity": complexity,
        "section_seeds": section_seeds,
        "base_seed": seed,
        "form": form,
        "section_by_id": {sec["id"]: sec for sec in form},
    }
    a_sec = next((sec for sec in form if sec["id"] == "A"), None)
    motif_chords = None
    if a_sec is not None:
        c0 = chords_by_bar_for_motif = {ch["bar"]: ch for ch in chords}
        a_bar = int(a_sec["start_bar"])
        if a_bar in chords_by_bar_for_motif and (a_bar + 1) in chords_by_bar_for_motif:
            motif_chords = [chords_by_bar_for_motif[a_bar], chords_by_bar_for_motif[a_bar + 1]]
    motif = make_motif(style_eff, lead_inst, seed, complexity, meter, bpb, scale_set, chords=motif_chords)
    project["motif"] = motif
    ctx["motif"] = motif

    lead_notes_by_section: dict[str, list[dict]] = {sid: [] for sid in SECTION_ORDER}
    for spec, track in zip(specs, tracks):
        if spec["role"] == "lead":
            notes = generate_track_notes(ctx, track, activity[spec["id"]], {}, draft_p)
            track["notes"] = notes
            if draft:
                # 兜底：确保初稿一定留下可被校验器发现、可被 fix_issues 修复的 warning
                _ensure_draft_warnings(project, track, lead_inst, ctx)
            for sid in SECTION_ORDER:
                lead_notes_by_section[sid] = [n for n in notes if n.get("section") == sid]
        else:
            track["notes"] = generate_track_notes(ctx, track, activity[spec["id"]], lead_notes_by_section, draft_p)

    reassign_channels(tracks)
    project["tracks"] = tracks
    project["instruments"] = project_instruments(selected, tracks)
    refresh_derived(project)
    return project


__all__ = [
    "compose_song", "refresh_derived", "build_context", "generate_track_notes",
    "make_motif", "make_track_spec", "plan_track_specs", "role_activity",
    "reassign_channels", "project_instruments", "rebuild_project_instruments",
    "build_title_options", "title_pool_for", "default_mood", "mood_keywords",
    "resolve_section_id", "derive_seed", "apply_emotion_arc", "EMOTION_ARC_DELTAS",
    "SECTION_ORDER", "SECTION_CN", "MAIN_SECTIONS", "SECTION_ALIASES", "DRAFT_CHORD_PREFERENCE",
]
