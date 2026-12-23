"""
Layout tools of the IIC-OSIC MCP server: KLayout LVS with the decks of the PDKs, layout XOR, the gdscheck
pre-check, KPEX parasitic extraction, export of an analog block as a LibreLane macro, the cvc_rv circuit
validity check and dummy metal fill. Every tool deletes its old outputs first and gives a verdict only from a
result file that the run itself wrote.
"""
import glob
import json
import os
import re
import shutil
import tempfile
import time

from eda_helper import (Fail, apath, as_list, lyp_file, lyp_names, magic_load_tcl, need_file, open_layout,
                        parse_lyrdb, pdk, pdk_family, run_magic, sh, spice_num, tail)


def run_group(cmd, timeout, cwd=None, env=None):
    """sh() for programs that start children: `timeout` signals the whole process group, while the kill of
    subprocess.run would leave a klayout started by run_lvs.py or kpex running."""
    code, so, se = sh(["timeout", "-k", "5", str(int(timeout))] + cmd, timeout=int(timeout) + 20, cwd=cwd, env=env)
    if code in (124, 137):
        raise Fail(f"timed out after {timeout} s: {' '.join(cmd)[:300]}\n{tail(so + se, 8)}"
                   "\nPass a larger timeout_s, or background=true to run it as a job.")
    return code, so, se


def clean_dir(path):
    """Fresh result folder: a report left from an earlier run must never be read as the result of this one."""
    marker = os.path.join(path, ".iic_mcp_run")
    if os.path.isdir(path) and os.listdir(path) and not os.path.isfile(marker):
        raise Fail(f"{path} exists and was not made by this tool: pass another run_dir (it is emptied on each run)")
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path)
    open(marker, "w").close()
    return path


def subckts(path):
    """{lower-case name: (name, [ports])} of a SPICE/CDL netlist."""
    text = re.sub(r"\r?\n\+", " ", open(path, errors="replace").read())
    return {m.group(1).lower(): (m.group(1), [p for p in m.group(2).split() if "=" not in p])
            for m in re.finditer(r"^[ \t]*\.subckt[ \t]+(\S+)([^\n]*)$", text, re.M | re.I)}


def gds_input(a, key="layout"):
    """Layout argument as a GDS/OASIS path (a .mag is written to a temporary GDS), the layout and its cell."""
    path, ly, c = open_layout({"layout": a.get(key), "cell": a.get("cell")})
    return path, ly, c


# ---------------------------------------------------------------- KLayout LVS

# (model, card letter, parameters the comparison knows) of the IHP devices; the deck silently drops a circuit that
# writes them as X calls, which is how the simulation netlists and the PDK's own cell library do it
IHP_CARDS = ((r"sg13_[lh]v_(rf_)?[np]mos|rf[np]mos(hv)?", "M", ("w", "l", "ng", "m", "rfmode")),
             (r"cap_(cmim|cmomi|cmomf|rfcmim)|rfcmim", "C", ("w", "l", "wfeed", "m")),
             (r"rsil|rppd|rhigh", "R", ("w", "l", "b", "m")), (r"[dp]{1,2}antenna", "D", ("w", "l", "m")))


def ihp_device_cards(net, out):
    """Copy of the netlist with X calls of IHP devices as M, C, R and D cards -> (path, number rewritten)."""
    text = re.sub(r"\r?\n[ \t]*\+", " ", open(net, errors="replace").read())
    own, lines, n, other = subckts(net), [], 0, set()
    for line in text.splitlines():
        t = line.split()
        if t and t[0][0] in "xX":
            pos = [x for x in t if "=" not in x]
            model = pos[-1]
            card = next((c for c in IHP_CARDS if re.fullmatch(c[0], model, re.I)), None)
            if model.lower() in own:
                pass
            elif card:
                par = re.findall(r"(\w+)\s*=\s*(\S+)", line)
                line = " ".join([card[1] + t[0], *pos[1:]] + [f"{k}={v}" for k, v in par if k.lower() in card[2]])
                n += 1
            elif re.match(r"npn13|pnpmpa|diodev|nmoscl|schottky|moscap|sg13_svar|[np]tap1|inductor", model, re.I):
                other.add(model)
        lines.append(line)
    if other:
        raise Fail(f"{net} calls {', '.join(sorted(other))} as X subcircuits (a simulation netlist); the IHP LVS deck needs "
                   "Q, D, C, R and L cards for them. Netlist the schematic with xschem_netlist lvs=true.")
    if n:
        with open(out, "w") as f:
            f.write("\n".join(lines) + "\n")
    return (out if n else net), n


def lvs_command(a, gds, cell, net, rundir, db):
    """Deck and switches per PDK, the same ones sak-lvs.sh of the image uses."""
    name, path = pdk()
    fam = pdk_family(name)
    opts = {k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in (a.get("options") or {}).items()}
    kl = os.path.join(path, "libs.tech", "klayout")
    ext = os.path.join(rundir, f"{cell}_extracted.cir")
    src = open(net, errors="replace").read()
    if fam == "ihp":
        cmd = ["python3", os.path.join(kl, "tech", "lvs", "run_lvs.py"), f"--layout={gds}", f"--netlist={net}",
               f"--topcell={cell}", f"--run_dir={rundir}", "--run_mode=deep"]
        if not a.get("check_taps"):
            cmd.append("--disable_tap_extraction")
        return cmd + [f"--{k}" if v in ("true", "") else f"--{k}={v}" for k, v in opts.items()]
    base = {"input": gds, "schematic": net, "report": db, "target_netlist": ext}
    if fam == "sky130":
        deck = os.path.join(kl, "lvs", "sky130.lvs")
        # xschem writes devices as X calls with W and L as plain numbers in um: without both switches nothing matches
        dims = [spice_num(v) for v in re.findall(r"\bl\s*=\s*([\d.][\w.+-]*)", src, re.I)]
        base.update(top_cell=cell, run_mode="deep", convert_subckts="true",
                    scale="true" if not dims or max(dims) > 1e-3 else "false")
    elif fam == "gf180":
        deck = os.path.join(kl, "tech", "lvs", "gf180mcu.lvs")
        stack = {"A": ("30K", "A", "3LM"), "B": ("11K", "B", "4LM"), "C": ("9K", "B", "5LM")}.get(name[-1:].upper(),
                                                                                                ("11K", "B", "5LM"))
        # check_ports needs a labelled net for every port, which the substrate of an untapped cell never has
        if re.search(r"^\s*X.*\s([np]fet_|cap_|[np]polyf|pnp_|npn_|diode_|rm\d|tm\d)", src, re.M | re.I):
            conv = os.path.join(os.path.dirname(deck), "gf180_xschem_klayout_spice_convert.py")
            base["schematic"] = os.path.join(rundir, f"{cell}_translated.spice")  # X calls to M/C/R cards
            code, so, se = sh(["python3", conv, net, "-o", base["schematic"]], timeout=120)
            if code != 0:
                raise Fail(f"{conv} could not translate {net} (use absolute .include paths):\n{tail(so + se, 6)}")
        base.update(topcell=cell, run_mode="deep", metal_top=stack[0], mim_option=stack[1], metal_level=stack[2],
                    poly_res="1k", mim_cap="2", spice_net_names="true", spice_comments="false", check_ports="false")
    elif fam in ("ics55", "asap7"):
        deck = os.path.join(kl, "lvs", f"{fam}.lvs")
        base.update(topcell=cell)
        if fam == "ics55":
            base["run_mode"] = "deep"
    else:
        raise Fail(f"no KLayout LVS deck known for PDK {name}")
    base.update(opts)
    defs = [x for k, v in base.items() for x in ("-rd", f"{k}={v}")]
    return ["klayout", "-b", "-r", need_file(deck, "LVS deck")] + defs


def attr(obj, *names):
    """First non-empty value of the attributes: some are methods and some properties in klayout.db."""
    for n in names:
        v = getattr(obj, n, None)
        v = v() if callable(v) else v
        if v not in (None, ""):
            return v
    return ""


def in_child(fn, *args):
    """Run fn in a forked child that ends without teardown and return its JSON-able result. KLayout 0.30.14
    aborts (malloc_consolidate, exit 134) when a LayoutVsSchematic is freed after its xref was read."""
    rfd, wfd = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            res = {"ok": fn(*args)}
        except BaseException as ex:
            res = {"error": f"{type(ex).__name__}: {ex}"}
        with os.fdopen(wfd, "w") as f:
            f.write(json.dumps(res))
        os._exit(0)
    os.close(wfd)
    with os.fdopen(rfd) as f:
        data = f.read()
    os.waitpid(pid, 0)
    res = json.loads(data) if data else {"error": "the reader process crashed"}
    if "ok" not in res:
        raise Fail(f"cannot read {args[0]}: {res['error']}")
    return res["ok"]


def read_lvsdb(path, um):
    """Circuit pairs of an .lvsdb with everything that does not match; um = micrometers per length unit in it."""
    import klayout.db as db
    lvs = read_lvsdb.keep = db.LayoutVsSchematic()  # referenced until the process ends, see in_child
    lvs.read(path)
    xref = lvs.xref()
    ref = db.NetlistCrossReference
    ok = (ref.Match, ref.MatchWithWarning)
    pairs = list(xref.each_circuit_pair()) if xref else []
    out = []
    for p in pairs:
        lay, sch = p.first(), p.second()
        d = {"layout": lay.name if lay else None, "schematic": sch.name if sch else None, "ok": p.status() in ok,
             "warn": p.status() == ref.MatchWithWarning, "skipped": p.status() == ref.Skipped, "bad": {}, "ports": []}
        for kind, each in (("net", xref.each_net_pair), ("device", xref.each_device_pair), ("pin", xref.each_pin_pair),
                           ("subcircuit", xref.each_subcircuit_pair)):
            rows = d["bad"][kind] = []
            for q in list(each(p)):
                # a device pair whose W, L or model differ is only a "match with warning"
                if q.status() == ref.Match or (kind != "device" and q.status() in ok):
                    if kind == "net" and q.first() and q.second() and q.second().pin_count() > 0:
                        d["ports"].append([attr(q.first(), "name"), attr(q.second(), "name")])
                    continue
                rows.append(pair_text(kind, q.first(), q.second(), um))
        d["classes"] = [sorted({q.device_class().name.upper() for q in list(c.each_device())}) if c else []
                        for c in (lay, sch)]
        out.append(d)
    # counted last: iterating each_net() makes later net_for_terminal() calls of KLayout 0.30.14 return None
    for d, p in zip(out, pairs):
        for side, c in (("layout", p.first()), ("schematic", p.second())):
            d[side + "_n"] = None if c is None else [len(list(f())) for f in (c.each_device, c.each_net, c.each_pin,
                                                                              c.each_subcircuit)]
    return out


def dev_text(dev, um):
    cls = dev.device_class()
    pars = {}
    for pd in cls.parameter_definitions():
        if pd.is_primary:
            pars[pd.name] = dev.parameter(pd.id()) * {"W": um, "L": um, "P": um, "A": um * um}.get(pd.name, 1.0)
    terms = []
    for td in cls.terminal_definitions():
        n = dev.net_for_terminal(td.id())
        terms.append(f"{td.name}={attr(n, 'expanded_name') if n else '?'}")
    return cls.name, attr(dev, "expanded_name"), pars, " ".join(terms)


def pair_text(kind, lay, sch, um):
    if kind == "device":
        t = []
        if lay is not None and sch is not None:
            (c1, _, p1, _), (c2, _, p2, _) = dev_text(lay, um), dev_text(sch, um)
            t += [f"model {c1} != {c2}"] if c1.upper() != c2.upper() else []
            t += [f"{k} {v:.4g} != {p2[k]:.4g}" for k, v in p1.items() if k in p2 and abs(v - p2[k]) > 1e-3 * abs(v)]
            t = [", ".join(t) + " (layout != schematic)"] if t else []
        for side, d in (("layout", lay), ("schematic", sch)):
            if d is None:
                t.append(f"{side}: none")
            else:
                cls, nm, pars, terms = dev_text(d, um)
                t.append(f"{side}: {cls} {nm} " + " ".join(f"{k}={v:.4g}" for k, v in pars.items()) + f" [{terms}]")
        return "; ".join(t)
    names = []
    for side, o in (("layout", lay), ("schematic", sch)):
        if o is None:
            names.append(f"{side}: none")
        elif kind == "net":
            ndev = sum(1 for _ in o.each_terminal())
            names.append(f"{side}: {attr(o, 'expanded_name')} ({ndev} device terminals)")
        elif kind == "subcircuit":
            names.append(f"{side}: {o.circuit_ref().name} {attr(o, 'expanded_name')}")
        else:
            names.append(f"{side}: {attr(o, 'expanded_name', 'name')}")
    return " / ".join(names)


def t_klayout_lvs(a):
    gds, ly, c = gds_input(a)
    net = need_file(apath(a.get("schematic")), "schematic netlist")
    if net.lower().endswith(".sch"):
        raise Fail("schematic must be a netlist: run xschem_netlist with lvs=true first and pass its output")
    subs = subckts(net)
    cell = c.name
    if not a.get("cell") and cell.lower() not in subs:
        hits = [t.name for t in ly.top_cells() if t.name.lower() in subs]
        cell = hits[0] if len(hits) == 1 else cell
    sc = a.get("schematic_cell") or cell
    if sc.lower() not in subs:
        have = ", ".join(v[0] for v in list(subs.values())[:20]) or "none"
        raise Fail(f"the netlist has no .subckt {sc} (it has: {have}).\nPass schematic_cell=<name>; "
                   "from xschem, netlist with lvs=true so the top level becomes a .subckt.")
    base = os.path.dirname(apath(a.get("layout")))
    rundir = clean_dir(apath(a.get("run_dir")) or os.path.join(base, f"lvs_klayout_{cell}"))
    if sc.lower() != cell.lower():  # the decks compare circuits of the same name only
        text = re.sub(rf"^(\s*\.subckt\s+){re.escape(sc)}(?=\s)", rf"\g<1>{cell}", open(net, errors="replace").read(),
                      flags=re.M | re.I)
        net = os.path.join(rundir, f"{cell}_schematic{os.path.splitext(net)[1]}")
        open(net, "w").write(text)
    ncards = 0
    if pdk_family() == "ihp":
        net, ncards = ihp_device_cards(net, os.path.join(rundir, f"{cell}_cards.spice"))
    db = os.path.join(rundir, f"{cell}.lvsdb")
    cmd = lvs_command(a, gds, cell, net, rundir, db)
    t0 = time.time()
    code, so, se = run_group(cmd, int(a.get("timeout_s") or 1200), cwd=rundir)
    log = os.path.join(rundir, "klayout_lvs.log")
    out = so + "\n" + se
    open(log, "w").write(out)
    dbs = [f for f in glob.glob(os.path.join(rundir, "**", "*.lvsdb"), recursive=True)]
    if not dbs:
        raise Fail(f"KLayout LVS wrote no .lvsdb (exit {code}): the comparison did not run. log: {log}\n"
                   + tail(out, 25))
    scaled = any(c.startswith("scale=true") for c in cmd)  # the sky130 deck then multiplies lengths by 1e6
    pairs = in_child(read_lvsdb, dbs[0], 1e-6 if scaled else 1.0)
    top = next((p for p in pairs if (p["layout"] or "").lower() == cell.lower()), None)
    said = "Congratulations! Netlists match" in out
    if top is None or top["layout_n"] is None or top["schematic_n"] is None:
        verdict, why = "MISMATCH", "the top cell was not compared: one side has no circuit " + cell
        top = top or {"layout_n": None, "schematic_n": None, "ports": [], "classes": [[], []]}
    elif not all(p["ok"] or p["skipped"] for p in pairs) or not top["ok"]:
        verdict, why = "MISMATCH", ""
    elif not said:
        verdict, why = "MISMATCH", "the deck did not report a match although the .lvsdb has no mismatch: read the log"
    elif not sum((p["layout_n"] or (0,))[0] + (p["layout_n"] or (0, 0, 0, 0))[3] for p in pairs):
        verdict, why = "ERROR", "no device was extracted on either side: nothing was compared"
    else:
        verdict, why = "MATCH", ""
    # the comparer uses names as hints only: two exchanged labels on symmetric nets still give a topological match
    auto = re.compile(r"^$|^\$|^(SUB|sky130_gnd|SUBSTRATE)$", re.I)  # names given by KLayout or by the deck
    swapped = [(x, y) for x, y in top["ports"] if x.upper() != y.upper() and not auto.match(x)]
    nolabel = [y for x, y in top["ports"] if x.upper() != y.upper() and auto.match(x)]
    if verdict == "MATCH" and swapped:
        verdict, why = "MISMATCH", "the devices and nets match, but port labels are on the wrong nets"
    r = [f"KLayout LVS: {verdict}" + (f" ({why})" if why else "")
         + f"  cell {cell}  [PDK {pdk()[0]}], {time.time() - t0:.0f} s"]
    for side in ("layout", "schematic"):
        n = top[side + "_n"]
        r.append(f"  {side}: " + ("circuit missing" if n is None else
                                  f"{n[0]} devices, {n[1]} nets, {n[2]} pins, {n[3]} subcircuits")
                 + " (after simplify)")
    lim = int(a.get("max_items") or 12)
    for p in pairs:
        if p["ok"]:
            if p["warn"]:
                r.append(f"circuit {p['layout']}: match with warnings (ambiguous, symmetric nets were guessed)")
            continue
        r.append(f"circuit {p['layout'] or '(none)'} vs {p['schematic'] or '(none)'}: "
                 + ("skipped, a subcircuit below it does not match" if p["skipped"] else "does not match"))
        for kind, rows in p["bad"].items():
            if rows:
                r.append(f"  {kind}s that do not match ({len(rows)}):")
                r += ["    " + x for x in rows[:lim]] + ([f"    ... {len(rows) - lim} more"] if len(rows) > lim else [])
    foreign = [x for x in top["classes"][1] if x not in top["classes"][0]]
    if verdict == "MISMATCH" and top["classes"][0] and foreign:
        r.append(f"device models only in the schematic: {', '.join(foreign[:8])}; the layout has: "
                 f"{', '.join(top['classes'][0][:8])}")
    if swapped:
        r.append("ports with exchanged or wrong labels (layout label -> schematic port): "
                 + ", ".join(f"{x} -> {y}" for x, y in swapped))
    if nolabel:
        r.append("schematic ports without a label in the layout (matched by connectivity only): " + ", ".join(nolabel))
    errs = [l.strip() for l in out.splitlines() if re.search(r"\bERROR\b|^Error|Exception", l)
            and not re.search(r"don't match|Key errors", l)]
    if errs:
        r.append("tool errors:\n  " + "\n  ".join(e[:240] for e in errs[:10]))
    if ncards:
        r.append(f"{ncards} device(s) written as X calls were compared as M/C/R/D cards: {net}")
    r.append(f"schematic: {net}  extracted: "
             + (next(iter(sorted(glob.glob(os.path.join(rundir, '*.cir')))), "(not written)")))
    r.append(f"lvsdb: {dbs[0]}   log: {log}")
    return {"text": "\n".join(r), "is_error": verdict != "MATCH"}


# ---------------------------------------------------------------- layout XOR

def t_gds_diff(a):
    import klayout.db as db
    _, la, ca = open_layout({"layout": a.get("layout_a"), "cell": a.get("cell")})
    _, lb, cb = open_layout({"layout": a.get("layout_b"), "cell": a.get("cell_b") or a.get("cell")})
    if abs(la.dbu - lb.dbu) > 1e-9:
        raise Fail(f"the layouts have different database units ({la.dbu} and {lb.dbu} um): "
                   "they cannot be compared as is")
    tol = float(a.get("tolerance_um") or 0)
    names = lyp_names(lyp_file())
    want = as_list(a.get("layers"))
    la_i = {(i.layer, i.datatype): li for li in la.layer_indexes() for i in [la.get_info(li)]}
    lb_i = {(i.layer, i.datatype): li for li in lb.layer_indexes() for i in [lb.get_info(li)]}
    keys = sorted(set(la_i) | set(lb_i))
    if want:
        keys = [k for k in keys if f"{k[0]}/{k[1]}" in want or names.get(k, "") in want or
                re.split(r"[. ]", names.get(k, ""))[0] in want]
        if not keys:
            raise Fail(f"no such layer in either layout: {', '.join(want)} (give layer/datatype, for example 68/20)")
    out = db.Layout()
    out.dbu = la.dbu
    top = out.create_cell("XOR")
    rows, texts, same, shapes = [], [], 0, 0
    lim = int(a.get("max_boxes", 3))
    for k in keys:
        ra = db.Region(ca.begin_shapes_rec(la_i[k])) if k in la_i else db.Region()
        rb = db.Region(cb.begin_shapes_rec(lb_i[k])) if k in lb_i else db.Region()
        shapes += ra.count() + rb.count()
        only_a, only_b = (ra - rb).merged(), (rb - ra).merged()
        if tol > 0:  # opening: slivers narrower than the tolerance disappear
            d = max(1, int(round(tol / la.dbu / 2)))
            only_a, only_b = only_a.sized(-d).sized(d), only_b.sized(-d).sized(d)
        ta = labels(ca, la_i.get(k), db)
        tb = labels(cb, lb_i.get(k), db)
        if ta != tb:
            texts.append((k, sorted(ta - tb), sorted(tb - ta)))
        if only_a.is_empty() and only_b.is_empty():
            same += 1
            continue
        top.shapes(out.layer(k[0], k[1])).insert(only_a)
        top.shapes(out.layer(k[0], k[1] + 1000)).insert(only_b)
        rows.append((k, only_a, only_b))
    if not shapes and not texts:
        raise Fail(f"both cells are empty on the compared layers ({ca.name}, {cb.name}): nothing was compared")
    cells_a, cells_b = ({ly.cell(i).name for i in list(c.called_cells())} for ly, c in ((la, ca), (lb, cb)))
    ident = not rows and not texts
    r = [f"layout XOR: {'IDENTICAL' if ident else 'DIFFERENT'}: "
         + (f"{len(rows)} of {len(keys)} layers differ" if rows else f"geometry equal on all {len(keys)} layers")
         + (f", labels differ on {len(texts)} layer(s)" if texts else "")
         + (f" (differences narrower than {tol:g} um ignored)" if tol else ""),
         f"A: {apath(a.get('layout_a'))} cell {ca.name}, {ca.dbbox().width():.3f} x {ca.dbbox().height():.3f} um",
         f"B: {apath(a.get('layout_b'))} cell {cb.name}, {cb.dbbox().width():.3f} x {cb.dbbox().height():.3f} um"]
    dbu2 = la.dbu ** 2
    rows.sort(key=lambda t: -(t[1].area() + t[2].area()))
    for k, oa, ob in rows[:int(a.get("max_layers") or 40)]:
        r.append(f"  {k[0]}/{k[1]} {names.get(k, '').split(' - ')[0]}: only in A {oa.count()} shapes, "
                 f"{oa.area() * dbu2:.4f} um^2; only in B {ob.count()} shapes, {ob.area() * dbu2:.4f} um^2")
        for side, reg in (("A", oa), ("B", ob)):
            for p in sorted(reg.each(), key=lambda p: -p.area())[:lim]:
                b = p.bbox().to_dtype(la.dbu)
                r.append(f"        only in {side}: ({b.left:.3f} {b.bottom:.3f} {b.right:.3f} {b.top:.3f}) um")
    for k, oa, ob in texts[:20]:
        r.append(f"  {k[0]}/{k[1]} {names.get(k, '').split(' - ')[0]} labels: only in A {', '.join(oa[:6]) or '-'}; "
                 f"only in B {', '.join(ob[:6]) or '-'}")
    for side, s in (("A", cells_a - cells_b), ("B", cells_b - cells_a)):
        if s:
            r.append(f"cells only in {side} ({len(s)}): " + ", ".join(sorted(s)[:30]))
    if rows and a.get("output"):
        dst = apath(a["output"])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        out.write(dst)
        r.append(f"differences written to {dst} (only-in-A on the original layers, only-in-B on datatype + 1000)")
    return {"text": "\n".join(r), "is_error": False}


def labels(cell, li, db):
    if li is None:
        return set()
    out, it, dbu = set(), cell.begin_shapes_rec(li), cell.layout().dbu
    while not it.at_end():
        if it.shape().is_text():
            t = it.shape().text.transformed(it.trans())
            out.add(f"{t.string}@({t.x * dbu:.3f},{t.y * dbu:.3f})")
        it.next()
    return out


# ---------------------------------------------------------------- gdscheck

GDSCHECK_PROCESS = {"ics55": "icsprout55"}
GDSCHECK_SUITE = {"asap7": "main", "ics55": "block"}


def t_gdscheck_drc(a):
    name = pdk()[0]
    proc = GDSCHECK_PROCESS.get(name, name)
    code, so, se = sh(["gdscheck", "list-suites", "-p", proc], timeout=60)
    suites = {l.split()[0]: l.split("-", 1)[-1].strip() for l in so.splitlines() if " - " in l}
    if code != 0 or not suites:
        have = [l.split()[0] for l in sh(["gdscheck", "list-processes"], timeout=60)[1].splitlines() if l.split()]
        raise Fail(f"gdscheck has no deck for PDK {name} (it has: {', '.join(have)}). Use magic_drc and klayout_drc.")
    gds, ly, c = gds_input(a)
    decks = as_list(a.get("decks"))
    suite = a.get("suite") or GDSCHECK_SUITE.get(proc if proc == "asap7" else name, "core")
    if not decks and suite not in suites:
        raise Fail(f"no suite {suite} for {name}; suites: " + "; ".join(f"{k} ({v})" for k, v in suites.items()))
    base = os.path.dirname(apath(a.get("layout")))
    rundir = clean_dir(apath(a.get("run_dir")) or os.path.join(base, f"drc_gdscheck_{c.name}"))
    rep, log = os.path.join(rundir, f"{c.name}.lyrdb"), os.path.join(rundir, "gdscheck.log")
    cmd = ["gdscheck", "run", "-i", gds, "-p", proc, "-t", c.name, "-r", rep,
           "--threads", str(a.get("threads") or 0)] + (["-d", ",".join(decks)] if decks else ["-s", suite])
    t0 = time.time()
    code, so, se = run_group(cmd, int(a.get("timeout_s") or 900), cwd=rundir)
    out = so + "\n" + se
    open(log, "w").write(out)
    checked = len(re.findall(r"^\[[^\]]+\] Checking ", out, re.M))
    # 0 clean, 2 violations, 3 rules skipped for lack of memory, 1 failed
    if code not in (0, 2, 3) or not os.path.isfile(rep) or not checked:
        raise Fail(f"gdscheck did not check anything (exit {code}, {checked} rules run). log: {log}\n"
                   + "\n".join(l for l in tail(out, 40).splitlines() if "Checking" not in l))
    items, samples, descr = parse_lyrdb([rep], int(a.get("max_boxes") or 3))
    waived = waived_items(rep)
    total = sum(items.values()) - sum(waived.values())
    if (code == 2) != (total > 0) and code != 3:
        raise Fail(f"gdscheck exit code {code} contradicts its report ({total} violations): see {log} and {rep}")
    empty = c.bbox().empty()
    verdict = "ERROR: the cell is empty" if empty else f"{total} violation(s)" + (" so far: INCOMPLETE, rules were "
              "skipped for lack of memory" if code == 3 else " (clean)" if not total else "")
    what = "decks " + ",".join(decks) if decks else "suite " + suite
    r = [f"gdscheck pre-check of {c.name}: {verdict}  [PDK {name}, {what}"
         f", {checked} rule checks, {time.time() - t0:.1f} s]"]
    for cat, n in sorted(items.items(), key=lambda t: -t[1])[:int(a.get("max_rules") or 40)]:
        d = descr.get(cat, "")
        w = waived.get(cat, 0)
        r.append(f"{n - w:6d}  {cat}" + (f" (+{w} waived by the PDK)" if w else "")
                 + (f"  - {d[:140]}" if d and d != cat else ""))
        r += [f"          {s}" for s in samples.get(cat, [])]
    if not decks:
        r.append(f"suite {suite}: {suites[suite]}. Other suites: "
                 + "; ".join(f"{k} ({v})" for k, v in suites.items() if k != suite))
    r.append("This is a fast pre-check with re-implemented rules, NOT the sign-off deck: finish with klayout_drc "
             "(and magic_drc). A width violation counts per edge here, per edge pair in KLayout.")
    r.append(f"report: {rep}   log: {log}")
    return {"text": "\n".join(r), "is_error": empty or code == 3}


def waived_items(rep):
    import xml.etree.ElementTree as ET
    out = {}
    for it in ET.parse(rep).getroot().iter("item"):
        if "waived" in (it.findtext("tags") or ""):
            cat = (it.findtext("category") or "").strip("'")
            out[cat] = out.get(cat, 0) + 1
    return out


# ---------------------------------------------------------------- KPEX

KPEX_SUBSTRATE = {"sky130": "sky130_gnd", "gf180": "SUB"}


def tie_substrate(path, cell, sub, net):
    """Merge the substrate port kpex adds into a port net, so the netlist has the ports of the schematic."""
    out, dropped = [], 0
    for line in re.sub(r"\n\+", " ", open(path, errors="replace").read()).splitlines():
        p = line.split()
        if not p or line.startswith("*") or sub not in p[1:]:
            out.append(line)
        elif p[0].lower() == ".subckt":
            out.append(" ".join(t for t in p if t != sub))
        else:
            p = [p[0]] + [net if t == sub else t for t in p[1:]]
            if p[0][0] in "CcRr" and p[1] == p[2]:
                dropped += 1
            else:
                out.append(" ".join(p))
    dst = os.path.join(os.path.dirname(path), f"{cell}_pex.spice")
    open(dst, "w").write("\n".join(out) + "\n")
    return dst, dropped


def net_caps(path, grounds):
    """Per-net C from a PEX netlist. The sub-nodes of RC mode (net.$12.metal1, net.P0.nSD) count for their net."""
    def base(n):
        return re.sub(r"(\.(\$\d+|P\d+)\.\w+|\.[nt]\d+)$", "", n)
    tot, gnd, cc, terms, nr, nc, ndev = {}, {}, {}, {}, 0, 0, 0
    for line in re.sub(r"\n\+", " ", open(path, errors="replace").read()).splitlines():
        p = line.split()
        if len(p) < 4 or p[0][0] in "*.":
            continue
        k = p[0][0].upper()
        if k == "R" and re.match(r"^[\d.]", p[3]):
            nr += 1
        elif k == "C" and re.match(r"^[\d.]", p[3]):
            v, x, y = spice_num(p[3]), base(p[1]), base(p[2])
            nc += 1
            if x == y:
                continue
            for n, o in ((x, y), (y, x)):
                tot[n] = tot.get(n, 0) + v
                if o.lower() in grounds:
                    gnd[n] = gnd.get(n, 0) + v
            key = (min(x, y), max(x, y))
            cc[key] = cc.get(key, 0) + v
        elif k in "XMQD":
            ndev += 1
            nodes = [t for t in p[1:] if "=" not in t][:-1]
            for i, n in enumerate(nodes[:4]):
                if k in "XM" and i < 3 and len(nodes) == 4:
                    terms.setdefault(base(n), []).append(f"{p[0].lstrip('Xx')}.{'DGS'[i]}")
    return tot, gnd, cc, terms, nr, nc, ndev


def t_kpex_extract(a):
    name = pdk()[0]
    if name not in ("sky130A", "gf180mcuD", "ihp-sg13g2", "ihp-sg13cmos5l"):
        raise Fail(f"kpex supports sky130A, gf180mcuD, ihp-sg13g2 and ihp-sg13cmos5l, not {name}")
    engines = {"2.5d": "--2.5D", "magic": "--magic", "fastercap": "--fastercap"}
    eng = str(a.get("engine") or "2.5D").lower()
    if eng not in engines:
        raise Fail("engine must be 2.5D (fast, default), magic or fastercap (3D field solver, small cells only)")
    mode = (a.get("mode") or "CC").upper()
    if mode not in ("C", "CC", "RC", "R"):
        raise Fail("mode must be CC (coupled C, default), C (all C to ground), RC or R")
    if mode != "CC" and eng == "fastercap" or mode == "C" and eng == "magic":
        raise Fail(f"mode {mode} is not available with the {eng} engine")
    gds, ly, c = gds_input(a)
    base = os.path.dirname(apath(a.get("layout")))
    rundir = clean_dir(apath(a.get("run_dir")) or os.path.join(base, f"kpex_{c.name}_{eng.replace('.', '')}"))
    cmd = ["kpex", "extract", "--pdk", name, "--gds", gds, "--cell", c.name, engines[eng], "--threads",
           str(a.get("threads") or 4), "--out-dir", rundir, "--log-level", "info", "--blackbox",
           "no" if a.get("blackbox") is False else "yes"]  # MIM/MOM caps stay devices with their SPICE model
    if a.get("schematic"):
        cmd += ["--schematic", need_file(apath(a["schematic"]), "schematic netlist"), "--check", "yes"]
    cmd += ["--magic-mode" if eng == "magic" else "--mode", mode] if eng != "fastercap" else []
    t0 = time.time()
    code, so, se = run_group(cmd, int(a.get("timeout_s") or 900), cwd=rundir)
    log = os.path.join(rundir, "kpex_stdout.log")
    open(log, "w").write(so + "\n" + se)
    js = glob.glob(os.path.join(rundir, "*", "kpex_result.json"))
    res = json.load(open(js[0])) if js else {}
    nets = [f["path"] for f in res.get("files", []) if f["kind"] == "netlist" and os.path.isfile(f["path"])]
    problems = res.get("check_problems") or []
    if not nets or (code != 0 and not problems):
        raise Fail(f"kpex failed (exit {code}, stage {res.get('stage', '?')}): "
                   + "; ".join(res.get("errors") or [])[:900]
                   + f"\nlog: {log}" + ("" if res else "\n" + tail(so + se, 12)))
    net = next((n for n in nets if "Expanded" in n), nets[0])
    raw, sub, note = net, KPEX_SUBSTRATE.get(pdk_family(name)), ""
    ports = subckts(net).get(c.name.lower(), ("", []))[1]
    if sub in ports:
        want = a.get("substrate_net")
        hit = [p for p in ports if p.lower() in ([want.lower()] if want else ["vss", "vgnd", "gnd", "avss", "vsub"])]
        if want and not hit:
            raise Fail(f"substrate_net {want} is not a port of {c.name}: {' '.join(ports)}")
        if hit:
            net, dropped = tie_substrate(net, c.name, sub, hit[0])
            note = f"substrate node {sub} merged into {hit[0]} (substrate_net selects another port)"
            ports.remove(sub)
        else:
            note = f"the netlist has the substrate as an extra port {sub}: pass substrate_net=<port> to merge it"
    grounds = {g.lower() for g in as_list(a.get("ground_nets") or "0 gnd vss vgnd avss vsubs sub substrate sky130_gnd")}
    tot, gnd, cc, terms, nr, nc, ndev = net_caps(net, grounds)
    if not ndev and not nc and not nr:
        raise Fail(f"kpex reported success but {net} has no device and no parasitic: is the layout of PDK {name}?")
    # kpex takes only device names from --schematic and compares against a dummy: a wrong net goes unnoticed there
    lvs, match = "", True
    if a.get("schematic"):
        try:
            lvs = t_klayout_lvs({"layout": gds, "schematic": a["schematic"], "cell": c.name, "max_items": 5,
                                 "run_dir": os.path.join(rundir, "lvs")})["text"]
        except Fail as ex:
            lvs = f"KLayout LVS did not run: {ex}"
        match = lvs.startswith("KLayout LVS: MATCH")
    ok = not problems and code == 0 and match
    state = ("done" if ok else "the layout does NOT MATCH the schematic" if not match else "INCONSISTENT netlist")
    state += "" if lvs else ", not compared with a schematic"
    r = [f"KPEX extraction of {c.name}: {state}  [PDK {name}, engine {eng}, "
         f"mode {mode}, {time.time() - t0:.0f} s]: {ndev} device cards, {nc} capacitors, {nr} resistors",
         f"netlist: {net}", f"ports: {' '.join(ports) or '(none: the layout has no pin labels)'}"]
    if note:
        r.append(note)
    if lvs:
        r += lvs.splitlines()[:1 if match else 14]
    if problems:
        r.append("kpex's own check of the netlist failed:\n  " + "\n  ".join(problems[:12]))
    top = int(a.get("top") or 15)
    r.append(f"[total C per net, fF] (to ground nets + coupling; {min(top, len(tot))} of {len(tot)} nets)")
    for n, v in sorted(tot.items(), key=lambda t: -t[1])[:top]:
        t = list(dict.fromkeys(terms.get(n, [])))
        r.append(f"  {n:20s} {v * 1e15:9.3f}   (to ground {gnd.get(n, 0) * 1e15:.3f})"
                 + (f"   at {', '.join(t[:4])}" if "$" in n and t else ""))
    r.append("[largest coupling caps, fF] " + "; ".join(
        f"{x} <-> {y} {v * 1e15:.3f}" for (x, y), v in sorted(cc.items(), key=lambda t: -t[1])[:8]))
    warn = [w for w in res.get("warnings", [])
            if not re.search(r"^--schematic supplies|is ground inside the subcircuit", w)
            and not (lvs and match and "device names retained from layout" in w)]
    if warn:
        r.append(f"kpex warnings ({len(warn)}): " + "\n  ".join(w[:240] for w in warn[:5]))
    if eng == "2.5d":
        # seen on sky130 tele_ota: vdd-vss 14.6 fF here, 216 fF with the magic engine
        r.append("coupling between large nets (supplies) can come out far lower than with magic: cross-check a net "
                 "that matters with engine=magic or magic_extract mode=pex")
    r.append("next: parasitic_report netlist=<netlist> pairs=[[a,b]] checks matched nets"
             + (" (in RC mode it lists every sub-node, the table above sums them)" if nr else ""))
    r.append(f"run folder: {os.path.dirname(raw)}   log: {log}")
    return {"text": "\n".join(r), "is_error": not ok}


# ---------------------------------------------------------------- dummy fill

FILL_BOUNDARY = {"ihp": ((39, 0), (39, 4)), "gf180": ((0, 0), (0, 0))}


def fill_density(gds, proc):
    code, so, se = sh(["gdsfill", "density", "--process", proc, gds], timeout=600)
    rows, layer = {}, None
    for line in so.splitlines():
        m = re.match(r"^Layer (\S+) \(layer (\d+)\)", line)
        if m:
            layer = m.group(1)
        m = re.search(r"Overall:\s+draw\s+([\d.]+)%\s+fill\s+([\d.]+)%\s+total\s+([\d.]+)%", line)
        if m and layer:
            rows[layer] = tuple(float(x) for x in m.groups())
    if code != 0 or not rows:
        raise Fail(f"gdsfill density failed (exit {code}):\n{tail(so + se, 12)}")
    return rows


def top_shapes(path, cell):
    """Polygons drawn directly in the top cell, per layer, as strings in um."""
    import klayout.db as db
    ly = db.Layout()
    ly.read(path)
    c = ly.cell(cell)
    return {(i.layer, i.datatype): [s.dpolygon.to_s() for s in c.shapes(li).each() if not s.is_text()]
            for li in ly.layer_indexes() for i in [ly.get_info(li)]}


def t_gds_fill(a):
    import klayout.db as db
    name = pdk()[0]
    bnd = FILL_BOUNDARY.get(pdk_family(name))
    if not bnd:
        raise Fail(f"gdsfill supports ihp-sg13g2, ihp-sg13cmos5l and gf180mcu, not {name}"
                   + (" (for sky130 the fill is part of the shuttle precheck / LibreLane)" if "sky130" in name else ""))
    gds, ly, c = gds_input(a)
    stem = os.path.splitext(apath(a.get("layout")))[0]
    out = apath(a.get("output")) or stem + "_filled.gds"
    if out == apath(a.get("layout")):
        raise Fail("output must differ from layout: the unfilled GDS is needed for LVS and later edits")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    work = tempfile.mkdtemp(prefix="iic_fill_")
    dbu = 0.005 if "gf180" in name else 0.001  # the only database unit gdsfill accepts for the PDK
    try:
        # gdsfill needs a chip boundary on fixed layers, which a block has not: it runs on a copy with one drawn,
        # and only the fill shapes are taken over from that copy
        margin = float(a.get("margin_um") or 0)
        box = c.dbbox().enlarged(margin, margin)
        work_ly = ly.dup()
        wc = work_ly.cell(c.cell_index())
        regs = [db.Region(wc.begin_shapes_rec(work_ly.layer(*k))).merged() for k in bnd]
        added = not all(r_.is_box() for r_ in regs)
        for k in dict.fromkeys(bnd if added else ()):
            wc.shapes(work_ly.layer(*k)).insert(box)
        tmp = os.path.join(work, "fill.gds")
        opt = db.SaveLayoutOptions()
        opt.select_cell(wc.cell_index())
        opt.dbu = dbu
        work_ly.write(tmp, opt)
        before, old = fill_density(tmp, name), top_shapes(tmp, c.name)
        cmd = ["gdsfill", "fill", "--process", name] + (["--config-file", need_file(apath(a["config"]), "config")]
                                                       if a.get("config") else []) + [tmp]
        code, so, se = run_group(cmd, int(a.get("timeout_s") or 900), cwd=work)
        m = re.search(r"Total fill shapes added:\s*(\d+)", so)
        if code != 0 or not m:
            raise Fail(f"gdsfill failed (exit {code}):\n{tail(so + se, 15)}")
        after, new = fill_density(tmp, name), top_shapes(tmp, c.name)
        n = 0
        for k, shapes in new.items():
            for poly in set(shapes) - set(old.get(k, [])):
                c.shapes(ly.layer(*k)).insert(db.DPolygon.from_s(poly))
                n += 1
        if n != int(m.group(1)):
            raise Fail(f"gdsfill reports {m.group(1)} fill shapes, {n} were found in its output")
        ly.write(out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    target = {l: (float(t), float(d)) for l, t, d in
              re.findall(r"^Filling layer (\S+) .*?target ([\d.]+)% \+/- ([\d.]+)%", so, re.M | re.S)}
    low = [l for l, (t, d) in target.items() if l in after and after[l][2] < t - d]
    r = [f"gdsfill of {c.name}: {n} fill shapes added" + (f", {len(low)} layer(s) still below the density window: "
         + ", ".join(low) if low else ", every filled layer inside its density window") + f"  [PDK {name}]",
         f"wrote {out}", "density over the "
         + (f"cell box{f' + {margin:g} um margin' if margin else ''} (no chip boundary in the layout)" if added
            else "chip boundary")
         + ", %:  layer: drawn -> with fill (window)"]
    for l, v in after.items():
        t = target.get(l)
        r.append(f"  {l:10s} {before.get(l, (0, 0, 0))[2]:6.2f} -> {v[2]:6.2f}"
                 + (f"  ({t[0] - t[1]:g}..{t[0] + t[1]:g})" if t else ""))
    r.append("gdsfill is experimental: run klayout_drc on the filled GDS (fill spacing and density rules), and do LVS "
             "and extraction on the unfilled one. Fill adds coupling capacitance: keep it off matched nets.")
    return {"text": "\n".join(r), "is_error": n == 0}


# ---------------------------------------------------------------- cvc_rv circuit validity check

# models CVC knows nothing about otherwise: name pattern -> card; the voltage limits are nominal supply + 10 %
CVC_MODELS = {
    "ihp": [(r"sg13_lv_nmos", "MN {} Vth=0.2 Vgs=1.65 Vds=1.65"), (r"sg13_lv_pmos", "MP {} Vth=-0.2 Vgs=1.65 Vds=1.65"),
            (r"sg13_hv_nmos", "MN {} Vth=0.4 Vgs=3.63 Vds=3.63"),
            (r"sg13_hv_pmos", "MP {} Vth=-0.4 Vgs=3.63 Vds=3.63")],
    "gf180": [(r"nfet_03v3\w*", "MN {} Vth=0.4 Vgs=3.63 Vds=3.63"),
              (r"pfet_03v3\w*", "MP {} Vth=-0.4 Vgs=3.63 Vds=3.63"),
              (r"nfet_0[56]v0\w*", "MN {} Vth=0.5 Vgs=6.6 Vds=6.6"),
              (r"pfet_0[56]v0\w*", "MP {} Vth=-0.5 Vgs=6.6 Vds=6.6")],
}
CORE_SUPPLY = {"sky130": 1.8, "gf180": 3.3, "ihp": 1.2}
# sections of the error file; findings of the first group mean a wrong circuit, bias stages and level shifters give
# the others by design
CVC_ERRORS = ("HI-Z Inputs", "Forward Bias Diodes", "NMOS Source vs Bulk", "PMOS Source vs Bulk", "Overvoltage",
              "Leaks", "Fuse Problems", "Model errors", "Unexpected voltage")
CVC_SECTIONS = [("Overvoltage", r"overvoltage errors"), ("Forward Bias Diodes", r"forward bias diode"),
                ("NMOS Source vs Bulk", r"nmos source/drain vs bias"),
                ("PMOS Source vs Bulk", r"pmos source/drain vs bias"),
                ("HI-Z Inputs", r"mos floating input"), ("NMOS Gate vs Source", r"nmos gate vs source"),
                ("PMOS Gate vs Source", r"pmos gate vs source"), ("NMOS Possible Leaks", r"nmos possible leak"),
                ("PMOS Possible Leaks", r"pmos possible leak"), ("Leaks", r"^! (Logic shorts|Switch shorts|Short)"),
                ("Voltage Conflicts", r"voltage already set|voltage conflict"), ("LDD drain->source", r"LDD errors"),
                ("Model errors", r"Model errors"), ("Unexpected voltage", r"expected values")]


def flat_lines(path, seen=()):
    """Logical netlist lines (continuations joined, comments dropped, .include files inlined)."""
    if path in seen or len(seen) > 8:
        return []
    text = open(need_file(path, "included netlist" if seen else "netlist"), errors="replace").read()
    out = []
    for line in re.sub(r"\r?\n[ \t]*\+", " ", text).splitlines():
        s = line.strip()
        m = re.match(r"\.inc(?:lude)?\s+[\"']?([^\"'\s]+)", s, re.I)
        if m:
            out += flat_lines(apath(os.path.expandvars(m.group(1)), os.path.dirname(path)), seen + (path,))
        elif s and (s[0] != "*" or s.upper().startswith("*.PININFO")):
            out.append(re.sub(r"\s\$.*$", "", s) if " $" in s and "$[" not in s and "=" not in s.split(" $")[1] else s)
    return out


def parse_spice(path):
    """{lower name: {"name","ports","cards": [(ref, nodes, model, params)], "dirs"}} of all subcircuits."""
    subs, cur = {}, None
    for s in flat_lines(path):
        p = s.replace(" / ", " ").split()
        key = p[0].lower()
        if key == ".subckt" and len(p) > 1:
            cur = {"name": p[1], "ports": [t for t in p[2:] if "=" not in t], "cards": [], "dirs": {}}
            subs[p[1].lower()] = cur
        elif key == ".ends":
            cur = None
        elif cur is not None and key == "*.pininfo":
            cur["dirs"].update({t.split(":")[0]: t.split(":")[1].upper() for t in p[1:] if ":" in t})
        elif cur is not None and p[0][0] not in ".*":
            joined = re.sub(r"\s*=\s*", "=", " ".join(p[1:])).split()
            args = [t for t in joined if "=" not in t]
            cur["cards"].append((p[0], args[:-1], args[-1] if args else "", [t for t in joined if "=" in t]))
    return subs


def cvc_netlist(subs, top, models):
    """CDL text for CVC of the subcircuits below top: primitives that are X calls become M/R/C/D/Q cards."""
    order, text, unknown, count = [], [], {}, {}

    def visit(name):
        if name not in order:
            for _, _, mdl, _ in subs[name]["cards"]:
                if mdl.lower() in subs and mdl.lower() not in order:
                    visit(mdl.lower())
            order.append(name)
    visit(top)
    for name in order:
        c = subs[name]
        text.append(f".SUBCKT {c['name']} {' '.join(c['ports'])}")
        count[name] = 0
        for ref, nodes, mdl, pars in c["cards"]:
            kind, low = ref[0].upper(), mdl.lower()
            if kind == "X" and low in subs:
                if len(nodes) != len(subs[low]["ports"]):
                    raise Fail(f"{ref} in {c['name']} has {len(nodes)} nodes, .subckt {mdl} has "
                               f"{len(subs[low]['ports'])} ports")
                # cvc_rv takes a lower-case x for a device card and then finds no devices below it
                text.append(f"X{ref[1:]} {' '.join(nodes)} {subs[low]['name']}")
                count[name] += count[low]
                continue
            card = models.get(low)
            if kind in "RC" and not card:  # plain R or C with a value
                if len(nodes) < 2:
                    raise Fail(f"{ref} in {c['name']} has no value")
                try:
                    val = f"w=1 l={spice_num(mdl):g}"
                except ValueError:
                    val = "w=1 l=1000"
                text.append(f"{kind}{ref[1:]} {nodes[0]} {nodes[1]} mcp_{kind.lower()} {val if kind == 'R' else ''}")
                count[name] += 1
                continue
            if kind in "VIEFGHB":
                continue
            if not card:
                unknown[mdl] = unknown.get(mdl, 0) + 1
                continue
            k = card[0][0]
            n = {"M": 4, "R": 2, "C": 2, "D": 2, "Q": 3}[k]
            if len(nodes) < n:
                raise Fail(f"{ref} ({mdl}) in {c['name']} has {len(nodes)} nodes, {n} are needed")
            low_pars = {t.split("=")[0].lower(): t.split("=")[1] for t in pars}
            keep = [f"{x}={low_pars[x]}" for x in ("w", "l", "m") if x in low_pars]
            if k == "R":
                m = re.search(r"_(\d+)p(\d+)$", low)
                width = low_pars.get("w") or (f"{m.group(1)}.{m.group(2)}" if m else "1")
                keep = [f"w={width}", f"l={low_pars.get('l', '1')}"]
            count[name] += 1
            ref = ref[1:] if kind == "X" and ref[1:2].upper() == k else ref if kind == k else k + ref
            text.append(f"{k}{ref[1:]} {' '.join(nodes[:n])} {card[1]} {' '.join(keep if k in 'MR' else [])}")
        text.append(".ENDS")
    return "\n".join(text) + "\n", unknown, count[top]


def port_roles(subs, top, models):
    """{port: set of G, N, P (drain/source of an NMOS, PMOS), BN, BP (its bulk), X (other device)}, all levels."""
    memo = {}

    def roles(name):
        if name in memo:
            return memo[name]
        r = {}
        for ref, nodes, mdl, _ in subs[name]["cards"]:
            low = mdl.lower()
            if ref[0].upper() == "X" and low in subs:
                sub = roles(low)
                for n, p in zip(nodes, subs[low]["ports"]):
                    r.setdefault(n, set()).update(sub.get(p, set()))
                continue
            card = models.get(low, ("?",))[0]
            if card[0] in "CD" or ref[0].upper() == "C":  # does not drive: an input may have an ESD diode
                continue
            for n, t in zip(nodes, "DGSB" if card[0] == "M" else ["X"] * len(nodes)):
                r.setdefault(n, set()).add(t if t in "GX" else "B" + card[1] if t == "B" else card[1])
        memo[name] = r
        return r
    r = roles(top)
    return {p: r.get(p, set()) for p in subs[top]["ports"]}


def t_erc_check(a):
    name, path = pdk()
    fam = pdk_family(name)
    if fam not in CORE_SUPPLY:
        raise Fail(f"erc_check knows the devices of sky130A, gf180mcu and ihp-sg13*, not of {name}")
    net = need_file(apath(a.get("netlist")), "netlist")
    subs = parse_spice(net)
    if not subs:
        raise Fail("the netlist has no .subckt: from xschem, netlist with lvs=true so the top level becomes one")
    cell = a.get("cell") or next(iter([v["name"] for k, v in subs.items()
                                       if k == os.path.basename(net).split(".")[0].lower()] or
                                      [list(subs.values())[-1]["name"]]))
    top = cell.lower()
    if top not in subs:
        raise Fail(f"no .subckt {cell}; the netlist has: {', '.join(v['name'] for v in list(subs.values())[:20])}")
    # model table: lower-case name -> (card letter(s), name)
    table = ""
    src = os.path.join(path, "libs.tech", "librelane", "cvc", "models")
    if fam == "sky130":
        for line in open(need_file(src, "CVC model file of the PDK")):
            if re.search(r"g5v0d10v5|05v0_nvt", line) and "Vgs" not in line:
                line = line.rstrip() + " Vgs=5.5 Vds=11\n"  # the PDK file leaves the 5 V devices without a limit
            table += line
    prim = sorted({mdl for s in subs.values() for ref, _, mdl, _ in s["cards"]
                   if mdl.lower() not in subs and ref[0].upper() in "XMDQRC" and not re.match(r"^[\d.'{]", mdl)})
    known = {l.split()[1].lower() for l in table.splitlines() if len(l.split()) > 1 and l[0] in "MRCDQ"}
    for mdl in prim:
        low = mdl.lower()
        if low in known:
            continue
        for pat, card in CVC_MODELS.get(fam, []):
            if re.fullmatch(pat, low):
                table += card.format(mdl) + "\n"
                break
        else:
            if re.search(r"res_|rsil|rppd|rhigh|poly[fu]_|_[um]\d_|^r[mn]\d", low):
                table += f"R {mdl} R=l/w*{2000 if 'xhigh' in low or 'rhigh' in low else 300}\n"
            elif re.search(r"cap|cmim|cmom|mim", low):
                table += f"C {mdl}\n"
            elif re.search(r"diode|dantenna|dpantenna", low):
                table += f"D {mdl}\n"
            elif re.search(r"[pn][pn][pn]", low):
                table += f"Q {mdl}\n"
    table += "\nR mcp_r R=l/w\nC mcp_c\n"  # resistors and capacitors given by value
    models = {l.split()[1].lower(): (l.split()[0], l.split()[1]) for l in table.splitlines()
              if len(l.split()) > 1 and l[0] in "MRCDQ"}
    text, unknown, ndev = cvc_netlist(subs, top, models)
    if unknown:
        raise Fail("devices without a model or .subckt definition: "
                   + ", ".join(f"{k} x{v}" for k, v in unknown.items())
                   + "\nInclude the netlist that defines them (for standard cells: .include of the library's .spice).")
    if not ndev:
        raise Fail(f"{cell} contains no device: nothing to check")
    ports = subs[top]["ports"]
    nets = {n.lower(): n for n in [t for c in subs[top]["cards"] for t in c[1]] + ports}
    power, assumed = {}, not a.get("power")
    if assumed:
        for p in ports:
            if SUPPLY.match(p):
                power[p] = CORE_SUPPLY[fam]
            elif GROUND.match(p):
                power[p] = 0.0
    else:
        given = a["power"] if isinstance(a["power"], dict) else dict(x.split("=") for x in as_list(a["power"]))
        for k, v in given.items():
            if k.lower() not in nets:
                raise Fail(f"power net {k} is not in {cell}; its ports: {' '.join(ports)}")
            power[nets[k.lower()]] = float(v)
    ups = sorted((v, k) for k, v in power.items() if v > 0)
    lows = sorted((v, k) for k, v in power.items() if v <= 0)
    if not ups or not lows:
        raise Fail(f'pass power={{"VDD": {CORE_SUPPLY[fam]}, "VSS": 0}} with the supply nets of {cell}; '
                   f'ports: {" ".join(ports)}')
    lo, roles, note = lows[0][1], port_roles(subs, top, models), []
    for p in ports:
        if p not in power and roles[p] in ({"BN"}, {"BP"}):  # well pin of a cell without taps
            power[p] = lows[0][0] if roles[p] == {"BN"} else ups[-1][0]
            note.append(f"{p}={power[p]:g} V")
    if isinstance(a.get("inputs"), dict):
        inputs, how = dict(a["inputs"]), "as given"
    elif a.get("inputs"):
        inputs, how = {k: ups[0][1] for k in as_list(a["inputs"])}, "as given"
    else:
        dirs = [k for k, v in subs[top]["dirs"].items() if v == "I"]
        # a bias current port sits on gates and on drains of one polarity only, an output always on both
        found = dirs or [p for p in ports if roles[p] - {"BN", "BP"} in ({"G"}, {"G", "N"}, {"G", "P"})]
        inputs = {p: ups[0][1] for p in found if p not in power}
        how = "from *.PININFO" if dirs else "ports on gates, with drains of one polarity at most"
    for k, v in inputs.items():
        if k.lower() not in nets or str(v).lower() not in {x.lower() for x in power}:
            raise Fail(f"input {k}: {v}: both must exist, the second as a net of power ({', '.join(power)})")
    rundir = clean_dir(apath(a.get("run_dir")) or os.path.join(os.path.dirname(net), f"erc_{cell}"))
    f = {k: os.path.join(rundir, f"{cell}.{k}") for k in ("cdl", "models", "power", "cvcrc", "rpt")}
    pcase = {k.lower(): k for k in power}
    open(f["cdl"], "w").write(text)
    open(f["models"], "w").write(table)
    open(f["power"], "w").write("".join(f"{k} power {v:g}\n" for k, v in power.items()) + "".join(
        f"{nets[k.lower()]} input min@{lo} max@{pcase[str(v).lower()]}\n" for k, v in inputs.items()))
    rc = {"TOP": subs[top]["name"], "NETLIST": f["cdl"], "MODE": cell, "MODEL_FILE": f["models"],
          "POWER_FILE": f["power"], "FUSE_FILE": "", "REPORT_FILE": f["rpt"], "REPORT_TITLE": cell,
          "CIRCUIT_ERROR_LIMIT": "100", "SEARCH_LIMIT": "100",
          "LEAK_LIMIT": "0.0002", "SOI": "false", "SCRC": "false", "VTH_GATES": "false", "MIN_VTH_GATES": "false",
          "IGNORE_VTH_FLOATING": "false", "IGNORE_NO_LEAK_FLOATING": "false", "LEAK_OVERVOLTAGE": "true",
          "LOGIC_DIODES": "false", "ANALOG_GATES": "true", "BACKUP_RESULTS": "false", "LARGE_CIRCUIT_SIZE": "10000000"}
    open(f["cvcrc"], "w").write("".join(f"CVC_{k} = '{v}'\n" for k, v in rc.items()))
    code, so, se = run_group(["cvc_rv", f["cvcrc"]], int(a.get("timeout_s") or 300), cwd=rundir)
    out = so + "\n" + se
    counts = {m.group(1).strip(): int(m.group(2)) for m in re.finditer(r"^CVC: ([^:\n]+):\s+(\d+)\s*$", out, re.M)}
    # cvc_rv exits 0 even when it could not read the netlist: only its final count proves that the checks ran
    if "Total" not in counts:
        bad = [l for l in out.splitlines() if re.search(r"error|invalid|could not|undefined|missing|abort", l, re.I)
               and not l.startswith(("CVC_", "CVC:"))]
        raise Fail(f"cvc_rv stopped before the checks: {'; '.join(bad[:6]) or tail(out, 8)}\nfiles: {rundir}")
    m = re.search(r"\) nets, (\d+)\((\d+)\) devices", out)
    if not m or int(m.group(2)) != ndev:
        raise Fail(f"cvc_rv saw {m.group(2) if m else 'no'} devices, the netlist has {ndev}: the check is incomplete. "
                   f"files: {rundir}")
    # its summary counts miss some overvoltage errors that its error file lists, so take the larger number
    found = cvc_findings(f["rpt"] + ".error.gz")
    total = {}
    for x in found:
        total[x["sect"]] = total.get(x["sect"], 0) + 1
    for k, v in counts.items():
        k = next((x for x in ("Overvoltage", "Voltage Conflicts") if x in k), k)
        if k != "Total" and v:
            total[k] = max(v, total.get(k, 0))
    bads = {k: v for k, v in total.items() if k in CVC_ERRORS}
    review = {k: v for k, v in total.items() if k not in CVC_ERRORS}
    r = [f"cvc_rv circuit check of {cell}: "
         + ("ERRORS: " + ", ".join(f"{k} {v}" for k, v in bads.items()) if bads else "no errors")
         + (f"; to review: {', '.join(f'{k} {v}' for k, v in review.items())}" if review else "")
         + f"  [PDK {name}, {ndev} devices]",
         "supplies" + (" (ASSUMED from the port names, pass power to set them)" if assumed else "") + ": "
         + ", ".join(f"{k}={v:g} V" for k, v in power.items() if not any(x.startswith(k + "=") for x in note)),
         *([f"well ports without a supply, ASSUMED: {', '.join(note)}"] if note else []),
         f"inputs ({how}), swept {lo}..supply: " + (", ".join(f"{k} ({v})" for k, v in inputs.items()) or "none")]
    rest = [p for p in ports if p not in power and p.lower() not in {k.lower() for k in inputs}]
    if rest:
        r.append("ports treated as outputs or bias nodes (not driven): " + ", ".join(rest))
    lim = int(a.get("max_items") or 5)
    for sect in sorted(total, key=lambda k: k not in CVC_ERRORS):
        rows = [x["text"] for x in found if x["sect"] == sect]
        r += [f"[{sect}]{'' if sect in CVC_ERRORS else ' (review)'}"] + ["  " + x for x in rows[:lim]] if rows else []
        r += [f"  ... {len(rows) - lim} more"] if len(rows) > lim else []
    if review and not bads:
        r.append("items to review are normal in bias, cascode and diode-connected stages: check that each is intended")
    r.append("static check of connectivity and voltage limits, no simulation; two gates driving one net are NOT found. "
             f"report: {f['rpt']}  details: {f['rpt']}.error.gz")
    return {"text": "\n".join(r), "is_error": bool(bads)}


def cvc_findings(path):
    """Devices listed in the error file of cvc_rv: [{"sect", "text"}]."""
    import gzip
    if not os.path.isfile(path):
        return []
    out, sect, seen = [], None, set()
    for b in re.split(r"\n\s*\n", gzip.open(path, "rt", errors="replace").read()):
        for line in b.splitlines():
            if line.startswith("!") and "Finished" not in line:
                sect = next((n for n, pat in CVC_SECTIONS if re.search(pat, line, re.I)), None)
        m = re.search(r"^(/\S+) (?:[A-Z]\S*) (\S+)(.*)$", b, re.M)
        if not m or not sect:
            continue
        # "logic ok": only the worst-case range breaks the limit, the levels cvc_rv propagated do not
        kind = sect + " (worst case only)" if sect == "Overvoltage" and "(logic ok)" in b else sect
        if (sect, m.group(1)) in seen:
            continue
        seen.add((sect, m.group(1)))
        size = " ".join(t for t in m.group(3).split() if re.match(r"^[wWlL]=", t))
        terms = []
        for t in re.finditer(r"^(\S+): (\S+)\n Min: (\S*).*\n Sim: .*\n Max: (\S*)", b, re.M):
            volts = [re.search(r"[@=](-?\d+)", x) for x in t.group(3, 4)]
            lo, hi = (f"{int(v.group(1)) / 1000:g}" if v else "?" for v in volts)
            terms.append(f"{t.group(1)}={t.group(2)}" + (" floating" if lo == hi == "?" else f" {lo} V" if lo == hi
                                                        else f" {lo}..{hi} V"))
        limit = re.search(r"V[a-z]{2}=[\d.]+", b.splitlines()[0]) if sect == "Overvoltage" else None
        out.append({"sect": kind, "text": f"{m.group(1)} {m.group(2)} {size}: {', '.join(terms)}"
                    + (f"  (limit {limit.group(0)} V)" if limit else "")})
    return out


# ---------------------------------------------------------------- analog block -> LibreLane macro

SUPPLY = re.compile(r"^(a|d|p)?(vdd|vpwr|vcc|vpb)[a-z]?$", re.I)
GROUND = re.compile(r"^(a|d|p)?(vss|vgnd|gnd|vnb|vee)[a-z]?$|^sub$|^0$", re.I)
VERILOG_DIR = {"I": "input", "O": "output", "B": "inout", "INPUT": "input", "OUTPUT": "output", "INOUT": "inout"}


def tech_lef():
    """(path, [(routing layer, minimum width)]) of the technology LEF of the PDK, (None, []) without one."""
    name, path = pdk()
    lib = os.path.join(path, "libs.ref", os.environ.get("STD_CELL_LIBRARY") or "*")
    found = glob.glob(os.path.join(lib, "techlef", "*nom.tlef")) + glob.glob(os.path.join(lib, "lef", "*tech*.lef"))
    found.sort(key=lambda p: ("rram" in p, len(p)))
    if not found:
        return None, []
    layers = []
    text = open(found[0], errors="replace").read()
    for m in re.finditer(r"^\s*LAYER\s+(\S+)\s*\n(.*?)^\s*END\s+\1", text, re.M | re.S):
        if re.search(r"TYPE\s+ROUTING", m.group(2)):
            w = re.search(r"^\s*(?:MIN)?WIDTH\s+([\d.]+)", m.group(2), re.M)
            layers.append((m.group(1), float(w.group(1)) if w else 0.0))
    return found[0], layers


def write_lef(gds, cell, lef, uses, timeout):
    """Abstract LEF of a GDS cell with magic: pins as labelled, everything else one obstruction per layer."""
    load, d = magic_load_tcl(gds, cell)
    tcl = load + ["select top cell", "if {[port first] < 0} {port makeall}",
                  "for {set i [port first]} {$i > 0 && $i <= [port last]} {incr i} {",
                  "  if {[catch {set n [port $i name]}]} continue", "  switch -exact -- $n {"]
    tcl += [f"    {{{n}}} {{port $i use {u}; port $i class {c}}}" for n, (u, c) in uses.items()]
    tcl += ["    default {}", "  }", "}", f"lef write {{{lef}}} -hide"]
    if os.path.exists(lef):
        os.remove(lef)
    code, so, se = run_magic("\n".join(tcl), d, timeout)
    if "Error parsing" in so + se or not os.path.isfile(lef) or "MACRO" not in open(lef).read():
        raise Fail(f"magic wrote no LEF (exit {code}).\n{tail(so + se, 15)}")
    return so + se


def parse_lef(path):
    """Origin, size, pins and obstructions of a one-macro LEF."""
    out = {"origin": (0.0, 0.0), "size": (0.0, 0.0), "pins": {}, "obs": []}
    pin, layer, obs = None, None, False
    for line in open(path):
        t = line.split()
        if not t:
            continue
        if t[0] == "ORIGIN":
            out["origin"] = (float(t[1]), float(t[2]))
        elif t[0] == "SIZE":
            out["size"] = (float(t[1]), float(t[3]))
        elif t[0] == "PIN":
            pin, obs = out["pins"].setdefault(t[1], {"use": "SIGNAL", "dir": "", "rects": []}), False
        elif t[0] == "OBS":
            pin, obs = None, True
        elif t[0] == "USE" and pin is not None:
            pin["use"] = t[1]
        elif t[0] == "DIRECTION" and pin is not None:
            pin["dir"] = t[1]
        elif t[0] == "LAYER":
            layer = t[1]
        elif t[0] in ("RECT", "POLYGON"):
            xy = [float(x) for x in t[1:] if re.match(r"^-?[\d.]+$", x)]
            box = (layer, min(xy[::2]), min(xy[1::2]), max(xy[::2]), max(xy[1::2]))
            if obs:
                out["obs"].append(box)
            elif pin is not None:
                pin["rects"].append(box)
    return out


def pin_access(rects, lef, order):
    """How a router can reach a pin: from the side on its own layer, from the layer above, or not at all."""
    ox, oy = lef["origin"]
    w, h = lef["size"]
    ways = []
    for lay, x1, y1, x2, y2 in rects:
        gap = min(x1 + ox, y1 + oy, w - ox - x2, h - oy - y2)
        if gap <= 0.5:
            ways.append("edge")
        elif lay in order and order.index(lay) + 1 < len(order):
            up = order[order.index(lay) + 1]
            if not any(o[0] == up and o[1] < x2 and o[3] > x1 and o[2] < y2 and o[4] > y1 for o in lef["obs"]):
                ways.append(f"from {up}")
    return "/".join(sorted(set(ways))) or "BLOCKED"


def verilog_stub(cell, pins, supplies):
    """Black box with one port per pin; name[3], name[2] ... become a bus."""
    def ident(n):
        return n if re.match(r"^[A-Za-z_][\w$]*$", n) else f"\\{n} "
    bus, single = {}, {}
    for n, d in pins.items():
        m = re.match(r"^(.*?)[\[<](\d+)[\]>]$", n)
        if m:
            bus.setdefault((m.group(1), d), []).append(int(m.group(2)))
        else:
            single[n] = d
    sup = [f"    inout {ident(n)}" for n in single if n in supplies]
    sig = [f"    {d} {ident(n)}" for n, d in single.items() if n not in supplies]
    sig += [f"    {d} [{max(b)}:{min(b)}] {ident(n)}" for (n, d), b in bus.items()]
    head = ["`ifdef USE_POWER_PINS", ",\n".join(sup) + ("," if sig else ""), "`endif"] if sup else []
    return "\n".join([f"// black box of the analog macro {cell}", "(* blackbox *)", f"module {cell} ("] + head
                     + [",\n".join(sig), ");", "endmodule", ""])


def t_macro_export(a):
    import klayout.db as db
    name, _ = pdk()
    src = need_file(apath(a.get("layout")), "layout")
    if src.lower().endswith(".mag") and not a.get("cell"):
        a = {**a, "cell": os.path.basename(src)[:-4]}
    path, ly, top = gds_input(a)
    cell, timeout = top.name, int(a.get("timeout_s") or 600)
    want, dirs, origin = [], {}, None
    if a.get("schematic"):
        net = need_file(apath(a["schematic"]), "schematic netlist")
        subs = parse_spice(net)
        sub = subs.get(cell.lower())
        if not sub:
            raise Fail(f"no .subckt {cell} in {net}; it has: {', '.join(v['name'] for v in list(subs.values())[:15])}")
        want, origin = sub["ports"], os.path.basename(net)
        dirs = {k.lower(): VERILOG_DIR.get(v, "inout") for k, v in sub["dirs"].items()}
    given = a.get("pins")
    if isinstance(given, dict):
        bad = [f"{k}: {v}" for k, v in given.items() if str(v).upper() not in VERILOG_DIR]
        if bad:
            raise Fail(f"pin direction must be input, output or inout, not {', '.join(bad)}")
        dirs.update({k.lower(): VERILOG_DIR[str(v).upper()] for k, v in given.items()})
    if given and not want:
        want, origin = list(given) if isinstance(given, dict) else as_list(given), "the pins argument"
    out = clean_dir(apath(a.get("output")) or os.path.join(os.path.dirname(src), f"macro_{cell}"))
    f = {k: os.path.join(out, f"{cell}.{k}") for k in ("gds", "lef", "v")}

    def save():
        opt = db.SaveLayoutOptions()
        opt.format = "GDS2"
        opt.no_context_info = True
        opt.select_cell(top.cell_index())
        ly.write(f["gds"], opt)
    save()
    write_lef(f["gds"], cell, f["lef"], {}, timeout)
    lef = parse_lef(f["lef"])
    moved = lef["origin"]
    if not lef["pins"]:
        raise Fail(f"magic found no label it can turn into a port in {cell}: label each pin on the metal it sits on "
                   f"(layer names: layout_info). Nothing usable was exported to {out}.")
    if moved != (0.0, 0.0):
        # LEF says FOREIGN without an offset: a GDS whose corner is not at 0,0 would be placed shifted against its LEF
        top.transform(db.DTrans(moved[0], moved[1]).to_itype(ly.dbu))
        save()
    names = {}
    for n in lef["pins"]:
        names.setdefault(n.lower(), n)
    supplies, assumed = {}, not (a.get("power") or a.get("ground"))
    if assumed:
        supplies = {n: "power" if SUPPLY.match(n) else "ground" for n in lef["pins"]
                    if SUPPLY.match(n) or GROUND.match(n)}
    lost = []
    for key in ("power", "ground"):
        for n in as_list(a.get(key)):
            if n.lower() in names:
                supplies[names[n.lower()]] = key
            else:
                lost.append(n)
    klass = {"input": "input", "output": "output", "inout": "bidirectional"}
    pins = {n: "inout" if n in supplies else dirs.get(n.lower(), "inout") for n in lef["pins"]}
    write_lef(f["gds"], cell, f["lef"], {n: (supplies.get(n, "signal"), klass[d]) for n, d in pins.items()}, timeout)
    lef = parse_lef(f["lef"])
    open(f["v"], "w").write(verilog_stub(cell, pins, supplies))
    tlef, routing = tech_lef()
    order, width = [n for n, _ in routing], dict(routing)
    # ---- checks
    bad, warn = [], []
    missing = [p for p in dict.fromkeys(want + lost) if p.lower() not in names]
    extra = [n for n in lef["pins"] if want and n.lower() not in {p.lower() for p in want}]
    if missing:
        bad.append("not in the LEF (no such label in the layout): " + ", ".join(missing))
    if extra:
        bad.append(f"in the layout but not in {origin}: " + ", ".join(extra))
    if lef["origin"] != (0.0, 0.0):
        bad.append(f"LEF origin is {lef['origin']} instead of 0,0")
    kinds = {lef["pins"][n]["use"] for n in supplies}
    if not {"POWER", "GROUND"} <= kinds:
        bad.append("no pin has USE " + " and no pin has USE ".join(sorted({"POWER", "GROUND"} - kinds))
                   + ": pass power and ground with the net names")
    rows = []
    for n, p in lef["pins"].items():
        if n in supplies and p["use"] != supplies[n].upper():
            bad.append(f"{n} has USE {p['use']} instead of {supplies[n].upper()}")
        if not p["rects"]:
            bad.append(f"{n} has no metal in the LEF: its label does not sit on a drawn metal shape")
            continue
        big = max(p["rects"], key=lambda r: (r[3] - r[1]) * (r[4] - r[2]))
        thin = [r for r in p["rects"] if r[0] in width and min(r[3] - r[1], r[4] - r[2]) < width[r[0]] - 1e-6]
        off = sorted({r[0] for r in p["rects"]} - set(order)) if order else []
        way = pin_access(p["rects"], lef, order)
        if len(thin) == len(p["rects"]):
            bad.append(f"{n} is {big[3] - big[1]:g} x {big[4] - big[2]:g} um on {big[0]}, below the minimum width "
                       f"{width[big[0]]:g}: draw a pin shape on the metal, not a point label")
        if off:
            warn.append(f"{n} is on {', '.join(off)}, which is no routing layer")
        elif way == "BLOCKED":
            warn.append(f"{n} is inside the macro and covered on the layer above: a router cannot reach it")
        rows.append(f"  {n:<12} {p['use']:<7}{p['dir'] or '-':<7} {big[0]:<8} "
                    f"{big[1]:.3f},{big[2]:.3f} {big[3]:.3f},{big[4]:.3f}  {way}"
                    + (f"  (+{len(p['rects']) - 1} shapes)" if len(p["rects"]) > 1 else ""))
    # openroad exits 0 on a LEF it cannot use: only "created 1 library cells" proves that it took the macro
    if tlef and shutil.which("openroad"):
        script = os.path.join(out, ".read_lef.tcl")
        open(script, "w").write(f"read_lef {{{tlef}}}\nread_lef {{{f['lef']}}}\n")
        _, so, se = run_group(["openroad", "-exit", "-no_splash", script], 120, cwd=out)
        os.remove(script)
        errs = [x for x in (so + se).splitlines() if re.search(r"\[ERROR|error:", x)]
        read = "OpenROAD reads the LEF" if "created 1 library cells" in so + se and not errs else ""
        if not read:
            bad.append(f"OpenROAD does not accept the LEF: {'; '.join(dict.fromkeys(errs)) or tail(so + se, 3)}")
    else:
        read = "LEF not test-read (no technology LEF or no openroad)"
    conf = {"MACROS": {cell: {"gds": [f["gds"]], "lef": [f["lef"]], "vh": [f["v"]],
                              "instances": {f"u_{cell}": {"location": [50, 50], "orientation": "N"}}}}}
    pw = [n for n, k in supplies.items() if k == "power"]
    gn = [n for n, k in supplies.items() if k == "ground"]
    if pw and gn:
        conf["PDN_MACRO_CONNECTIONS"] = [f"u_{cell} VPWR VGND {pw[0]} {gn[0]}"]
    with open(os.path.join(out, f"{cell}_librelane.json"), "w") as j:
        json.dump(conf, j, indent=2)
    if bad:
        head = f"macro {cell}: NOT USABLE, {len(bad)} problem(s)"
    elif want:
        head = f"macro {cell} exported: all {len(want)} pins of {origin} are in the LEF"
    else:
        head = (f"macro {cell} exported with {len(pins)} pins; NOT compared with a pin list "
                "(pass schematic=<netlist> or pins to check for missing labels)")
    r = [head + f"  [PDK {name}, {lef['size'][0]:g} x {lef['size'][1]:g} um]"]
    r += ["  PROBLEM: " + x for x in bad] + ["  warning: " + x for x in warn]
    r.append(f"supplies{' (ASSUMED from the pin names)' if assumed else ''}: "
             + (", ".join(f"{n}={k.upper()}" for n, k in supplies.items()) or "none"))
    r.append("pins: name, use, direction, layer, lower left and upper right in um, how a router reaches it")
    r += rows[:40] + ([f"  ... {len(rows) - 40} more"] if len(rows) > 40 else [])
    if moved != (0.0, 0.0):
        r.append(f"the exported GDS is moved by ({moved[0]:g}, {moved[1]:g}) um to start at 0,0: "
                 "use it, not the original")
    if not dirs:
        r.append('signal directions are unknown, all are inout: set them with '
                 'pins={"name": "input"|"output"|"inout"}')
    r += [f"{read}. No timing view (.lib): static timing treats the macro as a black box." if read else "",
          f"files: {f['gds']}  {f['lef']}  {f['v']}",
          f"LibreLane: merge {out}/{cell}_librelane.json into the config; set instance name, location and the "
          "top-level supply nets (VPWR VGND). A power strap of the layer above must cross every supply pin, else it "
          "stops with PDN-0233: fit PDN_HPITCH/PDN_HOFFSET (or VPITCH/VOFFSET) or the location to the pins above"]
    return {"text": "\n".join(x for x in r if x), "is_error": bool(bad)}


TOOLS = {"klayout_lvs": t_klayout_lvs, "gds_diff": t_gds_diff, "gdscheck_drc": t_gdscheck_drc,
         "kpex_extract": t_kpex_extract, "gds_fill": t_gds_fill, "erc_check": t_erc_check,
         "macro_export": t_macro_export}
