"""命令行：check / run / mute / clean。"""
import argparse
import hashlib
import json
import os
import shutil
import signal
import sys
import time

from . import analyze, report
from .clone import ROOT, Clone, CloneError, CompileError
from .link import Link, LinkError
from .scenario import BLOCKED, FAIL, PASS, Blocked, Runner, lint

KEEP_RUNS = 20


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def qa_dir(project):
    folder = os.path.join(project, "Tools/QA")
    if not os.path.isfile(os.path.join(folder, "project.json")):
        sys.exit("%s 还没有接入：缺少 Tools/QA/project.json" % project)
    return folder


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


def findings(events, muted):
    """插件报的报错、卡顿等，按内容合并；编号由内容算出，同一条每次都一样。"""
    merged = {}
    for e in events:
        f = e.get("finding")
        if e.get("kind") != "finding" or not f:
            continue
        sign = f.get("signature") or f.get("summary", "")
        key = hashlib.sha1(sign.encode()).hexdigest()[:8]
        if key not in muted:
            merged.setdefault(key, {"id": key, "summary": f.get("summary", ""), "count": 0})["count"] += 1
    return list(merged.values())


def wait_ready(link, config, alive):
    """开局并等到可以操作。进出 Play 时连接会断，所以失败就重试到超时为止。"""
    end, started_on, last = time.time() + config["readyTimeout"], None, "没有进入 Play"
    while time.time() < end:
        alive()
        try:
            # 插件在编辑模式下也连着；进 Play 的域重载会清掉静态变量并换一条连接，所以每条新连接都要重新 Start
            connection = link.ws
            if started_on is not connection or connection is None:
                if not link.playing():
                    time.sleep(0.3)
                    continue
                link.call("type:QaAdapter", "Start")
                started_on = connection
            if link.call("type:QaAdapter", "Ready"):
                return
            last = "Ready() 一直是 false"
        except LinkError as e:
            last = str(e)
        time.sleep(0.5)
    raise Blocked("开局 %d 秒仍没就绪：%s" % (config["readyTimeout"], last))


def launch(clone, link):
    """同步并启动副本；编译失败时重新同步一次再试（可能正好拷到别人改了一半的代码）。"""
    for attempt in (1, 2):
        print("同步副本 …", flush=True)
        clone.sync()
        print("启动编辑器 …", flush=True)
        clone.start(link.url)
        try:
            link.wait_connected(900, clone.alive)
            return
        except CompileError:
            clone.stop()
            if attempt == 2:
                raise
            print("编译失败，重新同步后再试一次", flush=True)
            time.sleep(20)


def run(args):
    project = os.path.abspath(args.project)
    todo = scenarios(project, None if args.all else args.scenario)
    config = load(os.path.join(qa_dir(project), "project.json"))
    muted_file = os.path.join(qa_dir(project), "muted.json")
    muted = load(muted_file) if os.path.exists(muted_file) else {}
    results, link, clone, broken = [], Link(), None, None
    try:
        try:
            clone = Clone(project, config)
            launch(clone, link)
        except (CloneError, LinkError) as e:
            broken = str(e)
        for index, (name, s) in enumerate(todo * args.repeat):
            out = os.path.join(project, "Library/GameQA", time.strftime("%m%d-%H%M%S-") + name)
            os.makedirs(out)
            began, first_event, runner = time.time(), len(link.events), None
            print("▶ %s" % name, flush=True)
            verdict, reason = BLOCKED, broken
            if not broken:
                try:
                    if index:   # 停下 Play，启动包会自动重新开一局
                        link.stop_play()
                        time.sleep(3)
                        link.wait_connected(120, clone.alive)
                    wait_ready(link, config, clone.alive)
                    runner = Runner(link, s, config, out)
                    verdict, reason = runner.run()
                except (Blocked, LinkError, CloneError) as e:
                    verdict, reason = BLOCKED, str(e)
            found = findings(link.events[first_event:], muted)
            if verdict == PASS and s.get("failOnError") and found:
                verdict, reason = FAIL, "运行中有新报错"
            ai = None
            if runner and runner.marks and not args.no_ai:
                print("  AI 分析 …", flush=True)
                ai = analyze.analyze(out, s, runner.marks, verdict)
            if clone and os.path.exists(clone.log):
                shutil.copy2(clone.log, os.path.join(out, "unity.log"))
            report.write(out, {"project": config["name"], "scenario": name, "goal": s["goal"], "verdict": verdict,
                               "reason": reason, "time": time.strftime("%Y-%m-%d %H:%M"), "seconds": round(time.time() - began),
                               "steps": runner.log if runner else [], "marks": runner.marks if runner else {},
                               "motions": runner.motions if runner else [],
                               "findings": found, "ai": ai})
            print("  %s %s\n  %s" % (verdict, reason or "", os.path.join(out, "report.html")), flush=True)
            results.append(verdict)
    finally:
        if clone and not args.keep_open:
            clone.stop()
        link.close()
    runs = os.path.join(project, "Library/GameQA")
    for old in sorted(os.listdir(runs), key=lambda n: os.path.getmtime(os.path.join(runs, n)))[:-KEEP_RUNS]:
        shutil.rmtree(os.path.join(runs, old))
    sys.exit(0 if all(v == PASS for v in results) else 1)


def mute(args):
    path = os.path.join(qa_dir(os.path.abspath(args.project)), "muted.json")
    muted = load(path) if os.path.exists(path) else {}
    muted[args.id] = args.why
    with open(path, "w", encoding="utf-8") as f:
        json.dump(muted, f, ensure_ascii=False, indent=2)


def clean(args):
    name = load(os.path.join(qa_dir(os.path.abspath(args.project)), "project.json"))["name"]
    target = os.path.join(ROOT, name + "_QA")
    if os.path.isdir(target):
        shutil.rmtree(target)
        print("已删除", target)


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # 被终止时也走 finally，关掉副本编辑器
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
    r.add_argument("--keep-open", action="store_true", help="跑完不关副本编辑器")
    r.set_defaults(go=run)
    m = sub.add_parser("mute", help="屏蔽一条已知报错")
    m.add_argument("project")
    m.add_argument("id")
    m.add_argument("why")
    m.set_defaults(go=mute)
    d = sub.add_parser("clean", help="删除项目的副本")
    d.add_argument("project")
    d.set_defaults(go=clean)
    args = top.parse_args()
    if args.go is run and not args.all and not args.scenario:
        top.error("写剧本名，或用 --all")
    args.go(args)


main()
