"""MIDI 导出（midi.py）测试：头、meta、通道、音符事件、文件名。"""
from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path

from test_audio_common import make_project, make_three_four_project, melodic_track, perc_track, tiny_project, workspace
from music_agent.audio.midi import DIVISION, build_midi_bytes, write_midis


def _vlq(data: bytes, pos: int):
    value = 0
    while True:
        b = data[pos]
        pos += 1
        value = (value << 7) | (b & 0x7F)
        if not (b & 0x80):
            break
    return value, pos


def parse_smf(data: bytes) -> dict:
    """极简 SMF 解析器（只解析本模块写出的 format 0 文件）。"""
    assert data[:4] == b"MThd", "缺少 MThd"
    header_len = struct.unpack(">I", data[4:8])[0]
    assert header_len == 6
    fmt, ntrks, division = struct.unpack(">HHH", data[8:14])
    pos = 8 + header_len
    assert data[pos:pos + 4] == b"MTrk", "缺少 MTrk"
    tlen = struct.unpack(">I", data[pos + 4:pos + 8])[0]
    end = pos + 8 + tlen
    assert end <= len(data) + 1
    p = pos + 8
    tick = 0
    events = []
    ended = False
    while p < end:
        delta, p = _vlq(data, p)
        tick += delta
        b = data[p]
        if b == 0xFF:
            kind = data[p + 1]
            length, p = _vlq(data, p + 2)
            payload = data[p:p + length]
            events.append({"tick": tick, "type": "meta", "kind": kind, "data": payload})
            p += length
            if kind == 0x2F:
                ended = True
                break
        elif b in (0xF0, 0xF7):
            length, p = _vlq(data, p + 1)
            p += length
        else:
            status = b
            p += 1
            hi = status & 0xF0
            if hi in (0xC0, 0xD0):
                d1 = data[p]
                p += 1
                events.append({"tick": tick, "type": "midi", "status": status, "channel": status & 0x0F, "data": (d1,)})
            else:
                d1, d2 = data[p], data[p + 1]
                p += 2
                events.append({"tick": tick, "type": "midi", "status": status, "channel": status & 0x0F, "data": (d1, d2)})
    return {"format": fmt, "ntracks": ntrks, "division": division, "events": events, "ended": ended}


class MidiTest(unittest.TestCase):
    def test_write_midis_files_and_header(self):
        project = make_project()
        with workspace() as tmp:
            paths = write_midis(project, tmp)
            self.assertEqual(paths, [
                "tracks/01_lead_tin_whistle.mid",
                "tracks/02_harmony_harp.mid",
                "tracks/03_bass_bass.mid",
                "tracks/04_rhythm_bodhran.mid",
            ])
            for rel in paths:
                path = Path(tmp) / rel
                self.assertTrue(path.is_file(), rel)
                data = path.read_bytes()
                self.assertEqual(data[:4], b"MThd")
                parsed = parse_smf(data)
                self.assertEqual(parsed["format"], 0)
                self.assertEqual(parsed["ntracks"], 1)
                self.assertEqual(parsed["division"], 480)
                self.assertTrue(parsed["ended"], "缺少 End of Track")
                # 每个文件只含单一通道；事件 tick 单调不减（解析器累加 delta，天然非负）
                self.assertEqual(parsed["events"][-1]["kind"], 0x2F)

    def test_meta_events_tempo_meter_key_name_program(self):
        project = make_project()
        parsed = parse_smf(build_midi_bytes(project, project["tracks"][0], 0))
        events = parsed["events"]
        metas = [e for e in events if e["type"] == "meta"]
        tempo = next(e for e in metas if e["kind"] == 0x51)["data"]
        self.assertEqual(int.from_bytes(tempo, "big"), 500000)  # 120 BPM
        timesig = next(e for e in metas if e["kind"] == 0x58)["data"]
        self.assertEqual(tuple(timesig), (4, 2, 24, 8))
        keysig = next(e for e in metas if e["kind"] == 0x59)["data"]
        self.assertEqual(tuple(keysig[0:1]) + tuple(keysig[1:2]), (2, 0))  # D major: 2 sharps, major
        name = next(e for e in metas if e["kind"] == 0x03)["data"].decode("utf-8")
        self.assertIn("主旋律", name)
        # 段落 marker
        markers = [e["data"].decode("utf-8") for e in metas if e["kind"] == 0x06]
        self.assertIn("前奏", markers)
        self.assertIn("B 段", markers)
        self.assertEqual(len(markers), 6)
        # program change（0xC0|ch）与第一个音符
        programs = [e for e in events if e["type"] == "midi" and (e["status"] & 0xF0) == 0xC0]
        self.assertEqual(len(programs), 1)
        self.assertEqual(programs[0]["channel"], 0)
        self.assertEqual(programs[0]["data"][0], 78)

    def test_note_events_match_track_exactly(self):
        project = make_project()
        for index, track in enumerate(project["tracks"]):
            parsed = parse_smf(build_midi_bytes(project, track, index))
            events = parsed["events"]
            ch = 9 if track["kind"] == "percussion" else track["channel"]
            ons = [e for e in events if e["type"] == "midi" and (e["status"] & 0xF0) == 0x90 and e["data"][1] > 0]
            offs = [e for e in events if e["type"] == "midi" and (e["status"] & 0xF0) == 0x80]
            self.assertEqual(len(ons), len(track["notes"]), track["id"])
            self.assertEqual(len(offs), len(track["notes"]), track["id"])
            self.assertTrue(all(e["channel"] == ch for e in ons + offs), track["id"])
            expected_on = sorted((int(round(n["start"] * DIVISION)), int(n["pitch"]), int(n.get("vel", 90))) for n in track["notes"])
            actual_on = sorted((e["tick"], e["data"][0], e["data"][1]) for e in ons)
            self.assertEqual(actual_on, expected_on, track["id"])
            expected_off = sorted(
                (max(int(round(n["start"] * DIVISION)) + 1, int(round((n["start"] + n["dur"]) * DIVISION))), int(n["pitch"]))
                for n in track["notes"]
            )
            actual_off = sorted((e["tick"], e["data"][0]) for e in offs)
            self.assertEqual(actual_off, expected_off, track["id"])
            # 每个 note on 都有对应 note off，且 tick 不早于 on
            on_map = {}
            for e in ons:
                on_map.setdefault(e["data"][0], []).append(e["tick"])
            for e in offs:
                ticks = on_map[e["data"][0]]
                self.assertTrue(any(t <= e["tick"] for t in ticks), "note off 早于 note on")

    def test_percussion_channel_9_and_program(self):
        project = make_project()
        track = project["tracks"][3]
        parsed = parse_smf(build_midi_bytes(project, track, 3))
        channels = {e["channel"] for e in parsed["events"] if e["type"] == "midi"}
        self.assertEqual(channels, {9})
        # 打击乐 note pitch 用 GM 键位（36/38/42）
        pitches = {e["data"][0] for e in parsed["events"] if e["type"] == "midi" and (e["status"] & 0xF0) == 0x90}
        self.assertEqual(pitches, {36, 38, 42})

    def test_68_meter_key_signature(self):
        project = make_project()
        project["meter"] = "6/8"
        project["bpm"] = 96
        project["key"] = "E minor"
        project["form"] = [dict(f, start_bar=i, start_beat=float(i * 3), duration_beats=3.0, bars=1) for i, f in enumerate(project["form"])]
        project["tracks"] = [melodic_track("recorder", [{"start": 0.0, "dur": 1.0, "pitch": 76, "vel": 90, "section": "A"}], program=74)]
        parsed = parse_smf(build_midi_bytes(project, project["tracks"][0]))
        metas = [e for e in parsed["events"] if e["type"] == "meta"]
        timesig = next(e for e in metas if e["kind"] == 0x58)["data"]
        self.assertEqual(tuple(timesig), (6, 3, 24, 8))
        keysig = next(e for e in metas if e["kind"] == 0x59)["data"]
        self.assertEqual((keysig[0], keysig[1]), (1, 1))  # E minor: 1 sharp, minor
        tempo = next(e for e in metas if e["kind"] == 0x51)["data"]
        self.assertEqual(int.from_bytes(tempo, "big"), 625000)

    def test_sanitized_filename_and_weird_notes(self):
        track = {"id": "lead / weird:id!", "name": "怪 id", "role": "lead", "instrument_id": "flute",
                 "kind": "melodic", "channel": 0, "program": 73, "gain": 0.9, "pan": 0.0,
                 "notes": [{"start": 0.0, "dur": 1.0, "pitch": 72, "vel": 90},
                           {"start": 1.0, "dur": 0.0, "pitch": 74, "vel": 90},
                           {"start": 1.0, "dur": 0.5, "pitch": 300, "vel": 200},
                           {"start": 2.0, "dur": 0.5, "pitch": "bad", "vel": 90}]}
        project = tiny_project([track], bpm=120, total_beats=8.0)
        with workspace() as tmp:
            paths = write_midis(project, tmp)
            self.assertEqual(len(paths), 1)
            self.assertTrue(paths[0].startswith("tracks/01_lead_"))
            self.assertTrue(paths[0].endswith(".mid"))
            self.assertNotIn(" ", paths[0])
            self.assertTrue((Path(tmp) / paths[0]).is_file())
            parsed = parse_smf((Path(tmp) / paths[0]).read_bytes())
            ons = [e for e in parsed["events"] if e["type"] == "midi" and (e["status"] & 0xF0) == 0x90]
            # 有效音符：pitch 72（正常）、pitch 74 时长 0 → 修正为 0.1 拍；300 与 "bad" 被跳过
            self.assertEqual(len(ons), 2)
            self.assertEqual({e["data"][0] for e in ons}, {72, 74})

    def test_no_tracks_returns_empty_and_creates_dir(self):
        project = make_project()
        project["tracks"] = []
        with workspace() as tmp:
            paths = write_midis(project, tmp)
            self.assertEqual(paths, [])
            self.assertTrue((Path(tmp) / "tracks").is_dir())


class MidiV12Test(unittest.TestCase):
    def _key_signature(self, project: dict):
        parsed = parse_smf(build_midi_bytes(project, project["tracks"][0]))
        metas = [e for e in parsed["events"] if e["type"] == "meta"]
        ks = next(e for e in metas if e["kind"] == 0x59)["data"]
        return struct.unpack(">bB", ks)

    def test_v12_modes_key_signature(self):
        """新调式的 MIDI 调号 = 该调式“母大调”的调号（mi: minor/harmonic_minor/phrygian_dominant 记 1）。"""
        cases = [
            ("D major", "major", (2, 0)), ("E minor", "minor", (1, 1)),
            ("D dorian", "dorian", (0, 0)), ("A phrygian", "phrygian", (-1, 0)),
            ("C lydian", "lydian", (1, 0)), ("G mixolydian", "mixolydian", (0, 0)),
            ("B locrian", "locrian", (0, 0)), ("A harmonic_minor", "harmonic_minor", (0, 1)),
            ("D phrygian_dominant", "phrygian_dominant", (-2, 1)),
        ]
        note = [{"start": 0.0, "dur": 1.0, "pitch": 60, "vel": 90, "section": "A"}]
        for key, mode, expected in cases:
            for with_mode in (True, False):
                project = tiny_project([melodic_track("piano", note)], bpm=120, total_beats=4.0)
                project["key"] = key
                if with_mode:
                    project["mode"] = mode
                else:
                    project.pop("mode", None)
                self.assertEqual(self._key_signature(project), expected, f"{key} (mode字段={with_mode})")
        # 旧项目无 mode / 无 scale 时也按 key 解析
        project = make_project()
        project["key"] = "D dorian"
        project.pop("mode", None)
        self.assertEqual(self._key_signature(project), (0, 0))
        # 非法/未知调式后缀 → 回退大调调号（不崩）
        project = make_project()
        project["key"] = "D whatever_mode"
        project.pop("mode", None)
        self.assertEqual(self._key_signature(project), (2, 0))

    def test_v12_34_time_signature_markers_and_ticks(self):
        project = make_three_four_project()
        parsed = parse_smf(build_midi_bytes(project, project["tracks"][0]))
        metas = [e for e in parsed["events"] if e["type"] == "meta"]
        timesig = next(e for e in metas if e["kind"] == 0x58)["data"]
        self.assertEqual(tuple(timesig), (3, 2, 24, 8))  # 3/4 → 分子 3、分母 4（dd=2）
        markers = [(e["tick"], e["data"].decode("utf-8")) for e in metas if e["kind"] == 0x06]
        self.assertEqual(len(markers), 6)
        # 段落起点（拍）→ tick：intro 0、A 3 拍、A2 9 拍、B 15 拍、A3 21 拍、outro 27 拍
        self.assertEqual([t for t, _ in markers], [0, 3 * DIVISION, 9 * DIVISION, 15 * DIVISION, 21 * DIVISION, 27 * DIVISION])
        self.assertEqual([name for _, name in markers], ["前奏", "A 段", "A′ 段", "B 段", "A″ 段", "尾奏"])
        ons = sorted((e["tick"], e["data"][0]) for e in parsed["events"] if e["type"] == "midi" and (e["status"] & 0xF0) == 0x90)
        lead = project["tracks"][0]["notes"]
        self.assertEqual(len(ons), len(lead))
        # 第 1 小节有 6 个八分音符（每 0.5 拍 = 240 ticks）
        self.assertEqual([t for t, _ in ons[:6]], [0, 240, 480, 720, 960, 1200])
        # 3/4 的 lead 音符 tick 与 start*480 一致
        self.assertEqual(ons, sorted((int(round(n["start"] * DIVISION)), int(n["pitch"])) for n in lead))
        # 所有音符合法（tick 非负、音高 0..127）
        self.assertTrue(all(0 <= p <= 127 for _, p in ons))

    def test_v12_all_24_style_tracks_midi_ok(self):
        """不同拍号/调式/新风格（含 6/8、3/4、4/4）的工程都能量出合法 MIDI。"""
        from test_audio_common import V12_STYLE_ORDER, v12_style_project

        for sid in V12_STYLE_ORDER:
            project = v12_style_project(sid)
            with workspace() as tmp:
                paths = write_midis(project, tmp)
                self.assertEqual(len(paths), len(project["tracks"]), sid)
                for rel in paths:
                    data = (Path(tmp) / rel).read_bytes()
                    parsed = parse_smf(data)
                    self.assertEqual(parsed["format"], 0, sid)
                    self.assertTrue(parsed["ended"], sid)
                    self.assertEqual(parsed["division"], 480, sid)


if __name__ == "__main__":
    unittest.main()
