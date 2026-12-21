"""乐理工具测试：音名/MIDI、音阶与调式、和弦、拍号与强拍。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent.knowledge import get_styles
from music_agent.music.theory import (
    KEY_NAMES,
    MODE_IDS,
    NOTE_TO_PC,
    SCALES,
    bar_index,
    beat_in_bar,
    chord_name_cn,
    chord_pcs,
    chord_voicing,
    is_diatonic_chord,
    is_strong_beat,
    key_display_cn,
    meter_beats_per_bar,
    midi_to_name,
    name_to_midi,
    nearest_with_pcs,
    normalize_meter,
    parse_chord,
    parse_key,
    pc_name,
    remap_progression_symbols,
    scale_notes,
    scale_pcs,
    strong_beat_offsets,
)


class TestNotesAndKeys(unittest.TestCase):
    def test_midi_name_roundtrip(self):
        self.assertEqual(midi_to_name(60), "C4")
        self.assertEqual(midi_to_name(69), "A4")
        self.assertEqual(midi_to_name(74), "D5")
        self.assertEqual(midi_to_name(50), "D3")
        for midi in (36, 48, 60, 72, 74, 81, 96, 108):
            self.assertEqual(name_to_midi(midi_to_name(midi)), midi)
        self.assertEqual(name_to_midi("C#4"), 61)
        self.assertEqual(name_to_midi("Db4"), 61)
        self.assertEqual(name_to_midi("C-1"), 0)
        with self.assertRaises(ValueError):
            name_to_midi("H4")

    def test_parse_key_and_scale(self):
        root_pc, mode, root = parse_key("D major")
        self.assertEqual((root_pc, mode, root), (2, "major", "D"))
        self.assertEqual(scale_notes("D major"), ["D", "E", "F#", "G", "A", "B", "C#"])
        self.assertEqual(scale_notes("E minor"), ["E", "F#", "G", "A", "B", "C", "D"])
        self.assertEqual(scale_notes("C major"), ["C", "D", "E", "F", "G", "A", "B"])
        self.assertEqual(scale_notes("A minor"), ["A", "B", "C", "D", "E", "F", "G"])
        self.assertEqual(scale_notes("G major"), ["G", "A", "B", "C", "D", "E", "F#"])
        self.assertEqual(scale_notes("A major"), ["A", "B", "C#", "D", "E", "F#", "G#"])
        self.assertEqual(scale_notes("B minor"), ["B", "C#", "D", "E", "F#", "G", "A"])
        self.assertEqual(parse_key("D 大调")[0:2], (2, "major"))
        self.assertEqual(parse_key("E 小调")[0:2], (4, "minor"))
        self.assertEqual(key_display_cn("D major"), "D 大调")
        self.assertEqual(key_display_cn("E minor"), "E 小调")
        with self.assertRaises(ValueError):
            parse_key("H major")

    def test_scale_pcs(self):
        self.assertEqual(set(scale_pcs("D major")), {2, 4, 6, 7, 9, 11, 1})
        self.assertEqual(set(scale_pcs("E minor")), {4, 6, 7, 9, 11, 0, 2})
        self.assertEqual(pc_name(6), "F#")

    def test_nearest_with_pcs(self):
        # D 大调里找 D/F#/A（D 和弦）：离 E5(76) 最近的是 F#5(78) 与 D5(74) 距离都是 2 → 取较低 D5
        self.assertEqual(nearest_with_pcs(76, {2, 6, 9}, 74, 86), 74)
        # 离 G5(79) 最近的是 F#5(78)
        self.assertEqual(nearest_with_pcs(79, {2, 6, 9}, 74, 86), 78)
        # D#（pc 3）在 [74, 86] 内只有 75；把音域限制在 [76, 86] 就没有可用音 → None
        self.assertEqual(nearest_with_pcs(76, {3}, 74, 86), 75)
        self.assertIsNone(nearest_with_pcs(76, {3}, 76, 86))


class TestChords(unittest.TestCase):
    def test_parse_and_pcs(self):
        self.assertEqual(chord_pcs("D"), [2, 6, 9])
        self.assertEqual(chord_pcs("Bm"), [11, 2, 6])
        self.assertEqual(chord_pcs("F#m"), [6, 9, 1])
        self.assertEqual(chord_pcs("Dm"), [2, 5, 9])
        self.assertEqual(parse_chord("Bm")[1:], ("B", "m"))
        self.assertEqual(chord_name_cn("D"), "D 大三和弦")
        self.assertEqual(chord_name_cn("Bm"), "B 小三和弦")
        self.assertEqual(chord_name_cn("F#m"), "F# 小三和弦")
        with self.assertRaises(ValueError):
            parse_chord("Hm")

    def test_voicing(self):
        self.assertEqual(chord_voicing("D"), [50, 54, 57])
        self.assertEqual(chord_voicing("C"), [48, 52, 55])
        self.assertEqual(chord_voicing("Bm"), [59, 62, 66])
        self.assertEqual(chord_voicing("Em"), [52, 55, 59])
        self.assertEqual(len(chord_voicing("G7")), 4)
        for symbol in ("D", "G", "A", "Bm", "Em", "C", "Am", "Dm", "F#m", "F"):
            notes = chord_voicing(symbol)
            self.assertGreaterEqual(len(notes), 3)
            self.assertEqual(notes, sorted(notes))
            self.assertTrue(48 <= notes[0] <= 59)

    def test_diatonic(self):
        d_major = scale_pcs("D major")
        for symbol in ("D", "G", "A", "Bm", "Em", "F#m"):
            self.assertTrue(is_diatonic_chord(symbol, d_major), symbol)
        self.assertFalse(is_diatonic_chord("F", d_major))
        self.assertFalse(is_diatonic_chord("C", d_major))
        self.assertTrue(is_diatonic_chord("Am", scale_pcs("A minor")))
        self.assertTrue(is_diatonic_chord("Dm", scale_pcs("A minor")))


class TestMeterAndStrongBeats(unittest.TestCase):
    def test_beats_per_bar(self):
        self.assertEqual(meter_beats_per_bar("4/4"), 4.0)
        self.assertEqual(meter_beats_per_bar("6/8"), 3.0)
        self.assertEqual(meter_beats_per_bar("3/4"), 3.0)
        self.assertEqual(normalize_meter(" 6 / 8 "), "6/8")
        with self.assertRaises(ValueError):
            meter_beats_per_bar("x")

    def test_strong_beat_offsets(self):
        self.assertEqual(strong_beat_offsets("4/4"), [0.0, 2.0])
        self.assertEqual(strong_beat_offsets("6/8"), [0.0, 1.5])
        self.assertEqual(strong_beat_offsets("3/4"), [0.0, 2.0])

    def test_is_strong_beat(self):
        # 4/4：每小节第 0、2 拍
        self.assertTrue(is_strong_beat(0.0, "4/4"))
        self.assertTrue(is_strong_beat(2.0, "4/4"))
        self.assertTrue(is_strong_beat(4.0, "4/4"))
        self.assertTrue(is_strong_beat(6.0, "4/4"))
        self.assertFalse(is_strong_beat(1.0, "4/4"))
        self.assertFalse(is_strong_beat(1.5, "4/4"))
        self.assertFalse(is_strong_beat(3.5, "4/4"))
        # 6/8：每小节第 0、1.5 拍（共 3 拍一小节）
        self.assertTrue(is_strong_beat(0.0, "6/8"))
        self.assertTrue(is_strong_beat(1.5, "6/8"))
        self.assertTrue(is_strong_beat(3.0, "6/8"))
        self.assertTrue(is_strong_beat(4.5, "6/8"))
        self.assertFalse(is_strong_beat(0.5, "6/8"))
        self.assertFalse(is_strong_beat(2.0, "6/8"))
        # 3/4：第 0、2 拍
        self.assertTrue(is_strong_beat(0.0, "3/4"))
        self.assertTrue(is_strong_beat(2.0, "3/4"))
        self.assertFalse(is_strong_beat(1.0, "3/4"))
        self.assertFalse(is_strong_beat(1.5, "3/4"))

    def test_bar_helpers(self):
        self.assertEqual(bar_index(0.0, 4.0), 0)
        self.assertEqual(bar_index(4.0, 4.0), 1)
        self.assertEqual(bar_index(7.5, 4.0), 1)
        self.assertEqual(bar_index(6.0, 3.0), 2)
        self.assertEqual(beat_in_bar(6.0, 3.0), 0.0)
        self.assertEqual(beat_in_bar(7.5, 3.0), 1.5)
        self.assertEqual(bar_index(3.0, 3.0), 1)


class TestModesAndKeysV12(unittest.TestCase):
    """v1.2：9 种调式、12 个主音、中文显示、按级数重映射和声进行。"""

    #: 9 种调式相对主音的半音结构（与 options.json 的 modes 一一对应）
    EXPECTED_INTERVALS = {
        "major": [0, 2, 4, 5, 7, 9, 11],
        "minor": [0, 2, 3, 5, 7, 8, 10],
        "dorian": [0, 2, 3, 5, 7, 9, 10],
        "phrygian": [0, 1, 3, 5, 7, 8, 10],
        "lydian": [0, 2, 4, 6, 7, 9, 11],
        "mixolydian": [0, 2, 4, 5, 7, 9, 10],
        "locrian": [0, 1, 3, 5, 6, 8, 10],
        "harmonic_minor": [0, 2, 3, 5, 7, 8, 11],
        "phrygian_dominant": [0, 1, 4, 5, 7, 8, 10],
    }

    def test_mode_ids_and_scales(self):
        self.assertEqual(MODE_IDS, ["major", "minor", "dorian", "phrygian", "lydian", "mixolydian",
                                    "locrian", "harmonic_minor", "phrygian_dominant"])
        for mode in MODE_IDS:
            with self.subTest(mode=mode):
                self.assertEqual(SCALES[mode], self.EXPECTED_INTERVALS[mode])
                root_pc, parsed_mode, _ = parse_key("C " + mode)
                self.assertEqual((root_pc, parsed_mode), (0, mode))
                self.assertEqual(scale_pcs("C " + mode), self.EXPECTED_INTERVALS[mode])
                # 每个调式 7 个音、互不相同、首音为主音
                for tonic in KEY_NAMES:
                    key = f"{tonic} {mode}"
                    pcs = scale_pcs(key)
                    self.assertEqual(len(pcs), 7)
                    self.assertEqual(len(set(pcs)), 7)
                    self.assertEqual(pcs[0], NOTE_TO_PC[tonic])
                    names = scale_notes(key)
                    self.assertEqual(names[0], tonic)
                    self.assertTrue(all(n[0] in "ABCDEFG" and len(n) <= 2 and (len(n) == 1 or n[1] == "#") for n in names))

    def test_mode_specific_notes(self):
        self.assertEqual(scale_notes("D dorian"), ["D", "E", "F", "G", "A", "B", "C"])
        self.assertEqual(scale_notes("C lydian"), ["C", "D", "E", "F#", "G", "A", "B"])
        self.assertEqual(scale_notes("D phrygian_dominant"), ["D", "D#", "F#", "G", "A", "A#", "C"])
        self.assertEqual(scale_notes("A harmonic_minor"), ["A", "B", "C", "D", "E", "F", "G#"])
        self.assertEqual(scale_notes("B locrian"), ["B", "C", "D", "E", "F", "G", "A"])
        self.assertEqual(scale_notes("A phrygian"), ["A", "A#", "C", "D", "E", "F", "G"])
        self.assertEqual(scale_notes("G mixolydian"), ["G", "A", "B", "C", "D", "E", "F"])

    def test_mode_aliases(self):
        for text, expected in (
            ("D phrygian dominant", "phrygian_dominant"),
            ("D phrygian-dominant", "phrygian_dominant"),
            ("D Hijaz", "phrygian_dominant"),
            ("D 弗里吉亚属", "phrygian_dominant"),
            ("D 多利亚调式", "dorian"),
            ("D 和声小调", "harmonic_minor"),
            ("D harmonic minor", "harmonic_minor"),
            ("D 洛克里亚", "locrian"),
            ("D 混合利底亚调式", "mixolydian"),
            ("D 利底亚", "lydian"),
            ("D 弗里吉亚", "phrygian"),
            ("D 大调", "major"),
            ("D 小调", "minor"),
            ("D major", "major"),
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_key(text)[1], expected)
        with self.assertRaises(ValueError):
            parse_key("D blues")
        with self.assertRaises(ValueError):
            parse_key("H major")

    def test_key_display_cn_for_modes(self):
        expected = {
            "D major": "D 大调", "E minor": "E 小调", "D dorian": "D 多利亚调式",
            "A phrygian": "A 弗里吉亚调式", "C lydian": "C 利底亚调式",
            "D mixolydian": "D 混合利底亚调式", "B locrian": "B 洛克里亚调式",
            "A harmonic_minor": "A 和声小调", "D phrygian_dominant": "D 弗里吉亚属",
            "F# phrygian_dominant": "F# 弗里吉亚属", "A# dorian": "A# 多利亚调式",
        }
        for key, text in expected.items():
            with self.subTest(key=key):
                self.assertEqual(key_display_cn(key), text)
        self.assertEqual(key_display_cn("乱写"), "乱写")

    def test_remap_preserves_degrees(self):
        # 级数保持：D major [I, IV, I, V] → D dorian [i, IV, i, v]
        self.assertEqual(remap_progression_symbols(["D", "G", "D", "A"], "D major", "D dorian"),
                         ["Dm", "G", "Dm", "Am"])
        # 换主音：D major → A minor，同样级数 [i, iv, i, v]
        self.assertEqual(remap_progression_symbols(["D", "G", "D", "A"], "D major", "A minor"),
                         ["Am", "Dm", "Am", "Em"])
        # 换调不换调式：D major → F# major（音级整体上移 4 个半音）
        self.assertEqual(remap_progression_symbols(["D", "G", "D", "A"], "D major", "F# major"),
                         ["F#", "B", "F#", "C#"])
        # D dorian 的 i–IV–v–IV → D major 的 I–IV–V–IV
        self.assertEqual(remap_progression_symbols(["Dm", "G", "Am", "G"], "D dorian", "D major"),
                         ["D", "G", "A", "G"])
        # 同一调性不变
        self.assertEqual(remap_progression_symbols(["C", "Am", "Dm", "G"], "C major", "C major"),
                         ["C", "Am", "Dm", "G"])

    def test_remap_can_produce_dim_and_aug(self):
        # A major 的 I–V–vi–IV 映射到 A phrygian_dominant：I–v°–VI+–iv
        out = remap_progression_symbols(["A", "E", "F#m", "D"], "A major", "A phrygian_dominant")
        self.assertEqual(out, ["A", "Edim", "Faug", "Dm"])
        scale = set(scale_pcs("A phrygian_dominant"))
        for symbol in out:
            self.assertTrue(is_diatonic_chord(symbol, scale), symbol)
            self.assertGreaterEqual(len(chord_voicing(symbol)), 3)
        self.assertIn("dim", "".join(out))
        self.assertIn("aug", "".join(out))

    def test_remap_all_styles_all_modes_stay_diatonic(self):
        keys = ["D", "F#", "A#", "C"]
        for style in get_styles():
            prog = style["music"]["progression"]
            from_key = style["default_key"]
            for mode in MODE_IDS:
                for key in keys:
                    target = f"{key} {mode}"
                    scale = set(scale_pcs(target))
                    for part in ("A", "B"):
                        remapped = remap_progression_symbols(list(prog[part]), from_key, target)
                        self.assertEqual(len(remapped), len(prog[part]))
                        for symbol in remapped:
                            self.assertTrue(is_diatonic_chord(symbol, scale),
                                            f"{style['id']} {from_key}→{target} {part}: {symbol}")
                            self.assertIn(parse_chord(symbol)[2], ("", "m", "dim", "aug"))

    def test_remap_invalid_input(self):
        with self.assertRaises(ValueError):
            remap_progression_symbols(["X"], "D major", "D dorian")  # 无法解析的和弦（根音 X 非法）
        with self.assertRaises(ValueError):
            remap_progression_symbols(["D"], "D major", "D blues")  # 非法调式
        with self.assertRaises(ValueError):
            remap_progression_symbols(["D#"], "D major", "G major")  # 根音不在原调（D# 不是 D 大调音级）


if __name__ == "__main__":
    unittest.main()
