#!/usr/bin/env python3
"""谱梦师 MuseSmith — 启动入口。

用法：
    python app.py                      # 默认 http://127.0.0.1:8420，并尝试打开浏览器
    python app.py --port 8421          # 换端口
    python app.py --host 0.0.0.0       # 监听所有网卡（局域网可访问）
    python app.py --no-open            # 不自动打开浏览器（测试/无界面环境）
    python app.py --runtime ./runtime  # 指定运行目录（工程与产物）
环境变量：MUSIC_AGENT_NO_OPEN=1 等价于 --no-open；MUSIC_AGENT_RUNTIME 可覆盖运行目录。
"""
from __future__ import annotations

import argparse
import errno
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="app.py",
        description="谱梦师 MuseSmith — AI 编曲制作陪练（本地规划 / 大模型两种模式）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python app.py\n"
            "  python app.py --port 8421 --no-open\n"
            "  python app.py --host 0.0.0.0 --port 8420\n"
            "  python app.py --runtime ./runtime\n"
            "配置大模型：复制 .env.example 为 .env 并填入 API Key，或在网页右上角「设置」里临时填写。"
        ),
    )
    parser.add_argument("--port", type=int, default=8420, help="监听端口（默认 8420）")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1；0.0.0.0 表示所有网卡）")
    parser.add_argument("--no-open", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--runtime", default=None, help="运行目录（默认 <仓库>/runtime；可用 MUSIC_AGENT_RUNTIME 覆盖）")
    return parser


def _should_open(args) -> bool:
    if args.no_open:
        return False
    env = os.environ.get("MUSIC_AGENT_NO_OPEN", "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        return False
    return True


def _is_addr_in_use(exc: OSError) -> bool:
    codes = {
        getattr(exc, "errno", None),
        getattr(exc, "winerror", None),
    }
    if codes & {errno.EADDRINUSE, 10048, 48, 98}:
        return True
    text = str(exc).lower()
    return "address already in use" in text or "10048" in text or "only one usage of each socket address" in text


def _is_permission_denied(exc: OSError) -> bool:
    codes = {getattr(exc, "errno", None), getattr(exc, "winerror", None)}
    if codes & {errno.EACCES, errno.EPERM, 10013, 13}:
        return True
    text = str(exc).lower()
    return "permission" in text or "access" in text and "denied" in text or "10013" in text


def main(argv=None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if not (1 <= int(args.port) <= 65535):
        parser.error("--port 需要在 1–65535 之间。")

    # 延迟导入：让 --help 快速返回，也便于给出清晰的导入错误。
    try:
        from music_agent import config
        from music_agent.server import create_server
    except Exception as exc:  # noqa: BLE001
        print(f"✗ 启动失败：无法加载 music_agent（{type(exc).__name__}: {exc}）。")
        print("  请确认在项目根目录运行，且依赖已安装：pip install -r requirements.txt")
        return 1

    runtime = None
    if args.runtime:
        runtime = str(Path(args.runtime).expanduser().resolve())

    try:
        server = create_server(host=args.host, port=int(args.port), runtime=runtime)
    except OSError as exc:
        if _is_addr_in_use(exc):
            print(f"✗ 启动失败：端口 {args.port} 已被占用（或地址 {args.host} 不可用）。")
            print(f"  请换一个端口重试，例如：python app.py --port {int(args.port) + 1} --no-open")
        elif _is_permission_denied(exc):
            print(f"✗ 启动失败：没有权限监听 {args.host}:{args.port}。请换一个大于 1024 的端口，或检查防火墙/安全软件。")
        elif args.host not in ("127.0.0.1", "localhost", "0.0.0.0", "::", "::1"):
            print(f"✗ 启动失败：无法绑定地址 {args.host}:{args.port}（{exc}）。")
            print("  本机使用请保持默认 --host 127.0.0.1；需要局域网访问可用 --host 0.0.0.0。")
        else:
            print(f"✗ 启动失败：{exc}")
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"✗ 启动失败：{type(exc).__name__}: {exc}")
        return 1

    state = server.state
    actual_port = state.port if state and state.port else int(args.port)
    display_host = args.host
    if display_host in ("0.0.0.0", "::", ""):
        display_host = "127.0.0.1"
    url = f"http://{display_host}:{actual_port}/"

    try:
        cfg = config.public_llm_config()
    except Exception:  # noqa: BLE001
        cfg = {"llm_configured": False, "base_url": "", "model": "", "mode": "local"}

    print("=" * 62)
    print("  谱梦师 MuseSmith — AI 编曲制作陪练")
    print("=" * 62)
    print(f"  打开地址：{url}")
    if args.host in ("0.0.0.0", "::"):
        print("  已监听所有网卡：同一局域网内的设备可用本机 IP 访问（注意防火墙放行）。")
    if cfg.get("llm_configured"):
        print(f"  运行模式：大模型模式（{cfg.get('model')} @ {cfg.get('base_url')}）")
    else:
        print("  运行模式：本地规划模式（无需 API Key；在网页「设置」里或 .env 中配置大模型后可切换）")
    print(f"  工程目录：{state.store.projects_dir if state else ''}")
    print(f"  提示：按 Ctrl+C 停止服务；加 --no-open 可不自动打开浏览器。")
    print("=" * 62, flush=True)

    if _should_open(args):
        def _open_browser():
            time.sleep(0.6)
            try:
                webbrowser.open(url)
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=_open_browser, name="open-browser", daemon=True).start()

    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\n正在停止服务…", flush=True)
    finally:
        try:
            server.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            server.server_close()
        except Exception:  # noqa: BLE001
            pass
    print("已停止。作品都保存在工程目录里，下次启动还能在「作品集」看到。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
