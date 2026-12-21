"""数据与知识层测试：24 个曲风卡（8 大类）、25 件乐器、音乐小课堂、v1.2 选项、knowledge 接口。

运行：在 D:\\dsh\\music-agent 下执行
    $PY -m unittest discover -s tests -v
"""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent import knowledge
from music_agent.knowledge import (
    CATEGORY_ORDER,
    STYLE_ORDER,
    clear_cache,
    get_emotion_arc_options,
    get_instrument,
    get_instruments,
    get_key_options,
    get_lexicon,
    get_mode_options,
    get_options,
    get_style,
    get_style_categories,
    get_styles,
)
from music_agent.music import engine
from music_agent.music.theory import (
    chord_pcs,
    is_diatonic_chord,
    key_display_cn,
    meter_beats_per_bar,
    parse_chord,
    parse_key,
    scale_notes,
    scale_pcs,
)

#: v1.2 的 24 个风格：id → 名称/英文名/默认拍号/调性/BPM/类别/谱系/封面主题
EXPECTED_STYLES = {
    # 流行
    "pop": {"name": "流行", "name_en": "Pop", "meter": "4/4", "key": "A major", "bpm": 112, "category": "流行", "family": "pop", "cover_theme": "pop"},
    "pop_ballad": {"name": "抒情流行", "name_en": "Pop Ballad", "meter": "4/4", "key": "C major", "bpm": 72, "category": "流行", "family": "pop", "cover_theme": "pop"},
    "pop_healing": {"name": "治愈流行", "name_en": "Healing Pop", "meter": "4/4", "key": "G major", "bpm": 96, "category": "流行", "family": "pop", "cover_theme": "pop"},
    "pop_retro": {"name": "复古流行", "name_en": "Retro Pop", "meter": "4/4", "key": "D major", "bpm": 112, "category": "流行", "family": "pop", "cover_theme": "pop"},
    # 电子
    "lofi": {"name": "Lofi 低保真", "name_en": "Lofi", "meter": "4/4", "key": "D dorian", "bpm": 82, "category": "电子", "family": "pop", "cover_theme": "pop"},
    "synthwave": {"name": "Synthwave 合成器浪潮", "name_en": "Synthwave", "meter": "4/4", "key": "A minor", "bpm": 100, "category": "电子", "family": "fusion", "cover_theme": "fusion"},
    "ambient_electronic": {"name": "氛围电子", "name_en": "Ambient Electronic", "meter": "4/4", "key": "C lydian", "bpm": 70, "category": "电子", "family": "fusion", "cover_theme": "fusion"},
    # 国风与融合
    "fusion": {"name": "现代融合", "name_en": "Modern Fusion", "meter": "4/4", "key": "B minor", "bpm": 102, "category": "国风与融合", "family": "fusion", "cover_theme": "fusion"},
    "guofeng": {"name": "古风", "name_en": "Guofeng", "meter": "4/4", "key": "D major", "bpm": 88, "category": "国风与融合", "family": "fusion", "cover_theme": "fusion"},
    "ink_ambient": {"name": "水墨空灵", "name_en": "Ink Ambient", "meter": "4/4", "key": "E minor", "bpm": 68, "category": "国风与融合", "family": "fusion", "cover_theme": "fusion"},
    "newfolk": {"name": "新民乐", "name_en": "New Folk", "meter": "4/4", "key": "D major", "bpm": 108, "category": "国风与融合", "family": "fusion", "cover_theme": "fusion"},
    # 世界民族
    "celtic": {"name": "凯尔特民谣", "name_en": "Celtic Folk", "meter": "6/8", "key": "D major", "bpm": 96, "category": "世界民族", "family": "celtic", "cover_theme": "celtic"},
    "egyptian": {"name": "古埃及风格", "name_en": "Ancient Egyptian", "meter": "4/4", "key": "A minor", "bpm": 84, "category": "世界民族", "family": "egyptian", "cover_theme": "egyptian"},
    "japanese": {"name": "和风", "name_en": "Japanese Style", "meter": "4/4", "key": "A minor", "bpm": 84, "category": "世界民族", "family": "medieval", "cover_theme": "celtic"},
    "arabic": {"name": "阿拉伯/中东", "name_en": "Arabic / Middle Eastern", "meter": "4/4", "key": "D phrygian_dominant", "bpm": 88, "category": "世界民族", "family": "egyptian", "cover_theme": "egyptian"},
    # 摇滚与独立
    "rock": {"name": "摇滚", "name_en": "Rock", "meter": "4/4", "key": "E minor", "bpm": 132, "category": "摇滚与独立", "family": "rock", "cover_theme": "rock"},
    "britpop": {"name": "英伦摇滚", "name_en": "Britpop", "meter": "4/4", "key": "G major", "bpm": 120, "category": "摇滚与独立", "family": "rock", "cover_theme": "rock"},
    "postrock": {"name": "后摇", "name_en": "Post-Rock", "meter": "4/4", "key": "A minor", "bpm": 112, "category": "摇滚与独立", "family": "rock", "cover_theme": "rock"},
    # 嘻哈/R&B
    "rnb": {"name": "舒缓 R&B", "name_en": "Smooth R&B", "meter": "4/4", "key": "A minor", "bpm": 80, "category": "嘻哈/R&B", "family": "pop", "cover_theme": "pop"},
    # 纯音乐与氛围
    "healing_piano": {"name": "治愈钢琴", "name_en": "Healing Piano", "meter": "4/4", "key": "C major", "bpm": 72, "category": "纯音乐与氛围", "family": "pop", "cover_theme": "baroque"},
    "epic": {"name": "史诗管弦", "name_en": "Epic Orchestral", "meter": "4/4", "key": "D minor", "bpm": 92, "category": "纯音乐与氛围", "family": "opera", "cover_theme": "opera"},
    # 古典与戏剧
    "medieval": {"name": "中世纪", "name_en": "Medieval", "meter": "6/8", "key": "E minor", "bpm": 104, "category": "古典与戏剧", "family": "medieval", "cover_theme": "medieval"},
    "baroque": {"name": "巴洛克", "name_en": "Baroque", "meter": "4/4", "key": "C major", "bpm": 100, "category": "古典与戏剧", "family": "baroque", "cover_theme": "baroque"},
    "opera": {"name": "歌剧", "name_en": "Opera", "meter": "4/4", "key": "G major", "bpm": 72, "category": "古典与戏剧", "family": "opera", "cover_theme": "opera"},
}

#: 旧 8 风格（v1.0 交付）的默认参数：v1.2 要求保持（仅新增 category/family/cover_theme；baroque 可加 3/4 拍）
OLD_EIGHT = {
    "pop": {"key": "A major", "bpm": 112, "defaults": ["voice", "piano", "bass", "drum_kit"],
            "A": ["A", "E", "F#m", "D"], "B": ["F#m", "D", "A", "E"]},
    "fusion": {"key": "B minor", "bpm": 102, "defaults": ["dizi", "synth_pad", "bass", "drum_kit"],
               "A": ["Bm", "G", "D", "A"], "B": ["Em", "F#m", "G", "A"]},
    "celtic": {"key": "D major", "bpm": 96, "defaults": ["tin_whistle", "harp", "bodhran"],
               "A": ["D", "G", "D", "A"], "B": ["Bm", "G", "D", "A"]},
    "egyptian": {"key": "A minor", "bpm": 84, "defaults": ["ney", "lyre", "frame_drum"],
                 "A": ["Am", "G", "Am", "Dm"], "B": ["C", "G", "Dm", "Am"]},
    "rock": {"key": "E minor", "bpm": 132, "defaults": ["electric_guitar", "bass", "drum_kit"],
             "A": ["Em", "C", "G", "D"], "B": ["C", "G", "D", "Em"]},
    "medieval": {"key": "E minor", "bpm": 104, "defaults": ["recorder", "harp", "frame_drum"],
                 "A": ["Em", "D", "Em", "C"], "B": ["G", "D", "Em", "C"]},
    "baroque": {"key": "C major", "bpm": 100, "defaults": ["flute", "harpsichord", "cello"],
                "A": ["C", "Am", "Dm", "G"], "B": ["F", "C", "Dm", "G"]},
    "opera": {"key": "G major", "bpm": 72, "defaults": ["voice", "strings", "cello", "timpani"],
              "A": ["G", "Em", "C", "D"], "B": ["C", "G", "Am", "D"]},
}

STYLE_REQUIRED_FIELDS = [
    "id", "name", "name_en", "category", "family", "cover_theme", "tagline", "icon", "palette",
    "cover_scene", "mood_words", "description", "history", "sound", "rhythm", "instruments_guide",
    "focus_terms", "keywords", "caveat", "sources", "bpm_range", "default_bpm", "meters",
    "default_meter", "default_key", "default_instruments", "instruments", "music",
]

MUSIC_REQUIRED_FIELDS = [
    "progression", "accompaniment", "percussion_pattern", "lead_style", "energy_curve",
    "arrangement", "motif_rhythm", "motif_contour", "b_rhythm", "b_contour",
    "motif_names", "rhythm_name", "rhythm_description", "title_noun", "title_pool",
    "suno_exclude", "bass_pattern", "chord_hits",
]

REQUIRED_INSTRUMENTS = [
    "tin_whistle", "flute", "recorder", "ney", "dizi", "fiddle", "cello", "harp", "lyre",
    "acoustic_guitar", "electric_guitar", "bass", "piano", "harpsichord", "guzheng",
    "erhu", "choir", "voice", "strings", "timpani", "synth_pad", "synth_lead",
    "drum_kit", "bodhran", "frame_drum",
]

REQUIRED_TERMS = [
    "motif", "phrase", "rhythm_pattern", "meter", "bpm", "scale_mode", "chord_progression",
    "form", "texture", "timbre", "melody", "dynamics", "intro_outro", "ornament", "cadence",
]


class TestStylesData(unittest.TestCase):
    def setUp(self):
        self.styles = get_styles()
        self.by_id = {s["id"]: s for s in self.styles}
        self.instruments = get_instruments()

    def test_24_styles_in_fixed_order(self):
        expected_order = [
            "pop", "pop_ballad", "pop_healing", "pop_retro",
            "lofi", "synthwave", "ambient_electronic",
            "fusion", "guofeng", "ink_ambient", "newfolk",
            "celtic", "egyptian", "japanese", "arabic",
            "rock", "britpop", "postrock",
            "rnb",
            "healing_piano", "epic",
            "medieval", "baroque", "opera",
        ]
        self.assertEqual(STYLE_ORDER, expected_order)
        self.assertEqual([s["id"] for s in self.styles], expected_order)
        self.assertEqual(len(self.styles), 24)
        self.assertEqual(set(self.by_id), set(EXPECTED_STYLES))
        self.assertEqual(knowledge.STYLE_ORDER, expected_order)
        self.assertEqual(knowledge.CATEGORY_ORDER, ["流行", "电子", "国风与融合", "世界民族", "摇滚与独立", "嘻哈/R&B", "纯音乐与氛围", "古典与戏剧"])
        # 8 大类各自只含自己类别的风格，且按类别顺序覆盖全部 24 个
        cats = get_style_categories()
        self.assertEqual([c["name"] for c in cats], knowledge.CATEGORY_ORDER)
        self.assertEqual([len(c["style_ids"]) for c in cats], [4, 3, 4, 4, 3, 1, 2, 3])
        all_ids = [sid for c in cats for sid in c["style_ids"]]
        self.assertEqual(all_ids, STYLE_ORDER)
        for cat in cats:
            for sid in cat["style_ids"]:
                self.assertEqual(self.by_id[sid]["category"], cat["name"])

    def test_required_fields_non_empty(self):
        for sid, style in self.by_id.items():
            with self.subTest(style=sid):
                for field in STYLE_REQUIRED_FIELDS:
                    self.assertIn(field, style, f"{sid} 缺少字段 {field}")
                for field in ("id", "name", "name_en", "tagline", "icon", "cover_scene",
                              "description", "history", "sound", "rhythm", "instruments_guide", "caveat"):
                    self.assertIsInstance(style[field], str)
                    self.assertTrue(style[field].strip(), f"{sid}.{field} 不能为空")
                self.assertGreaterEqual(len(style["history"]), 40, f"{sid} 的历史介绍应像样")
                for field in ("mood_words", "focus_terms", "keywords", "sources"):
                    self.assertIsInstance(style[field], list)
                    self.assertTrue(style[field], f"{sid}.{field} 不能为空")
                    self.assertTrue(all(isinstance(x, str) and x.strip() for x in style[field]))
                self.assertGreaterEqual(len(style["sources"]), 1)
                self.assertGreaterEqual(len(style["focus_terms"]), 3)
                self.assertGreaterEqual(len(style["mood_words"]), 4)
                self.assertGreaterEqual(len(style["keywords"]), 4)

    def test_identity_defaults_match_expected(self):
        for sid, exp in EXPECTED_STYLES.items():
            style = self.by_id[sid]
            with self.subTest(style=sid):
                self.assertEqual(style["name"], exp["name"])
                self.assertEqual(style["name_en"], exp["name_en"])
                self.assertEqual(style["default_meter"], exp["meter"])
                self.assertEqual(style["default_key"], exp["key"])
                self.assertEqual(style["default_bpm"], exp["bpm"])
                self.assertEqual(style["category"], exp["category"])
                self.assertEqual(style["family"], exp["family"])
                self.assertEqual(style["cover_theme"], exp["cover_theme"])
                self.assertIn(style["default_meter"], style["meters"])
                root_pc, mode, _ = parse_key(style["default_key"])
                self.assertIn(mode, ("major", "minor", "dorian", "phrygian", "lydian", "mixolydian",
                                     "locrian", "harmonic_minor", "phrygian_dominant"))
                names = scale_notes(style["default_key"])
                self.assertEqual(len(names), 7)
                self.assertEqual(len(set(names)), 7)
                self.assertEqual(names[0], style["default_key"].split()[0])
                self.assertEqual(key_display_cn(style["default_key"]), key_display_cn(EXPECTED_STYLES[sid]["key"]))
                self.assertRegex(key_display_cn(style["default_key"]), r"^[A-G]#? (大调|小调|多利亚调式|弗里吉亚调式|利底亚调式|混合利底亚调式|洛克里亚调式|和声小调|弗里吉亚属)$")
                self.assertTrue(all(name[0] in "ABCDEFG" and len(name) in (1, 2)
                                    and (len(name) == 1 or name[1] == "#") for name in names))

    def test_family_and_cover_theme_are_old_themes(self):
        old_ids = {"celtic", "medieval", "baroque", "egyptian", "opera", "rock", "pop", "fusion"}
        for sid, style in self.by_id.items():
            with self.subTest(style=sid):
                self.assertIn(style["family"], old_ids, f"{sid}.family 应是旧 8 家族之一")
                self.assertIn(style["cover_theme"], old_ids, f"{sid}.cover_theme 应是现有 8 个封面主题之一")
        self.assertEqual({s["family"] for s in self.styles}, old_ids)
        self.assertEqual({s["cover_theme"] for s in self.styles}, old_ids)
        for sid in old_ids:
            self.assertEqual(self.by_id[sid]["family"], sid)
            self.assertEqual(self.by_id[sid]["cover_theme"], sid)

    def test_old_eight_defaults_unchanged(self):
        # v1.0 的旧 8 风格：key/BPM/默认编制/和声进行保持不变（旧测试的 8 个 id 仍存在）
        for sid, exp in OLD_EIGHT.items():
            style = self.by_id[sid]
            with self.subTest(style=sid):
                self.assertEqual(style["default_key"], exp["key"], f"{sid} 默认调性不应变化")
                self.assertEqual(style["default_bpm"], exp["bpm"], f"{sid} 默认 BPM 不应变化")
                self.assertEqual(style["default_instruments"], exp["defaults"], f"{sid} 默认编制不应变化")
                self.assertEqual(style["music"]["progression"]["A"], exp["A"], f"{sid} A 段进行不应变化")
                self.assertEqual(style["music"]["progression"]["B"], exp["B"], f"{sid} B 段进行不应变化")
        # 凯尔特默认能量曲线（v1.0 值）保持不变
        self.assertEqual(
            self.by_id["celtic"]["music"]["energy_curve"],
            {"intro": 0.42, "A": 0.66, "A2": 0.74, "B": 0.86, "A3": 0.92, "outro": 0.4},
        )
        # 3/4 拍：合同要求 pop_ballad / healing_piano / baroque 必须支持；celtic/medieval 保持 6/8 默认
        for sid in ("pop_ballad", "healing_piano", "baroque"):
            with self.subTest(style=sid):
                self.assertIn("3/4", self.by_id[sid]["meters"], f"{sid} 应支持 3/4 拍")
                self.assertIn("4/4", self.by_id[sid]["meters"])
        self.assertEqual(self.by_id["celtic"]["default_meter"], "6/8")
        self.assertEqual(self.by_id["medieval"]["default_meter"], "6/8")
        self.assertIn("4/4", self.by_id["celtic"]["meters"])
        # 每个风格至少 3 件默认乐器（旧 8 保持原值）
        for sid, style in self.by_id.items():
            with self.subTest(style=sid):
                self.assertGreaterEqual(len(style["default_instruments"]), 3)
                self.assertGreaterEqual(len(style["instruments"]), len(style["default_instruments"]))

    def test_palette_hex_colors(self):
        for sid, style in self.by_id.items():
            with self.subTest(style=sid):
                self.assertEqual(len(style["palette"]), 4)
                for color in style["palette"]:
                    self.assertRegex(color, r"^#[0-9a-fA-F]{6}$")

    def test_bpm_range_and_meter_support(self):
        for sid, style in self.by_id.items():
            with self.subTest(style=sid):
                lo, hi = style["bpm_range"]
                self.assertTrue(50 <= lo <= style["default_bpm"] <= hi <= 180)
                self.assertGreaterEqual(hi - lo, 16, f"{sid} 的 bpm_range 应有弹性")
                for meter in style["meters"]:
                    beats = meter_beats_per_bar(meter)
                    self.assertIn(round(beats, 6), (3.0, 4.0))
        self.assertEqual(self.by_id["celtic"]["default_meter"], "6/8")
        self.assertEqual(self.by_id["medieval"]["default_meter"], "6/8")

    def test_instruments_and_defaults_are_valid(self):
        for sid, style in self.by_id.items():
            with self.subTest(style=sid):
                self.assertTrue(set(style["instruments"]) <= set(self.instruments))
                self.assertTrue(set(style["default_instruments"]) <= set(style["instruments"]))
                self.assertGreaterEqual(len(style["default_instruments"]), 3)
                self.assertGreaterEqual(len(style["instruments"]), len(style["default_instruments"]))
                lead_capable = [i for i in style["instruments"] if "lead" in self.instruments[i]["roles"]]
                self.assertTrue(lead_capable, f"{sid} 至少要有一种 lead 能力乐器")
                self.assertTrue(any(i in lead_capable for i in style["default_instruments"]),
                                f"{sid} 默认编制里要有主旋律乐器")
                # 默认编制的第一件通常就是主旋律乐器
                self.assertIn("lead", self.instruments[style["default_instruments"][0]]["roles"])

    def test_music_params_complete(self):
        for sid, style in self.by_id.items():
            music = style["music"]
            with self.subTest(style=sid):
                for field in MUSIC_REQUIRED_FIELDS:
                    self.assertIn(field, music, f"{sid}.music 缺少 {field}")
                bpb = meter_beats_per_bar(style["default_meter"])
                two_bars = 2 * bpb
                self.assertAlmostEqual(sum(music["motif_rhythm"]), two_bars, places=6)
                self.assertAlmostEqual(sum(music["b_rhythm"]), two_bars, places=6)
                self.assertEqual(len(music["motif_contour"]), len(music["motif_rhythm"]))
                self.assertEqual(len(music["b_contour"]), len(music["b_rhythm"]))
                for field in ("motif_rhythm", "b_rhythm"):
                    self.assertTrue(all(float(d) > 0 and abs(float(d) * 2 - round(float(d) * 2)) < 1e-9
                                        for d in music[field]), f"{sid}.{field} 应落在 0.5 拍网格上")
                for field in ("accompaniment", "percussion_pattern", "lead_style", "rhythm_name",
                              "rhythm_description", "title_noun", "suno_exclude"):
                    self.assertIsInstance(music[field], str)
                    self.assertTrue(music[field].strip(), f"{sid}.music.{field} 不能为空")
                self.assertIn(music["bass_pattern"], engine.BASS_PATTERNS)
                self.assertGreaterEqual(len(music["motif_names"]), 3)
                self.assertGreaterEqual(len(music["title_pool"]), 5)
                self.assertEqual(len(set(music["title_pool"])), len(music["title_pool"]))
                self.assertTrue(music["chord_hits"])
                for onset, dur in music["chord_hits"]:
                    self.assertTrue(0 <= onset < bpb)
                    self.assertGreater(dur, 0)
                arr = music["arrangement"]
                for key in ("lead_intro", "lead_outro", "bass_intro", "bass_outro", "perc_intro", "perc_outro"):
                    self.assertIn(key, arr)
                    self.assertIsInstance(arr[key], bool)

    def test_progressions_are_diatonic_and_well_formed(self):
        for sid, style in self.by_id.items():
            key_pcs = scale_pcs(style["default_key"])
            music = style["music"]
            with self.subTest(style=sid):
                self.assertEqual(set(music["progression"]), {"A", "B"})
                for part in ("A", "B"):
                    prog = music["progression"][part]
                    self.assertGreaterEqual(len(prog), 4)
                    for symbol in prog:
                        root_pc, root, suffix = parse_chord(symbol)
                        self.assertIn(suffix, ("", "m", "dim", "aug", "7", "m7", "maj7", "sus4", "sus2"))
                        self.assertTrue(is_diatonic_chord(symbol, key_pcs),
                                        f"{sid} {part} 段和弦 {symbol} 含调外音")
                self.assertNotEqual(music["progression"]["A"], music["progression"]["B"])

    def test_energy_curves_shape_and_order(self):
        for sid, style in self.by_id.items():
            curve = style["music"]["energy_curve"]
            with self.subTest(style=sid):
                self.assertEqual(set(curve), {"intro", "A", "A2", "B", "A3", "outro"})
                for sid2, val in curve.items():
                    self.assertTrue(0.2 <= val <= 1.0, f"{sid}.{sid2} 能量越界")
                self.assertLess(curve["intro"], curve["A"])
                self.assertLess(curve["A"], curve["A2"])
                self.assertLess(curve["A2"], curve["B"])
                self.assertLess(curve["B"], curve["A3"])
                self.assertLess(curve["outro"], curve["A"])
                self.assertEqual(max(curve, key=curve.get), "A3")

    def test_24_styles_really_differ(self):
        ids = STYLE_ORDER
        # 旧 8 风格在 v1.0 已有的"两两不同"性质保持：
        old8 = list(OLD_EIGHT)
        self.assertEqual(len({self.by_id[s]["default_bpm"] for s in old8}), 8, "旧 8 风格 BPM 应各不相同")
        self.assertEqual(len({tuple(self.by_id[s]["music"]["progression"]["A"]) for s in old8}), 8,
                         "旧 8 风格 A 段和声进行应各不相同")
        self.assertEqual(len({tuple(self.by_id[s]["music"]["progression"]["B"]) for s in old8}), 8)
        self.assertEqual(len({self.by_id[s]["music"]["accompaniment"] for s in old8}), 8,
                         "旧 8 风格伴奏织体应各不相同")
        self.assertEqual(len({self.by_id[s]["music"]["lead_style"] for s in old8}), 8,
                         "旧 8 风格主旋律写法应各不相同")
        self.assertEqual(len({self.by_id[s]["music"]["energy_curve"] and tuple(sorted(self.by_id[s]["music"]["energy_curve"].items())) for s in old8}), 8)
        # 24 个风格整体：有足够多样的调性/调式/和声/节奏/织体，不能只是换音色
        self.assertGreaterEqual(len({self.by_id[s]["default_key"] for s in ids}), 11, "24 个风格应覆盖足够多的调性/调式")
        modes = {parse_key(self.by_id[s]["default_key"])[1] for s in ids}
        self.assertTrue({"major", "minor", "dorian", "lydian", "phrygian_dominant"} <= modes,
                        f"新风格应带出非大小调的调式色彩：{modes}")
        self.assertGreaterEqual(len({tuple(self.by_id[s]["music"]["progression"]["A"]) for s in ids}), 20,
                                "24 个风格 A 段和声进行应有足够区分度")
        self.assertGreaterEqual(len({tuple(self.by_id[s]["music"]["progression"]["B"]) for s in ids}), 20)
        self.assertGreaterEqual(len({self.by_id[s]["default_bpm"] for s in ids}), 10, "24 个风格应有足够多的速度层次")
        self.assertGreaterEqual(len({self.by_id[s]["music"]["lead_style"] for s in ids}), 8)
        self.assertGreaterEqual(len({self.by_id[s]["music"]["accompaniment"] for s in ids}), 6)
        self.assertGreaterEqual(len({self.by_id[s]["music"]["percussion_pattern"] for s in ids}), 8)
        self.assertGreaterEqual(len({tuple(tuple(x) for x in self.by_id[s]["music"]["chord_hits"]) for s in ids}), 10)
        self.assertEqual({self.by_id[s]["music"]["arrangement"]["lead_intro"] for s in ids}, {True, False},
                         "前奏是否由主旋律开场仍应有区别")
        # 8 类分布：每类至少 1 个，流行/国风/世界/摇滚 4 个左右
        counts = {c["name"]: len(c["style_ids"]) for c in get_style_categories()}
        self.assertEqual(counts["流行"], 4)
        self.assertEqual(counts["电子"], 3)
        self.assertEqual(counts["国风与融合"], 4)
        self.assertEqual(counts["世界民族"], 4)
        self.assertEqual(counts["摇滚与独立"], 3)
        self.assertEqual(counts["纯音乐与氛围"], 2)
        self.assertEqual(counts["古典与戏剧"], 3)
        self.assertTrue(all(n >= 1 for n in counts.values()))

    def test_knowledge_quality_and_caveats(self):
        celtic = self.by_id["celtic"]
        self.assertIn("复兴", celtic["caveat"])
        egyptian = self.by_id["egyptian"]
        self.assertIn("古埃及", egyptian["name"])
        caveat = egyptian["caveat"]
        self.assertIn("没有", caveat)
        self.assertIn("录音", caveat)
        self.assertIn("想象", caveat)
        self.assertIn("录音", egyptian["history"])
        self.assertTrue(any("复原" in term or "想象" in term for term in egyptian["focus_terms"]))
        # 每个风格都应该有 caveat/来源（不能留空）
        for sid, style in self.by_id.items():
            self.assertTrue(style["caveat"].strip(), f"{sid} 缺少 caveat")
        # 新风格的文化/语境 caveat（合同要求：和风/阿拉伯等不能把未实现的调式说成已精确复原）
        japanese = self.by_id["japanese"]["caveat"]
        self.assertIn("都节", japanese)
        self.assertTrue(any(w in japanese for w in ("不等同", "并非", "不是")), "和风 caveat 应说明不等同于日本传统调式")
        arabic = self.by_id["arabic"]["caveat"]
        self.assertIn("木卡姆", arabic)
        self.assertTrue(any(w in arabic for w in ("十二平均律", "复原", "概括")))
        lofi = self.by_id["lofi"]["caveat"]
        self.assertTrue(any(w in lofi for w in ("标签", "美学", "再创作")))
        synthwave = self.by_id["synthwave"]["caveat"]
        self.assertTrue(any(w in synthwave for w in ("回望", "再创作", "并非")))
        guofeng = self.by_id["guofeng"]["caveat"]
        self.assertTrue(any(w in guofeng for w in ("当代", "复原", "不等同", "不是")))
        epic = self.by_id["epic"]["caveat"]
        self.assertTrue(any(w in epic for w in ("影视", "配乐", "当代", "不是")))
        # 新风格必须说明自己"不是古代复原/不是严格乐种"或当代语境；每张卡都应有 caveat 与来源
        for sid in ("pop_ballad", "pop_healing", "pop_retro", "ambient_electronic", "ink_ambient", "newfolk",
                    "britpop", "postrock", "rnb", "healing_piano"):
            with self.subTest(style=sid):
                self.assertGreaterEqual(len(self.by_id[sid]["caveat"]), 30)
        # 知识卡要能单独支撑「介绍音乐类型与元素」
        for sid, style in self.by_id.items():
            for field in ("description", "history", "sound", "rhythm", "instruments_guide"):
                self.assertGreaterEqual(len(style[field]), 25, f"{sid}.{field} 太短")
            self.assertTrue(any(term in style["rhythm"] for term in ("拍", "节奏", "律动", "鼓")))
            self.assertTrue(any(term in style["instruments_guide"] for term in ("旋律", "主奏", "主旋律")))
            self.assertTrue(any(term in style["instruments_guide"] for term in ("旋律", "主奏", "主旋律")))


class TestInstrumentsData(unittest.TestCase):
    def setUp(self):
        self.instruments = get_instruments()

    def test_required_25_ids_present(self):
        self.assertGreaterEqual(len(self.instruments), 25)
        for iid in REQUIRED_INSTRUMENTS:
            self.assertIn(iid, self.instruments, f"缺少乐器 {iid}")

    def test_fields_and_ranges(self):
        allowed_roles = {"lead", "harmony", "bass", "rhythm"}
        known_comps = {"counter", "arp", "alberti", "comp", "strum", "power", "pad", "bass", "perc", "timpani"}
        for iid, inst in self.instruments.items():
            with self.subTest(instrument=iid):
                for field in ("id", "name", "name_en", "icon", "family", "roles", "timbre",
                              "gm_program", "range", "pan", "gain", "description"):
                    self.assertIn(field, inst, f"{iid} 缺少字段 {field}")
                self.assertEqual(inst["id"], iid)
                for field in ("name", "name_en", "icon", "family", "timbre", "description"):
                    self.assertIsInstance(inst[field], str)
                    self.assertTrue(inst[field].strip())
                self.assertEqual(inst["timbre"], iid, "timbre 应与 id 同名（audio 端按此映射）")
                self.assertTrue(set(inst["roles"]) <= allowed_roles)
                self.assertTrue(inst["roles"], f"{iid}.roles 不能为空")
                self.assertIn(inst["comp"], known_comps)
                self.assertIsInstance(inst["gm_program"], int)
                self.assertTrue(0 <= inst["gm_program"] <= 127)
                lo, hi = inst["range"]
                self.assertIsInstance(lo, int)
                self.assertIsInstance(hi, int)
                self.assertTrue(0 <= lo < hi <= 127)
                self.assertGreaterEqual(hi - lo, 18, f"{iid} 音域过窄，难以写旋律")
                self.assertTrue(-1.0 <= inst["pan"] <= 1.0)
                self.assertTrue(0.0 < inst["gain"] <= 1.0)

    def test_role_conventions(self):
        inst = self.instruments
        for iid in ("tin_whistle", "flute", "recorder", "ney", "dizi", "erhu", "voice"):
            self.assertEqual(inst[iid]["roles"], ["lead"], iid)
        for iid in ("fiddle", "harp", "lyre", "piano", "harpsichord", "guzheng",
                    "acoustic_guitar", "synth_lead", "strings", "electric_guitar"):
            self.assertEqual(set(inst[iid]["roles"]), {"lead", "harmony"}, iid)
        for iid in ("choir", "synth_pad"):
            self.assertEqual(inst[iid]["roles"], ["harmony"], iid)
        self.assertEqual(inst["bass"]["roles"], ["bass"])
        self.assertEqual(set(inst["cello"]["roles"]), {"bass", "harmony"})
        for iid in ("drum_kit", "bodhran", "frame_drum"):
            self.assertEqual(inst[iid]["roles"], ["rhythm"], iid)
            self.assertEqual(inst[iid]["family"], "percussion", iid)
            self.assertEqual(inst[iid]["comp"], "perc")
        self.assertEqual(inst["timpani"]["roles"], ["rhythm"])
        self.assertEqual(inst["timpani"]["comp"], "timpani")
        self.assertNotEqual(inst["timpani"]["family"], "percussion", "timpani 有固定音高，按 melodic 轨处理")
        self.assertEqual(inst["timpani"]["gm_program"], 47)
        self.assertEqual(inst["timpani"]["range"], [38, 57])

    def test_gm_programs(self):
        expected = {
            "piano": 0, "harpsichord": 6, "acoustic_guitar": 24, "electric_guitar": 30,
            "bass": 33, "fiddle": 40, "cello": 42, "harp": 46, "timpani": 47,
            "strings": 48, "choir": 52, "voice": 53, "flute": 73, "recorder": 74,
            "ney": 75, "tin_whistle": 78, "synth_lead": 81, "synth_pad": 89,
            "lyre": 45, "guzheng": 106, "erhu": 110, "drum_kit": 0, "bodhran": 0,
            "frame_drum": 0,
        }
        for iid, program in expected.items():
            self.assertEqual(self.instruments[iid]["gm_program"], program, iid)
        self.assertIn(self.instruments["dizi"]["gm_program"], (72, 73))

    def test_ranges_are_musically_plausible(self):
        inst = self.instruments
        # 高音乐器：锡笛/短笛类音域偏高
        for iid in ("tin_whistle", "recorder", "fiddle", "erhu", "dizi", "ney"):
            self.assertGreaterEqual(inst[iid]["range"][0], 50, iid)
        # 低音乐器：贝斯/大提琴音域偏低
        self.assertLessEqual(inst["bass"]["range"][0], 30)
        self.assertLessEqual(inst["cello"]["range"][0], 40)
        # 键盘：钢琴音域最宽
        self.assertLessEqual(inst["piano"]["range"][0], 24)
        self.assertGreaterEqual(inst["piano"]["range"][1], 100)
        # 打击乐键位落在 GM 鼓键位范围内
        for iid in ("drum_kit", "bodhran", "frame_drum"):
            lo, hi = inst[iid]["range"]
            self.assertTrue(lo <= 36 and hi >= 54, iid)
        # 主旋律乐器都能在合理音区写出旋律（音域覆盖 C5 = 72 附近）
        for iid in ("flute", "recorder", "ney", "dizi", "fiddle", "erhu", "voice", "harp", "piano"):
            lo, hi = inst[iid]["range"]
            self.assertTrue(lo <= 72 <= hi, f"{iid} 应覆盖 C5 附近的主旋律音区")
        # 锡笛是偏高音乐器：以 D5(74) 为最低音，向上覆盖到 D7
        self.assertEqual(inst["tin_whistle"]["range"], [74, 98])
        self.assertTrue(30 <= inst["erhu"]["range"][0] <= 70)

    def test_default_combos_are_playable(self):
        ALL = {"lead", "harmony", "bass", "rhythm"}
        LHR = {"lead", "harmony", "rhythm"}
        combos = {
            "pop": (["voice", "piano", "bass", "drum_kit"], ALL),
            "pop_ballad": (["voice", "piano", "strings", "bass", "drum_kit"], ALL),
            "pop_healing": (["voice", "acoustic_guitar", "piano", "bass", "drum_kit"], ALL),
            "pop_retro": (["voice", "synth_pad", "electric_guitar", "bass", "drum_kit"], ALL),
            "lofi": (["piano", "acoustic_guitar", "synth_pad", "bass", "drum_kit"], ALL),
            "synthwave": (["synth_lead", "synth_pad", "electric_guitar", "bass", "drum_kit"], ALL),
            "ambient_electronic": (["piano", "synth_pad", "synth_lead", "harp"], {"lead", "harmony"}),
            "fusion": (["dizi", "synth_pad", "bass", "drum_kit"], ALL),
            "guofeng": (["dizi", "guzheng", "erhu", "cello", "frame_drum"], ALL),
            "ink_ambient": (["dizi", "guzheng", "harp", "synth_pad", "strings"], {"lead", "harmony"}),
            "newfolk": (["dizi", "erhu", "guzheng", "bass", "drum_kit"], ALL),
            "celtic": (["tin_whistle", "harp", "bodhran"], LHR),
            "egyptian": (["ney", "lyre", "frame_drum"], LHR),
            "japanese": (["flute", "guzheng", "harp", "frame_drum"], LHR),
            "arabic": (["ney", "lyre", "cello", "frame_drum"], ALL),
            "rock": (["electric_guitar", "bass", "drum_kit"], ALL),
            "britpop": (["electric_guitar", "acoustic_guitar", "bass", "drum_kit"], ALL),
            "postrock": (["electric_guitar", "strings", "bass", "drum_kit", "synth_pad"], ALL),
            "rnb": (["voice", "piano", "synth_pad", "bass", "drum_kit"], ALL),
            "healing_piano": (["piano", "strings", "cello", "harp"], {"lead", "harmony", "bass"}),
            "epic": (["fiddle", "strings", "choir", "timpani", "harp"], LHR),
            "medieval": (["recorder", "harp", "frame_drum"], LHR),
            "baroque": (["flute", "harpsichord", "cello"], {"lead", "harmony", "bass"}),
            "opera": (["voice", "strings", "cello", "timpani"], ALL),
        }
        self.assertEqual(set(combos), set(STYLE_ORDER))
        for style in get_styles():
            with self.subTest(style=style["id"]):
                self.assertEqual(style["default_instruments"], combos[style["id"]][0])
                lead_id = style["default_instruments"][0]
                specs = engine.plan_track_specs(style, style["default_instruments"], lead_id)
                roles = {spec["role"] for spec in specs}
                self.assertEqual(roles, combos[style["id"]][1])
                self.assertEqual(specs[0]["role"], "lead")
                self.assertEqual(specs[0]["instrument_id"], lead_id)
                # 全程旋律轨不超过 9 条（channel 0–8）
                melodic = [s for s in specs if s["kind"] != "percussion"]
                self.assertLessEqual(len(melodic), 9, f"{style['id']} 默认编制旋律轨过多")


class TestLexiconData(unittest.TestCase):
    def setUp(self):
        self.lexicon = get_lexicon()

    def test_terms_complete(self):
        self.assertIsInstance(self.lexicon.get("title"), str)
        self.assertTrue(self.lexicon["title"].strip())
        self.assertTrue(self.lexicon.get("intro", "").strip())
        terms = self.lexicon["terms"]
        self.assertGreaterEqual(len(terms), 10)
        ids = [t["id"] for t in terms]
        self.assertEqual(len(ids), len(set(ids)), "术语 id 不能重复")
        for required in REQUIRED_TERMS:
            self.assertIn(required, ids, f"音乐小课堂缺少必备词条 {required}")
        for term in terms:
            with self.subTest(term=term.get("id")):
                for field in ("id", "name", "name_en", "plain", "example", "in_this_app"):
                    self.assertIsInstance(term.get(field), str)
                    self.assertTrue(term[field].strip(), f"{term.get('id')}.{field} 不能为空")
                self.assertGreaterEqual(len(term["plain"]), 12)
                self.assertGreaterEqual(len(term["example"]), 10)
                self.assertGreaterEqual(len(term["in_this_app"]), 12)

    def test_music_map(self):
        music_map = self.lexicon["map"]
        self.assertGreaterEqual(len(music_map), 5)
        families = [fam["family"] for fam in music_map]
        self.assertEqual(len(families), len(set(families)))
        for expected in ("西方古典脉络", "世界传统与历史", "流行与根源", "戏剧、影像与功能", "融合与跨界"):
            self.assertIn(expected, families)
        total_items = 0
        for fam in music_map:
            with self.subTest(family=fam.get("family")):
                self.assertTrue(fam["family"].strip())
                self.assertGreaterEqual(len(fam["items"]), 4)
                for item in fam["items"]:
                    self.assertTrue(item["name"].strip())
                    self.assertTrue(item["note"].strip())
                    self.assertGreaterEqual(len(item["note"]), 10)
                    total_items += 1
        self.assertGreaterEqual(total_items, 30)
        all_names = [item["name"] for fam in music_map for item in fam["items"]]
        for needle in ("凯尔特", "中世纪", "古埃及", "巴洛克", "歌剧", "摇滚", "流行", "现代融合"):
            self.assertTrue(any(needle in name for name in all_names), f"音乐地图应覆盖「{needle}」")
        for extra in ("文艺复兴", "古典主义", "浪漫主义", "爵士", "布鲁斯", "电影配乐", "国风", "电子"):
            self.assertTrue(any(extra in name for name in all_names), f"音乐地图应覆盖常见类型「{extra}」")


class TestKnowledgeAPI(unittest.TestCase):
    def setUp(self):
        clear_cache()

    def test_get_styles_copy_and_order(self):
        styles = get_styles()
        self.assertEqual([s["id"] for s in styles], STYLE_ORDER)
        self.assertEqual(styles[0]["id"], "pop")
        styles[0]["name"] = "被改坏了"
        styles[0]["music"]["progression"]["A"].append("X")
        again = get_styles()
        self.assertNotEqual(again[0]["name"], "被改坏了")
        self.assertNotIn("X", again[0]["music"]["progression"]["A"])
        self.assertEqual(get_style("celtic")["music"]["progression"]["A"], ["D", "G", "D", "A"])
        # 新风格同样受深拷贝保护
        styles = get_styles()
        styles[1]["name"] = "坏"
        self.assertNotEqual(get_style("pop_ballad")["name"], "坏")

    def test_get_style(self):
        celtic = get_style("celtic")
        self.assertIsNotNone(celtic)
        self.assertEqual(celtic["id"], "celtic")
        self.assertIn("instruments", celtic)
        self.assertIn("default_instruments", celtic)
        self.assertIn("music", celtic)
        self.assertIsNone(get_style("not-a-style"))
        self.assertIsNone(get_style(None))
        celtic["name"] = "x"
        self.assertEqual(get_style("celtic")["name"], "凯尔特民谣")
        for sid in STYLE_ORDER:
            self.assertIsNotNone(get_style(sid))

    def test_get_instruments(self):
        all_inst = get_instruments()
        self.assertIsInstance(all_inst, dict)
        self.assertGreaterEqual(len(all_inst), 25)
        harp = get_instrument("harp")
        self.assertEqual(harp["name"], "竖琴")
        self.assertEqual(set(harp["roles"]), {"lead", "harmony"})
        self.assertIsNone(get_instrument("kazoo"))
        harp["roles"].append("rhythm")
        self.assertEqual(get_instrument("harp")["roles"], ["lead", "harmony"])

    def test_get_lexicon_copy(self):
        lex = get_lexicon()
        n_terms = len(lex["terms"])
        lex["terms"].clear()
        lex["map"][0]["items"].clear()
        self.assertEqual(len(get_lexicon()["terms"]), n_terms)
        self.assertTrue(get_lexicon()["map"][0]["items"])

    def test_clear_cache_reloads(self):
        before = get_styles()
        clear_cache()
        after = get_styles()
        self.assertEqual([s["id"] for s in before], [s["id"] for s in after])


class TestOptionsData(unittest.TestCase):
    """data/options.json 与 knowledge 的选项接口（契约 V1.2 §2.2 / §2.4）。"""

    def setUp(self):
        clear_cache()

    def test_options_contract(self):
        opts = get_options()
        self.assertEqual(set(opts), {"keys", "modes", "emotion_arcs"})
        self.assertEqual(opts["keys"], ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])
        self.assertEqual(len(opts["keys"]), 12)
        mode_ids = [m["id"] for m in opts["modes"]]
        self.assertEqual(mode_ids, ["major", "minor", "dorian", "phrygian", "lydian", "mixolydian",
                                    "locrian", "harmonic_minor", "phrygian_dominant"])
        for m in opts["modes"]:
            self.assertEqual(set(m), {"id", "name", "name_en", "mood"})
            for field in ("name", "name_en", "mood"):
                self.assertTrue(isinstance(m[field], str) and m[field].strip(), f"mode {m['id']}.{field}")
        arc_ids = [a["id"] for a in opts["emotion_arcs"]]
        self.assertEqual(arc_ids, ["steady", "rise", "calm_to_burst", "sad_to_relief", "happy_to_soft", "intense_to_calm"])
        for a in opts["emotion_arcs"]:
            self.assertEqual(set(a), {"id", "name", "description"})
            for field in ("name", "description"):
                self.assertTrue(isinstance(a[field], str) and a[field].strip(), f"arc {a['id']}.{field}")
        # knowledge 便捷接口与 options 一致
        self.assertEqual(get_key_options(), opts["keys"])
        self.assertEqual(get_mode_options(), opts["modes"])
        self.assertEqual(get_emotion_arc_options(), opts["emotion_arcs"])
        self.assertEqual([m["id"] for m in get_mode_options()], mode_ids)

    def test_options_are_deep_copied(self):
        opts = get_options()
        opts["keys"].append("Z")
        opts["modes"][0]["name"] = "坏"
        opts["emotion_arcs"][0]["name"] = "坏"
        self.assertNotIn("Z", get_key_options())
        self.assertNotEqual(get_mode_options()[0]["name"], "坏")
        self.assertNotEqual(get_emotion_arc_options()[0]["name"], "坏")
        # get_styles 的 family/cover_theme/category 也在每张卡里
        for style in get_styles():
            self.assertIn("category", style)
            self.assertIn("family", style)
            self.assertIn("cover_theme", style)

    def test_style_categories_are_copies(self):
        cats = get_style_categories()
        cats[0]["style_ids"].clear()
        cats[0]["name"] = "坏"
        again = get_style_categories()
        self.assertEqual(again[0]["name"], "流行")
        self.assertEqual(again[0]["style_ids"], ["pop", "pop_ballad", "pop_healing", "pop_retro"])

    def test_mode_and_key_coverage_across_styles(self):
        # 新风格把 9 调式中的 5 种带进默认设置（major/minor/dorian/lydian/phrygian_dominant）
        modes = {parse_key(s["default_key"])[1] for s in get_styles()}
        self.assertTrue({"major", "minor", "dorian", "lydian", "phrygian_dominant"} <= modes)
        # 24 个风格默认调性覆盖 6 个以上主音（其余主音由用户显式指定）
        tonics = {parse_key(s["default_key"])[2] for s in get_styles()}
        self.assertGreaterEqual(len(tonics), 6)
        self.assertLessEqual(len(tonics), 12)


if __name__ == "__main__":
    unittest.main()
