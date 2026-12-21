"""零基础友好的中文制作指南（guide.md）。

write_guide(project, out_dir) -> "guide.md"

内容（详实、具体、可直接照做）：
1) 这首歌是什么（曲风/情绪/BPM/调式/曲式/乐器/能量）
2) 音乐小知识（动机/乐句/节奏型/曲式/前奏尾奏/和弦/调式），用本曲实例讲
3) 用 BandLab（网页/手机免费）或 GarageBand（库乐队）从零做出自己的版本，
   备选 LMMS / Cakewalk；导入 MIDI 或照简谱录、替换真实乐器、按段录制、乐句连接、前奏尾奏
4) 录音与混音小抄（平衡/声像/EQ/压缩/混响/自动化/导出/常见问题）
5) 封面 / 标题 / 发布（含 AI 出图提示词指引）
6) 让 AI 唱出来（Suno 提示词来自 project.suno）
7) 下一步修改建议、术语表、FAQ、制作包技术说明
"""
from __future__ import annotations

from pathlib import Path

from .score import fmt_beats, jianpu_pitch, note_name, scale_info
from .state import write_text_atomic

ROLE_CN = {"lead": "主旋律", "harmony": "和声 / 伴奏", "bass": "低音", "rhythm": "节奏"}
ROLE_PURPOSE = {
    "lead": "负责最容易被记住的旋律线，音量最大、最靠前，混音时以它为中心。",
    "harmony": "铺底或琶音，给旋律提供和声背景；音量要退后，给主旋律让路。",
    "bass": "低频根基，和底鼓一起撑住律动；一般放在正中间，音量仅次于主旋律。",
    "rhythm": "鼓 / 打击乐，负责节拍和能量；让身体想跟着动，但不要盖住旋律。",
}

# 8 个曲风的听感 / 混音提示（内嵌，保证任何环境下 guide 都有内容）
_STYLE_NOTES = {
    "celtic": {
        "name": "凯尔特民谣",
        "sound": "锡笛或小提琴奏出清亮、带装饰音的旋律；竖琴/吉他分解和弦铺底；宝思兰鼓给出轻快而有弹性的律动。",
        "mix": [
            "把锡笛/小提琴放在最前，稍微加一点中高频（2–5 kHz）让它透出来，但别过亮刺耳。",
            "竖琴/吉他的琶音音量退后 4–6 dB，声像略微偏左或偏右，把中间让给主旋律。",
            "宝思兰鼓要轻、要有弹性，不要做成摇滚那种厚底鼓；6/8 时数两大拍，重音落在第 1 个和第 4 个八分音符上。",
            "加一点房间/大厅混响（约 1.2–1.8 秒），让锡笛听起来像在开阔的户外或小教堂里。",
        ],
    },
    "medieval": {
        "name": "中世纪",
        "sound": "以竖笛、提琴、鲁特琴/竖琴、框鼓等古风音色为主，旋律古朴，节奏有舞曲感。",
        "mix": [
            "不要用现代重压缩和电子音色；保留乐器原本的颗粒感。",
            "主旋律（竖笛/提琴）放中间靠前；拨弦乐器在左右铺开；框鼓轻放在后面。",
            "混响像石造大厅：1.5–2.2 秒，但湿声别盖过干声；可以把混响送回高频切掉一些，避免糊。",
            "如果想更有古风，可以加一点长笛或竖琴的八度叠奏，但别把织体塞满。",
        ],
    },
    "baroque": {
        "name": "巴洛克",
        "sound": "羽管键琴的明亮颗粒、弦乐群的连贯线条、主奏乐器的装饰性旋律，和声进行规整。",
        "mix": [
            "羽管键琴在低频不要堆太多，重点让它的中高频颗粒清晰；音量低于主旋律。",
            "弦乐群可以左右铺开（第一弦乐偏左、第二弦乐偏右），把中间让给主旋律。",
            "少用重低音和现代鼓组；定音鼓只在重要位置点一下。",
            "混响选音乐厅的感觉（1.6–2.4 秒），让弦乐更连贯；羽管键琴可以干一点，保持清脆。",
        ],
    },
    "egyptian": {
        "name": "古埃及风格",
        "sound": "奈伊笛的呼吸感、竖琴/里拉琴的分解和弦、框鼓/手鼓的律动，营造尼罗河畔的黄昏与沙海。",
        "mix": [
            "奈伊笛的气息是特色：不要用降噪把气声全抹掉，保留一点“吹气”的质感。",
            "框鼓/手鼓要松、要有余音，别做成紧巴巴的电子鼓。",
            "用较长的混响（2–3 秒）营造开阔的沙漠/神庙空间感。",
            "奈伊笛高音容易刺耳，可在 6–8 kHz 稍微收一点；低音不要堆太厚，突出空灵感。",
        ],
        "caveat": "古埃及音乐没有录音留存，今天听到的“古埃及风格”多是现代人的复原想象。本曲是受古埃及题材启发的原创创作，不是对古代音乐的“还原”。",
    },
    "opera": {
        "name": "歌剧",
        "sound": "人声（或模拟人声的合成器）作为主角，弦乐铺底、定音鼓与大混响营造剧院舞台感。",
        "mix": [
            "人声/主旋律永远在最前：先定好人声，再让它周围的弦乐退后 6–10 dB。",
            "弦乐铺底要宽、要滑，声像左右铺开；避免弦乐在中频和人声抢位置（可在 1–3 kHz 稍微让一让）。",
            "定音鼓只在段落转折处出现，音量要能听见但不抢戏。",
            "混响像歌剧院：2–2.8 秒，人声的混响可以稍短一些以保证咬字清晰；注意低频不要被混响糊掉。",
        ],
        "caveat": "本曲是借用歌剧的配器与气势写出的原创器乐/人声作品，不是某部真实歌剧的选段。",
    },
    "rock": {
        "name": "摇滚",
        "sound": "电吉他、贝斯、鼓组三件套推动能量，节奏直接、有冲击力，主旋律/主音吉他突出。",
        "mix": [
            "电吉他一般叠两轨：一轨偏左、一轨偏右，音色略有差别；主音吉他放中间靠前。",
            "底鼓和贝斯是节奏重心，都在正中间；贝斯音量约比主旋律低 3–5 dB，但要能听见。",
            "鼓组可以稍微压紧一点（压缩比 3:1–4:1），让冲击力更足；注意军鼓和镲片别太刺。",
            "整体混响可以少一些、更干更直接；电吉他失真不要开太满，留出清晰度。",
        ],
    },
    "pop": {
        "name": "流行",
        "sound": "旋律抓耳、节奏紧凑，合成器铺底/钢琴 + 贝斯 + 鼓组，和声明亮，情绪积极。",
        "mix": [
            "主旋律（人声或主音合成器）最靠前；伴奏铺底退后，让音符之间有呼吸。",
            "鼓组要紧凑、有弹性；底鼓和贝斯配合好，低频不要打架（可以让底鼓和贝斯在频段上错开）。",
            "高频可以增加一点“闪光感”，但别让镲片和合成器高音刺耳；必要时用齿音消除或高架滤波。",
            "进阶：给铺底/琶音加一点点随底鼓起伏的“呼吸”（侧链压缩），会更有流行感。",
        ],
    },
    "fusion": {
        "name": "现代融合",
        "sound": "把不同文化/风格的元素放在同一首歌里：东方旋律、电吉他/合成器、现代鼓组与低音，音色混搭。",
        "mix": [
            "混搭最怕“打架”：给每个乐器划清音区——二胡/主奏在中高频，电吉他偏中频，合成器铺底让出 2–4 kHz。",
            "用声像把它们分开：比如二胡偏左、电吉他偏右、合成器铺底铺满左右，底鼓/贝斯放中间。",
            "节奏可以更有实验性，但底鼓和贝斯要牢牢对齐，让不同元素有一个共同的“地面”。",
            "混响按乐器区分：主奏短一点保持清晰，铺底长一点营造空间；整体不要太湿以免模糊。",
        ],
    },
    # ---------------- v1.2 新增 16 个子风格 ----------------
    "pop_ballad": {
        "name": "抒情流行",
        "sound": "慢板抒情：人声/主旋律在前，钢琴与弦乐长音铺底，贝斯和轻柔鼓组托住，旋律线条长、句子有呼吸。",
        "mix": [
            "人声（或主奏）永远最前，钢琴与弦乐退后 5–8 dB；弦乐长音不要盖住人声的咬字频段（约 1–3 kHz 让一让）。",
            "鼓组要轻，底鼓和贝斯温柔地托住即可，不要做成舞曲那种重拍。",
            "混响选温暖的中等空间（1.4–2.2 秒），人声的混响稍短一点会更清楚。",
            "如果拍号是 3/4：按圆舞曲式的“强—弱—弱”摇摆去弹钢琴琶音，情绪会更抒情。",
        ],
    },
    "pop_healing": {
        "name": "治愈流行",
        "sound": "木吉他/钢琴的清爽伴奏 + 温暖人声，节奏轻快但不吵，像午后阳光一样松弛。",
        "mix": [
            "人声放中间靠前，木吉他/钢琴在两侧轻轻铺开。",
            "高频保留一点“木头和空气感”，但不要用太多压缩把动态压扁。",
            "鼓组简单干净（底鼓、军鼓、轻镲片），让歌有呼吸。",
            "混响选短一点的自然房间（0.8–1.4 秒），保持亲切感。",
        ],
    },
    "pop_retro": {
        "name": "复古流行",
        "sound": "合成器铺底 + 电吉他 + 贝斯 + 鼓组，带 80/90 年代合成器流行的明亮与怀旧感。",
        "mix": [
            "主旋律最前；合成器铺底做成宽声场（左右铺开），但音量退后 6–10 dB。",
            "电吉他可以加一点合唱/延迟，突出复古的“空间感”；不要抢主旋律的中频。",
            "鼓组用紧凑的电子鼓/真鼓混合，底鼓和贝斯对齐；高频不要刺耳。",
            "混响中等（1.0–1.6 秒），可以给军鼓或主旋律加一点门限混响做出年代感。",
        ],
    },
    "lofi": {
        "name": "Lofi 低保真",
        "sound": "钢琴或木吉他主奏、松弛的鼓组、温暖的合成器铺底，像深夜戴着耳机写作业的背景音乐；常有轻微失真/黑胶底噪。",
        "mix": [
            "主旋律（钢琴/吉他）清楚但不要“太亮”；整体高频可以稍微收敛，让声音暖一点。",
            "鼓组要松、要有摇摆感（稍晚的军鼓/镲片很常见），音量从属。",
            "可以叠一层很轻的黑胶底噪或磁带抖动（后期效果），但别盖过旋律；底噪是氛围不是主角。",
            "混响短而温暖（0.8–1.5 秒），保持“小房间”的亲近感；多利亚调式会让它更有“带点希望的小调”味道。",
        ],
        "caveat": "Lofi 的低保真/黑胶底噪是风格化的审美选择；本曲的预览音频没有加真实黑胶噪声，可以在 DAW 里另加。",
    },
    "synthwave": {
        "name": "Synthwave 合成器浪潮",
        "sound": "合成器主音 + 合成器铺底 + 电吉他 + 贝斯 + 鼓组，霓虹、复古未来感，节奏有推进力。",
        "mix": [
            "合成器主音放中间靠前；铺底做宽、做厚，但要给主音让出中频。",
            "电吉他可偏左或偏右，与合成器形成对话；贝斯与底鼓在正中间并牢牢对齐。",
            "鼓组可以做得紧凑有力（门限混响的军鼓、明亮的镲片），但注意高频别刺耳。",
            "加一点延迟（附点八分）让合成器主音更有霓虹空间感；混响 1.2–1.8 秒即可。",
        ],
    },
    "ambient_electronic": {
        "name": "氛围电子",
        "sound": "没有鼓或只有极轻的打击：钢琴、合成器铺底、合成器主音与竖琴，长音铺展、留白很多，像漂浮在空气里。",
        "mix": [
            "音量整体收一点，让氛围有“呼吸”；主旋律不必很响，但要清晰可辨。",
            "铺底/长音用很长的混响（2.5–4 秒），左右铺开；短音（钢琴/竖琴）可以多留一点干声。",
            "不要用重压缩；动态的起伏（渐强渐弱）本身就是氛围的一部分。",
            "如果加了轻打击（如框鼓），只当作点缀，放到很后面。",
        ],
    },
    "guofeng": {
        "name": "古风",
        "sound": "竹笛主奏、古筝/二胡/大提琴与框鼓相伴：五声色彩的东方旋律 + 现代编曲织体，画面感强、情绪含蓄。",
        "mix": [
            "笛子放中间靠前，保留一点气息和竹膜感；古筝的刮奏/琶音在两侧，音量退后。",
            "二胡可以和大提琴做“对话”：二胡在中高频、大提琴在中低频；不要挤在同一个频段。",
            "框鼓要松、有余音，放在后面做律动，不要做成重电子鼓。",
            "混响选开阔一些的空间（1.8–2.8 秒），但要让人声/笛子的旋律保持清晰。",
        ],
        "caveat": "古风是当代流行音乐创作风格，不是古代音乐的“复原”；本曲是受古风审美启发的原创作品。",
    },
    "ink_ambient": {
        "name": "水墨空灵",
        "sound": "竹笛 + 古筝 + 竖琴 + 合成器铺底 + 弦乐，没有鼓；留白、长混响、淡雅，像水墨画里的雾与山。",
        "mix": [
            "笛子与古筝轮流出场，彼此留出空隙（留白是风格的一部分，不要填满）。",
            "合成器铺底与弦乐用很长的混响（2.5–4 秒）铺开声场，音量退到很后面。",
            "不用鼓；节奏的推动力来自旋律长短和和声变化。",
            "整体避免尖锐高频，让音色有“墨色晕开”的柔和感。",
        ],
    },
    "newfolk": {
        "name": "新民乐",
        "sound": "竹笛、二胡、古筝配合贝斯与鼓组：传统乐器唱主角，现代节奏组把它托起来，既有民乐韵味又有律动。",
        "mix": [
            "笛子/二胡/古筝三件民乐要有主次：主奏在中前，其他两件在两侧做对位或铺底。",
            "贝斯和鼓组是“现代感”的来源：底鼓与贝斯对齐，给民乐一个稳的地面。",
            "民乐的滑音、揉弦是灵魂，别用太重的压缩或混响把细节盖住。",
            "混响 1.2–2.0 秒左右，既保留民乐的呼吸感，又让鼓组有空间。",
        ],
    },
    "japanese": {
        "name": "和风",
        "sound": "长笛主奏 + 古筝/竖琴 + 框鼓：五声色彩的旋律、留白与安静，像庭院里的风与雨。",
        "mix": [
            "长笛/竖笛放在中间靠前，保留气息感；古筝与竖琴在两侧分解和弦，音量退后。",
            "框鼓轻放在后面，不要抢旋律；如果用了轻镲片/铃，音量再小一点。",
            "混响可以稍长（1.8–2.6 秒）营造庭院空间感，但要注意别糊。",
            "减少重低频与重压缩，让整体轻盈、呼吸感强。",
        ],
        "caveat": "和风在本工具里以多利亚/小调与五声色彩来模拟，不等同于都节/琉球等日本传统调式的精确复原。",
    },
    "arabic": {
        "name": "阿拉伯/中东",
        "sound": "奈伊笛主奏 + 里拉琴/竖琴 + 大提琴 + 框鼓：使用 Hijaz（弗里吉亚属）音阶，带增二度色彩，神秘而炽热。",
        "mix": [
            "奈伊笛是主角，气息和滑音要保留；里拉琴/竖琴的分解和弦在两侧，音量退后。",
            "框鼓/手鼓要松、有装饰性的加花，放在后面；不要用厚重的电子鼓。",
            "大提琴/低音负责低频根基，放在正中间，不要和框鼓打架。",
            "混响可以开阔一点（2–3 秒），营造沙漠或庭院的想象空间。",
        ],
        "caveat": "阿拉伯/中东风格在这里以 Hijaz（弗里吉亚属）音阶、装饰音与器乐选择来模拟；真实的木卡姆体系有更复杂的调式、律制与即兴规则，本曲是受其启发的原创创作，不等同于木卡姆。",
    },
    "britpop": {
        "name": "英伦摇滚",
        "sound": "电吉他 + 木吉他 + 贝斯 + 鼓组：旋律抓耳、吉他带点英伦的清爽与怀旧，节奏稳健不躁。",
        "mix": [
            "电吉他/木吉他各占一侧，做出左右对话；主旋律（主音吉他或人声）放中间靠前。",
            "贝斯和底鼓对齐，形成稳健的推进；鼓组不要太亮、太满。",
            "混响可以少一点、偏干，突出吉他的颗粒与乐队感；主唱/主音可以加短混响。",
            "如果用到失真，不要开太满，保留和弦的清晰度。",
        ],
    },
    "postrock": {
        "name": "后摇",
        "sound": "电吉他 + 弦乐 + 贝斯 + 鼓组 + 合成器铺底：从安静铺陈逐渐堆叠、爆发再回落，情绪靠层层推进。",
        "mix": [
            "前段留白、吉他干净；中后段逐渐加入弦乐、失真吉他和更满的鼓，做出“渐强—爆发—回落”的结构。",
            "弦乐与合成器铺底把声场铺满（左右分开），电吉他可以叠两轨（一左一右）形成墙一样的质感。",
            "鼓组在后段可以更响、更满，但底鼓和贝斯要一直对齐；注意整体不要削波。",
            "长混响（1.8–3 秒）配合延迟，让吉他/弦乐有辽阔的空间感。",
        ],
    },
    "rnb": {
        "name": "舒缓 R&B",
        "sound": "人声/主旋律 + 钢琴 + 合成器铺底 + 贝斯 + 鼓组：慢板律动、和声丰满、节奏有“拖后”的松弛感。",
        "mix": [
            "人声/主旋律最前；钢琴和合成器铺底做的和声要柔、要宽，退后 6–10 dB。",
            "鼓组做简洁的慢板律动（底鼓/军鼓/轻镲片），可以带一点反拍或拖后的感觉；贝斯与底鼓对齐。",
            "可以给铺底或钢琴加一点合唱/延迟，让和声更丝滑；注意不要让中频发浑。",
            "混响中等（1.2–2.0 秒），人声保持清晰。",
        ],
    },
    "healing_piano": {
        "name": "治愈钢琴",
        "sound": "钢琴为主角，弦乐 / 大提琴 / 竖琴做柔和铺垫，没有鼓：安静、温暖、像一段可以被反复聆听的独白。",
        "mix": [
            "钢琴放中间靠前，保留它的自然动态；弦乐铺底退后 8–12 dB，只做柔和的背景。",
            "不要用重压缩或太亮的 EQ；可以稍微提升钢琴的木质感（低频 100–250 Hz 轻轻保留）。",
            "混响选温暖的大厅/房间（1.8–3 秒），湿声别盖过钢琴的颗粒。",
            "如果拍号是 3/4：突出“强—弱—弱”的摇摆，左手轻、右手旋律可以更歌唱些。",
        ],
    },
    "epic": {
        "name": "史诗管弦",
        "sound": "小提琴主奏 + 弦乐群 + 合唱 + 定音鼓 + 竖琴：宏大的管弦编制，D 小调，层层堆叠、气势磅礴。",
        "mix": [
            "弦乐群铺满左右，合唱放在中间偏后做“厚”的底色；主旋律（小提琴）放中间靠前。",
            "定音鼓点在段落转折与高潮重音上，有重量但不要每拍都砸。",
            "混响像大音乐厅/史诗场景（2.2–3.2 秒），低频注意别被混响糊掉。",
            "能量要有层次：前奏收、A/A′ 渐起、B 推高、A″ 最满、尾奏落下来。",
        ],
    },
    "generic": {
        "name": "本曲",
        "sound": "按所选乐器各司其职：主旋律靠前，和声/低音/节奏退后托住。",
        "mix": [
            "先用推子把主旋律推到最清楚的位置，再让伴奏一层层退后。",
            "底鼓/贝斯放中间，和声铺底左右铺开。",
            "加一点混响让声音融在一起，但湿声不要盖过干声。",
        ],
    },
}

_NO_LINKS_NOTE = "（下文提到的软件与网站名称为常用工具，具体界面以你打开时的版本为准。）"


def _as_float(value, default=0.0) -> float:
    try:
        out = float(value)
        return out if out == out and abs(out) != float("inf") else default
    except (TypeError, ValueError):
        return default


def _as_int(value, default=0) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _section_name(section: dict) -> str:
    return str(section.get("name") or section.get("id") or "段落")


def _collect(project: dict):
    """整理生成指南需要的派生信息。"""
    project = project if isinstance(project, dict) else {}
    form = project.get("form") if isinstance(project.get("form"), list) else []
    form = [s for s in form if isinstance(s, dict)]
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    sid = str(style.get("id") or project.get("style_id") or "generic").strip().lower()
    # 风格提示：优先按 id 命中（24 风格都有内嵌条目）；再按 family / cover_theme 复用家族提示；最后通用
    style_note = _STYLE_NOTES.get(sid)
    if style_note is None:
        for key in (style.get("family"), style.get("cover_theme")):
            cand = str(key or "").strip().lower()
            if cand in _STYLE_NOTES:
                style_note = _STYLE_NOTES[cand]
                break
    if style_note is None:
        style_note = _STYLE_NOTES["generic"]
    tracks = project.get("tracks") if isinstance(project.get("tracks"), list) else []
    tracks = [t for t in tracks if isinstance(t, dict)]
    instruments = project.get("instruments") if isinstance(project.get("instruments"), list) else []
    inst_names = []
    for item in instruments:
        nm = item.get("name") if isinstance(item, dict) else item
        if nm and str(nm) not in inst_names:
            inst_names.append(str(nm))
    if not inst_names:
        for track in tracks:
            nm = str(track.get("instrument") or "").strip()
            if nm and nm not in inst_names:
                inst_names.append(nm)
    info = scale_info(project)
    bpm = _as_float(project.get("bpm"), 90.0)
    meter = str(project.get("meter") or "").strip() or "4/4"
    total_beats = _as_float(project.get("total_beats"), 0.0)
    if total_beats <= 0:
        total_beats = sum(_as_float(s.get("duration_beats"), 0.0) for s in form)
    duration = _as_float(project.get("duration_seconds"), total_beats * 60.0 / bpm if bpm else 0.0)
    lead = next((t for t in tracks if str(t.get("role") or "").strip().lower() == "lead"), None)
    lead_notes = []
    if lead:
        for note in lead.get("notes") or []:
            if isinstance(note, dict):
                try:
                    p = int(round(float(note.get("pitch"))))
                except (TypeError, ValueError):
                    continue
                lead_notes.append({"pitch": p, "start": _as_float(note.get("start"), 0.0)})
    chords = project.get("chords") if isinstance(project.get("chords"), list) else []
    chords = [c for c in chords if isinstance(c, dict)]
    motif = project.get("motif") if isinstance(project.get("motif"), dict) else {}
    rhythm = project.get("rhythm_pattern") if isinstance(project.get("rhythm_pattern"), dict) else {}
    cover = project.get("cover") if isinstance(project.get("cover"), dict) else {}
    suno = project.get("suno") if isinstance(project.get("suno"), dict) else {}
    title_options = project.get("title_options") if isinstance(project.get("title_options"), list) else []
    title_options = [str(t) for t in title_options if str(t).strip()]
    return {
        "form": form, "style": style, "sid": sid, "style_note": style_note, "tracks": tracks,
        "category": str(style.get("category") or "").strip(),
        "inst_names": inst_names, "info": info, "bpm": bpm, "meter": meter, "total_beats": total_beats,
        "duration": duration, "lead": lead, "lead_notes": lead_notes, "chords": chords, "motif": motif,
        "rhythm": rhythm, "cover": cover, "suno": suno, "title_options": title_options,
    }


def _motif_summary(motif: dict, info: dict) -> str:
    scale_pcs, tonic_pc = info["scale_pcs"], info["tonic_pc"]
    notes = motif.get("notes") if isinstance(motif.get("notes"), list) else []
    parts = []
    for note in notes:
        if not isinstance(note, dict):
            continue
        try:
            p = int(round(float(note.get("pitch"))))
        except (TypeError, ValueError):
            continue
        b = _as_float(note.get("beats", note.get("dur")), 0.0)
        if b <= 0:
            continue
        parts.append(f"{jianpu_pitch(p, scale_pcs, tonic_pc)}({fmt_beats(b)}) / {note_name(p)}")
    return "  ".join(parts)


def _build_guide(project: dict) -> str:
    project = project if isinstance(project, dict) else {}
    ctx = _collect(project)
    form, style, style_note = ctx["form"], ctx["style"], ctx["style_note"]
    info = ctx["info"]
    bpm, meter, total_beats, duration = ctx["bpm"], ctx["meter"], ctx["total_beats"], ctx["duration"]
    title = str(project.get("title") or "未命名作品")
    style_name = str(style.get("name") or style_note.get("name") or "音乐")
    style_en = str(style.get("name_en") or "").strip()
    category = str(ctx.get("category") or "").strip()
    mood = str(project.get("mood") or "—").strip() or "—"
    # 标语优先用封面标语（与封面一致，通常是这首歌的专属 slogan），再回退风格 tagline
    tagline = str(ctx["cover"].get("tagline") or style.get("tagline") or "").strip()
    complexity = str(project.get("complexity") or "").strip()
    complexity_cn = {"simple": "简单", "standard": "标准"}.get(complexity, complexity or "标准")
    instruments = ctx["inst_names"]
    tracks = ctx["tracks"]
    lead = ctx["lead"]
    lead_notes = ctx["lead_notes"]
    bpb = 0.0
    if form:
        bars0 = _as_int(form[0].get("bars"), 0)
        if bars0 > 0:
            bpb = _as_float(form[0].get("duration_beats"), 0.0) / bars0
    if bpb <= 0:
        bpb = 4.0
    total_bars = sum(_as_int(s.get("bars"), 0) for s in form) or int(round(total_beats / bpb))
    chords = ctx["chords"]
    motif = ctx["motif"]
    rhythm = ctx["rhythm"]
    music = style.get("music") if isinstance(style.get("music"), dict) else {}

    L = []
    add = L.append

    # ================= 封面 / 导语 =================
    add(f"# 《{title}》制作指南")
    add("")
    add(f"> 从 AI 草稿，到属于你自己的版本。{_NO_LINKS_NOTE}")
    add("")
    add(f"**曲风**：{style_name}{('（' + style_en + '）') if style_en else ''}　|　**情绪**：{mood}　|　**速度**：{bpm:g} BPM　|　**时长**：约 {duration:.0f} 秒")
    if tagline:
        add("")
        add(f"> {tagline}")
    add("")
    add("## 这份指南怎么用")
    add("")
    add("- **只想先听一听**：直接打开 `preview.wav`（或 `cover.png` 看看封面长什么样）。")
    add("- **只有 15 分钟**：先看「四、BandLab 快速上手」里的“15 分钟最小可行版本”，把 MIDI 导入、换个音色、导出即可。")
    add("- **想搞懂这首歌**：读第一、二节；一边听 `preview.wav` 一边对照 `score.md` 的简谱。")
    add("- **想做成自己的作品**：按「四/五 → 六 → 七 → 八」的顺序做：导入/录制 → 混音 → 封面 → 发布 → （可选）让 AI 唱出来。")
    add("- **术语看不懂**：翻到最后一节「术语表」，或者看 `score.md` 第三节的简谱读法。")
    add("")

    # ================= 一、你的歌是什么 =================
    add("## 一、你的歌是什么")
    add("")
    add("| 项目 | 内容 |")
    add("|---|---|")
    add(f"| 曲名 | 《{title}》 |")
    add(f"| 曲风 | {style_name}{('（' + style_en + '）') if style_en else ''} |")
    if category:
        add(f"| 类别 | {category} |")
    add(f"| 情绪关键词 | {mood} |")
    add(f"| 速度 | {bpm:g} BPM（每分钟 {bpm:g} 个四分音符拍；一拍约 {60.0 / bpm if bpm else 0:.2f} 秒） |")
    add(f"| 拍号 | {meter}（每小节 {fmt_beats(bpb)} 拍） |")
    add(f"| 调式 | {info['display_label']}；音阶：{' '.join(info['scale_names'])} |")
    add(f"| 时长 / 规模 | 约 {duration:.0f} 秒，共 {total_bars} 小节、{len(form)} 个段落 |")
    add(f"| 复杂度 | {complexity_cn} |")
    add(f"| 乐器 | {'、'.join(instruments) if instruments else '—'} |")
    add(f"| 曲式 | {' → '.join(_section_name(s) for s in form) if form else '—'} |")
    add("")
    add(f"**一句话听感**：{style_note.get('sound', '')}")
    add("")
    add(f"**编曲小心思**：{tagline or '用动机反复、变化、加厚，把 1–2 小节的想法长成一首完整的歌。'}")
    add("")

    # 曲式表 + 能量
    add("### 曲式与能量曲线")
    add("")
    add("| 段落 | 小节 | 能量 | 这一段在做什么 |")
    add("|---|---|---|---|")
    for section in form:
        bars = _as_int(section.get("bars"), 0)
        sbar = _as_int(section.get("start_bar"), 0)
        energy = _as_float(section.get("energy"), 0.6)
        desc = str(section.get("description") or "").strip() or "—"
        add(f"| {_section_name(section)} | 第 {sbar + 1}–{sbar + bars} 小节 | {energy:.2f} | {desc} |")
    add("")
    add("> **能量**（0–1）可以理解成“这一段有多满、多响、多热闹”。编曲时，能量低就少放乐器、音量收一点；能量高就加乐器、加力度、加高音。好的歌像讲故事：有起伏，才有高潮。")
    add("")

    # 风格小知识
    add(f"### 关于「{style_note.get('name', style_name)}」" + (f"（{category}）" if category else ""))
    add("")
    add(f"- **听感**：{style_note.get('sound', '')}")
    for tip in style_note.get("mix", [])[:3]:
        add(f"- {tip}")
    caveat = str(style_note.get("caveat") or "").strip()
    if caveat:
        add(f"- **重要说明**：{caveat}")
    add("")

    # 乐器分工
    add("### 乐器与分工（每个声音都在干什么）")
    add("")
    if tracks:
        add("| 轨道 | 乐器 | 角色 | 声像 | 音量 | 音符数 | 在做什么 |")
        add("|---|---|---|---|---|---|---|")
        for track in tracks:
            role = str(track.get("role") or "").strip().lower()
            role_cn = ROLE_CN.get(role, role or "—")
            pan = _clamp_pan(_as_float(track.get("pan"), 0.0))
            gain = _as_float(track.get("gain"), 0.8)
            notes = track.get("notes") if isinstance(track.get("notes"), list) else []
            inst = str(track.get("instrument") or track.get("instrument_id") or "—")
            tname = str(track.get("name") or track.get("id") or "轨道")
            purpose = ROLE_PURPOSE.get(role, "参与编曲织体。")
            if str(track.get("kind") or "").strip().lower() == "percussion":
                purpose = "鼓/打击乐：负责节拍与律动。每个 MIDI 音高对应不同鼓件（kick=36、snare=38、closed hat=42、open hat=46、crash=49、clap=39、tom=45/47/50、tambourine=54）。"
            if str(track.get("instrument_id") or "").strip().lower() == "timpani":
                purpose = "定音鼓：有固定音高的节奏/重音乐器，在段落转折和高潮处点出重量感；按音高发声，不当作鼓组通道。"
            add(f"| {tname} | {inst} | {role_cn} | {pan} | {gain:.2f} | {len(notes)} | {purpose} |")
        add("")
        lead_count = len(lead_notes)
        if lead_count:
            lo = min(n["pitch"] for n in lead_notes)
            hi = max(n["pitch"] for n in lead_notes)
            add(f"**主旋律**共 {lead_count} 个音，音域 {note_name(lo)}–{note_name(hi)}（约 {hi - lo} 个半音），是整首歌最值得先练的部分。")
            add("")
    else:
        add("_当前工程没有轨道数据。_")
        add("")

    # ================= 二、音乐小知识 =================
    add("## 二、音乐小知识（用这首歌讲明白）")
    add("")
    add("### 1. 动机（Motif）：整首歌的“种子”")
    add("")
    add(f"- 这首歌的动机叫 **「{motif.get('name') or '核心动机'}」**。")
    mdesc = str(motif.get("description") or "").strip()
    if mdesc:
        add(f"- 它是：{mdesc}")
    msum = _motif_summary(motif, info)
    if msum:
        add(f"- 用简谱/音名写出来是：`{msum}`（括号里是拍数；`'` 表示高八度，`,` 表示低八度）。")
    add("- **动机**就是 2–5 个音组成、一听就能记住的小片段，像一句话的开头。一首歌往往是先写好动机，再把它重复、变形、拉长、换和声，长成一整首。")
    add("- 你可以试着只弹/唱动机，再听整首歌——会发现 A 段、A″ 段都藏着它。")
    add("")

    add("### 2. 乐句（Phrase）与分句：像说话一样呼吸")
    add("")
    add("- **乐句**是几个动机接起来的一小段旋律，通常 2–4 小节，相当于一句话；乐句之间有“逗号”和“句号”。")
    add(f"- 本曲 A 段从动机出发，用重复和变化补成完整的乐句；到了 A′ 段再变化一次；B 段换新材料；A″ 段回到动机并加厚。")
    add("- 练习时别一口气从头弹到尾：**先按 2 小节分句**，每句结束后停半拍，像说话换气，旋律立刻会好听很多。")
    add("")

    add("### 3. 节拍、拍号与速度")
    add("")
    add(f"- **BPM = {bpm:g}**：一分钟 {bpm:g} 拍；一拍是“四分音符”。脚打拍子时，每踩一下就是 1 拍。")
    add(f"- **拍号 {meter}**：每小节 {fmt_beats(bpb)} 拍。")
    meter_clean = meter.replace(" ", "")
    if "3/4" in meter_clean or (abs(bpb - 3.0) < 0.01 and "4" in meter_clean and "8" not in meter_clean):
        add("- **3/4 怎么数**：每小节数“**1**、2、3”，第 1 拍最重，第 2、3 拍轻——像圆舞曲/华尔兹一样“强—弱—弱”地摇摆。本曲按四分音符拍记录，1 小节 = 3 拍。")
    elif "6/8" in meter_clean or abs(bpb - 3.0) < 0.01:
        add("- **6/8 怎么数**：一小节有 6 个八分音符，但通常不数成 6 个一样重的拍，而是数成两大拍：“**1**-2-3、**2**-2-3”，重音在第 1 个和第 4 个八分音符上，像摇篮或舞步一样有摇摆感。本曲 MIDI 按四分音符拍记录，所以 1 小节 = 3 拍 = 6 个八分音符。")
    else:
        add("- **4/4 怎么数**：每小节数“1、2、3、4”。第 1 拍最重，第 3 拍次重，第 2、4 拍轻一点；这就是“强弱次强”的律动感。")
    add("- **节奏型**：整首歌反复出现的一种节奏安排。它像旋律的“骨架”，决定这首歌听起来是欢快、摇摆还是庄严。")
    rname = str(rhythm.get("name") or "").strip()
    rdesc = str(rhythm.get("description") or "").strip()
    pat = rhythm.get("pattern") if isinstance(rhythm.get("pattern"), list) else []
    if rname:
        add(f"- 本曲的节奏型叫 **「{rname}」**" + (f"：{rdesc}" if rdesc else "。"))
    if pat:
        add(f"- 节奏型时值（拍）：`{' '.join(str(x) for x in pat[:16])}`")
    add("")

    add("### 4. 曲式：前奏 / A / A′ / B / A″ / 尾奏")
    add("")
    add("- **曲式**就是整首歌的段落安排。本曲是经典的「前奏 → A → A′ → B → A″ → 尾奏」：")
    add("  - **前奏（Intro）**：先给氛围，常常只露一点动机，把人带进来；能量低。")
    add("  - **A 段**：第一次把主题说完整（动机 + 应答/变奏）。")
    add("  - **A′ 段**：A 的重复与变化，加一点厚度或小变化，保持新鲜。")
    add("  - **B 段**：对比段，换和声/音区/节奏，把情绪推到高点。")
    add("  - **A″ 段**：主题回归并加厚，是整首歌最饱满的地方。")
    add("  - **尾奏（Outro）**：收束，把熟悉的材料慢慢放下，能量降下来。")
    add("- **前奏/尾奏是怎么来的**：一般用动机的片段、伴奏和声或节奏加花来做。前奏做“减法”（少乐器、低能量），尾奏也做“减法”，中间让 A″ 保持最满——这就是能量曲线。")
    add("")

    add("### 5. 和弦与和声进行")
    add("")
    if chords:
        add("- **和弦**是几个音叠在一起同时发声（比如 D 大三和弦 = D + F# + A），它决定这一小节的“底色”。**和弦进行**就是这些和弦按顺序排下去。")
        add("- 本曲每小节一个和弦，按段速览：")
        add("")
        for section in form:
            sbar = _as_int(section.get("start_bar"), 0)
            bars = _as_int(section.get("bars"), 0)
            syms = []
            for b in range(sbar, sbar + bars):
                c = next((x for x in chords if _as_int(x.get("bar"), -1) == b), None)
                syms.append(str(c.get("symbol") or "—") if c else "—")
            add(f"  - **{_section_name(section)}**：{' | '.join(syms)}")
        add("")
        add("- 伴奏乐器（竖琴/钢琴/吉他/羽管键琴）通常把和弦音拆开依次弹（**琶音**），或同时按成一个和弦（**柱式**）。主旋律在强拍上多落在和弦音上，听起来就稳。")
        add("- 记住几个常见标记：`D` = 大三和弦；`Bm` = 小三和弦（`m` 表示小调/小三度）；`dim` = 减三和弦（根音 + 小三度 + 减五度）；`aug` = 增三和弦；`7` = 七和弦；`sus4` = 挂四和弦（用四度音替代三度音）。")
    else:
        add("- 和弦是几个音叠在一起同时发声（比如 D 大三和弦 = D + F# + A），决定一小节的“底色”。本工程未提供和弦数据，可以按 `score.md` 的简谱和伴奏轨来理解和声。")
    add("")

    add(f"### 6. 调式、音阶与“{info['key_label']}”")
    add("")
    if info["mode"] not in ("major", "minor"):
        add(f"- 本曲用的是 **{info['key_display']}**（{info['key_text']}），不是普通大调或小调。它的音阶是 **{' '.join(info['scale_names'])}**，听感关键词：{info.get('mode_mood') or '—'}。简谱 1 仍然是主音 {info['tonic_name']}，2–7 按这条音阶往上排，所以 3、6、7 级等与常见大小调不同——这正是这首歌独特气质的来源。")
    add(f"- 本曲调号是 **{info['key_label']}**，音阶是 **{' '.join(info['scale_names'])}**。简谱里的 1–7 就是这条音阶的七个音级（首调唱名 do re mi fa sol la si）。")
    add(f"- “{info['key_label']}” 的意思是：数字 1 对应音名 {info['tonic_name']}（本谱无点的 1 = {note_name(info['tonic_ref_midi'])}）。换成别的调时，1 就对应那个调的主音；数字之间的关系不变，只是整体升高或降低。")
    add("- 只要主旋律用这条音阶里的音，听起来就不会“跑调”。这就是为什么 Agent 校验时要求“调内音”。")
    add("")

    add("### 7. 配器与织体：谁在前，谁在后")
    add("")
    add("- **织体** = 多个声部怎么叠在一起。这首歌的基本分工：主旋律（最前、最清楚）→ 和声/伴奏（铺底或琶音）→ 低音（低频根基）→ 节奏（鼓/打击乐）。")
    add("- **好混音的秘诀只有一句**：每件乐器都要有存在的理由；同一时间别让太多乐器抢同一个频段。")
    add("")

    # ================= 三、文件与准备 =================
    add("## 三、先把制作包打开：文件清单与准备")
    add("")
    add("| 文件 | 是什么 | 怎么用 |")
    add("|---|---|---|")
    add("| `preview.wav` | 44.1 kHz / 16-bit / 立体声的整曲试听音频 | 先听一遍，熟悉旋律、节奏和段落 |")
    add("| `tracks/01_…​.mid` 等 | MIDI 分轨（每条轨一个文件，标准 MIDI format 0） | 导入 BandLab / GarageBand / LMMS / Cakewalk，换成真实乐器或更好的音色 |")
    add("| `score.md` | 简谱 + 音名 + 和弦 + 曲式 | 照谱弹奏、跟唱、检查自己弹得对不对 |")
    add("| `guide.md` | 你正在看的这份指南 | 一步步做自己的版本 |")
    add("| `cover.png` | 1024×1024 专辑封面 | 直接使用，或作为 AI 出图的参考 |")
    add("| `cover_prompt.txt` | AI 出图提示词 + 标题叠加说明 | 复制提示词让 AI 画新封面 |")
    add("| `suno_prompt.txt` | Suno 风格提示词 / 歌词 / 排除项 | 让 AI 唱出来时复制粘贴 |")
    add("| `titles.txt` | 标题备选 | 挑一个喜欢的做歌名 |")
    add("| `project.json` | 完整工程数据（音符、段落、和弦、动机等） | 回到谱梦师继续修改；也可给技术支持排查问题 |")
    add("")
    add("**开始前准备**：")
    add("- 一副耳机（有线或蓝牙都行；录真实乐器时用耳机听伴奏，避免伴奏被麦克风录进去）。")
    add("- 一个安静的角落 + 一部手机（手机自带的麦克风就能录出可用的声音）。")
    add("- 推荐用电脑 + Chrome/Edge 浏览器；没有电脑的话，手机也能完成（见下文手机方案）。")
    add("- 注册一个免费账号（BandLab 或你选择的 DAW）。")
    add("")
    add("**关于 MIDI 分轨，你需要知道的 5 件事**：")
    add("1. 每个 `.mid` 文件只有一条轨、一个乐器声部，按 `01_`、`02_`… 编号；文件名里的英文是轨道 id（如 `lead_tin_whistle`、`harmony_harp`）。")
    add("2. 文件里写好了速度（BPM）、拍号、调号、段落标记（marker）、音轨名、音色编号（Program Change）和所有音符。")
    add("3. 打击乐轨的 **MIDI 通道是 9（即第 10 通道）**；导入到 DAW 后要指定为鼓组音色（如 Drum Kit），否则会变成钢琴音色。")
    add("4. 导入后如果工程速度不是本曲 BPM，请手动把工程速度改成 **" + f"{bpm:g} BPM" + "**；如果拍号也要手动设置，就设为 " + meter + "。")
    add("5. 不同软件的 MIDI 导入方式不同：能一个文件一个文件导入最稳妥；导入后逐个检查音色、音量、声像。")
    add("")

    # ================= 四、BandLab =================
    add("## 四、用 BandLab 从零做出自己的版本（网页 / 手机，免费）")
    add("")
    add("BandLab 是免费的在线音乐制作平台，网页版和手机 App 都能用，最适合零基础起步。下面以网页版 Studio 为例（手机 App 逻辑类似，按钮位置不同）。")
    add("")
    add("### 4.1 新建工程并设好速度")
    add("")
    add("1. 打开 BandLab 网站（`bandlab.com`），注册/登录免费账号。")
    add("2. 点击 **Create**（创建）→ 选择 **Song**（歌曲）或 **New Project**，进入 Studio 制作界面。")
    add(f"3. 在顶部找到速度（**Tempo / BPM**），改成 **{bpm:g}**；如果界面里有拍号设置，改成 **{meter}**。没有拍号选项也没关系，默认网格照样能放音符。")
    add("4. 先按空格键播放一下，确认速度显示正确，再开始导入。")
    add("")
    add("### 4.2 导入 MIDI 分轨（最快的方法）")
    add("")
    add("1. 打开制作包的 `tracks/` 文件夹。")
    add("2. 把 `.mid` 文件**逐个拖进** BandLab 的时间线区域（也可以找菜单里的 Import / 添加轨道 → 导入 MIDI）。")
    add("3. 每个 MIDI 文件通常会生成一条乐器轨道。**如果几条轨合并到了一条上**，就撤销，改成一个一个文件导入；也可以先加一条空轨再导入。")
    add("4. 导入后逐轨检查：")
    add("   - 点开轨道左侧的乐器图标，把音色换成接近原曲的乐器（长笛、竖琴、小提琴、钢琴、合成器、鼓组等）。")
    add("   - 打击乐轨（文件名里带 `drum`、`bodhran`、`frame_drum`，或通道 9）要选 **Drum Kit / 鼓组** 类音色。")
    add("   - 如果某条轨没有声音，先检查是否被静音（M）、音量是否被拉到 0、以及导入的是不是 MIDI 而不是音频。")
    add("5. 对照 `score.md` 的段落小节号，在时间线上记住 A、A′、B、A″、尾奏大概从哪里开始。")
    add("")
    add("### 4.3 15 分钟最小可行版本（没时间就做这个）")
    add("")
    add("- [ ] 新建工程，速度设对（" + f"{bpm:g} BPM" + "）。")
    add("- [ ] 导入 lead（主旋律）MIDI 轨，换成你喜欢的乐器音色。")
    add("- [ ] 导入和声/低音/节奏轨，各自换音色，把主旋律推大、伴奏拉小一点。")
    add("- [ ] 播放检查：主旋律清楚、伴奏不盖过它、鼓不刺耳。")
    add("- [ ] 导出 WAV / MP3，听一遍，完成！")
    add("")
    add("### 4.4 替换真实乐器：用手机或麦克风录一段")
    add("")
    add("如果你会一点点乐器（口琴、竖笛、吉他、钢琴、甚至只是哼唱），把 MIDI 轨当“参考谱”，自己录一条替换或叠加：")
    add("")
    add("1. 在 BandLab 里新增一条 **Audio（音频）轨**，并戴上耳机听伴奏（防止伴奏串进麦克风）。")
    add("2. 点录音按钮，先录整段的一条“参考轨”或直接从 A 段开始录。")
    add("3. 手机录音时，嘴/乐器离麦克风约 15–30 厘米，不要正对麦克风喷气；找一个没有回声和风扇声的房间。")
    add("4. 录完听回放：只留下最好的那几条“take”；把原来的 MIDI 轨静音（M）或删掉，避免两个乐器打架。")
    add("5. 觉得音准不稳，可以分段录；觉得节奏不稳，把伴奏速度调慢 10–20 BPM 录，再把工程速度调回来（录音轨会跟着变速，注意音质）。")
    add("6. 用轨道音量/声像把新录的乐器和原有编曲摆好位置。")
    add("")
    add("### 4.5 按段落录制与乐句连接")
    add("")
    add("- **一段一段来**：先只录 A 段，再录 A′ 段，B 段单独练熟再录，最后接 A″ 和尾奏。一次只专注一件事，成功率最高。")
    add("- **循环（Loop）**：选中一段小节范围开启循环，反复录同一段，直到满意；也可以在循环里连续录几条，最后挑最好的拼起来。")
    add("- **乐句连接**：乐句和乐句之间留一点点气口（休止），不要每个音都拖满；长音用渐强/渐弱连接；连奏（legato）和断奏（staccato）交替会让旋律更会说话。")
    add("- **进拍/数拍**：录音前先数一小节“1、2、3、4”再进；BandLab 有节拍器/倒数（设置里打开），跟节拍器录会省很多后期。")
    add("- **叠加（叠录）**：主旋律录两遍，一左一右稍微错开，会得到自然的合唱/加厚效果；但同一旋律的叠录不要超过 2–3 条，否则会糊。")
    add("- **前奏/尾奏**：前奏可以只留伴奏 + 一点动机片段；尾奏把最后一个和弦拉长、加一点混响尾音，再整体渐弱。")
    add("")
    add("### 4.6 混音与导出（BandLab）")
    add("")
    add("- 在轨道列表里调每条轨的音量（推子）和声像（左右位置）；在轨道效果器里加 Reverb（混响）、EQ、Compressor（压缩）。")
    add("- 具体数值参考第六节「录音与混音小抄」。")
    add("- 导出：找 **Export / 导出 → WAV**（建议 44.1 kHz、16-bit 或 24-bit、立体声；MP3 选 320 kbps）。导出前听一遍整曲，确认没有爆音、没有静音段、结尾没有被硬切。")
    add("")
    add("### 4.7 手机版 BandLab 怎么做")
    add("")
    add("1. 手机应用商店搜索并安装 **BandLab**，用同一个账号登录。")
    add("2. 新建一个 Song/Project；在项目设置里把速度设为 " + f"{bpm:g} BPM" + "。")
    add("3. 通过“添加轨道/导入”把 `tracks/` 里的 MIDI 或 `preview.wav` 导入（不同版本入口不同；部分版本对 MIDI 导入支持有限，此时可以把 `preview.wav` 当参考，用内置乐器照 `score.md` 的简谱弹/录）。")
    add("4. 用内置鼓/乐器轨或手机麦克风录音，音量/声像用轨道上的滑块调整。")
    add("5. 导出/分享为 WAV 或 MP3。")
    add("")
    add("### 4.8 BandLab 常见小问题")
    add("")
    add("| 现象 | 先检查什么 |")
    add("|---|---|")
    add("| 导入后没有声音 | 轨道是否静音（M）；音量是否为 0；MIDI 轨是否指定了乐器；是否导入了空轨 |")
    add("| 速度/节奏不对 | 工程 BPM 是否被改回默认；MIDI 导入后工程速度是否自动识别，手动改回本曲 BPM |")
    add("| 鼓轨听起来是钢琴/音高怪 | 把该轨音色换成 Drum Kit/鼓组，并确认导入的是通道 9 的鼓轨 |")
    add("| 音色不好听 | 换内置音色；降低音量；加一点混响；别把高频推太亮 |")
    add("| 录音有回声 | 换安静房间、关掉外放、戴耳机、离墙远一点 |")
    add("| 导出有爆音 | 主输出推子拉低一点（留 1–3 dB 余量）；检查是否有轨音量相加过大 |")
    add("| 手机很难导入 MIDI | 用电脑网页版导入；或用手机照 `score.md` 弹奏；或先把 `preview.wav` 当伴奏参考 |")
    add("")

    # ================= 五、GarageBand 与其他 DAW =================
    add("## 五、用库乐队 GarageBand 做（Mac / iPhone / iPad）")
    add("")
    add("GarageBand（库乐队）是 Apple 设备自带的免费音乐制作软件，音色和混响都不错。")
    add("")
    add("### 5.1 Mac 版 GarageBand")
    add("")
    add("1. 打开 GarageBand → **New Project（新建项目）** → 选 **Empty Project（空项目）**。")
    add(f"2. 在顶部 LCD 显示屏区域点速度数字，把速度改成 **{bpm:g}**；点拍号/调号区域，把拍号设为 **{meter}**、调号设为 **{info['key_label']}** 对应的调（如 {info['key_text']}）。")
    add("3. 把 `tracks/` 里的 `.mid` 文件**拖进时间线**；如果提示选择轨道类型，选 **Software Instrument（软件乐器）**。每个 MIDI 文件会变成一条带音符的软件乐器轨。")
    add("4. 选中一条轨，在右侧 **Library（资源库）** 里换乐器音色（长笛、竖琴、小提琴、钢琴、合成器等）；鼓轨选 Drum Kit / 鼓组音色。")
    add("5. 用轨道头的音量/声像调整平衡；需要混响/EQ 时，在 Smart Controls 或 Mixer（混音器）里加插件：Channel EQ、Compressor，以及主混响（如 Space Designer / PlatinumVerb 之类）。")
    add("6. 录制真实乐器：新建 **Audio（音频）** 轨（左下角 + → Audio Recorder 或 Audio Track），戴耳机监听，打开节拍器/倒数，按段录音。")
    add("7. 导出：**Share（共享）→ Export Song to Disk（导出歌曲到磁盘）**，选 WAV（44.1 kHz、16/24-bit、立体声）或 MP3（320 kbps），质量选 High/Best。")
    add("")
    add("### 5.2 iPhone / iPad 版 GarageBand")
    add("")
    add("1. 打开 GarageBand → **New Song（新建乐曲）** → 选一个乐器进入轨道界面。")
    add(f"2. 点右上角“齿轮/乐曲设置”，把 **Tempo（速度）** 设为 {bpm:g}、**Time Signature（拍号）** 设为 {meter}，调号（Key）设为 {info['key_text']} 对应的调。")
    add("3. 点“轨道（Tracks）”视图 → “+” 添加音轨：可以用屏幕钢琴/智能乐器照 `score.md` 的简谱弹奏，或用 Audio Recorder 录音。")
    add("4. **MIDI 导入**：不同 iOS 版本的库乐队对 MIDI 文件导入支持不一样。如果你的版本支持，用“文件”App 把 `.mid` 分享/导入到库乐队；如果不支持，就照简谱弹，或把 `preview.wav` 导入当参考（音频导入同样在轨道界面里操作，具体入口看版本）。")
    add("5. 用轨道音量/声像和“轨道设置”里的混响、EQ 做简单混音；点分享按钮导出到“文件”。")
    add("")
    add("### 5.3 备选 DAW")
    add("")
    add("- **LMMS**（免费开源，Windows / macOS / Linux）：新建工程 → 先设速度 → 导入 MIDI。若多条轨被合并，可在导入时按通道拆分，或一次导入一个文件；用内置音色/插件（如 ZynAddSubFX、SF2 播放器）换音色。")
    add("- **Cakewalk**（Windows，免费，需要 BandLab 账号）：新建工程 → 设速度 → 文件菜单导入 MIDI（或拖入）；导入后为每条轨选音色（可用随软件提供的音源或免费合成器插件）。")
    add("- **Reaper / Logic Pro / FL Studio / Ableton Live** 等也能导入本制作包的 MIDI，方法类似：先设速度，再导 MIDI 分轨，最后换音色、混音、导出。")
    add("")
    add("### 5.4 各软件对照速查")
    add("")
    add("| 需求 | BandLab（网页/手机） | GarageBand（Mac） | GarageBand（iOS） | LMMS | Cakewalk |")
    add("|---|---|---|---|---|---|")
    add("| 设速度 | 顶部 Tempo | 顶部 LCD | 乐曲设置 | 顶部 BPM | 工程速度 |")
    add("| 导入 MIDI | 拖入/Import | 拖入时间线 | 视版本支持 | 导入 MIDI | 导入 MIDI |")
    add("| 换音色 | 轨道乐器图标 | 右侧 Library | 轨道乐器 | 插件/音色 | 轨道音源 |")
    add("| 录音 | 加 Audio 轨 | 加 Audio 轨 | Audio Recorder | 音频轨 | 音频轨 |")
    add("| 混音 | 轨道推子+效果 | Mixer+插件 | 轨道音量+混响 | 混音器 | 混音器 |")
    add("| 导出 | Export WAV/MP3 | Share → Export | 分享导出 | Export | Export |")
    add("")

    # ================= 六、录音与混音 =================
    add("## 六、录音与混音小抄（保存这一节，录完随时回看）")
    add("")
    add("### 6.1 录音小抄")
    add("")
    add("- **环境**：挑一个安静、没有明显回声的房间；关掉风扇/空调/窗户；离墙远一点；地毯、窗帘、被子都能吸音。")
    add("- **设备**：手机自带麦克风就够起步；想更好，可以用 USB 麦克风或音频接口。耳机监听用有线更稳。")
    add("- **距离与角度**：嘴/乐器离麦克风 15–30 厘米，稍微斜一点（不要正对喷气）；麦克风不要放得太远，否则房间回声会变多。")
    add("- **音量（电平）**：录的时候峰值别超过 **-6 dB**，留足余量；看电平表，最大声的地方接近但不碰顶。")
    add("- **监听**：戴耳机听伴奏，麦克风只收你的演奏，不要把伴奏录进去。")
    add("- **多录几条**：同一段录 2–3 条，挑最好的或拼起来；不要指望一次完美。")
    add("- **对齐**：先数一小节拍子再进；打开节拍器/倒数；录完如果晚了/早了，用 DAW 的吸附/量化或手动拖动对齐。")
    add("- **多轨/分段**：按 A、A′、B、A″、尾奏分段录音，每段单独编辑；前奏/尾奏可以只录伴奏。")
    add("- **环境声**：录完先静音听 5 秒，确认没有明显底噪、没有电脑风扇/手机震动声；有的话开降噪或重录。")
    add("- **保护听力**：耳机音量别开太大，录音时听清就够。")
    add("")
    add("### 6.2 混音小抄：先平衡，再美化")
    add("")
    add("**推荐的混音顺序**：① 调音量平衡 → ② 摆声像 → ③ 用 EQ 去掉多余频段 → ④ 压缩（可选）→ ⑤ 加混响/延迟 → ⑥ 自动化（音量起伏）→ ⑦ 总线/导出检查。")
    add("")
    add("**① 音量平衡参考**（以主旋律为 0 dB 基准，按你的听感微调）：")
    add("")
    add("| 声部 | 相对主旋律的大致位置 | 说明 |")
    add("|---|---|---|")
    add("| 主旋律 lead | 0 dB（最前） | 整首歌最清楚的声音，别让任何伴奏盖过它 |")
    add("| 和声/琶音 harmony | -6 ~ -10 dB | 铺底要退后；琶音颗粒要能听见但不能抢 |")
    add("| 低音 bass | -4 ~ -7 dB | 要有存在感但别轰头；和底鼓一起听是否打架 |")
    add("| 鼓组 kick/snare | -3 ~ -8 dB | 底鼓、军鼓相对更靠前；镲片要轻 |")
    add("| 铺底 pad/choir/strings | -10 ~ -14 dB | 铺满空间、退到后面，别糊住中频 |")
    add("| 打击乐细节 hats/tambourine | -12 ~ -18 dB | 轻轻点缀，不要刺耳 |")
    add("")
    add("**② 声像**：主旋律、底鼓、军鼓、贝斯放正中间（0）；和声/琶音/吉他放左或右 20%–40%；铺底/弦乐左右铺开；同一时间左右两边都要有声音，不要全挤在一边。")
    add("")
    add("**③ EQ 常见做法**：")
    add("")
    add("| 问题 | 做法 |")
    add("|---|---|")
    add("| 声音浑浊、发闷 | 给非低音乐器加高通（主旋律 100–150 Hz 以下切掉；铺底 150–250 Hz 以下切掉） |")
    add("| 中频“糊” | 在 250–400 Hz 稍微减 2–3 dB（尤其铺底/琶音） |")
    add("| 主旋律不够亮、出不来 | 在 2–5 kHz 轻微提升 1–3 dB；更靠前可以直接提音量 |")
    add("| 齿音/高频刺耳 | 在 6–10 kHz 用窄带减 2–4 dB，或降低镲片/合成器音量 |")
    add("| 低频轰头 | 贝斯/底鼓在 60–100 Hz 附近稍减，或让两者频段错开；整体低频别堆太多 |")
    add("| 声音单薄 | 低频不足可轻微补 100–250 Hz（别过量），或加一点饱和/合唱 |")
    add("")
    add("> 原则：**能减就不加**；一次只改一点，边改边对比；不要同时大动 EQ 和压缩。")
    add("")
    add("**④ 压缩（让音量更稳、更有冲击力）**：常见起点：比率 2:1–4:1，启动 10–30 ms，释放 80–200 ms，压掉 2–4 dB 即可。鼓组可用稍快启动+稍慢释放获得冲击力；人声/主旋律轻微压缩更稳；**不要压过头**（听起来发扁、没有起伏就过了）。")
    add("")
    add("**⑤ 混响 / 延迟**：")
    add("")
    add("| 声部 | 混响类型 | 建议时长 | 湿声比例 |")
    add("|---|---|---|---|")
    add("| 主旋律 | 房间/短板式 | 0.8–1.4 秒 | 10%–20% |")
    add("| 和声/琶音 | 房间/板式 | 1.0–1.8 秒 | 15%–25% |")
    add("| 铺底/弦乐/合唱 | 大厅 | 1.8–3.0 秒 | 20%–35% |")
    add("| 鼓组 | 短房间 | 0.5–0.9 秒 | 5%–15% |")
    add("| 贝斯 | 基本不加，或极少 | — | 0%–5% |")
    add("")
    add("- 混响是“空间感”，不是“效果越大越好”：湿声盖过干声就会糊。")
    add("- 延迟（Delay）可以给主旋律加一点回声（附点八分/四分），让声音更宽；但别影响咬字和节奏。")
    add("- 混响回授可以切掉 200–300 Hz 以下的低频，防止糊。")
    add("")
    add("**⑥ 自动化（Automation）**：照着曲式的能量做整体起伏——前奏低一点、A/A′ 逐渐加、B 推高、A″ 最满、尾奏收回。最简单的做法：画主音量曲线，或逐段调各轨推子；最后 1–2 秒做淡出。")
    add("")
    add("**⑦ 导出设置**：")
    add("")
    add("- 格式：WAV，**44.1 kHz**、16-bit（分享/上传够用）或 24-bit（存档更好）、**立体声**。")
    add("- MP3：320 kbps，方便发给朋友/传网盘；平台上架尽量交 WAV。")
    add("- 峰值：主输出不要超过 **-1 dB**（避免削波）；整体响度大致 -14 LUFS 左右（各平台标准会变，听感舒服、不爆音最重要）。")
    add("- 开头留 0.1–0.2 秒、结尾留 0.3–1 秒余音；不要硬切。")
    add("- 导出后**用手机外放和耳机各听一遍**，检查：主旋律是否清楚、低频是否轰、有没有爆音/断电/不平衡。")
    add("")
    add("### 6.3 本曲混音要点")
    add("")
    for tip in style_note.get("mix", []):
        add(f"- {tip}")
    if instruments:
        add(f"- 本曲乐器：{'、'.join(instruments)}。先把每件乐器该做什么想清楚，再决定音量；宁少勿多。")
    add("- 如果只有 1–2 件乐器，重点是把主旋律做得有细节（力度、呼吸、颤音），而不是硬加东西。")
    add("")
    add("### 6.4 常见问题排查表")
    add("")
    add("| 听起来… | 可能原因 | 怎么办 |")
    add("|---|---|---|")
    add("| 糊成一团 | 铺底/混响太多、中低频堆叠 | 拉低铺底音量；给非低音乐器加高通；混响湿声减小 |")
    add("| 主旋律被埋 | 主旋律音量不够；伴奏在同频段太满 | 提主旋律或降伴奏；在 2–5 kHz 给主旋律让位；主旋律居中 |")
    add("| 刺耳 | 高频太多、镲片/合成器太亮、音量大 | 降 6–10 kHz；降低相关轨道音量；检查手机外放 |")
    add("| 没低音/单薄 | 贝斯/底鼓太轻（小音箱听不出低频） | 稍微提贝斯；让贝斯中低频（80–200 Hz）有内容 |")
    add("| 轰头/扑扑响 | 低频太多、低频乐器挤在一起 | 贝斯与底鼓错开频段；整体低频减一点 |")
    add("| 有咔哒声 | 音频片段没对齐、硬切、增益突变 | 在切点加几毫秒淡入淡出；对齐小节线 |")
    add("| 有电流/底噪 | 麦克风质量、接地、环境噪声 | 换位置/换设备；录音时开降噪；避开劣质电源 |")
    add("| 听着累/没起伏 | 全程一样响；没有能量曲线 | 做自动化：前奏轻、B 推高、尾奏收；主旋律做力度变化 |")
    add("| 像 MIDI 不像真人 | 音色太干、没有力度/呼吸 | 加一点混响；用真实乐器替换；调整力度和起音 |")
    add("")

    # ================= 七、封面、标题与发布 =================
    add("## 七、封面、标题与发布")
    add("")
    add("### 7.1 标题")
    add("")
    add(f"- 当前标题：**《{title}》**")
    if ctx["title_options"]:
        add("- 备选标题（也在 `titles.txt` 里）：")
        for t in ctx["title_options"]:
            add(f"  - {t}")
        add("- 选一个最像“这首歌”的名字；想换标题可以回到谱梦师用一句话改（如“标题改成 ……”），也可以直接在发布平台填写时改。")
    add("- 起名小技巧：短（2–6 个字最好记）、有画面感、和曲风/情绪呼应；不确定就多念几遍，听哪个顺口。")
    add("")
    add("### 7.2 封面（三种方案）")
    add("")
    add("- **方案 A：直接用**。本制作包里的 `cover.png` 是 1024×1024 的成品封面，可以直接上传。")
    add("- **方案 B：自己设计**。用 Canva、稿定设计、美图秀秀、PPT、Photoshop 等：新建 1024×1024 或 3000×3000 的正方形画布，照 `cover_prompt.txt` 里的配色和排版建议；标题用中文字体（思源宋体/华文中宋/微软雅黑粗体等），副标题放标语，角落放风格英文名。")
    add("- **方案 C：用 AI 出图**。打开 `cover_prompt.txt`，把里面的英文提示词复制给 AI 绘图工具（Midjourney、DALL·E、即梦、通义万相、Stable Diffusion 等），生成无字底图，再用设计工具把标题叠上去。提示词里已经写明“no text”，能大幅减少乱码字。")
    add("")
    add("封面要点：")
    add("- 主体清楚、缩到手机小图也能认出来；标题和背景对比要够（浅底深字 / 深底浅字）。")
    add("- 四周留安全边距，别把标题贴边；不要堆太多元素。")
    add("- 不要使用未授权的明星照片、影视截图、他人专辑封面或版权图片。")
    add("- AI 生成的图片，发布时按平台要求标注；保留生成记录/提示词（`cover_prompt.txt` 就是记录）。")
    add("")
    add("### 7.3 发布前检查清单")
    add("")
    add("- [ ] 音频：无爆音、无长静音、开头结尾不突兀、整体音量舒服；导出的 WAV 和上传的版本一致。")
    add("- [ ] 曲名/艺人名/简介/标签填写完整；标题和封面上的字一致。")
    add("- [ ] 封面：正方形、清晰、无未授权素材；若用 AI 图，按平台要求标注。")
    add("- [ ] 作品说明里写明：曲风、情绪、使用的 AI 工具（谱梦师 MuseSmith / Suno 等），以及哪些部分是你自己演奏/录制的。")
    add("- [ ] 版权：旋律与编曲由 AI 辅助生成，你修改、录制和混音的部分归你；不要上传未经授权的采样或翻唱。")
    add("- [ ] 如果是课程作业：按老师要求说明 AI 使用方式、你的修改和反思。")
    add("")
    add("### 7.4 作品简介模板（可直接改）")
    add("")
    add(f"**中文**：")
    add("")
    add(f"> 《{title}》是一首{style_name}风格的作品，情绪是“{mood}”。它从一个叫「{motif.get('name') or '核心动机'}」的小动机出发，经过 A–A′–B–A″ 的展开，像一段有起伏的小故事。编曲用到了{'、'.join(instruments) if instruments else '多种乐器'}，BPM {bpm:g}，{info['key_label']}。整首歌由我借助谱梦师 MuseSmith 完成作曲草稿与校验，再在（BandLab / 库乐队）里调整音色、混音（并按需要录制了……）。欢迎戴耳机听。")
    add("")
    add("**English（可选）**：")
    add("")
    add(f"> \"{title}\" is a {style_en or 'genre-blending'} piece with a mood of {mood}. Built from a small motif called \"{motif.get('name') or 'the core motif'}\", it unfolds through an A–A′–B–A″ form at {bpm:g} BPM in {info['key_label']}. Drafted with MuseSmith, then arranged and mixed in (BandLab / GarageBand). Best enjoyed with headphones.")
    add("")
    add("### 7.5 发布渠道（以各平台最新规则为准）")
    add("")
    add("- **音乐平台**：网易云音乐人、QQ 音乐开放平台、抖音/汽水音乐、哔哩哔哩、小红书、YouTube、Spotify 等；有的需要实名认证或通过发行商上传，按平台指引操作即可。")
    add("- **社交平台**：先发一小段试听/封面图，配一句“这首歌讲什么”，再放完整版链接。")
    add("- **课程提交**：建议同时提交 `preview.wav`、`cover.png`、`score.md`、`guide.md` 和你的制作说明（做了什么修改、遇到什么问题、怎么解决的）。")
    add("")

    # ================= 八、Suno =================
    add("## 八、让 AI 唱出来（Suno 等工具）")
    add("")
    add("Suno（`suno.com`）可以根据文字提示生成带人声或纯器乐的歌曲。把它当作“另一个制作人”：用它把你对这首歌的感觉做成一个 AI 演唱版本，**不保证与我们的旋律完全一致**（见下方说明）。")
    add("")
    add("### 8.1 本曲的 Suno 提示词（来自工程 suno 字段）")
    add("")
    style_prompt = str(ctx["suno"].get("style_prompt") or "").strip()
    lyrics = str(ctx["suno"].get("lyrics") or "").strip()
    exclude = str(ctx["suno"].get("exclude") or "").strip()
    if not style_prompt:
        style_prompt = f"{style_en or style_name}, {mood}, {bpm:g} BPM, {', '.join(instruments) if instruments else 'instrumental'}"
    if not lyrics:
        lyrics = "[Instrumental]"
    add("**Style of Music（风格提示词）**：")
    add("")
    add("```text")
    add(style_prompt)
    add("```")
    add("")
    add("**Lyrics（歌词）**：")
    add("")
    add("```text")
    add(lyrics)
    add("```")
    add("")
    add("**Exclude Styles（排除风格）**：")
    add("")
    add("```text")
    add(exclude or "（无）")
    add("```")
    add("")
    if lyrics.strip().lower() in ("[instrumental]", "instrumental", "[inst]"):
        add("> 本曲默认是**纯器乐**：歌词栏填 `[Instrumental]`，风格提示里保留 `instrumental`。如果生成结果里出现了人声，可以在排除风格里加上 `vocals, singing, voice`（或在界面里关闭人声/选择纯音乐模式）。")
    add("")
    add("### 8.2 操作步骤（界面可能随版本变化，找意思相同的按钮）")
    add("")
    add("1. 打开 Suno 网站并注册/登录（免费额度有限，够体验；具体以网站为准）。")
    add("2. 点击 **Create**（创建），打开创作页。")
    add("3. 切到 **Custom / Custom Mode（自定义模式）**，这样能分别填风格、歌词和排除项。")
    add("4. 把「Style of Music」粘贴成上面的风格提示词；把「Lyrics」粘贴成上面的歌词。")
    add("5. 如果界面有 **Exclude Styles / Negative Tags**，粘贴上面的排除项；没有的话，把排除项里的关键词（如 `no vocals`）追加到风格提示词末尾。")
    add("6. 点击 **Create** 生成（通常一次给两个版本），试听、挑选，必要时再生成。")
    add("7. 满意后下载音频/视频；想改就换提示词或换歌词再生成。")
    add("")
    add("### 8.3 提示词小抄（想改感觉时用）")
    add("")
    add("- **更燃/更有冲击**：加 `driving, energetic, anthemic, powerful drums`；减：`gentle, mellow`。")
    add("- **更安静/更治愈**：加 `intimate, soft, acoustic, gentle, ambient`；减：`heavy drums, distorted guitar`。")
    add("- **换主奏乐器**：把 `tin whistle` 换成 `violin` / `erhu` / `electric guitar` 等，并保留曲风词。")
    add("- **想要人声**：在歌词栏写带结构标签的歌词（见 8.4），并在风格里加 `male vocal` / `female vocal`；不想要人声就把 `instrumental` 写清。")
    add("- **速度**：风格提示里保留 `{bpm:g} BPM` 或写 `fast/slow tempo`；Suno 不一定会严格遵守数字，但能影响感觉。")
    add("- **保持风格一致**：一次只改一两个词，比较两次结果，别一次全改。")
    add("")
    add("### 8.4 想让人声唱？歌词结构模板")
    add("")
    add("AI 生成的人声歌曲更适合用带结构标签的歌词；Suno 会按标签安排段落。你可以用下面的模板，把内容换成你想说的话（也可以从本曲的曲式和情感出发）：")
    add("")
    add("```text")
    add("[Intro]")
    add("(器乐 / 环境声，几秒)")
    add("")
    add("[Verse 1]")
    add("（主歌：讲一个画面或一个故事的开头，4 句左右）")
    add("")
    add("[Chorus]")
    add("（副歌：整首歌最想让人记住的 2–4 句，可以重复）")
    add("")
    add("[Verse 2]")
    add("（主歌第二段：补充细节或转折）")
    add("")
    add("[Chorus]")
    add("（副歌再出现）")
    add("")
    add("[Bridge]")
    add("（桥段：换个角度或情绪，1–2 句）")
    add("")
    add("[Outro]")
    add("（尾奏：收尾，可重复副歌最后一句或渐弱）")
    add("```")
    add("")
    add("- 结构标签用英文方括号，如 `[Verse]`、`[Chorus]`；歌词内容可以用中文（Suno 支持多语言，发音和效果会因版本而不同，建议先试一小段）。")
    add("- 歌词尽量口语、有画面、有重复的钩子；一句别太长，方便演唱。")
    add("- 想保留纯器乐就继续用 `[Instrumental]`，不需要写歌词。")
    add("")
    add("### 8.5 重要限制与版权说明")
    add("")
    add("- **Suno 不会照着我们的旋律唱**：它主要按风格提示和歌词重新创作。想保留本曲旋律，请用我们的 MIDI 分轨自己录/找歌手/用歌声合成工具；或者把 `preview.wav` 作为参考音频（若平台支持 audio/cover 类似功能）来引导，但结果仍可能变化。")
    add("- **不要直接上传别人的作品/采样**当作自己的；生成的歌词与旋律也要注意版权与平台规则。")
    add("- **AI 使用声明**：课程作业或公开发布时，建议写明你使用了哪些 AI 工具（谱梦师 MuseSmith、Suno 等）以及你做了哪些修改、录制和混音。")
    add("- **平台条款**：免费/付费额度、商用权限、下载方式会变化，使用前看当前官网说明。")
    add("")
    add("### 8.6 把 AI 人声和你的工程合在一起（可选进阶）")
    add("")
    add("1. 从 Suno 下载音频（WAV/MP3），导入到你的 DAW。")
    add("2. 如果它的人声版本速度和本曲不一致，可以只取一段做采样/和声层，或者把工程速度对齐到它的速度。")
    add("3. 若要做完整“人声版”，更稳的做法是：用本曲的伴奏（去掉 lead 或把 lead 降为和声）+ 你或朋友的演唱 / Suno 的人声；注意声像与音量，人声永远在最前。")
    add("4. 最后统一做母带检查（峰值、响度、淡入淡出），再导出。")
    add("")

    # ================= 九、下一步 =================
    add("## 九、下一步可以怎么改")
    add("")
    add("**A. 回到谱梦师，用一句话改**（改完会重新渲染预览、重画封面、重打制作包）：")
    add("")
    add("- “B 段更活泼一点” / “前奏温柔一点” → 调整段落能量，重写该段旋律。")
    add("- “节奏快一点” / “慢一点” → 调整 BPM（50–180）。")
    add("- “加一把小提琴” / “去掉竖琴” / “把竖琴换成钢琴” / “主旋律换成小提琴” → 换配器。")
    add("- “B 段重新生成” / “整首重新生成” → 换一版旋律。")
    add("- “标题改成《……》” / “换一个标题” → 换标题并同步封面。")
    add("- “情绪改成温柔一点” / “改成简单版” → 调整氛围/复杂度。")
    add("")
    add("**B. 自己在 DAW 里改**：")
    add("")
    add("- 换和声：把某一小节的和弦换成别的同调和弦（参考 `score.md` 第八节）；一次换一小节，听是否顺。")
    add("- 改节奏：把某个乐句的八分音符改成四分/十六分，或加切分；保持强拍对齐。")
    add("- 加段落：复制 A 段改成 A3、或在 B 前后加一段过渡；注意能量曲线。")
    add("- 改配器：把合成器换成真实乐器，或加和声叠唱/八度叠奏。")
    add("")
    add("**C. 学习建议**：")
    add("")
    add("- 每次只改一个变量（一个乐器、一个小节、一个参数），对比听感，记下结论。")
    add("- 把每版导出都留档（v1、v2……），隔一天再听，更容易判断好坏。")
    add("- 遇到“为什么这样写好听”的问题，可以回谱梦师问制作人，或查 `score.md`、音乐小课堂。")
    add("")

    # ================= 十、术语表 / FAQ =================
    add("## 十、术语表与常见问题")
    add("")
    add("| 术语 | 大白话解释 |")
    add("|---|---|")
    add("| 动机 Motif | 2–5 个音的小记忆点，像一句话的开头；整首歌从它长出来 |")
    add("| 乐句 Phrase | 几个动机连成的一小段旋律，通常 2–4 小节，像一句话 |")
    add("| 曲式 Form | 整首歌的段落安排（前奏—A—A′—B—A″—尾奏） |")
    add("| 能量 Energy | 一段音乐“有多满、多响、多热闹”的主观量；编曲用它做起伏 |")
    add("| BPM | 每分钟的拍数；数字越大越快 |")
    add("| 拍号 Meter | 每小节有几拍、以什么音符为一拍，如 4/4、6/8 |")
    add("| 调式 / 调号 Key | 这首歌以哪个音为中心、用哪条音阶；简谱写 1=D 就是 D 调 |")
    add("| 音阶 Scale | 调内 7 个音的顺序；旋律用它们就不容易“跑调” |")
    add("| 和弦 Chord | 几个音同时发声；如 D 大三和弦 = D + F# + A |")
    add("| 和弦进行 Progression | 和弦按顺序排下去，如 D | G | D | A |")
    add("| 琶音 Arpeggio | 把和弦音拆开依次弹，而不是同时按 |")
    add("| 织体 Texture | 多个声部怎么叠在一起（谁在前、谁垫后） |")
    add("| 配器 Instrumentation | 选哪些乐器、各干什么 |")
    add("| MIDI | 记录“哪个音、什么时候、多长、多响”的乐谱数据，不含声音本身 |")
    add("| DAW | 数字音频工作站，用来录音、编曲、混音（BandLab、GarageBand 等） |")
    add("| 分轨 Stem | 每条乐器轨单独一段音频/MIDI；本制作包每轨一个 .mid |")
    add("| 声像 Pan | 声音在左耳/右耳的位置；中间就是 0 |")
    add("| 混响 Reverb | 声音在空间里的回声余韵；让声音融在一起、有空间感 |")
    add("| 延迟 Delay | 声音延后重复的回声效果 |")
    add("| 压缩 Compressor | 把太响的部分压小、让整体更稳更紧的效果器 |")
    add("| 母带 Mastering | 最后整体处理，让音量、音色、响度适合发布 |")
    add("| 简谱 | 用 1–7 表示音级的记谱法；本制作包的 score.md 使用“数字 + 拍数”格式 |")
    add("| 干声 / 湿声 | 没加混响的原声 / 加了混响后的声音；混音就是平衡两者 |")
    add("")
    add("### 常见问题（FAQ）")
    add("")
    add("- **我完全不会乐器，也能做吗？** 能。用 BandLab 导入 MIDI 分轨、换音色、调音量、导出，就已经是“你的版本”了；再进一步可以用手机录一段哼唱或环境声加进去。")
    add("- **`preview.wav` 听起来有点“电子味”，正常吗？** 正常。预览是用代码合成的音色，目的是让你听清旋律与结构。换成 DAW 里的真实音色/自己录制后，质感会明显提升。")
    add("- **MIDI 导入后为什么是钢琴声？** MIDI 只记录音符，音色由 DAW 决定；给轨道指定乐器音色即可。鼓轨记得选鼓组音色。")
    add("- **为什么我的工程速度和预览不一样？** 检查工程 BPM 是否设为 " + f"{bpm:g}" + "，以及导入 MIDI 后工程是否自动更改了速度。")
    add("- **可以商用/发布吗？** 请遵守你所用的 AI 工具与发布平台的条款，保留 AI 使用声明，不使用未授权素材。")
    add("- **学习这个作业能收获什么？** 你会亲历“输入想法 → Agent 规划 → 生成 → 校验修正 → 渲染 → 交付 → 局部修改”的完整流程，并学会用 DAW 把 AI 草稿变成自己的作品。")
    add("")

    # ================= 十一、技术说明 =================
    add("## 十一、这份制作包是怎么来的（技术说明）")
    add("")
    add("- **作曲**：谱梦师根据曲风、乐器、情绪、时长，从动机出发生成 6 段式曲式、每小节和弦、主旋律、和声/低音/节奏轨，并检查调内音、音域、强拍和弦音、时长等规则；发现问题会自动修正后再生效。")
    add("- **预览音频**：`preview.wav` 是 44.1 kHz、16-bit、立体声 WAV；时长严格等于“总拍数 × 60 ÷ BPM”；用 numpy 合成 25 种乐器音色，含打击乐/定音鼓、混响、声像、力度与段落能量，峰值归一化到约 0.9，不削波。合成是确定性的：同样的工程数据会得到同样的音频（随机数由工程 seed 派生）。")
    add("- **MIDI 分轨**：每条轨一个标准 MIDI 文件（format 0，480 ticks/四分音符），含速度、拍号、调号、段落 marker、音轨名、Program Change、Note On/Off，打击乐在通道 9（第 10 通道）。")
    add("- **简谱**：由 lead 轨的真实音符按小节切分生成（`score.md`）；简谱数字与音名和音频里的主旋律一一对应；括号里的拍数精确到实际时值。")
    add("- **封面**：程序化生成（Pillow），1024×1024；按曲风调色板与场景构图，含中文标题、英文风格名、标语与乐器；同时生成 `cover_prompt.txt` 供 AI 出图使用。")
    add(f"- **本曲数据**：BPM {bpm:g}、拍号 {meter}、调号 {info['display_label']}、总拍数 {fmt_beats(total_beats)}、{total_bars} 小节、{len(tracks)} 条轨、{len(chords)} 个和弦；生成时间：{project.get('created_at') or '—'}。")
    add("")
    add("---")
    add("")
    add("*本指南由谱梦师 MuseSmith 自动生成，配合 `preview.wav`、`tracks/`、`score.md`、`cover.png`、`suno_prompt.txt` 一起使用。祝你做出喜欢的版本！*")
    add("")
    return "\n".join(L) + "\n"


def _clamp_pan(pan: float) -> str:
    p = max(-1.0, min(1.0, pan))
    if abs(p) < 0.05:
        return "中间"
    side = "左" if p < 0 else "右"
    return f"{side} {abs(p) * 100:.0f}%"


def write_guide(project: dict, out_dir) -> str:
    """写 <out_dir>/guide.md；返回 "guide.md"。"""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    write_text_atomic(out_path / "guide.md", _build_guide(project))
    return "guide.md"


__all__ = ["write_guide"]
