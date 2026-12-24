#!/usr/bin/env python3
"""
eda_simd.py - simulation manager of the IIC-OSIC-MCP native tools (runs inside the container).

  agent's MCP server -> docker exec -> connector (this file, a tool process) -> socket -> manager -> one runner per run

  manager    one per container, designs folder and user. Queue, parallel limit, studies. Started on demand by any
             connector, ends after an hour without work. Holds a file lock, so two can never run.
  runner     one process group per simulation. Independent of the manager: it writes result.json itself, so a manager
             crash loses nothing. The next manager finds live runners and finished results on disk.
  connector  connects; if nobody answers, starts the manager (a lock makes sure only one agent does); if that fails,
             launches the runners directly. These take the same slots, and a later manager adopts them.

Files:  $IIC_SIM_DIR or /foss/designs/.mcp_sims    runs/<id>/  studies/<name>/     (kept on the host)
        /tmp/iic_sim_<uid>_<hash>/                 socket, locks, manager.log, work/ (study points, deleted when scored)

command line:  eda_simd.py submit|wait|status|results|stop '<json>'    same arguments as the MCP tools sim_*
"""
import ast
import csv
import fcntl
import glob
import hashlib
import io
import json
import math
import os
import re
import resource
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

from eda_helper import Fail, apath, need_file, tail

# every version of these modules has its own folder in the container; the one that arrived last wins: its connector
# replaces a manager of an earlier one (the runs go on), and connectors of earlier ones use the newer manager
VERSION = os.stat(os.path.abspath(__file__)).st_mtime
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,59}$")
ENV_KEEP = ("PDK", "PDK_ROOT", "PDKPATH", "STD_CELL_LIBRARY", "SPICE_USERINIT_DIR", "KLAYOUT_PATH")
IDLE_EXIT = 3600
FIRST_MEM = 500e6  # assumed per run until one of its kind has been measured


def root_dir():
    return os.environ.get("IIC_SIM_DIR") or "/foss/designs/.mcp_sims"


def rt_dir():
    d = f"/tmp/iic_sim_{os.getuid()}_{hashlib.sha256(root_dir().encode()).hexdigest()[:8]}"
    os.makedirs(d, mode=0o700, exist_ok=True)
    if os.stat(d).st_uid != os.getuid():
        raise Fail(f"{d} belongs to another user")
    return d


def write_json(path, obj):
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def cpu_free():
    """Threads left for runners of any simulation folder (other folders have their own manager)."""
    return max(1, len(os.sched_getaffinity(0)) - 2, max_slots()) - len(processes("exec"))


def max_slots():
    if os.environ.get("IIC_SIM_SLOTS"):
        return max(1, int(os.environ["IIC_SIM_SLOTS"]))
    return max(1, len(os.sched_getaffinity(0)) - 2)


def mem_available():
    m = re.search(r"MemAvailable:\s+(\d+)", open("/proc/meminfo").read())
    free = int(m.group(1)) * 1024
    for lim, cur in (("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
                     ("/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes")):
        try:
            free = min(free, int(open(lim).read()) - int(open(cur).read()))
        except (OSError, ValueError):
            pass
    return free


def processes(kind, root=None):
    """{run folder: pid} of the live `eda_simd.py <kind> <folder>` processes."""
    out = {}
    for p in glob.glob("/proc/[0-9]*/cmdline"):
        try:
            a = open(p, "rb").read().decode("utf-8", "replace").split("\0")
            if len(a) > 3 and a[1].endswith("eda_simd.py") and a[2] == kind and \
                    open(p[:-7] + "stat").read().rsplit(")", 1)[1].split()[0] != "Z":
                out[a[3]] = int(p.split("/")[2])
        except (OSError, IndexError):
            pass
    return out


# ================================================================ runner

def constants(text):
    """{name: value} of the plain numbers on top-level .param lines."""
    import eda_analog
    out, depth, in_param = {}, 0, False
    for line in text.splitlines():
        s = line.strip().lower()
        depth = max(0, depth + s.startswith(".subckt") - s.startswith(".ends"))
        if not s.startswith("+"):
            in_param = s.startswith(".param")
        if in_param and depth == 0:
            for k, v in re.findall(r"\b([A-Za-z_]\w*)\s*=\s*([^\s={}'\"]+)", line):
                if eda_analog.si(v) is not None:
                    out[k] = eda_analog.si(v)
    return out


def render(text, params, corner, folder):
    """Netlist with parameter values, corner and absolute include paths put in. Returns the text."""
    used = set()
    lines, depth = text.splitlines(), 0
    values = {**params, **(corner.get("params") or {})}
    low = {k.lower(): k for k in values}

    def swap(m):
        k = low.get(m.group(1).lower())
        if k is None:
            return m.group(0)
        used.add(k)
        return f"{m.group(1)}={values[k]}"
    libs = {str(k).lower(): str(v) for k, v in (corner.get("lib") or {}).items()}
    libs_used, out, in_param = set(), [], False
    for line in lines:
        s = line.strip().lower()
        if s.startswith(".subckt"):
            depth += 1
        elif s.startswith(".ends"):
            depth = max(0, depth - 1)
        if not s.startswith("+"):
            in_param = s.startswith(".param")
        if in_param and depth == 0:
            line = re.sub(r"\b([A-Za-z_]\w*)\s*=\s*('[^']*'|\"[^\"]*\"|\{[^}]*\}|[^\s=]+)", swap, line)
        m = re.match(r"""^(\s*\.(?:include|inc|lib)\s+)(["']?)([^"'\s]+)\2(\s+(\S+))?(.*)$""", line, re.I)
        if m and (m.group(5) or not s.startswith(".lib") or "/" in m.group(3) or "." in m.group(3)):
            path, sec = m.group(3), m.group(5)
            if folder and not path.startswith(("/", "$")) and os.path.exists(os.path.join(folder, path)):
                path = os.path.join(folder, path)
            if sec and sec.lower() in libs:
                libs_used.add(sec.lower())
                sec = libs[sec.lower()]
            if (path, sec) != (m.group(3), m.group(5)):
                q = m.group(2) or ("" if path.startswith("$") else '"')
                line = f"{m.group(1)}{q}{path}{q}" + (f" {sec}" if sec else "") + m.group(6)
        out.append(line)
    text = "\n".join(out)
    for k, v in values.items():
        if "{{" + k + "}}" in text:
            used.add(k)
            text = text.replace("{{" + k + "}}", str(v))
    lost = [k for k in values if k not in used]
    if lost:
        raise Fail(f"parameter {', '.join(lost)} is not in the netlist: it needs a top-level `.param {lost[0]}=...` "
                   f"line or a {{{{{lost[0]}}}}} placeholder")
    lost = [k for k in libs if k not in libs_used]
    if lost:
        raise Fail(f"corner: no .lib line uses the section {', '.join(lost)}")
    if corner.get("temp_c") is not None:
        text = re.sub(r"^\s*\.temp\b.*$", "", text, flags=re.M | re.I)
        t = f".temp {float(corner['temp_c']):g}\n"
        m = re.search(r"^\s*\.(control|end)\b", text, re.M | re.I)
        text = text[:m.start()] + t + text[m.start():] if m else text + "\n" + t
    return text + "\n"


MATH = {k: getattr(math, k) for k in ("sqrt", "log", "log10", "log2", "exp", "sin", "cos", "tan", "atan", "pi")}
MATH.update(abs=abs, min=min, max=max)
NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Call, ast.Name, ast.Load, ast.Constant, ast.operator, ast.unaryop,
         ast.IfExp, ast.Compare, ast.cmpop)


def formula(expr, names):
    """Arithmetic on metrics and parameters, nothing else."""
    tree = ast.parse(str(expr), mode="eval")
    for n in ast.walk(tree):
        if not isinstance(n, NODES) or isinstance(n, ast.Constant) and not isinstance(n.value, (int, float)):
            raise Fail(f"derive: {expr!r} may only use numbers, metrics, parameters and {', '.join(MATH)}")
    return float(eval(compile(tree, "derive", "eval"), {"__builtins__": {}}, {**MATH, **names}))


def run_job(d):
    """Runner: run the simulation in folder d and write result.json."""
    job = read_json(os.path.join(d, "job.json"))
    os.environ.update(job.get("env") or {})
    os.environ.update(OMP_NUM_THREADS=str(job["cores"]), OPENBLAS_NUM_THREADS="1", DISPLAY="")
    os.chdir(d)
    t0, res = time.time(), {"ok": False, "metrics": {}, "reason": ""}
    try:
        res.update(simulate(job, d))
    except Fail as ex:
        res["reason"] = str(ex)[:2000]
    except Exception as ex:
        res["reason"] = f"{type(ex).__name__}: {ex}"[:2000]
    res["seconds"] = round(time.time() - t0, 2)
    res["peak_mb"] = round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024, 1)
    res["finished"] = time.time()
    if not res["ok"] and not res["reason"]:
        res["reason"] = "no result"
    write_json(os.path.join(d, "result.json"), res)


def simulate(job, d):
    import eda_analog
    import eda_helper
    tmo = job.get("timeout_s") or 600
    res = {"ok": True, "metrics": {}, "reason": ""}
    if job.get("command"):
        values = {**job["params"], **(job["corner"].get("params") or {})}
        if job["corner"].get("temp_c") is not None:
            values["temp_c"] = job["corner"]["temp_c"]
        cmd = job["command"]
        for k, v in values.items():
            cmd = cmd.replace("{{" + k + "}}", str(v))
        if "{{" in cmd and re.search(r"\{\{\w+\}\}", cmd):
            raise Fail("placeholder without a value: " + re.search(r"\{\{\w+\}\}", cmd).group(0))
        env = {**os.environ, **{k: str(v) for k, v in values.items()}, "WORKDIR": job["folder"]}
        with open("sim.log", "wb") as log:
            try:
                rc = subprocess.run(["bash", "-c", cmd], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                    env=env, timeout=tmo).returncode
            except subprocess.TimeoutExpired:
                raise Fail(f"timed out after {tmo} s")
        txt = open("sim.log", errors="replace").read()
        res["metrics"] = eda_helper.parse_ngspice_log(txt)[0]
        if rc:
            res.update(ok=False, reason=f"exit code {rc}: " + tail(txt, 4)[-400:])
    else:
        text = open("template.spice", errors="replace").read()
        with open("deck.spice", "w") as f:
            f.write(render(text, job["params"], job["corner"], job["folder"]))
        # one thread per ngspice: the image's spinit asks for 8, and only a .spiceinit can change that before the run
        init = os.path.join(d, ".init")
        os.makedirs(init, exist_ok=True)
        own = os.path.join(os.environ.get("SPICE_USERINIT_DIR") or "", ".spiceinit")
        own = own if os.path.isfile(own) else os.path.join(os.path.expanduser("~"), ".spiceinit")
        with open(os.path.join(init, ".spiceinit"), "w") as f:
            f.write("* made by eda_simd.py\n" + (f"source {own}\n" if os.path.isfile(own) else "") +
                    f"set num_threads={job['cores']}\n")
        os.environ["SPICE_USERINIT_DIR"] = init
        r = eda_helper.t_ngspice_run({"netlist": "deck.spice", "log": "sim.log", "timeout_s": tmo,
                                      "raw": True, "tail_lines": 12})
        res["metrics"] = r["metrics"]
        if r["is_error"]:
            txt = open("sim.log", errors="replace").read() if os.path.isfile("sim.log") else r["text"]
            res.update(ok=False, reason="ngspice: " + eda_analog.ng_errors(txt, 4))
        elif r["failed"]:
            res["reason"] = "; ".join(r["failed"])[:400]
        if job.get("op_devices") and res["ok"]:
            try:
                res["metrics"].update(eda_analog.t_op_report({"netlist": "deck.spice", "devices": job["op_devices"],
                                                              "timeout_s": tmo})["metrics"])
            except Fail as ex:
                res["reason"] = f"sat_margin: {str(ex)[:300]}"
        shutil.rmtree(init, ignore_errors=True)
    lost = []
    for m in job.get("measure") or []:
        m = dict(m)
        name = m.pop("name", "")
        m.setdefault("file", "deck.raw")
        try:
            got = eda_analog.t_measure_waveform(m)["metrics"]
            res["metrics"].update({f"{name}_{k}" if name else k: float(v) for k, v in got.items()})
        except Fail as ex:
            lost.append(f"{name or m.get('kind')}: {str(ex)[:200]}")
    if job.get("derive") and os.path.isfile("deck.spice"):
        with open("deck.spice", encoding="utf-8", errors="replace") as f:
            known = constants(f.read())
    else:
        known = {}
    for k, e in (job.get("derive") or {}).items():
        try:
            nums = {n: eda_analog.si(v) for n, v in {**job["params"], **(job["corner"].get("params") or {})}.items()
                    if eda_analog.si(v) is not None}
            res["metrics"][k] = formula(e, {**known, **nums, **res["metrics"]})
        except NameError as ex:
            lost.append(f"{k}: {ex}")
        except (ZeroDivisionError, ValueError, OverflowError) as ex:
            lost.append(f"{k}: {ex}")
    if not job.get("keep_raw") and os.path.isfile("deck.raw"):
        os.remove("deck.raw")
    res["metrics"] = {k: v for k, v in res["metrics"].items() if isinstance(v, (int, float)) and math.isfinite(v)}
    if lost:
        res["reason"] = "; ".join([res["reason"]] * bool(res["reason"]) + lost)[:1000]
    if not res["metrics"] and (job.get("measure") or job.get("derive") or job.get("study")):
        res["ok"] = False
        res["reason"] = res["reason"] or "the simulation printed no measurement"
    return res


def wait_slot(d):
    """Direct mode: this runner has no manager, so it waits for a free slot itself."""
    while True:
        if os.path.exists(os.path.join(d, "result.json")):
            return
        with open(os.path.join(rt_dir(), "slot.lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            mine = sum(p.startswith((root_dir() + "/", rt_dir() + "/")) for p in processes("exec"))
            if mine < max_slots() and cpu_free() > 0 and mem_available() > FIRST_MEM + 1e9:
                os.set_inheritable(f.fileno(), False)
                os.execv(sys.executable, [sys.executable, os.path.abspath(__file__), "exec", d])
        time.sleep(1)


# ================================================================ manager

class Run:
    def __init__(self, d, job, state="queued"):
        self.dir, self.job, self.state, self.res = d, job, state, None
        self.id, self.owner, self.study = job["id"], job["owner"], job.get("study")
        self.proc, self.pid, self.t0, self.mem_key = None, None, None, job.get("mem_key") or job["id"]


class Stopped(Exception):
    """The study was ended while its thread was at work."""


class Study:
    def __init__(self, d, cfg):
        self.dir, self.cfg, self.name = d, cfg, cfg["name"]
        self.points, self.inbox, self.wake = [], [], threading.Event()
        self.lock = threading.RLock()
        self.search, self.best, self.thread, self.flying, self.count, self.idle = None, None, None, {}, 0, 0
        self.active, self.shift, self.nfull = [], {}, 0  # critical corners, usual distance to the worst case
        self.gen = time.time_ns()  # points asked for by an earlier search (or manager) must not reach the arms of this one

    @property
    def state(self):
        return self.cfg["state"]


class Manager:
    def __init__(self):
        self.root, self.rt = root_dir(), rt_dir()
        for p in (f"{self.root}/runs", f"{self.root}/studies", f"{self.rt}/work"):
            os.makedirs(p, exist_ok=True)
        self.cv = threading.Condition(threading.RLock())
        self.runs, self.studies, self.mem = {}, {}, {}
        self.news = read_json(f"{self.rt}/news.json", {})  # owner -> texts not told yet
        self.last_owner, self.active, self.stopping, self.waiting = {}, time.time(), False, 0
        self.load()

    def log(self, msg):
        print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)

    # ---- state on disk
    def load(self):
        live = {**processes("exec"), **processes("queue")}
        dirs = sorted(glob.glob(f"{self.root}/runs/*/job.json"), key=os.path.getmtime)[-600:] + \
            glob.glob(f"{self.rt}/work/*/job.json")
        n = {"done": 0, "running": 0, "queued": 0}
        for f in dirs:
            job = read_json(f)
            if not job:
                continue
            r = Run(os.path.dirname(f), job)
            r.res = read_json(f"{r.dir}/result.json")
            if r.res:
                r.state = r.res.get("state") or ("done" if r.res["ok"] else "failed")
            elif r.dir in live:
                r.state, r.pid, r.t0 = "running", live[r.dir], time.time()
            n["done" if r.res else r.state] += 1
            self.runs[r.id] = r
        for f in glob.glob(f"{self.root}/studies/*/study.json"):
            cfg = read_json(f)
            if not cfg:
                continue
            s = Study(os.path.dirname(f), cfg)
            s.points = load_points(s.dir)
            s.count = max([p["n"] for p in s.points] + [0])
            self.studies[s.name] = s
            self.rank(s)
            mine = [r for r in self.runs.values() if r.study == s.name]
            if s.state in ("running", "paused"):
                for r in mine:
                    s.flying.setdefault(r.job["point"], {})[r.job["corner_name"]] = r
                s.count = max([p["n"] for p in s.points] + list(s.flying) + [0])
                self.start_study(s)
            else:
                self.drop(mine)
        orphans = [r for r in self.runs.values() if r.study and r.study not in self.studies]
        self.drop(orphans)
        self.log(f"started, pid {os.getpid()}, {max_slots()} slots; on disk: {n}, {len(self.studies)} studies")

    def drop(self, runs):
        for r in runs:
            self.kill(r)
            self.runs.pop(r.id, None)
            shutil.rmtree(r.dir, ignore_errors=True)

    def tell_owner(self, owner, text):
        self.news.setdefault(owner, []).append(text)
        self.news[owner] = self.news[owner][-100:]
        write_json(f"{self.rt}/news.json", self.news)

    def take_news(self, owner):
        out = self.news.pop(owner, [])
        if out:
            write_json(f"{self.rt}/news.json", self.news)
        return out

    # ---- scheduling
    def busy(self):
        return [r for r in self.runs.values() if r.state == "running"]

    def estimate(self, key):
        return self.mem.get(key, FIRST_MEM)

    def schedule(self):
        """Start queued runs while slots and memory last. Owners take turns: the one with the fewest slots goes first."""
        now, queued = time.time(), {}
        for r in self.runs.values():
            if r.state == "queued" and not (r.study and self.studies[r.study].state == "paused"):
                queued.setdefault(r.owner, []).append(r)
        if not queued:
            return
        run = self.busy()
        mine = {r.dir for r in run}
        used = sum(r.job["cores"] for r in run) + sum(
            d not in mine and d.startswith((self.root + "/", self.rt + "/")) for d in processes("exec"))
        cpu = cpu_free()
        # memory that runs started a moment ago have not taken yet
        free = mem_available() - sum(self.estimate(r.mem_key) for r in run if now - (r.t0 or 0) < 5)
        while queued:
            load = {}
            for r in run:
                load[r.owner] = load.get(r.owner, 0) + r.job["cores"]
            owner = min(queued, key=lambda o: (load.get(o, 0), self.last_owner.get(o, 0)))
            per = {}
            for r in run:
                if r.owner == owner:
                    per[r.study] = per.get(r.study, 0) + 1
            r = min(queued[owner], key=lambda r: per.get(r.study, 0))  # single runs and studies of one owner share too
            need = self.estimate(r.mem_key)
            if run and (used + r.job["cores"] > max_slots() or cpu < r.job["cores"] or free - need < 1e9):
                return
            self.launch(r)
            self.last_owner[owner] = time.time()
            used, cpu, free = used + r.job["cores"], cpu - r.job["cores"], free - need
            run.append(r)
            queued[owner].remove(r)
            if not queued[owner]:
                del queued[owner]

    def launch(self, r):
        r.proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), "exec", r.dir], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=open(f"{r.dir}/runner.err", "wb"),
                                  start_new_session=True)
        r.state, r.pid, r.t0 = "running", r.proc.pid, time.time()

    def kill(self, r):
        if r.state == "running" and r.pid:
            try:
                os.killpg(r.pid, signal.SIGKILL)
            except OSError:
                pass
            if r.proc:
                r.proc.wait()

    def reap(self):
        done, live = [], None
        for r in self.busy():
            if r.proc:
                if r.proc.poll() is None:
                    continue
            else:
                live = live if live is not None else {**processes("exec"), **processes("queue")}
                if r.dir in live:
                    continue
            r.res = read_json(f"{r.dir}/result.json")
            if not r.res:
                r.res = {"ok": False, "metrics": {}, "reason": "the runner was killed (out of memory?) " +
                         tail(open(f"{r.dir}/runner.err", errors="replace").read(), 3)
                         if os.path.exists(f"{r.dir}/runner.err") else "the runner was killed", "finished": time.time()}
                write_json(f"{r.dir}/result.json", r.res)
            r.state = r.res.get("state") or ("done" if r.res["ok"] else "failed")
            if r.res.get("peak_mb"):
                self.mem[r.mem_key] = max(self.mem.get(r.mem_key, 0) * 0.98, r.res["peak_mb"] * 1.1e6 + 30e6)
            done.append(r)
        for r in done:
            self.finished(r)
        if done:
            self.active = time.time()
            self.cv.notify_all()

    def finished(self, r):
        if r.study:
            s = self.studies.get(r.study)
            if s:
                s.inbox.append(r)
                s.wake.set()
            return
        self.tell_owner(r.owner, {"id": r.id})

    def loop(self):
        while not self.stopping:
            with self.cv:
                try:
                    self.reap()
                    self.schedule()
                except Exception as ex:
                    self.log(f"scheduler: {type(ex).__name__}: {ex}")
                work = any(r.state in ("queued", "running") for r in self.runs.values()) or \
                    any(s.state == "running" for s in self.studies.values())
                if work or self.waiting:
                    self.active = time.time()
                elif time.time() - self.active > IDLE_EXIT:
                    self.log("idle: exit")
                    os._exit(0)
                self.cv.wait(0.05 if work else 1.0)

    # ---- single runs
    def op_submit(self, q):
        with self.cv:
            for job in q["jobs"]:  # the connector has written the folders already
                self.runs.setdefault(job["id"], Run(job["dir"], job))  # a repeated request must not run twice
            self.active = time.time()
            self.cv.notify_all()
        return {"ids": [j["id"] for j in q["jobs"]]}

    def pick(self, targets, owner):
        """Runs and studies named by ids, batch names, study names; none: the owner's."""
        runs, studies = [], []
        if not targets:
            return [r for r in self.runs.values() if r.owner == owner and not r.study], \
                [s for s in self.studies.values() if s.cfg["owner"] == owner]
        for t in targets:
            hit = [r for r in self.runs.values() if not r.study and (r.id == t or r.job["batch"] == t)]
            if t in self.studies:
                studies.append(self.studies[t])
            elif not hit:
                raise Fail(f"no run, batch or study named {t}. sim_status lists them")
            runs += [r for r in hit if r not in runs]
        return runs, studies

    def op_status(self, q):
        with self.cv:
            runs, studies = self.pick(q.get("ids"), q["owner"])
            if q.get("all"):
                runs, studies = [r for r in self.runs.values() if not r.study], list(self.studies.values())
            every = [r for r in self.runs.values() if r.state in ("running", "queued")]
            by = {}
            for r in every:
                x = by.setdefault(r.owner, [0, 0])
                x[r.state == "queued"] += 1
            out = {"slots": max_slots(), "owners": by, "mem_free": mem_available(), "pid": os.getpid(),
                   "runs": [self.show(r) for r in runs], "studies": [self.show_study(s) for s in studies]}
            if not q.get("peek"):
                self.told(q["owner"], runs, studies)
            return out

    def told(self, owner, runs, studies):
        """What this answer shows needs no notification any more."""
        seen = {r.id for r in runs if r.res} | {s.name for s in studies}
        left = [n for n in self.news.get(owner, []) if n.get("id", n.get("study")) not in seen]
        if len(left) != len(self.news.get(owner, [])):
            self.news[owner] = left
            write_json(f"{self.rt}/news.json", self.news)

    def show(self, r):
        return {"id": r.id, "state": r.state, "owner": r.owner, "params": r.job["params"], "res": r.res, "dir": r.dir,
                "corner": r.job["corner_name"], "batch": r.job["batch"], "t": time.time() - r.t0 if r.t0 else None}

    def op_news(self, q):
        """What finished since this owner was last told, and whether anything of theirs is still open."""
        with self.cv:
            news = self.take_news(q["owner"])
            open_ = any(r.owner == q["owner"] and r.state in ("queued", "running") for r in self.runs.values()) or \
                any(s.cfg["owner"] == q["owner"] and s.state == "running" for s in self.studies.values())
            return {"news": [self.news_item(n) for n in news], "open": open_}

    def news_item(self, n):
        if n.get("id") in self.runs:
            return {"run": self.show(self.runs[n["id"]])}
        return n

    def op_wait(self, q, beat):
        """Block until the targets finish (mode all) or one does (any). beat(progress) is called about every 5 s."""
        end, beaten = time.time() + q["timeout_s"], time.time()
        with self.cv:
            runs, studies = self.pick(q.get("ids"), q["owner"])
            last = {}
            for r in runs:  # a batch name that was used before means its latest submission
                last[r.job["batch"]] = max(last.get(r.job["batch"], 0), r.job.get("sent", 0))
            runs = [r for r in runs if r.id in (q.get("ids") or [r.id]) or r.job.get("sent", 0) == last[r.job["batch"]]]
            if not q.get("ids"):  # my open work, plus anything finished that I was not told about
                fresh = {n.get("id", n.get("study")) for n in self.news.get(q["owner"], [])}
                runs = [r for r in runs if r.state in ("queued", "running") or r.id in fresh]
                studies = [s for s in studies if s.state in ("running", "paused") or s.name in fresh]
            mode = q.get("mode") or ("all" if q.get("ids") else "any")
            self.waiting += 1
            try:
                while True:
                    fin = [r for r in runs if r.state not in ("queued", "running")] + \
                        [s for s in studies if s.state not in ("running",) or q.get("until") == "specs_met" and
                         s.best and s.best["cost"][0] == 0]
                    n = len(runs) + len(studies)
                    if len(fin) == n or fin and mode == "any" or time.time() >= end:
                        break
                    if time.time() - beaten > 5:
                        beaten = time.time()
                        self.cv.release()
                        try:
                            beat({"done": len(fin) + sum(len(s.points) for s in studies),
                                  "total": len(runs) + sum(s.cfg["budget"] for s in studies),
                                  "message": self.brief(runs, studies)})
                        finally:
                            self.cv.acquire()
                    self.cv.wait(min(2.0, max(0.01, end - time.time())))
            finally:
                self.waiting -= 1
            out = {"finished": len(fin) == n, "count": n, "done": len(fin),
                   "runs": [self.show(r) for r in runs if r in fin], "open": [self.show(r) for r in runs if r not in fin],
                   "studies": [self.show_study(s) for s in studies]}
            self.told(q["owner"], [r for r in runs if r in fin], [s for s in studies if s in fin])
            return out

    def brief(self, runs, studies):
        x = []
        if runs:
            x.append(f"{sum(r.state not in ('queued', 'running') for r in runs)}/{len(runs)} runs finished")
        for s in studies:
            x.append(f"{s.name}: {len(s.points)}/{s.cfg['budget']} points" +
                     (", specs met" if s.best and s.best["cost"][0] == 0 else ""))
        return "; ".join(x)

    def op_stop(self, q):
        with self.cv:
            if not q.get("ids"):
                raise Fail("name the runs, batches or studies to stop")
            runs, studies = self.pick(q["ids"], q["owner"])
            foreign = {x.owner if isinstance(x, Run) else x.cfg["owner"] for x in runs + studies} - {q["owner"]}
            if foreign and not q.get("force"):
                raise Fail(f"started by another agent ({', '.join(foreign)}): nothing stopped. Pass force=true only if "
                           "the user wants that")
            n = 0
            for r in runs:
                if r.state in ("queued", "running"):
                    self.kill(r)
                    r.res = read_json(f"{r.dir}/result.json") or \
                        {"ok": False, "state": "stopped", "metrics": {}, "reason": "stopped", "finished": time.time()}
                    write_json(f"{r.dir}/result.json", r.res)
                    r.state = r.res.get("state") or ("done" if r.res["ok"] else "failed")
                    n += 1
            for s in studies:
                if s.state in ("running", "paused"):
                    self.end_study(s, "stopped", "stopped by request")
                    n += 1
            self.cv.notify_all()
            return {"stopped": n, "named": len(runs) + len(studies)}

    # ---- studies
    def op_study_start(self, q):
        cfg = q["study"]
        with self.cv:
            if cfg["name"] in self.studies:
                raise Fail(f"a study named {cfg['name']} exists already: use study_update on it, or another name")
            make_search(cfg)  # raises on a bad description
            s = Study(f"{self.root}/studies/{cfg['name']}", cfg)
            self.studies[s.name] = s
            self.save(s)
            self.start_study(s)
            self.active = time.time()
            self.cv.notify_all()
            return {"study": self.show_study(s)}

    def save(self, s):
        os.makedirs(s.dir, exist_ok=True)
        write_json(f"{s.dir}/study.json", s.cfg)

    def start_study(self, s):
        if s.thread is None or not s.thread.is_alive():
            s.thread = threading.Thread(target=self.study_main, args=(s,), daemon=True)
            s.thread.start()

    def study_main(self, s):
        try:
            self.study_loop(s)
        except Stopped:
            pass
        except Exception as ex:
            import traceback
            with self.cv:
                if s.state not in ("running", "paused"):
                    return
                self.log(f"study {s.name}: {traceback.format_exc()}")
                self.end_study(s, "failed", f"internal error: {type(ex).__name__}: {ex}")

    def study_loop(self, s):
        gen = None
        while s.state in ("running", "paused"):
            if gen != s.gen:
                gen = s.gen
                spaces, score, search = make_search(s.cfg)
                with s.lock:
                    self.rescore(s, spaces, score)
                    search.restore([p for p in s.points if p.get("inside")])
                    s.search, s.spaces, s.score = search, spaces, score
            with self.cv:
                got, s.inbox = s.inbox, []
            for r in got:
                self.arrived(s, r, gen)
            for n, rs in list(s.flying.items()):  # after a restart, points may be complete already
                if not got and rs and all(r.res for r in rs.values()) and not any(r in s.inbox for r in rs.values()):
                    self.arrived(s, next(iter(rs.values())), gen)
            if s.state == "running":
                why = self.over(s)
                lost = self.never(s)
                if lost:
                    with self.cv:
                        self.end_study(s, "failed", lost)
                    return
                if why and not s.flying:
                    with self.cv:
                        self.end_study(s, "done", why)
                    return
                if not why:
                    self.feed(s)
            s.wake.wait(0.1 if s.search.thinking() else 0.5 if s.state == "running" else 2)
            s.wake.clear()

    def never(self, s):
        """Why no search can help this study: a spec or objective that no point ever had a value for (a mistake in the
        testbench), or nothing but failed simulations. None while there is hope."""
        ran = [p for p in s.points if any(p["corners"].values())]
        if not ran:
            if len(s.points) >= 60 or s.points and s.search.finished and not s.flying:
                return f"every simulation fails: {(s.points[-1].get('reason') or 'see failures/')[:250]}"
            return None
        lost = [m for m in s.score.metrics() if all((p.get("metrics") or {}).get(m) is None for p in ran)]
        if len(ran) < 30 or not lost:
            return None
        why = next((p["reason"] for p in reversed(ran) if p.get("reason")), "no measurement of that name")
        return f"{', '.join(lost)} never measured in {len(ran)} points, correct the testbench: {why[:250]}"

    def over(self, s):
        if s.best and s.best["cost"][0] == 0 and (not s.score.obj or s.cfg.get("stop_at_specs")):
            return "all specs met"
        if len(s.points) + len(s.flying) >= s.cfg["budget"]:
            return "budget used"
        if s.search.finished:
            return "search converged"
        return None

    def feed(self, s):
        with self.cv:
            n = sum(t.state == "running" for t in self.studies.values())
            room = max(3, math.ceil((s.cfg.get("max_parallel") or max_slots()) / n))
        while len(s.flying) < room and len(s.points) + len(s.flying) < s.cfg["budget"] and s.state == "running":
            with self.cv:
                x = s.cfg["extra"].pop(0) if s.cfg.get("extra") else None
                if x:
                    self.save(s)
            if x:
                t = x.get("topology") or list(s.spaces)[0]
                got = (t, s.spaces[t].unit(x["params"]), ("extra",))
                s.search.asked += 1
            else:
                got = s.search.ask()
            if not got:
                if not s.flying and not s.search.thinking():  # nothing is running that could change its mind
                    s.idle += 1
                    s.search.finished = s.search.finished or s.idle > 5
                return
            t, u, tag = got
            u = s.spaces[t].snap(u)
            params = s.spaces[t].params(u)
            twin = next((p for p in s.points if p["topology"] == t and p["params"] == params), None)
            if twin and s.idle < 300:  # the grid made it equal to an earlier point: answer from memory, at no cost
                s.idle += 1
                s.search.tell({**twin, "u": u}, tag)
                s.search.asked -= 1
                s.search.seen -= 1
                s.search.points.pop()
                continue
            if twin:
                s.search.finished = True
                return
            s.idle = 0
            s.count += 1
            p = {"n": s.count, "topology": t, "u": u, "params": params, "tag": list(tag), "gen": s.gen}
            names = list(s.cfg["corners"])
            s.flying[p["n"]] = {names[0]: self.corner_run(s, p, names[0])}

    def corner_run(self, s, p, cname):
        top = s.cfg["topologies"][p["topology"]]
        rid = f"{s.name}/{p['n']}/{cname}"
        d = f"{self.rt}/work/{s.name}.{p['n']}.{cname}"
        os.makedirs(d, exist_ok=True)
        fixed = {k: v for k, v in (top.get("fixed") or {}).items() if k not in p["params"]}
        job = {"id": rid, "batch": s.name, "study": s.name, "owner": s.cfg["owner"], "point": p["n"],
               "topology": p["topology"], "u": p["u"], "tag": p["tag"], "gen": p["gen"],
               "params": {**fixed, **p["params"]}, "corner_name": cname, "corner": s.cfg["corners"][cname],
               "folder": top["folder"], "command": top.get("command"), "cores": s.cfg["cores"], "env": s.cfg["env"],
               "measure": s.cfg.get("measure"), "op_devices": s.cfg.get("op_devices"), "derive": s.cfg.get("derive"), "timeout_s": s.cfg["timeout_s"],
               "mem_key": f"{s.name}/{p['topology']}", "free": p["params"]}
        if not top.get("command"):
            shutil.copyfile(f"{s.dir}/{p['topology']}.spice", f"{d}/template.spice")
        write_json(f"{d}/job.json", job)
        r = Run(d, job)
        with self.cv:
            if s.state not in ("running", "paused"):
                shutil.rmtree(d, ignore_errors=True)
                raise Stopped()
            self.runs[rid] = r
            self.cv.notify_all()
        return r

    def arrived(self, s, r, gen):
        n = r.job["point"]
        rs = s.flying.get(n)
        if not rs:
            return
        if any(x.state in ("queued", "running") for x in rs.values()):
            return
        job = r.job
        p = {"n": n, "topology": job["topology"], "u": job["u"], "params": job["free"], "tag": job["tag"],
             "gen": job["gen"], "corners": {c: x.res["metrics"] for c, x in rs.items()},
             "seconds": sum(x.res.get("seconds") or 0 for x in rs.values()) / len(rs)}
        names = list(s.cfg["corners"])
        why = "; ".join(f"{c}: {x.res['reason']}" if len(rs) > 1 else x.res["reason"] for c, x in rs.items()
                        if x.res["reason"])
        if why:
            p["reason"] = why[:500]
        if any(not x.res["ok"] for x in rs.values()):
            p["corners"] = {c: m if rs[c].res["ok"] else {} for c, m in p["corners"].items()}
        self.cost(s, p)
        more = self.next_corners(s, p, rs)
        for c in more:
            rs[c] = self.corner_run(s, p, c)
        if more:
            return
        self.scored(s, p, gen, rs)

    def next_corners(self, s, p, rs):
        """Which corners to simulate next for a point. Typical first; the critical ones as soon as it looks promising; the
        rest when it would be the new best."""
        names = list(s.cfg["corners"])
        left = [c for c in names if c not in rs]
        if not left or p["cost"][0] == 3 or not all(x.res["ok"] for x in rs.values()):
            return []
        if len(rs) == 1:
            # quick simulations: every refinement point goes to the critical corners, slots are not what is scarce then
            near = 0 if p["tag"] and p["tag"][0] == "explore" else 9 if (s.search.wall or 9) < 3 else 0.4
            # a new best is never taken on the word of the typical corner alone: the search would run after an illusion
            lead = s.best is None or p["cost"] < s.best["cost"]
            return [c for c in left if c in s.active] or left if lead or s.score.violation(p["metrics"]) <= near else []
        new = s.best is None or s.best["cost"][0] or p["cost"][1] < s.best["cost"][1]
        return left if s.score.violation(p["worst"]) == 0 and new else []

    def cost(self, s, p):
        """Score a point on its worst case: (0, objective) meets every spec, (2, miss) does not, (3, 0) failed.
        A point with typical results only is judged by those plus the usual distance to the worst corner."""
        names, cor = list(s.cfg["corners"]), p["corners"]
        nom = p["metrics"] = cor.get(names[0]) or {}
        for k in ("worst", "eff"):
            p.pop(k, None)
        if not any(nom.get(m) is not None for m in s.score.metrics()):
            p["cost"] = [3, 0.0]
            return
        e = nom
        if len(cor) > 1:
            e = p["eff"] = p["worst"] = s.score.worst(cor)
        elif s.shift:
            e = p["eff"] = dict(nom)
            for m, (ratio, x) in s.shift.items():
                if e.get(m) is not None:
                    e[m] = e[m] * x if ratio else e[m] + x
        p["typ_ok"] = s.score.violation(nom) == 0
        c = s.score.nominal(e)
        p["cost"] = list(c) if c[0] or len(cor) == len(names) else [0, c[1]]
        p["full"] = len(cor) == len(names)

    def learn_corners(self, s):
        """From the points simulated in all corners: which corners decide, and how far the worst one is from the typical."""
        names = list(s.cfg["corners"])
        full = [p for p in s.points if len(p["corners"]) == len(names) and all(p["corners"].values())]
        s.nfull, s.active, s.shift = len(full), names[1:], {}
        if len(names) == 1 or not full:
            return
        full = sorted(full, key=lambda p: p["cost"])[:20] + full[-20:]
        votes, sc = {}, s.score
        for m in sc.metrics():
            got = []
            for p in full:
                w = sc.worst(p["corners"]).get(m)
                t = p["corners"][names[0]].get(m)
                if w is None or t is None:
                    continue
                got.append((t, w))
                c = next(c for c in names if p["corners"][c].get(m) == w)
                votes[c] = votes.get(c, 0) + 1 / len(full)
            if len(got) >= 3:  # fewer could be freak points and would mislead the whole search
                ratio = all(t > 0 and w > 0 for t, w in got)
                x = sorted(w / t if ratio else w - t for t, w in got)[len(got) // 2]
                s.shift[m] = (ratio, x)
        if len(full) >= 5:
            # corners that are the worst one for some metric in at least a fifth of the points, four at most
            hot = sorted((c for c in votes if votes[c] >= 0.2 and c != names[0]), key=votes.get, reverse=True)[:4]
            s.active = [c for c in names[1:] if c in hot] or names[1:2]

    def rescore(self, s, spaces, score):
        s.score, s.spaces = score, spaces
        self.learn_corners(s)
        for p in s.points:
            sp = spaces.get(p["topology"])
            p["inside"] = False
            if sp and set(sp.names) <= set(p["params"]):
                try:
                    p["u"] = sp.unit(p["params"])
                    p["inside"] = all(q.choices or abs(q.value(u) - float(p["params"][q.name])) <= 1e-3 * (q.hi - q.lo)
                                      for q, u in zip(sp.p, p["u"]))
                except Exception:
                    pass
        self.recost(s)

    def recost(self, s):
        for p in s.points:
            self.cost(s, p)
        s.best = min((p for p in s.points if self.counts(p)), key=lambda p: p["cost"], default=None)

    @staticmethod
    def counts(p):
        """Whether a point may be called the best: one that seems to meet the specs must have been to every corner."""
        return p.get("inside") and (p["cost"][0] != 0 or p["full"])

    def rank(self, s):
        """Scores and best point of a study read from disk."""
        try:
            spaces, score, _ = make_search(s.cfg)
            self.rescore(s, spaces, score)
        except Exception as ex:
            self.log(f"study {s.name}: {ex}")

    def scored(self, s, p, gen, runs):
        p["inside"] = True
        with s.lock:
            better = self.counts(p) and (s.best is None or p["cost"] < s.best["cost"])
            first = better and p["cost"][0] == 0 and (s.best is None or s.best["cost"][0] != 0)
            if better:
                s.best = p
            s.points.append(p)
            with open(f"{s.dir}/points.jsonl", "a") as f:
                f.write(json.dumps({k: v for k, v in p.items() if k not in ("inside", "metrics", "eff", "worst")}) + "\n")
            walls = sorted(q.get("seconds") or 0 for q in s.points[-50:])
            s.search.wall = walls[len(walls) // 2]
            self.keep_files(s, p, runs, better)
            n = sum(q.get("full", False) for q in s.points) if len(s.cfg["corners"]) > 1 else 0
            if n and n >= 1.25 * s.nfull + 1:  # better knowledge of the corners: judge all points by it
                self.learn_corners(s)
                self.recost(s)
            if p.get("gen") == gen:
                s.search.tell(p, tuple(tuple(x) if isinstance(x, list) else x for x in p["tag"]))
            else:
                s.search.add(p)
        with self.cv:
            self.drop(runs.values())
            s.flying.pop(p["n"], None)
            if first and s.score.obj:
                self.tell_owner(s.cfg["owner"], {"study": s.name, "text": f"study {s.name}: point {p['n']} is the first "
                                                 "to meet all specs; optimizing the objective now"})
            self.cv.notify_all()

    def keep_files(self, s, p, runs, better):
        """best/ holds the netlist and log of the best point, failures/ those of the first ten failed ones."""
        fails = f"{s.dir}/failures"
        if better:
            tmp = f"{s.dir}/best.new"
            shutil.rmtree(tmp, ignore_errors=True)
            os.makedirs(tmp)
            for c, r in runs.items():
                for a, b in (("deck.spice", f"{c}.spice"), ("sim.log", f"{c}.log")):
                    if os.path.isfile(f"{r.dir}/{a}"):
                        shutil.copyfile(f"{r.dir}/{a}", f"{tmp}/{b}")
            write_json(f"{tmp}/point.json", p)
            shutil.rmtree(f"{s.dir}/best", ignore_errors=True)
            os.rename(tmp, f"{s.dir}/best")
        elif p["cost"][0] == 3 and (not os.path.isdir(fails) or len(os.listdir(fails)) < 10):
            r = next(iter(runs.values()))
            os.makedirs(f"{fails}/{p['n']}", exist_ok=True)
            for a in ("deck.spice", "sim.log", "result.json"):
                if os.path.isfile(f"{r.dir}/{a}"):
                    shutil.copyfile(f"{r.dir}/{a}", f"{fails}/{p['n']}/{a}")

    def end_study(self, s, state, why):
        s.cfg.update(state=state, why=why, ended=time.time())
        self.save(s)
        self.drop([r for r in self.runs.values() if r.study == s.name])
        s.flying.clear()
        s.wake.set()
        if state != "stopped":
            self.tell_owner(s.cfg["owner"], {"study": s.name, "text": f"study {s.name} is {state} ({why}): " +
                                             ("all specs met" if s.best and s.best["cost"][0] == 0 else "specs NOT met") +
                                             ". study_status shows the result"})
        self.cv.notify_all()

    def op_study_update(self, q):
        with self.cv:
            s = self.studies.get(q["name"])
            if not s:
                raise Fail(f"no study named {q['name']}; there are: {', '.join(self.studies) or 'none'}")
            act = q.get("action")
            if s.cfg["owner"] != q["owner"] and act != "adopt" and not q.get("force"):
                raise Fail(f"study {s.name} belongs to {s.cfg['owner']}: action=adopt takes it over")
            new = q.get("change") or {}
            cfg = {**s.cfg, **new}
            if new:
                spaces, score, _ = make_search(cfg)
            for x in q.get("add_points") or []:
                sps = make_search(cfg)[0]
                t = x.get("topology") or list(sps)[0]
                if t not in sps:
                    raise Fail(f"add_points: no topology {t}")
                lost = [n for n in sps[t].names if n not in x["params"]]
                if lost:
                    raise Fail(f"add_points: no value for {', '.join(lost)}")
                sps[t].unit(x["params"])
            if act == "adopt":
                for r in self.runs.values():
                    if r.study == s.name:
                        r.owner = q["owner"]
                cfg["owner"] = q["owner"]
            was = s.state
            if act == "stop":
                self.op_stop({"ids": [s.name], "owner": s.cfg["owner"]})
                return {"study": self.show_study(s)}
            if q.get("add_points"):
                cfg["extra"] = (s.cfg.get("extra") or []) + q["add_points"]
            if act == "pause" and was == "running":
                cfg["state"] = "paused"
            elif act == "resume" or was in ("done", "stopped", "failed") and (new or q.get("add_points")):
                cfg.update(state="running", why=None)
                need = len(s.points) + len(cfg.get("extra") or [])
                if "budget" not in new and need >= cfg["budget"]:
                    cfg["budget"] = need if cfg.get("extra") and not new else need + max(20, s.cfg["budget"] // 2)
            s.cfg = cfg
            self.save(s)
            if new:
                # judge the known points by the new specs now: the study thread gets there later, and until then this answer
                # and sim_wait until=specs_met would go by the old ones. The thread keeps its ranges until it changes over
                with s.lock:
                    ranges = getattr(s, "spaces", None)
                    self.rescore(s, spaces, score)
                    s.spaces = ranges or spaces
            if new or act == "resume" or was not in ("running", "paused"):
                s.gen, s.idle = time.time_ns(), 0
            s.wake.set()
            if s.state in ("running", "paused"):
                self.start_study(s)
            self.cv.notify_all()
            return {"study": self.show_study(s)}

    def op_study_status(self, q):
        with self.cv:
            s = self.studies.get(q["name"])
            if not s:
                raise Fail(f"no study named {q['name']}; there are: {', '.join(self.studies) or 'none'}")
            self.told(q["owner"], [], [s])
            return {"study": self.show_study(s, True)}

    def show_study(self, s, full=False):
        c = s.cfg
        out = {"name": s.name, "state": s.state, "why": c.get("why"), "owner": c["owner"], "points": len(s.points),
               "budget": c["budget"], "flying": len(s.flying), "best": s.best, "dir": s.dir, "specs": c.get("specs"),
               "objective": c.get("objective"), "method": c["method"], "corners": list(c["corners"])}
        if full:
            with s.lock:
                S = s.search
                out.update(notes=(S.log if S else [])[-15:], phase=S.phase if S else "", arms=[
                    f"{a.label} {a.id}" + (f" on {a.topology}" if len(s.spaces) > 1 else "") for a in S.live()] if S else [],
                    params=c["params"], seconds=S.wall if S else None, topologies=list(c["topologies"]))
                top = sorted((p for p in s.points if p.get("inside") and p["cost"][0] < 3), key=lambda p: p["cost"])
                out["top"] = top[:8]
                out["failed"] = [(p["n"], p.get("reason", "")) for p in s.points if p["cost"][0] == 3]
                out["tiers"] = [sum(level(p) == k for p in s.points) for k in range(4)]
                out["active"] = s.active if s.nfull >= 5 else []
                sens = S.sensitivities() if S else None
                if sens:
                    rows, sp, arm = sens
                    out["sens"] = rows
                if s.best:
                    sp = s.spaces.get(s.best["topology"])
                    out["edges"] = {q.name: q.edge(s.best["params"][q.name]) for q in sp.p
                                    if q.name in s.best["params"] and q.edge(s.best["params"][q.name])} if sp else {}
                by = {}
                for p in s.points:
                    b = by.setdefault(p["topology"], [0, None])
                    b[0] += 1
                    if p.get("cost") and (b[1] is None or p["cost"] < b[1]):
                        b[1] = p["cost"]
                out["by_topology"] = by
        return out

    # ---- server
    def op_ping(self, q):
        return {"version": VERSION, "pid": os.getpid()}

    def op_exit(self, q):
        self.log("a newer version takes over: exit")

        def leave():
            with self.cv:  # not in the middle of a change
                os._exit(0)
        threading.Timer(0.1, leave).start()
        return {}

    def serve(self, conn):
        with conn:
            f = conn.makefile("rwb")

            def put(obj):
                f.write(json.dumps(obj).encode() + b"\n")
                f.flush()
            try:
                q = json.loads(f.readline() or b"{}")
                op = getattr(self, "op_" + str(q.get("op")), None)
                if op is None:
                    raise Fail(f"unknown request {q.get('op')}")
                put({"result": op(q, lambda b: put({"beat": b})) if q["op"] == "wait" else op(q)})
            except (BrokenPipeError, ConnectionError):
                pass
            except Exception as ex:
                known = type(ex).__name__ in ("Fail", "Bad")
                if not known:
                    import traceback
                    self.log(traceback.format_exc())
                try:
                    put({"error": str(ex) if known else f"{type(ex).__name__}: {ex}"})
                except OSError:
                    pass


def level(p):
    """0 meets the specs in every corner, 1 only at the typical one (or not simulated further), 2 misses, 3 failed."""
    return p["cost"][0] if p["cost"][0] == 3 or p["cost"][0] == 0 and p.get("full", True) else 1 if p.get("typ_ok") else 2


def load_points(d):
    out = []
    try:
        for ln in open(f"{d}/points.jsonl"):
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass  # a line cut off by a crash
    except OSError:
        pass
    return out


def make_search(cfg):
    import eda_sim_opt as opt
    sp = {t: opt.Space({**cfg["params"], **(v.get("params") or {})}) for t, v in cfg["topologies"].items()}
    for t, s in sp.items():
        if not s.d:
            raise Fail(f"topology {t} has no parameter to vary")
    score = opt.Score(cfg.get("specs"), cfg.get("objective"))
    starts = []
    for x in cfg.get("start_points") or []:
        t = x.get("topology") or list(sp)[0]
        if t not in sp:
            raise Fail(f"start_points: no topology {t}")
        vals = x.get("params") or {k: v for k, v in x.items() if k != "topology"}
        lost = [n for n in sp[t].names if n not in vals]
        if lost:
            raise Fail(f"start_points: no value for {', '.join(lost)}")
        starts.append((t, sp[t].unit(vals)))
    return sp, score, opt.Search(sp, score, cfg["method"], cfg["budget"], cfg.get("max_parallel") or max_slots(),
                                 cfg["seed"], starts)


def worker_init(parent):
    """Model-fitting process: ends when its manager is gone, also after kill -9."""
    def watch():
        while os.getppid() == parent:
            time.sleep(2)
        os._exit(0)
    threading.Thread(target=watch, daemon=True).start()


def manager_main():
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    import eda_sim_opt
    rt = rt_dir()
    lock = open(f"{rt}/manager.lock", "a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return  # another one runs
    lock.truncate(0)
    lock.write(str(os.getpid()))
    lock.flush()
    os.set_inheritable(lock.fileno(), False)
    # model fitting takes seconds of CPU time and must not hold up the scheduler
    ctx = multiprocessing.get_context("spawn")
    eda_sim_opt.Bayes.pool = ProcessPoolExecutor(min(4, max(1, os.cpu_count() // 4)), mp_context=ctx,
                                                 initializer=worker_init, initargs=(os.getpid(),))
    m = Manager()
    path = f"{rt}/sock"
    if os.path.exists(path):
        os.remove(path)
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(path)
    srv.listen(64)
    threading.Thread(target=m.loop, daemon=True).start()
    while True:
        c, _ = srv.accept()
        threading.Thread(target=m.serve, args=(c,), daemon=True).start()


# ================================================================ connector

class NoManager(Exception):
    pass


def talk(q, timeout=20, beat=None):
    """One request to the manager. NoManager if nobody answers."""
    s = socket.socket(socket.AF_UNIX)
    try:
        s.settimeout(5)
        s.connect(f"{rt_dir()}/sock")
        s.settimeout(timeout)
        f = s.makefile("rwb")
        f.write(json.dumps(q).encode() + b"\n")
        f.flush()
        while True:
            ln = f.readline()
            if not ln:
                raise NoManager("connection lost")
            r = json.loads(ln)
            if "beat" in r:
                if beat:
                    beat(r["beat"])
                continue
            if "error" in r:
                raise Fail(r["error"])
            return r["result"]
    except (OSError, ValueError) as ex:
        raise NoManager(f"{type(ex).__name__}: {ex}")
    finally:
        s.close()


def ensure_manager():
    """Connect to the manager, starting or replacing it if needed."""
    if os.environ.get("IIC_SIM_NO_MANAGER"):
        raise NoManager("switched off by IIC_SIM_NO_MANAGER")

    def alive():
        try:
            return talk({"op": "ping"}, 5)["version"] >= VERSION
        except NoManager:
            return False
    if alive():
        return
    rt = rt_dir()
    with open(f"{rt}/start.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)  # only one agent repairs, the others wait here and then find it running
        os.set_inheritable(lk.fileno(), False)
        try:
            if talk({"op": "ping"}, 8)["version"] >= VERSION:
                return
            talk({"op": "exit"}, 5)
        except NoManager:
            pass
        t0 = time.time()
        while time.time() - t0 < 3 and not lock_free(rt):
            time.sleep(0.1)
        if not lock_free(rt):  # it lives but does not answer
            try:
                pid = int(open(f"{rt}/manager.lock").read() or 0)
                if pid and b"eda_simd.py" in open(f"/proc/{pid}/cmdline", "rb").read():
                    os.kill(pid, signal.SIGKILL)
            except (OSError, ValueError):
                pass
        env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "manager"], stdin=subprocess.DEVNULL,
                         stdout=open(f"{rt}/manager.log", "ab"), stderr=subprocess.STDOUT, start_new_session=True,
                         cwd="/", env=env)
        t0 = time.time()
        while time.time() - t0 < 20:
            time.sleep(0.1)
            if alive():
                return
    raise NoManager(f"the manager does not start, see {rt}/manager.log:\n" +
                    tail(open(f"{rt}/manager.log", errors="replace").read(), 5))


def lock_free(rt):
    try:
        with open(f"{rt}/manager.lock", "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
    except OSError:
        return False


def ask(q, timeout=60, beat=None):
    for k in range(3):
        try:
            ensure_manager()
            return talk(q, timeout, beat)
        except NoManager:
            if k == 2 or q["op"] not in ("wait", "status", "news", "ping", "study_status"):
                raise
            time.sleep(0.5)


def owner_of(a):
    return str(a.get("_owner") or os.environ.get("IIC_SIM_OWNER") or "cli")


def disk_runs(ids, owner):
    """Without a manager: run states straight from the files."""
    live, out = {**processes("exec"), **processes("queue")}, []
    for f in sorted(glob.glob(f"{root_dir()}/runs/*/job.json"), key=os.path.getmtime)[-600:]:
        j = read_json(f)
        if not j or (ids and j["id"] not in ids and j["batch"] not in ids) or (not ids and j["owner"] != owner):
            continue
        d = os.path.dirname(f)
        res = read_json(f"{d}/result.json")
        st = res.get("state") or ("done" if res["ok"] else "failed") if res else "running" if d in live else "queued"
        out.append({"id": j["id"], "state": st, "owner": j["owner"], "params": j["params"], "res": res, "dir": d,
                    "corner": j["corner_name"], "batch": j["batch"], "t": None})
    return out


# ---------------------------------------------------------------- tools

def fmt(v):
    if v is None:
        return "-"
    if isinstance(v, float) or isinstance(v, int) and abs(v) >= 1e5:
        from eda_analog import eng
        return eng(v) if v and not 0.01 <= abs(v) < 1e4 else f"{v:.4g}"
    return str(v)


def grid(rows, head):
    from eda_analog import table
    return table(rows, head)


def hidden(names):
    return f"not in this table: {', '.join(names)}; sim_results shows them with metrics=[...], its CSV has all"


def run_table(runs, limit=60):
    runs = sorted(runs, key=lambda r: (r["batch"], int(r["id"].rsplit(".", 1)[1])))
    pk = list(dict.fromkeys(k for r in runs for k in r["params"]))
    pk = [k for k in pk if len({str(r["params"].get(k)) for r in runs}) > 1 or len(runs) == 1]
    mk = list(dict.fromkeys(k for r in runs if r["res"] for k in r["res"]["metrics"]))
    mk, more = mk[:14], mk[14:]
    corner = len({r["corner"] for r in runs}) > 1
    rows = [[r["id"], r["state"]] + ([r["corner"]] if corner else []) + [fmt(r["params"].get(k)) for k in pk] +
            [fmt((r["res"] or {}).get("metrics", {}).get(k)) for k in mk] +
            [fmt((r["res"] or {}).get("seconds"))] for r in runs[:limit]]
    out = grid(rows, ["run", "state"] + ["corner"] * corner + pk + mk + ["s"])
    if len(runs) > limit:
        out += f"\n... {len(runs) - limit} more: sim_results writes a CSV"
    if more:
        out += f"\n({hidden(more)})"
    why = {}
    for r in runs:
        if r["res"] and r["res"].get("reason"):
            why.setdefault(r["res"]["reason"], []).append(r["id"])
    for k, v in list(why.items())[:8]:
        out += f"\n{', '.join(v[:6])}{' ...' if len(v) > 6 else ''}: {k[:500]}"
    return out


def spec_lines(st, p):
    """Metrics of a point against the specs."""
    worst = p.get("worst") or {}
    rows = []
    specs = st.get("specs") or {}
    obj = list((st.get("objective") or {}).items())
    import eda_sim_opt as opt
    for n, s in specs.items():
        v = p["metrics"].get(n)
        lim = " and ".join({"min": ">=", "max": "<=", "target": "="}[k] + f" {s[k]}" for k in ("min", "max", "target") if k in s)
        w = worst.get(n) if worst else v
        one = opt.Score({n: s}, None)
        rows.append([n, lim, fmt(v)] + ([fmt(w)] if worst else []) + ["ok" if one.violation({n: w}) == 0 else "MISSED"])
    for k, n in obj:
        rows.append([n, k, fmt(p["metrics"].get(n))] + ([fmt(worst.get(n))] if worst else []) + [""])
    return grid(rows, ["metric", "wanted", "typical" if worst else "value"] + ["worst corner"] * bool(worst) + [""])


def study_text(st, full=False):
    b = st["best"]
    ok = b and b["cost"][0] == 0
    o = [f"study {st['name']}: {st['state']}" + (f" ({st['why']})" if st.get("why") else "") +
         f", {st['points']} of {st['budget']} points" + (f", {st['flying']} running" if st["flying"] else "") +
         f", method {st['method']}. " + ("ALL SPECS MET" if ok and st.get("specs") else "" if ok else
                                          "SPECS NOT MET" + ("" if b else ", no usable result yet"))]
    if b and b["cost"][0] < 3:
        o.append(f"best: point {b['n']}" + (f", topology {b['topology']}" if len(st.get("topologies") or []) > 1 else "") +
                 ": " + ", ".join(f"{k}={fmt(v)}" for k, v in b["params"].items()))
        o.append(spec_lines(st, b))
        if len(st["corners"]) > 1:
            o.append(f"corners simulated: {', '.join(b['corners'])}" + (
                "" if len(b["corners"]) == len(st["corners"]) else f" (the other {len(st['corners']) - len(b['corners'])} "
                "run once these meet the specs)"))
            if st.get("active"):
                o.append(f"critical corners, simulated for every promising point: {', '.join(st['active'])}")
    if full:
        if st.get("edges"):
            o.append("AT THE EDGE OF THE RANGE: " + ", ".join(f"{k} ({v})" for k, v in st["edges"].items()) +
                     ". The real optimum may lie outside: widen the range with study_update, if the technology allows it")
        t = st["tiers"]
        o.append(f"points: {t[0]} meet the specs, {t[1]} meet them at the typical corner only, {t[2]} miss them, {t[3]} failed" +
                 (f"; {st['seconds']:.1f} s per simulation" if st.get("seconds") else ""))
        if len(st["by_topology"]) > 1:
            tier = ["meets the specs", "", "misses the specs", "fails"]
            o.append("topologies: " + "; ".join(f"{k}: {n} points, best {tier[c[0]]} ({fmt(float(c[1]))})"
                                                for k, (n, c) in st["by_topology"].items()))
        if st["arms"] and st["state"] == "running":
            o.append("searching now: " + ", ".join(st["arms"]))
        if st["notes"]:
            o.append("history:\n  " + "\n  ".join(st["notes"]))
        if st.get("top"):
            pk = list(st["top"][0]["params"])
            mk = list(dict.fromkeys(list(st.get("specs") or {}) + list((st.get("objective") or {}).values())))
            o.append("best points (metrics of the typical corner):\n" + grid(
                [[p["n"]] + ([p["topology"]] if len(st["topologies"]) > 1 else []) + [fmt(p["params"].get(k)) for k in pk] +
                 [fmt(p["metrics"].get(k)) for k in mk] for p in st["top"]],
                ["point"] + ["topology"] * (len(st["topologies"]) > 1) + pk + mk))
        if st.get("sens"):
            mk = list(dict.fromkeys(m for _, r in st["sens"] for m in r))
            o.append("sensitivities (change of each metric when the parameter goes up by one nudge):\n" + grid(
                [[n] + [("+" if (r.get(m) or 0) > 0 else "") + fmt(r.get(m)) for m in mk] for n, r in st["sens"]],
                ["parameter"] + mk))
        if st["failed"]:
            why = {}
            for n, r in st["failed"]:  # reasons that differ in numbers only count as one
                why.setdefault(re.sub(r"\d[\d.]*(e[-+]?\d+)?", "#", r)[:160], []).append((n, r[:160]))
            o.append("failed points: " + "; ".join(f"{len(v)}x {v[0][1]} (point {v[0][0]})" for v in sorted(
                why.values(), key=len, reverse=True)[:4]))
        o.append(f"files: {st['dir']}/  (best/ = netlist and log of the best point, points.jsonl, failures/)")
    return "\n".join(o)


def job_common(a):
    """Checked fields shared by single runs and studies."""
    corners = a.get("corners")
    if corners is not None and not (isinstance(corners, dict) and corners):
        raise Fail('corners must be an object such as {"tt": {}, "ss_hot": {"temp_c": 125, "lib": {"mos_tt": "mos_ss"}, '
                   '"params": {"vdd": 1.08}}}; the first one is the typical corner')
    for c, v in (corners or {}).items():
        if not NAME.match(c) or not isinstance(v, dict) or set(v) - {"temp_c", "lib", "params"}:
            raise Fail(f"corner {c}: an object with temp_c, lib and params is expected")
    for m in a.get("measure") or []:
        if not isinstance(m, dict) or not m.get("kind"):
            raise Fail("measure is a list of measure_waveform arguments, each with kind and signal (and a name)")
    for e in (a.get("derive") or {}).values():
        ast.parse(str(e), mode="eval")
    if a.get("op_devices") and a.get("command"):
        raise Fail("op_devices works with netlists only")
    return {"op_devices": a.get("op_devices"), "measure": a.get("measure"), "derive": a.get("derive"), "timeout_s": int(a.get("timeout_s") or 600),
            "cores": max(1, min(int(a.get("cores") or 1), max_slots())),
            "env": {k: os.environ[k] for k in ENV_KEEP if os.environ.get(k)}}, corners or {"typical": {}}


def circuit(a):
    """(template text or None, folder of its relative includes)."""
    n = sum(bool(a.get(k)) for k in ("netlist", "netlist_text", "command"))
    if n != 1:
        raise Fail("give one of netlist, netlist_text or command")
    if a.get("command"):
        return None, os.getcwd()
    if a.get("netlist_text"):
        return a["netlist_text"], os.getcwd()
    p = need_file(apath(a["netlist"]), "netlist")
    return open(p, errors="replace").read(), os.path.dirname(p)


def t_sim_submit(a):
    base, corners = job_common(a)
    text, folder = circuit(a)
    sets = a.get("param_sets") or [a.get("params") or {}]
    if not isinstance(sets, list) or not all(isinstance(s, dict) for s in sets):
        raise Fail("param_sets must be a list of objects {parameter: value}")
    if len(sets) * len(corners) > 1000:
        raise Fail(f"{len(sets) * len(corners)} runs in one call, the limit is 1000: use a study")
    fixed = a.get("params") or {} if a.get("param_sets") else {}
    name = a.get("name") or re.sub(r"[^A-Za-z0-9_-]", "_", os.path.splitext(os.path.basename(
        a.get("netlist") or "sim"))[0]).strip("_-")[:50] or "sim"
    if not NAME.match(name) or re.search(r"\.\d+$", name):
        raise Fail("name: letters, digits, _ - only")
    for s in sets:  # find a wrong parameter or corner now, not in every run
        for c in corners.values():
            if text is not None:
                render(text, {**fixed, **s}, c, folder)
    os.makedirs(f"{root_dir()}/runs", exist_ok=True)
    if os.path.isdir(f"{root_dir()}/studies/{name}"):
        raise Fail(f"{name} is the name of a study: choose another one")
    k = max([int(p.rsplit(".", 1)[1]) for p in glob.glob(f"{root_dir()}/runs/{name}.*") if p.rsplit(".", 1)[1].isdigit()] + [0])
    sent = time.time()
    keep, jobs = a.get("keep_raw", len(sets) * len(corners) <= 20), []
    for s in sets:
        for c, corner in corners.items():
            while True:  # mkdir is atomic: two agents never share a folder, with or without a manager
                k += 1
                d = f"{root_dir()}/runs/{name}.{k}"
                try:
                    os.mkdir(d)
                    break
                except FileExistsError:
                    pass
            job = {**base, "id": f"{name}.{k}", "batch": name, "owner": owner_of(a), "params": {**fixed, **s}, "corner": corner,
                   "corner_name": c, "folder": folder, "command": a.get("command"), "mem_key": name, "dir": d, "keep_raw": keep, "sent": sent}
            if text is not None:
                with open(f"{d}/template.spice", "w") as f:
                    f.write(text)
            write_json(f"{d}/job.json", job)
            jobs.append(job)
    ids = [j["id"] for j in jobs]
    span = ids[0] if len(ids) == 1 else f"{ids[0]} .. {ids[-1]}"
    try:
        ask({"op": "submit", "jobs": jobs})
        how = f"queued {len(ids)} run{'s' * (len(ids) > 1)}: {span}. At most {max_slots()} simulations run at once."
    except NoManager as ex:
        for j in jobs:
            subprocess.Popen([sys.executable, os.path.abspath(__file__), "queue", j["dir"]], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        how = (f"the simulation manager is not available ({ex}): started {len(ids)} run{'s' * (len(ids) > 1)} directly, {span}. "
               f"They still share the limit of {max_slots()}. sim_wait and sim_status work as usual, studies do not.")
    target = json.dumps({"ids": ids if len(ids) < 4 else [name]})
    return {"text": how + f"\nfolders: {root_dir()}/runs/<run>/ (deck.spice, sim.log, result.json"
            f"{', deck.raw' if keep else '; no raw files, keep_raw=true would keep them'})\n"
            "Go on with other work; call sim_wait when the results are needed. Any other tool result also mentions runs "
            f"that finished meanwhile.\nshell form of the wait: {sys.executable} {os.path.abspath(__file__)} wait '{target}'"}


def progress(b):
    sys.stdout.write("\n@@IIC_PROGRESS@@" + json.dumps(b) + "\n")
    sys.stdout.flush()


def t_sim_wait(a):
    ids = names(a)
    tmo = float(a.get("timeout_s") or 3600)
    end = time.time() + tmo
    if a.get("_watch_stdin"):  # the agent's server holds this pipe: closed means nobody waits any more
        def watch():
            # not sys.stdin: Python aborts at exit (core dump) while a thread is blocked in its buffered reader
            while os.read(0, 4096):
                pass
            os._exit(0)
        threading.Thread(target=watch, daemon=True).start()
    q = {"op": "wait", "owner": owner_of(a), "ids": ids, "mode": a.get("mode"), "until": a.get("until")}
    while True:
        try:
            q["timeout_s"] = max(0.0, end - time.time())
            r = ask(q, 60, progress)
            break
        except NoManager:
            runs = disk_runs(ids, q["owner"])
            if ids and not runs:
                raise Fail(f"no run named {', '.join(ids)} (and no simulation manager, which studies need)")
            fin = [x for x in runs if x["res"]]
            mode = a.get("mode") or ("all" if ids else "any")
            if len(fin) == len(runs) or fin and mode == "any" and ids or time.time() > end:
                r = {"finished": len(fin) == len(runs), "count": len(runs), "done": len(fin), "runs": fin,
                     "open": [x for x in runs if not x["res"]], "studies": []}
                break
            time.sleep(1)
    if not r["count"]:
        return {"text": "nothing to wait for: this agent has no open runs or studies"}
    o = []
    if r["finished"]:
        o.append(f"finished: {r['done']} of {r['count']}")
    elif r["done"]:
        o.append(f"finished so far: {r['done']} of {r['count']}; the rest goes on")
    else:
        o.append(f"STILL RUNNING after {tmo:g} s. Call sim_wait again with the same arguments, or do other work first")
    if r["runs"]:
        o.append(run_table(r["runs"]))
    if r["open"]:
        n = sum(x["state"] == "running" for x in r["open"])
        o.append(f"open: {n} running, {len(r['open']) - n} queued ({', '.join(x['id'] for x in r['open'][:8])}"
                 f"{' ...' if len(r['open']) > 8 else ''})")
    o += [study_text(s) for s in r["studies"]]
    bad = r["finished"] and r["runs"] and not r["studies"] and all(x["state"] != "done" for x in r["runs"])
    return {"text": "\n".join(o), "is_error": bool(bad)}


def names(a):
    v = a.get("ids")
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else [v] if v else []


def t_sim_status(a):
    ids = names(a)
    try:
        r = ask({"op": "status", "owner": owner_of(a), "ids": ids, "all": a.get("all_agents")})
    except NoManager as ex:
        runs = disk_runs(ids, owner_of(a))
        return {"text": f"the simulation manager is not available ({ex}); from the files:\n" +
                (run_table(runs[-40:]) if runs else "no runs")}
    n = {k: sum(v[k] for v in r["owners"].values()) for k in (0, 1)}
    o = [f"{n[0]} of {r['slots']} slots busy, {n[1]} queued, {r['mem_free'] / 1e9:.1f} GB memory free"]
    if len(r["owners"]) > 1 or a.get("all_agents"):
        o.append("agents: " + "; ".join(f"{k}{' (you)' if k == owner_of(a) else ''}: {v[0]} running, {v[1]} queued"
                                        for k, v in r["owners"].items()))
    runs = r["runs"]
    if runs:
        act = [x for x in runs if x["state"] in ("running", "queued")]
        old = [x for x in runs if x not in act]
        keep = runs if ids else act[:30] + old[-15:]
        o.append(run_table(keep) + (f"\n({len(runs) - len(keep)} more runs)" if len(keep) < len(runs) else ""))
    o += [study_text(s) for s in r["studies"]]
    if not runs and not r["studies"]:
        o.append("no runs or studies of this agent" + ("" if a.get("all_agents") else "; all_agents=true shows the others"))
    return {"text": "\n".join(o)}


def t_sim_results(a):
    ids = names(a)
    if not ids:
        raise Fail("ids: run, batch or study names")
    sort, rows, note = a.get("sort"), [], []
    for i in ids:
        d = f"{root_dir()}/studies/{i}"
        if os.path.isdir(d):
            cfg = read_json(f"{d}/study.json") or {}
            first = next(iter(cfg.get("corners") or {"typical": 0}))
            for p in load_points(d):
                for c, m in p["corners"].items():
                    rows.append({"run": f"{i}/{p['n']}", "topology": p["topology"], "corner": c, "state":
                                 ["meets specs", "typical only", "misses", "failed"][level(p)], "p": p["params"], "m": m,
                                 "reason": p.get("reason", ""), "typ": c == first})
        else:
            for r in disk_runs([i], owner_of(a)):
                if r["res"]:
                    rows.append({"run": r["id"], "corner": r["corner"], "state": r["state"], "p": r["params"],
                                 "m": r["res"]["metrics"], "reason": r["res"].get("reason", ""), "typ": True})
    if not rows:
        raise Fail(f"no finished results for {', '.join(ids)}")
    pk = list(dict.fromkeys(k for r in rows for k in r["p"]))
    mk = list(dict.fromkeys(k for r in rows for k in r["m"]))
    want = [str(x) for x in a.get("metrics") or []]
    lost = [k for k in want + ([sort.lstrip("-")] if sort else []) if k not in mk + pk]
    if lost:
        raise Fail(f"no metric or parameter named {', '.join(lost)}. Metrics: {', '.join(mk)}")
    out = apath(a.get("csv") or f"{root_dir()}/{ids[0]}_results.csv")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["run", "topology", "corner", "state"] + pk + mk + ["reason"])
    for r in rows:
        w.writerow([r["run"], r.get("topology", ""), r["corner"], r["state"]] + [r["p"].get(k, "") for k in pk] +
                   [r["m"].get(k, "") for k in mk] + [r["reason"]])
    with open(out, "w", newline="") as f:
        f.write(buf.getvalue())
    show = [r for r in rows if r["typ"]] if len({r["corner"] for r in rows}) > 1 and any("topology" in r for r in rows) else rows
    if len(show) < len(rows):
        note.append("table: typical corner only")
    if sort:
        k, neg = sort.lstrip("-"), sort.startswith("-")
        show = sorted(show, key=lambda r: (lambda v: (v is None, -v if neg and v is not None else v or 0))(
            r["m"].get(k, r["p"].get(k))))
    lim = int(a.get("limit") or 30)
    cols = want or mk[:14]
    tab = grid([[r["run"], r["state"], r["corner"]] + [fmt(r["p"].get(k)) for k in pk] + [fmt(r["m"].get(k)) for k in cols]
                for r in show[:lim]], ["run", "state", "corner"] + pk + cols)
    if not want and mk[14:]:
        note.append(hidden(mk[14:]))
    if len(show) > lim:
        note.append(f"{lim} of {len(show)} rows shown")
    return {"text": f"{len(rows)} results, all of them with every metric: {out}\n" + tab + "".join(f"\n({n})" for n in note)}


def t_sim_stop(a):
    try:
        r = ask({"op": "stop", "owner": owner_of(a), "ids": names(a), "force": a.get("force")})
        return {"text": f"stopped {r['stopped']} of {r['named']} (the others had finished)" if r["stopped"] < r["named"] else
                f"stopped {r['stopped']}"}
    except NoManager:
        n = 0
        runs = disk_runs(names(a), None) if names(a) else []
        if not a.get("force") and any(r["owner"] != owner_of(a) for r in runs):
            raise Fail("started by another agent: nothing stopped (force=true overrides)")
        live = {**processes("queue"), **processes("exec")}
        for r in runs:
            if not r["res"]:
                if r["dir"] in live:
                    os.killpg(live[r["dir"]], signal.SIGKILL)
                write_json(f"{r['dir']}/result.json", {"ok": False, "state": "stopped", "metrics": {}, "reason": "stopped",
                                                       "finished": time.time()})
                n += 1
        return {"text": f"stopped {n} (without the manager)"}


def study_request(q):
    try:
        return ask(q)["study"]
    except NoManager as ex:
        raise Fail(f"studies need the simulation manager, which is not available: {ex}\nSingle runs still work "
                   "(sim_submit starts them directly).")


STUDY_KEYS = ("params", "specs", "objective", "method", "budget", "max_parallel", "stop_at_specs", "seed", "start_points",
              "timeout_s")


def t_study_start(a):
    base, corners = job_common(a)
    name = a.get("name") or ""
    if not NAME.match(name) or re.search(r"\.\d+$", name):
        raise Fail("name: letters, digits, _ - only")
    if not isinstance(a.get("params") or {}, dict):
        raise Fail('params must be an object such as {"w1": {"min": "1u", "max": "50u", "step": "0.1u"}}')
    tops = a.get("topologies") or {"main": {k: a.get(k) for k in ("netlist", "netlist_text", "command") if a.get(k)}}
    if a.get("topologies") and any(a.get(k) for k in ("netlist", "netlist_text", "command")):
        raise Fail("give topologies, or one netlist / netlist_text / command, not both")
    cfg = {**base, "name": name, "owner": owner_of(a), "state": "running", "created": time.time(), "corners": corners,
           "params": a.get("params") or {}, "specs": a.get("specs"), "objective": a.get("objective"),
           "method": a.get("method") or "auto", "max_parallel": a.get("max_parallel"),
           "stop_at_specs": bool(a.get("stop_at_specs")), "start_points": a.get("start_points"),
           "seed": int(a["seed"]) if a.get("seed") is not None else int.from_bytes(os.urandom(3), "big"), "topologies": {}}
    d, texts = f"{root_dir()}/studies/{name}", {}
    if os.path.exists(f"{d}/study.json"):
        raise Fail(f"a study named {name} exists already: use study_update on it, or another name")
    nmax = 0
    for t, v in tops.items():
        if not NAME.match(t) or not isinstance(v, dict):
            raise Fail("topologies: {name: {netlist | netlist_text | command, params?, fixed?}}")
        text, folder = circuit(v)
        par = {**cfg["params"], **(v.get("params") or {})}
        nmax = max(nmax, len(par))
        cfg["topologies"][t] = {"folder": folder, "command": v.get("command"), "params": v.get("params"),
                                "fixed": {**(a.get("fixed") or {}), **(v.get("fixed") or {})}}
        texts[t] = text
    cfg["budget"] = int(a.get("budget") or min(2000, max(60, 40 * nmax) * (1 + 0.5 * (len(tops) - 1))))
    if not 4 <= cfg["budget"] <= 20000:
        raise Fail("budget: 4 to 20000 points")
    spaces = make_search(cfg)[0]
    for t, text in texts.items():
        if text is not None:
            p = {**cfg["topologies"][t]["fixed"], **spaces[t].params([0.5] * spaces[t].d)}
            for c in corners.values():
                render(text, p, c, cfg["topologies"][t]["folder"])
    os.makedirs(d, exist_ok=True)
    for t, text in texts.items():
        if text is not None:
            with open(f"{d}/{t}.spice", "w") as f:
                f.write(text)
    try:
        s = study_request({"op": "study_start", "owner": cfg["owner"], "study": cfg})
    except Fail:
        if not os.path.exists(f"{d}/study.json"):
            shutil.rmtree(d, ignore_errors=True)
        raise
    sh = f"{sys.executable} {os.path.abspath(__file__)}"
    return {"text": f"study {name} started: {nmax} parameters, {len(tops)} topolog{'y' if len(tops) == 1 else 'ies'}, "
            f"{len(corners)} corner{'s' * (len(corners) > 1)}, budget {s['budget']} points, method {s['method']}, seed {cfg['seed']}, up to "
            f"{cfg['max_parallel'] or max_slots()} simulations at once\nfolder: {d}\nGo on with other work. "
            f"sim_wait ids=[\"{name}\"] returns when it ends, study_status shows the progress.\nshell form of the wait: "
            f"{sh} wait '{{\"ids\": [\"{name}\"]}}'"}


def t_study_status(a):
    return {"text": study_text(study_request({"op": "study_status", "owner": owner_of(a), "name": a.get("name")}), True)}


def t_study_update(a):
    if a.get("action") not in (None, "", "stop", "pause", "resume", "adopt"):
        raise Fail("action must be stop, pause, resume or adopt")
    change = {k: a[k] for k in STUDY_KEYS if a.get(k) is not None and k not in ("start_points", "seed")}
    if "params" in change:
        old = read_json(f"{root_dir()}/studies/{a.get('name')}/study.json") or {}
        change["params"] = {**(old.get("params") or {}), **change["params"]}
    if "budget" in change:
        change["budget"] = int(change["budget"])
    pts = [x if "params" in x else {"params": x} for x in a.get("add_points") or []]
    if not change and not pts and not a.get("action"):
        raise Fail(f"nothing to do: give action, add_points or one of {', '.join(k for k in STUDY_KEYS if k not in ('seed', 'start_points'))}")
    s = study_request({"op": "study_update", "owner": owner_of(a), "name": a.get("name"), "action": a.get("action"),
                       "change": change, "add_points": pts, "force": a.get("force")})
    return {"text": "updated. " + study_text(s)}


def t_sim_news(a):
    """Internal: the server calls it after other tools to mention finished runs. Never starts a manager."""
    try:
        r = talk({"op": "news", "owner": owner_of(a)}, 5)
    except NoManager:
        return {"text": json.dumps({"open": True, "text": ""})}
    o = [n["text"] for n in r["news"] if "text" in n]
    runs = [n["run"] for n in r["news"] if "run" in n]
    if runs:
        ok = sum(x["state"] == "done" for x in runs)
        o.append(f"{len(runs)} simulation{'s' * (len(runs) > 1)} finished ({ok} ok): " + ", ".join(x["id"] for x in runs[:10]) +
                 (" ..." if len(runs) > 10 else "") + ". sim_results shows them")
    return {"text": json.dumps({"open": r["open"], "text": "\n".join(o)})}


TOOLS = {"sim_submit": t_sim_submit, "sim_wait": t_sim_wait, "sim_status": t_sim_status, "sim_results": t_sim_results,
         "sim_stop": t_sim_stop, "study_start": t_study_start, "study_status": t_study_status,
         "study_update": t_study_update, "sim_news": t_sim_news}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "manager":
        manager_main()
    elif cmd == "exec":
        run_job(sys.argv[2])
    elif cmd == "queue":
        wait_slot(sys.argv[2])
    elif f"sim_{cmd}" in TOOLS or cmd in TOOLS:
        try:
            r = TOOLS.get(f"sim_{cmd}") or TOOLS[cmd]
            r = r(json.loads(sys.argv[2]) if len(sys.argv) > 2 else {})
        except Fail as ex:
            r = {"text": str(ex), "is_error": True}
        print(r["text"])
        sys.exit(1 if r.get("is_error") else 0)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
