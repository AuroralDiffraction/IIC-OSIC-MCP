"""Digital verification tools: SymbiYosys property checking, register-cut equivalence checking (yosys + SymbiYosys),
cocotb and VHDL simulation, HDL conversion to Verilog-2005, clock-domain-crossing analysis, a second-opinion
SystemVerilog lint (slang + verible) and Verilator coverage. Every tool runs in batch mode and returns a digest whose
verdict is backed by a check that demonstrably ran (properties counted, registers counted, tests collected, ...).
"""
import csv
import glob
import gzip
import json
import os
import random
import re
import shutil
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from eda_helper import (Fail, sh, clip, tail, apath, need_file, as_list, pdk, files_arg, liberty_file, new_files)

VHDL_EXT = (".vhd", ".vhdl")
NVC_STD = {"87": "1993", "93": "1993", "93c": "1993", "02": "2002", "08": "2008", "19": "2019"}


# ---------------------------------------------------------------- shared helpers

def run_group(cmd, timeout, cwd=None, env=None):
    """sh() kills only the direct child on a timeout; coreutils `timeout` also kills make, compilers and solvers."""
    timeout = max(1, int(timeout))
    code, so, se = sh(["timeout", "-k", "5", str(timeout)] + cmd, timeout=timeout + 30, cwd=cwd, env=env)
    if code in (124, 137):
        raise Fail(f"timed out after {timeout} s: {' '.join(cmd)[:300]}\n"
                   "Pass a larger timeout_s, or background=true to run it as a job.")
    return code, so + se


def run_yosys(script, timeout, folder, name):
    ys = os.path.join(folder, name + ".ys")
    open(ys, "w").write("\n".join(script) + "\n")
    code, log = run_group(["yosys", "-Q", "-T", "-s", ys], timeout, cwd=folder)
    open(os.path.join(folder, name + ".log"), "w").write(log)
    return code, log


def yosys_errors(log, n=12):
    hits = [l.strip() for l in log.splitlines() if re.search(r"\bERROR\b|:error:|: error:", l)]
    return "\n  ".join(list(dict.fromkeys(hits))[:n]) or tail(log, 12)


def is_vhdl(f):
    return f.lower().endswith(VHDL_EXT)


def run_folder(a, files, default):
    d = apath(a.get("run_dir")) or os.path.join(os.path.dirname(files[0]), default)
    os.makedirs(d, exist_ok=True)
    return d


def vhdl_std(a, default="08"):
    s = str(a.get("std") or default)
    s = {"1987": "87", "1993": "93", "2002": "02", "2008": "08", "2019": "19", "8": "08", "2": "02"}.get(s, s)
    if s not in ("87", "93", "93c", "02", "08", "19"):
        raise Fail("std must be 93, 02, 08 or 19 (VHDL)")
    return s


def read_cmds(files, a, top, front="verilog", formal=False):
    """yosys commands that read a mixed Verilog / SystemVerilog / VHDL file list."""
    defs = as_list(a.get("defines"))
    incs = [apath(d) for d in as_list(a.get("include_dirs"))]
    vhd, vlog = [f for f in files if is_vhdl(f)], [f for f in files if not is_vhdl(f)]
    out = []
    if vhd:
        text = "\n".join(open(f, errors="replace").read() for f in vhd)
        ents = re.findall(r"^\s*entity\s+(\w+)\s+is", text, re.M | re.I)
        ent = next((e for e in ents if e.lower() == (top or "").lower()), ents[-1] if ents else top)
        out.append(f"ghdl --std={vhdl_std(a)} {'-fpsl ' if formal else ''}{' '.join(vhd)} -e {ent}")
    if vlog and front == "slang":
        out.append("read_slang " + " ".join([f"-D {d}" for d in defs + (["FORMAL=1"] if formal else [])]
                                            + [f"-I {d}" for d in incs] + ([f"--top {top}"] if top else []) + vlog))
    elif vlog:
        opt = "-sv" + (" -formal" if formal else "") + "".join(f" -D{d}" for d in defs) + "".join(f" -I{d}"
                                                                                                  for d in incs)
        out += [f"read_verilog {opt} {f}" for f in vlog]
    return out


def params_cmd(a, top):
    p = a.get("parameters") or {}
    if isinstance(p, (list, tuple, str)):
        p = dict(x.split("=", 1) for x in as_list(p))
    return p, [f"chparam -set {k} {v} {top}" for k, v in p.items()]


def load_design(files, a, top, steps, folder, name, formal=False, timeout=300, pre=()):
    """Read with the yosys front end, falling back to slang for SystemVerilog it cannot parse.
    Returns (front end used, json module dict, log)."""
    fronts = [a["frontend"]] if a.get("frontend") else ["verilog", "slang"]
    vhdl = all(is_vhdl(f) for f in files)
    if any(f not in ("verilog", "slang") for f in fronts):
        raise Fail("frontend must be verilog or slang")
    js, notes = os.path.join(folder, name + ".json"), []
    for front in fronts:
        if os.path.exists(js):
            os.remove(js)
        code, log = run_yosys([*pre] + read_cmds(files, a, top, front, formal) + params_cmd(a, top)[1] + steps
                              + [f"write_json {js}"], timeout, folder, name)
        if code == 0 and os.path.isfile(js):
            return "ghdl" if vhdl else front, json.load(open(js))["modules"], log
        notes.append(f"{'ghdl' if vhdl else front} front end:\n  {yosys_errors(log)}")
        if vhdl:
            break
    raise Fail(f"yosys could not elaborate {top}:\n" + "\n".join(notes))


# ---------------------------------------------------------------- SymbiYosys

def run_sby(folder, name, mode, depth, engines, script, timeout, extra=()):
    """Write and run one .sby task. Returns status, per-property rows, trace files and the log."""
    d = os.path.join(folder, name)
    shutil.rmtree(d, ignore_errors=True)
    open(d + ".sby", "w").write("\n".join(["[options]", f"mode {mode}", f"depth {depth}", f"timeout {int(timeout)}",
                                           *extra,
                                           "", "[engines]", *engines, "", "[script]", *script, ""]))
    _, log = run_group(["sby", "-f", name + ".sby"], timeout + 60, cwd=folder)
    m = re.search(r"DONE \((\w+)", log)
    _, so, _ = sh(["sby", "--status", "--statusfmt", "csv", "--latest", name + ".sby"], timeout=60, cwd=folder)
    lines = so.splitlines()
    start = next((i for i, l in enumerate(lines) if l.startswith("time,task_name,")), None)
    rows = {}
    for r in csv.DictReader(lines[start:]) if start is not None else []:
        old = rows.get(r["name"])
        if not old or old["status"] == "UNKNOWN" or r["status"] == "FAIL":
            rows[r["name"]] = r
    traces = [t if os.path.isabs(t) else os.path.join(folder, t)
              for t in re.findall(r"summary: (?:counterexample|cover) trace[^:]*: (\S+)", log)]
    return {"status": m.group(1) if m else "ERROR", "rows": list(rows.values()), "traces": traces, "log": log, "dir": d}


def read_trace(vcd):
    """yosys-smtbmc VCD -> ([(step, time)], [(scope, name, width, [(time, bits)])]). read_vcd() is not used: it keeps
    values as floats (53 bits, no x)."""
    ids, scope, vals, t, order = {}, [], {}, 0, []
    stepcode = None
    for line in open(vcd, errors="replace"):
        p = line.split()
        if not p:
            continue
        if p[0] == "$scope":
            scope.append(p[2])
        elif p[0] == "$upscope":
            scope.pop()
        elif p[0] == "$var":
            if p[4] == "smt_step":
                stepcode = p[3]
            elif p[1] == "wire":
                ids[p[3]] = (".".join(scope), p[4], int(p[2]))
                order.append(p[3])
        elif p[0][0] == "#":
            t = int(p[0][1:])
        elif p[0][0] in "bB" and len(p) == 2:
            vals.setdefault(p[1], []).append((t, p[0][1:]))
    times = [(int(v, 2), tm) for tm, v in vals.get(stepcode, [])]
    return times[:-1] or times, [(*ids[c], vals.get(c, [])) for c in order]  # smtbmc closes the file with an extra step


def value_at(changes, tm):
    v = [x for tt, x in changes if tt <= tm]
    return v[-1] if v else "x"


def trace_table(vcd, scopes=(), signals=None, steps=10, maxsig=28):
    """Signal values per clock step as a text table."""
    times, sigs = read_trace(vcd)
    if not times or not sigs:
        return "(no step information in the trace)"
    top = sigs[0][0].split(".")[0]
    want = [s.lower() for s in signals or []]
    pick = []
    for s in sigs:
        full = (s[0] + "." + s[1]).lower()
        if want:
            if any(full == x or full.endswith("." + x) for x in want):
                pick.append(s)
        elif (s[0] == top or s[0] in scopes) and not s[1].endswith("_EN") and (
                "_witness_" not in s[0]) and "$" not in s[1]:
            pick.append(s)
    shown = times[-steps:]
    head = ["step"] + [str(s) for s, _ in shown]
    table, wide = [head], []
    for sc, n, w, ch in pick[:maxsig]:
        row = [(sc[len(top) + 1:] + "." if sc != top else "") + n + (f"[{w - 1}:0]" if w > 1 else "")]
        for _, tm in shown:
            v = value_at(ch, tm)
            row.append("x" if re.search("[xz]", v, re.I) else (v if w == 1 else f"{int(v, 2):0{(w + 3) // 4}x}"))
        if w > 32:
            wide.append(f"  {row[0]} = {row[-1]} at step {shown[-1][0]}")
        else:
            table.append(row)
    wid = [max(len(r[i]) for r in table) for i in range(len(head))]
    out = ["  " + r[0].ljust(wid[0]) + "  " + " ".join(x.rjust(w) for x, w in zip(r[1:], wid[1:]))
           for r in table] + wide
    if len(pick) > maxsig:
        out.append(f"  ... {len(pick) - maxsig} more signals in the trace")
    return "\n".join(out)


def src_line(loc, base="."):
    """'file.sv:9.5-9.45' -> ('file.sv:9', source text of line 9); base resolves the relative paths slang writes"""
    m = re.match(r"(.+?):(\d+)", (loc or "").split("|")[-1])
    if not m:
        return loc or "?", ""
    m = re.match(r"(.+?):(\d+)", f"{apath(m.group(1), base)}:{m.group(2)}")
    try:
        return f"{m.group(1)}:{m.group(2)}", open(m.group(1),
                                                  errors="replace").read().splitlines()[int(m.group(2)) - 1].strip()
    except (OSError, IndexError):
        return f"{m.group(1)}:{m.group(2)}", ""


def prop_name(n, top):
    n = n[len(top) + 1:] if n.startswith(top + ".") else n
    return re.sub(r"_witness_\.check_.*_(\w+?)_(\d+)$", r"(unnamed \1)", n)


ENGINES = {"smtbmc": "smtbmc --keep-going yices", "yices": "smtbmc --keep-going yices", "abc": None,
           "pdr": "abc pdr", "bmc3": "abc bmc3"}
COUNT_TYPES = {"$assert": "assert", "$cover": "cover", "$assume": "assume", "$live": "live", "$fair": "fair"}


def count_props(mods):
    n = {}
    for m in mods.values():
        for c in m["cells"].values():
            k = COUNT_TYPES.get(c["type"])
            if c["type"] == "$check":
                k = c["parameters"].get("FLAVOR", "assert").strip()
            if k:
                n[k] = n.get(k, 0) + 1
    return n


def count_clocks(mods):
    """Number of different clocks (net and edge) of the registers and assertions."""
    clocks = set()
    for name, m in mods.items():
        for c in m["cells"].values():
            net = c["connections"].get("CLK") or c["connections"].get("TRG") or []
            pol = c["parameters"].get("CLK_POLARITY") or c["parameters"].get("TRG_POLARITY") or "1"
            clocks |= {(name, b, pol[-(i + 1)] if i < len(pol) else "1") for i, b in enumerate(net)
                       if isinstance(b, int)}
    return len(clocks)


def t_formal_verify(a):
    files = files_arg(a)
    top = a.get("top")
    if not top:
        raise Fail("top is required: the module (or VHDL entity) that contains the properties")
    mode = (a.get("mode") or "bmc").lower()
    if mode == "live":
        raise Fail("mode=live needs an AIGER liveness engine (suprove, avy, rIC3): none is in this image. Write the "
                   "property as a bounded one (a counter plus `assert(count < N)`) and use mode=prove.")
    if mode not in ("bmc", "prove", "cover"):
        raise Fail("mode must be bmc (bounded), prove (unbounded) or cover (reachability)")
    depth = int(a.get("depth") or 20)
    timeout = int(a.get("timeout_s") or 300)
    folder = run_folder(a, files, "formal")
    name = f"{top}_{mode}"
    eng = a.get("engine")
    engines = [eng] if isinstance(eng, str) else list(eng or [])
    engines = [ENGINES.get(e.strip().lower(), e.strip()) or ("abc pdr" if mode == "prove" else "abc bmc3")
               for e in engines]

    front, mods, _ = load_design(files, a, top, [f"prep -flatten -top {top}"], folder, name + "_read", True, timeout)
    n = count_props(mods)
    kinds = ", ".join(f"{v} {k}" for k, v in sorted(n.items())) or "none"
    need = "cover" if mode == "cover" else "assert"
    if not n.get(need):
        return {"text": f"NOTHING WAS PROVEN: {top} contains no {need} statement (formal statements found: {kinds}).\n"
                f"mode={mode} needs {need}(...) in the design. FORMAL is defined while reading; properties inside "
                f"another "
                "`ifdef need defines=[...]. " + ("Use mode=bmc or prove to check the assertions." if n.get("assert")
                                                 else
                                                 "Example: always @(posedge clk) if (!rst) a_name: assert (q <= 9);"),
                "is_error": True}
    script = read_cmds(files, a, top, front, True) + params_cmd(a, top)[1]
    nclk = count_clocks(mods)
    multi = bool(a["multiclock"]) if a.get("multiclock") is not None else nclk > 1
    extra = ["multiclock on"] if multi else []
    # smtbmc fails while writing the induction trace of a multiclock proof
    engines = engines or (["smtbmc --keep-going yices"] if mode != "prove" else
                          ["abc pdr"] if multi else ["smtbmc yices", "abc pdr"])
    res = run_sby(folder, name, mode, depth, engines, script + [f"prep -top {top}"], timeout, extra)
    st, rows, log = res["status"], [r for r in res["rows"] if r["kind"] == need.upper()], res["log"]
    if "Assumptions are unsatisfiable" in log:
        return {"text": f"NOTHING WAS PROVEN: the assume() statements of {top} contradict each other, no input "
                        f"sequence "
                f"satisfies them.\nformal statements: {kinds}\nlog: {res['dir']}/logfile.txt", "is_error": True}
    bad = [r for r in rows if r["status"] == "FAIL"]
    good = [r for r in rows if r["status"] == "PASS"]
    if st not in ("PASS", "FAIL", "UNKNOWN", "TIMEOUT"):
        raise Fail(f"SymbiYosys ended with {st}:\n  {yosys_errors(log)}\nlog: {res['dir']}/logfile.txt")
    # an assertion whose enable never becomes true, or contradictory assumptions with abc engines, pass vacuously
    vac = ""
    if st == "PASS" and mode != "cover" and a.get("vacuity_check", True):
        try:
            v = run_sby(folder, name + "_vacuity", "cover", depth, ["smtbmc yices"], script + [
                f"prep -top {top}", "chformal -cover -remove", "chformal -assert -coverenable",
                                                                                               "chformal -assert "
                                                                                               "-remove"],
                min(timeout, 120), extra)
            if "Assumptions are unsatisfiable" in v["log"]:
                return {"text": f"NOTHING WAS PROVEN: the assume() statements of {top} contradict each other "
                        f"(the engine reported PASS vacuously).\nformal statements: {kinds}", "is_error": True}
            cov = [r for r in v["rows"] if r["kind"] == "COVER"]
            dead = list(dict.fromkeys(src_line(r["location"], v["dir"] + "/src")[0] for r in cov
                                      if r["status"] != "PASS"))
            if v["status"] == "FAIL" and cov and not any(r["status"] == "PASS" for r in cov):
                return {"text": f"NOTHING WAS PROVEN: no assertion of {top} ever became active within {depth} steps, "
                        "so the PASS of the engine is vacuous. Either the assume() statements contradict each other, "
                        f"or the conditions around the assertions are never true (or need a larger depth): "
                        f"{', '.join(dead[:10])}\n"
                        f"formal statements: {kinds}\nlog: {v['dir']}/logfile.txt", "is_error": True}
            if v["status"] == "PASS":
                vac = "vacuity check: every assertion was active at least once"
            elif v["status"] == "FAIL" and dead:
                vac = (f"VACUOUS: {len(dead)} assertion(s) never became active within {depth} steps (their "
                       f"if-condition is "
                       "never true, or needs a larger depth): " + ", ".join(dead[:10]))
        except Fail:
            pass
        vac = vac or "vacuity check: did not finish, not known whether every assertion was exercised"
    verdict = {"PASS": {"bmc": f"PASS (bounded: no violation within {depth} steps, this is not a full proof; "
                               f"mode=prove "
                               "gives one)", "prove": "PASS (proven for all time)",
                        "cover": "PASS (every cover statement is reachable)"}[mode],
               "FAIL": "FAIL" if mode != "cover" else f"FAIL (cover statement not reached within {depth} steps)",
               "UNKNOWN": "UNKNOWN (no violation found, but the proof is not inductive)",
               "TIMEOUT": f"UNKNOWN (stopped after {timeout} s)"}[st]
    if vac.startswith("VACUOUS"):
        verdict = verdict.replace("PASS (", "PASS BUT PARTLY VACUOUS (", 1)
    r = [f"formal {mode} of {top}: {verdict}",
         f"formal statements: {kinds}   depth {depth}   engine: {' + '.join(engines)}   front end: {front}"]
    if multi:
        r.append(f"{nclk} clocks (net and edge): they toggle independently and one step is a half period or less, so "
                 f"{depth} steps cover at most {depth // 2} clock cycles")
    elif nclk > 1:
        r.append(f"warning: {nclk} clocks (net and edge) are treated as one because multiclock=false was given")
    if vac:
        r.append(vac)
    label = {"FAIL": "NOT REACHED" if mode == "cover" else ("FAILED" if st == "FAIL" else "not inductive"),
             "PASS": "reached" if mode == "cover" else "ok",
             "UNKNOWN": "not decided"}
    if st == "PASS" and mode != "cover":
        for x in rows:
            x["status"] = "PASS"  # the status database keeps UNKNOWN for properties proven as a group
    rows.sort(key=lambda x: ("FAIL", "UNKNOWN", "PASS").index(x["status"]) if x["status"] in label else 1)
    for x in rows[:40]:
        loc, text = src_line(x["location"], res["dir"] + "/src")
        if loc == "?":  # ghdl gives no location: look for the label
            label_re = re.compile(rf"\b{re.escape(prop_name(x['name'], top))}\s*:", re.I)
            loc, text = next(((f"{f}:{i}", s.strip()) for f in files for i, s in enumerate(open(f, errors="replace"), 1)
                              if label_re.search(s)), (loc, text))
        at = f" at step {x['depth']}" if x["depth"] and x["status"] == "FAIL" and mode != "cover" or (
            x["status"] == "PASS" and mode == "cover") else ""
        r.append(f"  {label.get(x['status'], x['status']):13s} {prop_name(x['name'], top)}{at}  {loc}  {text[:110]}")
    if len(rows) > 40:
        r.append(f"  ... {len(rows) - 40} more properties")
    if bad and mode == "bmc" and len(good) + len(bad) < len(rows):
        r.append("  (undecided properties were not checked past the failing step)")
    if res["traces"]:
        sel = as_list(a.get("signals")) if not isinstance(a.get("signals"), list) else a["signals"]
        scopes = {".".join(x["name"].split(".")[:-1]) for x in bad}
        induct = [t for t in res["traces"] if "induct" in os.path.basename(t)]
        real = [t for t in res["traces"] if t not in induct]
        for t in (real or (induct if st == "UNKNOWN" else []))[:int(a.get("max_traces") or 2)]:
            if t in induct:
                r.append("the induction step fails from this state. If it is unreachable, add an assertion that "
                         "excludes it "
                         "(or raise depth, or engine='abc pdr'):")
            r.append(f"trace: {t}" + ("" if mode != "cover" else "  (reaches the cover statement)"))
            r.append(trace_table(t, scopes, sel, int(a.get("trace_steps") or 10)))
        if len(real) > 2:
            r.append("more traces: " + ", ".join(real[2:8]))
        if real or st == "UNKNOWN":
            r.append("values are hex, sampled just before the clock edge of each step")
    if st == "TIMEOUT":
        r.append("next: smaller depth, larger timeout_s, or engine='abc bmc3' / 'abc pdr'")
    r.append(f"files: {res['dir']}.sby, {res['dir']}/logfile.txt")
    return {"text": "\n".join(r), "is_error": st == "FAIL" or vac.startswith("VACUOUS")}


# ---------------------------------------------------------------- flat gate-level view of a yosys JSON module

FF_TYPES = re.compile(r"^\$_(DFF|DFFSR|ALDFF|DLATCH|DLATCHSR)_([NP]+)([01])?_$")
def v_not(m, a):
    return a[1] ^ m, a[0] ^ m


def v_and(m, a, b):
    return a[0] & b[0], a[1] & b[1]


def v_or(m, a, b):
    return a[0] | b[0], a[1] | b[1]


def v_xor(m, a, b):
    known, v = (a[0] ^ a[1] ^ m) & (b[0] ^ b[1] ^ m), a[0] ^ b[0]
    return v & known, v | (known ^ m)


def v_mux(m, a, b, s):
    return v_or(m, v_or(m, v_and(m, a, v_not(m, s)), v_and(m, b, s)), v_and(m, a, b))


# yosys gate library: pins and three-valued bit-parallel function. A value is (surely 1, possibly 1), m = all ones.
GATES = {
    "$_BUF_": ("A", lambda m, a: a), "$_NOT_": ("A", v_not), "$_AND_": ("AB", v_and), "$_OR_": ("AB", v_or),
    "$_NAND_": ("AB", lambda m, a, b: v_not(m, v_and(m, a, b))),
         "$_NOR_": ("AB", lambda m, a, b: v_not(m, v_or(m, a, b))),
    "$_XOR_": ("AB", v_xor), "$_XNOR_": ("AB", lambda m, a, b: v_not(m, v_xor(m, a, b))),
    "$_ANDNOT_": ("AB", lambda m, a, b: v_and(m, a, v_not(m, b))),
    "$_ORNOT_": ("AB", lambda m, a, b: v_or(m, a, v_not(m, b))),
    "$_MUX_": ("ABS", v_mux), "$_NMUX_": ("ABS", lambda m, a, b, s: v_not(m, v_mux(m, a, b, s)))}
FLATTEN_CDC = ["proc", "flatten", "opt_expr", "opt_clean", "memory_map", "opt_expr", "dffunmap", "simplemap", "techmap",
               "simplemap", "opt_expr", "opt_clean"]  # nothing that merges registers: twin synchronizers must stay
# plain opt: -full would replace the x of a don't-care assignment by an arbitrary value before it is compared
FLATTEN = ["proc", "flatten", "opt_expr", "opt_clean", "memory_map", "opt", "opt_clean", "dffunmap",
           "simplemap", "techmap", "simplemap", "opt_clean"]  # no -purge: it drops the alias names of the registers


class Flat:
    """Nets, drivers and flip-flops of a flattened, bit-level yosys module."""

    def __init__(self, mod):
        self.mod, self.cells = mod, mod["cells"]
        self.names, self.driver, self.ffs, self.boxes = {}, {}, {}, {}
        for n, net in mod["netnames"].items():
            if net.get("hide_name"):
                continue
            n = n.replace("/", ".").lstrip("\\")
            off = int(net.get("offset", 0))
            for i, b in enumerate(net["bits"]):
                if isinstance(b, int):
                    full = f"{n}[{off + i}]" if len(net["bits"]) > 1 else n
                    self.names.setdefault(b, []).append(full)
        self.inputs = {}
        for p, d in mod["ports"].items():
            if d["direction"] != "output":
                for i, b in enumerate(d["bits"]):
                    self.inputs[b] = f"{p}[{i}]" if len(d["bits"]) > 1 else p
        for cn, c in self.cells.items():
            if not c["type"].startswith("$"):
                self.boxes[cn] = c
            for pin, bits in c["connections"].items():
                if c.get("port_directions", {}).get(pin) == "output":
                    for b in bits:
                        self.driver[b] = (cn, pin)
            m = FF_TYPES.match(c["type"])
            if m:
                self.ffs[cn] = self._ff(c, *m.groups())

    @staticmethod
    def _ff(c, kind, pol, val):
        con = {k: v[0] for k, v in c["connections"].items()}
        latch = kind.startswith("DLATCH")
        f = {"latch": latch, "Q": con["Q"], "D": (con["D"], "P"), "C": (con["E" if latch else "C"], pol[0]),
             "R": ("0", "P"), "S": ("0", "P"), "src": c.get("attributes", {}).get("src", "")}
        if kind in ("DFFSR", "DLATCHSR"):
            f["S"], f["R"] = (con["S"], pol[1]), (con["R"], pol[2])
        elif kind == "ALDFF":
            f["L"], f["AD"] = (con["L"], pol[1]), (con["AD"], "P")
        elif len(pol) > 1:
            f["R" if val == "0" else "S"] = (con["R"], pol[1])
        return f

    def name(self, b):
        """Most readable name of a net bit: shortest hierarchical name that is not a cell pin."""
        if not isinstance(b, int):
            return f"constant {b}"
        return self.inputs.get(b) or min(self.names.get(b, [f"net{b}"]),
                                         key=lambda n: (bool(re.search(r"(^|\.)_\d+_|\.IQN?$", n)), n.count("."),
                                                        len(n)))

    def readers(self):
        out = {}
        for cn, c in self.cells.items():
            for pin, bits in c["connections"].items():
                if c.get("port_directions", {}).get(pin) != "output":
                    for b in bits:
                        out.setdefault(b, []).append((cn, pin))
        for p, d in self.mod["ports"].items():
            if d["direction"] != "input":
                for b in d["bits"]:
                    out.setdefault(b, []).append((None, p))
        return out


def evaluate(flat, values, bits, mask):
    """Value of each net in bits, given the register and input values, all as (surely 1, possibly 1) bit vectors."""
    val, unknown = dict(values), (0, mask)
    val.update({"0": (0, 0), "1": (mask, mask), "x": unknown, "z": unknown})
    for goal in bits:
        stack, onpath = [goal], set()
        while stack:
            b = stack[-1]
            if b in val:
                stack.pop()
                continue
            cell = flat.cells.get(flat.driver.get(b, (None,))[0], {"type": ""})
            gate = GATES.get(cell["type"])
            if not gate:
                val[b] = unknown
                continue
            ins = [cell["connections"][pin][0] for pin in gate[0]]
            todo = [x for x in ins if x not in val]
            if todo:
                if any(x in onpath for x in todo):  # combinational loop
                    val[b] = unknown
                else:
                    onpath.add(b)
                    stack += todo
                continue
            val[b] = gate[1](mask, *(val[x] for x in ins))
    return val


def bus_of(name):
    return re.sub(r"\[[\d:,]+\]$", "", name)


def bus_list(names, n=12):
    """['a[0]','a[1]','b'] -> 'a[1:0], b'"""
    g = {}
    for x in names:
        m = re.match(r"(.*)\[(\d+)\]$", x)
        g.setdefault(m.group(1) if m else x, []).append(int(m.group(2)) if m else None)
    out = []
    for k, v in g.items():
        v = sorted(i for i in v if i is not None)
        if not v:
            out.append(k)
        elif v == list(range(v[0], v[-1] + 1)) and len(v) > 1:
            out.append(f"{k}[{v[-1]}:{v[0]}]")
        else:
            out.append(f"{k}[{','.join(map(str, v))}]")
    return ", ".join(out[:n]) + (f", ... ({len(out) - n} more)" if len(out) > n else "")


# ---------------------------------------------------------------- equivalence checking

POWER = r"VPWR|VGND|VPB|VNB|VDD|VSS|VNW|VPW|VDDPE|VDDCE|VSSE|VDDPST|VSSPST"


def netlist_liberties(a, text):
    """Liberty files that define the standard cells instantiated in a netlist text, and the cells they cover."""
    words = set(re.findall(r"\b([A-Za-z_][\w$]*)\s+\\?[^\s;,()#]+\s*\(\s*[.)]",
                           text))  # cell name (.pin... or cell name ()
    words -= set(re.findall(r"\b(?:module|function|task)\s+(?:automatic\s+)?\\?([\w$]+)", text)) | {"module",
                                                                                                    "function", "task"}
    if a.get("liberty"):
        cands = [need_file(apath(p), "liberty") for p in as_list(a["liberty"])]
    elif not words:
        return [], set()
    else:
        try:
            first = liberty_file({})
        except Fail:
            return [], words
        lib = os.environ.get("STD_CELL_LIBRARY", "")
        rest = sorted(glob.glob(os.path.join(pdk()[1], "libs.ref", lib, "**", "*TT*.lib*"), recursive=True))
        vt = {"_L": "_LVT_", "_R": "_RVT_", "_SL": "_SLVT_",
              "_SRAM": "_SRAM_"}  # asap7 has one liberty per Vt and cell class
        want = {vt[m.group(0)] for w in words for m in [re.search(r"_(L|R|SL|SRAM)$", w)] if m}
        cands = [first] + [c for c in rest if any(v in c for v in want)]
    used = []
    left = set(words)
    for c in cands:
        txt = (gzip.open if c.endswith(".gz") else open)(c, "rt", errors="replace").read()
        hit = left & set(re.findall(r"^\s*cell\s*\(\s*\"?([\w$]+)\"?\s*\)", txt, re.M))
        if hit:
            used.append(c)
            left -= hit
        if not left:
            break
    return used, left


def prepare_side(files, a, top, folder, name, timeout):
    """Flatten one design to generic gates. Returns (module, front end, liberty files)."""
    texts = {f: open(f, errors="replace").read() for f in files}
    libs, unknown = netlist_liberties(a, "\n".join(t for f, t in texts.items() if not is_vhdl(f)))
    clean, files = [], list(files)
    if libs:
        for i, f in enumerate(files):  # powered netlist: the liberty cell models have no supply pins
            if re.search(rf"\.({POWER})\s*\(", texts[f]):
                t = re.sub(rf"\.({POWER})\s*\([^()]*\)\s*,?", "", texts[f])
                files[i] = os.path.join(folder, f"{name}_nopower_{i}.v")
                texts[f] = re.sub(r",(\s*\)\s*;)", r"\1", t)
                open(files[i], "w").write(texts[f])
        alltext = "\n".join(texts.values())
        for w in sorted(unknown):  # fill, tap and decap cells have no signal pins and often no liberty entry
            if re.search(rf"^\s*{re.escape(w)}\s+\\?\S+\s*\(\s*\)\s*;", alltext, re.M):
                clean.append(f"delete t:{w}")
    b = dict(a, liberty=None)
    if libs:
        b["parameters"] = None
    try:
        front, mods, _ = load_design(files, b, top, clean + [f"hierarchy -check -top {top}"] + FLATTEN, folder, name,
                                     timeout=timeout, pre=[f"read_liberty -ignore_miss_func {x}" for x in libs])
    except Fail as ex:
        m = re.search(r"Module `\\?(\S+?)' referenced in module .* is not part of the design", str(ex))
        if m and libs:
            raise Fail(f"cell {m.group(1)} has no logic function in the liberty (clock gate, latch cell, macro or "
                       f"special "
                       f"cell). Add a Verilog model or an empty (* blackbox *) module for it to the file list.\n{ex}")
        raise
    mod = mods.get(top) or next(m for m in mods.values() if m.get("attributes", {}).get("top"))
    return mod, front, libs


def match_registers(g, h):
    """Pair the flip-flops of two designs by output net name. Returns {gold cell: (gate cell, inverted)}."""
    inv = {}  # bit -> bits that are its complement through one inverter
    for c in h.cells.values():
        if c["type"] == "$_NOT_":
            inv.setdefault(c["connections"]["A"][0], []).append(c["connections"]["Y"][0])
    cellpin = re.compile(r"(^|\.)_\d+_(\.|$|\[)|\.IQN?$")

    def table(d, inverted, pinnames):
        t = {}
        for cn, f in d.ffs.items():
            for b in (inv.get(f["Q"], []) if inverted else [f["Q"]]):
                for n in d.names.get(b, []):
                    if bool(cellpin.search(n)) == pinnames:
                        t.setdefault(n, cn)
        return t
    pairs, used = {}, set()
    for pinnames, inverted in ((False, False), (False, True), (True, False)):
        ref, tab = table(g, False, pinnames), table(h, inverted, pinnames)
        for n, cn in ref.items():
            o = tab.get(n)
            if cn not in pairs and o and o not in used and g.ffs[cn]["latch"] == h.ffs[o]["latch"]:
                pairs[cn] = (o, inverted)
                used.add(o)
    return pairs


def match_by_function(g, h, pairs, reset):
    """Pair the registers whose names were lost, or that are stored inverted, by random simulation: matched registers
    and inputs get the same random values in both designs every cycle, the others run from their async reset value (or
    unknown), and partners show the same waveform wherever both are known. This only proposes pairs: a wrong one cannot
    give a false EQUIVALENT, because every pair is proven by SAT later."""
    n, cycles, keep = 256, 16, 10
    mask, wide, rng, new = (1 << n) - 1, (1 << n * keep) - 1, random.Random(1), dict(pairs)
    if max(len(g.cells), len(h.cells)) > 300000:
        return new

    def waves(d, mine, stim):
        """{(no reset, clock wave): [(cell, reset value, surely 1, possibly 1)]} of the unmatched registers."""
        left = {cn: 0 if f["R"][0] != "0" else (mask if f["S"][0] != "0" else None)
                for cn, f in d.ffs.items() if cn not in mine}
        state = {c: (0, mask) if rv is None else (rv, rv) for c, rv in left.items()}
        wave, out = {c: [0, 0] for c in left}, {}
        want = [d.ffs[c][p][0] for c in left for p in "DC"]
        for v, same in stim:
            val = {b: (v[name],) * 2 for b, name in d.inputs.items() if name in v}
            val.update({d.ffs[c]["Q"]: (same[k] ^ (mask if inv else 0),) * 2 for c, (k, inv) in mine.items()})
            val.update({d.ffs[c]["Q"]: x for c, x in state.items()})
            out = evaluate(d, val, want, mask)
            for c in left:
                lo, hi = state[c] = out[d.ffs[c]["D"][0]]
                wave[c] = [(wave[c][0] << n | lo) & wide, (wave[c][1] << n | hi) & wide]
        groups = {}
        for c, rv in left.items():
            lo, hi = out[d.ffs[c]["C"][0]]
            if lo == hi:
                key = (rv is None, lo ^ (mask if d.ffs[c]["C"][1] == "N" else 0))
                groups.setdefault(key, []).append((c, rv, *wave[c]))
        return groups

    while len(new) < min(len(g.ffs), len(h.ffs)):
        stim = []
        for _ in range(cycles):
            v = {name: rng.getrandbits(n) for name in g.inputs.values()}
            if reset:  # mostly inactive, or registers with a sync reset never leave their reset value
                r = rng.getrandbits(n) & rng.getrandbits(n) & rng.getrandbits(n) & rng.getrandbits(n)
                v[reset[0]] = r if reset[1] == "1" else r ^ mask
            stim.append((v, {c: rng.getrandbits(n) for c in new}))
        gg = waves(g, {c: (c, False) for c in new}, stim)
        hh = waves(h, {o: (c, inv) for c, (o, inv) in new.items()}, stim)
        found = {}
        for key, ga in gg.items():
            hb = hh.get(key, [])
            if len(ga) * len(hb) > 4000000:
                continue
            fits, taken = {}, {}
            for c, rc, lo, hi in ga:
                kc = lo ^ hi ^ wide
                for o, ro, lo2, hi2 in hb:
                    known = kc & (lo2 ^ hi2 ^ wide)
                    ones = lo & known
                    if ones in (0, known) or known.bit_count() < 64:
                        continue  # constant so far: nothing to tell it apart by
                    diff = (lo ^ lo2) & known
                    if diff in (0, known) and (rc is None or bool(diff) == (rc != ro)):
                        fits.setdefault(c, []).append((o, bool(diff)))
                        taken[o] = taken.get(o, 0) + 1
            found.update({c: v[0] for c, v in fits.items() if len(v) == 1 and taken[v[0][0]] == 1})
        if not found:
            break
        new.update(found)
    return new


class Editor:
    """Copy of a Flat module that can cut registers into ports; netnames are dropped so only ports are compared."""

    def __init__(self, flat, tag):
        self.f, self.tag = flat, tag
        self.cells = {f"{tag}{i}": dict(c, hide_name=1) for i, c in enumerate(flat.cells.values())}
        self.key = dict(zip(flat.cells, self.cells))
        self.ports = {p: dict(d) for p, d in flat.mod["ports"].items() if not re.fullmatch(POWER, p)}
        ids = [b for c in flat.cells.values() for v in c["connections"].values() for b in v if isinstance(b, int)]
        ids += [b for d in flat.mod["ports"].values() for b in d["bits"] if isinstance(b, int)]
        self.next, self.ninv = max(ids, default=1) + 1, 0

    def inv(self, a, y=None):
        if y is None:
            y, self.next = self.next, self.next + 1
        self.ninv += 1
        self.cells[f"{self.tag}n{self.ninv}"] = {
            "hide_name": 1, "type": "$_NOT_", "parameters": {}, "attributes": {},
            "port_directions": {"A": "input", "Y": "output"}, "connections": {"A": [a], "Y": [y]}}
        return y

    def out(self, name, bit, invert=False):
        if invert:
            bit = {"0": "1", "1": "0"}.get(bit, bit) if isinstance(bit, str) else self.inv(bit)
        self.ports[name] = {"direction": "output", "bits": [bit]}

    def cut(self, cell, name, inverted):
        f = self.f.ffs[cell]
        del self.cells[self.key[cell]]
        if inverted:
            q, self.next = self.next, self.next + 1
            self.inv(q, f["Q"])
        else:
            q = f["Q"]
        self.ports[name + ".q"] = {"direction": "input", "bits": [q]}
        swap = {"R": "S", "S": "R"} if inverted else {}
        for pin in ("C", "R", "S", "D", "L", "AD"):
            if pin in f:
                bit, pol = f[pin]
                self.out(f"{name}.{swap.get(pin, pin).lower()}", bit, (pol == "N") != (inverted and pin in ("D", "AD")))

    def cut_box(self, cell):
        c = self.f.cells[cell]
        del self.cells[self.key[cell]]
        for pin, bits in c["connections"].items():
            d = "input" if c["port_directions"][pin] == "output" else "output"
            self.ports[f"{cell.replace('/', '.')}.{pin}"] = {"direction": d, "bits": bits}

    def cone(self, port):
        """(names of the input ports a port depends on, whether an uncut register or an undriven net is in the cone)"""
        if not hasattr(self, "drv"):
            self.drv = {b: c for c in self.cells.values() for pin, bits in c["connections"].items()
                        if c["port_directions"][pin] == "output" for b in bits}
            self.src = {b: p for p, d in self.ports.items() if d["direction"] != "output" for b in d["bits"]}
        todo, seen, ins, other = list(self.ports[port]["bits"]), set(), set(), False
        while todo:
            b = todo.pop()
            if b in seen or not isinstance(b, int):
                continue
            seen.add(b)
            c = self.drv.get(b)
            if b in self.src:
                ins.add(self.src[b])
            elif not c:
                other = True
            else:
                other |= bool(FF_TYPES.match(c["type"])) or not c["type"].startswith("$")
                todo += [x for pin, bits in c["connections"].items() if c["port_directions"][pin] != "output"
                         for x in bits]
        return ins, other

    def undriven(self):
        self.cone(next(iter(self.ports)))
        return [p for p, d in self.ports.items() if d["direction"] == "output"
                for b in d["bits"] if isinstance(b, int) and b not in self.drv and b not in self.src]

    def module(self):
        return {"attributes": {}, "ports": self.ports, "cells": self.cells, "netnames": {
            p: {"hide_name": 0, "bits": d["bits"], "attributes": {}} for p, d in self.ports.items()}}


def write_mods(path, **mods):
    json.dump({"creator": "eda_verif", "modules": mods}, open(path, "w"))


POINT = {"c": "clock/enable pin", "r": "async reset pin", "s": "async set pin", "d": "next state",
         "l": "async load pin",
         "ad": "async load data"}


def point_text(p):
    m = re.match(r"(.*)\.(c|r|s|d|l|ad)$", p)
    return f"register {m.group(1)}: {POINT[m.group(2)]}" if m else f"output {p}"


def guess_reset(a, g):
    """('rst_n', active level, how it was found) or None"""
    if a.get("reset"):
        n, _, lv = str(a["reset"]).partition("=")
        n = n.strip().lstrip("!~")
        lv = lv.strip() or ("0" if re.search(r"(_n|_ni|_b|n)$", n, re.I) or str(a["reset"])[0] in "!~" else "1")
        if n not in g.mod["ports"] or lv not in "01":
            names = ", ".join(sorted(set(map(bus_of, g.inputs.values()))))
            raise Fail(f"reset must be '<input port>=<active level 0|1>'; inputs: {names}")
        return n, lv, "given"
    seen = {}
    for f in g.ffs.values():
        for pin in "RS":
            b, pol = f[pin]
            if b in g.inputs:
                seen[(g.inputs[b], "1" if pol == "P" else "0")] = seen.get((g.inputs[b], "1" if pol == "P" else "0"),
                                                                           0) + 1
    if seen:
        (n, lv), _ = max(seen.items(), key=lambda t: t[1])
        return n, lv, "async reset of the registers"
    for n in g.inputs.values():
        if re.search(r"(^|_)(a?rst|reset|clear|clr)", n, re.I) and "[" not in n:
            return n, "0" if re.search(r"(_n|_ni|_b|rstn|resetn)$", n, re.I) else "1", "guessed from the port name"
    return None


def outname(port):
    return re.sub(r"[^0-9A-Za-z_]", "_", "out_" + port)


def miter_verilog(ports, nregs, reset, cycles, clock, with_regs):
    """clock: name of the only clock port, or None for several clocks (every step is then a tick of $global_clock)"""
    ins = {p: len(d["bits"]) for p, d in ports.items() if d["direction"] == "input"}
    outs = {p: len(d["bits"]) for p, d in ports.items() if d["direction"] != "input"}

    def esc(n):
        return n if re.fullmatch(r"[A-Za-z_]\w*", n) else f"\\{n} "
    v = ["module miter(" + ", ".join(f"input [{w - 1}:0] {esc(p)}" for p, w in ins.items()) + ");"]
    for p, w in outs.items():
        v.append(f"  wire [{w - 1}:0] {esc('gold_' + p)}, {esc('gate_' + p)};")
    if nregs:
        v.append(f"  (* keep *) wire [{nregs - 1}:0] gold__regs, gate__regs;")
    for m in ("gold", "gate"):
        con = [f".{esc(p)}({esc(p)})" for p in ins] + [f".{esc(p)}({esc(m + '_' + p)})" for p in outs]
        v.append(f"  {m} {m}_i({', '.join(con + ([f'.__regs({m}__regs)'] if nregs else []))});")
    v += ["  reg [7:0] t = 0;", f"  always @(posedge {esc(clock) if clock else 'gclk'}) if (t != 255) t <= t + 1;"]
    if not clock:
        v.insert(-1, "  (* gclk *) wire gclk;")
    if nregs:
        v.append("  initial assume (gold__regs == gate__regs);")
    if reset:
        v.append(f"  always @* if (t < {cycles}) assume ({esc(reset[0])} == 1'b{reset[1]});")
    v.append(f"  always @* if (t >= {cycles if reset else 0}) begin")
    v += [f"    {outname(p)}: assert ({esc('gold_' + p)} == {esc('gate_' + p)});" for p in outs]
    if nregs and with_regs:
        v.append("    registers: assert (gold__regs == gate__regs);")
    return "\n".join(v + ["  end", "endmodule", ""])


def t_equiv_check(a):
    gold, gate = files_arg(a, "gold"), files_arg(a, "gate")
    top = a.get("top")
    if not top:
        raise Fail("top is required (gate_top too when the second design's top has another name)")
    gtop = a.get("gate_top") or top
    timeout, depth = int(a.get("timeout_s") or 300), int(a.get("depth") or 20)
    folder = run_folder(a, gate, f"equiv_{top}")
    t0 = time.time()
    gm, gf, glib = prepare_side(gold, a, top, folder, "gold", timeout)
    hm, hf, hlib = prepare_side(gate, a, gtop, folder, "gate", timeout)
    g, h = Flat(gm), Flat(hm)
    eg, eh = Editor(g, "g"), Editor(h, "h")
    head = [f"gold: {top} ({len(gold)} file(s), {'netlist' if glib else gf + ' front end'})   "
            f"gate: {gtop} ({len(gate)} file(s), {'netlist' if hlib else hf + ' front end'})"
            + (f"   cells: {', '.join(os.path.basename(x) for x in dict.fromkeys(glib + hlib))}" if glib or hlib
               else "")]
    sig = [{p: (d["direction"], len(d["bits"])) for p, d in e.ports.items()} for e in (eg, eh)]
    if sig[0] != sig[1]:
        diff = [f"  {p}: gold {sig[0].get(p, 'missing')}, gate {sig[1].get(p, 'missing')}"
                for p in sorted(set(sig[0]) | set(sig[1])) if sig[0].get(p) != sig[1].get(p)]
        return {"text": "\n".join(["equivalence: NOT EQUIVALENT (the port lists differ, logic not compared)"] + head
                                  + ["port: (direction, width)"] + diff[:30]), "is_error": True}
    pairs = match_registers(g, h)
    nname = len(pairs)
    reset = guess_reset(a, g)
    pairs = match_by_function(g, h, pairs, reset)
    ug = [g.name(f["Q"]) for c, f in g.ffs.items() if c not in pairs]
    taken = {o for o, _ in pairs.values()}
    uh = [h.name(f["Q"]) for c, f in h.ffs.items() if c not in taken]
    boxes = {c.replace("/", "."): c for c in h.boxes}
    boxpairs = [(c, boxes[c.replace("/", ".")]) for c in g.boxes if c.replace("/", ".") in boxes]
    nbox = len(set(g.boxes)) + len(h.boxes) - 2 * len(boxpairs)
    if nbox:
        raise Fail(f"{nbox} black-box instance(s) exist in one design only: "
                   + ", ".join((sorted(set(g.boxes) ^ set(h.boxes)))[:10]))
    # full copies for the sequential check are taken before the registers are cut
    fg, fh = Editor(g, "g"), Editor(h, "h")
    regs = sorted(pairs, key=lambda c: g.name(g.ffs[c]["Q"]))
    rg, rh = [], []
    for c in regs:
        o, inverted = pairs[c]
        n = g.name(g.ffs[c]["Q"])
        eg.cut(c, n, False)
        eh.cut(o, n, inverted)
        rg.append(g.ffs[c]["Q"])
        rh.append(fh.inv(h.ffs[o]["Q"]) if inverted else h.ffs[o]["Q"])
    for c, o in boxpairs:
        eg.cut_box(c)
        eh.cut_box(o)
    for e, f in ((eg, eh), (eh, eg)):  # R/S/L pins exist on one side only when the register types differ
        for p in f.ports:
            e.ports.setdefault(p, {"direction": "output", "bits": ["0"]})
    cut, left = os.path.join(folder, "cut.json"), os.path.join(folder, "left.json")
    write_mods(cut, gold=eg.module(), gate=eh.module())
    if os.path.exists(left):
        os.remove(left)
    # -undef lets an x (don't care) of the RTL match anything; the plain pass then proves points where only the
    # netlist's x propagation is pessimistic
    code, log = run_yosys([f"read_json {cut}", "async2sync", "equiv_make gold gate equiv", "hierarchy -top equiv",
                           "equiv_simple -undef", "equiv_simple", "equiv_status", f"write_json {left}"],
                          timeout, folder, "cut")
    if code or not os.path.isfile(left):
        raise Fail(f"yosys equivalence step failed:\n  {yosys_errors(log)}\nlog: {folder}/cut.log")
    eq = json.load(open(left))["modules"]["equiv"]
    portbit = {}
    for p, d in eq["ports"].items():
        if d["direction"] == "output":
            for i, b in enumerate(d["bits"]):
                portbit.setdefault(b, f"{p}[{i}]" if len(d["bits"]) > 1 else p)
    points = [c["connections"] for c in eq["cells"].values() if c["type"] == "$equiv"]
    bad = sorted({portbit.get(c["Y"][0], "internal point") for c in points if c["A"] != c["B"]})
    if not points:
        raise Fail(f"no compare point was created: does {top} have outputs? log: {folder}/cut.log")
    head.append(f"registers: gold {len(g.ffs)}, gate {len(h.ffs)}, {nname} matched by name"
                + (f", {len(pairs) - nname} by function" if len(pairs) > nname else "")
                + (f"; only in gold: {bus_list(ug)}" if ug else "") + (f"; only in gate: {bus_list(uh)}" if uh else "")
                + (f"; {len(boxpairs)} black-box instance(s) matched, their contents not compared" if boxpairs else ""))
    head.append(f"compare points: {len(points)} (outputs, next state, clock and reset pin of every matched register), "
                f"{len(points) - len(bad)} proven")
    dead = eg.undriven()
    if dead:
        head.append(f"warning: {len(dead)} compare point(s) have no driver in gold and match anything: "
                    f"{bus_list(dead, 6)}")
    noreset = [c for c in regs if g.ffs[c]["R"][0] == "0" and g.ffs[c]["S"][0] == "0"]
    if noreset:
        head.append(f"note: {len(noreset)} register(s) without async reset are assumed to start with equal contents")
    if not bad:
        return {"text": "\n".join(["equivalence: EQUIVALENT"] + head + [f"{time.time() - t0:.0f} s, files: {folder}"])}

    lines = [f"  {point_text(p)}" for p in bad]
    body = [f"unproven points ({len(bad)}):"] + lines[:40] + ([f"  ... {len(lines) - 40} more"] if len(lines) > 40
                                                              else [])
    if any("x" in v for c in gm["cells"].values() for v in c["connections"].values()):
        body.append("note: the gold design assigns x (don't care) values; a difference that appears only there is "
                    "not a bug")
    ports = {p: d for p, d in gm["ports"].items() if not re.fullmatch(POWER, p)}

    def report(verdict, *more, error=True):
        return {"text": "\n".join([f"equivalence: {verdict}"] + head + list(more) + [
            f"{time.time() - t0:.0f} s, files: {folder}"]), "is_error": error}

    # a point whose logic depends on primary inputs only cannot be excused by an unreachable register state
    direct = []
    for p in bad:
        port = p if p in eg.ports else bus_of(p)
        (i1, o1), (i2, o2) = eg.cone(port), eh.cone(port)
        if not o1 and not o2 and (i1 | i2) <= set(ports):
            direct.append(f"  {point_text(p)}: gold depends on {', '.join(sorted(i1)) or 'a constant'}, "
                          f"gate on {', '.join(sorted(i2)) or 'a constant'}" + (
                              " (other polarity or function)" if i1 == i2 else ""))
    if direct:
        return report("NOT EQUIVALENT", f"{len(direct)} point(s) are different functions of the input ports:",
                      *direct[:30], *body)
    if boxpairs:
        return report("UNPROVEN (black boxes prevent a reachability check)", *body)

    cycles = int(a.get("reset_cycles") or 2)
    fg.ports["__regs"], fh.ports["__regs"] = ({"direction": "output", "bits": b} for b in (rg, rh))
    if not regs:
        del fg.ports["__regs"], fh.ports["__regs"]
    full = os.path.join(folder, "full.json")
    write_mods(full, gold=fg.module(), gate=fh.module())
    clocks = {f["C"] for f in g.ffs.values()} | {("gate", f["C"][1]) for f in h.ffs.values()}
    names = {g.inputs.get(f["C"][0]) for f in g.ffs.values()}
    single = len(names) == 1 and None not in names and all(pol == "P" for _, pol in clocks)
    clock = names.pop() if single and not any(p.endswith(".c") for p in bad) else None
    ticks = 1 if clock else 2  # $global_clock steps per clock period
    share = int(max(40, timeout - (time.time() - t0)) / 2)

    def miter(name, with_regs, mode, engines, tmo, steps=depth * ticks, mods=full):
        vf = os.path.join(folder, name + ".v")
        open(vf, "w").write(miter_verilog(ports, len(regs), reset, cycles * ticks, clock, with_regs))
        res = run_sby(folder, name, mode, steps, engines, [f"read_json {mods}", f"read_verilog -sv -formal {vf}",
                                                           "prep -flatten -top miter"], tmo, [] if clock
                      else ["multiclock on"])
        res["fails"] = {x["name"].split(".", 1)[-1].strip("\\ "): x for x in res["rows"]
                        if x["status"] == "FAIL" and x["kind"] == "ASSERT" and "induct" not in (x["trace"] or "")}
        return res

    def evidence(x, outs):
        vcd = x["trace"] if os.path.isabs(x["trace"]) else os.path.join(folder, x["trace"])
        if not os.path.isfile(vcd):
            return []
        show = [f"miter.{p}" for p in ports if ports[p]["direction"] == "input"]
        show += [f"miter.{s}_{k}" for k in ports for s in ("gold", "gate") if outname(k) in outs]
        out = [f"counterexample: {vcd}", trace_table(vcd, (), show, 8, 40)]
        times, sigs = read_trace(vcd)
        v = {n: value_at(ch, times[-1][1]) for sc, n, _, ch in sigs if n in ("gold__regs", "gate__regs")}
        if len(v) == 2:
            x, y = (v[k].rjust(len(regs), "0")[::-1] for k in ("gold__regs", "gate__regs"))
            diff = [g.name(g.ffs[c]["Q"]) for i, c in enumerate(regs) if x[i] != y[i]]
            if diff:
                out.append(f"registers that differ at step {times[-1][0]}: {bus_list(diff)}")
        return out

    where = (f"reachability: {depth} cycles " + (f"from reset ({reset[0]}={reset[1]} for {cycles} cycles, {reset[2]})"
                                                 if reset
             else "from an arbitrary common register state: no reset found, pass reset='<port>=<level>'"))
    loose = [c for c in g.ffs if c not in pairs and g.ffs[c]["R"][0] == "0" == g.ffs[c]["S"][0]]
    regs_differ = False
    for mode, engines in (("bmc", ["smtbmc --keep-going yices"]),
                          ("prove", ["abc pdr"] if not clock else ["smtbmc yices", "abc pdr"])):
        res = miter("miter_" + mode, not regs_differ, mode, engines, share)
        if res["status"] == "ERROR" and mode == "bmc":
            raise Fail(f"SymbiYosys failed on the miter:\n  {yosys_errors(res['log'])}\nlog: {res['dir']}/logfile.txt")
        outs = {k: v for k, v in res["fails"].items() if k.startswith("out_")}
        if outs and loose:
            # unmatched registers without async reset power up with free contents: does gold even agree with itself?
            both = os.path.join(folder, "self.json")
            write_mods(both, gold=fg.module(), gate=fg.module())
            steps = max(int(v["depth"] or 0) for v in outs.values()) + 1
            s = miter("miter_self", False, "bmc", ["smtbmc --keep-going yices"], 120, steps, both)
            outs = {} if s["status"] not in ("PASS", "FAIL") else {k: v for k, v in outs.items() if k not in s["fails"]}
            if not outs:
                return report("UNPROVEN (the outputs depend on power-up contents of registers that could not be "
                              "matched)",
                              where, *body, "registers without async reset and without a partner: "
                              + bus_list([g.name(g.ffs[c]["Q"]) for c in loose]),
                              "next: give both designs the same register names, or initialise these registers")
        if outs:
            first = min(outs.values(), key=lambda v: int(v["depth"] or 0))
            return report("NOT EQUIVALENT" + ("" if reset else " (from a common state that may be unreachable: no "
                                                               "reset known)"),
                          "outputs differ: " + ", ".join(f"{k[4:]} at step {v['depth']}" for k, v in outs.items()),
                          where, *body, *evidence(first, outs))
        if "registers" in res["fails"]:
            regs_differ = True
            x = res["fails"]["registers"]
            if reset and not ug and not uh:
                return report(f"NOT EQUIVALENT at register level: matched registers hold different values at step "
                              f"{x['depth']} "
                              "after reset", "no output differs up to that step (a larger depth shows it at an output)",
                              where, *body, *evidence(x, {}))
        if mode == "prove" and res["status"] == "PASS":
            start = (f"after reset, {reset[0]}={reset[1]} for {cycles} cycles" if reset else
                     "from any common register state")
            return report(f"EQUIVALENT (outputs proven equal for all time {start})",
                          f"{len(bad)} compare point(s) differ only in unreachable states or because the state "
                          f"encoding "
                          "differs; the sequential proof (k-induction / PDR) closed them", error=False)
    hint = ("registers were renamed, merged or re-encoded (FSM recoding?): give both designs the same register names, "
            "or synthesize with -nofsm" if ug or uh else
            "the points differ for some register state, but no such state was reached: a bug behind a long input "
            "sequence "
            "(raise depth), or logic that relies on unreachable states")
    return report("UNPROVEN", f"{where}: no output difference found; full sequential proof did not finish", *body,
                  f"reason: {hint}")


# ---------------------------------------------------------------- clock domain crossings

def comb_sources(flat):
    """Function bit -> frozenset of the flip-flop cells and input ports ('port:name') its logic depends on."""
    q = {f["Q"]: cn for cn, f in flat.ffs.items()}
    memo = {}

    def src(goal):
        stack = [goal]
        while stack:
            b = stack[-1]
            if b in memo:
                stack.pop()
            elif not isinstance(b, int):
                memo[b] = frozenset()
            elif b in q:
                memo[b] = frozenset([q[b]])
            elif b in flat.inputs:
                memo[b] = frozenset(["port:" + flat.inputs[b]])
            else:
                c = flat.cells.get(flat.driver.get(b, (None,))[0])
                if not c or not c["type"].startswith("$"):
                    memo[b] = frozenset(["box:" + flat.name(b)] if c else [])
                    continue
                ins = [x for pin, bits in c["connections"].items() if c["port_directions"][pin] != "output"
                       for x in bits]
                todo = [x for x in ins if x not in memo and x not in stack]
                if todo:
                    stack += todo
                else:
                    memo[b] = frozenset().union(*(memo.get(x, frozenset()) for x in ins))
        return memo[goal]
    return src


class Cdc:
    def __init__(self, flat, groups):
        self.f, self.src, self.groups = flat, comb_sources(flat), groups
        self.q = {f["Q"]: cn for cn, f in flat.ffs.items()}
        self.clockports = set(groups)
        for f in flat.ffs.values():
            b = self.through(f["C"][0])
            if b in flat.inputs:
                self.clockports.add(flat.inputs[b])
        self.dom, self.derived = {}, {}
        for cn in flat.ffs:
            self.domain(cn)
        self.readers = flat.readers()

    def through(self, b):
        """Follow buffers and inverters back to the net that really drives b."""
        while True:
            c = self.f.cells.get(self.f.driver.get(b, (None,))[0])
            if not c or c["type"] not in ("$_BUF_", "$_NOT_"):
                return b
            b = c["connections"]["A"][0]

    def domain(self, cn, depth=0):
        """Clock domain of a flip-flop: divided and gated clocks belong to the clock they are made from."""
        if cn in self.dom:
            return self.dom[cn]
        self.dom[cn] = "?"  # breaks loops of a divider that clocks itself
        b = self.through(self.f.ffs[cn]["C"][0])
        name = self.f.name(b)
        if name in self.groups:
            d = self.groups[name]
        else:
            r = sorted({self.groups.get(x, x) for x in self.clock_roots(b, depth)} - {"?"}) or [name]
            d = r[0] if len(r) == 1 else "mux(" + ",".join(r) + ")"
            if b not in self.f.inputs:
                self.derived[name] = d
        self.dom[cn] = d
        return d

    def clock_roots(self, b, depth):
        """Clocks a clock net is made from: through dividers, both legs of a clock multiplexer, and gating logic (where
        inputs that are not used as a clock anywhere count as enables)."""
        b = self.through(b)
        if b in self.f.inputs:
            return {self.f.inputs[b]}
        if b in self.q:
            return {self.domain(self.q[b], depth + 1)} if depth < 200 else {"?"}
        c = self.f.cells.get(self.f.driver.get(b, (None,))[0])
        if not c or not c["type"].startswith("$"):
            return {self.f.name(b)}
        con = c["connections"]
        if c["type"] in ("$_MUX_", "$_NMUX_"):
            return self.clock_roots(con["A"][0], depth) | self.clock_roots(con["B"][0], depth)
        s = self.src(b)
        ports = {x.split(":", 1)[1] for x in s if x.startswith(("port:", "box:"))}
        return (ports & self.clockports) or {self.domain(x, depth + 1) for x in s if x in self.f.ffs
                                             and depth < 200} or ports

    def foreign(self, b, d):
        return {s for s in self.src(b) if s in self.f.ffs and self.dom[s] != d}

    def next_stage(self, cn):
        """The one register fed by this one without logic (a sync reset or set gate is allowed), else None."""
        loads, todo, seen = set(), [(self.f.ffs[cn]["Q"], 0)], set()
        while todo:
            b, gates = todo.pop()
            for cell, pin in self.readers.get(b, []):
                if cell is None or (cell, pin) in seen:
                    if cell is None:
                        return None, "drives an output port directly"
                    continue
                seen.add((cell, pin))
                t = self.f.cells[cell]["type"]
                if cell in self.f.ffs:
                    if pin != "D":
                        return None, "drives a clock, reset or enable pin"
                    loads.add(cell)
                elif t in ("$_BUF_", "$_NOT_") or t in ("$_AND_", "$_ANDNOT_", "$_OR_", "$_ORNOT_") and not gates:
                    other = [x for p, v in self.f.cells[cell]["connections"].items() if p != pin and p != "Y"
                             for x in v]
                    if any(cn in self.src(x) or self.foreign(x, self.dom[cn]) for x in other):
                        return None, "drives logic before a second register"
                    todo.append((self.f.cells[cell]["connections"]["Y"][0], gates + (t not in ("$_BUF_", "$_NOT_"))))
                else:
                    return None, "drives logic before a second register"
        same = [x for x in loads if self.dom[x] == self.dom[cn]]
        if len(loads) != 1 or not same:
            return None, "has no second register behind it" if not loads else f"fans out to {len(loads)} registers"
        return same[0], ""

    def chain(self, cn):
        n, why = 1, ""
        seen = {cn}
        while n < 8:
            cn, w = self.next_stage(cn)
            if not cn or cn in seen:
                why = why or w
                break
            seen.add(cn)
            n += 1
        return n, why

    def qualified(self, b, cn, d):
        """True if foreign data reaches b only through multiplexers whose select belongs to the destination domain."""
        todo, muxed = [b], False
        while todo:
            b = self.through(todo.pop())
            if b in self.q or not self.foreign(b, d):
                continue
            c = self.f.cells[self.f.driver[b][0]]
            if c["type"] not in ("$_MUX_", "$_NMUX_") or self.foreign(c["connections"]["S"][0], d):
                return False
            if any(s in self.f.ffs for s in self.src(c["connections"]["S"][0])):
                muxed = True
            todo += [c["connections"]["A"][0], c["connections"]["B"][0]]
        return muxed

    def gray(self, cells):
        """True if the source is loaded with x ^ (x >> 1): n-1 XOR gates over n nets, each net shared by two."""
        xors = {}  # output net -> input nets
        for cn in cells:
            todo, seen = [self.f.ffs[cn]["D"][0]], set()
            while todo:  # look behind load-enable multiplexers and a sync reset gate
                b = self.through(todo.pop())
                c = self.f.cells.get(self.f.driver.get(b, (None,))[0])
                if not c or b in seen or b in self.q:
                    continue
                seen.add(b)
                if c["type"] == "$_XOR_":
                    xors[b] = [self.through(c["connections"][x][0]) for x in "AB"]
                elif c["type"] in ("$_MUX_", "$_AND_", "$_ANDNOT_"):
                    todo += [c["connections"][x][0] for x in "AB"]
        used = {x for v in xors.values() for x in v}
        ins = [x for out, v in xors.items() if out not in used
               for x in v]  # the top bit may itself come from an adder XOR
        n = len(ins) // 2
        return n == len(cells) - 1 > 0 and len(set(ins)) == n + 1 and max(ins.count(x) for x in ins) == 2 - (n == 1)

    def crossings(self):
        """rows {kind, src, dst, from, to, note, loc}; one row per pair of source and destination register."""
        g = {}
        for cn, f in self.f.ffs.items():
            d = self.dom[cn]
            fr = self.foreign(f["D"][0], d)
            if fr:
                n, why = self.chain(cn)
                if len(fr) == 1 and n >= 2:
                    kind, note = "sync", f"{n} register stages"
                elif self.qualified(f["D"][0], cn, d):
                    kind, note = "qualified", "loaded or selected under control of the destination domain"
                elif n >= 2:
                    kind, note = "logic", f"logic of {len(fr)} source registers in front of the synchronizer can glitch"
                else:
                    kind, note = "missing", "no synchronizer: the first register " + (why or "has no second stage")
                self.add(g, kind, fr, cn, note)
            for pin, what in (("R", "reset"), ("S", "set")):
                b = f[pin][0]
                fr = self.foreign(b, d) if isinstance(b, int) else set()
                if fr:
                    ok = not isinstance(f["D"][0], int) or any(
                        x in self.f.ffs and self.dom[x] == d and self.f.ffs[x][pin][0] == b and not isinstance(
                            self.f.ffs[x]["D"][0], int) for x in self.src(f["D"][0]))
                    self.add(g, "rstsync" if ok else "reset", fr, cn, "reset synchronizer" if ok else
                             f"async {what} comes from another clock domain and is released without a synchronizer")
        rows = []
        for (kind, s, dst, a, b), v in g.items():
            if kind == "sync" and len(v["src"]) > 1:
                gray = self.gray(sorted(v["src"]))
                kind = "gray" if gray else "multibit"
                v["note"] += ("; source looks Gray coded" if gray else
                              "; the bits can arrive in different cycles: use a Gray code, handshake or async FIFO")
            rows.append({"kind": kind, "pairs": {(n, dst) for n in s.split(" ")}, "from": a, "to": b,
                         "note": v["note"], "loc": v["loc"],
                         "src": bus_list(sorted(self.f.name(self.f.ffs[x]["Q"]) for x in v["src"]), 4),
                         "dst": bus_list(sorted(self.f.name(self.f.ffs[x]["Q"]) for x in v["dst"]), 4)})
        return rows

    def add(self, g, kind, srcs, dst, note):
        d = bus_of(self.f.name(self.f.ffs[dst]["Q"]))
        names = sorted({bus_of(self.f.name(self.f.ffs[s]["Q"])) for s in srcs})
        key = (kind, " ".join(names), d, ",".join(sorted({self.dom[s] for s in srcs})), self.dom[dst])
        e = g.setdefault(key, {"src": set(), "dst": set(), "note": note, "loc": ""})
        e["src"] |= srcs
        e["dst"].add(dst)
        m = re.match(r"(.*?:\d+)", self.f.ffs[dst]["src"].split("|")[0])
        e["loc"] = e["loc"] or (m.group(1) if m else "")


def opencdc_findings(files, a, top, folder, timeout):
    """(rows (rule, severity, src, dst, reason), note) from OpenCDC"""
    out = os.path.join(folder, "opencdc.json")
    if os.path.exists(out):
        os.remove(out)
    cmd = ["opencdc", "check", "--top", top, "--format", "json", "--out", out]
    for d in as_list(a.get("include_dirs")):
        cmd += ["--incdir", apath(d)]
    for d in as_list(a.get("defines")):
        cmd += ["--define", d]
    if a.get("constraints"):
        cmd += ["--constraints", need_file(apath(a["constraints"]), "constraints")]
    try:
        _, log = run_group(cmd + files, timeout, cwd=folder)
        d = json.load(open(out))
    except (Fail, OSError, ValueError):
        return [], "OpenCDC second opinion: did not run on this design"
    rows = [(f["rule_id"] + " " + f["rule_name"], f["severity"], f["source"].split(".", 1)[-1],
             f["dest"].split(".", 1)[-1],
             f["reason"]) for f in d.get("findings", []) if f["severity"] in ("error", "warning")
            and f["rule_id"] != "CDC013"]
    skipped = len(re.findall("Skipped procedural block", log))
    return rows, f"OpenCDC second opinion: {len(rows)} finding(s)" + (f", it skipped {skipped} block(s)" if skipped
                                                                      else "")


def t_cdc_check(a):
    files, top = files_arg(a), a.get("top")
    if not top:
        raise Fail("top is required")
    folder, timeout = run_folder(a, files, "cdc"), int(a.get("timeout_s") or 300)
    front, mods, _ = load_design(files, a, top, [f"hierarchy -check -top {top}"] + FLATTEN_CDC, folder, f"{top}_cdc",
                                 timeout=timeout)
    flat = Flat(mods.get(top) or next(iter(mods.values())))
    groups = {}
    for g in as_list(a.get("clocks")):  # 'clk_a' or 'clk_a=clk_div=clk_x': clocks that are synchronous to each other
        names = [x for x in g.split("=") if x]
        for n in names:
            if n not in flat.inputs.values() and not any(n in v for v in flat.names.values()):
                raise Fail(f"clock '{n}' is neither an input port nor a net of {top}")
            groups[n] = names[0]
    if not flat.ffs:
        return {"text": f"cdc: NOTHING CHECKED: {top} has no registers", "is_error": True}
    c = Cdc(flat, groups)
    count = {}
    for d in c.dom.values():
        count[d] = count.get(d, 0) + 1
    rows = c.crossings()
    bad = [r for r in rows if r["kind"] in ("missing", "logic", "reset")]
    review = [r for r in rows if r["kind"] in ("multibit", "qualified")]
    good = [r for r in rows if r["kind"] in ("sync", "gray", "rstsync")]
    if len(count) < 2:
        verdict = f"nothing to check: all {len(flat.ffs)} register bits run on one clock domain"
    elif bad:
        verdict = f"FAIL: {len(bad)} unsafe crossing(s), {len(review)} to review, {len(good)} synchronized"
    elif review:
        verdict = (f"REVIEW: no missing synchronizer, {len(review)} crossing(s) need a protocol check, "
                   f"{len(good)} synchronized")
    else:
        verdict = (f"PASS: {len(good)} crossing(s), all synchronized" if rows else
                   "PASS: no crossing between the clock domains")
    r = [f"cdc check of {top}: {verdict}",
         "register bits per clock domain: " + ", ".join(f"{k} {v}" for k,
                                                        v in sorted(count.items(), key=lambda t: -t[1]))
         + f"   (front end: {front})"]
    if c.derived:
        r.append("derived clocks: " + ", ".join(f"{k} (domain {v})" for k, v in list(c.derived.items())[:8])
                 + "   treated as synchronous to their source")
    label = {"missing": "UNSYNCHRONIZED", "logic": "LOGIC BEFORE SYNC", "reset": "RESET CROSSING",
             "multibit": "MULTI-BIT",
             "qualified": "QUALIFIED", "sync": "ok", "gray": "ok (Gray)", "rstsync": "ok (reset)"}
    lim = int(a.get("max_rows") or 40)
    for x in (bad + review + good)[:lim]:
        r.append(f"  {label[x['kind']]:17s} {x['src']} ({x['from']}) -> {x['dst']} ({x['to']})  "
                 f"{x['loc']}  {x['note']}")
    if len(rows) > lim:
        r.append(f"  ... {len(rows) - lim} more")
    if any(x["kind"] == "qualified" for x in review):
        r.append("QUALIFIED = safe only if the source is stable while the (synchronized) enable or read address "
                 "selects it, "
                 "as in an async FIFO or a handshake")
    vlog = [f for f in files if not is_vhdl(f)]
    if len(count) > 1 and vlog and a.get("second_opinion", True):
        extra, note = opencdc_findings(vlog, a, top, folder, min(timeout, 120))
        seen = set().union(*(x["pairs"] for x in bad + review))
        new = [e for e in extra if (bus_of(e[2]), bus_of(e[3])) not in seen]
        r.append(note + (f", {len(new)} on crossings judged ok or not seen above:" if new else (
            ", all listed above" if extra else " (it does not see registers assigned through a concatenation, or "
                                               "crossings "
            "behind an enable, a wire or a reset)")))
        r += [f"  {e[0]} ({e[1]}): {e[2]} -> {e[3]}" for e in new[:15]]
    r.append("not checked: top-level inputs (their clock is unknown), reconvergence of separately synchronized signals")
    return {"text": "\n".join(r), "is_error": bool(bad)}


# ---------------------------------------------------------------- SystemVerilog lint

VERIBLE_RTL = {"always-comb", "always-comb-blocking", "always-ff-non-blocking", "case-missing-default",
               "forbid-defparam",
               "undersized-binary-literal", "truncated-numeric-literal", "suspicious-semicolon", "void-cast",
               "v2001-generate-begin", "explicit-function-lifetime", "explicit-task-lifetime",
               "forbid-implicit-declarations",
               "generate-label", "module-port", "module-parameter", "plusarg-assignment",
               "invalid-system-task-function"}


def t_sv_lint(a):
    files, top = [f for f in files_arg(a) if not is_vhdl(f)], a.get("top")
    if not files:
        raise Fail("sv_lint reads Verilog and SystemVerilog only; vhdl_sim analyses VHDL")
    timeout, waive = int(a.get("timeout_s") or 120), set(as_list(a.get("waive")))
    lim = int(a.get("max_per_rule") or 5)
    tmp = tempfile.mkdtemp(prefix="iic_svlint_")
    js = os.path.join(tmp, "slang.json")
    try:
        cmd = ["slang", "--diag-json", js, "--diag-abs-paths", "-Wextra", "-Wconversion", "-Wunused",
               "--error-limit=200"]
        cmd += ["--top", top] if top else ["--lint-only"]
        cmd += [x for d in as_list(a.get("include_dirs")) for x in ("-I", apath(d))]
        cmd += [x for d in as_list(a.get("defines")) for x in ("-D", d)]
        code, log = run_group(cmd + as_list(a.get("extra_args")) + files, timeout)
        if not os.path.isfile(js):
            raise Fail(f"slang did not run (exit {code}):\n{tail(log, 15)}")
        diags = json.load(open(js))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    rules, style = {}, {}
    nerr = 0

    def add(table, key, sev, loc, msg):
        table.setdefault((0 if sev == "error" else 1, key), []).append((loc, msg))
    for d in diags:
        opt = d.get("optionName") or d.get("code", "error")
        if d["severity"] not in ("error", "fatal", "warning") or opt in waive:
            continue
        err = d["severity"] != "warning"
        nerr += err
        add(rules, f"slang {opt}", "error" if err else "warning", d.get("location", "?"), d["message"])
    if code and not nerr:
        raise Fail(f"slang failed (exit {code}) without a diagnostic:\n{tail(log, 15)}")
    vcode, vlog = run_group(["verible-verilog-lint"] + files, timeout)
    nver = 0
    for line in vlog.splitlines():
        m = re.match(r"(.+?):(\d+):(\d+)[-:\d]*: (.*)$", line)
        if not m:
            continue
        nver += 1
        loc, msg = f"{m.group(1)}:{m.group(2)}:{m.group(3)}", m.group(4)
        rule = re.search(r"\[([\w-]+)\]$", msg)
        if not rule:
            nerr += 1
            add(rules, "verible syntax", "error", loc, msg)
        elif rule.group(1) not in waive:
            add(rules if rule.group(1) in VERIBLE_RTL else style, f"verible {rule.group(1)}", "warning", loc,
                re.sub(r"\s*\[Style:.*", "", msg))
    if vcode and not nver:
        raise Fail(f"verible-verilog-lint failed (exit {vcode}):\n{tail(vlog, 10)}")
    nwarn = sum(len(v) for (e, _), v in rules.items() if e)
    r = [f"sv_lint of {len(files)} file(s): " + (f"FAIL, {nerr} error(s)" if nerr else "no errors")
         + f", {nwarn} warning(s)"
         + f", {sum(map(len, style.values()))} style remark(s)   (slang elaboration{' of ' + top if top else ', no '
                                                                                                             'top '
                                                                                                             'given'}"
         " + verible rules)"]
    if waive:
        r.append("waived: " + ", ".join(sorted(waive)))
    for (e, key), v in sorted(rules.items(), key=lambda t: (t[0][0], -len(t[1]))):
        r.append(f"{'ERROR  ' if e == 0 else 'warning'} {key}: {len(v)}")
        r += [f"    {loc}  {msg}" for loc, msg in v[:lim]] + ([f"    ... {len(v) - lim} more"] if len(v) > lim else [])
    if style:
        r.append("style (verible, one example each): " + "; ".join(
            f"{k[8:]} x{len(v)} ({v[0][0]})" for (_, k), v in sorted(style.items(), key=lambda t: -len(t[1]))[:15]))
    if a.get("format"):
        done, same, failed = [], [], []
        for f in files:
            old = open(f, errors="replace").read()
            if any("verible syntax" in k and any(loc.startswith(f + ":") for loc, _ in v) for (_, k),
                   v in rules.items()):
                failed.append(f)
                continue
            c, _ = run_group(["verible-verilog-format", "--inplace", f], timeout)
            (failed if c else same if open(f, errors="replace").read() == old else done).append(f)
        r.append(f"formatted in place: {', '.join(done) or 'none'}; already formatted: {len(same)}"
                 + (f"; NOT formatted (syntax error): {', '.join(failed)}" if failed else ""))
    return {"text": "\n".join(r), "is_error": nerr > 0}


# ---------------------------------------------------------------- cocotb

COCOTB_DRIVER = r'''
import json, sys
from cocotb_tools.runner import get_runner
c = json.load(open(sys.argv[1]))
r = get_runner(c["sim"])
r.build(sources=c["sources"], hdl_toplevel=c["top"], build_dir=c["build"], build_args=c["build_args"],
        includes=c["includes"],
        defines=c["defines"], parameters=c["parameters"], always=True, waves=c["waves"], timescale=c["timescale"])
print("@@BUILD_OK@@", flush=True)
r.test(hdl_toplevel=c["top"], test_module=c["module"], build_dir=c["build"], test_dir=c["build"],
       testcase=c["testcase"],
       waves=c["waves"], results_xml=c["xml"], plusargs=c["plusargs"], parameters=c["parameters"], seed=c["seed"],
       timescale=c["timescale"], test_args=c["test_args"])
'''


def fst_to_vcd(f):
    v = os.path.splitext(f)[0] + ".vcd"
    code, _, _ = sh(["fst2vcd", "-f", f, "-o", v], timeout=300)
    return v if code == 0 and os.path.isfile(v) else f


def t_cocotb_run(a):
    files, top = files_arg(a), a.get("top")
    if not top or not a.get("test_module"):
        raise Fail("top (the HDL module) and test_module (the Python file or module with the @cocotb.test() "
                   "functions) are "
                   "required")
    vhdl = all(is_vhdl(f) for f in files)
    if not vhdl and any(is_vhdl(f) for f in files):
        raise Fail("no simulator in this image runs mixed VHDL and Verilog: convert the VHDL with hdl_convert first")
    sim = (a.get("simulator") or ("ghdl" if vhdl else "icarus")).lower()
    sim = {"iverilog": "icarus"}.get(sim, sim)
    if sim not in (("ghdl", "nvc") if vhdl else ("icarus", "verilator")):
        raise Fail(f"simulator={sim} cannot read these files: use {'ghdl or nvc' if vhdl else 'icarus or verilator'}")
    mods, dirs = [], []
    for m in as_list(a["test_module"]):
        p = apath(m if m.endswith(".py") else m.replace(".", "/") + ".py")
        if os.path.isfile(p):
            dirs.append(os.path.dirname(p))
            mods.append(os.path.splitext(os.path.basename(p))[0])
        elif m.endswith(".py"):
            raise Fail(f"test module not found: {p}")
        else:
            near = os.path.join(os.path.dirname(files[0]), m + ".py")
            dirs += [os.path.dirname(near)] if os.path.isfile(near) else []
            mods.append(m)
    build = apath(a.get("run_dir")) or os.path.join(dirs[0] if dirs else os.getcwd(), f"cocotb_{top}_{sim}")
    shutil.rmtree(build, ignore_errors=True)
    os.makedirs(build)
    xml, waves = os.path.join(build, "results.xml"), bool(a.get("waves"))
    std = vhdl_std(a) if vhdl else ""
    params = params_cmd(a, top)[0]
    vcd = os.path.join(build, top + ".vcd")
    cfg = {"sim": sim, "sources": files, "top": top, "build": build, "module": mods, "xml": xml, "waves": waves
           and sim != "ghdl",
           "includes": [apath(d) for d in as_list(a.get("include_dirs"))], "parameters": params, "seed": a.get("seed"),
           "defines": dict((d.split("=", 1) + [""])[:2] if "=" in d else (d, "1") for d in as_list(a.get("defines"))),
           "plusargs": [p if p[0] in "+-" else "+" + p for p in as_list(a.get("plusargs"))],
           "testcase": as_list(a.get("testcase")) or None,
           "timescale": None if vhdl else ["1ns", "1ps"], "test_args": [],
           "build_args": {"ghdl": [f"--std={std}"], "nvc": [f"--std={NVC_STD.get(std)}"],
                          "verilator": ["--timing", "-Wno-fatal"]}.get(sim, []) + as_list(a.get("build_args"))}
    if sim == "ghdl" and waves:
        cfg["plusargs"].append(f"--vcd={vcd}")
    drv, cj = os.path.join(build, "run.py"), os.path.join(build, "run.json")
    open(drv, "w").write(COCOTB_DRIVER)
    json.dump(cfg, open(cj, "w"))
    t0 = time.time()
    env = {"PYTHONPATH": ":".join(dirs + [os.environ.get("PYTHONPATH", "")]).strip(":"), "COCOTB_ANSI_OUTPUT": "0",
           "NO_COLOR": "1"}
    code, log = run_group([sys.executable, drv, cj], int(a.get("timeout_s") or 600), cwd=build, env=env)
    logf = os.path.join(build, "run.log")
    open(logf, "w").write(log)
    clean = [l for l in log.splitlines() if not l.startswith("%Warning")]
    if "@@BUILD_OK@@" not in log:
        errs = [l for l in clean if re.search(r"error", l, re.I) and "RuntimeError" not in l and "raise " not in l]
        raise Fail(f"{sim} could not build {top}:\n  " + "\n  ".join(errs[:15] or clean[-15:]) + f"\nlog: {logf}")
    if not os.path.isfile(xml):
        errs = [l.strip() for l in clean if re.search(r"error|fatal|critical", l, re.I)]
        raise Fail(f"the simulation ended without a results file, so no test verdict exists (exit {code}):\n  "
                   + "\n  ".join(errs[-12:] or clean[-15:]) + f"\nlog: {logf}")
    tests = ET.parse(xml).getroot().findall(".//testcase")
    if not tests:
        raise Fail(f"no test ran: {', '.join(mods)} contains no @cocotb.test() function"
                   + (f" matching testcase={a['testcase']}" if a.get("testcase") else "") + f"\nlog: {logf}")
    rows, count = [], {"PASS": 0, "FAIL": 0, "SKIP": 0}
    for t in tests:
        p = {x.get("name"): x.get("value") for x in t.iter("property")}
        bad = t.find("failure") if t.find("failure") is not None else t.find("error")
        st = "FAIL" if bad is not None else "SKIP" if t.find("skipped") is not None else "PASS"
        count[st] += 1
        rows.append(f"  {st}  {t.get('classname')}.{t.get('name')}  {float(p.get('sim_time_duration') or 0):.6g} "
                    f"{p.get('sim_time_unit', 'ns')} simulated")
        if bad is not None:
            tb = (bad.text or "").splitlines()
            at = [i for i, l in enumerate(tb) if re.match(r'\s*File ".*", line \d+', l)
                  and any(d in l for d in dirs or ["/"])]
            if at:
                m = re.match(r'\s*File "(.*)", line (\d+)', tb[at[-1]])
                text = tb[at[-1] + 1].strip() if at[-1] + 1 < len(tb) else ""
                rows.append(f"        {m.group(1)}:{m.group(2)}: {text}")
            rows.append(f"        {bad.get('type', '')}: " + "\n        ".join((bad.get("message")
                                                                                or "").splitlines()[:3]))
    head = ("FAIL" if count["FAIL"] else "PASS" if count["PASS"] else "NOTHING RAN (all tests skipped)")
    r = [f"cocotb {top} on {sim}: {head}, {count['PASS']} passed, {count['FAIL']} failed, {count['SKIP']} skipped, "
         f"{time.time() - t0:.1f} s"] + rows
    seed = re.search(r"(?:RANDOM_SEED=|random_seed\D+)(\d+)", log)
    if count["FAIL"] and seed:
        r.append(f"random seed: {seed.group(1)} (pass seed={seed.group(1)} to repeat the run)")
    if waves:
        found = [f for f in glob.glob(os.path.join(build, "*")) if f.endswith((".fst", ".vcd", ".ghw"))]
        found = [fst_to_vcd(f) if f.endswith(".fst") else f for f in found]
        r.append("waveform: " + (", ".join(sorted(set(found))) + "  (plot_waveforms can draw it)" if found
                                 else "none was written"))
    r.append(f"results: {xml}   log: {logf}")
    return {"text": "\n".join(r), "is_error": not count["PASS"] or count["FAIL"] > 0}


# ---------------------------------------------------------------- VHDL simulation

def vhdl_order(files, std, top, folder):
    """Analysis order found by GHDL (the given order if it cannot be determined)."""
    lib = tempfile.mkdtemp(prefix="order_", dir=folder)
    try:
        opt = [f"--std={std}", f"--workdir={lib}", "-fsynopsys"]
        # relative paths: --elab-order prints nothing for files that were imported with absolute ones
        sh(["ghdl", "-i"] + opt + [os.path.relpath(f, folder) for f in files], timeout=60, cwd=folder)
        code, so, _ = sh(["ghdl", "--elab-order"] + opt + [top], timeout=60, cwd=folder)
        order = [apath(l.strip(), folder) for l in so.splitlines() if l.strip()]
        return order if code == 0 and order and set(order) <= set(files) else files
    finally:
        shutil.rmtree(lib, ignore_errors=True)


def t_vhdl_sim(a):
    files, top = files_arg(a), a.get("top")
    if not top:
        raise Fail("top is required: the testbench entity")
    if not all(is_vhdl(f) for f in files):
        raise Fail("vhdl_sim takes VHDL files only; use verilog_sim for Verilog")
    sim, std = (a.get("simulator") or "ghdl").lower(), vhdl_std(a)
    if sim not in ("ghdl", "nvc"):
        raise Fail("simulator must be ghdl or nvc")
    timeout, stop = int(a.get("timeout_s") or 300), a.get("stop_time")
    if stop is not None and not re.fullmatch(r"\d+(\.\d+)?\s*(fs|ps|ns|us|ms|sec|s)", str(stop).strip()):
        raise Fail("stop_time needs a unit, e.g. 10us")
    stop = re.sub(r"\s", "", str(stop)) if stop else None
    top = top.lower()
    folder = run_folder(a, files, f"sim_{top}")
    build, vcd = os.path.join(folder, sim), os.path.join(folder, f"{top}.vcd")
    shutil.rmtree(build, ignore_errors=True)
    os.makedirs(build)
    if os.path.exists(vcd):
        os.remove(vcd)
    gen = [f"-g{k}={v}" for k, v in params_cmd(a, top)[0].items()]
    waves = a.get("waves", True)
    order = vhdl_order(files, std, top, folder)
    if sim == "ghdl":
        opt = [f"--std={std}", f"--workdir={build}", "-fsynopsys", "-frelaxed"]
        exe = os.path.join(build, "tb_" + top)
        prep = [["ghdl", "-a"] + opt + order, ["ghdl", "-e"] + opt + ["-o", exe, top]]
        run = [exe, "--ieee-asserts=disable-at-0"] + gen + ([f"--vcd={vcd}"] if waves else []) + (
            [f"--stop-time={stop.replace('sec', 's')}"] if stop else [])
    else:
        base = ["nvc", f"--std={NVC_STD[std]}", f"--work=work:{build}/work", "--ieee-warnings=off-at-0"]
        prep = [base + ["-a", "--relaxed"] + order, base + ["-e"] + gen + [top]]
        run = base + ["-r", top] + (["--format=vcd", f"--wave={vcd}"] if waves else []) + ([f"--stop-time={stop}"]
                                                                                           if stop else [])
    for cmd, what in zip(prep, ("analysis", "elaboration")):
        code, log = run_group(cmd, timeout, cwd=build)
        if code:
            errs = [l for l in log.splitlines() if re.search(r"error|fatal", l, re.I)]
            return {"text": f"vhdl {sim}: {what} FAILED ({len(errs)} error line(s)), nothing was simulated\n"
                    + clip("\n".join(errs[:20]) + "\n--- messages ---\n" + tail(log, 25), 6000), "is_error": True}
    try:
        code, log = run_group(run, timeout, cwd=build)
    except Fail as ex:
        raise Fail(f"{ex}\nA testbench whose clock never stops runs forever: pass stop_time, e.g. stop_time='100us'.")
    logf = os.path.join(folder, f"{top}_{sim}.log")
    open(logf, "w").write(log)
    msgs = []  # (severity, time, message, place)
    if sim == "ghdl":
        for m in re.finditer(r"^(.*?:\d+):\d+:@(\S+?):\((?:psl )?(?:assertion|report) (\w+)\): ?(.*)$", log, re.M):
            msgs.append((m.group(3).lower(), m.group(2), m.group(4), m.group(1)))
    else:
        for m in re.finditer(r"^\*\* (Note|Warning|Error|Failure|Fatal): (?:(\d\S*?)(?:\+\d+)?: )?(.*)\n"
                             r"((?:[ >].*\n?)*)", log, re.M):
            at = re.search(r"(?:at|> ) ?(\S+:\d+)", m.group(4))
            msgs.append((m.group(1).lower(), m.group(2) or "", m.group(3), at.group(1) if at else ""))
    n = {}
    for s, *_ in msgs:
        n[s] = n.get(s, 0) + 1
    bad = [m for m in msgs if m[0] in ("error", "failure", "fatal")]
    checks = sum(len(re.findall(r"\bassert\b|severity\s+(?:error|failure)|\bcheck\w*\s*\(", re.sub(r"--.*", "", open(
        f, errors="replace").read()), re.I)) for f in files)
    end = ""
    if waves and os.path.isfile(vcd):
        stamps = re.findall(r"^#(\d+)", open(vcd, errors="replace").read()[-200000:], re.M)
        end = f"{int(stamps[-1]) / 1e6:.6g} ns" if stamps else ""  # both simulators write a 1 fs time scale
    stopped = "stopped by --stop-time" in log or bool(stop and sim == "nvc")
    verdict = ("FAIL" if bad or code else ("PASS (no assertion error"
                                           + (" before stop_time ended the run)" if "stopped by --stop-time" in log
                                              else ")"))
               if checks else
               "NOTHING WAS CHECKED: it ran, but the files contain no assert")
    r = [f"vhdl {sim} (std {std}) {top}: {verdict}",
         "messages: " + (", ".join(f"{v} {k}" for k, v in n.items()) or "none")
         + (f"   last signal change at {end}" if end else "")
         + f"   exit {code}"]
    if stopped:
        r.append(f"stop_time {stop} was given: checks after it did not run"
                 + (" (it ended the simulation)" if sim == "ghdl" else ""))
    order_sev = {"fatal": 0, "failure": 0, "error": 1, "warning": 2, "note": 3}
    lim = int(a.get("max_messages") or 25)
    for s, t, msg, place in sorted(msgs, key=lambda m: order_sev.get(m[0], 3))[:lim]:
        r.append(f"  {s} @{t} {place}: {msg[:200]}")
    if len(msgs) > lim:
        r.append(f"  ... {len(msgs) - lim} more in the log")
    if code and not bad:
        r.append(tail(log, 12))
    if waves:
        r.append(f"waveform: {vcd}  (plot_waveforms can draw it)" if os.path.isfile(vcd) else "no waveform was written")
    r.append(f"log: {logf}")
    return {"text": "\n".join(r), "is_error": bool(bad) or code != 0 or not checks}


# ---------------------------------------------------------------- conversion to Verilog-2005

def convert_veryl(files, folder):
    proj = os.path.join(folder, "veryl_project")
    shutil.rmtree(proj, ignore_errors=True)
    os.makedirs(os.path.join(proj, "src"))
    for f in files:
        shutil.copy(f, os.path.join(proj, "src"))
    open(os.path.join(proj, "Veryl.toml"), "w").write(
        '[project]\nname = "conv"\nversion = "0.1.0"\n\n[build]\nsources = ["src"]\n'
        'target = {type = "directory", path = "sv"}\nomit_project_prefix = true\nsourcemap_target = {type = "none"}\n')
    code, log = run_group(["veryl", "build"], 120, cwd=proj)
    out = sorted(glob.glob(os.path.join(proj, "sv", "**", "*.sv"), recursive=True))
    if code or not out:
        raise Fail(f"veryl build failed:\n{tail(log, 25)}")
    return out


def t_hdl_convert(a):
    files, top = files_arg(a), a.get("top")
    vhd = [f for f in files if is_vhdl(f)]
    veryl = [f for f in files if f.endswith(".veryl")]
    sv = [f for f in files if f not in vhd and f not in veryl]
    engine = a.get("engine")
    if engine not in (None, "sv2v", "slang", "ghdl"):
        raise Fail("engine must be sv2v or slang (SystemVerilog), or ghdl (VHDL)")
    if vhd and not top:
        raise Fail("top is required for VHDL: the entity to synthesize to Verilog")
    out = apath(a.get("output")) or os.path.join(os.path.dirname(files[0]),
                                                 f"{top or os.path.basename(files[0]).split('.')[0]}_conv.v")
    if out in files:
        raise Fail("output would overwrite an input file")
    if os.path.exists(out):
        os.remove(out)
    timeout = int(a.get("timeout_s") or 300)
    tmp = tempfile.mkdtemp(prefix="iic_conv_")
    parts, used = [], []
    try:
        if vhd:
            std = vhdl_std(a)
            text = "\n".join(open(f, errors="replace").read() for f in vhd)
            ents = re.findall(r"^\s*entity\s+(\w+)\s+is", text, re.M | re.I)
            ent = next((e for e in ents if e.lower() == top.lower()), None)
            if not ent and not sv:
                raise Fail(f"entity {top} not found; entities: {', '.join(ents)}")
            for e in [ent] if ent else ents:
                order = vhdl_order(vhd, std, e.lower(), tmp)
                code, so, se = sh(["ghdl", "--synth", f"--std={std}", f"--workdir={tmp}", "-fsynopsys", "-frelaxed",
                                   "--out=verilog"]
                                  + [f"-g{k}={v}" for k, v in params_cmd(a, e)[0].items()] + order + ["-e", e],
                                  timeout=timeout,
                                  cwd=tmp)
                if code or "module " not in so:
                    errs = list(dict.fromkeys(l for l in se.splitlines() if ":error:" in l)) or [tail(se, 20)]
                    raise Fail(f"ghdl --synth of {e} failed (only synthesizable VHDL can be converted):\n  "
                               + "\n  ".join(errs[:12]))
                parts.append(so)
            used.append("ghdl --synth (generics are resolved to their values)")
        src = (convert_veryl(veryl, tmp) if veryl else []) + sv
        if src:
            defs, incs = as_list(a.get("defines")), [apath(d) for d in as_list(a.get("include_dirs"))]
            errs = []
            if engine != "slang":
                code, so, se = sh(["sv2v"] + [f"-D{d}" for d in defs] + [f"-I{d}" for d in incs]
                                  + ([f"--top={top}"] if top and not vhd else []) + src, timeout=timeout, cwd=tmp)
                if code == 0 and "module " in so:
                    parts.append(so)
                    used.append(("veryl + " if veryl else "") + "sv2v (parameters are kept)")
                else:
                    why = re.sub(r"\nCallStack.*", "", se.strip(), flags=re.S)
                    errs.append("sv2v: " + (tail(why, 6) if not why.startswith("CallStack") and why else
                                            f"no usable module {top or ''} in the files"))
            if engine == "slang" or errs and engine is None:
                v = os.path.join(tmp, "slang.v")
                code, log = run_yosys(read_cmds(src, a, top, "slang")
                                      + ["proc", "opt_clean", f"write_verilog -noattr {v}"],
                                      timeout, tmp, "slang")
                if code == 0 and os.path.isfile(v):
                    parts.append(open(v).read())
                    used.append("yosys-slang + write_verilog (parameters are resolved, processes are rewritten)")
                    errs = []
                else:
                    errs.append("yosys-slang: " + yosys_errors(log, 6))
            if errs:
                raise Fail("conversion failed:\n" + "\n".join(errs))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        open(out, "w").write("\n".join(parts))
        code, so, se = sh(["iverilog", "-g2005", "-t", "null"] + (["-s", top] if top else []) + [out], timeout=timeout)
        ycode, log = run_yosys([f"read_verilog {out}", "proc", f"write_json {tmp}/m.json"], timeout, tmp, "ports")
        mods = json.load(open(f"{tmp}/m.json"))["modules"] if ycode == 0 else {}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = code == 0 and ycode == 0
    r = [f"hdl_convert: {'OK' if ok else 'FAIL, the output does not compile as Verilog-2005'}: {out} "
         f"({len(open(out).read().splitlines())} lines)", "converter: " + "; ".join(used),
         f"check: iverilog -g2005 {'passes' if code == 0 else 'FAILS'}, "
         f"yosys read_verilog {'passes' if ycode == 0 else 'FAILS'}"]
    if code:
        r.append(tail(so + se, 15))
    if ycode:
        r.append(yosys_errors(log, 5))
    for n, m in list(mods.items())[:20]:
        ps = [f"{d['direction'].replace('put', '')} {p}" + (f"[{len(d['bits']) - 1}:0]" if len(d["bits"]) > 1 else "")
              for p, d in m["ports"].items()]
        par = m.get("parameter_default_values") or {}
        par = {k: str(int(v, 2)) if re.fullmatch("[01]{2,}", v) else v for k, v in par.items()}
        r.append(f"  module {n}" + (f" #({', '.join(f'{k}={v}' for k, v in par.items())})" if par else "") + ": "
                 + ", ".join(ps[:40])
                 + (f", ... {len(ps) - 40} more" if len(ps) > 40 else ""))
    return {"text": "\n".join(r), "is_error": not ok}


# ---------------------------------------------------------------- coverage

def t_coverage_report(a):
    files, top = files_arg(a), a.get("top")
    if not top:
        raise Fail("top is required: the testbench module")
    if any(is_vhdl(f) for f in files):
        raise Fail("coverage_report uses Verilator: Verilog and SystemVerilog only")
    folder, timeout = run_folder(a, files, f"coverage_{top}"), int(a.get("timeout_s") or 600)
    obj, dat = os.path.join(folder, "obj"), os.path.join(folder, "coverage.dat")
    shutil.rmtree(obj, ignore_errors=True)
    if os.path.exists(dat):
        os.remove(dat)
    cmd = ["verilator", "--binary", "--timing", "--coverage", "-Wno-fatal", "-Wno-lint", "-Wno-style", "-j", "4",
           "--top-module", top, "-Mdir", obj, "-o", "simv", "--timescale", a.get("timescale") or "1ns/1ps"]
    cmd += ["-I" + apath(d) for d in as_list(a.get("include_dirs"))] + ["-D" + d for d in as_list(a.get("defines"))]
    cmd += [f"-G{k}={v}" for k, v in params_cmd(a, top)[0].items()]
    t0 = time.time()
    code, log = run_group(cmd + as_list(a.get("extra_args")) + files, timeout, cwd=folder)
    if code:
        errs = [l for l in log.splitlines() if l.startswith("%Error") or "error:" in l]
        raise Fail("verilator could not build the testbench:\n  " + "\n  ".join(errs[:15] or [tail(log, 15)]))
    code, out = run_group([os.path.join(obj, "simv"), f"+verilator+coverage+file+{dat}"]
                          + ["+" + p.lstrip("+") for p in as_list(a.get("plusargs"))], timeout, cwd=folder)
    logf = os.path.join(folder, "sim.log")
    open(logf, "w").write(out)
    if not os.path.isfile(dat):
        why = ("the testbench stopped on an error, fix it first" if re.search(r"%Error|Assertion failed", out) else
               "it must end with $finish")
        raise Fail(f"the simulation wrote no coverage data (exit {code}): {why}\n{tail(out, 15)}")
    pts = {}  # (file, line, type, comment) -> [count, lines of the block]; instances of a module are merged
    for m in re.finditer(r"^C '(.*)' (\d+)$", open(dat, errors="replace").read(), re.M):
        k = dict(x.split("\x02", 1) for x in m.group(1).split("\x01") if "\x02" in x)
        kind = k.get("page", "").split("/")[0].replace("v_", "") or k.get("t", "")
        e = pts.setdefault((apath(k["f"], folder), int(k["l"]), kind, k.get("o", "")), [0, k.get("S", "")])
        e[0] += int(m.group(2))
    tbs = {f for f in files if re.search(rf"\bmodule\s+{re.escape(top)}\b", open(f, errors="replace").read())}
    if not a.get("include_testbench"):
        pts = {k: v for k, v in pts.items() if k[0] not in tbs}
    if not pts:
        raise Fail("no coverage point outside the testbench file: pass the design files too, or include_testbench=true")
    kinds = [k for k in ("line", "branch", "expr", "toggle") if any(p[2] == k for p in pts)]
    fails = [l for l in out.splitlines() if re.search(r"\b(FAIL|FAILED|ERROR|MISMATCH)|%Error|Assertion failed", l)]
    passes = re.search(r"\b(PASS|PASSED|ALL TESTS)", out, re.I)
    state = "testbench FAILED, coverage of a failing run" if fails or code else (
        "testbench passed" if passes else "testbench printed no PASS/FAIL line")

    def pct(sel):
        sel = list(sel)
        hit = sum(1 for n in sel if n)
        return f"{100 * hit / len(sel):.0f}% ({hit}/{len(sel)})" if sel else "-"
    r = [f"coverage of {top}: " + ", ".join(f"{k} {pct(v[0] for p, v in pts.items() if p[2] == k)}" for k in kinds)
         + f"   ({state}, {time.time() - t0:.0f} s)"]
    r += ["  " + l for l in fails[:5]]
    r.append("per file: " + "  ".join(kinds))
    for f in sorted({p[0] for p in pts}):
        r.append(f"  {f}: " + "  ".join(pct(v[0] for p, v in pts.items() if p[2] == k and p[0] == f) for k in kinds))
    miss, tog = {}, {}
    for (f, l, kind, o), (n, block) in pts.items():
        if n:
            continue
        if kind == "toggle":
            tog.setdefault((f, l), set()).add(re.sub(r":[01]->[01]$", "", o))
        else:
            miss.setdefault((f, l), []).append(f"{kind} {o}".strip()
                                               + (f" (lines {block})" if block and block != str(l) else ""))
    src = {f: open(f, errors="replace").read().splitlines() for f in {k[0] for k in miss} if os.path.isfile(f)}
    lim = int(a.get("max_lines") or 60)
    if miss:
        r.append(f"never executed ({len(miss)} source lines with an uncovered block, branch, condition or case value):")
        for (f, l), what in sorted(miss.items())[:lim]:
            text = src.get(f, [""] * l)[l - 1].strip()[:90] if l <= len(src.get(f, [])) else ""
            r.append(f"  {f}:{l}  {text}   [{'; '.join(sorted(set(what)))[:120]}]")
        if len(miss) > lim:
            r.append(f"  ... {len(miss) - lim} more")
    else:
        r.append("every line, branch and condition was executed")
    if tog:
        r.append(f"signals that never toggled both ways ({len(tog)}): " + ", ".join(
            f"{os.path.basename(f)}:{l} {bus_list(sorted(s), 3)}" for (f, l), s in sorted(tog.items())[:25])
                 + (" ..." if len(tog) > 25 else ""))
    r.append(f"files: {dat} (verilator_coverage --annotate <dir> --write-info <file.info>), {logf}")
    return {"text": "\n".join(r), "is_error": bool(fails) or code != 0}


TOOLS = {"formal_verify": t_formal_verify, "equiv_check": t_equiv_check, "cdc_check": t_cdc_check, "sv_lint": t_sv_lint,
         "cocotb_run": t_cocotb_run, "vhdl_sim": t_vhdl_sim, "hdl_convert": t_hdl_convert,
         "coverage_report": t_coverage_report}
