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
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
import traceback
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import config
from .agent import runtime as agent_runtime
from .agent.llm import redact, test_llm_connection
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
    if not (rel in ALLOWED_FILES or TRACK_FILE_RE.match(rel)):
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
        "config": cfg,
    }


# ---------------------------------------------------------------------------
# HTTP Handler
# ---------------------------------------------------------------------------

class MuseSmithHandler(BaseHTTPRequestHandler):
    server_version = "MuseSmith/1.0"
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
        if self.command == "HEAD" or length <= 0:
            return
        remaining = length
        with open(target, "rb") as fh:
            fh.seek(start)
            while remaining > 0:
                chunk = fh.read(min(64 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    # ---- 请求体 ----
    def _read_json_body(self) -> dict:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise ApiError(400, "请求体为空：需要发送 JSON 请求体。")
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            raise ApiError(400, "请求体长度不合法。")
        if length <= 0:
            raise ApiError(400, "请求体为空：需要发送 JSON 请求体。")
        if length > MAX_BODY_BYTES:
            raise ApiError(413, "请求体过大（上限 1MB）。")
        try:
            raw = self.rfile.read(length)
        except OSError:
            raise ApiError(400, "请求体读取失败。")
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

    # ---- POST ----
    def _route_post(self, path: str, query: dict) -> None:
        state: AppState = self.server.state  # type: ignore[attr-defined]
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
