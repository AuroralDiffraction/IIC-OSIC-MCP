#!/usr/bin/env python3
"""Test of the search methods on functions with a known optimum. Runs inside the container (needs cma, scipy, sklearn):

    docker cp server/eda_sim_opt.py <container>:/tmp/ ; docker cp tests/test_search.py <container>:/tmp/
    docker exec <container> python3 /tmp/test_search.py
"""
import math
import os
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

# as the simulation manager does; must be set before numpy loads. Otherwise every worker process starts a thread per core
os.environ.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent / "server")]
from eda_sim_opt import Score, Search, Space  # noqa: E402

OPT = [0.31, 0.72, 0.55, 0.44, 0.63, 0.27]


def bowl(u, k):  # smooth, badly scaled, coupled; optimum 0 at OPT
    x = [a - b for a, b in zip(u, OPT)]
    return sum((1 + 9 * i) * v * v for i, v in enumerate(x)) + 4 * (x[0] + x[1]) ** 2


def two_valleys(u, k):  # a wide poor valley (0.5) and a narrower good one (0) far away
    a = sum((v - 0.2) ** 2 for v in u) * 3 + 0.5
    b = sum((v - 0.75) ** 2 for v in u) * 8
    return min(a, b)


def amp(p, t):  # toy amplifier: gain, bandwidth and power trade off; w, l, i; topology 'b' cannot reach the gain
    gain = 20 * math.log10(4000 * math.sqrt(p["w"] / p["i"] * 1e-3) * p["l"] ** 0.8) - (25 if t == "b" else 0)
    bw = 40 * math.sqrt(p["w"] * p["i"]) / p["l"] / (1 + p["w"] / 200)
    return {"gain": gain, "bw": bw, "power": 1.2 * p["i"]}


def drive(search, fn, slots, spaces, score, rng):
    """Asynchronous evaluation: `slots` points in flight, finishing in random order."""
    run, n = [], 0
    while True:
        while len(run) < slots:
            a = search.ask()
            if not a:
                break
            t, u, tag = a
            u = spaces[t].snap(u)
            n += 1
            run.append(({"n": n, "topology": t, "u": u, "params": spaces[t].params(u)}, tag))
        if not run:
            return search.best(), n
        p, tag = run.pop(rng.randrange(len(run)))
        p["metrics"] = fn(p["params"], p["topology"])
        p["cost"] = score.nominal(p["metrics"])
        search.tell(p, tag)


def case(a):
    kind, method, budget, seed = a
    if kind == "edge":  # one parameter, optimum exactly on the limit
        spaces = {"x": Space({"r": [100, 1e5]})}
        score = Score({"f": {"min": 150}}, {"maximize": "r"})
        def fn(p, t):
            return {"f": 159155 / p["r"], "r": p["r"]}
    elif kind.startswith("amp"):
        par = {"w": [1, 500], "l": {"min": 0.13, "max": 5}, "i": [0.01, 100]}
        spaces = {t: Space(par) for t in ("a" if kind == "amp1" else "abcd")}
        score = Score({"gain": {"min": 60}, "bw": {"min": 300}}, {"minimize": "power"})
        def fn(p, t):
            return amp(p, "b" if t != "a" else "a")
    else:
        f = {"bowl": bowl, "valleys": two_valleys}[kind]
        spaces = {"x": Space({f"p{i}": [0, 1] for i in range(6)})}
        score = Score({}, {"minimize": "f"})
        def fn(p, t):
            return {"f": f([p[f"p{i}"] for i in range(6)], 0)}
    s = Search(spaces, score, method, budget, 10, seed)
    b, n = drive(s, fn, 10, spaces, score, random.Random(seed))
    return kind, method, budget, seed, n, b["cost"], b["topology"]


def main():
    lim = {("bowl", "auto", 400): 1e-3, ("bowl", "cmaes", 400): 2e-3, ("bowl", "bayes", 90): 0.05, ("bowl", "local", 200): 1e-2,
           ("bowl", "explore", 200): 3, ("valleys", "auto", 400): 0.02, ("amp", "auto", 300): None, ("amp1", "bayes", 60): None, ("edge", "auto", 60): None}
    # optimum of amp by dense search
    ref = min(p["power"] for p in (amp({"w": 500 ** (a / 60), "l": 0.13 * (5 / 0.13) ** (b / 60), "i": 0.01 * 1e4 ** (c / 180)}, "a")
                                   for a in range(61) for b in range(61) for c in range(181)) if p["gain"] >= 60 and p["bw"] >= 300)
    jobs = [(*k, s) for k in lim for s in range(8)]
    t0, bad = time.time(), 0
    with ProcessPoolExecutor(14) as ex:
        res = list(ex.map(case, jobs))
    for (kind, method, budget), limit in lim.items():
        r = [x for x in res if x[:3] == (kind, method, budget)]
        if kind == "edge":
            ok = [x[5][0] == 0 and -x[5][1] > 0.98 * 1061 for x in r]
        elif kind.startswith("amp"):
            ok = [x[6] == "a" and x[5][0] == 0 and x[5][1] < 1.07 * ref for x in r]
        else:
            ok = [x[5][1] < limit for x in r]
        good = sum(ok) >= (6 if kind == "valleys" else 8)
        bad += not good and 1
        print(f"{'ok  ' if good else 'FAIL'} {kind:8s} {method:8s} budget {budget}: best " +
              ", ".join(f"{x[5][1]:.3g}{'' if x[5][0] == 0 else '(infeasible)'}@{x[4]}" for x in r) +
              (f"  (optimum {ref:.3g})" if kind.startswith("amp") else ""))
    print(f"{time.time() - t0:.0f} s")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
