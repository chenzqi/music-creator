#!/usr/bin/env python3
"""谱梦师 MuseSmith 命令行入口（便于快速验证、批量生成示例、无界面使用）。

生成新歌：
    python cli.py "做一首雨夜的凯尔特民谣，60 秒"
    python cli.py --style celtic --instruments tin_whistle,harp,bodhran --mood "雨夜、温暖" --duration 60
    python cli.py --style baroque --duration 30 --complexity simple --seed 7 --out examples/baroque
修改已有工程：
    python cli.py --revision "B 段更活泼一点，加一把小提琴" --project runtime/projects/<id>
    python cli.py --revision "换一个标题" --project <工程目录或作品 id> [--runtime DIR]
常用参数：
    --runtime DIR      运行目录（默认 <仓库>/runtime 或 MUSIC_AGENT_RUNTIME）
    --out DIR          生成/修改完成后，把整个制作包复制到 DIR
    --mode auto|local  auto=环境里配了 Key 就用大模型，否则本地规划；local=强制本地规划
    --json             只输出一行 JSON 结果（便于脚本调用）
    --quiet            不打印过程
    --verbose          额外打印制作人旁白（narration）
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class CliError(Exception):
    """命令行可预期的错误（中文提示，退出码 2）。"""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="谱梦师 MuseSmith 命令行：生成一首歌 / 用自然语言修改已有作品。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python cli.py \"做一首雨夜的凯尔特民谣，60 秒\"\n"
            "  python cli.py --style rock --duration 30 --mood \"热血、动感\" --out examples/rock\n"
            "  python cli.py --revision \"B 段更活泼，加一把小提琴\" --project runtime/projects/20261218-143512-a1b2c3\n"
            "  python cli.py --revision \"换一个标题\" --project examples/rock\n"
        ),
    )
    parser.add_argument("goal", nargs="?", default=None, help="自然语言目标，例如“做一首雨夜的凯尔特民谣，60 秒”")
    parser.add_argument("--revision", default=None, help="对已有工程执行的中文修改指令，例如“B 段更活泼一点”")
    parser.add_argument("--project", default=None, help="已有工程：工程目录（含 project.json）或作品 id（配合 --runtime）")
    parser.add_argument("--style", default=None, help="曲风 id：celtic/medieval/baroque/egyptian/opera/rock/pop/fusion")
    parser.add_argument("--instruments", default=None, help="乐器 id，用逗号分隔，例如 tin_whistle,harp,bodhran")
    parser.add_argument("--mood", default=None, help="情绪/画面词，例如“雨夜、温暖、怀旧”")
    parser.add_argument("--duration", type=int, default=None, help="目标时长（秒），15–180；常用 30/45/60/90")
    parser.add_argument("--complexity", choices=["simple", "standard"], default=None, help="编配复杂度")
    parser.add_argument("--bpm", type=int, default=None, help="速度（50–180）")
    parser.add_argument("--title", default=None, help="标题（可选）")
    parser.add_argument("--seed", type=int, default=None, help="随机种子（可选，便于复现）")
    parser.add_argument("--runtime", default=None, help="运行目录（默认 <仓库>/runtime 或 MUSIC_AGENT_RUNTIME）")
    parser.add_argument("--out", default=None, help="完成后把制作包复制到该目录")
    parser.add_argument("--mode", choices=["auto", "local"], default="auto", help="auto（默认）或 local（强制本地规划）")
    parser.add_argument("--json", action="store_true", help="只输出一行 JSON 结果")
    parser.add_argument("--quiet", action="store_true", help="不打印过程事件")
    parser.add_argument("--verbose", action="store_true", help="额外打印制作人旁白（narration）")
    return parser


def _resolve_project(value: str, runtime: str | None):
    """把 --project 解析为 (store, project_id)。"""
    from music_agent.store import ProjectStore

    raw = (value or "").strip()
    if not raw:
        raise CliError("修改需要 --project <工程目录或作品 id>。")
    path = Path(raw).expanduser()
    if path.is_dir() and (path / "project.json").is_file():
        try:
            data = json.loads((path / "project.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CliError(f"读取 {path / 'project.json'} 失败：{type(exc).__name__}")
        pid = str(data.get("id") or "").strip()
        if not pid:
            raise CliError("工程目录里的 project.json 缺少 id 字段。")
        if path.name != pid:
            raise CliError(
                f"工程目录名（{path.name}）与 project.json 里的 id（{pid}）不一致；"
                f"请把目录改名为 id，或改用 --project {pid} --runtime <包含 projects 的 runtime 目录>。"
            )
        return ProjectStore(projects_dir=path.parent), pid
    if path.exists():
        raise CliError(f"--project 需要是包含 project.json 的工程目录，或作品 id：{value}")
    # 当作作品 id
    try:
        store = ProjectStore(root=runtime) if runtime else ProjectStore()
    except Exception as exc:  # noqa: BLE001
        raise CliError(f"无法打开运行目录：{type(exc).__name__}: {exc}")
    if store.exists(raw):
        return store, raw
    raise CliError(
        f"没有找到工程「{value}」：它既不是包含 project.json 的目录，也不是 {store.projects_dir} 下的作品 id。\n"
        "  可以先运行 python cli.py 生成一首，或查看目录里的作品 id。"
    )


def _print_event(event: dict, verbose: bool) -> None:
    kind = event.get("type")
    if kind == "plan":
        steps = " → ".join(str(s.get("label") or s.get("id")) for s in (event.get("steps") or []) if isinstance(s, dict))
        mode = "大模型模式" if event.get("mode") == "llm" else "本地规划模式"
        print(f"\n[{mode}] 计划：{steps}", flush=True)
    elif kind == "narration":
        if verbose:
            print(f"  💬 {event.get('text', '')}", flush=True)
    elif kind == "tool_start":
        print(f"  ▶ {event.get('label') or event.get('tool')}：{event.get('summary', '')}", flush=True)
    elif kind == "tool_end":
        mark = "✓" if event.get("ok") else "✗"
        print(f"  {mark} {event.get('label') or event.get('tool')}：{event.get('summary', '')}", flush=True)
    elif kind == "validation":
        if event.get("ok"):
            print(f"  ✓ 校验通过（第 {event.get('attempt')} 次）", flush=True)
        else:
            issues = event.get("issues") or []
            print(f"  ! 校验发现 {len(issues)} 个问题（第 {event.get('attempt')} 次）", flush=True)
    elif kind == "revision":
        print(f"  ✎ 修改已应用：{event.get('summary', '')}", flush=True)
    elif kind == "warning":
        print(f"  ⚠ {event.get('text', '')}", flush=True)
    elif kind == "error":
        print(f"  ✗ {event.get('message', '处理失败')}", flush=True)


def _copy_out(project_dir: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(project_dir, out_dir, dirs_exist_ok=True)


def main(argv=None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.revision and args.goal:
        parser.error("--revision 与目标文本不能同时使用：修改已有工程请只传 --revision，生成新歌请只传目标文本/参数。")
    if args.revision:
        if not args.project:
            parser.error("--revision 需要同时提供 --project <工程目录或作品 id>。")
    elif args.goal is None and not any(
        value is not None
        for value in (args.style, args.instruments, args.mood, args.duration, args.complexity, args.bpm, args.title)
    ):
        parser.error(
            "请告诉我你想做什么，例如：\n"
            "  python cli.py \"做一首雨夜的凯尔特民谣，60 秒\"\n"
            "  python cli.py --style baroque --duration 30\n"
            "  python cli.py --revision \"B 段更活泼一点\" --project <工程目录或 id>"
        )

    from music_agent.agent.runtime import run_agent
    from music_agent.store import ProjectStore

    events: list[dict] = []
    human = not args.quiet and not args.json

    def emit(event: dict) -> None:
        events.append(event)
        if human:
            try:
                _print_event(event, args.verbose)
            except Exception:  # noqa: BLE001
                pass

    try:
        if args.revision:
            store, pid = _resolve_project(args.project, args.runtime)
            message = args.revision
            params = None
            project_id = pid
        else:
            project_id = None
            store = ProjectStore(root=args.runtime) if args.runtime else ProjectStore()
            message = (args.goal or "").strip()
            params = {}
            if args.style:
                params["style_id"] = args.style
            if args.instruments:
                params["instruments"] = [part.strip() for part in args.instruments.split(",") if part.strip()]
            if args.mood:
                params["mood"] = args.mood
            if args.duration is not None:
                params["duration_seconds"] = int(args.duration)
            if args.complexity:
                params["complexity"] = args.complexity
            if args.bpm is not None:
                params["bpm"] = int(args.bpm)
            if args.title:
                params["title"] = args.title
            if args.seed is not None:
                params["seed"] = int(args.seed)
            if not params:
                params = None
    except CliError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"✗ {exc}", file=sys.stderr)
        return 2

    try:
        result = run_agent(
            message,
            params,
            project_id,
            None,
            store,
            emit,
            force_local=(args.mode == "local"),
        )
    except KeyboardInterrupt:
        print("\n已中断。", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001
        if args.json:
            print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        else:
            print(f"✗ 运行失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    ok = bool(result.get("ok"))
    pid = result.get("project_id")
    message_out = result.get("message") or ""
    error_out = result.get("error") or ""

    # 找到工程目录（无论成功失败，只要 project_id 存在）
    project_dir = None
    zip_path = None
    if pid:
        try:
            project_dir = store.dir(pid)
            candidate = project_dir / "package.zip"
            if candidate.is_file():
                zip_path = candidate
        except Exception:  # noqa: BLE001
            project_dir = None

    out_dir = None
    if ok and project_dir is not None and out_dir is None and args.out:
        out_dir = Path(args.out).expanduser().resolve()
        try:
            _copy_out(project_dir, out_dir)
        except OSError as exc:
            print(f"⚠ 制作包复制到 {out_dir} 失败：{exc}", file=sys.stderr)
            out_dir = None

    if args.json:
        payload = {
            "ok": ok,
            "mode": result.get("mode"),
            "project_id": pid,
            "message": message_out,
            "error": error_out or None,
            "project_dir": str(project_dir) if project_dir else None,
            "zip": str(zip_path) if zip_path else None,
            "out_dir": str(out_dir) if out_dir else None,
            "events": len(events),
        }
        print(json.dumps(payload, ensure_ascii=False))
    else:
        if ok:
            if message_out and not args.quiet:
                print("\n" + "-" * 62)
                print(message_out)
                print("-" * 62)
            if project_dir is not None and not args.quiet:
                print(f"\n工程目录：{project_dir}")
                if zip_path:
                    print(f"制作包：{zip_path}")
                if out_dir:
                    print(f"已复制到：{out_dir}")
        else:
            print(f"\n✗ 处理失败：{error_out or message_out or '未知原因'}", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
