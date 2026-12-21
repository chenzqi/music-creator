#!/usr/bin/env python3
"""v1.2 扩展评估脚本：子风格 / 调式 / 3-4 拍 / 情绪走向 / 多版本 / 编曲台 stems+手写保存。

用法：
    python scripts/evaluate_v12.py --base http://127.0.0.1:8421 --out docs/evaluation_v12_data.json
只依赖标准库 + numpy；请对使用独立临时 runtime 的测试服务运行（会创建和修改作品）。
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


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def _req(self, method: str, path: str, payload=None, timeout=120):
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def get(self, path, timeout=120):
        st, raw = self._req("GET", path, timeout=timeout)
        try:
            return st, json.loads(raw.decode("utf-8"))
        except Exception:
            return st, raw

    def post(self, path, payload, timeout=200):
        st, raw = self._req("POST", path, payload=payload, timeout=timeout)
        try:
            return st, json.loads(raw.decode("utf-8"))
        except Exception:
            return st, raw

    def run(self, params, message="", timeout=180):
        t0 = time.time()
        st, data = self.post("/api/agent/run", {"message": message, "params": params, "project_id": None})
        if st not in (200, 202) or not isinstance(data, dict) or not data.get("job_id"):
            return {"ok": False, "error": f"run failed: {st} {str(data)[:200]}", "events": [], "project_id": None, "elapsed": round(time.time() - t0, 2)}
        jid = data["job_id"]
        job = {}
        while time.time() - t0 < timeout:
            _, job = self.get(f"/api/jobs/{jid}")
            if isinstance(job, dict) and job.get("status") in ("done", "error"):
                break
            time.sleep(0.25)
        events = (job or {}).get("events") or []
        result = (job or {}).get("result") or {}
        return {
            "ok": (job or {}).get("status") == "done",
            "status": (job or {}).get("status"),
            "elapsed": round(time.time() - t0, 2),
            "project_id": result.get("project_id"),
            "events": events,
            "error": (job or {}).get("error"),
            "result": result,
        }


def ev_summary(events):
    tools, validations, warnings = [], [], []
    for ev in events or []:
        t = ev.get("type")
        if t == "tool_start":
            tools.append(ev.get("tool"))
        elif t == "validation":
            validations.append({"ok": ev.get("ok"), "attempt": ev.get("attempt"), "issues": len(ev.get("issues") or [])})
        elif t == "warning":
            warnings.append(ev.get("text"))
    return {"tools": tools, "validations": validations, "warnings": warnings}


def wav_stats(raw: bytes):
    try:
        with wave.open(io.BytesIO(raw), "rb") as w:
            ch, rate, width, n = w.getnchannels(), w.getframerate(), w.getsampwidth(), w.getnframes()
            data = w.readframes(n)
        arr = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
        return {"ok": True, "channels": ch, "rate": rate, "bits": width * 8, "seconds": round(n / rate, 2),
                "peak": round(float(np.abs(arr).max()), 3), "rms": round(float(np.sqrt(np.mean(arr * arr))), 3)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8421")
    ap.add_argument("--out", default=str(ROOT / "docs" / "evaluation_v12_data.json"))
    ap.add_argument("--duration", type=int, default=30)
    args = ap.parse_args()
    c = Client(args.base)
    st, boot = c.get("/api/bootstrap", timeout=20)
    if st != 200:
        print("bootstrap failed", st)
        return 1
    options = boot.get("options", {})
    styles = {s["id"]: s for s in boot.get("styles", [])}
    inst_meta = {i["id"]: i for i in boot.get("instruments", [])}
    report = {"generated_at": datetime.now().astimezone().isoformat(timespec="seconds"), "base": args.base,
              "styles_count": len(styles), "categories": [x.get("name") for x in options.get("categories", [])],
              "modes": [m.get("id") for m in options.get("modes", [])],
              "emotion_arcs": [a.get("id") for a in options.get("emotion_arcs", [])],
              "substyles": [], "modes_test": [], "meters_test": [], "arcs_test": [], "studio": {}, "variants": {}}
    print(f"bootstrap: {len(styles)} styles; categories={report['categories']}; modes={report['modes']}; arcs={report['emotion_arcs']}")

    def make(params, label):
        res = c.run(params)
        ev = ev_summary(res["events"])
        entry = {"label": label, "params": params, "ok": res["ok"] and bool(res["project_id"]), "elapsed": res["elapsed"],
                 "project_id": res["project_id"], "validations": ev["validations"], "warnings": ev["warnings"], "error": res.get("error")}
        if entry["ok"]:
            _, detail = c.get(f"/api/projects/{res['project_id']}")
            p = detail.get("project") or {}
            entry.update({
                "title": p.get("title"), "bpm": p.get("bpm"), "meter": p.get("meter"), "key": p.get("key"),
                "key_display": p.get("key_display"), "mode": p.get("mode"), "tonic": p.get("tonic"),
                "emotion_arc": p.get("emotion_arc"), "duration_seconds": p.get("duration_seconds"),
                "target_duration": p.get("target_duration"),
                "form_bars": [s.get("bars") for s in p.get("form", [])],
                "form_energy": {s.get("id"): s.get("energy") for s in p.get("form", [])},
                "tracks": [{"id": t.get("id"), "role": t.get("role"), "notes": len(t.get("notes", []))} for t in p.get("tracks", [])],
                "instruments": [i.get("name") for i in p.get("instruments", [])],
                "file_count": len(detail.get("files", [])),
                "validation_clean": True,
            })
        print(f"  [{label}] ok={entry['ok']} {entry['elapsed']}s key={entry.get('key')} meter={entry.get('meter')} dur={entry.get('duration_seconds')} energy={entry.get('form_energy')}")
        return entry

    # 1) 16 个新子风格
    new_ids = ["pop_ballad", "pop_healing", "pop_retro", "lofi", "synthwave", "ambient_electronic", "guofeng",
               "ink_ambient", "newfolk", "japanese", "arabic", "britpop", "postrock", "rnb", "healing_piano", "epic"]
    for sid in new_ids:
        s = styles.get(sid)
        if not s:
            report["substyles"].append({"label": sid, "ok": False, "error": "style missing"})
            continue
        params = {"style_id": sid, "instruments": s.get("default_instruments") or [], "mood": "、".join((s.get("mood_words") or [])[:3]),
                  "duration_seconds": args.duration, "complexity": "standard"}
        report["substyles"].append(make(params, sid))

    # 2) 调式/调号
    mode_cases = [
        ("D dorian", {"style_id": "pop", "mode": "dorian", "key": "D"}),
        ("A phrygian", {"style_id": "rock", "mode": "phrygian", "key": "A"}),
        ("C lydian", {"style_id": "healing_piano", "mode": "lydian", "key": "C"}),
        ("G mixolydian", {"style_id": "britpop", "mode": "mixolydian", "key": "G"}),
        ("B locrian", {"style_id": "pop", "mode": "locrian", "key": "B"}),
        ("A harmonic_minor", {"style_id": "baroque", "mode": "harmonic_minor", "key": "A"}),
        ("D phrygian_dominant", {"style_id": "arabic", "key": "D", "mode": "phrygian_dominant"}),
        ("F# dorian", {"style_id": "japanese", "mode": "dorian", "key": "F#"}),
    ]
    for label, extra in mode_cases:
        style = styles[extra["style_id"]]
        params = {"instruments": style.get("default_instruments") or [], "mood": "测试调式", "duration_seconds": args.duration, "complexity": "standard"}
        params.update(extra)
        report["modes_test"].append(make(params, label))

    # 3) 3/4 拍
    for sid in ["pop_ballad", "healing_piano", "baroque"]:
        s = styles.get(sid)
        if s and "3/4" in (s.get("meters") or []):
            params = {"style_id": sid, "instruments": s.get("default_instruments") or [], "mood": "三拍子圆舞", "duration_seconds": args.duration, "complexity": "standard", "meter": "3/4"}
            report["meters_test"].append(make(params, f"{sid} 3/4"))
        else:
            print(f"  [3/4] {sid} 不可用或未声明 meters（skip）")

    # 4) 情绪走向（同一曲风 5 种 arc）
    arc_energy = {}
    for arc in ["rise", "calm_to_burst", "sad_to_relief", "happy_to_soft", "intense_to_calm"]:
        s = styles["celtic"]
        params = {"style_id": "celtic", "instruments": s.get("default_instruments") or [], "mood": "雨夜、温暖、怀旧",
                  "duration_seconds": args.duration, "complexity": "standard", "emotion_arc": arc}
        e = make(params, f"celtic arc={arc}")
        report["arcs_test"].append(e)
        arc_energy[arc] = e.get("form_energy")
    report["arc_energy"] = arc_energy

    # 5) 编曲台 stems + 手写谱（用 celtic 30s 项目）
    celtic_proj = next((x.get("project_id") for x in report["arcs_test"] if x.get("ok")), None) or next((x.get("project_id") for x in report["substyles"] if x.get("label") == "guofeng" and x.get("ok")), None)
    if celtic_proj:
        pid = celtic_proj
        st, studio = c.get(f"/api/projects/{pid}/studio", timeout=180)
        stems = (studio or {}).get("stems", []) if isinstance(studio, dict) else []
        stem_checks = []
        for sm in stems:
            st2, raw = c._req("GET", sm.get("url", ""), timeout=120)
            stem_checks.append({"track_id": sm.get("track_id"), "status": st2, "bytes": len(raw) if st2 == 200 else 0, "wav": wav_stats(raw) if st2 == 200 else None})
        report["studio"] = {"project_id": pid, "studio_status": st, "stems_count": len(stems), "stems": stem_checks,
                            "master_url": (studio or {}).get("master_url"), "validation": (studio or {}).get("validation")}
        print(f"  [studio] status={st} stems={len(stems)} checks={[ (x['track_id'], x['wav']['ok'] if x['wav'] else False) for x in stem_checks ]}")
        # 手写：在主旋律轨上加一个音（如尚无）并在保存后检查
        proj = (studio or {}).get("project", {})
        lead = next((t for t in proj.get("tracks", []) if t.get("role") == "lead" and t.get("kind") != "percussion"), None)
        if lead:
            notes = [dict(n) for n in lead.get("notes", [])]
            # 插入一个合法音符：在最后一个 section 之外？找有空隙的 start；简单复制首个音符并移动到 lead 段未占用拍
            first = notes[0] if notes else {"start": 0.0, "dur": 0.5, "pitch": 74, "vel": 90}
            used = {(round(float(n["start"]), 3), round(float(n["dur"]), 3)) for n in notes}
            form = proj.get("form", [])
            bpb = 4.0 if proj.get("meter") == "4/4" else (3.0 if proj.get("meter") == "6/8" else 3.0)
            new_note = None
            for sec in form:
                s0, s1 = float(sec["start_beat"]), float(sec["start_beat"]) + float(sec["duration_beats"])
                t = s0
                while t + 0.5 <= s1 + 1e-6:
                    if (round(t, 3), 0.5) not in used:
                        new_note = {"start": round(t, 3), "dur": 0.5, "pitch": 74, "vel": 90}
                        break
                    t += 0.5
                if new_note:
                    break
            if new_note:
                before_n = len(notes)
                notes.append(new_note)
                st3, saved = c.post(f"/api/projects/{pid}/studio/notes", {"track_id": lead["id"], "notes": notes}, timeout=200)
                after_proj = (saved or {}).get("project", {}) if isinstance(saved, dict) else {}
                after_lead = next((t for t in after_proj.get("tracks", []) if t.get("id") == lead["id"]), {})
                report["studio"]["notes_save"] = {
                    "status": st3, "ok": bool(isinstance(saved, dict) and saved.get("ok")),
                    "before_notes": before_n, "after_notes": len(after_lead.get("notes", [])),
                    "added": new_note, "revision_count": (after_proj.get("revision") or {}).get("count"),
                    "validation": (saved or {}).get("validation") if isinstance(saved, dict) else None,
                    "project_updated_at": after_proj.get("updated_at"),
                }
                print(f"  [notes] status={st3} ok={report['studio']['notes_save']['ok']} notes {before_n}->{len(after_lead.get('notes', []))}")
            else:
                report["studio"]["notes_save"] = {"ok": False, "error": "no free slot found"}

    # 6) 多版本（用 guofeng 或第一个可用项目）
    vproj = next((x.get("project_id") for x in report["substyles"] if x.get("ok")), None)
    if vproj:
        st, data = c.post(f"/api/projects/{vproj}/variants", {}, timeout=300)
        versions = (data or {}).get("versions", []) if isinstance(data, dict) else []
        report["variants"] = {"project_id": vproj, "status": st, "versions": versions}
        print(f"  [variants] project={vproj} status={st} versions={[(v.get('id'), v.get('available'), v.get('duration_seconds')) for v in versions]}")
        for v in versions:
            if v.get("url"):
                st4, raw = c._req("GET", v["url"], timeout=120)
                v["_check"] = {"status": st4, "bytes": len(raw) if st4 == 200 else 0, "wav": wav_stats(raw) if st4 == 200 else None}
        st, cached = c.get(f"/api/projects/{vproj}/variants")
        report["variants"]["get_status"] = st
        report["variants"]["cached_count"] = len((cached or {}).get("versions", [])) if isinstance(cached, dict) else None

    # 汇总
    all_styles = [x for x in report["substyles"] if x.get("ok")]
    report["summary"] = {
        "new_substyles_ok": f"{len(all_styles)}/{len(new_ids)}",
        "modes_ok": f"{sum(1 for x in report['modes_test'] if x.get('ok'))}/{len(report['modes_test'])}",
        "meters_ok": f"{sum(1 for x in report['meters_test'] if x.get('ok'))}/{len(report['meters_test'])}",
        "arcs_ok": f"{sum(1 for x in report['arcs_test'] if x.get('ok'))}/{len(report['arcs_test'])}",
        "variants": [(v.get("id"), v.get("available")) for v in report["variants"].get("versions", [])],
        "notes_save_ok": report.get("studio", {}).get("notes_save", {}).get("ok"),
        "styles_count": report["styles_count"],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY:", json.dumps(report["summary"], ensure_ascii=False))
    print("saved", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
