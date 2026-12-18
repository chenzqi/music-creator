"""工程持久化（ProjectStore）。

目录约定（见 docs/CONTRACT.md §6.5）：
    <runtime>/projects/<project_id>/project.json   当前工程状态
    <runtime>/projects/<project_id>/...            音频 / 封面 / 分轨 / 打包产物

本模块只依赖标准库。所有写操作走“临时文件 + os.replace”的原子写，
并对同一 store 实例的磁盘操作加可重入锁，避免并发 job 互相踩踏。
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
from datetime import datetime
from pathlib import Path

from . import config

# 工程 id 只允许字母数字、连字符、下划线（同时也是防路径穿越的第一道闸）。
PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,80}$")

# 作品集摘要所需的固定字段（缺省值保持稳定，前端可放心读取）。
SUMMARY_FIELDS = (
    "id",
    "title",
    "style_id",
    "style_name",
    "bpm",
    "mood",
    "created_at",
    "updated_at",
    "revision_count",
    "cover_url",
    "preview_url",
    "instrument_names",
    "duration_seconds",
)


class ProjectNotFoundError(FileNotFoundError):
    """工程不存在（或 project.json 缺失）。"""


class InvalidProjectIdError(ValueError):
    """工程 id 不合法（疑似路径穿越）。"""


def now_iso() -> str:
    """带时区的 ISO8601 秒级时间戳，全项目统一格式。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def is_valid_project_id(project_id: object) -> bool:
    """工程 id 是否合法（仅 ASCII 安全字符）。"""
    return isinstance(project_id, str) and bool(PROJECT_ID_RE.match(project_id))


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class ProjectStore:
    """工程存储。

    参数：
        root: runtime 根目录；工程放在 ``<root>/projects/<id>/``。
              缺省时用 ``config.runtime_dir()``（会读取 ``MUSIC_AGENT_RUNTIME``）。
        projects_dir: 直接指定工程集合目录（CLI 的 ``--project <dir>`` 场景用）。
    """

    def __init__(self, root: str | os.PathLike | None = None, *, projects_dir: str | os.PathLike | None = None):
        if projects_dir is not None:
            self.projects_dir = Path(projects_dir).expanduser().resolve()
            self.root = self.projects_dir.parent
        else:
            base = Path(root).expanduser().resolve() if root is not None else config.runtime_dir()
            self.root = base
            self.projects_dir = base / "projects"
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    # ---------- 路径 ----------
    def dir(self, project_id: str) -> Path:
        """返回工程目录（不创建、不校验存在性；校验 id 合法性）。"""
        if not is_valid_project_id(project_id):
            raise InvalidProjectIdError(f"工程 id 不合法：{project_id!r}")
        path = (self.projects_dir / project_id).resolve()
        # 双保险：解析后的目录必须仍在 projects_dir 之下。
        try:
            path.relative_to(self.projects_dir)
        except ValueError as exc:  # pragma: no cover - 正则已挡住绝大多数情况
            raise InvalidProjectIdError(f"工程 id 不合法：{project_id!r}") from exc
        return path

    def project_file(self, project_id: str) -> Path:
        return self.dir(project_id) / "project.json"

    # ---------- id / 存在性 ----------
    def new_project_id(self) -> str:
        """生成 ``YYYYMMDD-HHMMSS-xxxxxx`` 形式的唯一 id。"""
        with self._lock:
            for _ in range(20):
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                candidate = f"{stamp}-{secrets.token_hex(3)}"
                if not (self.projects_dir / candidate).exists():
                    return candidate
            # 极端情况下的兜底（几乎不会走到）。
            return f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(8)[:6]}"

    def exists(self, project_id: object) -> bool:
        """工程是否存在（以 project.json 为准）。"""
        if not is_valid_project_id(project_id):
            return False
        try:
            return self.project_file(project_id).is_file()  # type: ignore[arg-type]
        except (InvalidProjectIdError, OSError):
            return False

    # ---------- 读写 ----------
    def save(self, project: dict) -> dict:
        """原子保存工程，并刷新 ``updated_at``。

        - 缺少 ``id`` 时自动生成；缺少 ``created_at`` / ``schema_version`` 时补齐。
        - 先写同目录临时文件再 ``os.replace``，崩溃也不会留下半截 JSON。
        """
        if not isinstance(project, dict):
            raise TypeError("project 必须是 dict")
        project_id = project.get("id")
        if not project_id:
            project_id = self.new_project_id()
            project["id"] = project_id
        if not is_valid_project_id(project_id):
            raise InvalidProjectIdError(f"工程 id 不合法：{project_id!r}")
        now = now_iso()
        project.setdefault("created_at", now)
        project.setdefault("schema_version", 1)
        project["updated_at"] = now

        directory = self.dir(project_id)
        payload = json.dumps(project, ensure_ascii=False, indent=2)
        with self._lock:
            directory.mkdir(parents=True, exist_ok=True)
            target = directory / "project.json"
            tmp = directory / f".project.json.tmp-{secrets.token_hex(4)}"
            try:
                with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(payload)
                    fh.flush()
                    try:
                        os.fsync(fh.fileno())
                    except OSError:  # 某些文件系统不支持 fsync，忽略
                        pass
                os.replace(tmp, target)
            finally:
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
        return project

    def load(self, project_id: str) -> dict:
        """读取工程；id 非法抛 InvalidProjectIdError，缺失抛 ProjectNotFoundError。"""
        if not is_valid_project_id(project_id):
            raise InvalidProjectIdError(f"工程 id 不合法：{project_id!r}")
        target = self.project_file(project_id)
        with self._lock:
            if not target.is_file():
                raise ProjectNotFoundError(f"没有找到作品：{project_id}")
            try:
                raw = target.read_text(encoding="utf-8")
                data = json.loads(raw)
            except (OSError, ValueError) as exc:
                raise ProjectNotFoundError(f"作品文件无法读取：{project_id}") from exc
        if not isinstance(data, dict):
            raise ProjectNotFoundError(f"作品文件格式异常：{project_id}")
        data.setdefault("id", project_id)
        return data

    def try_load(self, project_id: str) -> dict | None:
        """安全读取：不存在或损坏返回 None（列表/摘要遍历时用）。"""
        try:
            return self.load(project_id)
        except (ProjectNotFoundError, InvalidProjectIdError):
            return None

    # ---------- 摘要 / 列表 ----------
    def summary_from_project(self, project: dict) -> dict:
        """把完整工程压缩成作品集卡片所需的摘要。"""
        project_id = str(project.get("id") or "")
        style = project.get("style") or {}
        instruments = project.get("instruments") or []
        names: list[str] = []
        for item in instruments:
            if isinstance(item, dict):
                name = item.get("name") or item.get("id")
            else:
                name = str(item)
            if name:
                names.append(str(name))

        cover_url = None
        preview_url = None
        if is_valid_project_id(project_id):
            directory = self.dir(project_id)
            if (directory / "cover.png").is_file():
                cover_url = f"/files/{project_id}/cover.png"
            if (directory / "preview.wav").is_file():
                preview_url = f"/files/{project_id}/preview.wav"

        revision = project.get("revision") or {}
        summary = {
            "id": project_id,
            "title": project.get("title") or "未命名作品",
            "style_id": style.get("id") or project.get("style_id") or "",
            "style_name": style.get("name") or project.get("style_name") or "",
            "bpm": _safe_int(project.get("bpm")),
            "mood": project.get("mood") or "",
            "created_at": project.get("created_at") or "",
            "updated_at": project.get("updated_at") or "",
            "revision_count": _safe_int(revision.get("count")) if isinstance(revision, dict) else 0,
            "cover_url": cover_url,
            "preview_url": preview_url,
            "instrument_names": names,
            "duration_seconds": round(_safe_float(project.get("duration_seconds")), 2),
        }
        return summary

    def list(self) -> list[dict]:
        """列出全部作品摘要，按 updated_at 倒序（最新在前）。"""
        with self._lock:
            try:
                entries = [p for p in self.projects_dir.iterdir() if p.is_dir()]
            except OSError:
                return []
        summaries: list[dict] = []
        for entry in entries:
            if not is_valid_project_id(entry.name):
                continue
            project = self.try_load(entry.name)
            if project is None:
                continue
            try:
                summaries.append(self.summary_from_project(project))
            except (InvalidProjectIdError, OSError):
                continue
        summaries.sort(
            key=lambda s: (str(s.get("updated_at") or ""), str(s.get("created_at") or ""), str(s.get("id") or "")),
            reverse=True,
        )
        return summaries

    # ---------- 删除 ----------
    def delete(self, project_id: str) -> bool:
        """删除整个工程目录；不存在返回 False。"""
        directory = self.dir(project_id)  # id 非法直接抛错，不会误删
        with self._lock:
            if not directory.is_dir():
                return False
            shutil.rmtree(directory, ignore_errors=False)
            return True
