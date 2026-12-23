#!/usr/bin/env python3
"""Live test of the native tools through the real MCP server (stdio JSON-RPC) and a running container.

Every tool gets a good input and a deliberately broken one: a tool that calls a broken design clean is
worse than no tool. Inputs are small, come from the PDKs or from this file, and are written to
/tmp/iic_mcp_test in the container.

usage: python tests/test_native_tools.py [-k REGEX] [-v]      (needs a running IIC-OSIC-TOOLS container)
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cases import CASES, W, setup

SERVER = Path(__file__).resolve().parent.parent / "server" / "iic_osic_mcp.py"


class Mcp:
    def __init__(self, client="test", **env):
        env = {**os.environ, "IIC_WORKDIR": W, **env}
        self.p = subprocess.Popen([sys.executable, str(SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=env)
        self.n, self.lock, self.waiting, self.beats = 0, threading.Lock(), {}, []
        threading.Thread(target=self.reader, daemon=True).start()
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": client}})

    def reader(self):
        for line in self.p.stdout:
            msg = json.loads(line)
            if "id" not in msg:
                self.beats.append(msg["params"])
                continue
            ev, box = self.waiting.pop(msg["id"])
            box.append(msg)
            ev.set()

    def rpc(self, method, params=None):
        ev, box = threading.Event(), []
        with self.lock:
            self.n += 1
            self.waiting[self.n] = (ev, box)
            req = {"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}
            self.p.stdin.write((json.dumps(req) + "\n").encode())
            self.p.stdin.flush()
        if not ev.wait(900):
            raise TimeoutError(method)
        if "error" in box[0]:
            raise RuntimeError(box[0]["error"])
        return box[0]["result"]

    def call(self, name, /, **args):
        r = self.rpc("tools/call", {"name": name, "arguments": args})
        text = "\n".join(c["text"] for c in r["content"] if c["type"] == "text")
        return text, bool(r["isError"]), sum(c["type"] == "image" for c in r["content"])


def run_case(m, c):
    tool, expect, error, images, args = c
    t0 = time.time()
    try:
        text, is_err, nimg = m.call(tool, **args)
    except Exception as ex:
        return False, f"{type(ex).__name__}: {ex}", time.time() - t0
    why = [f"no match for /{rx}/" for rx in expect if not re.search(rx, text, re.M | re.I)]
    if error is not None and is_err != error:
        why.append(f"isError is {is_err}, expected {error}")
    if images is not None and nimg != images:
        why.append(f"{nimg} images, expected {images}")
    return not why, "; ".join(why) + "\n" + text if why else text, time.time() - t0


def gui_case(m):
    """launch_gui must open its window on the X display that screenshot captures, not on the host's Wayland desktop."""
    # KLayout does not exit on SIGTERM, hence KILL
    t0, name = time.time(), f"gui_{os.getpid()}.gds"
    m.call("run_command", command=f"cp nand.gds {name}", workdir=W)
    text, err, _ = m.call("launch_gui", command=f"exec timeout -s KILL 60 klayout -e {name}", workdir=W, pdk="ihp-sg13g2")
    if not err:
        text, _, _ = m.call("run_command", command=f"for i in $(seq 40); do xwininfo -root -tree | grep -F {name} && break; "
                            f"sleep 0.5; done; pkill -9 -f '[k]layout -e {name}'", workdir=W)
    ok = not err and f"{name} [" in text
    return ok, text if ok else "no KLayout window on the X display\n" + text, time.time() - t0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-k", default="", help="run only cases whose tool name or arguments match this regex")
    ap.add_argument("-v", action="store_true", help="print the result of every case")
    ap.add_argument("-j", type=int, default=8, help="cases run at the same time (default 8)")
    a = ap.parse_args()
    m = Mcp()
    text, err, _ = m.call("environment")
    if err:
        sys.exit("no container: " + text)
    setup(m)
    todo = [c for c in CASES if re.search(a.k, c[0] + " " + json.dumps(c[4]))]
    bad = 0
    with ThreadPoolExecutor(a.j) as ex:
        for c, (ok, info, dt) in zip(todo, ex.map(lambda c: run_case(m, c), todo)):
            bad += not ok
            brief = json.dumps({k: v for k, v in c[4].items()})[:110]
            print(f"{'ok  ' if ok else 'FAIL'} {c[0]:18s} {dt:6.1f} s  {brief}")
            if a.v or not ok:
                print("      " + info[:3500].replace("\n", "\n      "))
    total = len(todo)
    if re.search(a.k, "launch_gui"):
        ok, info, dt = gui_case(m)
        total, bad = total + 1, bad + (not ok)
        print(f"{'ok  ' if ok else 'FAIL'} {'launch_gui':18s} {dt:6.1f} s  window on the X display")
        if a.v or not ok:
            print("      " + info[:3500].replace("\n", "\n      "))
    known = {t["name"] for t in m.rpc("tools/list")["tools"]}
    unknown = {c[0] for c in CASES} - known
    if unknown:
        sys.exit(f"cases for tools the server does not list: {sorted(unknown)}")
    print(f"{total - bad} of {total} cases passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
