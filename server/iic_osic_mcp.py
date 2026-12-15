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
is done by eda_helper.py, which this server copies into the container on first use)
  xschem_netlist  xschem_export  ngspice_run  plot_waveforms
  magic_drc  magic_extract  netgen_lvs  parasitic_report  klayout_drc  layout_render  layout_info
  verilog_lint  verilog_sim  yosys_synth  librelane_run  librelane_report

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
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time

SERVER_NAME = "iic-osic-tools"
SERVER_VERSION = "3.0.0"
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


# ---------------------------------------------------------------- native EDA tools

HELPER_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eda_helper.py")
HELPER_MARK = b"@@IIC_RESULT@@"
_helper_ok = set()
_helper_lock = threading.Lock()


def helper_source():
    try:
        with open(HELPER_FILE, "rb") as f:
            return f.read()
    except OSError:
        raise ToolError(f"eda_helper.py is missing next to the server ({HELPER_FILE}). Re-run the "
                        "installer: the native EDA tools need both files.")


def ensure_helper(container):
    """Copy eda_helper.py into the container once (content-addressed under /tmp/iic_mcp)."""
    src = helper_source()
    path = f"/tmp/iic_mcp/eda_helper_{hashlib.sha256(src).hexdigest()[:12]}.py"
    key = (container, path)
    with _helper_lock:
        if key in _helper_ok:
            return path
        script = (f'f={path}; [ -s "$f" ] && exit 0; mkdir -p /tmp/iic_mcp && chmod 1777 /tmp/iic_mcp 2>/dev/null; '
                  'cat > "$f.$$" && mv -f "$f.$$" "$f"')
        r = run(exec_args(container, "/", "-i") + ["bash", "-c", script], 60, input_bytes=src)
        if r.returncode != 0:
            raise ToolError("Could not copy eda_helper.py into the container: " + dec(r.stderr).strip())
        _helper_ok.add(key)
        return path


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
}
for _n, (_f, _spec) in NATIVE_TOOLS.items():
    TOOLS[_n] = (_f, _spec)

INSTRUCTIONS = (
    "Shell access to an IIC-OSIC-TOOLS container: open-source analog, digital and mixed-signal IC "
    "design (xschem, ngspice, Xyce, magic, KLayout, netgen, LibreLane/OpenROAD, Yosys, Verilator, "
    "Icarus, cocotb) with open PDKs (sky130A, gf180mcuD, ihp-sg13g2, ihp-sg13cmos5l, ics55, asap7). "
    "Call environment first. Pass pdk= to select a PDK per call. Prefer the native tools (xschem_netlist, "
    "ngspice_run, plot_waveforms, magic_drc, magic_extract, netgen_lvs, klayout_drc, layout_render, "
    "verilog_sim, yosys_synth, librelane_run/report, ...) over hand-written scripts: they return parsed "
    "results and pictures. Use run_command for anything else and start_job (or background=true) for "
    "runs longer than ~2 minutes. Designs persist in /foss/designs (the host's designs folder).")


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
