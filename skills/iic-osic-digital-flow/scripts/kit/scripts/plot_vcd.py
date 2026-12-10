#!/usr/bin/env python3
"""Plot selected signals of a VCD as a timing diagram (no VCD library needed).
Usage: plot_vcd.py <file.vcd> <out.png> <t0_ns> <t1_ns> <sig>[=label] [<sig>[=label] ...]
  sig is the full hierarchical name, e.g. tb.dut.u_tx.state=TX_state
  Single bits draw as logic traces, vectors as stepped integer values.
Example: plot_vcd.py sim/tb_uart.vcd report/img/wave.png 3157000 3165000 tb_uart.txd=txd tb_uart.dut.u_tx.state"""
import sys, re
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

vcd, out, t0, t1 = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
want, labels = {}, {}
for a in sys.argv[5:]:
    name, _, lab = a.partition("=")
    want[name] = name; labels[name] = lab or name.split(".")[-1]
ids, scope, ts, width = {}, [], 1e-3, {}
data = {n: ([], []) for n in want}
with open(vcd) as f:
    for line in f:
        t = line.split()
        if not t:
            continue
        if t[0] == "$timescale":
            s = line + ("" if "$end" in line else next(f))
            m = re.search(r"(\d+)\s*(s|ms|us|ns|ps|fs)", s)
            ts = int(m.group(1)) * {"s": 1e9, "ms": 1e6, "us": 1e3, "ns": 1, "ps": 1e-3, "fs": 1e-6}[m.group(2)]
        elif t[0] == "$scope":
            scope.append(t[2])
        elif t[0] == "$upscope":
            scope.pop()
        elif t[0] == "$var":
            full = ".".join(scope + [t[4]])
            if full in want:
                ids.setdefault(t[3], []).append(full); width[full] = int(t[2])
        elif t[0] == "$enddefinitions":
            break
    missing = set(want) - set(width)
    if missing:
        sys.exit(f"signals not in VCD: {sorted(missing)}")
    now = 0.0
    for line in f:
        c = line[0]
        if c == "#":
            now = int(line[1:]) * ts
            if now > t1:
                break
        elif c in "01xzXZ" and line[1:].strip() in ids:
            for n in ids[line[1:].strip()]:
                data[n][0].append(now); data[n][1].append(1 if c == "1" else 0)
        elif c in "bB":
            val, ident = line[1:].split()
            if ident in ids:
                v = int(val, 2) if set(val) <= {"0", "1"} else 0
                for n in ids[ident]:
                    data[n][0].append(now); data[n][1].append(v)

fig, axs = plt.subplots(len(want), 1, figsize=(11, 0.9 + 0.9 * len(want)), sharex=True, squeeze=False)
for ax, n in zip(axs[:, 0], want):
    tt, vv = data[n]
    v0 = 0
    for a, b in zip(tt, vv):
        if a > t0:
            break
        v0 = b
    xs, ys = [t0], [v0]
    for a, b in zip(tt, vv):
        if t0 < a < t1:
            xs += [a, a]; ys += [ys[-1], b]
    xs.append(t1); ys.append(ys[-1])
    ax.plot([(x - t0) / 1000 for x in xs], ys, lw=1.3)
    ax.set_ylabel(labels[n], rotation=0, ha="right", va="center", fontsize=9)
    if width[n] == 1:
        ax.set_yticks([0, 1]); ax.set_ylim(-0.2, 1.2)
    ax.spines[["top", "right"]].set_visible(False)
axs[-1, 0].set_xlabel(f"time from {t0:.0f} ns (µs)")
fig.tight_layout()
fig.savefig(out, dpi=150)
print("wrote", out)
