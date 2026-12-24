#!/usr/bin/env python3
"""
iic_osic_mcp.py - MCP server (stdio, Python standard library only) that connects an AI agent
to a running IIC-OSIC-TOOLS container: the open-source IC design tools (xschem, ngspice, Xyce,
magic, KLayout, netgen, LibreLane/OpenROAD, Yosys, Verilator, Icarus, cocotb, ...) with the
open PDKs it ships (sky130A, gf180mcuD, ihp-sg13g2, ihp-sg13cmos5l, ics55, asap7).

On the host it only ever runs `docker ps`, `docker inspect` and `docker exec` into that one
container (or the same commands of podman, via IIC_DOCKER).

Tools
  environment   container, image version, active and installed PDKs, tools, cores, display mode
  run_command   run a bash command (login shell, optional PDK switch) and return its output
  start_job     start a long command detached, logged under <workdir>/.mcp_jobs/<name>/
  job_status    state, exit code and log tail of one job, or a list of all jobs
  stop_job      stop a running job (its whole process group)
  write_file    create, overwrite or append to a text file in the container
  read_file     read a text file (line range), clipped to a safe size
  view_image    return a PNG/JPEG/GIF/WebP from the container as an image (optional downscale)
  launch_gui    start a GUI program detached on the container's X display
  screenshot    capture that display as a PNG

Native EDA tools (each drives one program in batch mode and returns parsed results; the work
is done by eda_helper.py and the eda_*.py modules, which this server copies into the container
on first use)
  orientation   tool_guide (which of the installed programs to use)  pdk_info
  analog        xschem_netlist  xschem_export  ngspice_run  xyce_run  plot_waveforms
                measure_waveform  op_report  gmid_lookup  veriloga_compile
  layout        layout_render  layout_info  magic_drc  klayout_drc  gdscheck_drc  magic_extract
                netgen_lvs  klayout_lvs  parasitic_report  kpex_extract  erc_check  gds_diff
                gds_fill  macro_export
  digital       verilog_lint  sv_lint  verilog_sim  vhdl_sim  cocotb_run  coverage_report
                formal_verify  equiv_check  cdc_check  hdl_convert  yosys_synth  sta_run
                librelane_run  librelane_report  fpga_build  riscv_run
  RF            sparam_report  fit_lumped  inductance_extract  capacitance_extract

Simulation manager (eda_simd.py, a daemon in the container shared by all agents; started on demand)
  runs          sim_submit  sim_wait  sim_status  sim_results  sim_stop
  studies       study_start  study_status  study_update   (search circuit parameters automatically)

Environment variables (all optional)
  IIC_CONTAINER   container name; default: the one running container whose name or image
                  contains IIC_MATCH
  IIC_MATCH       substring used to find the container (default "iic-osic-tools")
  IIC_DOCKER      docker (or podman) executable (default "docker")
  IIC_PDK         PDK to select for every call that does not name one (default: the
                  container's own default / $DESIGNS/.designinit)
  IIC_WORKDIR     default working directory (default /foss/designs)
  IIC_DISPLAY     X display inside the container (default :1)
  IIC_XVFB        "1" (default): start a headless Xvfb on IIC_DISPLAY when no X server is there
  IIC_XVFB_SIZE   Xvfb screen (default 2552x1308x24)
  IIC_QUIET       "1" (default): set IIC_OSIC_TOOLS_QUIET=1 so login shells skip the
                  "[INFO] Final PATH" banner in every result
  IIC_AGENT       name of this agent in the simulation manager (default: client name + 4 random digits)
  IIC_SIM_DIR     folder of simulation runs and studies (default <designs>/.mcp_sims)
  IIC_SIM_SLOTS   simulations run at once (default: CPU threads - 2; read when the manager starts)
  IIC_WAIT_S      longest single sim_wait call in seconds (default 3000 for Claude Code, else 50)
"""
import base64
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
import uuid

SERVER_NAME = "iic-osic-tools"
SERVER_VERSION = "3.2.1"
DOCKER = os.environ.get("IIC_DOCKER", "docker")
MATCH = os.environ.get("IIC_MATCH", "iic-osic-tools").lower()
DEFAULT_PDK = os.environ.get("IIC_PDK", "").strip()
DISPLAY = os.environ.get("IIC_DISPLAY", ":1")
WORKDIR = os.environ.get("IIC_WORKDIR", "/foss/designs")
XVFB = os.environ.get("IIC_XVFB", "1") != "0"
XVFB_SIZE = os.environ.get("IIC_XVFB_SIZE", "2552x1308x24")
QUIET = os.environ.get("IIC_QUIET", "1") != "0"
MAX_CHARS = 30000
MAX_IMAGE_BYTES = 4_500_000
JOB_DIR = ".mcp_jobs"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
PDK_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no console pop-ups on Windows


class ToolError(Exception):
    pass


def dec(b):
    return (b or b"").decode("utf-8", errors="replace")


def clip(text, limit=MAX_CHARS):
    if len(text) <= limit:
        return text
    head, tail = limit // 3, limit - limit // 3
    return (text[:head] + f"\n... [{len(text) - limit} characters cut] ...\n" + text[-tail:])


def run(args, timeout, input_bytes=None):
    kwargs = dict(capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    if input_bytes is None:
        kwargs["stdin"] = subprocess.DEVNULL  # never let docker read the MCP stream
    else:
        kwargs["input"] = input_bytes
    try:
        return subprocess.run(args, **kwargs)
    except FileNotFoundError:
        raise ToolError(f"Could not run '{DOCKER}'. Is Docker installed and on PATH? "
                        "(Set IIC_DOCKER to the full path of docker / podman if not.)")
    except subprocess.TimeoutExpired:
        raise ToolError(f"Timed out after {timeout} s. The process may still be running in the "
                        "container. Use start_job for anything long, then poll job_status.")


# ---------------------------------------------------------------- container helpers

def find_container():
    name = os.environ.get("IIC_CONTAINER")
    if name:
        return name
    r = run([DOCKER, "ps", "--format", "{{.Names}}\t{{.Image}}"], 30)
    if r.returncode != 0:
        raise ToolError("docker ps failed: " + dec(r.stderr).strip() + "\nIs Docker running?")
    names = [line.split("\t")[0] for line in dec(r.stdout).splitlines() if MATCH in line.lower()]
    if not names:
        raise ToolError("No running IIC-OSIC-TOOLS container found. Ask the user to start it: "
                        "re-run this repo's installer (it starts an existing container), "
                        "`docker start <name>`, or start_vnc.sh / start_vnc.bat from IIC-OSIC-TOOLS.")
    if len(names) > 1:
        raise ToolError("Several matching containers are running: " + ", ".join(names)
                        + ". Set IIC_CONTAINER to pick one.")
    return names[0]


def exec_args(container, workdir, *flags):
    env = ["-e", f"DISPLAY={DISPLAY}"]
    if QUIET:
        env += ["-e", "IIC_OSIC_TOOLS_QUIET=1"]
    return [DOCKER, "exec", *flags, "-w", workdir, *env, container]


def pdk_prefix(pdk=None, lib=None):
    """Shell snippet that switches the PDK the same way `sak-pdk` does (it is an alias for
    `source sak-pdk-script.sh` in the container). Empty if no PDK is requested."""
    pdk = (pdk or DEFAULT_PDK or "").strip()
    if not pdk:
        return ""
    if not PDK_RE.match(pdk) or (lib and not PDK_RE.match(lib)):
        raise ToolError(f"Invalid PDK / standard-cell library name: {pdk!r} {lib!r}")
    args = shlex.quote(pdk) + (" " + shlex.quote(lib) if lib else "")
    # sak-pdk-script.sh's exit status is not meaningful (its last line is `[ -n "$GF_PDK_OPTION" ]
    # && echo ...`, false for most PDKs), so check the result instead
    return (f"source sak-pdk-script.sh {args} >/dev/null 2>&1; "
            f"[ \"$PDK\" = {shlex.quote(pdk)} ] || "
            f"{{ echo 'PDK switch failed: {pdk} (installed: '\"$(ls $PDK_ROOT | tr '\\n' ' ')\"')' >&2; exit 97; }}; ")


def ensure_display(container):
    """Start a headless Xvfb on DISPLAY if no X server listens there. Containers started in the
    X-forwarding/WSLg mode (start_x) have no VNC desktop on :1; without this GUIs and screenshots
    fail, and DISPLAY=:0 would put windows on the user's own desktop."""
    if not XVFB:
        return ""
    num = DISPLAY.split(":")[-1].split(".")[0]
    r = run([DOCKER, "exec", container, "bash", "-c", f"test -S /tmp/.X11-unix/X{num}"], 30)
    if r.returncode == 0:
        return ""
    r = run([DOCKER, "exec", "-d", container, "bash", "-lc",
             f"command -v Xvfb >/dev/null && Xvfb {DISPLAY} -screen 0 {XVFB_SIZE} -nolisten tcp"], 30)
    if r.returncode != 0:
        return f" (no X server on {DISPLAY} and Xvfb could not be started)"
    run([DOCKER, "exec", container, "bash", "-c",
         f"for i in $(seq 1 30); do test -S /tmp/.X11-unix/X{num} && exit 0; sleep 0.2; done; exit 1"], 30)
    return f" (started a headless Xvfb on {DISPLAY}: the container had no X server there)"


def text_result(text, is_error=False):
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def format_proc(r):
    out = f"exit code: {r.returncode}\n"
    if r.stdout:
        out += "--- stdout ---\n" + dec(r.stdout) + "\n"
    if r.stderr:
        out += "--- stderr ---\n" + dec(r.stderr) + "\n"
    return clip(out.rstrip())


def job_name(args):
    name = str(args.get("name", "")).strip()
    if not NAME_RE.match(name):
        raise ToolError("Job name must be 1-64 characters of letters, digits, '_', '-', '.'.")
    return name


def job_root(args):
    return (args.get("jobs_dir") or f"{WORKDIR}/{JOB_DIR}").rstrip("/")


# ---------------------------------------------------------------- tools

ENV_SCRIPT = r'''
echo "version: ${IIC_OSIC_TOOLS_VERSION:-unknown}"
echo "pdk: $PDK   std_cell_library: $STD_CELL_LIBRARY   pdk_root: $PDK_ROOT"
echo "installed_pdks: $(ls "$PDK_ROOT" 2>/dev/null | grep -v -e ciel -e '\.txt$' | tr '\n' ' ')"
echo "cores: $(nproc)   memory: $(free -g | awk '/Mem:/{print $2" GB total, "$7" GB available"}')"
echo "user: uid $(id -u)   home: $HOME   designs: $DESIGNS"
d=${DISPLAY#*:}; d=${d%%.*}
if [ -S /tmp/.X11-unix/X$d ]; then echo "display: $DISPLAY (X server present)"; else echo "display: $DISPLAY (no X server yet: launch_gui/screenshot start a headless Xvfb)"; fi
echo "x_sockets: $(ls /tmp/.X11-unix 2>/dev/null | tr '\n' ' ')"
printf "tools:"; for t in xschem ngspice xyce qucs-s openvaf magic klayout netgen librelane openroad yosys sta iverilog verilator cocotb-config ghdl python3; do command -v $t >/dev/null && printf " %s" $t || printf " (%s missing)" $t; done; echo
[ -f "$DESIGNS/.designinit" ] && echo "designinit: $DESIGNS/.designinit (overrides defaults)"
echo "designs_dir_entries: $(ls "${DESIGNS:-/foss/designs}" 2>/dev/null | head -40 | tr '\n' ' ')"
'''


def tool_environment(args):
    c = find_container()
    r = run([DOCKER, "inspect", "-f", "{{.Config.Image}}", c], 30)
    image = dec(r.stdout).strip() if r.returncode == 0 else "?"
    r = run(exec_args(c, WORKDIR) + ["bash", "-lc", pdk_prefix(args.get("pdk")) + ENV_SCRIPT], 60)
    return text_result(clip(f"container: {c}\nimage: {image}\nworkdir default: {WORKDIR}\n"
                            f"default pdk (IIC_PDK): {DEFAULT_PDK or '(container default)'}\n"
                            + dec(r.stdout) + (dec(r.stderr) if r.returncode else "")))


def tool_run_command(args):
    command = args["command"]
    workdir = args.get("workdir") or WORKDIR
    timeout = int(args.get("timeout_s") or 300)
    c = find_container()
    script = pdk_prefix(args.get("pdk"), args.get("std_cell_library")) + command
    return text_result(format_proc(run(exec_args(c, workdir) + ["bash", "-lc", script], timeout)))


JOB_WRAPPER = r'''#!/bin/bash
# written by iic_osic_mcp start_job
J=%(jdir)s
echo $$ > "$J/pid"
rm -f "$J/rc"
{
  echo "START $(date '+%%F %%T') job=%(name)s"
  echo "CMD "%(cmd_one_line)s
  cd %(workdir)s || { echo "DONE rc=98 (cannot cd to workdir)"; echo 98 > "$J/rc"; exit 98; }
  %(pdk)s
  bash "$J/cmd.sh"
  rc=$?
  echo "DONE rc=$rc $(date '+%%F %%T')"
  echo $rc > "$J/rc"
} > "$J/log.txt" 2>&1
'''


def tool_start_job(args):
    name = job_name(args)
    command = args["command"]
    workdir = args.get("workdir") or WORKDIR
    root = job_root(args)
    if not root.startswith("/"):
        root = f"{WORKDIR}/{root}"
    jdir = f"{root}/{name}"
    c = find_container()
    # refuse to start over a job that is still running
    r = run(exec_args(c, WORKDIR) + ["bash", "-c",
            f'test -f {shlex.quote(jdir)}/pid && ! test -f {shlex.quote(jdir)}/rc && '
            f'kill -0 "$(cat {shlex.quote(jdir)}/pid)" 2>/dev/null'], 30)
    if r.returncode == 0:
        raise ToolError(f"Job '{name}' is still running. Poll job_status, stop_job it, or use "
                        "another name.")
    wrapper = JOB_WRAPPER % {
        "name": name,
        "jdir": shlex.quote(jdir),
        "cmd_one_line": shlex.quote(" ".join(command.split()))[:500],
        "workdir": shlex.quote(workdir),
        "pdk": pdk_prefix(args.get("pdk"), args.get("std_cell_library")).replace("exit 97", 'echo 97 > "$J/rc"; exit 97'),
    }
    # the wrapper and the command go into files through stdin: no shell quoting of the command
    payload = json.dumps({"run.sh": wrapper, "cmd.sh": command + "\n"})
    writer = ("import json,os,sys; d=sys.argv[1]; os.makedirs(d, exist_ok=True); "
              "[open(os.path.join(d,k),'w').write(v) for k,v in json.load(sys.stdin).items()]")
    r = run(exec_args(c, WORKDIR, "-i") + ["python3", "-c", writer, jdir], 60,
            input_bytes=payload.encode("utf-8"))
    if r.returncode != 0:
        raise ToolError("Could not write the job files: " + dec(r.stderr).strip())
    r = run(exec_args(c, WORKDIR, "-d") + ["bash", "-lc", f"setsid bash {shlex.quote(jdir)}/run.sh"], 30)
    if r.returncode != 0:
        raise ToolError("Failed to start the job: " + dec(r.stderr).strip())
    return text_result(f"Started job '{name}' in {workdir}. Log: {jdir}/log.txt (ends with "
                       f"'DONE rc=N'). Poll with job_status(name='{name}'); jobs die if the "
                       "container stops or the host sleeps.")


STATUS_ONE = r'''
j=$1; n=$2
[ -d "$j" ] || { echo "no such job: $j"; exit 2; }
if [ -f "$j/rc" ]; then st="done rc=$(cat "$j/rc")";
elif [ -f "$j/pid" ] && kill -0 "$(cat "$j/pid")" 2>/dev/null; then st="running (pid $(cat "$j/pid"))";
else st="died (no exit code: killed, or the container restarted)"; fi
echo "state: $st"
echo "log: $j/log.txt ($(wc -l < "$j/log.txt" 2>/dev/null || echo 0) lines, modified $(date -r "$j/log.txt" '+%F %T' 2>/dev/null))"
echo "--- last $n lines ---"
tail -n "$n" "$j/log.txt" 2>/dev/null
'''

STATUS_ALL = r'''
r=$1
[ -d "$r" ] || { echo "no jobs yet ($r)"; exit 0; }
for j in $(ls -1t "$r"); do d="$r/$j"; [ -d "$d" ] || continue
  if [ -f "$d/rc" ]; then st="done rc=$(cat "$d/rc")";
  elif [ -f "$d/pid" ] && kill -0 "$(cat "$d/pid")" 2>/dev/null; then st="running";
  else st="died"; fi
  printf "%-32s %-12s %s\n" "$j" "$st" "$(date -r "$d/log.txt" '+%F %T' 2>/dev/null)"
done
'''


def tool_job_status(args):
    c = find_container()
    root = job_root(args)
    if args.get("name"):
        name = job_name(args)
        n = max(1, min(int(args.get("tail_lines") or 30), 400))
        r = run(exec_args(c, WORKDIR) + ["bash", "-c", STATUS_ONE, "_", f"{root}/{name}", str(n)], 30)
    else:
        r = run(exec_args(c, WORKDIR) + ["bash", "-c", STATUS_ALL, "_", root], 30)
    return text_result(clip(dec(r.stdout) + dec(r.stderr)), r.returncode not in (0,))


def tool_stop_job(args):
    name = job_name(args)
    jdir = f"{job_root(args)}/{name}"
    c = find_container()
    script = (f'd={shlex.quote(jdir)}; [ -f "$d/pid" ] || {{ echo "no such job"; exit 2; }}; '
              f'p=$(cat "$d/pid"); if kill -0 $p 2>/dev/null; then kill -TERM -- -$p 2>/dev/null || kill -TERM $p; '
              f'sleep 1; kill -0 $p 2>/dev/null && kill -KILL -- -$p 2>/dev/null; '
              f'[ -f "$d/rc" ] || echo 143 > "$d/rc"; echo "DONE rc=143 (stopped by stop_job)" >> "$d/log.txt"; '
              f'echo "stopped {name}"; else echo "{name} was not running"; fi')
    r = run(exec_args(c, WORKDIR) + ["bash", "-c", script], 30)
    return text_result(dec(r.stdout) + dec(r.stderr), r.returncode != 0)


def tool_write_file(args):
    path, content = args["path"], args["content"]
    op = ">>" if args.get("append") else ">"
    c = find_container()
    script = f'mkdir -p -- "$(dirname -- "$1")" && cat {op} "$1"'
    r = run(exec_args(c, WORKDIR, "-i") + ["bash", "-c", script, "_", path], 60,
            input_bytes=content.encode("utf-8"))
    if r.returncode != 0:
        raise ToolError("Write failed: " + dec(r.stderr).strip())
    verb = "Appended" if args.get("append") else "Wrote"
    return text_result(f"{verb} {len(content.encode('utf-8'))} bytes to {path} "
                       f"(relative paths are under {WORKDIR}).")


def tool_read_file(args):
    path = args["path"]
    start = max(1, int(args.get("start_line") or 1))
    count = max(1, min(int(args.get("max_lines") or 400), 5000))
    c = find_container()
    script = ('f=$1; [ -f "$f" ] || { echo "not a file: $f" >&2; exit 2; }; '
              'if grep -qI . "$f" || [ ! -s "$f" ]; then :; else echo "binary file ($(stat -c %s "$f") bytes): '
              'use view_image for images, or run_command for tools like file/xxd" >&2; exit 3; fi; '
              'echo "== $f: $(wc -l < "$f") lines, $(stat -c %s "$f") bytes; showing from line $2 =="; '
              'tail -n +"$2" "$f" | head -n "$3"')
    r = run(exec_args(c, WORKDIR) + ["bash", "-c", script, "_", path, str(start), str(count)], 60)
    if r.returncode != 0:
        raise ToolError(dec(r.stderr).strip() or f"read failed (exit {r.returncode})")
    return text_result(clip(dec(r.stdout)))


IMG_SCRIPT = r'''
import io, os, sys
p, w = sys.argv[1], int(sys.argv[2])
ext = os.path.splitext(p)[1].lower()
mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".gif": "image/gif", ".webp": "image/webp"}.get(ext)
data = open(p, "rb").read()
if ext == ".svg":  # xschem / matplotlib SVGs: render with cairosvg (installed in the image)
    import cairosvg
    data = cairosvg.svg2png(bytestring=data, output_width=(w if w > 0 else None), background_color="white")
    mime = "image/png"
if w > 0 or mime is None or len(data) > %d:
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if im.mode not in ("RGB", "RGBA", "L"):
        im = im.convert("RGBA")
    lim = w if w > 0 else im.width
    if len(data) > %d and w <= 0:
        lim = min(im.width, 2000)
    if im.width > lim:
        im = im.resize((lim, max(1, round(im.height * lim / im.width))))
    buf = io.BytesIO(); im.save(buf, "PNG", optimize=True); data, mime = buf.getvalue(), "image/png"
sys.stdout.write(mime + "\n"); sys.stdout.flush(); sys.stdout.buffer.write(data)
''' % (MAX_IMAGE_BYTES, MAX_IMAGE_BYTES)


def tool_view_image(args):
    path = args["path"]
    width = int(args.get("max_width") or 0)
    c = find_container()
    r = run(exec_args(c, WORKDIR) + ["python3", "-c", IMG_SCRIPT, path, str(width)], 60)
    if r.returncode != 0:
        raise ToolError("Could not read the image: " + dec(r.stderr).strip()[-1500:])
    mime, _, data = r.stdout.partition(b"\n")
    if len(data) > MAX_IMAGE_BYTES:
        raise ToolError(f"Image is {len(data)} bytes after conversion; pass a smaller max_width.")
    return {"content": [{"type": "image", "mimeType": dec(mime).strip(),
                         "data": base64.b64encode(data).decode("ascii")}], "isError": False}


def tool_launch_gui(args):
    command = args["command"]
    workdir = args.get("workdir") or WORKDIR
    c = find_container()
    note = ensure_display(c)
    # with WSLg the container has WAYLAND_DISPLAY set, and Qt programs would open on the host's desktop instead of DISPLAY
    script = "unset WAYLAND_DISPLAY; " + pdk_prefix(args.get("pdk"), args.get("std_cell_library")) + command
    r = run(exec_args(c, workdir, "-d") + ["bash", "-lc", script], 30)
    if r.returncode != 0:
        raise ToolError("Failed to start: " + dec(r.stderr).strip())
    return text_result(f"Started '{command}' on display {DISPLAY} in container {c} (cwd {workdir})"
                       f"{note}. Windows take 1-2 s to appear; wait before a screenshot. "
                       "You cannot click or type in it: use it to show results, and close it after.")


GRAB_SCRIPT = r'''
if command -v import >/dev/null 2>&1; then
  import -window root png:-
elif command -v xwd >/dev/null 2>&1 && command -v convert >/dev/null 2>&1; then
  xwd -root -silent | convert xwd:- png:-
else
  python3 - <<'EOF'
import io, os, sys
from PIL import ImageGrab
buf = io.BytesIO()
ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(buf, "PNG")
sys.stdout.buffer.write(buf.getvalue())
EOF
fi
'''


def tool_screenshot(args):
    c = find_container()
    ensure_display(c)
    r = run(exec_args(c, WORKDIR) + ["bash", "-c", GRAB_SCRIPT], 60)
    if r.returncode != 0 or not r.stdout.startswith(b"\x89PNG"):
        raise ToolError("Screenshot failed (needs ImageMagick, xwd+convert, or Pillow in the "
                        "container): " + dec(r.stderr).strip()[-2000:])
    return {"content": [{"type": "image", "mimeType": "image/png",
                         "data": base64.b64encode(r.stdout).decode("ascii")}], "isError": False}


# ---------------------------------------------------------------- native EDA tools

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
HELPER_MARK = b"@@IIC_RESULT@@"
_helper_ok = set()
_helper_lock = threading.Lock()


def helper_sources():
    """{file name: text} of the container half: eda_helper.py and the eda_*.py tool modules."""
    try:
        out = {}
        for n in sorted(os.listdir(SERVER_DIR)):
            if n.startswith("eda_") and n.endswith(".py"):
                with open(os.path.join(SERVER_DIR, n), encoding="utf-8") as f:
                    out[n] = f.read()
    except OSError as e:
        raise ToolError(f"Could not read the native tool modules in {SERVER_DIR}: {e}")
    if "eda_helper.py" not in out:
        raise ToolError(f"eda_helper.py is missing next to the server ({SERVER_DIR}). Re-run the "
                        "installer: the native EDA tools need the eda_*.py files.")
    return out


HELPER_WRITER = """
import json, os, shutil, sys, tempfile
dst = sys.argv[1]
if not os.path.isfile(dst + "/eda_helper.py"):
    root = os.path.dirname(dst)
    os.makedirs(root, exist_ok=True)
    try:
        os.chmod(root, 0o1777)
    except OSError:
        pass
    tmp = tempfile.mkdtemp(dir=root)
    os.chmod(tmp, 0o755)
    for name, text in json.load(sys.stdin).items():
        with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
            f.write(text)
    try:
        os.rename(tmp, dst)
    except OSError:
        shutil.rmtree(tmp)
"""


def ensure_helper(container):
    """Copy the eda_*.py modules into the container once (content-addressed under /tmp/iic_mcp)."""
    payload = json.dumps(helper_sources(), sort_keys=True).encode("utf-8")
    folder = f"/tmp/iic_mcp/eda_{hashlib.sha256(payload).hexdigest()[:12]}"
    key = (container, folder)
    with _helper_lock:
        if key not in _helper_ok:
            r = run(exec_args(container, "/", "-i") + ["python3", "-c", HELPER_WRITER, folder], 60,
                    input_bytes=payload)
            if r.returncode != 0:
                raise ToolError("Could not copy the native tool modules into the container: "
                                + dec(r.stderr).strip())
            _helper_ok.add(key)
    return f"{folder}/eda_helper.py"


CATALOG_FILE = os.path.join(SERVER_DIR, "tool_catalog.json")


def catalog_entry(e):
    lines = [f"{e['name']} [{e['area']}]: {e['what']}"]
    if e.get("use_when"):
        lines.append(f"  use when: {e['use_when']}")
    if e.get("native"):
        lines.append(f"  native MCP tool: {e['native']}")
    if e.get("cmd"):
        lines.append(f"  {'run here' if e.get('tested') else 'untested'}: {e['cmd']}")
    if e.get("notes"):
        lines.append(f"  notes: {e['notes']}")
    return "\n".join(lines)


def tool_guide(args):
    try:
        with open(CATALOG_FILE, encoding="utf-8") as f:
            cat = json.load(f)
    except (OSError, ValueError) as e:
        raise ToolError(f"tool_catalog.json is missing or unreadable ({e}). Re-run the installer.")
    entries = cat["tools"]
    query, area = str(args.get("query") or "").lower().strip(), str(args.get("area") or "").lower().strip()
    areas = sorted({e["area"] for e in entries})
    if area:
        entries = [e for e in entries if e["area"].lower() == area]
        if not entries:
            raise ToolError(f"No area '{area}'. Areas: {', '.join(areas)}")
    if not query:
        n = sum(e["area"] != "not installed" for e in entries)
        r = [f"{n} programs in IIC-OSIC-TOOLS (checked on image {cat['image']}); * = has a native MCP tool"]
        for ar in ([area] if area else areas):
            r.append(f"[{ar}] " + ", ".join(e["name"] + ("*" if e.get("native") else "")
                                            for e in entries if e["area"].lower() == ar.lower()))
        r.append("Pass query=<program name or task words> for what it does, a tested command line and pitfalls.")
        return text_result("\n".join(r))
    exact = [e for e in entries if e["name"].lower() == query]
    if exact:
        return text_result("\n\n".join(catalog_entry(e) for e in exact))
    words = [w for w in re.split(r"[^a-z0-9+]+", query) if len(w) > 1]

    def score(e):
        name = e["name"].lower()
        rest = " ".join(str(e.get(k) or "") for k in ("area", "what", "use_when", "native", "notes")).lower()
        return sum(5 * (w in name) + 2 * bool(re.search(r"\b" + re.escape(w), rest)) for w in words)
    ranked = sorted(((score(e), e) for e in entries), key=lambda t: -t[0])
    hits = [e for sc, e in ranked if sc > 0][:int(args.get("limit") or 6)]
    if not hits:
        raise ToolError(f"Nothing in the catalog matches '{query}'. Areas: {', '.join(areas)}. "
                        "Call without arguments for the full list.")
    return text_result("\n\n".join(catalog_entry(e) for e in hits))


HOST_ONLY_ARGS = ("workdir", "pdk", "std_cell_library", "background", "job_name")


def native(tool, default_timeout=600):
    def handler(args):
        c = find_container()
        helper = ensure_helper(c)
        workdir = args.get("workdir") or WORKDIR
        payload = {k: v for k, v in args.items() if k not in HOST_ONLY_ARGS}
        b64 = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
        call = f"python3 {helper} {tool} {b64}"
        if args.get("background"):
            name = args.get("job_name") or f"{tool}-{time.strftime('%Y%m%d-%H%M%S')}"
            return tool_start_job({"name": name, "command": call + " --text", "workdir": workdir,
                                   "pdk": args.get("pdk"), "std_cell_library": args.get("std_cell_library")})
        timeout = int(args.get("timeout_s") or default_timeout) + 60
        script = pdk_prefix(args.get("pdk"), args.get("std_cell_library")) + "exec " + call
        r = run(exec_args(c, workdir) + ["bash", "-lc", script], timeout)
        out = r.stdout or b""
        i = out.rfind(HELPER_MARK)
        if i < 0:
            raise ToolError(f"{tool} returned no result (exit {r.returncode}).\n" +
                            clip(dec(out) + "\n" + dec(r.stderr), 8000))
        res = json.loads(out[i + len(HELPER_MARK):].decode("utf-8", "replace"))
        content = [{"type": "text", "text": res.get("text", "")}]
        for img in res.get("images") or []:
            content.append({"type": "image", "mimeType": img.get("mime", "image/png"), "data": img["data"]})
        return {"content": content, "isError": bool(res.get("is_error"))}
    return handler


def tool_librelane_run(args):
    cfg = args.get("config") or "config.json"
    parts = ['librelane --manual-pdk --pdk "$PDK" --pdk-root "$PDK_ROOT"']
    if args.get("tag"):
        if not NAME_RE.match(str(args["tag"])):
            raise ToolError("tag: letters, digits, _ - . only")
        parts.append(f"--run-tag {shlex.quote(str(args['tag']))}")
    if args.get("overwrite"):
        parts.append("--overwrite")
    if args.get("last_run"):
        parts.append("--last-run")
    if args.get("flow"):
        parts.append(f"--flow {shlex.quote(str(args['flow']))}")
    if args.get("from_step"):
        parts.append(f"--from {shlex.quote(str(args['from_step']))}")
    if args.get("to_step"):
        parts.append(f"--to {shlex.quote(str(args['to_step']))}")
    for x in args.get("extra_args") or []:
        parts.append(shlex.quote(str(x)))
    parts.append(shlex.quote(cfg))
    name = args.get("job_name") or f"librelane-{time.strftime('%Y%m%d-%H%M%S')}"
    res = tool_start_job({"name": name, "command": " ".join(parts), "workdir": args.get("workdir") or WORKDIR,
                          "pdk": args.get("pdk"), "std_cell_library": args.get("std_cell_library")})
    res["content"][0]["text"] += ("\nWhen it reports DONE, call librelane_report with design_dir set to the "
                                  "folder holding the config (it picks the newest run under runs/).")
    return res


PDK_PROPS = {
    "pdk": {"type": "string",
            "description": "PDK to select first, as sak-pdk does: sky130A, gf180mcuD, ihp-sg13g2, "
                           "ihp-sg13cmos5l, ics55 (digital only), asap7 (predictive). Default: "
                           "IIC_PDK or the container default."},
    "std_cell_library": {"type": "string",
                         "description": "standard-cell library (default: the PDK's default, e.g. "
                                        "sky130_fd_sc_hd, gf180mcu_fd_sc_mcu7t5v0, sg13g2_stdcell)"},
}
WORKDIR_PROP = {"workdir": {"type": "string", "description": f"working directory (default {WORKDIR})"}}
JOBS_DIR_PROP = {"jobs_dir": {"type": "string",
                              "description": f"folder holding job folders (default {WORKDIR}/{JOB_DIR})"}}

# ---------------------------------------------------------------- simulation manager

PROGRESS_MARK = b"@@IIC_PROGRESS@@"
_agent = {"client": "", "id": uuid.uuid4().hex[:4], "open": False}  # open: runs or studies may still finish
_call = threading.local()  # request id and progress token of the tool call this thread serves
_waits, _cancelled = {}, set()


def agent_name():
    if os.environ.get("IIC_AGENT"):
        return os.environ["IIC_AGENT"]
    return (re.sub(r"[^A-Za-z0-9]+", "-", _agent["client"]).strip("-") or "agent") + "-" + _agent["id"]


def sim_call(c, tool, args, prefix=""):
    """Shell script that runs a simulation manager tool as this agent."""
    payload = {k: v for k, v in args.items() if k not in HOST_ONLY_ARGS}
    payload["_owner"] = agent_name()
    b64 = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    for v in ("IIC_SIM_DIR", "IIC_SIM_SLOTS", "IIC_SIM_NO_MANAGER"):
        if os.environ.get(v):
            prefix += f"export {v}={shlex.quote(os.environ[v])}; "
    return prefix + f"exec python3 {ensure_helper(c)} {tool} {b64}"


def helper_result(tool, out, err, rc):
    i = out.rfind(HELPER_MARK)
    if i < 0:
        raise ToolError(f"{tool} returned no result (exit {rc}).\n" + clip(dec(out) + "\n" + dec(err), 8000))
    return json.loads(out[i + len(HELPER_MARK):].decode("utf-8", "replace"))


def sim(tool):
    """Simulation manager tool. Param sets can be long, so the arguments' size is checked against the command line."""
    def handler(args):
        c = find_container()
        script = sim_call(c, tool, args, pdk_prefix(args.get("pdk"), args.get("std_cell_library")))
        if len(script) > 30000:
            raise ToolError("the arguments are too long for one call: write the netlist to a file (write_file) and pass "
                            "its path, or submit fewer param_sets at a time")
        r = run(exec_args(c, args.get("workdir") or WORKDIR) + ["bash", "-lc", script], 180)
        res = helper_result(tool, r.stdout or b"", r.stderr, r.returncode)
        if tool in ("sim_submit", "study_start", "study_update") and not res["is_error"]:
            _agent["open"] = True
        return text_result(res["text"], bool(res["is_error"]))
    return handler


def longest_wait():
    """Claude Code moves a long call to the background and keeps it alive; other clients often cut a call after 60 s."""
    if os.environ.get("IIC_WAIT_S"):
        return max(1, int(os.environ["IIC_WAIT_S"]))
    return 3000 if _agent["client"].lower().startswith("claude-code") else 50


def tool_sim_wait(args):
    c = find_container()
    args = dict(args, _watch_stdin=True)
    limit = min(float(args.get("timeout_s") or longest_wait()), 86400)
    args["timeout_s"] = limit
    mid, token = getattr(_call, "id", None), getattr(_call, "token", None)
    # stdin stays open while somebody waits: when this server ends, the container side sees it close and ends too
    try:
        p = subprocess.Popen(exec_args(c, WORKDIR, "-i") + ["bash", "-lc", sim_call(c, "sim_wait", args)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except OSError as e:
        raise ToolError(f"Could not run '{DOCKER}': {e}")
    _waits[mid] = p
    guard = threading.Timer(limit + 120, p.kill)
    guard.daemon = True
    guard.start()
    if token is not None:
        progress(token, 0, None, "waiting")
    out, n = [], 0
    try:
        for ln in p.stdout:
            if ln.startswith(PROGRESS_MARK):
                b = json.loads(ln[len(PROGRESS_MARK):])
                n += 1
                if token is not None:  # progress must grow with every message, even if no run finished
                    progress(token, max(n, b["done"]), None, b["message"])
            else:
                out.append(ln)
        rc = p.wait()
    finally:
        guard.cancel()
        _waits.pop(mid, None)
        for s in (p.stdin, p.stdout):
            try:
                s.close()
            except OSError:
                pass
    if mid in _cancelled:
        raise ToolError("cancelled")
    res = helper_result("sim_wait", b"".join(out), b"", rc)
    return text_result(res["text"], bool(res["is_error"]))


def progress(token, value, total, message):
    send({"jsonrpc": "2.0", "method": "notifications/progress",
          "params": {"progressToken": token, "progress": value, "message": message,
                     **({"total": total} if total is not None else {})}})


def with_news(name, call):
    """Run another tool; if simulations of this agent finished meanwhile, say so at the end of its result."""
    if not _agent["open"] or name.startswith(("sim_", "study_")):
        return call()
    box = {}

    def look():
        try:
            c = find_container()
            r = run(exec_args(c, "/") + ["bash", "-c", sim_call(c, "sim_news", {})], 10)
            box.update(json.loads(helper_result("sim_news", r.stdout or b"", r.stderr, r.returncode)["text"]))
        except Exception:
            pass  # never disturb the tool the agent asked for
    result = call()
    look()
    _agent["open"] = box.get("open", True)
    if box.get("text"):
        result["content"].append({"type": "text", "text": "[simulation manager] " + box["text"]})
    return result


TOOLS = {
    "tool_guide": (tool_guide, {
        "description": (
            "Catalog of the programs installed in the container (well over a hundred, most have no MCP tool of their own): "
            "what each is for, when to use it, a tested command line and known pitfalls. Search it before "
            "writing a script or assuming a program is missing. No arguments: list by area."),
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string", "description": "program name or task words, e.g. 'clock domain crossing'"},
            "area": {"type": "string", "description": "list one area only"},
            "limit": {"type": "integer", "description": "entries returned (default 6)"}}},
    }),
    "environment": (tool_environment, {
        "description": (
            "Describe the connected IIC-OSIC-TOOLS container: name, image and version, active PDK and "
            "standard-cell library, installed PDKs, available tools, cores and memory, display mode "
            "and the contents of the designs folder. Call it first in a session."),
        "inputSchema": {"type": "object", "properties": {"pdk": PDK_PROPS["pdk"]}},
    }),
    "run_command": (tool_run_command, {
        "description": (
            "Run a bash command (login shell) in the IIC-OSIC-TOOLS container and return exit code, "
            "stdout and stderr (clipped to 30 kB). Optionally switch the PDK first. Use for ngspice -b, "
            "xschem netlisting, magic/netgen/klayout batch runs, yosys, iverilog, verilator, make, "
            "file inspection. Calls should finish within ~2 min: use start_job for longer runs "
            "(LibreLane, corner sweeps, Monte Carlo, post-layout simulation), launch_gui for GUIs."),
        "inputSchema": {"type": "object", "properties": {
            "command": {"type": "string", "description": "bash command line"},
            **WORKDIR_PROP,
            "timeout_s": {"type": "integer", "description": "timeout in seconds (default 300)"},
            **PDK_PROPS}, "required": ["command"]},
    }),
    "start_job": (tool_start_job, {
        "description": (
            "Start a long-running bash command detached in the container (own process group, survives "
            "the call). The command is stored verbatim in a script, so $VARS and quotes need no extra "
            "escaping; the PDK switch runs before it. Output goes to <jobs_dir>/<name>/log.txt, which "
            "ends with 'DONE rc=N'. Poll with job_status."),
        "inputSchema": {"type": "object", "properties": {
            "name": {"type": "string", "description": "job name: letters, digits, _ - ."},
            "command": {"type": "string", "description": "bash script text (may be several lines)"},
            **WORKDIR_PROP, **PDK_PROPS, **JOBS_DIR_PROP}, "required": ["name", "command"]},
    }),
    "job_status": (tool_job_status, {
        "description": ("State (running / done rc=N / died), log location and the last lines of a job; "
                        "without a name, list all jobs newest first."),
        "inputSchema": {"type": "object", "properties": {
            "name": {"type": "string"},
            "tail_lines": {"type": "integer", "description": "log lines to return (default 30, max 400)"},
            **JOBS_DIR_PROP}},
    }),
    "stop_job": (tool_stop_job, {
        "description": "Stop a running job started with start_job (terminates its process group).",
        "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, **JOBS_DIR_PROP},
                        "required": ["name"]},
    }),
    "write_file": (tool_write_file, {
        "description": (f"Create, overwrite or append to a text file in the container (parent folders "
                        f"are created). Relative paths are under {WORKDIR}."),
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"},
            "append": {"type": "boolean", "description": "append instead of overwrite"}},
            "required": ["path", "content"]},
    }),
    "read_file": (tool_read_file, {
        "description": (f"Read a text file from the container, optionally a line range (relative paths "
                        f"under {WORKDIR}). Output is clipped to 30 kB; read long files in parts."),
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"},
            "start_line": {"type": "integer", "description": "first line, 1-based (default 1)"},
            "max_lines": {"type": "integer", "description": "lines to return (default 400, max 5000)"}},
            "required": ["path"]},
    }),
    "view_image": (tool_view_image, {
        "description": ("Return an image file from the container (PNG, JPEG, GIF, WebP; SVG and other "
                        "formats Pillow can open are converted to PNG) so you can look at a plot, layout "
                        "render, schematic SVG or waveform. max_width downscales it."),
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"},
            "max_width": {"type": "integer", "description": "downscale to this width in pixels"}},
            "required": ["path"]},
    }),
    "launch_gui": (tool_launch_gui, {
        "description": ("Start a GUI program detached on the container's X display (a headless Xvfb is "
                        "started if none exists), e.g. 'xschem amp.sch', 'klayout top.gds', 'magic'. "
                        "Returns at once. Pair with screenshot; the agent cannot click or type in it."),
        "inputSchema": {"type": "object", "properties": {
            "command": {"type": "string", "description": "bash command line"},
            **WORKDIR_PROP, **PDK_PROPS}, "required": ["command"]},
    }),
    "screenshot": (tool_screenshot, {
        "description": "Capture the container's X display (VNC desktop or headless Xvfb) as a PNG.",
        "inputSchema": {"type": "object", "properties": {}},
    }),
}

BG_PROPS = {
    "background": {"type": "boolean", "description": "run as a detached job instead (returns a job name; poll job_status, whose log ends with the full text result)"},
    "job_name": {"type": "string", "description": "job name when background=true"},
    "timeout_s": {"type": "integer", "description": "time limit of the run in seconds"},
}
COMMON = {**WORKDIR_PROP, **PDK_PROPS}


def S(desc, props, required=(), bg=True):
    p = {**props, **COMMON, **(BG_PROPS if bg else {})}
    return {"description": desc, "inputSchema": {"type": "object", "properties": p, "required": list(required)}}


STR, INT, BOOL, NUM = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}, {"type": "number"}
STRS = {"type": "array", "items": {"type": "string"}}
NUMS = {"type": "array", "items": {"type": "number"}}
OBJ = {"type": "object"}


def d(base, text):
    return {**base, "description": text}


NATIVE_TOOLS = {
    "xschem_netlist": (native("xschem_netlist", 120), S(
        "Netlist an xschem schematic in batch mode (no GUI). Finds the xschemrc next to the schematic "
        "(or the PDK's). Returns the netlist path, subcircuits, element counts, xschem messages and the netlist "
        "text. lvs=true writes the LVS-style netlist (top level as .subckt, for netgen).",
        {"schematic": d(STR, ".sch file"), "format": d(STR, "spice (default), verilog, vhdl, spectre, tedax"),
         "lvs": d(BOOL, "LVS netlist: sets lvs_netlist and top_subckt"),
         "top_subckt": d(BOOL, "wrap the top level in .subckt (default = lvs)"),
         "output": d(STR, "netlist file (default <sch dir>/netlist/<name>[_lvs].spice)"),
         "rcfile": d(STR, "xschemrc to use"), "show_netlist": d(BOOL, "include the netlist text (default true)")},
        ["schematic"], bg=False)),
    "xschem_export": (native("xschem_export", 90), S(
        "Render an xschem schematic to PNG, SVG or PDF on a private headless display and return the "
        "picture (light colours unless dark=true). Use it to check or document a schematic.",
        {"schematic": d(STR, ".sch file"), "format": d(STR, "png (default), svg, pdf"),
         "output": d(STR, "file to write (default <sch dir>/export/<name>.<fmt>)"),
         "width": d(INT, "PNG width in pixels (default 1800)"), "height": d(INT, "PNG height (default 1100)"),
         "dark": d(BOOL, "keep xschem's dark colour scheme"), "rcfile": STR,
         "show": d(BOOL, "return the image (default true)"), "max_width": d(INT, "returned image width")},
        ["schematic"], bg=False)),
    "ngspice_run": (native("ngspice_run", 600), S(
        "Run an ngspice simulation and return a digest: errors, warning count, every .meas result (and "
        ".meas that printed nothing), files written and the log tail. A netlist without its own .control "
        "block is wrapped in one so all plots (op, dc, ac, tran, noise...) land in one raw file for "
        "plot_waveforms. Give a netlist file, or netlist_text (+ netlist as the file name to save it as).",
        {"netlist": d(STR, "netlist file (.spice/.cir)"), "netlist_text": d(STR, "netlist content to write and run"),
         "raw": {"description": "raw file path, or false for none (default <netlist>.raw when no .control block)"},
         "log": d(STR, "log file (default <netlist>.log)"), "tail_lines": d(INT, "log lines to return (default 40)"),
         "keep_wrapper": d(BOOL, "keep the generated .<name>_mcp.spice")}, [])),
    "plot_waveforms": (native("plot_waveforms", 180), S(
        "Plot signals from an ngspice/Xyce raw file, a VCD, or a CSV / wrdata table into a PNG and return "
        "it with min/max/first/last per signal. Signals accept names (out, v(out), i(vdd)), db(), mag(), "
        "ph(), real(), imag(), deriv() and a-b / a+b. Call without signals (or list_only) to list vectors.",
        {"file": d(STR, ".raw, .vcd, .csv or .txt"), "signals": d(STRS, "signals or expressions"),
         "plot": d(STR, "raw plot to use: index or name part (ac, tran, noise...; default the last)"),
         "list_only": BOOL, "subplots": d(BOOL, "one panel per signal"), "title": STR, "xlabel": STR, "ylabel": STR,
         "xlog": d(BOOL, "log x axis (default: on for AC)"), "xlim": NUMS, "ylim": NUMS,
         "xscale": d(NUM, "multiply x by this (e.g. 1e9 for ns)"), "output": d(STR, "PNG path"),
         "width_in": NUM, "height_in": NUM, "dpi": INT, "max_width": INT}, ["file"], bg=False)),
    "magic_drc": (native("magic_drc", 600), S(
        "Run magic's full DRC on a .mag cell or a GDS (read first) with the PDK's tech file. Returns the "
        "total, the count per rule and example error boxes in microns.",
        {"layout": d(STR, ".mag or .gds"), "cell": d(STR, "cell to check (default: file name / largest top cell)"),
         "style": d(STR, "DRC style (default drc(full))"), "max_rules": INT,
         "max_boxes": d(INT, "example boxes per rule (default 5)"), "report": d(STR, "also write the text here")},
        ["layout"])),
    "magic_extract": (native("magic_extract", 900), S(
        "Extract a SPICE netlist from layout with magic: mode lvs (devices, for netgen), pex (devices + "
        "parasitic C incl. coupling) or rcx (flattened, devices + R + C). Returns the file and a summary of "
        "subcircuits, ports and devices.",
        {"layout": d(STR, ".mag or .gds"), "cell": STR, "mode": d(STR, "lvs (default), pex or rcx"),
         "output": d(STR, "netlist file (default <layout dir>/<cell>_ext|_pex|_rcx.spice)"),
         "cthresh": d(NUM, "pex: smallest cap kept, fF (default 0)"), "rthresh": d(NUM, "rcx: extresist tolerance (default 10)")},
        ["layout"])),
    "netgen_lvs": (native("netgen_lvs", 600), S(
        "Compare a layout netlist with a schematic netlist using netgen and the PDK setup file. Returns "
        "MATCH or MISMATCH, device/net counts on both sides and the mismatch context from the report.",
        {"layout_netlist": d(STR, "extracted netlist (magic_extract mode lvs)"), "layout_cell": STR,
         "schematic_netlist": d(STR, "schematic netlist (xschem_netlist lvs=true)"),
         "schematic_cell": d(STR, "default = layout_cell"), "setup": d(STR, "netgen setup .tcl (default the PDK's)"),
         "report": d(STR, "report file (default lvs_<cell>.rpt next to the layout netlist)"),
         "json": d(BOOL, "also write <report>.json (default true)")},
        ["layout_netlist", "schematic_netlist"])),
    "parasitic_report": (native("parasitic_report", 180), S(
        "Analyse an extracted netlist (magic_extract pex/rcx): total and coupling capacitance per net, "
        "largest coupling pairs, wiring resistance, and a symmetry check of matched net pairs (e.g. "
        "[[\"outp\",\"outn\"],[\"inp\",\"inn\"]]) showing which neighbours couple unequally. The objective "
        "test of a symmetric analog layout; label internal nets in the layout so their names survive extraction.",
        {"netlist": STR, "pairs": {"type": "array", "items": STRS, "description": "matched net pairs"},
         "tolerance_pct": d(NUM, "allowed C mismatch per pair (default 5)"),
         "ground_nets": d(STRS, "nets counted as ground (default 0 gnd vss vgnd vsubs ...)"),
         "top": INT, "top_coupling": INT}, ["netlist"], bg=False)),
    "klayout_drc": (native("klayout_drc", 1800), S(
        "Run the PDK's KLayout DRC deck on a GDS (sky130A: sky130A_mr.drc; gf180mcu: gf180mcu.drc; IHP "
        "sg13g2 / sg13cmos5l: run_drc.py) or a deck you name, then parse the .lyrdb: violations per rule "
        "with descriptions and example locations. Blocks fail chip-level density rules: judge those at top level.",
        {"layout": d(STR, ".gds/.oas (or .mag, converted with magic)"), "cell": d(STR, "top cell"),
         "deck": d(STR, "custom .drc/.lydrc deck"), "options": {"type": "object", "description": "extra -rd name=value (or run_drc.py --name=value) options, e.g. {\"no_density\": true}"},
         "minimum": d(BOOL, "IHP: --minimum_drc (foundry precheck set)"), "threads": INT,
         "run_dir": d(STR, "output folder (default drc_klayout_<name> next to the layout)"),
         "max_rules": INT, "max_boxes": INT}, ["layout"])),
    "layout_render": (native("layout_render", 300), S(
        "Render a layout (GDS/OAS, or .mag via magic) to PNG with the PDK's KLayout layer colours and "
        "return it. Optionally only some layers (names like met1 or numbers like 68/20) and a zoom region in "
        "microns. Use it to inspect placement, symmetry, routing and guard rings.",
        {"layout": STR, "cell": STR, "layers": d(STRS, "show only these layers"), "hide_layers": STRS,
         "region": d(NUMS, "[x1, y1, x2, y2] in um"), "width": d(INT, "pixels (default 1400)"), "height": INT,
         "dark": d(BOOL, "black background"), "labels": d(BOOL, "draw text labels (default true)"),
         "lyp": d(STR, "layer properties file"), "output": STR, "max_width": INT}, ["layout"], bg=False)),
    "layout_info": (native("layout_info", 300), S(
        "Describe a layout: database unit, top cells, cell size and area, child instances, shapes per layer "
        "(with PDK layer names) and the pin/net labels with positions.",
        {"layout": STR, "cell": STR, "max_labels": INT, "hier_labels": d(BOOL, "labels of all levels, not only the top cell"),
         "lyp": STR}, ["layout"], bg=False)),
    "verilog_lint": (native("verilog_lint", 300), S(
        "Lint Verilog/SystemVerilog with Verilator (--lint-only -Wall). Returns errors and warnings by type.",
        {"files": d(STRS, "files or glob patterns"), "top": STR, "include_dirs": STRS, "defines": STRS,
         "waive": d(STRS, "warning types to disable, e.g. UNUSEDSIGNAL"), "extra_args": STRS}, ["files"])),
    "verilog_sim": (native("verilog_sim", 600), S(
        "Compile and run a Verilog testbench with Icarus Verilog (iverilog + vvp). Returns compile "
        "errors, PASS/FAIL verdict from the printed lines, failure lines, VCD/FST files and the output tail. "
        "gate_level=true adds the PDK standard-cell Verilog models for gate-level simulation.",
        {"files": d(STRS, "RTL/netlist and testbench files or globs"), "top": d(STR, "top module (testbench)"),
         "include_dirs": STRS, "defines": STRS, "plusargs": STRS, "std": d(STR, "2012 (default), 2005..."),
         "gate_level": BOOL, "tail_lines": INT, "extra_args": STRS}, ["files"])),
    "yosys_synth": (native("yosys_synth", 900), S(
        "Synthesize RTL with Yosys to the PDK's standard cells (typical-corner liberty found "
        "automatically) and return cell statistics, chip area, warnings and the netlist path. A quick area / "
        "synthesizability check before LibreLane; generic=true for technology-independent gates.",
        {"files": STRS, "top": STR, "liberty": d(STR, "liberty file to map to"), "generic": BOOL,
         "flatten": d(BOOL, "default true"), "clock_period_ns": d(NUM, "abc delay target"),
         "defines": STRS, "include_dirs": STRS, "sv": d(BOOL, "read all files as SystemVerilog"),
         "output": d(STR, "netlist (default <top>_synth.v)")}, ["files", "top"])),
    "librelane_run": (tool_librelane_run, S(
        "Start a LibreLane RTL-to-GDS run as a background job (librelane --manual-pdk with the selected "
        "PDK). Poll job_status, then call librelane_report.",
        {"config": d(STR, "config.json / config.yaml (relative to workdir; default config.json)"),
         "tag": d(STR, "run tag (runs/<tag>)"), "overwrite": BOOL, "last_run": d(BOOL, "reuse the last run"),
         "flow": STR, "from_step": STR, "to_step": STR, "extra_args": STRS,
         "job_name": STR}, [], bg=False)),
    "librelane_report": (native("librelane_report", 120), S(
        "Summarize a LibreLane run (the newest under <design_dir>/runs unless run_dir is given): size and "
        "utilization, worst setup/hold slack per corner, slew/cap/fanout and antenna violations, IR drop, "
        "power, routing/magic/KLayout DRC, LVS and XOR counts, flow.log errors, a verdict and the layout render.",
        {"design_dir": STR, "run_dir": STR, "all_metrics": BOOL, "render": d(BOOL, "return final/render PNG (default true)"),
         "max_warnings": INT, "max_width": INT}, [], bg=False)),
    "pdk_info": (native("pdk_info", 120), S(
        "Look up facts in the installed PDK instead of recalling them: what=overview (model include lines, a "
        "ready MOS instance, corners, decks), devices (name, terminal order, parameters), cells (standard cells "
        "with pins and area), layers (names and GDS numbers) or sections (.lib corners). find= filters by name.",
        {"what": d(STR, "overview (default), devices, cells, layers, sections"),
         "find": d(STR, "part of the name"), "limit": d(INT, "entries returned (default 60)")},
        [], bg=False)),
    "op_report": (native("op_report", 300), S(
        "Operating point of every transistor in a testbench netlist (flattened, true W/L): region, id, vgs, vds, "
        "vth, vdsat, gm, gds, gm/id, saturation margin, plus floating nodes, supply currents and power. Flags "
        "devices in triode, off or below the margin. The first check of any analog circuit, before AC.",
        {"netlist": d(STR, "testbench netlist with supplies (analyses and .control are ignored)"),
         "netlist_text": STR, "margin_mv": d(NUM, "wanted vds - vdsat (default 50)"),
         "nodes": {"description": "true, or a list of name parts: also list node voltages"},
         "set": d(OBJ, "override DC values, e.g. {\"vin\": 0.9, \"i0\": \"20u\"}"), "temp_c": NUM,
         "devices": d(STRS, "only devices matching these regexes"), "max_devices": INT}, [], bg=False)),
    "gmid_lookup": (native("gmid_lookup", 300), S(
        "gm/Id sizing with the real PDK models (sky130A, gf180mcuD, ihp-sg13*): table of id/W, vgs, vdsat, "
        "gm/gds, fT per L and gm/id; with gm_id plus gm or id it returns simulated widths, fingers and "
        "ready instance lines. Characterizations are cached.",
        {"device": d(STR, "nmos (default), pmos or a PDK device name"),
         "l_um": d(NUMS, "channel lengths in um"), "gm_id": d(NUMS, "gm/id targets in 1/V (default 5..25)"),
         "gm": d(NUM, "wanted gm in S: sizes the device"), "id": d(NUM, "wanted drain current in A: sizes the device"),
         "vds": d(NUM, "|vds| (default half the supply)"), "vbs": d(NUM, "0 or negative (reverse bias)"),
         "corner": d(STR, "tt (default), ss, ff, sf, fs"), "temp_c": NUM, "w_finger_um": d(NUM, "default 5")},
        [], bg=False)),
    "measure_waveform": (native("measure_waveform", 180), S(
        "Measure a simulated waveform (raw, CSV, wrdata, Xyce .prn) without writing a script. kind: ac (gain, "
        "f-3dB, unity gain, phase and gain margin), step (rise, slew, overshoot, settling), osc (frequency, "
        "jitter, duty), spectrum (SNDR, ENOB, SFDR, THD), noise (integrated and spot), delay (between two "
        "signals), stats.",
        {"file": STR, "kind": d(STR, "ac, step, osc, spectrum, noise, delay or stats"),
         "signal": d(STR, "vector or expression, e.g. v(out) or v(outp)-v(outn)"),
         "plot": d(STR, "raw plot: index or name part"), "ref": d(STR, "divide by this signal, e.g. v(in)"),
         "window": d(NUMS, "[start, stop] on the x axis"),
         "inverting": d(BOOL, "ac: remove 180 deg (default: detected)"),
         "phase": d(STR, "ac on a table: phase column in deg (signal in dB)"),
         "imag": d(STR, "ac on a table: imaginary column (signal = real part)"),
         "input": d(STR, "step: input signal, times count from its 50 % point"),
         "t0": d(NUM, "step: start time instead of input"), "tol_pct": d(NUM, "step: settling band (default 1)"),
         "initial": NUM, "final": NUM, "threshold": d(NUM, "osc/delay: level (default mid swing)"),
         "min_pp": d(NUM, "osc: smallest swing that counts (default 1m)"),
         "fs": d(NUM, "spectrum: sample rate of the converter"), "fundamental": NUM,
         "band": d(NUMS, "spectrum/noise: [low, high] Hz"), "harmonics": d(INT, "default 9"),
         "freq": d(NUMS, "noise: spot frequencies"), "squared": d(BOOL, "noise: data is V^2/Hz"), "unit": STR,
         "to": d(STR, "delay: second signal"), "edge": d(STR, "delay: rise or fall of signal"),
         "to_edge": STR, "threshold_to": NUM}, ["file", "kind"], bg=False)),
    "xyce_run": (native("xyce_run", 600), S(
        "Run a Xyce netlist (dot-line analyses, no .control block) and return errors, .measure results, "
        "output files and solver statistics; loads the PSP103 plugins for IHP. Use it to cross-check ngspice, "
        "for harmonic balance and for large circuits.",
        {"netlist": STR, "netlist_text": STR, "plugins": d(STRS, "Xyce plugin .so files (at most 2)"),
         "raw": d(BOOL, "write <netlist>.raw (default: when there is no .print)"),
         "hspice": d(BOOL, "-hspice-ext all"), "log": STR}, [])),
    "veriloga_compile": (native("veriloga_compile", 600), S(
        "Compile a Verilog-A model with OpenVAF to an .osdi library, list its ports and parameters and check "
        "that ngspice loads it. Returns compiler errors with file and line.",
        {"file": d(STR, ".va file"), "output": d(STR, ".osdi (default next to the source)"),
         "include_dirs": STRS, "defines": STRS, "load_test": d(BOOL, "default true")}, ["file"], bg=False)),
    "klayout_lvs": (native("klayout_lvs", 1200), S(
        "LVS with the PDK's own KLayout deck (all six PDKs): layout against a schematic netlist. Returns MATCH "
        "or MISMATCH with the differing nets, devices and parameters, and swapped or missing pin labels. The "
        "foundry-style second opinion to netgen_lvs; the main LVS for IHP, gf180, ics55 and asap7.",
        {"layout": d(STR, ".gds/.oas (or .mag)"), "schematic": d(STR, "netlist (xschem_netlist lvs=true)"),
         "cell": STR, "schematic_cell": STR, "check_taps": d(BOOL, "IHP: also compare substrate/well taps"),
         "options": d(OBJ, "extra deck options, name: value"), "run_dir": STR,
         "max_items": d(INT, "differences shown (default 12)")}, ["layout", "schematic"])),
    "gds_diff": (native("gds_diff", 300), S(
        "Geometric XOR of two layouts per layer, with pin label differences: confirm what an edit changed, or "
        "that two GDS files are identical.",
        {"layout_a": STR, "layout_b": STR, "cell": STR, "cell_b": d(STR, "cell name in layout_b if different"),
         "layers": d(STRS, "only these layers"), "tolerance_um": d(NUM, "ignore slivers narrower than this"),
         "max_boxes": INT, "max_layers": INT, "output": d(STR, "GDS file for the XOR shapes")},
        ["layout_a", "layout_b"], bg=False)),
    "gdscheck_drc": (native("gdscheck_drc", 900), S(
        "DRC with gdscheck, a fast independent engine (IHP, gf180; no sky130 deck). Use it in the edit loop and "
        "as a second opinion; sign off with klayout_drc.",
        {"layout": STR, "cell": STR, "suite": d(STR, "rule suite (default core)"), "decks": STRS, "threads": INT,
         "run_dir": STR, "max_boxes": INT, "max_rules": INT}, ["layout"])),
    "kpex_extract": (native("kpex_extract", 900), S(
        "Parasitic extraction with KLayout-PEX: 2.5D engine (fast), magic, or the FasterCap 3D field solver for "
        "small cells. Returns the netlist, total C per net and the largest couplings. Cross-check for "
        "magic_extract.",
        {"layout": STR, "schematic": d(STR, "netlist for the LVS step"), "cell": STR,
         "engine": d(STR, "2.5D (default), magic, fastercap"), "mode": d(STR, "CC (default), C, RC, R"),
         "substrate_net": STR, "ground_nets": STRS, "blackbox": d(BOOL, "default true"), "threads": INT,
         "top": INT, "run_dir": STR}, ["layout"])),
    "gds_fill": (native("gds_fill", 900), S(
        "Add density fill to a finished chip or block (IHP, gf180) and report metal density per layer before "
        "and after. Writes a new GDS; run DRC again on it.",
        {"layout": STR, "cell": STR, "output": STR, "margin_um": NUM, "config": STR}, ["layout"])),
    "erc_check": (native("erc_check", 300), S(
        "Static electrical rule check of a transistor netlist with CVC: floating gates, supply shorts through "
        "devices, wrong bulk ties, overvoltage, missing level shifters. Seconds, no simulation.",
        {"netlist": d(STR, "netlist with .subckt (xschem_netlist lvs=true)"), "cell": STR,
         "power": d(OBJ, "supply nets and voltages, e.g. {\"VDD\": 1.8, \"VSS\": 0}"),
         "inputs": {"description": "input nets: list, or {net: supply it swings to}"}, "run_dir": STR,
         "max_items": INT}, ["netlist"], bg=False)),
    "macro_export": (native("macro_export", 600), S(
        "Turn an analog block into a macro for LibreLane: LEF, black-box Verilog, stub liberty and the config "
        "snippet, with checks of pin layers, supply straps and size.",
        {"layout": STR, "cell": STR, "schematic": d(STR, "netlist giving the pin order"),
         "pins": {"description": "pin list, or {name: input|output|inout}"}, "power": STRS, "ground": STRS,
         "output": d(STR, "output folder")}, ["layout"], bg=False)),
    "sta_run": (native("sta_run", 900), S(
        "Static timing sign-off with OpenSTA at several corners: setup/hold slack, violations, fmax, worst paths "
        "with their slowest cells, max slew/cap/fanout. Takes a gate netlist with an SDC (or clock_port + period) "
        "and optional SPEF, or a finished LibreLane run_dir. Says INVALID when nothing was constrained.",
        {"netlist": d(STRS, "gate-level Verilog"), "run_dir": d(STR, "LibreLane run or design folder instead of netlist"),
         "top": STR, "sdc": STR, "clock_port": d(STR, "without an SDC: clock input port"), "clock_period_ns": NUM,
         "io_delay_ns": d(NUM, "default 20 % of the period"),
         "spef": {"description": "SPEF file, LibreLane final/spef folder, or {corner: file}"},
         "corners": d(STRS, "liberty name parts or .lib files (default typical, slow, fast)"), "macro_libs": STRS,
         "paths": d(INT, "worst paths listed (default 3)"), "output_dir": STR}, [])),
    "fpga_build": (native("fpga_build", 900), S(
        "Prototype RTL on an FPGA: Yosys + nextpnr + bitstream for Lattice iCE40 or ECP5. Reports fit, fmax, "
        "critical path with RTL lines, latches and unconstrained pins.",
        {"files": STRS, "top": STR, "family": d(STR, "ice40 (default) or ecp5"),
         "device": d(STR, "up5k (default), hx8k, ... / 25k (default), 85k, um5g-85k, ..."), "package": STR,
         "constraints": d(STR, ".pcf (ice40) or .lpf (ecp5) pin file"), "freq_mhz": d(NUM, "target clock (default 12)"),
         "seed": INT, "speed": INT, "defines": STRS, "include_dirs": STRS, "sv": BOOL, "output_dir": STR},
        ["files", "top"])),
    "sparam_report": (native("sparam_report", 120), S(
        "Check and plot a Touchstone file: passivity, reciprocity, S at chosen frequencies, return loss "
        "bandwidth, amplifier stability (K, mu, MAG), and L, Q and self-resonance of an inductor.",
        {"file": d(STR, ".sNp file"), "freqs_ghz": NUMS, "return_loss_db": d(NUM, "default 10"),
         "inductor": d(BOOL, "force or hide the inductor view (default automatic)"), "xlog": BOOL,
         "output": d(STR, "PNG path")}, ["file"], bg=False)),
    "fit_lumped": (native("fit_lumped", 600), S(
        "Turn S-parameters (.sNp from EM or measurement) into a SPICE subcircuit, re-simulate it in ngspice and "
        "report the error against the data. Use it to bring an inductor, balun or line into a circuit simulation.",
        {"file": STR, "structure": d(STR, "universal (default), inductor-pi, inductor-wideband, inductor-ct, "
                                          "mim-cap, tline-rlgc, wilkinson, wilkinson-inphase, balun, branchline"),
         "order": d(INT, "universal: model order (default automatic)"), "fmin_ghz": NUM, "fmax_ghz": NUM,
         "fext_ghz": d(NUM, "structure modes: extraction frequency"), "max_error": d(NUM, "limit on |dS| (default 0.03)"),
         "output": d(STR, ".spice file")}, ["file"], bg=False)),
    "inductance_extract": (native("inductance_extract", 600), S(
        "R, L, Q over frequency and mutual coupling of conductors with FastHenry: a wire or square spiral given "
        "by its dimensions (compared with textbook formulas), or your own .inp file. No substrate or capacitance.",
        {"file": d(STR, "FastHenry .inp"), "shape": d(STR, "wire or spiral"), "length_um": NUM, "width_um": NUM,
         "thickness_um": NUM, "turns": NUM, "spacing_um": NUM, "outer_um": NUM,
         "sigma": d(NUM, "S/m (default 5.8e7, copper)"), "rsheet_mohm": d(NUM, "sheet resistance instead of sigma"),
         "fmin_ghz": d(NUM, "default 0.1"), "fmax_ghz": d(NUM, "default 20"), "points_per_decade": INT,
         "output_dir": STR}, [])),
    "capacitance_extract": (native("capacitance_extract", 900), S(
        "3D capacitance matrix of conductors with FasterCap, from boxes in um or a panel file. Returns the "
        "pairwise capacitances and a SPICE netlist of them. For shields, fringe caps and checking 2.5D extraction.",
        {"conductors": d(OBJ, "{name: [[x1,y1,z1,x2,y2,z2], ...]} in um"), "eps_r": d(NUM, "uniform dielectric (default 1)"),
         "file": d(STR, "FasterCap .lst/.qui/.geo"), "unit": d(STR, "coordinates of file: m (default), mm, um, nm"),
         "accuracy": d(NUM, "relative error target (default 0.01)"),
         "galerkin": d(BOOL, "Galerkin scheme (default false: unreliable on thin gaps)"), "output_dir": STR}, [])),
    "riscv_run": (native("riscv_run", 60), S(
        "Compile bare-metal C or assembly for RISC-V and run it on the spike simulator (printf, exit code, "
        "crash cause with source line), or mode=hex: write a $readmemh image for your own CPU testbench.",
        {"files": STRS, "mode": d(STR, "run (default) or hex"), "march": d(STR, "default rv32im"), "mabi": STR,
         "optimize": d(STR, "default -O2"), "defines": STRS, "include_dirs": STRS, "cflags": STRS,
         "linker_script": STR, "origin": d(STR, "hex: start address (default 0)"), "ram_kb": INT,
         "word_bits": d(INT, "hex: word width (default 32)"), "output_dir": STR}, ["files"], bg=False)),
    # verification
    "formal_verify": (native("formal_verify", 420), S(
        "Prove or refute the assert/assume/cover statements of an RTL design with SymbiYosys. Returns PROVEN or "
        "FAILED per property with file:line, a counterexample table and its VCD, and warns about assertions that "
        "pass only because their condition never happens. Says so when there was nothing to prove.",
        {"files": d(STRS, "Verilog/SystemVerilog/VHDL files or globs with the properties (FORMAL is defined)"),
         "top": STR, "mode": d(STR, "bmc (default: bugs within depth cycles), prove (for all time), cover (reachable?)"),
         "depth": d(INT, "cycles, default 20"), "engine": d(STRS, "SymbiYosys engines, default chosen by mode"),
         "signals": d(STRS, "signals to show in the counterexample"), "parameters": OBJ, "defines": STRS,
         "include_dirs": STRS, "frontend": d(STR, "verilog or slang (default: tries both)"),
         "multiclock": d(BOOL, "default: detected"), "vacuity_check": BOOL, "max_traces": INT, "trace_steps": INT,
         "std": d(STR, "VHDL standard"), "run_dir": STR}, ["files", "top"])),
    "equiv_check": (native("equiv_check", 420), S(
        "Formal equivalence of two versions of a design (RTL against synthesized or routed netlist, or two RTL "
        "versions). Matches registers, proves next state and outputs, then checks remaining differences from reset "
        "and shows a counterexample. Verdict: EQUIVALENT, NOT EQUIVALENT or UNPROVEN.",
        {"gold": d(STRS, "reference files"), "gate": d(STRS, "files of the other version"), "top": STR,
         "gate_top": d(STR, "top of the second design if its name differs"),
         "liberty": d(STRS, "cell library of a netlist (default: the PDK's)"),
         "reset": d(STR, "'<port>=<active level>', e.g. rst_n=0 (default: detected)"), "reset_cycles": INT,
         "depth": d(INT, "cycles searched for a counterexample, default 20"), "parameters": OBJ, "defines": STRS,
         "include_dirs": STRS, "frontend": STR, "std": d(STR, "VHDL standard"), "run_dir": STR},
        ["gold", "gate", "top"])),
    "cdc_check": (native("cdc_check", 420), S(
        "Clock-domain-crossing check of RTL: clock domains, every register-to-register crossing, and whether it is "
        "synchronized (2-FF, Gray code, reset synchronizer, enable or mux qualified) or unsafe, with file:line.",
        {"files": STRS, "top": STR,
         "clocks": d(STRS, "clocks that are synchronous to each other, e.g. ['clk=clk_div2']; others count as asynchronous"),
         "constraints": d(STR, "OpenCDC constraints file"), "second_opinion": d(BOOL, "also run OpenCDC (default true)"),
         "parameters": OBJ, "defines": STRS, "include_dirs": STRS, "frontend": STR, "max_rows": INT, "run_dir": STR},
        ["files", "top"])),
    "sv_lint": (native("sv_lint", 150), S(
        "Strict SystemVerilog lint with slang (full elaboration, IEEE 1800) and verible (rules and style), grouped by "
        "rule. A second opinion next to verilog_lint. format=true also reformats the files in place.",
        {"files": STRS, "top": STR, "waive": d(STRS, "rule names to hide"), "defines": STRS, "include_dirs": STRS,
         "format": d(BOOL, "rewrite the files with verible-verilog-format"), "max_per_rule": INT, "extra_args": STRS},
        ["files"], bg=False)),
    "cocotb_run": (native("cocotb_run", 660), S(
        "Run cocotb (Python) testbenches without a Makefile on Icarus, Verilator, GHDL or NVC. Returns the verdict and "
        "simulated time per test, the failing assertion with its line, the random seed, and waveforms on request.",
        {"files": d(STRS, "HDL sources (all Verilog or all VHDL)"), "top": d(STR, "HDL top module"),
         "test_module": d(STRS, "Python file(s) with the @cocotb.test() functions"),
         "testcase": d(STRS, "run only these tests"), "simulator": d(STR, "icarus (default), verilator, ghdl, nvc"),
         "waves": BOOL, "seed": INT, "parameters": OBJ, "defines": STRS, "include_dirs": STRS, "plusargs": STRS,
         "build_args": STRS, "std": d(STR, "VHDL standard"), "run_dir": STR}, ["files", "top", "test_module"])),
    "vhdl_sim": (native("vhdl_sim", 360), S(
        "Analyse, elaborate and run a VHDL testbench with GHDL or NVC (compile order found automatically). Returns "
        "PASS/FAIL from the assert/report messages with time and line, and a VCD. Says so if nothing was asserted.",
        {"files": STRS, "top": d(STR, "testbench entity"), "simulator": d(STR, "ghdl (default) or nvc"),
         "std": d(STR, "93, 02, 08 (default), 19"), "stop_time": d(STR, "e.g. 10us; needed if the clock never stops"),
         "parameters": d(OBJ, "generics"), "waves": BOOL, "max_messages": INT, "run_dir": STR}, ["files", "top"])),
    "hdl_convert": (native("hdl_convert", 360), S(
        "Convert SystemVerilog (sv2v or slang), VHDL (GHDL synthesis) or Veryl to plain Verilog-2005 for tools that "
        "read nothing else; checks that the result compiles and lists its modules and ports.",
        {"files": STRS, "top": STR, "output": STR, "engine": d(STR, "sv2v, slang or ghdl (default: by file type)"),
         "parameters": OBJ, "defines": STRS, "include_dirs": STRS, "std": d(STR, "VHDL standard")}, ["files"])),
    "coverage_report": (native("coverage_report", 660), S(
        "Run a Verilog testbench with Verilator and report line, branch, expression and toggle coverage per file, "
        "with the source lines never executed and the signals that never toggled.",
        {"files": STRS, "top": d(STR, "testbench module; it must end with $finish"), "parameters": OBJ, "defines": STRS,
         "include_dirs": STRS, "plusargs": STRS, "include_testbench": BOOL, "timescale": STR, "max_lines": INT,
         "extra_args": STRS, "run_dir": STR}, ["files", "top"])),
}
_CIRCUIT = {
    "netlist": d(STR, "ngspice netlist with its analyses and .meas lines; parameters are top-level .param names or "
                      "{{name}} placeholders"),
    "netlist_text": d(STR, "the netlist itself instead of a file"),
    "command": d(STR, "instead of ngspice: any bash command (Xyce, a Python testbench...). Parameters are {{name}} and "
                      "environment variables; it prints metrics as `name = value`; $WORKDIR is the working directory"),
    "corners": d(OBJ, 'e.g. {"tt": {}, "ss_hot": {"temp_c": 125, "lib": {"mos_tt": "mos_ss"}, "params": {"vdd": 1.08}}}: '
                      "lib swaps section names on .lib lines; the first corner is the typical one"),
    "measure": {"type": "array", "items": OBJ, "description":
                "measure_waveform calls on the raw file, e.g. [{\"name\": \"ol\", \"kind\": \"ac\", \"signal\": \"v(out)\"}] gives "
                "ol_gain_db, ol_ugf, ol_pm, ol_f3db... in addition to the .meas results"},
    "op_devices": d(STRS, "adds the metric sat_margin: smallest vds - vdsat (V) of the transistors whose name matches one of "
                          "these patterns, e.g. [\"x1\\\\.\"]. Set it as a spec, or the search will trade away headroom"),
    "derive": d(OBJ, 'metrics computed from others and from parameters, e.g. {"power": "-1.2*i_vdd"}'),
    "cores": d(INT, "CPU threads of one run (default 1, best for circuits below ~1000 transistors)"),
    "timeout_s": d(INT, "time limit of one run (default 600)")}
_IDS = {"ids": d(STRS, "runs (ota.3), batches (ota) or studies")}
_SEARCH = {
    "params": d(OBJ, 'search ranges: {"w1": {"min": "1u", "max": "50u", "step": "0.01u"}, "m": {"min": 1, "max": 8, "int": '
                     'true}, "type": {"choices": ["a", "b"]}}. Ranges of 10x and more are searched on a log scale (log: '
                     "true/false overrides)"),
    "specs": d(OBJ, 'e.g. {"gain_db": {"min": 60}, "pm": {"min": 60}, "vos": {"target": 0, "tol": "1m"}}, optional weight'),
    "objective": d(OBJ, 'improved once all specs are met: {"minimize": "power"} or {"maximize": "ugf"}'),
    "method": d(STR, "auto (default: explore, then refine from two distant points, then local tuning), explore (random, "
                     "first look), bayes (fewest simulations, up to ~20 parameters), cmaes (quick simulations, "
                     "many parameters), local (nudge every parameter, sensitivities)"),
    "budget": d(INT, "points to simulate (default 40 per parameter, half as many again for every further topology)"),
    "max_parallel": d(INT, "points at once (default: all slots)"),
    "stop_at_specs": d(BOOL, "end as soon as one point meets all specs")}
_OWN = {"force": d(BOOL, "act on another agent's work: only if the user asked for it")}


def sim_spec(desc, props, required=(), common=False):
    return {"description": desc, "inputSchema": {"type": "object", "required": list(required),
                                                 "properties": {**props, **(COMMON if common else {})}}}


SIM_TOOLS = {
    "sim_submit": (sim("sim_submit"), sim_spec(
        "Start one or many simulations in the background and return at once. A manager in the container runs as many in "
        "parallel as CPU and memory allow (shared by all agents) and queues the rest. Use it for sweeps, corners, Monte "
        "Carlo and anything slower than a few seconds; go on with other work, then sim_wait.",
        {**_CIRCUIT, "params": d(OBJ, "parameter values for all runs"),
         "param_sets": {"type": "array", "items": OBJ, "description": "one run per entry (times the corners)"},
         "name": d(STR, "batch name; the runs are name.1, name.2, ..."),
         "keep_raw": d(BOOL, "keep raw files (default: up to 20 runs)")}, common=True)),
    "sim_wait": (tool_sim_wait, sim_spec(
        "Block until simulations or studies finish and return their results: this is how you get called back. Without ids: "
        "the next of your runs to finish. If it says STILL RUNNING, call it again.",
        {**_IDS, "mode": d(STR, "all (default with ids) or any"),
         "until": d(STR, "specs_met: return as soon as a study has met its specs, not only at its end"),
         "timeout_s": d(NUM, "longest wait")})),
    "sim_status": (sim("sim_status"), sim_spec(
        "Slots, queue, and the state of your runs and studies, without waiting. all_agents=true shows everybody's.",
        {**_IDS, "all_agents": BOOL})),
    "sim_results": (sim("sim_results"), sim_spec(
        "Results of finished runs, batches or studies (of any agent) as a table, all of them in a CSV.",
        {**_IDS, "sort": d(STR, "metric or parameter to sort by; -name for descending"), "metrics": d(STRS, "columns to show"),
         "limit": d(INT, "rows shown (default 30)"), "csv": d(STR, "CSV file to write")}, ["ids"])),
    "sim_stop": (sim("sim_stop"), sim_spec(
        "Stop your runs, batches or studies. Finished results are kept.", {**_IDS, **_OWN}, ["ids"])),
    "study_start": (sim("study_start"), sim_spec(
        "Size a circuit automatically: search its parameters for values that meet the specs, then improve the objective. "
        "Runs in the background with parallel simulations; the search method decides every next point from the results so "
        "far. Compares several topologies if given. The typical corner runs first, good points go through all corners.",
        {"name": d(STR, "name of the study"), **_CIRCUIT, **_SEARCH, "fixed": d(OBJ, "parameters held at a value"),
         "topologies": d(OBJ, "several circuits instead of one netlist: {name: {netlist, params (its own extra ranges), fixed}}"),
         "start_points": {"type": "array", "items": OBJ, "description": "parameter sets to try first, e.g. a hand calculation"},
         "seed": d(INT, "repeat a search exactly (default random, recorded)")}, ["name", "params"], common=True)),
    "study_status": (sim("study_status"), sim_spec(
        "Progress of a study: best point against the specs, parameters stuck at the edge of their range, best points, "
        "sensitivities, search history, failures.", {"name": STR}, ["name"])),
    "study_update": (sim("study_update"), sim_spec(
        "Steer a study, running or ended: change ranges, specs, objective, method or budget (known points are kept and "
        "scored again), add points of your own, pause, resume, stop, or adopt the study of another agent.",
        {"name": STR, "action": d(STR, "stop, pause, resume or adopt"), **_SEARCH,
         "add_points": {"type": "array", "items": OBJ, "description": "parameter sets to simulate next"},
         "timeout_s": _CIRCUIT["timeout_s"], **_OWN}, ["name"])),
}
for _n, (_f, _spec) in {**NATIVE_TOOLS, **SIM_TOOLS}.items():
    TOOLS[_n] = (_f, _spec)

INSTRUCTIONS = """\
Access to an IIC-OSIC-TOOLS container: more than 100 open-source programs for analog, digital, mixed-signal and RF IC \
design, and open PDKs (sky130A, gf180mcuD, ihp-sg13g2, ihp-sg13cmos5l, ics55, asap7).

Start: call environment once. Pass pdk= on every call that depends on the PDK. pdk_info gives tested model includes, \
device names, cells and layers: use it instead of guessing. tool_guide(query=...) says which installed program fits a \
task, with a tested command line.

Prefer the native tools to hand-written scripts: they run the program in batch mode and return checked, parsed results \
and pictures. Typical chains:
- Analog: gmid_lookup (size) > xschem_netlist > ngspice_run or xyce_run > op_report (saturation, headroom) > \
measure_waveform (gain, GBW, PM, noise, THD, settling) > plot_waveforms.
- Layout: layout_render > klayout_drc, magic_drc > klayout_lvs (IHP, gf180) or magic_extract + netgen_lvs > \
parasitic_report, kpex_extract > ngspice_run on the extracted netlist. gds_diff shows what an edit changed; \
macro_export packs a block for LibreLane.
- Digital: verilog_lint, sv_lint > verilog_sim, cocotb_run or vhdl_sim > coverage_report, formal_verify, cdc_check > \
yosys_synth > equiv_check > librelane_run > librelane_report, sta_run. fpga_build for a prototype.
- RF: sparam_report, fit_lumped, inductance_extract, capacitance_extract.
- Many or slow simulations: sim_submit (sweeps, corners) or study_start (searches sizes that meet specs) run in the \
background, in parallel; keep working, sim_wait returns when they finish. Skill iic-osic-sim-daemon.

A verdict such as NOTHING WAS PROVEN, INVALID, UNPROVEN or NOT CONVERGED means there is no result: fix the setup, do \
not report it as a pass.

run_command covers everything else. Runs longer than ~2 minutes: start_job, or background=true on a native tool, then \
job_status. Do other work meanwhile. Designs persist in /foss/designs (the host's designs folder).
"""


# ---------------------------------------------------------------- JSON-RPC over stdio

_out_lock = threading.Lock()


def send(obj):
    data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
    with _out_lock:
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()


def handle(msg):
    mid, method = msg.get("id"), msg.get("method")
    params = msg.get("params") or {}
    if mid is None:  # notification: no reply
        if method == "notifications/cancelled":
            rid = params.get("requestId")
            if rid in _waits:
                _cancelled.add(rid)
                _waits[rid].kill()
        return
    try:
        if method == "initialize":
            _agent["client"] = str((params.get("clientInfo") or {}).get("name") or "")
            result = {
                "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": INSTRUCTIONS,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": [dict(name=n, **spec) for n, (_, spec) in TOOLS.items()]}
        elif method == "tools/call":
            name = params.get("name")
            if name not in TOOLS:
                result = text_result(f"Unknown tool: {name}", True)
            else:
                try:
                    _call.id, _call.token = mid, (params.get("_meta") or {}).get("progressToken")
                    result = with_news(name, lambda: TOOLS[name][0](params.get("arguments") or {}))
                except ToolError as e:
                    result = text_result(str(e), True)
                except KeyError as e:
                    result = text_result(f"Missing argument: {e}", True)
                except (TypeError, ValueError) as e:
                    result = text_result(f"Bad argument: {e}", True)
        else:
            send({"jsonrpc": "2.0", "id": mid,
                  "error": {"code": -32601, "message": f"Method not found: {method}"}})
            return
        if mid in _cancelled:
            _cancelled.discard(mid)
            return
        send({"jsonrpc": "2.0", "id": mid, "result": result})
    except Exception as e:  # keep the server alive whatever happens
        send({"jsonrpc": "2.0", "id": mid,
              "error": {"code": -32603, "message": f"{type(e).__name__}: {e}"}})


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("--version", "-V"):
        print(f"{SERVER_NAME} {SERVER_VERSION}")
        return
    if len(sys.argv) > 1 and sys.argv[1] == "--check":
        try:
            print(tool_environment({})["content"][0]["text"])
        except ToolError as e:
            sys.exit(f"check failed: {e}")
        return
    print(f"{SERVER_NAME} MCP server {SERVER_VERSION} started", file=sys.stderr, flush=True)
    workers = []
    for raw in sys.stdin.buffer:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        for m in (msg if isinstance(msg, list) else [msg]):
            t = threading.Thread(target=handle, args=(m,), daemon=True)
            t.start()
            workers.append(t)
        workers = [t for t in workers if t.is_alive()]
    for t in workers:  # stdin closed: let running calls finish
        t.join(timeout=5)


if __name__ == "__main__":
    main()
