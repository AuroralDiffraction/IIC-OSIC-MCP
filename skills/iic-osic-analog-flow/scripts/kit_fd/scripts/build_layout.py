#!/usr/bin/env python3
"""
Scripted layout of the fully differential telescopic OTA in magic (sky130A).

  1. gen    : every transistor is generated with the PDK device generator
              (sky130::*_fet_01v8, guard ring with metal1 on its top edge)
  2. build  : parse the generated cells, place them in rows (matched pairs
              mirror-symmetric), add metal2 straps on gate / drain / source /
              body, then route all nets on a 1 um metal3 (vertical) /
              metal4 (horizontal) grid with a maze router, and write <cell>.mag
usage: build_layout.py gen | build
"""
import heapq, json, math, os, re, subprocess, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(__file__))
import design as D

LAY = f"{D.PROJ}/layout"
MAGICRC = "/foss/pdks/sky130A/libs.tech/magic/sky130A.magicrc"
U = 200                     # internal units per um (magscale 1 2)
P = 200                     # routing pitch (1.0 um)

# ----------------------------------------------------------------- floorplan
# rows bottom -> top; each entry (device, mirrored)
# telescopic stack bottom -> top: tail, input pair (+ CMFB sense pairs, left half = outn side),
# NMOS cascodes, PMOS cascodes, PMOS sources (+ CMFB diodes in the middle)
CORE_ROWS = [
    [("MC0B", 0), ("M0", 0), ("MC0A", 1)],
    [("MC4", 0), ("MC3", 0), ("M1", 0), ("M2", 1), ("MC1", 1), ("MC2", 1)],
    [("M3", 0), ("M4", 1)],
    [("M5", 0), ("M6", 1)],
    [("M7A", 0), ("M7B", 0), ("MCD1", 0), ("MCD2", 1), ("M8B", 1), ("M8A", 1)],
]
BIAS_ROWS = [
    [("MB8", 0), ("MB1", 0), ("MB2", 0), ("MB4", 0)],
    [("MB7", 0)],
    [],
    [("MB5", 0)],
    [("MB3", 0), ("MB6", 0)],
]
ROW_GAP = [3.0, 3.0, 6.0, 3.0]     # um between rows (6 um between NMOS and PMOS halves)
DEV_GAP = 1.6                 # um between device extents in a row
BIAS_DEV_GAP = 2.6            # um between bias devices (room for sideways strap extensions)
BIAS_GAP = 5.0                # um between bias block and core
MARGIN = 5.0                  # um routing margin around the devices
MAX_SUPPLY_EXTRA = 6          # extra parallel accesses per supply strap (IR drop on wide sources)
PORTS = list(D.PINS)   # port index = subckt pin order


# ----------------------------------------------------------------- stage 1
def gen():
    os.makedirs(LAY, exist_ok=True)
    tcl = [f"cd {LAY}"]
    for m, (t, *_r) in D.TOPO.items():
        p = D.FINAL[m]
        wf = round(p["W"] / p["nf"], 3)
        mod = D.model(m)
        tcl += [f"load gen_{m} -silent", "box 0 0 0 0",
                f"set p [sky130::{mod}_defaults]",
                f"dict set p w {wf}", f"dict set p l {p['L']}", f"dict set p nf {p['nf']}",
                "dict set p viagt 100",
                f"magic::gencell sky130::{mod} I{m} {{*}}$p",
                f"save gen_{m}"]
    tcl += ["writeall force", "quit -noprompt"]
    open(f"{LAY}/gen.tcl", "w").write("\n".join(tcl) + "\n")
    r = subprocess.run(["magic", "-dnull", "-noconsole", "-rcfile", MAGICRC, "gen.tcl"],
                       cwd=LAY, capture_output=True, text=True)
    print(r.stdout[-1500:], r.stderr[-1500:])


# ----------------------------------------------------------------- parsing
def parse_mag(fn):
    rects, labels, props, uses = defaultdict(list), [], {}, []
    layer = None
    lines = open(fn).read().splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = re.match(r"<< (\w+) >>", ln)
        if m:
            layer = m.group(1)
        elif ln.startswith("rect ") and layer:
            rects[layer].append(tuple(int(v) for v in ln.split()[1:5]))
        elif ln.startswith("rlabel"):
            f = ln.split()
            labels.append((f[1], int(f[2]), int(f[3]), f[-1]))
        elif ln.startswith("string FIXED_BBOX"):
            props["bbox"] = tuple(int(v) for v in ln.split()[2:6])
        elif ln.startswith("use "):
            uses.append(ln.split()[1])
        i += 1
    return rects, labels, props, uses


class Dev:
    """Geometry of one generated transistor cell, in cell coordinates."""
    def __init__(self, name):
        self.name = name
        _, _, _, uses = parse_mag(f"{LAY}/gen_{name}.mag")
        self.cell = uses[0]
        rects, labels, props, _ = parse_mag(f"{LAY}/{self.cell}.mag")
        self.bbox = props["bbox"]
        allr = [r for k, v in rects.items() if k not in ("checkpaint",) for r in v]
        self.ext = (min(r[0] for r in allr), min(r[1] for r in allr),
                    max(r[2] for r in allr), max(r[3] for r in allr))
        self.nwell = rects.get("nwell", [])
        top = self.bbox[3]
        vi = rects["viali"]
        ring = [r for r in vi if abs((r[1] + r[3]) / 2 - top) < 20]
        rest = [r for r in vi if r not in ring]
        self.strips = sorted([r for r in rest if (r[3] - r[1]) >= 60], key=lambda r: r[0])
        pads = [r for r in rest if (r[3] - r[1]) < 60]
        self.gpads = sorted([r for r in pads if (r[1] + r[3]) / 2 > 0], key=lambda r: r[0])
        self.ring = (min(r[0] for r in ring), max(r[2] for r in ring), top)
        assert self.strips and self.gpads, name


def tf(x, y, mir, tx, ty):
    return ((-x if mir else x) + tx, y + ty)


def txr(r, mir, tx, ty):
    x1, y1 = tf(r[0], r[1], mir, tx, ty)
    x2, y2 = tf(r[2], r[3], mir, tx, ty)
    return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


# ----------------------------------------------------------------- stage 2
class Layout:
    def __init__(self):
        self.paint = defaultdict(list)    # layer -> rects (internal units)
        self.uses = []                    # (cell, inst, mir, tx, ty, bbox)
        self.labels = []                  # (layer, rect, text, port index)

    def rect(self, layer, x1, y1, x2, y2):
        self.paint[layer].append((int(round(min(x1, x2))), int(round(min(y1, y2))),
                                  int(round(max(x1, x2))), int(round(max(y1, y2)))))

    def box(self, layer, xc, yc, w, h):
        self.rect(layer, xc - w / 2, yc - h / 2, xc + w / 2, yc + h / 2)

    def write(self, fn, cellname):
        out = ["magic", "tech sky130A", "magscale 1 2", "timestamp 0"]
        order = ["nwell", "metal1", "metal2", "metal3", "metal4", "via1", "via2", "via3"]
        for layer in order:
            if self.paint.get(layer):
                out.append(f"<< {layer} >>")
                out += [f"rect {r[0]} {r[1]} {r[2]} {r[3]}" for r in self.paint[layer]]
        for cell, inst, mir, tx, ty, bb in self.uses:
            out += [f"use {cell}  {inst}", "timestamp 0",
                    f"transform {-1 if mir else 1} 0 {tx} 0 1 {ty}",
                    f"box {bb[0]} {bb[1]} {bb[2]} {bb[3]}"]
        out.append("<< labels >>")
        for layer, r, text, idx in self.labels:
            out.append(f"rlabel {layer} {r[0]} {r[1]} {r[2]} {r[3]} 0 {text}")
            if idx:
                out.append(f"port {idx} nsew signal input")
        out += ["<< properties >>", "<< end >>"]
        open(fn, "w").write("\n".join(out) + "\n")


def place(devs):
    """Return {name: (mir, tx, ty)} in internal units."""
    pos = {}
    y = 0
    core_left = {}
    rows_ext = []
    for ri, (crow, brow) in enumerate(zip(CORE_ROWS, BIAS_ROWS)):
        allrow = crow + brow
        h = max(devs[n].ext[3] - devs[n].ext[1] for n, _ in allrow)
        # core: centred on x = 0
        widths = [devs[n].ext[2] - devs[n].ext[0] for n, _ in crow]
        tot = sum(widths) + DEV_GAP * U * (len(crow) - 1)
        x = -tot / 2
        for (n, mir), w in zip(crow, widths):
            d = devs[n]
            # extent after mirroring
            ex1 = -d.ext[2] if mir else d.ext[0]
            tx = int(round(x - ex1))
            ty = int(round(y - d.ext[1] + (h - (d.ext[3] - d.ext[1])) / 2))
            pos[n] = (mir, tx, ty)
            x += w + DEV_GAP * U
        core_left[ri] = -tot / 2
        rows_ext.append((y, h))
        if ri < len(ROW_GAP):
            y += h + ROW_GAP[ri] * U
    bias_right = min(core_left.values()) - BIAS_GAP * U
    for ri, brow in enumerate(BIAS_ROWS):
        y0, h = rows_ext[ri]
        x = bias_right
        for n, mir in reversed(brow):
            d = devs[n]
            w = d.ext[2] - d.ext[0]
            x -= w
            ex1 = -d.ext[2] if mir else d.ext[0]
            tx = int(round(x - ex1))
            ty = int(round(y0 - d.ext[1] + (h - (d.ext[3] - d.ext[1])) / 2))
            pos[n] = (mir, tx, ty)
            x -= BIAS_DEV_GAP * U
    return pos


def via1_v(L, x, y):
    """via1 on a vertical metal1 strip: metal1 patch extends 0.03 um in y."""
    L.box("via1", x, y, 52, 52); L.box("metal1", x, y, 52, 64)


def via1_h(L, x, y):
    """via1 on a horizontal metal1 pad/bar: metal1 patch extends 0.03 um in x."""
    L.box("via1", x, y, 52, 52); L.box("metal1", x, y, 64, 52)


def terminals(devs, pos, L):
    """Draw straps + via1 for every device terminal; return list of terminals
    (net, y_strap, x1, x2, prefer) in internal units."""
    terms = []
    for n, d in devs.items():
        t, dn, gn, sn, bn = D.TOPO[n]
        mir, tx, ty = pos[n]
        strips = [txr(r, mir, tx, ty) for r in d.strips]
        # role by index in cell coordinates (even: drain side, odd: source side)
        roles = ["D" if i % 2 == 0 else "S" for i in range(len(d.strips))]
        sy1 = min(r[1] for r in strips); sy2 = max(r[3] for r in strips)
        h = (sy2 - sy1) / U
        net_of = {"D": dn, "S": sn}
        for role in ("D", "S"):
            rs = [r for r, ro in zip(strips, roles) if ro == role]
            if h >= 4.8:      # gate/drain/source straps >= 2.4 um apart: may share a column
                ys = sy2 - 2.1 * U if role == "D" else sy2 - 4.5 * U
            elif h >= 3.2:
                ys = sy2 - 0.45 * U if role == "D" else sy1 + 0.45 * U
            else:
                ys = (sy1 + sy2) / 2
            xs = [(r[0] + r[2]) / 2 for r in rs]
            for xc in xs:
                via1_v(L, xc, ys)
            x1, x2 = min(xs) - 40, max(xs) + 40
            # side to extend towards if no grid column falls inside the strap
            cx = (min(r[0] for r in strips) + max(r[2] for r in strips)) / 2
            side = -1 if (sum(xs) / len(xs)) < cx else 1
            terms.append(dict(net=net_of[role], y=ys, x1=x1, x2=x2, side=side, dev=n, kind=role))
        # gate: top pads
        pads = [txr(r, mir, tx, ty) for r in d.gpads]
        gy = (pads[0][1] + pads[0][3]) / 2
        for r in pads:
            via1_h(L, (r[0] + r[2]) / 2, gy)
        terms.append(dict(net=gn, y=gy, x1=min(r[0] for r in pads) - 6, x2=max(r[2] for r in pads) + 6,
                          side=0, dev=n, kind="G"))
        # body: guard-ring top bar
        rx1, rx2, ry = d.ring
        a = tf(rx1, ry, mir, tx, ty); b = tf(rx2, ry, mir, tx, ty)
        bx1, bx2, by = min(a[0], b[0]) + 40, max(a[0], b[0]) - 40, a[1]
        k = max(2, int((bx2 - bx1) / U))
        for i in range(k + 1):
            via1_h(L, bx1 + 20 + (bx2 - bx1 - 40) * i / k, by)
        terms.append(dict(net=bn, y=by, x1=bx1 - 30, x2=bx2 + 30, side=0, dev=n, kind="B"))
    return terms


class Router:
    R_BLOCK = 1.2   # um: m3 keep-out radius around a pin access for other nets

    def __init__(self, x0, y0, x1, y1):
        self.i0, self.j0 = math.floor(x0 / P), math.floor(y0 / P)
        self.ni, self.nj = math.ceil(x1 / P) - self.i0 + 1, math.ceil(y1 / P) - self.j0 + 1
        self.occ = {}       # (layer, i, j) -> net
        self.res = {}       # (layer, i, j) -> net (reservation)
        self.paths = defaultdict(list)

    def X(self, i): return (i + self.i0) * P
    def Y(self, j): return (j + self.j0) * P
    def col(self, x): return round(x / P) - self.i0
    def row(self, y): return round(y / P) - self.j0

    def free(self, node, net):
        o = self.occ.get(node); r = self.res.get(node)
        return (o is None or o == net) and (r is None or r == net)

    def reserve_access(self, net, i, ys):
        jn = self.row(ys)
        for j in range(self.nj):
            if abs(self.Y(j) - ys) <= self.R_BLOCK * U:
                self.res[(0, i, j)] = net
        self.occ[(0, i, jn)] = net
        return (0, i, jn)

    def route(self, net, pins, tree0=None):
        """pins: list of nodes. Sequentially connect to a growing tree (Dijkstra).
        tree0: optional set of nodes already belonging to the net (e.g. a supply rail)."""
        if tree0:
            tree = set(tree0)
            todo = list(pins)
        else:
            tree = {pins[0]}
            self.occ[pins[0]] = net
            todo = pins[1:]
        while todo:
            # pick nearest remaining pin to the tree (manhattan)
            todo.sort(key=lambda p: min(abs(p[1] - t[1]) + abs(p[2] - t[2]) for t in tree))
            tgt = todo.pop(0)
            path = self.dijkstra(net, tree, tgt)
            if path is None:
                return False
            for nd in path:
                self.occ[nd] = net
                tree.add(nd)
            self.paths[net].append(path)
        return True

    def dijkstra(self, net, srcs, tgt):
        dist, prev, pq = {}, {}, []
        for s in srcs:
            dist[s] = 0; heapq.heappush(pq, (abs(s[1] - tgt[1]) + abs(s[2] - tgt[2]), 0, s))
        while pq:
            f, g, u = heapq.heappop(pq)
            if u == tgt:
                path = [u]
                while path[-1] in prev:
                    path.append(prev[path[-1]])
                return path[::-1]
            if g > dist.get(u, 1e18):
                continue
            l, i, j = u
            nbrs = []
            if l == 0:
                nbrs += [((0, i, j - 1), 1), ((0, i, j + 1), 1)]
            else:
                nbrs += [((1, i - 1, j), 1), ((1, i + 1, j), 1)]
            nbrs.append(((1 - l, i, j), 4))
            for v, c in nbrs:
                if not (0 <= v[1] < self.ni and 0 <= v[2] < self.nj):
                    continue
                if not self.free(v, net):
                    continue
                if v[0] != l and not self.free((1 - v[0], v[1], v[2]), net):
                    continue
                ng = g + c
                if ng < dist.get(v, 1e18):
                    dist[v] = ng; prev[v] = u
                    heapq.heappush(pq, (ng + abs(v[1] - tgt[1]) + abs(v[2] - tgt[2]), ng, v))
        return None

    def draw(self, L):
        for net, paths in self.paths.items():
            for path in paths:
                for a, b in zip(path, path[1:]):
                    if a[0] != b[0]:
                        x, y = self.X(a[1]), self.Y(a[2])
                        L.box("via3", x, y, 64, 64); L.box("metal3", x, y, 76, 76); L.box("metal4", x, y, 76, 76)
                    elif a[0] == 0:
                        x = self.X(a[1]); L.rect("metal3", x - 30, min(self.Y(a[2]), self.Y(b[2])) - 30,
                                                 x + 30, max(self.Y(a[2]), self.Y(b[2])) + 30)
                    else:
                        y = self.Y(a[2]); L.rect("metal4", min(self.X(a[1]), self.X(b[1])) - 30, y - 30,
                                                 max(self.X(a[1]), self.X(b[1])) + 30, y + 30)


def build():
    devs = {n: Dev(n) for n in D.TOPO}
    pos = place(devs)
    L = Layout()
    for n, d in devs.items():
        mir, tx, ty = pos[n]
        L.uses.append((d.cell, f"X{n}", mir, tx, ty, d.bbox))
    # device extents (absolute)
    ext = {n: txr(devs[n].ext, *pos[n]) for n in devs}
    X0 = min(e[0] for e in ext.values()); Y0 = min(e[1] for e in ext.values())
    X1 = max(e[2] for e in ext.values()); Y1 = max(e[3] for e in ext.values())
    # merged n-well over all PMOS devices
    pm = [ext[n] for n in devs if D.TOPO[n][0] == "p"]
    nw = (min(e[0] for e in pm), min(e[1] for e in pm), max(e[2] for e in pm), max(e[3] for e in pm))
    L.rect("nwell", *nw)
    terms = terminals(devs, pos, L)
    # routing grid
    m = MARGIN * U
    R = Router(X0 - m, Y0 - m, X1 + m, Y1 + m)
    # supply rails: 3 metal4 tracks merged into one wide rail, VSS at the bottom, VDD at the top
    RAIL_ROWS = {"vss": [0, 1, 2], "vdd": [R.nj - 3, R.nj - 2, R.nj - 1]}
    rails = {}
    for net, rows in RAIL_ROWS.items():
        rails[net] = set()
        for j in rows:
            for i in range(R.ni):
                R.occ[(1, i, j)] = net
                rails[net].add((1, i, j))
        L.rect("metal4", R.X(0) - 30, R.Y(rows[0]) - 30, R.X(R.ni - 1) + 30, R.Y(rows[-1]) + 30)
    # assign one access column per terminal: straps may extend sideways (into the gaps
    # between devices) as long as the extension keeps 0.14 um from other nets' metal2
    m2 = [((t["x1"], t["y"] - 32, t["x2"], t["y"] + 32), t["net"]) for t in terms]
    used = defaultdict(list)    # column -> [(y, net)]
    pins = defaultdict(list)

    def m2_clear(r, net):
        for q, qn in m2:
            if qn == net:
                continue
            if r[0] < q[2] + 28 and r[2] > q[0] - 28 and r[1] < q[3] + 28 and r[3] > q[1] - 28:
                return False
        return True

    def col_ok(i, t):
        if not all(net == t["net"] or abs(y - t["y"]) > 2 * Router.R_BLOCK * U for y, net in used[i]):
            return False
        return all(R.res.get((0, i, j)) in (None, t["net"]) for j in range(R.nj)
                   if abs(R.Y(j) - t["y"]) <= Router.R_BLOCK * U)

    def n_inside(t):
        return sum(1 for i in range(R.ni) if t["x1"] + 40 <= R.X(i) <= t["x2"] - 40)

    for t in sorted(terms, key=lambda t: (n_inside(t), t["x2"] - t["x1"])):
        mid = (t["x1"] + t["x2"]) / 2
        lo, hi = R.col(t["x1"] - 2.4 * U), R.col(t["x2"] + 2.4 * U)
        cands = sorted(range(max(lo, 0), min(hi, R.ni - 1) + 1),
                       key=lambda i: (0 if t["x1"] + 40 <= R.X(i) <= t["x2"] - 40 else 1,
                                      (0 if t["side"] == 0 or (R.X(i) - mid) * t["side"] > 0 else 1),
                                      abs(R.X(i) - mid)))
        ok = None
        for i in cands:
            xc = R.X(i)
            erect = (min(t["x1"], xc - 50), t["y"] - 32, max(t["x2"], xc + 50), t["y"] + 32)
            if col_ok(i, t) and m2_clear(erect, t["net"]):
                ok = i; break
        if ok is None:
            raise RuntimeError(f"no access column for {t}")
        used[ok].append((t["y"], t["net"]))
        xc = R.X(ok)
        erect = (min(t["x1"], xc - 50), t["y"] - 32, max(t["x2"], xc + 50), t["y"] + 32)
        m2.append((erect, t["net"]))
        L.rect("metal2", *erect)
        L.box("via2", xc, t["y"], 56, 56)
        L.box("metal3", xc, t["y"], 76, 180)
        node = R.reserve_access(t["net"], ok, t["y"])
        L.rect("metal3", xc - 38, min(t["y"], R.Y(node[2])) - 38, xc + 38, max(t["y"], R.Y(node[2])) + 38)
        pins[t["net"]].append(node)
        t["node"] = node
        t["col_x"] = xc
        t["extra"] = []
        if t["net"] in ("vdd", "vss"):
            inside = [i for i in range(R.ni) if t["x1"] + 40 <= R.X(i) <= t["x2"] - 40 and abs(i - ok) >= 2]
            inside.sort(key=lambda i: -abs(i - ok))
            for i in inside:
                if len(t["extra"]) >= MAX_SUPPLY_EXTRA:
                    break
                if any(abs(i - e) < 2 for e in t["extra"]) or not col_ok(i, t):
                    continue
                x2c = R.X(i)
                used[i].append((t["y"], t["net"]))
                L.box("via2", x2c, t["y"], 56, 56)
                L.box("metal3", x2c, t["y"], 76, 180)
                nd = R.reserve_access(t["net"], i, t["y"])
                L.rect("metal3", x2c - 38, min(t["y"], R.Y(nd[2])) - 38, x2c + 38, max(t["y"], R.Y(nd[2])) + 38)
                pins[t["net"]].append(nd)
                t["extra"].append(i)
    # I/O ports: nodes on the routing boundary (metal4), labelled
    cx = round(((X0 + X1) / 2) / P) - R.i0
    jmid = lambda y: round(y / P) - R.j0
    rows_y = [(ext[n][1] + ext[n][3]) / 2 for n in ("M0", "M1", "M3", "M5", "M7A")]
    core = [n for row in CORE_ROWS for n, _ in row]
    cx1 = min(ext[n][0] for n in core); cx2 = max(ext[n][2] for n in core)
    jout = jmid((ext["M3"][3] + ext["M5"][1]) / 2)          # gap between NMOS and PMOS halves
    io = {
        "inp":   (1, 0, jmid(rows_y[1])),                       # left edge, input-pair row
        "inn":   (1, R.ni - 1, jmid(rows_y[1])),                # right edge, input-pair row
        "outn":  (1, R.col(cx1 - 2.0 * U), jout),               # symmetric about the core axis
        "outp":  (1, R.col(cx2 + 2.0 * U), jout),
        "vocm":  (1, R.ni - 1, jmid(rows_y[0])),                # right edge, tail row
        "ibias": (1, 0, jmid(rows_y[0])),                       # left edge, tail row
    }
    for k, (net, nd) in enumerate(io.items()):
        pins[net].append(nd)
        R.occ[nd] = net
    # route: signal nets by bounding box, supplies last
    order = sorted([n for n in pins if n not in ("vdd", "vss")],
                   key=lambda n: (max(p[1] for p in pins[n]) - min(p[1] for p in pins[n]))
                   + (max(p[2] for p in pins[n]) - min(p[2] for p in pins[n])))
    failed = []
    for net in ("vss", "vdd"):
        if not R.route(net, list(pins[net]), tree0=rails[net]):
            failed.append(net)
    for net in order:
        if not R.route(net, list(pins[net])):
            failed.append(net)
    R.draw(L)
    acc = []
    for t in terms:
        acc.append((t["node"][1], t["y"], t["net"]))
        acc += [(i, t["y"], t["net"]) for i in t.get("extra", [])]
    for i, y, net in acc:
        for j in range(R.nj):
            if abs(R.Y(j) - y) <= Router.R_BLOCK * U and R.occ.get((0, i, j)) == net:
                L.rect("metal3", R.X(i) - 38, min(y, R.Y(j)) - 38, R.X(i) + 38, max(y, R.Y(j)) + 38)
    for a in range(len(acc)):
        for b in range(a + 1, len(acc)):
            (i1, y1, n1), (i2, y2, n2) = acc[a], acc[b]
            if i1 == i2 and n1 == n2 and abs(y1 - y2) < 2 * Router.R_BLOCK * U + 100:
                L.rect("metal3", R.X(i1) - 38, min(y1, y2) - 38, R.X(i1) + 38, max(y1, y2) + 38)
    for idx, net in enumerate(PORTS, start=1):
        if net in RAIL_ROWS:
            rows = RAIL_ROWS[net]
            xm = R.X(R.ni // 2)
            L.labels.append(("metal4", (xm - 100, R.Y(rows[0]) - 30, xm + 100, R.Y(rows[-1]) + 30), net, idx))
            continue
        l, i, j = io[net]
        x, y = R.X(i), R.Y(j)
        L.box("metal4", x, y, 200, 200)
        L.labels.append(("metal4", (x - 100, y - 100, x + 100, y + 100), net, idx))
    json.dump([{k: (v if not isinstance(v, tuple) else list(v)) for k, v in t.items()} for t in terms],
              open(f"{LAY}/terms.json", "w"), indent=0)
    L.write(f"{LAY}/{D.CELL}.mag", D.CELL)
    info = dict(size_um=((X1 - X0) / U + 2 * MARGIN, (Y1 - Y0) / U + 2 * MARGIN),
                failed=failed, nets={n: len(p) for n, p in pins.items()})
    json.dump(info, open(f"{LAY}/build_info.json", "w"), indent=1)
    print(json.dumps(info))


if __name__ == "__main__":
    {"gen": gen, "build": build}[sys.argv[1]]()
