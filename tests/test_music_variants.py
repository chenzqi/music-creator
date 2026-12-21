"""v1.2 多版本测试：make_variant_project（full / simple / accompaniment / no_drums）。

约定（docs/CONTRACT_V1_2.md §3.4）：
- 返回新的 project dict，不修改入参；
- full = 深拷贝；
- simple = 同 style/instruments/mood/target_duration/bpm/key/mode/meter/emotion_arc/title/seed
  重新 compose（complexity=simple、draft=True）后 fix_issues，validate 为空；
- accompaniment = 删除所有 role=="lead" 的轨道，其余轨（含鼓/低音/和声）原样保留、音符不动；
- no_drums = 删除所有 kind=="percussion" 及定音鼓轨，其余轨原样保留、音符不动；
- 非法 kind / 无法生成时抛中文 ValueError。
"""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent.knowledge import STYLE_ORDER, get_style
from music_agent.music import apply_revision, compose_song, make_variant_project, validate
from music_agent.music import engine
from music_agent.music.theory import meter_beats_per_bar
from music_agent.music.variants import VARIANT_KINDS, VARIANT_LABELS

SECTION_ORDER = ["intro", "A", "A2", "B", "A3", "outro"]
MAIN_SECTIONS = ["A", "A2", "B", "A3"]


def compose(style="rock", **kw):
    kw.setdefault("seed", 20261218)
    kw.setdefault("draft", False)
    return compose_song({"style_id": style, **kw})


def minus_meta(project):
    data = copy.deepcopy(project)
    for key in ("id", "created_at", "updated_at"):
        data.pop(key, None)
    return data


def lead_of(p):
    return next(t for t in p["tracks"] if t["role"] == "lead")


def section(p, sid):
    return next(s for s in p["form"] if s["id"] == sid)


def head_pairs(p, sid):
    sec = section(p, sid)
    bpb = meter_beats_per_bar(p["meter"])
    notes = sorted(
        [n for n in lead_of(p)["notes"] if n["section"] == sid and n["start"] < sec["start_beat"] + 2 * bpb - 1e-6],
        key=lambda n: n["start"],
    )
    return [(n["pitch"], round(n["dur"], 4)) for n in notes]


def motif_pairs(p):
    return [(n["pitch"], round(n["beats"], 4)) for n in p["motif"]["notes"]]


class VariantsBase(unittest.TestCase):
    def assert_common_clean(self, p):
        issues = validate(p)
        self.assertEqual(issues, [], f"validate 应为空，实际：{[(i['code'], i['message'][:40]) for i in issues[:4]]}")


class TestFullVariant(VariantsBase):
    def test_full_is_deepcopy(self):
        p = compose("rock")
        before = copy.deepcopy(p)
        v = make_variant_project(p, "full")
        self.assertIsNot(v, p)
        self.assertEqual(v, p)
        v["tracks"][0]["notes"].clear()
        v["form"][0]["energy"] = 0.01
        self.assertEqual(p, before, "修改 full 版本不应影响原 project")
        self.assertTrue(p["tracks"][0]["notes"])

    def test_full_aliases(self):
        p = compose("celtic")
        for alias in ("full", "完整版", "完整", "FULL", " full "):
            with self.subTest(alias=alias):
                v = make_variant_project(p, alias)
                self.assertIsNot(v, p)
                self.assertEqual(v, p)


class TestSimpleVariant(VariantsBase):
    def test_simple_all_styles(self):
        for sid in STYLE_ORDER:
            with self.subTest(style=sid):
                p = compose(sid)
                v = make_variant_project(p, "simple")
                self.assert_common_clean(v)
                style = get_style(sid)
                self.assertEqual(v["complexity"], "simple")
                self.assertEqual(v["style"]["id"], sid)
                # 同一套设定：风格/标题/种子/速度/调性/调式/拍号/情绪走向/时长/编制
                for key in ("title", "seed", "mood", "bpm", "key", "tonic", "mode", "key_display",
                            "scale_notes", "meter", "emotion_arc", "target_duration", "style",
                            "instruments", "chords"):
                    self.assertEqual(v[key], p[key], f"simple 应保留 {key}")
                self.assertEqual(v["complexity"], "simple")
                # 曲式相同（同 bpm/时长/拍号/风格 → 同一套小节配比）
                self.assertEqual([(s["id"], s["bars"], s["start_bar"], s["start_beat"], s["energy"]) for s in v["form"]],
                                 [(s["id"], s["bars"], s["start_bar"], s["start_beat"], s["energy"]) for s in p["form"]])
                self.assertEqual(v["total_beats"], p["total_beats"])
                self.assertEqual(v["duration_seconds"], p["duration_seconds"])
                # 轨道结构一致（同编制），但音符是重新生成的干净版本
                self.assertEqual([(t["id"], t["role"], t["instrument_id"], t["kind"]) for t in v["tracks"]],
                                 [(t["id"], t["role"], t["instrument_id"], t["kind"]) for t in p["tracks"]])
                self.assertNotEqual(v["id"], p["id"], "重新 compose 的 simple 版是独立工程")
                self.assertEqual(v["revision"], {"count": 0, "history": []})
                self.assertEqual(v["emotion_arc"], p["emotion_arc"])
                self.assertEqual(v["title_options"][0], v["title"])
                # 干净：强拍全部和弦音、A/A3 开头 == 动机、所有轨在每段有音符
                self.assertEqual(head_pairs(v, "A"), motif_pairs(v))
                self.assertEqual(head_pairs(v, "A3"), motif_pairs(v))
                for t in v["tracks"]:
                    self.assertTrue(t["notes"], f"{sid} 的 {t['id']} 没音符")
                for sid2 in SECTION_ORDER:
                    self.assertTrue([n for t in v["tracks"] for n in t["notes"] if n["section"] == sid2],
                                    f"{sid} 的 {sid2} 段为空")
                # 精简版的音符更少或相等（去掉了加花/复杂织体）
                self.assertLessEqual(len(lead_of(v)["notes"]), len(lead_of(p)["notes"]),
                                     f"{sid} simple 版主旋律应更精简")
                self.assertEqual({e["id"] for e in v["instruments"]}, {e["id"] for e in p["instruments"]})

    def test_simple_keeps_three_four_and_modal(self):
        cases = [
            ("baroque", {"meter": "3/4"}, "3/4", "baroque"),
            ("baroque", {"meter": "3/4", "mode": "dorian", "key": "D"}, "3/4", "baroque"),
            ("healing_piano", {"meter": "3/4"}, "3/4", "healing_piano"),
            ("pop_ballad", {"meter": "3/4", "emotion_arc": "calm_to_burst"}, "3/4", "pop_ballad"),
            ("lofi", {"key": "F#"}, "4/4", "lofi"),
            ("arabic", {}, "4/4", "arabic"),
            ("celtic", {"meter": "4/4"}, "4/4", "celtic"),
        ]
        for sid, params, meter, _ in cases:
            with self.subTest(style=sid, params=params):
                p = compose(sid, **params)
                self.assertEqual(p["meter"], meter)
                v = make_variant_project(p, "simple")
                self.assert_common_clean(v)
                self.assertEqual(v["meter"], p["meter"])
                self.assertEqual(v["key"], p["key"])
                self.assertEqual(v["mode"], p["mode"])
                self.assertEqual(v["tonic"], p["tonic"])
                self.assertEqual(v["emotion_arc"], p["emotion_arc"])
                self.assertEqual(v["bpm"], p["bpm"])
                self.assertEqual(v["complexity"], "simple")
                self.assertEqual([(s["id"], s["bars"], s["energy"]) for s in v["form"]],
                                 [(s["id"], s["bars"], s["energy"]) for s in p["form"]])
                self.assertEqual(head_pairs(v, "A"), motif_pairs(v))
                self.assertEqual(head_pairs(v, "A3"), motif_pairs(v))

    def test_simple_from_draft_project_is_clean(self):
        draft = compose_song({"style_id": "pop", "seed": 3})  # draft=True，带 warning
        self.assertTrue(validate(draft))
        v = make_variant_project(draft, "simple")
        self.assert_common_clean(v)
        self.assertEqual(v["revision"]["count"], 0)
        self.assertEqual(head_pairs(v, "A"), motif_pairs(v))

    def test_simple_is_deterministic_and_does_not_mutate(self):
        p = compose("guofeng")
        before = copy.deepcopy(p)
        a = make_variant_project(p, "simple")
        b = make_variant_project(p, "simple")
        self.assertEqual(minus_meta(a), minus_meta(b), "同一工程两次生成 simple 应结果一致（除 id/时间）")
        self.assertEqual(p, before, "make_variant_project 不应修改入参")
        self.assertNotEqual(a["id"], p["id"])

    def test_simple_song_meta(self):
        p = compose("rock", title="我的摇滚", mood="神秘、热血")
        v = make_variant_project(p, "simple")
        self.assertEqual(v["title"], "我的摇滚")
        self.assertEqual(v["title_options"][0], "我的摇滚")
        self.assertTrue(v["cover"]["tagline"].startswith("神秘、热血。"))
        self.assertEqual(v["mood"], "神秘、热血")
        self.assertEqual(v["keywords"], p["keywords"])
        self.assertEqual(v["cover"]["prompt"], p["cover"]["prompt"])
        self.assertEqual(v["suno"], p["suno"])
        self.assert_common_clean(v)


class TestAccompanimentVariant(VariantsBase):
    def test_accompaniment_removes_lead_only(self):
        for sid in ("rock", "celtic", "pop", "opera", "guofeng", "lofi", "britpop", "epic"):
            with self.subTest(style=sid):
                p = compose(sid)
                before = copy.deepcopy(p)
                v = make_variant_project(p, "accompaniment")
                self.assertEqual(p, before, "不应修改入参")
                self.assertIsNot(v, p)
                self.assertEqual(v["variant_kind"], "accompaniment")
                # 主旋律轨全部移除；其余轨（顺序、id、音符）原样保留
                self.assertTrue(all(t["role"] != "lead" for t in v["tracks"]))
                kept = [t for t in p["tracks"] if t["role"] != "lead"]
                self.assertEqual([(t["id"], t["role"], t["instrument_id"]) for t in v["tracks"]],
                                 [(t["id"], t["role"], t["instrument_id"]) for t in kept])
                self.assertEqual([t["notes"] for t in v["tracks"]], [t["notes"] for t in kept])
                self.assertTrue(any(t["kind"] == "percussion" or t["instrument_id"] == "timpani" for t in v["tracks"]),
                                "纯伴奏应保留鼓/打击乐（含定音鼓）")
                # 编制按剩余轨裁剪；曲式/速度/调性/和弦/时长/标题不变
                self.assertEqual({e["id"] for e in v["instruments"]}, {t["instrument_id"] for t in kept})
                self.assertTrue(set(e["id"] for e in v["instruments"]) <= {e["id"] for e in p["instruments"]})
                for key in ("form", "bpm", "key", "tonic", "mode", "meter", "chords", "duration_seconds",
                            "total_beats", "title", "title_options", "mood", "keywords", "cover", "suno",
                            "emotion_arc", "seed", "style"):
                    self.assertEqual(v[key], p[key], f"纯伴奏应保留 {key}")
                # 轨道 channel 重新排好（旋律轨 0..n-1、打击乐 9）
                melodic = [t for t in v["tracks"] if t["kind"] != "percussion"]
                self.assertEqual([t["channel"] for t in melodic], list(range(len(melodic))))
                self.assertTrue(all(t["channel"] == 9 for t in v["tracks"] if t["kind"] == "percussion"))
                # 音符和结构本身未动，唯一校验问题是缺主旋律（纯伴奏本就无 lead）
                self.assertEqual({i["code"] for i in validate(v)}, {"no_lead"})
                # 鼓组仍在演奏（音符非空）
                for t in v["tracks"]:
                    self.assertTrue(t["notes"], f"{sid} 纯伴奏的 {t['id']} 为空")

    def test_accompaniment_requires_other_tracks(self):
        # 只有主旋律轨（独奏、且乐器不能自伴奏）→ 无法生成纯伴奏
        solo = compose("medieval", instruments=["voice"], seed=5, duration_seconds=30)
        self.assertEqual([t["role"] for t in solo["tracks"]], ["lead"])
        with self.assertRaises(ValueError) as ctx:
            make_variant_project(solo, "accompaniment")
        self.assertIn("无法生成", str(ctx.exception))
        self.assertIn("主旋律", str(ctx.exception))
        # 有自伴奏的独奏（竖琴 → lead + harmony）可以生成纯伴奏
        solo2 = compose("celtic", instruments=["harp"], seed=5, duration_seconds=30)
        self.assertEqual([t["role"] for t in solo2["tracks"]], ["lead", "harmony"])
        v = make_variant_project(solo2, "accompaniment")
        self.assertEqual([t["role"] for t in v["tracks"]], ["harmony"])
        self.assertEqual(v["tracks"][0]["notes"], solo2["tracks"][1]["notes"])
        self.assertEqual([e["id"] for e in v["instruments"]], ["harp"])

    def test_accompaniment_aliases(self):
        p = compose("rock")
        for alias in ("accompaniment", "纯伴奏", "伴奏", "instrumental"):
            with self.subTest(alias=alias):
                v = make_variant_project(p, alias)
                self.assertTrue(all(t["role"] != "lead" for t in v["tracks"]))


class TestNoDrumsVariant(VariantsBase):
    def test_no_drums_removes_percussion_and_timpani(self):
        for sid in STYLE_ORDER:
            p = compose(sid)
            drums = [t for t in p["tracks"] if t["kind"] == "percussion" or t["instrument_id"] == "timpani"]
            if not drums:
                with self.subTest(style=sid):
                    with self.assertRaises(ValueError) as ctx:
                        make_variant_project(p, "no_drums")
                    self.assertIn("没有鼓", str(ctx.exception))
                continue
            with self.subTest(style=sid):
                before = copy.deepcopy(p)
                v = make_variant_project(p, "no_drums")
                self.assertEqual(p, before, "不应修改入参")
                self.assertEqual(v["variant_kind"], "no_drums")
                self.assertTrue(all(t["kind"] != "percussion" and t["instrument_id"] != "timpani" for t in v["tracks"]))
                kept = [t for t in p["tracks"] if t["kind"] != "percussion" and t["instrument_id"] != "timpani"]
                self.assertEqual([(t["id"], t["role"], t["instrument_id"]) for t in v["tracks"]],
                                 [(t["id"], t["role"], t["instrument_id"]) for t in kept])
                self.assertEqual([t["notes"] for t in v["tracks"]], [t["notes"] for t in kept])
                self.assertEqual({e["id"] for e in v["instruments"]}, {t["instrument_id"] for t in kept})
                self.assertTrue(set(e["id"] for e in v["instruments"]) <= {e["id"] for e in p["instruments"]})
                for key in ("form", "bpm", "key", "tonic", "mode", "meter", "chords", "duration_seconds",
                            "total_beats", "title", "mood", "keywords", "cover", "suno", "emotion_arc", "seed", "style"):
                    self.assertEqual(v[key], p[key], f"无鼓版应保留 {key}")
                # 无鼓版仍是完整可校验的作品（主旋律/和声/低音都在）
                self.assert_common_clean(v)
                self.assertEqual(head_pairs(v, "A"), motif_pairs(v))
                for sid2 in SECTION_ORDER:
                    self.assertTrue([n for t in v["tracks"] for n in t["notes"] if n["section"] == sid2],
                                    f"{sid} 无鼓版 {sid2} 段为空")
                # 自和声轨若与原主旋律同乐器，仍然保留（不是鼓）
                self.assertTrue(all(t["kind"] == "melodic" for t in v["tracks"]))
                self.assertTrue(all(t["channel"] != 9 for t in v["tracks"]))
                melodic = [t for t in v["tracks"] if t["kind"] != "percussion"]
                self.assertEqual([t["channel"] for t in melodic], list(range(len(melodic))))

    def test_no_drums_aliases_and_errors(self):
        p = compose("rock")
        for alias in ("no_drums", "无鼓版", "无鼓", "nodrums"):
            with self.subTest(alias=alias):
                v = make_variant_project(p, alias)
                self.assertEqual(v["variant_kind"], "no_drums")
                self.assertNotIn("rhythm_drum_kit", [t["id"] for t in v["tracks"]])
        # 没有鼓的风格 → 中文 ValueError
        for sid in ("ambient_electronic", "ink_ambient", "healing_piano", "baroque"):
            with self.subTest(style=sid):
                with self.assertRaises(ValueError) as ctx:
                    make_variant_project(compose(sid), "no_drums")
                msg = str(ctx.exception)
                self.assertIn("没有鼓", msg)
                self.assertIn("无鼓", msg)
        # 只有主旋律独奏（无鼓）→ 同样报没有鼓
        solo = compose("celtic", instruments=["tin_whistle"], seed=5, duration_seconds=30)
        with self.assertRaises(ValueError):
            make_variant_project(solo, "no_drums")


class TestVariantProtocol(VariantsBase):
    def test_kinds_and_labels(self):
        self.assertEqual(VARIANT_KINDS, ["full", "simple", "accompaniment", "no_drums"])
        self.assertEqual(VARIANT_LABELS, {"full": "完整版", "simple": "精简版", "accompaniment": "纯伴奏", "no_drums": "无鼓版"})

    def test_invalid_kind(self):
        p = compose("rock")
        for bad in ("x", "", "  ", None, 123, "remix", "acapella", ["simple"]):
            with self.subTest(kind=bad):
                with self.assertRaises(ValueError) as ctx:
                    make_variant_project(p, bad)
                self.assertIn("未知的版本类型", str(ctx.exception))
        with self.assertRaises(ValueError):
            make_variant_project("not a project", "full")
        with self.assertRaises(ValueError):
            make_variant_project(None, "full")

    def test_all_variants_do_not_mutate_input(self):
        p = compose("rock")
        before = copy.deepcopy(p)
        result = {k: make_variant_project(p, k) for k in VARIANT_KINDS}
        self.assertEqual(p, before)
        for kind, v in result.items():
            self.assertIsNot(v, p, kind)
            self.assertIsNot(v["tracks"], p["tracks"], kind)
        # simple 是独立新工程；其它版本保持同 id（同一首曲子的版本）
        self.assertNotEqual(result["simple"]["id"], p["id"])
        for kind in ("full", "accompaniment", "no_drums"):
            self.assertEqual(result[kind]["id"], p["id"])
        # 变体之间互不影响
        result["full"]["tracks"][0]["notes"].clear()
        self.assertTrue(p["tracks"][0]["notes"])
        self.assertTrue(result["accompaniment"]["tracks"])

    def test_variants_on_unusual_projects(self):
        # 3/4 + 多利亚 + 自定义标题 + 情绪走向：变体都应保留这些设定
        p = compose("baroque", meter="3/4", key="D", mode="dorian", emotion_arc="sad_to_relief",
                    title="三拍多利亚", seed=9)
        simple = make_variant_project(p, "simple")
        self.assert_common_clean(simple)
        self.assertEqual((simple["meter"], simple["key"], simple["mode"], simple["title"]), ("3/4", "D dorian", "dorian", "三拍多利亚"))
        self.assertEqual(simple["emotion_arc"], p["emotion_arc"])
        self.assertEqual([s["bars"] for s in simple["form"]], [s["bars"] for s in p["form"]])
        acc = make_variant_project(p, "accompaniment")
        self.assertEqual((acc["meter"], acc["key"], acc["bpm"], acc["title"]), ("3/4", "D dorian", p["bpm"], "三拍多利亚"))
        for t in acc["tracks"]:
            for n in t["notes"]:
                self.assertAlmostEqual((n["start"] * 2) % 1, 0.0, places=6)
        # 自定义编制（加/换过乐器的工程）也能生成 simple：用 project.instruments 重新 compose
        q = compose("celtic", instruments=["tin_whistle", "harp", "bodhran", "fiddle"], seed=4)
        q = apply_revision(q, [{"type": "set_bpm", "value": 100},
                               {"type": "regenerate_section", "section": "B", "seed": 3}])
        simple_q = make_variant_project(q, "simple")
        self.assert_common_clean(simple_q)
        self.assertEqual([e["id"] for e in simple_q["instruments"]], [e["id"] for e in q["instruments"]])
        self.assertEqual(simple_q["bpm"], 100)
        self.assertEqual(simple_q["meter"], q["meter"])

    def test_accompaniment_and_no_drums_are_deterministic(self):
        p = compose("rock")
        for kind in ("accompaniment", "no_drums"):
            with self.subTest(kind=kind):
                a = make_variant_project(p, kind)
                b = make_variant_project(p, kind)
                self.assertEqual(a, b, f"{kind} 应是确定性的")


if __name__ == "__main__":
    unittest.main()
