#!/usr/bin/env python3
"""Write docs/assets/architecture[-zh]-{light,dark}.svg, the figure under the README introduction.

usage: python docs/assets/make_architecture.py   (standard library only)
"""
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, 'PingFang SC', 'Microsoft YaHei', " \
       "'Noto Sans CJK SC', sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'DejaVu Sans Mono', monospace"

THEMES = {
    "light": dict(bg="#ffffff", zone="#f6f8fb", card="#ffffff", line="#d5dbe5", text="#1b2333", muted="#5b6780", wire="#7a869e",
                  cyan="#0b7f9c", magenta="#b0298f", violet="#6a45d1", gold="#94690a", slate="#4d5b76"),
    "dark": dict(bg="#0d1117", zone="#121829", card="#19213a", line="#2f3b5c", text="#edf1fb", muted="#9dabca", wire="#7f8db0",
                 cyan="#4fd8f2", magenta="#f06fd3", violet="#ab8bfa", gold="#f5cb3c", slate="#a9b6d3"),
}

TEXT = {
    "en": dict(
        alt="An MCP client calls the IIC-OSIC-MCP server over stdio. Its tools, written for this project, run open-source EDA "
            "programs by other projects in the IIC-OSIC-TOOLS container through docker exec and return parsed results.",
        client="AI assistant or coding agent", client_sub="any MCP client",
        calls="tool calls", mcp="MCP over stdio", results="parsed results, plots, layouts",
        server_sub="MCP server, Python standard library only",
        commands="docker exec", output="tool output",
        box="IIC-OSIC-TOOLS container", by="image by the IIC-OSIC-TOOLS team, JKU Linz",
        ours="MCP tools", ours_by="written for this project", theirs="Open-source programs", theirs_by="by their own projects",
        runs="run in batch mode",
        analog="Analog", layout="Layout and verification", digital="Digital",
        sims="Background runs, auto-sizing", shell="Shell and files",
        designs="your designs folder", pdks="open PDKs"),
    "zh": dict(
        alt="MCP 客户端通过 stdio 调用 IIC-OSIC-MCP 服务器；服务器通过 docker exec 在 IIC-OSIC-TOOLS 容器中工作：本项目编写的工具运行其他项目开发的开源 EDA 程序，并返回解析后的结果。",
        client="AI 助手 / 编程智能体", client_sub="任意 MCP 客户端",
        calls="工具调用", mcp="MCP（stdio）", results="解析后的结果、曲线、版图",
        server_sub="MCP 服务器，仅用 Python 标准库",
        commands="docker exec", output="工具输出",
        box="IIC-OSIC-TOOLS 容器", by="镜像由 JKU 林茨的 IIC-OSIC-TOOLS 团队制作",
        ours="MCP 工具", ours_by="由本项目编写", theirs="开源程序", theirs_by="由各自的项目开发",
        runs="以批处理方式运行",
        analog="模拟", layout="版图与验证", digital="数字",
        sims="后台仿真、自动确定尺寸", shell="Shell 与文件",
        designs="你的设计文件夹", pdks="开源 PDK"),
}

# a selection of the tools
TOOLS = {
    "analog": ["pdk_info", "gmid_lookup", "xschem_netlist", "ngspice_run", "op_report", "measure_waveform"],
    "layout": ["klayout_drc", "klayout_lvs", "magic_extract", "parasitic_report", "layout_render", "macro_export"],
    "digital": ["verilog_sim", "cocotb_run", "formal_verify", "yosys_synth", "librelane_run", "sta_run"],
    "sims": ["sim_submit", "sim_wait", "study_start"],
    "shell": ["run_command", "start_job", "job_status", "read_file", "write_file", "view_image",
              "environment", "launch_gui", "screenshot"],
}
# programs these tools run, by other projects: see Credits in the README
PROGRAMS = ["xschem · ngspice · Xyce · OpenVAF · magic · KLayout · netgen · KPEX · CVC · FastHenry · FasterCap",
            "Yosys · Verilator · Icarus Verilog · cocotb · GHDL · NVC · SymbiYosys · LibreLane · OpenROAD · OpenSTA"]

W, M, PAD, GAP = 960, 24, 24, 16          # width, outer margin, padding of the container box, gap between cards
ROW = 22                                  # line height of the tool names


def figure(lang, theme):
    c, t, out = THEMES[theme], TEXT[lang], []

    def rect(x, y, w, h, fill, stroke, r=10, sw=1):
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def text(x, y, s, size=14, fill="text", weight=400, anchor="start", mono=False):
        out.append(f'<text x="{x}" y="{y}" font-family="{MONO if mono else SANS}" font-size="{size}" font-weight="{weight}" '
                   f'fill="{c[fill]}" text-anchor="{anchor}">{escape(s)}</text>')

    def arrow(x, y0, y1):
        d = 1 if y1 > y0 else -1
        out.append(f'<path d="M{x} {y0}V{y1 - 7 * d}" stroke="{c["wire"]}" stroke-width="1.5" fill="none"/>'
                   f'<path d="M{x - 5} {y1 - 8 * d}L{x} {y1}L{x + 5} {y1 - 8 * d}Z" fill="{c["wire"]}"/>')

    def link(y0, y1, down, up, note=""):
        """A pair of arrows between two layers: requests down, answers up."""
        mid, y = W / 2, (y0 + y1) / 2 + 5
        arrow(mid - 14, y0 + 6, y1 - 6)
        arrow(mid + 14, y1 - 6, y0 + 6)
        if note:
            text(mid - 30, y - 9, down, anchor="end", weight=600)
            text(mid - 30, y + 10, note, 13, "muted", anchor="end")
        else:
            text(mid - 30, y, down, anchor="end", weight=600)
        text(mid + 30, y, up, weight=600)

    def card(x, y, w, rows, key, accent, cols=1):
        h = 46 + rows * ROW
        rect(x, y, w, h, c["card"], c["line"])
        out.append(f'<rect x="{x + 16}" y="{y + 17}" width="4" height="15" rx="2" fill="{c[accent]}"/>')
        text(x + 28, y + 30, t[key], 15, weight=600)
        for i, name in enumerate(TOOLS[key]):
            text(x + 28 + (i // rows) * ((w - 28) // cols), y + 55 + (i % rows) * ROW, name, 13.5, accent, mono=True)
        return h

    bw, bx = 440, (W - 440) // 2
    y = M
    rect(bx, y, bw, 66, c["zone"], c["line"])                                     # client
    text(W / 2, y + 29, t["client"], 17, weight=600, anchor="middle")
    text(W / 2, y + 50, t["client_sub"], 13.5, "muted", anchor="middle")
    y += 66
    link(y, y + 72, t["calls"], t["results"], t["mcp"])
    y += 72
    rect(bx, y, bw, 66, c["zone"], c["violet"], sw=1.5)                           # server
    text(W / 2, y + 29, "server/iic_osic_mcp.py", 16, weight=600, anchor="middle", mono=True)
    text(W / 2, y + 50, t["server_sub"], 13.5, "muted", anchor="middle")
    y += 66
    link(y, y + 60, t["commands"], t["output"])
    y += 60

    top, inner = y, W - 2 * M - 2 * PAD                                            # container
    cw = (inner - 2 * GAP) // 3
    body = len(out)
    x = M + PAD
    text(x, y + 35, t["box"], 17, weight=600)
    out.append(f'<text x="{W - M - PAD}" y="{y + 34}" font-family="{SANS}" font-size="13.5" fill="{c["muted"]}" text-anchor="end">'
               f'{escape(t["by"])}</text>')

    def label(y, head, by):
        out.append(f'<text x="{x}" y="{y}" font-family="{SANS}" font-size="15" font-weight="600" fill="{c["text"]}">{escape(t[head])}'
                   f'<tspan dx="8" font-size="13.5" font-weight="400" fill="{c["muted"]}">{escape(t[by])}</tspan></text>')

    label(y + 70, "ours", "ours_by")
    y += 84
    for i, (key, accent) in enumerate((("analog", "cyan"), ("layout", "magenta"), ("digital", "gold"))):
        h = card(x + i * (cw + GAP), y, cw, 6, key, accent)
    y += h + GAP
    h = card(x, y, cw, 3, "sims", "violet")
    card(x + cw + GAP, y, 2 * cw + GAP, 3, "shell", "slate", cols=3)
    y += h
    arrow(W / 2, y + 6, y + 44)
    text(W / 2 + 16, y + 30, t["runs"], weight=600)
    label(y + 40, "theirs", "theirs_by")
    y += 54
    rect(x, y, inner, 68, c["card"], c["line"])
    for i, row in enumerate(PROGRAMS):
        text(W / 2, y + 29 + i * 24, row, 14, anchor="middle")
    y += 68 + 30
    for px, path, key in ((x, "/foss/designs", "designs"), (x + cw + GAP, "/foss/pdks", "pdks")):
        out.append(f'<text x="{px}" y="{y}" font-family="{SANS}" font-size="13.5" fill="{c["muted"]}">'
                   f'<tspan font-family="{MONO}" fill="{c["text"]}">{path}</tspan>  {escape(t[key])}</text>')
    y += 20
    box = len(out)
    rect(M, top, W - 2 * M, y - top, c["zone"], c["line"], r=14)
    out.insert(body, out.pop(box))                                                 # behind its content
    height = y + M

    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" role="img" '
            f'aria-label="{escape(t["alt"], quote=True)}">\n<rect width="{W}" height="{height}" rx="14" fill="{c["bg"]}"/>\n'
            + "\n".join(out) + "\n</svg>\n")


if __name__ == "__main__":
    for lang in TEXT:
        for theme in THEMES:
            p = HERE / f"architecture{'' if lang == 'en' else '-' + lang}-{theme}.svg"
            p.write_text(figure(lang, theme), encoding="utf-8", newline="\n")
            print(p.name, p.stat().st_size, "bytes")
