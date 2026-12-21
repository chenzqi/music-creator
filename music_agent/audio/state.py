"""音频输出目录里的轻量状态文件（.audio_state.json）+ Windows 友好的原子写工具。

状态用途：记录「当前磁盘上的 preview / midi / cover 是根据哪一版 project 生成的」，
这样 export_package 可以在工程被修改后自动判断哪些产物过期并补生成，
而不必无条件重渲染（重渲染一次 60 秒歌曲要几秒）。

该文件是内部缓存：不进入 package.zip，也不出现在对用户的文件清单里。

v1.2 起所有落盘都走 `write_bytes_atomic` / `write_text_atomic`：临时文件名带唯一随机后缀
（避免两个并发写撞同一个 `*.tmp`），`os.replace` 失败（Windows 上旧文件仍被 HTTP 响应/
播放器句柄占用时会出现 PermissionError）会小重试几次。
"""
from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path

STATE_FILE = ".audio_state.json"
_TMP_TAG = ".tmp-"


def _tmp_path(path: Path) -> Path:
    return path.with_name(f"{path.name}{_TMP_TAG}{secrets.token_hex(5)}")


def atomic_replace(src, dst, attempts: int = 10, delay: float = 0.06) -> None:
    """把 src 替换成 dst；Windows 上目标被短暂占用时重试；最终失败清理临时文件并抛出。"""
    src, dst = Path(src), Path(dst)
    last_exc = None
    for _ in range(max(1, int(attempts))):
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:  # WinError 5 / 32：目标被其它句柄占用
            last_exc = exc
            time.sleep(delay)
        except OSError as exc:
            last_exc = exc
            time.sleep(delay * 0.5)
    try:
        src.unlink()
    except OSError:
        pass
    raise last_exc if last_exc is not None else OSError(f"无法替换 {dst}")


def write_bytes_atomic(path, data: bytes, attempts: int = 10, delay: float = 0.06) -> None:
    """原子写二进制文件：唯一临时名 + replace 重试。"""
    path = Path(path)
    tmp = _tmp_path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
        atomic_replace(tmp, path, attempts=attempts, delay=delay)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def write_text_atomic(path, text: str, encoding: str = "utf-8", attempts: int = 10, delay: float = 0.06) -> None:
    """原子写文本文件（UTF-8）；先写唯一临时文件再替换。"""
    write_bytes_atomic(path, str(text).encode(encoding), attempts=attempts, delay=delay)


def read_state(out_dir) -> dict:
    """读取状态；任何异常都视为「没有状态」。"""
    path = Path(out_dir) / STATE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def update_state(out_dir, **updates) -> dict:
    """合并写入状态（原子替换，失败静默——状态只是缓存，不影响正确性）。"""
    path = Path(out_dir) / STATE_FILE
    state = read_state(out_dir)
    state.update(updates)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True))
    except OSError:
        pass
    return state
