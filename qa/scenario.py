"""剧本：检查格式、执行步骤、给出结论。功能对错只在这里判定。"""
import json
import math
import os

from . import motion
import re
import subprocess
import threading
import time

from .link import LinkError

# 步骤名 -> 除步骤名外允许的字段
STEPS = {
    "gm": set(), "press": set(), "hold": {"seconds"}, "click": {"button"}, "point": set(), "goTo": {"within", "timeout"}, "lookAt": set(),
    "wait": set(), "waitUntil": {"timeout"}, "shot": set(), "clip": {"slow", "seconds", "during"},
    "remember": {"as"}, "check": set(),
    # 动画检查：比较两段录像里武器的运动，见 motion.py
    "compare": set(),
}
COMPARE = {"not", "moreThan", "lessThan", "contains"}
PASS, FAIL, BLOCKED = "通过", "失败", "无法完成"


class Failed(Exception):
    """被测功能不符合要求。"""


class Blocked(Exception):
    """环境或准备没到位，没法测。"""


def lint(s):
    """返回问题列表，空列表表示格式正确。"""
    problems = []
    for key in ("name", "goal", "steps"):
        if not s.get(key):
            problems.append("缺少 %s" % key)
    marks = set()

    def walk(steps, where, nested=False):
        for i, step in enumerate(steps, 1):
            at = "%s 第 %d 步" % (where, i)
            names = [k for k in step if k in STEPS]
            if len(names) != 1:
                problems.append("%s：要正好有一个步骤名，实际是 %s" % (at, list(step)))
                continue
            name = names[0]
            for extra in set(step) - STEPS[name] - {name}:
                problems.append("%s：%s 不认识字段 %s" % (at, name, extra))
            if name == "gm" and where != "setup":
                problems.append("%s：gm 只能用在 setup，被测操作必须走真实输入" % at)
            if name in ("waitUntil", "goTo") and "timeout" not in step:
                problems.append("%s：%s 必须写 timeout" % (at, name))
            if name == "hold" and "seconds" not in step:
                problems.append("%s：hold 必须写 seconds" % at)
            if name == "compare":
                spec = step[name]
                for key in ("clip", "reference", "pose"):
                    if not spec.get(key):
                        problems.append("%s：compare 要写 %s" % (at, key))
                for key in ("clip", "reference"):
                    if spec.get(key) and spec[key] not in marks:
                        problems.append("%s：compare 引用了还没录的 %s" % (at, spec[key]))
            if name == "remember" and "as" not in step:
                problems.append("%s：remember 必须写 as" % at)
            if name in ("waitUntil", "check"):
                for want in step[name].values():
                    if isinstance(want, dict) and not (want and set(want) <= COMPARE):
                        problems.append("%s：只支持 %s" % (at, "、".join(sorted(COMPARE))))
            if name in ("shot", "clip"):
                if step[name] in marks:
                    problems.append("%s：画面名 %s 重复" % (at, step[name]))
                marks.add(step[name])
            if name == "clip":
                if nested:
                    problems.append("%s：clip 里不能再套 clip" % at)
                if "seconds" not in step:
                    problems.append("%s：clip 必须写 seconds" % at)
                walk(step.get("during", []), at + " during", True)

    walk(s.get("setup", []), "setup")
    walk(s.get("steps", []), "steps")
    for look in s.get("look", []):
        if look.get("at") not in marks:
            problems.append("look 引用了不存在的画面 %s" % look.get("at"))
        if not look.get("ask"):
            problems.append("look %s 缺少 ask" % look.get("at"))
    return problems


def lookup(state, path):
    node = state
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(path)
        node = node[part]
    return node


def matches(actual, want):
    if not isinstance(want, dict):
        if isinstance(actual, (int, float)) and isinstance(want, (int, float)) \
                and not isinstance(actual, bool) and not isinstance(want, bool):
            return abs(actual - want) < 1e-3
        return actual == want
    rules = {"not": lambda v: not matches(actual, v), "moreThan": lambda v: actual > v,
             "lessThan": lambda v: actual < v, "contains": lambda v: v in actual}
    return all(rules[k](v) for k, v in want.items())


class Runner:
    def __init__(self, link, scenario, config, out):
        self.link, self.s, self.config, self.out = link, scenario, config, out
        self.saved = {}
        self.log = []
        self.marks = {}           # 画面名 -> {"kind", "files", "video", "trace"}
        self.motions = []         # 动画检查结果
        os.makedirs(os.path.join(out, "shots"), exist_ok=True)

    # —— 对外 ——

    def run(self):
        """返回 (结论, 原因)。"""
        stop = threading.Event()
        sampler = threading.Thread(target=self._sample, args=(stop,), daemon=True)
        sampler.start()
        try:
            try:
                self._steps(self.s.get("setup", []), "准备")
            except Failed as e:
                raise Blocked("准备没达成：%s" % e)
            self._steps(self.s["steps"], "测试")
            off = ["%s 对 %s：%s" % (m["clip"], m["reference"], "；".join(m["wrong"])) for m in self.motions if m["wrong"]]
            return (FAIL, "动画不一致。" + " | ".join(off)) if off else (PASS, "")
        except Failed as e:
            return FAIL, str(e)
        except (Blocked, LinkError) as e:
            return BLOCKED, str(e)
        finally:
            stop.set()
            sampler.join(3)

    def state(self):
        return json.loads(self.link.call("type:QaAdapter", "State"))

    # —— 步骤 ——

    def _steps(self, steps, phase):
        for step in steps:
            name = next(k for k in step if k in STEPS)
            began = time.time()
            entry = {"phase": phase, "step": step, "wall": began}
            self.log.append(entry)
            try:
                entry["note"] = getattr(self, "_" + name)(step)
                entry["ok"] = True
            except Exception as e:
                entry["ok"], entry["note"] = False, str(e)
                raise
            finally:
                entry["seconds"] = round(time.time() - began, 2)

    def _fill(self, value):
        """{x} 换成 remember 记下的值或当前状态；整串就是一个引用时保留原类型。"""
        if isinstance(value, dict):
            return {k: self._fill(v) for k, v in value.items()}
        if not isinstance(value, str) or "{" not in value:
            return value
        state = self.state()

        def get(key):
            if key in self.saved:
                return self.saved[key]
            try:
                return lookup(state, key)
            except KeyError:
                raise Blocked("状态里没有 %s" % key)
        whole = re.fullmatch(r"\{([^{}]+)\}", value)
        return get(whole.group(1)) if whole else re.sub(r"\{([^{}]+)\}", lambda m: str(get(m.group(1))), value)

    def _gm(self, step):
        line = self._fill(step["gm"])
        return "%s → %s" % (line, self.link.call("type:QaAdapter", "Run", line=line))

    def _press(self, step):
        self.link.press(step["press"])

    def _hold(self, step):
        self.link.hold(step["hold"], step["seconds"])
        time.sleep(step["seconds"] + 0.1)

    def _click(self, step):
        self.link.click(step["click"], step.get("button", "left"))

    def _point(self, step):
        self.link.point(step["point"])

    def _wait(self, step):
        time.sleep(step["wait"])

    def _waitUntil(self, step):
        want = self._fill(step["waitUntil"])
        end = time.time() + step["timeout"]
        while True:
            wrong = self._mismatches(want)
            if not wrong:
                return None
            if time.time() > end:
                raise Failed("等了 %s 秒仍不满足：%s" % (step["timeout"], "；".join(wrong)))
            time.sleep(0.15)

    def _check(self, step):
        wrong = self._mismatches(self._fill(step["check"]))
        if wrong:
            raise Failed("；".join(wrong))

    def _mismatches(self, want):
        state, wrong = self.state(), []
        for path, expected in want.items():
            try:
                actual = lookup(state, path)
            except KeyError:
                wrong.append("状态里没有 %s" % path)
                continue
            try:
                good = matches(actual, expected)
            except TypeError:
                good = False
            if not good:
                wrong.append("%s 预期 %s，实际 %s" % (path, json.dumps(expected, ensure_ascii=False), json.dumps(actual, ensure_ascii=False)))
        return wrong

    def _remember(self, step):
        try:
            self.saved[step["as"]] = lookup(self.state(), step["remember"])
        except KeyError:
            raise Blocked("状态里没有 %s" % step["remember"])
        return "%s = %s" % (step["as"], self.saved[step["as"]])

    def _target(self, path):
        state = self.state()
        try:
            return state, lookup(state, path)
        except KeyError:
            raise Blocked("状态里没有坐标 %s" % path)

    def _lookAt(self, step):
        """用真实鼠标位移转视角：先试着动一点量出灵敏度，再逐步逼近。"""
        gain = {"yaw": 0.1, "pitch": -0.1}   # 每像素转多少度，跑起来再修正
        for _ in range(25):
            state, to = self._target(step["lookAt"])
            cam = state["camera"]
            yaw, pitch = aim(cam["pos"], to)
            off = {"yaw": wrap(yaw - cam["yaw"]), "pitch": wrap(pitch - cam["pitch"])}
            if abs(off["yaw"]) < 1.5 and abs(off["pitch"]) < 1.5:
                return "偏差 %.1f°/%.1f°" % (off["yaw"], off["pitch"])
            # 一次最多转约 40°，免得灵敏度估错时甩过头
            move = {k: max(-400, min(400, max(-40, min(40, off[k])) / gain[k])) if abs(off[k]) > 0.5 else 0 for k in off}
            self.link.mouse_move(round(move["yaw"]), round(move["pitch"]))
            time.sleep(0.15)
            after = self.state()["camera"]
            for k in off:
                turned = wrap(after[k] - cam[k])
                if abs(move[k]) >= 5 and abs(turned) > 0.3:
                    gain[k] = turned / round(move[k])
        raise Blocked("视角转不到 %s，还差 %.0f°/%.0f°" % (step["lookAt"], off["yaw"], off["pitch"]))

    def _goTo(self, step):
        """只走直线。走不到说明场地不合适，不算功能失败。"""
        within, end = step.get("within", 2), time.time() + step["timeout"]
        while True:
            state, to = self._target(step["goTo"])
            here = state["player"]["pos"]
            distance = math.hypot(to["x"] - here["x"], to["z"] - here["z"])
            if distance <= within:
                return "距离 %.1f 米" % distance
            if time.time() > end:
                raise Blocked("走不到 %s，还差 %.1f 米" % (step["goTo"], distance))
            self._lookAt({"lookAt": step["goTo"]})
            self.link.hold(self.config.get("forward", "W"), min(1.0, max(0.15, (distance - within) / 6)))
            time.sleep(min(1.0, max(0.15, (distance - within) / 6)) + 0.1)

    def _shot(self, step):
        file = "shots/%s.jpg" % step["shot"]
        self.link.shot(os.path.join(self.out, file))
        self.marks[step["shot"]] = {"kind": "shot", "files": [file]}

    def _clip(self, step):
        name, slow = step["clip"], step.get("slow", 1)
        folder = "clips/%s" % name
        os.makedirs(os.path.join(self.out, folder), exist_ok=True)
        frames, trace, done = [], [], threading.Event()

        def follow():
            # 录像期间尽快地连续取状态，给动画检查用（慢放 0.1 倍时每秒能有上百帧游戏时间）
            while not done.is_set():
                try:
                    state = self.state()
                    trace.append({"t": self.link.last_time, "state": state})
                except Exception:
                    time.sleep(0.05)

        def save(jpeg, info):
            info["file"] = "%s/%05d.jpg" % (folder, info["n"])
            with open(os.path.join(self.out, info["file"]), "wb") as f:
                f.write(jpeg)
            frames.append(info)
        try:
            if slow != 1:
                self.link.time_scale(slow)
            self.link.record(save)
            time.sleep(0.3)
            follower = threading.Thread(target=follow, daemon=True)
            follower.start()
            began = time.time()
            self._steps(step.get("during", []), "录像中")
            time.sleep(max(0, step["seconds"] / slow - (time.time() - began)))
        finally:
            done.set()
            try:
                self.link.stop_record()
            finally:
                if slow != 1:
                    self.link.time_scale(1)
        if len(frames) < 2:
            raise Blocked("录像 %s 没有画面" % name)
        real = frames[-1]["wall"] - frames[0]["wall"]
        game = frames[-1]["t"] - frames[0]["t"]
        listing = os.path.join(self.out, folder, "list.txt")
        with open(listing, "w") as f:
            for a, b in zip(frames, frames[1:] + [frames[-1]]):
                f.write("file '%s'\nduration %.4f\n" % (os.path.basename(a["file"]), max(0.01, b["wall"] - a["wall"])))
        video = "clips/%s.mp4" % name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing, "-vf", "scale=1280:-2",
                        "-r", "30", "-c:v", "libx264", "-pix_fmt", "yuv420p", os.path.join(self.out, video)], check=True)
        trace = [s for s in trace if s["t"] is not None]
        with open(os.path.join(self.out, "clips/%s.trace.json" % name), "w", encoding="utf-8") as f:
            json.dump(trace, f, ensure_ascii=False)
        self.marks[name] = {"kind": "clip", "files": [f["file"] for f in frames], "video": video,
                            "trace": "clips/%s.trace.json" % name}
        self.traces = getattr(self, "traces", {})
        self.traces[name] = trace
        return "%d 帧，按游戏时间 %.0f 帧/秒" % (len(frames), (len(frames) - 1) / max(game, 0.001)) + ("" if slow == 1 else "，录了 %.0f 秒" % real)

    def _compare(self, step):
        spec = step["compare"]
        traces = getattr(self, "traces", {})
        found = {}
        for key in ("clip", "reference"):
            m = motion.measure(traces.get(spec[key], []), spec["pose"])
            if m is None:
                raise Blocked("录像 %s 里没量到武器的运动（状态里没有 %s 或武器没动）" % (spec[key], spec["pose"]))
            found[key] = m
        if spec.get("screen"):
            found["clip"]["visible"] = motion.visible(traces[spec["clip"]], spec["screen"])
        wrong = motion.compare(found["clip"], found["reference"], spec.get("limits"))
        self.motions.append({"clip": spec["clip"], "reference": spec["reference"], "a": found["clip"], "b": found["reference"],
                             "wrong": wrong, "svg": motion.svg(found["clip"], found["reference"], (spec["clip"], spec["reference"]))})
        # 不当场中断：几组对比都做完、都写进报告，最后再判失败
        return "不一致：" + "；".join(wrong) if wrong else "一致"

    def _sample(self, stop):
        with open(os.path.join(self.out, "state.jsonl"), "w", encoding="utf-8") as f:
            while not stop.wait(0.2):
                try:
                    f.write(json.dumps({"wall": round(time.time(), 2), "state": self.state()}, ensure_ascii=False) + "\n")
                except Exception:
                    pass   # 断线由正在执行的步骤去报


def wrap(angle):
    return (angle + 180) % 360 - 180


def aim(origin, to):
    """Unity 里看向目标的偏航和俯仰（俯仰向下为正）。"""
    dx, dy, dz = (to[k] - origin[k] for k in "xyz")
    return math.degrees(math.atan2(dx, dz)), -math.degrees(math.atan2(dy, math.hypot(dx, dz)))
