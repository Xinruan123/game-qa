"""单个常驻 QA worker 使用的 Unity 生命周期和剧本执行逻辑。"""
import hashlib
import json
import os
import subprocess
from pathlib import Path
import time

from . import report
from .editor import Editor, EditorError
from .link import LinkError
from .scenario import BLOCKED, FAIL, PASS, Blocked, Runner, lint

KEEP_RUNS = 20


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def qa_dir(project):
    folder = os.path.join(project, "Tools/QA")
    if not os.path.isfile(os.path.join(folder, "project.json")):
        raise EditorError("%s 还没有接入：缺少 Tools/QA/project.json" % project)
    return folder


def get_scenario(project, name):
    path = os.path.join(qa_dir(project), "scenarios", name + ".json")
    if not os.path.isfile(path):
        raise EditorError("没有剧本 %s" % path)
    scenario = load(path)
    problems = lint(scenario)
    if problems:
        raise EditorError("剧本格式错误：" + "；".join(problems))
    return scenario


def findings(events, muted):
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
    end, started_on, last = time.time() + config["readyTimeout"], None, "没有进入 Play"
    while time.time() < end:
        if alive() is False:
            raise EditorError("编辑器退出了")
        try:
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


class Engine:
    """持有一个 Unity 编辑器，可连续执行来自多个客户端的剧本。"""

    def __init__(self):
        self.editor = None

    def close(self):
        if self.editor:
            self.editor.release()

    def prepare(self, project, config):
        self.editor = Editor(project)
        self.editor.start(config["scene"])
        self.link = self.editor.link
        wait_ready(self.link, config, self.editor.alive)

    def run(self, project, name, job, cold=False):
        folder = Path(qa_dir(project))
        config = load(folder / "project.json")
        if name is None:
            try:
                self.prepare(project, config)
                return {"unity": self.editor.process}
            finally:
                self.close()
        scenario = get_scenario(project, name)
        muted = load(folder / "muted.json") if (folder / "muted.json").exists() else {}
        revision = subprocess.run(["git", "-C", project, "rev-parse", "HEAD"],
                                  capture_output=True, text=True).stdout.strip()
        out = os.path.join(project, "Library/GameQA", time.strftime("%m%d-%H%M%S-") + job + "-" + name)
        os.makedirs(out)
        began, runner, found = time.time(), None, []
        verdict, reason = BLOCKED, None
        pid = None
        try:
            self.prepare(project, config)
            pid = self.editor.process
            runner = Runner(self.link, scenario, config, out)
            verdict, reason = runner.run()
            found = findings(self.link.events, muted)
            if verdict == PASS and scenario.get("failOnError") and found:
                verdict, reason = FAIL, "运行中有新报错"
        except (Blocked, LinkError, EditorError) as e:
            verdict, reason = BLOCKED, str(e)
        finally:
            self.close()
        report.write(out, {"project": config["name"], "scenario": name, "goal": scenario["goal"],
                           "job": job, "source": project, "revision": revision, "unityPid": pid,
                           "verdict": verdict, "reason": reason, "time": time.strftime("%Y-%m-%d %H:%M"),
                           "seconds": round(time.time() - began), "steps": runner.log if runner else [],
                           "marks": runner.marks if runner else {}, "motions": runner.motions if runner else [],
                           "findings": found, "ai": None})
        return {"verdict": verdict, "reason": reason, "report": os.path.join(out, "report.html")}
