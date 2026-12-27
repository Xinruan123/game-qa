"""game-qa 命令行。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import sys

from . import analyze, report
from .editor import EditorError
from .engine import KEEP_RUNS, load, qa_dir
from .scenario import PASS, lint
from .service import request, socket_path, submit, worker


def scenarios(project, name):
    folder = os.path.join(qa_dir(project), "scenarios")
    names = sorted(f[:-5] for f in os.listdir(folder) if f.endswith(".json")) if name is None else [name]
    result, bad = [], False
    for n in names:
        path = os.path.join(folder, n + ".json")
        if not os.path.isfile(path):
            sys.exit("没有剧本 %s" % path)
        s = load(path)
        problems = lint(s)
        print("%s  %s" % ("✗" if problems else "✓", n))
        for p in problems:
            print("   " + p)
        bad |= bool(problems)
        result.append((n, s))
    if bad:
        sys.exit(1)
    return result


def run(args):
    project = os.path.abspath(args.project)
    todo = scenarios(project, None if args.all else args.scenario)
    failed = False
    for index, (name, scenario) in enumerate(todo * args.repeat):
        try:
            result = submit(project, name, args.cold and index == 0)
            out = Path(result["report"]).parent
            data = load(out / "result.json")
            if not args.no_ai and data["marks"]:
                print("  AI 分析 …", flush=True)
                marker = out / ".analyzing"
                marker.touch()
                try:
                    data["ai"] = analyze.analyze(str(out), scenario, data["marks"], result["verdict"])
                    report.write(str(out), data)
                finally:
                    marker.unlink(missing_ok=True)
            runs = sorted((d for d in out.parent.iterdir() if (d / "result.json").is_file()),
                          key=lambda d: d.stat().st_mtime)
            for old in runs[:-KEEP_RUNS]:
                if old != out and not (old / ".analyzing").exists():
                    shutil.rmtree(old, ignore_errors=True)
            failed |= result["verdict"] != PASS
            print("  %s %s\n  %s" % (result["verdict"], result.get("reason") or "", result["report"]), flush=True)
        except Exception as e:
            failed = True
            print("  无法完成 %s" % e, flush=True)
    sys.exit(1 if failed else 0)


def mute(args):
    path = os.path.join(qa_dir(os.path.abspath(args.project)), "muted.json")
    muted = load(path) if os.path.exists(path) else {}
    muted[args.id] = args.why
    with open(path, "w", encoding="utf-8") as f:
        json.dump(muted, f, ensure_ascii=False, indent=2)


def control(args):
    if args.action == "clean":
        sys.exit("原工程模式禁用 clean，不删除任何工程文件")
    project = os.path.abspath(args.project)
    path = socket_path(project)
    op = args.action
    if op == "restart":
        print(submit(project, None, cold=True))
        return
    try:
        result = request(path, {"op": op, "job": args.job})
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (FileNotFoundError, ConnectionRefusedError):
        if op == "cancel":
            sys.exit("找不到任务")
        print("服务未运行")


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    top = argparse.ArgumentParser(prog="qa")
    sub = top.add_subparsers(required=True)
    c = sub.add_parser("check", help="只检查剧本格式")
    c.add_argument("project")
    c.add_argument("scenario", nargs="?")
    c.set_defaults(go=lambda a: scenarios(os.path.abspath(a.project), a.scenario))
    r = sub.add_parser("run", help="跑剧本并出报告")
    r.add_argument("project")
    r.add_argument("scenario", nargs="?")
    r.add_argument("--all", action="store_true", help="跑全部剧本")
    r.add_argument("--repeat", type=int, default=1, help="重复几遍")
    r.add_argument("--no-ai", action="store_true", help="只做程序判定")
    r.add_argument("--keep-open", action="store_true", help="跑完不关原工程编辑器")
    r.add_argument("--cold", action="store_true", help="重新建立测试连接，保留 Unity")
    r.set_defaults(go=run)
    w = sub.add_parser("worker", help=argparse.SUPPRESS)
    w.add_argument("project")
    w.set_defaults(go=lambda a: worker(os.path.abspath(a.project)))
    m = sub.add_parser("mute", help="屏蔽一条已知报错")
    m.add_argument("project")
    m.add_argument("id")
    m.add_argument("why")
    m.set_defaults(go=mute)
    for action in ("status", "stop", "cancel", "restart", "clean"):
        cmd = sub.add_parser(action)
        cmd.add_argument("project")
        if action == "cancel":
            cmd.add_argument("job")
        cmd.set_defaults(go=control, action=action, job=None)
    args = top.parse_args()
    if args.go is run and not args.all and not args.scenario:
        top.error("写剧本名，或用 --all")
    try:
        args.go(args)
    except (EditorError, RuntimeError, OSError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
