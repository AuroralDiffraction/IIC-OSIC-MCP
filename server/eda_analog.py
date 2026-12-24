"""
eda_analog.py - native analog tools for the IIC-OSIC MCP server, on top of eda_helper.py.

op_report (ngspice operating point of every transistor), gmid_lookup (gm/Id sizing from cached
ngspice characterizations), measure_waveform (AC / step / oscillator / spectrum / noise / delay / window
measurements on raw, CSV and wrdata files), xyce_run (Xyce batch run with a digest) and
veriloga_compile (OpenVAF compile, interface report and ngspice load test).
"""
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import time

from eda_helper import Fail, apath, as_list, eval_sig, need_file, pdk, pdk_family, read_raw, read_table, sh, tail

SI = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "a": 1e-18}


def si(v):
    """SPICE number ('10u', '1meg', 2e-6) as a float, None if it is not a number."""
    if isinstance(v, (int, float)):
        return float(v)
    m = re.match(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*(meg|[tgkmunpfa])?[a-z]*\s*$", str(v), re.I)
    return float(m.group(1)) * SI.get((m.group(2) or "").lower(), 1.0) if m else None


def num(a, key, default=None):
    v = a.get(key)
    if v is None or v == "":
        return default
    x = si(v)
    if x is None:
        raise Fail(f"{key} must be a number, got {v!r}")
    return x


def eng(v, unit="", digits=4):
    """12.2e-6 -> '12.2u'."""
    if v is None or not math.isfinite(v):
        return "-"
    if v == 0:
        return "0" + unit
    e = int(math.floor(math.log10(abs(v)) / 3))
    if e < -6 or e > 4:
        return f"{v:.{digits - 1}e}{unit}"
    x = v / 10 ** (3 * e)
    if abs(float(f"{x:.{digits}g}")) >= 1000 and e < 4:
        e, x = e + 1, x / 1000
    return f"{x:.{digits}g}" + {-6: "a", -5: "f", -4: "p", -3: "n", -2: "u", -1: "m", 0: "", 1: "k", 2: "M",
                                3: "G", 4: "T"}[e] + unit


def table(rows, head):
    rows = [[str(c) for c in r] for r in rows]
    w = [max(len(r[i]) for r in rows + [head]) for i in range(len(head))]
    return "\n".join("  ".join(c.ljust(w[0]) if i == 0 else c.rjust(w[i]) for i, c in enumerate(r)).rstrip()
                     for r in [head] + rows)


# ---------------------------------------------------------------- one-shot ngspice with device discovery

# `show` cuts instance names at 21 characters, so the full names come from `listing e`: awk turns the
# listing into a second command file, which the same ngspice process sources (one model-library load).
DISCOVER = r"""awk 'BEGIN {print "*ng_script"}
$2 == ":" && $3 ~ /^[mnqi]/ {print "echo @@DEV " $3 " >> " D "/dev.txt"; print "show " $3 " >> " D "/dev.txt"}
' D="$1" "$1/list.txt" > "$1/show.cmd"
"""
ANALYSES = r"op|dc|ac|tran|noise|tf|sens|pz|sp|disto|pss|four|fourier|meas|measure|print|plot|save|probe|end"


def strip_analyses(src):
    """Netlist without analyses, output requests and .control blocks. Returns (text, notes)."""
    notes, out, keep, inside, dropping = [], [], [], False, False
    for line in src.splitlines():
        low = line.strip().lower()
        if low.startswith(".control"):
            inside = True
            continue
        if low.startswith(".endc"):
            inside = False
            continue
        if inside:
            if re.match(r"(pre_)?(osdi|codemodel)\b", low):
                keep.append(line.strip())
            elif re.match(r"alter", low) and not notes:
                notes.append("the netlist's .control block changes the circuit (alter ...): that is ignored here, "
                             "use `set` to override source or element values")
            continue
        if dropping and low.startswith("+"):
            continue
        dropping = re.match(rf"\.({ANALYSES})\b", low) is not None
        if not dropping:
            out.append(line)
    return "\n".join(out), keep, notes


def ngspice_deck(body, control, folder, timeout, title=None):
    """Run body + a .control block from `folder`; returns (log text, seconds, exit code)."""
    # one thread: the image's spinit sets 8 and ngspice ignores OMP_NUM_THREADS
    text = (f"* {title}\n" if title else "") + body.rstrip() + "\n.control\nset num_threads=1\n" + \
        "\n".join(control) + "\nquit\n.endc\n.end\n"
    where = folder if os.access(folder, os.W_OK) else tempfile.gettempdir()
    fd, deck = tempfile.mkstemp(prefix=".iic_an_", suffix=".spice", dir=where)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    log = deck[:-6] + ".log"
    t0 = time.time()
    try:
        code, so, se = sh(["ngspice", "-b", "-o", log, deck], timeout=timeout, cwd=folder,
                          env={"DISPLAY": ""})
        txt = open(log, errors="replace").read() if os.path.isfile(log) else ""
        return txt + "\n" + so + "\n" + se, time.time() - t0, code
    finally:
        for f in (deck, log):
            if os.path.exists(f):
                os.remove(f)


def ng_errors(log, n=12):
    log = "\n".join(ln for ln in log.splitlines() if not ln.startswith(("**", "Batch mode", "Comments and warn")))
    keep = [ln.strip()[:240] for ln in log.splitlines()
            if re.search(r"error|unknown|undefined|unable|singular|not found|no such|too few|too many|can't|cannot|"
                         r"aborted|failed|incomplete", ln, re.I) and "Reference value" not in ln]
    return "\n  ".join(list(dict.fromkeys(keep))[:n]) or tail(log, 15)


def parse_listing(path):
    """`listing e` -> ({element: (tokens, params)}, {model: (type, line)})."""
    elems, models = {}, {}
    for line in open(path, errors="replace"):
        m = re.match(r"\s*\d+ : (\S.*)", line)
        if not m:
            continue
        t = m.group(1)
        if t.lower().startswith(".model"):
            p = t.split(None, 3)
            if len(p) > 2:
                models[p[1].lower()] = (p[2].lower().split("(")[0], t)
        elif t[0].isalpha():
            params = {k.lower(): v for k, v in re.findall(r"([A-Za-z_]\w*)\s*=\s*([^\s=]+)", t)}
            elems[t.split()[0].lower()] = (re.sub(r"\w+\s*=\s*\S+", "", t).split(), params)
    return elems, models


def parse_show(path):
    """Concatenated `echo @@DEV name; show name` output -> {name: {param: value}}."""
    devs, cur = {}, None
    if not os.path.isfile(path):
        return devs
    for line in open(path, errors="replace"):
        p = line.split()
        if len(p) == 2 and p[0].upper() == "@@DEV":
            cur = devs.setdefault(p[1].lower(), {})
        elif cur is not None and len(p) == 2 and p[0] not in ("device", "model"):
            try:
                cur.setdefault(p[0].lower(), float(p[1]))
            except ValueError:
                pass
        elif cur is not None and len(p) == 2 and p[0] == "model":
            cur["_model"] = p[1].lower()
    return devs


def pick(d, *names):
    for n in names:
        if d.get(n) is not None:
            return d[n]
    return None


def short_name(name):
    """m.xota.xm1.msky130_fd_pr__nfet_01v8 -> xota.xm1 (the instance as written in the netlist)."""
    p = name.split(".")
    return ".".join(p[1:-1]) if len(p) > 2 else name


def short_model(m):
    m = m.split(":")[-1]
    return re.sub(r"(__model)?\.\d+$|__model$|_psp$|_bsimcmg$", "", m)


def other_pdk(src):
    """PDK family whose models a netlist uses when it is not the selected one (its .spiceinit is then missing)."""
    for fam, pat in (("sky130", r"sky130_fd_pr|/sky130[AB]/"), ("ihp", r"\bsg13_[lh]v_|cornerMOS[lh]v"),
                     ("gf180", r"/gf180mcu|\b[np]fet_0[356]v[03]\b"), ("asap7", r"/asap7/|\basap7\.lib")):
        if re.search(pat, src) and fam != pdk_family():
            return fam
    return None


def t_op_report(a):
    text = a.get("netlist_text")
    if text:
        folder, src, name = os.getcwd(), text, "(netlist_text)"
    else:
        name = need_file(apath(a.get("netlist")), "netlist")
        folder, src = os.path.dirname(name), open(name, errors="replace").read()
    margin = num(a, "margin_mv", 50.0) * 1e-3
    body, keep, notes = strip_analyses(src)
    top = re.sub(r"^\s*\.subckt\b.*?^\s*\.ends\b[^\n]*", "", "\n".join(body.splitlines()[1:]), flags=re.M | re.S | re.I)
    if not re.search(r"^\s*([xmnq]|\.inc)", top, re.M | re.I):
        raise Fail("the netlist has no transistor or subcircuit instance at the top level. A netlist of a bare "
                   ".subckt needs a testbench around it (supplies, bias, an x... instance)")
    if a.get("temp_c") is not None:
        body = re.sub(r"^\s*\.temp\b.*$", "", body, flags=re.M | re.I) + f"\n.temp {num(a, 'temp_c'):g}"
    fam = other_pdk(src)
    if fam:
        notes.append(f"WARNING: the netlist uses {fam} models but the selected PDK is {pdk()[0]}. ngspice then starts "
                     f"without the settings of {fam} and the numbers are slightly or badly wrong: pass pdk=")
    over = a.get("set") or {}
    if not isinstance(over, dict):
        raise Fail('set must be an object such as {"vin": 0.9, "i0": "20u"} (element name -> DC value)')
    tmp = tempfile.mkdtemp(prefix="iic_an_")
    try:
        open(f"{tmp}/gen.sh", "w").write(DISCOVER)
        ctl = keep + ["set filetype=binary"]
        ctl += [f"alter {k} = {v}" for k, v in over.items()]
        ctl += ["op", f"write {tmp}/op.raw", f"listing e > {tmp}/list.txt", f"shell sh {tmp}/gen.sh {tmp}",
                f"source {tmp}/show.cmd"]
        log, dt, _ = ngspice_deck(body, ctl, folder, int(a.get("timeout_s") or 300))
        missing = [k for k in over if re.search(rf"no such (device|instance).*\b{re.escape(k)}\b", log, re.I)]
        if missing:
            raise Fail(f"set: no element named {', '.join(missing)} in the flattened netlist")
        if not os.path.isfile(f"{tmp}/op.raw"):
            raise Fail(f"ngspice found no operating point for {name} (PDK {pdk()[0]}).\n  {ng_errors(log)}\n"
                       "Unknown models or subcircuits: check that the .lib/.include lines fit the selected PDK (pass "
                       "pdk=). No convergence: check supplies and floating nodes, or add .nodeset.")
        op = next((p for p in read_raw(f"{tmp}/op.raw") if "operating" in p["name"].lower()), None)
        if op is None:
            raise Fail(f"ngspice wrote no operating point plot.\n  {ng_errors(log)}")
        volts = {k[2:-1] if k.startswith("v(") else k: float(v[0].real) for k, v in op["data"].items()}
        elems, models = parse_listing(f"{tmp}/list.txt")
        devs = parse_show(f"{tmp}/dev.txt")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    def node(n):
        n = n.lower()
        if n in ("0", "gnd"):
            return 0.0
        return volts.get(n, float("nan"))

    linked, seen = set(), set()  # nodes with a DC path, and all nodes
    for dev, (tok, _) in elems.items():
        nodes = [t.lower() for t in tok[1:]]
        seen.update(nodes)
        is_mos = dev[0] == "m" or (dev[0] == "n" and "gm" in devs.get(dev, {}))
        linked.update([] if dev[0] in "ci" else [nodes[0], nodes[2]] if is_mos else
                      nodes[:2] if dev[0] in "rlvdebghf" else nodes)
    floating = [k for k in volts if k in seen and k not in linked and "#" not in k]
    scale = 1.0
    for m in re.finditer(r"^\s*\.opt\w*\s.*\bscale\s*=\s*(\S+)", src, re.M | re.I):
        scale = si(m.group(1)) or 1.0
    want = [re.compile(p, re.I) for p in as_list(a.get("devices"))]
    binned = {re.sub(r"\.\d+$", "", k): k for k in models}  # elements name the model without its bin number
    mos, bjt = [], []
    for dev, (tok, par) in elems.items():
        kind, d = dev[0], devs.get(dev, {})
        if kind not in "mnq" or not d:
            continue
        label = short_name(dev)
        if want and not any(p.search(label) for p in want):
            continue
        mname = next((t for t in map(str.lower, tok[1:]) if t in models or t in binned), d.get("_model", ""))
        mtype, mline = models.get(mname) or models.get(binned.get(mname)) or ("", "")
        if kind == "q":
            pol = -1 if mtype == "pnp" else 1
            vc, vb, ve = (node(t) for t in tok[1:4])
            bjt.append({"name": label, "model": short_model(mname), "ic": abs(d.get("ic", float("nan"))),
                        "ib": abs(d.get("ib", float("nan"))), "vbe": pol * (vb - ve), "vce": pol * (vc - ve),
                        "gm": abs(d.get("gm", float("nan")))})
            continue
        vth, idr = pick(d, "vth", "von"), pick(d, "id", "ids")
        if vth is None or idr is None or d.get("gm") is None:
            continue  # an OSDI resistor or varactor
        tm = re.search(r"\btype\s*=\s*([-+\d.]+)", mline)
        if mtype in ("nmos", "pmos"):
            pol = -1 if mtype == "pmos" else 1
        elif "ctype" in d:
            pol = -1 if d["ctype"] < 0 else 1
        elif tm:
            pol = -1 if float(tm.group(1)) < 0 else 1
        else:
            pol = -1 if re.search(r"pmos|pfet|pch", mname) else 1
        vd, vg, vs, vb = (node(t) for t in tok[1:5])
        swapped = pol * (vd - vs) < -1e-6
        if swapped:
            vd, vs = vs, vd
        vdsat = abs(pick(d, "vdsat", "vdss", "vdssat") or 0.0)
        w, le = d.get("w"), d.get("l")
        if le is None:
            w, le = ((si(par.get(k, "nan")) or float("nan")) * scale for k in ("w", "l"))
        fin = d.get("nfin")
        signed = "vth" not in d or "vdssat" in d  # level 1-3 `von` and BSIM-CMG vth are negative for PMOS
        r = {"name": label, "model": short_model(mname), "w": w, "l": le, "fin": fin, "pol": pol,
             "m": max(d.get("_mfactor", 1), d.get("m", 1)) * d.get("mult", 1), "id": abs(idr),
             "vgs": pol * (vg - vs), "vds": pol * (vd - vs), "vbs": pol * (vb - vs),
             "vth": pol * vth if signed else vth, "vdsat": vdsat, "gm": d["gm"],
             "gds": abs(d.get("gds") or 0.0), "swapped": swapped}
        r["margin"] = r["vds"] - vdsat
        ratio = (w / le if w and le and w == w else fin or 1) * r["m"]
        if r["id"] / ratio < 1e-10:
            r["region"] = "off"
        else:
            gmid = r["gm"] / r["id"]
            inv = "weak" if gmid > 20 else "moderate" if gmid > 10 else "strong"
            r["region"] = ("sat" if r["margin"] >= 0 else "triode") + "/" + inv
        r["flag"] = ("off" if r["region"] == "off" else "TRIODE" if r["margin"] < 0 else
                     f"<{margin * 1e3:g}mV" if r["margin"] < margin else "") + (" D/S swapped" if swapped else "")
        mos.append(r)
    if not mos and not bjt:
        raise Fail("the operating point converged, but no transistor was found" +
                   (" matching `devices`" if want else "") + f" among {len(elems)} flattened elements")

    out = []
    bad = {"triode": [r["name"] for r in mos if r["region"].startswith("triode")],
           "off": [r["name"] for r in mos if r["region"] == "off"],
           f"saturated with less than {margin * 1e3:g} mV margin":
               [r["name"] for r in mos if r["region"].startswith("sat") and r["margin"] < margin]}
    good = len(mos) - sum(len(v) for v in bad.values())
    head = [f"{good} of {len(mos)} MOSFETs saturated with >= {margin * 1e3:g} mV margin"] if mos else []
    head += [f"{len(v)} {k}: {', '.join(v[:12])}{' ...' if len(v) > 12 else ''}" for k, v in bad.items() if v]
    satq = [q["name"] for q in bjt if q["vbe"] > 0.4 and q["vce"] < 0.2]
    if bjt:
        head.append(f"{len(bjt)} BJT{'s' if len(bjt) > 1 else ''}" +
                    (f", with vce < 0.2 V (saturated): {', '.join(satq)}" if satq else ""))
    if floating:
        head.append(f"FLOATING nodes (only gates, capacitors or current sources, their voltage is meaningless): "
                    f"{', '.join(floating[:12])}")
    out.append("; ".join(head))
    out.append(f"netlist: {name}   PDK {pdk()[0]}   ngspice {dt:.1f} s" +
               (f"   overrides: {', '.join(f'{k}={v}' for k, v in over.items())}" if over else ""))
    if mos:
        limit = int(a.get("max_devices") or 80)
        mos.sort(key=lambda r: (not r["flag"],) if len(mos) > limit else 0)
        rows = []
        for r in mos[:limit]:
            wl = (f"{r['fin']:g}fin/{r['l'] * 1e9:.3g}n" if r["fin"] else
                  f"{r['w'] * 1e6:.4g}/{r['l'] * 1e6:.4g}") + (f" x{r['m']:g}" if r["m"] != 1 else "")
            rows.append([r["name"], r["model"], wl, eng(r["id"]), f"{r['vgs']:.3f}", f"{r['vds']:.3f}",
                         f"{r['vbs']:.3f}", f"{r['vth']:.3f}", f"{r['vdsat']:.3f}", eng(r["gm"]), eng(r["gds"]),
                         f"{r['gm'] / r['id']:.1f}" if r["region"] != "off" else "-",
                         f"{r['gm'] / r['gds']:.1f}" if r["gds"] else "-", f"{r['margin'] * 1e3:.0f}", r["region"],
                         r["flag"]])
        out.append("MOSFETs (NMOS sign convention for both polarities; W/L in um, W total, x = multiplier; id, gm, gds "
                   "in A and S for all fingers and multipliers; margin = vds - vdsat in mV; weak: gm/id > 20, "
                   "strong: gm/id < 10):\n" +
                   table(rows, ["device", "model", "W/L", "id", "vgs", "vds", "vbs", "vth", "vdsat", "gm", "gds",
                                "gm/id", "gm/gds", "margin", "region", "flag"]))
        if len(mos) > limit:
            out.append(f"({len(mos) - limit} more devices not shown, flagged ones first; use devices=<regex>)")
    if bjt:
        out.append("BJTs:\n" + table([[q["name"], q["model"], eng(q["ic"]), eng(q["ib"]), f"{q['vbe']:.3f}",
                                       f"{q['vce']:.3f}", eng(q["gm"]), f"{q['ic'] / q['ib']:.1f}" if q["ib"] else "-"]
                                      for q in bjt], ["device", "model", "ic", "ib", "vbe", "vce", "gm", "beta"]))
    rows, total, isrc = [], 0.0, 0.0
    for dev, (tok, par) in elems.items():
        if dev[0] == "v" and (f"{dev}#branch" in volts or f"i({dev})" in volts):
            v = node(tok[1]) - node(tok[2])
            i = -pick(volts, f"{dev}#branch", f"i({dev})")
        elif dev[0] == "i" and "current" in devs.get(dev, {}):
            v, i = node(tok[2]) - node(tok[1]), devs[dev]["current"]
            isrc += v * i
        else:
            continue
        total += v * i
        if abs(i) > 1e-15:
            rows.append([dev, f"{v:.4g}", eng(i), eng(v * i)])
    if rows:
        out.append("sources (V across, current and power delivered to the circuit):\n" +
                   table(rows[:40], ["source", "V", "I (A)", "P (W)"]) +
                   f"\npower from voltage sources {eng(total - isrc, 'W')}, from current sources {eng(isrc, 'W')} "
                   "(negative: an ideal current source absorbs it)")
    nodes = a.get("nodes")
    if nodes:
        pats = [] if nodes is True else as_list(nodes)
        vs = {k: v for k, v in volts.items() if "#" not in k and not k.startswith(("i(", "@"))}
        vs = {k: v for k, v in vs.items() if not pats or any(p.lower() in k for p in pats)}
        out.append("node voltages (V): " + ", ".join(f"{k}={v:.4g}" for k, v in list(vs.items())[:200]))
    for pat, msg in ((r"singular matrix.*", None), (r"(dynamic gmin|true gmin|source) stepping completed",
                                                    "converged only after gmin/source stepping: if the circuit has "
                                                    "feedback or a self-biased loop, check that this state is right")):
        m = re.search(pat, log, re.I)
        if m:
            notes.append(msg or m.group(0).strip())
    out += [f"note: {n}" for n in notes]
    # an off device has no margin worth the name: count it as cut off by its missing overdrive
    marg = [min(r["margin"], r["vgs"] - r["vth"]) if r["region"] == "off" else r["margin"] for r in mos]
    return {"text": "\n".join(out), "metrics": {"sat_margin": min(marg)} if marg else {}}


# ---------------------------------------------------------------- gm/Id sizing

# device: (supply V, Lmin um, Wmin um per finger, default L list um)
_LCORE = [0.15, 0.18, 0.25, 0.5, 1, 2, 4]
FETS = {
    "sky130": {
        "nfet_01v8": (1.8, 0.15, 0.42, _LCORE), "pfet_01v8": (1.8, 0.15, 0.42, _LCORE),
        "nfet_01v8_lvt": (1.8, 0.15, 0.42, _LCORE), "pfet_01v8_lvt": (1.8, 0.35, 0.42, [0.35, 0.5, 1, 2, 4]),
        "pfet_01v8_hvt": (1.8, 0.15, 0.42, _LCORE),
        "nfet_g5v0d10v5": (5.0, 0.5, 0.42, [0.5, 0.6, 0.8, 1, 2, 4]),
        "pfet_g5v0d10v5": (5.0, 0.5, 0.42, [0.5, 0.6, 0.8, 1, 2, 4])},
    "gf180": {
        "nfet_03v3": (3.3, 0.28, 0.22, [0.28, 0.35, 0.5, 1, 2, 4]),
        "pfet_03v3": (3.3, 0.28, 0.22, [0.28, 0.35, 0.5, 1, 2, 4]),
        "nfet_05v0": (5.0, 0.6, 0.3, [0.6, 0.8, 1, 2, 4]), "pfet_05v0": (5.0, 0.5, 0.3, [0.5, 0.8, 1, 2, 4]),
        "nfet_06v0": (6.0, 0.7, 0.3, [0.7, 1, 2, 4]), "pfet_06v0": (6.0, 0.55, 0.3, [0.55, 0.8, 1, 2, 4]),
        "nfet_06v0_nvt": (6.0, 1.8, 0.8, [1.8, 2, 4])},
    "ihp": {
        "sg13_lv_nmos": (1.2, 0.13, 0.15, [0.13, 0.2, 0.35, 0.5, 1, 2, 5]),
        "sg13_lv_pmos": (1.2, 0.13, 0.15, [0.13, 0.2, 0.35, 0.5, 1, 2, 5]),
        "sg13_hv_nmos": (3.3, 0.45, 0.3, [0.45, 0.6, 1, 2, 5]),
        "sg13_hv_pmos": (3.3, 0.4, 0.3, [0.4, 0.6, 1, 2, 5])}}
CORNERS = {"gf180": {"tt": "typical"}, "ihp": {c: "mos_" + c for c in ("tt", "ss", "ff", "sf", "fs")}}
# quantity -> parameter names in BSIM4, PSP103
FET_PAR = {"id": ("id", "ids"), "gm": ("gm",), "gds": ("gds",), "vth": ("vth",), "vdsat": ("vdsat", "vdss"),
           "cgg": ("cgg",), "cov1": ("cgso", "cgsol"), "cov2": ("cgdo", "cgdol")}
# `save` in a sourced script only holds inside that script, so the analysis (run.txt) goes in there too
SWEEP = r"""awk 'BEGIN {print "*ng_script"; print "save v(g)"}
$2 == ":" && $3 ~ /^[mn]\.x[0-9]+\./ {n = split(P, p, " "); for (i = 1; i <= n; i++)
  print "save @" $3 "[" p[i] "]"}
' P="$2" "$1/list.txt" > "$1/save.cmd"
cat "$1/run.txt" >> "$1/save.cmd"
"""


def fet_setup(a):
    fam = pdk_family()
    fets = FETS.get(fam)
    if not fets:
        raise Fail(f"gmid_lookup supports sky130A, gf180mcuD and the ihp-sg13* PDKs, not {pdk()[0]}")
    want = str(a.get("device") or "nmos").lower().replace("sky130_fd_pr__", "")
    generic = {"nmos": 0, "nfet": 0, "n": 0, "pmos": 1, "pfet": 1, "p": 1}
    if want in generic:
        dev = list(fets)[generic[want]]
    else:
        hits = [d for d in fets if d == want] or [d for d in fets if want in d]
        if len(hits) != 1:
            raise Fail(f"device '{want}' is {'ambiguous' if hits else 'unknown'} in {pdk()[0]}. Devices: "
                       f"{', '.join(hits or fets)} (or nmos / pmos for the core device)")
        dev = hits[0]
    corner = str(a.get("corner") or "tt").lower()
    corner = CORNERS.get(fam, {}).get(corner, corner)
    base = os.path.join(pdk()[1], "libs.tech", "ngspice")
    if fam == "sky130":
        lib = f"{base}/sky130.lib.spice"
        inc = f'.lib "{lib}" {corner}'
    elif fam == "gf180":
        lib = f"{base}/sm141064.ngspice"
        inc = f'.include "{base}/design.ngspice"\n.lib "{lib}" {corner}'
    else:
        lib = f"{base}/models/cornerMOS{'hv' if '_hv_' in dev else 'lv'}.lib"
        inc = f'.lib "{lib}" {corner}'
    return {"fam": fam, "dev": dev, "corner": corner, "inc": inc, "lib": lib, "pol": -1 if re.search(
        r"pfet|pmos", dev) else 1, "vdd": fets[dev][0], "lmin": fets[dev][1], "wmin": fets[dev][2],
        "ls": fets[dev][3]}


def fet_line(f, name, w_um, l_um, nf, m=1):
    """Instance d g 0 b of a device in the units of its PDK; w_um is the width of all nf fingers of one unit."""
    mult = f" m={m}" if m != 1 else ""
    if f["fam"] == "sky130":
        return f"{name} d g 0 b sky130_fd_pr__{f['dev']} W={w_um:.6g} L={l_um:.6g} nf={nf}{mult}"
    if f["fam"] == "gf180":
        return f"{name} d g 0 b {f['dev']} W={w_um:.6g}u L={l_um:.6g}u nf={nf}{mult}"
    return f"{name} d g 0 b {f['dev']} w={w_um:.6g}u l={l_um:.6g}u ng={nf}{mult}"


def fet_sweep(f, geoms, vds, vbs, temp, timeout):
    """Vgs sweep of several (W um, L um, nf, m) in one ngspice run -> list of {quantity: array} (all m units)."""
    import numpy as np
    tmp = tempfile.mkdtemp(prefix="iic_an_")
    s = f["pol"]
    vmax = f["vdd"]
    try:
        open(f"{tmp}/gen.sh", "w").write(SWEEP)
        open(f"{tmp}/run.txt", "w").write(f"dc vg 0 {s * vmax:.6g} {s * vmax / 300:.8g}\nwrite {tmp}/dc.raw\n")
        names = " ".join(v[-1 if f["fam"] == "ihp" else 0] for v in FET_PAR.values())
        body = [f["inc"], f".temp {temp:g}"]
        body += [fet_line(f, f"x{i}", *g) for i, g in enumerate(geoms)]
        body += [f"vd d 0 {s * vds:.6g}", "vg g 0 0", f"vb b 0 {s * vbs:.6g}"]
        ctl = ["set filetype=binary", f"listing e > {tmp}/list.txt", f'shell sh {tmp}/gen.sh {tmp} "{names}"',
               f"source {tmp}/save.cmd"]
        log, _, _ = ngspice_deck("\n".join(body), ctl, tmp, timeout, "gm/Id characterization")
        if not os.path.isfile(f"{tmp}/dc.raw"):
            raise Fail(f"characterization of {f['dev']} failed in ngspice ({pdk()[0]}, corner {f['corner']}).\n  "
                       f"{ng_errors(log)}\nCheck l_um (minimum {f['lmin']} um), the corner name and w_finger_um.")
        plot = next((p for p in read_raw(f"{tmp}/dc.raw") if "transfer" in p["name"].lower()), None)
        if plot is None:
            raise Fail(f"ngspice wrote no DC sweep.\n  {ng_errors(log)}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    d = plot["data"]
    vgs = s * np.real(d[plot["order"][0].lower()])
    out = []
    for i, geom in enumerate(geoms):
        q = {"vgs": vgs}
        for key, cands in FET_PAR.items():
            hit = [k for k in d for c in cands
                   if re.search(rf"@[mn]\.x{i}\.[^\[]*\[{c}\]", k)]
            if not hit:
                raise Fail(f"ngspice saved no '{key}' for {f['dev']} W={geom[0]} L={geom[1]} (no model bin for this "
                           f"size?)\n  {ng_errors(log)}")
            q[key] = np.real(d[hit[0]])
        q["id"], q["gds"] = np.abs(q["id"]), np.abs(q["gds"])
        q["cgg"] = q["cgg"] + q.pop("cov1") + q.pop("cov2")  # the AC gate capacitance: intrinsic plus overlaps
        out.append(q)
    return out


def fet_table(f, l_list, wf, vds, vbs, temp, timeout):
    """Characterization at one finger of width wf, one cached file per L -> ({L: arrays}, ran)."""
    import numpy as np
    root = os.path.expanduser("~/.cache/iic_mcp/gmid")
    try:
        os.makedirs(root, exist_ok=True)
        if not os.access(root, os.W_OK):
            raise OSError
    except OSError:
        root = "/tmp/iic_mcp/gmid"
        os.makedirs(root, exist_ok=True)
    st = os.stat(f["lib"])

    def path(le):
        key = json.dumps(["v1", pdk()[0], f["dev"], f["corner"], temp, vds, vbs, wf, le, st.st_size, st.st_mtime])
        return os.path.join(root, f"{pdk()[0]}_{f['dev']}_{f['corner']}_L{le:g}_"
                                  f"{hashlib.sha1(key.encode()).hexdigest()[:12]}.npz")
    res, todo = {}, []
    for le in l_list:
        try:
            with np.load(path(le)) as z:
                res[le] = {k: z[k] for k in z.files}
        except Exception:
            todo.append(le)
    if todo:
        for le, q in zip(todo, fet_sweep(f, [(wf, le, 1, 1) for le in todo], vds, vbs, temp, timeout)):
            tmp = path(le) + f".{os.getpid()}.npz"
            np.savez(tmp, **q)
            os.replace(tmp, path(le))
            res[le] = q
    return res, bool(todo)


def at_gmid(q, target, what):
    """All quantities of a sweep at gm/Id = target, on the branch above the gm/Id maximum."""
    import numpy as np
    gmid = q["gm"] / np.maximum(q["id"], 1e-30)
    on = q["id"] > 1e-13
    gmid = np.where(on, gmid, 0)
    k = int(np.argmax(gmid))
    g = np.minimum.accumulate(gmid[k:])
    if target > g[0]:
        raise Fail(f"gm/Id = {target:g} is not reachable for {what}: the maximum is {g[0]:.1f} /V")
    if target < g[-1]:
        raise Fail(f"gm/Id = {target:g} is not reachable for {what}: at Vgs = {q['vgs'][-1]:g} V it is still "
                   f"{g[-1]:.2f} /V")
    x = np.interp(-target, -g, np.arange(len(g))) + k
    idx = np.arange(len(gmid))
    r = {key: float(np.interp(x, idx, v)) for key, v in q.items() if key != "id"}
    r["id"] = float(np.exp(np.interp(x, idx, np.log(np.maximum(q["id"], 1e-30)))))
    r["gm"] = target * r["id"]
    return r


def floats(a, key, default):
    v = a.get(key)
    if v is None or v == "":
        return default
    out = [si(x) for x in as_list(v)]
    if None in out:
        raise Fail(f"{key} must be a number or a list of numbers, got {v!r}")
    return out


def t_gmid_lookup(a):
    f = fet_setup(a)
    ls = floats(a, "l_um", f["ls"])
    for le in ls:
        if le < f["lmin"] - 1e-9 or le > 100:
            raise Fail(f"l_um = {le:g} is out of range for {f['dev']}: minimum {f['lmin']} um (values are in um)")
    gm, idd = num(a, "gm"), num(a, "id")
    targets = floats(a, "gm_id", None)
    if gm is not None and idd is not None:
        if targets:
            raise Fail("give two of gm_id, gm and id, not all three")
        targets = [gm / idd]
    size = gm is not None or idd is not None
    if size and not targets:
        raise Fail("to size a device give gm_id as well (or both gm and id)")
    targets = targets or [5, 8, 10, 12, 15, 18, 20, 22, 25]
    vds = abs(num(a, "vds", f["vdd"] / 2))
    vbs = num(a, "vbs", 0.0)
    if vbs > 0:
        raise Fail("vbs uses the NMOS sign for both polarities: 0 or negative (-0.3 = 0.3 V reverse body bias)")
    temp = num(a, "temp_c", 27.0)
    wf = num(a, "w_finger_um", 5.0)
    if wf < f["wmin"]:
        raise Fail(f"w_finger_um = {wf:g} is below the minimum width {f['wmin']} um of {f['dev']}")
    tmo = int(a.get("timeout_s") or 300)
    t0 = time.time()
    tabs, ran = fet_table(f, ls, wf, vds, vbs, temp, tmo)
    rows, skipped, points = [], [], []
    for le in ls:
        for t in targets:
            try:
                points.append((le, t, at_gmid(tabs[le], t, f"{f['dev']} L={le:g} um")))
            except Fail as e:
                skipped.append(str(e))
    if not points:
        raise Fail("\n".join(skipped))
    for le, t, r in points:
        rows.append([f"{le:g}", f"{t:.4g}", eng(r["id"] / wf, digits=4), f"{r['vgs']:.3f}", f"{r['vth']:.3f}",
                     f"{(r['vgs'] - r['vth']) * 1e3:.0f}", f"{r['vdsat'] * 1e3:.0f}", f"{r['gm'] / r['gds']:.1f}",
                     eng(r["gm"] / (2 * math.pi * r["cgg"]), digits=3), f"{r['cgg'] / wf * 1e15:.2f}"])
    out = [f"{f['dev']} ({pdk()[0]}, corner {f['corner']}, {temp:g} C), |vds| = {vds:g} V, vbs = {vbs:g} V, "
           f"finger width {wf:g} um"]
    lut = table(rows, ["L(um)", "gm/id", "id/W(A/um)", "vgs(V)", "vth(V)", "vov(mV)", "vdsat(mV)", "gm/gds",
                       "fT(Hz)", "cgg/W(fF/um)"])
    if size:
        if len(points) > 12:
            raise Fail(f"{len(points)} sizings asked for: give at most 12 combinations of l_um and gm_id")
        out.append(fet_size(f, points, gm, idd, wf, vds, vbs, temp, tmo))
    if f["pol"] < 0:
        out.append("PMOS voltages and currents are given as magnitudes (NMOS sign convention).")
    out.append(("characterization of one finger, scaled:\n" if size else "") + lut)
    if skipped:
        out.append("not reachable:\n  " + "\n  ".join(skipped[:12]))
    out.append(f"fT = gm / (2 pi cgg), cgg with overlap capacitance. Table {'simulated now' if ran else 'from cache'}, "
               f"{time.time() - t0:.1f} s.")
    return {"text": "\n".join(out)}


def fet_size(f, points, gm, idd, wf, vds, vbs, temp, tmo):
    """Widths for the wanted current, from sweeps of the real multi-finger geometry around the estimate."""
    # model bins make id(W) jump, so the answer is the best simulated width, never an interpolated one
    ks = [1.04 ** i for i in range(-7, 8)]
    grid = 0.01
    plan = [{"l": le, "t": t, "want": idd if gm is None else gm / t, "idw": r["id"] / wf} for le, t, r in points]
    todo = plan
    for _ in range(3):
        geoms = []
        for p in todo:
            w0 = p["w0"] = p["want"] / p["idw"]
            fingers = max(1, round(w0 / wf))
            m = math.ceil(fingers / max(1, min(20, 70 // wf)))  # gf180mcuD has no model bin above 100 um per unit
            nf = max(1, round(fingers / m))
            w1s = sorted({max(round(w0 * k / nf / m / grid) * grid, f["wmin"]) for k in ks})
            p["cand"] = [(len(geoms) + i, w1, nf, m) for i, w1 in enumerate(w1s)]
            geoms += [(w1 * nf, p["l"], nf, m) for w1 in w1s]
        sweeps = fet_sweep(f, geoms, vds, vbs, temp, tmo)
        for p in todo:
            for i, w1, nf, m in p["cand"]:
                r = at_gmid(sweeps[i], p["t"], f"{f['dev']} L={p['l']:g} um W={w1:g} um x{nf}")
                err = abs(math.log(r["id"] / p["want"]))
                if "best" not in p or err < p["best"][0]:
                    p["best"] = (err, r, w1, nf, m)
            _, r, w1, nf, m = p["best"]
            p["idw"] = r["id"] / (w1 * nf * m)
        todo = [p for p in todo if p["best"][0] > 0.04 and p["want"] / p["idw"] > f["wmin"]]
        if not todo:
            break
    rows, notes, lines = [], [], []
    for n, p in enumerate(plan):
        err, r, w1, nf, m = p["best"]
        w, tag = w1 * nf * m, f"L={p['l']:g} gm/id={p['t']:.4g}"
        if p["want"] / p["idw"] < f["wmin"] * 0.97:
            notes.append(f"{tag}: the wanted {eng(p['want'], 'A')} needs W = {p['want'] / p['idw']:.2g} um, below the "
                         f"minimum {f['wmin']} um. Use a longer L or a higher gm/id.")
        elif err > 0.04:
            notes.append(f"{tag}: the closest width gives id = {eng(r['id'])} instead of {eng(p['want'])} (model bins)")
        elif w > 2000:
            notes.append(f"{tag}: W = {w:.0f} um is impractical, use a lower gm/id or a shorter L")
        rows.append([f"{p['l']:g}", f"{p['t']:.4g}", f"{w:.6g}", f"{m}x{nf}x{w1:g}", eng(r["id"]), eng(r["gm"]),
                     f"{r['vgs']:.3f}", f"{r['vdsat'] * 1e3:.0f}", f"{r['gm'] / r['gds']:.1f}",
                     eng(r["gm"] / (2 * math.pi * r["cgg"]), digits=3), eng(r["cgg"], "F", 3)])
        lines.append("  " + fet_line(f, f"xm{n + 1}", w1 * nf, p["l"], nf, m).replace(" d g 0 b ", " d g s b "))
    txt = "sizing, simulated with the real width and finger count:\n" + table(
        rows, ["L(um)", "gm/id", "W(um)", "m x nf x w", "id(A)", "gm(S)", "vgs(V)", "vdsat(mV)", "gm/gds", "fT(Hz)",
               "cgg"]) + "\ninstance lines:\n" + "\n".join(lines)
    return txt + "".join(f"\nwarning: {n}" for n in notes)


# ---------------------------------------------------------------- waveform measurements

def split_sweeps(p):
    """One plot per sweep when x starts over (nested .dc, Xyce .step); a falling sweep is reversed."""
    import numpy as np
    x = p["x"]
    d = np.diff(x)
    if not len(d) or not np.any(d < 0):
        return [p]
    if np.all(d <= 0):
        return [dict(p, x=x[::-1], data={k: v[::-1] for k, v in p["data"].items()})]
    cuts = [0, *(np.nonzero(d * np.sign(np.median(d)) < 0)[0] + 1), len(x)]
    if min(np.diff(cuts)) < 2:
        return [p]
    out = []
    for i, (j, k) in enumerate(zip(cuts[:-1], cuts[1:])):
        out += split_sweeps(dict(p, name=f"{p['name']} [sweep {i}]", x=x[j:k],
                                 data={n: v[j:k] for n, v in p["data"].items()}))
    return out


def wave_plots(path, op=False):
    """Waveform file -> [{name, complex, x, xname, data}] with lower-case vector names. op: operating points too."""
    import numpy as np
    if path.lower().endswith(".raw"):
        out = []
        for p in read_raw(path):
            xname = p["order"][0]
            x = np.real(p["data"][xname.lower()])
            if op or p["complex"] or len(x) > 1 or "operating" not in p["name"].lower():
                out.append({"name": p["name"], "complex": p["complex"], "x": x, "xname": xname, "data": p["data"]})
        if not out:
            raise Fail(f"{path} holds only an operating point: use op_report")
        return [q for p in out for q in split_sweeps(p)]
    text = open(path, errors="replace").read()
    clean = re.sub(r"^\s*End of Xyce.*$", "", text, flags=re.M)
    lines = clean.splitlines()
    if lines and lines[0].split()[:1] in (["Index"], ["INDEX"]):  # Xyce .prn: drop the point counter
        lines = [" ".join(ln.split()[1:]) for ln in lines]
        clean = "\n".join(lines)
    if clean != text:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write(clean)
        try:
            xname, x, cols = read_table(f.name)
        finally:
            os.remove(f.name)
    else:
        try:
            xname, x, cols = read_table(path)
        except ValueError as e:
            raise Fail(f"{path} is not a plain numeric table ({e})")
    return split_sweeps({"name": os.path.basename(path), "complex": False, "x": x, "xname": xname,
                         "data": {k.lower(): v for k, v in cols.items()}})


KIND_PLOT = {"ac": "ac analysis", "noise": "noise spectral", "step": "transient", "osc": "transient",
             "spectrum": "transient", "delay": "transient"}


def pick_plot(plots, which, kind, sig):
    if which is not None and which != "":
        if str(which).isdigit():
            if int(which) >= len(plots):
                raise Fail(f"plot {which} does not exist; plots: {[p['name'] for p in plots]}")
            return plots[int(which)]
        hit = [p for p in plots if str(which).lower() in p["name"].lower()]
        if not hit:
            raise Fail(f"no plot '{which}'; plots: {[p['name'] for p in plots]}")
        return hit[-1]
    if len(plots) == 1:
        return plots[0]
    order = [p for p in plots if KIND_PLOT.get(kind, "\0") in p["name"].lower()] or plots
    for p in reversed(order):
        try:
            eval_sig(sig, p["data"], p["x"])
            return p
        except Fail:
            pass
    return order[-1]


def crossings(x, y, level, hyst=0.0):
    """Interpolated times where y crosses level: [(time, +1 or -1)]. Reversals smaller than hyst do not count."""
    import numpy as np
    st = np.where(y > level + hyst, 1, np.where(y < level - hyst, -1, 0))
    idx = np.nonzero(st)[0]
    out = []
    for i, j in zip(idx[:-1], idx[1:]):
        if st[i] == st[j]:
            continue
        seg = (y[i:j + 1] - level) * st[j]
        k = i + int(np.argmax(seg > 0)) - 1
        dy = y[k + 1] - y[k]
        out.append((float(x[k] + (level - y[k]) / dy * (x[k + 1] - x[k])), int(st[j])))
    return out


def xlog(f, y, level, rising=None):
    """Frequencies where y crosses level, interpolated against log f: [(f, direction)]."""
    import numpy as np
    return [(10 ** t, d) for t, d in crossings(np.log10(f), y, level) if rising is None or (d > 0) == rising]


def at(x, y, x0):
    import numpy as np
    return float(np.interp(x0, x, y))


def m_ac(a, x, y, p):
    import numpy as np
    ok = x > 0
    f, h = x[ok], y[ok]
    if len(f) < 5:
        raise Fail("fewer than 5 frequency points")
    mag = np.maximum(np.abs(h), 1e-300)
    db = 20 * np.log10(mag)
    ph = np.degrees(np.unwrap(np.angle(h)))
    out, notes = [], []
    step = float(np.max(np.abs(np.diff(ph))))
    if step > 90:
        notes.append(f"the phase moves by {step:.0f} deg between two points: use more points per decade, the phase "
                     "numbers may be wrong by 360 deg")
    k = int(np.argmax(db))
    lowpass = db[k] - db[0] < 3
    kr = 0 if lowpass else k  # an AC-coupled response has its zeros' phase lead at the sweep start
    p0 = (ph[kr] + 180) % 360 - 180
    inv = a.get("inverting")
    if inv is None:
        inv = p0 > 45 or p0 < -135
    phn = ph - ph[kr] + p0 - ((180 if p0 > 0 else -180) if inv else 0)
    n = max(2, int(np.searchsorted(f, f[0] * 10 ** 0.5)))
    slope = (db[min(n, len(f) - 1)] - db[0]) / math.log10(f[min(n, len(f) - 1)] / f[0])
    flat = abs(slope) < 1
    out.append(f"{'DC' if flat else 'low-frequency'} gain: {round(db[0], 2) + 0.0:.2f} dB ({mag[0]:.5g}) at "
               f"{eng(f[0], 'Hz')}" +
               ("" if flat else f" (not flat there: {slope:+.1f} dB/dec, start the sweep lower)") +
               (", inverting (180 deg removed from the phase below)" if inv else ""))
    num_ = p["num"]
    num_.update(gain_db=float(db[0]), peak_db=float(db[k]))
    if db[k] - db[0] > 0.1:
        out.append(f"peak: {db[k]:.2f} dB at {eng(f[k], 'Hz')} ({db[k] - db[0]:.2f} dB above the low-frequency gain)")
    ref = db[0] if lowpass else db[k]
    hi = [c for c, d in xlog(f, db, ref - 3.0103, False) if lowpass or c > f[k]]
    lo = [c for c, d in xlog(f, db, ref - 3.0103, True) if not lowpass and c < f[k]]
    if lo:
        out.append(f"lower f-3dB: {eng(lo[-1], 'Hz')} (relative to the peak)")
    if hi and (flat or not lowpass):
        num_["f3db"] = hi[0]
    if lowpass and not flat:
        out.append("f-3dB: not defined, the gain is not flat at the sweep start")
    else:
        out.append(f"f-3dB: {eng(hi[0], 'Hz')}" + ("" if lowpass else " (relative to the peak)") if hi else
                   f"f-3dB: above the sweep end ({eng(f[-1], 'Hz')})")
    uni = [c for c, _ in xlog(f, db, 0.0, False)]
    if uni:
        fu = uni[0]
        pm = [180 + at(np.log10(f), phn, math.log10(c)) for c in uni]
        num_.update(ugf=fu, pm=min(pm))
        out.append(f"unity-gain frequency: {eng(fu, 'Hz')}")
        out.append(f"phase margin: {pm[0]:.1f} deg" + ("  -> UNSTABLE in unity feedback" if pm[0] <= 0 else "") +
                   f" (phase at unity gain {pm[0] - 180:.1f} deg)")
        if len(uni) > 1:
            notes.append(f"{len(uni)} falling 0 dB crossings: " + ", ".join(
                f"{eng(c, 'Hz')} (PM {q:.1f} deg)" for c, q in zip(uni[:5], pm)) + "; the lowest margin decides")
        cr = [c for c, _ in xlog(f, phn, -180.0, False) if c > f[kr]]
        if cr:
            gm = num_["gm_db"] = -at(np.log10(f), db, math.log10(cr[0]))
            out.append(f"gain margin: {gm:.2f} dB (phase reaches -180 deg at {eng(cr[0], 'Hz')})")
        else:
            out.append(f"gain margin: infinite in this sweep (phase stays above -180 deg, minimum {phn.min():.1f} deg)")
        if flat and hi:
            num_["gbw"] = float(mag[0] * hi[0])
            out.append(f"gain-bandwidth product: {eng(mag[0] * hi[0], 'Hz')}")
        out.append("margins hold only if this vector is a loop gain or an open-loop response with unity feedback")
    else:
        out.append("unity-gain frequency: none, " + ("the gain is above 0 dB up to the sweep end" if db[-1] > 0 else
                                                     "the gain never falls through 0 dB"))
    return out, notes


def step_ref(a, x, p):
    """Time the step starts: t0, or the 50 % crossing of the input signal."""
    if a.get("t0") is not None:
        return num(a, "t0"), "t0"
    if a.get("input"):
        import numpy as np
        yi = np.real(eval_sig(a["input"], p["data"], p["x"]))[p["sel"]]
        cr = crossings(x, yi, (yi.min() + yi.max()) / 2, 0.1 * (yi.max() - yi.min()))
        if not cr:
            raise Fail(f"the input signal {a['input']} has no edge in the window")
        return cr[0][0], f"the 50 % point of {a['input']}"
    return None, ""


def m_step(a, x, y, p):
    import numpy as np
    span = x[-1] - x[0]
    pp = float(y.max() - y.min())
    tol = num(a, "tol_pct", 1.0) / 100
    last = y[x >= x[-1] - 0.05 * span]
    final = num(a, "final", float(np.trapezoid(last, x[-len(last):]) / (x[-1] - x[-len(last)]))
                if len(last) > 2 else float(y[-1]))
    init = num(a, "initial", float(y[0]))
    d = final - init
    notes = []
    if pp < 1e-12 or abs(d) < 0.05 * pp:
        raise Fail(f"no single step in the window: initial {init:.5g}, final {final:.5g}, peak-to-peak {pp:.5g}. "
                   "Give window=[t1, t2] around one edge")
    u = (y - init) / d  # 0 -> 1
    t10, t20, t80, t90 = (next((t for t, s in crossings(x, u, lv) if s > 0), None) for lv in (0.1, 0.2, 0.8, 0.9))
    if None in (t10, t90):
        raise Fail(f"the signal does not pass 10 % and 90 % of its step in the window (initial {init:.5g}, final "
                   f"{final:.5g}); widen window so that it starts before the edge")
    ref, how = step_ref(a, x, p)
    if ref is None:
        ref = next((t for t, s in crossings(x, u, 0.01) if s > 0), t10)
        how = "the output leaving its initial value by 1 % (pass input= or t0= for the real step time)"
    outside = np.nonzero(np.abs(u - 1) > tol)[0]
    k = int(outside[-1]) if len(outside) else 0
    name = "rise" if d > 0 else "fall"
    out = [f"step: {init:.6g} -> {final:.6g} (delta {d:.6g})", f"{name} time 10-90 %: {eng(t90 - t10, 's')}",
           f"slew rate: {eng(0.6 * abs(d) / (t80 - t20), '')}/s average over 20-80 %, "
           f"{eng(float(np.max(np.abs(np.gradient(y, x)))), '')}/s maximum",
           f"overshoot: {max(0.0, float(u.max()) - 1) * 100:.2f} %" +
           (f", preshoot {-float(u.min()) * 100:.2f} %" if u.min() < -0.005 else "")]
    p["num"].update(initial=init, final=final, rise=t90 - t10, slew=0.6 * abs(d) / (t80 - t20),
                    overshoot_pct=max(0.0, float(u.max()) - 1) * 100)
    if a.get("input") or a.get("t0") is not None:
        t50 = next((t for t, s in crossings(x, u, 0.5) if s > 0), None)
        if t50 is not None:
            p["num"]["delay"] = t50 - ref
        out.append(f"delay to 50 %: {eng(t50 - ref, 's')} from {how}")
    if k >= len(x) - 2 or x[k] > x[-1] - 0.05 * span:
        out.append(f"settling to {tol * 100:g} %: NOT settled in the window")
        notes.append("the final value is the average of the last 5 % of the window and is not trustworthy: simulate "
                     "longer")
    else:
        lv = 1 + tol if u[k] > 1 else 1 - tol
        ts = x[k] + (lv - u[k]) / (u[k + 1] - u[k]) * (x[k + 1] - x[k]) if len(outside) else x[0]
        p["num"]["settling"] = float(ts - ref)
        out.append(f"settling to {tol * 100:g} %: {eng(ts - ref, 's')} from {how}")
    return out, notes


def m_osc(a, x, y, p):
    import numpy as np
    notes = []
    if not a.get("window"):
        keep = x >= x[0] + 0.5 * (x[-1] - x[0])
        x, y = x[keep], y[keep]
        notes.append(f"start-up skipped: measured on the second half, from {eng(x[0], 's')} (or give window=[t1, t2])")
    pp = float(y.max() - y.min())
    lv = num(a, "threshold", float(y.max() + y.min()) / 2)
    cr = crossings(x, y, lv, 0.1 * pp)
    up = np.array([t for t, s in cr if s > 0])
    if pp < num(a, "min_pp", 1e-3) or len(up) < 3:
        raise Fail(f"no oscillation: peak-to-peak {eng(pp)} and {len(up)} rising edges through {lv:.4g} in "
                   f"{eng(x[0], 's')} .. {eng(x[-1], 's')}")
    per = np.diff(up)
    f0 = (len(up) - 1) / (up[-1] - up[0])
    down = np.array([t for t, s in cr if s < 0])
    high = [float(down[down > t][0] - t) for t in up[:-1] if (down > t).any()]
    out = [f"frequency: {eng(f0, 'Hz', 6)} (period {eng(1 / f0, 's', 6)}, {len(per)} periods)",
           f"period jitter: {eng(float(per.std(ddof=1)) if len(per) > 1 else 0.0, 's')} rms, "
           f"{eng(float(per.max() - per.min()), 's')} peak-to-peak" +
           (f"; cycle-to-cycle {eng(float(np.sqrt(np.mean(np.diff(per) ** 2))), 's')} rms" if len(per) > 1 else ""),
           f"duty cycle: {np.mean(high) * f0 * 100:.2f} % above {lv:.5g}",
           f"amplitude: {pp:.5g} peak-to-peak ({y.min():.5g} .. {y.max():.5g})"]
    p["num"].update(freq=float(f0), pp=pp, duty_pct=float(np.mean(high) * f0 * 100), jitter=float(per.std()))
    n = max(1, len(per) // 5)
    drift = float(per[-n:].mean() / per[:n].mean() - 1)
    swing = [float(np.ptp(y[(x >= s) & (x <= s + 1.5 / f0)])) for s in (x[0], x[-1] - 1.5 / f0)]
    if abs(drift) > 5e-3:
        notes.append(f"the period changes by {drift * 100:+.2f} % over the window: not in steady state")
    if abs(swing[1] / swing[0] - 1) > 0.05:
        notes.append(f"the swing changes from {swing[0]:.4g} to {swing[1]:.4g} over the window: still "
                     f"{'growing' if swing[1] > swing[0] else 'DECAYING, it may die out'}")
    dt = float(np.median(np.diff(x)))
    notes.append(f"median time step {eng(dt, 's')} ({1 / f0 / dt:.0f} points per period). Jitter is physical only with "
                 "transient noise sources (trnoise); otherwise it is the solver's numerical error")
    return out, notes


def m_spectrum(a, x, y, p):
    import numpy as np
    notes = []
    dts = np.diff(x)
    T = float(x[-1] - x[0])
    uniform = float(np.ptp(dts)) < 1e-3 * float(np.median(dts))
    from scipy.interpolate import CubicSpline
    keep = np.concatenate([[True], dts > 0])
    spline = CubicSpline(x[keep], y[keep])
    fs = num(a, "fs")
    f0 = num(a, "fundamental")
    if f0 is None:
        n = 2 ** min(20, max(10, math.ceil(math.log2(T / float(np.median(dts))))))
        g = spline(x[0] + np.arange(n) * T / n)
        w = np.hanning(n)
        s = np.abs(np.fft.rfft((g - g.mean()) * w))
        k = int(np.argmax(s[2:])) + 2
        l0, l1, l2 = np.log(np.maximum(s[k - 1:k + 2], 1e-300)) if k + 1 < len(s) else (0, 1, 0)
        f0 = (k + 0.5 * (l0 - l2) / (l0 - 2 * l1 + l2)) / T
        # refine with a least-squares sine fit: frequency from the phase slope of two half records
        tt = np.arange(n) * T / n
        for _ in range(4):
            c = (g - g.mean()) * np.exp(-2j * np.pi * f0 * tt)
            h1, h2 = (c[:n // 2] * np.hanning(n // 2)).sum(), (c[n // 2:n // 2 * 2] * np.hanning(n // 2)).sum()
            f0 += float(np.angle(h2 / h1)) / (2 * np.pi * T / 2)
        how = "detected"
    else:
        how = "given"
    if f0 * T < 1:
        raise Fail(f"the window ({eng(T, 's')}) is shorter than one period of the fundamental {eng(f0, 'Hz')}")
    if fs:
        n = int(T * fs * (1 + 1e-9)) + 1
        cyc = f0 * n / fs
        for m in range(n, max(n - n // 4, 8), -1):  # drop up to a quarter of the samples to become coherent
            if abs(f0 * m / fs - round(f0 * m / fs)) < 1e-4 and round(f0 * m / fs) >= 1:
                n, cyc = m, f0 * m / fs
                break
        t = x[0] + np.arange(n) / fs
        coherent = abs(cyc - round(cyc)) < 1e-4
    else:
        cyc = math.floor(f0 * T * (1 + 1e-9))
        span = cyc / f0
        n = 2 ** min(20, max(10, math.ceil(math.log2(span / float(np.median(dts))))))
        fs = n / span
        t = x[-1] - span + np.arange(n) / fs
        coherent = True
    if n < 16:
        raise Fail(f"only {n} samples: give a longer window or a higher fs")
    g = spline(np.clip(t, x[0], x[-1]))
    g = g - g.mean()
    if coherent:
        w, lobe = np.ones(n), 0
    else:
        k = 2 * np.pi * np.arange(n) / n
        w = 0.35875 - 0.48829 * np.cos(k) + 0.14128 * np.cos(2 * k) - 0.01168 * np.cos(3 * k)
        lobe = 4
    pw = np.abs(np.fft.rfft(g * w)) ** 2 / (np.sum(w ** 2) * n) * 2  # sum over bins = mean square
    pw[0] = 0
    if n % 2 == 0:
        pw[-1] /= 2
    pw[1:lobe + 1] = 0
    df = fs / n
    band = a.get("band")
    lo, hi = (float(si(b)) for b in band) if band else (0.0, fs / 2)
    freq = np.arange(len(pw)) * df
    pw[(freq < lo - df / 2) | (freq > hi + df / 2)] = 0

    def bins(f):
        f = f % fs
        f = fs - f if f > fs / 2 else f
        k = int(round(f / df))
        return max(0, k - lobe), min(len(pw), k + lobe + 1)
    b0 = bins(f0)
    sig = float(pw[b0[0]:b0[1]].sum())
    tot = float(pw.sum())
    if sig < 0.3 * tot:
        notes.append(f"the fundamental holds only {sig / tot * 100:.0f} % of the power: is {eng(f0, 'Hz')} right?")
    rest = pw.copy()
    rest[b0[0]:b0[1]] = 0
    harm, hp = [], 0.0
    nh = int(a.get("harmonics") or 9)
    left = rest.copy()
    for h in range(2, nh + 1):
        if not fs or (a.get("fs") is None and h * f0 > hi):
            break
        i, j = bins(h * f0)
        v = float(left[i:j].sum())
        left[i:j] = 0
        hp += v
        harm.append((h, 10 * math.log10(max(v, 1e-300) / sig)))
    acc = np.convolve(rest, np.ones(2 * lobe + 1), "same")
    ks = int(np.argmax(acc))
    nd = float(rest.sum())

    def rel(v):
        return -10 * math.log10(max(v, 1e-300) / sig)
    sndr = rel(nd)
    out = [f"fundamental: {eng(f0, 'Hz', 7)} ({how}), amplitude {eng(math.sqrt(2 * sig), '', 5)} peak "
           f"({10 * math.log10(max(sig, 1e-300)) :.2f} dBVrms)",
           f"SNDR: {sndr:.2f} dB   ENOB: {(sndr - 1.7609) / 6.0206:.2f} bit   SNR (without harmonics 2-{nh}): "
           f"{rel(float(left.sum())):.2f} dB",
           f"SFDR: {rel(float(acc[ks])):.2f} dB (largest spur at {eng(ks * df, 'Hz')})",
           (f"THD: {-rel(hp):.2f} dB ({math.sqrt(hp / sig) * 100:.4g} %), harmonics 2-{harm[-1][0]}: " +
            ", ".join(f"HD{h} {v:.1f}" for h, v in harm[:6]) + " dBc") if harm else "THD: no harmonic below fs/2",
           f"FFT: {n} points at {eng(fs, 'S/s')}, {cyc:.6g} periods, bin {eng(df, 'Hz')}, "
           f"{'coherent, no window' if coherent else '4-term Blackman-Harris window (not coherent)'}, band "
           f"{eng(lo, 'Hz')} .. {eng(min(hi, fs / 2), 'Hz')}"]
    p["num"].update(fundamental=float(f0), amplitude=math.sqrt(2 * sig), sndr_db=sndr, enob=(sndr - 1.7609) / 6.0206,
                    snr_db=rel(float(left.sum())), sfdr_db=rel(float(acc[ks])))
    if harm:
        p["num"]["thd_db"] = -rel(hp)
    if not uniform and a.get("fs") is None:
        notes.append("resampled from the solver's non-uniform time steps (cubic): below about -80 dBc the numbers show "
                     "solver tolerance, not the circuit, unless the run used a small fixed max step and reltol <= 1e-5")
    return out, notes


def m_noise(a, x, y, p):
    import numpy as np
    ok = (x > 0) & np.isfinite(y)
    f, s = x[ok], np.abs(y[ok])
    if len(f) < 2:
        raise Fail("fewer than 2 frequency points")
    xyce = re.search(r"\.NOISE\.(prn|csv)$", a["file"], re.I) is not None
    psd = s if a.get("squared", xyce) else s ** 2
    lo, hi = (float(si(b)) for b in a["band"]) if a.get("band") else (f[0], f[-1])
    notes = ["Xyce writes noise as V^2/Hz: square root taken"] if xyce and a.get("squared") is None else []
    if lo < f[0] * (1 - 1e-6) or hi > f[-1] * (1 + 1e-6):
        notes.append(f"band clipped to the simulated range {eng(f[0], 'Hz')} .. {eng(f[-1], 'Hz')}")
        lo, hi = max(lo, f[0]), min(hi, f[-1])
    if not lo < hi:
        raise Fail(f"empty band: {lo:g} .. {hi:g} Hz")
    lf, lp = np.log(f), np.log(np.maximum(psd, 1e-300))
    ff = np.unique(np.concatenate([[lo], f[(f > lo) & (f < hi)], [hi]]))
    pp = np.exp(np.interp(np.log(ff), lf, lp))
    # each segment is a power law, integrated in closed form (exact for white and 1/f noise)
    al = np.diff(np.log(pp)) / np.diff(np.log(ff))
    near = np.abs(al + 1) < 1e-6
    seg = np.where(near, pp[:-1] * ff[:-1] * np.diff(np.log(ff)),
                   (pp[1:] * ff[1:] - pp[:-1] * ff[:-1]) / np.where(near, 1, al + 1))
    tot = float(seg.sum())
    unit = a.get("unit") or "V"
    spots = floats(a, "freq", [10.0 ** k for k in range(math.ceil(math.log10(f[0]) - 1e-9),
                                                        math.floor(math.log10(f[-1]) + 1e-9) + 1)][:10])
    out = [f"integrated noise {eng(lo, 'Hz')} .. {eng(hi, 'Hz')}: {eng(math.sqrt(tot), unit + 'rms')}",
           "spot noise: " + ", ".join(f"{eng(math.sqrt(math.exp(at(lf, lp, math.log(q)))), unit + '/rtHz')} at "
                                      f"{eng(q, 'Hz')}" for q in spots if f[0] * 0.999 <= q <= f[-1] * 1.001)]
    p["num"].update(rms=math.sqrt(tot), **{f"spot_{q:g}": math.sqrt(math.exp(at(lf, lp, math.log(q)))) for q in spots
                                           if f[0] * 0.999 <= q <= f[-1] * 1.001})
    cum = np.cumsum(seg)
    k = int(np.searchsorted(cum, tot / 2))
    out.append(f"half of the noise power lies below {eng(float(ff[min(k + 1, len(ff) - 1)]), 'Hz')}")
    return out, notes


def m_delay(a, x, y, p):
    import numpy as np
    if not a.get("to"):
        raise Fail("kind=delay needs `to`: the second signal (delay runs from signal to `to`)")
    z = np.real(eval_sig(a["to"], p["data"], p["x"]))[p["sel"]]
    if y.max() - y.min() < 1e-9 or z.max() - z.min() < 1e-9:
        raise Fail(f"no swing: {a['signal']} {eng(float(np.ptp(y)))} pp, {a['to']} {eng(float(np.ptp(z)))} pp")
    la = num(a, "threshold", float(y.max() + y.min()) / 2)
    lb = num(a, "threshold_to", num(a, "threshold", float(z.max() + z.min()) / 2))
    want = {"rise": 1, "fall": -1}
    ea, eb = want.get(a.get("edge")), want.get(a.get("to_edge"))
    ca = [c for c in crossings(x, y, la, 0.1 * float(np.ptp(y))) if ea in (None, c[1])]
    cb = [c for c in crossings(x, z, lb, 0.1 * float(np.ptp(z))) if eb in (None, c[1])]
    if not ca or not cb:
        raise Fail(f"{len(ca)} edges of {a['signal']} through {la:.4g} and {len(cb)} edges of {a['to']} through "
                   f"{lb:.4g}: no delay to measure")
    res, lost = {}, 0
    for i, (t, d) in enumerate(ca):
        end = ca[i + 1][0] if i + 1 < len(ca) else math.inf
        hit = next(((u, e) for u, e in cb if t <= u < end), None)
        if hit:
            res.setdefault((d, hit[1]), []).append(hit[0] - t)
        else:
            lost += 1
    if not res:
        raise Fail(f"no edge of {a['to']} follows an edge of {a['signal']} before the next one")
    nm = {1: "rise", -1: "fall"}
    out = []
    p["num"].update(delay=float(np.mean([t for v in res.values() for t in v])),
                    delay_max=float(max(t for v in res.values() for t in v)))
    for (d, e), v in res.items():
        out.append(f"{a['signal']} {nm[d]} -> {a['to']} {nm[e]}: {eng(float(np.mean(v)), 's', 5)} mean of {len(v)}" +
                   (f" (min {eng(min(v), 's', 5)}, max {eng(max(v), 's', 5)})" if len(v) > 1 else ""))
    out.append(f"thresholds: {a['signal']} {la:.5g}, {a['to']} {lb:.5g}")
    return out, [f"{lost} edges of {a['signal']} are not followed by an edge of {a['to']}"] if lost else []


def m_stats(a, x, y, p):
    import numpy as np
    p["num"].update(min=float(y.min()), max=float(y.max()), pp=float(np.ptp(y)), first=float(y[0]), last=float(y[-1]))
    if len(x) < 2:
        p["num"].update(avg=float(y[0]))
        return [f"single point: {y[0]:.8g}"], []
    T = x[-1] - x[0]
    avg = float(np.trapezoid(y, x) / T)
    ms = float(np.sum(np.diff(x) * (y[:-1] ** 2 + y[:-1] * y[1:] + y[1:] ** 2) / 3) / T)
    p["num"].update(avg=avg, rms=math.sqrt(ms))
    return [f"min {y.min():.6g} at {eng(float(x[y.argmin()]))}, max {y.max():.6g} at {eng(float(x[y.argmax()]))}, "
            f"peak-to-peak {np.ptp(y):.6g}",
            f"average {avg:.6g}, rms {math.sqrt(ms):.6g}, rms without the average "
            f"{math.sqrt(max(ms - avg * avg, 0)):.6g} (weighted by {p['xname']} spacing)",
            f"first {y[0]:.6g}, last {y[-1]:.6g}, {len(x)} points"], []


KINDS = {"ac": m_ac, "step": m_step, "osc": m_osc, "spectrum": m_spectrum, "noise": m_noise, "delay": m_delay,
         "stats": m_stats}


def t_measure_waveform(a):
    import numpy as np
    path = need_file(apath(a.get("file")), "waveform file")
    kind = str(a.get("kind") or "").lower()
    if kind not in KINDS:
        raise Fail(f"kind must be one of {', '.join(KINDS)}")
    plots = wave_plots(path, kind == "stats" and str(a.get("plot") or "").lower().startswith("op"))
    sig = a.get("signal") or ("onoise_spectrum" if kind == "noise" else None)
    if not sig:
        raise Fail("give signal. Available: " + "; ".join(
            f"[{i}] {p['name']}: {', '.join(list(p['data'])[:60])}" for i, p in enumerate(plots)))
    a = dict(a, signal=sig)
    p = pick_plot(plots, a.get("plot"), kind, sig)
    x = p["x"]
    data = p["data"]
    if kind == "ac" and not p["complex"]:
        # a table: signal is dB (with phase=) or real part (with imag=); ngspice wrdata writes re and im columns
        if a.get("phase"):
            y = 10 ** (eval_sig(sig, data, x) / 20) * np.exp(1j * np.radians(eval_sig(a["phase"], data, x)))
        else:
            im = a.get("imag") or ("col2" if sig.lower() == "col1" and "col2" in data else None)
            if not im:
                raise Fail("ac on a table needs phase=<column in degrees> (signal in dB) or imag=<column> (signal = "
                           f"real part). Columns: {', '.join(data)}. A .raw file needs neither.")
            y = eval_sig(sig, data, x) + 1j * eval_sig(im, data, x)
    else:
        y = eval_sig(sig, data, x)
    if a.get("ref"):
        y = y / eval_sig(a["ref"], data, x)
    if kind != "ac":
        y = np.real(y) if not np.iscomplexobj(y) or np.allclose(np.imag(y), 0) else np.abs(y)
    sel = np.isfinite(y)
    win = a.get("window")
    if win:
        w = [si(v) for v in (win if isinstance(win, (list, tuple)) else as_list(win))]
        if len(w) != 2 or None in w or not w[0] < w[1]:
            raise Fail("window must be [start, stop] in seconds (or Hz), start < stop")
        sel &= (x >= w[0]) & (x <= w[1])
    if sel.sum() < (1 if len(x) == 1 and kind == "stats" else 2):
        raise Fail(f"{int(sel.sum())} points in the window; the data runs from {x[0]:g} to {x[-1]:g}")
    if len(x) > 1 and np.any(np.diff(x[sel]) < 0):
        raise Fail(f"{p['xname']} is not increasing (several sweeps in one plot?): give window=[start, stop]")
    p = dict(p, sel=sel, num={})
    out, notes = KINDS[kind](a, x[sel], y[sel], p)
    sweeps = [i for i, q in enumerate(plots) if "[sweep " in q["name"]]
    if "[sweep " in p["name"] and a.get("plot") in (None, ""):
        notes.append(f"the file holds {len(sweeps)} sweeps, this is the last one: plot={sweeps[0]}..{sweeps[-1]} "
                     "selects another")
    head = f"{kind} of {sig}" + (f" / {a['ref']}" if a.get("ref") else "") + \
        f"   ({os.path.basename(path)}, plot '{p['name']}', {int(sel.sum())} points, " \
        f"{eng(float(x[sel][0]))} .. {eng(float(x[sel][-1]))})"
    return {"text": "\n".join([head] + ["  " + ln for ln in out] + [f"note: {n}" for n in notes]),
            "metrics": p["num"]}


# ---------------------------------------------------------------- Xyce

XYCE_INC = {
    "gf180": ".include $PDK_ROOT/{p}/libs.tech/xyce/design.xyce  and  "
             ".lib $PDK_ROOT/{p}/libs.tech/xyce/sm141064.xyce typical",
    "ihp": ".lib $PDK_ROOT/{p}/libs.tech/xyce/models/cornerMOSlv.lib mos_tt",
    "asap7": ".lib $PDK_ROOT/{p}/libs.tech/xyce/models/asap7.lib tt",
    "sky130": ".lib $PDK_ROOT/{p}/libs.tech/ngspice/sky130.lib.spice tt"}
XYCE_OUT = re.compile(r"\.(prn|csv|dat|raw|res|splot|m[tsafn]\d+)$|\.(FD|TD|HB|NOISE|SENS|HOMOTOPY|ES|PCE)\.|"
                      r"_noise\.dat$", re.I)


def xyce_messages(log, word):
    """Xyce wraps a message over several lines that start with a space: join them, without repeats."""
    out, cur = [], None
    for line in log.splitlines():
        if re.match(rf"(Netlist|Topology|Device|Application|User|Parsing|Simulation|Dev|IO|\w+) {word}\b", line, re.I):
            cur = [line.strip()]
            out.append(cur)
        elif cur is not None and line.startswith(" ") and line.strip():
            cur.append(line.strip())
        else:
            cur = None
    return list(dict.fromkeys(" ".join(m) for m in out))


def t_xyce_run(a):
    text = a.get("netlist_text")
    if text:
        path = apath(a.get("netlist") or "mcp_xyce.cir")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").write(text if text.endswith("\n") else text + "\n")
    else:
        path = need_file(apath(a.get("netlist")), "netlist")
    folder, base = os.path.split(path)
    src = open(path, errors="replace").read()
    if re.search(r"^\s*\.control\b", src, re.M | re.I):
        raise Fail("the netlist has a .control block, which Xyce does not understand (it reads the commands as "
                   "devices). Write the analyses as dot lines (.tran, .ac ..., .print, .measure)")
    fam, root = pdk_family(), os.environ.get("PDK_ROOT", "/foss/pdks")
    plugins = [apath(p) for p in as_list(a.get("plugins"))]
    if not plugins and fam == "ihp" and a.get("plugins") is None:
        # sg13cmos5l ships the models but not the plugins; those of sg13g2 are the same models
        d = f"{root}/ihp-sg13g2/libs.tech/xyce/plugins"
        plugins = [p for p in (f"{d}/Xyce_Plugin_PSP103_VA.so", f"{d}/Xyce_Plugin_r3_cmc.so") if os.path.isfile(p)]
    if len(plugins) > 2:
        raise Fail("Xyce 7.10 loads at most two plugins (it splits the -plugin list at the first comma only): "
                   f"{len(plugins)} given")
    for p in plugins:
        need_file(p, "Xyce plugin")
    has_print = re.search(r"^\s*\.print\b", src, re.M | re.I) is not None
    raw = os.path.join(folder, base + ".raw") if a.get("raw", not has_print) else None
    for f in os.listdir(folder):  # outputs of an earlier run would look like results of this one
        if f.startswith((base + ".", base + "_")) and XYCE_OUT.search(f):
            os.remove(os.path.join(folder, f))
    log = apath(a.get("log")) or os.path.join(folder, os.path.splitext(base)[0] + ".xyce.log")
    cmd = ["Xyce"] + (["-plugin", ",".join(plugins)] if plugins else []) + \
        (["-hspice-ext", "all"] if a.get("hspice") else []) + (["-r", raw] if raw else []) + [base]
    t0 = time.time()
    code, so, se = sh(cmd, timeout=int(a.get("timeout_s") or 600), cwd=folder, env={"OMP_NUM_THREADS": "1"})
    dt = time.time() - t0
    txt = so + "\n" + se
    open(log, "w").write(txt)
    errors = [e for e in xyce_messages(txt, "error") if not e.startswith("Simulation aborted")]
    warns = xyce_messages(txt, "warning")
    made = sorted(os.path.join(folder, f) for f in os.listdir(folder)
                  if f.startswith((base + ".", base + "_")) and XYCE_OUT.search(f))
    done = "Total Elapsed Run Time" in txt and code == 0
    meas, failed = [], []
    mfiles = [f for f in made if re.search(r"\.m[tsafn]\d+$", f)]
    mfiles.sort(key=lambda f: (f.rsplit(".", 1)[1][:2], int(re.search(r"\d+$", f).group())))
    for f in mfiles:
        step = f"step {re.search(r'[0-9]+$', f).group()}: " if len(mfiles) > 1 else ""
        for line in open(f, errors="replace"):
            m = re.match(r"\s*(\S+)\s*=\s*(\S+)", line)
            if m and m.group(2).upper() == "FAILED":
                failed.append(step + m.group(1))
            elif m:
                meas.append(f"{step}{m.group(1)} = {m.group(2)}")

    def stat(label):
        return sum(int(v) for v in re.findall(rf"{label}\s*(\d+)", txt))
    waves = [f for f in made if f not in mfiles]
    lost = len(re.findall(r"^\s+DC Step # \d+", txt, re.M))
    bad = not done or bool(errors) or lost > 0 or not (waves or meas or failed)
    head = "Xyce FAILED" if bad else "Xyce completed" + (f", {len(failed)} measurements FAILED" if failed else "")
    r = [f"{head}: exit {code}, {dt:.1f} s, {stat('Number Successful Steps Taken:')} steps, "
         f"{stat('Number Failed Steps Attempted:')} rejected steps, "
         f"{stat('Number Nonlinear Convergence Failures:')} convergence failures",
         f"netlist: {path}   PDK {pdk()[0]}   log: {log}" + (
             f"   plugins: {', '.join(os.path.basename(p)[12:-3] for p in plugins)}" if plugins else "")]
    if errors:
        r.append("errors:\n  " + "\n  ".join(e[:400] for e in errors[:15]))
        hint = " ".join(errors)
        if "MEASURE line" in hint:
            r.append("hint: Xyce measures take `trig v(out)=0.1 rise=1 targ v(out)=0.9 rise=1`; the HSPICE/ngspice "
                     "form `val=0.1` is an error")
        if re.search(r"valid model|not been defined|not found|could not find|open", hint, re.I) and fam in XYCE_INC:
            r.append("hint: model lines for this PDK (Xyce expands no $PDK_ROOT, write the full path): " +
                     XYCE_INC[fam].format(p=pdk()[0]).replace("$PDK_ROOT", root))
    elif lost:
        r.append(f"{lost} steps of the .dc sweep did not converge")
    elif not done:
        r.append("no error message: the solver gave up (no DC operating point, or the time step became too small). "
                 "Check supplies and floating nodes, add .ic or .nodeset, or compare with ngspice_run.")
    elif bad:
        r.append("Xyce wrote no output file: the netlist needs an analysis line and .print or .measure")
    if meas:
        r.append("measurements:\n  " + "\n  ".join(meas[:80]) + (f"\n  ... {len(meas) - 80} more in the .m* files"
                                                                 if len(meas) > 80 else ""))
    if failed:
        r.append("FAILED measurements (condition never met in the run): " + ", ".join(failed[:40]))
    if waves:
        r.append("waveforms (measure_waveform and plot data): " + "\n  ".join(waves[:20]))
    if warns:
        r.append(f"warnings: {len(warns)} different, first: {warns[0][:220]}")
    if bad and not errors:
        r.append("--- log tail ---\n" + tail(re.split(r"\n-{40,}\nMPI_ABORT", txt)[0], 25))
    return {"text": "\n".join(r), "is_error": bad}


# ---------------------------------------------------------------- Verilog-A

def osdi_info(path):
    """Interface of a compiled OSDI library, read from its descriptor table (same layout head in 0.3 to 0.5)."""
    import ctypes as C

    class Node(C.Structure):
        _fields_ = [("name", C.c_char_p), ("units", C.c_char_p), ("runits", C.c_char_p), ("off", C.c_uint32 * 4),
                    ("is_flow", C.c_bool)]

    class Par(C.Structure):
        _fields_ = [("name", C.POINTER(C.c_char_p)), ("num_alias", C.c_uint32), ("desc", C.c_char_p),
                    ("units", C.c_char_p), ("flags", C.c_uint32), ("len", C.c_uint32)]

    class Desc(C.Structure):
        _fields_ = [("name", C.c_char_p), ("num_nodes", C.c_uint32), ("num_terminals", C.c_uint32),
                    ("nodes", C.POINTER(Node)), ("num_jac", C.c_uint32), ("jac", C.c_void_p),
                    ("num_coll", C.c_uint32), ("coll", C.c_void_p), ("coll_off", C.c_uint32),
                    ("noise", C.c_void_p), ("num_noise", C.c_uint32), ("num_params", C.c_uint32),
                    ("num_inst", C.c_uint32), ("num_opvars", C.c_uint32), ("par", C.POINTER(Par))]
    lib = C.CDLL(path)
    ver = tuple(C.c_uint32.in_dll(lib, f"OSDI_VERSION_{k}").value for k in ("MAJOR", "MINOR"))
    if not (0, 3) <= ver <= (0, 5):
        return ver, []
    n = C.c_uint32.in_dll(lib, "OSDI_NUM_DESCRIPTORS").value
    if ver == (0, 3):
        descs = (Desc * n).in_dll(lib, "OSDI_DESCRIPTORS") if n == 1 else []
    else:
        size = C.c_uint32.in_dll(lib, "OSDI_DESCRIPTOR_SIZE").value
        base = C.addressof(C.c_char.in_dll(lib, "OSDI_DESCRIPTORS"))
        descs = [Desc.from_address(base + i * size) for i in range(n)]

    def s(b):
        return (b or b"").decode("utf-8", "replace")
    mods = []
    for d in descs:
        pars = []
        for i in range(d.num_params + d.num_opvars):
            p = d.par[i]
            pars.append({"name": s(p.name[0]), "desc": s(p.desc), "units": s(p.units),
                         "type": ("real", "integer", "string", "?")[p.flags & 3],
                         "kind": ("model", "instance", "opvar", "?")[p.flags >> 30]})
        mods.append({"name": s(d.name), "ports": [s(d.nodes[i].name) for i in range(d.num_terminals)],
                     "internal": d.num_nodes - d.num_terminals, "params": pars, "noise": d.num_noise})
    return ver, mods


def t_veriloga_compile(a):
    src = need_file(apath(a.get("file")), "Verilog-A file")
    out = apath(a.get("output")) or os.path.splitext(src)[0] + ".osdi"
    if not out.endswith(".osdi"):
        raise Fail("output must end in .osdi")
    exe = shutil.which("openvaf-r") or shutil.which("openvaf")
    if not exe:
        raise Fail("openvaf-r is not in this image")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if os.path.exists(out):
        os.remove(out)
    cmd = [exe, "-o", out]
    for d in as_list(a.get("include_dirs")):
        cmd += ["-I", apath(d)]
    for d in as_list(a.get("defines")):
        cmd += ["-D", d]
    t0 = time.time()
    code, so, se = sh(cmd + [src], timeout=int(a.get("timeout_s") or 600), cwd=os.path.dirname(src),
                      env={"NO_COLOR": "1", "TERM": "dumb"})
    msg = re.sub(r"\x1b\[[0-9;]*m", "", so + "\n" + se)
    diags = {"error": [], "warning": []}
    lines = msg.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"\s*(error|warning)(\[\w+\])?: (.*)", line)
        if not m or "could not compile" in line:
            continue
        loc, note = "", ""
        for nxt in lines[i + 1:i + 14]:
            if re.match(r"\s*(error|warning)(\[\w+\])?: ", nxt):
                break
            q = re.search(r"--> (\S+:\d+:\d+)", nxt)
            if q and not loc:
                loc = q.group(1)
            q = re.search(r"\^+\s+(\S.*)", nxt)
            if q and not note:
                note = q.group(1)
        diags[m.group(1)].append(f"{loc}: {m.group(3)}" + (f" ({note})" if note else ""))
    if code or not os.path.isfile(out):
        body = "\n  ".join(diags["error"][:30]) or tail(msg, 30)
        return {"text": f"OpenVAF FAILED (exit {code}) on {src}: {len(diags['error'])} errors\n  {body}",
                "is_error": True}
    r = [f"compiled {src} -> {out} ({os.path.getsize(out)} bytes, {time.time() - t0:.1f} s, "
         f"{len(diags['warning'])} warnings)"]
    r += ["  warning " + w for w in diags["warning"][:10]]
    text = open(src, errors="replace").read()
    ver, mods = osdi_info(out)
    if not mods:
        r.append(f"OSDI {ver[0]}.{ver[1]}: interface not read (unknown layout)")
    for m in mods:
        r.append(f"module {m['name']} ({', '.join(m['ports'])}): {m['internal']} internal nodes, {m['noise']} noise "
                 f"sources, OSDI {ver[0]}.{ver[1]}")
        for kind, title in (("instance", "instance parameters"), ("model", "model parameters"),
                            ("opvar", "operating-point outputs")):
            ps = [p for p in m["params"] if p["kind"] == kind and p["name"] != "$mfactor"]
            if not ps:
                continue
            show = []
            for p in ps[:60]:
                d = re.search(rf"\bparameter\s+\w+\s+{re.escape(p['name'])}\s*=\s*([^;,]*?)\s*"
                              r"(from\b|exclude\b|;|,)", text)
                unit = p["units"]
                show.append(p["name"] + (f"={d.group(1)}" if d and kind != "opvar" else "") +
                            (f" [{unit}]" if unit else "") + ("" if p["type"] == "real" else f" ({p['type']})"))
            r.append(f"  {title} ({len(ps)}): " + ", ".join(show) + (" ..." if len(ps) > 60 else ""))
    bad = False
    if a.get("load_test", True) and mods:
        m = mods[0]
        nodes = " ".join(f"n{i}" for i in range(len(m["ports"])))
        body = [f"nx1 {nodes} mcpmod", f".model mcpmod {m['name']}"] + \
            [f"r{i} n{i} {'0' if i else 'vt'} 1k" for i in range(len(m["ports"]))] + ["vt vt 0 0.1"]
        folder = tempfile.mkdtemp(prefix="iic_an_")
        try:
            log, _, _ = ngspice_deck("\n".join(body), [f"pre_osdi {out}", "op", f"write {folder}/op.raw"], folder, 120,
                                     "OSDI load test")
            conv = os.path.isfile(f"{folder}/op.raw")
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        broken = re.search(r"unknown model type|unable to find definition|could not find a valid|error opening|"
                           r"osdi.*(error|fail|supports)|cannot open", log, re.I)
        if broken or not conv:
            bad = broken is not None
            r.append(("ngspice does NOT load it" if bad else "ngspice loads it, but finds no operating point with all "
                      "default parameters (normal for models that need a parameter set)") +
                     f":\n  {ng_errors(log, 6)}")
        else:
            r.append("ngspice load test: OK (operating point with default parameters, all ports through 1k)")
        r.append(f"use in ngspice: `pre_osdi {out}` in a .control block (or `osdi` in .spiceinit), then\n"
                 f"  .model mymod {m['name']} <model parameters>\n  N1 {' '.join(m['ports'])} mymod <instance "
                 "parameters>")
    return {"text": "\n".join(r), "is_error": bad}


TOOLS = {"op_report": t_op_report, "gmid_lookup": t_gmid_lookup, "measure_waveform": t_measure_waveform,
         "xyce_run": t_xyce_run, "veriloga_compile": t_veriloga_compile}
