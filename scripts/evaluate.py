#!/usr/bin/env python3
"""端到端评估脚本：对运行中的 MuseSmith 服务做 8 风格生成、知识问答、局部修改测试。

用法：
    python scripts/evaluate.py --base http://127.0.0.1:8420
    python scripts/evaluate.py --base http://127.0.0.1:8421 --duration 60 --out docs/evaluation_data.json

只依赖标准库 + numpy（音频指标），不修改工程；测试作品会留在服务端作品集里。
"""
from __future__ import annotations

import argparse
import io
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

STYLE_MOODS = {
    "celtic": "雨夜、温暖、怀旧",
    "medieval": "古卷、神秘、悠远",
    "baroque": "清晨、明亮、宫廷",
    "egyptian": "沙丘、神秘、月光",
    "opera": "戏剧、深情、辉煌",
    "rock": "热血、现场、不羁",
    "pop": "夏夜、心动、轻快",
    "fusion": "霓虹、国风、未来",
}


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def _request(self, method: str, path: str, payload=None, timeout=60):
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()

    def get_json(self, path: str, timeout=60):
        status, _, raw = self._request("GET", path, timeout=timeout)
        return status, json.loads(raw.decode("utf-8"))

    def post_json(self, path: str, payload, timeout=60):
        status, _, raw = self._request("POST", path, payload=payload, timeout=timeout)
        return status, json.loads(raw.decode("utf-8"))

    def get_bytes(self, path: str, timeout=120):
        status, headers, raw = self._request("GET", path, timeout=timeout)
        return status, headers, raw

    def run(self, payload, timeout=240):
        t0 = time.time()
        status, data = self.post_json("/api/agent/run", payload)
        if status not in (200, 202) or not data.get("job_id"):
            return {"ok": False, "error": f"POST /api/agent/run failed: {status} {data}", "events": [], "elapsed": round(time.time() - t0, 2), "result": None}
        job_id = data["job_id"]
        last = None
        while time.time() - t0 < timeout:
            _, job = self.get_json(f"/api/jobs/{job_id}")
            last = job
            if job.get("status") in ("done", "error"):
                return {
                    "ok": job.get("status") == "done",
                    "status": job.get("status"),
                    "events": job.get("events", []),
                    "result": job.get("result"),
                    "error": job.get("error"),
                    "elapsed": round(time.time() - t0, 2),
                }
            time.sleep(0.25)
        return {"ok": False, "status": "timeout", "events": (last or {}).get("events", []), "result": None, "error": "timeout", "elapsed": round(time.time() - t0, 2)}


def summarize_events(events: list[dict]) -> dict:
    out = {
        "plan_steps": 0,
        "tools": [],
        "validations": [],
        "warnings": [],
        "revisions": [],
        "render_ms": None,
        "cover_ms": None,
        "export_ms": None,
        "result_message": "",
    }
    for ev in events:
        t = ev.get("type")
        if t == "plan":
            out["plan_steps"] = len(ev.get("steps") or [])
        elif t == "tool_start":
            out["tools"].append(ev.get("tool"))
        elif t == "tool_end":
            if ev.get("tool") == "render_preview":
                out["render_ms"] = ev.get("elapsed_ms")
            elif ev.get("tool") == "make_title_cover":
                out["cover_ms"] = ev.get("elapsed_ms")
            elif ev.get("tool") == "export_package":
                out["export_ms"] = ev.get("elapsed_ms")
        elif t == "validation":
            out["validations"].append({"ok": ev.get("ok"), "attempt": ev.get("attempt"), "issues": len(ev.get("issues") or [])})
        elif t == "warning":
            out["warnings"].append(ev.get("text"))
        elif t == "revision":
            out["revisions"].append(ev.get("summary"))
        elif t == "result":
            out["result_message"] = ev.get("message") or ""
    return out


def analyze_audio(raw: bytes) -> dict:
    with wave.open(io.BytesIO(raw), "rb") as w:
        ch = w.getnchannels()
        rate = w.getframerate()
        width = w.getsampwidth()
        frames = w.getnframes()
        samples = w.readframes(frames)
    arr = np.frombuffer(samples, dtype="<i2").astype(np.float32) / 32768.0
    return {
        "channels": ch,
        "sample_rate": rate,
        "bits": width * 8,
        "seconds": round(frames / rate, 2),
        "peak": round(float(np.abs(arr).max()), 3),
        "rms": round(float(np.sqrt(np.mean(arr * arr))), 3),
    }


def note_key(n: dict) -> tuple:
    return (round(float(n.get("start", 0)), 4), round(float(n.get("dur", 0)), 4), int(n.get("pitch", 0)))


def lead_notes(project: dict, section: str) -> list[tuple]:
    for tr in project.get("tracks", []):
        if tr.get("role") == "lead":
            return [note_key(n) for n in tr.get("notes", []) if n.get("section") == section]
    return []


def all_section_notes(project: dict, section: str, only_track_ids=None) -> list[tuple]:
    out = []
    for tr in project.get("tracks", []):
        if only_track_ids is not None and tr.get("id") not in only_track_ids:
            continue
        for n in tr.get("notes", []):
            if n.get("section") == section:
                out.append((tr.get("id"),) + note_key(n))
    return sorted(out)


def diff_ratio(a: list, b: list) -> float:
    sa, sb = set(a), set(b)
    if not sa and not sb:
        return 0.0
    return round(1.0 - len(sa & sb) / max(1, len(sa | sb)), 3)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8420")
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--styles", default="celtic,medieval,baroque,egyptian,opera,rock,pop,fusion")
    parser.add_argument("--out", default=str(ROOT / "docs" / "evaluation_data.json"))
    parser.add_argument("--skip-revisions", action="store_true")
    args = parser.parse_args()

    client = Client(args.base)
    status, boot = client.get_json("/api/bootstrap", timeout=20)
    if status != 200:
        print(f"无法连接服务 {args.base}: {status}")
        return 1
    style_map = {s["id"]: s for s in boot.get("styles", [])}
    inst_map = {i["id"]: i for i in boot.get("instruments", [])}
    selected_styles = [s.strip() for s in args.styles.split(",") if s.strip()]
    print(f"MuseSmith 评估 @ {args.base} | {datetime.now().isoformat(timespec='seconds')} | duration={args.duration}s")

    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "base": args.base,
        "target_duration": args.duration,
        "app_version": (client.get_json("/api/health")[1] or {}).get("version"),
        "llm": boot.get("config", {}).get("mode"),
        "generation": [],
        "knowledge": [],
        "revisions": [],
    }
    project_ids: dict[str, str] = {}

    # ---------- 1. 8 风格生成 ----------
    for style_id in selected_styles:
        style = style_map.get(style_id)
        if not style:
            print(f"skip unknown style {style_id}")
            continue
        params = {
            "style_id": style_id,
            "instruments": list(style.get("default_instruments") or []),
            "mood": STYLE_MOODS.get(style_id, "、".join((style.get("mood_words") or [])[:3])),
            "duration_seconds": args.duration,
            "complexity": "standard",
        }
        payload = {"message": "", "params": params, "project_id": None}
        t0 = time.time()
        res = client.run(payload)
        ev = summarize_events(res["events"])
        entry = {
            "style_id": style_id,
            "style_name": style["name"],
            "mood": params["mood"],
            "ok": res["ok"] and bool(res.get("result", {}).get("project_id") if res.get("result") else None),
            "elapsed_s": res["elapsed"],
            "plan_steps": ev["plan_steps"],
            "tools": ev["tools"],
            "validations": ev["validations"],
            "warnings": ev["warnings"],
            "render_ms": ev["render_ms"],
            "cover_ms": ev["cover_ms"],
            "export_ms": ev["export_ms"],
            "result_message_len": len(ev["result_message"]),
            "error": res.get("error"),
        }
        if entry["ok"]:
            pid = res["result"]["project_id"]
            project_ids[style_id] = pid
            entry["project_id"] = pid
            _, detail = client.get_json(f"/api/projects/{pid}")
            p = detail["project"]
            entry.update({
                "title": p.get("title"),
                "bpm": p.get("bpm"),
                "meter": p.get("meter"),
                "key": p.get("key"),
                "target_duration": p.get("target_duration"),
                "duration_seconds": round(float(p.get("duration_seconds") or 0), 2),
                "duration_deviation_pct": round((float(p.get("duration_seconds") or 0) - args.duration) / args.duration * 100, 1),
                "form_bars": [s.get("bars") for s in p.get("form", [])],
                "form_sections": len(p.get("form", [])),
                "instruments": [i.get("name") for i in p.get("instruments", [])],
                "tracks": [{"id": t.get("id"), "role": t.get("role"), "notes": len(t.get("notes", []))} for t in p.get("tracks", [])],
                "motif": [n.get("name") for n in (p.get("motif") or {}).get("notes", [])],
                "revision_count": (p.get("revision") or {}).get("count"),
                "files": [{"path": f.get("path"), "size": f.get("size")} for f in detail.get("files", [])],
                "file_count": len(detail.get("files", [])),
                "guide_chars": len(detail.get("guide", "")),
                "score_chars": len(detail.get("score", "")),
                "zip_url": detail.get("zip_url"),
            })
            # 文件/音频/封面/zip 完整性
            file_paths = {f["path"] for f in detail.get("files", [])}
            entry["has_expected_files"] = {"preview.wav", "cover.png", "score.md", "guide.md", "titles.txt", "suno_prompt.txt", "cover_prompt.txt", "README.md"}.issubset(file_paths)
            try:
                st, _, wav = client.get_bytes(f"/files/{pid}/preview.wav")
                audio = analyze_audio(wav) if st == 200 else {"error": st}
            except Exception as exc:  # noqa: BLE001
                audio = {"error": str(exc)}
            entry["audio"] = audio
            try:
                st, _, cover = client.get_bytes(f"/files/{pid}/cover.png")
                entry["cover_bytes"] = len(cover) if st == 200 else 0
                entry["cover_magic_ok"] = cover[:8] == b"\x89PNG\r\n\x1a\n" if st == 200 else False
            except Exception as exc:  # noqa: BLE001
                entry["cover_error"] = str(exc)
            try:
                _, _, zip_bytes = client.get_bytes(detail.get("zip_url") or f"/api/projects/{pid}/package.zip")
                entry["zip_bytes"] = len(zip_bytes)
                entry["zip_magic_ok"] = zip_bytes[:2] == b"PK"
            except Exception as exc:  # noqa: BLE001
                entry["zip_error"] = str(exc)
        else:
            entry["result"] = res.get("result")
        report["generation"].append(entry)
        fixed = sum(v["issues"] for v in entry["validations"] if not v["ok"])
        render_s = (entry.get("render_ms") or 0) / 1000
        print(f"  [{style_id:8s}] ok={entry['ok']} {entry['elapsed_s']:5.1f}s render={render_s:4.1f}s "
              f"dur={entry.get('duration_seconds')}s dev={entry.get('duration_deviation_pct')}% "
              f"validations={entry['validations']} track={len(entry.get('tracks', []))} files={entry.get('file_count')}")

    # ---------- 2. 知识问答 ----------
    questions = [
        ("style", "介绍一下巴洛克音乐的特点和常用乐器，适合零基础听什么？"),
        ("concept", "动机、乐句和曲式分别是什么？能举例子吗？"),
        ("caveat", "古埃及风格的音乐是真实还原的吗？要注意什么？"),
    ]
    for kind, q in questions:
        res = client.run({"message": q, "params": None, "project_id": None})
        ev = summarize_events(res["events"])
        report["knowledge"].append({
            "kind": kind,
            "question": q,
            "ok": res["ok"],
            "elapsed_s": res["elapsed"],
            "project_id": (res.get("result") or {}).get("project_id"),
            "answer_chars": len(ev["result_message"]),
            "preview": ev["result_message"][:160],
        })
        print(f"  [knowledge:{kind}] ok={res['ok']} {res['elapsed']}s chars={len(ev['result_message'])} pid={(res.get('result') or {}).get('project_id')}")

    # ---------- 3. 修改流程 ----------
    if not args.skip_revisions:
        cases = [
            ("celtic", "B 段更活泼一点，加一把小提琴", "energy+add"),
            ("pop", "情绪改成夏夜、微醺，换一个标题", "mood+title"),
            ("rock", "B 段更激烈一点，节奏快一点", "energy+bpm"),
            ("baroque", "把长笛换成小提琴", "replace_lead"),
        ]
        for style_id, instruction, label in cases:
            pid = project_ids.get(style_id)
            if not pid:
                continue
            _, before_detail = client.get_json(f"/api/projects/{pid}")
            before = before_detail["project"]
            res = client.run({"message": instruction, "params": None, "project_id": pid})
            ev = summarize_events(res["events"])
            _, after_detail = client.get_json(f"/api/projects/{pid}")
            after = after_detail["project"]
            entry = {
                "style_id": style_id,
                "label": label,
                "instruction": instruction,
                "ok": res["ok"],
                "elapsed_s": res["elapsed"],
                "revision_count_before": (before.get("revision") or {}).get("count"),
                "revision_count_after": (after.get("revision") or {}).get("count"),
                "title_before": before.get("title"),
                "title_after": after.get("title"),
                "instruments_before": [i.get("name") for i in before.get("instruments", [])],
                "instruments_after": [i.get("name") for i in after.get("instruments", [])],
                "tracks_before": [t.get("id") for t in before.get("tracks", [])],
                "tracks_after": [t.get("id") for t in after.get("tracks", [])],
                "energy_before": {s["id"]: s.get("energy") for s in before.get("form", [])},
                "energy_after": {s["id"]: s.get("energy") for s in after.get("form", [])},
                "bpm_before": before.get("bpm"),
                "bpm_after": after.get("bpm"),
                "mood_before": before.get("mood"),
                "mood_after": after.get("mood"),
                "validations": ev["validations"],
                "warnings": ev["warnings"],
                "revision_events": ev["revisions"],
                "render_ms": ev["render_ms"],
                "tools": ev["tools"],
                "error": res.get("error"),
                "result_message_len": len(ev["result_message"]),
            }
            # 段级差异：B 段主旋律变化比例；目标段外（仅比较修改前已存在的轨道，新增乐器按设计会演奏全曲）是否保持
            target = "B" if ("B 段" in instruction) else ("A" if "A 段" in instruction else None)
            before_ids = [t.get("id") for t in before.get("tracks", [])]
            after_ids = [t.get("id") for t in after.get("tracks", [])]
            entry["tracks_added"] = [tid for tid in after_ids if tid not in before_ids]
            entry["tracks_removed"] = [tid for tid in before_ids if tid not in after_ids]
            if target:
                b_lead_before = lead_notes(before, target)
                b_lead_after = lead_notes(after, target)
                entry["target_section"] = target
                entry["target_lead_note_diff_ratio"] = diff_ratio(b_lead_before, b_lead_after)
                entry["target_lead_notes_before"] = len(b_lead_before)
                entry["target_lead_notes_after"] = len(b_lead_after)
                same_others = True
                changed_sections = []
                for sec in ("intro", "A", "A2", "B", "A3", "outro"):
                    if sec == target:
                        continue
                    if all_section_notes(before, sec, before_ids) != all_section_notes(after, sec, before_ids):
                        same_others = False
                        changed_sections.append(sec)
                entry["other_sections_unchanged"] = same_others
                entry["other_sections_changed"] = changed_sections
                entry["other_sections_compare_note"] = "仅比较修改前已存在的轨道；新增乐器按设计会为全曲生成声部"
            else:
                # 没有指定段落（如改情绪/标题、换主奏）：检查修改前已存在的轨道音符是否保持不变
                same_all = all(
                    all_section_notes(before, sec, before_ids) == all_section_notes(after, sec, before_ids)
                    for sec in ("intro", "A", "A2", "B", "A3", "outro")
                )
                entry["all_existing_tracks_unchanged"] = same_all
            report["revisions"].append(entry)
            print(f"  [revision:{style_id}/{label}] ok={entry['ok']} {entry['elapsed_s']}s textchange={entry.get('target_lead_note_diff_ratio')} others_same={entry.get('other_sections_unchanged', entry.get('all_existing_tracks_unchanged'))} "
                  f"added={entry['tracks_added']} tracks {entry['tracks_before']} -> {entry['tracks_after']} title {entry['title_before']} -> {entry['title_after']}")

    # ---------- 4. 汇总 ----------
    gens = [g for g in report["generation"] if g.get("ok")]
    summary = {
        "styles_requested": len(report["generation"]),
        "styles_ok": len(gens),
        "success_rate": round(len(gens) / max(1, len(report["generation"])), 3),
        "avg_job_seconds": round(statistics.mean([g["elapsed_s"] for g in gens]), 2) if gens else None,
        "avg_render_seconds": round(statistics.mean([(g.get("render_ms") or 0) / 1000 for g in gens]), 2) if gens else None,
        "avg_duration_deviation_abs_pct": round(statistics.mean([abs(g.get("duration_deviation_pct", 0)) for g in gens]), 1) if gens else None,
        "max_duration_deviation_abs_pct": round(max([abs(g.get("duration_deviation_pct", 0)) for g in gens]), 1) if gens else None,
        "warnings_fixed_total": sum(sum(v["issues"] for v in g.get("validations", []) if not v["ok"]) for g in gens),
        "all_expected_files": all(g.get("has_expected_files") for g in gens),
        "all_audio_valid": all(isinstance(g.get("audio"), dict) and g["audio"].get("peak", 0) > 0.5 and g["audio"].get("rms", 0) > 0.02 and not g["audio"].get("error") for g in gens),
        "all_zips_ok": all(g.get("zip_magic_ok") for g in gens),
        "knowledge_ok": sum(1 for k in report["knowledge"] if k["ok"]),
        "revisions_ok": sum(1 for r in report["revisions"] if r["ok"]),
        "revisions_total": len(report["revisions"]),
    }
    report["summary"] = summary
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nSUMMARY:", json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"saved {out}")
    return 0 if summary["styles_ok"] == len(report["generation"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
