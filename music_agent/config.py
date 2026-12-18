"""全局路径、版本与 LLM 配置读取。

本模块不依赖任何第三方库。其他模块请通过这里拿路径和配置，不要各自硬编码。
"""
from __future__ import annotations

import os
from pathlib import Path

VERSION = "1.0.0"
APP_NAME = "谱梦师 MuseSmith"
APP_TAGLINE = "AI 编曲制作陪练 · 把一句想法，做成一首属于你的歌"

# 仓库根目录（music_agent/ 的上一级）
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
WEB_DIR = ROOT / "web"
DOCS_DIR = ROOT / "docs"
EXAMPLES_DIR = ROOT / "examples"

DEFAULT_LLM_BASE_URL = "https://api.openai.com/v1"
DEFAULT_LLM_MODEL = "gpt-4o-mini"


def runtime_dir() -> Path:
    """运行时目录（工程、输出）。可用 MUSIC_AGENT_RUNTIME 覆盖。"""
    raw = os.environ.get("MUSIC_AGENT_RUNTIME") or str(ROOT / "runtime")
    path = Path(raw).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def projects_dir() -> Path:
    path = runtime_dir() / "projects"
    path.mkdir(parents=True, exist_ok=True)
    return path


# 兼容直接 import 的常量（server / store 可优先用函数，以便测试时重定向）
RUNTIME_DIR = runtime_dir()
PROJECTS_DIR = projects_dir()


def load_dotenv(force: bool = False) -> None:
    """极简 .env 读取：KEY=VALUE / export KEY=VALUE / 忽略 # 注释。

    已存在的环境变量不会被覆盖（除非 force=True）。不依赖 python-dotenv。
    """
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and (force or key not in os.environ):
            os.environ[key] = value


def _first_env(*names: str) -> str:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def env_llm_config() -> dict:
    """从环境变量/.env 读取 LLM 配置。

    返回 {"configured": bool, "base_url": str, "model": str, "api_key": str}。
    api_key 仅用于服务端请求，绝不可返回给前端或写入日志。
    """
    load_dotenv()
    base_url = _first_env("MUSIC_AGENT_LLM_BASE_URL", "OPENAI_BASE_URL") or DEFAULT_LLM_BASE_URL
    model = _first_env("MUSIC_AGENT_LLM_MODEL", "OPENAI_MODEL") or DEFAULT_LLM_MODEL
    api_key = _first_env("MUSIC_AGENT_LLM_API_KEY", "OPENAI_API_KEY")
    return {
        "configured": bool(api_key),
        "base_url": base_url.rstrip("/"),
        "model": model,
        "api_key": api_key,
    }


def public_llm_config() -> dict:
    """可安全返回给前端的配置视图（不含 key）。"""
    cfg = env_llm_config()
    return {
        "llm_configured": cfg["configured"],
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "mode": "llm" if cfg["configured"] else "local",
    }
