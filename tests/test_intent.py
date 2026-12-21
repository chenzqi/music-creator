"""intent.py 单元测试：中文指令解析（修改动作 + 新歌参数 + 知识问答判定）。

运行：$PY -m unittest tests.test_intent -v    （或 discover -s tests）
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent.agent import intent  # noqa: E402

NAMES = {
    "fiddle": "小提琴",
    "harp": "竖琴",
    "drum_kit": "架子鼓",
    "bodhran": "宝思兰鼓",
    "bass": "贝斯",
    "tin_whistle": "锡笛",
    "voice": "人声",
    "piano": "钢琴",
    "acoustic_guitar": "木吉他",
    "electric_guitar": "电吉他",
    "flute": "长笛",
}

PROJECT = {
    "bpm": 96,
    "mood": "雨夜、温暖",
    "complexity": "standard",
    "title": "雨落凯尔特",
    "title_options": ["雨落凯尔特", "雾谷锡笛", "风从海上来"],
    "instruments": [
        {"id": "tin_whistle", "name": "锡笛", "role": "lead"},
        {"id": "harp", "name": "竖琴", "role": "harmony"},
        {"id": "bodhran", "name": "宝思兰鼓", "role": "rhythm"},
    ],
    "form": [
        {"id": "intro", "energy": 0.42},
        {"id": "A", "energy": 0.68},
        {"id": "A2", "energy": 0.76},
        {"id": "B", "energy": 0.88},
        {"id": "A3", "energy": 0.92},
        {"id": "outro", "energy": 0.4},
    ],
    "style": {"id": "celtic", "name": "凯尔特民谣"},
}


def parse(text, project=PROJECT):
    return intent.parse_intent(text, project, NAMES)


def types(result):
    return [a.get("type") for a in result["actions"]]


class TestSongParams(unittest.TestCase):
    """新歌描述 → 参数抽取。"""

    def test_celtic_rainy_night(self):
        p = intent.extract_song_params("做一首雨夜的凯尔特民谣，用锡笛和竖琴，60秒，简单一点，情绪温暖怀旧")
        self.assertEqual(p["style_id"], "celtic")
        self.assertEqual(p["instruments"], ["tin_whistle", "harp"])
        self.assertEqual(p["duration_seconds"], 60)
        self.assertEqual(p["complexity"], "simple")
        self.assertIn("温暖", p["mood"])
        self.assertIn("怀旧", p["mood"])

    def test_baroque_with_title(self):
        p = intent.extract_song_params("做一首30秒的巴洛克，标题叫《雾中花园》")
        self.assertEqual(p["style_id"], "baroque")
        self.assertEqual(p["duration_seconds"], 30)
        self.assertEqual(p["title"], "雾中花园")
        self.assertNotIn("instruments", p)

    def test_rock_with_bpm_and_instrument(self):
        p = intent.extract_song_params("来一首摇滚，速度110，加一把电吉他")
        self.assertEqual(p["style_id"], "rock")
        self.assertEqual(p["bpm"], 110)
        self.assertIn("electric_guitar", p["instruments"])

    def test_egyptian_90s_mysterious(self):
        p = intent.extract_song_params("做一首1分半的埃及风格，情绪神秘")
        self.assertEqual(p["style_id"], "egyptian")
        self.assertEqual(p["duration_seconds"], 90)
        self.assertEqual(p["mood"], "神秘")

    def test_vague_request(self):
        self.assertEqual(intent.extract_song_params("随便做一首"), {})

    def test_negated_instrument_is_skipped(self):
        p = intent.extract_song_params("做一首融合风格的歌，不要鼓，用古筝和二胡")
        self.assertEqual(p["style_id"], "fusion")
        self.assertIn("guzheng", p["instruments"])
        self.assertIn("erhu", p["instruments"])
        self.assertNotIn("drum_kit", p["instruments"])

    def test_duration_variants(self):
        cases = {
            "做一首两分钟的歌": 120,
            "来一首半分钟的": 30,
            "做一首1分30秒的": 90,
            "做一首1分半的": 90,
            "做一首两分半的": 150,
            "做一首90秒的": 90,
            "做一首60s的": 60,
            "做一首四十五秒的": 45,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(intent.extract_song_params(text).get("duration_seconds"), expected)
        # “十分好听”不是 10 分钟
        self.assertNotIn("duration_seconds", intent.extract_song_params("做一首十分好听的歌"))

    def test_complexity(self):
        self.assertEqual(intent.extract_song_params("做一首简单的巴洛克").get("complexity"), "simple")
        self.assertEqual(intent.extract_song_params("做一首标准编配的巴洛克").get("complexity"), "standard")

    def test_style_aliases(self):
        expected = {
            "凯尔特": "celtic",
            "中世纪": "medieval",
            "巴洛克": "baroque",
            "古埃及": "egyptian",
            "歌剧": "opera",
            "摇滚": "rock",
            "流行": "pop",
            "现代融合": "fusion",
        }
        for alias, sid in expected.items():
            with self.subTest(alias=alias):
                self.assertEqual(intent.find_styles(alias), [sid])

    def test_lead_instrument_aliases(self):
        p = intent.extract_song_params("来一首歌，用锡笛、小提琴、竖琴、长笛和笛子")
        self.assertIn("fiddle", p["instruments"])
        self.assertIn("harp", p["instruments"])
        self.assertIn("flute", p["instruments"])
        self.assertIn("dizi", p["instruments"])
        # “大提琴”不应被识别成“提琴/小提琴”
        p2 = intent.extract_song_params("来一首歌，用大提琴")
        self.assertEqual(p2["instruments"], ["cello"])


class TestKnowledgeRouting(unittest.TestCase):
    """无工程时：知识问答 vs 新歌。"""

    def test_questions_are_knowledge(self):
        for text in [
            "动机是什么",
            "B 段是什么",
            "为什么小调忧伤",
            "介绍一下凯尔特",
            "你好",
            "推荐一个适合新手的乐器",
            "制作包里有什么",
            "8 种曲风有哪些",
            "锡笛是什么乐器",
            "你能做什么",
            "为什么要生成一首歌",
        ]:
            with self.subTest(text=text):
                self.assertTrue(intent.looks_like_knowledge_question(text, None))

    def test_song_requests_are_not_knowledge(self):
        for text in ["我想听凯尔特", "帮我做一首新歌。", "做一首凯尔特", "生成凯尔特", "来一首摇滚", "B 段更活泼", "来点凯尔特"]:
            with self.subTest(text=text):
                self.assertFalse(intent.looks_like_knowledge_question(text, None))

    def test_params_force_song(self):
        self.assertFalse(intent.looks_like_knowledge_question("请帮我做一首新歌。", {"style_id": "celtic"}))


class TestModifyIntents(unittest.TestCase):
    """修改指令 → actions。"""

    def test_energy_section(self):
        r = parse("B 段更活泼")
        self.assertEqual(r["actions"], [{"type": "set_energy", "section": "B", "delta": 0.12}])
        self.assertIn("B 段", r["summary"])
        self.assertTrue(r["understood"])

    def test_energy_synonyms(self):
        for text in ["副歌更燃一点", "高潮更激烈", "B段更有活力", "把 B 段改得更燃"]:
            with self.subTest(text=text):
                r = parse(text)
                self.assertEqual(types(r), ["set_energy"])
                self.assertEqual(r["actions"][0]["section"], "B")
                self.assertGreater(r["actions"][0]["delta"], 0)

    def test_energy_down(self):
        for text in ["B 段温柔一点", "副歌安静一点", "把 B 段收一点", "高潮舒缓一点"]:
            with self.subTest(text=text):
                r = parse(text)
                self.assertEqual(types(r), ["set_energy"])
                self.assertEqual(r["actions"][0]["section"], "B")
                self.assertLess(r["actions"][0]["delta"], 0)

    def test_energy_without_section_applies_all(self):
        r = parse("让它更有活力")
        self.assertEqual(types(r), ["set_energy"] * 6)
        self.assertEqual([a["section"] for a in r["actions"]], intent.SECTIONS)
        self.assertIn("整首", r["summary"])

    def test_section_aliases(self):
        cases = {
            "前奏安静一点": "intro",
            "A 段更活泼": "A",
            "A′段更活泼": "A2",
            "A2段更活泼": "A2",
            "尾奏收一点": "outro",
            "A″段更活泼": "A3",
            "A3 段更活泼": "A3",
        }
        for text, sec in cases.items():
            with self.subTest(text=text):
                r = parse(text)
                self.assertEqual(types(r), ["set_energy"])
                self.assertEqual(r["actions"][0]["section"], sec)

    def test_multi_action_one_sentence(self):
        r = parse("B 段更活泼，加一把小提琴")
        self.assertEqual(types(r), ["set_energy", "add_instrument"])
        self.assertEqual(r["actions"][1], {"type": "add_instrument", "instrument_id": "fiddle"})
        self.assertIn("活泼", r["summary"])
        self.assertIn("小提琴", r["summary"])

    def test_multi_action_long(self):
        r = parse("B 段更活泼，加一把小提琴，节奏快一点，再加个贝斯")
        self.assertEqual(
            r["actions"],
            [
                {"type": "set_energy", "section": "B", "delta": 0.12},
                {"type": "add_instrument", "instrument_id": "fiddle"},
                {"type": "set_bpm", "value": 104},
                {"type": "add_instrument", "instrument_id": "bass"},
            ],
        )

    def test_bpm(self):
        self.assertEqual(parse("节奏快一点")["actions"], [{"type": "set_bpm", "value": 104}])
        self.assertEqual(parse("快一点")["actions"], [{"type": "set_bpm", "value": 104}])
        self.assertEqual(parse("慢一点")["actions"], [{"type": "set_bpm", "value": 88}])
        self.assertEqual(parse("放慢一点")["actions"], [{"type": "set_bpm", "value": 88}])
        self.assertEqual(parse("速度调到 120")["actions"], [{"type": "set_bpm", "value": 120}])
        self.assertEqual(parse("BPM 改成 132")["actions"], [{"type": "set_bpm", "value": 132}])
        # 夹在 50–180
        self.assertEqual(parse("快一点", {**PROJECT, "bpm": 176})["actions"], [{"type": "set_bpm", "value": 180}])
        self.assertEqual(parse("慢一点", {**PROJECT, "bpm": 52})["actions"], [{"type": "set_bpm", "value": 50}])

    def test_add_instrument(self):
        for text in ["加一把小提琴", "加入小提琴", "增加一把小提琴", "再来点小提琴", "把小提琴加进来", "我想加个小提琴"]:
            with self.subTest(text=text):
                self.assertEqual(parse(text)["actions"], [{"type": "add_instrument", "instrument_id": "fiddle"}])

    def test_remove_instrument(self):
        for text in ["去掉竖琴", "删掉竖琴", "不要竖琴了", "把竖琴去掉", "移除竖琴"]:
            with self.subTest(text=text):
                self.assertEqual(parse(text)["actions"], [{"type": "remove_instrument", "instrument_id": "harp"}])

    def test_remove_multiple(self):
        r = parse("把竖琴和小提琴都去掉")
        self.assertEqual(
            r["actions"],
            [
                {"type": "remove_instrument", "instrument_id": "harp"},
                {"type": "remove_instrument", "instrument_id": "fiddle"},
            ],
        )

    def test_replace_instrument(self):
        expected = [{"type": "replace_instrument", "from": "harp", "to": "fiddle"}]
        for text in ["把竖琴换成小提琴", "竖琴换成小提琴", "把竖琴改成小提琴", "用小提琴代替竖琴", "用小提琴替换竖琴", "把竖琴替换成小提琴"]:
            with self.subTest(text=text):
                self.assertEqual(parse(text)["actions"], expected)
                self.assertIn("竖琴", parse(text)["summary"])
                self.assertIn("小提琴", parse(text)["summary"])

    def test_replace_lead(self):
        expected = [{"type": "replace_lead", "instrument_id": "fiddle"}]
        for text in [
            "主旋律换成小提琴",
            "把主旋律换成小提琴",
            "主奏换成小提琴",
            "换成小提琴主奏",
            "换成小提琴来主奏",
            "主奏用小提琴",
            "小提琴来当主奏",
            "用小提琴做主旋律",
            "换成小提琴",
        ]:
            with self.subTest(text=text):
                self.assertEqual(parse(text)["actions"], expected)

    def test_non_lead_instrument_gets_friendly_note(self):
        r = parse("换成架子鼓")
        self.assertEqual(r["actions"], [])
        self.assertTrue(any("不能当主旋律" in n for n in r["notes"]))

    def test_regenerate(self):
        self.assertEqual(parse("重新生成 B 段")["actions"], [{"type": "regenerate_section", "section": "B"}])
        self.assertEqual(parse("B 段再来一遍")["actions"], [{"type": "regenerate_section", "section": "B"}])
        self.assertEqual(parse("B段重新生成")["actions"], [{"type": "regenerate_section", "section": "B"}])
        self.assertEqual(parse("重做副歌")["actions"], [{"type": "regenerate_section", "section": "B"}])
        for text in ["重做整首", "整首重来", "全部重来", "换一种感觉", "重新生成", "重新编曲", "再来一遍", "重新生成整首"]:
            with self.subTest(text=text):
                self.assertEqual(parse(text)["actions"], [{"type": "regenerate_all"}])

    def test_title(self):
        self.assertEqual(parse("换一个标题")["actions"], [{"type": "new_title"}])
        self.assertEqual(parse("换个标题")["actions"], [{"type": "new_title"}])
        self.assertEqual(parse("改名")["actions"], [{"type": "new_title"}])
        self.assertEqual(parse("标题改成《雨夜》")["actions"], [{"type": "set_title", "value": "雨夜"}])
        self.assertEqual(parse("标题改为雨夜吧")["actions"], [{"type": "set_title", "value": "雨夜"}])
        self.assertEqual(parse("标题换成《雾谷》")["actions"], [{"type": "set_title", "value": "雾谷"}])
        self.assertEqual(parse("把标题改成《海风》")["actions"], [{"type": "set_title", "value": "海风"}])
        self.assertEqual(parse("改名叫《海风》")["actions"], [{"type": "set_title", "value": "海风"}])
        # 问句“标题是什么”不能被当成 set_title
        r = parse("标题是什么")
        self.assertEqual(r["actions"], [])
        self.assertFalse(r["understood"])

    def test_title_and_regen_combined(self):
        r = parse("换一个标题，再重新生成B段")
        self.assertEqual(types(r), ["new_title", "regenerate_section"])
        self.assertEqual(r["actions"][1]["section"], "B")

    def test_complexity(self):
        for text in ["改成简单一点", "简单一点", "改成简单版", "简单模式"]:
            with self.subTest(text=text):
                self.assertEqual(parse(text)["actions"], [{"type": "set_complexity", "value": "simple"}])
        for text in ["改成标准", "标准一点", "恢复标准版"]:
            with self.subTest(text=text):
                self.assertEqual(parse(text)["actions"], [{"type": "set_complexity", "value": "standard"}])

    def test_mood(self):
        self.assertEqual(parse("情绪改成忧伤")["actions"], [{"type": "set_mood", "value": "忧伤"}])
        self.assertEqual(parse("氛围换成雨夜的温暖")["actions"], [{"type": "set_mood", "value": "雨夜的温暖"}])
        self.assertEqual(parse("把情绪改成治愈")["actions"], [{"type": "set_mood", "value": "治愈"}])
        self.assertEqual(parse("情绪换成雨夜、温暖")["actions"], [{"type": "set_mood", "value": "雨夜、温暖"}])
        # “更忧伤一点”在现有情绪上追加
        self.assertEqual(parse("更忧伤一点")["actions"], [{"type": "set_mood", "value": "雨夜、温暖、忧伤"}])

    def test_fix_request(self):
        self.assertEqual(parse("修复一下")["actions"], [{"type": "fix_issues"}])

    def test_energy_not_confused_with_bpm(self):
        # “欢快一点”是能量，不应该误触发 BPM
        r = parse("欢快一点")
        self.assertEqual(types(r), ["set_energy"] * 6)
        self.assertTrue(all(a["type"] != "set_bpm" for a in r["actions"]))

    def test_unknown_is_friendly(self):
        for text in ["今天天气不错", "加一个唢呐", "减少一些乐器"]:
            with self.subTest(text=text):
                r = parse(text)
                self.assertEqual(r["actions"], [])
                self.assertFalse(r["understood"])
                self.assertTrue(r["unresolved"], f"应记录未理解片段：{text}")

    def test_polite_prefix_ignored(self):
        r = parse("请帮我改一下：B 段更活泼一点，谢谢")
        self.assertEqual(r["actions"], [{"type": "set_energy", "section": "B", "delta": 0.12}])
        self.assertEqual(r["unresolved"], [])

    def test_style_change_gives_note(self):
        r = parse("换成摇滚风格")
        self.assertEqual(r["actions"], [])
        self.assertTrue(any("换曲风" in n for n in r["notes"]))
        self.assertTrue(any("摇滚" in n for n in r["notes"]), "提示应使用曲风中文名而不是 id")

    def test_render_request_ignored(self):
        r = parse("B 段更活泼一点，然后重新渲染")
        self.assertEqual(r["actions"], [{"type": "set_energy", "section": "B", "delta": 0.12}])
        self.assertEqual(r["unresolved"], [])

    def test_summary_for_actions(self):
        s = intent.summary_for_actions(
            [
                {"type": "add_instrument", "instrument_id": "fiddle"},
                {"type": "set_bpm", "value": 104},
            ],
            NAMES,
        )
        self.assertIn("小提琴", s)
        self.assertIn("104", s)


class TestV12StylesAndAdvanced(unittest.TestCase):
    """v1.2：24 子风格别名、调式/调号/拍号/情绪走向解析。"""

    def test_new_style_aliases(self):
        expected = {
            "古风": "guofeng",
            "水墨空灵": "ink_ambient",
            "新民乐": "newfolk",
            "和风": "japanese",
            "阿拉伯": "arabic",
            "英伦摇滚": "britpop",
            "后摇": "postrock",
            "舒缓R&B": "rnb",
            "治愈钢琴": "healing_piano",
            "史诗管弦": "epic",
            "lofi": "lofi",
            "合成器浪潮": "synthwave",
            "氛围电子": "ambient_electronic",
            "抒情流行": "pop_ballad",
            "治愈流行": "pop_healing",
            "复古流行": "pop_retro",
            "凯尔特": "celtic",
            "中世纪": "medieval",
            "巴洛克": "baroque",
            "古埃及": "egyptian",
            "歌剧": "opera",
            "摇滚": "rock",
            "流行": "pop",
            "现代融合": "fusion",
        }
        for alias, sid in expected.items():
            with self.subTest(alias=alias):
                self.assertEqual(intent.find_styles(alias), [sid])

    def test_alias_guards(self):
        # “温和风格”不是和风；“国风与融合”是类别名；“民谣小提琴”是乐器
        self.assertNotIn("japanese", intent.find_styles("温和风格"))
        self.assertNotIn("guofeng", intent.find_styles("国风与融合"))
        self.assertEqual(intent.find_styles("民谣小提琴"), [])
        p = intent.extract_song_params("用民谣小提琴做一首凯尔特")
        self.assertEqual(p["style_id"], "celtic")
        self.assertEqual(p["instruments"], ["fiddle"])

    def test_instruments_inside_style_names_are_not_extracted(self):
        p = intent.extract_song_params("做一首治愈钢琴，情绪治愈")
        self.assertEqual(p["style_id"], "healing_piano")
        self.assertNotIn("instruments", p)
        self.assertEqual(p["mood"], "治愈")
        p2 = intent.extract_song_params("做一首古风，用笛子和古筝")
        self.assertEqual(p2["style_id"], "guofeng")
        self.assertEqual(p2["instruments"], ["dizi", "guzheng"])
        self.assertNotIn("mood", p2)

    def test_extract_key_mode_meter_arc(self):
        p = intent.extract_song_params("做一首 D 多利亚的凯尔特民谣，60 秒")
        self.assertEqual(p["style_id"], "celtic")
        self.assertEqual(p["key"], "D")
        self.assertEqual(p["mode"], "dorian")
        self.assertEqual(p["duration_seconds"], 60)

        p = intent.extract_song_params("来一首3/4拍的巴洛克，情绪走向安静→爆发")
        self.assertEqual(p["style_id"], "baroque")
        self.assertEqual(p["meter"], "3/4")
        self.assertEqual(p["emotion_arc"], "calm_to_burst")
        self.assertNotIn("mood", p, "“情绪走向”不应被当成情绪短语")

        p = intent.extract_song_params("做一首降E大调的抒情流行，30秒，速度100")
        self.assertEqual(p["style_id"], "pop_ballad")
        self.assertEqual(p["key"], "D#")
        self.assertEqual(p["mode"], "major")
        self.assertEqual(p["duration_seconds"], 30)
        self.assertEqual(p["bpm"], 100)
        self.assertNotIn("emotion_arc", p)

    def test_extract_mode_variants(self):
        cases = {
            "来一首和声小调的歌": ("harmonic_minor", None),
            "来一首弗里吉亚属的歌": ("phrygian_dominant", None),
            "来一首弗里吉亚调式的歌": ("phrygian", None),
            "来一首利底亚调式的歌": ("lydian", None),
            "来一首混合利底亚的歌": ("mixolydian", None),
            "来一首洛克里亚调式的歌": ("locrian", None),
            "来一首 A 小调的歌": ("minor", "A"),
            "来一首 C 大调的歌": ("major", "C"),
            "来一首 D 多利亚的歌": ("dorian", "D"),
        }
        for text, (mode, key) in cases.items():
            with self.subTest(text=text):
                p = intent.extract_song_params(text)
                self.assertEqual(p.get("mode"), mode)
                if key:
                    self.assertEqual(p.get("key"), key)
                else:
                    self.assertNotIn("key", p)

    def test_extract_meter_and_arc_variants(self):
        self.assertEqual(intent.extract_song_params("来一首四四拍的歌").get("meter"), "4/4")
        self.assertEqual(intent.extract_song_params("来一首六八拍的歌").get("meter"), "6/8")
        self.assertEqual(intent.extract_song_params("来一首三四拍的歌").get("meter"), "3/4")
        arcs = {
            "来一首情绪平淡→渐燃的歌": "rise",
            "来一首忧伤→释然走向的歌": "sad_to_relief",
            "来一首欢快→温柔收尾的歌": "happy_to_soft",
            "来一首热烈→平静的歌": "intense_to_calm",
            "来一首平稳推进的歌": "steady",
            "来一首情绪走向奇怪的歌": None,
        }
        for text, arc in arcs.items():
            with self.subTest(text=text):
                got = intent.extract_song_params(text).get("emotion_arc")
                if arc is None:
                    self.assertIsNone(got)
                else:
                    self.assertEqual(got, arc)

    def test_knowledge_routing_for_new_styles(self):
        for text in ("古风有什么特点", "lofi 是什么风格", "凯尔特民谣有什么特点", "史诗管弦是什么"):
            with self.subTest(text=text):
                self.assertTrue(intent.looks_like_knowledge_question(text, None))
        for text in ("做一首古风", "来一首 lofi", "生成一首英伦摇滚", "来一首治愈钢琴"):
            with self.subTest(text=text):
                self.assertFalse(intent.looks_like_knowledge_question(text, None))

    def test_style_change_note_uses_new_style_names(self):
        r = parse("换成治愈钢琴风格")
        self.assertEqual(r["actions"], [])
        self.assertTrue(any("治愈钢琴" in n for n in r["notes"]), r["notes"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
