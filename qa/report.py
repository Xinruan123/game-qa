"""一页静态报告。"""
import html
import json
import os

from .scenario import STEPS

CSS = """body{font:15px/1.6 -apple-system,"PingFang SC",sans-serif;max-width:980px;margin:32px auto;padding:0 20px;color:#1d1d1f}
h1{font-size:24px}h2{font-size:18px;margin-top:36px;border-bottom:1px solid #ddd;padding-bottom:6px}
.v{display:inline-block;padding:2px 12px;border-radius:4px;color:#fff;font-weight:600}.通过{background:#2e7d32}.失败{background:#c62828}.无法完成{background:#8a6d00}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #eee;padding:6px 8px;text-align:left;vertical-align:top;font-size:14px}
img,video{max-width:100%;border-radius:4px}.box{background:#f6f6f7;padding:10px 14px;border-radius:6px;white-space:pre-wrap;overflow-wrap:anywhere}code{font-size:13px}.bad{color:#c62828}
@media(prefers-color-scheme:dark){body{background:#1c1c1e;color:#eee}td,th,h2{border-color:#3a3a3c}.box{background:#2c2c2e}.bad{color:#ff8a80}}"""
E = html.escape


def write(out, r):
    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2)
    p = ["<!DOCTYPE html><html lang='zh'><meta charset='utf-8'><meta name='viewport' content='width=device-width'>",
         "<title>%s</title><style>%s</style>" % (E(r["scenario"]), CSS),
         "<h1>%s　<span class='v %s'>%s</span></h1>" % (E(r["scenario"]), r["verdict"], r["verdict"]),
         "<p>%s · %s · 用时 %d 秒</p><p>目标：%s</p>" % (E(r["project"]), E(r["time"]), r["seconds"], E(r["goal"]))]
    if r["reason"]:
        p.append("<h2>原因</h2><div class='box bad'>%s</div>" % E(r["reason"]))
    ai = r["ai"]
    p.append("<h2>AI 看到的可疑点</h2>")
    if ai is None:
        p.append("<p>这次没有做 AI 分析。</p>")
    elif ai["error"]:
        p.append("<p>AI 分析没有完成：%s</p>" % E(ai["error"]))
    elif not ai["suspects"]:
        p.append("<p>没有发现可疑点。</p>")
    else:
        p.append("<p>仅供参考，需要人确认，不影响上面的结论。</p><table><tr><th>画面<th>依据<th>说明<th>把握</tr>")
        for s in ai["suspects"]:
            p.append("<tr>%s</tr>" % "".join("<td>%s" % E(str(s.get(k, ""))) for k in ("画面", "依据", "说明", "把握")))
        p.append("</table>")
    if r["findings"]:
        p.append("<h2>附带发现</h2><table><tr><th>编号<th>内容<th>次数</tr>")
        for f in r["findings"]:
            p.append("<tr><td><code>%s</code><td>%s<td>%d</tr>" % (E(f["id"]), E(f["summary"]), f["count"]))
        p.append("</table>")
    if r.get("motions"):
        p.append("<h2>动画检查</h2><p>比较的是刃的指向（柄 → 刃尖）在角色眼睛坐标系里的变化：两段各自从开始动到停下按时间对齐，逐时刻求夹角。默认只按「手在画面里的比例」判定，其余数字供参考（指向差在两个视角间还不够准，见 motion.py）。</p>")
        keys = (("meanGap", "同一时刻刃指向平均差（°）"), ("maxGap", "最大差（°）"), ("duration", "动作时长（s）"),
                ("windupTime", "蓄力时长（s）"), ("windupAngle", "蓄力幅度（°）"), ("direction", "挥砍方向（°，0 = 向右，-90 = 向下）"),
                ("visible", "手在画面里的比例"))
        for m in r["motions"]:
            p.append("<h3>%s 对照 %s　%s</h3>" % (E(m["clip"]), E(m["reference"]), "✓ 一致" if not m["wrong"] else "<span class='bad'>✗ 不一致</span>"))
            p.append("<table><tr><th>项<th>%s<th>%s（参照）</tr>" % (E(m["clip"]), E(m["reference"])))
            for k, label in keys:
                p.append("<tr><td>%s<td>%s<td>%s</tr>" % (label, m["a"].get(k, "—"), m["b"].get(k, "—")))
            p.append("</table>")
            if m["wrong"]:
                p.append("<div class='box bad'>%s</div>" % E("\n".join(m["wrong"])))
            p.append(m["svg"])
    p.append("<h2>画面</h2>")
    for name, m in r["marks"].items():
        p.append("<h3>%s</h3>" % E(name))
        p.append("<video src='%s' controls></video>" % E(m["video"]) if m["kind"] == "clip" else "<img src='%s'>" % E(m["files"][0]))
        if ai and name in ai["descriptions"]:
            p.append("<details><summary>AI 描述（描述时不知道测试目标）</summary><div class='box'>%s</div></details>" % E(ai["descriptions"][name]))
    p.append("<h2>步骤</h2><table><tr><th>阶段<th>步骤<th>结果<th>秒</tr>")
    for s in r["steps"]:
        name = next(k for k in s["step"] if k in STEPS)
        shown = {k: v for k, v in s["step"].items() if k != "during"}
        p.append("<tr><td>%s<td><code>%s</code><td class='%s'>%s%s<td>%s</tr>" % (
            s["phase"], E(json.dumps(shown, ensure_ascii=False)), "" if s.get("ok") else "bad",
            "✓ " if s.get("ok") else "✗ ", E(str(s.get("note") or "")), s.get("seconds", "")))
    p.append("</table>")
    with open(os.path.join(out, "report.html"), "w", encoding="utf-8") as f:
        f.write("\n".join(p))
