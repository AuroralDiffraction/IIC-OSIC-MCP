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
"""
import base64
import json
import os
import re
import shlex
import subprocess
import sys
import threading

SERVER_NAME = "iic-osic-tools"
SERVER_VERSION = "2.0.0"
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
    script = pdk_prefix(args.get("pdk"), args.get("std_cell_library")) + command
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

TOOLS = {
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

INSTRUCTIONS = (
    "Shell access to an IIC-OSIC-TOOLS container: open-source analog, digital and mixed-signal IC "
    "design (xschem, ngspice, Xyce, magic, KLayout, netgen, LibreLane/OpenROAD, Yosys, Verilator, "
    "Icarus, cocotb) with open PDKs (sky130A, gf180mcuD, ihp-sg13g2, ihp-sg13cmos5l, ics55, asap7). "
    "Call environment first. Pass pdk= to select a PDK per call. Use start_job + job_status for "
    "anything longer than ~2 minutes. Designs persist in /foss/designs (the host's designs folder).")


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
    if mid is None:  # notification (initialized, cancelled, ...): no reply
        return
    try:
        if method == "initialize":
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
                    result = TOOLS[name][0](params.get("arguments") or {})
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
