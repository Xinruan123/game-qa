"""工程副本：克隆、同步、隔离，以及启动和关闭副本的编辑器。原工程只读。"""
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import time

ROOT = os.path.expanduser("~/Library/Caches/game-qa")
UNITY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "unity")
SYNCED = ("Assets", "Packages", "ProjectSettings", "UserSettings")
INJECTED = "Assets/QaInjected"
# 首次克隆时不带的 Library 内容：附加实例、锁文件、各种临时产物。
# 编译缓存也不带：里面记着原工程的绝对路径，沿用会让包里的脚本和资源对不上（全部变成 missing script）
SKIP_LIBRARY = re.compile(r"^(Bee|ScriptAssemblies|VP|GameQA|Claude.*|claude.*|Codex.*|codex.*|EditorInstance\.json|ilpp\.pid|MCPForUnity.*|.*\.txt)$")


class CloneError(Exception):
    pass


class Clone:
    def __init__(self, project, config):
        self.project = project
        self.config = config
        # 目录名带 _QA：MCP 等工具按目录名显示编辑器，不能和正在用的工程重名
        self.path = os.path.join(ROOT, config["name"] + "_QA")
        self.log = os.path.join(ROOT, config["name"] + "_QA.log")
        self.process = None
        os.makedirs(ROOT, exist_ok=True)
        self._lock = open(self.path + ".lock", "w")
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise CloneError("%s 已经有一轮测试在跑" % config["name"])

    def sync(self):
        self._stop_leftover()
        library = os.path.join(self.path, "Library")
        if not os.path.isdir(library):
            os.makedirs(library)
            source = os.path.join(self.project, "Library")
            for name in os.listdir(source) if os.path.isdir(source) else []:
                if not SKIP_LIBRARY.match(name):
                    subprocess.run(["cp", "-cRp", os.path.join(source, name), library + "/"], stderr=subprocess.DEVNULL)
            for name in SYNCED:
                if os.path.isdir(os.path.join(self.project, name)):
                    subprocess.run(["cp", "-cRp", os.path.join(self.project, name), self.path + "/"], check=True)
        for name in SYNCED:
            if os.path.isdir(os.path.join(self.project, name)):
                # 别的会话可能正在改文件，24 = 同步途中有文件消失，不算错
                r = subprocess.run(["rsync", "-a", "--delete", "--exclude=/QaInjected", "--exclude=/QaInjected.meta",
                                    "--exclude=/manifest.json", "--exclude=/packages-lock.json",
                                    os.path.join(self.project, name) + "/", os.path.join(self.path, name) + "/"],
                                   stderr=subprocess.PIPE, text=True)
                if r.returncode not in (0, 24):
                    raise CloneError("同步 %s 失败：%s" % (name, r.stderr[-400:]))
        self._sync_packages()
        self._isolate()

    def _stop_leftover(self):
        """拿到锁之后，还开着这个副本的编辑器只可能是上次留下的。"""
        self.process = self._find()
        self.stop()

    def _find(self):
        out = subprocess.run(["pgrep", "-f", "MacOS/Unity -projectPath " + re.escape(self.path) + " "],
                             capture_output=True, text=True).stdout.split()
        return int(out[0]) if out else None

    def _sync_packages(self):
        """包清单没变就保留副本自己的 lock，否则 Unity 每次都要联网重新解析 git 包（实测 4 分钟）。"""
        files = ["Packages/manifest.json", "Packages/packages-lock.json"]
        content = [open(os.path.join(self.project, f), encoding="utf-8").read() for f in files]
        stamp = os.path.join(self.path, "Library/GameQaPackages.json")
        if os.path.exists(stamp):
            with open(stamp, encoding="utf-8") as f:
                if json.load(f) == content:
                    return
        for f in files:
            shutil.copy2(os.path.join(self.project, f), os.path.join(self.path, f))
        with open(stamp, "w", encoding="utf-8") as f:
            json.dump(content, f)

    def _isolate(self):
        self._replace("ProjectSettings/ProjectSettings.asset", r"(?m)^(  productName: )(.*)$",
                      lambda m: m.group(1) + m.group(2).rstrip() + "_QA")
        port = free_udp_port()
        for rule in self.config.get("isolate", []):
            self._replace(rule["file"], re.escape(rule["find"]), lambda m: rule["replace"].replace("{port}", str(port)))
        manifest = os.path.join(self.path, "Packages/manifest.json")
        with open(manifest, encoding="utf-8") as f:
            before = f.read()
        data = json.loads(before)
        # 插件用工具自带的那份：版本固定，也不受 GitHub 网络影响
        for package in ("com.ramenvr.autopilot", "com.gameqa.boot"):
            data["dependencies"][package] = "file:" + os.path.join(UNITY, package)
        after = json.dumps(data, indent=2, ensure_ascii=False)
        if after != before:   # 修改时间一变，Unity 就会联网重新解析全部包
            with open(manifest, "w", encoding="utf-8") as f:
                f.write(after)
        os.makedirs(os.path.join(self.path, INJECTED), exist_ok=True)
        shutil.copy2(os.path.join(self.project, "Tools/QA/QaAdapter.cs"), os.path.join(self.path, INJECTED))

    def _replace(self, file, pattern, replacement):
        path = os.path.join(self.path, file)
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
        text, count = re.subn(pattern, replacement, text)
        if count == 0:
            raise CloneError("隔离失败：%s 里找不到 %s" % (file, pattern))
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def start(self, url):
        with open(os.path.join(self.path, "ProjectSettings/ProjectVersion.txt")) as f:
            version = re.search(r"m_EditorVersion: (\S+)", f.read()).group(1)
        app = "/Applications/Unity/Hub/Editor/%s/Unity.app" % version
        if not os.path.isdir(app):
            # 队友把工程存成了本机没装的补丁版本（如 6000.3.23f1）时，用同一小版本里装了的最新补丁
            line = ".".join(version.split(".")[:2]) + "."
            hub = "/Applications/Unity/Hub/Editor"
            same = sorted(v for v in os.listdir(hub) if v.startswith(line) and os.path.isdir(os.path.join(hub, v, "Unity.app")))
            if not same:
                raise CloneError("没装 Unity %s" % version)
            app = os.path.join(hub, same[-1], "Unity.app")
            # 副本的 ProjectVersion 还写着旧补丁号，Unity 每次都会弹「Project Upgrade Required」把测试卡住；
            # 同小版本补丁间可直接打开，改成实际用的版本即可
            path = os.path.join(self.path, "ProjectSettings/ProjectVersion.txt")
            with open(path, "w") as f:
                f.write("m_EditorVersion: %s\n" % same[-1])
        # 上次测完是直接结束编辑器进程的，Unity 会留下锁文件和场景备份；
        # 不删备份的话下次启动会弹「Recovering Scene Backups」对话框，把整轮测试卡住
        for leftover in ("Temp/UnityLockfile", "Temp/__Backupscenes"):
            target = os.path.join(self.path, leftover)
            if os.path.isdir(target):
                shutil.rmtree(target)
            elif os.path.exists(target):
                os.remove(target)
        if os.path.exists(self.log):
            os.remove(self.log)
        # open -g：在后台启动，不抢当前窗口
        subprocess.run(["open", "-gna", app, "--args", "-projectPath", self.path, "-logFile", self.log, "-qaUrl", url,
                        "-qaScene", self.config["scene"], "-PlaytestShare=0"], check=True)
        end = time.time() + 60
        while self.process is None and time.time() < end:
            self.process = self._find()
            time.sleep(0.5)
        if self.process is None:
            raise CloneError("编辑器没有启动")

    def alive(self):
        try:
            os.kill(self.process, 0)
        except (OSError, TypeError):
            return False
        if os.path.exists(self.log):
            with open(self.log, encoding="utf-8", errors="replace") as f:
                text = f.read()
            errors = sorted({line.strip() for line in text.splitlines() if re.search(r"\berror CS\d+", line)})
            if errors:
                raise CompileError("编译失败：\n" + "\n".join(errors[:10]))
            at = text.find("An error occurred while resolving packages")
            if at >= 0:
                raise CloneError("包解析失败：\n" + text[at:at + 400])
        return True

    def stop(self):
        if self.process is None:
            return
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.kill(self.process, sig)
                for _ in range(20):
                    time.sleep(0.5)
                    os.kill(self.process, 0)
            except OSError:
                break
        self.process = None


class CompileError(CloneError):
    pass


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
