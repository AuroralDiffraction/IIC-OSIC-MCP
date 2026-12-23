"""Search algorithms of the simulation manager (eda_simd.py). Knows nothing about simulators: parameters live in the unit
cube, results come back as metrics, and every method ranks points by the same cost tuple.

  explore  scrambled Sobol points, equal budget per topology, weak topologies dropped in rounds (successive halving)
  cmaes    CMA-ES from a good start point: many quick simulations, about 5-30 parameters
  bayes    Gaussian process with expected improvement, batched: slow simulations, up to about 20 parameters
  local    sensitivities from +/- nudges of every parameter, then steps along the best predicted direction
  auto     explore -> cmaes or bayes from two distant start points, restarts on stagnation -> local
"""
import math
import random
import re
from concurrent.futures import BrokenExecutor

TOOLS = {}
SI = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "a": 1e-18}
WORST = (9, 0.0)


try:
    from eda_helper import Fail as Bad
except ImportError:  # used on its own, as in the tests
    class Bad(Exception):
        """An error in the study description."""


def si(v, what="value"):
    """Number or SPICE number ('0.5u', '1meg') as a float."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    m = re.match(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*(meg|[tgkmunpfa])?[a-z]*\s*$", str(v), re.I)
    if not m:
        raise Bad(f"{what} must be a number such as 0.5u, got {v!r}")
    return float(m.group(1)) * SI.get((m.group(2) or "").lower(), 1.0)


# ---------------------------------------------------------------- parameters

class Param:
    def __init__(self, name, spec):
        self.name, self.choices, self.step, self.log = name, None, None, False
        if isinstance(spec, (list, tuple)):
            spec = {"min": spec[0], "max": spec[1]} if len(spec) == 2 and not isinstance(spec[0], bool) else \
                {"choices": list(spec)}
        if not isinstance(spec, dict):
            raise Bad(f"parameter {name}: give [min, max] or {{min, max, log, step}} or {{choices: [...]}}")
        if spec.get("choices"):
            self.choices = list(spec["choices"])
            return
        if "min" not in spec or "max" not in spec:
            raise Bad(f"parameter {name} needs min and max, or choices")
        self.lo, self.hi = si(spec["min"], f"{name} min"), si(spec["max"], f"{name} max")
        if not self.lo < self.hi:
            raise Bad(f"parameter {name}: min must be smaller than max")
        # sizes and currents act by ratio: a wide positive range is searched on a log scale unless told otherwise
        self.log = bool(spec.get("log", self.lo > 0 and self.hi / self.lo >= 10))
        if self.log and self.lo <= 0:
            raise Bad(f"parameter {name}: log scale needs min > 0")
        self.step = si(spec["step"], f"{name} step") if spec.get("step") else (1.0 if spec.get("int") else None)

    def value(self, u):
        u = min(1.0, max(0.0, float(u)))
        if self.choices:
            return self.choices[min(len(self.choices) - 1, int(u * len(self.choices)))]
        v = self.lo * (self.hi / self.lo) ** u if self.log else self.lo + u * (self.hi - self.lo)
        if self.step:
            n = math.floor((self.hi - self.lo) / self.step + 1e-9)
            v = self.lo + min(n, max(0, round((v - self.lo) / self.step))) * self.step
        v = float(f"{v:.6g}")
        return int(v) if v == int(v) and abs(v) < 1e9 else v

    def unit(self, v):
        if self.choices:
            hit = [i for i, c in enumerate(self.choices) if str(c) == str(v)]
            if not hit:
                raise Bad(f"parameter {self.name}: {v!r} is not one of {self.choices}")
            return (hit[0] + 0.5) / len(self.choices)
        v = min(self.hi, max(self.lo, si(v, self.name)))
        return math.log(v / self.lo) / math.log(self.hi / self.lo) if self.log else (v - self.lo) / (self.hi - self.lo)

    def edge(self, v):
        """'min' or 'max' if the value sits within 1 % of a limit of the range."""
        if self.choices:
            return ""
        u = self.unit(v)
        return "min" if u < 0.01 else "max" if u > 0.99 else ""


class Space:
    def __init__(self, params):
        self.p = [Param(k, v) for k, v in params.items()]
        self.names, self.d = [p.name for p in self.p], len(self.p)

    def params(self, u):
        return {p.name: p.value(x) for p, x in zip(self.p, u)}

    def unit(self, params):
        return [p.unit(params[p.name]) for p in self.p]

    def snap(self, u):
        return self.unit(self.params(u))


# ---------------------------------------------------------------- scoring

class Score:
    """specs {metric: {min|max|target, tol, weight}} and objective {minimize|maximize: metric} -> cost."""

    def __init__(self, specs, objective):
        self.specs, self.obj = [], None
        for name, s in (specs or {}).items():
            if not isinstance(s, dict) or not any(k in s for k in ("min", "max", "target")):
                raise Bad(f"spec {name}: give {{\"min\": x}}, {{\"max\": x}} or {{\"target\": x, \"tol\": y}}")
            w = float(s.get("weight", 1))
            if "min" in s:
                self.specs.append((name, "min", si(s["min"], name), 0.0, w))
            if "max" in s:
                self.specs.append((name, "max", si(s["max"], name), 0.0, w))
            if "target" in s:
                t = si(s["target"], name)
                self.specs.append((name, "target", t, si(s.get("tol", abs(t) * 0.01), name), w))
        if objective:
            (k, m), = objective.items() if len(objective) == 1 else [(None, None)]
            if k not in ("minimize", "maximize"):
                raise Bad('objective must be {"minimize": metric} or {"maximize": metric}')
            self.obj = (m, 1.0 if k == "minimize" else -1.0)
        if not self.specs and not self.obj:
            raise Bad("give specs, an objective or both: the search needs something to rank the points by")

    def metrics(self):
        return list(dict.fromkeys([s[0] for s in self.specs] + ([self.obj[0]] if self.obj else [])))

    def violation(self, m):
        """0 when every spec is met; else the weighted sum of relative misses. A metric that was not found counts 3."""
        tot = 0.0
        for name, kind, t, tol, w in self.specs:
            v = m.get(name)
            if v is None or not math.isfinite(v):
                tot += 3 * w
                continue
            miss = t - v if kind == "min" else v - t if kind == "max" else abs(v - t) - tol
            if miss > 1e-9 * abs(t):
                tot += w * min(3.0, miss / (abs(t) or 1.0))
        return tot

    def objective(self, m):
        if not self.obj:
            return 0.0
        v = m.get(self.obj[0])
        return self.obj[1] * v if v is not None and math.isfinite(v) else math.inf

    def arrays(self, m):
        """violation and objective for arrays of metric values (no missing ones)."""
        import numpy as np
        shape = next(iter(m.values())).shape
        tot = np.zeros(shape)
        for name, kind, t, tol, w in self.specs:
            v = m[name]
            miss = t - v if kind == "min" else v - t if kind == "max" else np.abs(v - t) - tol
            tot += w * np.clip(miss / (abs(t) or 1.0), 0, 3)
        return tot, self.obj[1] * m[self.obj[0]] if self.obj else np.zeros(shape)

    def nominal(self, m):
        """(tier, value) from one corner: 0 meets the specs, 2 does not."""
        v = self.violation(m)
        return (0, self.objective(m)) if v == 0 and self.objective(m) < math.inf else (2, v or 3.0)

    def worst(self, by_corner):
        """For each metric the value of the corner closest to, or furthest beyond, its limit."""
        out = {}
        for name in {k for m in by_corner.values() for k in m} | set(self.metrics()):
            vals = [m.get(name) for m in by_corner.values()]
            if any(v is None or not math.isfinite(v) for v in vals):
                out[name] = None if name in self.metrics() else next((v for v in vals if v is not None), None)
                continue
            kinds = [(k, t) for n, k, t, _, _ in self.specs if n == name]
            if kinds and kinds[0][0] == "target":
                out[name] = max(vals, key=lambda v: abs(v - kinds[0][1]))
            elif kinds:
                out[name] = min(vals) if kinds[0][0] == "min" else max(vals)
            elif self.obj and self.obj[0] == name:
                out[name] = max(vals, key=lambda v: self.obj[1] * v)
            else:
                out[name] = list(by_corner.values())[0].get(name)
        return out


# ---------------------------------------------------------------- search arms: ask() -> u or None, tell(u, cost, point)

def eff(p):
    """The metrics the search works on: the worst case over the corners where that is known, else the plain ones."""
    return p.get("eff") or p.get("metrics") or {}


def ranks(costs):
    order = sorted(set(costs))
    pos = {c: float(i) for i, c in enumerate(order)}
    return [pos[c] for c in costs]


class Cma:
    """CMA-ES generation by generation. Choices are frozen at the start point: they have no direction to follow."""
    label = "cmaes"

    def __init__(self, sp, start, seed, batch, sigma=0.2):
        import cma
        self.sp, self.start = sp, list(start)
        self.free = [i for i, p in enumerate(sp.p) if not p.choices]
        n = len(self.free)
        pop = min(3 * (4 + int(3 * math.log(max(n, 1)))), max(4 + int(3 * math.log(max(n, 1))), batch))
        self.es = cma.CMAEvolutionStrategy(
            [min(0.97, max(0.03, start[i])) for i in self.free], sigma,
            {"bounds": [0, 1], "popsize": pop, "seed": seed % 2 ** 31 + 1, "verbose": -9, "tolfun": 0, "tolx": 1e-3})
        self.gen, self.todo, self.res, self.best, self.stale, self.done = [], [], {}, WORST, 0, False

    def ask(self):
        if self.done:
            return None
        if not self.gen:
            self.gen = [list(map(float, x)) for x in self.es.ask()]
            self.todo, self.res = list(range(len(self.gen))), {}
        if not self.todo:
            return None
        i = self.todo.pop(0)
        u = list(self.start)
        for k, x in zip(self.free, self.gen[i]):
            u[k] = x
        return i, u

    def tell(self, tag, u, cost, point):
        self.res[tag] = cost
        if len(self.res) < len(self.gen):
            return
        costs = [self.res[i] for i in range(len(self.gen))]
        self.es.tell(self.gen, ranks(costs))
        self.gen = []
        if min(costs) < self.best:
            self.best, self.stale = min(costs), 0
        else:
            self.stale += 1
        stop = {k for k in self.es.stop() if k not in ("tolfun", "tolfunhist", "tolstagnation", "tolflatfitness")}
        if stop or self.stale >= 12:
            self.done = True


def gp_propose(sp, score, pts, pend, batch, kern, relearn, seed, center=None, side=2.0):
    """Next `batch` points of the Bayesian method, as a pure function so that a worker process can run it.
    pts: evaluated points, best first; pend: points still running; kern: {metric: (kernel, shift)} from last time.
    Only points in the box of width `side` around `center` are proposed.
    Returns (points, kern)."""
    import warnings
    import numpy as np
    from scipy.linalg import solve_triangular
    from scipy.special import ndtri
    from scipy.stats import qmc
    from sklearn.gaussian_process import GaussianProcessRegressor as GP
    from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel
    rng, kern = np.random.default_rng(seed), dict(kern)
    d, best, metrics = sp.d, pts[0], score.metrics()
    center = np.array(center if center is not None else best["u"])
    lo, hi = np.clip(center - side / 2, 0, 1), np.clip(center + side / 2, 0, 1)
    fixed = np.array([bool(p.choices) for p in sp.p])
    lo[fixed], hi[fixed] = 0, 1  # a choice has no near and far
    X0 = np.array([p["u"] for p in pts])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        data = {}
        for m in metrics:
            v = np.array([p["eff"].get(m) if p["eff"].get(m) is not None else np.nan for p in pts], float)
            if np.isfinite(v).sum() < 2:
                continue  # nothing known about it yet: go by the others
            # no value (never settled, no unity gain...) is a bad result, not an unknown one: say so to the model
            for name, kind, t, _, _ in score.specs:
                if name == m and not np.isfinite(v).all():
                    known = v[np.isfinite(v)]
                    if kind == "min":
                        bad = min(np.quantile(known, 0.1), t / 2 if t > 0 else 2 * t)
                    else:
                        bad = max(np.quantile(known, 0.9), 2 * t if t > 0 else t / 2)
                    v = np.where(np.isfinite(v), v, bad)
            data[m] = v
        if not data:  # look around
            return [[float(x) for x in lo + (hi - lo) * u] for u in qmc.Sobol(d, seed=rng).random(batch)], kern
        model = {}
        for m, v in data.items():
            has, old = np.isfinite(v), kern.get(m)
            X, v = X0[has], v[has]

            def scaled(c):
                """Values as the model sees them, and the log of the slope of that transformation."""
                y = v if c is None else np.log(np.maximum(v + c, 1e-300))
                # a dead circuit gives absurd values: keep them bad, but do not let them flatten the model
                near = np.sort(np.abs(y - np.median(y)))[int(0.75 * (len(y) - 1))] or np.ptp(y) or 1.0
                slope = 0.0 if c is None else -np.log(np.maximum(v + c, 1e-300))
                if np.ptp(y) > 12 * near:
                    z = (y - np.median(y)) / (4 * near)
                    y = np.median(y) + 4 * near * np.tanh(z)
                    slope = slope + 2 * np.log(np.maximum(1 / np.cosh(z), 1e-9))
                return y, slope
            if relearn or not old:
                pick = np.arange(len(v)) if len(v) <= 100 else np.r_[:40, 40 + rng.permutation(len(v) - 40)[:60]]
                # model the value itself, log(value) or log(value + median): whichever fits best
                pos = v.min() > 0 and v.max() > 3 * v.min()
                fits = []
                for c in [None] + [0.0, float(np.median(v))] * bool(pos):
                    y, slope = scaled(c)
                    gp = GP(old[0] if old and old[1] == c else ConstantKernel(1.0, (0.05, 50)) * Matern(
                        np.full(d, 0.6), (0.05, 20), nu=2.5) + WhiteKernel(1e-4, (1e-7, 0.1)), normalize_y=True,
                        random_state=int(rng.integers(2 ** 31)), n_restarts_optimizer=1 if d <= 6 else 0)
                    gp.fit(X[pick], y[pick])
                    fits.append((gp.log_marginal_likelihood_value_ - len(pick) * math.log(np.std(y[pick]) or 1.0) +
                                 np.sum((slope + np.zeros(len(y)))[pick]), len(fits), gp.kernel_, c))
                kern[m] = max(fits)[2:]
            k, c = kern[m]
            y = scaled(c)[0]
            gp = GP(k, normalize_y=True, optimizer=None).fit(X, y)
            z = ndtri(np.clip(rng.permutation(qmc.Sobol(1, seed=rng).random(64)[:, 0]), 1e-4, 1 - 1e-4))
            model[m] = [gp, X, np.std(y) or 1.0, k.k1, k.k2.noise_level, None, c, z, []]
        tier, mark = best["cost"][0], best["cost"][1]

        def gain_of(stat):
            """Expected improvement of candidates from {metric: (mean, variance in kernel units)}."""
            M = {}
            for m, (mu, var) in stat.items():
                _, _, scale, _, _, _, c, z, _ = model[m]
                a = mu[:, None] + (np.sqrt(var) * scale)[:, None] * z[None, :]
                M[m] = a if c is None else np.exp(np.clip(a, -700, 700)) - c
            some = next(iter(M.values()))
            for name, kind, t, _, _ in score.specs:  # not modelled: missed by far, for every candidate alike
                if name not in M:
                    M[name] = np.full_like(some, t + (-4 if kind == "min" else 4) * (abs(t) or 1.0))
            if score.obj and score.obj[0] not in M:
                M[score.obj[0]] = np.zeros_like(some)
            viol, obj = score.arrays(M)
            fine = viol <= 0
            if tier == 0:
                gain = np.where(fine, np.maximum(0, mark - obj), 0).mean(1) / (abs(mark) or 1.0)
            else:
                now = mark if tier < 3 else 3.0
                gain = np.maximum(0, now - viol).mean(1) + 0.1 * now * fine.mean(1)
            # where no draw improves, prefer the least bad outcome
            return gain, -viol.mean(1) - (0 if tier else (obj.mean(1) - mark) / (abs(mark) or 1.0))

        def look(Q):
            """Mean, variance and the factor for covariances of every metric at the points Q."""
            out = {}
            for m, q in model.items():
                gp, X, _, k1 = q[:4]
                V = solve_triangular(gp.L_, k1(X, Q), lower=True)  # posterior covariance = k(a, b) - V_a . V_b
                out[m] = gp.predict(Q), np.maximum(k1.diag(Q) - (V ** 2).sum(0), 1e-12), V
            return out

        def around(T):
            """Variants of the points T: scans along one parameter, exchange between two points, small moves of several."""
            new = []
            for t in T:
                line = np.repeat(t[None, :], 6 * d, 0)
                j = np.repeat(np.arange(d), 6)
                line[np.arange(6 * d), j] = lo[j] + (hi - lo)[j] * rng.random(6 * d)
                mix = np.where(rng.random((12, d)) < 0.3, T[rng.integers(len(T), size=12)], t)
                near = [t + rng.normal(0, s * min(1, side), (12, d)) * (rng.random((12, d)) < 0.5) for s in (0.01, 0.04, 0.12)]
                new += [line, mix, *near]
            return np.clip(np.vstack(new), lo, hi)

        # evolve the candidates on the model: in many dimensions random points alone almost never hit the good ones
        known = {tuple(np.round(u, 6)) for u in X0} | {tuple(np.round(u, 6)) for u in pend}
        pool, rank = np.empty((0, d)), np.empty((0, 2))
        inside = [p["u"] for p in pts if np.all(np.abs(np.array(p["u"]) - center)[~fixed] <= side / 2 + 1e-9)][:5]
        fresh = np.vstack([lo + (hi - lo) * qmc.Sobol(d, seed=rng).random(512), around(np.array(inside or [center]))])
        for _ in range(6):
            fresh = np.unique(np.array([sp.snap(u) for u in fresh]), axis=0)
            fresh = fresh[[tuple(np.round(u, 6)) not in known for u in fresh]]
            if not len(fresh):
                break
            known |= {tuple(np.round(u, 6)) for u in fresh}
            g = np.array(gain_of({m: v[:2] for m, v in look(fresh).items()})).T
            pool, rank = np.vstack([pool, fresh]), np.vstack([rank, g])
            order = np.lexsort((-rank[:, 1], -rank[:, 0]))[:500]
            pool, rank = pool[order], rank[order]
            fresh = around(pool[:8])
        A = np.vstack([np.array(pend).reshape(-1, d), pool])  # the running points come first
        for m, (mu, var, V) in look(A).items():
            model[m][:2], model[m][5] = [mu, var], V
        free = np.ones(len(A), bool)

        def believe(i):
            """Take the prediction at point i as its result: the mean stays, the uncertainty around it shrinks."""
            free[i] = False
            for q in model.values():
                _, var, _, k1, white, V, _, _, done = q
                cov = k1(A, A[i:i + 1])[:, 0] - V.T @ V[:, i]
                for g in done:
                    cov = cov - g * g[i]
                g = cov / math.sqrt(max(var[i] + white, 1e-12))
                q[1] = np.maximum(var - g ** 2, 1e-12)
                done.append(g)
        for i in range(len(pend)):
            believe(i)
        out = []
        while len(out) < batch and free.any():
            gain, least_bad = gain_of({m: q[:2] for m, q in model.items()})
            if gain[free].max() <= 0:
                gain = least_bad
            i = int(np.argmax(np.where(free, gain, -np.inf)))
            out.append([float(x) for x in A[i]])
            believe(i)
    return out, kern


class Bayes:
    """One Gaussian process per metric, not one for the cost: the best sizing usually sits right on a spec limit, where the
    cost jumps but every metric is smooth. Candidates are ranked by the expected improvement over draws from all models.
    Batches: the prediction is taken as the result for points that are still running.
    Trust region: every arm searches a box around its own best point, wider after successes, narrower after failures. In
    ten and more dimensions a model of the whole space is drawn to far corners that it only imagines to be good."""
    label = "bayes"
    pool = None  # an executor: the next batch is then worked out in the background, before the last one is used up

    def __init__(self, sp, start, seed, batch, history, score):
        self.sp, self.batch, self.hist, self.score = sp, max(1, min(batch, 16)), history, score
        self.rng, self.queue, self.pend, self.tag = random.Random(seed), [], {}, 0
        self.best, self.done, self.kern, self.fitted = WORST, False, {}, 0
        self.job, self.center, self.side, self.good, self.bad = None, list(start), 0.8, 0, 0

    def plan(self):
        pts = [p for p in self.hist() if eff(p)]
        if len(pts) > 150:  # the nearest ones describe the box, the best ones set the mark
            pts.sort(key=lambda p: math.dist(p["u"], self.center))
            pts = pts[:130] + sorted(pts[130:], key=lambda p: tuple(p["cost"]))[:20]
        pts.sort(key=lambda p: tuple(p["cost"]))
        own = next((p for p in pts if p["u"] == self.center), None)
        if own:  # improve on this arm's own best, another arm may be ahead elsewhere
            pts.remove(own)
            pts.insert(0, own)
        relearn = not self.kern or len(pts) > 1.4 * self.fitted
        if relearn:
            self.fitted = len(pts)
        pts = [{"u": p["u"], "eff": eff(p), "cost": p["cost"]} for p in pts]
        return (self.sp, self.score, pts, list(self.pend.values()) + self.queue, self.batch, self.kern, relearn,
                self.rng.randrange(2 ** 31), self.center, self.side)

    def ask(self):
        if self.done:
            return None
        if self.job and self.job.done():
            try:
                got, self.kern = self.job.result()
            except BrokenExecutor:  # a worker was killed: go on without them
                Bayes.pool, got = None, []
            self.queue += got
            self.job = None
        if self.job is None and len(self.queue) <= (self.batch // 2 if self.pool else 0) and \
                len(self.pend) < 2 * self.batch:
            args = self.plan()
            if len(args[2]) < 2:
                self.done = True
                return None
            if self.pool:
                try:
                    self.job = self.pool.submit(gp_propose, *args)
                except BrokenExecutor:
                    Bayes.pool = None
            if self.job is None:
                self.queue, self.kern = gp_propose(*args)
                self.done = not self.queue
        if not self.queue:
            return None
        u = self.queue.pop(0)
        self.tag += 1
        self.pend[self.tag] = u
        return self.tag, u

    def tell(self, tag, u, cost, point):
        self.pend.pop(tag, None)
        if cost < self.best:
            real = cost[0] < self.best[0] or cost[1] < self.best[1] - 1e-3 * abs(self.best[1])
            self.best, self.center = cost, list(u)
            self.good, self.bad = (self.good + 1, 0) if real else (self.good, self.bad)
        else:
            self.good, self.bad = 0, self.bad + 1
        if self.good >= 3:
            self.side, self.good = min(1.6, 2 * self.side), 0
        elif self.bad >= max(self.batch, self.sp.d, 12):
            self.side, self.bad = self.side / 2, 0
        # far from the specs and stuck: this valley is not worth the fine search, another start is
        self.done = self.side < (0.05 if self.best[0] >= 2 and self.best[1] > 0.1 else 0.01)


class Local:
    """Nudge every parameter up and down, fit slope and curvature of each metric, step where the model predicts the
    lowest cost; widen the step after a success, halve it after a failure."""
    label = "local"

    def __init__(self, sp, start, seed, batch, score, center=None, radius=0.06):
        self.sp, self.score, self.rng = sp, score, random.Random(seed)
        self.c, self.r, self.done, self.sens = sp.snap(start), radius, False, None
        self.free = [i for i, p in enumerate(sp.p) if not p.choices]
        self.k = max(4, min(batch, 12))
        self.center, self.wait, self.out, self.res = center, set(), [], {}
        self.stage = "probe" if center else "center"
        self.fill()

    def fill(self):
        self.res = {}
        if self.stage == "center":
            self.out = [(("c", 0, 0), list(self.c))]
        elif self.stage == "probe":
            self.out = []
            for i in self.free:
                for s in (1, -1):
                    r = self.r
                    for _ in range(6):  # a parameter on a coarse grid needs a nudge large enough to move it
                        u = list(self.c)
                        u[i] = min(1.0, max(0.0, u[i] + s * r))
                        v = self.sp.snap(u)
                        if abs(v[i] - self.c[i]) > 1e-9:
                            self.out.append((("p", i, s), v))
                            break
                        r *= 2
        else:
            self.out = [(("s", n, 0), u) for n, u in enumerate(self.steps())]
        self.wait = {t for t, _ in self.out}
        if not self.out:
            self.done = True

    def ask(self):
        return self.out.pop(0) if self.out and not self.done else None

    def steps(self):
        """Candidate steps ranked by the cost the local model predicts, at several step lengths."""
        base = eff(self.center)
        names = [m for m in self.score.metrics() if base.get(m) is not None]
        slope, curv, self.sens = {}, {}, []
        for i in self.free:
            pts = {s: self.res.get(("p", i, s)) for s in (1, -1)}
            for m in names:
                h, dy = [], []
                for s, r in pts.items():
                    if r and eff(r[1]).get(m) is not None:
                        h.append(r[0][i] - self.c[i])
                        dy.append(eff(r[1])[m] - base[m])
                if len(h) == 2:
                    a = (dy[0] / h[0] - dy[1] / h[1]) / (h[0] - h[1])
                    slope[i, m], curv[i, m] = dy[0] / h[0] - a * h[0], a
                elif h:
                    slope[i, m], curv[i, m] = dy[0] / h[0], 0.0
        for i in self.free:
            row = {m: slope[i, m] * self.r for m in names if (i, m) in slope}
            self.sens.append((self.sp.p[i].name, row))

        def predict(du):
            m = {}
            for n in names:
                m[n] = base[n] + sum(slope.get((i, n), 0) * x + curv.get((i, n), 0) * x * x
                                                      for i, x in du.items())
            return self.score.nominal(m)
        out = []
        scales = [0.7, 1.0, 1.6, 2.5]
        for j in range(self.k):
            box, best = self.r * scales[j % 4], (WORST, None)
            for n in range(400):
                if best[1] and n > 150:  # refine around the best prediction so far
                    du = {i: max(-box, min(box, x + self.rng.gauss(0, box / 5))) for i, x in best[1].items()}
                else:
                    du = {i: self.rng.uniform(-box, box) for i in self.free}
                du = {i: min(1.0, max(0.0, self.c[i] + x)) - self.c[i] for i, x in du.items()}
                c = predict(du)
                if c < best[0]:
                    best = (c, du)
            if best[1]:
                out.append(self.sp.snap([u + best[1].get(i, 0) for i, u in enumerate(self.c)]))
        # the best nudge itself is known already; add it scaled up as a model-free candidate
        return [u for n, u in enumerate(out) if u not in out[:n] and u != self.c]

    def tell(self, tag, u, cost, point):
        if tag not in self.wait:
            return
        self.wait.discard(tag)
        self.res[tag] = (list(u), point, cost)
        if self.wait:
            return
        if self.stage == "center":
            if not eff(point):
                self.done = True
                return
            self.center, self.stage = point, "probe"
        elif self.stage == "probe":
            self.probed, self.stage = dict(self.res), "step"
            steps = [(("s", n, 0), v) for n, v in enumerate(self.steps())]
            self.res, self.out = {}, steps
            self.wait = {t for t, _ in steps}
            if steps:
                return
            self.stage = "probe"
            self.r /= 2
        if self.stage == "step":
            pool = [*self.res.values(), *self.probed.values()]
            v, pt, c = min(pool, key=lambda r: r[2])
            if c < tuple(self.center["cost"]):
                self.c, self.center = self.sp.snap(v), pt
                self.r = min(0.2, self.r * 1.3)
            else:
                self.r /= 2
            self.stage = "probe"
        if self.r < 0.006:
            self.done = True
            return
        self.fill()


# ---------------------------------------------------------------- the search as a whole

METHODS = ("auto", "explore", "cmaes", "bayes", "local")


class Search:
    """ask() -> (topology, u, tag) or None (nothing to run until results arrive); tell() with every finished point."""

    def __init__(self, spaces, score, method, budget, slots, seed, starts=()):
        if method not in METHODS:
            raise Bad(f"method must be one of {', '.join(METHODS)}")
        self.sp, self.score, self.method, self.budget = spaces, score, method, budget
        self.slots, self.seed, self.starts = max(1, slots), seed, list(starts)
        self.alive, self.points, self.arms, self.narm = list(spaces), [], [], 0
        self.sobol, self.given, self.log, self.used = {}, {t: 0 for t in spaces}, [], []
        self.asked = self.seen = self.base = 0  # base: points known before this search started
        self.wall = None
        d = max(s.d for s in spaces.values())
        if len(spaces) > 1:
            self.round = max(6, min(2 * d, int((0.25 if method == "auto" else 0.2) * budget / len(spaces))))
            self.quota = {t: self.round for t in spaces}
        else:
            n = {"auto": max(16, 4 * d), "bayes": max(6, 2 * d)}.get(method, max(8, 2 * d))
            n = budget if method == "explore" else 0 if starts and method in ("local", "cmaes") else n
            self.quota = {t: min(n, budget if method == "explore" else max(4, int(0.4 * budget))) for t in spaces}
        self.phase, self.polish, self.rounds = "explore", False, 0
        self.tuned = set()  # topologies refined before this search started

    def note(self, msg):
        self.log.append(f"after {self.seen} points: {msg}")

    # ---- exploration
    def sample(self, t):
        if t not in self.sobol:
            from scipy.stats import qmc
            i = list(self.sp).index(t)
            self.sobol[t] = qmc.Sobol(self.sp[t].d, scramble=True, seed=self.seed + 101 * i)
            if self.given[t]:
                self.sobol[t].fast_forward(self.given[t])
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return [float(x) for x in self.sobol[t].random(1)[0]]

    def explore_left(self):
        return {t: self.quota[t] - self.given[t] for t in self.alive if self.given[t] < self.quota[t]}

    def halve(self):
        """All quotas used and evaluated: drop the weaker half of the topologies, or finish exploring."""
        by = {t: sorted(tuple(p["cost"]) for p in self.points if p["topology"] == t) or [WORST] for t in self.alive}
        order = sorted(self.alive, key=lambda t: by[t][:1])
        spent = sum(self.given.values())
        many = 4 if self.method == "auto" else 1 if self.method == "explore" else 2
        if len(order) > many and spent < 0.4 * self.budget or \
                self.method == "explore" and spent < self.budget:
            if len(order) > 1:
                keep = order[:math.ceil(len(order) / 2)]
                self.note(f"kept topology {', '.join(keep)}; dropped {', '.join(order[len(keep):])}")
                self.alive = keep
            self.round *= 2
            for t in self.alive:
                self.quota[t] = self.given[t] + min(self.round, max(1, self.budget - spent))
            return
        self.alive = order[:4] if self.method == "auto" else order[:1]
        self.phase = "refine"
        if self.points:
            b = min(self.points, key=lambda p: p["cost"])
            self.note(f"exploration done, best point {b['n']}" + (f" ({b['topology']})" if len(self.sp) > 1 else ""))

    # ---- refinement
    def fair(self):
        """Topologies still worth points. Random points cannot tell: a circuit with more parameters looks bad until it is
        tuned. So each one gets a refinement arm first, and is dropped when it is clearly behind after that."""
        b = tuple(self.best()["cost"])
        tuned = {a.topology for a in self.arms} | self.tuned
        out = []
        for t in self.alive:
            c = min([tuple(p["cost"]) for p in self.points if p["topology"] == t] or [WORST])
            near = c[0] == b[0] and (c[0] == 2 and c[1] <= max(1.5 * b[1], 0.02) or
                                     c[0] == 0 and c[1] <= b[1] + 0.3 * abs(b[1]))
            if c == b or near or t not in tuned:
                out.append(t)
        return out

    def next_start(self, only=None):
        """Start point for another arm. A topology without one comes first; else a different valley: among the better half
        of the points, the one whose nearest better point is furthest away (a point with a better neighbour lies on the
        slope of that neighbour's valley). only: look in this topology."""
        fair, tuned = [only] if only else self.fair(), {a.topology for a in self.arms} | self.tuned
        pts = sorted((p for p in self.points if p["topology"] in fair and p["cost"][0] < 3), key=lambda p: p["cost"])
        new = [p for p in pts if p["topology"] not in tuned]
        if new:
            return new[0]
        best = (0.0, None)
        for i, p in enumerate(pts[:max(8, len(pts) // 2)]):
            t, u = p["topology"], p["u"]
            near = [math.dist(u, q["u"]) for q in pts[:i] if q["topology"] == t] + \
                   [math.dist(u, v) for v_t, v in self.used if v_t == t]
            gap = min(near) / math.sqrt(len(u)) if near else 9.0
            if gap > max(0.12, best[0]):
                best = (gap, p)
        return best[1]

    def refine_method(self, t):
        if self.method in ("cmaes", "bayes", "local"):
            return self.method
        # the model needs far fewer points but does not scale; the second arm uses the other method, for diversity
        if self.sp[t].d > 20:
            return "cmaes"
        return "cmaes" if any(a.label == "bayes" and a.topology == t for a in self.live()) and (self.wall or 0) < 20 else "bayes"

    def start_arm(self, p, kind):
        sp, t = self.sp[p["topology"]], p["topology"]
        self.narm += 1
        seed = self.seed + 1000 * self.narm
        if kind != "local" and all(q.choices for q in sp.p):
            kind = "bayes"
        if kind == "cmaes" and sum(not q.choices for q in sp.p) < 2:
            kind = "bayes"
        batch = max(2, self.slots // (1 if kind == "local" else 2))
        arm = {"cmaes": lambda: Cma(sp, p["u"], seed, batch, 0.2 if self.narm < 3 else 0.12),
               "bayes": lambda: Bayes(sp, p["u"], seed, batch, lambda: [
                   q for q in self.points if q["topology"] == t], self.score),
               "local": lambda: Local(sp, p["u"], seed, batch, self.score, p if eff(p) else None)}[kind]()
        arm.topology, arm.id, arm.first = t, self.narm, p.get("n")
        self.arms.append(arm)
        self.used.append((t, list(p["u"])))
        self.note(f"{kind} arm {self.narm} starts at point {p.get('n', 'given')}" +
                  (f" ({t})" if len(self.sp) > 1 else ""))

    def best(self):
        return min(self.points, key=lambda p: p["cost"]) if self.points else None

    def live(self):
        return [a for a in self.arms if not a.done]

    def refill(self):
        """Keep the right number of arms running."""
        left = self.budget - self.asked
        b = self.best()
        if left <= 0 or b is None or b["cost"][0] >= 3 and self.method != "bayes":
            if b is not None and left > 0 and not self.live():  # everything failed so far: keep sampling
                for t in self.alive:
                    self.quota[t] = self.given[t] + self.slots
                self.phase = "explore"
            return
        span = self.budget - self.base
        last = min(0.4 * span, max(0.12 * span, 3 * self.sp[b["topology"]].d + 6))
        if self.method == "auto" and not self.polish and left <= last:
            self.polish = True
            for a in self.arms:
                a.done = True
            self.start_arm(b, "local")
            return
        used = (self.asked - self.base) / max(1, span)
        if len(self.alive) > 1 and self.method == "auto" and not self.polish and used >= (0.4, 0.6, 9)[self.rounds]:
            # every topology has had a guided search by now: compare those results, first roughly, then strictly
            order = sorted(self.alive, key=lambda t: min([tuple(p["cost"]) for p in self.points if p["topology"] == t] or
                                                         [WORST]))
            keep = self.fair() if self.rounds else order[:max(1, math.ceil(len(order) / 2))]
            self.rounds += 1
            for a in self.live():
                a.done = a.done or a.topology not in keep
            if len(keep) < len(self.alive):
                self.note(f"kept topology {', '.join(keep)} after refinement; dropped "
                          f"{', '.join(t for t in self.alive if t not in keep)}")
            self.alive = keep
        want = 1 if self.method != "auto" or self.polish else max(len(self.alive), 1 if self.budget < 120 else 2)
        while len(self.live()) < want:
            kind = "local" if self.polish else self.method if self.method != "auto" else ""
            if self.polish or kind == "bayes" and self.method != "auto" or not self.arms:
                if self.polish and any(a.label == "local" and a.first == b["n"] for a in self.arms):
                    self.finished = True  # polished the best point to the end: nothing left to try
                    return
                p = b
            else:
                # until the first comparison every topology keeps an arm: one unlucky start must not decide against it
                lone = [t for t in self.alive if t not in {a.topology for a in self.live()}]
                lone = lone[0] if lone and self.method == "auto" and len(self.alive) > 1 and not self.rounds else None
                p = self.next_start(lone)
                if p is None:
                    t = lone or b["topology"]
                    p = {"topology": t, "u": self.sample(t), "n": "random"}
            self.start_arm(p, kind or self.refine_method(p["topology"]))
            if self.live() and self.arms[-1].done:
                return

    finished = False

    def ask(self):
        if self.finished or self.asked >= self.budget:
            return None
        if self.starts:
            t, u = self.starts.pop(0)
            self.asked += 1
            return t, u, ("start",)
        if self.phase == "explore":
            left = self.explore_left()
            if left:
                t = max(left, key=left.get)
                u = self.sample(t)
                self.given[t] += 1
                self.asked += 1
                return t, u, ("explore",)
            if self.seen < self.asked:
                return None  # the ranking needs every result of the round
            self.halve()
            return self.ask()
        self.refill()
        for a in sorted(self.live(), key=lambda a: getattr(a, "n", 0)):
            got = a.ask()
            if got:
                a.n = getattr(a, "n", 0) + 1
                self.asked += 1
                return a.topology, got[1], ("arm", a.id, got[0])
        return None

    def tell(self, point, tag):
        """point: {n, topology, u, params, metrics, eff (optional), cost}"""
        self.points.append(point)
        self.seen += 1
        if tag and tag[0] == "arm":
            a = self.arms[tag[1] - 1]
            if not a.done:
                t = tag[2]
                a.tell(tuple(t) if isinstance(t, list) else t, point["u"], tuple(point["cost"]), point)
                if a.done:
                    self.note(f"{a.label} arm {a.id} converged or stalled")

    def add(self, p):
        """A point nobody here asked for: history only."""
        self.points.append(p)
        self.seen += 1
        self.asked += 1

    def restore(self, points):
        """Continue after a restart of the manager: counts and history are kept, arms start anew from the best points."""
        for p in points:
            self.add(p)
            if p["topology"] in self.given:  # known points of any origin show the landscape: explore that much less
                self.given[p["topology"]] += 1
        self.base = self.asked
        n = {t: sum(p["topology"] == t and p.get("tag", [""])[0] == "arm" for p in points) for t in self.sp}
        if len(self.sp) > 1 and self.method == "auto" and all(n[t] >= 2 * s.d for t, s in self.sp.items()):
            self.tuned = set(self.sp)
            keep = self.fair()
            if len(keep) < len(self.alive):
                self.note(f"dropped topology {', '.join(t for t in self.alive if t not in keep)} earlier")
            self.alive = keep
        self.starts = [] if points else self.starts
        if points:
            self.note("search (re)started with the points known so far")

    def thinking(self):
        """True while a worker process is still choosing points."""
        return any(getattr(a, "job", None) for a in self.live())

    def sensitivities(self):
        for a in reversed(self.arms):
            if a.label == "local" and a.sens:
                return a.sens, self.sp[a.topology], a
        return None
