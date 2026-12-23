"""
eda_impl.py - native tools for digital implementation and RF / electromagnetic work.

sta_run (OpenSTA, multi-corner), fpga_build (Yosys + nextpnr for iCE40 and ECP5), sparam_report
(Touchstone analysis with scikit-rf), fit_lumped (snp2le lumped model, re-simulated with ngspice),
inductance_extract (FastHenry2), capacitance_extract (FasterCap) and riscv_run (GCC + spike).
Every tool runs its program in batch mode, checks that the analysis really happened and returns a digest.
"""
import glob
import json
import math
import os
import re
import shutil
import time

from eda_helper import (Fail, apath, as_list, clip, files_arg, image_entry, need_file, pdk, pdk_family, sh,
                        std_cell_lib, tail)


def fresh_dir(path):
    """Create the folder, and empty it only if an earlier run of this module made it (marker file)."""
    mark = os.path.join(path, ".iic_impl")
    if os.path.isfile(mark):
        for f in os.listdir(path):
            p = os.path.join(path, f)
            if os.path.isfile(p) or os.path.islink(p):
                os.remove(p)
    os.makedirs(path, exist_ok=True)
    open(mark, "w").close()
    return path


def out_dir(src):
    """Folder of the input file, or the current folder where that one is read-only (PDK and tool examples)."""
    d = os.path.dirname(src)
    return d if os.access(d, os.W_OK) else os.getcwd()


def eng(v, unit="", digits=4):
    """1.234e-9, 'H' -> '1.234 nH'"""
    if v is None or not math.isfinite(v):
        return "n/a"
    if v == 0:
        return f"0 {unit}".rstrip()
    e = max(-6, min(4, math.floor(math.log10(abs(v)) / 3 + 1e-9)))
    return f"{v / 10 ** (3 * e):.{digits}g} {'afpnum kMGT'[e + 6].strip()}{unit}".rstrip()


# ---------------------------------------------------------------- static timing analysis

STA_TCL = r"""
proc iic_try {tag script} { if {[catch {uplevel #0 $script} e]} { puts "@@FAIL $tag $e" } }
foreach f [split $::env(IIC_LIBS) "\n"] { read_liberty $f }
foreach f [split $::env(IIC_NETLISTS) "\n"] { read_verilog $f }
link_design $::env(IIC_TOP)
set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um
puts "@@LINKED"
puts "@@SDC_BEGIN"
if {$::env(IIC_SDC) ne ""} {
  read_sdc $::env(IIC_SDC)
} elseif {$::env(IIC_CLK) ne ""} {
  create_clock -name $::env(IIC_CLK) -period $::env(IIC_PERIOD) [get_ports $::env(IIC_CLK)]
  set ins {}
  foreach p [all_inputs -no_clocks] { lappend ins $p }
  if {[llength $ins]} { set_input_delay $::env(IIC_IO) -clock $::env(IIC_CLK) $ins }
  if {[llength [all_outputs]]} { set_output_delay $::env(IIC_IO) -clock $::env(IIC_CLK) [all_outputs] }
  if {$::env(IIC_SPEF) ne ""} { set_propagated_clock [all_clocks] }
}
puts "@@SDC_END"
if {$::env(IIC_SPEF) ne ""} {
  puts "@@SPEF_BEGIN"
  read_spef $::env(IIC_SPEF)
  puts "@@SPEF_END"
  report_parasitic_annotation -report_unannotated > $::env(IIC_OUT).unannotated
  set loaded 0
  set fh [open $::env(IIC_OUT).unannotated]
  foreach line [split [read $fh] "\n"] {
    if {![regexp {^ (\S+)$} $line -> pin]} { continue }
    set net {}
    catch { set net [get_nets -of_objects [get_pins $pin]] }
    if {$net ne "" && [llength [get_pins -of_objects $net]] > 1} { incr loaded }
  }
  close $fh
  puts "@@UNANNOTATED $loaded"
}
puts "@@NETS [llength [get_nets *]]"
puts "@@REGS [llength [all_registers -cells]]"
foreach c [all_clocks] {
  set src {}
  foreach s [get_property $c sources] { lappend src [get_property $s full_name] }
  puts "@@CLOCK [get_property $c full_name]\t[get_property $c period]\t[get_property $c is_propagated]\t$src"
}
puts "@@CHECK_BEGIN"
check_setup
puts "@@CHECK_END"
check_setup -verbose -unconstrained_endpoints > $::env(IIC_OUT).unconstrained
set n 0
set ends [sta::endpoints]
foreach e $ends { if {[get_property $e slack_max] < 1e20 || [get_property $e slack_min] < 1e20} { incr n } }
puts "@@ENDPOINTS $n [llength $ends]"
foreach {k m} {setup max hold min} {
  puts "@@WS $k [worst_slack -$m]"
  puts "@@TNS $k [total_negative_slack -$m]"
  puts "@@VIO $k [sta::endpoint_violation_count $m]"
}
foreach {k f} {slew max_slew cap max_capacitance fanout max_fanout} {
  puts "@@DRV $k [sta::${f}_violation_count]"
  puts "@@LIMIT_BEGIN $k"
  report_check_types -$f -format slack_only -digits 4
  puts "@@LIMIT_END"
}
puts "@@MINPER_BEGIN"
report_clock_min_period
puts "@@MINPER_IO"
report_clock_min_period -include_port_paths
puts "@@MINPER_END"
set np $::env(IIC_PATHS)
report_checks -path_delay max -group_path_count $np -sort_by_slack -format json -digits 6 > $::env(IIC_OUT).setup.json
report_checks -path_delay min -group_path_count $np -sort_by_slack -format json -digits 6 > $::env(IIC_OUT).hold.json
set flds {capacitance slew fanout net}
report_checks -path_delay max -group_path_count $np -sort_by_slack -format full_clock_expanded -fields $flds \
  -digits 4 > $::env(IIC_OUT).setup.rpt
report_checks -path_delay min -group_path_count $np -sort_by_slack -format full_clock_expanded -fields $flds \
  -digits 4 > $::env(IIC_OUT).hold.rpt
report_check_types -violators -max_slew -max_capacitance -max_fanout -digits 4 > $::env(IIC_OUT).electrical.rpt
if {$n == 0} { iic_try CLKSRC {
  set src {}
  foreach p [lrange [all_registers -clock_pins] 0 49] {
    for {set i 0} {$i < 40} {incr i} {  ;# get_fanin stops at the register, so walk back through the clock buffers
      set net [get_nets -of_objects $p]
      set drv {}
      foreach q [get_pins -of_objects $net] { if {[get_property $q direction] eq "output"} { set drv $q } }
      if {$drv eq ""} {
        foreach q [get_ports -of_objects $net] {
          if {[lsearch $src [get_property $q full_name]] < 0} { lappend src [get_property $q full_name] }
        }
        break
      }
      set p ""
      foreach q [get_pins -of_objects [get_cells -of_objects $drv]] {
        if {[get_property $q direction] eq "input"} { set p $q; break }
      }
      if {$p eq ""} { break }
    }
  }
  puts "@@CLKSRC $src"
} }
puts "@@DONE"
"""

PROC = {"tt": "tt", "typ": "tt", "ss": "ss", "slow": "ss", "ff": "ff", "fast": "ff"}
VNOM = {"sky130": 1.8, "gf180": 5.0, "ihp": 1.2, "ics55": 1.2, "asap7": 0.7}


def lib_corner(path):
    """(process, volt, temp) read from a liberty file name of the open PDKs; None where the name does not say."""
    b = os.path.basename(path)
    m = re.search(r"(?:^|_)(tt|ss|ff|typ|slow|fast)(?=_|\.)", b, re.I)
    v = re.search(r"_v?(\d+)[pv](\d+)v?(?=_|\.)", b, re.I)
    t = re.search(r"_([nm-]?)(\d{1,3})c(?=_|\.)", b, re.I)
    return (PROC[m.group(1).lower()] if m else None, float(f"{v.group(1)}.{v.group(2)}") if v else None,
            (-1 if t.group(1) else 1) * int(t.group(2)) if t else None)


def corner_libs(wanted):
    """{corner name: [liberty files]} for the selected PDK and cell library."""
    direct = [w for w in wanted if ".lib" in w]
    if direct:
        if len(direct) != len(wanted):
            raise Fail("corners: give liberty files or corner names, not a mix")
        return {re.sub(r"\.lib(\.gz)?$", "", os.path.basename(f)).split("__")[-1]: [need_file(apath(f), "liberty")]
                for f in direct}
    name, path = pdk()
    lib = std_cell_lib()
    d = os.path.join(path, "libs.ref", lib, "lib")
    files = [f for f in sorted(glob.glob(os.path.join(d, "*.lib*"))) if "ccsnoise" not in f]
    if not files:
        raise Fail(f"no liberty files in {d}: select a PDK with pdk=..., std_cell_library=..., "
                   "or pass corners=[<file.lib>, ...]")
    groups = {}
    for f in files:
        proc, volt, temp = lib_corner(f)
        if pdk_family(name) == "asap7":  # one file per cell class and threshold flavour: all of a process make a corner
            key = proc
        else:
            key = re.sub(r"\.lib(\.gz)?$", "", os.path.basename(f))
            key = key[len(lib):].lstrip("_") if key.startswith(lib) else key
        g = groups.setdefault(key, {"files": [], "proc": proc, "volt": volt, "temp": temp})
        g["files"].append(f)
    if wanted:
        out = {}
        for w in wanted:
            hits = [k for k in groups if k == w] or [k for k in groups if w.lower() in k.lower()]
            if len(hits) != 1:
                raise Fail(f"corner '{w}' matches {len(hits)} liberty files. Available: {', '.join(groups)}")
            out[hits[0]] = groups[hits[0]]["files"]
        return out
    vnom = 3.3 if "3v3" in lib else VNOM.get(pdk_family(name))
    typ = [g["volt"] for g in groups.values() if g["proc"] == "tt" and g["volt"]]
    if typ and (vnom is None or min(abs(v - vnom) for v in typ) > 0.05 * vnom):
        vnom = max(typ)
    out = {}
    for proc, factor, hot in (("tt", 1.0, 0), ("ss", 0.9, 1), ("ff", 1.1, -1)):
        cand = [(k, g) for k, g in groups.items() if g["proc"] == proc]
        if not cand:
            continue

        def cost(item):
            g = item[1]
            dv = round(abs((g["volt"] or vnom or 0) - factor * (vnom or 0)), 2)
            temp = 25 if g["temp"] is None else g["temp"]
            return (dv, abs(temp - 25) if hot == 0 else -hot * temp)
        k, g = min(cand, key=cost)
        out[k] = g["files"]
    if not out:
        raise Fail(f"cannot tell the process corners from the names in {d}: pass corners=[...]. "
                   f"Available: {', '.join(list(groups)[:30])}")
    return out


def netlist_top(files):
    text = "\n".join(open(f, errors="replace").read() for f in files)
    text = re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)
    if re.search(r"^\s*(always|initial)\b", text, re.M):
        raise Fail("this is RTL (always / initial blocks): OpenSTA needs a gate-level netlist. Run yosys_synth first.")
    mods = re.findall(r"^\s*module\s+(\\?[^\s(;#]+)", text, re.M)
    if not mods:
        raise Fail(f"no Verilog module in {', '.join(files)}")
    if len(mods) == 1:
        return mods[0], text
    used = {m for m in mods if re.search(rf"^\s*{re.escape(m)}\s+(?:#\s*\(|\\?[\w$\[\]./]+\s*\()", text, re.M)}
    tops = [m for m in mods if m not in used]
    if len(tops) != 1:
        raise Fail(f"cannot tell the top module, pass top=... (candidates: {', '.join(tops or mods)[:400]})")
    return tops[0], text


def spef_set(spef):
    """{rc corner name or '': file}"""
    if not spef:
        return {"": None}
    if isinstance(spef, dict):
        return {str(k): need_file(apath(v), "SPEF") for k, v in spef.items()}
    p = apath(spef)
    if os.path.isdir(p):  # LibreLane final/spef: nom/x.nom.spef, min/..., max/...
        hits = sorted(glob.glob(os.path.join(p, "*", "*.spef*")) or glob.glob(os.path.join(p, "*.spef*")))
        if not hits:
            raise Fail(f"no .spef file in {p}")
        out = {}
        for f in hits:
            m = re.search(r"\b(nom|min|max)\b", os.path.basename(f)) or re.search(r"/(nom|min|max)/", f)
            out[m.group(1) if m else os.path.basename(f)] = f
        return out
    return {"": need_file(p, "SPEF")}


def path_digest(chk):
    """One JSON path of report_checks -> dict with the numbers an agent needs."""
    pts = chk.get("source_path") or []
    clk = chk.get("source_clock_path") or []
    cells, wire, prev = [], 0.0, None
    for i, p in enumerate(pts):
        if prev is None:
            if p.get("instance") and clk:  # launching flip-flop: its clock pin is the end of the clock path
                d = p["arrival"] - clk[-1]["arrival"]
                d = d if d > 0 else p["arrival"]  # ideal clock: arrivals count from the clock edge
                cells.append((d, p, True))
        elif p.get("instance") and p["instance"] == prev.get("instance"):
            cells.append((p["arrival"] - prev["arrival"], p, False))
        else:
            wire += p["arrival"] - prev["arrival"]
        prev = p
    return {"start": chk["startpoint"], "end": chk["endpoint"], "slack": chk["slack"], "group": chk["path_group"],
            "type": chk["type"], "depth": sum(1 for c in cells if not c[2]), "wire": wire,
            "arrival": chk.get("data_arrival_time"), "required": chk.get("required_time"),
            "clocks": f"{chk.get('source_clock', '-')} -> {chk.get('target_clock', '-')}",
            "slow": sorted(cells, key=lambda c: -c[0])[:3]}


def box_text(boxes):
    return (f"{len(boxes)} cell type(s) of the netlist are not in the liberty files, so every instance was cut out as "
            f"a black box: {', '.join(boxes[:6])}. Select the PDK / std_cell_library of this netlist "
            f"(now {pdk()[0]} / {std_cell_lib()}), or pass macro_libs=[...]")


def sta_corner(job):
    out = job["out"]
    tcl = out + ".tcl"
    with open(tcl, "w") as f:
        f.write(STA_TCL)
    env = {"IIC_LIBS": "\n".join(job["libs"]), "IIC_NETLISTS": "\n".join(job["netlists"]), "IIC_TOP": job["top"],
           "IIC_SDC": job["sdc"] or "", "IIC_CLK": job["clk"] or "", "IIC_PERIOD": str(job["period"] or ""),
           "IIC_IO": str(job["io"]), "IIC_SPEF": job["spef"] or "", "IIC_OUT": out, "IIC_PATHS": str(job["paths"])}
    code, so, se = sh(["sta", "-no_splash", "-no_init", "-exit", tcl], timeout=job["timeout"], env=env,
                      cwd=os.path.dirname(out))
    log = so + se
    with open(out + ".log", "w") as f:
        f.write(log)
    # printed once per cell type; fill, decap and tap cells have no liberty view and no timing
    boxes = sorted({b for b in re.findall(r"module (\S+) not found\. Creating black box", log)
                    if not re.search(r"fill|decap|dcap|tap|diode|antenna|endcap", b, re.I)})
    if "@@DONE" not in log:
        errs = [l for l in log.splitlines() if l.startswith(("Error", "@@FAIL"))]
        hint = ""
        if boxes:
            hint = "\n" + box_text(boxes)
        elif "@@SDC_BEGIN" in log and "@@SDC_END" not in log:
            hint = "\nThe error is in the SDC file."
        elif "@@LINKED" not in log and re.search(r"Error: \d+ .*\.v\w* line", log):
            hint = "\nOpenSTA reads structural Verilog only (instances and assigns). Is this a synthesized netlist?"
        raise Fail(f"OpenSTA stopped at corner {job['name']} (exit {code}):\n"
                   + ("\n".join(errs[:8]) or tail(log, 15)) + hint + f"\nlog: {out}.log")

    def one(tag, cast=float):
        m = re.search(rf"^@@{tag} (.+)$", log, re.M)
        return cast(m.group(1)) if m else None

    def block(a, b):
        return log.split(a, 1)[1].split(b, 1)[0] if a in log else ""
    r = {"name": job["name"], "log": out + ".log", "nets": one("NETS", int), "regs": one("REGS", int),
         "unannotated": one("UNANNOTATED", int)}
    r["boxes"] = boxes
    r["clocks"] = [c.split("\t") for c in re.findall(r"^@@CLOCK (.+)$", log, re.M)]
    r["ends"], r["ends_all"] = [int(x) for x in one("ENDPOINTS", str).split()]
    for k in ("setup", "hold"):
        r[k] = {"ws": one(f"WS {k}"), "tns": one(f"TNS {k}"), "vio": one(f"VIO {k}", int)}
        try:
            r[k]["paths"] = [path_digest(c) for c in json.load(open(f"{out}.{k}.json"))["checks"]]
        except (OSError, ValueError, KeyError) as ex:
            raise Fail(f"cannot read the {k} path report of OpenSTA at corner {job['name']}: {ex}")
    r["drv"] = {}
    for k in ("slew", "cap", "fanout"):
        blk = block(f"@@LIMIT_BEGIN {k}\n", "@@LIMIT_END")
        w = re.search(r"^(\S+)\s+([\d.]+)\s+([\d.]+)\s+(-?[\d.]+)\s+\((MET|VIOLATED)\)", blk, re.M)
        r["drv"][k] = {"n": one(f"DRV {k}", int), "worst": w.groups() if w else None}
    r["check"] = [l[9:] for l in block("@@CHECK_BEGIN", "@@CHECK_END").splitlines() if l.startswith("Warning: ")]
    r["sdc_msgs"] = [l for l in block("@@SDC_BEGIN", "@@SDC_END").splitlines() if l.startswith(("Warning", "Error"))]
    r["spef_msgs"] = [l for l in block("@@SPEF_BEGIN", "@@SPEF_END").splitlines() if l.startswith(("Warning", "Error"))]
    mp, io = block("@@MINPER_BEGIN", "@@MINPER_IO"), block("@@MINPER_IO", "@@MINPER_END")
    r["fmax"] = {}
    for key, txt in (("reg", mp), ("io", io)):
        for m in re.finditer(r"^(\S+) period_min = ([\d.]+) fmax = (\S+)", txt, re.M):
            r["fmax"].setdefault(m.group(1), {})[key] = (float(m.group(2)), m.group(3))
    m = re.search(r"^@@CLKSRC (.*)$", log, re.M)
    r["clksrc"] = m.group(1).split() if m else []
    return r


def t_sta_run(a):
    from concurrent.futures import ThreadPoolExecutor
    run = apath(a.get("run_dir"))
    if run:  # finished LibreLane run: take everything from final/
        from eda_helper import latest_run
        run = latest_run(run)
        fin = os.path.join(run, "final")

        def pick(pat, what):
            hits = sorted(glob.glob(os.path.join(fin, pat)))
            if not hits:
                raise Fail(f"no {what} in {fin} (flow not finished?): pass netlist=, sdc=, spef= yourself")
            return hits[0]
        a = dict(a)
        a.setdefault("netlist", pick("nl/*.nl.v", "netlist"))
        if not a.get("clock_port"):
            a.setdefault("sdc", pick("sdc/*.sdc", "SDC"))
        a.setdefault("spef", os.path.join(fin, "spef"))
    netlists = files_arg(a, "netlist")
    top, text = netlist_top(netlists)
    top = a.get("top") or top
    sdc = need_file(apath(a["sdc"]), "SDC") if a.get("sdc") else None
    clk, period = a.get("clock_port"), a.get("clock_period_ns")
    if sdc and (clk or period):
        raise Fail("give either sdc or clock_port + clock_period_ns, not both")
    if bool(clk) != bool(period):
        raise Fail("clock_port and clock_period_ns belong together")
    if clk and not re.search(rf"\binput\b[^;]*?\\?{re.escape(clk)}\b", text):
        ports = ", ".join(re.findall(r"^\s*input\s+(?:wire\s+)?(?:\[[^\]]*\]\s*)?([^;,)]+)", text, re.M))[:300]
        raise Fail(f"no input port '{clk}' in the netlist. Inputs: {ports}")
    io = a.get("io_delay_ns")
    io = float(io) if io is not None else (0.2 * float(period) if period else 0)
    libs = corner_libs(as_list(a.get("corners")))
    spefs = spef_set(a.get("spef"))
    outdir = apath(a.get("output_dir")) or os.path.join(out_dir(os.path.join(run, "x") if run else netlists[0]),
                                                       f"sta_{top.strip(chr(92))}")
    fresh_dir(outdir)
    macros = files_arg(a, "macro_libs") if a.get("macro_libs") else []
    npaths = int(a.get("paths") or 3)
    jobs = []
    for rc, sp in spefs.items():
        for cn, lf in libs.items():
            proc = lib_corner(lf[0])[0]
            mine = [m for m in macros if lib_corner(m)[0] in (None, proc)]
            jobs.append({"name": f"{rc}_{cn}" if rc else cn, "libs": lf + mine, "netlists": netlists, "top": top,
                         "sdc": sdc, "clk": clk, "period": period, "io": io, "spef": sp, "paths": npaths,
                         "timeout": int(a.get("timeout_s") or 600),
                         "out": os.path.join(outdir, f"{rc}_{cn}" if rc else cn)})
    t0 = time.time()
    with ThreadPoolExecutor(min(4, len(jobs))) as ex:
        res = list(ex.map(sta_corner, jobs))
    first = res[0]

    # ---- is the analysis valid at all?
    notes, invalid = [], []
    if first["boxes"]:
        invalid.append(box_text(first["boxes"]))
    if first["ends"] == 0:
        src = first["clksrc"]
        what = "the SDC defines no clock that reaches a register" if sdc else "no sdc and no clock_port given"
        invalid.append(f"NOTHING IS CONSTRAINED ({what}): there is no slack to report. "
                       f"{first['regs']} registers"
                       + (f"; their clock pins are driven from port(s) {', '.join(src[:6])}: "
                          f"pass clock_port={src[0]}, clock_period_ns=..." if src else ""))
    unc = next((int(m.group(1)) for c in first["check"]
                for m in [re.search(r"There (?:is|are) (\d+) unconstrained endpoint", c)] if m), 0)
    nocl = next((int(m.group(1)) for c in first["check"]
                 for m in [re.search(r"There (?:is|are) (\d+) unclocked", c)] if m), 0)
    partial = []
    if not invalid and unc:
        names = re.findall(r"^  (\S+)", open(os.path.join(outdir, first["name"] + ".unconstrained")).read(), re.M)
        partial.append(f"{unc} endpoint(s) have no timing constraint (e.g. {', '.join(names[:5])})")
    if not invalid and unc > first["ends"]:
        invalid.append(f"most of the design is not checked: {unc} of {unc + first['ends']} endpoints have no constraint"
                       + (f", {nocl} register clock pins receive no clock" if nocl else "")
                       + (f"; SDC: {first['sdc_msgs'][0][:160]}" if first["sdc_msgs"] else ""))
    if not invalid and nocl:
        partial.append(f"{nocl} register clock pin(s) receive no clock")
    nodly = next((int(m.group(1)) for c in first["check"]
                  for m in [re.search(r"There (?:is|are) (\d+) input ports? missing", c)] if m), 0)
    if not invalid and nodly:
        partial.append(f"{nodly} input port(s) have no set_input_delay: paths from them are not checked")
    if first["sdc_msgs"]:
        partial.append(f"{len(first['sdc_msgs'])} SDC message(s), e.g. {first['sdc_msgs'][0][:160]}")

    ws = min((r for r in res if r["setup"]["ws"] is not None), key=lambda r: r["setup"]["ws"])
    wh = min((r for r in res if r["hold"]["ws"] is not None), key=lambda r: r["hold"]["ws"])
    vio = [f"{k} at {w['name']} ({w[k]['ws']:.3f} ns, {w[k]['vio']} endpoints)"
           for k, w in (("setup", ws), ("hold", wh)) if w[k]["vio"] or w[k]["ws"] < 0]
    drv = [f"max {k} ({max(r['drv'][k]['n'] or 0 for r in res)} pins)" for k in ("slew", "cap", "fanout")
           if any(r["drv"][k]["n"] for r in res)]

    if invalid:
        head = "VERDICT: INVALID, no timing result. " + " | ".join(invalid)
    elif vio:
        head = "VERDICT: TIMING VIOLATED: " + "; ".join(vio)
    elif partial:
        head = "VERDICT: no violation, but INCOMPLETE CONSTRAINTS"
    else:
        head = "VERDICT: TIMING MET at all corners (setup and hold)"
    if not invalid:
        head += f"; electrical violations: {', '.join(drv)}" if drv else ""
        head += "".join(f"\n  INCOMPLETE: {p}" for p in partial)
    r = [head, f"design {top}: {first['regs']} registers, {first['ends']} endpoints constrained, {unc} unconstrained, "
         f"{first['nets']} nets   [{pdk()[0]} / {std_cell_lib()}, {len(res)} corner(s), {time.time() - t0:.1f} s]"]
    # ---- parasitics
    if a.get("spef"):
        bad = max(x["unannotated"] or 0 for x in res)
        pct = 100 * (1 - bad / max(first["nets"], 1))
        if bad:
            line = f"parasitics: PARTIAL, {bad} of {first['nets']} nets have none ({pct:.0f} % annotated)"
            line += ": the SPEF belongs to another netlist" if pct < 90 else ""
            if first["spef_msgs"]:
                line += f"; {len(first['spef_msgs'])} read messages, e.g. {first['spef_msgs'][0][:140]}"
        else:
            line = "parasitics: annotated from SPEF, every net with a load is covered"
        if not invalid and pct < 90:
            r[0] = r[0].replace("VERDICT: ", "VERDICT: UNRELIABLE (parasitics missing). ", 1)
            invalid.append("spef")
        r.append(line)
    else:
        r.append("parasitics: NONE (zero wire load): real delays after layout are longer; hold and max slew/cap "
                 "numbers are not sign-off. Pass spef=<file or LibreLane final/spef folder>.")
    ideal = [c[0] for c in first["clocks"] if c[2] == "0" and c[3:] and c[3]]
    if first["clocks"]:
        r.append("clocks: " + "; ".join(f"{c[0]} {float(c[1]):g} ns ({1e3 / float(c[1]):.4g} MHz, "
                                        f"{'propagated' if c[2] == '1' else 'ideal'})" for c in first["clocks"][:8]))
    if ideal:
        notes.append("ideal clock (zero skew and insertion delay): hold slack means little before clock tree synthesis"
                     + ("; with a routed netlist add set_propagated_clock to the SDC" if a.get("spef") else ""))
    if clk:
        notes.append(f"constraints made up here: clock {clk} {period} ns, all inputs and outputs {io:g} ns external "
                     "delay (set io_delay_ns), no uncertainty, no derating")
    if not (invalid and first["ends"] == 0):
        r.append("\ncorner | setup WNS (ns) TNS #viol | hold WNS (ns) TNS #viol | max slew / cap / fanout #viol | "
                 "min period reg-reg, with IO (ns) -> fmax (MHz)")
        for x in res:
            s, h = x["setup"], x["hold"]
            fm = []
            for cn, v in list(x["fmax"].items())[:3]:
                g, i = v.get("reg"), v.get("io")
                if g and g[0] > 0:
                    fm.append(f"{cn if len(x['fmax']) > 1 else ''} {g[0]:.2f}, {i[0] if i else 0:.2f} -> "
                              f"{g[1]}, {i[1] if i else '-'}".strip())
                elif i and i[0] > 0:
                    fm.append(f"{cn if len(x['fmax']) > 1 else ''} -, {i[0]:.2f} -> -, {i[1]}".strip())
            lim = " / ".join("no limit" if d["worst"] is None and not d["n"] else str(d["n"])
                             for d in (x["drv"][k] for k in ("slew", "cap", "fanout")))
            r.append(f"  {x['name']} | {s['ws']:+.3f} {s['tns']:.2f} {s['vio']} | {h['ws']:+.3f} {h['tns']:.2f} "
                     f"{h['vio']} | {lim} | {'; '.join(fm) or '-'}")
        for k, w in (("setup", ws), ("hold", wh)):
            ps = w[k]["paths"][:npaths]
            r.append(f"\nworst {k} paths at {w['name']}:")
            for i, p in enumerate(ps, 1):
                r.append(f"  {i}. slack {p['slack'] * 1e9:+.3f} ns  {p['start']} -> {p['end']}  [{p['clocks']}, "
                         f"{p['type'].replace('_', ' ')}"
                         f"{', recovery/removal' if p['group'] == 'asynchronous' else ''}] "
                         f"{p['depth']} cells, arrival {(p['arrival'] or 0) * 1e9:.3f}, required "
                         f"{(p['required'] or 0) * 1e9:.3f}, wires {p['wire'] * 1e9:.3f} ns")
                if p["slow"] and k == "setup":
                    r.append("     slowest: " + "; ".join(
                        f"{c['instance']} {c['cell'].split('__')[-1]} {d * 1e9:.3f} ns (slew "
                        f"{c.get('slew', 0) * 1e9:.2f} ns, load {c.get('capacitance', 0) * 1e15:.0f} fF)"
                        for d, c, _ in p["slow"]))
        for k, unit in (("slew", "ns"), ("cap", "pF"), ("fanout", "")):
            w = [x for x in res if x["drv"][k]["n"] and x["drv"][k]["worst"]]
            if w:
                x = min(w, key=lambda x: float(x["drv"][k]["worst"][3]))
                pin, lim, val, _, _ = x["drv"][k]["worst"]
                r.append(f"worst max {k}: {pin} {val} {unit} > limit {lim} {unit} at {x['name']}")
    other = [c for c in first["check"] if not re.search("unconstrained|unclocked|input ports? missing", c)]
    if other:
        notes.append("check_setup: " + " ".join(other[:6]))
    if notes:
        r.append("\nnotes:\n  " + "\n  ".join(notes))
    r.append(f"full reports: {outdir}/<corner>.setup.rpt, .hold.rpt, .electrical.rpt, .unconstrained, .log")
    return {"text": "\n".join(r), "is_error": bool(invalid)}


# ---------------------------------------------------------------- FPGA

ICE40 = {"up5k": "sg48", "up3k": "sg48", "u4k": "sg48", "hx1k": "tq144", "hx4k": "tq144", "hx8k": "ct256",
         "lp384": "qn32", "lp1k": "cm81", "lp4k": "cm81", "lp8k": "cm81", "u1k": "sg48", "u2k": "sg48"}
ECP5 = ("12k", "25k", "45k", "85k", "um-25k", "um-45k", "um-85k", "um5g-25k", "um5g-45k", "um5g-85k")


def fpga_path(crit):
    """Summary of one critical path of the nextpnr report."""
    kinds, src = {}, []
    for seg in crit["path"]:
        kinds[seg["type"]] = kinds.get(seg["type"], 0) + seg["delay"]
        src += [s for s in seg.get("sources", []) if "/share/yosys/" not in s]
    logic = sum(1 for s in crit["path"] if s["type"] == "logic")
    ends = crit["path"][0]["from"]["cell"], crit["path"][-1]["to"]["cell"]
    lines = list(dict.fromkeys(re.sub(r"^.*/", "", s) for s in src))
    return (f"{sum(kinds.values()):.2f} ns = " + " + ".join(f"{k} {v:.2f}" for k, v in kinds.items())
            + f", {logic} logic levels; {ends[0][:70]} -> {ends[1][:70]}"
            + (f"; RTL: {', '.join(lines[:6])}" if lines else ""))


def t_fpga_build(a):
    files = files_arg(a)
    top = a.get("top")
    if not top:
        raise Fail("top is required")
    fam = (a.get("family") or "ice40").lower().replace("-", "")
    if fam not in ("ice40", "ecp5"):
        raise Fail("family must be ice40 or ecp5 (nextpnr-himbaechel / Gowin / Xilinx are not in the image)")
    dev = (a.get("device") or ("up5k" if fam == "ice40" else "25k")).lower().lstrip("-")
    if dev not in (ICE40 if fam == "ice40" else ECP5):
        raise Fail(f"unknown {fam} device '{dev}'. Known: {', '.join(ICE40 if fam == 'ice40' else ECP5)}")
    pkg = a.get("package") or (ICE40[dev] if fam == "ice40" else "CABGA381")
    pins = need_file(apath(a["constraints"]), "constraint file") if a.get("constraints") else None
    if pins and not pins.lower().endswith(".pcf" if fam == "ice40" else ".lpf"):
        raise Fail(f"{fam} needs a {'.pcf' if fam == 'ice40' else '.lpf'} constraint file, got {pins}")
    freq = float(a.get("freq_mhz") or 12)
    timeout = int(a.get("timeout_s") or 900)
    out = apath(a.get("output_dir")) or os.path.join(out_dir(files[0]), f"fpga_{top}_{dev}")
    fresh_dir(out)
    base = os.path.join(out, top)
    t0 = time.time()

    # ---- synthesis
    defs = "".join(f" -D{d}" for d in as_list(a.get("defines")))
    incs = "".join(f' "-I{apath(d)}"' for d in as_list(a.get("include_dirs")))
    ys = [f'read_verilog{" -sv" if f.endswith(".sv") or a.get("sv") else ""}{defs}{incs} "{f}"' for f in files]
    if fam == "ice40":
        kind = {"h": "hx", "l": "lp", "u": "u"}[dev[0]]
        ys.append(f"synth_ice40 -device {kind}{' -dsp' if kind == 'u' else ''} -top {top} -json {base}.json")
    else:
        ys.append(f"synth_ecp5 -top {top} -json {base}.json")
    ys += ["check", f"tee -q -o {base}.stat stat"]
    with open(base + ".ys", "w") as f:
        f.write("\n".join(ys) + "\n")
    code, so, se = sh(["yosys", "-q", "-l", base + ".yosys.log", "-s", base + ".ys"], timeout=timeout, cwd=out)
    log = open(base + ".yosys.log", errors="replace").read() if os.path.isfile(base + ".yosys.log") else so + se
    if code != 0 or not os.path.isfile(base + ".json"):
        errs = [l for l in (log + se).splitlines() if "ERROR" in l]
        raise Fail(f"VERDICT: SYNTHESIS FAILED (yosys exit {code})\n"
                   + ("\n".join(dict.fromkeys(errs[:10])) or tail(se, 15))
                   + f"\nlog: {base}.yosys.log")
    warns = list(dict.fromkeys(re.findall(r"^Warning: (.*)$", log, re.M)))
    latches = sorted(set(re.findall(r"^Latch inferred for signal `\\?([^']+)'", log, re.M)))

    # ---- place and route
    cfg = base + (".asc" if fam == "ice40" else ".config")
    cmd = [f"nextpnr-{fam}", f"--{dev}", "--package", pkg, "--json", base + ".json", "--report", base + ".report.json",
           "--freq", f"{freq:g}", "--seed", str(int(a.get("seed") or 1)), "--timing-allow-fail",
           "--asc" if fam == "ice40" else "--textcfg", cfg]
    cmd += (["--pcf", pins] if pins else []) + ["--pcf-allow-unconstrained"] if fam == "ice40" else \
        (["--lpf", pins] if pins else []) + ["--lpf-allow-unconstrained"]
    if fam == "ecp5" and a.get("speed"):
        cmd += ["--speed", str(a["speed"])]
    code, so, se = sh(cmd, timeout=timeout, cwd=out)
    pnr = so + se
    with open(base + ".nextpnr.log", "w") as f:
        f.write(" ".join(cmd) + "\n" + pnr)
    errs = [l[7:] for l in pnr.splitlines() if l.startswith("ERROR: ")]
    util = re.findall(r"^Info:\s+(\w[\w/ ]*?):\s+(\d+)/\s*(\d+)\s+(\d+)%", pnr, re.M)
    used = "; ".join(f"{n} {u}/{t} ({p} %)" for n, u, t, p in util
                     if int(u) and not re.search(r"LUT|^Total|^GND$|^VCC$", n))
    if code != 0 or errs or not os.path.isfile(cfg) or not os.path.isfile(base + ".report.json"):
        hint = ""
        io = next((u for u in util if u[0] in ("SB_IO", "TRELLIS_IO")), None)
        over = [n for n, u, t, _ in util if int(u) > int(t)]
        if over:
            hint = f"\nThe design does not fit {dev} {pkg}: too many {', '.join(over)}."
            if any("IO" in n for n in over):
                hint += " For the pins: a larger package, or a wrapper with fewer ports (e.g. device hx8k ct256)."
        elif io and re.search(r"io'|IO|placement location", " ".join(errs)):
            hint = (f"\nThe design has {io[1]} IO pins; package {pkg} may bond out fewer. Take a larger package, "
                    "or wrap the design so that fewer ports reach the pins.")
        raise Fail(f"VERDICT: PLACE AND ROUTE FAILED (nextpnr exit {code})\n" + ("\n".join(errs[:10]) or tail(pnr, 15))
                   + (f"\nutilization: {used}" if used else "") + hint + f"\nlog: {base}.nextpnr.log")
    rep = json.load(open(base + ".report.json"))

    # ---- bitstream
    bit = base + (".bin" if fam == "ice40" else ".bit")
    pack = ["icepack", cfg, bit] if fam == "ice40" else ["ecppack", cfg, bit]
    code, so, se = sh(pack, timeout=300, cwd=out)
    if code != 0 or not os.path.isfile(bit) or os.path.getsize(bit) < 1000:
        raise Fail(f"{pack[0]} wrote no bitstream (exit {code}).\n{tail(so + se, 15)}")

    # ---- digest
    clocks = {re.sub(r"^\$glbnet\$|\$SB_IO_IN.*|_\$glb_clk|\$TRELLIS_IO_IN.*", "", c): v
              for c, v in rep["fmax"].items()}
    slow = {c: v for c, v in clocks.items() if v["achieved"] < v["constraint"]}
    unc = sorted(set(re.findall(r"IO '([^']+)' is unconstrained", pnr)))
    nomatch = [l for l in pnr.splitlines() if re.search(r"unmatched constraint|no.*match|not found", l, re.I)]
    if not clocks:
        verdict = "NO CLOCK in the design: no timing verdict"
    elif slow:
        verdict = "TIMING FAILED: " + ", ".join(f"{c} {v['achieved']:.1f} MHz < {v['constraint']:g} MHz"
                                                for c, v in slow.items())
    else:
        verdict = "TIMING MET"
    if not pins:
        verdict += "; TIMING-ONLY BUILD: no constraint file, nextpnr chose the pins, the bitstream fits no real board"
    elif unc:
        verdict += f"; {len(unc)} IO PIN(S) UNCONSTRAINED (placed anywhere, do not load this bitstream): " \
                   + ", ".join(unc[:12])
    else:
        verdict += "; all IO pins constrained"
    if latches:
        verdict += f"; {len(latches)} LATCH(ES) INFERRED: {', '.join(latches[:6])}"
    r = [f"VERDICT: {verdict}", f"{top} on {fam} {dev} {pkg}, seed {a.get('seed') or 1}, {time.time() - t0:.0f} s",
         f"utilization: {used or json.dumps(rep['utilization'])}"]
    for c, v in clocks.items():
        r.append(f"clock {c}: fmax {v['achieved']:.2f} MHz, target {v['constraint']:g} MHz"
                 + ("" if a.get("freq_mhz") or v["constraint"] != 12 else
                    " (nextpnr default, set freq_mhz: it also steers the placer)"))
    for crit in rep.get("critical_paths", []):
        same = crit["from"] == crit["to"] and "async" not in crit["from"]
        if crit.get("path") and (same or not clocks):
            r.append("critical path: " + fpga_path(crit))
    if nomatch:
        r.append("constraint messages:\n  " + "\n  ".join(nomatch[:10]))
    if warns:
        r.append(f"yosys warnings ({len(warns)}):\n  " + "\n  ".join(w[:200] for w in warns[:8]))
    pw = [l for l in pnr.splitlines() if l.startswith("Warning: ") and "unconstrained" not in l and "No PCF" not in l
          and l not in nomatch]
    if pw:
        r.append(f"nextpnr warnings ({len(pw)}):\n  " + "\n  ".join(w[9:209] for w in pw[:8]))
    r.append(f"bitstream{'' if pins and not unc else ' (no usable pinout)'}: {bit} ({os.path.getsize(bit)} bytes)")
    r.append(f"logs and netlist: {base}.yosys.log, .nextpnr.log, .json, {os.path.basename(cfg)}")
    if len(clocks) == 1 and not slow and not a.get("seed"):
        r.append("fmax moves by several % with the seed: try a few seeds before changing RTL when the margin is small")
    return {"text": "\n".join(r), "is_error": False}


# ---------------------------------------------------------------- S-parameters

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]


def plot_panels(panels, out, title, xlabel="frequency (GHz)", xlog=False):
    """panels: [(ylabel, [(label, x, y)], options)], one y-axis per panel, stacked over a common x axis."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(len(panels), 1, figsize=(9, 2.5 * len(panels) + 0.9), sharex=True, squeeze=False)
    for ax, (ylabel, series, opt) in zip(axes[:, 0], panels):
        for k, (lab, x, y) in enumerate(series[:len(SERIES)]):
            ax.plot(x, y, lw=1.8, color=SERIES[k], label=lab,
                    ls="--" if "model" in lab else "-", marker="o" if len(x) < 15 else None, ms=4)
        if len(series) > 1:
            ax.legend(fontsize=8, frameon=False, ncols=min(4, len(series)))
        for y0 in opt.get("hlines", []):
            ax.axhline(y0, color="#707070", lw=0.8, ls="--")
        for x0, txt in opt.get("vlines", []):
            ax.axvline(x0, color="#707070", lw=0.8, ls=":")
            ax.annotate(txt, (x0, 1), xycoords=("data", "axes fraction"), fontsize=8, color="#505050",
                        xytext=(3, -10), textcoords="offset points")
        if opt.get("ylim"):
            ax.set_ylim(*opt["ylim"])
        if xlog:
            ax.set_xscale("log")
        ax.set_ylabel(ylabel)
        ax.grid(True, color="#e4e4e4", lw=0.7)
        ax.set_axisbelow(True)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    axes[-1, 0].set_xlabel(xlabel)
    axes[0, 0].set_title(title, fontsize=10, loc="left")
    fig.tight_layout()
    os.makedirs(os.path.dirname(out), exist_ok=True)
    fig.savefig(out, dpi=130)
    plt.close(fig)
    return image_entry(out, 1200)


def read_touchstone(path):
    import warnings
    import numpy as np
    import skrf
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        try:
            nw = skrf.Network(path)
        except Exception as ex:
            raise Fail(f"scikit-rf cannot read {path}: {type(ex).__name__}: {str(ex)[:300]}\n"
                       "Check that the extension .sNp matches the port count and the '# GHz S MA R 50' line.")
    if len(nw.f) == 0:
        raise Fail(f"{path} contains no frequency points")
    if not np.all(np.isfinite(nw.s)):
        raise Fail(f"{path}: {int((~np.isfinite(nw.s)).any(axis=(1, 2)).sum())} frequency point(s) contain NaN or Inf")
    if np.any(np.diff(nw.f) <= 0):
        raise Fail(f"{path}: the frequency column is not strictly increasing (point "
                   f"{int(np.argmax(np.diff(nw.f) <= 0)) + 2}): file damaged, or .sNp with the wrong port count")
    notes = sorted({str(x.message).splitlines()[0][:160] for x in w if "deprecat" not in str(x.message).lower()})
    return nw, notes


def bands(f, mask):
    """[(f_lo, f_hi, touches lower edge, touches upper edge)] of the True stretches."""
    out, start = [], None
    for i, m in enumerate(list(mask) + [False]):
        if m and start is None:
            start = i
        elif not m and start is not None:
            out.append((f[start], f[i - 1], start == 0, i - 1 == len(f) - 1))
            start = None
    return out


def band_text(b):
    if b[2] and b[3]:
        return "the whole file range"
    return (f"{b[0] / 1e9:.4g}{' (first point)' if b[2] else ''} to "
            f"{b[1] / 1e9:.4g} GHz{' (last point)' if b[3] else ''}")


def inductor_z(nw):
    """{name: impedance}: one-port, or two-port with the far end grounded and driven differentially."""
    import numpy as np
    nw = nw.copy()
    nw.renormalize(50)
    s = nw.s
    if nw.nports == 1:
        with np.errstate(divide="ignore", invalid="ignore"):
            return {"one-port": 50 * (1 + s[:, 0, 0]) / (1 - s[:, 0, 0])}
    out = {}
    with np.errstate(divide="ignore", invalid="ignore"):
        g1 = s[:, 0, 0] - s[:, 0, 1] * s[:, 1, 0] / (1 + s[:, 1, 1])
        g2 = s[:, 1, 1] - s[:, 0, 1] * s[:, 1, 0] / (1 + s[:, 0, 0])
        out["single-ended, port 2 grounded"] = 50 * (1 + g1) / (1 - g1)
        out["single-ended, port 1 grounded"] = 50 * (1 + g2) / (1 - g2)
    # floating differential drive I1 = -I2 = 1 A: V = (1 + S) a with (1 - S) a = I; a pure series element makes
    # (1 - S) singular, its null vector is common mode and drops out of V1 - V2, so least squares is exact
    zd = np.empty(len(nw.f), complex)
    for i, m in enumerate(s):
        a = np.linalg.lstsq(np.eye(2) - m, np.array([1, -1], complex), rcond=1e-10)[0]
        v = 50 * (m + np.eye(2)) @ a
        zd[i] = v[0] - v[1]
    out["differential"] = zd
    return out


def q_text(q):
    return f"{q:.2f}" if abs(q) < 2000 else "above 2000 (lossless data)"


def inductor_numbers(f, z):
    """L(f), Q(f), and the summary: low-frequency L and R, peak Q, self-resonance."""
    import numpy as np
    w = 2 * np.pi * np.where(f > 0, f, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        ind, q = z.imag / w, z.imag / z.real
    pos = np.where((f > 0) & np.isfinite(z))[0]
    if len(pos) == 0:
        raise Fail("no usable frequency point for the inductance")
    srf = None
    for i, j in zip(pos[:-1], pos[1:]):
        if z.imag[i] > 0 >= z.imag[j]:
            srf = f[i] + (f[j] - f[i]) * z.imag[i] / (z.imag[i] - z.imag[j])
            break
    below = [i for i in pos if (srf is None or f[i] < srf) and np.isfinite(q[i])]
    k = max(below, key=lambda i: q[i]) if below else pos[0]
    return {"L": ind, "Q": q, "L0": ind[pos[0]], "R0": z.real[pos[0]], "f0": f[pos[0]], "srf": srf,
            "qmax": q[k], "fq": f[k], "Lq": ind[k], "edge": bool(below) and k == below[-1] and srf is None}


def t_sparam_report(a):
    import numpy as np
    path = need_file(apath(a.get("file")), "Touchstone file")
    nw, notes = read_touchstone(path)
    f, s, n = nw.f, nw.s, nw.nports
    db = 20 * np.log10(np.maximum(np.abs(s), 1e-10))
    z0 = np.unique(np.round(nw.z0.real, 6))
    r = [f"{path}: {n}-port, {len(f)} points, {f[0] / 1e9:.6g} to {f[-1] / 1e9:.6g} GHz, reference "
         + "/".join(f"{z:g}" for z in z0[:6]) + " ohm"]
    if len(f) < 3:
        notes.append(f"only {len(f)} frequency point(s): bandwidths, SRF and peak Q are not meaningful")

    # ---- passivity and reciprocity
    sv = np.linalg.svd(s, compute_uv=False)[:, 0]
    k = int(np.argmax(sv))
    offd = ~np.eye(n, dtype=bool)
    asym = np.abs(s - np.transpose(s, (0, 2, 1)))
    rec = float(asym.max()) if n > 1 else 0.0
    scale = float(np.abs(s[:, offd]).max()) if n > 1 else 1.0
    recip = n == 1 or rec <= max(0.01 * scale, 1e-4)
    passive = sv[k] <= 1 + 1e-4
    if passive:
        ptxt = "PASSIVE"
    elif n > 1 and not recip:
        ptxt = "ACTIVE (gain)"
    elif sv[k] <= 1.01:
        ptxt = "MARGINALLY NON-PASSIVE (numerical noise of the EM solver or calibration)"
    else:
        ptxt = "NOT PASSIVE although reciprocal: non-physical for a passive structure (bad de-embedding or EM setup)"
    bad = bands(f, sv > 1 + 1e-4)
    head = [ptxt + ("" if n == 1 or "reciprocal" in ptxt else ", reciprocal" if recip else ", non-reciprocal")]
    r.append(f"passivity: largest singular value {sv[k]:.6f} at {f[k] / 1e9:.5g} GHz (passive: <= 1)"
             + ("; exceeded in " + ", ".join(band_text(b) for b in bad[:4]) if bad else ""))
    if n > 1:
        i, p, q = np.unravel_index(np.argmax(asym), asym.shape)
        r.append(f"reciprocity: max |Sij - Sji| = {rec:.3g}"
                 + ("" if recip else f" (S{p + 1}{q + 1}/S{q + 1}{p + 1} at {f[i] / 1e9:.5g} GHz)"))

    # ---- S at chosen frequencies
    want = [float(x) * 1e9 for x in as_list(a.get("freqs_ghz"))]
    outside = [x for x in want if not f[0] - 1 <= x <= f[-1] + 1]
    if outside:
        raise Fail(f"freqs_ghz outside the file ({f[0] / 1e9:g} to {f[-1] / 1e9:g} GHz): "
                   + ", ".join(f"{x / 1e9:g}" for x in outside))
    pts = want or [f[i] for i in sorted({int(round(x)) for x in np.linspace(0, len(f) - 1, min(6, len(f)))})]

    def at(x, y):
        return np.interp(x, f, y.real) + (1j * np.interp(x, f, y.imag) if np.iscomplexobj(y) else 0)
    pairs = [(i, j) for i in range(n) for j in range(n)]
    if n > 2:  # diagonal and one triangle of a reciprocal network, the largest couplings first
        pairs = [(i, i) for i in range(n)] + sorted(
            [(i, j) for i in range(n) for j in range(n) if (i > j if recip else i != j)],
            key=lambda t: -db[:, t[0], t[1]].max())
        if len(pairs) > 12:
            notes.append(f"{len(pairs) - 12} weaker coupling terms are not listed")
            pairs = pairs[:12]
    r.append("|S| in dB (phase in deg):\n  f (GHz)  " + "  ".join(f"{'S%d%d' % (i + 1, j + 1):>15s}" for i, j in pairs))
    for x in pts:
        row = []
        for i, j in pairs:
            v = at(x, s[:, i, j])
            row.append(f"{20 * np.log10(max(abs(v), 1e-10)):8.2f} ({np.degrees(np.angle(v)):+4.0f})")
        r.append(f"  {x / 1e9:<8.5g} " + "  ".join(f"{c:>15s}" for c in row))

    # ---- match bandwidth
    lim = float(a.get("return_loss_db") or 10)
    for i in range(min(n, 6)):
        bs = bands(f, db[:, i, i] <= -lim)
        kb = int(np.argmin(db[:, i, i]))
        txt = "never reached" if not bs else "; ".join(
            band_text(b) + ("" if b[2] or b[3] else f" ({200 * (b[1] - b[0]) / (b[1] + b[0]):.1f} % bandwidth)")
            for b in bs[:3])
        r.append(f"port {i + 1} return loss >= {lim:g} dB: {txt}; best match {-db[kb, i, i]:.1f} dB "
                 f"at {f[kb] / 1e9:.5g} GHz")
    panels = []
    if n == 2:
        k21 = int(np.argmax(db[:, 1, 0]))
        b3 = [b for b in bands(f, db[:, 1, 0] >= db[k21, 1, 0] - 3) if b[0] <= f[k21] <= b[1]]
        r.append(f"S21: max {db[k21, 1, 0]:.2f} dB at {f[k21] / 1e9:.5g} GHz, within 3 dB of it: {band_text(b3[0])}")
        same = np.abs(db[:, 0, 0] - db[:, 1, 1]).max() < 0.05
        labels = [(1, 0), (0, 0)] + ([] if same else [(1, 1)]) + ([] if recip else [(0, 1)])
    else:
        labels = pairs[:8]
    floor = min(max(-80.0, float(min(db[:, i, j].min() for i, j in labels)) - 3), -5)
    same = n == 2 and (1, 1) not in labels
    panels.append(("|S| (dB)", [("S11 = S22" if same and i == j == 0 else f"S{i + 1}{j + 1}", f / 1e9,
                                 np.maximum(db[:, i, j], floor)) for i, j in labels], {}))

    # ---- stability of an active two-port
    if n == 2 and not passive and not recip:
        s11, s12, s21, s22 = s[:, 0, 0], s[:, 0, 1], s[:, 1, 0], s[:, 1, 1]
        det = s11 * s22 - s12 * s21
        with np.errstate(divide="ignore", invalid="ignore"):
            loop = np.maximum(np.abs(s12 * s21), 1e-30)
            kf = (1 - np.abs(s11) ** 2 - np.abs(s22) ** 2 + np.abs(det) ** 2) / (2 * loop)
            mu = (1 - np.abs(s11) ** 2) / (np.abs(s22 - det * np.conj(s11)) + loop)
            msg = np.abs(s21) / np.maximum(np.abs(s12), 1e-30)
            mag = np.where(mu > 1, msg * (kf - np.sqrt(np.maximum(kf ** 2 - 1, 0))), msg)
        magdb = 10 * np.log10(np.maximum(mag, 1e-30))
        un = bands(f, mu < 1)
        head.append("UNCONDITIONALLY STABLE over the whole file" if not un else
                    "POTENTIALLY UNSTABLE in " + ", ".join(band_text(b) for b in un[:4]))
        r.append("stability (mu > 1, equivalent to K > 1 and |delta| < 1, means unconditionally stable):\n"
                 "  f (GHz)       K       mu   |delta|   MAG or MSG (dB)")
        for x in pts:
            m = at(x, mu)
            r.append(f"  {x / 1e9:<8.5g} {at(x, kf):8.3f} {m:8.3f} {abs(at(x, det)):8.3f}   "
                     f"{at(x, magdb):6.2f} {'MAG' if m > 1 else 'MSG'}")
        i = int(np.argmin(mu))
        r.append(f"smallest mu: {mu[i]:.3f} at {f[i] / 1e9:.5g} GHz")
        panels.append(("mu, K", [("mu", f / 1e9, np.clip(mu, -1, 5)), ("K", f / 1e9, np.clip(kf, -1, 5))],
                       {"hlines": [1.0]}))

    # ---- inductor view
    ind = a.get("inductor")
    if ind and n > 2:
        raise Fail("inductor=true needs a 1- or 2-port file")
    if n <= 2 and ind is not False and (passive or sv[k] < 1.01 or ind):
        zs = inductor_z(nw)
        main = zs.get("differential", zs.get("one-port"))
        first = int(np.argmax(f > 0))
        looks = main[first].imag > 0 and abs(main[first].imag) > 0.05 * abs(main[first].real) or \
            (main[first].imag > 0 and inductor_numbers(f, main)["qmax"] > 1)
        looks = looks and f[-1] > 3 * f[first] and (n == 1 or db[first, 1, 0] > -6)
        if ind and main[first].imag <= 0:
            head.append(f"NOT INDUCTIVE at {f[first] / 1e9:g} GHz (reactance {main[first].imag:.4g} ohm)")
        elif ind or looks:
            res = {nm: inductor_numbers(f, z) for nm, z in zs.items()}
            r.append("as an inductor (L = Im Z / omega, Q = Im Z / Re Z" + ("" if ind else
                     "; shown because it is inductive at low frequency, inductor=false hides it") + "):")
            for nm, v in res.items():
                srf = f"{v['srf'] / 1e9:.4g} GHz" if v["srf"] else f"above {f[-1] / 1e9:g} GHz (not in the file)"
                r.append(f"  {nm}: L {eng(v['L0'], 'H')} and R {v['R0']:.4g} ohm at {v['f0'] / 1e9:.4g} GHz, peak Q "
                         f"{q_text(v['qmax'])} at {v['fq'] / 1e9:.4g} GHz"
                         f"{' (band edge: the peak may be higher)' if v['edge'] else ''} where L = "
                         f"{eng(v['Lq'], 'H')}, SRF {srf}")
                for x in want:
                    if x > 0:
                        zz = at(x, zs[nm])
                        r.append(f"    at {x / 1e9:g} GHz: L {eng(zz.imag / (2 * np.pi * x), 'H')}, "
                                 f"Q {q_text(zz.imag / zz.real)}, R {zz.real:.4g} ohm")
            show = [("one-port", "one-port")] if n == 1 else [
                ("differential", "differential"), ("single-ended, port 2 grounded", "single-ended")]
            L0 = res[show[0][0]]["L0"]
            sm = [(lab, res[nm]) for nm, lab in show]
            vl = [(sm[0][1]["srf"] / 1e9, "SRF" if n == 1 else "SRF (diff.)")] if sm[0][1]["srf"] else []
            fg = f / 1e9
            unit, div = ("nH", 1e-9) if L0 > 5e-10 else ("pH", 1e-12)
            panels.append((f"L ({unit})", [(lab, fg, np.clip(v["L"], -2 * L0, 5 * L0) / div) for lab, v in sm],
                           {"vlines": vl}))
            qm = max(v["qmax"] for _, v in sm)
            panels.append(("Q", [(lab, fg, np.clip(v["Q"], -0.3 * qm, 1.2 * qm)) for lab, v in sm],
                           {"hlines": [0], "vlines": vl}))
    out = apath(a.get("output")) or os.path.join(
        out_dir(path), os.path.splitext(os.path.basename(path))[0] + "_sparam.png")
    if os.path.exists(out):
        os.remove(out)
    img = plot_panels(panels, out, os.path.basename(path), xlog=bool(a.get("xlog")))
    if notes:
        r.append("notes: " + "; ".join(notes[:6]))
    r.append(f"plot: {out}")
    return {"text": "VERDICT: " + "; ".join(head) + "\n" + "\n".join(r), "images": [img] if img else []}


STRUCTURES = {"inductor-pi": 2, "inductor-wideband": 2, "inductor-ct": 3, "mim-cap": 2, "tline-rlgc": 2,
              "wilkinson-inphase": 3, "wilkinson": 3, "balun": 4, "branchline": 4}


def ngspice_sparam(netlist, subckt, n, z0, f, folder):
    """S(f) of a subcircuit p1..pn with ground 0, simulated by ngspice: one copy per driven port."""
    import numpy as np
    from eda_helper import read_raw
    pos = f[f > 0]
    lin = np.ptp(np.diff(pos)) < 0.05 * np.mean(np.diff(pos)) if len(pos) > 2 else True
    if lin or pos[-1] / pos[0] < 10:
        sweep = f"lin {max(801, 2 * len(pos) - 1)} {pos[0]:.12g} {pos[-1]:.12g}"
    else:
        sweep = f"dec 200 {pos[0]:.12g} {pos[-1] * 1.02:.12g}"
    lines = ["* S-parameter check of the fitted model", f".include {os.path.basename(netlist)}"]
    save = []
    for j in range(n):
        nodes = [f"n{j + 1}_{i + 1}" for i in range(n)]
        lines.append(f"X{j + 1} {' '.join(nodes)} {subckt}")
        for i, nd in enumerate(nodes):
            if i == j:
                lines += [f"V{j + 1} s{j + 1} 0 dc 0 ac 1", f"Rs{j + 1} s{j + 1} {nd} {z0[i]:.9g}"]
            else:
                lines.append(f"Rt{j + 1}_{i + 1} {nd} 0 {z0[i]:.9g}")
            save.append(f"v({nd})")
    tb = os.path.join(folder, "check_tb.spice")
    raw = os.path.join(folder, "check.raw")
    lines += [".control", "set filetype=binary", f"save {' '.join(save)}", "op", f"ac {sweep}", f"write {raw}", "quit",
              ".endc", ".end"]
    with open(tb, "w") as h:
        h.write("\n".join(lines) + "\n")
    if os.path.exists(raw):
        os.remove(raw)
    code, so, se = sh(["ngspice", "-b", "-o", os.path.join(folder, "check.log"), tb], timeout=300, cwd=folder,
                      env={"DISPLAY": ""})
    if not os.path.isfile(raw):
        log = os.path.join(folder, "check.log")
        raise Fail("the fitted netlist does not simulate in ngspice:\n"
                   + tail((open(log, errors="replace").read() if os.path.isfile(log) else "") + so + se, 20))
    pl = [p for p in read_raw(raw) if p["complex"]][-1]
    fs = np.real(pl["data"]["frequency"])
    s = np.empty((len(pos), n, n), complex)
    for j in range(n):
        for i in range(n):
            v = pl["data"][f"v(n{j + 1}_{i + 1})"]
            v = np.interp(pos, fs, v.real) + 1j * np.interp(pos, fs, v.imag)
            s[:, i, j] = 2 * v * math.sqrt(z0[j] / z0[i]) - (1 if i == j else 0)
    return pos, s


def t_fit_lumped(a):
    import numpy as np
    import skrf
    path = need_file(apath(a.get("file")), "Touchstone file")
    nw, _ = read_touchstone(path)
    n = nw.nports
    struct = (a.get("structure") or "universal").lower()
    if struct != "universal":
        if struct not in STRUCTURES:
            raise Fail(f"structure must be universal or one of {', '.join(STRUCTURES)}")
        if STRUCTURES[struct] != n:
            raise Fail(f"structure {struct} needs a {STRUCTURES[struct]}-port file, this one has {n} port(s)")
    if len(nw.f) < 10:
        raise Fail(f"only {len(nw.f)} frequency points: too few to fit a model")
    stem = re.sub(r"\W", "_", os.path.splitext(os.path.basename(path))[0])
    stem = stem if stem[0].isalpha() else "m_" + stem
    out = apath(a.get("output")) or os.path.join(out_dir(path), f"{stem}_{struct.replace('-', '_')}.spice")
    sub = os.path.splitext(os.path.basename(out))[0]
    if not re.fullmatch(r"[A-Za-z]\w*", sub):
        raise Fail(f"the output file name becomes the subcircuit name: use letters, digits and _ only, not '{sub}'")
    work = fresh_dir(os.path.join(os.path.dirname(out), f"fit_{sub}"))
    tol = float(a.get("max_error") or 0.03)
    f = nw.f
    lo, hi = (float(a[k]) * 1e9 if a.get(k) is not None else None for k in ("fmin_ghz", "fmax_ghz"))
    keep = (f > 0) & (f >= (lo or 0) * (1 - 1e-9)) & (f <= (hi or f[-1]) * (1 + 1e-9))
    if keep.sum() < 5:
        raise Fail("fewer than 5 data points between fmin_ghz and fmax_ghz "
                   f"(file: {f[0] / 1e9:g} to {f[-1] / 1e9:g} GHz)")
    z0 = nw.z0.real[0]
    sv = float(np.linalg.svd(nw.s[keep], compute_uv=False)[:, 0].max())
    orders = [int(a["order"])] if a.get("order") else [k for k in (6, 10, 16, 24) if k * n <= 72 or k == 6]
    tries, best = [], None
    timeout = int(a.get("timeout_s") or 600)
    for order in orders if struct == "universal" else [None]:
        net = os.path.join(work, f"{sub}.spice")
        if os.path.exists(net):
            os.remove(net)
        cmd = ["snp2le", "-b", "convert", path, "--no-progress", "--values", "-o", net]
        cmd += ["--mode", "universal", "--order", str(order)] if order else \
            ["--mode", "structure", "--structure", struct]
        for key, val in (("--fmin", lo), ("--fmax", hi)):
            cmd += [key, f"{val:.9g}"] if val else []
        if a.get("fext_ghz") and not order:
            cmd += ["--fext", f"{float(a['fext_ghz'])}GHz"]
        code, so, se = sh(cmd, timeout=timeout, cwd=work)
        msg = so + se
        if code != 0 or not os.path.isfile(net) or "[FAIL]" in msg:
            tries.append((order, None, tail(msg, 8)))
            continue
        ports = re.search(rf"^\.subckt\s+{re.escape(sub)}((?:\s+p\d+)+)\s*$", open(net).read(), re.M | re.I)
        if not ports or len(ports.group(1).split()) != n:
            raise Fail(f"unexpected subcircuit in {net}: expected .subckt {sub} p1..p{n}")
        fm, sm = ngspice_sparam(net, sub, n, z0, f[keep], work)
        err = np.abs(sm - nw.s[keep])
        res = {"order": order, "max": float(err.max()), "rms": float(np.sqrt((err ** 2).mean())), "err": err, "s": sm,
               "f": fm, "msg": msg, "text": open(net).read()}
        tries.append((order, res["max"], ""))
        if best is None or res["max"] < best["max"]:
            best = res
        if res["max"] <= min(tol, 0.01):
            break
    if best is None:
        raise Fail("snp2le produced no model:\n" + "\n".join(f"order {o}: {m}" if o else m for o, _, m in tries)
                   + ("\nThe data is not passive (largest singular value "
                      f"{sv:.3f}): see sparam_report." if sv > 1.001 else ""))
    with open(out, "w") as h:
        h.write(best["text"])
    err, fm = best["err"], best["f"]
    k, i, j = np.unravel_index(np.argmax(err), err.shape)
    svm = float(np.linalg.svd(best["s"], compute_uv=False)[:, 0].max())
    ok = best["max"] <= tol
    r = [f"VERDICT: {'MODEL REPRODUCES THE DATA' if ok else 'POOR FIT'}: ngspice run of the netlist against the file, "
         f"max |dS| {best['max']:.4f} at S{i + 1}{j + 1}, {fm[k] / 1e9:.4g} GHz, "
         f"rms {best['rms']:.4f} (limit max_error {tol:g})",
         f"netlist: {out}   (.include it, then: Xname {' '.join('p%d' % (q + 1) for q in range(n))} {sub}; "
         "ground is node 0)",
         f"model: {struct}" + (f", order {best['order']}" if best["order"] else "")
         + f"; {fm[0] / 1e9:.4g} to {fm[-1] / 1e9:.4g} GHz, {n} port(s), reference "
         + "/".join(f"{z:g}" for z in np.unique(z0)) + " ohm",
         f"passivity: data largest singular value {sv:.5f}, simulated model {svm:.5f}"
         + (" -> MODEL NOT PASSIVE: transient runs may diverge" if svm > 1.001 else "")]
    if svm > 1.001:
        r[0] += f"; WARNING: THE MODEL IS NOT PASSIVE (gain {svm:.3f}), it can make a transient simulation diverge"
    if sv > 1.001:
        r.append("the data itself is not passive, a passive model cannot follow it (see sparam_report)")
    if len(tries) > 1:
        r.append("orders tried: " + ", ".join(f"{o}: " + (f"max |dS| {m:.4f}" if m is not None else "failed")
                                             for o, m, _ in tries))
    if n <= 2:  # what an inductor user cares about
        net = skrf.Network(f=fm, s=best["s"], z0=z0, f_unit="Hz")
        zd, zm = inductor_z(nw), inductor_z(net)
        key = "differential" if n == 2 else "one-port"
        z = zd[key][keep]
        if (z[0].imag > 0.05 * abs(z[0].real) and fm[-1] > 3 * fm[0]) or struct.startswith("inductor"):
            r.append("L, Q and SRF, data -> ngspice model:")
            for nm in zd:
                d, m = inductor_numbers(fm, zd[nm][keep]), inductor_numbers(fm, zm[nm])
                srf = [f"{v['srf'] / 1e9:.4g} GHz" if v["srf"] else "none in band" for v in (d, m)]
                r.append(f"  {nm}: L({fm[0] / 1e9:.3g} GHz) {eng(d['L0'], 'H')} -> {eng(m['L0'], 'H')}, "
                         f"peak Q {q_text(d['qmax'])} -> {q_text(m['qmax'])}, SRF {srf[0]} -> {srf[1]}")
                off = max(abs(m["qmax"] / d["qmax"] - 1), abs(m["L0"] / d["L0"] - 1))
                if off > 0.1 and d["qmax"] < 2000 and "WARNING" not in r[0]:
                    r[0] += f"; WARNING: L or peak Q is off by {100 * off:.0f} %, a low-loss coil hides in small |dS|"
    vals = re.findall(r"^\s+(\w+)\s+= (.+)$", best["msg"], re.M)
    if struct != "universal" and vals:
        r.append("elements: " + ", ".join(f"{a_} = {b_}" for a_, b_ in vals))
    msgs = [l.strip() for l in best["msg"].splitlines() if re.search(r"note:|\[WARN\]", l)]
    if msgs:
        r.append("snp2le: " + "\n  ".join(m[:220] for m in msgs[:8]))
    if not ok:
        tip = ("raise order, or narrow the band with fmin_ghz / fmax_ghz" if struct == "universal" else
               "an extracted structure is exact near fext_ghz only: narrow the band, or use structure=universal")
        r.append(f"next: {tip}")
    fg = fm / 1e9
    sd = nw.s[keep]
    show = [(0, 0)] + ([(1, 0)] if n > 1 else [])
    panels = [("|S| (dB)", [(f"S{p + 1}{q + 1} {w}", fg, 20 * np.log10(np.maximum(np.abs(x[:, p, q]), 1e-5)))
                            for p, q in show for w, x in (("data", sd), ("ngspice model", best["s"]))], {}),
              ("max |dS|", [("error", fg, err.max(axis=(1, 2)))], {"hlines": [tol]})]
    png = os.path.splitext(out)[0] + "_fit.png"
    img = plot_panels(panels, png, f"{os.path.basename(path)}: {struct} model against data")
    r.append(f"plot: {png}   check run: {work}/check_tb.spice")
    return {"text": "\n".join(r), "images": [img] if img else [], "is_error": not ok}


# ---------------------------------------------------------------- FastHenry2: inductance and resistance

MU0 = 4e-7 * math.pi


def filaments(size, delta, most):
    """Odd filament count with an edge filament of at most half a skin depth (sizes double towards the middle)."""
    k = 0
    while size / (3 * 2 ** k - 2) > delta / 2 and 2 * k + 1 < most:
        k += 1
    return 2 * k + 1


def geometry_inp(a, sigma, fmax):
    """FastHenry input text for a straight wire or a square spiral; returns (text, description, {formula: L})."""
    shape = a["shape"].lower()

    def um(key):
        if a.get(key) is None:
            raise Fail(f"shape={shape} needs {key} (micrometres)")
        v = float(a[key])
        if v <= 0:
            raise Fail(f"{key} must be positive")
        return v
    w, t = um("width_um"), um("thickness_um")
    if shape == "wire":
        ln = um("length_um")
        pts = [(0, 0), (ln, 0)]
        if ln < w + t:
            raise Fail("the wire is shorter than width + thickness: the filament model does not apply")
        lm, r = ln * 1e-6, (w + t) / ln
        ref = {"Rosa/Grover straight bar": 2e-7 * lm * (math.log(2 / r) + 0.50049 + r / 3)}
        desc = f"straight wire {ln:g} x {w:g} x {t:g} um"
    elif shape == "spiral":
        n, s, do = float(a.get("turns") or 0), um("spacing_um"), um("outer_um")
        sides = round(4 * n)
        if sides < 1 or abs(4 * n - sides) > 1e-6:
            raise Fail("turns must be a positive multiple of 0.25")
        d0, p = do - w, w + s
        lens = [d0 - p * max(0, (k - 1) // 2) for k in range(sides)]
        di = do - 2 * n * w - 2 * max(n - 1, 0) * s
        if min(lens) <= w or di <= 0:
            raise Fail(f"{n:g} turns of {w:g} um lines with {s:g} um spacing do not fit into {do:g} um "
                       f"(inner opening would be {di:g} um)")
        pts = [(0, 0)]
        for k, l in enumerate(lens):
            dx, dy = ((1, 0), (0, 1), (-1, 0), (0, -1))[k % 4]
            pts.append((pts[-1][0] + dx * l, pts[-1][1] + dy * l))
        dn, up = MU0 * n * n, 1e-6
        davg, rho = (do + di) / 2 * up, (do - di) / (do + di)
        ref = {"modified Wheeler": 2.34 * dn * davg / (1 + 2.75 * rho),
               "current sheet (Mohan)": dn * davg * 1.27 / 2 * (math.log(2.07 / rho) + 0.18 * rho + 0.13 * rho * rho)}
        desc = (f"square spiral, {n:g} turns, line {w:g} um, spacing {s:g} um, outer {do:g} um, inner {di:g} um, "
                f"thickness {t:g} um, wire length {sum(lens):.4g} um")
    else:
        raise Fail("shape must be wire or spiral; anything else: write a FastHenry .inp and pass file=")
    delta = math.sqrt(1 / (math.pi * fmax * MU0 * sigma)) * 1e6
    nw, nh = filaments(w, delta, 11), filaments(t, delta, 7)
    inp = [f"* {desc}", ".units um", f".default z=0 sigma={sigma * 1e-6:.6g} w={w:g} h={t:g} nwinc={nw} nhinc={nh}"]
    inp += [f"n{i + 1} x={x:.6g} y={y:.6g}" for i, (x, y) in enumerate(pts)]
    inp += [f"e{i + 1} n{i + 1} n{i + 2}" for i in range(len(pts) - 1)]
    inp += [f".external n1 n{len(pts)}"]
    note = f"{nw} x {nh} filaments per segment, skin depth {delta:.3g} um at {fmax / 1e9:g} GHz"
    return "\n".join(inp), desc, ref, note


def read_zc(path):
    """[(f, Z matrix)], port names, of a FastHenry Zc.mat."""
    import numpy as np
    text = open(path, errors="replace").read()
    names = {int(m.group(1)): (m.group(4) or f"{m.group(2)}-{m.group(3)}").strip()
             for m in re.finditer(r"^Row (\d+):\s+(\S+)\s+to\s+([^\s,]+)(?:, port name: (.*))?$", text, re.M)}
    out = []
    for blk in re.split(r"^Impedance matrix for frequency = ", text, flags=re.M)[1:]:
        head, body = blk.split("\n", 1)
        f, n = float(head.split()[0]), int(head.split()[1])
        num = re.findall(r"([-+\d.eE]+|nan|[-+]?inf)\s+([-+][\d.eE+-]+|[-+]?nan|[-+]?inf)j", body)
        if len(num) != n * n:
            raise Fail(f"{path}: matrix at {f:g} Hz has {len(num)} entries instead of {n * n}")
        out.append((f, np.array([complex(float(x), float(y)) for x, y in num]).reshape(n, n)))
    return out, [names.get(i + 1, f"port{i + 1}") for i in range(len(names))]


def t_inductance_extract(a):
    import numpy as np
    timeout = int(a.get("timeout_s") or 600)
    fmin, fmax = float(a.get("fmin_ghz") or 0.1) * 1e9, float(a.get("fmax_ghz") or 20) * 1e9
    if not 0 < fmin <= fmax:
        raise Fail("need 0 < fmin_ghz <= fmax_ghz")
    ref, note, sigma = {}, None, None
    if a.get("file") and a.get("shape"):
        raise Fail("give either file=<x.inp> or shape=wire|spiral, not both")
    if a.get("file"):
        src = need_file(apath(a["file"]), "FastHenry input file")
        text = open(src, errors="replace").read()
        stem, base = os.path.splitext(os.path.basename(src))[0], out_dir(src)
        desc = src
        own = re.search(r"^\s*\.freq\b.*$", text, re.M | re.I)
        if own and (a.get("fmin_ghz") or a.get("fmax_ghz")):
            text = text.replace(own.group(0), "")
            own = None
        if not re.search(r"^\s*\.external\b", text, re.M | re.I):
            raise Fail(f"{src} has no .external line: FastHenry needs one per port (.external node1 node2 name)")
    elif a.get("shape"):
        if a.get("rsheet_mohm"):
            sigma = 1 / (float(a["rsheet_mohm"]) * 1e-3 * float(a.get("thickness_um") or 1) * 1e-6)
        else:
            sigma = float(a.get("sigma") or 5.8e7)
        if sigma < 1e3:
            raise Fail("sigma is the conductivity in S/m (copper 5.8e7, aluminium 3.5e7)")
        text, desc, ref, note = geometry_inp(a, sigma, fmax)
        stem, base, own = a["shape"].lower(), os.getcwd(), None
    else:
        raise Fail("pass file=<x.inp>, or shape=wire (length_um, width_um, thickness_um) / "
                   "shape=spiral (turns, width_um, spacing_um, outer_um, thickness_um)")
    if not own:
        text = re.sub(r"^\s*\.end\s*$", "", text, flags=re.M | re.I).rstrip()
        dec = math.log10(fmax / fmin)  # a fractional ndec makes the last point land on fmax
        ndec = max(1, round(dec * float(a.get("points_per_decade") or 4))) / dec if dec else 1
        text += f"\n.freq fmin={fmin:.9g} fmax={fmax * 1.0001:.9g} ndec={ndec:.9g}\n.end\n"
    work = fresh_dir(apath(a.get("output_dir")) or os.path.join(base, f"fasthenry_{stem}"))
    inp = os.path.join(work, stem + ".inp")
    with open(inp, "w") as f:
        f.write(text)
    t0 = time.time()
    code, so, se = sh(["fasthenry", inp, "-p", "diag"], timeout=timeout, cwd=work)
    log = so + se
    with open(os.path.join(work, "fasthenry.log"), "w") as f:
        f.write(log)
    zc = os.path.join(work, "Zc.mat")
    if code != 0 or not os.path.isfile(zc) or os.path.getsize(zc) == 0:
        raise Fail(f"FastHenry failed (exit {code}):\n{tail(log, 12)}\ninput: {inp}")
    data, names = read_zc(zc)
    if not data:
        raise Fail(f"FastHenry wrote no impedance matrix.\n{tail(log, 12)}")
    bad = [f for f, z in data if not np.isfinite(z).all()]
    if bad:
        raise Fail(f"FastHenry returned NaN at {len(bad)} frequencies: check {inp} for zero-size or overlapping "
                   "segments")
    fr = np.array([d[0] for d in data])
    z = np.array([d[1] for d in data])
    w = 2 * np.pi * fr
    n = z.shape[1]
    ind = z.imag / w[:, None, None]
    diag = np.array([ind[:, i, i] for i in range(n)])
    warn = []
    if (diag <= 0).any() or (np.array([z[:, i, i].real for i in range(n)]) < 0).any():
        warn.append("a port has non-positive inductance or resistance: wrong geometry or units")
    if fr.max() > 1e12:
        warn.append(f"the .freq line of the file goes to {fr.max():.3g} Hz: set fmin_ghz / fmax_ghz for a useful table")
    r = [desc, f"FastHenry: {len(fr)} frequencies, {time.time() - t0:.1f} s" + (f"; {note}; sigma {sigma:.3g} S/m"
                                                                               if note else "")]
    if n == 1:
        q = z[:, 0, 0].imag / np.maximum(z[:, 0, 0].real, 1e-30)
        head = f"L = {eng(ind[0, 0, 0], 'H')}, R = {eng(z[0, 0, 0].real, 'ohm')} at {eng(fr[0], 'Hz', 3)}"
        pick = range(len(fr)) if len(fr) <= 14 else sorted({int(round(x)) for x in np.linspace(0, len(fr) - 1, 14)})
        r.append("      f          L            R         Q (conductor loss only)")
        r += [f"  {eng(fr[k], 'Hz', 3):>9s}  {eng(ind[k, 0, 0], 'H'):>10s}  {eng(z[k, 0, 0].real, 'ohm'):>10s}  "
              f"{q[k]:8.2f}" for k in pick]
        for nm, v in ref.items():
            r.append(f"formula {nm}: {eng(v, 'H')}, FastHenry at the lowest frequency is "
                     f"{100 * (ind[0, 0, 0] / v - 1):+.1f} % off it")
        off = [nm for nm, v in ref.items() if abs(ind[0, 0, 0] / v - 1) > 0.15]
        if off:
            warn.append(f"more than 15 % away from {', '.join(off)}: check the inputs, or the formula is not valid")
        panels = [("L (nH)", [("L", fr / 1e9, ind[:, 0, 0] * 1e9)], {}),
                  ("R (ohm)", [("R", fr / 1e9, z[:, 0, 0].real)], {}), ("Q", [("Q", fr / 1e9, q)], {})]
    else:
        head = f"{n} ports, L {eng(diag[:, 0].min(), 'H')} to {eng(diag[:, 0].max(), 'H')} at {eng(fr[0], 'Hz', 3)}"
        for k in sorted({0, len(fr) - 1}):
            r.append(f"at {eng(fr[k], 'Hz', 3)}:  port: L, R")
            for i in range(min(n, 16)):
                r.append(f"  {names[i]}: {eng(ind[k, i, i], 'H')}, {eng(z[k, i, i].real, 'ohm')}")
            kk = [(ind[k, i, j] / math.sqrt(max(ind[k, i, i] * ind[k, j, j], 1e-60)), i, j)
                  for i in range(n) for j in range(i)]
            r.append("  strongest coupling: " + "; ".join(
                f"{names[j]}/{names[i]} k = {c:+.4f}, M = {eng(ind[k, i, j], 'H')}"
                for c, i, j in sorted(kk, key=lambda t: -abs(t[0]))[:10]))
        sel = list(range(min(n, 8)))
        panels = [("L (nH)", [(names[i], fr / 1e9, ind[:, i, i] * 1e9) for i in sel], {}),
                  ("R (ohm)", [(names[i], fr / 1e9, z[:, i, i].real) for i in sel], {})]
    imgs = []
    if len(fr) > 1:
        png = os.path.join(work, stem + "_LR.png")
        img = plot_panels(panels, png, desc[:110], xlog=True)
        imgs = [img] if img else []
        r.append(f"plot: {png}")
    r.append(f"matrix: {zc}   input: {inp}")
    r.append("partial inductance of the drawn conductors only: no substrate loss, no capacitance (no SRF)"
             + (", no underpass" if ref and "Rosa" not in str(ref) else ""))
    if warn:
        r.append("WARNING: " + "; ".join(warn))
    return {"text": f"RESULT: {head}" + ("  (see WARNING)" if warn else "") + "\n" + "\n".join(r), "images": imgs}


# ---------------------------------------------------------------- FasterCap: capacitance

def box_panels(name, boxes):
    """Outer faces of the union of axis-parallel boxes as FastCap quadrilaterals (inner faces would be singular)."""
    cut = [sorted({b[k + s] for b in boxes for s in (0, 3)}) for k in range(3)]
    cells = set()
    for b in boxes:
        rng = [range(cut[k].index(b[k]), cut[k].index(b[k + 3])) for k in range(3)]
        cells |= {(i, j, k) for i in rng[0] for j in rng[1] for k in rng[2]}
    out = [f"0 {name}"]
    for c in sorted(cells):
        lo, hi = [cut[k][c[k]] for k in range(3)], [cut[k][c[k] + 1] for k in range(3)]
        for ax in range(3):
            for side, at in ((-1, lo[ax]), (1, hi[ax])):
                nb = list(c)
                nb[ax] += side
                if tuple(nb) in cells:
                    continue
                u, v = [k for k in range(3) if k != ax]
                pts = []
                for pu, pv in ((lo[u], lo[v]), (hi[u], lo[v]), (hi[u], hi[v]), (lo[u], hi[v])):
                    p = [0.0] * 3
                    p[ax], p[u], p[v] = at, pu, pv
                    pts += p
                out.append(f"Q {name} " + " ".join(f"{x * 1e-6:.9g}" for x in pts))
    return "\n".join(out) + "\n"


def boxes_to_lst(cond, eps, work):
    clean = {}
    for name, boxes in cond.items():
        if not re.fullmatch(r"\w+", name):
            raise Fail(f"conductor name '{name}': use letters, digits and _ only")
        boxes = [boxes] if boxes and not isinstance(boxes[0], (list, tuple)) else boxes
        for b in boxes or []:
            if len(b) != 6 or any(float(b[k]) == float(b[k + 3]) for k in range(3)):
                raise Fail(f"conductor {name}: a box is [x1, y1, z1, x2, y2, z2] in um with non-zero size, got {b}")
            b = [float(x) for x in b]
            clean.setdefault(name, []).append([min(b[k], b[k + 3]) for k in range(3)] +
                                              [max(b[k], b[k + 3]) for k in range(3)])
    if not clean:
        raise Fail("conductors is empty")
    names = list(clean)
    for i, n1 in enumerate(names):
        for n2 in names[:i]:
            for p in clean[n1]:
                for q in clean[n2]:
                    if all(p[k] <= q[k + 3] and q[k] <= p[k + 3] for k in range(3)):
                        raise Fail(f"conductors {n1} and {n2} touch or overlap: {p} and {q}")
    lst = []
    for n in names:
        with open(os.path.join(work, n + ".qui"), "w") as f:
            f.write(box_panels(n, clean[n]))
        lst.append(f"C {n}.qui {eps:g} 0 0 0")
    path = os.path.join(work, "boxes.lst")
    with open(path, "w") as f:
        f.write("\n".join(lst) + "\n")
    return path


def t_capacitance_extract(a):
    acc = float(a.get("accuracy") or 0.01)
    if not 1e-4 <= acc <= 0.2:
        raise Fail("accuracy is the relative error target, 0.0001 to 0.2 (default 0.01)")
    if bool(a.get("file")) == bool(a.get("conductors")):
        raise Fail("pass file=<x.lst|.qui|.geo>, or conductors={name: [[x1,y1,z1,x2,y2,z2], ...]} in um (with eps_r)")
    scale = 1.0
    if a.get("file"):
        src = need_file(apath(a["file"]), "FasterCap input file")
        unit = str(a.get("unit") or "m").lower()
        if unit not in ("m", "mm", "um", "nm"):
            raise Fail("unit (of the coordinates in the file) must be m, mm, um or nm")
        scale = {"m": 1.0, "mm": 1e-3, "um": 1e-6, "nm": 1e-9}[unit]
        stem = os.path.splitext(os.path.basename(src))[0]
        work = fresh_dir(apath(a.get("output_dir")) or os.path.join(out_dir(src), f"fastercap_{stem}"))
        what = f"{src} (coordinates in {unit})"
    else:
        eps = float(a.get("eps_r") or 1)
        work = fresh_dir(apath(a.get("output_dir")) or os.path.join(os.getcwd(), "fastercap_boxes"))
        src = boxes_to_lst(a["conductors"], eps, work)
        stem, what = "boxes", f"{len(a['conductors'])} conductor(s) from boxes in a uniform dielectric, eps_r {eps:g}"
    rep = os.path.join(work, "report.json")  # FasterCap refuses to overwrite it, fresh_dir has removed it
    t0 = time.time()
    # collocation: on thin gaps the Galerkin scheme jumps by tens of % between refinements (plates 50x100x1 um, 1 um
    # apart: -91 %, -13 %, then +8 % off), collocation closes in steadily on the formula
    cmd = ["FasterCap", src, "-b", f"-a{acc:g}", f"--report={rep}"] + (["-g"] if a.get("galerkin") else [])
    code, so, se = sh(cmd, timeout=int(a.get("timeout_s") or 900), cwd=os.path.dirname(src), env={"DISPLAY": ""})
    log = so + se
    with open(os.path.join(work, "fastercap.log"), "w") as f:
        f.write(" ".join(cmd) + "\n" + log)
    try:
        doc = json.load(open(rep))
    except (OSError, ValueError):
        doc = {}
    its = [i for i in doc.get("iterations", []) if (i.get("matrix") or {}).get("real")]
    status = doc.get("status") or {}
    if code != 0 or status.get("exit_code") != 0 or not its:
        errs = [l.strip() for l in log.splitlines() if re.search(r"error|cannot|not well|invalid", l, re.I)]
        raise Fail(f"FasterCap failed (exit {code}, {status.get('name', 'no report')}):\n"
                   + ("\n".join(dict.fromkeys(errs[:8])) or tail(log, 12)) + f"\nlog: {work}/fastercap.log")
    last = its[-1]
    if last.get("finite") is False:
        raise Fail("FasterCap returned a matrix with NaN or Inf: check the panels (zero area, wrong permittivity)")
    names = last["matrix"]["row_conductors"]
    short = [re.sub(r"^g\d+_", "", x) for x in names]
    names = short if len(set(short)) == len(short) else names
    m = [[v * scale for v in row] for row in last["matrix"]["real"]]
    n = len(m)
    pair = {(i, j): -(m[i][j] + m[j][i]) / 2 for i in range(n) for j in range(i)}
    gnd = [m[i][i] - sum(pair[max(i, j), min(i, j)] for j in range(n) if j != i) for i in range(n)]
    q = last.get("quality", {})
    warn = []
    change = None
    if len(its) > 1:
        p = its[-2]["matrix"]["real"]
        change = max(abs(p[i][i] * scale / m[i][i] - 1) for i in range(n))
        if change > 1.2 * acc:
            warn.append(f"not converged: the last mesh refinement still moved the diagonal by {100 * change:.1f} %, "
                        "pass a smaller accuracy")
    asym = (q.get("worst_reciprocal_pair") or {}).get("relative_difference") or 0
    if asym > 0.05:
        warn.append(f"matrix asymmetry {100 * asym:.1f} %")
    if q.get("nonpositive_diagonal_count") or q.get("nonnegative_offdiagonal_count"):
        warn.append("the matrix has wrong signs (diagonal must be > 0, off-diagonal < 0): bad geometry or dielectrics")
    big = max(m[i][i] for i in range(n))
    if min(gnd) < -0.02 * big:
        warn.append("a conductor has negative capacitance to infinity: mesh too coarse")
    if a.get("file") and not a.get("unit") and big > 1e-9:
        warn.append("nanofarads or more: the file may be drawn in um, then pass unit=um")
    r = [what, f"FasterCap: {last['panels']} panels, {len(its)} refinement steps, {time.time() - t0:.1f} s, "
         f"{'Galerkin' if a.get('galerkin') else 'collocation'} scheme, last step changed the diagonal by "
         + (f"{100 * change:.2f} %" if change is not None else "n/a") + f", asymmetry {100 * asym:.2f} %"]
    r.append("capacitance per conductor:  total (all others grounded) | to infinity (what no other conductor catches)")
    r += [f"  {names[i]}: {eng(m[i][i], 'F')} | {eng(gnd[i], 'F')}" for i in range(min(n, 40))]
    order = sorted(pair.items(), key=lambda t: -t[1])
    if order:
        r.append("coupling between conductors" + (f" (largest 40 of {len(order)})" if len(order) > 40 else "") + ":")
        r += [f"  {names[j]} - {names[i]}: {eng(v, 'F')}" for (i, j), v in order[:40]]
    if n == 2:
        s = gnd[0] + gnd[1]
        c = pair[1, 0] + (gnd[0] * gnd[1] / s if s > 0 else 0)
        r.append(f"between the two, both floating (charge +Q / -Q): {eng(c, 'F')}")
    spice = os.path.join(work, stem + "_caps.spice")
    with open(spice, "w") as f:
        f.write(f"* {what}\n.subckt {re.sub(r'[^A-Za-z0-9_]', '_', stem)}_caps {' '.join(names)}\n")
        f.writelines(f"Cg{i} {names[i]} 0 {max(gnd[i], 0):.6g}\n" for i in range(n))
        f.writelines(f"Cc{k} {names[j]} {names[i]} {v:.6g}\n" for k, ((i, j), v) in enumerate(order))
        f.write(".ends\n")
    r.append(f"SPICE capacitors: {spice}   matrix: {rep}")
    if warn:
        r.append("WARNING: " + "; ".join(warn))
    head = (f"C({names[0]}, {names[1]}) = {eng(pair[1, 0], 'F')}" if n == 2 else
            f"C({names[0]}) = {eng(m[0][0], 'F')} to infinity" if n == 1 else f"{n} conductors, {len(pair)} pairs")
    return {"text": f"RESULT: {head}" + ("  (see WARNING)" if warn else "") + "\n" + "\n".join(r)}


# ---------------------------------------------------------------- RISC-V: compile and run on spike, or make a hex image

RV_LD = """OUTPUT_ARCH(riscv)
ENTRY(_start)
MEMORY { RAM (rwx) : ORIGIN = @ORG@, LENGTH = @LEN@ }
SECTIONS {
  .text : { KEEP(*(.text.init)) *(.text .text.*) } > RAM
  .rodata : { *(.rodata .rodata.* .srodata .srodata.*) } > RAM
  .init_array : { __init_array_start = .; KEEP(*(SORT(.init_array.*) .init_array)) __init_array_end = .; } > RAM
  .tohost ALIGN(64) : { *(.tohost) } > RAM
  .data ALIGN(8) : { *(.data .data.*) __global_pointer$ = . + 0x400; *(.sdata .sdata.*) } > RAM
  .bss ALIGN(8) (NOLOAD) : { __bss_start = .; *(.sbss .sbss.* .bss .bss.* COMMON) . = ALIGN(8); __bss_end = .; } > RAM
  _end = .; end = .;
  _stack_top = (ORIGIN(RAM) + LENGTH(RAM)) & ~15;
}
"""
RV_START = """
asm(".section .text.init,\\"ax\\"\\n.globl _start\\n_start:\\n"
    ".option push\\n.option norelax\\nla gp, __global_pointer$\\n.option pop\\nla sp, _stack_top\\n"
    "la t0, __bss_start\\nla t1, __bss_end\\n1: bgeu t0, t1, 2f\\nsb zero, 0(t0)\\naddi t0, t0, 1\\nj 1b\\n2:\\n"
    "@SETUP@call iic_start\\n3: ebreak\\nj 3b\\n@TRAP@.text\\n");
extern int main(void);
extern void (*__init_array_start[])(void), (*__init_array_end[])(void);
"""
RV_HEX = RV_START.replace("@SETUP@", "").replace("@TRAP@", "") + """
int iic_start(void) {
  for (void (**f)(void) = __init_array_start; f < __init_array_end; f++) (*f)();
  return main();
}
"""
RV_RUN = RV_START.replace(
    "@SETUP@", "la t0, iic_vec\\ncsrw mtvec, t0\\nli t0, 0x6600\\ncsrs mstatus, t0\\n").replace(
    "@TRAP@", ".balign 4\\niic_vec: csrr a0, mcause\\ncsrr a1, mepc\\ncsrr a2, mtval\\n"
    "la sp, _stack_top\\nj iic_trap\\n") + """
#include <stddef.h>
#include <sys/stat.h>
#include <errno.h>
#undef errno
extern int errno;
typedef unsigned long ul;
typedef unsigned long long ull;
volatile ull tohost __attribute__((section(".tohost"), aligned(64)));
volatile ull fromhost __attribute__((section(".tohost"), aligned(64)));
static volatile ull magic[8] __attribute__((aligned(64)));
static long htif(ull n, ull a, ull b, ull c) {
  magic[0] = n; magic[1] = a; magic[2] = b; magic[3] = c;
  __asm__ volatile("fence");
  fromhost = 0;
  tohost = (ull)(ul)magic;
  while (fromhost == 0) ;
  fromhost = 0;
  return (long)magic[0];
}
long _write(int fd, const void *p, size_t n) { return htif(64, fd, (ul)p, n); }
long _read(int fd, void *p, size_t n) { return htif(63, fd, (ul)p, n); }
static void put(const char *s) { size_t n = 0; while (s[n]) n++; _write(2, s, n); }
static void hex(ull v) {
  char b[19]; int k = 18; b[k] = 0;
  do { b[--k] = "0123456789abcdef"[v & 15]; v >>= 4; } while (v && k > 2);
  b[--k] = 'x'; b[--k] = '0'; put(b + k);
}
static ull instret(void) {
  if (sizeof(ul) == 8) { ul v; __asm__ volatile("csrr %0, minstret" : "=r"(v)); return v; }
  ul h, l, g = 0;
  do {
#if __riscv_xlen == 32
    __asm__ volatile("csrr %0, minstreth\\ncsrr %1, minstret\\ncsrr %2, minstreth" : "=r"(h), "=r"(l), "=r"(g));
#else
    h = l = 0;
#endif
  } while (h != g);
  return ((ull)h << 32) | l;
}
static ull t_begin;
void __attribute__((noreturn)) _exit(int code) {
  ull n = instret() - t_begin;
  put("\\n@@IIC_INSTRET "); hex(n); put("\\n@@IIC_EXIT "); hex((unsigned)code); put("\\n");
  for (;;) tohost = ((ull)(code & 0x7f) << 1) | 1;
}
void iic_trap(ul cause, ul epc, ul tval) {
  put("\\n@@IIC_TRAP "); hex(cause); put(" "); hex(epc); put(" "); hex(tval); put("\\n");
  for (;;) tohost = (100u << 1) | 1;
}
void *_sbrk(ptrdiff_t n) {
  extern char _end[], _stack_top[];
  static char *brk = _end;
  if (brk + n > _stack_top - 0x100000) { errno = ENOMEM; return (void *)-1; }
  char *old = brk; brk += n; return old;
}
int _close(int fd) { return -1; }
long _lseek(int fd, long o, int w) { return 0; }
int _fstat(int fd, struct stat *s) { s->st_mode = S_IFCHR; return 0; }
int _isatty(int fd) { return 1; }
int _kill(int p, int s) { _exit(128 + s); }
int _getpid(void) { return 1; }
extern void exit(int) __attribute__((noreturn));
int iic_start(void) {
  for (void (**f)(void) = __init_array_start; f < __init_array_end; f++) (*f)();
  t_begin = instret();
  exit(main());
}
"""
RV_CAUSE = {0: "instruction address misaligned", 1: "instruction access fault", 2: "illegal instruction",
            3: "breakpoint", 4: "load address misaligned", 5: "load access fault", 6: "store address misaligned",
            7: "store access fault",
            8: "ecall from U-mode", 11: "ecall from M-mode", 12: "instruction page fault", 13: "load page fault",
            15: "store page fault"}


def t_riscv_run(a):
    files = files_arg(a)
    mode = (a.get("mode") or "run").lower()
    if mode not in ("run", "hex"):
        raise Fail("mode must be run (execute on spike) or hex (memory image for a CPU testbench)")
    march = (a.get("march") or "rv32im").lower()
    m = re.match(r"rv(32|64)([a-z]+)", march)
    if not m:
        raise Fail("march must look like rv32imac or rv64gc")
    xlen, ext = m.group(1), m.group(2)
    mabi = a.get("mabi") or ("ilp32e" if ext[0] == "e" else "ilp32" if xlen == "32" else "lp64d")
    # the image ships libc for these four variants only; code of any other march links against the one of its ABI
    lib = {"ilp32": "rv32i", "ilp32e": "rv32e", "lp64d": "rv64gc"}.get(mabi)
    if not lib or (mabi == "lp64d" and not re.search(r"g|d", ext)):
        raise Fail(f"no C library for -mabi={mabi} with -march={march} in this image: use mabi ilp32 (any rv32 march, "
                   "software floating point), ilp32e (rv32e) or lp64d (rv64gc and other rv64 with D)")
    prefix = "riscv64-unknown-elf-"
    stem = re.sub(r"\W", "_", os.path.splitext(os.path.basename(files[0]))[0])
    work = fresh_dir(apath(a.get("output_dir")) or os.path.join(out_dir(files[0]), f"riscv_{stem}"))
    base = os.path.join(work, stem)
    timeout = int(a.get("timeout_s") or 60)
    org = a.get("origin")
    if mode == "run" and org is not None:
        raise Fail("origin applies to mode=hex")
    # the rv64 libc is built with -mcmodel=medlow and cannot be linked at 0x80000000, spike's usual RAM address
    org = int(str(org), 0) if org is not None else 0 if mode == "hex" else 0x80000000 if xlen == "32" else 0x40000000
    ram = int(a.get("ram_kb") or (65536 if mode == "run" else 64)) * 1024
    asm = "".join(open(f, errors="replace").read() for f in files if f.endswith((".s", ".S")))
    own_start = re.search(r"^\s*_start\s*:", asm, re.M) is not None
    ld = need_file(apath(a["linker_script"]), "linker script") if a.get("linker_script") else base + ".ld"
    if not a.get("linker_script"):
        with open(ld, "w") as f:
            f.write(RV_LD.replace("@ORG@", hex(org)).replace("@LEN@", str(ram)))
    srcs = list(files)
    if not own_start:
        srcs.append(base + "_rt.c")
        with open(srcs[-1], "w") as f:
            f.write(RV_RUN if mode == "run" else RV_HEX)
    zic = "" if "zicsr" in march or "g" in ext else "_zicsr"
    flags = [f"-march={march}{zic if mode == 'run' or own_start else ''}", f"-mabi={mabi}", "-g",
             a.get("optimize") or "-O2", "-ffunction-sections", "-fdata-sections", "-mcmodel=medany"]
    flags += ["-I" + apath(d) for d in as_list(a.get("include_dirs"))]
    flags += ["-D" + d for d in as_list(a.get("defines"))]
    flags += as_list(a.get("cflags"))
    objs, msgs = [], []
    for k, s in enumerate(srcs):
        objs.append(f"{base}_{k}.o")
        extra = ["-w", "-O2"] if s.endswith("_rt.c") else ["-Wall"]
        code, so, se = sh([prefix + "gcc", *flags, *extra, "-c", s, "-o", objs[-1]], timeout=300, cwd=work)
        if s.endswith("_rt.c") and code != 0:
            raise Fail(f"the start-up code does not compile for {march}/{mabi}:\n{tail(se, 12)}")
        if code != 0:
            raise Fail(f"VERDICT: COMPILE FAILED: {s}\n{clip(se, 6000)}")
        msgs += [l for l in se.splitlines() if "warning:" in l]
    elf = base + ".elf"
    link = [prefix + "gcc", f"-march={lib}", f"-mabi={mabi}", "-nostartfiles", "-static", "-T", ld, *objs, "-o", elf,
            "-Wl,--gc-sections", "-Wl,--no-warn-rwx-segments", f"-Wl,-Map,{base}.map", "-lm"]
    link += ["--specs=nosys.specs"] if mode == "hex" else []
    if own_start and "__global_pointer$" not in asm:
        link.append("-Wl,--no-relax-gp")  # else the linker addresses data relative to a gp that nobody has set
    code, so, se = sh(link, timeout=300, cwd=work)
    if code != 0 or not os.path.isfile(elf):
        errs = [l for l in se.splitlines() if re.search(r"undefined|overflow|error|cannot|will not fit", l)]
        hint = "\nThe program is larger than the memory: raise ram_kb." if "will not fit" in se else \
            "\nThe rv64 C library only links below 0x80000000: lower origin." if "truncated to fit" in se else ""
        raise Fail("VERDICT: LINK FAILED\n" + ("\n".join(e[-300:] for e in errs[:10]) or tail(se, 12)) + hint)
    size = sh([prefix + "size", elf])[1].splitlines()[-1].split()
    syms = sh([prefix + "nm", elf])[1]
    with open(base + ".lst", "w") as f:
        f.write(sh([prefix + "objdump", "-d", "-S", elf])[1])
    r = [f"{', '.join(os.path.basename(f) for f in files)}: {march} / {mabi}, {flags[3]}, "
         f"code {size[0]} B, data {size[1]} B, bss {size[2]} B"]
    if msgs:
        r.append(f"compiler warnings ({len(msgs)}):\n  " + "\n  ".join(m_[-200:] for m_ in msgs[:8]))
    if mode == "hex":
        binf = base + ".bin"
        sh([prefix + "objcopy", "-O", "binary", elf, binf])
        if not os.path.isfile(binf) or not os.path.getsize(binf):
            raise Fail("objcopy wrote no binary")
        data = open(binf, "rb").read()
        width = int(a.get("word_bits") or 32) // 8
        if width not in (1, 2, 4, 8, 16):
            raise Fail("word_bits must be 8, 16, 32, 64 or 128")
        data += bytes(-len(data) % width)
        with open(base + ".hex", "w") as f:
            f.writelines(data[i:i + width][::-1].hex() + "\n" for i in range(0, len(data), width))
        entry = re.search(r"^(\w+) \w _start$", syms, re.M)
        if len(data) > ram:
            raise Fail(f"image of {len(data)} bytes is larger than the {ram} byte memory")
        head = f"RESULT: {base}.hex: {len(data) // width} words of {8 * width} bit, first word is address {org:#x}"
        r.append(f"load with: $readmemh(\"{base}.hex\", mem);  reset vector {org:#x}, "
                 f"_start at 0x{entry.group(1) if entry else '?'}, RAM {org:#x} to {org + ram:#x}, stack from the top")
        if not own_start:
            r.append("start-up code: sets gp and sp, clears .bss, calls main, then executes ebreak with main's return "
                     "value in a0 (x10): let the testbench stop there. printf has no console: write to your UART")
        r.append(f"disassembly: {base}.lst   ELF: {elf}   map: {base}.map")
        return {"text": head + "\n" + "\n".join(r)}
    if not re.search(r" tohost$", syms, re.M):
        raise Fail("your own _start has no 'tohost' symbol: spike can neither print nor stop. Write (code << 1) | 1 to "
                   "a 64-bit variable named tohost to end the run, or leave _start out and define main()")
    isa = march + zic + ("" if "zicntr" in march else "_zicntr")
    t0 = time.time()
    code, so, se = sh(["timeout", "-k", "2", str(timeout), "spike", f"--isa={isa}", f"-m{org:#x}:{ram:#x}", elf],
                      timeout=timeout + 20, cwd=work)
    dt = time.time() - t0
    marks = dict(re.findall(r"^@@IIC_(\w+) (.+)$", se + "\n" + so, re.M))
    text = "\n".join(l for l in (so + se).splitlines()
                     if not l.startswith(("@@IIC_", "*** FAILED *** (tohost"))).strip()
    bad = True
    if code == 124 or code == 137:
        verdict = f"DID NOT FINISH within {timeout} s (endless loop, or raise timeout_s)"
    elif "TRAP" in marks:
        cause, epc, tval = (int(x, 16) for x in marks["TRAP"].split())
        kind = f"interrupt {cause & 0xff}" if cause >> (int(xlen) - 1) else RV_CAUSE.get(cause, f"cause {cause}")
        where = sh([prefix + "addr2line", "-f", "-s", "-e", elf, hex(epc)])[1].split("\n")
        verdict = f"CRASHED: {kind} at pc {epc:#x} ({' '.join(where[:2]).strip()}), mtval {tval:#x}"
    elif "EXIT" in marks or own_start:
        ec = int(marks["EXIT"], 16) if "EXIT" in marks else code
        ec = ec - (1 << 32) if ec >> 31 else ec
        verdict = "PASS: main returned 0" if ec == 0 and not own_start else \
            "PASS: exit code 0 through tohost" if ec == 0 else f"FAIL: exit code {ec}"
        bad = ec != 0
    else:
        verdict = f"NO RESULT: spike ended with exit code {code} before the program did"
    if "INSTRET" in marks:
        r.append(f"instructions executed in main: {int(marks['INSTRET'], 16)} (spike has no pipeline or cache timing)")
    r.append(f"spike --isa={isa}, {dt:.1f} s; disassembly: {base}.lst   ELF: {elf}")
    r.append("--- program output ---\n" + (clip(text, 8000) or "(none)"))
    return {"text": f"VERDICT: {verdict}\n" + "\n".join(r), "is_error": bad}


TOOLS = {
    "sta_run": t_sta_run,
    "fpga_build": t_fpga_build,
    "sparam_report": t_sparam_report,
    "fit_lumped": t_fit_lumped,
    "inductance_extract": t_inductance_extract,
    "capacitance_extract": t_capacitance_extract,
    "riscv_run": t_riscv_run,
}
