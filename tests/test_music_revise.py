"""修改动作测试：fix_issues、set_bpm/set_energy、regenerate_*、add/remove/replace、replace_lead、
set_mood/set_title/new_title、set_complexity、别名、组合动作、确定性、计数语义。

核心约定（Lead 更新后的 §2.1.13）：
- fix_issues 只修音符、只更新 updated_at；不增加 revision.count、不写 history；
- 实质修改才 count+1 并写一条 history；同一调用里带 fix_issues 也只 +1；
- 修改后 validate() 为空；局部修改只动该动的，其它段/轨逐音符保持不变。
"""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent.knowledge import STYLE_ORDER, get_instruments, get_style
from music_agent.music import apply_revision, compose_song, fix_issues, validate
from music_agent.music import engine
from music_agent.music.theory import (
    NOTE_TO_PC,
    bar_index,
    is_strong_beat,
    meter_beats_per_bar,
    midi_to_name,
)

MAIN_SECTIONS = ["A", "A2", "B", "A3"]
SECTION_ORDER = ["intro", "A", "A2", "B", "A3", "outro"]


def compose(style="celtic", seed=20261218, draft=False, **kw):
    return compose_song({"style_id": style, "seed": seed, "draft": draft, **kw})


def lead(p):
    return next(t for t in p["tracks"] if t["role"] == "lead")


def sec(p, sid):
    return next(s for s in p["form"] if s["id"] == sid)


def lead_in(p, sid):
    return [n for n in lead(p)["notes"] if n["section"] == sid]


def track_by_id(p, tid):
    return next(t for t in p["tracks"] if t["id"] == tid)


def lead_sig(p, sid):
    return [(round(n["start"], 4), round(n["dur"], 4), n["pitch"]) for n in lead_in(p, sid)]


def changed_ratio(p, q, sid):
    """目标段 lead 的 (start,dur,pitch) 变化比例。"""
    x = set(lead_sig(p, sid))
    y = set(lead_sig(q, sid))
    if not x and not y:
        return 1.0
    if not x or not y:
        return 1.0
    return 1.0 - len(x & y) / max(len(x), len(y))


def others_equal(p, q, sid):
    """除 sid 段外，其余段所有轨道的音符逐音符（含顺序）一致；轨道 id 顺序一致。"""
    if [t["id"] for t in p["tracks"]] != [t["id"] for t in q["tracks"]]:
        return False
    for a, b in zip(p["tracks"], q["tracks"]):
        x = [n for n in a["notes"] if n["section"] != sid]
        y = [n for n in b["notes"] if n["section"] != sid]
        if x != y:
            return False
    return True


def tracks_unchanged_except(p, q, excluded_ids):
    """p 中未被排除的轨道，在 q 里（按 id）仍存在且音符完全一致。允许 q 新增/重命名被排除的轨。"""
    qmap = {t["id"]: t for t in q["tracks"]}
    for a in p["tracks"]:
        if a["id"] in excluded_ids:
            continue
        b = qmap.get(a["id"])
        if b is None:
            return False
        if a["notes"] != b["notes"]:
            return False
    return True


def head_pairs(p, sid):
    s = sec(p, sid)
    bpb = meter_beats_per_bar(p["meter"])
    notes = sorted(
        [n for n in lead(p)["notes"] if n["section"] == sid and n["start"] < s["start_beat"] + 2 * bpb - 1e-6],
        key=lambda n: n["start"],
    )
    return [(n["pitch"], round(n["dur"], 4)) for n in notes]


def motif_pairs(p):
    return [(n["pitch"], round(n["beats"], 4)) for n in p["motif"]["notes"]]


def strip_meta(project):
    data = copy.deepcopy(project)
    data.pop("updated_at", None)
    for item in (data.get("revision") or {}).get("history") or []:
        item.pop("at", None)
    return data


class ReviseBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = compose("celtic", draft=False)  # 60s, 2+8+8+4+8+2
        cls.instruments = get_instruments()

    def assert_clean(self, p):
        self.assertEqual(validate(p), [])

    def assert_counts(self, p, count, history_len):
        self.assertEqual(p["revision"]["count"], count)
        self.assertEqual(len(p["revision"]["history"]), history_len)


class TestFixIssues(ReviseBase):
    def test_draft_fix_across_all_styles(self):
        for sid in STYLE_ORDER:
            with self.subTest(style=sid):
                draft = compose(sid, draft=True)
                self.assertTrue(validate(draft))
                fixed = apply_revision(draft, [{"type": "fix_issues"}])
                self.assert_clean(fixed)
                self.assert_counts(fixed, 0, 0)
                self.assertEqual(fixed["motif"], draft["motif"])
                self.assertEqual(head_pairs(fixed, "A"), motif_pairs(fixed))
                self.assertEqual(head_pairs(fixed, "A3"), motif_pairs(fixed))
                self.assertEqual([s["bars"] for s in fixed["form"]], [s["bars"] for s in draft["form"]])
                self.assertEqual(fixed["duration_seconds"], draft["duration_seconds"])
                self.assertEqual(fixed["title"], draft["title"])
                self.assertEqual(fixed["chords"], draft["chords"])
                # 强拍全部对齐和弦音
                for n in lead(fixed)["notes"]:
                    if is_strong_beat(n["start"], fixed["meter"]):
                        chord = {c["bar"]: c for c in fixed["chords"]}[bar_index(n["start"], meter_beats_per_bar(fixed["meter"]))]
                        self.assertIn(n["pitch"] % 12, {x % 12 for x in chord["notes"]})
                # 入参未被改动
                self.assertTrue(validate(draft))
                self.assertEqual(draft["revision"], {"count": 0, "history": []})

    def test_fix_noop_on_clean(self):
        before = copy.deepcopy(self.base)
        fixed = apply_revision(self.base, [{"type": "fix_issues"}])
        self.assertEqual(self.base, before, "apply_revision 不应修改入参")
        self.assertIsNot(fixed, self.base)
        self.assert_clean(fixed)
        self.assert_counts(fixed, 0, 0)
        self.assertEqual(fixed["tracks"], self.base["tracks"])
        self.assertEqual(fixed["motif"], self.base["motif"])
        self.assertGreaterEqual(fixed["updated_at"], self.base["updated_at"])

    def test_fix_errors_raise_value_error(self):
        for name, mutate in (
            ("no_lead", lambda p: p.update(tracks=[t for t in p["tracks"] if t["role"] != "lead"])),
            ("missing_section", lambda p: p.update(form=[s for s in p["form"] if s["id"] != "A2"])),
            ("empty_track", lambda p: p["tracks"][1].update(notes=[])),
            ("unknown_instrument", lambda p: p["tracks"][1].update(instrument_id="kazoo")),
        ):
            with self.subTest(case=name):
                p = copy.deepcopy(self.base)
                mutate(p)
                with self.assertRaises(ValueError) as ctx:
                    apply_revision(p, [{"type": "fix_issues"}])
                msg = str(ctx.exception)
                self.assertTrue(msg.strip())
                self.assertIn("regenerate_all", msg)
                with self.assertRaises(ValueError):
                    fix_issues(p)

    def _inject(self, fn):
        p = copy.deepcopy(self.base)
        fn(p)
        return p

    def test_injected_strong_beat_non_chord(self):
        chords = {c["bar"]: c for c in self.base["chords"]}
        bpb = meter_beats_per_bar(self.base["meter"])
        scale = {NOTE_TO_PC[n] for n in self.base["scale_notes"]}
        p = copy.deepcopy(self.base)
        note = lead_in(p, "B")[0]
        pcs = {x % 12 for x in chords[bar_index(note["start"], bpb)]["notes"]}
        candidates = [m for m in range(74, 87) if m % 12 in scale and m % 12 not in pcs]
        note["pitch"] = min(candidates, key=lambda m: abs(m - note["pitch"]))
        issues = validate(p)
        self.assertEqual([i["code"] for i in issues], ["strong_beat_non_chord"])
        self.assertEqual(issues[0]["section"], "B")
        self.assertEqual(issues[0]["track"], lead(p)["id"])
        self.assertIn("B 段第 1 小节强拍音", issues[0]["message"])
        self.assertIn("不是", issues[0]["message"])
        fixed = apply_revision(p, [{"type": "fix_issues"}])
        self.assert_clean(fixed)
        self.assert_counts(fixed, 0, 0)
        chord = chords[bar_index(note["start"], bpb)]
        fixed_note = min(lead(fixed)["notes"], key=lambda n: abs(n["start"] - note["start"]))
        self.assertIn(fixed_note["pitch"] % 12, {x % 12 for x in chord["notes"]})
        self.assertEqual(len(lead(fixed)["notes"]), len(lead(self.base)["notes"]))

    def test_injected_out_of_range_scale_overlap_overrun(self):
        # 1) out_of_range
        p = copy.deepcopy(self.base)
        lead_in(p, "A")[2]["pitch"] = 50
        self.assertIn("out_of_range", {i["code"] for i in validate(p)})
        fixed = apply_revision(p, [{"type": "fix_issues"}])
        self.assert_clean(fixed)
        lo, hi = self.instruments["tin_whistle"]["range"]
        self.assertTrue(all(lo <= n["pitch"] <= hi for n in lead(fixed)["notes"]))

        # 2) out_of_scale
        p = copy.deepcopy(self.base)
        lead_in(p, "A2")[4]["pitch"] = 77  # F5 不在 D 大调
        self.assertIn("out_of_scale", {i["code"] for i in validate(p)})
        fixed = apply_revision(p, [{"type": "fix_issues"}])
        self.assert_clean(fixed)
        scale = {NOTE_TO_PC[n] for n in fixed["scale_notes"]}
        self.assertTrue(all(n["pitch"] % 12 in scale for n in lead(fixed)["notes"]))

        # 3) monophonic_overlap
        p = copy.deepcopy(self.base)
        ns = lead_in(p, "A")
        ns[0]["dur"] = ns[1]["start"] - ns[0]["start"] + 0.75
        self.assertIn("monophonic_overlap", {i["code"] for i in validate(p)})
        fixed = apply_revision(p, [{"type": "fix_issues"}])
        self.assert_clean(fixed)
        fns = sorted(lead(fixed)["notes"], key=lambda n: n["start"])
        for a, b in zip(fns, fns[1:]):
            self.assertLessEqual(a["start"] + a["dur"], b["start"] + 1e-6)

        # 4) bar_overrun（越过段尾）
        p = copy.deepcopy(self.base)
        lead_in(p, "B")[-1]["dur"] += 3.0
        self.assertIn("bar_overrun", {i["code"] for i in validate(p)})
        fixed = apply_revision(p, [{"type": "fix_issues"}])
        self.assert_clean(fixed)
        b_end = sec(fixed, "B")["start_beat"] + sec(fixed, "B")["duration_beats"]
        self.assertTrue(all(n["start"] + n["dur"] <= b_end + 1e-6 for n in lead(fixed)["notes"] if n["section"] == "B"))

        # 5) 起点跑到全曲之外（删除越界音符）
        p = copy.deepcopy(self.base)
        n_before = len(lead(p)["notes"])
        lead_in(p, "outro")[-1]["start"] = p["total_beats"] + 3.0
        self.assertIn("bar_overrun", {i["code"] for i in validate(p)})
        fixed = apply_revision(p, [{"type": "fix_issues"}])
        self.assert_clean(fixed)
        self.assertEqual(len(lead(fixed)["notes"]), n_before - 1)

        # 6) 多类问题一起修
        p = copy.deepcopy(self.base)
        b_notes = lead_in(p, "B")
        b_notes[0]["pitch"] = 50
        a_notes = lead_in(p, "A")
        a_notes[3]["dur"] = a_notes[4]["start"] - a_notes[3]["start"] + 0.5
        a_notes[4]["pitch"] = 77
        codes = {i["code"] for i in validate(p)}
        self.assertTrue({"out_of_range", "out_of_scale", "monophonic_overlap"} <= codes)
        self.assert_clean(apply_revision(p, [{"type": "fix_issues"}]))

    def test_direct_fix_issues_does_not_touch_input_or_revision(self):
        draft = compose("rock", draft=True)
        self.assertTrue(validate(draft))
        before = copy.deepcopy(draft)
        fixed = fix_issues(draft)
        self.assertEqual(draft, before)
        self.assert_clean(fixed)
        self.assertEqual(fixed["revision"], {"count": 0, "history": []})
        self.assertEqual(fixed["motif"], draft["motif"])


class TestBpmAndEnergy(ReviseBase):
    def test_set_bpm(self):
        p = self.base
        q = apply_revision(p, [{"type": "set_bpm", "value": 100}])
        self.assertEqual(q["bpm"], 100)
        self.assertAlmostEqual(q["duration_seconds"], round(q["total_beats"] * 60 / 100, 2), places=2)
        self.assertEqual(q["tracks"], p["tracks"], "set_bpm 不应重写音符")
        self.assertEqual(q["form"], p["form"])
        self.assertIn("100 BPM", q["suno"]["style_prompt"])
        self.assert_clean(q)
        self.assert_counts(q, 1, 1)
        self.assertEqual(q["revision"]["history"][0]["actions"], [{"type": "set_bpm", "value": 100}])
        self.assertIn("100", q["revision"]["history"][0]["summary"])
        self.assertEqual(p["bpm"], 96, "入参不变")
        # 边界值可用；非法值抛中文 ValueError
        for value, expected in ((50, 50), (180, 180), (120, 120)):
            r = apply_revision(p, [{"type": "set_bpm", "value": value}])
            self.assertEqual(r["bpm"], expected)
            self.assert_clean(r)
        for bad in (49, 181, 0, -10, "快", 100.5, None, True):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    apply_revision(p, [{"type": "set_bpm", "value": bad}])
        # 确定性
        self.assertEqual(strip_meta(apply_revision(p, [{"type": "set_bpm", "value": 100}])),
                         strip_meta(apply_revision(p, [{"type": "set_bpm", "value": 100}])))

    def test_set_energy_visible_and_isolated(self):
        for sid in STYLE_ORDER:
            with self.subTest(style=sid):
                p = compose(sid, draft=False)
                old_energy = sec(p, "B")["energy"]
                q = apply_revision(p, [{"type": "set_energy", "section": "B", "delta": 0.12}])
                new_energy = min(1.0, round(old_energy + 0.12, 4))
                self.assertAlmostEqual(sec(q, "B")["energy"], new_energy, places=4)
                for other in ("intro", "A", "A2", "A3", "outro"):
                    self.assertEqual(sec(q, other)["energy"], sec(p, other)["energy"], f"其它段能量不应变：{other}")
                self.assert_clean(q)
                self.assert_counts(q, 1, 1)
                self.assertIn("B 段", q["revision"]["history"][0]["summary"])
                # 关键：B 段主旋律音符/节奏真的变了（不是只改音量）
                ratio = changed_ratio(p, q, "B")
                self.assertGreaterEqual(ratio, 0.3, f"{sid} set_energy 后 B 段主旋律变化仅 {ratio:.2f}")
                self.assertNotEqual(lead_sig(p, "B"), lead_sig(q, "B"))
                # 其它段逐音符不变（所有轨道、含伴奏与鼓）
                self.assertTrue(others_equal(p, q, "B"), f"{sid} set_energy 改到了 B 段以外的音符")
                # 振作/安静都能用；A 段开头仍等于动机
                self.assertEqual(q["motif"], p["motif"])
                self.assertEqual(head_pairs(q, "A"), motif_pairs(q))
                self.assertEqual(q["form"][0]["bars"], 2)

    def test_set_energy_aliases_and_clamp(self):
        aliases = ["前奏", "A段", "A 段", "主歌", "第一段", "A′段", "A'段", "A2", "A2段",
                   "B段", "B 段", "副歌", "高潮", "桥段", "A″段", "A''段", "A3", "A3段", "尾奏"]
        for alias in aliases:
            with self.subTest(alias=alias):
                p = copy.deepcopy(self.base)
                target = engine.resolve_section_id(alias)
                q = apply_revision(p, [{"type": "set_energy", "section": alias, "delta": 0.02}])
                self.assertAlmostEqual(sec(q, target)["energy"], round(sec(p, target)["energy"] + 0.02, 4), places=4)
                for other in SECTION_ORDER:
                    if other != target:
                        self.assertEqual(sec(q, other)["energy"], sec(p, other)["energy"])
                self.assert_clean(q)
                self.assert_counts(q, 1, 1)
        # 标准 id 也可用
        for sid in SECTION_ORDER:
            q = apply_revision(self.base, [{"type": "set_energy", "section": sid, "delta": -0.02}])
            self.assertAlmostEqual(sec(q, sid)["energy"], round(sec(self.base, sid)["energy"] - 0.02, 4), places=4)
            self.assert_clean(q)
        # clamp 到 0.2–1.0
        q = apply_revision(self.base, [{"type": "set_energy", "section": "B", "delta": 0.35}])
        self.assertAlmostEqual(sec(q, "B")["energy"], 1.0, places=4)
        self.assert_clean(q)
        q = apply_revision(self.base, [{"type": "set_energy", "section": "outro", "delta": -0.35}])
        self.assertAlmostEqual(sec(q, "outro")["energy"], 0.2, places=4)
        self.assert_clean(q)
        # 已到顶再加热是安全 no-op（仍算一次用户动作）
        top = apply_revision(self.base, [{"type": "set_energy", "section": "B", "delta": 0.35}])
        again = apply_revision(top, [{"type": "set_energy", "section": "B", "delta": 0.35}])
        self.assertEqual(again["tracks"], top["tracks"])
        self.assert_counts(again, 2, 2)
        self.assert_clean(again)

    def test_set_energy_invalid(self):
        for action in (
            {"type": "set_energy", "section": "B", "delta": 0.4},
            {"type": "set_energy", "section": "B", "delta": -0.36},
            {"type": "set_energy", "section": "B", "delta": "strong"},
            {"type": "set_energy", "section": "B"},
            {"type": "set_energy", "section": "C", "delta": 0.1},
            {"type": "set_energy", "section": "不存在的段落", "delta": 0.1},
            {"type": "set_energy", "delta": 0.1},
        ):
            with self.subTest(action=action):
                with self.assertRaises(ValueError):
                    apply_revision(self.base, [action])

    def test_set_energy_repeat_is_deterministic(self):
        p = copy.deepcopy(self.base)
        a = apply_revision(p, [{"type": "set_energy", "section": "B", "delta": 0.12}])
        b = apply_revision(p, [{"type": "set_energy", "section": "B", "delta": 0.12}])
        self.assertEqual(strip_meta(a), strip_meta(b))
        # 先 set_energy 再 fix_issues：fix 不计数
        c = apply_revision(a, [{"type": "fix_issues"}])
        self.assert_counts(c, 1, 1)
        self.assert_clean(c)


class TestRegenerateSection(ReviseBase):
    def test_regenerate_section_visible_and_isolated(self):
        p = copy.deepcopy(self.base)
        for target in ("A", "A2", "A3", "B"):
            with self.subTest(target=target):
                q = apply_revision(p, [{"type": "regenerate_section", "section": target, "seed": 123}])
                self.assert_clean(q)
                self.assert_counts(q, 1, 1)
                self.assertTrue(others_equal(p, q, target), f"只应改 {target} 段")
                self.assertGreaterEqual(changed_ratio(p, q, target), 0.3,
                                        f"regenerate_section({target}) 后主旋律应有明显变化")
                self.assertEqual(head_pairs(q, "A"), motif_pairs(q), "A 段开头仍等于动机")
                self.assertEqual(head_pairs(q, "A3"), motif_pairs(q), "A″ 段开头仍等于动机")
                if target in ("A", "A3"):
                    self.assertEqual(q["motif"], p["motif"], "非 2 小节 A/A3 重新生成不改动机")
                self.assertEqual(q["form"], p["form"])
                self.assertEqual(q["tracks"][0]["role"], "lead")
                # 确定性
                q2 = apply_revision(p, [{"type": "regenerate_section", "section": target, "seed": 123}])
                self.assertEqual(strip_meta(q), strip_meta(q2))
                # 不同 seed 应得到不同旋律
                q3 = apply_revision(p, [{"type": "regenerate_section", "section": target, "seed": 456}])
                self.assertNotEqual(lead_sig(q, target), lead_sig(q3, target))

    def test_regenerate_section_without_seed_changes_each_time(self):
        p = copy.deepcopy(self.base)
        a = apply_revision(p, [{"type": "regenerate_section", "section": "B"}])
        b = apply_revision(a, [{"type": "regenerate_section", "section": "B"}])
        self.assertNotEqual(lead_sig(p, "B"), lead_sig(a, "B"))
        self.assertNotEqual(lead_sig(a, "B"), lead_sig(b, "B"), "连续重新生成应换新旋律")
        self.assert_clean(a)
        self.assert_clean(b)
        self.assert_counts(a, 1, 1)
        self.assert_counts(b, 2, 2)
        self.assertTrue(others_equal(a, b, "B"))

    def test_regenerate_section_compensates_short_2bar_sections(self):
        # 短歌里 2 小节的 A/A2/B/A3 段：重新生成也必须有可见变化
        checked = 0
        for sid in STYLE_ORDER:
            p = compose(sid, seed=3, duration_seconds=30, draft=False)
            for target in ("A", "A2", "A3", "B"):
                bars = sec(p, target)["bars"]
                if bars != 2:
                    continue
                checked += 1
                with self.subTest(style=sid, target=target):
                    q = apply_revision(p, [{"type": "regenerate_section", "section": target, "seed": 999}])
                    self.assert_clean(q)
                    self.assertTrue(others_equal(p, q, target))
                    self.assertNotEqual(lead_sig(p, target), lead_sig(q, target),
                                        f"{sid} 的 2 小节 {target} 段重新生成后应有变化")
                    self.assertTrue(head_pairs(q, "A") == motif_pairs(q))
                    if target == "A":
                        self.assertNotEqual(q["motif"], p["motif"], "2 小节 A 段即动机：重新生成时应一并换动机")
                        self.assertNotEqual(lead_sig(p, "A"), lead_sig(q, "A"))
                    else:
                        self.assertEqual(q["motif"], p["motif"], "重新生成其它段不应改动机")
                        self.assertEqual(head_pairs(q, "A"), motif_pairs(q))
        self.assertGreater(checked, 0, "短歌里应存在 2 小节的主段")

    def test_regenerate_intro_forces_motif_variation(self):
        # 凯尔特 60s 前奏原本只有竖琴：重新生成前奏时让主旋律以动机变体进入，保证有可见变化
        p = self.base
        self.assertFalse(lead_in(p, "intro"))
        q = apply_revision(p, [{"type": "regenerate_section", "section": "intro", "seed": 7}])
        self.assert_clean(q)
        self.assertTrue(lead_in(q, "intro"), "重新生成前奏后主旋律应进入")
        self.assertTrue(others_equal(p, q, "intro"))
        self.assert_counts(q, 1, 1)
        self.assertEqual(head_pairs(q, "A"), motif_pairs(q))
        self.assertEqual(q["motif"], p["motif"])
        # 1 小节前奏 / 有主旋律前奏的其它风格也能重新生成
        for sid, dur in (("baroque", 30), ("medieval", 45), ("rock", 60)):
            r = compose(sid, duration_seconds=dur, draft=False)
            r2 = apply_revision(r, [{"type": "regenerate_section", "section": "intro", "seed": 11}])
            self.assert_clean(r2)
            self.assertTrue(others_equal(r, r2, "intro"))
            self.assertNotEqual(
                [(n["start"], n["pitch"]) for t in r["tracks"] for n in t["notes"] if n["section"] == "intro"],
                [(n["start"], n["pitch"]) for t in r2["tracks"] for n in t["notes"] if n["section"] == "intro"],
                f"{sid} 重新生成前奏后应有变化",
            )

    def test_regenerate_section_invalid(self):
        for action in (
            {"type": "regenerate_section", "section": "C"},
            {"type": "regenerate_section", "section": "不存在"},
            {"type": "regenerate_section"},
            {"type": "regenerate_section", "section": "B", "seed": "abc"},
            {"type": "regenerate_section", "section": "B", "seed": 1.5},
        ):
            with self.subTest(action=action):
                with self.assertRaises(ValueError):
                    apply_revision(self.base, [action])
        # 别名可用
        q = apply_revision(self.base, [{"type": "regenerate_section", "section": "副歌", "seed": 5}])
        self.assertTrue(others_equal(self.base, q, "B"))
        self.assert_clean(q)


class TestRegenerateAllAndComplexity(ReviseBase):
    def test_regenerate_all(self):
        p = self.base
        q = apply_revision(p, [{"type": "regenerate_all", "seed": 77}])
        self.assert_clean(q)
        self.assert_counts(q, 1, 1)
        self.assertEqual(q["seed"], 77)
        self.assertIn("77", q["revision"]["history"][0]["summary"])
        # 保留：风格/乐器/速度/曲式/能量/标题/和弦/调性
        for key in ("style", "instruments", "bpm", "form", "chords", "key", "meter", "scale_notes",
                    "title", "title_options", "mood", "keywords", "cover", "suno", "complexity",
                    "target_duration"):
            self.assertEqual(q[key], p[key], f"regenerate_all 应保留 {key}")
        self.assertEqual([t["id"] for t in q["tracks"]], [t["id"] for t in p["tracks"]])
        self.assertEqual([t["instrument_id"] for t in q["tracks"]], [t["instrument_id"] for t in p["tracks"]])
        # 动机与所有音符重生成
        self.assertNotEqual(q["motif"], p["motif"])
        self.assertEqual(head_pairs(q, "A"), motif_pairs(q))
        self.assertEqual(head_pairs(q, "A3"), motif_pairs(q))
        self.assertNotEqual(lead_sig(p, "A"), lead_sig(q, "A"))
        self.assertNotEqual(lead_sig(p, "B"), lead_sig(q, "B"))
        self.assertNotEqual(
            [(n["start"], n["pitch"]) for t in p["tracks"] for n in t["notes"] if n["section"] == "B"],
            [(n["start"], n["pitch"]) for t in q["tracks"] for n in t["notes"] if n["section"] == "B"],
        )
        # 同一 seed 确定性
        q2 = apply_revision(p, [{"type": "regenerate_all", "seed": 77}])
        self.assertEqual(strip_meta(q), strip_meta(q2))
        # 不传 seed：确定性、且两次不同
        a = apply_revision(p, [{"type": "regenerate_all"}])
        b = apply_revision(p, [{"type": "regenerate_all"}])
        a2 = apply_revision(p, [{"type": "regenerate_all"}])
        self.assertEqual(strip_meta(a), strip_meta(a2))
        self.assertEqual(strip_meta(a), strip_meta(b), "同工程同动作应得到同一结果")
        self.assertEqual(a["seed"], b["seed"])
        self.assertNotEqual(a["seed"], p["seed"])
        c = apply_revision(a, [{"type": "regenerate_all"}])
        self.assertNotEqual(c["seed"], a["seed"], "基于不同 count 的再次 regenerate_all 应换新 seed")
        self.assert_clean(a)
        self.assert_clean(b)
        self.assert_clean(c)

    def test_regenerate_all_clears_draft_warnings(self):
        draft = compose("pop", draft=True)
        self.assertTrue(validate(draft))
        q = apply_revision(draft, [{"type": "regenerate_all", "seed": 5}])
        self.assert_clean(q)
        self.assert_counts(q, 1, 1)
        self.assertEqual(head_pairs(q, "A"), motif_pairs(q))
        # fix_issues 之后 count 不变
        r = apply_revision(q, [{"type": "fix_issues"}])
        self.assert_clean(r)
        self.assert_counts(r, 1, 1)

    def test_regenerate_all_recovers_from_empty_track_and_section(self):
        # 删掉一个和声轨的全部音符 → empty_track error → regenerate_all 应补回
        p = copy.deepcopy(self.base)
        p["tracks"][1]["notes"] = []
        self.assertIn("empty_track", {i["code"] for i in validate(p)})
        q = apply_revision(p, [{"type": "regenerate_all", "seed": 9}])
        self.assert_clean(q)
        self.assertTrue(all(t["notes"] for t in q["tracks"]))
        # 清空前奏所有音符 → empty_section error → regenerate_all 应让主旋律补上
        p = copy.deepcopy(self.base)
        for t in p["tracks"]:
            t["notes"] = [n for n in t["notes"] if n["section"] != "intro"]
        self.assertIn("empty_section", {i["code"] for i in validate(p)})
        q = apply_revision(p, [{"type": "regenerate_all", "seed": 9}])
        self.assert_clean(q)
        self.assertTrue([n for t in q["tracks"] for n in t["notes"] if n["section"] == "intro"])

    def test_set_complexity(self):
        p = self.base
        q = apply_revision(p, [{"type": "set_complexity", "value": "simple"}])
        self.assert_clean(q)
        self.assert_counts(q, 1, 1)
        self.assertEqual(q["complexity"], "simple")
        for key in ("style", "instruments", "bpm", "form", "chords", "key", "meter", "title", "mood", "seed", "keywords"):
            self.assertEqual(q[key], p[key], f"set_complexity 应保留 {key}")
        self.assertEqual([(s["id"], s["bars"], s["energy"]) for s in q["form"]],
                         [(s["id"], s["bars"], s["energy"]) for s in p["form"]])
        self.assertNotEqual(q["motif"], p["motif"], "复杂度变化应重写动机")
        self.assertEqual(head_pairs(q, "A"), motif_pairs(q))
        self.assertEqual(head_pairs(q, "A3"), motif_pairs(q))
        self.assertNotEqual([(n["start"], n["pitch"]) for n in lead(p)["notes"]],
                            [(n["start"], n["pitch"]) for n in lead(q)["notes"]])
        # 简单版更稀疏：总音符数应更少（至少 lead 不应更密）
        self.assertLessEqual(len(lead(q)["notes"]), len(lead(p)["notes"]))
        # 换回标准：能恢复原来的动机与干净校验
        r = apply_revision(q, [{"type": "set_complexity", "value": "standard"}])
        self.assert_clean(r)
        self.assert_counts(r, 2, 2)
        self.assertEqual(r["complexity"], "standard")
        self.assertEqual(r["motif"], p["motif"])
        self.assertEqual(head_pairs(r, "A"), motif_pairs(r))
        # 同值 no-op
        s = apply_revision(p, [{"type": "set_complexity", "value": "standard"}])
        self.assertEqual(s["tracks"], p["tracks"])
        self.assert_counts(s, 1, 1)
        self.assert_clean(s)
        # 非法值
        for bad in ("expert", "", 123, None):
            with self.assertRaises(ValueError):
                apply_revision(p, [{"type": "set_complexity", "value": bad}])
        # 确定性
        q2 = apply_revision(p, [{"type": "set_complexity", "value": "simple"}])
        self.assertEqual(strip_meta(q), strip_meta(q2))


class TestInstrumentActions(ReviseBase):
    def test_add_instrument(self):
        p = self.base
        q = apply_revision(p, [{"type": "add_instrument", "instrument_id": "fiddle"}])
        self.assert_clean(q)
        self.assert_counts(q, 1, 1)
        self.assertEqual([e["id"] for e in q["instruments"]], ["tin_whistle", "harp", "bodhran", "fiddle"])
        self.assertEqual(q["instruments"][-1]["role"], "harmony")
        self.assertEqual(q["tracks"][-1]["id"], "harmony_fiddle")
        self.assertEqual(q["tracks"][-1]["role"], "harmony")
        self.assertTrue(q["tracks"][-1]["notes"])
        self.assertEqual({n["section"] for n in q["tracks"][-1]["notes"]}, set(SECTION_ORDER))
        self.assertTrue(tracks_unchanged_except(p, q, {"harmony_fiddle"}), "已选乐器/轨应保持不变")
        self.assertEqual(lead(q)["id"], "lead_tin_whistle")
        self.assertEqual(q["motif"], p["motif"])
        self.assertEqual(head_pairs(q, "A"), motif_pairs(q))
        self.assertIn("fiddle", q["keywords"])
        self.assertIn("加入", q["revision"]["history"][0]["summary"])
        # 再添加同一样乐器 → no-op（但计数 +1、history 写明）
        r = apply_revision(q, [{"type": "add_instrument", "instrument_id": "fiddle"}])
        self.assertEqual(r["tracks"], q["tracks"])
        self.assertEqual(r["instruments"], q["instruments"])
        self.assert_counts(r, 2, 2)
        self.assertIn("已在编制中", r["revision"]["history"][-1]["summary"])
        self.assert_clean(r)
        # 加低音乐器 → bass 轨
        b = apply_revision(p, [{"type": "add_instrument", "instrument_id": "cello"}])
        self.assertEqual(b["tracks"][-1]["id"], "bass_cello")
        self.assertEqual(b["tracks"][-1]["role"], "bass")
        self.assertEqual(b["instruments"][-1]["role"], "bass")
        self.assertTrue(b["tracks"][-1]["notes"])
        self.assert_clean(b)
        # 加只擅长 lead 的长笛 → 作为对位（harmony）轨
        f = apply_revision(p, [{"type": "add_instrument", "instrument_id": "flute"}])
        self.assertEqual(f["tracks"][-1]["id"], "harmony_flute")
        self.assertEqual(f["tracks"][-1]["role"], "harmony")
        self.assert_clean(f)
        # 加木吉他 → strum 伴奏
        g = apply_revision(p, [{"type": "add_instrument", "instrument_id": "acoustic_guitar"}])
        self.assertEqual(g["tracks"][-1]["id"], "harmony_acoustic_guitar")
        self.assert_clean(g)
        # 非法：未知 / 不属于该风格
        for iid, word in (("kazoo", "未知乐器"), ("guzheng", "不能用于"), ("timpani", "不能用于")):
            with self.subTest(iid=iid):
                with self.assertRaises(ValueError) as ctx:
                    apply_revision(p, [{"type": "add_instrument", "instrument_id": iid}])
                self.assertIn(word, str(ctx.exception))
        with self.assertRaises(ValueError):
            apply_revision(p, [{"type": "add_instrument"}])
        # 其它风格：巴洛克加定音鼓 → 只在 B/A3 演奏；流行加弦乐铺底；融合加古筝
        bar = compose("baroque", draft=False)
        t = apply_revision(bar, [{"type": "add_instrument", "instrument_id": "timpani"}])
        timp = t["tracks"][-1]
        self.assertEqual(timp["id"], "rhythm_timpani")
        self.assertEqual({n["section"] for n in timp["notes"]}, {"B", "A3"})
        self.assert_clean(t)
        pop = apply_revision(compose("pop", draft=False), [{"type": "add_instrument", "instrument_id": "strings"}])
        self.assertEqual(pop["tracks"][-1]["id"], "harmony_strings")
        self.assertEqual(pop["tracks"][-1]["role"], "harmony")
        self.assert_clean(pop)
        fus = apply_revision(compose("fusion", draft=False), [{"type": "add_instrument", "instrument_id": "guzheng"}])
        self.assertEqual(fus["tracks"][-1]["id"], "harmony_guzheng")
        self.assertTrue(fus["tracks"][-1]["notes"])
        self.assert_clean(fus)
        # 加乐器后主旋律仍只有一个 lead、A 开头仍等于动机
        for name, res in (("celtic", q), ("baroque", t), ("pop", pop), ("fusion", fus)):
            leads = [tr for tr in res["tracks"] if tr["role"] == "lead"]
            self.assertEqual(len(leads), 1)
            self.assertEqual(leads[0]["id"], res["tracks"][0]["id"])
        self.assertEqual(head_pairs(t, "A"), motif_pairs(t))
        self.assertEqual(head_pairs(fus, "A"), motif_pairs(fus))

    def test_remove_instrument(self):
        p = self.base
        # 移除鼓：所有段仍被竖琴/主旋律覆盖
        q = apply_revision(p, [{"type": "remove_instrument", "instrument_id": "bodhran"}])
        self.assert_clean(q)
        self.assert_counts(q, 1, 1)
        self.assertEqual([t["id"] for t in q["tracks"]], ["lead_tin_whistle", "harmony_harp"])
        self.assertEqual([e["id"] for e in q["instruments"]], ["tin_whistle", "harp"])
        self.assertTrue(tracks_unchanged_except(p, q, {"rhythm_bodhran"}))
        self.assertIn("移除", q["revision"]["history"][0]["summary"])
        # 移除唯一和声轨：前奏/尾奏由主旋律补上，不能出现空段
        r = apply_revision(p, [{"type": "remove_instrument", "instrument_id": "harp"}])
        self.assert_clean(r)
        self.assertEqual([t["id"] for t in r["tracks"]], ["lead_tin_whistle", "rhythm_bodhran"])
        self.assertTrue(lead_in(r, "intro"), "前奏不能空：主旋律应补上前奏片段")
        self.assertIn("前奏", r["revision"]["history"][0]["summary"])
        self.assertEqual([n for n in lead(p)["notes"] if n["section"] in ("A", "A2", "B", "A3", "outro")],
                         [n for n in lead(r)["notes"] if n["section"] in ("A", "A2", "B", "A3", "outro")])
        # 只影响被移除乐器；其它轨保持不变
        self.assertEqual(track_by_id(p, "rhythm_bodhran")["notes"], track_by_id(r, "rhythm_bodhran")["notes"])
        # 重复移除不存在的乐器 → no-op
        s = apply_revision(p, [{"type": "remove_instrument", "instrument_id": "cello"}])
        self.assertEqual(s["tracks"], p["tracks"])
        self.assertEqual(s["instruments"], p["instruments"])
        self.assert_counts(s, 1, 1)
        self.assertIn("没有", s["revision"]["history"][0]["summary"])
        self.assert_clean(s)
        # 移除主旋律乐器 → ValueError
        with self.assertRaises(ValueError) as ctx:
            apply_revision(p, [{"type": "remove_instrument", "instrument_id": "tin_whistle"}])
        self.assertIn("主旋律", str(ctx.exception))
        self.assertIn("replace_lead", str(ctx.exception))
        # 巴洛克移除大提琴（低音）；全部段仍被和声/主旋律覆盖
        bar = compose("baroque", draft=False)
        b = apply_revision(bar, [{"type": "remove_instrument", "instrument_id": "cello"}])
        self.assert_clean(b)
        self.assertEqual([t["id"] for t in b["tracks"]], ["lead_flute", "harmony_harpsichord"])
        self.assertTrue(tracks_unchanged_except(bar, b, {"bass_cello"}))

    def test_replace_instrument(self):
        p = self.base
        # 和声轨：竖琴 → 木吉他（扫弦）
        q = apply_revision(p, [{"type": "replace_instrument", "from": "harp", "to": "acoustic_guitar"}])
        self.assert_clean(q)
        self.assert_counts(q, 1, 1)
        self.assertEqual([t["id"] for t in q["tracks"]],
                         ["lead_tin_whistle", "harmony_acoustic_guitar", "rhythm_bodhran"])
        self.assertEqual([e["id"] for e in q["instruments"]], ["tin_whistle", "acoustic_guitar", "bodhran"])
        self.assertEqual(q["tracks"][1]["role"], "harmony")
        self.assertTrue(q["tracks"][1]["notes"])
        self.assertTrue(tracks_unchanged_except(p, q, {"harmony_harp"}))
        self.assertEqual(q["motif"], p["motif"])
        self.assertEqual(head_pairs(q, "A"), motif_pairs(q))
        self.assertIn("acoustic guitar", q["keywords"])
        # 和声轨：竖琴 → 小提琴（对位）
        f = apply_revision(p, [{"type": "replace_instrument", "from": "harp", "to": "fiddle"}])
        self.assertEqual(f["tracks"][1]["id"], "harmony_fiddle")
        self.assertEqual(f["tracks"][1]["role"], "harmony")
        self.assertTrue(f["tracks"][1]["notes"])
        self.assert_clean(f)
        # 和声轨 → 只擅长 lead 的长笛：作为对位仍可（harmony 兼容 lead 能力）
        fl = apply_revision(p, [{"type": "replace_instrument", "from": "harp", "to": "flute"}])
        self.assertEqual(fl["tracks"][1]["id"], "harmony_flute")
        self.assert_clean(fl)
        # 替换主旋律乐器（tin_whistle → fiddle）：重写动机与 lead，其余轨不变
        l = apply_revision(p, [{"type": "replace_instrument", "from": "tin_whistle", "to": "fiddle"}])
        self.assert_clean(l)
        self.assertEqual([t["id"] for t in l["tracks"]], ["lead_fiddle", "harmony_harp", "rhythm_bodhran"])
        self.assertEqual([e["id"] for e in l["instruments"]], ["fiddle", "harp", "bodhran"])
        self.assertTrue(tracks_unchanged_except(p, l, {"lead_tin_whistle"}))
        self.assertNotEqual(l["motif"], p["motif"])
        self.assertEqual(head_pairs(l, "A"), motif_pairs(l))
        self.assertEqual(head_pairs(l, "A3"), motif_pairs(l))
        lo, hi = self.instruments["fiddle"]["range"]
        self.assertTrue(all(lo <= n["pitch"] <= hi for n in l["motif"]["notes"]))
        self.assertIn("主旋律", l["revision"]["history"][0]["summary"])
        # 摇滚：电吉他（lead + 自伴奏和声）→ 合成器主音，两条轨都替换、角色保留
        rock = compose("rock", draft=False)
        r = apply_revision(rock, [{"type": "replace_instrument", "from": "electric_guitar", "to": "synth_lead"}])
        self.assert_clean(r)
        self.assertEqual([(t["role"], t["instrument_id"]) for t in r["tracks"]],
                         [("lead", "synth_lead"), ("bass", "bass"), ("rhythm", "drum_kit"), ("harmony", "synth_lead")])
        self.assertEqual([e["id"] for e in r["instruments"]], ["synth_lead", "bass", "drum_kit"])
        self.assertTrue(tracks_unchanged_except(rock, r, {"lead_electric_guitar", "harmony_electric_guitar"}))
        self.assertEqual(head_pairs(r, "A"), motif_pairs(r))
        # 错误：同一件 / to 已在编制 / from 不存在 / 不允许 / 角色不兼容
        cases = [
            ({"type": "replace_instrument", "from": "harp", "to": "harp"}, "同一件"),
            ({"type": "replace_instrument", "from": "harp", "to": "bodhran"}, "已在编制"),
            ({"type": "replace_instrument", "from": "cello", "to": "flute"}, "没有"),
            ({"type": "replace_instrument", "from": "harp", "to": "guzheng"}, "不能用于"),
            ({"type": "replace_instrument", "from": "harp", "to": "kazoo"}, "未知乐器"),
            ({"type": "replace_instrument", "from": "harp"}, "需要"),
            ({"type": "replace_instrument", "to": "flute"}, "需要"),
        ]
        for action, word in cases:
            with self.subTest(action=action):
                with self.assertRaises(ValueError) as ctx:
                    apply_revision(p, [action])
                self.assertIn(word, str(ctx.exception))
        # 角色不兼容：贝斯不能换成木吉他
        with self.assertRaises(ValueError) as ctx:
            apply_revision(compose("rock", draft=False),
                           [{"type": "replace_instrument", "from": "bass", "to": "acoustic_guitar"}])
        self.assertIn("低音", str(ctx.exception))
        # 确定性
        q2 = apply_revision(p, [{"type": "replace_instrument", "from": "harp", "to": "acoustic_guitar"}])
        self.assertEqual(strip_meta(q), strip_meta(q2))
        # 替换后再 fix → 仍干净、不计数
        fx = apply_revision(q, [{"type": "fix_issues"}])
        self.assert_clean(fx)
        self.assert_counts(fx, 1, 1)

    def test_replace_lead(self):
        p = self.base
        q = apply_revision(p, [{"type": "replace_lead", "instrument_id": "fiddle"}])
        self.assert_clean(q)
        self.assert_counts(q, 1, 1)
        self.assertEqual([t["id"] for t in q["tracks"]], ["lead_fiddle", "harmony_harp", "rhythm_bodhran"])
        self.assertEqual(q["tracks"][0]["role"], "lead")
        self.assertEqual([e["id"] for e in q["instruments"]], ["fiddle", "harp", "bodhran"])
        self.assertEqual([e["role"] for e in q["instruments"]], ["lead", "harmony", "rhythm"])
        self.assertNotIn("tin_whistle", [e["id"] for e in q["instruments"]])
        self.assertTrue(tracks_unchanged_except(p, q, {"lead_tin_whistle"}))
        self.assertNotEqual(q["motif"], p["motif"])
        self.assertEqual(head_pairs(q, "A"), motif_pairs(q))
        self.assertEqual(head_pairs(q, "A3"), motif_pairs(q))
        self.assertEqual(q["motif"]["notes"][0]["pitch"], q["motif"]["notes"][0]["pitch"])
        lo, hi = self.instruments["fiddle"]["range"]
        self.assertTrue(all(lo <= n["pitch"] <= hi for n in q["motif"]["notes"]))
        self.assertAlmostEqual(sum(n["beats"] for n in q["motif"]["notes"]), 2 * meter_beats_per_bar(q["meter"]), places=6)
        self.assertIn("主旋律由", q["revision"]["history"][0]["summary"])
        self.assertIn("小提琴", q["revision"]["history"][0]["summary"])
        # 目标已是和声乐器（竖琴）：把竖琴提为主旋律，原主旋律（只擅长 lead）退出编制
        h = apply_revision(p, [{"type": "replace_lead", "instrument_id": "harp"}])
        self.assert_clean(h)
        self.assertEqual([t["id"] for t in h["tracks"]], ["lead_harp", "rhythm_bodhran", "harmony_harp"])
        self.assertEqual([e["id"] for e in h["instruments"]], ["harp", "bodhran"])
        self.assertEqual(h["tracks"][0]["role"], "lead")
        self.assertEqual(track_by_id(p, "rhythm_bodhran")["notes"], track_by_id(h, "rhythm_bodhran")["notes"])
        self.assertEqual(head_pairs(h, "A"), motif_pairs(h))
        # 目标只擅长 lead（长笛）：原主旋律退出；竖琴和声保留
        f = apply_revision(p, [{"type": "replace_lead", "instrument_id": "flute"}])
        self.assert_clean(f)
        self.assertEqual([t["id"] for t in f["tracks"]], ["lead_flute", "harmony_harp", "rhythm_bodhran"])
        self.assertEqual(track_by_id(p, "harmony_harp")["notes"], track_by_id(f, "harmony_harp")["notes"])
        self.assertEqual(head_pairs(f, "A"), motif_pairs(f))
        # 独奏小提琴（lead + 自和声）换成竖琴：原小提琴和声保留为和声；不重复加自和声
        solo = compose("celtic", instruments=["fiddle"], seed=5, duration_seconds=30, draft=False)
        self.assertEqual([t["id"] for t in solo["tracks"]], ["lead_fiddle", "harmony_fiddle"])
        s = apply_revision(solo, [{"type": "replace_lead", "instrument_id": "harp"}])
        self.assert_clean(s)
        self.assertEqual([(t["role"], t["instrument_id"]) for t in s["tracks"]],
                         [("lead", "harp"), ("harmony", "fiddle")])
        self.assertEqual([e["id"] for e in s["instruments"]], ["harp", "fiddle"])
        self.assertTrue(s["tracks"][0]["notes"] and s["tracks"][1]["notes"])
        # 换成同一件主旋律 → no-op
        same = apply_revision(p, [{"type": "replace_lead", "instrument_id": "tin_whistle"}])
        self.assertEqual(same["tracks"], p["tracks"])
        self.assert_counts(same, 1, 1)
        self.assertIn("已经", same["revision"]["history"][0]["summary"])
        self.assert_clean(same)
        # 错误：没有 lead 能力 / 不在风格允许列表 / 未知 / 空
        for iid, word in (("bodhran", "不能担任主旋律"), ("guzheng", "不能用于"), ("kazoo", "未知乐器"), (None, "需要")):
            with self.subTest(iid=iid):
                with self.assertRaises(ValueError) as ctx:
                    apply_revision(p, [{"type": "replace_lead", "instrument_id": iid}])
                if word:
                    self.assertIn(word, str(ctx.exception))
        # 确定性
        q2 = apply_revision(p, [{"type": "replace_lead", "instrument_id": "fiddle"}])
        self.assertEqual(strip_meta(q), strip_meta(q2))
        # 摇滚换主音为合成器：旧主音（电吉他）的节奏和声轨保留为普通和声轨（只换 lead，其余轨不变）
        rock = compose("rock", draft=False)
        r = apply_revision(rock, [{"type": "replace_lead", "instrument_id": "synth_lead"}])
        self.assert_clean(r)
        self.assertEqual([(t["role"], t["instrument_id"]) for t in r["tracks"]],
                         [("lead", "synth_lead"), ("bass", "bass"), ("rhythm", "drum_kit"), ("harmony", "electric_guitar")])
        self.assertEqual([e["id"] for e in r["instruments"]], ["synth_lead", "electric_guitar", "bass", "drum_kit"])
        self.assertTrue(tracks_unchanged_except(rock, r, {"lead_electric_guitar"}),
                        "replace_lead 只应替换主旋律轨，原电吉他和声轨与节奏/低音保持不变")
        self.assertEqual(head_pairs(r, "A"), motif_pairs(r))
        self.assertNotIn("lead_electric_guitar", [t["id"] for t in r["tracks"]])


class TestTextActions(ReviseBase):
    def test_set_mood(self):
        p = compose("rock", draft=False)
        q = apply_revision(p, [{"type": "set_mood", "value": "神秘、梦幻"}])
        self.assert_clean(q)
        self.assert_counts(q, 1, 1)
        self.assertEqual(q["mood"], "神秘、梦幻")
        self.assertEqual(q["tracks"], p["tracks"], "set_mood 不应重写音符")
        for k in ("mysterious", "dreamy"):
            self.assertIn(k, q["keywords"])
        self.assertNotIn("passionate", q["keywords"])
        self.assertIn("mysterious", q["cover"]["prompt"])
        self.assertIn("dreamy", q["cover"]["prompt"])
        self.assertIn("mysterious", q["suno"]["style_prompt"])
        self.assertTrue(q["cover"]["tagline"].startswith("神秘、梦幻。"))
        self.assertEqual(q["cover"]["tagline"], "神秘、梦幻。" + get_style("rock")["tagline"])
        self.assertEqual(q["title"], p["title"])
        self.assertEqual(q["motif"], p["motif"])
        self.assertEqual(q["form"], p["form"])
        for bad in ("", "   ", None, 123):
            with self.assertRaises(ValueError):
                apply_revision(p, [{"type": "set_mood", "value": bad}])
        # 确定性 + 与默认 mood 不同
        q2 = apply_revision(p, [{"type": "set_mood", "value": "神秘、梦幻"}])
        self.assertEqual(strip_meta(q), strip_meta(q2))

    def test_set_title(self):
        p = self.base
        q = apply_revision(p, [{"type": "set_title", "value": "我的新歌"}])
        self.assert_clean(q)
        self.assert_counts(q, 1, 1)
        self.assertEqual(q["title"], "我的新歌")
        self.assertEqual(q["title_options"][0], "我的新歌")
        self.assertIn("我的新歌", q["cover"]["prompt"])
        self.assertIn("我的新歌", q["title_options"])
        self.assertEqual(q["title_options"][0], q["title"])
        self.assertEqual(q["tracks"], p["tracks"], "set_title 不应重写音符")
        self.assertEqual(q["motif"], p["motif"])
        self.assertIn("我的新歌", q["revision"]["history"][0]["summary"])
        # 再设回原题：选项不重复、首项同步
        r = apply_revision(q, [{"type": "set_title", "value": q["title_options"][1]}])
        self.assertEqual(r["title"], r["title_options"][0])
        self.assertEqual(len(r["title_options"]), len(set(r["title_options"])))
        self.assertIn(r["title"], r["cover"]["prompt"])
        self.assert_clean(r)
        for bad in ("", "  ", None):
            with self.assertRaises(ValueError):
                apply_revision(p, [{"type": "set_title", "value": bad}])
        q2 = apply_revision(p, [{"type": "set_title", "value": "我的新歌"}])
        self.assertEqual(strip_meta(q), strip_meta(q2))

    def test_new_title(self):
        p = self.base
        cur = p
        titles = [p["title"]]
        for _ in range(6):
            nxt = apply_revision(cur, [{"type": "new_title"}])
            self.assert_clean(nxt)
            self.assertEqual(nxt["tracks"], p["tracks"], "new_title 不应重写音符")
            self.assertEqual(nxt["title"], nxt["title_options"][0])
            self.assertIn(nxt["title"], nxt["cover"]["prompt"])
            self.assertNotEqual(nxt["title"], cur["title"])
            self.assertEqual(nxt["title_options"][0], nxt["title"])
            self.assertEqual(len(nxt["title_options"]), len(set(nxt["title_options"])))
            self.assertGreaterEqual(len(nxt["title_options"]), 3)
            titles.append(nxt["title"])
            cur = nxt
        self.assertEqual(len(set(titles)), len(titles), "连续换标题应经过不同标题（含标题池兜底）")
        self.assertGreaterEqual(len(titles), 4)
        self.assertEqual(cur["revision"]["count"], 6)
        self.assertEqual(len(cur["revision"]["history"]), 6)
        self.assertIn("标题换成", cur["revision"]["history"][-1]["summary"])

    def test_set_mood_aliases_not_needed_but_unknown_section(self):
        # set_mood/set_title 不涉及段落；这里只确认组合动作中字段互不干扰
        a = apply_revision(self.base, [{"type": "set_mood", "value": "神秘"}, {"type": "set_title", "value": "夜航"}])
        self.assert_clean(a)
        self.assertEqual(a["mood"], "神秘")
        self.assertEqual(a["title"], "夜航")
        self.assert_counts(a, 1, 1)
        self.assertIn("夜航", a["cover"]["prompt"])
        self.assertIn("mysterious", a["cover"]["prompt"])


class TestRevisionProtocol(ReviseBase):
    def test_multi_action_and_fix_not_counted(self):
        p = self.base
        q = apply_revision(p, [{"type": "set_bpm", "value": 100}, {"type": "set_mood", "value": "神秘、空灵"}])
        self.assert_clean(q)
        self.assert_counts(q, 1, 1)
        self.assertEqual(q["bpm"], 100)
        self.assertEqual(q["mood"], "神秘、空灵")
        self.assertEqual(len(q["revision"]["history"][0]["actions"]), 2)
        self.assertEqual(q["revision"]["history"][0]["actions"],
                         [{"type": "set_bpm", "value": 100}, {"type": "set_mood", "value": "神秘、空灵"}])
        self.assertIn("100 BPM", q["revision"]["history"][0]["summary"])
        self.assertIn("神秘、空灵", q["revision"]["history"][0]["summary"])
        # 一条指令里带 fix_issues + 多个实质动作：只 +1
        r = apply_revision(q, [
            {"type": "fix_issues"},
            {"type": "add_instrument", "instrument_id": "fiddle"},
            {"type": "set_energy", "section": "B", "delta": 0.1},
        ])
        self.assert_clean(r)
        self.assert_counts(r, 2, 2)
        self.assertEqual(r["bpm"], 100)
        self.assertIn("harmony_fiddle", [t["id"] for t in r["tracks"]])
        self.assertAlmostEqual(sec(r, "B")["energy"], min(1.0, round(sec(q, "B")["energy"] + 0.1, 4)), places=4)
        self.assertEqual(len(r["revision"]["history"][1]["actions"]), 3)
        self.assertTrue(leads := [t for t in r["tracks"] if t["role"] == "lead"])
        self.assertEqual(len(leads), 1)
        # 只带 fix_issues：不计数、不写 history（即便有 warning 可修）
        draft = compose("celtic", draft=True)
        self.assertTrue(validate(draft))
        d1 = apply_revision(draft, [{"type": "fix_issues"}])
        self.assert_clean(d1)
        self.assert_counts(d1, 0, 0)
        d2 = apply_revision(draft, [{"type": "fix_issues"}, {"type": "fix_issues"}])
        self.assert_clean(d2)
        self.assert_counts(d2, 0, 0)

    def test_invalid_actions(self):
        p = copy.deepcopy(self.base)
        bad_lists = [
            [], "set_bpm", [None], [{}], [{"type": ""}], [{"type": "explode"}],
            [{"type": "set_bpm", "value": 100}, {"type": "unknown_thing"}],
            [{"type": "add_instrument", "instrument_id": "kazoo"}],
            [{"type": "set_energy", "section": "Z", "delta": 0.1}],
        ]
        for actions in bad_lists:
            with self.subTest(actions=actions):
                with self.assertRaises(ValueError):
                    apply_revision(p, actions)
        # 失败的调用不能污染入参
        self.assertEqual(p, self.base)
        # 错误消息是中文且可读
        with self.assertRaises(ValueError) as ctx:
            apply_revision(p, [{"type": "explode"}])
        msg = str(ctx.exception)
        self.assertIn("不支持", msg)
        self.assertIn("explode", msg)
        with self.assertRaises(ValueError) as ctx:
            apply_revision(p, [{"type": "set_bpm", "value": 999}])
        self.assertIn("50–180", str(ctx.exception))

    def test_apply_revision_never_mutates_input(self):
        p = copy.deepcopy(self.base)
        before = copy.deepcopy(p)
        actions = [{"type": "set_energy", "section": "B", "delta": 0.1},
                   {"type": "add_instrument", "instrument_id": "fiddle"},
                   {"type": "set_bpm", "value": 100}]
        apply_revision(p, actions)
        self.assertEqual(p, before)
        # actions 本身也不应被改
        self.assertEqual(actions, [
            {"type": "set_energy", "section": "B", "delta": 0.1},
            {"type": "add_instrument", "instrument_id": "fiddle"},
            {"type": "set_bpm", "value": 100},
        ])

    def test_revision_determinism(self):
        p = copy.deepcopy(self.base)
        actions = [
            {"type": "set_energy", "section": "B", "delta": 0.12},
            {"type": "regenerate_section", "section": "B", "seed": 5},
            {"type": "add_instrument", "instrument_id": "fiddle"},
            {"type": "replace_instrument", "from": "harp", "to": "acoustic_guitar"},
            {"type": "set_bpm", "value": 100},
            {"type": "set_mood", "value": "神秘"},
            {"type": "set_title", "value": "测试"},
            {"type": "new_title"},
            {"type": "set_complexity", "value": "simple"},
            {"type": "replace_lead", "instrument_id": "flute"},
        ]
        a = apply_revision(p, actions)
        b = apply_revision(p, actions)
        self.assertEqual(strip_meta(a), strip_meta(b))
        self.assert_clean(a)
        self.assertEqual(a["revision"]["count"], 1)
        self.assertEqual(len(a["revision"]["history"]), 1)
        self.assertEqual(p, self.base)
        # 同样输入再跑一次，count 相同、结果相同（演示「同工程同 actions 结果一致」）
        c = apply_revision(p, actions)
        self.assertEqual(strip_meta(a), strip_meta(c))

    def test_revision_derived_fields_synced(self):
        p = self.base
        actions = [
            ({"type": "set_bpm", "value": 108}, "bpm"),
            ({"type": "set_mood", "value": "辽阔、神秘"}, "mood"),
            ({"type": "set_title", "value": "新标题"}, "title"),
            ({"type": "add_instrument", "instrument_id": "fiddle"}, "instrument"),
        ]
        cur = p
        for action, name in actions:
            nxt = apply_revision(cur, [action])
            self.assert_clean(nxt)
            self.assertAlmostEqual(nxt["duration_seconds"], round(nxt["total_beats"] * 60 / nxt["bpm"], 2), places=2)
            self.assertIn(f"{nxt['bpm']} BPM", nxt["suno"]["style_prompt"])
            self.assertIn(nxt["title"], nxt["cover"]["prompt"])
            for mk in engine.mood_keywords(nxt["mood"]):
                self.assertIn(mk, nxt["keywords"])
            self.assertEqual(nxt["cover"]["palette"], get_style(nxt["style"]["id"])["palette"])
            self.assertTrue(all(s["description"] for s in nxt["form"]))
            self.assertEqual(len(nxt["title_options"]), len(set(nxt["title_options"])))
            cur = nxt
        self.assertEqual(cur["revision"]["count"], 4)

    def test_agent_flow_draft_fix_then_revise(self):
        # 模拟本地规划器新歌流程：compose(draft) → validate 有 warning → fix → validate 空 → 用户修改
        draft = compose("celtic", draft=True)
        self.assertTrue(validate(draft))
        fixed = apply_revision(draft, [{"type": "fix_issues"}])
        self.assertEqual(validate(fixed), [])
        self.assert_counts(fixed, 0, 0)
        revised = apply_revision(fixed, [
            {"type": "set_energy", "section": "B", "delta": 0.1},
            {"type": "add_instrument", "instrument_id": "fiddle"},
        ])
        self.assert_clean(revised)
        self.assert_counts(revised, 1, 1)
        self.assertEqual(head_pairs(revised, "A"), motif_pairs(revised))
        self.assertIn("harmony_fiddle", [t["id"] for t in revised["tracks"]])
        # 加乐器不应改动原有轨；set_energy 只改 B 段 → 原有轨在 B 以外的音符保持不变
        revised_by_id = {t["id"]: t for t in revised["tracks"]}
        for t in fixed["tracks"]:
            self.assertIn(t["id"], revised_by_id)
            self.assertEqual(
                [n for n in t["notes"] if n["section"] != "B"],
                [n for n in revised_by_id[t["id"]]["notes"] if n["section"] != "B"],
                f"原有轨 {t['id']} 在 B 段以外不应变化",
            )
        # add 新轨不改变原有轨的其余段；fix 之后仍然干净
        again = apply_revision(revised, [{"type": "fix_issues"}])
        self.assert_clean(again)
        self.assert_counts(again, 1, 1)
        # 轨迹里能看到 A 段开头 == 动机
        self.assertEqual(head_pairs(again, "A"), motif_pairs(again))

    def test_section_alias_resolution(self):
        expected = {
            "前奏": "intro", "A段": "A", "A 段": "A", "主歌": "A", "第一段": "A",
            "A′段": "A2", "A'段": "A2", "A2": "A2", "A2段": "A2",
            "B段": "B", "B 段": "B", "副歌": "B", "高潮": "B", "桥段": "B",
            "A″段": "A3", "A''段": "A3", "A3": "A3", "A3段": "A3",
            "尾奏": "outro", "intro": "intro", "A": "A", "B": "B", "outro": "outro",
        }
        for alias, sid in expected.items():
            with self.subTest(alias=alias):
                self.assertEqual(engine.resolve_section_id(alias), sid)
        self.assertIsNone(engine.resolve_section_id("C"))
        self.assertIsNone(engine.resolve_section_id(""))


if __name__ == "__main__":
    unittest.main()
