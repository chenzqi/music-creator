"""校验器测试：结构 error、可修复 warning、issue 字段与排序、fix_issues 行为。"""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent.music import apply_revision, compose_song, fix_issues, validate
from music_agent.music.theory import (
    NOTE_TO_PC,
    bar_index,
    chord_name_cn,
    chord_voicing,
    is_strong_beat,
    meter_beats_per_bar,
)
from music_agent.knowledge import get_instruments


def clean(style="celtic", **kw):
    kw.setdefault("seed", 20261218)
    kw.setdefault("draft", False)
    return compose_song({"style_id": style, **kw})


def compose(style="celtic", **kw):
    kw.setdefault("seed", 20261218)
    kw.setdefault("draft", False)
    return compose_song({"style_id": style, **kw})


def lead_of(project):
    return next(t for t in project["tracks"] if t["role"] == "lead")


def section_of(project, sid):
    return next(s for s in project["form"] if s["id"] == sid)


def lead_notes_in(project, sid):
    return [n for n in lead_of(project)["notes"] if n["section"] == sid]


def codes(issues):
    return [i["code"] for i in issues]


ISSUE_KEYS = {"severity", "code", "message", "section", "track"}


class ValidatorBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = clean()
        cls.instruments = get_instruments()

    def assert_issue_shape(self, issues):
        for issue in issues:
            self.assertEqual(set(issue), ISSUE_KEYS)
            self.assertIn(issue["severity"], ("warning", "error"))
            self.assertIsInstance(issue["code"], str)
            self.assertIsInstance(issue["message"], str)
            self.assertTrue(issue["message"].strip())
            self.assertTrue(issue["section"] is None or isinstance(issue["section"], str))
            self.assertTrue(issue["track"] is None or isinstance(issue["track"], str))

    def assert_fix_clears(self, project, expected_codes):
        issues = validate(project)
        self.assert_issue_shape(issues)
        self.assertTrue(set(expected_codes) <= set(codes(issues)), f"期望 {expected_codes}，实际 {codes(issues)}")
        self.assertFalse([i for i in issues if i["severity"] == "error"], "不应出现 error")
        fixed = fix_issues(project)
        self.assertEqual(validate(fixed), [])
        return fixed


class TestCleanProject(ValidatorBase):
    def test_clean_project_has_no_issues(self):
        issues = validate(self.base)
        self.assertEqual(issues, [])
        self.assert_issue_shape(issues)

    def test_validate_does_not_mutate(self):
        before = copy.deepcopy(self.base)
        validate(self.base)
        self.assertEqual(self.base, before)

    def test_all_issue_fields_present_for_a_warning(self):
        p = copy.deepcopy(self.base)
        lead = lead_of(p)
        note = lead_notes_in(p, "B")[0]
        chords = {c["bar"]: c for c in p["chords"]}
        pcs = {x % 12 for x in chords[bar_index(note["start"], meter_beats_per_bar(p["meter"]))]["notes"]}
        scale = {NOTE_TO_PC[n] for n in p["scale_notes"]}
        cands = [m for m in range(74, 87) if m % 12 in scale and m % 12 not in pcs]
        note["pitch"] = min(cands, key=lambda m: abs(m - note["pitch"]))
        issues = validate(p)
        self.assertEqual(len(issues), 1)
        issue = issues[0]
        self.assert_issue_shape(issues)
        self.assertEqual(issue["severity"], "warning")
        self.assertEqual(issue["code"], "strong_beat_non_chord")
        self.assertEqual(issue["section"], "B")
        self.assertEqual(issue["track"], lead["id"])


class TestStructuralErrors(ValidatorBase):
    def test_no_sections(self):
        p = copy.deepcopy(self.base)
        p["form"] = []
        issues = validate(p)
        self.assertEqual(codes(issues), ["no_sections"])
        self.assertEqual(issues[0]["severity"], "error")
        self.assertIn("form", issues[0]["message"])

    def test_missing_section(self):
        for sid, needle in (("A2", "A′"), ("outro", "尾奏"), ("intro", "前奏")):
            with self.subTest(section=sid):
                p = copy.deepcopy(self.base)
                p["form"] = [s for s in p["form"] if s["id"] != sid]
                issues = validate(p)
                self.assertIn("missing_section", codes(issues))
                msg = "；".join(i["message"] for i in issues if i["code"] == "missing_section")
                self.assertIn(needle, msg)
                missing = [i for i in issues if i["code"] == "missing_section"]
                self.assertEqual(missing[0]["section"], sid)
                self.assertEqual(missing[0]["severity"], "error")

    def test_section_order_and_duplicates(self):
        p = copy.deepcopy(self.base)
        p["form"][0], p["form"][1] = p["form"][1], p["form"][0]
        self.assertIn("invalid_form", codes(validate(p)))
        p = copy.deepcopy(self.base)
        p["form"].append(copy.deepcopy(p["form"][0]))
        self.assertIn("invalid_form", codes(validate(p)))
        p = copy.deepcopy(self.base)
        p["form"][2]["id"] = "X"
        self.assertIn("missing_section", codes(validate(p)))

    def test_invalid_form_timing(self):
        # bars 与 start_bar / duration / total_beats 不一致
        p = copy.deepcopy(self.base)
        p["form"][1]["bars"] += 2
        issues = validate(p)
        self.assertIn("invalid_form", codes(issues))
        self.assertTrue(any(i["severity"] == "error" for i in issues if i["code"] == "invalid_form"))

        p = copy.deepcopy(self.base)
        p["form"][1]["start_beat"] += 1.0
        self.assertIn("invalid_form", codes(validate(p)))

        p = copy.deepcopy(self.base)
        p["total_beats"] += 4.0
        issues = validate(p)
        self.assertIn("invalid_form", codes(issues))
        self.assertIn("total_beats", "；".join(i["message"] for i in issues))

        p = copy.deepcopy(self.base)
        p["duration_seconds"] = round(p["duration_seconds"] + 10, 2)
        issues = validate(p)
        self.assertIn("invalid_form", codes(issues))
        self.assertIn("duration_seconds", "；".join(i["message"] for i in issues))

    def test_invalid_bpm_and_meter(self):
        p = copy.deepcopy(self.base)
        p["bpm"] = 999
        issues = validate(p)
        self.assertIn("invalid_form", codes(issues))
        self.assertIn("BPM", "；".join(i["message"] for i in issues))

        p = copy.deepcopy(self.base)
        p["bpm"] = "很快"
        self.assertIn("invalid_form", codes(validate(p)))

        p = copy.deepcopy(self.base)
        p["meter"] = "x/y"
        issues = validate(p)
        self.assertIn("invalid_form", codes(issues))
        self.assertIn("拍号", "；".join(i["message"] for i in issues))

    def test_missing_key_and_scale(self):
        p = copy.deepcopy(self.base)
        p["scale_notes"] = []
        p["key"] = "???"
        issues = validate(p)
        self.assertIn("invalid_form", codes(issues))
        self.assertIn("调性", "；".join(i["message"] for i in issues))

    def test_no_lead(self):
        p = copy.deepcopy(self.base)
        p["tracks"] = [t for t in p["tracks"] if t["role"] != "lead"]
        issues = validate(p)
        self.assertIn("no_lead", codes(issues))
        self.assertIn("主旋律", "；".join(i["message"] for i in issues if i["code"] == "no_lead"))

    def test_empty_track(self):
        p = copy.deepcopy(self.base)
        rhythm = next(t for t in p["tracks"] if t["role"] == "rhythm")
        rhythm["notes"] = []
        issues = validate(p)
        self.assertIn("empty_track", codes(issues))
        issue = next(i for i in issues if i["code"] == "empty_track")
        self.assertEqual(issue["track"], rhythm["id"])
        self.assertIn(rhythm["name"], issue["message"])

    def test_empty_section(self):
        p = copy.deepcopy(self.base)
        for track in p["tracks"]:
            track["notes"] = [n for n in track["notes"] if n["section"] != "intro"]
        issues = validate(p)
        self.assertIn("empty_section", codes(issues))
        intro = [i for i in issues if i["code"] == "empty_section" and i["section"] == "intro"]
        self.assertTrue(intro)
        self.assertIn("前奏", intro[0]["message"])

    def test_lead_missing_in_main_section(self):
        for sid, needle in (("A", "A 段"), ("A2", "A′ 段"), ("B", "B 段"), ("A3", "A″ 段")):
            with self.subTest(section=sid):
                p = copy.deepcopy(self.base)
                lead = lead_of(p)
                lead["notes"] = [n for n in lead["notes"] if n["section"] != sid]
                issues = validate(p)
                hits = [i for i in issues if i["code"] == "empty_section" and i["section"] == sid]
                self.assertTrue(hits, f"{sid} 缺主旋律应报 empty_section")
                self.assertEqual(hits[0]["track"], lead["id"])
                self.assertIn("主旋律", hits[0]["message"])
                self.assertIn(needle, hits[0]["message"])

    def test_unknown_instrument(self):
        p = copy.deepcopy(self.base)
        track = next(t for t in p["tracks"] if t["role"] == "harmony")
        track["instrument_id"] = "kazoo"
        issues = validate(p)
        self.assertIn("unknown_instrument", codes(issues))
        hit = next(i for i in issues if i["code"] == "unknown_instrument")
        self.assertEqual(hit["track"], track["id"])
        self.assertIn("kazoo", hit["message"])

        # 乐器存在，但不属于当前曲风
        p = copy.deepcopy(self.base)
        track = next(t for t in p["tracks"] if t["role"] == "harmony")
        track["instrument_id"] = "guzheng"
        hit = [i for i in validate(p) if i["code"] == "unknown_instrument"]
        self.assertTrue(hit)
        self.assertIn("不在", hit[0]["message"])

        # project.instruments 里出现未知乐器
        p = copy.deepcopy(self.base)
        p["instruments"].append({"id": "kazoo", "name": "卡祖笛", "name_en": "Kazoo", "role": "harmony", "icon": "🎵"})
        self.assertIn("unknown_instrument", codes(validate(p)))


class TestChordValidation(ValidatorBase):
    def test_missing_chord(self):
        p = copy.deepcopy(self.base)
        p["chords"] = p["chords"][:-1]
        issues = validate(p)
        self.assertIn("invalid_chords", codes(issues))
        self.assertIn("缺少和弦", "；".join(i["message"] for i in issues))

    def test_chord_out_of_scale(self):
        p = copy.deepcopy(self.base)
        chord = next(c for c in p["chords"] if c["symbol"] == "D")
        chord["notes"] = [50, 54, 58]  # D F# A# → A# 不在 D 大调
        issues = validate(p)
        self.assertIn("invalid_chords", codes(issues))
        self.assertIn("调外音", "；".join(i["message"] for i in issues))

    def test_chord_too_few_notes(self):
        p = copy.deepcopy(self.base)
        p["chords"][5]["notes"] = [50, 54]
        issues = validate(p)
        self.assertIn("invalid_chords", codes(issues))
        self.assertIn("3 个和弦音", "；".join(i["message"] for i in issues))

    def test_chord_timing_and_coverage(self):
        p = copy.deepcopy(self.base)
        p["chords"][3]["beat"] += 1.0
        self.assertIn("invalid_chords", codes(validate(p)))
        p = copy.deepcopy(self.base)
        p["chords"][3]["bar"] = 2
        issues = validate(p)
        self.assertIn("invalid_chords", codes(issues))
        self.assertIn("多个和弦", "；".join(i["message"] for i in issues))
        # chords 与曲式总小节数不一致
        p = copy.deepcopy(self.base)
        p["total_beats"] = p["total_beats"]  # no-op 保持；直接在末尾多塞一个和弦
        p["chords"].append({"bar": 999, "beat": 0.0, "duration_beats": 4.0, "symbol": "D", "name": "D 大三和弦", "notes": [50, 54, 57]})
        self.assertIn("invalid_chords", codes(validate(p)))


class TestWarnings(ValidatorBase):
    def _make_non_chord(self, p, note):
        chords = {c["bar"]: c for c in p["chords"]}
        bpb = meter_beats_per_bar(p["meter"])
        pcs = {x % 12 for x in chords[bar_index(note["start"], bpb)]["notes"]}
        scale = {NOTE_TO_PC[n] for n in p["scale_notes"]}
        cands = [m for m in range(74, 87) if m % 12 in scale and m % 12 not in pcs]
        note["pitch"] = min(cands, key=lambda m: abs(m - note["pitch"]))
        return p

    def test_strong_beat_message_and_section(self):
        p = copy.deepcopy(self.base)
        note = lead_notes_in(p, "B")[0]
        self.assertTrue(is_strong_beat(note["start"], p["meter"]))
        self._make_non_chord(p, note)
        fixed = self.assert_fix_clears(p, ["strong_beat_non_chord"])
        lead = lead_of(fixed)
        fixed_note = min(lead["notes"], key=lambda n: abs(n["start"] - note["start"]))
        self.assertIn("B 段第 1 小节强拍音", [i for i in validate(p)][0]["message"])
        self.assertRegex([i for i in validate(p)][0]["message"], r"^B 段第 1 小节强拍音 [A-G]#? 不是 [A-G]#?m? 和弦的和弦音")

    def test_six_eight_mid_bar_is_strong_beat(self):
        p = copy.deepcopy(self.base)  # celtic: 6/8
        self.assertEqual(p["meter"], "6/8")
        bpb = meter_beats_per_bar(p["meter"])
        candidates = [n for n in lead_notes_in(p, "B") if abs((n["start"] % bpb) - 1.5) < 1e-6]
        self.assertTrue(candidates, "6/8 的 B 段应有落在小节中点（1.5 拍）的音")
        self._make_non_chord(p, candidates[0])
        self.assert_fix_clears(p, ["strong_beat_non_chord"])

    def test_out_of_scale(self):
        p = copy.deepcopy(self.base)
        note = [n for n in lead_notes_in(p, "A") if not is_strong_beat(n["start"], p["meter"])][2]
        scale = {NOTE_TO_PC[n] for n in p["scale_notes"]}
        bad = [m for m in range(74, 87) if m % 12 not in scale and m != note["pitch"]]
        note["pitch"] = bad[0]
        issues = validate(p)
        self.assertIn("out_of_scale", codes(issues))
        hit = next(i for i in issues if i["code"] == "out_of_scale")
        self.assertEqual(hit["severity"], "warning")
        self.assertEqual(hit["track"], lead_of(p)["id"])
        self.assertIn("音阶", hit["message"])
        self.assertIn("调", hit["message"])
        fixed = self.assert_fix_clears(p, ["out_of_scale"])
        for n in lead_of(fixed)["notes"]:
            self.assertIn(n["pitch"] % 12, scale)

    def test_out_of_range(self):
        p = copy.deepcopy(self.base)
        lead = lead_of(p)
        note = lead_notes_in(p, "A")[2]
        note["pitch"] = 50  # D3，远低于锡笛音域 D5–D7
        issues = validate(p)
        self.assertIn("out_of_range", codes(issues))
        hit = next(i for i in issues if i["code"] == "out_of_range")
        self.assertEqual(hit["track"], lead["id"])
        self.assertIn("音域", hit["message"])
        fixed = self.assert_fix_clears(p, ["out_of_range"])
        lo, hi = self.instruments[lead["instrument_id"]]["range"]
        for n in lead_of(fixed)["notes"]:
            self.assertTrue(lo <= n["pitch"] <= hi)

    def test_out_of_range_on_harmony_track(self):
        p = copy.deepcopy(self.base)
        track = next(t for t in p["tracks"] if t["role"] == "harmony")
        note = track["notes"][0]
        note["pitch"] = 5
        issues = validate(p)
        self.assertIn("out_of_range", codes(issues))
        hit = next(i for i in issues if i["code"] == "out_of_range")
        self.assertEqual(hit["track"], track["id"])
        self.assert_fix_clears(p, ["out_of_range"])

    def test_monophonic_overlap(self):
        p = copy.deepcopy(self.base)
        ns = lead_notes_in(p, "A")
        ns[0]["dur"] = ns[1]["start"] - ns[0]["start"] + 0.75
        issues = validate(p)
        self.assertIn("monophonic_overlap", codes(issues))
        hit = next(i for i in issues if i["code"] == "monophonic_overlap")
        self.assertEqual(hit["severity"], "warning")
        self.assertEqual(hit["track"], lead_of(p)["id"])
        self.assertIn("重叠", hit["message"])
        fixed = self.assert_fix_clears(p, ["monophonic_overlap"])
        fixed_lead = lead_of(fixed)["notes"]
        for a, b in zip(fixed_lead, fixed_lead[1:]):
            if a["section"] == b["section"]:
                self.assertLessEqual(a["start"] + a["dur"], b["start"] + 1e-6)

    def test_bar_overrun_variants(self):
        # 1) 越过段尾
        p = copy.deepcopy(self.base)
        ns = lead_notes_in(p, "B")
        ns[-1]["dur"] += 3.0
        issues = validate(p)
        hit = next(i for i in issues if i["code"] == "bar_overrun")
        self.assertEqual(hit["track"], lead_of(p)["id"])
        self.assertIn("越过", hit["message"])
        self.assert_fix_clears(p, ["bar_overrun"])

        # 2) dur <= 0
        p = copy.deepcopy(self.base)
        lead_notes_in(p, "B")[3]["dur"] = 0
        issues = validate(p)
        self.assertIn("bar_overrun", codes(issues))
        self.assertIn("时值", "；".join(i["message"] for i in issues if i["code"] == "bar_overrun"))
        fixed = self.assert_fix_clears(p, ["bar_overrun"])
        self.assertTrue(all(n["dur"] > 0 for n in lead_of(fixed)["notes"]))

        # 3) 起点跑到全曲之外
        p = copy.deepcopy(self.base)
        note = lead_notes_in(p, "outro")[-1]
        note["start"] = p["total_beats"] + 2.0
        issues = validate(p)
        self.assertIn("bar_overrun", codes(issues))
        self.assertIn("不在六段曲式", "；".join(i["message"] for i in issues if i["code"] == "bar_overrun"))
        fixed = self.assert_fix_clears(p, ["bar_overrun"])
        # 越界音符应被删除（或至少不再越界）
        self.assertTrue(all(n["start"] < p["total_beats"] for n in lead_of(fixed)["notes"]))

        # 4) section 标注与位置不一致
        p = copy.deepcopy(self.base)
        note = lead_notes_in(p, "A")[1]
        note["section"] = "B"
        issues = validate(p)
        self.assertIn("bar_overrun", codes(issues))
        self.assertIn("section 标注", "；".join(i["message"] for i in issues if i["code"] == "bar_overrun"))
        fixed = self.assert_fix_clears(p, ["bar_overrun"])
        self.assertTrue(all(n["section"] == "A" for n in [x for x in lead_of(fixed)["notes"] if abs(x["start"] - note["start"]) < 1e-6]))

    def test_percussion_skips_pitch_checks(self):
        p = copy.deepcopy(self.base)
        perc = next(t for t in p["tracks"] if t["kind"] == "percussion")
        perc["notes"][0]["pitch"] = 120
        perc["notes"][0]["name"] = "weird"
        self.assertEqual(validate(p), [], "打击乐轨应跳过 out_of_scale / out_of_range / strong_beat 检查")

    def test_timpani_is_checked_as_melodic(self):
        p = compose_song({
            "style_id": "baroque", "seed": 7, "draft": False,
            "instruments": ["flute", "harpsichord", "cello", "timpani"],
        })
        self.assertEqual(validate(p), [])
        timp = next(t for t in p["tracks"] if t["instrument_id"] == "timpani")
        self.assertNotEqual(timp["kind"], "percussion")
        self.assertNotEqual(timp["channel"], 9)
        self.assertTrue(timp["notes"])
        note = timp["notes"][0]
        note["pitch"] = 70  # C#5? 高于定音鼓音域，且不在 C 大调
        issues = validate(p)
        self.assertIn("out_of_range", codes(issues))
        self.assertIn("out_of_scale", codes(issues))
        self.assertTrue(all(i["track"] == timp["id"] for i in issues))
        fixed = fix_issues(p)
        self.assertEqual(validate(fixed), [])
        lo, hi = self.instruments["timpani"]["range"]
        for n in next(t for t in fixed["tracks"] if t["instrument_id"] == "timpani")["notes"]:
            self.assertTrue(lo <= n["pitch"] <= hi)


class TestErrorsBeforeWarningsAndFix(ValidatorBase):
    def test_error_before_warning_ordering(self):
        p = copy.deepcopy(self.base)
        # 注入一个 warning + 一个结构 error
        note = lead_notes_in(p, "B")[0]
        chords = {c["bar"]: c for c in p["chords"]}
        pcs = {x % 12 for x in chords[bar_index(note["start"], 4.0 * 0 + meter_beats_per_bar(p["meter"]))]["notes"]}
        scale = {NOTE_TO_PC[n] for n in p["scale_notes"]}
        note["pitch"] = min([m for m in range(74, 87) if m % 12 in scale and m % 12 not in pcs], key=lambda m: abs(m - note["pitch"]))
        p["tracks"].append({"id": "lead_kazoo", "name": "卡祖笛", "role": "lead", "instrument_id": "kazoo",
                            "instrument": "卡祖笛", "kind": "melodic", "channel": 8, "program": 0, "gain": 0.9, "pan": 0.0,
                            "notes": []})
        issues = validate(p)
        self.assert_issue_shape(issues)
        severities = [i["severity"] for i in issues]
        self.assertIn("error", severities)
        self.assertIn("warning", severities)
        last_error = max(idx for idx, s in enumerate(severities) if s == "error")
        first_warning = min(idx for idx, s in enumerate(severities) if s == "warning")
        self.assertLess(last_error, first_warning, "error 应排在 warning 之前")

    def test_fix_issues_on_clean_is_noop_and_copies(self):
        p = copy.deepcopy(self.base)
        before = copy.deepcopy(p)
        fixed = fix_issues(p)
        self.assertIsNot(fixed, p)
        self.assertEqual(p, before, "fix_issues 不应修改入参")
        self.assertEqual(fixed["tracks"], p["tracks"])
        self.assertEqual(fixed["motif"], p["motif"])
        self.assertEqual(validate(fixed), [])
        self.assertEqual(fixed["revision"]["count"], 0)

    def test_fix_issues_raises_on_error(self):
        p = copy.deepcopy(self.base)
        p["form"] = [s for s in p["form"] if s["id"] != "A2"]
        with self.assertRaises(ValueError) as ctx:
            fix_issues(p)
        self.assertIn("A′", str(ctx.exception))
        self.assertIn("regenerate_all", str(ctx.exception))

        p = copy.deepcopy(self.base)
        p["tracks"] = [t for t in p["tracks"] if t["role"] != "lead"]
        with self.assertRaises(ValueError) as ctx:
            apply_revision(p, [{"type": "fix_issues"}])
        self.assertIn("主旋律", str(ctx.exception))

    def test_fix_issues_clears_multiple_warnings(self):
        p = copy.deepcopy(self.base)
        lead = lead_of(p)
        notes = lead["notes"]
        # 越界 + 调外 + 重叠 一起来
        b_notes = [n for n in notes if n["section"] == "B"]
        b_notes[0]["pitch"] = 50
        a_notes = [n for n in notes if n["section"] == "A"]
        a_notes[3]["dur"] = a_notes[4]["start"] - a_notes[3]["start"] + 0.5
        a_notes[4]["pitch"] = 77  # 不在 D 大调
        issues = validate(p)
        self.assertTrue({"out_of_range", "out_of_scale", "monophonic_overlap"} <= set(codes(issues)))
        fixed = fix_issues(p)
        self.assertEqual(validate(fixed), [])
        self.assertEqual(fixed["revision"]["count"], 0)


class TestV12Validator(ValidatorBase):
    """v1.2：3/4 强拍、新调式/重映射和弦、缺新字段的旧工程仍能校验。"""

    def test_three_four_strong_beats_and_fix(self):
        p = compose("pop_ballad", seed=20261218, draft=False, meter="3/4")
        self.assertEqual(p["meter"], "3/4")
        self.assertEqual(validate(p), [])
        # 3/4 的强拍是每小节第 0、2 拍；把 A 段落在第 3 拍（offset 2.0）的主旋律音改成非和弦音
        bpb = meter_beats_per_bar("3/4")
        self.assertEqual(bpb, 3.0)
        a_sec = next(s for s in p["form"] if s["id"] == "A")
        note = next(n for n in lead_notes_in(p, "A") if abs((n["start"] - a_sec["start_beat"]) % bpb - 2.0) < 1e-6)
        chords = {c["bar"]: c for c in p["chords"]}
        scale = {NOTE_TO_PC[n] for n in p["scale_notes"]}
        pcs = {x % 12 for x in chords[bar_index(note["start"], bpb)]["notes"]}
        cands = [m for m in range(60, 86) if m % 12 in scale and m % 12 not in pcs]
        note["pitch"] = min(cands, key=lambda m: abs(m - note["pitch"]))
        issues = validate(p)
        self.assertIn("strong_beat_non_chord", codes(issues))
        hit = next(i for i in issues if i["code"] == "strong_beat_non_chord")
        self.assertEqual(hit["section"], "A")
        self.assertIn("强拍", hit["message"])
        fixed = fix_issues(p)
        self.assertEqual(validate(fixed), [])
        self.assertEqual(fixed["meter"], "3/4")
        self.assertEqual(validate(self.base), [], "3/4 的校验不应影响旧 4/4 项目")
        # 同一位置的音如果落在非强拍（offset 1.0），不应报 strong_beat_non_chord
        p2 = compose("pop_ballad", seed=20261218, draft=False, meter="3/4")
        note2 = next(n for n in lead_notes_in(p2, "A") if abs((n["start"] - a_sec["start_beat"]) % bpb - 1.0) < 1e-6)
        pcs2 = {x % 12 for x in chords[bar_index(note2["start"], bpb)]["notes"]}
        cands2 = [m for m in range(60, 86) if m % 12 in scale and m % 12 not in pcs2]
        note2["pitch"] = min(cands2, key=lambda m: abs(m - note2["pitch"]))
        self.assertNotIn("strong_beat_non_chord", codes(validate(p2)),
                         "3/4 的第 2 拍不是强拍，不应触发 strong_beat_non_chord")

    def test_remapped_and_modal_chords_are_valid(self):
        # 新调式下（含 dim/aug 重映射和弦）通过校验
        p = compose("pop", seed=5, draft=False, mode="phrygian_dominant")
        self.assertEqual(validate(p), [])
        self.assertTrue(any(c["symbol"].endswith(("dim", "aug")) for c in p["chords"]),
                        "A 弗里吉亚属应出现 dim/aug 重映射和弦")
        # 把某个和弦改成调外和弦 → invalid_chords（A 弗里吉亚属音阶外的 F 大三）
        p2 = copy.deepcopy(p)
        p2["chords"][0]["symbol"] = "F"
        p2["chords"][0]["name"] = chord_name_cn("F")
        p2["chords"][0]["notes"] = chord_voicing("F")
        self.assertIn("invalid_chords", codes(validate(p2)))
        # 多利亚项目本身干净；把 D dorian 的 Dm 改成 D 大三和弦（含 F#，不在 D dorian 音阶）→ invalid_chords
        q = compose("lofi", seed=3, draft=False)
        self.assertEqual(q["key"], "D dorian")
        self.assertEqual(validate(q), [])
        q2 = copy.deepcopy(q)
        chord = next(c for c in q2["chords"] if c["symbol"] == "Dm")
        chord["symbol"] = "D"
        chord["name"] = chord_name_cn("D")
        chord["notes"] = chord_voicing("D")
        self.assertIn("invalid_chords", codes(validate(q2)))

    def test_old_project_without_v12_fields_still_validates(self):
        p = copy.deepcopy(self.base)
        for key in ("tonic", "mode", "key_display", "emotion_arc"):
            p.pop(key, None)
        for key in ("category", "family", "cover_theme"):
            p["style"].pop(key, None)
        self.assertEqual(validate(p), [], "v1.0 旧工程（无 v1.2 新字段）应仍能校验通过")
        # 旧工程也能被 fix / revision 正常处理，并回填/保留调性信息
        fixed = apply_revision(p, [{"type": "fix_issues"}])
        self.assertEqual(validate(fixed), [])
        q = apply_revision(p, [{"type": "set_mood", "value": "神秘"}])
        self.assertEqual(validate(q), [])
        self.assertEqual(q["key"], "D major")
        self.assertEqual(q["tonic"], "D")
        self.assertEqual(q["mode"], "major")

    def test_meter_mismatch_reported(self):
        # 把 3/4 工程标成 4/4：form / total_beats / duration_seconds 不一致 → invalid_form
        p = compose("baroque", seed=2, draft=False, meter="3/4")
        p["meter"] = "4/4"
        issues = validate(p)
        self.assertIn("invalid_form", codes(issues))
        self.assertTrue(any(i["severity"] == "error" for i in issues if i["code"] == "invalid_form"))


if __name__ == "__main__":
    unittest.main()
