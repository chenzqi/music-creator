"""谱梦师 MuseSmith 的 HTTP 服务（标准库 ThreadingHTTPServer，无第三方依赖）。

API 一览（docs/CONTRACT.md §6.6）：
    GET  /                                   web/index.html
    GET  /static/<name>                      web/ 静态资源（防目录穿越）
    GET  /favicon.ico                        204 或 web/favicon.ico
    GET  /api/health                         {"ok":true,"version","app"}
    GET  /api/bootstrap                      styles / instruments / lexicon / config（不含 Key）
    GET  /api/config                         llm_configured / base_url / model / mode（不含 Key）
    POST /api/config/test                    极短请求测试连通性（20s 超时，错误不含 Key）
    POST /api/agent/run                      创建 job（线程 + 内存事件列表）→ {"ok","job_id"}
    GET  /api/jobs/<job_id>                  轮询 job：status/events/result/error
    GET  /api/projects                       作品集摘要（updated_at 倒序）
    GET  /api/projects/<id>                  工程详情 + files + guide/score + zip_url
    GET  /api/projects/<id>/package.zip      下载制作包 zip（ASCII 安全文件名 + UTF-8 回退）
    GET  /files/<id>/<relpath>               工程文件（白名单 + 防穿越；支持 Range、?download=1）
    DELETE /api/projects/<id>                删除作品（清理作品集）
    GET  /api/config/test                    （不支持，405/404）

所有 JSON 均为 UTF-8；错误统一 {"ok": false, "error": "中文"} + 合理状态码。
日志只打印方法/路径/状态码，绝不打印请求体、Authorization 或 API Key。
"""
from __future__ import annotations

import json
import math
import mimetypes
import os
import re
import secrets
import shutil
import sys
import threading
import time
import traceback
import urllib.parse
import wave
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import config
from .agent import runtime as agent_runtime
from .agent.llm import redact, test_llm_connection
from .agent.song_options import load_song_options
from .store import InvalidProjectIdError, ProjectNotFoundError, ProjectStore, is_valid_project_id, now_iso

MAX_BODY_BYTES = 1_000_000
MAX_MESSAGE_CHARS = 20_000
MAX_JOBS = 200

# 静态资源与工程文件的 MIME 映射（不依赖系统 mimetypes，保证跨平台一致）
EXT_MIME = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".mid": "audio/midi",
    ".midi": "audio/midi",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".zip": "application/zip",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
}

# 工程目录里允许通过 /files 下载/查看的文件白名单（防止越权读 project.json 等）
ALLOWED_FILES = {
    "preview.wav",
    "cover.png",
    "cover_prompt.txt",
    "score.md",
    "guide.md",
    "titles.txt",
    "suno_prompt.txt",
    "README.md",
}
TRACK_FILE_RE = re.compile(r"^tracks/[A-Za-z0-9_.\-]+\.mid$")
# v1.2：编曲台分轨音频与多版本产物（仅允许这两类固定形态；隐藏文件/非法路径一律拒绝）
STEM_FILE_RE = re.compile(r"^stems/[A-Za-z0-9_.\-]+\.wav$")
VARIANT_FILE_RE = re.compile(
    r"^variants/(full|simple|accompaniment|no_drums|climax)/(?:preview\.wav|tracks/[A-Za-z0-9_.\-]+\.mid)$"
)
STEMS_STATE_FILE = ".stems_state.json"
VARIANTS_INDEX = "variants/index.json"
VARIANT_SPECS = [
    ("simple", "精简版", "配器更清爽、层次更简洁的版本（同曲风/乐器/速度/调式，simple 编配）"),
    ("accompaniment", "纯伴奏", "去掉主旋律轨，只保留和声、低音与节奏，适合自己来演奏或演唱"),
    ("no_drums", "无鼓版", "去掉鼓与打击乐轨，适合加自己的节奏或安静聆听"),
]
MAX_MANUAL_NOTES = 3000

# 作品详情里业务文件的中文标签（顺序即展示顺序；tracks/*.mid 单独按工程轨道顺序列）
FILE_LABELS = [
    ("preview.wav", "试听音频（WAV）"),
    ("cover.png", "专辑封面（PNG）"),
    ("score.md", "简谱与和弦"),
    ("guide.md", "制作指南"),
    ("titles.txt", "标题备选"),
    ("suno_prompt.txt", "Suno 提示词"),
    ("cover_prompt.txt", "封面提示词"),
    ("README.md", "制作包说明"),
]


class ApiError(Exception):
    """路由层预期错误：带 HTTP 状态码与中文消息。"""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = int(status)
        self.message = str(message)


def _knowledge():
    from . import knowledge

    return knowledge


def _safe_ascii_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._\-]+", "_", name or "").strip("._") or "download"
    return cleaned[:120]


def _inner_ascii_filename(name: str) -> str:
    """Content-Disposition filename= 的 ASCII 安全回退（保留中文名的 UTF-8 版本走 filename*）。"""
    return re.sub(r'[\\/"\r\n]', "_", _safe_ascii_filename(name))


# ---------------------------------------------------------------------------
# AppState：store + job 线程管理
# ---------------------------------------------------------------------------

class AppState:
    def __init__(self, store: ProjectStore, web_dir=None, host: str = "127.0.0.1", port: int = 0):
        self.store = store
        self.web_dir = Path(web_dir).resolve() if web_dir else Path(config.WEB_DIR).resolve()
        self.host = host
        self.port = int(port) if port else 0
        self.jobs: dict[str, dict] = {}
        self.jobs_lock = threading.RLock()
        self.started_at = now_iso()
        # 同一工程的互斥锁（studio / notes / variants / 修改型 agent job 共用；RLock 便于重入）
        self._locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()

    # ---- 并发互斥 ----
    def project_lock(self, project_id: str) -> threading.RLock:
        """返回某个工程的互斥锁（不存在则创建）。"""
        with self._locks_guard:
            lock = self._locks.get(project_id)
            if lock is None:
                lock = threading.RLock()
                self._locks[project_id] = lock
            return lock

    # ---- jobs ----
    def create_job(self, message: str, params: dict | None, project_id: str | None, llm: dict | None) -> str:
        job_id = "job-" + secrets.token_hex(8)
        job = {
            "job_id": job_id,
            "status": "running",
            "events": [],
            "result": None,
            "error": None,
            "created_at": now_iso(),
            "finished_at": None,
        }
        with self.jobs_lock:
            self.jobs[job_id] = job
            finished = [j for j in self.jobs.values() if j.get("status") in ("done", "error")]
            if len(self.jobs) > MAX_JOBS and finished:
                finished.sort(key=lambda j: str(j.get("created_at") or ""))
                for old in finished[: max(0, len(self.jobs) - MAX_JOBS)]:
                    self.jobs.pop(old.get("job_id"), None)
        thread = threading.Thread(
            target=self._run_job,
            args=(job_id, message, params, project_id, llm),
            name=f"job-{job_id[4:12]}",
            daemon=True,
        )
        thread.start()
        return job_id

    def _run_job(self, job_id: str, message, params, project_id, llm) -> None:
        job = self.jobs.get(job_id)
        if job is None:
            return

        def emit(event) -> None:
            if not isinstance(event, dict):
                return
            with self.jobs_lock:
                job["events"].append(event)

        result: dict = {}
        try:
            # 修改已有作品的 job 与 studio/notes/variants 共用工程锁，避免边改边写；
            # 新歌 job 此时还没有 project_id，不占锁（生成后 project_id 才会出现在事件里）。
            if project_id:
                with self.project_lock(project_id):
                    result = agent_runtime.run_agent(
                        message,
                        params,
                        project_id,
                        llm,
                        self.store,
                        emit,
                    ) or {}
            else:
                result = agent_runtime.run_agent(
                    message,
                    params,
                    project_id,
                    llm,
                    self.store,
                    emit,
                ) or {}
        except Exception as exc:  # noqa: BLE001 - job 线程必须兜住所有异常
            traceback.print_exc()
            emit({"type": "error", "message": f"服务器处理任务时出错（{type(exc).__name__}），请稍后重试。"})
            result = {"ok": False, "project_id": None, "message": "", "error": "任务执行异常"}

        with self.jobs_lock:
            events = job["events"]
            terminal = None
            for event in reversed(events):
                if event.get("type") in ("result", "error"):
                    terminal = event
                    break
            if terminal is None:
                if result.get("ok") and result.get("message"):
                    terminal = {
                        "type": "result",
                        "project_id": result.get("project_id"),
                        "message": result.get("message") or "",
                    }
                else:
                    terminal = {
                        "type": "error",
                        "message": result.get("error") or "任务结束但没有产生结果，请重试。",
                    }
                events.append(terminal)
            if terminal.get("type") == "result":
                job["status"] = "done"
                job["result"] = {
                    "project_id": terminal.get("project_id"),
                    "message": terminal.get("message") or "",
                }
                job["error"] = None
            else:
                job["status"] = "error"
                job["result"] = None
                job["error"] = str(terminal.get("message") or "处理失败，请稍后重试。")
            job["finished_at"] = now_iso()

    def job_snapshot(self, job_id: str) -> dict | None:
        with self.jobs_lock:
            job = self.jobs.get(job_id)
            if job is None:
                return None
            return {
                "job_id": job["job_id"],
                "status": job["status"],
                "events": list(job["events"]),
                "result": dict(job["result"]) if isinstance(job.get("result"), dict) else job.get("result"),
                "error": job.get("error"),
                "created_at": job.get("created_at"),
                "finished_at": job.get("finished_at"),
            }


# ---------------------------------------------------------------------------
# 文件 / 数据辅助
# ---------------------------------------------------------------------------

def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def resolve_project_file(store: ProjectStore, pid: str, rel: str) -> Path | None:
    """把 /files/<id>/<rel> 解析成工程目录内的真实文件；不合法/不存在返回 None。"""
    if not is_valid_project_id(pid) or not isinstance(rel, str):
        return None
    rel = rel.replace("\\", "/")
    if not rel or rel.startswith("/") or "\x00" in rel:
        return None
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    # 隐藏文件（.audio_state.json / .stems_state.json / variants/index.json 之外的任何 . 开头文件）一律不对外
    if any(part.startswith(".") for part in parts):
        return None
    if rel == VARIANTS_INDEX:
        return None
    if not (rel in ALLOWED_FILES or TRACK_FILE_RE.match(rel) or STEM_FILE_RE.match(rel) or VARIANT_FILE_RE.match(rel)):
        return None
    try:
        project_dir = store.dir(pid)
    except (InvalidProjectIdError, OSError):
        return None
    target = (project_dir / rel).resolve()
    if not _is_within(target, project_dir):
        return None
    if not target.is_file():
        return None
    return target


def _read_text(path: Path, limit: int = 2_000_000) -> str:
    try:
        if not path.is_file():
            return ""
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def project_files(store: ProjectStore, project: dict, pid: str) -> list[dict]:
    """按契约返回工程里存在的业务文件 [{path,label,url,size}]（不含 project.json / package.zip）。"""
    try:
        directory = store.dir(pid)
    except (InvalidProjectIdError, OSError):
        return []
    out: list[dict] = []

    def add(path: str, label: str) -> None:
        target = directory / path
        try:
            if not target.is_file():
                return
            size = target.stat().st_size
        except OSError:
            return
        out.append(
            {
                "path": path,
                "label": label,
                "url": f"/files/{pid}/{urllib.parse.quote(path, safe='/')}",
                "size": int(size),
            }
        )

    add("preview.wav", "试听音频（WAV）")
    add("cover.png", "专辑封面（PNG）")

    # 分轨 MIDI：优先按工程 tracks 顺序和名称标注，其次兜底目录里其余 .mid；按相对路径严格去重。
    tracks_dir = directory / "tracks"
    listed: set[str] = set()
    if tracks_dir.is_dir():
        midi_files = sorted(tracks_dir.glob("*.mid"))
        for track in project.get("tracks") or []:
            if not isinstance(track, dict):
                continue
            tid = str(track.get("id") or "")
            if not tid:
                continue
            for f in midi_files:
                rel = f"tracks/{f.name}"
                if rel in listed:
                    continue
                if f.name == f"{tid}.mid" or f.name.endswith(f"_{tid}.mid"):
                    listed.add(rel)
                    add(rel, f"分轨 MIDI · {track.get('name') or tid}")
                    break
        for f in midi_files:
            rel = f"tracks/{f.name}"
            if rel in listed:
                continue
            listed.add(rel)
            add(rel, f"分轨 MIDI · {f.stem}")

    for path, label in FILE_LABELS:
        if path in ("preview.wav", "cover.png"):
            continue
        add(path, label)
    return out


# ---------------------------------------------------------------------------
# v1.2 编曲台 / 多版本 辅助
# ---------------------------------------------------------------------------

def _atomic_write_json(path: Path, payload: dict) -> None:
    """原子写 JSON（同目录临时文件 + os.replace），避免读到半截文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp-{secrets.token_hex(3)}")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _read_json_file(path: Path):
    try:
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _v_query(updated_at: str) -> str:
    """URL 里的防缓存版本参数（对 updated_at 做 URL 编码）。"""
    return urllib.parse.quote(str(updated_at or ""), safe="")


def _file_url(pid: str, rel: str, updated_at: str) -> str:
    return f"/files/{pid}/{urllib.parse.quote(rel, safe='/')}?v={_v_query(updated_at)}"


def _audio_modules() -> dict:
    """延迟导入 audio 模块；不可用时转成 500 中文错误。"""
    try:
        from .audio import guide as guide_mod
        from .audio import midi as midi_mod
        from .audio import package as package_mod
        from .audio import score as score_mod
        from .audio import synth as synth_mod
    except Exception as exc:  # noqa: BLE001
        raise ApiError(500, f"音频模块暂不可用（{type(exc).__name__}）：{exc}")
    return {"synth": synth_mod, "midi": midi_mod, "score": score_mod, "guide": guide_mod, "package": package_mod}


def _wav_duration(path: Path) -> float:
    try:
        if not path.is_file():
            return 0.0
        with wave.open(str(path), "rb") as wf:
            rate = wf.getframerate() or 0
            frames = wf.getnframes()
        return round(frames / float(rate), 3) if rate > 0 else 0.0
    except Exception:  # noqa: BLE001
        return 0.0


def _duration_seconds(project: dict) -> float:
    """工程时长：优先 duration_seconds，其次 total_beats*60/bpm。"""
    try:
        value = float(project.get("duration_seconds") or 0.0)
    except (TypeError, ValueError):
        value = 0.0
    if value > 0:
        return round(value, 3)
    try:
        bpm = float(project.get("bpm") or 0.0)
        beats = float(project.get("total_beats") or 0.0)
        if bpm > 0 and beats > 0:
            return round(beats * 60.0 / bpm, 3)
    except (TypeError, ValueError):
        pass
    return 0.0


def _validation_payload(project: dict) -> dict:
    """validator.validate(project) → studio 用的 validation 结构。"""
    try:
        from .music import validator
    except Exception as exc:  # noqa: BLE001
        raise ApiError(500, f"乐理校验模块暂不可用（{type(exc).__name__}）。")
    try:
        raw_issues = validator.validate(project) or []
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        raise ApiError(500, f"乐理校验失败（{type(exc).__name__}）：{exc}")
    issues: list[dict] = []
    for item in raw_issues:
        if isinstance(item, dict):
            issues.append(
                {
                    "severity": item.get("severity") if item.get("severity") in ("warning", "error") else "warning",
                    "code": str(item.get("code") or "unknown"),
                    "message": str(item.get("message") or ""),
                    "section": item.get("section"),
                    "track": item.get("track"),
                }
            )
        else:
            issues.append({"severity": "warning", "code": "unknown", "message": str(item), "section": None, "track": None})
    errors = sum(1 for i in issues if i["severity"] == "error")
    warnings = sum(1 for i in issues if i["severity"] == "warning")
    return {"passed": not issues, "errors": errors, "warnings": warnings, "issues": issues}


def _ensure_preview(state: AppState, project: dict, directory: Path) -> None:
    """确保 preview.wav 存在且与当前工程一致（缺失、过期或旧作品时补渲染）。"""
    preview = directory / "preview.wav"
    try:
        need = not (preview.is_file() and preview.stat().st_size > 44)
    except OSError:
        need = True
    synth = _audio_modules()["synth"]
    if not need:
        # 若 .audio_state.json 里记录了 preview 指纹且与当前工程不一致 → preview 已过期，需要重渲染
        try:
            audio_state = _read_json_file(directory / ".audio_state.json")
            cached_fp = audio_state.get("preview") if isinstance(audio_state, dict) else None
            fp_fn = getattr(synth, "audio_fingerprint", None)
            current_fp = fp_fn(project) if callable(fp_fn) else None
            if cached_fp and current_fp and cached_fp != current_fp:
                need = True
        except Exception:  # noqa: BLE001
            need = False
    if not need:
        return
    try:
        synth.render_preview(project, str(directory))
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        raise ApiError(500, f"试听音频生成失败（{type(exc).__name__}）：{exc}")
    if not preview.is_file():
        raise ApiError(500, "试听音频生成失败：没有生成 preview.wav。")


def _expected_stem_ids(project: dict, directory: Path) -> list[str]:
    """需要 stems 的轨：有音符的轨（空轨不强制；若磁盘上已有其 stem 也保留）。"""
    stems_dir = directory / "stems"
    ids: list[str] = []
    for track in project.get("tracks") or []:
        if not isinstance(track, dict):
            continue
        tid = str(track.get("id") or "")
        if not tid:
            continue
        notes = track.get("notes") or []
        if notes or (stems_dir / f"{tid}.wav").is_file():
            ids.append(tid)
    return ids


def _write_stems_state(directory: Path, project: dict, track_ids: list[str]) -> None:
    _atomic_write_json(
        directory / STEMS_STATE_FILE,
        {"updated_at": project.get("updated_at"), "track_ids": list(track_ids), "rendered_at": now_iso()},
    )


def _ensure_stems(state: AppState, project: dict, directory: Path) -> None:
    """确保每轨 stems 与当前工程一致：缺文件或 .stems_state.json 的 updated_at 不匹配 → 重新 render_stems。"""
    expected = _expected_stem_ids(project, directory)
    if not expected:
        return
    synth = _audio_modules()["synth"]
    stems_dir = directory / "stems"
    cached = _read_json_file(directory / STEMS_STATE_FILE)
    cached_updated = str(cached.get("updated_at") or "") if isinstance(cached, dict) else ""
    current_updated = str(project.get("updated_at") or "")
    missing = [tid for tid in expected if not (stems_dir / f"{tid}.wav").is_file()]
    if cached_updated == current_updated and not missing:
        return
    render_stems = getattr(synth, "render_stems", None)
    if not callable(render_stems):
        raise ApiError(500, "音频模块缺少 render_stems 接口（v1.2 分轨能力尚未就绪）。")
    try:
        render_stems(project, str(directory))
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        raise ApiError(500, f"分轨音频生成失败（{type(exc).__name__}）：{exc}")
    missing = [tid for tid in expected if not (stems_dir / f"{tid}.wav").is_file()]
    if missing:
        raise ApiError(500, f"分轨音频生成不完整：缺少 {'、'.join(missing)}。")
    _write_stems_state(directory, project, expected)


def _studio_payload(state: AppState, project: dict, *, ensure: bool = True, saved: bool | None = None) -> dict:
    """GET /studio 与 POST /studio/notes 共用的响应结构。"""
    pid = str(project.get("id") or "")
    directory = state.store.dir(pid)
    if ensure:
        _ensure_preview(state, project, directory)
        _ensure_stems(state, project, directory)
    updated_at = str(project.get("updated_at") or "")
    version = _v_query(updated_at)
    duration = _duration_seconds(project)
    stems: list[dict] = []
    for track in project.get("tracks") or []:
        if not isinstance(track, dict):
            continue
        tid = str(track.get("id") or "")
        if not tid or not (directory / "stems" / f"{tid}.wav").is_file():
            continue
        stems.append(
            {
                "track_id": tid,
                "url": f"/files/{pid}/stems/{urllib.parse.quote(tid, safe='')}.wav?v={version}",
                "duration_seconds": duration,
            }
        )
    payload = {
        "ok": True,
        "project": project,
        "stems": stems,
        "master_url": f"/files/{pid}/preview.wav?v={version}",
        "zip_url": f"/api/projects/{pid}/package.zip",
        "files": project_files(state.store, project, pid),
        "validation": _validation_payload(project),
    }
    if saved is not None:
        payload["saved"] = bool(saved)
    return payload


def _make_variant_project(project: dict, kind: str) -> dict:
    """调用 music-engine 的 make_variant_project（兼容 music.variants 或 engine 两种导出位置）。"""
    fn = None
    try:
        from .music import variants as variants_mod

        fn = getattr(variants_mod, "make_variant_project", None)
    except Exception:  # noqa: BLE001
        fn = None
    if not callable(fn):
        try:
            from .music import engine

            fn = getattr(engine, "make_variant_project", None)
        except Exception:  # noqa: BLE001
            fn = None
    if not callable(fn):
        raise RuntimeError("音乐引擎缺少 make_variant_project 接口（v1.2 变体能力尚未就绪）")
    return fn(project, kind)


def _existing_track_midis(directory: Path) -> list[str]:
    tracks_dir = directory / "tracks"
    if not tracks_dir.is_dir():
        return []
    return [f"tracks/{path.name}" for path in sorted(tracks_dir.glob("*.mid"))]


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _build_manual_notes(project: dict, track: dict, raw_notes) -> list[dict]:
    """校验并规范化手写乐谱（返回新 notes；失败抛 ApiError 400 中文原因）。"""
    if not isinstance(raw_notes, list):
        raise ApiError(400, "notes 需要是数组：每项形如 {\"start\": 8.0, \"dur\": 0.5, \"pitch\": 74}。")
    if len(raw_notes) > MAX_MANUAL_NOTES:
        raise ApiError(400, f"音符太多了（{len(raw_notes)} 个）；单轨上限 {MAX_MANUAL_NOTES} 个。")
    try:
        from .music.theory import midi_to_name as _midi_to_name
    except Exception:  # noqa: BLE001
        _NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

        def _midi_to_name(pitch):
            p = int(pitch)
            return f"{_NAMES[p % 12]}{p // 12 - 1}"

    # 乐器音域（找不到乐器则放行 0–127）
    lo, hi = 0, 127
    try:
        meta = _knowledge().get_instrument(str(track.get("instrument_id") or "")) or {}
        rng = meta.get("range") if isinstance(meta, dict) else None
        if isinstance(rng, (list, tuple)) and len(rng) == 2:
            lo, hi = int(rng[0]), int(rng[1])
        elif isinstance(meta, dict) and meta.get("range") is None:
            lo, hi = 0, 127
    except Exception:  # noqa: BLE001
        lo, hi = 0, 127

    form = [s for s in (project.get("form") or []) if isinstance(s, dict)]
    total_beats = 0.0
    for sec in form:
        try:
            total_beats = max(total_beats, float(sec.get("start_beat") or 0.0) + float(sec.get("duration_beats") or 0.0))
        except (TypeError, ValueError):
            continue

    def section_for(start: float):
        for sec in form:
            try:
                s0 = float(sec.get("start_beat") or 0.0)
                dur_b = float(sec.get("duration_beats") or 0.0)
            except (TypeError, ValueError):
                continue
            if s0 - 1e-9 <= start < s0 + dur_b - 1e-9:
                return sec
        return None

    out: list[dict] = []
    for idx, item in enumerate(raw_notes, start=1):
        if not isinstance(item, dict):
            raise ApiError(400, f"第 {idx} 个音符需要是对象（包含 start、dur、pitch）。")
        start_raw, dur_raw, pitch_raw = item.get("start"), item.get("dur"), item.get("pitch")
        if not _is_number(start_raw) or not _is_number(dur_raw):
            raise ApiError(400, f"第 {idx} 个音符的 start/dur 需要是数字。")
        start, dur = float(start_raw), float(dur_raw)
        if dur <= 0:
            raise ApiError(400, f"第 {idx} 个音符的时值 dur 必须大于 0。")
        if start < 0:
            raise ApiError(400, f"第 {idx} 个音符的 start 不能小于 0。")
        if isinstance(pitch_raw, bool):
            pitch = None
        elif isinstance(pitch_raw, int):
            pitch = pitch_raw
        elif isinstance(pitch_raw, float) and pitch_raw.is_integer():
            pitch = int(pitch_raw)
        else:
            pitch = None
        if pitch is None:
            raise ApiError(400, f"第 {idx} 个音符的 pitch 需要是整数（MIDI 音高，如 60 = C4）。")
        if pitch < lo or pitch > hi:
            raise ApiError(400, f"第 {idx} 个音符的音高 {pitch} 超出了乐器音域（{lo}–{hi}）。")
        sec = section_for(start)
        if sec is None:
            raise ApiError(
                400,
                f"第 {idx} 个音符的 start={start:g} 不在任何段落范围内（全曲 0–{total_beats:g} 拍）。",
            )
        try:
            s0 = float(sec.get("start_beat") or 0.0)
            dur_b = float(sec.get("duration_beats") or 0.0)
        except (TypeError, ValueError):
            s0, dur_b = 0.0, 0.0
        sec_end = s0 + dur_b
        if start + dur > sec_end + 1e-6:
            raise ApiError(
                400,
                f"第 {idx} 个音符（start={start:g}, dur={dur:g}）超出了「{sec.get('name') or sec.get('id')}」的结尾"
                f"（{sec_end:g} 拍）；音符可以跨小节，但不能跨段。",
            )
        vel_raw = item.get("vel", 88)
        if isinstance(vel_raw, bool) or not isinstance(vel_raw, (int, float)) or not math.isfinite(float(vel_raw)):
            raise ApiError(400, f"第 {idx} 个音符的 vel 需要是数字（1–127）。")
        vel = max(1, min(127, int(round(float(vel_raw)))))
        out.append(
            {
                "start": start,
                "dur": dur,
                "pitch": int(pitch),
                "name": _midi_to_name(int(pitch)),
                "vel": vel,
                "section": str(sec.get("id") or ""),
            }
        )
    out.sort(key=lambda n: (n["start"], n["pitch"]))
    return out


def _render_climax(project: dict, directory: Path, out_dir: Path) -> float | None:
    """切 master preview.wav 的 B 段起点 → A″ 段终点（含）；0.15s 淡入 / 0.4s 淡出。

    返回切片时长（秒）；缺少 B/A3 段返回 None；master 缺失/不可读抛异常。
    """
    form = [s for s in (project.get("form") or []) if isinstance(s, dict)]
    b_sec = next((s for s in form if s.get("id") == "B"), None)
    a3_sec = next((s for s in form if s.get("id") == "A3"), None)
    if b_sec is None or a3_sec is None:
        return None
    try:
        start_beat = float(b_sec.get("start_beat") or 0.0)
        end_beat = float(a3_sec.get("start_beat") or 0.0) + float(a3_sec.get("duration_beats") or 0.0)
        bpm = float(project.get("bpm") or 0.0)
    except (TypeError, ValueError):
        return None
    if bpm <= 0 or end_beat <= start_beat:
        return None
    master = directory / "preview.wav"
    if not master.is_file():
        raise FileNotFoundError("preview.wav 不存在")
    import numpy as np  # 延迟导入：仅高潮切片需要

    with wave.open(str(master), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        rate = wf.getframerate()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)
    if sampwidth != 2 or rate <= 0 or not raw:
        raise ValueError("master 不是可处理的 16-bit WAV")
    data = np.frombuffer(raw, dtype="<i2")
    if channels <= 0:
        raise ValueError("master 声道数异常")
    data = data.reshape(-1, channels)
    start_frame = max(0, int(round(start_beat * 60.0 / bpm * rate)))
    end_frame = min(int(data.shape[0]), int(round(end_beat * 60.0 / bpm * rate)))
    if end_frame - start_frame < 2:
        raise ValueError("高潮切片太短")
    seg = data[start_frame:end_frame].astype(np.float32)
    if channels == 1:
        seg = np.repeat(seg, 2, axis=1)
    elif channels > 2:
        seg = seg[:, :2]
    n = int(seg.shape[0])
    fade_in = min(n // 2, int(round(0.15 * rate)))
    fade_out = min(n // 2, int(round(0.4 * rate)))
    if fade_in > 0:
        seg[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)[:, None]
    if fade_out > 0:
        seg[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)[:, None]
    out = np.clip(seg, -32768.0, 32767.0).astype("<i2")
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / f"preview.wav.tmp-{secrets.token_hex(3)}"
    try:
        with wave.open(str(tmp), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(rate)
            wf.writeframes(out.tobytes())
        os.replace(tmp, out_dir / "preview.wav")
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    return round(n / float(rate), 3)


def _options_payload(styles: list[dict]) -> dict:
    """bootstrap.options：keys / modes / emotion_arcs / categories（categories 优先取 knowledge）。"""
    opts = load_song_options()
    categories = None
    try:
        fn = getattr(_knowledge(), "get_style_categories", None)
        if callable(fn):
            raw_categories = fn()
            if isinstance(raw_categories, list) and raw_categories:
                categories = raw_categories
    except Exception:  # noqa: BLE001
        categories = None
    if not categories:
        order: list[str] = []
        groups: dict[str, list[str]] = {}
        for card in styles:
            cat = str(card.get("category") or "其他")
            if cat not in groups:
                groups[cat] = []
                order.append(cat)
            sid = str(card.get("id") or "")
            if sid:
                groups[cat].append(sid)
        categories = [{"name": name, "style_ids": groups[name]} for name in order]
    return {
        "keys": list(opts.get("keys") or []),
        "modes": [dict(m) for m in (opts.get("modes") or [])],
        "emotion_arcs": [dict(a) for a in (opts.get("emotion_arcs") or [])],
        "categories": categories,
    }


def _build_bootstrap() -> dict:
    knowledge = _knowledge()
    styles_raw = knowledge.get_styles() or []
    styles: list[dict] = []
    for card in styles_raw:
        if isinstance(card, dict):
            item = dict(card)
            item.pop("music", None)  # music 是引擎内部参数，前端不需要
            styles.append(item)
    instruments_raw = knowledge.get_instruments() or {}
    instruments: list[dict] = []
    if isinstance(instruments_raw, dict):
        for iid, meta in instruments_raw.items():
            if isinstance(meta, dict):
                item = dict(meta)
                item.setdefault("id", iid)
                instruments.append(item)
    lexicon = knowledge.get_lexicon() or {}
    cfg = config.public_llm_config()
    return {
        "ok": True,
        "styles": styles,
        "instruments": instruments,
        "lexicon": lexicon,
        "options": _options_payload(styles),
        "config": cfg,
    }


# ---------------------------------------------------------------------------
# HTTP Handler
# ---------------------------------------------------------------------------

class MuseSmithHandler(BaseHTTPRequestHandler):
    server_version = "MuseSmith/1.2"
    protocol_version = "HTTP/1.1"

    # ---- 日志：只打印方法/路径/状态码（绝不打印 body/header/Key）----
    def log_message(self, format, *args):  # noqa: A002 - 覆盖基类签名
        return

    def log_request(self, code="-", size="-"):
        try:
            path = (getattr(self, "path", "") or "").split("?", 1)[0]
            sys.stdout.write(f"[{time.strftime('%H:%M:%S')}] {self.command} {path} {code}\n")
            sys.stdout.flush()
        except Exception:  # noqa: BLE001
            pass

    def log_error(self, format, *args):  # noqa: A002
        # 默认错误日志可能带原始请求行；这里只打印简短信息，避免意外泄露。
        try:
            sys.stdout.write(f"[{time.strftime('%H:%M:%S')}] [{self.command} {getattr(self, 'path', '').split('?', 1)[0]}] {format % args}\n")
            sys.stdout.flush()
        except Exception:  # noqa: BLE001
            pass

    # ---- HTTP 方法 ----
    def do_GET(self):  # noqa: N802
        self._handle("GET")

    def do_HEAD(self):  # noqa: N802
        self._handle("GET")

    def do_POST(self):  # noqa: N802
        self._handle("POST")

    def do_DELETE(self):  # noqa: N802
        self._handle("DELETE")

    def do_OPTIONS(self):  # noqa: N802
        self._responded = False
        self._send(204, b"", "text/plain; charset=utf-8", {"Allow": "GET, POST, DELETE, HEAD, OPTIONS"})

    # ---- 响应基础 ----
    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.close_connection = True
        self._responded = True
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def _send_json(self, status: int, payload: dict, extra: dict | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Cache-Control": "no-store"}
        headers.update(extra or {})
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _send_error(self, status: int, message: str) -> None:
        self._send_json(status, {"ok": False, "error": message})

    def _send_text(self, status: int, text: str, content_type: str = "text/plain; charset=utf-8") -> None:
        self._send(status, str(text).encode("utf-8"), content_type, {"Cache-Control": "no-store"})

    def _send_html(self, status: int, title: str, message: str) -> None:
        html = (
            "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{title} · 谱梦师 MuseSmith</title>"
            "<style>body{font-family:'PingFang SC','Microsoft YaHei',system-ui,sans-serif;background:#f6f0e4;color:#1f2a24;"
            "display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px}"
            "main{max-width:560px;background:#fffdf7;border:1px solid #e4d9c3;border-radius:18px;padding:32px;"
            "box-shadow:0 12px 40px rgba(40,50,40,.08)}h1{font-size:22px;margin:0 0 12px;letter-spacing:.04em}"
            "p{line-height:1.8;margin:8px 0;color:#4a544d}code{background:#f0e8d8;padding:1px 6px;border-radius:5px}</style>"
            f"</head><body><main><h1>{title}</h1><p>{message}</p>"
            "<p>启动方式：在项目根目录运行 <code>python app.py</code>（默认 http://127.0.0.1:8420）。</p>"
            "</main></body></html>"
        )
        self._send(status, html.encode("utf-8"), "text/html; charset=utf-8", {"Cache-Control": "no-store"})

    def _send_file(
        self,
        target: Path,
        content_type: str,
        *,
        disposition: str | None = None,
        cache: str = "no-store",
        allow_range: bool = True,
    ) -> None:
        """发送文件；支持 Range（音频拖动/断点）与 HEAD。"""
        try:
            size = target.stat().st_size
        except OSError:
            raise ApiError(404, "文件不存在。")
        start, end = 0, size - 1
        status = 200
        range_header = self.headers.get("Range") if allow_range else None
        if range_header and size > 0:
            m = re.match(r"bytes=(\d*)-(\d*)$", range_header.strip())
            if m:
                first, last = m.group(1), m.group(2)
                if first == "" and last == "":
                    pass
                elif first == "":
                    try:
                        suffix = int(last)
                    except ValueError:
                        suffix = 0
                    start = max(0, size - suffix)
                    end = size - 1
                    status = 206
                else:
                    try:
                        start = int(first)
                        end = int(last) if last else size - 1
                    except ValueError:
                        start, end = 0, size - 1
                    else:
                        if start > end or start >= size:
                            self._send(
                                416,
                                b"",
                                content_type,
                                {"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
                            )
                            return
                        end = min(end, size - 1)
                        status = 206
        length = (end - start + 1) if size > 0 else 0
        # 先把要发送的字节读进内存并关闭文件句柄，再回写网络：
        # 这样即使客户端读取很慢/不消费响应体，服务端也不会长期占着文件句柄（Windows 上会阻止
        # audio 的 os.replace 覆盖 preview.wav / variants/*/preview.wav）。
        payload = b""
        if self.command != "HEAD" and length > 0:
            try:
                with open(target, "rb") as fh:
                    fh.seek(start)
                    payload = fh.read(length)
            except OSError:
                raise ApiError(404, "文件不存在。")
            if len(payload) != length:
                length = len(payload)
        headers: dict[str, str] = {"Accept-Ranges": "bytes", "Cache-Control": cache}
        if disposition:
            headers["Content-Disposition"] = disposition
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self._responded = True
        self.close_connection = True
        if self.command == "HEAD" or not payload:
            return
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    # ---- 请求体 ----
    def _read_json_body(self, optional: bool = False) -> dict:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None or str(raw_length).strip() == "":
            if optional:
                return {}
            raise ApiError(400, "请求体为空：需要发送 JSON 请求体。")
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            raise ApiError(400, "请求体长度不合法。")
        if length <= 0:
            if optional:
                return {}
            raise ApiError(400, "请求体为空：需要发送 JSON 请求体。")
        if length > MAX_BODY_BYTES:
            raise ApiError(413, "请求体过大（上限 1MB）。")
        try:
            raw = self.rfile.read(length)
        except OSError:
            raise ApiError(400, "请求体读取失败。")
        if optional and not raw.strip():
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "请求体不是有效的 JSON。")
        if not isinstance(data, dict):
            raise ApiError(400, "请求体需要是 JSON 对象。")
        return data

    # ---- 分发 ----
    def _handle(self, method: str) -> None:
        self._responded = False
        try:
            parsed = urllib.parse.urlsplit(self.path or "/")
            try:
                path = urllib.parse.unquote(parsed.path or "/")
            except Exception:  # noqa: BLE001
                path = parsed.path or "/"
            query = urllib.parse.parse_qs(parsed.query or "", keep_blank_values=True)
            if method == "GET":
                self._route_get(path, query)
            elif method == "POST":
                self._route_post(path, query)
            elif method == "DELETE":
                self._route_delete(path, query)
            else:
                raise ApiError(405, "不支持的请求方法。")
        except ApiError as exc:
            if not self._responded:
                try:
                    self._send_json(exc.status, {"ok": False, "error": exc.message})
                except Exception:  # noqa: BLE001
                    pass
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            if not self._responded:
                try:
                    self._send_json(500, {"ok": False, "error": "服务器内部错误，请查看终端日志或稍后重试。"})
                except Exception:  # noqa: BLE001
                    pass

    # ---- GET ----
    def _route_get(self, path: str, query: dict) -> None:
        state: AppState = self.server.state  # type: ignore[attr-defined]

        # 静态页面
        if path in ("/", "/index.html"):
            index = state.web_dir / "index.html"
            if not index.is_file():
                self._send_html(
                    503,
                    "前端页面还没就绪",
                    "后端已启动，但还没有找到 <code>web/index.html</code>。请确认前端文件已生成后再刷新。",
                )
                return
            self._send_file(index, "text/html; charset=utf-8", cache="no-cache", allow_range=False)
            return
        if path == "/favicon.ico":
            fav = state.web_dir / "favicon.ico"
            if fav.is_file():
                self._send_file(fav, "image/x-icon", cache="no-cache", allow_range=False)
                return
            self._send(204, b"", "image/x-icon")
            return
        if path.startswith("/static/"):
            name = path[len("/static/"):]
            if not name or "/" in name or "\\" in name or ".." in name or "\x00" in name or not re.fullmatch(r"[A-Za-z0-9._\-]+", name):
                raise ApiError(404, "静态资源不存在。")
            target = (state.web_dir / name).resolve()
            if not _is_within(target, state.web_dir) or not target.is_file():
                raise ApiError(404, "静态资源不存在。")
            suffix = target.suffix.lower()
            mime = EXT_MIME.get(suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            self._send_file(target, mime, cache="no-cache", allow_range=False)
            return

        # API
        if path == "/api/health":
            self._send_json(
                200,
                {
                    "ok": True,
                    "version": config.VERSION,
                    "app": config.APP_NAME,
                    "mode": "llm" if config.public_llm_config().get("llm_configured") else "local",
                },
            )
            return
        if path == "/api/bootstrap":
            try:
                payload = _build_bootstrap()
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                raise ApiError(500, f"初始化数据读取失败（{type(exc).__name__}），请检查 data/ 与 knowledge.py。")
            self._send_json(200, payload)
            return
        if path == "/api/config":
            try:
                cfg = config.public_llm_config()
            except Exception:  # noqa: BLE001
                cfg = {"llm_configured": False, "base_url": config.DEFAULT_LLM_BASE_URL, "model": config.DEFAULT_LLM_MODEL, "mode": "local"}
            self._send_json(200, {"ok": True, **cfg, "config": cfg})
            return
        if path == "/api/jobs":
            raise ApiError(404, "任务不存在：请提供 /api/jobs/<job_id>。")
        if path.startswith("/api/jobs/"):
            job_id = path[len("/api/jobs/"):].strip("/")
            if not job_id or "/" in job_id:
                raise ApiError(404, "任务不存在。")
            job = state.job_snapshot(job_id)
            if job is None:
                raise ApiError(404, "任务不存在或已过期（服务重启后任务列表会清空，但已完成的作品仍在作品集里）。")
            self._send_json(200, {"ok": True, **job})
            return
        if path == "/api/projects":
            projects = state.store.list()
            self._send_json(200, {"ok": True, "projects": projects})
            return
        if path.startswith("/api/projects/"):
            rest = path[len("/api/projects/"):]
            parts = [p for p in rest.split("/") if p != ""]
            if len(parts) == 1:
                self._get_project_detail(state, parts[0])
                return
            if len(parts) == 2 and parts[1] == "package.zip":
                self._get_package_zip(state, parts[0])
                return
            if len(parts) == 2 and parts[1] == "studio":
                self._get_studio(state, parts[0])
                return
            if len(parts) == 2 and parts[1] == "variants":
                self._get_variants(state, parts[0])
                return
            raise ApiError(404, "接口不存在。")
        if path.startswith("/files/"):
            rest = path[len("/files/"):]
            pieces = rest.split("/", 1)
            if len(pieces) != 2 or not pieces[0] or not pieces[1]:
                raise ApiError(404, "文件不存在。")
            self._get_project_file(state, pieces[0], pieces[1], query)
            return

        if path.startswith("/api/"):
            raise ApiError(404, "接口不存在。")
        raise ApiError(404, "页面不存在。")

    def _get_project_detail(self, state: AppState, pid: str) -> None:
        if not is_valid_project_id(pid):
            raise ApiError(404, "作品不存在。")
        try:
            project = state.store.load(pid)
        except (ProjectNotFoundError, InvalidProjectIdError, ValueError):
            raise ApiError(404, "作品不存在，可能已被删除。")
        directory = state.store.dir(pid)
        files = project_files(state.store, project, pid)
        guide = _read_text(directory / "guide.md")
        score = _read_text(directory / "score.md")
        self._send_json(
            200,
            {
                "ok": True,
                "project": project,
                "files": files,
                "zip_url": f"/api/projects/{pid}/package.zip",
                "guide": guide,
                "score": score,
            },
        )

    def _get_package_zip(self, state: AppState, pid: str) -> None:
        if not is_valid_project_id(pid):
            raise ApiError(404, "作品不存在。")
        try:
            directory = state.store.dir(pid)
            project = state.store.load(pid)
        except (ProjectNotFoundError, InvalidProjectIdError, ValueError):
            raise ApiError(404, "作品不存在，可能已被删除。")
        zip_path = directory / "package.zip"
        if not zip_path.is_file():
            raise ApiError(404, "这个作品还没有打包：请先完成生成，或重新让制作人「重新打包」。")
        title = str(project.get("title") or "").strip()
        ascii_name = _inner_ascii_filename(f"musicsmith-{pid}.zip")
        disposition = f'attachment; filename="{ascii_name}"'
        if title:
            pretty = re.sub(r'[\\/:*?"<>|\r\n]+', " ", title).strip()[:40]
            if pretty:
                utf8_name = f"musicsmith-{pretty}.zip"
                disposition += f"; filename*=UTF-8''{urllib.parse.quote(utf8_name, safe='')}"
        self._send_file(zip_path, "application/zip", disposition=disposition, cache="no-store")

    def _get_project_file(self, state: AppState, pid: str, rel: str, query: dict) -> None:
        target = resolve_project_file(state.store, pid, rel)
        if target is None:
            raise ApiError(404, "文件不存在。")
        suffix = target.suffix.lower()
        mime = EXT_MIME.get(suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        wants_download = "download" in query and str(query.get("download", [""])[0]).lower() not in ("0", "false", "no")
        inline_exts = {".wav", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
        attachment = wants_download or suffix not in inline_exts
        ascii_name = _inner_ascii_filename(target.name)
        disposition = f'attachment; filename="{ascii_name}"' if attachment else f'inline; filename="{ascii_name}"'
        self._send_file(target, mime, disposition=disposition, cache="no-store")

    # ---- v1.2 编曲台 / 多版本 ----
    def _get_studio(self, state: AppState, pid: str) -> None:
        if not is_valid_project_id(pid):
            raise ApiError(404, "作品不存在。")
        with state.project_lock(pid):
            try:
                project = state.store.load(pid)
            except (ProjectNotFoundError, InvalidProjectIdError, ValueError):
                raise ApiError(404, "作品不存在，可能已被删除。")
            payload = _studio_payload(state, project, ensure=True)
            self._send_json(200, payload)

    def _post_studio_notes(self, state: AppState, pid: str) -> None:
        body = self._read_json_body()
        if not is_valid_project_id(pid):
            raise ApiError(404, "作品不存在。")
        track_id = body.get("track_id")
        if not isinstance(track_id, str) or not track_id.strip():
            raise ApiError(400, "缺少 track_id：请告诉我要编辑哪条轨道（例如 lead_tin_whistle）。")
        track_id = track_id.strip()
        raw_notes = body.get("notes")
        with state.project_lock(pid):
            try:
                project = state.store.load(pid)
            except (ProjectNotFoundError, InvalidProjectIdError, ValueError):
                raise ApiError(400, "作品不存在，可能已被删除；请刷新作品集。")
            tracks = [t for t in (project.get("tracks") or []) if isinstance(t, dict)]
            track = next((t for t in tracks if str(t.get("id") or "") == track_id), None)
            if track is None:
                available = "、".join(str(t.get("id")) for t in tracks if t.get("id")) or "（无）"
                raise ApiError(400, f"没有找到轨道「{track_id}」；可编辑的轨道：{available}。")
            if str(track.get("kind") or "") == "percussion":
                raise ApiError(
                    400,
                    f"「{track.get('name') or track_id}」是打击乐轨，暂不支持手写编辑；"
                    "可以编辑旋律/和声/低音轨（定音鼓按有音高轨处理，可手写）。",
                )
            new_notes = _build_manual_notes(project, track, raw_notes)
            old_notes = [n for n in (track.get("notes") or []) if isinstance(n, dict)]
            try:
                old_sig = sorted(
                    (
                        float(n.get("start", 0.0)),
                        int(round(float(n.get("pitch", 0)))),
                        float(n.get("dur", 0.0)),
                        int(n.get("vel", 88)),
                    )
                    for n in old_notes
                )
            except (TypeError, ValueError):
                old_sig = []
            new_sig = [(n["start"], n["pitch"], n["dur"], n["vel"]) for n in new_notes]
            if old_sig and old_sig == new_sig:
                # 与原轨完全一致 → no-op（不计数、不重渲染）
                payload = _studio_payload(state, project, ensure=True, saved=True)
                payload["changed"] = False
                self._send_json(200, payload)
                return

            # ---- 写入 notes + 记一条手动编辑 revision ----
            now = now_iso()
            track["notes"] = new_notes
            revision = project.get("revision")
            if not isinstance(revision, dict):
                revision = {"count": 0, "history": []}
                project["revision"] = revision
            revision["count"] = int(revision.get("count") or 0) + 1
            history = revision.get("history")
            if not isinstance(history, list):
                history = []
                revision["history"] = history
            history.append(
                {
                    "at": now,
                    "summary": f"手动编辑「{track.get('name') or track_id}」：{len(new_notes)} 个音符",
                    "actions": [{"type": "manual_edit", "track_id": track_id, "note_count": len(new_notes)}],
                }
            )
            project["updated_at"] = now
            state.store.save(project)
            directory = state.store.dir(pid)

            # ---- 重新生成全部产物：preview → stems → midi → score → guide → package ----
            audio = _audio_modules()
            try:
                audio["synth"].render_preview(project, str(directory))
                render_stems = getattr(audio["synth"], "render_stems", None)
                if callable(render_stems):
                    # 先清掉被编辑轨的旧 stem：若手写后该轨变空（或音色变化），旧文件不应残留成“幽灵分轨”
                    try:
                        (directory / "stems" / f"{track_id}.wav").unlink(missing_ok=True)
                    except OSError:
                        pass
                    render_stems(project, str(directory))
                audio["midi"].write_midis(project, str(directory))
                audio["score"].write_score(project, str(directory))
                audio["guide"].write_guide(project, str(directory))
                audio["package"].export_package(project, str(directory))
            except ApiError:
                raise
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                raise ApiError(500, f"乐谱已保存，但重新合成失败（{type(exc).__name__}）：{exc}")

            # 同步 stems 缓存状态（stems 已按新工程重渲染）
            expected = _expected_stem_ids(project, directory)
            missing = [tid for tid in expected if not (directory / "stems" / f"{tid}.wav").is_file()]
            if not missing:
                _write_stems_state(directory, project, expected)
            payload = _studio_payload(state, project, ensure=False, saved=True)
            payload["changed"] = True
            self._send_json(200, payload)

    def _get_variants(self, state: AppState, pid: str) -> None:
        if not is_valid_project_id(pid):
            raise ApiError(404, "作品不存在。")
        with state.project_lock(pid):
            try:
                project = state.store.load(pid)
            except (ProjectNotFoundError, InvalidProjectIdError, ValueError):
                raise ApiError(404, "作品不存在，可能已被删除。")
            index = _read_json_file(state.store.dir(pid) / VARIANTS_INDEX)
            if not isinstance(index, dict) or not isinstance(index.get("versions"), list):
                self._send_json(200, {"ok": True, "project_id": pid, "versions": []})
                return
            if str(index.get("project_updated_at") or "") != str(project.get("updated_at") or ""):
                # 工程已被修改/保存 → 旧版本视为过期，不重新生成
                self._send_json(200, {"ok": True, "project_id": pid, "versions": [], "stale": True})
                return
            self._send_json(
                200,
                {
                    "ok": True,
                    "project_id": pid,
                    "generated_at": index.get("generated_at") or "",
                    "versions": index["versions"],
                },
            )

    def _post_variants(self, state: AppState, pid: str) -> None:
        # 请求体可选（前端可能发空 body 或 {}）；当前不需要参数
        self._read_json_body(optional=True)
        if not is_valid_project_id(pid):
            raise ApiError(404, "作品不存在。")
        with state.project_lock(pid):
            try:
                project = state.store.load(pid)
            except (ProjectNotFoundError, InvalidProjectIdError, ValueError):
                raise ApiError(404, "作品不存在，可能已被删除。")
            directory = state.store.dir(pid)
            updated_at = str(project.get("updated_at") or "")
            generated_at = now_iso()
            versions: list[dict] = []

            # ---- 完整版：直接使用 master preview.wav（缺失/过期则补渲染） ----
            master_error = None
            try:
                _ensure_preview(state, project, directory)
            except ApiError as exc:
                master_error = exc.message
            master_exists = (directory / "preview.wav").is_file()
            master_duration = _wav_duration(directory / "preview.wav") or _duration_seconds(project)
            full_entry = {
                "id": "full",
                "name": "完整版",
                "description": "原始完整编曲：全部乐器与段落",
                "available": bool(master_exists),
                "url": _file_url(pid, "preview.wav", updated_at),
                "duration_seconds": master_duration,
                "midi_files": [
                    {"path": rel, "url": _file_url(pid, rel, updated_at)}
                    for rel in _existing_track_midis(directory)
                ]
                if master_exists
                else [],
            }
            if not master_exists:
                full_entry["reason"] = master_error or "试听音频（preview.wav）不可用"
            versions.append(full_entry)

            variants_root = directory / "variants"
            # ---- simple / accompaniment / no_drums ----
            for kind, name, desc in VARIANT_SPECS:
                entry = {
                    "id": kind,
                    "name": name,
                    "description": desc,
                    "available": False,
                    "url": "",
                    "duration_seconds": 0.0,
                    "midi_files": [],
                }
                variant_dir = variants_root / kind
                try:
                    variant_project = _make_variant_project(project, kind)
                    if not isinstance(variant_project, dict):
                        raise ValueError("变体工程生成失败")
                    audio = _audio_modules()
                    variant_dir.mkdir(parents=True, exist_ok=True)
                    old_tracks_dir = variant_dir / "tracks"
                    if old_tracks_dir.is_dir():
                        shutil.rmtree(old_tracks_dir, ignore_errors=True)
                    audio["synth"].render_preview(variant_project, str(variant_dir))
                    preview_path = variant_dir / "preview.wav"
                    if not preview_path.is_file():
                        raise RuntimeError("渲染完成但没有生成 preview.wav")
                    midi_rel = audio["midi"].write_midis(variant_project, str(variant_dir)) or []
                    dur = _wav_duration(preview_path) or _duration_seconds(variant_project)
                    entry["available"] = True
                    entry["url"] = _file_url(pid, f"variants/{kind}/preview.wav", updated_at)
                    entry["duration_seconds"] = dur
                    entry["midi_files"] = [
                        {
                            "path": f"variants/{kind}/{rel}",
                            "url": _file_url(pid, f"variants/{kind}/{rel}", updated_at),
                        }
                        for rel in midi_rel
                    ]
                except Exception as exc:  # noqa: BLE001 - 单个变体失败不影响其他版本
                    reason = str(exc).strip().splitlines()[0][:240] if str(exc).strip() else ""
                    entry["available"] = False
                    entry["url"] = ""
                    entry["midi_files"] = []
                    entry["reason"] = reason or f"生成失败（{type(exc).__name__}）"
                versions.append(entry)

            # ---- 高潮切片：B 段起点 → A″ 段终点（含），0.15s 淡入 / 0.4s 淡出 ----
            climax_entry = {
                "id": "climax",
                "name": "高潮切片",
                "description": "B 段到 A″ 段的高能片段（0.15s 淡入 / 0.4s 淡出），适合做预告或短视频配乐",
                "available": False,
                "url": "",
                "duration_seconds": 0.0,
                "midi_files": [],
            }
            try:
                if not master_exists:
                    climax_entry["reason"] = master_error or "试听音频（preview.wav）不可用，无法切高潮片段"
                else:
                    dur = _render_climax(project, directory, variants_root / "climax")
                    if dur is None:
                        climax_entry["reason"] = "缺少 B 段或 A″ 段，无法切高潮片段"
                    else:
                        climax_entry["available"] = True
                        climax_entry["url"] = _file_url(pid, "variants/climax/preview.wav", updated_at)
                        climax_entry["duration_seconds"] = dur
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                climax_entry["reason"] = f"切片失败：{str(exc).strip()[:200] or type(exc).__name__}"
            versions.append(climax_entry)

            if not any(v.get("available") for v in versions):
                raise ApiError(500, "多版本生成失败：所有版本都不可用（试听音频生成失败），请稍后重试。")
            _atomic_write_json(
                variants_root / "index.json",
                {"project_updated_at": updated_at, "generated_at": generated_at, "versions": versions},
            )
            self._send_json(
                200,
                {"ok": True, "project_id": pid, "generated_at": generated_at, "versions": versions},
            )

    # ---- POST ----
    def _route_post(self, path: str, query: dict) -> None:
        state: AppState = self.server.state  # type: ignore[attr-defined]
        if path.startswith("/api/projects/"):
            rest = path[len("/api/projects/"):]
            parts = [p for p in rest.split("/") if p != ""]
            if len(parts) == 3 and parts[1] == "studio" and parts[2] == "notes":
                self._post_studio_notes(state, parts[0])
                return
            if len(parts) == 2 and parts[1] == "variants":
                self._post_variants(state, parts[0])
                return
        if path == "/api/agent/run":
            body = self._read_json_body()
            message = body.get("message", "")
            if message is None:
                message = ""
            if not isinstance(message, str):
                raise ApiError(400, "message 需要是字符串。")
            message = message.strip()
            if len(message) > MAX_MESSAGE_CHARS:
                raise ApiError(400, f"消息太长了，请精简到 {MAX_MESSAGE_CHARS} 字以内。")

            params = body.get("params")
            if params is not None and not isinstance(params, dict):
                raise ApiError(400, "params 需要是对象或 null。")
            if isinstance(params, dict) and len(json.dumps(params, ensure_ascii=False)) > 20_000:
                raise ApiError(400, "params 内容过大。")

            project_id = body.get("project_id")
            if project_id is not None:
                if not isinstance(project_id, str):
                    raise ApiError(400, "project_id 需要是字符串或 null。")
                project_id = project_id.strip() or None
            if project_id is not None and not is_valid_project_id(project_id):
                raise ApiError(404, "没有找到这个作品，可能已被删除；请刷新作品集或重新生成一首。")

            llm_raw = body.get("llm")
            llm = None
            if llm_raw is not None:
                if not isinstance(llm_raw, dict):
                    raise ApiError(400, "llm 需要是对象或 null。")
                for key in ("base_url", "api_key", "model"):
                    value = llm_raw.get(key)
                    if value is not None and not isinstance(value, str):
                        raise ApiError(400, f"llm.{key} 需要是字符串。")
                candidate = {key: (llm_raw.get(key) or "").strip() for key in ("base_url", "api_key", "model")}
                if candidate["base_url"] or candidate["api_key"] or candidate["model"]:
                    llm = candidate

            if project_id and not state.store.exists(project_id):
                raise ApiError(404, "没有找到这个作品，可能已被删除；请刷新作品集或重新生成一首。")
            if not message and not params and not project_id:
                raise ApiError(400, "请告诉我你想做什么：输入一句话，或在左侧选好曲风/乐器/情绪/时长。")

            job_id = state.create_job(message, params, project_id, llm)
            self._send_json(202, {"ok": True, "job_id": job_id})
            return

        if path == "/api/config/test":
            body = self._read_json_body()
            base_url = body.get("base_url") or ""
            api_key = body.get("api_key") or ""
            model = body.get("model") or ""
            for key, value in (("base_url", base_url), ("api_key", api_key), ("model", model)):
                if not isinstance(value, str):
                    raise ApiError(400, f"{key} 需要是字符串。")
            try:
                result = test_llm_connection(base_url, api_key, model)
            except Exception as exc:  # noqa: BLE001 - 测试接口永不抛 500，也绝不泄露 Key
                result = {"ok": False, "error": redact(f"连接测试失败：{type(exc).__name__}", api_key)}
            if not isinstance(result, dict):
                result = {"ok": False, "error": "连接测试返回异常。"}
            if isinstance(result.get("error"), str):
                result["error"] = redact(result["error"], api_key)
            if isinstance(result.get("message"), str):
                result["message"] = redact(result["message"], api_key)
            self._send_json(200, result)
            return

        if path.startswith("/api/"):
            raise ApiError(404, "接口不存在。")
        raise ApiError(404, "页面不存在。")

    # ---- DELETE ----
    def _route_delete(self, path: str, query: dict) -> None:
        state: AppState = self.server.state  # type: ignore[attr-defined]
        if path.startswith("/api/projects/"):
            rest = path[len("/api/projects/"):].strip("/")
            if not rest or "/" in rest:
                raise ApiError(404, "接口不存在。")
            pid = rest
            if not is_valid_project_id(pid):
                raise ApiError(404, "作品不存在。")
            try:
                removed = state.store.delete(pid)
            except (InvalidProjectIdError, OSError) as exc:
                raise ApiError(500, f"删除失败：{type(exc).__name__}")
            if not removed:
                raise ApiError(404, "作品不存在或已被删除。")
            # 同步清理与该工程相关的 job 快照？不必要——job 是历史记录，保留即可。
            self._send_json(200, {"ok": True, "deleted": pid})
            return
        raise ApiError(404, "接口不存在。")


class MuseSmithHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    # 注意：Windows 上 SO_REUSEADDR 允许两个进程“同时”绑定同一端口（重复启动不报错、请求被随机抢走）；
    # 因此只在 POSIX 上允许地址复用，Windows 上端口被占用时会正常抛 OSError，由 app.py 给出中文提示。
    allow_reuse_address = os.name != "nt"
    request_queue_size = 64
    state: AppState | None = None


def create_server(host: str = "127.0.0.1", port: int = 8420, runtime=None, web_dir=None) -> MuseSmithHTTPServer:
    """构造（但不启动）HTTP 服务器。测试可传 port=0 + 临时 runtime/web_dir。"""
    store = ProjectStore(root=runtime) if runtime is not None else ProjectStore()
    state = AppState(store, web_dir=web_dir, host=host, port=port)
    server = MuseSmithHTTPServer((host, int(port)), MuseSmithHandler)
    server.state = state
    try:
        state.port = int(server.server_address[1])
    except Exception:  # noqa: BLE001
        pass
    return server


def serve(host: str = "127.0.0.1", port: int = 8420, runtime=None, web_dir=None):
    """启动并阻塞（app.py 使用；测试请用 create_server + 线程）。"""
    server = create_server(host=host, port=port, runtime=runtime, web_dir=web_dir)
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
