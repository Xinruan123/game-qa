"""和 Autopilot 的 Unity 插件通信。插件协议没有公开文档，所有协议细节只放在这个文件里。"""
import base64
import json
import threading
import time
import uuid

from websockets.sync.server import serve


class LinkError(Exception):
    """连接断开、超时，或插件拒绝了请求。"""


class Link:
    def __init__(self):
        self.ws = None
        self.hello = None
        self.events = []          # 插件主动报的：日志、检查器发现、场景切换
        self.on_frame = None      # 录像帧回调 (jpeg 字节, 帧信息)
        self._waiting = {}
        self._next = 1
        self.last_time = None     # 最近一次回应里的游戏时间
        self._lock = threading.Lock()
        self._server = serve(self._handle, "127.0.0.1", 0, max_size=64 * 1024 * 1024)
        self.url = "ws://127.0.0.1:%d/v1/bridge" % self._server.socket.getsockname()[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self):
        self._server.shutdown()

    def _handle(self, ws):
        hello = json.loads(ws.recv(timeout=10))
        if hello.get("type") != "hello" or hello.get("protocol") != 1:
            return
        session = hello.get("resume") or "qa-" + uuid.uuid4().hex[:8]
        # role=cli 让插件认为有一轮测试在进行，编辑器在后台也全速跑
        ws.send(json.dumps({"type": "welcome", "role": "cli", "session": session, "features": []}))
        self.hello, self.ws = hello, ws
        try:
            for raw in ws:
                self._receive(json.loads(raw))
        except Exception:
            pass  # 进出 Play 时插件会断开再连回来
        finally:
            if self.ws is ws:
                self.ws = None
            for slot in list(self._waiting.values()):
                slot[0].set()

    def _receive(self, m):
        kind = m.get("type")
        if kind == "response":
            slot = self._waiting.pop(m["id"], None)
            if slot:
                slot[1] = m
                slot[0].set()
        elif kind == "events":
            for e in m.get("events", []):
                if e.get("kind") != "heartbeat":
                    self.events.append(dict(e, wall=time.time()))
        elif kind == "frame" and self.on_frame:
            self.on_frame(base64.b64decode(m["jpeg"]), {k: m[k] for k in ("n", "t", "wall", "width", "height")})

    def wait_connected(self, timeout, alive=lambda: True):
        end = time.time() + timeout
        while time.time() < end:
            if self.ws is not None:
                return
            if not alive():
                raise LinkError("编辑器退出了")
            time.sleep(0.2)
        raise LinkError("插件 %d 秒内没有连上" % timeout)

    def ask(self, op, timeout=30, **args):
        ws = self.ws
        if ws is None:
            raise LinkError("插件未连接")
        with self._lock:
            rid, self._next = self._next, self._next + 1
        slot = self._waiting[rid] = [threading.Event(), None]
        try:
            ws.send(json.dumps({"type": "request", "id": rid, "op": op, "args": args}))
        except Exception as e:
            self._waiting.pop(rid, None)
            raise LinkError("发送失败：%s" % e)
        slot[0].wait(timeout)
        self._waiting.pop(rid, None)
        if slot[1] is None:
            raise LinkError("%s 没有回应（超时或连接断开）" % op)
        self.last_time = slot[1].get("t")
        if not slot[1].get("ok"):
            raise LinkError("%s 失败：%s" % (op, slot[1].get("error")))
        return slot[1].get("result") or {}

    # —— 工具用到的操作 ——

    def call(self, target, function, **parameters):
        body = {"objectPath": target, "functionName": function, "parameters": parameters}
        return self.ask("rc", verb="call", body=body).get("ReturnValue")

    def time_scale(self, value):
        self.ask("rc", verb="property", body={"objectPath": "type:UnityEngine.Time", "propertyName": "timeScale",
                                              "propertyValue": {"timeScale": value}, "access": "WRITE_ACCESS"})

    def press(self, key):
        self.ask("input" if "/" in key else "key", **{"action" if "/" in key else "key": key, "mode": "press"})

    def hold(self, key, seconds):
        self.ask("input" if "/" in key else "key",
                 **{"action" if "/" in key else "key": key, "mode": "hold", "seconds": seconds})

    def mouse_move(self, dx, dy):
        if dx:
            self.ask("key", key="MouseX", mode="press", value=dx)
        if dy:
            self.ask("key", key="MouseY", mode="press", value=dy)

    def point(self, name):
        """鼠标移到名为 name 的控件上，不按键（看悬停效果）。"""
        exact = [p for p in self.ask("find", name=name).get("objects") or [] if p.rsplit("/", 1)[-1] == name]
        if len(exact) != 1:
            raise LinkError("名为 %s 的控件有 %d 个，需要正好 1 个" % (name, len(exact)))
        at = self.ask("pointer", object=exact[0])
        if not at.get("on_screen", True):
            raise LinkError("控件 %s 不在画面里" % name)

    def click(self, name, button="left"):
        if button not in ("left", "right"):
            raise LinkError("click 的 button 只能是 left 或 right")
        self.point(name)
        time.sleep(0.1)
        self.press("RightMouseButton" if button == "right" else "LeftMouseButton")

    def shot(self, path, max_dim=1600):
        r = self.ask("capture", max_dim=max_dim, quality=90)
        with open(path, "wb") as f:
            f.write(base64.b64decode(r["jpeg"]))

    def record(self, on_frame):
        self.on_frame = on_frame
        # 不缩小：插件缩放是逐像素的，反而更慢；要更多帧靠慢放
        self.ask("record", action="start", fps=60, max_dim=8192, quality=80)

    def stop_record(self):
        try:
            self.ask("record", action="stop")
            time.sleep(0.3)
        finally:
            self.on_frame = None

    def playing(self):
        return bool(self.ask("session", action="status").get("running"))

    def stop_play(self):
        self.ask("session", action="stop")
