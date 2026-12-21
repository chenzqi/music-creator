"""中文指令解析：把用户的自由文本解析成修改动作（actions）与中文摘要。

两类入口：
    parse_intent(message, project=None, names=None)
        -> {"actions": [...], "summary": "中文摘要", "unresolved": [...], "notes": [...], "understood": bool}
        actions 的字段严格对应 docs/CONTRACT.md §4.4 apply_revision 的参数。
    extract_song_params(message)
        -> 从新歌描述里解析出曲风 / 乐器 / 时长 / 复杂度 / BPM / 标题 / 情绪词。

设计原则：
- 纯规则、无第三方依赖、确定性；不抛异常（异常输入返回空结果）。
- 覆盖契约 §6.3 列出的全部说法，并支持一句多动作（按标点/连接词切分 + 同句多检测器）。
- 不认识的乐器 / 说法不硬猜：放进 unresolved / notes，由 local_planner 给友好中文提示。
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# 词表：曲风 / 乐器 / 段落 / 情绪
# ---------------------------------------------------------------------------

SECTIONS = ["intro", "A", "A2", "B", "A3", "outro"]
SECTION_NAMES = {
    "intro": "前奏",
    "A": "A 段",
    "A2": "A′ 段",
    "B": "B 段",
    "A3": "A″ 段",
    "outro": "尾奏",
    "all": "整首",
}

# v1.2：24 个子风格（8 大类）。别名按“长词优先”匹配，注意“抒情流行/治愈流行/复古流行”要先于“流行”，
# “英伦摇滚/后摇”与“摇滚”、“治愈钢琴”与“治愈”、“史诗管弦”与“史诗”等不要互相串台。
STYLE_ALIASES: dict[str, list[str]] = {
    # 流行
    "pop": ["流行歌曲", "流行乐", "华语流行", "流行", "pop"],
    "pop_ballad": ["抒情流行", "流行抒情", "pop ballad", "pop_ballad", "ballad"],
    "pop_healing": ["治愈流行", "流行治愈", "pop healing", "pop_healing"],
    "pop_retro": ["复古流行", "流行复古", "pop retro", "pop_retro"],
    # 电子
    "lofi": ["lofi", "lo-fi", "低保真", "低保真音乐"],
    "synthwave": ["synthwave", "synth wave", "合成器浪潮"],
    "ambient_electronic": ["氛围电子", "环境电子", "ambient electronic", "ambient_electronic"],
    # 国风与融合
    "fusion": ["现代融合", "融合", "跨界", "fusion"],
    "guofeng": ["古风", "国风音乐", "国风", "中国风", "guofeng"],
    "ink_ambient": ["水墨空灵", "水墨风", "水墨", "ink ambient", "ink_ambient"],
    "newfolk": ["新民乐", "新国乐", "newfolk", "new folk"],
    # 世界民族
    "celtic": ["凯尔特民谣", "凯尔特", "塞尔特", "居尔特", "民谣", "celtic"],
    "egyptian": ["古埃及", "埃及", "尼罗河", "egyptian"],
    "japanese": ["和风音乐", "和风", "日式", "日系", "japanese"],
    "arabic": ["阿拉伯风", "阿拉伯", "中东", "arabic"],
    # 摇滚与独立
    "rock": ["摇滚乐", "摇滚", "rock"],
    "britpop": ["英伦摇滚", "英式摇滚", "英伦", "britpop", "brit pop"],
    "postrock": ["后摇滚", "后摇", "postrock", "post-rock"],
    # 嘻哈/R&B
    "rnb": ["舒缓r&b", "r&b", "rnb", "节奏布鲁斯", "rhythm and blues"],
    # 纯音乐与氛围
    "healing_piano": ["治愈钢琴", "钢琴治愈", "healing piano", "healing_piano"],
    "epic": ["史诗管弦", "史诗交响", "史诗配乐", "epic"],
    # 古典与戏剧
    "medieval": ["中世纪", "中古", "medieval"],
    "baroque": ["巴洛克", "baroque"],
    "opera": ["歌剧", "美声", "opera"],
}

# 曲风中文名（用于提示语；数据缺失时也能给出中文）
STYLE_NAMES: dict[str, str] = {
    "pop": "流行",
    "pop_ballad": "抒情流行",
    "pop_healing": "治愈流行",
    "pop_retro": "复古流行",
    "lofi": "Lofi 低保真",
    "synthwave": "Synthwave 合成器浪潮",
    "ambient_electronic": "氛围电子",
    "fusion": "现代融合",
    "guofeng": "古风",
    "ink_ambient": "水墨空灵",
    "newfolk": "新民乐",
    "celtic": "凯尔特民谣",
    "egyptian": "古埃及风格",
    "japanese": "和风",
    "arabic": "阿拉伯/中东",
    "rock": "摇滚",
    "britpop": "英伦摇滚",
    "postrock": "后摇",
    "rnb": "舒缓 R&B",
    "healing_piano": "治愈钢琴",
    "epic": "史诗管弦",
    "medieval": "中世纪",
    "baroque": "巴洛克",
    "opera": "歌剧",
}

# 乐器：id -> (默认中文名, 别名列表)。别名按“长词优先”匹配，避免“大提琴/提琴”“电吉他/吉他”串台。
INSTRUMENT_NAMES: dict[str, str] = {
    "tin_whistle": "锡笛",
    "flute": "长笛",
    "recorder": "竖笛",
    "ney": "奈伊笛",
    "dizi": "笛子",
    "fiddle": "小提琴",
    "cello": "大提琴",
    "harp": "竖琴",
    "lyre": "里拉琴",
    "acoustic_guitar": "木吉他",
    "electric_guitar": "电吉他",
    "bass": "贝斯",
    "piano": "钢琴",
    "harpsichord": "羽管键琴",
    "guzheng": "古筝",
    "erhu": "二胡",
    "choir": "合唱",
    "voice": "人声",
    "strings": "弦乐",
    "timpani": "定音鼓",
    "synth_pad": "合成器铺底",
    "synth_lead": "合成主音",
    "drum_kit": "架子鼓",
    "bodhran": "宝思兰鼓",
    "frame_drum": "框鼓",
}

INSTRUMENT_ALIASES: dict[str, list[str]] = {
    "tin_whistle": ["锡笛", "口哨笛", "tin whistle", "tin_whistle"],
    "flute": ["长笛", "横笛", "flute"],
    "recorder": ["竖笛", "直笛", "recorder"],
    "ney": ["奈伊笛", "阿拉伯笛", "ney"],
    "dizi": ["笛子", "竹笛", "dizi"],
    "fiddle": ["小提琴", "民谣小提琴", "提琴", "fiddle"],
    "cello": ["大提琴", "cello"],
    "harp": ["竖琴", "harp"],
    "lyre": ["里拉琴", "里拉", "lyre"],
    "acoustic_guitar": ["木吉他", "原声吉他", "民谣吉他", "吉他", "acoustic guitar", "acoustic_guitar", "guitar"],
    "electric_guitar": ["电吉他", "electric guitar", "electric_guitar"],
    "bass": ["电贝斯", "贝斯", "贝司", "低音提琴", "bass"],
    "piano": ["钢琴", "piano"],
    "harpsichord": ["羽管键琴", "大键琴", "古钢琴", "harpsichord"],
    "guzheng": ["古筝", "guzheng"],
    "erhu": ["二胡", "erhu"],
    "choir": ["合唱团", "合唱", "人声合唱", "choir"],
    "voice": ["人声", "主唱", "演唱", "voice"],
    "strings": ["弦乐团", "弦乐", "strings"],
    "timpani": ["定音鼓", "timpani"],
    "synth_pad": ["合成器铺底", "铺底", "氛围合成器", "合成器", "synth pad", "synth_pad", "pad"],
    "synth_lead": ["合成主音", "合成器主音", "synth lead", "synth_lead", "lead synth"],
    "drum_kit": ["架子鼓", "爵士鼓", "鼓组", "套鼓", "鼓", "drum kit", "drum_kit", "drums"],
    "bodhran": ["宝思兰鼓", "宝思兰", "博德兰鼓", "bodhran", "bodhrán"],
    "frame_drum": ["框鼓", "手鼓", "frame drum", "frame_drum"],
}

# 能担任主旋律的乐器（契约 §3.2：lead / lead+harmony）。
LEAD_CAPABLE = {
    "tin_whistle", "flute", "recorder", "ney", "dizi", "erhu", "voice",
    "fiddle", "harp", "lyre", "piano", "harpsichord", "guzheng",
    "acoustic_guitar", "synth_lead", "strings",
}

# 段落别名（契约 §2.2，另补几个常见说法）。
SECTION_ALIASES: dict[str, list[str]] = {
    "intro": ["前奏", "引子", "开场", "intro"],
    "A": ["a段", "a 段", "主歌", "第一段", "a部分", "a 部分", "a1", "a1段", "a"],
    "A2": ["a′段", "a'段", "a′ 段", "a' 段", "a″段", "a″ 段", "a2段", "a2 段", "a2", "a二段", "第二段", "a2部分"],
    "B": ["b段", "b 段", "副歌", "高潮段", "高潮", "桥段", "b部分", "b 部分", "b1", "b1段", "b2段", "第三段", "b"],
    "A3": ["a″段", "a''段", 'a"段', "a3段", "a3 段", "a3", "a三段", "第四段", "再现段", "a3部分"],
    "outro": ["尾奏", "尾声", "结尾", "结束段", "outro"],
}

# 常见情绪/画面词（新歌与“更X一点”情绪修改都会用；真正的 mood_words 以风格卡为准）。
COMMON_MOOD_WORDS = [
    "雨夜", "夏夜", "夜晚", "清晨", "黄昏", "星空", "海风", "沙漠", "街头", "校园", "夏日", "冬日",
    "温暖", "怀旧", "辽阔", "自由", "乡愁", "忧伤", "治愈", "梦幻", "神秘", "浪漫", "宁静",
    "空灵", "欢快", "动感", "热血", "史诗", "悲壮", "孤独", "希望", "温柔", "舒缓", "庄严",
    "神圣", "圣洁", "苍凉", "忧郁", "深沉", "清新", "优雅", "华丽", "俏皮", "热烈", "激昂",
    "豪迈", "大气", "磅礴", "甜美", "伤感", "平静", "放松", "慵懒", "激情", "冷峻", "悠远",
    "异域", "古老", "田园", "宗教", "仪式", "宫廷", "酒馆", "节日", "青春", "冒险", "英雄",
    "命运", "烟雨", "细雨", "夜色", "月光", "晨光", "暖阳", "孤独感", "故事感",
]

# 更活泼/更温柔类能量词（修改指令）。
ENERGY_UP = [
    "更活泼", "活泼一点", "活泼些", "活泼点", "更燃", "燃一点", "燃一点吧", "燃起来", "更激烈",
    "激烈一点", "更激情", "更嗨", "嗨起来", "更热烈", "热烈一点", "更有活力", "有活力", "更有力量",
    "更有劲", "更带劲", "更带感", "带感一点", "更炸", "炸一点", "更兴奋", "更动感", "动感一点",
    "更欢快", "欢快一点", "更热闹", "热闹一点", "更强烈", "强烈一点", "更硬", "更猛", "猛一点",
    "更饱满", "饱满一点", "能量更高", "能量高一点", "能量高", "提高能量", "加能量", "加一点能量",
    "能量起来", "能量拉满", "躁起来", "更有张力", "更有冲击力", "更抓耳", "更上头", "更激昂",
    "激昂一点", "更热血", "热血一点", "加强一点", "更丰富", "丰富一点", "更厚",
    "更power", "更嗨一点", "更炸一点", "更开阔", "更宏亮",
]
ENERGY_DOWN = [
    "更温柔", "温柔一点", "温柔些", "温柔点", "更安静", "安静一点", "安静些", "安静点", "更舒缓",
    "舒缓一点", "舒缓些", "舒缓点", "收一点", "收着点", "收一收", "收敛一点", "更柔和", "柔和一点",
    "更抒情", "抒情一点", "更平静", "平静一点", "轻一点", "更轻", "更轻柔", "轻柔一点", "更淡",
    "淡一点", "弱一点", "放轻", "更克制", "克制一点", "更内敛", "内敛一点", "能量更低", "能量低一点",
    "能量低", "降低能量", "能量收一点", "冷静一点", "更冷静", "更安静一点", "更柔一点", "缓和一点",
    "稳一点", "更稳", "更平和", "平和一点", "再温柔", "再安静",
]

# 情绪修饰（“更忧伤一点”这类，修改流程里作为 set_mood）。
MOOD_MODIFIERS = [
    "忧伤", "温暖", "治愈", "怀旧", "梦幻", "神秘", "浪漫", "宁静", "空灵", "神圣", "庄严",
    "悲壮", "史诗", "孤独", "乡愁", "自由", "清新", "优雅", "深沉", "苍凉", "忧郁", "俏皮",
    "热烈", "激昂", "豪迈", "大气", "磅礴", "甜美", "伤感", "平静", "放松", "慵懒", "激情",
    "冷峻", "异域", "古老", "欢快", "活泼", "动感", "热血",
]

# 新歌请求（有明确“做歌”意图）的动词/句式。
_CREATE_REQUEST_RE = re.compile(
    r"(?:帮我|给我|请|麻烦|我想|我要|想要|来|做|写|弄|搞|整)\s*(?:一?首|一?个|一段|一首歌|首歌|新歌|歌|曲子|音乐|旋律|作品)"
    r"|(?:帮我|给我|请|麻烦|我想|我要|想要)\s*(?:生成|创作|作曲|编曲|写|做|来|弄|搞|整)"
    r"|(?:做|写|来|生成|创作|编曲|作曲)(?:一首|首|一曲|首歌|歌|一段|点)"
    r"|(?:来点|再来点|整点)(?!什么|啥)"
    r"|(?:我想|我要|想要|想)\s*听(?:听|一首|首|点|一曲)?"
    r"|新歌|重新编曲|重做|重来|再来一遍|再编一首"
)
_BARE_CREATE_RE = re.compile(r"生成|创作|作曲|编曲")
_QUESTION_RE = re.compile(
    r"是什么|什么是|为什么|为何|怎么|如何|哪些|有哪些|哪个|区别|介绍|讲讲|讲一讲|说说|说一说|科普|"
    r"特点|特色|历史|起源|来源|代表|作用|意思|解释|推荐|适合|是谁|什么样|什么|吗[？?]?\s*$|呢[？?]?\s*$|"
    r"能不能|可不可以|是否"
)
_GREETING_RE = re.compile(
    r"^(你好|您好|嗨|哈喽|hello|hi|hey|在吗|早上好|上午好|中午好|下午好|晚上好|早安|晚安|谢谢|感谢|"
    r"辛苦了|你是谁|你能做什么|你会什么|怎么用|如何使用|使用说明|帮助|help|菜单|功能)[!！。,.，~～\s]*$",
    re.IGNORECASE,
)
_TOPIC_WORDS = [
    "动机", "乐句", "节奏型", "拍号", "节拍", "速度", "bpm", "音阶", "调式", "和弦", "和声",
    "曲式", "配器", "织体", "音色", "旋律", "力度", "能量", "前奏", "尾奏", "主歌", "副歌",
    "小节", "调性", "简谱", "五线谱", "编曲", "混音", "母带", "录音", "卷轴装饰音", "装饰音",
    "乐理", "音乐", "制作包", "制作指南", "封面", "suno", "bandlab", "库乐队", "garageband",
]


# ---------------------------------------------------------------------------
# 正则构建工具
# ---------------------------------------------------------------------------

def _build_alias_table(alias_map: dict[str, list[str]]):
    """返回 (pattern, lookup)：pattern 为长词优先的 alternation，lookup 为 小写别名 -> id。"""
    pairs: list[tuple[str, str]] = []
    lookup: dict[str, str] = {}
    for key, aliases in alias_map.items():
        for alias in aliases:
            alias_l = alias.lower().strip()
            if not alias_l:
                continue
            lookup[alias_l] = key
            pairs.append((alias_l, key))
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    parts: list[str] = []
    seen: set[str] = set()
    for alias_l, _key in pairs:
        if alias_l in seen:
            continue
        seen.add(alias_l)
        escaped = re.escape(alias_l)
        if re.search(r"[a-z]", alias_l) and re.fullmatch(r"[a-z0-9 _'\-]+", alias_l):
            # 纯英文别名加边界，避免 "pop" 命中 "popular"、"a" 命中 "band"。
            parts.append(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])")
        else:
            parts.append(escaped)
    return "(?:" + "|".join(parts) + ")", lookup


_STYLE_RE, _STYLE_LOOKUP = _build_alias_table(STYLE_ALIASES)
_INSTRUMENT_RE, _INSTRUMENT_LOOKUP = _build_alias_table(INSTRUMENT_ALIASES)
_SECTION_RE, _SECTION_LOOKUP = _build_alias_table(SECTION_ALIASES)
_ROLE_SRC = r"(?:主旋律|主奏乐器|主奏|主角|主音|领奏|lead|主唱)"

_CLAUSE_SPLIT_RE = re.compile(
    r"[，,。；;！!？?\n\r]+|(?:然后|接着|并且|另外|同时|顺便|还有|再把|再帮我|再给我|再顺便|，然后)"
)


# ---------------------------------------------------------------------------
# 基础匹配
# ---------------------------------------------------------------------------

def _norm(text: str) -> str:
    """归一化：小写 + 全角空格/标点保留（中文不受影响）。"""
    if not isinstance(text, str):
        return ""
    return text.replace("\u3000", " ").strip().lower()


def _mask(text: str, start: int, end: int) -> str:
    """把 [start, end) 区间替换为等长空格，保持其它位置下标不变。"""
    if start >= end:
        return text
    return text[:start] + " " * (end - start) + text[end:]


def _find_aliases(text: str, pattern: str, lookup: dict[str, str]):
    """按出现顺序返回 [(start, end, id)]。"""
    found = []
    for m in re.finditer(pattern, text):
        token = m.group(0).lower()
        key = lookup.get(token)
        if key:
            found.append((m.start(), m.end(), key))
    return found


def _find_style_matches(text: str) -> list[tuple[int, int, str]]:
    """曲风别名命中 [(start, end, style_id)]，带上下文保护（见 find_styles 说明）。"""
    norm = _norm(text)
    out: list[tuple[int, int, str]] = []
    for start, end, sid in _find_aliases(norm, _STYLE_RE, _STYLE_LOOKUP):
        token = norm[start:end]
        tail = norm[end:end + 3]
        prev = norm[start - 1:start] if start > 0 else ""
        # “国风与融合”是类别名 → 不算 guofeng
        if sid == "guofeng" and token == "国风" and tail.startswith("与融合"):
            continue
        # “温和风格”里的“和风” → 不算 japanese
        if sid == "japanese" and token == "和风" and (prev in ("温", "柔", "暖") or tail.startswith("格")):
            continue
        # “民谣小提琴”是乐器名 → 不算 celtic
        if sid == "celtic" and token == "民谣" and tail.startswith("小提琴"):
            continue
        out.append((start, end, sid))
    return out


def find_styles(text: str) -> list[str]:
    """文本里提到的曲风 id（按出现顺序去重）。"""
    out: list[str] = []
    for _s, _e, sid in _find_style_matches(text):
        if sid not in out:
            out.append(sid)
    return out


def _negated_before(text: str, pos: int, window: int = 6) -> bool:
    """pos 之前（同一子句内）是否出现否定词（不要/别/去掉/不用…）。"""
    prefix = text[max(0, pos - window):pos]
    # 不跨标点：避免“不要鼓，用古筝”里“不要”误伤后面的古筝。
    prefix = re.split(r"[，,。；;！!？?\n]", prefix)[-1]
    return bool(re.search(r"(不要|别要|别用|别加|不用|无需|去掉|不喜欢|除了|不加|别放|不要加)", prefix))


_GU_TAIL_RE = re.compile(r"^[励舞动掌吹起]")


def find_instruments(text: str, skip_negated: bool = True) -> list[tuple[int, int, str]]:
    """文本里提到的乐器 [(start, end, id)]（长词优先；默认跳过被否定的提及）。"""
    norm = _norm(text)
    found = _find_aliases(norm, _INSTRUMENT_RE, _INSTRUMENT_LOOKUP)
    out = []
    for start, end, iid in found:
        if skip_negated and _negated_before(norm, start):
            continue
        # “鼓”单字容易命中“鼓励/鼓舞/鼓掌”，按后一个字排除。
        if norm[start:end] == "鼓" and _GU_TAIL_RE.match(norm[end:end + 1] or ""):
            continue
        out.append((start, end, iid))
    return out


def find_sections(text: str) -> list[str]:
    """文本里提到的段落 id（按出现顺序去重）。"""
    out: list[str] = []
    for _s, _e, sid in _find_aliases(_norm(text), _SECTION_RE, _SECTION_LOOKUP):
        if sid not in out:
            out.append(sid)
    return out


def _inst_display(iid: str, names: dict | None = None) -> str:
    if names and names.get(iid):
        return str(names[iid])
    return INSTRUMENT_NAMES.get(iid, iid)


def _section_display(sid: str) -> str:
    return SECTION_NAMES.get(sid, sid)


# ---------------------------------------------------------------------------
# 数字 / 时长 / 复杂度 / BPM / 标题 / 情绪 解析
# ---------------------------------------------------------------------------

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_or_int(token: str) -> int | None:
    token = token.strip()
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token == "半":
        return 0
    if "十" in token:
        left, _, right = token.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    if len(token) == 1 and token in _CN_DIGITS:
        return _CN_DIGITS[token]
    return None


_NUM_SRC = r"[0-9一二两三四五六七八九十]+"


def _parse_duration(text: str) -> int | None:
    """从文本里解析时长（秒）；支持 30秒 / 60s / 一分钟 / 1分30秒 / 一分半 / 半分钟。"""
    norm = _norm(text)
    # 1分30秒 / 1分半 / 两分半
    m = re.search(rf"({_NUM_SRC})\s*分(?:钟)?\s*({_NUM_SRC})\s*秒", norm)
    if m:
        mins, secs = _cn_or_int(m.group(1)), _cn_or_int(m.group(2))
        if mins is not None and secs is not None:
            return mins * 60 + secs
    if re.search(r"半\s*分钟|半\s*分", norm):
        return 30
    m = re.search(rf"({_NUM_SRC})\s*分(?:钟)?\s*半", norm)
    if m:
        mins = _cn_or_int(m.group(1))
        if mins is not None:
            return mins * 60 + 30
    # 分钟：必须带“分钟”，或“分”后面跟“左右/吧/就行/即可/的/半/标点/结尾”，避免“十分好听”误判。
    m = re.search(rf"({_NUM_SRC})\s*分钟", norm) or re.search(
        rf"({_NUM_SRC})\s*分(?=\s*(?:左右|吧|就行|即可|的|半|[，,。；;！!]|$))", norm
    )
    if m:
        mins = _cn_or_int(m.group(1))
        if mins is not None and mins > 0:
            return mins * 60
    # 秒：60秒 / 60s / 60 sec / 一分钟；注意英文 s 需要边界
    m = re.search(rf"({_NUM_SRC})\s*(?:秒钟|秒|sec(?:onds?)?(?![a-z])|s(?![a-z0-9]))", norm)
    if m:
        secs = _cn_or_int(m.group(1))
        if secs is not None:
            return secs
    return None


def _parse_complexity(text: str) -> str | None:
    norm = _norm(text)
    simple_pos = -1
    standard_pos = -1
    for kw in ["简单", "简洁", "简化", "精简", "入门", "新手", "易上手", "不要太复杂", "别太复杂", "不要复杂", "简单版", "simple"]:
        idx = norm.rfind(kw)
        if idx > simple_pos:
            simple_pos = idx
    for kw in ["标准", "正常", "专业", "完整", "标准版", "standard", "复杂一点", "复杂点", "丰富一点", "进阶"]:
        idx = norm.rfind(kw)
        if idx > standard_pos:
            standard_pos = idx
    if simple_pos < 0 and standard_pos < 0:
        return None
    if simple_pos >= standard_pos:
        return "simple"
    return "standard"


def _parse_bpm(text: str) -> int | None:
    norm = _norm(text)
    m = re.search(r"(?:bpm|速度|节拍|每分钟|tempo)\s*(?:调到|调成|调至|设为|设置为|改成|改为|为|到|用|约|大概|在|保持在)?\s*(\d{2,3})", norm)
    if not m:
        m = re.search(r"(?:每分钟)\s*(\d{2,3})\s*拍", norm)
    if not m:
        m = re.search(r"(\d{2,3})\s*(?:bpm|拍每分钟|拍/分|拍每分)", norm)
    if not m:
        return None
    try:
        value = int(m.group(1))
    except ValueError:
        return None
    return max(50, min(180, value))


_MOOD_PHRASE_RE = re.compile(
    r"(?:情绪|氛围|感觉|心情|情调|基调)(?!\s*走向)\s*(?:想|要|改成|改为|换成|变成|调成|调整成|设定为|设为|调整为|为|是|：|:)?\s*[「《\"“']?"
    r"([^，,。；;！!？?\n」》\"”']{1,24}?)[」》\"”']?(?=[，,。；;！!？?\n]|$)"
)
_MOOD_WANT_RE = re.compile(
    r"(?:要|想要|做成|做一种|来点|来一种)\s*(?:那种|一点)?\s*([^，,。；;！!？?\n]{1,12}?)的(?:感觉|氛围|情绪|味道)"
)


def _clean_mood_value(value: str) -> str:
    value = value.strip().strip("「」《》\"“”'‘’")
    value = re.sub(r"(?:的)?(?:感觉|氛围|情绪|味道)$", "", value)
    value = re.sub(r"(?:一点|一些|点点|点|些|吧|啊|呀|呢|的)+$", "", value)
    return value.strip()


def extract_mood_phrase(text: str) -> str | None:
    """显式“情绪/氛围改成 X”或“要 X 的感觉”里的 X。"""
    norm = _norm(text)
    for regex in (_MOOD_PHRASE_RE, _MOOD_WANT_RE):
        m = regex.search(norm)
        if m:
            value = _clean_mood_value(m.group(1))
            if value and value not in ("一点", "一些", "那样", "这样"):
                return value
    return None


_TITLE_VALUE = r"[《「『\"“'‘]?([^，,。；;！!？?》」』\"”'’\n]{1,24})[》」』\"”'’]?"
_TITLE_RES = [
    re.compile(r"(?:把)?(?:标题|歌名|曲名|名字)\s*(?:改成|改为|换成|定为|设为|变成|叫做|叫)\s*[：:]?\s*" + _TITLE_VALUE),
    re.compile(r"(?:标题|歌名|曲名|名字)\s*(?:就)?(?:叫|取|定为|设为|是)\s*[：:]?\s*" + _TITLE_VALUE),
    re.compile(r"(?:改名为|改名叫|改叫|改名|取名为|取名叫|起名为|起名叫|命名为)\s*[：:]?\s*" + _TITLE_VALUE),
    re.compile(r"(?:以后|之后|现在)?(?:就)?叫\s*[《「『\"“'‘]([^》」』\"”'’\n]{1,24})[》」』\"”'’]"),
]
_TITLE_QUESTION_WORDS = ("什么", "啥", "哪个", "哪一个", "哪些", "多少", "谁", "怎么", "怎样", "如何", "几")


def _clean_title(value: str) -> str:
    value = value.strip().strip("《》「」『』\"“”'‘’")
    value = re.sub(r"(?:吧|好吗|可以吗|行吗|呗|呀|啊|啦)+$", "", value).strip()
    value = re.sub(r"(?:这个|这首歌|这个名字)$", "", value).strip()
    return value


def _is_title_question(value: str) -> bool:
    """“标题是什么/标题叫啥”被标题模式误抓时，按问句处理（不当作 set_title）。"""
    raw = value.strip()
    return any(raw.startswith(w) for w in _TITLE_QUESTION_WORDS) or raw.endswith(("什么", "啥", "吗", "呢"))


def parse_title_command(text: str) -> dict | None:
    """解析标题类指令：{"type":"set_title","value":...} 或 {"type":"new_title"}。"""
    norm = _norm(text)
    # “换一个标题 / 改名”类（先判显式 set_title，再判 new_title）。
    for regex in _TITLE_RES:
        m = regex.search(norm)
        if m:
            value = _clean_title(m.group(1))
            if value and not _is_title_question(value):
                return {"action": {"type": "set_title", "value": value}, "span": (m.start(), m.end())}
    if re.search(
        r"换(?:一个|个|一下|个新的|个新)?(?:标题|歌名|名字|曲名)|"
        r"换标题|换歌名|换名字|标题换(?:一个|个|一下|新的)?|歌名换(?:一个|个)?|"
        r"重新(?:取|想|起|定)(?:一个|个|个新的)?(?:标题|名字|歌名|曲名|名)|"
        r"再(?:想|取|起)(?:一个|个)?(?:标题|名字|歌名|名)|"
        r"(?<!改)改名(?:字|字吧)?(?!叫|为)|改个名(?:字)?|重新命名|换个称呼",
        norm,
    ):
        return {"action": {"type": "new_title"}, "span": None}
    return None


# 新歌参数抽取用的标题模式（不需要“换一个标题”这类修改语义）。
_TITLE_NEW_RE = re.compile(
    r"(?:标题|歌名|曲名|名字)\s*(?:就)?(?:叫|是|为|叫做|定为|设为|改成|改为|换成)?\s*[：:]?\s*[《「『\"“'‘]?([^，,。；;！!？?》」』\"”'’\n]{1,24}?)[》」』\"”'’]?(?=[，,。；;！!？?\n]|$)"
)


def extract_title_from_text(text: str) -> str | None:
    """新歌描述里的标题：标题叫《X》/ 歌名是 X / 叫《X》。"""
    norm = _norm(text)
    # “叫《X》”这种必须带引号，避免“叫我小明”之类误判。
    m = re.search(r"(?:标题|歌名|曲名)\s*(?:就)?(?:叫|是|为|叫做|定为|设为|改成|改为|换成)?\s*[：:]?\s*[《「『\"“'‘]([^》」』\"”'’\n]{1,24})[》」』\"”'’]", norm)
    if m:
        value = _clean_title(m.group(1))
        if value:
            return value
    m = _TITLE_NEW_RE.search(norm)
    if m:
        raw = m.group(0)
        # 没有引号时，要求出现过“标题/歌名/曲名”+“叫/是/为/改成”，避免把“B 段叫副歌”误判。
        if re.search(r"(?:标题|歌名|曲名)\s*(?:就)?(?:叫|是|为|叫做|定为|设为|改成|改为|换成)", raw):
            value = _clean_title(m.group(1))
            if value and not _is_title_question(value) and not re.fullmatch(r"[《「『\"“'‘]?", value):
                return value
    m = re.search(r"叫\s*[《「『\"“'‘]([^》」』\"”'’\n]{1,24})[》」』\"”'’]", norm)
    if m:
        value = _clean_title(m.group(1))
        if value:
            return value
    return None


# ---------------------------------------------------------------------------
# 修改指令解析
# ---------------------------------------------------------------------------

def _split_clauses(message: str) -> list[str]:
    parts = _CLAUSE_SPLIT_RE.split(message or "")
    return [p.strip() for p in parts if p and p.strip()]


def _has_title_value_span(clause: str) -> tuple[str, tuple[int, int] | None]:
    """在本句里找标题指令；返回 (剩余文本, span)。"""
    norm = _norm(clause)
    for regex in _TITLE_RES:
        m = regex.search(norm)
        if m:
            value = _clean_title(m.group(1))
            if value:
                return "", (m.start(), m.end())
    return norm, None


def _find_replace_matches(text: str):
    """在（已屏蔽标题/情绪的）文本里找“替换”类指令。

    返回 [{"kind": "replace"|"replace_lead", ...action..., "span": (s,e)}] 与剩余文本。
    所有模式里的乐器都要求是已知乐器；未知乐器留给 unresolved 做友好提示。
    """
    inst = _INSTRUMENT_RE
    role = _ROLE_SRC
    work = text
    results: list[dict] = []

    def add_action(action: dict, start: int, end: int):
        results.append({"action": action, "span": (start, end)})
        nonlocal work

    def _iid(token: str) -> str | None:
        return _INSTRUMENT_LOOKUP.get(token.lower())

    # 1) 用 Y 代替 / 替换 X
    pat_use = re.compile(rf"用\s*(?P<to>{inst}|{role})\s*(?:来|去)?\s*(?:代替|替代|取代|替换|换掉|换下)\s*(?P<from>{inst}|{role})")
    for m in pat_use.finditer(work):
        to_tok, from_tok = m.group("to"), m.group("from")
        to_id, from_id = _iid(to_tok), _iid(from_tok)
        from_is_role = re.fullmatch(role, from_tok) is not None
        to_is_role = re.fullmatch(role, to_tok) is not None
        if to_is_role:
            continue
        if from_is_role:
            action = {"type": "replace_lead", "instrument_id": to_id}
        elif from_id and to_id:
            if from_id == to_id:
                continue
            action = {"type": "replace_instrument", "from": from_id, "to": to_id}
        else:
            continue
        add_action(action, m.start(), m.end())
    work = _mask_spans(work, [r["span"] for r in results])

    # 2) 主旋律/主奏 (换成/改成/改用/用) Y
    pat_lead = re.compile(
        rf"(?:主旋律|主奏乐器|主奏|主角|主音|领奏)\s*(?:乐器)?\s*(?:换成|改成|改为|改用|换为|用|由|交给|让|选|定为)\s*(?P<to>{inst})"
    )
    new_results: list[dict] = []
    for m in pat_lead.finditer(work):
        to_id = _iid(m.group("to"))
        if to_id:
            new_results.append({"action": {"type": "replace_lead", "instrument_id": to_id}, "span": (m.start(), m.end())})
    work = _mask_spans(work, [r["span"] for r in new_results])
    results.extend(new_results)

    # 3) 把 X 换成 Y / X 换成 Y / 把 X 替换成 Y
    pat_from_to = re.compile(
        rf"把?\s*(?P<from>{inst}|{role})\s*(?:给|来)?\s*(?:换成|换为|换作|替换成|替换为|替换掉|替换|改成|改为|改换为|变成)\s*(?P<to>{inst}|{role})"
    )
    new_results = []
    for m in pat_from_to.finditer(work):
        from_tok, to_tok = m.group("from"), m.group("to")
        from_id, to_id = _iid(from_tok), _iid(to_tok)
        from_is_role = re.fullmatch(role, from_tok) is not None
        to_is_role = re.fullmatch(role, to_tok) is not None
        if from_is_role and to_id:
            action = {"type": "replace_lead", "instrument_id": to_id}
        elif from_id and to_id and not to_is_role:
            if from_id == to_id:
                continue
            action = {"type": "replace_instrument", "from": from_id, "to": to_id}
        else:
            continue
        new_results.append({"action": action, "span": (m.start(), m.end())})
    work = _mask_spans(work, [r["span"] for r in new_results])
    results.extend(new_results)

    # 4) Y 来做主奏 / Y 当主旋律 / 主奏用 Y
    pat_to_lead = re.compile(
        rf"(?P<to>{inst})\s*(?:来|去)?\s*(?:当|做|担任|作为|当?作)\s*(?:主旋律|主奏|主角|主音|领奏)"
    )
    new_results = []
    for m in pat_to_lead.finditer(work):
        to_id = _iid(m.group("to"))
        if to_id:
            new_results.append({"action": {"type": "replace_lead", "instrument_id": to_id}, "span": (m.start(), m.end())})
    work = _mask_spans(work, [r["span"] for r in new_results])
    results.extend(new_results)

    # 5) 换成 Y 主奏 / 换成 Y 来主奏
    pat_change_to_lead = re.compile(
        rf"(?:换成|改成|改为|改用|换为|选)\s*(?P<to>{inst})\s*(?:来|去)?\s*(?:主奏|做主奏|当主奏|担任主奏|做主角|主旋律|领奏)"
    )
    new_results = []
    for m in pat_change_to_lead.finditer(work):
        to_id = _iid(m.group("to"))
        if to_id:
            new_results.append({"action": {"type": "replace_lead", "instrument_id": to_id}, "span": (m.start(), m.end())})
    work = _mask_spans(work, [r["span"] for r in new_results])
    results.extend(new_results)

    return results, work


def _mask_spans(text: str, spans: list[tuple[int, int]]) -> str:
    if not spans:
        return text
    # 按起点从后往前屏蔽，保证下标不变。
    chars = list(text)
    for start, end in sorted(spans, key=lambda s: s[0], reverse=True):
        if start < 0 or end > len(chars) or start >= end:
            continue
        chars[start:end] = [" "] * (end - start)
    return "".join(chars)


def _find_bare_replace_lead(text: str):
    """“换成 Y / 改用 Y”（无 from）→ replace_lead；Y 不能当主旋律时返回 note。"""
    inst = _INSTRUMENT_RE
    work = text
    actions: list[dict] = []
    notes: list[str] = []
    pattern = re.compile(rf"(?:换成|改成|改为|改用|换为|换作)\s*(?:用|以)?\s*(?P<to>{inst})")
    matches = list(pattern.finditer(work))
    spans = []
    for m in matches:
        to_id = _INSTRUMENT_LOOKUP.get(m.group("to").lower())
        if not to_id:
            continue
        spans.append((m.start(), m.end()))
        if to_id in LEAD_CAPABLE:
            actions.append({"type": "replace_lead", "instrument_id": to_id})
        else:
            notes.append(
                f"「{INSTRUMENT_NAMES.get(to_id, to_id)}」不能当主旋律；想加它可以说“加一把{INSTRUMENT_NAMES.get(to_id, to_id)}”，"
                f"想换掉某件乐器可以说“把竖琴换成{INSTRUMENT_NAMES.get(to_id, to_id)}”"
            )
    return actions, notes, _mask_spans(work, spans)


def _find_clause_instruments_op(work: str):
    """在剩余文本里识别 去掉/加入 类乐器操作。

    返回 (actions, notes, remaining_text)。
    """
    remove_kw = re.compile(r"去掉|删掉|删去|删除|删了|移除|拿掉|砍掉|撤掉|换掉|换下|不要|不用|别要|别加|别用|不加|无需|不要加")
    add_kw = re.compile(
        r"再加|加入|加上|加进|加进来|加一个|加一把|加个|加点|加一些|加只|增加|添加|添上|添一个|添一把|添个|配上|配一个|配一把|配个|补一个|补一把|补个|"
        r"来(?:一个|一把|个|点|一些|只)|想要(?:一个|一把|个)?|我要(?:一个|一把|个)?|要(?:一个|一把|个)|加"
    )
    inst_matches = [
        (m.start(), m.end(), _INSTRUMENT_LOOKUP.get(m.group(0).lower()))
        for m in re.finditer(_INSTRUMENT_RE, work)
    ]
    inst_matches = [(s, e, i) for s, e, i in inst_matches if i]

    actions: list[dict] = []
    notes: list[str] = []
    consumed: list[tuple[int, int]] = []

    def has_kw_near(keyword_re: re.Pattern, start: int, end: int, before: int, after: int) -> bool:
        left = work[max(0, start - before):start]
        right = work[end:min(len(work), end + after)]
        return bool(keyword_re.search(left) or keyword_re.search(right))

    # 先处理“去掉”，避免“不要竖琴”被当成加入。
    removed_spans = []
    for start, end, iid in inst_matches:
        if has_kw_near(remove_kw, start, end, 10, 14):
            actions.append({"type": "remove_instrument", "instrument_id": iid})
            removed_spans.append((start, end))
    work_after_remove = _mask_spans(work, removed_spans)
    consumed.extend(removed_spans)

    # 再处理“加入”
    add_spans = []
    for m in re.finditer(_INSTRUMENT_RE, work_after_remove):
        iid = _INSTRUMENT_LOOKUP.get(m.group(0).lower())
        if not iid:
            continue
        start, end = m.start(), m.end()
        if has_kw_near(add_kw, start, end, 10, 16):
            actions.append({"type": "add_instrument", "instrument_id": iid})
            add_spans.append((start, end))
    work_after_add = _mask_spans(work_after_remove, add_spans)
    consumed.extend(add_spans)
    return actions, notes, work_after_add


def _detect_energy(work: str):
    """能量/活泼度修改。返回 (targets, delta, direction, matched_text)。"""
    norm = work
    up_hit = None
    down_hit = None
    for kw in sorted(ENERGY_UP, key=len, reverse=True):
        if kw in norm:
            up_hit = kw
            break
    for kw in sorted(ENERGY_DOWN, key=len, reverse=True):
        if kw in norm:
            down_hit = kw
            break
    # 没有候选就直接返回。
    if up_hit is None and down_hit is None:
        # 兜底：能量 + 高/低 的分开说法（如“能量再高一点”“能量稍微低一点”）
        if re.search(r"能量.{0,3}(高|强|足|满|起来)", norm):
            up_hit = "能量更高"
        elif re.search(r"(降低|收|压|低).{0,2}能量|能量.{0,3}(低|弱|收|降)", norm):
            down_hit = "能量更低"
    if up_hit is None and down_hit is None:
        return [], 0, None, None
    # 同时出现时以更靠后的那个为准（“先激烈一点，还是温柔一点吧”）。
    if up_hit is not None and down_hit is not None:
        if norm.rfind(down_hit) > norm.rfind(up_hit):
            up_hit = None
        else:
            down_hit = None
    direction = "up" if up_hit is not None else "down"
    delta = 0.12 if direction == "up" else -0.12
    if re.search(r"很多|大幅|明显|非常多|好多|再强|更强烈|拉满|极致", norm):
        delta = 0.2 if direction == "up" else -0.2
    elif re.search(r"一点点|稍微|稍稍|微微", norm):
        delta = 0.08 if direction == "up" else -0.08
    delta = max(-0.35, min(0.35, round(delta, 2)))
    return [], delta, direction, (up_hit or down_hit)


def _detect_bpm(work: str, project: dict | None):
    """速度修改。返回 (bpm_value|None, direction, matched_text)。"""
    norm = work
    explicit = _parse_bpm(norm)
    if explicit is not None:
        return explicit, None, f"{explicit} BPM"
    up = False
    down = False
    fast_src = r"(?:加快|提速|加速|(?<![欢愉轻爽])快一点|(?<![欢愉轻爽])快一些|(?<![欢愉轻爽])快点|(?<![欢愉轻爽])快些|更快|再快|快很多|节奏快|速度快|速度调快|节奏调快|节奏更快|速度更快|稍微快|快一丢丢)"
    slow_src = r"(?:放慢|减速|慢一点|慢一些|慢点|慢些|更慢|再慢|慢很多|慢下来|拖慢|节奏慢|速度慢|速度调慢|节奏调慢|节奏更慢|速度更慢|稍微慢|慢一丢丢)"
    if re.search(fast_src, norm):
        up = True
    if re.search(slow_src, norm):
        down = True
    if not up and not down:
        return None, None, None
    if up and down:
        # 以靠后的为准
        up_pos = max((m.start() for m in re.finditer(fast_src, norm)), default=-1)
        down_pos = max((m.start() for m in re.finditer(slow_src, norm)), default=-1)
        if down_pos > up_pos:
            up = False
        else:
            down = False
    direction = "up" if up else "down"
    step = 8
    if re.search(r"很多|大幅|明显|好多", norm):
        step = 16
    elif re.search(r"一点点|稍微|稍稍", norm):
        step = 4
    base = 96
    if isinstance(project, dict):
        try:
            base = int(project.get("bpm") or 96)
        except (TypeError, ValueError):
            base = 96
    value = max(50, min(180, base + step if direction == "up" else base - step))
    return value, direction, ("加快" if direction == "up" else "放慢")


def _detect_complexity(work: str):
    norm = work
    simple = re.search(r"简单|简洁|简约|精简|简化|入门|新手|不要太复杂|别太复杂|不要那么复杂|不要复杂|简单版|简单模式|不要太满", norm)
    standard = re.search(r"标准|正常|专业|完整|进阶|复杂一点|复杂点|丰富一点|标准版|标准模式|恢复标准|改回标准", norm)
    if not simple and not standard:
        return None
    if simple and standard:
        return "simple" if simple.start() > standard.start() else "standard"
    return "simple" if simple else "standard"


def _detect_mood_modifier(work: str, project: dict | None):
    """“更忧伤一点”这种情绪修饰；返回 (new_mood, matched) 或 (None, None)。"""
    norm = work
    for word in sorted(MOOD_MODIFIERS, key=len, reverse=True):
        if re.search(rf"更{word}|再{word}|{word}一点|{word}一些|{word}点|{word}些", norm):
            # 能量词优先（活泼/欢快/热烈/动感/热血等由能量检测处理）。
            if word in ("活泼", "欢快", "热烈", "动感", "热血", "激昂"):
                continue
            current = ""
            if isinstance(project, dict):
                current = str(project.get("mood") or "").strip()
            parts = [p.strip() for p in re.split(r"[、,，/|]+", current) if p.strip()]
            if word not in parts:
                parts.append(word)
            return "、".join(parts), word
    return None, None


def _detect_style_change(work: str):
    """用户想换曲风：修改动作不支持，返回 notes 提示。"""
    norm = work
    if not re.search(r"曲风|风格|流派|genre", norm):
        return None
    styles = find_styles(norm)
    if not styles:
        return None
    if re.search(r"换成|改成|改为|换为|变成|换|改用|转成|转", norm):
        target_id = styles[-1]
        target = STYLE_NAMES.get(target_id, target_id)
        return (
            f"暂不支持直接给已有作品换曲风：换曲风相当于重写一首，建议用「{target}」另起一首新歌"
            f"（在制作台选「{target}」重新生成，或对我说「用{target}做一首 60 秒的歌」）；"
            "当前作品可以继续改配器、速度、段落能量、情绪和标题。"
        )
    return None


def _detect_generate_verbs(work: str):
    """重新生成/重做类动词。返回 (verb, matched)。"""
    norm = work
    patterns = [
        "重新生成", "重新做", "重新编曲", "重新作曲", "重新写", "重新来", "重新制作", "重新配器",
        "重新编", "重做", "重来", "再来一遍", "再来一次", "再生成", "再编", "重编", "重写", "重制",
        "换一版", "换个版本", "换一版编曲", "换一种编曲", "重新出一版", "重新弄", "再弄一遍",
        "换一种感觉", "换个感觉", "换种感觉", "换一种味道", "换个味道", "全部重来", "重来一遍",
    ]
    for kw in sorted(patterns, key=len, reverse=True):
        if kw in norm:
            return kw
    return None


def _detect_unsupported_style_swap(text: str) -> str | None:
    return _detect_style_change(text)


def _parse_clause(clause: str, project: dict | None, names: dict | None, result: dict):
    """解析单个子句，把动作/摘要片段追加到 result。返回该子句是否被理解。"""
    actions: list[dict] = result["actions"]
    summary_parts: list[str] = result["summary_parts"]
    notes: list[str] = result["notes"]
    original = _norm(clause)
    if not original:
        return True
    before_count = len(actions) + len(summary_parts)
    understood = False

    # 0) 标题指令
    title_cmd = parse_title_command(original)
    if title_cmd:
        action = title_cmd["action"]
        actions.append(action)
        if action["type"] == "set_title":
            summary_parts.append(f"标题改成《{action['value']}》")
        else:
            summary_parts.append("换一个标题")
        result["title_span_done"] = True
        # 标题文本本身不再参与后续检测：只保留标题指令之外的文本。
        span = title_cmd.get("span")
        work = _mask_spans(original, [span]) if span else original
        # new_title 没有 span：若句子只有标题指令，则直接结束。
        if span is None:
            residue = re.sub(
                r"换(?:一个|个|一下|个新的|个新)?(?:标题|歌名|名字|曲名)|换标题|换歌名|换名字|标题换(?:一个|个|一下|新的)?|"
                r"重新(?:取|想|起|定)(?:一个|个|个新的)?(?:标题|名字|歌名|曲名)|再(?:想|取|起)(?:一个|个)?(?:标题|名字|歌名)|"
                r"(?<!改)改名(?:字|字吧)?(?!叫|为)|改个名(?:字)?|重新命名|换个称呼|吧|一下|吧",
                "",
                original,
            )
            residue = residue.strip(" ，,。；;！!？?")
            if not residue:
                return True
            work = original
        understood = True
    else:
        work = original

    # 1) 情绪短语（“情绪改成 X” / “要 X 的感觉”）
    mood_phrase = extract_mood_phrase(work)
    if mood_phrase:
        # 用原句重新定位 span 进行屏蔽（保证不误伤“更忧伤”检测）
        m = _MOOD_PHRASE_RE.search(work) or _MOOD_WANT_RE.search(work)
        if m:
            actions.append({"type": "set_mood", "value": mood_phrase})
            summary_parts.append(f"把情绪改成「{mood_phrase}」")
            understood = True
            work = _mask_spans(work, [(m.start(), m.end())])

    # 2) 替换类
    replace_matches, work = _find_replace_matches(work)
    for item in replace_matches:
        action = item["action"]
        actions.append(action)
        if action["type"] == "replace_instrument":
            summary_parts.append(
                f"把{_inst_display(action['from'], names)}换成{_inst_display(action['to'], names)}"
            )
        else:
            summary_parts.append(f"主旋律换成{_inst_display(action['instrument_id'], names)}")
        understood = True

    # 3) 去掉 / 加入
    inst_ops, inst_notes, work = _find_clause_instruments_op(work)
    for action in inst_ops:
        actions.append(action)
        name = _inst_display(action["instrument_id"], names)
        if action["type"] == "add_instrument":
            summary_parts.append(f"加入{name}")
        else:
            summary_parts.append(f"去掉{name}")
        understood = True
    notes.extend(inst_notes)

    # 4) 裸“换成 Y”→ 主旋律
    bare_lead, bare_notes, work = _find_bare_replace_lead(work)
    for action in bare_lead:
        actions.append(action)
        summary_parts.append(f"主旋律换成{_inst_display(action['instrument_id'], names)}")
        understood = True
    notes.extend(bare_notes)

    # 5) 能量
    _ignored, delta, direction, energy_kw = _detect_energy(work)
    energy_text = ""
    if direction:
        sections = find_sections(work)
        if "all" in sections:
            sections = []
            explicit_all = True
        else:
            explicit_all = False
        if not sections:
            # 没指定段落 → 整首（6 段都调）
            target_sections = list(SECTIONS)
            energy_text = "把整首改得更有活力" if direction == "up" else "把整首收得更温柔"
        else:
            target_sections = [s for s in sections if s in SECTIONS]
            energy_text = (
                "把 " + "、".join(_section_display(s) for s in target_sections) + "改得更活泼"
                if direction == "up"
                else "把 " + "、".join(_section_display(s) for s in target_sections) + "改得更温柔"
            )
        if target_sections:
            for sid in target_sections:
                actions.append({"type": "set_energy", "section": sid, "delta": delta})
            summary_parts.append(energy_text)
            understood = True
            # 屏蔽能量词，避免“快/慢”“情绪”等被二次识别
            if energy_kw:
                work = work.replace(energy_kw, " " * len(energy_kw))

    # 6) BPM
    bpm_value, bpm_dir, bpm_kw = _detect_bpm(work, project)
    if bpm_value is not None:
        actions.append({"type": "set_bpm", "value": bpm_value})
        if bpm_dir == "up":
            summary_parts.append(f"节奏加快到 {bpm_value} BPM")
        elif bpm_dir == "down":
            summary_parts.append(f"节奏放慢到 {bpm_value} BPM")
        else:
            summary_parts.append(f"速度调到 {bpm_value} BPM")
        understood = True
        # 屏蔽速度相关词，避免“快/慢”等干扰
        for kw in [r"(?:bpm|速度|节拍|每分钟|tempo)\s*(?:调到|调成|调至|设为|设置为|改成|改为|为|到|用|约|大概|在|保持在)?\s*\d{2,3}", r"\d{2,3}\s*(?:bpm|拍每分钟|拍/分|拍每分)", "加快", "提速", "加速", "放慢", "减速", "快一点", "快一些", "快点", "快些", "更快", "再快", "慢一点", "慢一些", "慢点", "慢些", "更慢", "再慢", "慢下来", "拖慢", "节奏快", "节奏慢", "速度快", "速度慢"]:
            work = re.sub(kw, lambda m: " " * len(m.group(0)), work)

    # 7) 编排复杂度
    complexity = _detect_complexity(work)
    if complexity:
        actions.append({"type": "set_complexity", "value": complexity})
        summary_parts.append("把编配改成简单版" if complexity == "simple" else "把编配改成标准版")
        understood = True
        work = re.sub(r"简单|简洁|简约|精简|简化|入门|新手|不要太复杂|别太复杂|不要那么复杂|不要复杂|简单版|简单模式|不要太满|标准|正常|专业|完整|进阶|复杂一点|复杂点|丰富一点|标准版|标准模式|恢复标准|改回标准", lambda m: " " * len(m.group(0)), work)

    # 7.5) “修复一下 / 校验一下” → fix_issues
    if re.search(r"修复|修正一下|修正问题|校验一下|检查一下|检查乐理|查一下问题|看看有没有问题|消除问题|修一下", work):
        actions.append({"type": "fix_issues"})
        summary_parts.append("把校验发现的小问题修掉")
        understood = True
        work = re.sub(r"修复|修正一下|修正问题|校验一下|检查一下|检查乐理|查一下问题|看看有没有问题|消除问题|修一下", lambda m: " " * len(m.group(0)), work)

    # 8) 情绪修饰：“更忧伤一点”
    new_mood, mood_kw = _detect_mood_modifier(work, project)
    if new_mood and mood_kw:
        actions.append({"type": "set_mood", "value": new_mood})
        summary_parts.append(f"让情绪更{mood_kw}一点")
        understood = True
        work = re.sub(rf"[更再]?{mood_kw}(?:一点|一些|点|些)?", lambda m: " " * len(m.group(0)), work)

    # 9) 重新生成
    regen_verb = _detect_generate_verbs(work)
    if regen_verb:
        sections = find_sections(work)
        if "all" in sections or not sections:
            actions.append({"type": "regenerate_all"})
            summary_parts.append("把整首重新编曲")
        else:
            for sid in sections:
                if sid in SECTIONS:
                    actions.append({"type": "regenerate_section", "section": sid})
            valid = [s for s in sections if s in SECTIONS]
            if valid:
                summary_parts.append("重新生成 " + "、".join(_section_display(s) for s in valid))
            else:
                actions.append({"type": "regenerate_all"})
                summary_parts.append("把整首重新编曲")
        understood = True
        work = work.replace(regen_verb, " " * len(regen_verb))

    # 10) 换曲风（不支持，给 note）
    style_note = _detect_unsupported_style_swap(original)
    if style_note:
        notes.append(style_note)

    if understood or len(actions) + len(summary_parts) > before_count:
        return True
    # 没有识别到任何修改：只有“换曲风”提示也算响应过，交给上层决定是否给友好提示。
    if style_note:
        return False
    return False


_POLITE_RE = re.compile(
    r"请|帮我|帮忙|麻烦|可以|能不能|能|给我|我想|我要|想要|想|让|把|一下|吧|了|的|啊|呀|呢|好吗|谢谢|嗯|好|好的|那|就|再|先|"
    r"稍微|一点|一些|一点点|试试|试一下|看看|改改|调整|调整一下|重新|再来|这样|一下下|应该|觉得|听起来|感觉|听|来|弄|搞|做|改|让|它|这首歌|歌曲|作品|"
    r"重新渲染|再渲染|渲染|重新导出|重新打包|导出|打包|重新校验|校验|检查|保存|重新保存|更新|"
    r"[\s，,。；;！!？?：:、\"“”'‘’《》「」]"
)


def _is_meaningful_residue(text: str) -> bool:
    stripped = _POLITE_RE.sub("", text or "")
    return len(stripped) >= 2


def parse_intent(message: str, project: dict | None = None, names: dict | None = None) -> dict:
    """把中文修改指令解析为 actions + 中文 summary。

    参数：
        message: 用户输入。
        project: 当前工程（用于 set_bpm 基准、情绪叠加、判断现有乐器）；可为 None。
        names: 可选的 乐器 id→中文名 映射（来自 knowledge）。
    返回：
        {"actions": [...], "summary": str, "unresolved": [str], "notes": [str], "understood": bool}
    """
    result: dict = {"actions": [], "summary_parts": [], "notes": [], "title_span_done": False}
    text = message if isinstance(message, str) else ""
    clauses = _split_clauses(text)
    unresolved: list[str] = []
    if not clauses:
        return {"actions": [], "summary": "", "unresolved": [], "notes": [], "understood": False}
    for clause in clauses:
        before = len(result["actions"]) + len(result["summary_parts"])
        ok = _parse_clause(clause, project, names, result)
        after = len(result["actions"]) + len(result["summary_parts"])
        if not ok and after == before and _is_meaningful_residue(clause):
            unresolved.append(clause)

    # 去重（保留顺序）
    seen = set()
    actions: list[dict] = []
    for action in result["actions"]:
        key = repr(sorted(action.items()))
        if key in seen:
            continue
        seen.add(key)
        actions.append(action)

    # 摘要去重（全局能量会生成 6 个 action，但只写一句摘要）
    summary_parts: list[str] = []
    for part in result["summary_parts"]:
        if part not in summary_parts:
            summary_parts.append(part)
    notes: list[str] = []
    for note in result["notes"]:
        if note and note not in notes:
            notes.append(note)
    if actions and not summary_parts:
        summary_parts = [summary_for_actions(actions, names)]

    return {
        "actions": actions,
        "summary": "；".join(summary_parts),
        "unresolved": unresolved,
        "notes": notes,
        "understood": bool(actions),
    }


def summary_for_actions(actions: list[dict], names: dict | None = None) -> str:
    """根据 actions 生成中文摘要（revision 事件 / 历史兜底用）。"""
    parts: list[str] = []
    for action in actions or []:
        if not isinstance(action, dict):
            continue
        t = action.get("type")
        if t == "fix_issues":
            continue
        if t == "set_bpm":
            parts.append(f"速度调到 {action.get('value')} BPM")
        elif t == "set_energy":
            delta = float(action.get("delta") or 0)
            sec = action.get("section") or ""
            target = "整首" if sec in ("all", "") else _section_display(str(sec))
            parts.append(f"{target}改得更有活力" if delta >= 0 else f"{target}改得更温柔")
        elif t == "add_instrument":
            parts.append(f"加入{_inst_display(str(action.get('instrument_id')), names)}")
        elif t == "remove_instrument":
            parts.append(f"去掉{_inst_display(str(action.get('instrument_id')), names)}")
        elif t == "replace_instrument":
            parts.append(
                f"把{_inst_display(str(action.get('from')), names)}换成{_inst_display(str(action.get('to')), names)}"
            )
        elif t == "replace_lead":
            parts.append(f"主旋律换成{_inst_display(str(action.get('instrument_id')), names)}")
        elif t == "regenerate_section":
            parts.append(f"重新生成 {_section_display(str(action.get('section')))}")
        elif t == "regenerate_all":
            parts.append("把整首重新编曲")
        elif t == "new_title":
            parts.append("换一个标题")
        elif t == "set_title":
            parts.append(f"标题改成《{action.get('value')}》")
        elif t == "set_mood":
            parts.append(f"把情绪改成「{action.get('value')}」")
        elif t == "set_complexity":
            parts.append("把编配改成简单版" if action.get("value") == "simple" else "把编配改成标准版")
        else:
            parts.append(str(t))
    # 相邻重复合并
    merged: list[str] = []
    for part in parts:
        if part not in merged:
            merged.append(part)
    return "；".join(merged)


# ---------------------------------------------------------------------------
# 新歌参数抽取 / 知识问答判定
# ---------------------------------------------------------------------------

def _negative_mood_before(norm: str, pos: int) -> bool:
    prefix = norm[max(0, pos - 6):pos]
    return bool(re.search(r"不要|别|不那么|不太|不用|少一点|去掉", prefix))


_COMMON_MOOD_RE = _build_alias_table({w: [w, w] for w in COMMON_MOOD_WORDS})[0]


def extract_mood_words(text: str) -> list[str]:
    """抽取文本中的情绪/画面词（长词优先、去重、跳过否定）。"""
    norm = _norm(text)
    # 先屏蔽曲风词，避免“中世纪/古典/治愈钢琴/史诗管弦”等被当成情绪词。
    style_spans = [(s, e) for s, e, _sid in _find_style_matches(norm)]
    work = _mask_spans(norm, style_spans)
    out: list[str] = []
    for m in re.finditer(_COMMON_MOOD_RE, work):
        word = m.group(0)
        if _negative_mood_before(work, m.start()):
            continue
        if word not in out:
            out.append(word)
    return out


# ---------------------------------------------------------------------------
# v1.2 进阶设定：调式 / 调号 / 拍号 / 情绪走向（从消息里可选解析；UI 以 params 为主）
# ---------------------------------------------------------------------------

# 调式词（长词/具体词优先，避免“和声小调”被“小调”、“弗里吉亚属”被“弗里吉亚”截胡）
_MODE_WORD_LIST: list[tuple[str, list[str]]] = [
    ("phrygian_dominant", ["弗里吉亚属调式", "弗里吉亚属", "phrygian_dominant", "phrygian dominant", "hijaz"]),
    ("harmonic_minor", ["和声小调", "harmonic_minor", "harmonic minor"]),
    ("dorian", ["多利亚调式", "多利亚", "dorian"]),
    ("phrygian", ["弗里吉亚调式", "弗里吉亚", "phrygian"]),
    ("lydian", ["利底亚调式", "利底亚", "lydian"]),
    ("mixolydian", ["混合利底亚调式", "混合利底亚", "mixolydian"]),
    ("locrian", ["洛克里亚调式", "洛克里亚", "locrian"]),
    ("minor", ["自然小调", "爱奥尼亚", "小调", "aeolian", "minor"]),
    ("major", ["伊奥尼亚", "大调", "ionian", "major"]),
]

# 情绪走向词（长词优先；支持中文箭头与 -> 写法）
_ARC_WORD_LIST: list[tuple[str, list[str]]] = [
    ("calm_to_burst", ["安静→爆发", "安静->爆发", "安静到爆发", "安静爆发", "先抑后扬", "低开高走", "calm_to_burst"]),
    ("rise", ["平淡→渐燃", "平淡->渐燃", "平淡到渐燃", "渐燃", "逐渐升温", "越来越燃", "层层递进", "rise"]),
    ("sad_to_relief", ["忧伤→释然", "忧伤->释然", "忧伤到释然", "释然", "转暖升华", "sad_to_relief"]),
    ("happy_to_soft", ["欢快→温柔", "欢快->温柔", "欢快温柔", "先热后柔", "happy_to_soft"]),
    ("intense_to_calm", ["热烈→平静", "热烈->平静", "热烈到平静", "由热转静", "intense_to_calm"]),
    ("steady", ["平稳推进", "平稳", "steady"]),
]

_FLAT_TO_SHARP = {"C": "B", "D": "C#", "E": "D#", "F": "E", "G": "F#", "A": "G#", "B": "A#"}

_KEY_TAIL_CN = "大调|小调|多利亚调式|多利亚|弗里吉亚属|弗里吉亚|利底亚|混合利底亚|洛克里亚|和声小调|自然小调|调式|调(?!性)"
_KEY_TAIL_EN = "major|minor|dorian|phrygian_dominant|phrygian dominant|phrygian|lydian|mixolydian|locrian|harmonic_minor|harmonic minor"
_KEY_RE = re.compile(
    rf"(?<![a-z0-9])([a-g]#?)\s*(?=(?:{_KEY_TAIL_CN})|(?:{_KEY_TAIL_EN})(?![a-z]))"
)
_METER_RE = re.compile(r"(?<![0-9])(3/4|4/4|6/8)(?![0-9])")


def _find_alias_span(text: str, alias: str) -> int:
    """在归一化文本里找别名的位置；纯英文别名要求词边界。找不到返回 -1。"""
    alias = alias.lower()
    if not alias:
        return -1
    if re.search(r"[a-z]", alias) and re.fullmatch(r"[a-z0-9 _'\-]+", alias):
        m = re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", text)
        return m.start() if m else -1
    return text.find(alias)


def _pick_mode(text: str) -> str | None:
    norm = _norm(text)
    best: tuple[int, int, str] | None = None
    for mode_id, aliases in _MODE_WORD_LIST:
        for alias in aliases:
            pos = _find_alias_span(norm, alias)
            if pos < 0:
                continue
            cand = (pos, -len(alias), mode_id)
            if best is None or cand < best:
                best = cand
    return best[2] if best else None


def _pick_arc(text: str) -> str | None:
    norm = _norm(text).replace("->", "→").replace("—>", "→").replace("–>", "→")
    best: tuple[int, int, str] | None = None
    for arc_id, aliases in _ARC_WORD_LIST:
        for alias in aliases:
            pos = _find_alias_span(norm, alias)
            if pos < 0:
                continue
            cand = (pos, -len(alias), arc_id)
            if best is None or cand < best:
                best = cand
    return best[2] if best else None


def _pick_key(text: str) -> str | None:
    norm = _norm(text).replace("／", "/")
    m = _KEY_RE.search(norm)
    if not m:
        return None
    letter = m.group(1)[0].upper()
    has_sharp = m.group(1).endswith("#")
    start = m.start(1)
    prev = norm[start - 1:start] if start > 0 else ""
    if prev == "降" and not has_sharp:
        return _FLAT_TO_SHARP.get(letter)
    tonic = letter + ("#" if has_sharp else "")
    if prev == "升" and not has_sharp:
        tonic = letter + "#"
    return tonic


def _pick_meter(text: str) -> str | None:
    norm = _norm(text).replace("／", "/")
    m = _METER_RE.search(norm)
    if m:
        return m.group(1)
    for word, value in (("三四拍", "3/4"), ("四四拍", "4/4"), ("六八拍", "6/8"), ("三拍子", "3/4")):
        if word in norm:
            return value
    return None


def extract_advanced_params(message: str) -> dict:
    """从新歌描述里抽取 key/mode/meter/emotion_arc（可选；只包含识别到的键）。"""
    text = message if isinstance(message, str) else ""
    out: dict = {}
    key = _pick_key(text)
    if key:
        out["key"] = key
    mode = _pick_mode(text)
    if mode:
        out["mode"] = mode
    meter = _pick_meter(text)
    if meter:
        out["meter"] = meter
    arc = _pick_arc(text)
    if arc:
        out["emotion_arc"] = arc
    return out


def extract_song_params(message: str) -> dict:
    """从新歌描述里抽出可合并进 params 的字段（只包含识别到的键）。"""
    text = message if isinstance(message, str) else ""
    norm = _norm(text)
    out: dict = {}
    style_matches = _find_style_matches(text)
    styles = []
    for _s, _e, sid in style_matches:
        if sid not in styles:
            styles.append(sid)
    if styles:
        out["style_id"] = styles[-1]
    # 乐器：跳过落在曲风名里的词（如“治愈钢琴”里的“钢琴”、“古筝”不会误伤），保留真正的乐器提及。
    style_spans = [(s, e) for s, e, _sid in style_matches]
    insts = [
        (s, e, iid)
        for s, e, iid in find_instruments(text)
        if not any(not (e <= a or s >= b) for a, b in style_spans)
    ]
    if insts:
        seen = set()
        ids = []
        for _s, _e, iid in insts:
            if iid not in seen:
                seen.add(iid)
                ids.append(iid)
        out["instruments"] = ids
    duration = _parse_duration(text)
    if duration is not None:
        out["duration_seconds"] = max(15, min(180, duration))
    complexity = _parse_complexity(text)
    if complexity:
        out["complexity"] = complexity
    bpm = _parse_bpm(text)
    if bpm is not None:
        out["bpm"] = bpm
    title = extract_title_from_text(text)
    if title:
        out["title"] = title
    mood_phrase = extract_mood_phrase(text)
    moods: list[str] = []
    if mood_phrase:
        moods.append(mood_phrase)
    for word in extract_mood_words(text):
        if word not in moods and not any(word in existing for existing in moods):
            moods.append(word)
    if moods:
        out["mood"] = "、".join(moods)
    # v1.2 进阶设定（若消息里明确提到）
    out.update(extract_advanced_params(text))
    return out


def has_creation_intent(message: str) -> bool:
    """用户是否在明确要求“做一首新歌”。"""
    norm = _norm(message)
    if not norm:
        return False
    if _CREATE_REQUEST_RE.search(norm):
        return True
    # 裸“生成/创作/作曲/编曲”也算生成意图（除非带明显问句）。
    if _BARE_CREATE_RE.search(norm) and not _QUESTION_RE.search(norm):
        return True
    return False


def has_modification_intent(message: str) -> bool:
    """用户是否在要求修改已有作品。"""
    text = message if isinstance(message, str) else ""
    parsed = parse_intent(text, None)
    if parsed["actions"] or parsed["notes"]:
        return True
    norm = _norm(text)
    # 标题/重做/能量等即使没解析出具体乐器，也算修改意图。
    if re.search(
        r"标题改|标题换|换.{0,3}标题|换个标题|改名|歌名改|更活泼|更燃|更激烈|更温柔|更安静|更舒缓|"
        r"重新生成|重做|重来|再来一遍|换一种感觉|重新编|重新作曲|简单一点|简单版|复杂一点|标准版|"
        r"情绪改|氛围改|情绪换|氛围换",
        norm,
    ):
        return True
    return False


def mentions_knowledge_topic(message: str) -> bool:
    """消息里是否出现曲风/乐器/乐理词/段落等“可科普”的话题。"""
    norm = _norm(message)
    if not norm:
        return False
    if find_styles(norm) or find_instruments(message, skip_negated=False):
        return True
    if find_sections(norm):
        return True
    for word in _TOPIC_WORDS:
        if word in norm:
            return True
    return False


def is_greeting(message: str) -> bool:
    return bool(_GREETING_RE.match(_norm(message)))


def is_question(message: str) -> bool:
    norm = _norm(message)
    return bool(_QUESTION_RE.search(norm)) or norm.endswith(("?", "？"))


def looks_like_knowledge_question(message: str, params: dict | None = None) -> bool:
    """判断“无工程”场景下用户是不是在问知识（而不是要做歌）。

    供 runtime / local_planner 共用；规则详见 CONTRACT §6.3。
    """
    if params:
        return False
    text = message if isinstance(message, str) else ""
    norm = _norm(text)
    if not norm:
        return False
    question = is_question(text)
    request = bool(_CREATE_REQUEST_RE.search(norm))
    bare_create = bool(_BARE_CREATE_RE.search(norm))
    # 明确“帮我做一首…”优先于问句（如“帮我做一首凯尔特，介绍一下”）。
    if request and not (question and not re.search(r"帮我|给我|请|麻烦|我想|我要|想要|来一|做一|写一", norm)):
        return False
    if question and not request and not bare_create:
        return True
    if bare_create and not request:
        # “为什么要生成一首歌” → 问句优先；“生成凯尔特” → 生成意图。
        if question:
            return True
        return False
    if has_modification_intent(text):
        return False
    if is_greeting(text):
        return True
    if question:
        return True
    if mentions_knowledge_topic(text):
        return True
    return False
