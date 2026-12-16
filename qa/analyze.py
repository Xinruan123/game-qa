"""AI 看画面，分两步：先让不知道测试目标的一方描述画面，再让看不到画面的一方对照预期找可疑点。"""
import json
import os
import re
import shutil
import subprocess
import tempfile

MAX_FRAMES = 16
FRAME_WIDTH = 1280

DESCRIBE = """你在替看不到画面的人描述一款游戏的截图。没人告诉你测试目的，也不要猜。
当前目录下有图片：{files}。请逐张用 Read 打开看。{order}

依次回答：
{questions}
最后一条：有没有看起来不正常的地方，比如一个东西穿过另一个、缺面、拉伸、闪烁、身体姿势不可能、文字截断或重叠？有就写明在哪张图、什么位置；没有就说没有。

要求：只描述看到的，不评价对错，不说“正常”“符合预期”“是缺陷”。看不清就说看不清。引用文字要逐字照抄。用中文，400 字以内。"""

JUDGE = """你在帮测试人员从画面描述里找可疑点。你看不到画面，只有别人的描述，描述者不知道测试目标。

测试目标：{goal}
画面预期：{expect}
程序判定：{verdict}（功能对错以此为准，你不能推翻）

画面描述：
{descriptions}

找出与预期不符、或本身看着不正常的地方。描述里没提到不等于有问题；证据不足就不要列。
只输出 JSON 数组，没有就输出 []。每项：{{"画面": "画面名", "依据": "描述里的原话", "说明": "为什么可疑", "把握": "高|中|低"}}"""


def ask_claude(prompt, cwd, tools):
    command = ["claude", "-p", "--tools", tools, "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
               "--no-session-persistence", "--output-format", "json"]
    if tools:
        command += ["--allowedTools", tools]
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}   # 去掉嵌套标记，登录信息保留
    # 提示词走标准输入：--tools、--allowedTools 会把后面的位置参数一起吞掉
    r = subprocess.run(command, input=prompt, cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
    try:
        answer = json.loads(r.stdout)
    except ValueError:
        raise RuntimeError("claude 没有正常返回：%s" % (r.stderr or r.stdout)[-300:])
    if answer.get("is_error"):
        raise RuntimeError("claude 报错：%s" % answer.get("result"))
    return answer["result"]


def pick(files):
    if len(files) <= MAX_FRAMES:
        return files
    return [files[round(i * (len(files) - 1) / (MAX_FRAMES - 1))] for i in range(MAX_FRAMES)]


def describe(out, mark, questions):
    # 复制到临时目录并改成编号，画面名会泄露测试意图
    folder = tempfile.mkdtemp(prefix="gameqa-")
    try:
        names = []
        for i, file in enumerate(pick(mark["files"]), 1):
            names.append("%02d.jpg" % i)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", os.path.join(out, file), "-vf",
                            "scale='min(%d,iw)':-2" % FRAME_WIDTH, os.path.join(folder, names[-1])], check=True)
        order = "它们是同一段录像按时间顺序的画面。" if mark["kind"] == "clip" else ""
        numbered = "\n".join("%d. %s" % (i, q) for i, q in enumerate(questions, 1))
        return ask_claude(DESCRIBE.format(files="、".join(names), order=order, questions=numbered), folder, "Read")
    finally:
        shutil.rmtree(folder)


def analyze(out, scenario, marks, verdict):
    """返回 {"descriptions": {画面名: 描述}, "suspects": [...], "error": 原因或 None}。"""
    result = {"descriptions": {}, "suspects": [], "error": None}
    asks = {}
    for look in scenario.get("look", []):
        if look["at"] in marks:
            asks.setdefault(look["at"], []).append(look["ask"])
    if not asks:
        return result
    try:
        for name, questions in asks.items():
            result["descriptions"][name] = describe(out, marks[name], questions)
        text = "\n\n".join("【%s】\n%s" % item for item in result["descriptions"].items())
        answer = ask_claude(JUDGE.format(goal=scenario["goal"], expect=scenario.get("expect", "（未写）"), verdict=verdict,
                                         descriptions=text), tempfile.gettempdir(), "")
        result["suspects"] = json.loads(re.search(r"\[.*\]", answer, re.S).group(0))
    except Exception as e:
        result["error"] = str(e)
    return result
