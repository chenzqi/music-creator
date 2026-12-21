"""简谱（score.py）与制作指南（guide.py）测试。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from test_audio_common import (
    D_MAJOR, make_dorian_project, make_project, make_three_four_project, melodic_track, tiny_project,
    without_lead, with_style, workspace,
)
from music_agent.audio import guide as guide_mod
from music_agent.audio import score as score_mod
from music_agent.audio.score import fmt_beats, jianpu_pitch, lead_bar_data, scale_info, token_text


class ScoreTest(unittest.TestCase):
    def test_score_contains_required_sections(self):
        project = make_project()
        with workspace() as tmp:
            rel = score_mod.write_score(project, tmp)
            self.assertEqual(rel, "score.md")
            text = (Path(tmp) / "score.md").read_text(encoding="utf-8")
        for needle in ["# 《雨落凯尔特》简谱与和弦", "曲式表", "简谱怎么读", "音名对照", "主旋律简谱",
                       "每段在做什么", "动机与节奏型", "和弦进行", "B 段说明", "1=D", "D 大调", "120 BPM",
                       "4/4", "前奏", "A 段", "A′ 段", "B 段", "A″ 段", "尾奏", "D 大三和弦", "Bm",
                       "雨后初晴", "轻快八分音符", "D5", "F#5", "B 段和弦进行"]:
            self.assertIn(needle, text, f"score.md 缺少：{needle}")
        self.assertGreater(len(text), 3500)

    def test_jianpu_pitch_mapping(self):
        info = scale_info(make_project())
        pcs, tonic = info["scale_pcs"], info["tonic_pc"]
        self.assertEqual(info["key_label"], "1=D")
        self.assertEqual(info["tonic_ref_midi"], 62)
        cases = {
            74: "1'", 76: "2'", 78: "3'", 79: "4'", 81: "5'", 83: "6'", 86: "1''",
            62: "1", 64: "2", 66: "3", 67: "4", 69: "5", 71: "6", 73: "7",
            61: "7,", 60: "#6,", 57: "5,", 50: "1,", 68: "#4", 72: "#6", 69: "5",
        }
        for pitch, expected in cases.items():
            self.assertEqual(jianpu_pitch(pitch, pcs, tonic), expected, f"MIDI {pitch}")

    def test_score_tokens_match_lead_track(self):
        project = make_project()
        with workspace() as tmp:
            score_mod.write_score(project, tmp)
            text = (Path(tmp) / "score.md").read_text(encoding="utf-8")
        data = lead_bar_data(project)
        self.assertTrue(data["available"])
        self.assertEqual(len(data["sections"]), 6)
        info = scale_info(project)
        lead = next(t for t in project["tracks"] if t["role"] == "lead")
        note_tokens = []
        for sec in data["sections"]:
            self.assertEqual(sec["n_bars"], 1)
            for bar in sec["bars"]:
                total = sum(t["beats"] for t in bar["tokens"])
                self.assertAlmostEqual(total, 4.0, places=5, msg=f"bar {bar['bar']} 拍数之和")
                cell = " ".join(token_text(t, info["scale_pcs"], info["tonic_pc"]) for t in bar["tokens"])
                self.assertIn(cell, text, f"score.md 里找不到第 {bar['bar'] + 1} 小节的简谱单元格：{cell}")
                name_cell = " ".join(score_mod.token_note_name(t) for t in bar["tokens"])
                self.assertIn(name_cell, text)
                note_tokens.extend(t for t in bar["tokens"] if t["kind"] == "note")
        self.assertEqual(len(note_tokens), len(lead["notes"]))
        # 逐音对应：按顺序 pitch 应一致
        self.assertEqual([t["pitch"] for t in note_tokens], [n["pitch"] for n in lead["notes"]])
        # 具体读法示例（D 大调）：D5 八分音符 = 1'(½)，A5 八分音符 = 5'(½)
        self.assertIn("1'(½)", text)
        self.assertIn("5'(½)", text)
        self.assertIn("D5(½)", text)

    def test_fmt_beats(self):
        self.assertEqual(fmt_beats(1.0), "1")
        self.assertEqual(fmt_beats(0.5), "½")
        self.assertEqual(fmt_beats(0.25), "¼")
        self.assertEqual(fmt_beats(1.5), "1½")
        self.assertEqual(fmt_beats(0.3), "0.3")
        self.assertEqual(fmt_beats(2.0), "2")

    def test_68_score_and_cross_bar_tie(self):
        form = [{"id": "A", "name": "A 段", "bars": 2, "start_bar": 0, "start_beat": 0.0,
                 "duration_beats": 6.0, "energy": 0.7, "description": "6/8 测试"}]
        notes = [
            {"start": 0.0, "dur": 0.5, "pitch": 76, "vel": 90, "section": "A"},
            {"start": 0.5, "dur": 0.5, "pitch": 78, "vel": 90, "section": "A"},
            {"start": 1.0, "dur": 2.5, "pitch": 81, "vel": 90, "section": "A"},  # 跨小节：第 1 小节占 2 拍，第 2 小节占 0.5 拍
            {"start": 3.5, "dur": 0.5, "pitch": 79, "vel": 90, "section": "A"},
            {"start": 4.0, "dur": 1.0, "pitch": 76, "vel": 90, "section": "A"},
            {"start": 5.0, "dur": 1.0, "pitch": 74, "vel": 90, "section": "A"},
        ]
        project = tiny_project([melodic_track("recorder", notes)], bpm=96, total_beats=6.0, meter="6/8", form=form)
        data = lead_bar_data(project)
        self.assertEqual(data["bpb"], 3.0)
        self.assertEqual(len(data["sections"][0]["bars"]), 2)
        bar1 = data["sections"][0]["bars"][0]["tokens"]
        bar2 = data["sections"][0]["bars"][1]["tokens"]
        # 第 1 小节：2'(½) 3'(½) 5'(2)~ → 3 拍；跨小节的 5' 在第 2 小节开头带 ~
        self.assertEqual([t["beats"] for t in bar1], [0.5, 0.5, 2.0])
        self.assertTrue(bar1[-1]["tie_out"])
        self.assertTrue(bar2[0]["tie_in"])
        self.assertEqual(bar2[0]["beats"], 0.5)
        self.assertAlmostEqual(sum(t["beats"] for t in bar2), 3.0)
        with workspace() as tmp:
            score_mod.write_score(project, tmp)
            text = (Path(tmp) / "score.md").read_text(encoding="utf-8")
        self.assertIn("6/8", text)
        self.assertIn("每小节 3 拍", text)
        self.assertIn("5'(2)~", text)
        self.assertIn("~5'(½)", text)

    def test_score_without_lead_or_motif_does_not_crash(self):
        project = make_project()
        project["tracks"] = []
        project["motif"] = {}
        project["chords"] = []
        project["rhythm_pattern"] = {}
        with workspace() as tmp:
            score_mod.write_score(project, tmp)
            text = (Path(tmp) / "score.md").read_text(encoding="utf-8")
        self.assertIn("没有找到可用的主旋律", text)
        self.assertIn("未提供和弦数据", text)
        self.assertIn("1=D", text)

    def test_works_for_other_keys(self):
        for key, scale, expected in (
            ("E minor", ["E", "F#", "G", "A", "B", "C", "D"], "1=E"),
            ("A major", ["A", "B", "C#", "D", "E", "F#", "G#"], "1=A"),
            ("C major", ["C", "D", "E", "F", "G", "A", "B"], "1=C"),
        ):
            project = dict(make_project())
            project["key"] = key
            project["scale_notes"] = scale
            info = scale_info(project)
            self.assertEqual(info["key_label"], expected)
        # C 大调：C5(72) 应为 1'，B4(71) 为 7，C4(60) 为 1
        project = dict(make_project())
        project["key"] = "C major"
        project["scale_notes"] = ["C", "D", "E", "F", "G", "A", "B"]
        info = scale_info(project)
        self.assertEqual(jianpu_pitch(72, info["scale_pcs"], info["tonic_pc"]), "1'")
        self.assertEqual(jianpu_pitch(71, info["scale_pcs"], info["tonic_pc"]), "7")
        self.assertEqual(jianpu_pitch(60, info["scale_pcs"], info["tonic_pc"]), "1")


class GuideTest(unittest.TestCase):
    def test_guide_contains_required_content(self):
        project = make_project()
        with workspace() as tmp:
            rel = guide_mod.write_guide(project, tmp)
            self.assertEqual(rel, "guide.md")
            text = (Path(tmp) / "guide.md").read_text(encoding="utf-8")
        required = [
            "你的歌是什么", "音乐小知识", "动机", "乐句", "曲式", "前奏", "尾奏", "B 段",
            "BandLab", "GarageBand", "库乐队", "LMMS", "Cakewalk", "导入 MIDI", "替换真实乐器",
            "录音", "混音", "声像", "混响", "压缩", "导出", "封面", "标题", "发布", "Suno",
            "Suno 提示词", "AI 出图", "雨的尽头，是一支锡笛",
            "1=D", "120 BPM", "4/4", "锡笛", "竖琴", "贝斯", "宝思兰鼓", "雨落凯尔特",
            project["suno"]["style_prompt"], project["suno"]["exclude"], "[Instrumental]",
            "preview.wav", "score.md", "cover.png", "cover_prompt.txt", "tracks/",
            "雨后初晴", "副歌", "版权",
        ]
        for needle in required:
            self.assertIn(needle, text, f"guide.md 缺少：{needle}")
        self.assertGreater(len(text), 9000, "guide.md 应足够详实")
        # 具体步骤与可操作建议
        for needle in ("15 分钟最小可行版本", "按段落录制", "乐句连接", "混音小抄", "导出设置",
                       "常见问题", "Suno 提示词", "Custom", "前奏/尾奏", "声像", "峰值"):
            self.assertIn(needle, text, f"guide.md 缺少操作项：{needle}")

    def test_guide_68_explains_counting(self):
        form = [{"id": "intro", "name": "前奏", "bars": 1, "start_bar": 0, "start_beat": 0.0, "duration_beats": 3.0,
                 "energy": 0.4, "description": "前奏"},
                {"id": "A", "name": "A 段", "bars": 2, "start_bar": 1, "start_beat": 3.0, "duration_beats": 6.0,
                 "energy": 0.7, "description": "A 段"},
                {"id": "A2", "name": "A′ 段", "bars": 1, "start_bar": 3, "start_beat": 9.0, "duration_beats": 3.0,
                 "energy": 0.75, "description": "A2"},
                {"id": "B", "name": "B 段", "bars": 1, "start_bar": 4, "start_beat": 12.0, "duration_beats": 3.0,
                 "energy": 0.85, "description": "B"},
                {"id": "A3", "name": "A″ 段", "bars": 1, "start_bar": 5, "start_beat": 15.0, "duration_beats": 3.0,
                 "energy": 0.9, "description": "A3"},
                {"id": "outro", "name": "尾奏", "bars": 1, "start_bar": 6, "start_beat": 18.0, "duration_beats": 3.0,
                 "energy": 0.4, "description": "尾声"}]
        notes = [{"start": 3.0, "dur": 0.5, "pitch": 76, "vel": 90, "section": "A"}]
        project = tiny_project([melodic_track("recorder", notes)], bpm=96, total_beats=21.0, meter="6/8", form=form)
        project["title"] = "六八拍测试"
        with workspace() as tmp:
            guide_mod.write_guide(project, tmp)
            text = (Path(tmp) / "guide.md").read_text(encoding="utf-8")
        self.assertIn("6/8", text)
        self.assertIn("两大拍", text)
        self.assertIn("六八拍测试", text)

    def test_guide_unknown_style_and_missing_fields(self):
        texts = []
        with workspace() as tmp:
            for i, project in enumerate((
                {"title": "孤勇者", "bpm": 100, "meter": "4/4", "style": {"id": "unknown", "name": "未知曲风"}},
                {"title": "", "style": {}, "form": [], "tracks": []},
                with_style(make_project(), "fusion", "霓虹交错"),
            )):
                guide_mod.write_guide(project, Path(tmp) / f"g{i}")
                text = (Path(tmp) / f"g{i}" / "guide.md").read_text(encoding="utf-8")
                self.assertIn("BandLab", text)
                self.assertIn("Suno", text)
                self.assertGreater(len(text), 5000)
                texts.append(text)
        self.assertIn("孤勇者", texts[0])
        self.assertIn("霓虹交错", texts[2])

    def test_guide_uses_project_suno_values(self):
        project = dict(make_project())
        project["suno"] = {"style_prompt": "unique style marker XYZ", "lyrics": "line one\nline two", "exclude": "kazoo, bagpipes"}
        with workspace() as tmp:
            guide_mod.write_guide(project, tmp)
            text = (Path(tmp) / "guide.md").read_text(encoding="utf-8")
        self.assertIn("unique style marker XYZ", text)
        self.assertIn("line one", text)
        self.assertIn("kazoo, bagpipes", text)
        self.assertNotIn("[Instrumental]", text.split("本曲的 Suno 提示词")[1].split("### 8.2")[0])


class V12DocsTest(unittest.TestCase):
    """v1.2：3/4 拍、新调式（多利亚/利底亚/和声小调…）、新风格（动态内容）、dim/aug 和弦、无 lead 变体。"""

    def test_v12_34_score_and_guide(self):
        project = make_three_four_project()
        info = scale_info(project)
        self.assertEqual(project["meter"], "3/4")
        self.assertEqual(info["key_label"], "1=D")
        with workspace() as tmp:
            score_mod.write_score(project, tmp)
            guide_mod.write_guide(project, tmp)
            score = (Path(tmp) / "score.md").read_text(encoding="utf-8")
            guide = (Path(tmp) / "guide.md").read_text(encoding="utf-8")
        # ---- score：拍号说明 / 曲式 / 每小节 3 拍 / 简谱表格按 3 拍切分 ----
        self.assertIn("3/4", score)
        self.assertIn("每小节 3 拍", score)
        self.assertIn("3/4 数", score)
        self.assertIn("D 大调（D major，1=D）", score)
        self.assertIn("三拍圆舞曲", score)
        self.assertIn("圆舞曲", score)
        data = lead_bar_data(project)
        self.assertEqual(data["bpb"], 3.0)
        total_bars = 0
        total_notes = 0
        for sec in data["sections"]:
            total_bars += sec["n_bars"]
            for bar in sec["bars"]:
                self.assertAlmostEqual(sum(t["beats"] for t in bar["tokens"]), 3.0, places=5,
                                       msg=f"第 {bar['bar'] + 1} 小节拍数不为 3")
                cell = " ".join(token_text(t, info["scale_pcs"], info["tonic_pc"]) for t in bar["tokens"])
                self.assertIn(cell, score, f"score.md 缺少第 {bar['bar'] + 1} 小节：{cell}")
                total_notes += len([t for t in bar["tokens"] if t["kind"] == "note"])
        self.assertEqual(total_bars, 10)
        self.assertEqual(total_notes, len(project["tracks"][0]["notes"]))
        self.assertIn("1'(½)", score)
        self.assertIn("| 第 1 小节 |", score)
        self.assertIn("| 第 10 小节 |", score)
        # ---- guide：3/4 怎么数、强—弱—弱；不应说成 6/8 或 4/4 ----
        self.assertIn("3/4 怎么数", guide)
        self.assertIn("强—弱—弱", guide)
        self.assertIn("每小节 3 拍", guide)
        self.assertNotIn("6/8 怎么数", guide)
        self.assertNotIn("4/4 怎么数", guide)
        self.assertIn("三拍圆舞曲", guide)
        self.assertIn("BandLab", guide)

    def test_v12_dorian_score_guide(self):
        project = make_dorian_project()
        info = scale_info(project)
        self.assertEqual(info["mode"], "dorian")
        self.assertEqual(info["key_display"], "D 多利亚调式")
        self.assertEqual(info["key_label"], "1=D")
        self.assertEqual(info["scale_names"], ["D", "E", "F", "G", "A", "B", "C"])
        self.assertEqual(info["display_label"], "D 多利亚调式（D dorian，1=D）")
        pcs, tonic = info["scale_pcs"], info["tonic_pc"]
        cases = {
            74: "1'", 76: "2'", 77: "3'", 79: "4'", 81: "5'", 83: "6'", 84: "7'", 86: "1''",
            72: "7", 60: "7,", 65: "3", 66: "#3", 73: "#7", 69: "5",
        }
        for pitch, expected in cases.items():
            self.assertEqual(jianpu_pitch(pitch, pcs, tonic), expected, f"MIDI {pitch}")
        with workspace() as tmp:
            score_mod.write_score(project, tmp)
            guide_mod.write_guide(project, tmp)
            score = (Path(tmp) / "score.md").read_text(encoding="utf-8")
            guide = (Path(tmp) / "guide.md").read_text(encoding="utf-8")
        self.assertIn("D 多利亚调式（D dorian，1=D）", score)
        self.assertIn("调式提示", score)
        self.assertIn("多利亚", score)
        self.assertIn("D E F G A B C", score)
        self.assertIn("1'(½)", score)
        self.assertIn("3'(½)", score)
        self.assertIn("7'", score)  # C6 = 7'
        # 简谱每个音都来自 lead 轨、拍数正确
        data = lead_bar_data(project)
        for sec in data["sections"]:
            for bar in sec["bars"]:
                self.assertAlmostEqual(sum(t["beats"] for t in bar["tokens"]), 4.0, places=5)
                cell = " ".join(token_text(t, info["scale_pcs"], info["tonic_pc"]) for t in bar["tokens"])
                self.assertIn(cell, score)
        # 和弦：Dm / C / Am 等按 name 呈现，读法说明含 dim/aug
        for sym in ("Dm", "C", "Am"):
            self.assertIn(sym, score)
        self.assertIn("dim", score)
        self.assertIn("aug", score)
        # guide：调式解释 + 风格提示（lofi）
        self.assertIn("D 多利亚调式", guide)
        self.assertIn("本曲用的是", guide)
        self.assertIn("多利亚", guide)
        self.assertIn("Lofi", guide)
        self.assertIn("D E F G A B C", guide)

    def test_v12_new_style_guide_is_dynamic(self):
        from test_audio_common import load_v12_styles, v12_style_project

        data = load_v12_styles()
        by_id = {}
        guides = {}
        for sid in ("guofeng", "japanese"):
            self.assertIn(sid, data)
            project = v12_style_project(sid)
            by_id[sid] = project
            with workspace() as tmp:
                guide_mod.write_guide(project, tmp)
                score_mod.write_score(project, tmp)
                guide = (Path(tmp) / "guide.md").read_text(encoding="utf-8")
                score = (Path(tmp) / "score.md").read_text(encoding="utf-8")
            guides[sid] = guide
            self.assertIn(project["style"]["name"], guide, sid)
            self.assertIn(project["title"], guide, sid)
            self.assertIn(project["title"], score, sid)
            self.assertIn("1=D", score, sid)
            # 新风格使用自己的听感/混音提示，而不是旧 8 风格里的 celtic 听感文案
            self.assertNotIn("锡笛或小提琴奏出清亮、带装饰音的旋律", guide, sid)
            self.assertIn("BandLab", guide, sid)
            self.assertIn("Suno", guide, sid)
            if project["style"].get("category"):
                self.assertIn(project["style"]["category"], guide, sid)
        # 古风：使用自己的"竹笛/古筝"听感（来自内嵌 24 风格提示）
        self.assertIn("竹笛", guides["guofeng"])
        self.assertIn("古筝", guides["guofeng"])
        # japanese：文化 caveat（和风以多利亚/小调与五声色彩模拟，不等同于都节/琉球）
        with workspace() as tmp:
            guide_mod.write_guide(by_id["japanese"], tmp)
            guide_jp = (Path(tmp) / "guide.md").read_text(encoding="utf-8")
        self.assertIn("不等同于都节", guide_jp)
        # arabic：Hijaz / 木卡姆 caveat
        project = v12_style_project("arabic")
        with workspace() as tmp:
            guide_mod.write_guide(project, tmp)
            guide_ar = (Path(tmp) / "guide.md").read_text(encoding="utf-8")
        self.assertIn("Hijaz", guide_ar)
        self.assertIn("木卡姆", guide_ar)
        self.assertIn("阿拉伯", guide_ar)
        # 未知新风格但带 family：回退到家族提示（rock → 电吉他）
        fallback = make_project()
        fallback["style"] = {"id": "mystery_style", "name": "神秘曲风", "name_en": "Mystery", "family": "rock", "category": "实验"}
        with workspace() as tmp:
            guide_mod.write_guide(fallback, tmp)
            guide_fb = (Path(tmp) / "guide.md").read_text(encoding="utf-8")
        self.assertIn("神秘曲风", guide_fb)
        self.assertIn("电吉他", guide_fb)
        self.assertIn("实验", guide_fb)

    def test_v12_dim_aug_chords_and_accompaniment_variant(self):
        # (a) 和弦记号 dim/aug + sharp 拼写：score/guide 正常呈现、不崩
        project = make_three_four_project()
        project["chords"] = [
            {"bar": 0, "beat": 0.0, "duration_beats": 3.0, "symbol": "Ddim", "name": "D 减三和弦", "notes": [50, 53, 56]},
            {"bar": 1, "beat": 3.0, "duration_beats": 3.0, "symbol": "F#aug", "name": "F# 增三和弦", "notes": [54, 58, 62]},
        ]
        with workspace() as tmp:
            score_mod.write_score(project, tmp)
            guide_mod.write_guide(project, tmp)
            score = (Path(tmp) / "score.md").read_text(encoding="utf-8")
            guide = (Path(tmp) / "guide.md").read_text(encoding="utf-8")
        self.assertIn("Ddim", score)
        self.assertIn("F#aug", score)
        self.assertIn("dim", score)
        self.assertIn("aug", score)
        self.assertIn("F#aug", guide)
        self.assertIn("Ddim", guide)
        # (b) accompaniment 变体（没有 lead 轨）：score/guide 不崩、正确提示
        acc = without_lead(make_project())
        self.assertTrue(all(str(t.get("role")) != "lead" for t in acc["tracks"]))
        with workspace() as tmp:
            score_mod.write_score(acc, tmp)
            guide_mod.write_guide(acc, tmp)
            score_acc = (Path(tmp) / "score.md").read_text(encoding="utf-8")
            guide_acc = (Path(tmp) / "guide.md").read_text(encoding="utf-8")
        self.assertIn("没有找到可用的主旋律", score_acc)
        self.assertIn("1=D", score_acc)
        self.assertNotIn("主旋律共", guide_acc)
        self.assertIn("BandLab", guide_acc)
        self.assertGreater(len(guide_acc), 5000)
        self.assertIn("雨落凯尔特", guide_acc)

    def test_v12_key_display_custom_and_mode_fallback(self):
        # 引擎给了 key_display 时优先使用（如自定义中文显示）；没有 key_display 时按 key 推断。
        project = make_dorian_project()
        project["key_display"] = "D 多利亚调式（自定义显示）"
        info = scale_info(project)
        self.assertEqual(info["key_display"], "D 多利亚调式（自定义显示）")
        self.assertTrue(info["display_label"].startswith("D 多利亚调式（自定义显示）"))
        # project.mode 优先于 key 后缀
        p = make_project()
        p["key"] = "D major"
        p["mode"] = "dorian"
        p["scale_notes"] = ["D", "E", "F", "G", "A", "B", "C"]
        p.pop("key_display", None)
        info2 = scale_info(p)
        self.assertEqual(info2["mode"], "dorian")
        self.assertEqual(info2["key_display"], "D 多利亚调式")
        self.assertEqual(info2["scale_pcs"], [2, 4, 5, 7, 9, 11, 0])
        # 完全缺 key/mode 但有音阶：按音阶推断多利亚
        p3 = make_project()
        for field in ("key", "mode", "tonic", "key_display"):
            p3.pop(field, None)
        p3["scale_notes"] = ["D", "E", "F", "G", "A", "B", "C"]
        info3 = scale_info(p3)
        self.assertEqual(info3["mode"], "dorian")
        self.assertEqual(info3["key_label"], "1=D")
        self.assertEqual(info3["key_display"], "D 多利亚调式")


if __name__ == "__main__":
    unittest.main()
