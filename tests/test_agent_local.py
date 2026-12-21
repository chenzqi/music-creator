"""本地规划器 / 工具 / 持久化 的单元与端到端测试（不联网，使用真实 music + audio 模块）。

覆盖：
- ProjectStore：原子保存、摘要倒序、URL 字段、删除、id 安全、env 运行时目录。
- 本地新歌流程：事件顺序（plan → tool_start/tool_end → validation → result）、校验→修复→通过、
  产物文件、交付说明、revision.count 为 0。
- 修改流程：动作生效 + revision 事件 + 重新校验/渲染/封面/打包；无解析/乐器不允许/去掉唯一 lead 的友好提示；
  打击乐泛称适配；知识问答（带工程）；工程不存在。
- 知识问答（无工程）：风格卡 / 术语 / 段落 / 兜底；不创建工程。
- validate_and_fix 的失败修复循环（error → regenerate_all；fix 失败兜底；最多 2 轮）。
- 工具直调：get_style_card / get_music_terms / 失败返回结构。

运行：$PY -m unittest tests.test_agent_local -v
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from music_agent import config  # noqa: E402
from music_agent.agent import local_planner, runtime, tools  # noqa: E402
from music_agent.store import ProjectStore, now_iso  # noqa: E402

ZIP_EXPECT = ["preview.wav", "cover.png", "cover_prompt.txt", "score.md", "guide.md", "titles.txt", "suno_prompt.txt", "README.md", "project.json"]


def _make_temp_dir(prefix: str) -> Path:
    """系统临时目录下的普通目录（不用 tempfile.mkdtemp：见 test_agent_llm.py 的说明）。"""
    path = Path(tempfile.gettempdir()) / f"{prefix}{secrets.token_hex(5)}"
    path.mkdir(parents=True, exist_ok=False)
    return path


def _cleanup_dir(path: Path) -> None:
    for _ in range(3):
        try:
            shutil.rmtree(path, ignore_errors=False)
            return
        except OSError:
            time.sleep(0.1)
    shutil.rmtree(path, ignore_errors=True)


def _safe_unlink_env():
    return {k: os.environ.pop(k, None) for k in ("MUSIC_AGENT_LLM_API_KEY", "MUSIC_AGENT_LLM_BASE_URL", "MUSIC_AGENT_LLM_MODEL", "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL")}


def _restore_env(saved):
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


class _EventsMixin:
    def assert_well_formed_events(self, events):
        self.assertTrue(events, "没有任何事件")
        self.assertEqual(events[0].get("type"), "plan", "第一个事件必须是 plan")
        self.assertIn("steps", events[0])
        self.assertIn("mode", events[0])
        terminal = [i for i, e in enumerate(events) if e.get("type") in ("result", "error")]
        self.assertEqual(len(terminal), 1, f"必须且只能有一个终止事件：{terminal}")
        self.assertEqual(terminal[0], len(events) - 1, "终止事件必须是最后一个事件")
        starts = [e.get("tool") for e in events if e.get("type") == "tool_start"]
        ends = [e.get("tool") for e in events if e.get("type") == "tool_end"]
        self.assertEqual(starts, ends, "tool_start / tool_end 必须成对且顺序一致")
        # tool_block 不能穿插：tool_start 与对应 tool_end 之间不应出现另一个 tool_start
        open_tool = None
        for e in events:
            if e.get("type") == "tool_start":
                self.assertIsNone(open_tool, f"tool_start 嵌套：{open_tool} → {e.get('tool')}")
                open_tool = e.get("tool")
            elif e.get("type") == "tool_end":
                self.assertEqual(open_tool, e.get("tool"))
                open_tool = None
        self.assertIsNone(open_tool)


class TestStore(unittest.TestCase):
    def setUp(self):
        self.root = _make_temp_dir("musicsmith-store-")
        self.store = ProjectStore(self.root)
        self._env_saved = _safe_unlink_env()

    def tearDown(self):
        _restore_env(self._env_saved)
        _cleanup_dir(self.root)

    def test_new_project_id_format_and_uniqueness(self):
        ids = {self.store.new_project_id() for _ in range(20)}
        self.assertEqual(len(ids), 20)
        for pid in list(ids)[:5]:
            self.assertRegex(pid, r"^\d{8}-\d{6}-[0-9a-f]{6}$")

    def test_save_load_roundtrip_and_atomic(self):
        project = {"id": "p-test-1", "title": "测试之歌", "bpm": 96, "tracks": [{"notes": [{"pitch": 60}]}]}
        saved = self.store.save(project)
        self.assertTrue(self.store.exists("p-test-1"))
        self.assertTrue(self.store.exists(saved["id"]))
        self.assertFalse(self.store.exists("p-missing"))
        self.assertFalse(self.store.exists("../evil"))
        loaded = self.store.load("p-test-1")
        self.assertEqual(loaded["title"], "测试之歌")
        self.assertEqual(loaded["schema_version"], 1)
        self.assertIn("created_at", loaded)
        self.assertIn("updated_at", loaded)
        self.assertTrue(loaded["updated_at"].endswith("+08:00") or re.search(r"[+-]\d{2}:\d{2}$", loaded["updated_at"]))
        target = self.store.dir("p-test-1") / "project.json"
        self.assertTrue(target.is_file())
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["title"], "测试之歌")
        # 原子写：没有残留临时文件
        self.assertEqual(list(self.store.dir("p-test-1").glob(".project.json.tmp-*")), [])
        # 覆盖保存
        loaded["title"] = "改过的名字"
        self.store.save(loaded)
        self.assertEqual(self.store.load("p-test-1")["title"], "改过的名字")
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["title"], "改过的名字")

    def test_save_generates_missing_id(self):
        project = {"title": "无 id"}
        saved = self.store.save(project)
        self.assertIn("id", saved)
        self.assertTrue(self.store.exists(saved["id"]))

    def test_invalid_ids_rejected(self):
        for bad in ["../x", "a/b", "a\\b", "..", "", "x" * 100, "a b", "a.b"]:
            with self.subTest(bad=bad):
                with self.assertRaises((ValueError, FileNotFoundError)):
                    self.store.load(bad)
                self.assertFalse(self.store.exists(bad))
                with self.assertRaises(ValueError):
                    self.store.dir(bad)

    def test_load_missing_raises(self):
        with self.assertRaises(FileNotFoundError):
            self.store.load("20990101-000000-abcdef")
        self.assertIsNone(self.store.try_load("20990101-000000-abcdef"))

    def test_list_summary_and_order(self):
        with mock.patch("music_agent.store.now_iso", side_effect=["2026-01-01T10:00:00+08:00", "2026-01-02T10:00:00+08:00"]):
            self.store.save(
                {
                    "id": "p-old",
                    "title": "旧歌",
                    "style": {"id": "celtic", "name": "凯尔特民谣"},
                    "mood": "温暖",
                    "bpm": 96,
                    "duration_seconds": 57.6,
                    "instruments": [{"id": "harp", "name": "竖琴"}],
                    "revision": {"count": 0},
                }
            )
            self.store.save(
                {
                    "id": "p-new",
                    "title": "新歌",
                    "style": {"id": "rock", "name": "摇滚"},
                    "mood": "热血",
                    "bpm": 124,
                    "duration_seconds": 30.0,
                    "instruments": [{"id": "electric_guitar", "name": "电吉他"}, {"id": "drum_kit", "name": "架子鼓"}],
                    "revision": {"count": 2},
                }
            )
        items = self.store.list()
        self.assertEqual([p["id"] for p in items], ["p-new", "p-old"])
        new = items[0]
        for key in (
            "id", "title", "style_id", "style_name", "bpm", "mood", "created_at", "updated_at",
            "revision_count", "cover_url", "preview_url", "instrument_names", "duration_seconds",
        ):
            self.assertIn(key, new)
        self.assertEqual(new["style_id"], "rock")
        self.assertEqual(new["style_name"], "摇滚")
        self.assertEqual(new["revision_count"], 2)
        self.assertEqual(new["instrument_names"], ["电吉他", "架子鼓"])
        self.assertIsNone(new["cover_url"])
        self.assertIsNone(new["preview_url"])
        # 文件出现后 URL 生效
        d = self.store.dir("p-new")
        (d / "cover.png").write_bytes(b"png")
        (d / "preview.wav").write_bytes(b"wav")
        new = [p for p in self.store.list() if p["id"] == "p-new"][0]
        self.assertEqual(new["cover_url"], "/files/p-new/cover.png")
        self.assertEqual(new["preview_url"], "/files/p-new/preview.wav")

    def test_delete(self):
        self.store.save({"id": "p-del", "title": "待删"})
        self.assertTrue(self.store.exists("p-del"))
        self.assertTrue(self.store.delete("p-del"))
        self.assertFalse(self.store.exists("p-del"))
        self.assertFalse(self.store.delete("p-del"))
        self.assertFalse(self.store.dir("p-del").exists())

    def test_env_runtime_dir(self):
        with mock.patch.dict(os.environ, {"MUSIC_AGENT_RUNTIME": str(self.root / "env-runtime")}):
            store = ProjectStore()
            self.assertEqual(store.root, (self.root / "env-runtime").resolve())
            self.assertEqual(store.projects_dir, (self.root / "env-runtime" / "projects").resolve())
            store.save({"id": "p-env", "title": "环境目录"})
            self.assertTrue((self.root / "env-runtime" / "projects" / "p-env" / "project.json").is_file())

    def test_projects_dir_override(self):
        pdir = self.root / "custom" / "projects"
        pdir.mkdir(parents=True)
        store = ProjectStore(projects_dir=pdir)
        self.assertEqual(store.projects_dir, pdir.resolve())
        store.save({"id": "p-custom", "title": "自定义目录"})
        self.assertTrue((pdir / "p-custom" / "project.json").is_file())

    def test_project_json_corrupt_is_skipped_in_list(self):
        broken = self.store.dir("p-broken")
        broken.mkdir(parents=True)
        (broken / "project.json").write_text("{not json", encoding="utf-8")
        self.store.save({"id": "p-good", "title": "好的"})
        self.assertEqual([p["id"] for p in self.store.list()], ["p-good"])


# ---------------------------------------------------------------------------
# validate_and_fix 的失败修复循环（用 FakeRunner 精确注入校验结果）
# ---------------------------------------------------------------------------

class FakeRunner:
    def __init__(self, validate_script, revise_script=None):
        self.validate_script = list(validate_script)
        self.revise_script = list(revise_script or [])
        self.calls: list[tuple] = []
        self.events: list[dict] = []

    def emit(self, event):
        self.events.append(event)

    def run(self, name, args=None):
        args = args or {}
        self.calls.append((name, args))
        if name == "validate_song":
            issues = self.validate_script.pop(0) if self.validate_script else []
            issues = issues or []
            return {
                "ok": True,
                "summary": "校验",
                "data": {
                    "issues": issues,
                    "passed": not issues,
                    "errors": sum(1 for i in issues if i.get("severity") == "error"),
                    "warnings": sum(1 for i in issues if i.get("severity") == "warning"),
                },
            }
        if name == "revise_song":
            if self.revise_script:
                r = self.revise_script.pop(0)
                if r is not None:
                    return r
            return {"ok": True, "summary": "ok", "data": {"actions": args.get("actions", [])}}
        raise AssertionError(f"FakeRunner 不认识的工具：{name}")


def _warn(msg="强拍音不是和弦音", section="B"):
    return {"severity": "warning", "code": "strong_beat_non_chord", "message": msg, "section": section, "track": "lead"}


def _err(msg="缺少主旋律", section=None):
    return {"severity": "error", "code": "no_lead", "message": msg, "section": section, "track": None}


class TestValidateAndFix(unittest.TestCase):
    def test_clean_first_time(self):
        runner = FakeRunner([[]])
        info = tools.validate_and_fix(runner)
        self.assertTrue(info["ok"] and info["passed"])
        self.assertEqual(info["fix_rounds"], 0)
        self.assertEqual([c[0] for c in runner.calls], ["validate_song"])

    def test_warning_fix_then_pass(self):
        runner = FakeRunner([[_warn()], []])
        info = tools.validate_and_fix(runner)
        self.assertTrue(info["ok"] and info["passed"])
        self.assertEqual(info["initial_issues"], 1)
        self.assertEqual(info["initial_warnings"], 1)
        self.assertEqual(info["fix_rounds"], 1)
        self.assertEqual([c[0] for c in runner.calls], ["validate_song", "revise_song", "validate_song"])
        self.assertEqual(runner.calls[1][1]["actions"], [{"type": "fix_issues"}])
        self.assertFalse([e for e in runner.events if e.get("type") == "warning"])

    def test_error_triggers_regenerate_all_then_fix(self):
        runner = FakeRunner([[_err()], [_warn()], []])
        info = tools.validate_and_fix(runner)
        self.assertTrue(info["ok"] and info["passed"])
        self.assertEqual(info["initial_errors"], 1)
        self.assertEqual(info["regen_count"], 1)
        self.assertEqual(info["fix_rounds"], 1)
        names = [c[0] for c in runner.calls]
        self.assertEqual(names, ["validate_song", "revise_song", "validate_song", "revise_song", "validate_song"])
        self.assertEqual(runner.calls[1][1]["actions"], [{"type": "regenerate_all"}])
        self.assertEqual(runner.calls[3][1]["actions"], [{"type": "fix_issues"}])
        warnings = [e for e in runner.events if e.get("type") == "warning"]
        self.assertEqual(len(warnings), 1)
        self.assertIn("重新生成", warnings[0]["text"])

    def test_fix_failure_falls_back_to_regenerate(self):
        fail = {"ok": False, "error": "存在无法自动修复的错误", "data": {}}
        runner = FakeRunner([[_warn()], [_warn()], []], revise_script=[fail, None, None])
        info = tools.validate_and_fix(runner)
        self.assertTrue(info["ok"] and info["passed"])
        self.assertEqual(info["regen_count"], 1)
        names = [c[0] for c in runner.calls]
        self.assertEqual(
            names,
            ["validate_song", "revise_song", "revise_song", "validate_song", "revise_song", "validate_song"],
        )
        self.assertEqual(runner.calls[1][1]["actions"], [{"type": "fix_issues"}])
        self.assertEqual(runner.calls[2][1]["actions"], [{"type": "regenerate_all"}])
        self.assertEqual(runner.calls[4][1]["actions"], [{"type": "fix_issues"}])
        self.assertTrue(any("重新生成" in e.get("text", "") for e in runner.events if e.get("type") == "warning"))

    def test_max_two_fix_rounds_then_give_up(self):
        runner = FakeRunner([[_warn()], [_warn()], [_warn()]])
        info = tools.validate_and_fix(runner)
        self.assertTrue(info["ok"])
        self.assertFalse(info["passed"])
        self.assertEqual(info["fix_rounds"], 2)
        self.assertEqual(len(info["issues"]), 1)
        self.assertEqual([c[0] for c in runner.calls], ["validate_song", "revise_song", "validate_song", "revise_song", "validate_song"])

    def test_error_persisting_after_one_regen_gives_up(self):
        runner = FakeRunner([[_err()], [_err()]])
        info = tools.validate_and_fix(runner)
        self.assertTrue(info["ok"])
        self.assertFalse(info["passed"])
        self.assertEqual(info["regen_count"], 1)
        self.assertEqual(len(info["issues"]), 1)
        self.assertEqual([c[0] for c in runner.calls], ["validate_song", "revise_song", "validate_song"])


# ---------------------------------------------------------------------------
# 本地规划器端到端（真实模块）
# ---------------------------------------------------------------------------

class AgentLocalBase(_EventsMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp_cls = _make_temp_dir("musicsmith-agent-local-")
        cls.cls_store = ProjectStore(cls._tmp_cls)
        cls.events: list[dict] = []
        # 基线工程：20 秒凯尔特（seed 固定，保证可复现）
        cls.base_result = runtime.run_agent(
            "做一首凯尔特",
            {
                "style_id": "celtic",
                "instruments": ["tin_whistle", "harp", "bodhran"],
                "duration_seconds": 20,
                "seed": 20261218,
            },
            None,
            None,
            cls.cls_store,
            cls.events.append,
            force_local=True,
        )
        cls.base_pid = cls.base_result.get("project_id")

    @classmethod
    def tearDownClass(cls):
        _cleanup_dir(cls._tmp_cls)

    def setUp(self):
        self.store = self.cls_store
        self.events = []
        self.assertIsNotNone(self.base_pid, f"基线工程生成失败：{self.base_result}")
        self.assertTrue(self.base_result.get("ok"))

    def run_local(self, message, params=None, project_id=None):
        self.events = []
        result = runtime.run_agent(message, params, project_id, None, self.store, self.events.append, force_local=True)
        return result

    def clone_base(self) -> str:
        src = self.store.dir(self.base_pid)
        new_id = self.store.new_project_id()
        dst = self.store.dir(new_id)
        shutil.copytree(src, dst)
        project = self.store.load(new_id)
        project["id"] = new_id
        self.store.save(project)
        return new_id

    def assert_files(self, pid, tracks_min=1):
        d = self.store.dir(pid)
        for name in ("project.json", "preview.wav", "cover.png", "cover_prompt.txt", "score.md", "guide.md", "titles.txt", "suno_prompt.txt", "README.md", "package.zip"):
            self.assertTrue((d / name).is_file(), f"缺少文件：{name}")
        midis = sorted((d / "tracks").glob("*.mid")) if (d / "tracks").is_dir() else []
        self.assertGreaterEqual(len(midis), tracks_min, "分轨 MIDI 数量不足")
        with zipfile.ZipFile(d / "package.zip") as zf:
            names = zf.namelist()
        for expect in ZIP_EXPECT:
            self.assertTrue(any(n == expect or n.endswith("/" + expect) for n in names), f"zip 里缺少 {expect}：{names}")
        self.assertTrue(any(n.endswith(".mid") for n in names), "zip 里缺少 tracks/*.mid")
        return midis


class TestLocalNewSong(AgentLocalBase):
    def _validate(self, project):
        from music_agent.music import validator

        return validator.validate(project)

    def test_new_song_full_flow(self):
        params = {
            "style_id": "celtic",
            "instruments": ["tin_whistle", "harp"],
            "mood": "雨夜、温暖",
            "duration_seconds": 20,
            "complexity": "simple",
            "seed": 20261218,
        }
        result = self.run_local("请帮我做一首新歌。", params)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mode"], "local")
        self.assertEqual(self.events[-1]["type"], "result")
        pid = result["project_id"]
        self.assertEqual(pid, self.events[-1]["project_id"])
        self.assertEqual(result["message"], self.events[-1]["message"])

        # plan
        plan = self.events[0]
        self.assertEqual(plan["mode"], "local")
        self.assertEqual(len(plan["steps"]), 7)
        self.assertEqual([s["id"] for s in plan["steps"]], ["understand", "compose", "validate", "render", "cover", "package", "deliver"])

        # 工具顺序：compose → validate → (revise fix) → validate → render → make_title_cover → export
        seq = [e["tool"] for e in self.events if e.get("type") == "tool_start"]
        self.assertEqual(seq[0], "compose_song")
        self.assertEqual(seq.index("compose_song"), 0)
        for name in ("validate_song", "revise_song", "render_preview", "make_title_cover", "export_package"):
            self.assertIn(name, seq, f"缺少工具：{name}，实际：{seq}")
        self.assertLess(seq.index("compose_song"), seq.index("validate_song"))
        self.assertLess(seq.index("validate_song"), seq.index("revise_song"))
        self.assertLess(seq.index("revise_song"), seq.index("render_preview"))
        self.assertLess(seq.index("render_preview"), seq.index("make_title_cover"))
        self.assertLess(seq.index("make_title_cover"), seq.index("export_package"))
        self.assertEqual(seq[-1], "export_package")

        # 校验：先发现问题 → 修复 → 通过（draft 模式初稿必须带可修复 warning）
        validations = [e for e in self.events if e.get("type") == "validation"]
        self.assertGreaterEqual(len(validations), 2, "应有“发现→修正→通过”至少两次校验事件")
        self.assertFalse(validations[0]["ok"], "草稿应带可修复的提醒")
        self.assertTrue(validations[0]["issues"], "第一次校验应带 issues")
        self.assertTrue(validations[0]["issues"][0]["severity"] in ("warning", "error"))
        self.assertTrue(all("message" in i and "code" in i for i in validations[0]["issues"]))
        self.assertTrue(validations[-1]["ok"], "最终校验应通过")
        self.assertEqual(validations[-1]["issues"], [])
        self.assertEqual([v["attempt"] for v in validations], list(range(1, len(validations) + 1)))
        # 修复动作是 fix_issues；tool_end 摘要要说清“修了什么”（不能只是“修改已应用”）
        revise_ends = [e for e in self.events if e.get("type") == "tool_end" and e.get("tool") == "revise_song"]
        self.assertTrue(revise_ends)
        fix_starts = [e for e in self.events if e.get("type") == "tool_start" and e.get("tool") == "revise_song"]
        self.assertTrue(any(a.get("type") == "fix_issues" for e in fix_starts for a in (e.get("args", {}).get("actions") or [])))
        self.assertTrue(
            any("自动修正" in (e.get("summary") or "") and "强拍" in (e.get("summary") or "") for e in revise_ends),
            f"fix_issues 的 tool_end 摘要应说明修了什么：{[e.get('summary') for e in revise_ends]}",
        )
        # 新歌流程不应发 revision 事件
        self.assertFalse([e for e in self.events if e.get("type") == "revision"])
        # 全部工具成功
        self.assertTrue(all(e["ok"] for e in self.events if e.get("type") == "tool_end"))
        # 没有 warning（没有触发兜底）
        self.assertFalse([e for e in self.events if e.get("type") == "warning"], self.events)
        # 有制作人旁白
        narrations = [e["text"] for e in self.events if e.get("type") == "narration"]
        self.assertGreaterEqual(len(narrations), 3)
        self.assertTrue(any("校验" in t or "修" in t for t in narrations))

        # 工程内容
        project = self.store.load(pid)
        self.assertEqual(project["style"]["id"], "celtic")
        self.assertEqual(project["complexity"], "simple")
        self.assertEqual(project["revision"]["count"], 0, "新歌自动修复不计入用户修改次数")
        self.assertIn("雨夜", project["mood"])
        self.assertIn("温暖", project["mood"])
        self.assertTrue(project["title"])
        self.assertGreaterEqual(len(project["title_options"]), 3)
        self.assertLessEqual(abs(project["duration_seconds"] - 20) / 20, 0.28)
        # 校验器复检：空
        self.assertEqual(self._validate(project), [], "交付的工程必须通过校验")
        self.assertEqual(len(project["tracks"]), len([t for t in project["tracks"] if t.get("notes")]))
        # 产物
        midis = self.assert_files(pid)
        self.assertEqual(len(midis), len(project["tracks"]), "每条轨都应有一个 MIDI")
        self.assertTrue((self.store.dir(pid) / "preview.wav").stat().st_size > 100_000)

        # 交付说明
        msg = result["message"]
        for needle in (
            "你的歌", project["title"], "凯尔特民谣", "作品亮点", "动机", "B 段", "乐理校验",
            "BandLab", "库乐队", "preview.wav", "tracks/", "score.md", "guide.md", "package.zip",
            "B 段更活泼一点", "想继续改",
        ):
            self.assertIn(needle, msg, f"交付说明缺少：{needle}")
        self.assertNotIn('"tracks":', msg, "交付说明不应复述 JSON")
        # 动机文案不能重复（引擎 description 本身已含“两小节动机「X」：…”）
        motif_name = project["motif"].get("name") or ""
        motif_desc = project["motif"].get("description") or ""
        if motif_name and motif_name in motif_desc:
            self.assertNotIn(f"动机「{motif_name}」：两小节动机", msg, "动机文案重复")
        self.assertIn(motif_desc[:20], msg)

        # 作品集摘要
        summaries = {s["id"]: s for s in self.store.list()}
        self.assertIn(pid, summaries)
        summary = summaries[pid]
        self.assertEqual(summary["style_id"], "celtic")
        self.assertEqual(summary["revision_count"], 0)
        self.assertEqual(summary["cover_url"], f"/files/{pid}/cover.png")
        self.assertEqual(summary["preview_url"], f"/files/{pid}/preview.wav")
        self.assertTrue(summary["instrument_names"])
        self.assertEqual(summary["title"], project["title"])

    def test_message_only_request(self):
        result = self.run_local("做一首20秒的巴洛克，用羽管键琴和长笛，情绪神秘")
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        pid = result["project_id"]
        project = self.store.load(pid)
        self.assertEqual(project["style"]["id"], "baroque")
        self.assertIn("harpsichord", [i["id"] for i in project["instruments"]])
        self.assertIn("flute", [i["id"] for i in project["instruments"]])
        self.assertIn("神秘", project["mood"])
        self.assertLessEqual(abs(project["duration_seconds"] - 20) / 20, 0.28)
        self.assertIn("巴洛克", result["message"])
        self.assert_files(pid)
        self.assertEqual(self._validate_safe(project), [])

    def _validate_safe(self, project):
        from music_agent.music import validator

        return validator.validate(project)

    def test_message_merges_with_params(self):
        params = {"style_id": "celtic", "instruments": ["tin_whistle"], "duration_seconds": 60, "complexity": "standard"}
        result = self.run_local("帮我做一首 20 秒的凯尔特，加一把小提琴，情绪治愈，标题叫《雨夜试验》", params)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        project = self.store.load(result["project_id"])
        self.assertEqual(project["style"]["id"], "celtic")
        self.assertEqual(project["target_duration"], 20, "message 里的时长应覆盖表单")
        ids = [i["id"] for i in project["instruments"]]
        self.assertIn("tin_whistle", ids)
        self.assertIn("fiddle", ids)
        self.assertEqual(project["title"], "雨夜试验")
        self.assertIn("治愈", project["mood"])
        self.assertIn("雨夜试验", result["message"])

    def test_auto_add_lead_and_drop_not_allowed(self):
        params = {"style_id": "celtic", "instruments": ["bodhran", "drum_kit"], "duration_seconds": 20}
        result = self.run_local("", params)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        pid = result["project_id"]
        project = self.store.load(pid)
        ids = [i["id"] for i in project["instruments"]]
        self.assertIn("tin_whistle", ids, "缺少主旋律乐器时应自动补风格默认 lead")
        self.assertIn("bodhran", ids)
        self.assertNotIn("drum_kit", ids, "celtic 不允许 drum_kit，应被过滤")
        self.assertTrue(any(i["role"] == "lead" for i in project["instruments"]))
        warns = [e["text"] for e in self.events if e.get("type") == "warning"]
        self.assertTrue(any("架子鼓" in w or "drum_kit" in w for w in warns), warns)
        self.assertTrue(any("主旋律" in w for w in warns), warns)
        self.assert_files(pid)

    def test_unknown_style_falls_back_to_celtic(self):
        result = self.run_local("", {"style_id": "jazz", "duration_seconds": 20, "instruments": ["tin_whistle", "harp"]})
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        project = self.store.load(result["project_id"])
        self.assertEqual(project["style"]["id"], "celtic")
        self.assertTrue(any("jazz" in e.get("text", "") for e in self.events if e.get("type") == "warning"))

    def test_empty_request_gets_guidance(self):
        result = self.run_local("", None, None)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"])
        self.assertIsNone(result["project_id"])
        self.assertEqual(self.events[-1]["type"], "result")
        self.assertIn("曲风", result["message"])
        self.assertEqual([e for e in self.events if e.get("type") == "tool_start"], [])


    # ---- v1.2 进阶设定 ----
    def test_v12_advanced_params_flow(self):
        params = {
            "style_id": "baroque",
            "instruments": ["harpsichord", "flute", "cello"],
            "mood": "华丽",
            "duration_seconds": 20,
            "complexity": "standard",
            "key": "D",
            "mode": "dorian",
            "meter": "3/4",
            "emotion_arc": "calm_to_burst",
            "seed": 21,
        }
        result = self.run_local("请帮我做一首新歌。", params)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        pid = result["project_id"]
        project = self.store.load(pid)
        self.assertEqual(project["key"], "D dorian")
        self.assertEqual(project["tonic"], "D")
        self.assertEqual(project["mode"], "dorian")
        self.assertEqual(project["key_display"], "D 多利亚调式")
        self.assertEqual(project["meter"], "3/4")
        self.assertIsInstance(project["emotion_arc"], dict)
        self.assertEqual(project["emotion_arc"].get("id"), "calm_to_burst")
        self.assertEqual(project["emotion_arc"].get("name"), "安静→爆发")
        self.assertEqual(project["style"]["category"], "古典与戏剧")
        # compose 工具参数透传了进阶设定
        cargs = next(e for e in self.events if e["type"] == "tool_start" and e["tool"] == "compose_song")["args"]
        self.assertEqual(
            {k: cargs.get(k) for k in ("key", "mode", "meter", "emotion_arc")},
            {"key": "D", "mode": "dorian", "meter": "3/4", "emotion_arc": "calm_to_burst"},
        )
        # 没有 warning（没有触发非法回退）
        self.assertFalse([e for e in self.events if e.get("type") == "warning"], self.events)
        # 情绪走向改变能量曲线：B/A″ 高于 intro
        energies = {s["id"]: s["energy"] for s in project["form"]}
        self.assertGreater(energies["B"], energies["intro"])
        self.assertGreaterEqual(energies["A3"], energies["B"] - 1e-9)
        # 交付说明提到最终调性中文显示、拍号、情绪走向与进阶设定
        msg = result["message"]
        for needle in ("D 多利亚调式", "3/4", "安静→爆发", "进阶设定", "巴洛克"):
            self.assertIn(needle, msg, f"交付说明缺少 {needle}")
        from music_agent.music import validator as _validator

        self.assertEqual(_validator.validate(project), [], "3/4 + 多利亚 + 情绪走向工程必须通过校验")
        self.assert_files(pid)

    def test_v12_invalid_advanced_params_fall_back(self):
        params = {
            "style_id": "celtic",
            "instruments": ["tin_whistle", "harp"],
            "duration_seconds": 20,
            "mode": "bogus_mode",
            "meter": "5/4",
            "emotion_arc": "nope",
            "key": "H",
            "seed": 12,
        }
        result = self.run_local("", params)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        warns = [e.get("text") or "" for e in self.events if e.get("type") == "warning"]
        for needle in ("bogus_mode", "5/4", "nope", "H"):
            self.assertTrue(any(needle in w for w in warns), f"应有关于 {needle} 的 warning：{warns}")
        self.assertTrue(all("已改用该风格默认" in w for w in warns))
        project = self.store.load(result["project_id"])
        self.assertEqual(project["key"], "D major", "非法 key/mode 应回退风格默认调性")
        self.assertEqual(project["meter"], "6/8", "非法拍号应回退风格默认拍号")
        self.assertEqual(project["emotion_arc"].get("id"), "steady", "非法情绪走向应回退 steady")
        # 非法值不会传给作曲引擎
        cargs = next(e for e in self.events if e["type"] == "tool_start" and e["tool"] == "compose_song")["args"]
        for field in ("key", "mode", "meter", "emotion_arc"):
            self.assertNotIn(field, cargs, f"非法 {field} 不应透传给引擎")
        self.assert_files(result["project_id"])

    def test_v12_message_advanced_params(self):
        # 消息里写“3/4 拍 + 多利亚 + 情绪走向…”也能生效（params 未指定时）
        result = self.run_local("做一首20秒的巴洛克，3/4拍，D 多利亚，情绪走向安静→爆发")
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        project = self.store.load(result["project_id"])
        self.assertEqual(project["style"]["id"], "baroque")
        self.assertEqual(project["meter"], "3/4")
        self.assertEqual(project["key"], "D dorian")
        self.assertEqual(project["emotion_arc"].get("id"), "calm_to_burst")
        self.assertIn("D 多利亚调式", result["message"])


class TestLocalKnowledge(AgentLocalBase):
    def test_term_question(self):
        result = self.run_local("什么是动机？")
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        self.assertIsNone(result["project_id"])
        self.assertEqual(self.events[-1]["type"], "result")
        self.assertIsNone(self.events[-1]["project_id"])
        self.assertIn("动机", result["message"])
        self.assertIn("MuseSmith", result["message"])
        self.assertEqual(self.events[0]["mode"], "local")
        self.assertEqual([s["id"] for s in self.events[0]["steps"]], ["understand", "lookup", "answer"])
        self.assertIn("get_music_terms", [e["tool"] for e in self.events if e.get("type") == "tool_start"])
        # 不应创建工程（只有基线工程）
        self.assertEqual([p["id"] for p in self.store.list()], [self.base_pid])

    def test_style_question_uses_style_card(self):
        result = self.run_local("凯尔特民谣有什么特点？")
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        self.assertIsNone(result["project_id"])
        self.assertIn("凯尔特", result["message"])
        self.assertIn("锡笛", result["message"])
        self.assertIn("起源与背景", result["message"])
        self.assertIn("get_style_card", [e["tool"] for e in self.events if e.get("type") == "tool_start"])
        self.assertEqual([p["id"] for p in self.store.list()], [self.base_pid])

    def test_section_question_without_project(self):
        result = self.run_local("B 段是什么？")
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        self.assertIsNone(result["project_id"])
        self.assertIn("副歌", result["message"])
        self.assertIn("前奏", result["message"])

    def test_greeting(self):
        result = self.run_local("你好")
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"])
        self.assertIsNone(result["project_id"])
        self.assertIn("制作人", result["message"])
        self.assertIn("制作台", result["message"])
        self.assertFalse([e for e in self.events if e.get("type") == "tool_start"])

    def test_unknown_question_falls_back_to_guide(self):
        result = self.run_local("量子力学是什么？")
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"])
        self.assertIsNone(result["project_id"])
        self.assertIn("音乐小课堂", result["message"])
        self.assertIn("你可以这样问我", result["message"])
        self.assertEqual(self.events[-1]["type"], "result")

    def test_style_list(self):
        result = self.run_local("8 种曲风有哪些？")
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"])
        self.assertIsNone(result["project_id"])
        for name in ("凯尔特民谣", "巴洛克", "摇滚", "古埃及", "现代融合"):
            self.assertIn(name, result["message"])
        # v1.2：24 种曲风 / 8 大类都列出来（含新子风格）
        for name in ("古风", "Lofi 低保真", "治愈钢琴", "史诗管弦", "英伦摇滚", "和风", "阿拉伯/中东"):
            self.assertIn(name, result["message"], f"曲风列表缺少 {name}")
        for cat in ("流行", "电子", "国风与融合", "世界民族", "摇滚与独立", "嘻哈/R&B", "纯音乐与氛围", "古典与戏剧"):
            self.assertIn(cat, result["message"], f"曲风列表缺少类别 {cat}")
        self.assertIn("24", result["message"])

    def test_new_style_question(self):
        result = self.run_local("古风有什么特点？")
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        self.assertIsNone(result["project_id"])
        self.assertIn("古风", result["message"])
        self.assertIn("国风与融合", result["message"])  # 风格卡里的 category
        self.assertIn("笛子", result["message"])
        self.assertIn("get_style_card", [e["tool"] for e in self.events if e.get("type") == "tool_start"])
        self.assertEqual([p["id"] for p in self.store.list()], [self.base_pid])


class TestLocalModify(AgentLocalBase):
    def test_energy_and_add_instrument(self):
        pid = self.clone_base()
        before = self.store.load(pid)
        b_before = next(s["energy"] for s in before["form"] if s["id"] == "B")
        revision_before = before["revision"]["count"]
        tracks_before = len(before["tracks"])

        result = self.run_local("B 段更活泼一点，加一把小提琴", None, pid)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["project_id"], pid)
        self.assertEqual(self.events[0]["steps"][1]["id"], "edit")
        self.assertEqual(self.events[-1]["type"], "result")

        # 工具顺序：revise(用户) → validate → (revise fix) → validate → render → cover → export
        seq = [e["tool"] for e in self.events if e.get("type") == "tool_start"]
        self.assertEqual(seq[0], "revise_song")
        self.assertEqual(seq[-1], "export_package")
        for name in ("validate_song", "render_preview", "make_title_cover", "export_package"):
            self.assertIn(name, seq)
        self.assertLess(seq.index("render_preview"), seq.index("make_title_cover"))
        self.assertLess(seq.index("make_title_cover"), seq.index("export_package"))
        validations = [e for e in self.events if e.get("type") == "validation"]
        self.assertGreaterEqual(len(validations), 1)
        self.assertTrue(validations[-1]["ok"], "修改后最终校验应通过")
        self.assertTrue(all(e["ok"] for e in self.events if e.get("type") == "tool_end"))
        self.assertFalse([e for e in self.events if e.get("type") == "warning"], self.events)

        # revision 事件：仅用户修改一次
        revisions = [e for e in self.events if e.get("type") == "revision"]
        self.assertEqual(len(revisions), 1, revisions)
        rev = revisions[0]
        self.assertTrue(rev["ok"])
        self.assertEqual(rev["project_id"], pid)
        types = [a["type"] for a in rev["actions"]]
        self.assertEqual(types, ["set_energy", "add_instrument"])
        self.assertIn("小提琴", rev["summary"])
        self.assertIn("B 段", rev["summary"])

        # 工程状态
        after = self.store.load(pid)
        b_after = next(s["energy"] for s in after["form"] if s["id"] == "B")
        self.assertGreater(b_after, b_before)
        self.assertAlmostEqual(b_after, min(1.0, b_before + 0.12), places=3)
        ids = [i["id"] for i in after["instruments"]]
        self.assertIn("fiddle", ids)
        self.assertEqual(len(after["tracks"]), tracks_before + 1)
        self.assertGreater(after["revision"]["count"], revision_before)
        last_history = after["revision"]["history"][-1]
        self.assertIn("summary", last_history)
        self.assertTrue(last_history["summary"])
        hist_types = [a.get("type") for a in last_history["actions"]]
        self.assertEqual(hist_types, ["set_energy", "add_instrument"])
        self.assertTrue(any(a.get("instrument_id") == "fiddle" for a in last_history["actions"]))
        self.assertNotEqual(after["updated_at"], before["updated_at"])
        from music_agent.music import validator

        self.assertEqual(validator.validate(after), [], "修改后的工程必须通过校验")

        # 文件更新
        midis = self.assert_files(pid, tracks_min=len(after["tracks"]))
        self.assertEqual(len(midis), len(after["tracks"]))

        # fix_issues 的 tool_end 摘要不能沿用上一次用户修改的 history 摘要
        task = None
        tool_ends = []
        for e in self.events:
            if e.get("type") == "tool_start":
                task = e
            elif e.get("type") == "tool_end" and e.get("tool") == "revise_song":
                args = (task or {}).get("args") or {}
                acts = args.get("actions") or []
                is_fix = bool(acts) and all(isinstance(a, dict) and a.get("type") == "fix_issues" for a in acts)
                if e.get("ok"):
                    tool_ends.append((is_fix, e.get("summary") or "", e.get("detail") or {}))
        fix_ends = [s for is_fix, s, _d in tool_ends if is_fix]
        # 修改后的校验可能一次通过（此时没有 fix_issues）；只要发生了 fix_issues，
        # 摘要必须说明“修了什么”，不能沿用上一次用户修改的 history 摘要。
        for s in fix_ends:
            self.assertTrue("自动修正" in s or "校验通过" in s, f"fix_issues 摘要不对：{s}")
            self.assertNotIn("改得更活泼", s)
            self.assertNotIn("加入小提琴", s)
        # 用户修改那一次 revise_song 的 tool_end 摘要应描述用户修改
        user_ends = [s for is_fix, s, _d in tool_ends if not is_fix]
        self.assertTrue(user_ends)
        self.assertTrue(any("小提琴" in s for s in user_ends), user_ends)

        # 交付说明
        msg = result["message"]
        for needle in ("改好了", "小提琴", "B 段", "制作包", "BPM", "试听"):
            self.assertIn(needle, msg, f"修改说明缺少：{needle}")
        self.assertNotIn("你的歌", msg)

    def test_new_title(self):
        pid = self.clone_base()
        before = self.store.load(pid)
        result = self.run_local("换一个标题", None, pid)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        after = self.store.load(pid)
        self.assertNotEqual(after["title"], before["title"])
        self.assertIn(after["title"], after["title_options"])
        self.assertEqual(after["revision"]["count"], before["revision"]["count"] + 1)
        self.assertEqual([a.get("type") for a in after["revision"]["history"][-1]["actions"]], ["new_title"])
        revisions = [e for e in self.events if e.get("type") == "revision"]
        self.assertEqual(len(revisions), 1)
        self.assertEqual(revisions[0]["actions"], [{"type": "new_title"}])
        self.assertIn(before["title"], result["message"])
        self.assertIn(after["title"], result["message"])
        self.assert_files(pid)
        # 封面/标题字段同步
        self.assertIn("title", after)
        self.assertTrue(after["cover"]["image"])

    def test_generic_drum_remove_maps_to_bodhran(self):
        pid = self.clone_base()
        before = self.store.load(pid)
        self.assertIn("bodhran", [i["id"] for i in before["instruments"]])
        result = self.run_local("不要鼓了", None, pid)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        after = self.store.load(pid)
        ids = [i["id"] for i in after["instruments"]]
        self.assertNotIn("bodhran", ids)
        self.assertEqual([i["id"] for i in after["instruments"]], [i["id"] for i in before["instruments"] if i["id"] != "bodhran"])
        revisions = [e for e in self.events if e.get("type") == "revision"]
        self.assertEqual(len(revisions), 1)
        self.assertEqual(revisions[0]["actions"], [{"type": "remove_instrument", "instrument_id": "bodhran"}])
        self.assertIn("宝思兰鼓", result["message"])
        self.assertTrue("移除" in result["message"] or "去掉" in result["message"])
        from music_agent.music import validator

        self.assertEqual(validator.validate(after), [])
        self.assert_files(pid)
        # 有适配提示 warning
        self.assertTrue(any("宝思兰鼓" in e.get("text", "") for e in self.events if e.get("type") == "warning"))

    def test_instrument_not_allowed_is_friendly(self):
        pid = self.clone_base()
        before = self.store.load(pid)
        result = self.run_local("加一把电吉他", None, pid)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], "应给友好提示而不是 error")
        self.assertEqual(result["project_id"], pid)
        self.assertEqual(self.events[-1]["type"], "result")
        self.assertIn("电吉他", result["message"])
        self.assertIn("凯尔特民谣", result["message"])
        self.assertIn("没有", result["message"])
        self.assertFalse([e for e in self.events if e.get("type") == "tool_start"], "预检不通过时不应改谱")
        after = self.store.load(pid)
        self.assertEqual(after["instruments"], before["instruments"])
        self.assertEqual(after["revision"]["count"], before["revision"]["count"])

    def test_remove_only_lead_is_friendly(self):
        pid = self.clone_base()
        before = self.store.load(pid)
        result = self.run_local("去掉锡笛", None, pid)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"])
        self.assertIn("唯一的主旋律", result["message"])
        self.assertIn("锡笛", result["message"])
        self.assertFalse([e for e in self.events if e.get("type") == "tool_start"])
        self.assertEqual(self.store.load(pid)["instruments"], before["instruments"])

    def test_unknown_instruction_is_friendly(self):
        pid = self.clone_base()
        before = self.store.load(pid)
        result = self.run_local("今天天气不错", None, pid)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"])
        self.assertEqual(result["project_id"], pid)
        self.assertIn("还没完全听懂", result["message"])
        self.assertIn("可以试试这样说", result["message"])
        self.assertIn("B 段更活泼一点", result["message"])
        self.assertFalse([e for e in self.events if e.get("type") == "tool_start"])
        after = self.store.load(pid)
        self.assertEqual(after["updated_at"], before["updated_at"], "未识别指令不应改动工程")
        self.assertEqual(after["revision"]["count"], before["revision"]["count"])

    def test_mixed_valid_and_invalid_actions(self):
        pid = self.clone_base()
        before = self.store.load(pid)
        # 节奏快一点（有效）+ 换成架子鼓（不能当主旋律，应跳过）+ 加一把小提琴（有效）
        result = self.run_local("节奏快一点，换成架子鼓，加一把小提琴", None, pid)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        after = self.store.load(pid)
        self.assertEqual(after["bpm"], before["bpm"] + 8)
        ids = [i["id"] for i in after["instruments"]]
        self.assertIn("fiddle", ids)
        self.assertNotIn("drum_kit", ids)
        revisions = [e for e in self.events if e.get("type") == "revision"]
        self.assertEqual(len(revisions), 1)
        self.assertEqual([a["type"] for a in revisions[0]["actions"]], ["set_bpm", "add_instrument"])
        self.assertIn("架子鼓", result["message"])
        self.assertTrue("不能当主旋律" in result["message"] or "没做成" in result["message"])
        self.assert_files(pid)

    def test_regenerate_section(self):
        pid = self.clone_base()
        before = self.store.load(pid)
        b_notes_before = [
            (n["start"], n["pitch"]) for t in before["tracks"] if t.get("role") == "lead" for n in t["notes"] if n.get("section") == "B"
        ]
        result = self.run_local("重新生成 B 段", None, pid)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        after = self.store.load(pid)
        b_after = [
            (n["start"], n["pitch"]) for t in after["tracks"] if t.get("role") == "lead" for n in t["notes"] if n.get("section") == "B"
        ]
        self.assertNotEqual(b_after, b_notes_before, "B 段音符应发生变化")
        hist = after["revision"]["history"][-1]["actions"]
        self.assertEqual([a.get("type") for a in hist], ["regenerate_section"])
        self.assertEqual(hist[0].get("section"), "B")
        revisions = [e for e in self.events if e.get("type") == "revision"]
        self.assertEqual(len(revisions), 1)
        self.assertEqual(revisions[0]["actions"], [{"type": "regenerate_section", "section": "B"}])
        self.assertIn("B 段", result["message"])
        from music_agent.music import validator

        self.assertEqual(validator.validate(after), [])
        self.assert_files(pid)

    def test_fix_request(self):
        pid = self.clone_base()
        before = self.store.load(pid)
        result = self.run_local("修复一下", None, pid)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"], result)
        self.assertIn("校验", result["message"])
        self.assertFalse([e for e in self.events if e.get("type") == "revision"], "修复不是用户修改，不发 revision 事件")
        after = self.store.load(pid)
        self.assertEqual(after["revision"]["count"], before["revision"]["count"], "fix_issues 不增加 revision.count")
        self.assertEqual(after["bpm"], before["bpm"])
        self.assertTrue(any(e.get("type") == "validation" for e in self.events))
        self.assert_files(pid)

    def test_knowledge_question_with_project(self):
        pid = self.clone_base()
        before = self.store.load(pid)
        result = self.run_local("B 段是什么？", None, pid)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"])
        self.assertEqual(result["project_id"], pid)
        self.assertIn("副歌", result["message"])
        self.assertIn("你问的", result["message"])
        self.assertFalse([e for e in self.events if e.get("type") == "tool_start"])
        after = self.store.load(pid)
        self.assertEqual(after["updated_at"], before["updated_at"])
        self.assertEqual(after["revision"]["count"], before["revision"]["count"])

    def test_style_change_is_explained(self):
        pid = self.clone_base()
        result = self.run_local("换成摇滚风格", None, pid)
        self.assert_well_formed_events(self.events)
        self.assertTrue(result["ok"])
        self.assertEqual(result["project_id"], pid)
        self.assertIn("换曲风", result["message"])
        self.assertIn("摇滚", result["message"])

    def test_missing_project_gives_error(self):
        result = self.run_local("B 段更活泼一点", None, "20990101-000000-abcdef")
        self.assert_well_formed_events(self.events)
        self.assertFalse(result["ok"])
        self.assertEqual(self.events[-1]["type"], "error")
        self.assertIn("没有找到作品", self.events[-1]["message"])


# ---------------------------------------------------------------------------
# 工具直调（结构、失败返回、知识工具）
# ---------------------------------------------------------------------------

class TestToolsDirect(unittest.TestCase):
    def setUp(self):
        self._tmp = _make_temp_dir("musicsmith-tools-")
        self.store = ProjectStore(self._tmp)
        self.events: list[dict] = []
        self.ctx = tools.ToolContext(self.store, None, self.events.append)
        self.ctx.names = tools.instrument_names_map()
        self.runner = tools.ToolRunner(self.ctx)

    def tearDown(self):
        _cleanup_dir(self._tmp)

    def test_get_style_card(self):
        r = self.runner.run("get_style_card", {"style_id": "celtic"})
        self.assertTrue(r["ok"], r)
        data = r["data"]
        self.assertEqual(data["id"], "celtic")
        self.assertEqual(data["name"], "凯尔特民谣")
        self.assertNotIn("music", data, "get_style_card 不应暴露 music 内部字段")
        for key in ("tagline", "description", "history", "sound", "rhythm", "instruments_guide", "focus_terms", "caveat", "sources", "default_instruments", "bpm_range", "default_key", "default_meter", "instruments"):
            self.assertIn(key, data, f"风格卡缺少字段：{key}")
        self.assertIn("凯尔特", r["summary"])
        # 事件
        self.assertEqual([e["type"] for e in self.events], ["tool_start", "tool_end"])
        self.assertEqual(self.events[0]["tool"], "get_style_card")
        self.assertEqual(self.events[0]["label"], "风格知识卡")
        self.assertEqual(self.events[1]["tool"], "get_style_card")
        self.assertTrue(self.events[1]["ok"])
        self.assertIn("detail", self.events[1])

    def test_get_style_card_unknown(self):
        r = self.runner.run("get_style_card", {"style_id": "nope"})
        self.assertFalse(r["ok"])
        self.assertEqual(r["data"], {})
        self.assertIn("没有找到曲风", r["error"])
        self.assertFalse(self.events[-1]["ok"])
        self.assertEqual(self.events[-1]["type"], "tool_end")

    def test_unknown_tool(self):
        r = self.runner.run("make_coffee", {})
        self.assertFalse(r["ok"])
        self.assertIn("没有叫", r["error"])
        self.assertEqual(self.events[-1]["type"], "tool_end")
        self.assertFalse(self.events[-1]["ok"])

    def test_tools_requiring_project_without_project(self):
        for name in ("validate_song", "revise_song", "render_preview", "make_title_cover", "export_package"):
            with self.subTest(name=name):
                self.events.clear()
                r = self.runner.run(name, {"actions": [{"type": "fix_issues"}]} if name == "revise_song" else {})
                self.assertFalse(r["ok"])
                self.assertIn("还没有作品", r["error"])
                self.assertEqual(self.events[-1]["type"], "tool_end")
                self.assertFalse(self.events[-1]["ok"])

    def test_compose_bad_style(self):
        r = self.runner.run("compose_song", {"style_id": "jazz"})
        self.assertFalse(r["ok"])
        self.assertIn("没有找到曲风", r["error"])
        self.assertEqual(self.store.list(), [], "失败的 compose 不应留下工程")

    def test_compose_without_lead_is_rejected_by_engine(self):
        r = self.runner.run("compose_song", {"style_id": "celtic", "instruments": ["bodhran"], "duration_seconds": 20})
        self.assertFalse(r["ok"])
        self.assertTrue(r["error"])
        self.assertIn("旋律", r["error"], "应提示需要至少一件旋律乐器")
        self.assertEqual(self.store.list(), [])

    def test_compose_advanced_args(self):
        r = self.runner.run(
            "compose_song",
            {
                "style_id": "baroque",
                "instruments": ["harpsichord", "flute"],
                "duration_seconds": 20,
                "key": "D",
                "mode": "dorian",
                "meter": "3/4",
                "emotion_arc": "rise",
                "seed": 5,
            },
        )
        self.assertTrue(r["ok"], r)
        project = self.store.load(self.ctx.project_id)
        self.assertEqual(project["key"], "D dorian")
        self.assertEqual(project["tonic"], "D")
        self.assertEqual(project["mode"], "dorian")
        self.assertEqual(project["key_display"], "D 多利亚调式")
        self.assertEqual(project["meter"], "3/4")
        self.assertEqual(project["emotion_arc"].get("id"), "rise")
        # 摘要与 data 也带进阶信息（trace/LLM 可见）
        self.assertIn("D 多利亚调式", r["summary"])
        self.assertIn("3/4", r["summary"])
        self.assertIn("情绪走向", r["summary"])
        self.assertEqual(r["data"]["key_display"], "D 多利亚调式")
        self.assertEqual(r["data"]["mode"], "dorian")
        self.assertEqual((r["data"]["emotion_arc"] or {}).get("id"), "rise")
        # 完整调性字符串 key 也支持："D dorian" 等价于 key D + mode dorian
        r2 = self.runner.run(
            "compose_song",
            {"style_id": "celtic", "instruments": ["tin_whistle", "harp"], "duration_seconds": 20, "key": "D dorian", "seed": 5},
        )
        self.assertTrue(r2["ok"], r2)
        self.assertEqual(self.store.load(self.ctx.project_id)["key"], "D dorian")
        # "auto" 视为未指定 → 风格默认
        r3 = self.runner.run(
            "compose_song",
            {
                "style_id": "celtic",
                "instruments": ["tin_whistle", "harp"],
                "duration_seconds": 20,
                "key": "auto",
                "mode": "auto",
                "meter": "auto",
                "emotion_arc": "auto",
                "seed": 5,
            },
        )
        self.assertTrue(r3["ok"], r3)
        p3 = self.store.load(self.ctx.project_id)
        self.assertEqual(p3["key"], "D major")
        self.assertEqual(p3["meter"], "6/8")
        self.assertEqual(p3["emotion_arc"].get("id"), "steady")

    def test_compose_invalid_advanced_errors(self):
        cases = [
            ({"mode": "bogus"}, "不支持的调式"),
            ({"key": "H"}, "不支持的调号"),
            ({"emotion_arc": "nope"}, "不支持的情绪走向"),
            ({"meter": "5/4"}, "拍号"),
        ]
        for extra, needle in cases:
            with self.subTest(extra=extra):
                self.events.clear()
                args = {"style_id": "celtic", "instruments": ["tin_whistle", "harp"], "duration_seconds": 20}
                args.update(extra)
                r = self.runner.run("compose_song", args)
                self.assertFalse(r["ok"], r)
                self.assertIn(needle, r["error"])
                self.assertIn("可选", r["error"])
                self.assertEqual(self.store.list(), [], "参数非法时不应留下工程")
                self.assertEqual(self.events[-1]["type"], "tool_end")
                self.assertFalse(self.events[-1]["ok"])
        # 3/4 不在 celtic 的可用拍号内 → 中文错误列出可选拍号
        r = self.runner.run("compose_song", {"style_id": "celtic", "meter": "3/4", "duration_seconds": 20})
        self.assertFalse(r["ok"])
        self.assertIn("3/4", r["error"])
        self.assertIn("6/8", r["error"])
        self.assertIn("4/4", r["error"])

    def test_compose_validate_revise_chain(self):
        r = self.runner.run("compose_song", {"style_id": "celtic", "instruments": ["tin_whistle", "harp"], "duration_seconds": 20, "seed": 42})
        self.assertTrue(r["ok"], r)
        pid = self.ctx.project_id
        self.assertTrue(pid)
        self.assertEqual(r["data"]["project_id"], pid)
        self.assertIn("tracks", r["data"], "compose 应返回轨道摘要")
        for track_brief in r["data"]["tracks"]:
            # 摘要里的 notes 是数量（int），不是完整音符列表
            self.assertIsInstance(track_brief["notes"], int)
            self.assertGreater(track_brief["notes"], 0)
            self.assertLess(track_brief["notes"], 5000)
        self.assertEqual(self.store.load(pid)["id"], pid)
        vr = self.runner.run("validate_song", {})
        self.assertTrue(vr["ok"])
        self.assertIn("issues", vr["data"])
        self.assertIn("passed", vr["data"])
        self.assertIn("errors", vr["data"])
        self.assertIn("warnings", vr["data"])
        validation_events = [e for e in self.events if e.get("type") == "validation"]
        self.assertEqual(len(validation_events), 1)
        self.assertEqual(validation_events[0]["attempt"], 1)
        self.assertEqual(validation_events[0]["ok"], vr["data"]["passed"])
        # 若初稿有问题，用 revise fix 后再 validate 必须通过
        if not vr["data"]["passed"]:
            rr = self.runner.run("revise_song", {"actions": [{"type": "fix_issues"}]})
            self.assertTrue(rr["ok"], rr)
            vr2 = self.runner.run("validate_song", {})
            self.assertTrue(vr2["data"]["passed"], vr2["data"]["issues"])
            self.assertEqual([e["attempt"] for e in self.events if e.get("type") == "validation"], [1, 2])
        self.ctx.project_id = pid

    def test_revise_bad_action_returns_error(self):
        self.runner.run("compose_song", {"style_id": "celtic", "instruments": ["tin_whistle", "harp"], "duration_seconds": 20, "seed": 42})
        r = self.runner.run("revise_song", {"actions": [{"type": "fly_to_moon"}]})
        self.assertFalse(r["ok"])
        self.assertTrue(r["error"])
        r2 = self.runner.run("revise_song", {"actions": []})
        self.assertFalse(r2["ok"])
        r3 = self.runner.run("revise_song", {"actions": "not-json"})
        self.assertFalse(r3["ok"])

    def test_fix_issues_summary_and_no_history(self):
        self.runner.run("compose_song", {"style_id": "celtic", "instruments": ["tin_whistle", "harp"], "duration_seconds": 20, "seed": 42})
        pid = self.ctx.project_id
        before = self.store.load(pid)
        vr = self.runner.run("validate_song", {})
        issue_count = len(vr["data"]["issues"])
        self.assertGreaterEqual(issue_count, 1, "draft 应有可修复提醒")
        self.assertIn("strong_beat_non_chord", {i["code"] for i in vr["data"]["issues"]})
        # 纯 fix_issues：摘要应说明修了多少项、什么类别；且不增加 revision.count / history
        r = self.runner.run("revise_song", {"actions": [{"type": "fix_issues"}]})
        self.assertTrue(r["ok"], r)
        self.assertIn("自动修正", r["summary"])
        self.assertIn(f"{issue_count} 项", r["summary"])
        self.assertIn("强拍", r["summary"])
        self.assertIn("自动修正", self.events[-1]["summary"])
        self.assertIn("自动修正", next(e["summary"] for e in reversed(self.events) if e["type"] == "tool_end"))
        after = self.store.load(pid)
        self.assertEqual(after["revision"]["count"], before["revision"]["count"])
        self.assertEqual(after["revision"]["history"], before["revision"]["history"])
        self.assertEqual(self.runner.run("validate_song", {})["data"]["issues"], [])
        # 无 issue 时再修：明确“无需修正”
        r2 = self.runner.run("revise_song", {"actions": [{"type": "fix_issues"}]})
        self.assertTrue(r2["ok"], r2)
        self.assertEqual(r2["summary"], "校验通过，无需修正")
        # 先做一次实质修改（写 history），再 fix_issues：不能复用上一次修改的 history 摘要
        r3 = self.runner.run("revise_song", {"actions": [{"type": "set_bpm", "value": 100}]})
        self.assertTrue(r3["ok"])
        self.assertIn("100 BPM", r3["summary"])
        r4 = self.runner.run("revise_song", {"actions": [{"type": "fix_issues"}]})
        self.assertTrue(r4["ok"])
        self.assertEqual(r4["summary"], "校验通过，无需修正", "fix_issues 不应沿用旧的 history 摘要")
        self.assertNotIn("100 BPM", r4["summary"])

    def test_instrument_names_are_clean_for_display(self):
        names = tools.instrument_names_map()
        self.assertEqual(names["fiddle"], "小提琴")
        self.assertEqual(names["tin_whistle"], "锡笛")
        for name in names.values():
            self.assertNotIn("（", name)
            self.assertNotIn("(", name)

    def test_get_music_terms(self):
        r = self.runner.run("get_music_terms", {})
        self.assertTrue(r["ok"])
        terms = r["data"]["terms"]
        self.assertGreaterEqual(len(terms), 10)
        self.assertIn("lexicon", r["data"])
        self.assertTrue(r["data"]["map"])
        r2 = self.runner.run("get_music_terms", {"topic": "动机"})
        self.assertTrue(r2["ok"])
        self.assertTrue(r2["data"]["matched"])
        names = [t["name"] for t in r2["data"]["terms"]]
        self.assertIn("动机", names)
        r3 = self.runner.run("get_music_terms", {"topic": "完全不存在的主题xyz"})
        self.assertTrue(r3["ok"])
        self.assertFalse(r3["data"]["matched"])
        self.assertGreaterEqual(len(r3["data"]["terms"]), 10)

    def test_make_title_cover_ensures_fields(self):
        # 直接手工造一个缺 title_options / cover 的工程，make_title_cover 应补齐并生成封面
        pid = "20990101-000000-abc123"
        project = {
            "id": pid,
            "title": "测试封面",
            "style": {"id": "celtic", "name": "凯尔特民谣", "name_en": "Celtic Folk", "tagline": "风从海上来", "palette": ["#1d3b2f", "#e8d8b0", "#c9823b", "#7fb3a3"], "keywords": ["celtic"]},
            "mood": "雨夜",
        }
        self.store.save(project)
        self.ctx.project_id = pid
        r = self.runner.run("make_title_cover", {})
        self.assertTrue(r["ok"], r)
        saved = self.store.load(pid)
        self.assertGreaterEqual(len(saved["title_options"]), 3)
        for key in ("image", "prompt", "palette", "scene", "tagline"):
            self.assertIn(key, saved["cover"])
        self.assertTrue((self.store.dir(pid) / "cover.png").is_file())
        self.assertTrue((self.store.dir(pid) / "cover_prompt.txt").is_file())
        self.assertIn("cover.png", r["data"]["files"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
