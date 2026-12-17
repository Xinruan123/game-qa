"""动画检查：比较同一招在两段录像里武器的运动（录像期间逐帧记下的状态），给出数字和结论。

只看刃的指向（柄 → 刃尖，在角色眼睛坐标系里），不看手的位置：第一人称的手离镜头近、幅度天然小，
指向却应当一致。指向用水平角 az（右为正）和俯仰角 el（上为正）表示，单位度。
"""
import math

# 默认门槛。只有「手在画面里的比例」默认参与判定：2026-12-16 在仙墟铁剑上实测，
# 刃指向平均差和时长在改好前后分不开（轻击二 41° → 39°、重击 16° → 31°，而录像明显改好了），
# 两个视角的待机、过渡、取武器两端的方式都不同，这两项先只写进报告供参考。剧本里写 limits 可以打开。
# trim：比较时两头各去掉的比例，起手和收招是从各自的待机姿势过渡进出的。
DEFAULTS = {"meanGap": None, "duration": None, "visible": 0.85, "trim": 0.15}


def _get(state, path):
    for part in path.split("."):
        if not isinstance(state, dict) or state.get(part) is None:
            return None
        state = state[part]
    return state


def direction(sample, base):
    """刃的单位指向（柄 → 刃尖）。"""
    hilt, tip = _get(sample, base + ".hilt"), _get(sample, base + ".tip")
    if not hilt or not tip:
        return None
    v = [tip[k] - hilt[k] for k in "xyz"]
    n = math.sqrt(sum(c * c for c in v))
    return [c / n for c in v] if n > 1e-6 else None


def gap(a, b):
    """两个指向之间的夹角（度）。"""
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b))))))


def to_angles(v):
    return math.degrees(math.atan2(v[0], v[2])), math.degrees(math.atan2(v[1], math.hypot(v[0], v[2])))


def measure(trace, base):
    """trace：[{"t": 游戏时间, "state": {...}}]。返回这一招的数字，没有足够数据时返回 None。"""
    points = [(s["t"], direction(s["state"], base)) for s in trace]
    points = [(t, d) for t, d in points if d is not None]
    if len(points) < 6:
        return None
    rest = points[0][1]
    moved = next((i for i, (_, d) in enumerate(points) if gap(d, rest) > 3), None)
    if moved is None:
        return None
    speeds = [gap(b, a) / max(1e-4, tb - ta) for (ta, a), (tb, b) in zip(points[moved:], points[moved + 1:])]
    peak = max(speeds)
    fast = [i + moved for i, v in enumerate(speeds) if v >= 0.4 * peak]
    first, last = fast[0], fast[-1] + 1
    begin, end = points[first][1], points[last][1]
    sweep = sum(gap(points[i + 1][1], points[i][1]) for i in range(first, last))
    # 挥砍方向：刃指向从挥砍开始到结束，在「右、上」平面上的走向；0 = 向右，90 = 向上，-90 = 向下
    heading = math.degrees(math.atan2(end[1] - begin[1], end[0] - begin[0]))
    # 动作结束：最后一次离开待机超过 3° 的那一帧
    stop = max(i for i, (_, d) in enumerate(points) if gap(d, points[-1][1]) > 3) if gap(points[-1][1], rest) < 3 else len(points) - 1
    return {
        "duration": round(points[stop][0] - points[moved][0], 3),
        "dirs": [[round(t - points[moved][0], 4)] + [round(c, 4) for c in d] for t, d in points[moved:stop + 1]],
        "windupTime": round(points[first][0] - points[moved][0], 3),
        "windupAngle": round(gap(begin, rest), 1),
        "direction": round(heading, 1),
        "sweep": round(sweep, 1),
        "peakSpeed": round(peak),
        "start": [round(v, 1) for v in to_angles(begin)],
        "end": [round(v, 1) for v in to_angles(end)],
        "path": [[round(t - points[moved][0], 3)] + [round(v, 1) for v in to_angles(d)] for t, d in points[moved:]],
    }


def visible(trace, screen):
    """第一人称：手在画面内的帧所占比例。"""
    flags = []
    for s in trace:
        at = _get(s["state"], screen)
        if at:
            flags.append(bool(at.get("front")) and 0 <= at["x"] <= 1 and 0 <= at["y"] <= 1)
    return round(sum(flags) / len(flags), 2) if flags else None


def _at_time(dirs, t):
    """取开始动起之后 t 秒时的刃指向，前后两帧插值。"""
    for p, q in zip(dirs, dirs[1:]):
        if q[0] >= t:
            w = 0 if q[0] == p[0] else (t - p[0]) / (q[0] - p[0])
            v = [p[k] + (q[k] - p[k]) * w for k in (1, 2, 3)]
            n = math.sqrt(sum(c * c for c in v)) or 1
            return [c / n for c in v]
    return dirs[-1][1:]


def compare(a, b, limits):
    """a 是被检查的一段，b 是参照。两段各自从开始动到停下按时间对齐，逐时刻比刃的指向。返回不满足的条目（空表示通过）。"""
    lim = dict(DEFAULTS, **(limits or {}))
    wrong = []
    # 两段从开始动起按同一时刻对齐（不拉伸时长：同一招的命中时刻相同），只比中间的攻击段
    span = min(a["duration"], b["duration"])
    times = [span * (lim["trim"] + (1 - 2 * lim["trim"]) * i / 40) for i in range(41)]
    gaps = [gap(_at_time(a["dirs"], t), _at_time(b["dirs"], t)) for t in times]
    a["meanGap"] = round(sum(gaps) / len(gaps), 1)
    a["maxGap"] = round(max(gaps), 1)
    if lim["meanGap"] is not None and a["meanGap"] > lim["meanGap"]:
        wrong.append("同一时刻刃的指向平均差 %.0f°，最大 %.0f°（允许平均 %s°）" % (a["meanGap"], a["maxGap"], lim["meanGap"]))
    ratio = a["duration"] / max(0.01, b["duration"])
    if lim["duration"] is not None and not lim["duration"][0] <= ratio <= lim["duration"][1]:
        wrong.append("动作时长 %.2f s 对 %.2f s" % (a["duration"], b["duration"]))
    if a.get("visible") is not None and a["visible"] < lim["visible"]:
        wrong.append("手只有 %.0f%% 的时间在画面里（要求 %.0f%%）" % (a["visible"] * 100, lim["visible"] * 100))
    return wrong


def svg(a, b, names):
    """两段的刃指向轨迹（水平角 × 俯仰角），画在一张图上。"""
    w, h, pad = 420, 300, 30
    pts = [p for m in (a, b) for p in m["path"]]
    xs, ys = [p[1] for p in pts], [p[2] for p in pts]
    x0, x1, y0, y1 = min(xs) - 5, max(xs) + 5, min(ys) - 5, max(ys) + 5
    sx = lambda v: pad + (v - x0) / max(1, x1 - x0) * (w - 2 * pad)
    sy = lambda v: h - pad - (v - y0) / max(1, y1 - y0) * (h - 2 * pad)
    out = ['<svg viewBox="0 0 %d %d" width="%d" xmlns="http://www.w3.org/2000/svg" style="background:#fff;border-radius:6px">' % (w, h, w)]
    for m, color, name in ((a, "#c62828", names[0]), (b, "#1565c0", names[1])):
        line = " ".join("%.1f,%.1f" % (sx(p[1]), sy(p[2])) for p in m["path"])
        out.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="2"/>' % (line, color))
        s = m["path"][0]
        out.append('<circle cx="%.1f" cy="%.1f" r="4" fill="%s"/>' % (sx(s[1]), sy(s[2]), color))
    out.append('<text x="8" y="16" font-size="12" fill="#c62828">● %s</text>' % names[0])
    out.append('<text x="8" y="32" font-size="12" fill="#1565c0">● %s</text>' % names[1])
    out.append('<text x="%d" y="%d" font-size="11" fill="#666" text-anchor="end">左 ← 刃的水平角 → 右；上下为俯仰；圆点是起手</text>' % (w - 8, h - 8))
    out.append("</svg>")
    return "".join(out)
