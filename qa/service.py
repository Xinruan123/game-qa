"""每个项目名一个本机服务。连接是任务的租约，控制请求不经过测试队列。"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import queue
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid

ROOT = os.path.expanduser("~/Library/Caches/game-qa")
from .engine import Engine, load, qa_dir

IDLE = 1800
TIMEOUT = 1800


def socket_path(project):
    name = load(Path(qa_dir(project)) / "project.json")["name"]
    key = hashlib.sha256(("original:"+name).encode()).hexdigest()[:16]
    return Path(ROOT) / ("qa-" + key + ".sock")


def request(path, body):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(str(path))
        sock.sendall(json.dumps(body).encode() + b"\n")
        if body["op"] in ("run", "stop"):
            sock.settimeout(None)
        with sock.makefile("rb") as stream:
            line = stream.readline()
            if not line:
                raise RuntimeError("服务已断开，请检查 " + str(path.with_suffix(".log")))
            reply = json.loads(line)
            if "error" in reply:
                raise RuntimeError(reply["error"])
            return reply


def ensure_worker(project):
    path = socket_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".start").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            request(path, {"op": "status"})
            return path
        except (FileNotFoundError, ConnectionRefusedError):
            pass
        with path.with_suffix(".log").open("a") as log:
            child = subprocess.Popen([sys.executable, "-m", "qa", "worker", project],
                                     cwd=Path(__file__).resolve().parent.parent, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        for _ in range(150):
            if child.poll() is not None:
                break
            try:
                request(path, {"op": "status"})
                return path
            except (FileNotFoundError, ConnectionRefusedError):
                time.sleep(0.1)
    raise RuntimeError("启动失败，请检查 " + str(path.with_suffix(".log")))


def submit(project, scenario, cold=False):
    path = ensure_worker(project)
    job = uuid.uuid4().hex[:12]
    print("▶ %s 排队中，任务 %s" % (scenario or "重新连接", job), flush=True)
    return request(path, dict(op="run", project=project, name=scenario, job=job, cold=cold))


def reply(conn, **data):
    with conn:
        try:
            conn.sendall(json.dumps(data).encode() + b"\n")
        except OSError:
            pass


class Cancelled(BaseException):
    pass


def interrupt(*_):
    raise Cancelled()


class Worker:
    def __init__(self, path):
        self.path = path
        self.pending = queue.Queue()
        self.jobs = {}
        self.clients = {}
        self.active = None
        self.guard = threading.Lock()
        self.engine = Engine()
        self.stopping = False
        self.last = time.monotonic()

    def handle(self, conn, body):
        op = body["op"]
        with self.guard:
            if op == "status":
                editor = self.engine.editor
                reply(conn, worker=os.getpid(), unity=editor.process if editor else None,
                      active=self.active, queue=list(self.jobs.values()))
            elif op == "cancel":
                job = body["job"]
                if job == self.active:
                    os.kill(os.getpid(), signal.SIGUSR1)
                elif job in self.jobs:
                    self.jobs.pop(job)
                    reply(self.clients.pop(job), error="任务已取消")
                else:
                    return reply(conn, error="找不到任务")
                reply(conn, cancelled=job)
            elif op == "stop":
                if self.jobs:
                    return reply(conn, error="尚有测试任务，请先等待或取消")
                self.stopping = True
                self.pending.put((conn, body))
            elif op == "run" and socket_path(body["project"]) == self.path:
                self.clients[body["job"]] = conn
                self.jobs[body["job"]] = body
                self.pending.put((conn, body))
            else:
                reply(conn, error="请求与项目队列不匹配")

    def listen(self, server):
        while not self.stopping:
            try:
                conn, _ = server.accept()
            except socket.timeout:
                with self.guard:
                    for job, client in list(self.clients.items()):
                        if select.select([client], [], [], 0)[0]:
                            if self.active == job:
                                os.kill(os.getpid(), signal.SIGUSR1)
                            else:
                                self.jobs.pop(job)
                                self.clients.pop(job).close()
                    if not self.jobs and time.monotonic() - self.last > IDLE:
                        self.stopping = True
                        self.pending.put((None, {}))
                continue
            try:
                conn.settimeout(2)
                with conn.makefile("rb") as stream:
                    data = stream.readline(65536)
                self.handle(conn, json.loads(data))
            except Exception as e:
                reply(conn, error=str(e))

    def execute(self):
        while True:
            conn, body = self.pending.get()
            if body.get("op") != "run":
                return conn
            job = body["job"]
            try:
                with self.guard:
                    if job not in self.jobs:
                        continue
                    if select.select([conn], [], [], 0)[0]:
                        reply(conn, error="任务已取消")
                        continue
                    self.active = job
                signal.alarm(TIMEOUT)
                result = self.engine.run(body["project"], body["name"], job, body["cold"])
                with self.guard:
                    self.active = None
            except (Cancelled, Exception) as e:
                signal.alarm(0)
                with self.guard:
                    self.active = None
                    self.clients.pop(job, None)
                if self.engine.editor:
                    self.engine.editor.release()
                result = {"error": str(e) or "任务取消或超时"}
            finally:
                signal.alarm(0)
                with self.guard:
                    self.clients.pop(job, None)
                    self.jobs.pop(job, None)
                    self.last = time.monotonic()
            reply(conn, **result)


def worker(project):
    path = socket_path(project)
    signal.signal(signal.SIGUSR1, interrupt)
    signal.signal(signal.SIGALRM, interrupt)
    with path.with_suffix(".lock").open("w") as lock, socket.socket(socket.AF_UNIX) as server:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path.unlink(missing_ok=True)
        server.bind(str(path))
        path.chmod(0o600)
        server.listen(64)
        server.settimeout(1)
        service = Worker(path)
        threading.Thread(target=service.listen, args=(server,), daemon=True).start()
        try:
            stop_conn = service.execute()
        finally:
            service.engine.close()
            path.unlink(missing_ok=True)
    if stop_conn:
        reply(stop_conn, stopped=True)
