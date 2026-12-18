"""数据与知识层测试：8 个曲风卡、25 件乐器、音乐小课堂、knowledge 接口。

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
    STYLE_ORDER,
    clear_cache,
    get_instrument,
    get_instruments,
    get_lexicon,
    get_style,
    get_styles,
)
from music_agent.music import engine
from music_agent.music.theory import (
    chord_pcs,
    is_diatonic_chord,
    meter_beats_per_bar,
    parse_chord,
    parse_key,
    scale_notes,
    scale_pcs,
)

EXPECTED_STYLES = {
    "celtic": {"name": "凯尔特民谣", "name_en": "Celtic Folk", "meter": "6/8", "key": "D major", "bpm": 96},
    "medieval": {"name": "中世纪", "name_en": "Medieval", "meter": "6/8", "key": "E minor", "bpm": 104},
    "baroque": {"name": "巴洛克", "name_en": "Baroque", "meter": "4/4", "key": "C major", "bpm": 100},
    "egyptian": {"name": "古埃及风格", "name_en": "Ancient Egyptian", "meter": "4/4", "key": "A minor", "bpm": 84},
    "opera": {"name": "歌剧", "name_en": "Opera", "meter": "4/4", "key": "G major", "bpm": 72},
    "rock": {"name": "摇滚", "name_en": "Rock", "meter": "4/4", "key": "E minor", "bpm": 132},
    "pop": {"name": "流行", "name_en": "Pop", "meter": "4/4", "key": "A major", "bpm": 112},
    "fusion": {"name": "现代融合", "name_en": "Modern Fusion", "meter": "4/4", "key": "B minor", "bpm": 102},
}

STYLE_REQUIRED_FIELDS = [
    "id", "name", "name_en", "tagline", "icon", "palette", "cover_scene", "mood_words",
    "description", "history", "sound", "rhythm", "instruments_guide", "focus_terms",
    "keywords", "caveat", "sources", "bpm_range", "default_bpm", "meters", "default_meter",
    "default_key", "default_instruments", "instruments", "music",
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

    def test_eight_styles_in_fixed_order(self):
        self.assertEqual([s["id"] for s in self.styles], STYLE_ORDER)
        self.assertEqual(len(self.styles), 8)
        self.assertEqual(set(self.by_id), set(EXPECTED_STYLES))
        self.assertEqual(knowledge.STYLE_ORDER, ["celtic", "medieval", "baroque", "egyptian", "opera", "rock", "pop", "fusion"])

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
                self.assertIn(style["default_meter"], style["meters"])
                root_pc, mode, _ = parse_key(style["default_key"])
                self.assertIn(mode, ("major", "minor"))
                names = scale_notes(style["default_key"])
                self.assertEqual(len(names), 7)
                self.assertEqual(len(set(names)), 7)
                self.assertEqual(names[0], style["default_key"].split()[0])
                self.assertTrue(all(name[0] in "ABCDEFG" and len(name) in (1, 2)
                                    and (len(name) == 1 or name[1] == "#") for name in names))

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

    def test_eight_styles_really_differ(self):
        ids = STYLE_ORDER
        self.assertEqual(len({self.by_id[s]["default_bpm"] for s in ids}), 8, "8 个风格 BPM 应各不相同")
        self.assertEqual(len({tuple(self.by_id[s]["music"]["progression"]["A"]) for s in ids}), 8,
                         "8 个风格 A 段和声进行应各不相同")
        self.assertEqual(len({tuple(self.by_id[s]["music"]["progression"]["B"]) for s in ids}), 8)
        self.assertEqual(len({self.by_id[s]["music"]["accompaniment"] for s in ids}), 8,
                         "8 个风格伴奏织体应各不相同")
        self.assertEqual(len({self.by_id[s]["music"]["lead_style"] for s in ids}), 8,
                         "8 个风格主旋律写法应各不相同")
        self.assertEqual(len({self.by_id[s]["music"]["percussion_pattern"] for s in ids}), 8,
                         "8 个风格节奏型应各不相同")
        self.assertEqual(len({tuple(self.by_id[s]["music"]["motif_rhythm"]) for s in ids}), 8,
                         "8 个风格动机节奏应各不相同")
        self.assertEqual(len({tuple(self.by_id[s]["music"]["b_rhythm"]) for s in ids}), 8)
        self.assertEqual(len({tuple(sorted(self.by_id[s]["music"]["energy_curve"].items())) for s in ids}), 8,
                         "8 个风格能量曲线应各不相同")
        self.assertEqual(len({self.by_id[s]["default_key"] for s in ids}), 7,
                         "调性应有区分（至少 7 种不同调，其中两个风格可共享小调但其余参数不同）")
        self.assertEqual(len({tuple(tuple(x) for x in self.by_id[s]["music"]["chord_hits"]) for s in ids}) >= 7, True)
        self.assertEqual(len({self.by_id[s]["music"]["arrangement"]["lead_intro"] for s in ids}), 2,
                         "前奏是否由主旋律开场也应有区别")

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
        # 知识卡要能单独支撑「介绍音乐类型与元素」
        for sid, style in self.by_id.items():
            for field in ("description", "history", "sound", "rhythm", "instruments_guide"):
                self.assertGreaterEqual(len(style[field]), 25, f"{sid}.{field} 太短")
            self.assertTrue(any(term in style["rhythm"] for term in ("拍", "节奏", "律动", "鼓")))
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
        combos = {
            "celtic": (["tin_whistle", "harp", "bodhran"], {"lead", "harmony", "rhythm"}),
            "medieval": (["recorder", "harp", "frame_drum"], {"lead", "harmony", "rhythm"}),
            "baroque": (["flute", "harpsichord", "cello"], {"lead", "harmony", "bass"}),
            "egyptian": (["ney", "lyre", "frame_drum"], {"lead", "harmony", "rhythm"}),
            "opera": (["voice", "strings", "cello", "timpani"], {"lead", "harmony", "bass", "rhythm"}),
            "rock": (["electric_guitar", "bass", "drum_kit"], {"lead", "harmony", "bass", "rhythm"}),
            "pop": (["voice", "piano", "bass", "drum_kit"], {"lead", "harmony", "bass", "rhythm"}),
            "fusion": (["dizi", "synth_pad", "bass", "drum_kit"], {"lead", "harmony", "bass", "rhythm"}),
        }
        for style in get_styles():
            with self.subTest(style=style["id"]):
                self.assertEqual(style["default_instruments"], combos[style["id"]][0])
                lead_id = style["default_instruments"][0]
                specs = engine.plan_track_specs(style, style["default_instruments"], lead_id)
                roles = {spec["role"] for spec in specs}
                self.assertEqual(roles, combos[style["id"]][1])
                self.assertEqual(specs[0]["role"], "lead")
                self.assertEqual(specs[0]["instrument_id"], lead_id)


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
        styles[0]["name"] = "被改坏了"
        styles[0]["music"]["progression"]["A"].append("X")
        again = get_styles()
        self.assertNotEqual(again[0]["name"], "被改坏了")
        self.assertNotIn("X", again[0]["music"]["progression"]["A"])
        self.assertEqual(again[0]["music"]["progression"]["A"], ["D", "G", "D", "A"])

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


if __name__ == "__main__":
    unittest.main()
