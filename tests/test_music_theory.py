"""乐理工具测试：音名/MIDI、音阶与调式、和弦、拍号与强拍。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent.music.theory import (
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


if __name__ == "__main__":
    unittest.main()
