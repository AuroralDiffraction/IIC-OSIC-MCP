"""PDK facts read from the installed PDK itself (container side of the `pdk_info` tool), so an agent
looks up device names, terminal order, layer numbers, cells and model includes instead of recalling them."""
import glob
import os
import re

from eda_helper import Fail, lyp_file, lyp_names, pdk, pdk_family, std_cell_lib

# model include lines and one MOS instance, each simulated in ngspice in the container
MODELS = {
    "sky130": (".lib {path}/libs.tech/ngspice/sky130.lib.spice tt",
               "xm1 d g s b sky130_fd_pr__nfet_01v8 W=1 L=0.15 nf=1    ; W and L in um, no unit suffix",
               "MOS corners tt ss ff sf fs; add _mm for mismatch (tt_mm), mc for process Monte Carlo"),
    "gf180": (".include {path}/libs.tech/ngspice/design.ngspice\n"
              ".lib {path}/libs.tech/ngspice/sm141064.ngspice typical",
              "xm1 d g s b nfet_03v3 W=1u L=0.28u    ; SI units",
              "MOS corners typical ss ff sf fs, statistical; R, C and BJT need their own sections: "
              "res_typical, mimcap_typical, moscap_typical, bjt_typical, diode_typical (or _ss/_ff)"),
    "ihp": (".lib cornerMOSlv.lib mos_tt\n.lib cornerRES.lib res_typ\n.lib cornerCAP.lib cap_typ",
            "xm1 d g s b sg13_lv_nmos w=1u l=0.13u ng=1    ; SI units, ng = fingers, w = total width",
            "MOS corners mos_tt mos_ss mos_ff mos_sf mos_fs (+ _mismatch, mos_tt_stat); 3.3 V devices in "
            "cornerMOShv.lib; bare file names work only with the PDK's own .spiceinit (select the PDK "
            "with pdk=, do not run ngspice -n)"),
    "asap7": (".lib {path}/libs.tech/ngspice/models/asap7.lib tt",
              "xm1 d g s b nmos_rvt l=20n nfin=2    ; fins instead of width, BSIM-CMG through OSDI",
              "corners tt ss ff; predictive, not manufacturable"),
}

KINDS = (("diode / ESD", r"dio|esd|antenna|schottky|ddnw|dpwdnw|nmoscl"), ("capacitor", r"cap|cmim|cmom"),
         ("MOS", r"nfet|pfet|nmos|pmos"), ("BJT", r"npn|pnp"),
         ("resistor", r"res|poly|rsil|rppd|rhigh|plus_|^rm\d|^tm\d|^nwell"), ("inductor / RF", r"ind_|aura|rf"))


def device_files(path, fam):
    if fam == "sky130":
        return (glob.glob(os.path.join(path, "libs.ref", "sky130_fd_pr", "spice", "*.spice"))
                + glob.glob(os.path.join(path, "libs.tech", "ngspice", "*.spice")))
    if fam == "gf180":
        return glob.glob(os.path.join(path, "libs.tech", "ngspice", "*.ngspice"))
    return glob.glob(os.path.join(path, "libs.tech", "ngspice", "models", "*.lib"))


def devices(path, fam):
    """{name: (terminals, defaults)} of every device subcircuit (and compact model) of the PDK."""
    out = {}
    for f in sorted(device_files(path, fam)):
        text = re.sub(r"\n\s*\+", " ", open(f, errors="replace").read())
        for m in re.finditer(r"^\s*\.subckt\s+(\S+)([^\n]*)", text, re.M | re.I):
            toks = m.group(2).split()
            pins = []
            for t in toks:
                if "=" in t or t.lower() == "params:" or t.startswith((";", "$")):
                    break
                pins.append(t)
            params = re.findall(r"(\w+)\s*=\s*('[^']*'|\S+)", " ".join(toks[len(pins):]))
            old = out.get(m.group(1))
            if old is None or len(params) > len(old[1]):
                out[m.group(1)] = (pins, params)
        if fam == "asap7":
            for m in re.finditer(r"^\s*\.model\s+(\S+)\s+(\w+)", text, re.M | re.I):
                out.setdefault(m.group(1), (["(model " + m.group(2) + ")"], []))
    return out


def device_kind(name):
    for kind, rx in KINDS:
        if re.search(rx, name, re.I):
            return kind
    return "other"


def info_devices(path, fam, find, limit):
    devs = devices(path, fam)
    if not devs:
        raise Fail(f"PDK {pdk()[0]} ships no SPICE device models (digital only)")
    hits = {n: v for n, v in devs.items() if not find or find in n.lower()}
    if not hits:
        raise Fail(f"no device matching '{find}' among {len(devs)}. Call again without find to list all.")
    r = [f"{len(hits)} of {len(devs)} devices" + (f" matching '{find}'" if find else "")]
    if len(hits) > limit and not find:  # overview: names by kind, families of fixed-size variants folded
        groups = {}
        for n in sorted(hits):
            groups.setdefault(device_kind(n), []).append(n)
        for kind, names in groups.items():
            fold = {}
            for n in names:
                stem = re.sub(r"_[abc]?[mf]?\d+p\d+.*$|_\d+p\d+x.*$|_[ab]m\d+.*$|_\d\d+p?\d*x.*$", "_*", n)
                fold[stem] = fold.get(stem, 0) + 1
            r.append(f"[{kind}] " + ", ".join(k if v == 1 else f"{k} ({v} variants)" for k, v in fold.items()))
        r.append("Pass find=<part of the name> for terminals and parameters.")
        return r
    for n, (pins, params) in sorted(hits.items())[:limit]:
        shown = " ".join(f"{k}={v}" for k, v in params[:12] if len(v) < 24)
        r.append(f"  {n}  terminals: {' '.join(pins)}" + (f"   defaults: {shown}" if shown else ""))
    if len(hits) > limit:
        r.append(f"  ... {len(hits) - limit} more (limit={limit})")
    return r


def std_lib_dir(path):
    lib = std_cell_lib()
    d = os.path.join(path, "libs.ref", lib)
    if not lib or not os.path.isdir(d):
        raise Fail(f"standard-cell library '{lib}' not found; installed: {', '.join(libraries(path))}")
    return lib, d


def libraries(path):
    d = os.path.join(path, "libs.ref")
    return sorted(x for x in os.listdir(d) if not x.startswith(".")) if os.path.isdir(d) else []


def liberty_corners(d):
    return sorted(re.sub(r"\.lib(\.gz)?$", "", os.path.basename(f)) for f in glob.glob(os.path.join(d, "lib", "*.lib*"))
                  if "ccsnoise" not in f)


def info_cells(path, find, limit):
    lib, d = std_lib_dir(path)
    cells = {}
    for f in sorted(glob.glob(os.path.join(d, "lef", "*.lef"))):
        for m in re.finditer(r"^MACRO\s+(\S+)\s(.*?)^END\s+\1\s*$", open(f, errors="replace").read(), re.M | re.S):
            size = re.search(r"SIZE\s+([\d.]+)\s+BY\s+([\d.]+)", m.group(2))
            pins = re.findall(r"^\s*PIN\s+(\S+)(.*?)^\s*END\s+\1", m.group(2), re.M | re.S)
            io = [(p, (re.search(r"DIRECTION\s+(\w+)", b) or [None, "?"])[1].lower(),
                   (re.search(r"USE\s+(\w+)", b) or [None, "SIGNAL"])[1].lower()) for p, b in pins]
            cells[m.group(1)] = (float(size.group(1)) if size else 0, float(size.group(2)) if size else 0, io)
    if not cells:
        raise Fail(f"no LEF macros found under {d}/lef")
    hits = {n: v for n, v in cells.items() if not find or find in n.lower()}
    if not hits:
        raise Fail(f"no cell matching '{find}' in {lib} ({len(cells)} cells)")
    r = [f"{lib}: {len(hits)} of {len(cells)} cells" + (f" matching '{find}'" if find else "")]
    if not find:
        fams = {}
        for n in cells:
            stem = re.sub(r"_(ASAP7|9T)\w*$", "", n.split("__")[-1])
            stem = re.sub(r"(_|x)?p?\d+(p\d+)?(DC|R|f)*$", "", stem, flags=re.I) or stem
            fams[stem] = fams.get(stem, 0) + 1
        r.append("  " + ", ".join(f"{k}({v})" for k, v in sorted(fams.items())))
        r.append("(number of drive strengths in brackets) Pass find=<part of the name> for size and pins.")
        return r
    for n, (w, h, io) in sorted(hits.items())[:limit]:
        sig = [f"{p}:{d_[:3]}" for p, d_, use in io if use not in ("power", "ground")]
        pwr = [p for p, _, use in io if use in ("power", "ground")]
        r.append(f"  {n}  {w:g} x {h:g} um ({w * h:.2f} um^2)  {' '.join(sig)}  power: {' '.join(pwr)}")
    if len(hits) > limit:
        r.append(f"  ... {len(hits) - limit} more (limit={limit})")
    return r


def info_layers(find, limit):
    lyp = lyp_file()
    names = lyp_names(lyp)
    if not names:
        raise Fail(f"no KLayout layer table found for PDK {pdk()[0]}")
    hits = [(k, v) for k, v in sorted(names.items()) if not find or find in v.lower() or find == f"{k[0]}/{k[1]}"]
    if not hits:
        raise Fail(f"no layer matching '{find}' in {lyp}")
    r = [f"{len(hits)} of {len(names)} GDS layers from {lyp} (layer/datatype name)"]
    r += [f"  {a}/{b}  {n.split(' - ')[0]}" for (a, b), n in hits[:limit]]
    if len(hits) > limit:
        r.append(f"  ... {len(hits) - limit} more: narrow with find= or raise limit")
    return r


def overview(name, path, fam):
    r = [f"PDK {name} at {path}   standard-cell library: {std_cell_lib() or '(none)'}"]
    if fam in MODELS:
        inc, inst, note = MODELS[fam]
        r += ["ngspice model lines (typical corner):"] + ["  " + l for l in inc.format(path=path).splitlines()]
        r += ["  " + inst, f"  {note}"]
    else:
        r.append("no SPICE models in this PDK (digital only)")
    r.append(f"SPICE_USERINIT_DIR={os.environ.get('SPICE_USERINIT_DIR', '(unset)')}")
    tech = os.path.join(path, "libs.tech")
    decks = {
        "magic": f"magic/{name}.magicrc", "netgen LVS setup": f"netgen/{name}_setup.tcl", "xschem": "xschem/xschemrc",
        "KLayout DRC": {"sky130": "klayout/drc/*_mr.drc", "ihp": "klayout/tech/drc/run_drc.py"}.get(
            fam, "klayout/**/drc/[!0-9]*.*drc"),
        "KLayout LVS": "klayout/**/lvs/*.lvs", "LibreLane": "librelane/config.tcl",
        "Xyce": "xyce", "VACASK": "vacask", "openEMS": "openems", "Palace": "palace", "Verilog-A": "verilog-a",
    }
    have, lack = [], []
    for k, pat in decks.items():
        hit = sorted(h for h in glob.glob(os.path.join(tech, pat), recursive=True))
        (have if hit else lack).append(k if not hit else f"{k}: {os.path.relpath(hit[0], path)}")
    r.append("set up for:\n  " + "\n  ".join(have))
    if lack:
        r.append("not in this PDK: " + ", ".join(lack))
    r.append("libraries (libs.ref): " + ", ".join(libraries(path)))
    try:
        lib, d = std_lib_dir(path)
        corners = liberty_corners(d)
        r.append(f"liberty corners of {lib} ({len(corners)}): " + ", ".join(corners[:40]))
        techlef = sorted(glob.glob(os.path.join(d, "techlef", "*.*lef")) + glob.glob(os.path.join(d, "lef", "*tech.lef"))
                         + glob.glob(os.path.join(tech, "techlef", "*.lef")))
        if techlef:
            r.append("tech LEF: " + ", ".join(techlef[:4]))
    except Fail as ex:
        r.append(str(ex))
    r.append("More: what=devices | cells | layers | sections, with find=<text> to filter.")
    return r


def info_sections(path, fam, find, limit):
    """Library sections (.lib <name>) per model file: the corner names a netlist may ask for."""
    files = device_files(path, fam)
    r = []
    for f in sorted(files):
        with open(f, errors="replace") as fh:
            secs = re.findall(r"^\s*\.lib\s+([\w.+-]+)\s*$", fh.read(), re.M | re.I)
        secs = [s for s in dict.fromkeys(secs) if not find or find in s.lower() or find in os.path.basename(f).lower()]
        if secs:
            r.append(f"  {f}: " + " ".join(secs[:limit]))
    if not r:
        raise Fail(f"no .lib sections found{' matching ' + find if find else ''} for PDK {pdk()[0]}")
    return ["model library sections (use as .lib <file> <section>):"] + r


def t_pdk_info(a):
    name, path = pdk()
    if not name or not os.path.isdir(path):
        raise Fail(f"PDK '{name}' is not installed under {os.path.dirname(path)}")
    fam = pdk_family(name)
    what = (a.get("what") or "overview").lower()
    find = str(a.get("find") or "").lower().strip()
    limit = int(a.get("limit") or 60)
    if what == "overview":
        r = overview(name, path, fam)
    elif what == "devices":
        r = info_devices(path, fam, find, limit)
    elif what == "cells":
        r = info_cells(path, find, limit)
    elif what == "layers":
        r = info_layers(find, limit)
    elif what == "sections":
        r = info_sections(path, fam, find, limit)
    else:
        raise Fail("what must be overview, devices, cells, layers or sections")
    if what != "overview":
        r[0] = f"[PDK {name}] " + r[0]
    return {"text": "\n".join(r)}


TOOLS = {"pdk_info": t_pdk_info}
