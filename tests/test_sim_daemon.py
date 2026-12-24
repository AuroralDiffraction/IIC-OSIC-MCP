#!/usr/bin/env python3
"""Live test of the simulation manager through real MCP servers, each one an agent of its own.

Every scenario has its own simulation folder, so its own manager, and they run at the same time.

usage: python tests/test_sim_daemon.py [-k REGEX]      (needs a running IIC-OSIC-TOOLS container)
"""
import argparse
import json
import re
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from test_native_tools import Mcp

ROOT = "/tmp/iic_simtest"
RC = """* rc
.param r=1k c=1n
v1 in 0 dc 0 ac 1
r1 in out {r}
c1 out 0 {c}
.ac dec 20 1 1g
.meas ac f3 when vdb(out)=-3.0103
.end
"""


class Case:
    def __init__(self, name):
        self.dir, self.agents = f"{ROOT}/{name}", []

    def agent(self, client="test", **env):
        m = Mcp(client, IIC_SIM_DIR=self.dir, IIC_WORKDIR="/tmp", **env)
        self.agents.append(m)
        return m

    def sh(self, cmd):
        """Command in the container; $RT is the manager's runtime folder, $D the simulation folder."""
        import iic_osic_mcp as srv
        pre = f"D={self.dir}; RT=/tmp/iic_sim_$(id -u)_$(printf %s $D | sha256sum | cut -c1-8); "
        r = subprocess.run([srv.DOCKER, "exec", srv.find_container(), "bash", "-c", pre + cmd], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL)
        return (r.stdout + r.stderr).strip()

    def pid(self):
        return self.sh("cat $RT/manager.lock")

    def runners(self):
        return int(self.sh("ps -eo args | grep -c \"[e]da_simd.py exec $D/\""))

    def close(self):
        for m in self.agents:
            m.p.kill()
        self.sh("kill -9 $(cat $RT/manager.lock); ps -eo pid,args | grep \"[e]da_simd.py\" | grep -e $D -e $RT | "
                "awk '{print $1}' | xargs -r kill -9; sleep 0.3; rm -rf $D $RT")


def ok(cond, text=""):
    if not cond:
        raise AssertionError(text)


def has(text, *rx):
    for r in rx:
        ok(re.search(r, text, re.M), f"no match for /{r}/ in:\n{text}")


def good(res):
    ok(not res[1], res[0])
    return res[0]


def t_basic(c):
    """Results are right, a wrong parameter is refused at once, news reach the results of other tools."""
    m = c.agent()
    has(good(m.call("sim_submit", netlist_text=RC, name="rc", param_sets=[{"r": "1k"}, {"r": "2k"}],
                    corners={"a": {}, "b": {"params": {"c": "2n"}}},
                    measure=[{"kind": "ac", "signal": "out", "name": "h"}], derive={"tau": "1/(2*pi*f3)"})), "queued 4 runs")
    t = good(m.call("sim_wait", ids=["rc"]))
    has(t, r"rc\.1 +done +a +1k +159\.2k", r"rc\.4 +done +b +2k +39\.79k", "tau")
    text, err, _ = m.call("sim_submit", netlist_text=RC, params={"rr": 1})
    ok(err, text)
    has(text, "parameter rr is not in the netlist")
    text, err, _ = m.call("sim_submit", netlist_text=RC.replace("c1 out 0 {c}", "c1 out 0 {nope}"), name="broken")
    has(m.call("sim_wait", ids=["broken"])[0], "failed", "nope")
    good(m.call("sim_submit", command="true", name="quick"))
    time.sleep(1)
    has(good(m.call("read_file", path="/etc/hostname")), r"\[simulation manager\] 1 simulation finished \(\d ok\): quick\.1")
    ok("simulation manager" not in good(m.call("read_file", path="/etc/hostname")), "told twice")
    has(good(m.call("sim_results", ids=["rc"], sort="-f3", limit=1)), r"4 results", r"rc\.1")
    good(m.call("sim_submit", command="for i in $(seq 16); do echo k$i = $i; done", name="wide"))
    has(good(m.call("sim_wait", ids=["wide"])), r"not in this table: k15, k16;")
    has(good(m.call("sim_results", ids=["wide"])), r"not in this table: k15, k16;")
    t = good(m.call("sim_results", ids=["wide"], metrics=["k16"]))
    ok("not in this table" not in t and "k16" in t, t)


def t_wait(c):
    """Waiting: early return, any, progress messages, cancellation, and no leftover process when the client dies."""
    m = c.agent(IIC_WAIT_S="2")
    good(m.call("sim_submit", command="sleep $s", name="z", param_sets=[{"s": 0.2}, {"s": 13}, {"s": 40}]))
    has(good(m.call("sim_wait", ids=["z"], mode="any")), r"finished so far: 1 of 3", r"z\.1 +done")
    t0 = time.time()
    has(good(m.call("sim_wait", ids=["z.2"])), "STILL RUNNING after 2 s")
    ok(time.time() - t0 < 5, "early return too late")
    r = m.rpc("tools/call", {"name": "sim_wait", "arguments": {"ids": ["z.2"], "timeout_s": 60}, "_meta": {"progressToken": "p"}})
    has(r["content"][0]["text"], r"finished: 1 of 1")
    v = [b["progress"] for b in m.beats]
    ok(len(v) >= 2 and v == sorted(set(v)) and "0/1 runs finished" in m.beats[-1]["message"], str(m.beats))
    waiters = ("for p in $(pgrep -f 'eda_helper.py sim_wait'); do tr '\\0' '\\n' < /proc/$p/environ 2>/dev/null | "
               "grep -x IIC_SIM_DIR=$D; done | wc -l")
    before = int(c.sh(waiters))
    for how in ("cancel", "kill"):
        a = c.agent(IIC_WAIT_S="100")
        req = {"jsonrpc": "2.0", "id": 77, "method": "tools/call", "params": {"name": "sim_wait", "arguments": {"ids": ["z.3"]}}}
        a.p.stdin.write((json.dumps(req) + "\n").encode())
        a.p.stdin.flush()
        time.sleep(1.5)
        ok(int(c.sh(waiters)) > before, "the wait did not start")
        if how == "cancel":
            a.p.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":77}}\n')
            a.p.stdin.flush()
        else:
            a.p.kill()
        time.sleep(1.5)
        ok(int(c.sh(waiters)) == before, f"{how}: the wait is still there")
    ok(c.runners() == 1, "cancelling the wait must not stop the simulation")
    # the container side with its open stdin must end cleanly: an abort at exit leaves a core dump per wait
    rc = c.sh("a=$(echo '{\"ids\": [\"z.3\"], \"timeout_s\": 1, \"_watch_stdin\": true}' | base64 -w0); sleep 6 | "
              "python3 $(ls -td /tmp/iic_mcp/eda_*/ | head -1)eda_helper.py sim_wait $a > /dev/null 2>&1; echo ${PIPESTATUS[1]}")
    ok(rc.strip().splitlines()[-1] == "0", f"sim_wait ended with {rc}")


def t_two_agents(c):
    """Both start the manager at the same moment; limit, turns, ownership."""
    a, b = c.agent("claude-code", IIC_SIM_SLOTS="4"), c.agent("codex", IIC_SIM_SLOTS="4")
    with ThreadPoolExecutor(2) as ex:
        list(ex.map(lambda x: good(x[0].call("sim_submit", command="sleep 1.5", name=x[1], param_sets=[{}] * x[2])),
                    [(a, "big", 12), (b, "small", 4)]))
    ok(int(c.sh("grep -c 'started, pid' $RT/manager.log")) == 1, "two managers were started")
    top = 0
    for _ in range(6):
        top = max(top, c.runners())
        time.sleep(0.2)
    ok(top == 4, f"{top} at once, limit 4")
    has(good(a.call("sim_status", all_agents=True)), r"claude-code-\w{4} \(you\): \d", r"codex-\w{4}: \d")
    text, err, _ = b.call("sim_stop", ids=["big"])
    ok(err, text)
    has(text, "started by another agent")
    t0 = time.time()
    good(b.call("sim_wait", ids=["small"]))
    has(good(b.call("sim_status", ids=["big"])), r"big\.\d+ +(queued|running)")  # took turns, not first come first served
    has(good(b.call("sim_stop", ids=["big"], force=True)), "stopped")
    ok(time.time() - t0 < 12, "no turns")


def t_manager_crash(c):
    """kill -9: the runs go on, the next manager collects them and starts the queued ones."""
    m = c.agent(IIC_SIM_SLOTS="3")
    good(m.call("sim_submit", command="sleep 2; echo v = $x", name="r", param_sets=[{"x": i} for i in range(6)]))
    time.sleep(0.7)
    old = c.pid()
    c.sh(f"kill -9 {old}")
    ok(c.runners() == 3, "the runners died with the manager")
    t = good(m.call("sim_wait", ids=["r"]))
    has(t, "finished: 6 of 6", *(rf"r\.{i + 1} +done +{i} +{i} " for i in range(6)))
    ok(c.pid() != old, "no new manager")
    # a wait that is open while the manager dies carries on with the next one
    good(m.call("sim_submit", command="sleep 3; echo v = 1", name="w"))
    with ThreadPoolExecutor(1) as ex:
        f = ex.submit(m.call, "sim_wait", ids=["w"])
        time.sleep(1.2)
        c.sh("kill -9 $(cat $RT/manager.lock)")
        has(good(f.result()), r"w\.1 +done")


def t_restart(c):
    """Container restart: everything dies at once. Finished results stay, interrupted runs are done again."""
    m = c.agent(IIC_SIM_SLOTS="2")
    good(m.call("sim_submit", command="echo $x >> $WORKDIR/count_$x; sleep $x; echo v = $x", name="q", workdir=c_work(c),
                param_sets=[{"x": 0}, {"x": 3}]))
    good(m.call("sim_wait", ids=["q.1"]))
    c.sh("ps -eo pid,args | grep '[e]da_simd.py' | grep -e $D | awk '{print -$1}' | xargs -r kill -9 --; "
         "kill -9 $(cat $RT/manager.lock); rm -f $RT/sock")
    ok(c.runners() == 0, "still running")
    has(good(m.call("sim_wait", ids=["q"])), "finished: 2 of 2", r"q\.2 +done +3 +3")
    ok(c.sh(f"cat {ROOT}/restart_w/count_0 | wc -l") == "1", "a finished run was repeated")


def c_work(c):
    c.sh(f"rm -rf {ROOT}/restart_w; mkdir -p {ROOT}/restart_w")
    return f"{ROOT}/restart_w"


def t_hung(c):
    """A manager that holds its lock but does not answer is replaced."""
    m = c.agent()
    good(m.call("sim_submit", command="echo v = 1", name="h"))
    good(m.call("sim_wait", ids=["h"]))
    old = c.pid()
    c.sh(f"kill -STOP {old}")
    good(m.call("sim_submit", command="echo v = 2", name="h"))
    has(good(m.call("sim_wait", ids=["h"])), "finished: 1 of 1", r"h\.2 +done +2")
    ok(c.pid() != old, "still the hung one")


def t_direct(c):
    """No manager possible: runs start directly, keep the limit, and a later manager adopts them."""
    m = c.agent(IIC_SIM_NO_MANAGER="1", IIC_SIM_SLOTS="2")
    has(good(m.call("sim_submit", command="sleep 2; echo v = $x", name="d", param_sets=[{"x": i} for i in range(4)])),
        "not available", "directly")
    time.sleep(1.6)
    ok(c.runners() == 2, f"{c.runners()} at once, limit 2")
    text, err, _ = m.call("study_start", name="s", command="echo f = {{x}}", params={"x": [0, 1]}, objective={"minimize": "f"})
    ok(err, text)
    has(text, "studies need the simulation manager", "Single runs still work")
    has(good(m.call("sim_wait", ids=["d.1", "d.2"], mode="any")), r"d\.\d +done")
    n = c.agent(IIC_SIM_SLOTS="2")
    has(good(n.call("sim_wait", ids=["d"])), "finished: 4 of 4")
    ok(int(c.sh("ls $D/runs | wc -l")) == 4, "runs were duplicated")


BOWL = "python3 -c 'x,y,z={{x}},{{y}},{{z}}; print(\"f =\", (x-3)**2+4*(y-40)**2/1600+(z-0.5)**2+1); print(\"g =\", x+z)'"


def t_study(c):
    """Finds a known optimum with a constraint, survives a manager crash, can be steered and taken over."""
    m = c.agent(IIC_SIM_SLOTS="10")
    good(m.call("study_start", name="bowl", command="sleep 0.3; " + BOWL, budget=70, seed=5, specs={"g": {"max": 3}},
                params={"x": [0, 10], "y": {"min": 1, "max": 1000, "step": 1}, "z": [0, 1]}, objective={"minimize": "f"}))
    time.sleep(2)
    c.sh("kill -9 $(cat $RT/manager.lock)")
    has(good(m.call("sim_wait", ids=["bowl"])), r"70 of 70 points", "ALL SPECS MET")
    ns = json.loads("[" + c.sh("jq -c .n $D/studies/bowl/points.jsonl | paste -sd,") + "]")
    ok(sorted(ns) == list(range(1, 71)), f"points lost or repeated: {sorted(ns)}")
    best = json.loads(c.sh("cat $D/studies/bowl/best/point.json"))
    # optimum on the constraint x + z = 3: x = 2.75, z = 0.25, f = 1.125
    ok(best["metrics"]["f"] < 1.15, f"optimum missed: {best['metrics']}")
    t = good(m.call("study_status", name="bowl"))
    has(t, "best points", "search", "history")
    o = c.agent("other")
    text, err, _ = o.call("study_update", name="bowl", budget=80)
    ok(err, text)
    good(o.call("study_update", name="bowl", action="adopt"))
    has(good(o.call("study_update", name="bowl", specs={"g": {"max": 2}}, budget=120)), "running")
    has(good(o.call("sim_wait", ids=["bowl"])), "ALL SPECS MET")
    best = json.loads(c.sh("cat $D/studies/bowl/best/point.json"))
    ok(best["metrics"]["g"] <= 2 and best["metrics"]["f"] < 2.36, f"after the change: {best['metrics']}")  # x = 2, z = 0: 2.25
    good(o.call("study_update", name="bowl", add_points=[{"x": 1.75, "y": 40, "z": 0.25}]))
    good(o.call("sim_wait", ids=["bowl"]))
    has(c.sh("tail -1 $D/studies/bowl/points.jsonl"), '"x": 1.75')
    ok(c.sh("ls $RT/work | wc -l") == "0", "scratch folders left behind")


def t_study_corners(c):
    """Corners: the winner is verified in all of them; a study that cannot succeed says so; failures are explained."""
    m = c.agent(IIC_SIM_SLOTS="8")
    good(m.call("study_start", name="rc", netlist_text=RC, params={"r": ["100", "100k"]}, seed=1, budget=40,
                corners={"typ": {}, "slow": {"params": {"c": "1.5n"}}, "fast": {"params": {"c": "0.7n"}}},
                specs={"f3": {"min": "100k"}}, objective={"maximize": "r"}, derive={"r": "r", "tau": "r*c"}))
    good(m.call("study_start", name="never", command="echo f = {{x}}", params={"x": [0, 1]}, specs={"f": {"min": 2}}, budget=12))
    good(m.call("study_start", name="typo", command="echo f = {{x}}", params={"x": [0, 1]}, objective={"minimize": "power"},
                budget=200, method="bayes"))
    good(m.call("study_start", name="fails", command="echo boom $x; exit 1", params={"x": [0, 1]}, objective={"minimize": "f"},
                budget=6))
    t = good(m.call("sim_wait", ids=["rc"]))
    has(t, "ALL SPECS MET", "corners simulated: typ, slow, fast")
    best = json.loads(c.sh("cat $D/studies/rc/best/point.json"))
    r = float(best["params"]["r"])  # exact: 1/(2 pi 1.5n 100k) = 1061 ohm
    ok(1000 < r <= 1062, f"r = {r}, expected just below 1061")
    ok(abs(best["metrics"]["tau"] - r * 1e-9) < 1e-9, "derive must see the constants of the netlist")
    t = good(m.call("sim_wait", ids=["typo"]))
    has(t, "failed", "power never measured")
    ok(not re.search(r"200 of 200", t), "a study without its metric must not use up its budget")
    has(good(m.call("sim_wait", ids=["never"])), "SPECS NOT MET", "MISSED")
    has(good(m.call("study_status", name="never")), r"AT THE EDGE OF THE RANGE: x \(max\)")
    # the answer to a change of specs already judges the known points by the new ones
    has(good(m.call("study_update", name="never", specs={"f": {"min": 0}}, budget=20)), "ALL SPECS MET")
    good(m.call("sim_wait", ids=["never"]))
    has(good(m.call("study_update", name="never", specs={"f": {"min": 2}}, budget=30)), "SPECS NOT MET", "MISSED")
    good(m.call("sim_wait", ids=["fails"]))
    has(good(m.call("study_status", name="fails")), "6 failed", "6x exit code 1: boom")
    good(m.call("study_start", name="dead", command="exit 1", params={"x": [0, 1]}, objective={"minimize": "f"}, budget=300))
    t = good(m.call("sim_wait", ids=["dead"]))
    has(t, "failed", "every simulation fails")
    ok("300 of 300" not in t, "a study of failures must not use up its budget")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-k", default="", help="run only scenarios whose name matches this regex")
    a = ap.parse_args()
    tests = [(n[2:], f) for n, f in globals().items() if n.startswith("t_") and re.search(a.k, n[2:])]

    def one(t):
        c, t0 = Case(t[0]), time.time()
        try:
            t[1](c)
            why = ""
        except Exception as ex:
            why = "".join(traceback.format_exception(ex)[-2:])[-3000:] + "\n--- manager.log ---\n" + c.sh("tail -15 $RT/manager.log")
        finally:
            c.close()
        return why, time.time() - t0
    bad = 0
    with ThreadPoolExecutor(12) as ex:
        for (name, f), (why, dt) in zip(tests, ex.map(one, tests)):
            bad += bool(why)
            print(f"{'FAIL' if why else 'ok  '} {name:14s} {dt:5.1f} s  {f.__doc__}" + (f"\n{why}" if why else ""))
    print(f"{len(tests) - bad} of {len(tests)} scenarios passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent / "server"))
    main()
