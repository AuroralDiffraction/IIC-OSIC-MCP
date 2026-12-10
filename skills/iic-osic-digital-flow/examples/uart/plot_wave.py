#!/usr/bin/env python3
"""Plot UART waveforms from the RTL simulation VCD (no external VCD library needed).
Usage: plot_wave.py <tb_uart.vcd> <out.png>
Shows the first two TX frames sent at div=1 (3.125 Mbaud, 8O1, test T5) and
the decoded bit fields, plus TX FIFO level and the 16x tick."""
import sys, re
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

vcd, out = sys.argv[1], sys.argv[2]
want = {
    "tb_uart.txd": "txd",
    "tb_uart.dut.tick16": "tick16",
    "tb_uart.dut.u_tx.state": "tx_state",
    "tb_uart.dut.u_txf.count": "tx_count",
    "tb_uart.cur_div": "div",
    "tb_uart.dut.u_tx.fifo_rd": "tx_pop",
}
ids, scope, ts = {}, [], 1e-3          # timescale -> ns
with open(vcd) as f:
    for line in f:
        t = line.split()
        if not t:
            continue
        if t[0] == "$timescale":
            s = line + (next(f) if "$end" not in line else "")
            m = re.search(r"(\d+)\s*(s|ms|us|ns|ps|fs)", s)
            ts = int(m.group(1)) * {"s": 1e9, "ms": 1e6, "us": 1e3, "ns": 1, "ps": 1e-3, "fs": 1e-6}[m.group(2)]
        elif t[0] == "$scope":
            scope.append(t[2])
        elif t[0] == "$upscope":
            scope.pop()
        elif t[0] == "$var":
            full = ".".join(scope + [t[4]])
            if full in want:
                ids.setdefault(t[3], []).append(want[full])
        elif t[0] == "$enddefinitions":
            break
    data = {v: ([], []) for v in want.values()}
    now = 0.0
    for line in f:
        c = line[0]
        if c == "#":
            now = int(line[1:]) * ts
        elif c in "01xz" and line[1:].strip() in ids:
            for n in ids[line[1:].strip()]:
                data[n][0].append(now); data[n][1].append(1 if c == "1" else 0)
        elif c == "b":
            val, ident = line[1:].split()
            if ident in ids:
                v = int(val, 2) if set(val) <= {"0", "1"} else 0
                for n in ids[ident]:
                    data[n][0].append(now); data[n][1].append(v)

def value_at(name, t):
    tt, vv = data[name]
    v = vv[0] if vv else 0
    for a, b in zip(tt, vv):
        if a > t:
            break
        v = b
    return v

# window: first TX falling edge after div becomes 1
t_div1 = next(a for a, b in zip(*data["div"]) if b == 1)
tx_t, tx_v = data["txd"]
t0 = next(a for a, b in zip(tx_t, tx_v) if a > t_div1 and b == 0) - 300
tbit = 16 * 1 * 20.0
t1 = t0 + 2 * 11 * tbit + 700

def step(name, ax, color, label):
    tt, vv = data[name]
    xs, ys = [t0], [value_at(name, t0)]
    for a, b in zip(tt, vv):
        if t0 < a < t1:
            xs += [a, a]; ys += [ys[-1], b]
    xs.append(t1); ys.append(ys[-1])
    ax.plot([(x - t0) / 1000 for x in xs], ys, color=color, lw=1.4, drawstyle="default")
    ax.set_ylabel(label, rotation=0, ha="right", va="center", fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)

fig, axs = plt.subplots(4, 1, figsize=(11, 5.6), sharex=True,
                        gridspec_kw={"height_ratios": [1.4, 1, 1, 0.6]})
step("txd", axs[0], "#1f4e79", "txd")
axs[0].set_ylim(-0.3, 1.5); axs[0].set_yticks([0, 1])
# annotate bit fields of the two frames
fstart = [a for a, b in zip(tx_t, tx_v) if t0 < a < t1 and b == 0]
frames = []
for fs in fstart:
    if not frames or fs - frames[-1] > 10 * tbit:
        frames.append(fs)
names = ["S", "d0", "d1", "d2", "d3", "d4", "d5", "d6", "d7", "P", "T"]
frames = [fs for fs in frames if fs + 11 * tbit <= t1 + 1]
for fs in frames:
    for k, nm in enumerate(names):
        x = (fs + (k + 0.5) * tbit - t0) / 1000
        axs[0].text(x, 1.25, nm, ha="center", fontsize=7, color="#444")
        axs[0].axvline((fs + k * tbit - t0) / 1000, color="#ddd", lw=0.6, zorder=0)
step("tx_state", axs[1], "#c55a11", "TX state")
axs[1].set_yticks([0, 1, 2, 3, 4]); axs[1].set_yticklabels(["IDLE", "START", "DATA", "PAR", "STOP"], fontsize=7)
step("tx_count", axs[2], "#548235", "TX FIFO\nlevel")
step("tick16", axs[3], "#7f7f7f", "tick16\n(1/clk at div=1)")
axs[3].set_yticks([]); axs[0].set_xlim(-0.35, (t1 - t0) / 1000)
axs[3].set_xlabel("time from first start bit (µs)   —   div = 1, 3.125 Mbaud, 8O1, bytes 0x01, 0x02")
fig.suptitle("RTL simulation: transmitter output (test T5)", fontsize=11)
fig.tight_layout()
fig.savefig(out, dpi=150)
print("wrote", out, "window", t0, t1, "frames", len(frames))
