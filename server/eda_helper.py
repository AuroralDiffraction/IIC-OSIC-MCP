#!/usr/bin/env python3
"""
eda_helper.py - container-side half of the IIC-OSIC-MCP native tools.

iic_osic_mcp.py (on the host) copies this file and the other eda_*.py modules into the
IIC-OSIC-TOOLS container (/tmp/iic_mcp/eda_<hash>/) and runs

    python3 eda_helper.py <tool> <base64 JSON arguments> [--text]

inside a login shell with the requested PDK selected. Each tool drives one EDA program in
batch mode (xschem, ngspice, magic, netgen, KLayout, Yosys, Verilator, Icarus, LibreLane),
parses what it wrote and prints one result:

    @@IIC_RESULT@@{"text": "...", "images": [{"mime": "image/png", "data": "<b64>"}], "is_error": false}

With --text (used for background jobs) it prints the text part only.
It runs with the container's python3 and may use what the image ships (numpy, matplotlib,
Pillow, cairosvg, the klayout Python module); it falls back gracefully when one is missing.
"""
import base64
import glob
import gzip
import importlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

MARK = "@@IIC_RESULT@@"
MAX_TEXT = 28000


class Fail(Exception):
    pass


# ---------------------------------------------------------------- small utilities

def sh(cmd, timeout=600, cwd=None, env=None, shell=False):
    """Run a command, never reading the caller's stdin. Returns (rc, stdout, stderr)."""
    e = dict(os.environ)
    if env:
        e.update(env)
    try:
        p = subprocess.run(cmd, cwd=cwd, env=e, shell=shell, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=timeout)
    except FileNotFoundError as ex:
        if cwd and not os.path.isdir(cwd):
            raise Fail(f"working directory does not exist: {cwd}")
        raise Fail(f"program not found: {ex.filename}")
    except subprocess.TimeoutExpired:
        raise Fail(f"timed out after {timeout} s: {cmd if isinstance(cmd, str) else ' '.join(cmd)[:300]}"
                   "\nPass a larger timeout_s, or background=true to run it as a job.")
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def clip(text, limit=MAX_TEXT):
    if len(text) <= limit:
        return text
    head = limit // 3
    return text[:head] + f"\n... [{len(text) - limit} characters cut] ...\n" + text[-(limit - head):]


def tail(text, n=40):
    lines = text.rstrip().splitlines()
    return "\n".join(lines[-n:])


def apath(p, base=None):
    if p is None:
        return None
    p = os.path.expanduser(str(p))
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(base or os.getcwd(), p))


def need_file(p, what="file"):
    if not p or not os.path.isfile(p):
        raise Fail(f"{what} not found: {p}")
    return p


def as_list(v):
    if v is None or v == "":
        return []
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v]
    return [x for x in re.split(r"[\s,]+", str(v)) if x]


def pdk():
    name = os.environ.get("PDK", "")
    root = os.environ.get("PDK_ROOT", "/foss/pdks")
    return name, os.path.join(root, name)


def pdk_family(name=None):
    name = (name or pdk()[0]).lower()
    for fam in ("sky130", "gf180", "ihp", "ics55", "asap7"):
        if fam in name:
            return fam
    return name


def image_entry(path, max_width=1600):
    """Return {'mime','data'} for an image file, converting SVG and downscaling."""
    data = open(path, "rb").read()
    ext = os.path.splitext(path)[1].lower()
    if ext == ".svg":
        try:
            import cairosvg
            data = cairosvg.svg2png(bytestring=data, output_width=max_width or None,
                                    background_color="white")
        except Exception:
            return None
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        if max_width and im.width > max_width:
            im = im.resize((max_width, max(1, round(im.height * max_width / im.width))))
        if im.mode not in ("RGB", "RGBA", "L"):
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, "PNG")
        data = buf.getvalue()
    except Exception:
        if ext not in (".png", ".svg"):
            return None
    if len(data) > 4_000_000:
        return None
    return {"mime": "image/png", "data": base64.b64encode(data).decode("ascii")}


def new_files(folder, since, patterns=("*",)):
    out = []
    for pat in patterns:
        for f in glob.glob(os.path.join(folder, "**", pat), recursive=True):
            try:
                if os.path.isfile(f) and os.path.getmtime(f) >= since - 1:
                    out.append(f)
            except OSError:
                pass
    return sorted(set(out))


class Xvfb:
    """Private headless X display, so batch GUI exports never touch the user's desktop."""

    def __enter__(self):
        self.proc = None
        for n in range(91, 120):
            if os.path.exists(f"/tmp/.X11-unix/X{n}") or os.path.exists(f"/tmp/.X{n}-lock"):
                continue
            self.display = f":{n}"
            self.proc = subprocess.Popen(["Xvfb", self.display, "-screen", "0", "2400x1600x24",
                                          "-nolisten", "tcp"], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(50):
                if os.path.exists(f"/tmp/.X11-unix/X{n}"):
                    return self
                time.sleep(0.1)
            self.proc.kill()
        raise Fail("could not start a private Xvfb display")

    def __exit__(self, *a):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except Exception:
                self.proc.kill()


# ---------------------------------------------------------------- xschem

def find_rcfile(sch, rc=None):
    if rc:
        return need_file(apath(rc), "xschemrc")
    d = os.path.dirname(sch)
    for _ in range(4):
        cand = os.path.join(d, "xschemrc")
        if os.path.isfile(cand):
            return cand
        d = os.path.dirname(d)
    cand = os.path.join(pdk()[1], "libs.tech", "xschem", "xschemrc")
    return cand if os.path.isfile(cand) else None


def t_xschem_netlist(a):
    sch = need_file(apath(a.get("schematic")), "schematic")
    fmt = (a.get("format") or "spice").lower()
    flag = {"spice": "-s", "verilog": "-V", "vhdl": "-w", "tedax": "-t", "spectre": "--spectre"}.get(fmt)
    if not flag:
        raise Fail("format must be spice, verilog, vhdl, spectre or tedax")
    ext = {"spice": ".spice", "verilog": ".v", "vhdl": ".vhdl", "tedax": ".tdx", "spectre": ".scs"}[fmt]
    stem = os.path.splitext(os.path.basename(sch))[0]
    lvs = bool(a.get("lvs"))
    out = apath(a.get("output")) or os.path.join(os.path.dirname(sch), "netlist",
                                                 stem + ("_lvs" if lvs else "") + ext)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    rc = find_rcfile(sch, a.get("rcfile"))
    cmd = ["xschem"] + (["--rcfile", rc] if rc else []) + ["-q", "-x", "-n", flag,
                                                          "-o", os.path.dirname(out), "-N", os.path.basename(out)]
    tcl = []
    if lvs:
        tcl.append("set lvs_netlist 1")
    if a.get("top_subckt", lvs):
        tcl.append("set top_subckt 1")
    if tcl:
        cmd += ["--tcl", "; ".join(tcl)]
    cmd.append(sch)
    if os.path.exists(out):
        os.remove(out)
    code, so, se = sh(cmd, timeout=int(a.get("timeout_s") or 120), cwd=os.path.dirname(sch),
                      env={"DISPLAY": ""})
    msgs = [l for l in (so + se).splitlines() if re.search(r"error|warning|not found|unconnected|missing", l, re.I)]
    if not os.path.isfile(out):
        raise Fail(f"xschem wrote no netlist (exit {code}).\n{tail(so + se, 40)}")
    text = open(out, errors="replace").read()
    subckts = re.findall(r"^\.subckt\s+(\S+)", text, re.M | re.I)
    insts = re.findall(r"^\s*([A-Za-z])\S*\s", text, re.M)
    kinds = {}
    for k in insts:
        k = k.upper()
        if k in "XMRCLDQVIEGBFH":
            kinds[k] = kinds.get(k, 0) + 1
    r = [f"netlist: {out} ({len(text.splitlines())} lines, format {fmt}{', LVS style' if lvs else ''})",
         f"rcfile: {rc or '(none)'}",
         f"subcircuits: {', '.join(subckts) or '(none: top level netlist)'}",
         "element lines by first letter: " + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items()))]
    if msgs:
        r.append("messages:\n" + "\n".join(msgs[:40]))
    if a.get("show_netlist", True):
        r.append("--- netlist ---\n" + clip(text, 12000))
    return {"text": "\n".join(r)}


def t_xschem_export(a):
    sch = need_file(apath(a.get("schematic")), "schematic")
    fmt = (a.get("format") or "png").lower()
    if fmt not in ("png", "svg", "pdf"):
        raise Fail("format must be png, svg or pdf")
    stem = os.path.splitext(os.path.basename(sch))[0]
    out = apath(a.get("output")) or os.path.join(os.path.dirname(sch), "export", f"{stem}.{fmt}")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    w, h = int(a.get("width") or 1800), int(a.get("height") or 1100)
    rc = find_rcfile(sch, a.get("rcfile"))
    if os.path.exists(out):
        os.remove(out)
    printcmd = {"png": f"xschem print png {{{out}}} {w} {h}", "svg": f"xschem print svg {{{out}}}",
                "pdf": f"xschem print pdf {{{out}}}"}[fmt]
    pre = "" if a.get("dark") else "set dark_colorscheme 0; set dark_colors 0; xschem build_colors; "
    script = f"{pre}xschem zoom_full; {printcmd}; exit"
    with Xvfb() as x:
        cmd = ["xschem"] + (["--rcfile", rc] if rc else []) + ["--command", script, sch]
        code, so, se = sh(cmd, timeout=int(a.get("timeout_s") or 90), cwd=os.path.dirname(sch),
                          env={"DISPLAY": x.display})
    if not os.path.isfile(out) or os.path.getsize(out) < 200:
        raise Fail(f"xschem did not write {out} (exit {code}).\n{tail(so + se, 30)}")
    res = {"text": f"wrote {out} ({os.path.getsize(out)} bytes)"}
    if fmt in ("png", "svg") and a.get("show", True):
        img = image_entry(out, int(a.get("max_width") or 1600))
        if img:
            res["images"] = [img]
    return res


# ---------------------------------------------------------------- ngspice

MEAS_RE = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)"
                     r"(?:\s+(?:at|from|targ)\s*=?\s*([-+]?[\d.]+(?:[eE][-+]?\d+)?))?")


def parse_ngspice_log(log):
    meas, failed, errors, warnings = {}, [], [], []
    for line in log.splitlines():
        s = line.strip()
        low = s.lower()
        if not s:
            continue
        if re.search(r"\berror\b", low) and "errors" not in low[:7] and "<<nan, error" not in low:
            errors.append(s)
        elif low.startswith("warning") or " warning" in low[:20]:
            warnings.append(s)
        if "meas" in low and "fail" in low:
            failed.append(s)
        m = MEAS_RE.match(line)
        if m and not low.startswith(("no. of", "total", "doing", "reference value", "stack", "trans", "nominal", "temp")):
            meas[m.group(1)] = float(m.group(2))
    return meas, failed, errors, warnings


def meas_commands(body, plots):
    """ngspice evaluates .meas lines on the plot of the last analysis only: with several analyses in a deck the others
    vanish without a message. Turn them into `meas` commands that run on the plot of their own analysis.
    Returns (body without those lines, control lines)."""
    last = {re.sub(r"\d+$", "", p): p for p in plots}
    last["noise"] = next((p for p in plots if p.startswith("noise")), None)  # the spectral plot
    out, ctl, taken = [], [], False
    for line in body.splitlines():
        if line.startswith("+") and taken:
            ctl[-1] += " " + line[1:].strip()
            continue
        m = re.match(r"^\s*\.meas(?:ure)?\s+(\w+)\s+(.*)$", line, re.I)
        taken = bool(m and last.get(m.group(1).lower()))
        if taken:
            ctl += [f"setplot {last[m.group(1).lower()]}", f"meas {m.group(1)} {m.group(2)}"]
        else:
            out.append(line)
    extra = []

    def constant(m):  # {expression} of netlist parameters: the control language reads it through .csparam
        extra.append(f".csparam iicm{len(extra)}={{{m.group(1) or m.group(2)}}}")
        return f"$&iicm{len(extra) - 1}"
    for i, c in enumerate(ctl):
        p = re.match(r"^meas\s+\w+\s+(\S+)\s+param\s*=\s*(.*)$", c, re.I)
        if p:
            ctl[i] = f"let {p.group(1)} = {p.group(2).strip().strip(chr(34) + chr(39) + '{}')}\nprint {p.group(1)}"
        else:
            ctl[i] = re.sub(r"\{([^{}]+)\}|'([^']+)'", constant, c)
    return "\n".join(out + extra), ctl


def t_ngspice_run(a):
    text = a.get("netlist_text")
    if text:
        path = apath(a.get("netlist") or "mcp_sim.spice")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").write(text if text.endswith("\n") else text + "\n")
    else:
        path = need_file(apath(a.get("netlist")), "netlist")
    folder = os.path.dirname(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    log = apath(a.get("log")) or os.path.join(folder, stem + ".log")
    src = open(path, errors="replace").read()
    has_control = re.search(r"^\s*\.control\b", src, re.M | re.I) is not None
    want_raw = a.get("raw", True)
    raw, plots = None, []
    run_path = path
    if not has_control and want_raw:
        # wrap the analyses in a .control block: .meas results still print and every plot
        # (op, dc, ac, tran, noise, ...) goes into one raw file. Plain `ngspice -b -r` refuses
        # .meas, and without -r batch mode aborts analyses that save nothing.
        raw = apath(want_raw) if isinstance(want_raw, str) else os.path.join(folder, stem + ".raw")
        counts, plots = {}, []
        for m in re.finditer(r"^\s*\.(op|dc|ac|tran|noise|tf|sens|pz|sp|disto)\b", src, re.M | re.I):
            kind = m.group(1).lower()
            counts[kind] = counts.get(kind, 0) + 1
            plots.append(f"{kind}{counts[kind]}")
            if kind == "noise":
                counts[kind] += 1
                plots.append(f"noise{counts[kind]}")
        body = re.sub(r"^\s*\.end\s*$", "", src, flags=re.M | re.I).rstrip()
        ctl = [".control", "set filetype=binary", "run"]
        if len({re.sub(r"\d+$", "", p) for p in plots}) > 1:
            body, commands = meas_commands(body, plots)
            ctl += commands
        for k, pl in enumerate(plots):
            ctl += [f"setplot {pl}", f"write {raw}"] + (["set appendwrite"] if k == 0 else [])
        if not plots:
            ctl += [f"write {raw}"]
        ctl += ["quit", ".endc", ".end"]
        run_path = os.path.join(folder, f".{stem}_mcp.spice")
        open(run_path, "w").write(body + "\n" + "\n".join(ctl) + "\n")
        if os.path.exists(raw):
            os.remove(raw)
    t0 = time.time()
    if os.path.exists(log):
        os.remove(log)
    # the wrapper runs interactively (no -b): -b would also run every analysis once more in batch
    # mode before the .control block, failing those that save no vector
    mode_flag = ["-b"] if run_path == path else []
    code, so, se = sh(["ngspice"] + mode_flag + ["-o", log, run_path], timeout=int(a.get("timeout_s") or 600),
                      cwd=folder, env={"DISPLAY": ""})
    if run_path != path and not a.get("keep_wrapper"):
        os.remove(run_path)
    dt = time.time() - t0
    logtxt = open(log, errors="replace").read() if os.path.isfile(log) else ""
    alltxt = logtxt + "\n" + so + "\n" + se
    meas, failed, errors, warnings = parse_ngspice_log(alltxt)
    made = [f for f in new_files(folder, t0, ("*.raw", "*.txt", "*.csv", "*.dat", "*.out", "*.png", "*.svg"))
            if os.path.abspath(f) != os.path.abspath(log)]
    r = [f"ngspice exit {code} in {dt:.1f} s   netlist: {path}   log: {log}",
         f"mode: {'own .control block' if has_control else ('analyses wrapped in a .control block' if raw else 'plain batch')}" + (f", raw file {raw} (plots: {', '.join(plots) or 'current'})" if raw else "")]
    if errors:
        r.append(f"errors ({len(errors)}):\n  " + "\n  ".join(list(dict.fromkeys(errors))[:25]))
    if warnings:
        r.append(f"warnings: {len(warnings)} (first: {warnings[0][:160]})")
    if failed:
        r.append("failed measurements:\n  " + "\n  ".join(failed[:30]))
    if meas:
        r.append("measurements:\n" + "\n".join(f"  {k} = {v:.6g}" for k, v in list(meas.items())[:200]))
    declared = re.findall(r"^\s*\.meas\w*\s+\w+\s+([A-Za-z_][\w.]*)", src, re.M | re.I)
    lowm = {k.lower() for k in meas}
    silent = [n for n in declared if n.lower() not in lowm and not any(n in f for f in failed)]
    if silent:
        r.append("declared .meas with no printed result (failed silently: check the trigger "
                 "levels, analysis range and vector names): " + ", ".join(silent[:40]))
    if made:
        r.append("files written:\n  " + "\n  ".join(made[:40]))
    r.append(f"--- log tail ---\n{tail(alltxt, int(a.get('tail_lines') or 40))}")
    bad = code != 0 or bool(errors and not meas and not made)
    return {"text": "\n".join(r), "is_error": bad, "metrics": meas, "log": log, "raw": raw,
            "failed": failed + [f"{n}: no result" for n in silent], "errors": errors}


# ---------------------------------------------------------------- waveform files

def read_raw(path):
    """ngspice / Xyce raw file (binary or ascii, real or complex, several plots)."""
    import numpy as np
    data = open(path, "rb").read()
    plots, pos = [], 0
    while pos < len(data):
        hdr = {}
        names = []
        while pos < len(data):
            end = data.find(b"\n", pos)
            if end < 0:
                end = len(data)
            line = data[pos:end].decode("latin-1").rstrip("\r")
            pos = end + 1
            if not line.strip():
                continue
            key, _, val = line.partition(":")
            k = key.strip().lower()
            if k == "variables":
                n = int(hdr["no. variables"])
                for _ in range(n):
                    end = data.find(b"\n", pos)
                    parts = data[pos:end].decode("latin-1").split()
                    pos = end + 1
                    names.append((parts[1], parts[2] if len(parts) > 2 else ""))
                continue
            if k in ("binary", "values"):
                hdr["_fmt"] = k
                break
            hdr[k] = val.strip()
        if "_fmt" not in hdr:
            break
        nv, npnt = int(hdr["no. variables"]), int(hdr["no. points"])
        cplx = "complex" in hdr.get("flags", "").lower()
        if hdr["_fmt"] == "binary":
            dt = np.complex128 if cplx else np.float64
            cnt = nv * npnt
            arr = np.frombuffer(data, dtype=dt, count=cnt, offset=pos).reshape(npnt, nv)
            pos += cnt * np.dtype(dt).itemsize
        else:
            vals = []
            tokens = data[pos:].decode("latin-1").split()
            ti, rows = 0, []
            for _ in range(npnt):
                ti += 1  # point index
                row = []
                for _v in range(nv):
                    t = tokens[ti]
                    ti += 1
                    if cplx:
                        re_, im_ = t.split(",")
                        row.append(complex(float(re_), float(im_)))
                    else:
                        row.append(float(t))
                rows.append(row)
            arr = np.array(rows, dtype=np.complex128 if cplx else np.float64).reshape(npnt, nv)
            consumed = " ".join(tokens[:ti])
            pos = len(data)  # ascii: assume last plot
            del vals, consumed
        plots.append({"name": hdr.get("plotname", ""), "title": hdr.get("title", ""),
                      "complex": cplx, "vars": names,
                      "data": {n.lower(): arr[:, i] for i, (n, _) in enumerate(names)},
                      "order": [n for n, _ in names]})
    if not plots:
        raise Fail(f"no plots found in raw file {path}")
    return plots


def read_vcd(path, wanted=None):
    import numpy as np
    ids, scope, tnow = {}, [], 0
    changes = {}
    with open(path, errors="replace") as f:
        in_defs = True
        for line in f:
            s = line.strip()
            if not s:
                continue
            if in_defs:
                if s.startswith("$scope"):
                    scope.append(s.split()[2])
                elif s.startswith("$upscope"):
                    scope and scope.pop()
                elif s.startswith("$var"):
                    p = s.split()
                    width, code, name = int(p[2]), p[3], p[4]
                    full = ".".join(scope + [name])
                    ids.setdefault(code, []).append((full, width))
                elif s.startswith("$enddefinitions"):
                    in_defs = False
                continue
            if s[0] == "#":
                tnow = int(s[1:])
            elif s[0] in "01xXzZ" and len(s) > 1 and s[1:] in ids:
                v = s[0]
                changes.setdefault(s[1:], []).append((tnow, float(v) if v in "01" else float("nan")))
            elif s[0] in "bBrR":
                val, code = s[1:].split()
                if code in ids:
                    try:
                        num = float(int(val, 2)) if s[0] in "bB" else float(val)
                    except ValueError:
                        num = float("nan")
                    changes.setdefault(code, []).append((tnow, num))
    sigs = {}
    for code, lst in ids.items():
        ch = changes.get(code, [])
        for full, width in lst:
            sigs[full.lower()] = {"name": full, "width": width, "changes": ch}
    return sigs, tnow


def read_table(path):
    import numpy as np
    lines = [l for l in open(path, errors="replace").read().splitlines() if l.strip() and not l.lstrip().startswith(("#", "*"))]
    if not lines:
        raise Fail(f"empty table: {path}")
    sep = "," if "," in lines[0] else None
    first = [x.strip() for x in (lines[0].split(sep) if sep else lines[0].split())]

    def isnum(x):
        try:
            float(x)
            return True
        except ValueError:
            return False
    header = None if all(isnum(x) for x in first) else first
    rows = [[float(x) for x in (l.split(sep) if sep else l.split())] for l in (lines[1:] if header else lines)]
    arr = np.array(rows)
    n = arr.shape[1]
    cols = {}
    if header:
        names = header
    else:
        names = [f"col{i}" for i in range(n)]
    # wrdata style: x y x y ... with identical x columns
    pairs = (not header and n >= 2 and n % 2 == 0 and all(np.allclose(arr[:, 0], arr[:, i]) for i in range(2, n, 2)))
    if pairs:
        x = arr[:, 0]
        for k, i in enumerate(range(1, n, 2)):
            cols[f"y{k + 1}"] = arr[:, i]
        return "x", x, cols
    if header and n >= 2 and n % 2 == 0 and all(np.allclose(arr[:, 0], arr[:, i]) for i in range(2, n, 2)):
        for i in range(1, n, 2):
            cols[names[i]] = arr[:, i]
        return names[0], arr[:, 0], cols
    for i in range(1, n):
        cols[names[i]] = arr[:, i]
    return names[0], arr[:, 0], cols


EXPR_RE = re.compile(r"^\s*(db|mag|abs|ph|phase|real|re|imag|im|deriv)\s*\((.*)\)\s*$", re.I)


def resolve_vec(name, data):
    k = name.strip().lower()
    if k in data:
        return data[k]
    for cand in (f"v({k})", f"i({k})", k.replace("v(", "").rstrip(")"), f"{k}#branch"):
        if cand in data:
            return data[cand]
    hits = [n for n in data if n.endswith("." + k) or n.endswith("/" + k) or n.endswith(f"({k})")]
    if len(hits) == 1:
        return data[hits[0]]
    raise Fail(f"no vector '{name}'. Available: {', '.join(list(data)[:80])}")


def eval_sig(spec, data, x):
    import numpy as np
    m = EXPR_RE.match(spec)
    if m:
        fn, inner = m.group(1).lower(), m.group(2)
        v = eval_sig(inner, data, x)
        if fn == "db":
            return 20 * np.log10(np.maximum(np.abs(v), 1e-300))
        if fn in ("mag", "abs"):
            return np.abs(v)
        if fn in ("ph", "phase"):
            return np.degrees(np.unwrap(np.angle(v)))
        if fn in ("real", "re"):
            return np.real(v)
        if fn in ("imag", "im"):
            return np.imag(v)
        if fn == "deriv":
            return np.gradient(np.real(v), np.real(x))
    depth = 0
    for i in range(len(spec) - 1, 0, -1):  # binary minus / plus at top level
        c = spec[i]
        if c == ")":
            depth += 1
        elif c == "(":
            depth -= 1
        elif c in "-+" and depth == 0 and spec[i - 1] not in "eE(":
            l, r = eval_sig(spec[:i], data, x), eval_sig(spec[i + 1:], data, x)
            return l - r if c == "-" else l + r
    return resolve_vec(spec, data)


def t_plot_waveforms(a):
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    path = need_file(apath(a.get("file")), "waveform file")
    ext = os.path.splitext(path)[1].lower()
    sigs = as_list(a.get("signals")) if not isinstance(a.get("signals"), list) else a.get("signals")
    info = []
    series = []  # (label, x, y, step)
    xlabel, xlog = "", False
    if ext == ".vcd":
        vcd, tend = read_vcd(path)
        if a.get("list_only") or not sigs:
            names = sorted(v["name"] + (f"[{v['width']}]" if v["width"] > 1 else "") for v in vcd.values())
            return {"text": f"{len(names)} signals in {path} (end time {tend}):\n" + "\n".join(names[:400])}
        for s in sigs:
            k = s.lower()
            hit = vcd.get(k) or next((v for n, v in vcd.items() if n.endswith("." + k)), None)
            if not hit:
                raise Fail(f"no signal '{s}' in VCD")
            ch = hit["changes"] or [(0, float("nan"))]
            xs = [c[0] for c in ch] + [tend]
            ys = [c[1] for c in ch] + [ch[-1][1]]
            series.append((hit["name"], np.array(xs, float), np.array(ys, float), True))
        xlabel = "time (VCD units)"
    elif ext == ".raw":
        plots = read_raw(path)
        which = a.get("plot")
        if a.get("list_only") or not sigs:
            out = []
            for i, p in enumerate(plots):
                out.append(f"[{i}] {p['name']} ({len(p['data'][p['order'][0].lower()])} points, "
                           f"{'complex' if p['complex'] else 'real'}): " + " ".join(p["order"][:300]))
            return {"text": f"{path}\n" + "\n".join(out)}
        if which is None:
            p = plots[-1]
        elif str(which).isdigit():
            p = plots[int(which)]
        else:
            p = next((q for q in plots if str(which).lower() in q["name"].lower()), None)
            if not p:
                raise Fail(f"no plot '{which}'; plots: {[q['name'] for q in plots]}")
        x = p["data"][p["order"][0].lower()]
        xlabel = p["order"][0]
        if p["complex"]:
            x = np.real(x)
            xlog = True
        for s in sigs:
            y = eval_sig(s, p["data"], x)
            if np.iscomplexobj(y):
                y = np.abs(y) if not p["complex"] else 20 * np.log10(np.maximum(np.abs(y), 1e-300))
                s = s if not p["complex"] else f"db({s})"
            series.append((s, np.real(x), np.real(y), False))
        info.append(f"plot: {p['name']}")
    else:
        xname, x, cols = read_table(path)
        if a.get("list_only") or not sigs:
            return {"text": f"{path}: x column '{xname}', columns: {', '.join(cols)}"}
        for s in sigs:
            series.append((s, x, eval_sig(s, cols, x), False))
        xlabel = xname
    if a.get("xlog") is not None:
        xlog = bool(a.get("xlog"))
    panels = bool(a.get("subplots")) and len(series) > 1
    n = len(series) if panels else 1
    fig, axes = plt.subplots(n, 1, figsize=(float(a.get("width_in") or 9), (2.2 * n + 1) if panels else float(a.get("height_in") or 5)),
                             sharex=True, squeeze=False)
    xs = a.get("xscale")
    for i, (lab, x, y, step) in enumerate(series):
        ax = axes[i if panels else 0][0]
        xx = x * float(xs) if xs else x
        if step:
            ax.step(xx, y, where="post", label=lab)
        else:
            ax.plot(xx, y, label=lab, lw=1.3)
        ax.grid(True, which="both", alpha=0.3)
        if xlog:
            ax.set_xscale("log")
        if panels:
            ax.set_ylabel(lab, fontsize=8)
        mask = np.isfinite(y)
        if mask.any():
            info.append(f"{lab}: min {np.nanmin(y):.5g}, max {np.nanmax(y):.5g}, first {y[mask][0]:.5g}, last {y[mask][-1]:.5g}")
    for row in axes:
        if a.get("xlim"):
            row[0].set_xlim(*[float(v) for v in a["xlim"]])
        if a.get("ylim") and not panels:
            row[0].set_ylim(*[float(v) for v in a["ylim"]])
    if not panels:
        axes[0][0].legend(fontsize=8)
        if a.get("ylabel"):
            axes[0][0].set_ylabel(a["ylabel"])
    axes[-1][0].set_xlabel(a.get("xlabel") or xlabel)
    fig.suptitle(a.get("title") or os.path.basename(path), fontsize=10)
    fig.tight_layout()
    out = apath(a.get("output")) or os.path.splitext(path)[0] + "_plot.png"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    fig.savefig(out, dpi=int(a.get("dpi") or 130))
    plt.close(fig)
    res = {"text": f"wrote {out}\n" + "\n".join(info)}
    img = image_entry(out, int(a.get("max_width") or 1400))
    if img:
        res["images"] = [img]
    return res


# ---------------------------------------------------------------- magic

def magicrc():
    rc = os.environ.get("MAGICRC") or ""
    if not os.path.isfile(rc):
        name, path = pdk()
        rc = os.path.join(path, "libs.tech", "magic", f"{name}.magicrc")
    if not os.path.isfile(rc):
        raise Fail(f"no magic rcfile for PDK {pdk()[0]}: magic needs sky130A, gf180mcuD or ihp-sg13*")
    return rc


def magic_load_tcl(layout, cell):
    """Tcl lines that load a .mag cell or a GDS (reading it first)."""
    ext = layout.lower()
    d = os.path.dirname(layout)
    stem = os.path.basename(layout).split(".")[0]
    if ext.endswith((".gds", ".gds2", ".gdsii", ".gds.gz")):
        lines = ["gds noduplicates true", "gds readonly true", f"gds read {{{layout}}}"]
        lines.append(f"load {{{cell or stem}}} -silent" if cell else
                     "set _tops [cellname list top]; load [lindex $_tops 0] -silent")
        return lines, d
    if ext.endswith(".mag"):
        return [f"addpath {{{d}}}", f"load {{{cell or stem}}} -silent"], d
    raise Fail("layout must be a .mag or .gds file")


def run_magic(tcl, cwd, timeout):
    with tempfile.NamedTemporaryFile("w", suffix=".tcl", delete=False, dir="/tmp") as f:
        f.write(tcl + "\nquit -noprompt\n")
        script = f.name
    try:
        return sh(["magic", "-dnull", "-noconsole", "-rcfile", magicrc(), script], timeout=timeout, cwd=cwd)
    finally:
        os.remove(script)


def t_magic_drc(a):
    layout = need_file(apath(a.get("layout")), "layout")
    cell = a.get("cell")
    load, d = magic_load_tcl(layout, cell)
    style = a.get("style") or "drc(full)"
    nbox = int(a.get("max_boxes") or 5)
    tcl = load + [
        "select top cell", "expand", "drc euclidean on", f"drc style {style}", "drc check", "drc catchup",
        "set _s [expr {[cif scale out] * 1.0}]",
        "puts \"@@CELL [cellname list self]\"",
        "puts \"@@BBOX [lmap v [box values] {format %.3f [expr {$v * $_s}]}]\"",
        "puts \"@@TOTAL [drc list count total]\"",
        "foreach {why boxes} [drc listall why] {",
        "  puts \"@@RULE [llength $boxes]\\t$why\"",
        f"  foreach b [lrange $boxes 0 {nbox - 1}] {{ puts \"@@BOX [lmap v $b {{format %.3f [expr {{$v * $_s}}]}}]\" }}",
        "}",
    ]
    code, so, se = run_magic("\n".join(tcl), d, int(a.get("timeout_s") or 600))
    total, rules, cellname, bbox = None, [], "", ""
    for line in so.splitlines():
        if line.startswith("@@TOTAL"):
            total = int(line.split()[1])
        elif line.startswith("@@CELL"):
            cellname = line[7:].strip()
        elif line.startswith("@@BBOX"):
            bbox = line[7:].strip()
        elif line.startswith("@@RULE"):
            cnt, why = line[7:].split("\t", 1)
            rules.append([int(cnt), why.strip(), []])
        elif line.startswith("@@BOX") and rules:
            rules[-1][2].append(line[6:].strip())
    if total is None:
        raise Fail(f"magic DRC produced no result (exit {code}).\n{tail(so + se, 40)}")
    rules.sort(key=lambda r: -r[0])
    r = [f"magic DRC ({style}) of {cellname} in {layout}: {total} error(s)  [PDK {pdk()[0]}]",
         f"cell bbox (um): {bbox}"]
    for cnt, why, boxes in rules[:int(a.get('max_rules') or 60)]:
        r.append(f"{cnt:6d}  {why}")
        for b in boxes:
            r.append(f"          at {b} (x1 y1 x2 y2, um)")
    if a.get("report"):
        rep = apath(a["report"])
        open(rep, "w").write("\n".join(r) + "\n")
        r.append(f"report written to {rep}")
    return {"text": "\n".join(r), "is_error": False}


def spice_summary(path):
    text = open(path, errors="replace").read()
    models, nets = {}, set()
    joined = re.sub(r"\n\+", " ", text)
    for line in joined.splitlines():
        s = line.strip()
        if not s or s[0] in "*.+":
            continue
        p = s.split()
        k = p[0][0].upper()
        if k == "X":
            mdl = next((t for t in reversed(p[1:]) if "=" not in t), "?")
            models[mdl] = models.get(mdl, 0) + 1
            nets.update(t for t in p[1:-1] if "=" not in t)
        elif k in "RCLMDQ":
            models[k] = models.get(k, 0) + 1
    subs = re.findall(r"^\.subckt\s+(\S+)(.*)$", text, re.M | re.I)
    lines = [f"{path}: {len(text.splitlines())} lines"]
    for name, ports in subs[:10]:
        lines.append(f"  .subckt {name} ports: {' '.join(t for t in ports.split() if '=' not in t)}")
    lines.append("  elements: " + ", ".join(f"{k}={v}" for k, v in sorted(models.items(), key=lambda t: -t[1])[:30]))
    return "\n".join(lines)


def t_magic_extract(a):
    layout = need_file(apath(a.get("layout")), "layout")
    cell = a.get("cell")
    mode = (a.get("mode") or "lvs").lower()
    load, d = magic_load_tcl(layout, cell)
    stem = cell or os.path.basename(layout).split(".")[0]
    suffix = {"lvs": "_ext", "pex": "_pex", "rcx": "_rcx"}.get(mode)
    if not suffix:
        raise Fail("mode must be lvs (devices only), pex (devices + C) or rcx (devices + R + C)")
    out = apath(a.get("output")) or os.path.join(d, stem + suffix + ".spice")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    work = os.path.join(os.path.dirname(out), f".mcp_extract_{stem}_{mode}")
    os.makedirs(work, exist_ok=True)
    tcl = list(load) + ["select top cell"]
    if mode == "rcx":
        tcl += ["set _c [cellname list self]", "flatten ${_c}_flat", "load ${_c}_flat", "select top cell",
                f"cd {{{work}}}", "extract do local", "extract all", "ext2sim labels on", "ext2sim",
                f"extresist tolerance {a.get('rthresh') or 10}", "extresist all",
                "ext2spice lvs", "ext2spice cthresh 0", "ext2spice extresist on", f"ext2spice -o {{{out}}}"]
    else:
        tcl += [f"extract path {{{work}}}", "extract all", "ext2spice lvs"]
        if mode == "pex":
            tcl += [f"ext2spice cthresh {a.get('cthresh') or 0}"]
        tcl += [f"ext2spice -p {{{work}}} -o {{{out}}}"]
    if os.path.exists(out):
        os.remove(out)
    code, so, se = run_magic("\n".join(tcl), d, int(a.get("timeout_s") or 900))
    if not os.path.isfile(out):
        raise Fail(f"magic wrote no netlist (exit {code}).\n{tail(so + se, 40)}")
    warn = [l for l in (so + se).splitlines() if re.search(r"warning|error|unknown|not found", l, re.I)]
    r = [f"magic extraction ({mode}) of {stem} -> {out}", f"intermediate files: {work}", spice_summary(out)]
    if warn:
        r.append(f"messages ({len(warn)}):\n  " + "\n  ".join(warn[:25]))
    return {"text": "\n".join(r)}


# ---------------------------------------------------------------- netgen

def t_netgen_lvs(a):
    lay = need_file(apath(a.get("layout_netlist")), "layout netlist")
    sch = need_file(apath(a.get("schematic_netlist")), "schematic netlist")
    lc = a.get("layout_cell") or os.path.splitext(os.path.basename(lay))[0].replace("_ext", "")
    sc = a.get("schematic_cell") or lc
    name, path = pdk()
    setup = apath(a.get("setup")) if a.get("setup") else (os.environ.get("NETGEN_SETUP") or os.path.join(path, "libs.tech", "netgen", f"{name}_setup.tcl"))
    if not os.path.isfile(setup):
        setup = os.path.join(path, "libs.tech", "netgen", "setup.tcl")
    need_file(setup, "netgen setup file")
    rep = apath(a.get("report")) or os.path.join(os.path.dirname(lay), f"lvs_{lc}.rpt")
    cmd = ["netgen", "-batch", "lvs", f"{lay} {lc}", f"{sch} {sc}", setup, rep]
    if a.get("json", True):
        cmd.append("-json")  # also writes <report>.json
    code, so, se = sh(cmd, timeout=int(a.get("timeout_s") or 600), cwd=os.path.dirname(rep))
    out = so + se
    report = open(rep, errors="replace").read() if os.path.isfile(rep) else ""
    finals = [l.strip() for l in (out + "\n" + report).splitlines() if "Final result" in l or "Circuits match" in l
              or "do not match" in l or "Netlists do not match" in l]
    match = any("match uniquely" in l for l in finals) or ("Circuits match uniquely" in report)
    uniq_only = any("match uniquely with port errors" in l.lower() for l in finals)
    keyl = []
    for l in report.splitlines():
        s = l.strip()
        if re.search(r"^(Number of devices|Number of nets|Cell pin lists|Device classes|Top level cell failed|"
                     r"Mismatch|Property errors|.*has no matching|.*are equivalent\.|.*NOT equivalent|"
                     r"Cells have no pins|.*pin.*mismatch)", s, re.I):
            keyl.append(s)
    r = [f"netgen LVS  layout: {lay} ({lc})  vs  schematic: {sch} ({sc})",
         f"setup: {setup}", f"report: {rep}",
         "RESULT: " + ("MATCH" if match and not uniq_only else "MISMATCH or errors"),
         "final lines:\n  " + "\n  ".join(dict.fromkeys(finals)) if finals else "no 'Final result' line: see report/log"]
    if keyl:
        r.append("summary lines:\n  " + "\n  ".join(list(dict.fromkeys(keyl))[:60]))
    if not match:
        # mismatch details: the device / net tables around 'mismatch'
        idx = [i for i, l in enumerate(report.splitlines()) if re.search(r"mismatch|no matching|illegal", l, re.I)]
        lines = report.splitlines()
        snip = []
        for i in idx[:6]:
            snip += lines[max(0, i - 3): i + 12] + ["..."]
        if snip:
            r.append("mismatch context:\n" + clip("\n".join(snip), 9000))
    return {"text": "\n".join(r), "is_error": not match}


UNITS = {"f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "meg": 1e6, "g": 1e9, "a": 1e-18}


def spice_num(t):
    t = t.strip().lower()
    m = re.match(r"^([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)(meg|[fpnumkga])?", t)
    if not m:
        raise ValueError(t)
    return float(m.group(1)) * UNITS.get(m.group(2) or "", 1.0)


def t_parasitic_report(a):
    """Per-net parasitic C (to ground and coupling) and R from a magic pex/rcx netlist, with a
    symmetry check of matched net pairs: the quickest objective test of a 'symmetric' layout."""
    path = need_file(apath(a.get("netlist")), "netlist")
    text = re.sub(r"\n\+", " ", open(path, errors="replace").read())
    grounds = {g.lower() for g in as_list(a.get("ground_nets") or "0 gnd vss vgnd vsubs sub substrate")}

    def base(n):
        n = n.lower()
        n = re.sub(r"\.[nt]\d+$", "", n)    # extresist sub-nodes: net.n12, net.t3
        n = re.sub(r"#\d+$", "", n)
        n = re.sub(r"\.(\$\d+|p\d+)\.\w+$", "", n)    # kpex RC sub-nodes: net.$12.metal1, net.p0.nsd
        return n
    cg, cc, rr, nres = {}, {}, {}, 0
    for line in text.splitlines():
        p = line.split()
        if len(p) < 4 or p[0][0] not in "CcRr" or p[0].lower().startswith(("cell", "res")):
            continue
        try:
            val = spice_num(p[3])
        except ValueError:
            continue
        n1, n2 = base(p[1]), base(p[2])
        if p[0][0] in "Cc":
            if n1 == n2:
                continue
            if n2 in grounds or n1 in grounds:
                net = n1 if n2 in grounds else n2
                cg[net] = cg.get(net, 0) + val
            else:
                cc[(min(n1, n2), max(n1, n2))] = cc.get((min(n1, n2), max(n1, n2)), 0) + val
        else:
            nres += 1
            if n1 == n2:
                cnt, mx = rr.get(n1, (0, 0.0))
                rr[n1] = (cnt + 1, max(mx, val))
    tot = dict(cg)
    for (x, y), v in cc.items():
        tot[x] = tot.get(x, 0) + v
        tot[y] = tot.get(y, 0) + v
    if not tot:
        raise Fail(f"{path} contains no parasitic capacitors, so there is nothing to compare: give the netlist of "
                   "magic_extract mode=pex or rcx, or of kpex_extract.")
    missing = sorted({n for pr in a.get("pairs") or [] for n in pr if base(n) not in tot})
    if missing:
        raise Fail(f"no capacitance on net(s) {', '.join(missing)} in {path}: wrong name? Nets: "
                   + ", ".join(sorted(tot, key=lambda n: -tot[n])[:40]))
    top = int(a.get("top") or 25)
    r = [f"parasitics in {path}: {len(cg)} nets with C to ground, {len(cc)} coupling pairs, {nres} resistors",
         f"[total C per net, fF] (ground + all coupling; top {top})"]
    for n, v in sorted(tot.items(), key=lambda t: -t[1])[:top]:
        r.append(f"  {n:24s} {v * 1e15:9.3f}   (to ground {cg.get(n, 0) * 1e15:.3f})")
    r.append(f"[largest coupling caps, fF]")
    for (x, y), v in sorted(cc.items(), key=lambda t: -t[1])[:int(a.get("top_coupling") or 15)]:
        r.append(f"  {x} <-> {y}: {v * 1e15:.3f}")
    if rr:
        r.append("[wiring resistors inside a net (extresist): count, largest segment in ohm; top 10 by largest]")
        for n, (cnt, mx) in sorted(rr.items(), key=lambda t: -t[1][1])[:10]:
            r.append(f"  {n}: {cnt} segments, max {mx:.1f}")
    pairs = a.get("pairs") or []
    tol = float(a.get("tolerance_pct") or 5)
    bad = []
    if pairs:
        r.append(f"[matched pairs: total C, coupling to each other, mismatch (limit {tol:g} %)]")
        for pr in pairs:
            x, y = base(pr[0]), base(pr[1])
            cx, cy = tot.get(x, 0), tot.get(y, 0)
            mis = abs(cx - cy) / max((cx + cy) / 2, 1e-30) * 100
            flag = "OK" if mis <= tol else "ASYMMETRIC"
            if flag != "OK":
                bad.append(f"{x}/{y}")
            r.append(f"  {x} {cx * 1e15:.3f} fF  vs  {y} {cy * 1e15:.3f} fF  -> {mis:.1f} %  {flag}")
            # what makes the difference: other nets coupling unequally to the two
            diffs = []
            others = {k for pair in cc for k in pair} - {x, y}
            for o in others:
                vx = cc.get((min(x, o), max(x, o)), 0)
                vy = cc.get((min(y, o), max(y, o)), 0)
                if abs(vx - vy) > 0:
                    diffs.append((abs(vx - vy), o, vx, vy))
            for d_, o, vx, vy in sorted(diffs, reverse=True)[:4]:
                r.append(f"      coupling to {o}: {vx * 1e15:.3f} vs {vy * 1e15:.3f} fF")
    if bad:
        r.append("VERDICT: asymmetric pairs: " + ", ".join(bad))
    elif pairs:
        r.append("VERDICT: all listed pairs within tolerance")
    return {"text": "\n".join(r)}


# ---------------------------------------------------------------- KLayout

def lyp_file():
    name, path = pdk()
    hits = sorted(glob.glob(os.path.join(path, "libs.tech", "klayout", "tech", "*.lyp")))
    return hits[0] if hits else None


def lyp_names(lyp):
    names = {}
    if not lyp or not os.path.isfile(lyp):
        return names
    try:
        root = ET.parse(lyp).getroot()
        for p in root.iter("properties"):
            src, nm = p.findtext("source") or "", p.findtext("name") or ""
            m = re.search(r"(\d+)/(\d+)", src)
            if m and not nm:  # gf180mcu.lyp leaves <name> empty and writes "metal1 34/0@1" as the source
                nm = src[:m.start()].strip()
            if m and nm:
                names.setdefault((int(m.group(1)), int(m.group(2))), nm)
    except Exception:
        pass
    return names


def mag_to_gds(layout, cell):
    """KLayout cannot read .mag: write a GDS with magic first."""
    load, d = magic_load_tcl(layout, cell)
    out = os.path.join(tempfile.mkdtemp(prefix="iic_mag2gds_"), (cell or os.path.basename(layout).split(".")[0]) + ".gds")
    code, so, se = run_magic("\n".join(load + [f"gds write {{{out}}}"]), d, 600)
    if not os.path.isfile(out):
        raise Fail(f"magic could not write GDS (exit {code}).\n{tail(so + se, 30)}")
    return out


def open_layout(a):
    import klayout.db as db
    path = need_file(apath(a.get("layout")), "layout")
    if path.lower().endswith(".mag"):
        path = mag_to_gds(path, a.get("cell"))
    ly = db.Layout()
    ly.read(path)
    cellname = a.get("cell")
    if cellname:
        c = ly.cell(cellname)
        if c is None:
            raise Fail(f"no cell {cellname}; top cells: {[t.name for t in ly.top_cells()]}")
    else:
        tops = ly.top_cells()
        if not tops:
            raise Fail("layout has no cells")
        c = max(tops, key=lambda t: t.bbox().area())
    return path, ly, c


def t_layout_info(a):
    path, ly, c = open_layout(a)
    names = lyp_names(apath(a.get("lyp")) if a.get("lyp") else lyp_file())
    bb = c.dbbox()
    r = [f"{path}", f"dbu: {ly.dbu} um   top cells: {', '.join(t.name for t in ly.top_cells())}",
         f"cell {c.name}: bbox ({bb.left:.3f}, {bb.bottom:.3f}) - ({bb.right:.3f}, {bb.top:.3f}) um, "
         f"{bb.width():.3f} x {bb.height():.3f} um = {bb.width() * bb.height():.1f} um^2"]
    kids = {}
    for inst in c.each_inst():
        n = inst.cell.name
        kids[n] = kids.get(n, 0) + (inst.size() if inst.is_regular_array() else 1)
    if kids:
        r.append("child instances: " + ", ".join(f"{k} x{v}" for k, v in sorted(kids.items(), key=lambda t: -t[1])[:60]))
    r.append(f"cells in hierarchy: {len(list(c.called_cells())) + 1}")
    r.append("layers (layer/datatype name: shapes in hierarchy):")
    labels, hier = [], bool(a.get("hier_labels"))
    maxl = int(a.get("max_labels") or 150)

    def lname(info):
        return names.get((info.layer, info.datatype), info.name or "").split(" - ")[0]
    for li in ly.layer_indexes():
        info = ly.get_info(li)
        cnt = 0
        it = c.begin_shapes_rec(li)
        while not it.at_end():
            sh_ = it.shape()
            if sh_.is_text() and len(labels) < maxl and (hier or it.path() == []):
                t = sh_.text.transformed(it.trans())
                labels.append(f"{t.string} @ ({t.x * ly.dbu:.3f}, {t.y * ly.dbu:.3f}) on {info.layer}/{info.datatype} {lname(info)}")
            cnt += 1
            it.next()
        if cnt:
            r.append(f"  {info.layer}/{info.datatype} {lname(info)}: {cnt}")
    if labels:
        r.append(f"{'all' if hier else 'top-level'} labels ({len(labels)} shown):\n  " + "\n  ".join(labels))
    return {"text": "\n".join(r)}


def t_layout_render(a):
    import klayout.lay as lay
    path, ly, c = open_layout(a)
    lyp = apath(a.get("lyp")) if a.get("lyp") else lyp_file()
    lv = lay.LayoutView()
    dark = bool(a.get("dark"))
    lv.set_config("background-color", "#000000" if dark else "#ffffff")
    lv.set_config("grid-visible", "false")
    lv.set_config("text-visible", "true" if a.get("labels", True) else "false")
    ci = lv.load_layout(path, True)
    if lyp and os.path.isfile(lyp):
        lv.load_layer_props(lyp)
    cv = lv.cellview(ci)
    cv.cell = cv.layout().cell(c.name)
    lv.max_hier()
    show = [s.lower() for s in as_list(a.get("layers"))]
    hide = [s.lower() for s in as_list(a.get("hide_layers"))]
    if show or hide:
        it = lv.begin_layers()
        while not it.at_end():
            node = it.current()
            key1 = f"{node.source_layer}/{node.source_datatype}"
            nm = (node.name or node.source_name or "").lower()

            def hit(lst):
                return any(s == key1 or (nm and (s == nm or nm.startswith(s + ".") or nm.startswith(s + " ")
                                                 or nm.split(".")[0] == s or nm.split(" ")[0] == s)) for s in lst)
            vis = node.visible
            if show:
                vis = hit(show)
            if hide and hit(hide):
                vis = False
            if not node.has_children():
                node.visible = vis
                lv.set_layer_properties(it, node)
            it.next()
    if a.get("region"):
        import klayout.db as db
        x1, y1, x2, y2 = [float(v) for v in a["region"]]
        lv.zoom_box(db.DBox(x1, y1, x2, y2))
    else:
        lv.zoom_fit()
    w, h = int(a.get("width") or 1400), int(a.get("height") or 0)
    if not h:
        bb = c.dbbox() if not a.get("region") else None
        ratio = (bb.height() / bb.width()) if bb and bb.width() > 0 else 0.75
        if a.get("region"):
            x1, y1, x2, y2 = [float(v) for v in a["region"]]
            ratio = abs(y2 - y1) / max(abs(x2 - x1), 1e-9)
        h = max(200, min(2400, int(w * ratio)))
    out = apath(a.get("output")) or os.path.splitext(apath(a.get("layout")))[0] + "_render.png"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    lv.save_image(out, w, h)
    bb = c.dbbox()
    res = {"text": f"wrote {out} ({w}x{h}) of cell {c.name}, {bb.width():.2f} x {bb.height():.2f} um"
                   f"{' (layers ' + ', '.join(show) + ')' if show else ''}; layer colours from {lyp}"}
    img = image_entry(out, int(a.get("max_width") or 1400))
    if img:
        res["images"] = [img]
    return res


def parse_lyrdb(paths, nsample=3):
    cats, items = {}, {}
    descr = {}
    for p in paths:
        try:
            root = ET.parse(p).getroot()
        except Exception as ex:
            raise Fail(f"cannot parse {p}: {ex}")

        def walk(node, prefix=""):
            for cat in node.findall("category"):
                nm = (cat.findtext("name") or "").strip("'")
                full = prefix + nm
                descr[full] = (cat.findtext("description") or "").strip("'")
                sub = cat.find("categories")
                if sub is not None:
                    walk(sub, full + ".")
        cs = root.find("categories")
        if cs is not None:
            walk(cs)
        its = root.find("items")
        if its is None:
            continue
        for it in its.findall("item"):
            cat = (it.findtext("category") or "").strip("'")
            cell = (it.findtext("cell") or "").strip("'")
            items[cat] = items.get(cat, 0) + 1
            vals = it.find("values")
            if vals is not None and len(cats.setdefault(cat, [])) < nsample:
                v = vals.find("value")
                if v is not None and v.text:
                    cats[cat].append(f"{cell}: {v.text.strip()[:160]}")
    return items, cats, descr


def drc_command(a, gds, cell, rundir, report):
    name, path = pdk()
    fam = pdk_family(name)
    thr = str(a.get("threads") or os.cpu_count() or 4)
    deck = a.get("deck")
    opts = a.get("options") or {}
    if deck:
        deck = apath(deck)
        cmd = ["klayout", "-b", "-r", deck, "-rd", f"input={gds}", "-rd", f"report={report}"]
        if cell:
            cmd += ["-rd", f"topcell={cell}", "-rd", f"top_cell={cell}"]
        for k, v in opts.items():
            cmd += ["-rd", f"{k}={v}"]
        return cmd, rundir
    if fam == "sky130":
        deck = os.path.join(path, "libs.tech", "klayout", "drc", f"{name}_mr.drc")
        base = {"feol": "true", "beol": "true", "offgrid": "true", "seal": "false", "floating_met": "false", "thr": thr}
        base.update({k: str(v) for k, v in opts.items()})
        cmd = ["klayout", "-b", "-r", deck, "-rd", f"input={gds}", "-rd", f"report={report}"]
        if cell:
            cmd += ["-rd", f"top_cell={cell}"]
        for k, v in base.items():
            cmd += ["-rd", f"{k}={v}"]
        return cmd, rundir
    if fam == "gf180":
        deck = os.path.join(path, "libs.tech", "klayout", "tech", "drc", "gf180mcu.drc")
        base = {"variant": name, "threads": thr, "run_mode": "deep"}
        base.update({k: str(v) for k, v in opts.items()})
        cmd = ["klayout", "-b", "-r", deck, "-rd", f"input={gds}", "-rd", f"report={report}"]
        if cell:
            cmd += ["-rd", f"topcell={cell}"]
        for k, v in base.items():
            cmd += ["-rd", f"{k}={v}"]
        return cmd, os.path.dirname(deck)
    if fam == "ihp":
        script = os.path.join(path, "libs.tech", "klayout", "tech", "drc", "run_drc.py")
        cmd = ["python3", script, f"--path={gds}", f"--run_dir={rundir}", f"--mp={thr}"]
        if cell:
            cmd.append(f"--topcell={cell}")
        if a.get("minimum", False):
            cmd.append("--minimum_drc")
        for k, v in opts.items():
            cmd.append(f"--{k}" if v in (True, "true", "") else f"--{k}={v}")
        return cmd, rundir
    raise Fail(f"no KLayout DRC deck known for PDK {name}: pass deck=<file.drc> (and options)")


def t_klayout_drc(a):
    gds = need_file(apath(a.get("layout")), "layout")
    if gds.lower().endswith(".mag"):
        gds = mag_to_gds(gds, a.get("cell"))
    cell = a.get("cell")
    stem = os.path.basename(gds).split(".")[0]
    rundir = apath(a.get("run_dir")) or os.path.join(os.path.dirname(apath(a.get("layout"))), f"drc_klayout_{stem}")
    os.makedirs(rundir, exist_ok=True)
    report = os.path.join(rundir, f"{stem}.lyrdb")
    cmd, cwd = drc_command(a, gds, cell, rundir, report)
    t0 = time.time()
    code, so, se = sh(cmd, timeout=int(a.get("timeout_s") or 1800), cwd=cwd)
    open(os.path.join(rundir, "klayout_drc.log"), "w").write(so + "\n" + se)
    dbs = [f for f in new_files(rundir, t0, ("*.lyrdb",))]
    if not dbs:
        raise Fail(f"KLayout DRC wrote no .lyrdb (exit {code}). Command: {' '.join(shlex.quote(c) for c in cmd)}\n{tail(so + se, 40)}")
    items, samples, descr = parse_lyrdb(dbs, int(a.get("max_boxes") or 3))
    total = sum(items.values())
    r = [f"KLayout DRC of {gds}{' cell ' + cell if cell else ''}  [PDK {pdk()[0]}]: {total} violation(s) in {len(items)} rule(s), {time.time() - t0:.0f} s",
         f"command: {' '.join(shlex.quote(c) for c in cmd)}",
         "report database(s): " + ", ".join(dbs) + "  (open in KLayout: Tools > Marker Browser)"]
    for cat, n in sorted(items.items(), key=lambda t: -t[1])[:int(a.get("max_rules") or 60)]:
        d = descr.get(cat, "")
        r.append(f"{n:6d}  {cat}" + (f"  - {d[:140]}" if d and d != cat else ""))
        for s in samples.get(cat, []):
            r.append(f"          {s}")
    errs = [l for l in (so + se).splitlines() if re.search(r"\bERROR\b|Error:", l)]
    if errs:
        r.append("tool errors:\n  " + "\n  ".join(errs[:15]))
    return {"text": "\n".join(r), "is_error": code != 0 and total == 0}


# ---------------------------------------------------------------- Verilog: lint, simulate, synthesize

def files_arg(a, key="files"):
    out = []
    for f in as_list(a.get(key)):
        hits = sorted(glob.glob(apath(f)))
        if not hits:
            raise Fail(f"no such file: {f}")
        out += hits
    if not out:
        raise Fail(f"'{key}' is empty")
    return out


def std_cell_lib():
    return os.environ.get("STD_CELL_LIBRARY", "")


def gate_models():
    name, path = pdk()
    lib = std_cell_lib()
    d = os.path.join(path, "libs.ref", lib, "verilog")
    fam = pdk_family(name)
    if fam == "sky130":
        return [os.path.join(d, "primitives.v"), os.path.join(d, f"{lib}.v")], ["FUNCTIONAL", "UNIT_DELAY=#1"]
    vs = sorted(glob.glob(os.path.join(d, "*.v")))
    if not vs:
        raise Fail(f"no Verilog models found in {d}")
    return vs, []


def t_verilog_lint(a):
    files = files_arg(a)
    cmd = ["verilator", "--lint-only", "-Wall", "--timing"]
    if a.get("top"):
        cmd += ["--top-module", a["top"]]
    for d in as_list(a.get("include_dirs")):
        cmd.append("-I" + apath(d))
    for d in as_list(a.get("defines")):
        cmd.append("-D" + d)
    for w in as_list(a.get("waive")):
        cmd.append("-Wno-" + w)
    cmd += as_list(a.get("extra_args")) + files
    code, so, se = sh(cmd, timeout=int(a.get("timeout_s") or 300))
    out = so + se
    warns = re.findall(r"^%Warning-(\w+): (.*)$", out, re.M)
    errs = re.findall(r"^%Error(?:-\w+)?: (.*)$", out, re.M)
    kinds = {}
    for k, _ in warns:
        kinds[k] = kinds.get(k, 0) + 1
    r = [f"verilator lint: exit {code}, {len(errs)} error(s), {len(warns)} warning(s)"]
    if kinds:
        r.append("warnings by type: " + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items(), key=lambda t: -t[1])))
    r.append(clip(out.strip(), 15000) or "(clean)")
    return {"text": "\n".join(r), "is_error": code != 0}


def t_verilog_sim(a):
    files = files_arg(a)
    folder = apath(a.get("workdir") or os.path.dirname(files[0]))
    os.makedirs(folder, exist_ok=True)
    top = a.get("top")
    out_vvp = os.path.join(folder, (top or "sim") + ".vvp")
    cmd = ["iverilog", "-g" + (a.get("std") or "2012"), "-o", out_vvp]
    if top:
        cmd += ["-s", top]
    defs = as_list(a.get("defines"))
    extra = []
    if a.get("gate_level"):
        models, mdefs = gate_models()
        extra += models
        defs += mdefs
    for d in as_list(a.get("include_dirs")):
        cmd.append("-I" + apath(d))
    for d in defs:
        cmd.append("-D" + d)
    cmd += as_list(a.get("extra_args")) + extra + files
    t0 = time.time()
    code, so, se = sh(cmd, timeout=int(a.get("timeout_s") or 600), cwd=folder)
    if code != 0:
        return {"text": f"iverilog compile failed (exit {code}):\n" + clip(so + se, 15000), "is_error": True}
    run = ["vvp", "-n", out_vvp] + [p if p.startswith("+") else "+" + p for p in as_list(a.get("plusargs"))]
    code, so2, se2 = sh(run, timeout=int(a.get("timeout_s") or 600), cwd=folder)
    out = so2 + se2
    fails = [l for l in out.splitlines() if re.search(r"\b(FAIL|FAILED|ERROR|MISMATCH|ASSERT)", l)]
    passes = [l for l in out.splitlines() if re.search(r"\b(PASS|PASSED|ALL TESTS)", l, re.I)]
    vcds = new_files(folder, t0, ("*.vcd", "*.fst"))
    r = [f"iverilog + vvp: compile ok ({len(files)} file(s){', gate-level models of ' + std_cell_lib() if a.get('gate_level') else ''}), run exit {code}, {time.time() - t0:.1f} s",
         f"verdict: {'FAIL' if fails or code else ('PASS' if passes else 'no PASS/FAIL line printed')}"]
    if fails:
        r.append("failure lines:\n  " + "\n  ".join(fails[:30]))
    if vcds:
        r.append("waveforms: " + ", ".join(vcds) + "  (plot_waveforms can draw them)")
    if so.strip() or se.strip():
        r.append("compile messages:\n" + clip((so + se).strip(), 4000))
    r.append("--- simulation output (tail) ---\n" + tail(out, int(a.get("tail_lines") or 60)))
    return {"text": "\n".join(r), "is_error": bool(fails) or code != 0}


def liberty_file(a):
    if a.get("liberty"):
        return need_file(apath(a["liberty"]), "liberty")
    name, path = pdk()
    lib = a.get("std_cell_library") or std_cell_lib()
    cands = sorted(glob.glob(os.path.join(path, "libs.ref", lib, "**", "*.lib*"), recursive=True))
    pref = [c for c in cands if re.search(r"(tt_025C_1v80|tt_025C_5v00|tt_025C_3v30|typ_1p20V_25C|typ.*25C|_tt_|TT)", os.path.basename(c))
            and "ccsnoise" not in c]
    pick = (pref or cands or [None])[0]
    if not pick:
        raise Fail(f"no liberty file found for {lib} in PDK {name}: pass liberty=<file.lib>")
    if pick.endswith(".gz"):
        dst = os.path.join("/tmp/iic_mcp/lib", os.path.basename(pick)[:-3])
        if not os.path.isfile(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with gzip.open(pick, "rb") as fi, open(dst, "wb") as fo:
                shutil.copyfileobj(fi, fo)
        pick = dst
    return pick


def t_yosys_synth(a):
    files = files_arg(a)
    top = a.get("top") or Fail
    if top is Fail:
        raise Fail("top is required")
    generic = bool(a.get("generic"))
    lib = None if generic else liberty_file(a)
    out = apath(a.get("output")) or os.path.join(os.path.dirname(files[0]), f"{top}_synth.v")
    rd = []
    for f in files:
        flag = " -sv" if f.endswith(".sv") or a.get("sv") else ""
        defs = "".join(f" -D{d}" for d in as_list(a.get("defines")))
        incs = "".join(f" -I{apath(d)}" for d in as_list(a.get("include_dirs")))
        rd.append(f"read_verilog{flag}{defs}{incs} {f}")
    script = ([f"read_liberty -lib {lib}"] if lib else []) + rd + [f"hierarchy -check -top {top}",
                   f"synth -top {top}" + (" -flatten" if a.get("flatten", True) else "")]
    if lib:
        period = a.get("clock_period_ns")
        script += [f"dfflibmap -liberty {lib}",
                   f"abc -liberty {lib}" + (f" -D {float(period) * 1000:.0f}" if period else ""),
                   "setundef -zero", "opt_clean -purge", "check", f"stat -liberty {lib}", f"write_verilog -noattr {out}"]
    else:
        script += ["opt_clean -purge", "check", "stat", f"write_verilog -noattr {out}"]
    ys = os.path.join("/tmp", f"iic_mcp_{top}_{os.getpid()}.ys")
    open(ys, "w").write("\n".join(script) + "\n")
    code, so, se = sh(["yosys", "-q", "-l", ys + ".log", "-s", ys], timeout=int(a.get("timeout_s") or 900))
    log = open(ys + ".log", errors="replace").read() if os.path.isfile(ys + ".log") else so + se
    stat = log[log.rfind("Printing statistics"):] if "Printing statistics" in log else ""
    warns = [l.strip() for l in log.splitlines() if l.startswith("Warning:") or "Warning:" in l[:12]]
    errs = [l.strip() for l in (log + se).splitlines() if l.startswith("ERROR") or "ERROR:" in l]
    m = re.search(r"Chip area for (?:top )?module '?\\?(\S+?)'?:\s*([\d.]+)", log)
    r = [f"yosys synthesis of {top}: exit {code}" + (f", liberty {lib}" if lib else " (generic gates, no liberty)"),
         f"netlist: {out if os.path.isfile(out) else '(not written)'}"]
    if m:
        r.append(f"chip area: {m.group(2)} um^2")
    if errs:
        r.append("errors:\n  " + "\n  ".join(errs[:20]))
    if warns:
        r.append(f"warnings ({len(warns)}):\n  " + "\n  ".join(list(dict.fromkeys(warns))[:25]))
    if stat:
        r.append("--- stat ---\n" + clip(stat.strip(), 9000))
    else:
        r.append(tail(log + so + se, 40))
    return {"text": "\n".join(r), "is_error": code != 0}


# ---------------------------------------------------------------- LibreLane results

def latest_run(path):
    path = apath(path)
    if os.path.isdir(os.path.join(path, "final")) or os.path.isfile(os.path.join(path, "flow.log")):
        return path
    runs = os.path.join(path, "runs") if os.path.isdir(os.path.join(path, "runs")) else path
    cands = [d for d in glob.glob(os.path.join(runs, "*")) if os.path.isdir(d)]
    if not cands:
        raise Fail(f"no LibreLane runs found under {path}")
    return max(cands, key=os.path.getmtime)


METRIC_GROUPS = [
    ("size", ["design__instance__count", "design__instance__count__stdcell", "design__die__area", "design__core__area",
              "design__instance__area", "design__instance__utilization", "route__wirelength", "design__io"]),
    ("timing (worst over corners)", ["timing__setup__ws", "timing__setup__tns", "timing__setup_vio__count",
                                     "timing__hold__ws", "timing__hold__tns", "timing__hold_vio__count",
                                     "clock__skew__worst_setup", "clock__skew__worst_hold"]),
    ("electrical", ["design__max_slew_violation__count", "design__max_cap_violation__count",
                    "design__max_fanout_violation__count", "antenna__violating__nets", "antenna__violating__pins",
                    "route__antenna_violation__count", "ir__drop__worst", "power__total", "power__internal__total",
                    "power__switching__total", "power__leakage__total"]),
    ("sign-off", ["route__drc_errors", "magic__drc_error__count", "klayout__drc_error__count", "magic__illegal_overlap__count",
                  "design__lvs_error__count", "design__lvs_device_difference__count", "design__lvs_net_difference__count",
                  "design__lvs_unmatched_pin__count", "design__xor_difference__count", "design__disconnected_pin__count",
                  "timing__unannotated_net__count"]),
]


def t_librelane_report(a):
    run = latest_run(a.get("run_dir") or a.get("design_dir") or ".")
    mfile = os.path.join(run, "final", "metrics.json")
    r = [f"LibreLane run: {run}"]
    m = {}
    if os.path.isfile(mfile):
        m = json.load(open(mfile))
    else:
        steps = sorted(glob.glob(os.path.join(run, "*-*")))
        r.append("no final/metrics.json (flow did not finish). Last steps: " + ", ".join(os.path.basename(s) for s in steps[-5:]))
        cand = [os.path.join(s, "state_out.json") for s in steps if os.path.isfile(os.path.join(s, "state_out.json"))]
        if cand:
            m = json.load(open(cand[-1])).get("metrics", {})
    problems = []
    for title, keys in METRIC_GROUPS:
        row = [(k, m[k]) for k in keys if k in m]
        if row:
            r.append(f"[{title}]")
            for k, v in row:
                r.append(f"  {k} = {v}")
                bad = False
                if k.endswith(("__ws",)) and isinstance(v, (int, float)) and v < 0:
                    bad = True
                if (k.endswith(("count", "errors", "nets", "pins")) and isinstance(v, (int, float)) and v > 0
                        and "instance" not in k and "unannotated" not in k):
                    bad = True
                if bad:
                    problems.append(f"{k} = {v}")
    corners = {}
    for k, v in m.items():
        mm = re.match(r"timing__(setup|hold)__ws__corner:(.+)$", k)
        if mm:
            corners.setdefault(mm.group(2), {})[mm.group(1)] = v
    if corners:
        r.append("[per-corner worst slack, ns]  corner: setup / hold")
        for cn, d in sorted(corners.items()):
            r.append(f"  {cn}: {d.get('setup', '-')} / {d.get('hold', '-')}")
    if a.get("all_metrics"):
        r.append("[all metrics]\n" + "\n".join(f"  {k} = {v}" for k, v in sorted(m.items())))
    log = os.path.join(run, "flow.log")
    if os.path.isfile(log):
        lt = open(log, errors="replace").read()
        errs = [l.strip() for l in lt.splitlines() if re.search(r"\[ERROR|ERROR\]|\bError\b", l)]
        warns = [l.strip() for l in lt.splitlines() if "[WARNING" in l or "WARNING]" in l]
        r.append(f"flow.log: {len(errs)} error line(s), {len(warns)} warning line(s)")
        for l in list(dict.fromkeys(errs))[:15]:
            r.append("  E " + l[:220])
        for l in list(dict.fromkeys(warns))[:int(a.get("max_warnings") or 12)]:
            r.append("  W " + l[:220])
    final = os.path.join(run, "final")
    if os.path.isdir(final):
        r.append("final views: " + ", ".join(sorted(os.listdir(final))))
    r.append("VERDICT: " + ("clean" if not problems and m else "check: " + "; ".join(problems) if problems else "no metrics"))
    res = {"text": "\n".join(r), "is_error": False}
    if a.get("render", True):
        pngs = sorted(glob.glob(os.path.join(final, "render", "*.png")))
        if pngs:
            img = image_entry(pngs[0], int(a.get("max_width") or 1000))
            if img:
                res["images"] = [img]
                res["text"] += f"\nrender: {pngs[0]}"
    return res


# ---------------------------------------------------------------- entry point

TOOLS = {
    "xschem_netlist": t_xschem_netlist, "xschem_export": t_xschem_export,
    "ngspice_run": t_ngspice_run, "plot_waveforms": t_plot_waveforms,
    "magic_drc": t_magic_drc, "magic_extract": t_magic_extract, "netgen_lvs": t_netgen_lvs,
    "parasitic_report": t_parasitic_report,
    "klayout_drc": t_klayout_drc, "layout_render": t_layout_render, "layout_info": t_layout_info,
    "verilog_lint": t_verilog_lint, "verilog_sim": t_verilog_sim, "yosys_synth": t_yosys_synth,
    "librelane_report": t_librelane_report,
}


def load_modules():
    """Add the tools of the sibling eda_*.py modules. They import their utilities `from eda_helper`:
    register this running script under that name, or they would get a second Fail class."""
    sys.modules.setdefault("eda_helper", sys.modules[__name__])
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    for f in sorted(glob.glob(os.path.join(here, "eda_*.py"))):
        name = os.path.splitext(os.path.basename(f))[0]
        if name != "eda_helper":
            TOOLS.update(importlib.import_module(name).TOOLS)


def main():
    load_modules()
    if len(sys.argv) < 3 or sys.argv[1] not in TOOLS:
        print(f"usage: eda_helper.py <{'|'.join(TOOLS)}> <base64-json> [--text]", file=sys.stderr)
        sys.exit(2)
    text_mode = "--text" in sys.argv[3:]
    try:
        args = json.loads(base64.b64decode(sys.argv[2]).decode("utf-8") or "{}")
        res = TOOLS[sys.argv[1]](args)
    except Fail as ex:
        res = {"text": str(ex), "is_error": True}
    except Exception as ex:
        import traceback
        res = {"text": f"{type(ex).__name__}: {ex}\n{tail(traceback.format_exc(), 12)}", "is_error": True}
    res = {"text": clip(res.get("text", "")), "images": res.get("images"), "is_error": bool(res.get("is_error"))}
    if text_mode:
        print(res["text"])
        head = res["text"].split("\n--- ")[0].splitlines()
        if len(res["text"].splitlines()) > 30:  # job_status shows the log tail: repeat the digest
            print("=== summary ===\n" + "\n".join(head[:30]))
        if res.get("images"):
            print(f"({len(res['images'])} image(s) produced; the files are named above)")
        sys.exit(1 if res.get("is_error") else 0)
    sys.stdout.write("\n" + MARK + json.dumps(res) + "\n")


if __name__ == "__main__":
    main()
