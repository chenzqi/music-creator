"""作曲引擎测试：8 风格默认编制、时长/曲式、确定性、初稿→修复闭环、配器组合、音乐性。

覆盖：
- 8 风格 × 默认编制：compose(draft=False) → validate 为空；
- 8 风格 × 30/45/60/90 秒（另有 15/180 极值）：时长 ±28%、偶数小节、曲式配比；
- 不变量：form/chords/tracks/notes/motif/channels/range/scale/lead 主段有音符……
- 确定性（同 seed 同请求可复现；不同 seed 不同）；
- draft=True 产生可修复 warning（至少 2 条、且远少于全部强拍）、fix 后 validate 为空、A 段开头 == motif；
- 全部允许乐器编制、单主旋律乐器独奏、组合错误提示；
- 8 风格听感差异（和声/节奏/织体/音色/旋律）、A↔A3 相似度高于 A↔B、主旋律跳进与声部平衡。
"""
import copy
import json
import re
import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent.knowledge import STYLE_ORDER, get_emotion_arc_options, get_instruments, get_style, get_styles
from music_agent.music import apply_revision, compose_song, validate
from music_agent.music import engine
from music_agent.music.theory import (
    NOTE_TO_PC,
    bar_index,
    chord_name_cn,
    chord_pcs,
    is_diatonic_chord,
    is_strong_beat,
    key_display_cn,
    meter_beats_per_bar,
    midi_to_name,
    parse_key,
    remap_progression_symbols,
    scale_notes,
    scale_pcs,
)

SECTION_ORDER = ["intro", "A", "A2", "B", "A3", "outro"]
SECTION_NAMES = ["前奏", "A 段", "A′ 段", "B 段", "A″ 段", "尾奏"]
MAIN_SECTIONS = ["A", "A2", "B", "A3"]
REQUIRED_PROJECT_FIELDS = [
    "schema_version", "id", "created_at", "updated_at", "title", "title_options", "style",
    "mood", "keywords", "bpm", "meter", "key", "tonic", "mode", "key_display", "emotion_arc",
    "scale_notes", "target_duration", "duration_seconds", "complexity", "seed",
    "instruments", "form", "total_beats", "motif", "rhythm_pattern", "chords", "tracks",
    "cover", "suno", "revision",
]
MAIN_BAR_OPTIONS = {2, 4, 8, 12, 16, 20, 24}
DRUM_KEYS = {36, 38, 39, 42, 45, 46, 47, 49, 50, 54}
#: 旧 8 风格（v1.0）的默认期望：v1.2 中必须保持不变
STYLE_EXPECT = {
    "celtic": {"meter": "6/8", "key": "D major", "bpm": 96, "lead": "tin_whistle"},
    "medieval": {"meter": "6/8", "key": "E minor", "bpm": 104, "lead": "recorder"},
    "baroque": {"meter": "4/4", "key": "C major", "bpm": 100, "lead": "flute"},
    "egyptian": {"meter": "4/4", "key": "A minor", "bpm": 84, "lead": "ney"},
    "opera": {"meter": "4/4", "key": "G major", "bpm": 72, "lead": "voice"},
    "rock": {"meter": "4/4", "key": "E minor", "bpm": 132, "lead": "electric_guitar"},
    "pop": {"meter": "4/4", "key": "A major", "bpm": 112, "lead": "voice"},
    "fusion": {"meter": "4/4", "key": "B minor", "bpm": 102, "lead": "dizi"},
}
ALL_KEYS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
ALL_MODES = ["major", "minor", "dorian", "phrygian", "lydian", "mixolydian", "locrian",
             "harmonic_minor", "phrygian_dominant"]


def compose(style="celtic", **kw):
    kw.setdefault("seed", 20261218)
    return compose_song({"style_id": style, **kw})


def minus_meta(project):
    """去掉每次都会变的时间戳/id，用于确定性比较。"""
    data = copy.deepcopy(project)
    for key in ("id", "created_at", "updated_at"):
        data.pop(key, None)
    return data


class MusicTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.instruments = get_instruments()

    # ---- 小工具 ---------------------------------------------------------
    @staticmethod
    def lead(p):
        return next(t for t in p["tracks"] if t["role"] == "lead")

    @staticmethod
    def section(p, sid):
        return next(s for s in p["form"] if s["id"] == sid)

    @staticmethod
    def lead_notes(p, sid):
        return [n for n in MusicTestBase.lead(p)["notes"] if n["section"] == sid]

    @staticmethod
    def section_notes(p, sid):
        return [n for t in p["tracks"] for n in t["notes"] if n["section"] == sid]

    def head_pairs(self, p, sid, bars=2):
        sec = self.section(p, sid)
        bpb = meter_beats_per_bar(p["meter"])
        notes = sorted(
            [n for n in self.lead(p)["notes"]
             if n["section"] == sid and n["start"] < sec["start_beat"] + bars * bpb - 1e-6],
            key=lambda n: n["start"],
        )
        return [(n["pitch"], round(n["dur"], 4)) for n in notes]

    def motif_pairs(self, p):
        return [(n["pitch"], round(n["beats"], 4)) for n in p["motif"]["notes"]]

    def chord_at(self, p, beat):
        bpb = meter_beats_per_bar(p["meter"])
        return {c["bar"]: c for c in p["chords"]}[bar_index(beat, bpb)]

    def strong_beat_notes(self, p, sid=None):
        notes = self.lead(p)["notes"]
        if sid is not None:
            notes = [n for n in notes if n["section"] == sid]
        return [n for n in notes if is_strong_beat(n["start"], p["meter"])]

    def assert_lead_strong_beats_are_chord_tones(self, p):
        for note in self.strong_beat_notes(p):
            chord = self.chord_at(p, note["start"])
            pcs = {x % 12 for x in chord["notes"]}
            self.assertIn(note["pitch"] % 12, pcs,
                          f"{note['section']} 段 {note['start']} 拍强拍音 {note['name']} 不是 {chord['symbol']} 和弦音")

    def assert_valid_clean(self, p):
        self.assertEqual(validate(p), [])

    # ---- 核心不变量检查 ---------------------------------------------------
    def check_invariants(self, p, draft_ok=False, expect_arc="steady", expect_meter=None, expect_key=None):
        """检查契约 §2.1 的全部硬不变量（draft_ok=True 时允许强拍非和弦音 warning）。

        expect_meter / expect_key 可指定非默认拍号/调性（v1.2 的 3/4、多利亚等）；
        不传时按曲风默认。默认值下即旧 8 风格的原有不变量。
        """
        for field in REQUIRED_PROJECT_FIELDS:
            self.assertIn(field, p, f"project 缺少字段 {field}")
        self.assertEqual(p["schema_version"], 1)
        self.assertRegex(p["id"], r"^\d{8}-\d{6}-[0-9a-f]{6}$")
        for ts_key in ("created_at", "updated_at"):
            parsed = datetime.fromisoformat(p[ts_key])
            self.assertIsNotNone(parsed.tzinfo, f"{ts_key} 应带时区")
        self.assertEqual(p["revision"], {"count": 0, "history": []})

        style = get_style(p["style"]["id"])
        self.assertIsNotNone(style)
        self.assertEqual(p["style"]["id"], style["id"])
        self.assertEqual(p["style"]["name"], style["name"])
        self.assertEqual(p["style"]["name_en"], style["name_en"])
        self.assertEqual(p["style"]["tagline"], style["tagline"])
        self.assertEqual(p["style"]["category"], style["category"])
        self.assertEqual(p["style"]["family"], style["family"])
        self.assertEqual(p["style"]["cover_theme"], style["cover_theme"])
        self.assertEqual(p["meter"], expect_meter or style["default_meter"])
        self.assertEqual(p["key"], expect_key or style["default_key"])
        self.assertEqual(p["tonic"], p["key"].split()[0])
        self.assertEqual(p["mode"], p["key"].split()[1])
        self.assertEqual(p["key_display"], key_display_cn(p["key"]))
        self.assertEqual(p["emotion_arc"]["id"], expect_arc)
        self.assertEqual(p["emotion_arc"]["name"], next(a["name"] for a in get_emotion_arc_options() if a["id"] == expect_arc))
        self.assertEqual(p["scale_notes"], scale_notes(p["key"]))
        scale = {NOTE_TO_PC[name] for name in p["scale_notes"]}
        self.assertEqual(len(scale), 7)
        self.assertIn(p["complexity"], ("simple", "standard"))
        self.assertTrue(50 <= p["bpm"] <= 180, p["bpm"])
        self.assertTrue(15 <= p["target_duration"] <= 180, p["target_duration"])
        bpb = meter_beats_per_bar(p["meter"])
        self.assertIn(round(bpb, 6), (3.0, 4.0))
        if p["meter"] == "6/8":
            self.assertEqual(bpb, 3.0)
        elif p["meter"] == "4/4":
            self.assertEqual(bpb, 4.0)
        else:
            self.assertEqual(p["meter"], "3/4")
            self.assertEqual(bpb, 3.0)
        self.assertTrue(isinstance(p["mood"], str) and p["mood"].strip())
        self.assertTrue(isinstance(p["title"], str) and p["title"].strip())
        self.assertTrue(isinstance(p["seed"], int))

        # ---------- 曲式 ----------
        form = p["form"]
        self.assertEqual([s["id"] for s in form], SECTION_ORDER)
        self.assertEqual([s["name"] for s in form], SECTION_NAMES)
        secs = {s["id"]: s for s in form}
        expect_bar, expect_beat = 0, 0.0
        total_bars = 0
        for sec in form:
            self.assertGreaterEqual(sec["bars"], 1)
            self.assertEqual(sec["bars"] % 2, 0, f"{sec['id']} 小节数应为偶数")
            if sec["id"] in ("intro", "outro"):
                self.assertEqual(sec["bars"], 2, f"{sec['id']} 固定 2 小节")
            else:
                self.assertIn(sec["bars"], MAIN_BAR_OPTIONS, f"{sec['id']} 小节数应为 2/4/8/12…")
            self.assertEqual(sec["start_bar"], expect_bar)
            self.assertAlmostEqual(sec["start_beat"], expect_beat, places=6)
            self.assertAlmostEqual(sec["duration_beats"], sec["bars"] * bpb, places=6)
            self.assertTrue(0.2 <= sec["energy"] <= 1.0, f"{sec['id']} energy 越界")
            self.assertTrue(isinstance(sec["description"], str) and sec["description"].strip(),
                            f"{sec['id']} 缺少 description")
            expect_bar += sec["bars"]
            expect_beat += sec["duration_beats"]
            total_bars += sec["bars"]
        self.assertEqual(secs["A"]["bars"], secs["A2"]["bars"], "A 与 A′ 小节数应相同")
        self.assertIn(secs["A3"]["bars"], (secs["A"]["bars"], 2 * secs["A"]["bars"]))
        self.assertEqual(secs["B"]["bars"] % 2, 0)
        self.assertAlmostEqual(p["total_beats"], total_bars * bpb, places=6)
        self.assertAlmostEqual(p["total_beats"], expect_beat, places=6)
        self.assertAlmostEqual(p["duration_seconds"], p["total_beats"] * 60.0 / p["bpm"], delta=0.11)
        self.assertLessEqual(
            abs(p["duration_seconds"] - p["target_duration"]) / p["target_duration"], 0.28 + 1e-9,
            f"时长 {p['duration_seconds']} 偏离目标 {p['target_duration']} 超过 28%",
        )

        # 能量曲线：默认 steady 下 intro < A < A2 < B < A3，outro 最低，A3 最高；
        # 其它情绪走向（rise / happy_to_soft 等）会改变形状，只要求 0.25–1.0 且各段可不同。
        curve = {s["id"]: s["energy"] for s in form}
        if expect_arc == "steady":
            self.assertLess(curve["intro"], curve["A"])
            self.assertLess(curve["A"], curve["A2"])
            self.assertLess(curve["A2"], curve["B"])
            self.assertLess(curve["B"], curve["A3"])
            self.assertLess(curve["outro"], curve["A2"])
            self.assertEqual(max(curve, key=curve.get), "A3")
        else:
            for sid, val in curve.items():
                self.assertTrue(0.25 <= val <= 1.0, f"{sid} 能量 {val} 越界")
            # 情绪走向必须真的进入 project.form.energy，而不是只记录 arc 名称
            base_curve = style["music"]["energy_curve"]
            self.assertNotEqual(curve, {sid: round(float(base_curve.get(sid, 0.6)), 4) for sid in SECTION_ORDER},
                                f"{expect_arc} 应改变默认能量曲线")

        # ---------- 和弦（默认调性沿用曲风进行；换调/换调式按级数重映射，全部落在当前音阶内） ----------
        chords = p["chords"]
        self.assertEqual(len(chords), total_bars)
        default_root_pc, default_mode, _ = parse_key(style["default_key"])
        is_default_key = (p["tonic"] == (style["default_key"].split()[0]) and
                          p["mode"] == {"ionian": "major", "aeolian": "minor"}.get(default_mode, default_mode))
        if is_default_key:
            prog_a = style["music"]["progression"]["A"]
            prog_b = style["music"]["progression"]["B"]
        else:
            prog_a = remap_progression_symbols(style["music"]["progression"]["A"], style["default_key"], p["key"])
            prog_b = remap_progression_symbols(style["music"]["progression"]["B"], style["default_key"], p["key"])
        for i, ch in enumerate(chords):
            self.assertEqual(ch["bar"], i)
            self.assertAlmostEqual(ch["beat"], i * bpb, places=6)
            self.assertAlmostEqual(ch["duration_beats"], bpb, places=6)
            self.assertEqual(ch["name"], chord_name_cn(ch["symbol"]))
            self.assertGreaterEqual(len(ch["notes"]), 3)
            self.assertTrue(all(isinstance(n, int) and 0 <= n <= 127 for n in ch["notes"]))
            pcs = {n % 12 for n in ch["notes"]}
            self.assertTrue(pcs <= scale, f"和弦 {ch['symbol']} 含调外音")
            self.assertEqual(pcs, set(chord_pcs(ch["symbol"])))
            self.assertEqual(len(set(ch["notes"])), len(ch["notes"]))
            self.assertTrue(is_diatonic_chord(ch["symbol"], scale), f"和弦 {ch['symbol']} 不是当前调内和弦")

        def symbols_of(sid):
            sec = secs[sid]
            return [ch["symbol"] for ch in chords[sec["start_bar"]: sec["start_bar"] + sec["bars"]]]

        def expected_symbols(sid, bars):
            if sid == "B":
                src = prog_b
                return [src[i % len(src)] for i in range(bars)]
            src = prog_a
            syms = [src[i % len(src)] for i in range(bars)]
            if sid == "A3" and bars >= 4:
                syms[-2:] = [src[3 % len(src)], src[0]]
            if sid == "outro" and bars >= 2:
                syms[-2:] = [src[3 % len(src)], src[0]]
            return syms

        for sid in SECTION_ORDER:
            symbols = symbols_of(sid)
            self.assertEqual(symbols, expected_symbols(sid, secs[sid]["bars"]), f"{sid} 段和弦进行不符")
            self.assertEqual(len(symbols), secs[sid]["bars"])
        self.assertEqual(symbols_of("A")[:2], prog_a[:2])
        self.assertEqual(symbols_of("A2")[:2], prog_a[:2])
        self.assertEqual(symbols_of("B")[0], prog_b[0])
        self.assertEqual(symbols_of("A3")[0], prog_a[0])
        self.assertEqual(symbols_of("intro")[0], prog_a[0])
        self.assertEqual(symbols_of("outro")[-1], prog_a[0])
        if secs["A3"]["bars"] >= 4:
            self.assertEqual(symbols_of("A3")[-1], prog_a[0], "A″ 段应收在主和弦")

        # ---------- 编制 / 轨道 ----------
        entries = p["instruments"]
        self.assertTrue(entries)
        self.assertEqual(len({e["id"] for e in entries}), len(entries), "project.instruments 不能重复")
        entry_ids = [e["id"] for e in entries]
        for entry in entries:
            inst = self.instruments.get(entry["id"])
            self.assertIsNotNone(inst, f"编制里的未知乐器 {entry['id']}")
            self.assertEqual(entry["name"], inst["name"])
            self.assertEqual(entry["name_en"], inst["name_en"])
            self.assertIn(entry["role"], ("lead", "harmony", "bass", "rhythm"))
            self.assertTrue(entry.get("icon"))
            self.assertIn(entry["id"], style["instruments"], "编制应只用该曲风允许的乐器")

        tracks = p["tracks"]
        self.assertTrue(tracks)
        self.assertEqual(tracks[0]["role"], "lead", "主旋律轨应排在最前")
        track_ids = [t["id"] for t in tracks]
        self.assertEqual(len(track_ids), len(set(track_ids)), "轨道 id 不能重复")
        lead_tracks = [t for t in tracks if t["role"] == "lead"]
        self.assertEqual(len(lead_tracks), 1, "应恰好有一条主旋律轨")
        lead_track = lead_tracks[0]
        lead_inst = self.instruments[lead_track["instrument_id"]]
        lead_range = lead_inst["range"]

        track_instruments = {t["instrument_id"] for t in tracks}
        for iid in entry_ids:
            self.assertIn(iid, track_instruments, f"编制里的 {iid} 没有任何轨道")
        self.assertTrue(track_instruments <= set(entry_ids), "轨道使用的乐器应在编制里")

        melodic_tracks = []
        for t in tracks:
            for field in ("id", "name", "role", "instrument_id", "instrument", "kind",
                          "channel", "program", "gain", "pan", "notes"):
                self.assertIn(field, t, f"轨道 {t.get('id')} 缺少字段 {field}")
            inst = self.instruments.get(t["instrument_id"])
            self.assertIsNotNone(inst)
            self.assertEqual(t["instrument"], inst["name"])
            self.assertEqual(t["program"], inst["gm_program"])
            self.assertEqual(t["kind"], "percussion" if inst["family"] == "percussion" else "melodic")
            self.assertIn(t["role"], ("lead", "harmony", "bass", "rhythm"))
            self.assertTrue(0.0 < t["gain"] <= 1.0)
            self.assertTrue(-1.0 <= t["pan"] <= 1.0)
            self.assertTrue(t["name"].strip())
            notes = t["notes"]
            self.assertTrue(notes, f"轨道 {t['id']} notes 不能为空")
            if t["kind"] == "percussion":
                self.assertEqual(t["channel"], 9, "打击乐轨 channel 必须为 9")
                self.assertEqual(t["role"], "rhythm")
                self.assertEqual(inst["family"], "percussion")
            else:
                melodic_tracks.append(t)
                self.assertIn(t["channel"], range(0, 9), "旋律轨 channel 应在 0–8")
                if inst["family"] == "percussion":
                    self.fail("只有 percussion 家族才应是 kind=percussion")
            for n in notes:
                for field in ("start", "dur", "pitch", "name", "vel", "section"):
                    self.assertIn(field, n, f"轨道 {t['id']} 的音符缺少 {field}")
                self.assertIn(n["section"], secs)
                sec = secs[n["section"]]
                self.assertTrue(n["start"] >= sec["start_beat"] - 1e-6,
                                f"{t['id']} 音符起点 {n['start']} 早于 {n['section']} 起点")
                self.assertTrue(n["start"] + n["dur"] <= sec["start_beat"] + sec["duration_beats"] + 1e-6,
                                f"{t['id']} 音符越过 {n['section']} 结尾")
                self.assertGreater(n["dur"], 0)
                self.assertTrue(0 <= n["pitch"] <= 127)
                self.assertTrue(1 <= n["vel"] <= 127)
                self.assertTrue(isinstance(n["name"], str) and n["name"])
                # section 字段与位置一致
                self.assertEqual(n["section"], self._locate(p, n["start"]))
                if t["kind"] == "melodic":
                    self.assertEqual(n["name"], midi_to_name(n["pitch"]))
                    self.assertIn(n["pitch"] % 12, scale,
                                  f"{t['id']} 的音符 {n['name']} 是调外音")
                    self.assertTrue(inst["range"][0] <= n["pitch"] <= inst["range"][1],
                                    f"{t['id']} 的音符 {n['name']} 超出 {inst['name']} 音域 {inst['range']}")
                else:
                    self.assertIn(n["pitch"], DRUM_KEYS, f"打击乐音符 {n['pitch']} 不是约定的 GM 鼓键位")
        # 旋律轨 channel 按顺序递增、不重复
        channels = [t["channel"] for t in melodic_tracks]
        self.assertEqual(channels, list(range(len(channels))), "旋律轨 channel 应按轨道顺序 0,1,2… 递增")
        self.assertLessEqual(len(melodic_tracks), 9, "旋律轨不能超过 9 条")

        # 每段至少一条轨有音符；lead 在 A/A2/B/A3 必须有音符
        for sid in SECTION_ORDER:
            self.assertTrue(self.section_notes(p, sid), f"{sid} 段没有任何音符")
        lead_sections = {n["section"] for n in lead_track["notes"]}
        for sid in MAIN_SECTIONS:
            self.assertIn(sid, lead_sections, f"主旋律在 {sid} 段必须有音符")
        # 每条轨的音符非空（上面已检查）；轨道数 / 段覆盖
        for sid in MAIN_SECTIONS:
            self.assertTrue(self.lead_notes(p, sid))

        # 主旋律：不重叠、跳进 ≤ 12 半音、强拍（修完/非初稿）对齐和弦音
        lead_notes = sorted(lead_track["notes"], key=lambda n: n["start"])
        for a, b in zip(lead_notes, lead_notes[1:]):
            self.assertLessEqual(a["start"] + a["dur"], b["start"] + 1e-6,
                                 f"主旋律音符重叠：{a['name']}@{a['start']} 与 {b['name']}@{b['start']}")
        for a, b in zip(lead_notes, lead_notes[1:]):
            if a["section"] == b["section"]:
                self.assertLessEqual(abs(b["pitch"] - a["pitch"]), 12,
                                     f"主旋律跳进过大：{a['name']} → {b['name']}（{a['section']}）")
        if draft_ok:
            # 允许 strong_beat_non_chord warning，但其它硬约束仍要满足
            pass
        else:
            self.assert_lead_strong_beats_are_chord_tones(p)

        # ---------- 动机 ----------
        motif = p["motif"]
        for field in ("name", "description", "notes"):
            self.assertIn(field, motif)
        self.assertTrue(isinstance(motif["name"], str) and motif["name"].strip())
        self.assertTrue(isinstance(motif["description"], str) and motif["description"].strip())
        self.assertTrue(motif["notes"])
        self.assertAlmostEqual(sum(float(n["beats"]) for n in motif["notes"]), 2 * bpb, places=6)
        for mn in motif["notes"]:
            self.assertEqual(set(mn), {"pitch", "name", "beats"})
            self.assertIn(mn["pitch"] % 12, scale)
            self.assertEqual(mn["name"], midi_to_name(mn["pitch"]))
            self.assertTrue(lead_range[0] <= mn["pitch"] <= lead_range[1],
                            f"动机音符 {mn['name']} 超出主旋律乐器音域 {lead_range}")
            self.assertGreater(mn["beats"], 0)
        for mn in motif["notes"]:
            pass

        # 动机是 A 段来源：A / A3 开头两小节 == 动机（所有时长下 A/A3 都至少 2 小节）
        self.assertEqual(self.head_pairs(p, "A"), self.motif_pairs(p), "A 段开头两小节应等于动机")
        self.assertEqual(self.head_pairs(p, "A3"), self.motif_pairs(p), "A″ 段开头两小节应等于动机")
        # 动机强拍（相对 A 段和弦）应为和弦音：用 A 段和弦验证
        a_start = secs["A"]["start_beat"]
        t = a_start
        for mn in motif["notes"]:
            if is_strong_beat(t, p["meter"]):
                chord = self.chord_at(p, t)
                self.assertIn(mn["pitch"] % 12, {x % 12 for x in chord["notes"]},
                              f"动机强拍音 {mn['name']} 不是 {chord['symbol']} 和弦音")
            t += mn["beats"]

        # ---------- rhythm_pattern / 标题 / 关键词 / 封面 / Suno ----------
        rp = p["rhythm_pattern"]
        self.assertTrue(rp["name"].strip())
        self.assertTrue(rp["description"].strip())
        if p["meter"] == style["default_meter"]:
            self.assertEqual(len(rp["pattern"]), len(style["music"]["motif_rhythm"]))
            self.assertEqual([float(x) for x in rp["pattern"]], [float(x) for x in style["music"]["motif_rhythm"]],
                             "默认拍号下节奏型应与曲风数据一致")
        else:
            self.assertGreaterEqual(len(rp["pattern"]), 2)
            self.assertIn(p["meter"], rp["description"], "换拍号后节奏说明应写明实际拍号")
            self.assertTrue(all(float(x) > 0 for x in rp["pattern"]))
        self.assertAlmostEqual(sum(float(x) for x in rp["pattern"]), 2 * bpb, places=6)

        title_options = p["title_options"]
        self.assertGreaterEqual(len(title_options), 3)
        self.assertEqual(len(title_options), len(set(title_options)), "标题选项不能重复")
        self.assertEqual(p["title"], title_options[0])
        for t in title_options:
            self.assertIsInstance(t, str)
            self.assertTrue(t.strip())
            self.assertRegex(t, r"[\u4e00-\u9fff]", "标题应含中文")

        kws = p["keywords"]
        self.assertTrue(kws)
        self.assertEqual(len(kws), len(set(kws)))
        self.assertTrue(all(isinstance(k, str) and k.strip() for k in kws))
        self.assertIn(style["keywords"][0], kws)
        for entry in entries:
            pass
        from music_agent.music.engine import mood_keywords
        for mk in mood_keywords(p["mood"]):
            self.assertIn(mk, kws, f"情绪英文关键词 {mk} 应写进 keywords")

        cover = p["cover"]
        self.assertEqual(cover["image"], "cover.png")
        self.assertEqual(cover["palette"], style["palette"])
        self.assertEqual(cover["scene"], style["cover_scene"])
        self.assertTrue(cover["tagline"].strip())
        self.assertIn(p["title"], cover["prompt"])
        self.assertIn(style["cover_scene"], cover["prompt"])
        self.assertIn("no text", cover["prompt"].lower())
        self.assertIn("albums" if False else "cover", cover["prompt"].lower())

        suno = p["suno"]
        self.assertIn("BPM", suno["style_prompt"])
        self.assertIn(f"{p['bpm']} BPM", suno["style_prompt"])
        self.assertTrue(suno["style_prompt"].endswith("instrumental"))
        self.assertEqual(suno["lyrics"], "[Instrumental]")
        self.assertTrue(suno["exclude"].strip())
        self.assertEqual(suno["exclude"], style["music"]["suno_exclude"])

    def _locate(self, p, beat):
        for sec in p["form"]:
            if sec["start_beat"] - 1e-6 <= beat < sec["start_beat"] + sec["duration_beats"] - 1e-6:
                return sec["id"]
        return None


class TestComposeDefaults(MusicTestBase):
    def test_24_styles_default_clean(self):
        for sid in STYLE_ORDER:
            style = get_style(sid)
            exp = STYLE_EXPECT.get(sid) or {
                "bpm": style["default_bpm"], "meter": style["default_meter"],
                "key": style["default_key"], "lead": style["default_instruments"][0],
            }
            with self.subTest(style=sid):
                p = compose(sid, draft=False)
                self.check_invariants(p)
                self.assert_valid_clean(p)
                self.assert_lead_strong_beats_are_chord_tones(p)
                self.assertEqual(p["bpm"], exp["bpm"])
                self.assertEqual(p["meter"], exp["meter"])
                self.assertEqual(p["key"], exp["key"])
                self.assertEqual(self.lead(p)["instrument_id"], exp["lead"])
                self.assertEqual(p["tonic"], exp["key"].split()[0])
                self.assertEqual(p["mode"], exp["key"].split()[1])
                self.assertEqual(p["target_duration"], 60)
                self.assertEqual(p["complexity"], "standard")
                self.assertAlmostEqual(p["duration_seconds"], 60.0, delta=17.0)
                self.assertEqual(p["revision"]["count"], 0)
                self.assertEqual(p["emotion_arc"], {"id": "steady", "name": "平稳推进"})
                self.assertEqual(p["style"]["category"], style["category"])
                self.assertEqual(p["style"]["family"], style["family"])
                self.assertEqual(p["style"]["cover_theme"], style["cover_theme"])
                # 默认编制：轨道乐器集合 = 默认乐器（自和声可能追加同乐器轨）
                self.assertEqual([e["id"] for e in p["instruments"]], style["default_instruments"])

    def test_expected_forms_lock_examples(self):
        # Lead 指定的例子：celtic 60s@96/6/8 → 2+8+8+4+8+2=32 小节=60.0s；baroque 60s@100/4/4 → 2+4+4+8+4+2=24 小节=57.6s
        celtic = compose("celtic", draft=False)
        self.assertEqual([s["bars"] for s in celtic["form"]], [2, 8, 8, 4, 8, 2])
        self.assertEqual(celtic["total_beats"], 96.0)
        self.assertAlmostEqual(celtic["duration_seconds"], 60.0, places=2)
        baroque = compose("baroque", draft=False)
        self.assertEqual([s["bars"] for s in baroque["form"]], [2, 4, 4, 8, 4, 2])
        self.assertEqual(baroque["total_beats"], 96.0)
        self.assertAlmostEqual(baroque["duration_seconds"], 57.6, places=2)

    def test_six_eight_styles_are_lilting(self):
        for sid in ("celtic", "medieval"):
            p = compose(sid, draft=False)
            self.assertEqual(p["meter"], "6/8")
            self.assertEqual(p["total_beats"] % 3.0, 0.0)
            for t in p["tracks"]:
                for n in t["notes"]:
                    # 6/8 用八分音符（0.5 拍）网格；打击乐音符用固定短时值（0.25/0.5），只看起点
                    self.assertAlmostEqual((n["start"] * 2) % 1, 0.0, places=6, msg=f"{t['id']} 音符起点不在 0.5 拍网格")
                    if t["kind"] != "percussion":
                        self.assertAlmostEqual((n["dur"] * 2) % 1, 0.0, places=6, msg=f"{t['id']} 音符时值不在 0.5 拍网格")
            # 凯尔特的竖琴在 A 段用连续八分音符分解和弦（每小节 6 个音）
            harp = next(t for t in p["tracks"] if t["role"] == "harmony")
            a_sec = self.section(p, "A")
            per_bar = {}
            for n in harp["notes"]:
                if n["section"] == "A":
                    bar = int((n["start"] - a_sec["start_beat"]) // 3.0)
                    per_bar[bar] = per_bar.get(bar, 0) + 1
            self.assertEqual(len(per_bar), a_sec["bars"])
            self.assertTrue(all(c == 6 for c in per_bar.values()), f"{sid} 竖琴 A 段每小节应有 6 个八分音符：{per_bar}")

    def test_four_four_styles_are_square(self):
        for sid in STYLE_ORDER:
            if get_style(sid)["default_meter"] != "4/4":
                continue
            with self.subTest(style=sid):
                p = compose(sid, draft=False)
                self.assertEqual(p["meter"], "4/4")
                self.assertEqual(p["total_beats"] % 4.0, 0.0)
                for t in p["tracks"]:
                    for n in t["notes"]:
                        self.assertAlmostEqual((n["start"] * 2) % 1, 0.0, places=6,
                                               msg=f"{sid}/{t['id']} 音符起点不在 0.5 拍网格")


class TestDurationsAndForms(MusicTestBase):
    def test_30_45_60_90_all_styles(self):
        for sid in STYLE_ORDER:
            for duration in (30, 45, 60, 90):
                with self.subTest(style=sid, duration=duration):
                    p = compose(sid, draft=False, duration_seconds=duration)
                    self.assertEqual(p["target_duration"], duration)
                    self.check_invariants(p)
                    self.assert_valid_clean(p)
                    style = get_style(sid)
                    lo_bpm, hi_bpm = style["bpm_range"]
                    self.assertTrue(lo_bpm <= p["bpm"] <= hi_bpm,
                                    f"{sid} {duration}s 的 BPM {p['bpm']} 应在风格范围 {lo_bpm}–{hi_bpm} 内")
                    if duration == 60:
                        self.assertEqual(p["bpm"], style["default_bpm"], "60 秒应直接用默认 BPM")
                    else:
                        # 30/45/90 秒：允许在风格 bpm_range 内微调；60 秒保持默认
                        self.assertTrue(lo_bpm <= p["bpm"] <= hi_bpm,
                                        f"{sid} {duration}s 的 BPM {p['bpm']} 应落在风格范围 {lo_bpm}–{hi_bpm}")
                    self.assertLessEqual(abs(p["duration_seconds"] - duration) / duration, 0.28)
                    # 主段为 4 的倍数，短歌可用 2 小节；前奏/尾奏固定 2 小节
                    for sec in p["form"]:
                        if sec["id"] in MAIN_SECTIONS:
                            self.assertTrue(sec["bars"] % 4 == 0 or sec["bars"] == 2,
                                            f"{sid} {duration}s {sec['id']} bars={sec['bars']}")
                            self.assertIn(sec["bars"], MAIN_BAR_OPTIONS)
                        else:
                            self.assertEqual(sec["bars"], 2)

    def test_extreme_durations_15_and_180(self):
        for sid in STYLE_ORDER:
            for duration in (15, 180):
                with self.subTest(style=sid, duration=duration):
                    p = compose(sid, draft=False, duration_seconds=duration)
                    self.assertEqual(p["target_duration"], duration)
                    self.check_invariants(p)
                    self.assert_valid_clean(p)
                    self.assertLessEqual(abs(p["duration_seconds"] - duration) / duration, 0.28)
                    for sec in p["form"]:
                        self.assertEqual(sec["bars"] % 2, 0)
                    # 极短时长允许为了凑时长把 BPM 调出风格 bpm_range，但仍在 50–180 内
                    self.assertTrue(50 <= p["bpm"] <= 180)
                    if duration == 180:
                        lo_bpm, hi_bpm = get_style(sid)["bpm_range"]
                        self.assertTrue(lo_bpm <= p["bpm"] <= hi_bpm)

    def test_duration_is_clamped(self):
        p = compose("pop", draft=False, duration_seconds=5)
        self.assertEqual(p["target_duration"], 15)
        self.check_invariants(p)
        self.assert_valid_clean(p)
        p = compose("pop", draft=False, duration_seconds=500)
        self.assertEqual(p["target_duration"], 180)
        self.check_invariants(p)
        self.assert_valid_clean(p)

    def test_form_never_uses_odd_sections(self):
        for sid in STYLE_ORDER:
            for duration in (15, 30, 45, 60, 90, 180):
                p = compose(sid, draft=False, duration_seconds=duration)
                bars = [s["bars"] for s in p["form"]]
                with self.subTest(style=sid, duration=duration):
                    main_bars = bars[1:-1]
                    self.assertTrue(all(b % 2 == 0 for b in bars),
                                    f"{sid} {duration}s 出现奇数小节：{bars}")
                    self.assertEqual((bars[0], bars[-1]), (2, 2),
                                     f"{sid} {duration}s 前奏/尾奏应固定 2 小节：{bars}")
                    for b in main_bars:
                        self.assertTrue(b % 4 == 0 or b == 2, f"{sid} {duration}s 主段小节 {b} 应为 4 的倍数或 2")


class TestDraftMode(MusicTestBase):
    def test_draft_produces_fixable_warnings_and_fix_clears(self):
        from music_agent.music.engine import DRAFT_CHORD_PREFERENCE
        self.assertTrue(0.50 <= DRAFT_CHORD_PREFERENCE <= 0.65, "初稿强拍和弦音偏好应在 50–65%")
        for sid in STYLE_ORDER:
            with self.subTest(style=sid):
                p = compose(sid)  # draft 默认 True
                issues = validate(p)
                self.assertTrue(issues, "初稿应产生可被校验器发现的 warning")
                for issue in issues:
                    self.assertEqual(issue["severity"], "warning", "初稿不应出现 error")
                    self.assertEqual(issue["code"], "strong_beat_non_chord", "初稿只应留下强拍非和弦音这一类可修复 warning")
                    self.assertIsNotNone(issue["section"])
                    self.assertIsNotNone(issue["track"])
                warnings = len(issues)
                self.assertGreaterEqual(warnings, 2, "初稿应至少留下 2 条可修复 warning（_ensure_draft_warnings 兜底）")
                strong_total = len(self.strong_beat_notes(p))
                self.assertLessEqual(warnings, 0.6 * strong_total,
                                     "初稿 warning 不应过多（大部分强拍仍应为和弦音）")
                self.assertGreater(warnings, 0, )
                # 硬约束仍然成立
                self.check_invariants(p, draft_ok=True)
                # fix_issues：不计数、不写 history、只更新 updated_at
                snapshot = copy.deepcopy(p)
                fixed = apply_revision(p, [{"type": "fix_issues"}])
                self.assertIsNot(fixed, p)
                self.assertEqual(p, snapshot, "apply_revision 不应修改入参")
                self.assertEqual(validate(fixed), [])
                self.assertEqual(fixed["revision"]["count"], 0, "fix_issues 不增加 revision.count")
                self.assertEqual(fixed["revision"]["history"], [], "fix_issues 不写 history")
                self.assertGreaterEqual(fixed["updated_at"], p["updated_at"])
                # 修完：强拍 100% 和弦音、A/A3 开头仍等于动机、动机未被改动
                self.assert_lead_strong_beats_are_chord_tones(fixed)
                self.assertEqual(fixed["motif"], p["motif"], "fix_issues 不应改动机")
                self.assertEqual(self.head_pairs(fixed, "A"), self.motif_pairs(fixed), "修复后 A 段开头仍应等于动机")
                self.assertEqual(self.head_pairs(fixed, "A3"), self.motif_pairs(fixed))
                self.assertEqual([s["bars"] for s in fixed["form"]], [s["bars"] for s in p["form"]])
                self.assertEqual(fixed["duration_seconds"], p["duration_seconds"])
                # 再 fix 一次是安全 no-op
                again = apply_revision(fixed, [{"type": "fix_issues"}])
                self.assertEqual(validate(again), [])
                self.assertEqual(again["revision"]["count"], 0)
                self.assertEqual(again["tracks"], fixed["tracks"])

    def test_draft_false_is_already_clean(self):
        for sid in STYLE_ORDER:
            with self.subTest(style=sid):
                p = compose(sid, draft=False)
                self.assertEqual(validate(p), [])
                self.assert_lead_strong_beats_are_chord_tones(p)

    def test_draft_30s_still_has_warnings(self):
        for sid in STYLE_ORDER:
            with self.subTest(style=sid):
                p = compose(sid, duration_seconds=30)
                issues = validate(p)
                self.assertGreaterEqual(len(issues), 2, "30 秒短歌初稿也应有可发现的 warning")
                self.assertTrue(all(i["code"] == "strong_beat_non_chord" for i in issues))
                fixed = apply_revision(p, [{"type": "fix_issues"}])
                self.assertEqual(validate(fixed), [])
                self.assertEqual(fixed["revision"]["count"], 0)

    def test_draft_warnings_are_section_spread(self):
        p = compose("celtic")
        sections = {i["section"] for i in validate(p)}
        self.assertTrue(sections & {"A2", "B", "A3"}, "初稿 warning 应出现在 A′/B/A″ 等需要修正的段落")
        self.assertNotIn("intro", sections, "前奏/动机/句尾应保持干净")


class TestDeterminism(MusicTestBase):
    def test_same_seed_same_song(self):
        for sid in STYLE_ORDER:
            with self.subTest(style=sid):
                a = compose(sid, seed=123456, draft=False)
                b = compose(sid, seed=123456, draft=False)
                self.assertNotEqual(a["id"], b["id"], "每次生成应有独立 id")
                self.assertEqual(json.dumps(minus_meta(a), sort_keys=True, ensure_ascii=False),
                                 json.dumps(minus_meta(b), sort_keys=True, ensure_ascii=False),
                                 "同 seed 同请求应可完全复现（除 id/时间戳）")
        da = compose("pop", seed=42)
        db = compose("pop", seed=42)
        self.assertEqual(minus_meta(da), minus_meta(db))
        self.assertEqual([i["message"] for i in validate(da)], [i["message"] for i in validate(db)])

    def test_different_seed_changes_music(self):
        for sid in STYLE_ORDER:
            with self.subTest(style=sid):
                a = compose(sid, seed=1, draft=False)
                b = compose(sid, seed=2, draft=False)
                self.assertNotEqual(json.dumps(minus_meta(a), sort_keys=True), json.dumps(minus_meta(b), sort_keys=True))
                lead_a = [(n["start"], n["pitch"]) for n in self.lead(a)["notes"] if n["section"] == "A"]
                lead_b = [(n["start"], n["pitch"]) for n in self.lead(b)["notes"] if n["section"] == "A"]
                self.assertNotEqual(lead_a, lead_b, "不同 seed 的 A 段旋律应有变化")
                self.assertNotEqual([n["pitch"] for n in a["motif"]["notes"]], [n["pitch"] for n in b["motif"]["notes"]],
                                    "不同 seed 的动机应有变化（不是只有两种动机）")

    def test_draft_flag_changes_cleanliness(self):
        d = compose("rock", seed=5)
        c = compose("rock", seed=5, draft=False)
        self.assertTrue(validate(d))
        self.assertEqual(validate(c), [])
        # 动机/旋律骨架随 draft 共享 seed 但强拍不同；至少 draft 会多出 warning
        self.assertEqual(len(validate(d)), len([i for i in validate(d) if i["code"] == "strong_beat_non_chord"]))


class TestRequestValidation(MusicTestBase):
    def test_missing_unknown_style(self):
        with self.assertRaises(ValueError) as ctx:
            compose_song({"seed": 1})
        self.assertIn("style_id", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            compose_song({"style_id": "bossa_nova", "seed": 1})
        self.assertIn("曲风", str(ctx.exception))
        self.assertIn("celtic", str(ctx.exception))
        with self.assertRaises(ValueError):
            compose_song({"style_id": 123})
        with self.assertRaises(ValueError):
            compose_song("celtic")  # type: ignore[arg-type]

    def test_instrument_errors(self):
        with self.assertRaises(ValueError) as ctx:
            compose("celtic", instruments=["kazoo"])
        self.assertIn("未知乐器", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            compose("celtic", instruments=["tin_whistle", "guzheng"])
        self.assertIn("不能用于", str(ctx.exception))
        self.assertIn("凯尔特", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            compose("celtic", instruments=["bodhran", "cello"])
        self.assertIn("旋律乐器", str(ctx.exception))
        self.assertIn("请选择", str(ctx.exception))
        with self.assertRaises(ValueError):
            compose("pop", instruments=[123])
        with self.assertRaises(ValueError):
            compose("pop", instruments="piano") if False else compose("pop", instruments=123)

    def test_empty_instruments_uses_defaults(self):
        p = compose("celtic", instruments=[], draft=False)
        self.assertEqual(p["instruments"][0]["id"], "tin_whistle")
        self.assertEqual([t["instrument_id"] for t in p["tracks"]][0], "tin_whistle")
        self.assert_valid_clean(p)

    def test_invalid_options(self):
        with self.assertRaises(ValueError):
            compose("pop", duration_seconds="六十秒")
        with self.assertRaises(ValueError):
            compose("pop", duration_seconds=True)
        with self.assertRaises(ValueError):
            compose("pop", complexity="expert")
        with self.assertRaises(ValueError):
            compose("pop", bpm="很快")
        with self.assertRaises(ValueError):
            compose("pop", seed="abc")
        with self.assertRaises(ValueError):
            compose("pop", bpm=120.5)
        with self.assertRaises(ValueError):
            compose("pop", instruments=["piano", "kazoo"])

    def test_impossible_explicit_bpm_raises_chinese(self):
        with self.assertRaises(ValueError) as ctx:
            compose("pop", bpm=50, duration_seconds=15, draft=False)
        msg = str(ctx.exception)
        self.assertIn("BPM", msg)
        self.assertIn("时长", msg)

    def test_bpm_clamped_and_explicit_bpm_works(self):
        p = compose("pop", draft=False, bpm=300, duration_seconds=45)
        self.assertEqual(p["bpm"], 180)
        self.assertEqual(p["duration_seconds"], round(p["total_beats"] * 60 / 180, 2))
        self.check_invariants(p)
        self.assert_valid_clean(p)
        p = compose("pop", draft=False, bpm=20, duration_seconds=60)
        self.assertEqual(p["bpm"], 50)
        self.check_invariants(p)
        self.assert_valid_clean(p)
        p = compose("rock", draft=False, bpm=120, duration_seconds=60)
        self.assertEqual(p["bpm"], 120)
        self.check_invariants(p)
        self.assert_valid_clean(p)
        p = compose("jazz" if False else "fusion", draft=False, bpm=90, duration_seconds=30)
        self.assertEqual(p["bpm"], 90)
        self.assert_valid_clean(p)

    def test_draft_flag_parsing(self):
        self.assertFalse(validate(compose("pop", draft="false")) or False)
        self.assertEqual(validate(compose("pop", draft="false")), [])
        self.assertTrue(validate(compose("pop", draft="true")))
        self.assertEqual(validate(compose("pop", draft=False)), [])


class TestInstrumentsCombos(MusicTestBase):
    def test_all_style_instruments_can_play_together(self):
        for style in get_styles():
            sid = style["id"]
            with self.subTest(style=sid):
                p = compose(sid, instruments=style["instruments"], seed=11, duration_seconds=45, draft=False)
                self.check_invariants(p)
                self.assert_valid_clean(p)
                selected = style["instruments"]
                self.assertEqual([e["id"] for e in p["instruments"]], selected)
                for iid in selected:
                    self.assertTrue(any(t["instrument_id"] == iid for t in p["tracks"]),
                                    f"{sid} 全选编制时 {iid} 应有轨道")
                melodic = [t for t in p["tracks"] if t["kind"] != "percussion"]
                self.assertLessEqual(len(melodic), 9)
                self.assertEqual(len(p["tracks"]), len({t["id"] for t in p["tracks"]}))
                # 每件被选乐器都在编制卡里
                self.assertEqual({e["id"] for e in p["instruments"]}, set(selected))
                # 所有和声/对位/低音/节奏轨都有音符
                for t in p["tracks"]:
                    self.assertTrue(t["notes"], f"{sid} 的轨道 {t['id']} 没有音符")

    def test_every_lead_capable_instrument_can_solo(self):
        for style in get_styles():
            sid = style["id"]
            lead_capable = [i for i in style["instruments"] if "lead" in self.instruments[i]["roles"]]
            for iid in lead_capable:
                with self.subTest(style=sid, instrument=iid):
                    p = compose(sid, instruments=[iid], seed=7, duration_seconds=30, draft=False)
                    self.check_invariants(p)
                    self.assert_valid_clean(p)
                    self.assertEqual(self.lead(p)["instrument_id"], iid)
                    # 主旋律乐器能弹和声 → 独奏时自伴奏（2 轨）；否则只有 1 条主旋律轨
                    if "harmony" in self.instruments[iid]["roles"]:
                        roles = [t["role"] for t in p["tracks"]]
                        self.assertEqual(roles, ["lead", "harmony"], "独奏且能自伴奏时应为 lead + harmony")
                        self.assertTrue(all(t["instrument_id"] == iid for t in p["tracks"]))
                    else:
                        self.assertEqual(len(p["tracks"]), 1, "只会主旋律的乐器独奏时只有 lead 轨")
                    # 无论有没有和声，每段都要有音符
                    for sec in p["form"]:
                        self.assertTrue(self.section_notes(p, sec["id"]), f"{sid}/{iid} 的 {sec['id']} 段为空")

    def test_self_accompaniment_examples(self):
        cases = [("celtic", "harp"), ("pop", "piano"), ("rock", "electric_guitar"),
                 ("baroque", "strings"), ("fusion", "synth_lead"), ("celtic", "fiddle")]
        for sid, iid in cases:
            with self.subTest(style=sid, instrument=iid):
                p = compose(sid, instruments=[iid], seed=3, duration_seconds=30, draft=False)
                self.assertEqual([(t["role"], t["instrument_id"]) for t in p["tracks"]],
                                 [("lead", iid), ("harmony", iid)])
                self.assertEqual([e["role"] for e in p["instruments"]], ["lead"])
                self.assert_valid_clean(p)

    def test_lead_only_doubling_duet(self):
        # 同时选锡笛 + 长笛：锡笛主旋律，长笛作为对位（harmony）轨
        p = compose("celtic", instruments=["tin_whistle", "flute"], seed=4, duration_seconds=30, draft=False)
        self.assertEqual([(t["role"], t["instrument_id"]) for t in p["tracks"]],
                         [("lead", "tin_whistle"), ("harmony", "flute")])
        self.assertEqual([e["role"] for e in p["instruments"]], ["lead", "harmony"])
        notes = next(t for t in p["tracks"] if t["role"] == "harmony")["notes"]
        self.assertTrue(notes)
        self.assertTrue(all(n["section"] for n in notes))
        self.assert_valid_clean(p)

    def test_timpani_only_in_high_energy_sections(self):
        p = compose("opera", seed=6, draft=False)  # 歌剧默认含定音鼓
        timp = next(t for t in p["tracks"] if t["instrument_id"] == "timpani")
        self.assertNotEqual(timp["kind"], "percussion")
        self.assertNotEqual(timp["channel"], 9)
        secs = {n["section"] for n in timp["notes"]}
        self.assertIn("B", secs)
        self.assertIn("A3", secs)
        self.assertNotIn("A", secs, "定音鼓不应在 A 段（休整，把力气留到 B/A″）")
        self.assertNotIn("A2", secs)
        self.assertEqual({n["name"] for n in timp["notes"]} - {midi_to_name(n["pitch"]) for n in timp["notes"]}, set())
        self.assert_valid_clean(p)

    def test_no_lead_capable_instruments_raises(self):
        for sid, instruments in (("celtic", ["bodhran"]), ("baroque", ["timpani", "cello"]),
                                 ("pop", ["bass", "drum_kit"]), ("rock", ["bass"])):
            with self.subTest(style=sid):
                with self.assertRaises(ValueError) as ctx:
                    compose(sid, instruments=instruments)
                self.assertIn("旋律", str(ctx.exception))

    def test_duplicate_instruments_are_deduped(self):
        p = compose("celtic", instruments=["tin_whistle", "harp", "harp", "bodhran"], draft=False)
        self.assertEqual(len(p["instruments"]), 3)
        self.assertEqual(len(p["tracks"]), 3)
        self.assert_valid_clean(p)

    def test_arrangement_activity(self):
        # 凯尔特默认：主旋律不进前奏，尾奏由主旋律与和声收束；鼓只在前奏之外
        p = compose("celtic", draft=False)
        lead = self.lead(p)
        self.assertFalse(self.lead_notes(p, "intro"), "凯尔特前奏应由竖琴铺底，主旋律不进入")
        self.assertTrue(self.lead_notes(p, "outro"))
        harp = next(t for t in p["tracks"] if t["role"] == "harmony")
        self.assertEqual({n["section"] for n in harp["notes"]}, set(SECTION_ORDER), "竖琴应贯穿全曲")
        # 巴洛克：定音鼓不是默认乐器 → 默认编制没有打击乐轨
        b = compose("baroque", draft=False)
        self.assertFalse(any(t["kind"] == "percussion" for t in b["tracks"]))
        # 歌剧：前奏没有主旋律，B/A3 定音鼓进入
        o = compose("opera", draft=False)
        self.assertFalse(self.lead_notes(o, "intro"))
        # 摇滚/融合：主旋律从 intro 就开始（动机开场）
        for sid in ("rock", "fusion", "medieval", "egyptian"):
            r = compose(sid, draft=False)
            self.assertTrue(self.lead_notes(r, "intro"), f"{sid} 前奏应由主旋律开场")


class TestMusicalQuality(MusicTestBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.songs = {sid: compose(sid, seed=20261218, draft=False) for sid in STYLE_ORDER}

    def _rel_pairs(self, p, sid):
        sec = self.section(p, sid)
        return {
            (round(n["start"] - sec["start_beat"], 3), n["pitch"])
            for n in self.lead(p)["notes"]
            if sec["start_beat"] - 1e-6 <= n["start"] < sec["start_beat"] + sec["duration_beats"] - 1e-6
        }

    def test_a_and_a3_are_more_alike_than_a_and_b(self):
        for sid in STYLE_ORDER:
            p = self.songs[sid]
            a, a3, b = self._rel_pairs(p, "A"), self._rel_pairs(p, "A3"), self._rel_pairs(p, "B")
            sim_a3 = len(a & a3) / max(1, min(len(a), len(a3)))
            sim_b = len(a & b) / max(1, min(len(a), len(b)))
            with self.subTest(style=sid, sim_a3=round(sim_a3, 3), sim_b=round(sim_b, 3)):
                self.assertGreater(sim_a3, sim_b,
                                   f"{sid}: A↔A″ 相似度 {sim_a3:.2f} 应明显高于 A↔B {sim_b:.2f}")
                self.assertGreaterEqual(sim_a3, 0.3)
                # A/A3 的前两小节完全等于动机；B 的前两小节不是动机
                self.assertEqual(self.head_pairs(p, "A"), self.motif_pairs(p))
                self.assertEqual(self.head_pairs(p, "A3"), self.motif_pairs(p))
                self.assertNotEqual(self.head_pairs(p, "B"), self.motif_pairs(p))

    def test_lead_contour_is_singable(self):
        for sid in STYLE_ORDER:
            p = self.songs[sid]
            notes = sorted(self.lead(p)["notes"], key=lambda n: n["start"])
            leaps = [abs(b["pitch"] - a["pitch"]) for a, b in zip(notes, notes[1:]) if a["section"] == b["section"]]
            with self.subTest(style=sid):
                self.assertLessEqual(max(leaps), 12, "主旋律不应出现超过八度的大跳")
                # 以级进/三度为主：大部分相邻音距离 ≤ 4 个半音
                small = sum(1 for x in leaps if x <= 4)
                self.assertGreaterEqual(small / len(leaps), 0.5, "旋律应以小步移动为主")
                # 音域不要太夸张：lead 音高落在乐器可听的中高音区（不刺耳）
                lo, hi = self.instruments[self.lead(p)["instrument_id"]]["range"]
                pitches = [n["pitch"] for n in notes]
                self.assertTrue(min(pitches) >= lo and max(pitches) <= hi)
                self.assertLessEqual(max(pitches) - min(pitches), 24, "主旋律音域应控制在两个八度内")

    def test_lead_strong_beats_land_on_chord_tones(self):
        for sid in STYLE_ORDER:
            with self.subTest(style=sid):
                self.assert_lead_strong_beats_are_chord_tones(self.songs[sid])

    def test_phrases_end_on_stable_tones(self):
        # 每个乐句（2 小节）的最后一个音应是和弦音
        for sid in STYLE_ORDER:
            p = self.songs[sid]
            sec = self.section(p, "B")
            notes = self.lead_notes(p, "B")
            bpb = meter_beats_per_bar(p["meter"])
            last_per_bar = {}
            for n in notes:
                bar = int((n["start"] - sec["start_beat"]) // bpb)
                if bar not in last_per_bar or n["start"] > last_per_bar[bar]["start"]:
                    last_per_bar[bar] = n
            # 每两小节的最后一个音（奇数小节）——取每段收束音检查
            for sid2 in MAIN_SECTIONS:
                sec2 = self.section(p, sid2)
                lns = self.lead_notes(p, sid2)
                last = max(lns, key=lambda n: n["start"])
                chord = self.chord_at(p, last["start"])
                with self.subTest(style=sid, section=sid2):
                    self.assertIn(last["pitch"] % 12, {x % 12 for x in chord["notes"]},
                                  "段尾音应落在当前和弦的稳定音上")
                    self.assertAlmostEqual(last["start"] + last["dur"], sec2["start_beat"] + sec2["duration_beats"], places=4,
                                           msg="主旋律应持续到段尾")

    def test_energy_curve_is_reflected_in_velocity(self):
        for sid in STYLE_ORDER:
            p = self.songs[sid]
            lead = self.lead(p)
            mean_by_sec = {}
            for sec in p["form"]:
                vs = [n["vel"] for n in lead["notes"] if n["section"] == sec["id"]]
                if vs:
                    mean_by_sec[sec["id"]] = sum(vs) / len(vs)
            with self.subTest(style=sid):
                self.assertLess(mean_by_sec["A"], mean_by_sec["A3"], "A″ 的力度应高于 A")
                if "B" in mean_by_sec and "A2" in mean_by_sec:
                    self.assertGreaterEqual(mean_by_sec["B"], mean_by_sec["A2"] - 1)
                self.assertEqual(max(mean_by_sec, key=mean_by_sec.get) if "A3" in mean_by_sec else "A3", "A3")

    def test_accompaniment_stays_below_lead(self):
        for sid in STYLE_ORDER:
            p = self.songs[sid]
            lead = self.lead(p)
            lead_vel = sum(n["vel"] for n in lead["notes"]) / len(lead["notes"])
            for t in p["tracks"]:
                if t is lead:
                    continue
                mean_vel = sum(n["vel"] for n in t["notes"]) / len(t["notes"])
                with self.subTest(style=sid, track=t["id"]):
                    self.assertLess(mean_vel, lead_vel, f"{t['id']} 的平均力度不应盖过主旋律")
                    self.assertLess(t["gain"], lead["gain"], f"{t['id']} 的轨道增益不应盖过主旋律")

    def test_style_signatures_in_the_notes(self):
        # 每个风格在「实际音符」层面有可验证的签名（不是只换音色）
        celtic = self.songs["celtic"]
        self.assertTrue(any(t["instrument_id"] == "bodhran" and t["kind"] == "percussion" for t in celtic["tracks"]))
        bodhran = next(t for t in celtic["tracks"] if t["instrument_id"] == "bodhran")
        self.assertTrue({"dum", "tek"} <= {n["name"] for n in bodhran["notes"]})
        # 凯尔特 A 段竖琴 6 个八分音符/小节；中世纪同样 6/8 但里拉音型不同
        medieval = self.songs["medieval"]
        self.assertTrue(any(t["instrument_id"] == "recorder" for t in medieval["tracks"]))
        self.assertEqual(medieval["meter"], "6/8")
        self.assertNotEqual([n["pitch"] for n in self.lead(celtic)["notes"][:8]],
                            [n["pitch"] for n in self.lead(medieval)["notes"][:8]])
        # 巴洛克：羽管键琴做和声，大提琴做低音（低音轨走根音/五音）
        baroque = self.songs["baroque"]
        roles = {t["instrument_id"]: t["role"] for t in baroque["tracks"]}
        self.assertEqual(roles.get("harpsichord"), "harmony")
        self.assertEqual(roles.get("cello"), "bass")
        harpsichord = next(t for t in baroque["tracks"] if t["instrument_id"] == "harpsichord")
        a_sec = self.section(baroque, "A")
        per_bar = {}
        for n in harpsichord["notes"]:
            if n["section"] == "A":
                bar = int((n["start"] - a_sec["start_beat"]) // 4)
                per_bar[bar] = per_bar.get(bar, 0) + 1
        self.assertTrue(all(c == 8 for c in per_bar.values()), "羽管键琴 A 段应做连续八分音符的阿尔贝蒂低音")
        cello = next(t for t in baroque["tracks"] if t["instrument_id"] == "cello")
        self.assertTrue(cello["notes"])
        self.assertTrue(all(self.instruments["cello"]["range"][0] <= n["pitch"] <= self.instruments["cello"]["range"][1] for n in cello["notes"]))
        # 古埃及：奈伊笛 + 里拉琴 + 框鼓，持续低音/循环音型
        egyptian = self.songs["egyptian"]
        self.assertEqual({t["instrument_id"] for t in egyptian["tracks"]}, {"ney", "lyre", "frame_drum"})
        # 歌剧：人声主旋律、弦乐铺底、大提琴低音；定音鼓只在 B/A3/outro
        opera = self.songs["opera"]
        self.assertEqual({t["instrument_id"] for t in opera["tracks"]}, {"voice", "strings", "cello", "timpani"})
        # 摇滚：电吉他主音 + 强力和弦和声（去掉三音：音级只有根音/五音）
        rock = self.songs["rock"]
        lead_iids = [t["instrument_id"] for t in rock["tracks"] if t["role"] == "lead"]
        self.assertEqual(lead_iids, ["electric_guitar"])
        power = next(t for t in rock["tracks"] if t["role"] == "harmony")
        self.assertEqual(power["instrument_id"], "electric_guitar")
        bpb = 4.0
        for n in power["notes"]:
            chord = self.chord_at(rock, n["start"])
            root_pc, fifth_pc = chord["notes"][0] % 12, chord["notes"][2] % 12
            self.assertIn(n["pitch"] % 12, {root_pc, fifth_pc},
                          "摇滚强力和弦应只含根音/五音（不含三音）")
        # 摇滚 A 段鼓组：底鼓/军鼓/踩镲
        drum = next(t for t in rock["tracks"] if t["instrument_id"] == "drum_kit")
        drum_names = {n["name"] for n in drum["notes"]}
        self.assertTrue({"kick", "snare", "closed_hat"} <= drum_names, f"摇滚鼓组缺少基本件：{drum_names}")
        # 流行：钢琴柱式和弦伴奏 + 拍手（高能量段）
        pop = self.songs["pop"]
        piano = next(t for t in pop["tracks"] if t["instrument_id"] == "piano")
        self.assertEqual(piano["role"], "harmony")
        chords_at_onset = {}
        for n in piano["notes"]:
            chords_at_onset.setdefault(round(n["start"], 3), []).append(n)
        self.assertTrue(any(len(v) >= 3 for v in chords_at_onset.values()), "钢琴伴奏应出现同时发声的柱式和弦")
        pop_drum = next(t for t in pop["tracks"] if t["instrument_id"] == "drum_kit")
        self.assertIn("clap", {n["name"] for n in pop_drum["notes"]}, "流行鼓组应在高能量段加入拍手")
        # 融合：笛子主奏 + 合成器 pad + 贝斯 + 鼓组；鼓组含开镲
        fusion = self.songs["fusion"]
        self.assertEqual({t["instrument_id"] for t in fusion["tracks"]}, {"dizi", "synth_pad", "bass", "drum_kit"})
        fusion_drum = next(t for t in fusion["tracks"] if t["instrument_id"] == "drum_kit")
        self.assertIn("open_hat", {n["name"] for n in fusion_drum["notes"]})
        self.assertEqual(self.lead(fusion)["instrument_id"], "dizi")

    def test_lead_melodies_differ_across_styles(self):
        signatures = {}
        for sid in STYLE_ORDER:
            p = self.songs[sid]
            sig = tuple((n["start"], n["pitch"]) for n in self.lead(p)["notes"] if n["section"] == "A")
            signatures[sid] = sig
        self.assertEqual(len(set(signatures.values())), 24, "24 个风格的 A 段主旋律应两两不同")
        # 速度、调性、拍号、和声、节奏型也都要有足够区别（数据层已测；这里抽查产出）
        self.assertGreaterEqual(len({self.songs[s]["bpm"] for s in STYLE_ORDER}), 10)
        self.assertEqual({self.songs[s]["meter"] for s in STYLE_ORDER}, {"6/8", "4/4"})
        keys = {(self.songs[s]["tonic"], self.songs[s]["mode"]) for s in STYLE_ORDER}
        self.assertGreaterEqual(len(keys), 11, "产出的调性/调式应有足够区分度")
        self.assertGreaterEqual(len({tuple(c["symbol"] for c in self.songs[s]["chords"][:8]) for s in STYLE_ORDER}), 18,
                                "24 个风格的前 8 小节和声应有足够区分度")
        # 非大小调调式的产出：lofi 的 D 多利亚、ambient_electronic 的 C 利底亚、arabic 的 D 弗里吉亚属
        self.assertEqual(self.songs["lofi"]["key_display"], "D 多利亚调式")
        self.assertEqual(self.songs["ambient_electronic"]["key_display"], "C 利底亚调式")
        self.assertEqual(self.songs["arabic"]["key_display"], "D 弗里吉亚属")
        self.assertEqual(self.songs["arabic"]["mode"], "phrygian_dominant")
        # 新风格的主奏乐器正确（落在数据里的第一个默认乐器 = 主旋律）
        for sid, lead_iid in (("lofi", "piano"), ("guofeng", "dizi"), ("japanese", "flute"),
                              ("synthwave", "synth_lead"), ("britpop", "electric_guitar"),
                              ("rnb", "voice"), ("healing_piano", "piano"), ("epic", "fiddle")):
            with self.subTest(style=sid):
                self.assertEqual(self.lead(self.songs[sid])["instrument_id"], lead_iid)


class TestTitlesMoodCover(MusicTestBase):
    def test_default_mood_and_title(self):
        for sid in STYLE_ORDER:
            style = get_style(sid)
            p = compose(sid, draft=False)
            with self.subTest(style=sid):
                self.assertEqual(p["mood"], "、".join(style["mood_words"][:3]))
                self.assertEqual(p["title"], p["title_options"][0])
                self.assertGreaterEqual(len(p["title_options"]), 3)
                self.assertEqual(len(p["title_options"]), len(set(p["title_options"])))
                self.assertTrue(p["title"].startswith(style["mood_words"][0] + "·"))
                self.assertEqual(p["cover"]["tagline"], style["tagline"], "默认情绪下封面金句用曲风原句")
                # 默认情绪的英文词（由 mood_words 前三个翻译而来）必须进入 keywords / Suno 提示词
                for k in engine.mood_keywords(p["mood"]):
                    self.assertIn(k, p["keywords"], f"{sid} 的默认情绪词 {k} 应写进 keywords")
                    self.assertIn(k, p["suno"]["style_prompt"])
                self.assertIn(style["mood_words"][0], p["title"])

    def test_custom_title_and_mood(self):
        p = compose("celtic", draft=False, title="我的凯尔特", mood="雨夜、温暖、怀旧")
        self.assertEqual(p["title"], "我的凯尔特")
        self.assertEqual(p["title_options"][0], "我的凯尔特")
        self.assertEqual(len(p["title_options"]), len(set(p["title_options"])))
        self.assertGreaterEqual(len(p["title_options"]), 3)
        self.assertIn("我的凯尔特", p["cover"]["prompt"])
        self.assertEqual(p["mood"], "雨夜、温暖、怀旧")
        for k in ("rainy night", "warm", "nostalgic"):
            self.assertIn(k, p["keywords"])
        self.assertTrue(p["cover"]["tagline"].startswith("雨夜、温暖、怀旧。"))
        self.assertIn("rainy night", p["cover"]["prompt"])
        self.assertIn("rainy night", p["suno"]["style_prompt"])
        self.assertIn("我的凯尔特", p["cover"]["prompt"])
        self.check_invariants(p)
        self.assert_valid_clean(p)
        # 自动标题（未传 title）应与用户自定义标题不同，且同样有 ≥3 个不重复选项
        auto = compose("celtic", seed=1, draft=False)
        self.assertNotEqual(auto["title"], "我的凯尔特")
        self.assertGreaterEqual(len(auto["title_options"]), 3)
        self.assertEqual(len(auto["title_options"]), len(set(auto["title_options"])))

    def test_custom_mood_title_and_keywords(self):
        p = compose("rock", draft=False, mood="神秘、梦幻")
        self.assertEqual(p["mood"], "神秘、梦幻")
        for k in ("mysterious", "dreamy"):
            self.assertIn(k, p["keywords"])
        self.assertNotIn("warm", p["keywords"])
        self.assertTrue(p["cover"]["tagline"].startswith("神秘、梦幻。"))
        self.assertIn("mysterious", p["cover"]["prompt"])
        self.assertIn("mysterious", p["suno"]["style_prompt"])
        self.assertTrue(p["title"].startswith("神秘·"))
        self.assert_valid_clean(p)

    def test_long_custom_mood_and_title_are_trimmed(self):
        p = compose("pop", draft=False, mood="超级无敌非常特别极其温柔安静的一个漫长夜晚", title="一二三四五六七八九十一二三四五六七八九十一二三四五六七八九十一二三四五六七八九十")
        self.assertLessEqual(len(p["title"]), 40)
        self.assertLessEqual(len(p["mood"]), 60)
        self.assert_valid_clean(p)

    def test_fix_issues_keeps_title_and_motif(self):
        p = compose("pop")  # draft
        before = copy.deepcopy(p)
        fixed = apply_revision(p, [{"type": "fix_issues"}])
        for key in ("title", "title_options", "mood", "keywords", "cover", "suno", "motif", "chords", "form", "instruments"):
            self.assertEqual(fixed[key], before[key], f"fix_issues 不应改动 {key}")


class TestV12Params(MusicTestBase):
    """v1.2 新参数：key / mode / meter(3/4) / emotion_arc / 换调重映射。"""

    def test_three_four_styles_all_durations(self):
        # 合同要求支持 3/4 的三个风格：30/45/60/90 秒都必须可用且干净
        for sid in ("pop_ballad", "healing_piano", "baroque"):
            style = get_style(sid)
            self.assertIn("3/4", style["meters"])
            for duration in (30, 45, 60, 90):
                with self.subTest(style=sid, duration=duration):
                    p = compose(sid, draft=False, duration_seconds=duration, meter="3/4")
                    self.assertEqual(p["meter"], "3/4")
                    self.check_invariants(p, expect_meter="3/4")
                    self.assert_valid_clean(p)
                    self.assert_lead_strong_beats_are_chord_tones(p)
                    bpb = 3.0
                    self.assertAlmostEqual(p["total_beats"], sum(s["bars"] for s in p["form"]) * bpb, places=6)
                    for sec in p["form"]:
                        self.assertEqual(sec["bars"] % 2, 0, f"{sid} 3/4 {duration}s 出现奇数小节")
                        self.assertAlmostEqual(sec["duration_beats"], sec["bars"] * bpb, places=6)
                    self.assertEqual(p["form"][0]["bars"], 2)
                    self.assertEqual(p["form"][-1]["bars"], 2)
                    self.assertLessEqual(abs(p["duration_seconds"] - duration) / duration, 0.28)
                    lo, hi = style["bpm_range"]
                    self.assertTrue(50 <= p["bpm"] <= 180)
                    if duration == 60:
                        self.assertEqual(p["bpm"], style["default_bpm"])
                    # 3/4 下所有音符起点都落在 0.5 拍网格；旋律音符时值也在 0.5 拍网格
                    for t in p["tracks"]:
                        for n in t["notes"]:
                            self.assertAlmostEqual((n["start"] * 2) % 1, 0.0, places=6,
                                                   msg=f"{sid}/{t['id']} 起点 {n['start']} 不在 0.5 拍网格")
                            if t["kind"] != "percussion":
                                self.assertAlmostEqual((n["dur"] * 2) % 1, 0.0, places=6,
                                                       msg=f"{sid}/{t['id']} 时值 {n['dur']} 不在 0.5 拍网格")
                    self.assertAlmostEqual(sum(float(x) for x in p["rhythm_pattern"]["pattern"]), 2 * bpb, places=6)
                    self.assertEqual(self.head_pairs(p, "A"), self.motif_pairs(p))
                    self.assertEqual(self.head_pairs(p, "A3"), self.motif_pairs(p))
                    # 3/4 强拍（第 1、3 拍）对齐和弦音（针对 4/4 默认风格，验证真的按 3/4 定义强拍）
                    bpb3 = 3.0
                    for n in self.lead(p)["notes"]:
                        off = n["start"] % bpb3
                        if abs(off) < 1e-6 or abs(off - 2.0) < 1e-6:
                            chord = self.chord_at(p, n["start"])
                            self.assertIn(n["pitch"] % 12, {x % 12 for x in chord["notes"]},
                                          f"{sid} 3/4 强拍音 {n['name']} 不是 {chord['symbol']} 和弦音")
                    # 确定性
                    q = compose(sid, draft=False, duration_seconds=duration, meter="3/4")
                    self.assertEqual(minus_meta(p), minus_meta(q))

    def test_three_four_draft_fix_loop(self):
        # 3/4 下 draft=True → validate 有可修复 warning → fix_issues → validate=[]（合同 §3.3）
        for sid in ("pop_ballad", "healing_piano", "baroque"):
            for duration in (30, 60):
                with self.subTest(style=sid, duration=duration):
                    draft = compose(sid, seed=42, duration_seconds=duration, meter="3/4")
                    issues = validate(draft)
                    self.assertTrue(issues, "3/4 初稿应产生可修复 warning")
                    self.assertTrue(all(i["severity"] == "warning" for i in issues))
                    self.assertTrue(all(i["code"] == "strong_beat_non_chord" for i in issues))
                    self.assertGreaterEqual(len(issues), 2, "初稿至少 2 条 warning（_ensure_draft_warnings 兜底）")
                    before = copy.deepcopy(draft)
                    fixed = apply_revision(draft, [{"type": "fix_issues"}])
                    self.assertEqual(draft, before, "fix_issues 不应修改入参")
                    self.assert_valid_clean(fixed)
                    self.assertEqual(fixed["meter"], "3/4")
                    self.assertEqual(fixed["revision"], {"count": 0, "history": []})
                    self.assertEqual(self.head_pairs(fixed, "A"), self.motif_pairs(fixed))
                    self.assertEqual(self.head_pairs(fixed, "A3"), self.motif_pairs(fixed))
                    self.assert_lead_strong_beats_are_chord_tones(fixed)
                    self.assertEqual([s["bars"] for s in fixed["form"]], [s["bars"] for s in draft["form"]])

    def test_three_four_with_modal_edits(self):
        # 3/4 + 多利亚 + 换调 → 修订动作后仍保持 3/4 / 多利亚 / A 开头==动机
        p = compose("baroque", draft=False, meter="3/4", mode="dorian", key="D")
        self.assertEqual(p["meter"], "3/4")
        self.assertEqual(p["key"], "D dorian")
        self.assert_valid_clean(p)
        head_before = self.head_pairs(p, "A")
        q = apply_revision(p, [
            {"type": "set_energy", "section": "B", "delta": 0.1},
            {"type": "regenerate_section", "section": "A", "seed": 2},
            {"type": "regenerate_all", "seed": 3},
            {"type": "set_complexity", "value": "simple"},
            {"type": "set_complexity", "value": "standard"},
            {"type": "replace_lead", "instrument_id": "recorder"},
            {"type": "fix_issues"},
        ])
        self.assert_valid_clean(q)
        self.assertEqual(q["meter"], "3/4")
        self.assertEqual(q["key"], "D dorian")
        self.assertEqual(q["mode"], "dorian")
        self.assertEqual(q["revision"]["count"], 1)
        self.assertEqual(len(q["revision"]["history"]), 1)
        bpb = 3.0
        sec_a = self.section(q, "A")
        self.assertEqual(bpb, meter_beats_per_bar(q["meter"]))
        self.assertEqual(self.head_pairs(q, "A"), self.motif_pairs(q))
        self.assertEqual(self.head_pairs(q, "A3"), self.motif_pairs(q))
        self.assertEqual(q["form"][0]["bars"], 2)
        # 修订后所有音符仍在 3/4 的 0.5 拍网格上、且都在当前音阶内
        scale = {NOTE_TO_PC[x] for x in q["scale_notes"]}
        for t in q["tracks"]:
            for n in t["notes"]:
                self.assertAlmostEqual((n["start"] * 2) % 1, 0.0, places=6, msg=f"{t['id']} 起点不在 0.5 拍网格")
                if t["kind"] != "percussion":
                    self.assertIn(n["pitch"] % 12, scale, f"{t['id']} 的音符不在 D dorian 音阶内")
                    self.assertAlmostEqual((n["dur"] * 2) % 1, 0.0, places=6, msg=f"{t['id']} 时值不在 0.5 拍网格")

    def test_nine_modes(self):
        # 9 种调式各配一个风格生成：key 正确、和弦全调内、强拍/动机/校验都成立
        targets = [
            ("pop", "dorian"), ("rock", "phrygian"), ("lofi", "lydian"), ("guofeng", "mixolydian"),
            ("japanese", "locrian"), ("epic", "harmonic_minor"), ("healing_piano", "phrygian_dominant"),
            ("baroque", "major"), ("celtic", "minor"),
        ]
        for sid, mode in targets:
            with self.subTest(style=sid, mode=mode):
                style = get_style(sid)
                tonic = style["default_key"].split()[0]
                expected_key = f"{tonic} {mode}"
                p = compose(sid, mode=mode, draft=False)
                self.assertEqual(p["mode"], mode)
                self.assertEqual(p["key"], expected_key)
                self.assertEqual(p["tonic"], tonic)
                self.assertEqual(p["key_display"], key_display_cn(expected_key))
                self.check_invariants(p, expect_key=expected_key)
                self.assert_valid_clean(p)
                self.assert_lead_strong_beats_are_chord_tones(p)
                self.assertEqual(self.head_pairs(p, "A"), self.motif_pairs(p))
                self.assertEqual(self.head_pairs(p, "A3"), self.motif_pairs(p))
                self.assertEqual(set(p["scale_notes"]), set(scale_notes(expected_key)))
                # 与曲风默认调性不同 → 和弦进行了级数重映射（仍调内）
                if expected_key != style["default_key"]:
                    exp_a = remap_progression_symbols(style["music"]["progression"]["A"], style["default_key"], expected_key)
                    a_sec = self.section(p, "A")
                    actual = [c["symbol"] for c in p["chords"][a_sec["start_bar"]:a_sec["start_bar"] + 2]]
                    self.assertEqual(actual, exp_a[:2])
        # 9 种调式都能用（覆盖全部 ALL_MODES）
        self.assertEqual({m for _, m in targets}, set(ALL_MODES))

    def test_twelve_tonics_and_key_spellings(self):
        for key in ALL_KEYS:
            with self.subTest(key=key):
                p = compose("pop", key=key, draft=False)
                self.assertEqual(p["key"], f"{key} major")
                self.assertEqual(p["tonic"], key)
                self.assertEqual(p["mode"], "major")
                self.assertEqual(p["key_display"], f"{key} 大调")
                self.check_invariants(p, expect_key=f"{key} major")
                self.assert_valid_clean(p)
                scale = set(scale_pcs(f"{key} major"))
                self.assertEqual({NOTE_TO_PC[x] for x in p["scale_notes"]}, scale)
                for ch in p["chords"]:
                    self.assertTrue(is_diatonic_chord(ch["symbol"], scale), f"{key} major 的 {ch['symbol']} 含调外音")
                self.assertEqual(self.head_pairs(p, "A"), self.motif_pairs(p))
        # 降号输入统一归一到升号侧（options.keys 用升号侧）
        for raw, expected in (("db", "C# major"), ("Bb", "A# major"), ("Eb", "D# major"), ("gb", "F# major")):
            with self.subTest(raw=raw):
                p = compose("pop", key=raw, draft=False)
                self.assertEqual(p["key"], expected)
                self.assert_valid_clean(p)
        # 12 个主音各配一个风格抽测（确定 12 调都能写出干净的歌）
        for key in ALL_KEYS:
            p = compose("celtic", key=key, draft=False)
            self.assertEqual(p["key"], f"{key} major")
            self.assert_valid_clean(p)
            for n in self.lead(p)["notes"]:
                self.assertIn(n["pitch"] % 12, {NOTE_TO_PC[x] for x in p["scale_notes"]})

    def test_key_and_mode_combinations(self):
        cases = [
            ("lofi", {"key": "F#"}, "F# dorian", "dorian"),
            ("lofi", {"key": "D"}, "D dorian", "dorian"),          # 只给主音：沿用曲风默认调式
            ("lofi", {"key": "D", "mode": "major"}, "D major", "major"),
            ("lofi", {"mode": "major"}, "D major", "major"),        # 只给调式：沿用曲风默认主音
            ("celtic", {"key": "D minor"}, "D minor", "minor"),
            ("celtic", {"mode": "dorian"}, "D dorian", "dorian"),
            ("baroque", {"key": "C", "mode": "lydian"}, "C lydian", "lydian"),
            ("pop", {"key": "F", "mode": "mixolydian"}, "F mixolydian", "mixolydian"),
            ("rock", {"key": "E", "mode": "minor"}, "E minor", "minor"),
            ("japanese", {"key": "A", "mode": "phrygian"}, "A phrygian", "phrygian"),
            ("opera", {"mode": "harmonic_minor"}, "G harmonic_minor", "harmonic_minor"),
            ("arabic", {"mode": "phrygian_dominant"}, "D phrygian_dominant", "phrygian_dominant"),
        ]
        for sid, params, expected_key, expected_mode in cases:
            with self.subTest(style=sid, params=params):
                style = get_style(sid)
                p = compose(sid, draft=False, **params)
                self.assertEqual(p["key"], expected_key)
                self.assertEqual(p["mode"], expected_mode)
                self.assertEqual(p["key_display"], key_display_cn(expected_key))
                self.check_invariants(p, expect_key=expected_key)
                self.assert_valid_clean(p)
                self.assertEqual(self.head_pairs(p, "A"), self.motif_pairs(p))
                if expected_key != style["default_key"]:
                    # 和弦按级数重映射；例如 celtic D major → D minor：[D,G,D,A] → [Dm,Gm,Dm,Am]
                    exp_a = remap_progression_symbols(style["music"]["progression"]["A"], style["default_key"], expected_key)
                    a_sec = self.section(p, "A")
                    self.assertEqual([c["symbol"] for c in p["chords"][a_sec["start_bar"]:a_sec["start_bar"] + 2]], exp_a[:2])
        # 具体例子：凯尔特 D minor
        p = compose("celtic", key="D minor", draft=False)
        a_sec = self.section(p, "A")
        self.assertEqual([c["symbol"] for c in p["chords"][a_sec["start_bar"]:a_sec["start_bar"] + 4]],
                         ["Dm", "Gm", "Dm", "Am"])

    def test_six_eight_styles_in_four_four(self):
        # celtic/medieval 允许切到 4/4：节奏型按拍号缩放、和弦与校验仍成立
        for sid in ("celtic", "medieval"):
            for duration in (45, 60, 90):
                with self.subTest(style=sid, duration=duration):
                    p = compose(sid, draft=False, duration_seconds=duration, meter="4/4")
                    self.assertEqual(p["meter"], "4/4")
                    self.check_invariants(p, expect_meter="4/4")
                    self.assert_valid_clean(p)
                    self.assert_lead_strong_beats_are_chord_tones(p)
                    self.assertEqual(self.head_pairs(p, "A"), self.motif_pairs(p))
                    self.assertAlmostEqual(sum(float(x) for x in p["rhythm_pattern"]["pattern"]), 8.0, places=6)
                    for sec in p["form"]:
                        self.assertEqual(sec["bars"] % 2, 0)
                        self.assertAlmostEqual(sec["duration_beats"], sec["bars"] * 4.0, places=6)
                    self.assertLessEqual(abs(p["duration_seconds"] - duration) / duration, 0.28)
                    # 4/4 下强拍是每小节第 0、2 拍
                    for n in self.lead(p)["notes"]:
                        off = n["start"] % 4.0
                        if abs(off) < 1e-6 or abs(off - 2.0) < 1e-6:
                            chord = self.chord_at(p, n["start"])
                            self.assertIn(n["pitch"] % 12, {x % 12 for x in chord["notes"]})
                    for t in p["tracks"]:
                        for n in t["notes"]:
                            self.assertAlmostEqual((n["start"] * 2) % 1, 0.0, places=6)

    def test_emotion_arcs(self):
        base_curve = get_style("rock")["music"]["energy_curve"]
        base = compose("rock", draft=False)
        self.assertEqual({s["id"]: s["energy"] for s in base["form"]},
                         {sid: round(float(base_curve[sid]), 4) for sid in SECTION_ORDER},
                         "steady 应完全沿用曲风默认能量曲线")
        self.assertEqual(base["emotion_arc"], {"id": "steady", "name": "平稳推进"})
        per_arc = {}
        for arc in get_emotion_arc_options():
            aid = arc["id"]
            p = compose("rock", draft=False, emotion_arc=aid)
            self.assert_valid_clean(p)
            self.assertEqual(p["emotion_arc"], {"id": aid, "name": arc["name"]})
            e = {s["id"]: s["energy"] for s in p["form"]}
            self.assertEqual(e, engine.apply_emotion_arc(base_curve, aid), f"{aid} 能量应与 apply_emotion_arc 一致")
            self.check_invariants(p, expect_arc=aid)
            per_arc[aid] = tuple(e[sid] for sid in SECTION_ORDER)
            if aid == "steady":
                self.assertEqual(p["tracks"], base["tracks"], "steady 应与默认请求产出完全一致")
            else:
                self.assertNotEqual(p["tracks"], base["tracks"], f"{aid} 应通过力度/密度影响音符")
            # 确定性
            q = compose("rock", draft=False, emotion_arc=aid)
            self.assertEqual(minus_meta(p), minus_meta(q))
        self.assertEqual(len(set(per_arc.values())), 6, "6 种情绪走向的能量曲线应两两不同")
        # 各走向的方向性
        steady = dict(zip(SECTION_ORDER, per_arc["steady"]))
        def curve(aid):
            return dict(zip(SECTION_ORDER, per_arc[aid]))
        rise = curve("rise")
        self.assertLess(rise["intro"], steady["intro"])
        self.assertLess(rise["A"], steady["A"])
        self.assertGreater(rise["B"], steady["B"])
        self.assertGreater(rise["A3"], steady["A3"])
        burst = curve("calm_to_burst")
        self.assertLess(burst["intro"], steady["intro"])
        self.assertLess(burst["A"], steady["A"])
        self.assertLess(burst["A2"], steady["A2"])
        self.assertGreater(burst["B"], steady["B"])
        self.assertGreater(burst["A3"], steady["A3"])
        relief = curve("sad_to_relief")
        self.assertLess(relief["A"], steady["A"])
        self.assertLess(relief["A2"], steady["A2"])
        self.assertGreater(relief["B"], steady["B"])
        self.assertGreater(relief["A3"], steady["A3"])
        self.assertLess(relief["outro"], steady["outro"])
        soft = curve("happy_to_soft")
        self.assertGreater(soft["A"], steady["A"])
        self.assertGreater(soft["B"], steady["B"])
        self.assertLess(soft["A3"], steady["A3"])
        self.assertLess(soft["outro"], steady["outro"])
        calm = curve("intense_to_calm")
        self.assertGreater(calm["intro"], steady["intro"])
        self.assertGreater(calm["A"], steady["A"])
        self.assertGreater(calm["B"], steady["B"])
        self.assertLess(calm["A3"], steady["A3"])
        self.assertLess(calm["outro"], steady["outro"])
        # 各 arc 在其它风格同样生效（含慢歌/氛围/6/8/阿拉伯）
        for sid in ("healing_piano", "celtic", "arabic", "ambient_electronic"):
            style = get_style(sid)
            for aid in ("rise", "happy_to_soft"):
                p = compose(sid, draft=False, emotion_arc=aid)
                self.assert_valid_clean(p)
                self.check_invariants(p, expect_arc=aid)
                self.assertEqual({s["id"]: s["energy"] for s in p["form"]},
                                 engine.apply_emotion_arc(style["music"]["energy_curve"], aid))

    def test_new_params_auto_and_none(self):
        base = compose("rock", draft=False)
        for params in ({}, {"key": None, "mode": None, "meter": None, "emotion_arc": None},
                       {"key": "auto", "mode": "auto", "meter": "auto", "emotion_arc": "auto"},
                       {"key": "", "mode": "", "meter": "", "emotion_arc": ""}):
            with self.subTest(params=params):
                p = compose("rock", draft=False, **params)
                self.assertEqual(p["key"], base["key"])
                self.assertEqual(p["meter"], base["meter"])
                self.assertEqual(p["emotion_arc"], base["emotion_arc"])
                self.assertEqual(p["tracks"], base["tracks"])
                self.assertEqual(p["chords"], base["chords"])
        # 中文别名：调式名 / 情绪走向名也可用
        p = compose("rock", draft=False, mode="多利亚", emotion_arc="安静→爆发")
        self.assertEqual(p["key"], "E dorian")
        self.assertEqual(p["emotion_arc"]["id"], "calm_to_burst")
        self.assert_valid_clean(p)

    def test_new_params_invalid(self):
        cases = [
            ({"key": "H"}, ("未知的调", "可用主音")),
            ({"key": "D foo"}, ("未知的调", "可用主音")),
            ({"key": 123}, ("key",)),
            ({"mode": "blues"}, ("未知的调式", "major")),
            ({"mode": 5}, ("mode", "调式")),
            ({"meter": "5/4"}, ("不支持拍号", "4/4")),
            ({"meter": "3/4"}, ("不支持拍号", "3/4")),      # pop 只有 4/4
            ({"meter": "7/8"}, ("不支持拍号",)),
            ({"meter": 4}, ("meter",)),
            ({"emotion_arc": "nope"}, ("未知的情绪走向", "steady")),
            ({"emotion_arc": 3}, ("emotion_arc",)),
        ]
        for params, needles in cases:
            with self.subTest(params=params):
                with self.assertRaises(ValueError) as ctx:
                    compose("pop", draft=False, **params)
                msg = str(ctx.exception)
                for needle in needles:
                    self.assertIn(needle, msg)
                self.assertNotIn("Traceback", msg)
        # 3/4 只能用于支持它的风格；celtic 可选 4/4 但不能选 3/4
        with self.assertRaises(ValueError) as ctx:
            compose("celtic", draft=False, meter="3/4")
        self.assertIn("6/8", str(ctx.exception))
        # 非法参数不影响已有项目
        good = compose("pop", draft=False)
        with self.assertRaises(ValueError):
            compose("pop", draft=False, key="Z")
        self.assert_valid_clean(good)

    def test_old_eight_defaults_match_v10(self):
        # 默认请求下，旧 8 风格的调性/速度/拍号/主奏/和声/能量保持 v1.0 行为
        old = {
            "celtic": ("D major", "6/8", 96, "tin_whistle"),
            "medieval": ("E minor", "6/8", 104, "recorder"),
            "baroque": ("C major", "4/4", 100, "flute"),
            "egyptian": ("A minor", "4/4", 84, "ney"),
            "opera": ("G major", "4/4", 72, "voice"),
            "rock": ("E minor", "4/4", 132, "electric_guitar"),
            "pop": ("A major", "4/4", 112, "voice"),
            "fusion": ("B minor", "4/4", 102, "dizi"),
        }
        for sid, (key, meter, bpm, lead_iid) in old.items():
            with self.subTest(style=sid):
                p = compose(sid, draft=False)
                self.assertEqual((p["key"], p["meter"], p["bpm"], self.lead(p)["instrument_id"]),
                                 (key, meter, bpm, lead_iid))
                style = get_style(sid)
                self.assertEqual({s["id"]: s["energy"] for s in p["form"]},
                                 {k: round(float(v), 4) for k, v in style["music"]["energy_curve"].items()})
                # 默认调性下和弦进行沿用曲风数据
                a_sec = self.section(p, "A")
                self.assertEqual([c["symbol"] for c in p["chords"][a_sec["start_bar"]:a_sec["start_bar"] + 2]],
                                 style["music"]["progression"]["A"][:2])
                # 新字段一并带上
                self.assertEqual(p["emotion_arc"]["id"], "steady")
                self.assertEqual(p["style"]["family"], sid)
                self.assertEqual(p["style"]["cover_theme"], sid)


if __name__ == "__main__":
    unittest.main()
