#!/usr/bin/env python3
"""Write two figures, docs/assets/sim-daemon[-zh]-{light,dark}.svg (how the simulation manager works) and
docs/assets/sim-daemon-results[-zh]-{light,dark}.svg (charts of a recorded session).

usage: python docs/assets/make_daemon_figure.py   (standard library only; data: docs/examples/sim-daemon/*.csv)
"""
import csv
from html import escape

from make_architecture import HERE, MONO, SANS, THEMES

DATA = HERE.parent / "examples" / "sim-daemon"
RUNS = [{k: v if k == "corner" else float(v) for k, v in r.items()} for r in csv.DictReader(open(DATA / "signoff.csv"))]
POINTS = list(csv.DictReader(open(DATA / "study.csv")))
SUBMIT_END, WAIT_END = 0.706, 2.800         # seconds after the call of sim_submit: it returned, sim_wait returned
SAT_MIN = 0.05                              # V, the spec that one corner misses

# chart colours, checked for colour blindness on the panel background of each theme
CHART = {"light": dict(typ="#0086b3", ok="#6a45d1", bad="#c2570c"), "dark": dict(typ="#22a5c9", ok="#9a6cf5", bad="#e07b1a")}

TEXT = {
    "en": dict(
        alts={
            "architecture": "Architecture of the simulation manager. Agents call it through docker exec and a connector, which "
                            "finds or starts the manager. Its scheduler starts simulations while slots and memory last; "
                            "its sizing search chooses the next sizes from the results. Every simulation is its own process and writes "
                            "its result to disk, so results survive a stop of the manager, the container or the agent.",
            "results": "A recorded session. Left: 45 corners run in 26 slots within 2.8 seconds, 44 pass and 1 misses a spec. Right: a sizing search over 240 designs, 42 of which meet the specs in all 4 corners."},
        box="IIC-OSIC-TOOLS container",
        agent="AI agents", agent_s="through the MCP server",
        a1="queue, return at once", a2="search, return at once", a3="return when finished",
        a4="look without waiting", a5="steer a search", a6="end work, keep results",
        back="answer",
        conn="Connector", conn_s="one process per call",
        conn1="Finds the manager, or starts it. A lock lets only one agent do that.",
        conn2="If no manager starts, it launches simulations itself, within the same limits.",
        ask="request", answer="results",
        manager="Simulation manager", m0="one background process, ends after an idle hour",
        sched="Scheduler",
        q1="Take turns", q1s="agent with the fewest busy slots first",
        q2="Free slot?", q2s="CPU threads minus 2, adjustable",
        q3="Enough memory?", q3s="need is learned from earlier runs",
        search="Sizing search (studies)",
        l1="Choose the next sizes", l2="Simulate the typical corner", l3="If promising: other corners",
        l4="Score the worst corner", methods="random, Bayesian + CMA-ES, local",
        jobs="runs", res="results",
        start="starts", read="reads results", write="write",
        runs="Simulations", r0="many at once, each its own process",
        r1="put in sizes and corner", r2="run ngspice, Xyce or a command", r3="measure, write result.json",
        disk="Disk", d1="netlist, log, metrics of each run", d2="every design scored, best netlists",
        d3="search runs, until they are scored",
        f1="The manager stops", f1a="Running simulations go on. The next call", f1b="starts a new manager, which takes over.",
        f2="The container restarts", f2a="Finished results are kept, interrupted", f2b="runs are repeated, searches continue.",
        f3="The agent's session ends", f3a="The work goes on, and the results", f3b="wait on disk for the next session.",
        left="45 corners in 26 slots", lefts="each bar is one ngspice run",
        call="sim_submit", free="agent is free", wait="sim_wait returns", slots="slots", sec="seconds after the call",
        miss="misses a spec", good="pass",
        right="Sizing an OTA: 240 designs", rights="supply power of each design, µW (typical corner)",
        x="design number, in the order tried", s0="misses specs", s1="typical corner only", s2="all 4 corners",
        p1="random", p2="Bayesian + CMA-ES", p3="+ local", best="best: {:.0f} µW"),
    "zh": dict(
        alts={
            "architecture": "仿真管理器的架构。智能体通过 docker exec 和连接程序调用它，连接程序会找到或启动管理器。调度器在槽位和内存允许时启动仿真；尺寸搜索根据结果选择下一组尺寸。每次仿真都是独立进程，并把结果写入磁盘，因此管理器、容器或智能体停止后结果仍然保留。",
            "results": "实际记录。左：45 个工艺角在 26 个槽位中运行，2.8 秒内完成，44 个通过，1 个未满足指标。右：对 240 个设计的尺寸搜索，其中 42 个在全部 4 个工艺角中满足指标。"},
        box="IIC-OSIC-TOOLS 容器",
        agent="AI 智能体", agent_s="通过 MCP 服务器",
        a1="提交仿真，立即返回", a2="搜索尺寸，立即返回", a3="完成后返回",
        a4="查看状态，无需等待", a5="调整搜索", a6="停止任务，保留结果",
        back="回答",
        conn="连接程序", conn_s="每次调用一个进程",
        conn1="找到管理器，或启动它。锁保证只有一个智能体执行启动。",
        conn2="如果管理器无法启动，就在同样的限制内直接启动仿真。",
        ask="请求", answer="结果",
        manager="仿真管理器", m0="一个后台进程，空闲一小时后退出",
        sched="调度器",
        q1="轮流", q1s="占用槽位最少的智能体优先",
        q2="有空闲槽位？", q2s="CPU 线程数减 2，可调整",
        q3="内存足够？", q3s="根据之前的仿真估计需求",
        search="尺寸搜索（study）",
        l1="选择下一组尺寸", l2="仿真典型工艺角", l3="有希望时：仿真其他工艺角",
        l4="按最差工艺角评分", methods="随机、贝叶斯 + CMA-ES、局部",
        jobs="仿真", res="结果",
        start="启动", read="读取结果", write="写入",
        runs="仿真", r0="同时运行多个，各自独立进程",
        r1="填入尺寸和工艺角", r2="运行 ngspice、Xyce 或任意命令", r3="测量，写入 result.json",
        disk="磁盘", d1="每次仿真的网表、日志和指标", d2="所有已评分的设计、最佳网表",
        d3="搜索中的仿真，评分前暂存",
        f1="管理器停止", f1a="正在运行的仿真继续。下一次调用会启动", f1b="新的管理器，由它接管。",
        f2="容器重启", f2a="已完成的结果保留，中断的仿真重新运行，", f2b="搜索继续。",
        f3="智能体会话结束", f3a="任务继续运行，结果保存在磁盘上，", f3b="供下一次会话使用。",
        left="45 个工艺角，26 个槽位", lefts="每个条形是一次 ngspice 仿真",
        call="sim_submit", free="智能体空闲", wait="sim_wait 返回", slots="槽位", sec="调用后的秒数",
        miss="未满足指标", good="全部满足",
        right="确定 OTA 尺寸：240 个设计", rights="每个设计的电源功耗，µW（典型工艺角）",
        x="设计编号（按尝试顺序）", s0="未满足指标", s1="仅典型工艺角满足", s2="4 个工艺角全部满足",
        p1="随机", p2="贝叶斯 + CMA-ES", p3="+ 局部", best="最佳：{:.0f} µW"),
}
W, M = 960, 24


def figure(lang, theme, part):
    c, t, out = {**THEMES[theme], **CHART[theme]}, TEXT[lang], []

    def rect(x, y, w, h, fill, stroke="none", r=10, sw=1):
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def text(x, y, s, size=13.5, fill="text", weight=400, anchor="start", mono=False):
        out.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{MONO if mono else SANS}" font-size="{size}" font-weight="{weight}" '
                   f'fill="{c[fill]}" text-anchor="{anchor}">{escape(s)}</text>')

    def line(x0, y0, x1, y1, col="line", sw=1):
        out.append(f'<path d="M{x0:.1f} {y0:.1f}L{x1:.1f} {y1:.1f}" stroke="{c[col]}" stroke-width="{sw}" fill="none"/>')

    def arrow(x0, y0, x1, y1):
        dx, dy = (x1 > x0) - (x1 < x0), (y1 > y0) - (y1 < y0)
        line(x0, y0, x1 - 7 * dx, y1 - 7 * dy, "wire", 1.5)
        bx, by = x1 - 8 * dx, y1 - 8 * dy
        out.append(f'<path d="M{bx + 5 * dy} {by + 5 * dx}L{x1} {y1}L{bx - 5 * dy} {by - 5 * dx}Z" fill="{c["wire"]}"/>')

    def architecture():
        def item(x, y, head, note, mono=False, size=14):
            text(x, y, head, size, "cyan" if mono else "text", 600, mono=mono)
            text(x, y + 18, note, 12.5, "muted")

        zx, zw = 282, W - M - 282                                                  # the container
        ix, iw = zx + 16, zw - 32
        top, y = M, M
        rect(zx, top, zw, 640, c["bg"], c["line"], 14)
        text(ix, y + 27, t["box"], 14.5, weight=600)
        y += 42

        rect(ix, y, iw, 78, c["zone"], c["line"])                                   # connector
        text(ix + 16, y + 26, t["conn"], 16, weight=600)
        text(ix + iw - 16, y + 26, t["conn_s"], 12.5, "muted", anchor="end")
        text(ix + 16, y + 47, t["conn1"], 13)
        text(ix + 16, y + 66, t["conn2"], 13)
        cy = y + 39
        y += 78
        arrow(ix + 120, y + 5, ix + 120, y + 31)
        text(ix + 132, y + 23, t["ask"], 13, weight=600)
        arrow(ix + iw - 120, y + 31, ix + iw - 120, y + 5)
        text(ix + iw - 132, y + 23, t["answer"], 13, weight=600, anchor="end")
        y += 36

        mh = 252                                                                    # manager
        rect(ix, y, iw, mh, c["zone"], c["violet"], sw=1.5)
        text(ix + 16, y + 27, t["manager"], 16, weight=600)
        text(ix + iw - 16, y + 27, t["m0"], 12.5, "muted", anchor="end")
        lx, lw, sw = ix + 14, 262, 262
        sx, cyy, ch = ix + iw - 14 - sw, y + 40, mh - 54
        for x, w, head in ((lx, lw, "sched"), (sx, sw, "search")):
            rect(x, cyy, w, ch, c["card"], c["line"], 8)
            text(x + 14, cyy + 24, t[head], 14, "violet", 600)
        for i in (1, 2, 3):
            item(lx + 14, cyy + 52 + (i - 1) * 48, t[f"q{i}"], t[f"q{i}s"], size=13.5)
        for i in (1, 2, 3, 4):                                                      # the loop of the search
            yy = cyy + 36 + (i - 1) * 34
            rect(sx + 14, yy, sw - 50, 25, c["zone"], c["line"], 6)
            text(sx + 24, yy + 17, t[f"l{i}"], 12.5)
            if i < 4:
                arrow(sx + 14 + (sw - 50) / 2, yy + 25, sx + 14 + (sw - 50) / 2, yy + 34)
        x0, ya, yb = sx + sw - 36, cyy + 36 + 3 * 34 + 12.5, cyy + 48.5
        line(x0, ya, x0 + 18, ya, "wire", 1.5)
        line(x0 + 18, ya, x0 + 18, yb, "wire", 1.5)
        arrow(x0 + 18, yb, x0 + 1, yb)
        text(sx + 14, cyy + ch - 14, t["methods"], 12, "muted")
        gx0, gx1 = lx + lw, sx
        arrow(gx1 - 4, cyy + 78, gx0 + 4, cyy + 78)
        text((gx0 + gx1) / 2, cyy + 70, t["jobs"], 12.5, weight=600, anchor="middle")
        arrow(gx0 + 4, cyy + 126, gx1 - 4, cyy + 126)
        text((gx0 + gx1) / 2, cyy + 118, t["res"], 12.5, weight=600, anchor="middle")
        y += mh
        arrow(ix + 120, y + 5, ix + 120, y + 31)
        text(ix + 132, y + 23, t["start"], 13, weight=600)
        arrow(ix + iw - 120, y + 31, ix + iw - 120, y + 5)
        text(ix + iw - 132, y + 23, t["read"], 13, weight=600, anchor="end")
        y += 36

        bw, bh = 278, 180                                                           # runs and disk
        for d in (8, 4, 0):
            rect(ix + d, y - d + 8, bw - 8, bh - 8, c["zone"], c["line"])
        text(ix + 16, y + 34, t["runs"], 16, weight=600)
        text(ix + 16, y + 53, t["r0"], 12.5, "muted")
        for i in (1, 2, 3):
            text(ix + 16, y + 86 + (i - 1) * 27, f"{i}", 13, "violet", 600)
            text(ix + 32, y + 86 + (i - 1) * 27, t[f"r{i}"], 13)
        dx = ix + iw - bw
        rect(dx, y + 8, bw, bh - 8, c["zone"], c["line"])
        text(dx + 16, y + 34, t["disk"], 16, weight=600)
        text(dx + bw - 16, y + 34, "/foss/designs", 12.5, "muted", anchor="end", mono=True)
        for i, (path, k) in enumerate(((".mcp_sims/runs/", "d1"), (".mcp_sims/studies/", "d2"), ("/tmp", "d3"))):
            text(dx + 16, y + 62 + i * 41, path, 13, "text", 600, mono=True)
            text(dx + 16, y + 79 + i * 41, t[k], 12.5, "muted")
        arrow(ix + bw + 4, y + 78, dx - 4, y + 78)
        text((ix + bw + dx) / 2, y + 70, t["write"], 12.5, weight=600, anchor="middle")
        bottom = y + bh + 16
        assert bottom == top + 640, bottom - top

        aw = 176                                                                    # agents
        for d in (8, 4, 0):
            rect(M + d, top + 42 - d + 8, aw - 8, 350, c["zone"], c["line"])
        text(M + 16, top + 77, t["agent"], 16, weight=600)
        text(M + 16, top + 96, t["agent_s"], 12.5, "muted")
        for i, name in enumerate(("sim_submit", "study_start", "sim_wait", "sim_status", "study_update", "sim_stop")):
            item(M + 16, top + 127 + i * 46, name, t[f"a{i + 1}"], mono=True, size=13.5)
        arrow(M + aw + 6, cy - 6, zx + 10, cy - 6)
        text((M + aw + zx) / 2, cy - 15, "docker exec", 12.5, weight=600, anchor="middle")
        arrow(zx + 10, cy + 20, M + aw + 6, cy + 20)
        text((M + aw + zx) / 2, cy + 38, t["back"], 12.5, weight=600, anchor="middle")

        y = bottom + 20                                                             # when something fails
        cw = (W - 2 * M - 32) / 3
        for i in (1, 2, 3):
            x = M + (i - 1) * (cw + 16)
            rect(x, y, cw, 84, c["zone"], c["line"])
            text(x + 16, y + 26, t[f"f{i}"], 14, weight=600)
            text(x + 16, y + 48, t[f"f{i}a"], 12.5, "muted")
            text(x + 16, y + 66, t[f"f{i}b"], 12.5, "muted")
        return y + 84 + M

    def results():
        # slots over time
        top, ph, pw = M, 356, 448
        lx, qx = M, W - M - pw
        for x, head, sub in ((lx, "left", "lefts"), (qx, "right", "rights")):
            rect(x, top, pw, ph, c["zone"], c["line"])
            text(x + 18, top + 30, t[head], 15.5, weight=600)
            text(x + 18, top + 50, t[sub], 13, "muted")
        x0, x1, base = lx + 56, lx + pw - 22, top + ph - 48
        X = lambda s: x0 + (x1 - x0) * s / 3
        for s in (0, 1, 2, 3):
            line(X(s), top + 104, X(s), base)
            text(X(s), base + 17, str(s), 12, "muted", anchor="middle")
        text((x0 + x1) / 2, base + 36, t["sec"], 12.5, "muted", anchor="middle")
        ay = top + 66
        rect(X(0), ay, X(SUBMIT_END) - X(0) - 1, 22, c["cyan"], r=3)
        out.append(f'<text x="{(X(0) + X(SUBMIT_END)) / 2:.1f}" y="{ay + 15.5}" font-family="{MONO}" font-size="12" font-weight="600" '
                   f'fill="{c["card"]}" text-anchor="middle">{t["call"]}</text>')
        rect(X(SUBMIT_END) + 1, ay, X(WAIT_END) - X(SUBMIT_END) - 1, 22, c["card"], c["line"], 3)
        text((X(SUBMIT_END) + X(WAIT_END)) / 2, ay + 15.5, t["free"], 12.5, anchor="middle")
        line(X(WAIT_END), ay, X(WAIT_END), base, "cyan", 1.5)
        ends, pitch = [], (base - top - 108) / 26                                     # each run in the first slot that is free
        for r in sorted(RUNS, key=lambda r: r["start_s"]):
            k = next((i for i, e in enumerate(ends) if e <= r["start_s"] + 1e-6), len(ends))
            ends[k:k + 1] = [r["end_s"]]
            bad, yy = r["sat_margin_v"] < SAT_MIN, top + 107 + k * pitch
            rect(X(r["start_s"]), yy, X(r["end_s"]) - X(r["start_s"]) - 1, pitch - 2, c["bad" if bad else "ok"], r=1.5)
        assert len(ends) == 26, len(ends)
        text(x0 - 8, top + 107 + pitch, "1", 12, "muted", anchor="end")
        text(x0 - 8, base - 1, "26", 12, "muted", anchor="end")
        text(x0 - 8, (top + 107 + base) / 2 + 4, t["slots"], 12.5, "muted", anchor="end")
        n_bad = sum(r["sat_margin_v"] < SAT_MIN for r in RUNS)
        for i, (col, n, k) in enumerate((("ok", len(RUNS) - n_bad, "good"), ("bad", n_bad, "miss"))):
            kx, ky = X(1.97), base - 28 + i * 19
            rect(kx, ky - 9, 10, 10, c[col], r=2)
            text(kx + 15, ky, f"{n} {t[k]}", 12)
        text(X(WAIT_END) + 4, ay - 5, t["wait"], 12, weight=600, anchor="end")

        # the search
        x0, x1, y0 = qx + 48, qx + pw - 20, top + 128
        X = lambda n: x0 + (x1 - x0) * n / 240
        Y = lambda p: base - (base - y0) * p / 250
        for p in (0, 50, 100, 150, 200, 250):
            line(x0, Y(p), x1, Y(p))
            text(x0 - 8, Y(p) + 4, str(p), 12, "muted", anchor="end")
        for n in (1, 60, 120, 180, 240):
            text(X(n), base + 17, str(n), 12, "muted", anchor="middle")
        text((x0 + x1) / 2, base + 36, t["x"], 12.5, "muted", anchor="middle")
        state = lambda p: int(p["meets_typical"]) + int(p["meets_all_corners"])
        lk = qx + 18
        for s, wd in enumerate((118, 158, 0)):
            cx = lk + 5
            out.append(mark(cx, top + 72, s, c))
            text(cx + 11, top + 76.5, t[f"s{s}"], 12.5)
            lk += wd
        first = {k: min(int(p["point"]) for p in POINTS if p["step"] in k) for k in (("explore",), ("bayes", "cmaes"), ("local",))}
        b = [1, first[("bayes", "cmaes")], first[("local",)], 240]
        for i, k in enumerate(("p1", "p2", "p3")):
            line(X(b[i]) + (1 if i else 0), top + 116, X(b[i + 1]) - 2, top + 116, "wire", 2)
            text((X(b[i]) + X(b[i + 1])) / 2, top + 109, t[k], 12, "muted", anchor="middle")
        for s in (0, 1, 2):
            out.extend(mark(X(int(p["point"])), Y(float(p["power_tt_w"]) * 1e6), s, c) for p in POINTS if state(p) == s)
        win = min((p for p in POINTS if state(p) == 2), key=lambda p: float(p["power_tt_w"]))
        wx, wy = X(int(win["point"])), Y(float(win["power_tt_w"]) * 1e6)
        line(wx, wy - 6, wx, Y(182), "text", 1.2)
        text(wx, Y(182) - 6, t["best"].format(float(win["power_tt_w"]) * 1e6), 13.5, weight=600, anchor="middle")
        return top + ph + M

    height = {"architecture": architecture, "results": results}[part]()
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" role="img" '
            f'aria-label="{escape(t["alts"][part], quote=True)}">\n<rect width="{W}" height="{height}" rx="14" fill="{c["bg"]}"/>\n'
            + "\n".join(out) + "\n</svg>\n")


def mark(x, y, state, c):
    """Small dot, open ring, large dot: told apart without colour too."""
    if state == 2:
        return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" fill="{c["ok"]}" stroke="{c["zone"]}" stroke-width="1"/>'
    r, col = ((2.2, c["wire"]), (3.6, c["typ"]))[state]
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{"none" if state else col}" stroke="{col}" stroke-width="1.4"/>'


if __name__ == "__main__":
    for part, stem in (("architecture", "sim-daemon"), ("results", "sim-daemon-results")):
        for lang in TEXT:
            for theme in THEMES:
                p = HERE / f"{stem}{'' if lang == 'en' else '-' + lang}-{theme}.svg"
                p.write_text(figure(lang, theme, part), encoding="utf-8", newline="\n")
                print(p.name, p.stat().st_size, "bytes")
