#!/usr/bin/env python3
"""
setup.py - set up IIC-OSIC-TOOLS + the iic-osic-tools MCP server + the skills, in one go.

Quick (defaults, no questions):   python install/setup.py
Step by step (asks at each stage): python install/setup.py --interactive
Preview only:                      python install/setup.py --dry-run

Stages (each can be skipped):
  1. prerequisites  Docker (or Podman) installed and running
  2. container      pull hpretl/iic-osic-tools:<tag>, create/start the container (VNC mode, designs
                    folder mounted at /foss/designs), unless a matching container already exists
  3. mcp            copy the server to a stable folder and register it with Claude Desktop
                    (claude_desktop_config.json, merged, backup kept) and/or Claude Code (`claude mcp add`)
  4. skills         package dist/<skill>.skill for upload (claude.ai / Claude Desktop) and install the
                    skills for Claude Code (~/.claude/skills)
  5. kits           (optional) copy the analog and digital example kits into the container
  6. check          run the server's self-check against the container

Standard library only. Runs on Windows, macOS and Linux. Writes nothing with --dry-run.
"""
import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SERVER_SRC = REPO / "server" / "iic_osic_mcp.py"
SKILLS_DIR = REPO / "skills"
SERVER_KEY = "iic-osic-tools"
IMAGE = "hpretl/iic-osic-tools"
SYSTEM = platform.system()
IS_WIN = SYSTEM == "Windows"
SKIP = {"__pycache__", ".DS_Store"}
UPSTREAM_SH = "curl -fsSL https://osic.tools/install.sh | bash"
UPSTREAM_PS = 'powershell -c "irm https://osic.tools/install.ps1 | iex"'

# ---------------------------------------------------------------- console helpers

_TTY = None


def tty_in():
    """Input stream for questions: stdin if it is a terminal, else /dev/tty (curl | bash case)."""
    global _TTY
    if sys.stdin and sys.stdin.isatty():
        return sys.stdin
    if _TTY is None:
        try:
            _TTY = open("CON" if IS_WIN else "/dev/tty", "r")
        except OSError:
            _TTY = False
    return _TTY or None


class UI:
    def __init__(self, interactive, dry):
        self.interactive, self.dry = interactive, dry

    def head(self, n, text):
        print(f"\n\033[1m[{n}] {text}\033[0m" if sys.stdout.isatty() else f"\n[{n}] {text}")

    def info(self, text):
        print("    " + text)

    def warn(self, text):
        print("    ! " + text)

    def ask(self, question, default=""):
        if not self.interactive:
            return default
        stream = tty_in()
        if stream is None:
            return default
        print(f"    ? {question}" + (f" [{default}]" if default != "" else "") + ": ", end="", flush=True)
        ans = stream.readline().strip()
        return ans or default

    def yes(self, question, default=True):
        if not self.interactive:
            return default
        a = self.ask(question + (" (Y/n)" if default else " (y/N)"), "")
        return default if not a else a.lower().startswith("y")


def run(cmd, check=False, capture=True, timeout=None, input_text=None, env=None):
    try:
        return subprocess.run(cmd, check=check, capture_output=capture, text=True, timeout=timeout,
                              input=input_text, env=env)
    except FileNotFoundError:
        return subprocess.CompletedProcess(cmd, 127, "", f"not found: {cmd[0]}")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", "timeout")


def act(ui, cmd, desc=None, capture=False, timeout=None):
    """Run a mutating command, or print it under --dry-run."""
    shown = " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd)
    ui.info(("(dry run) " if ui.dry else "$ ") + shown)
    if ui.dry:
        return subprocess.CompletedProcess(cmd, 0, "", "")
    return run(cmd, capture=capture, timeout=timeout)


# ---------------------------------------------------------------- 1. prerequisites

def engine_path(engine):
    p = shutil.which(engine)
    if p:
        return p
    if IS_WIN and engine == "docker":
        for c in (r"C:\Program Files\Docker\Docker\resources\bin\docker.exe",):
            if Path(c).exists():
                return c
    if SYSTEM == "Darwin" and engine == "docker":
        for c in ("/usr/local/bin/docker", "/opt/homebrew/bin/docker",
                  str(Path.home() / ".docker/bin/docker")):
            if Path(c).exists():
                return c
    return None


def try_start_engine(ui, engine):
    if engine != "docker" or ui.dry:
        return False
    if IS_WIN:
        exe = Path(r"C:\Program Files\Docker\Docker\Docker Desktop.exe")
        if not exe.exists():
            return False
        ui.info("starting Docker Desktop ...")
        subprocess.Popen([str(exe)], creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    elif SYSTEM == "Darwin":
        ui.info("starting Docker Desktop ...")
        run(["open", "-a", "Docker"])
    else:
        return False
    for _ in range(60):
        time.sleep(3)
        if run([engine_path(engine) or engine, "info"], timeout=20).returncode == 0:
            return True
    return False


def stage_prereq(ui, a):
    ui.head(1, "Prerequisites")
    docker = engine_path(a.engine)
    if not docker:
        ui.warn(f"{a.engine} not found.")
        ui.info("Install the prerequisites with the official IIC-OSIC-TOOLS installer (it asks before")
        ui.info("each step and can install Docker Desktop / Podman, WSL2 and git):")
        ui.info("  " + (UPSTREAM_PS if IS_WIN else UPSTREAM_SH))
        ui.info("then start Docker and re-run this setup. (The install/install.sh and install.ps1")
        ui.info("one-liners of this repo offer to run it for you.)")
        return None
    r = run([docker, "info", "--format", "{{.ServerVersion}}"], timeout=30)
    if r.returncode != 0:
        ui.warn(f"{a.engine} is installed but not running.")
        if not try_start_engine(ui, a.engine):
            ui.info("Start Docker Desktop (or the docker service: `sudo systemctl start docker`) and re-run.")
            if "permission denied" in (r.stderr or "").lower():
                ui.info("Linux: add yourself to the docker group: sudo usermod -aG docker $USER, then log out/in.")
            return None
        r = run([docker, "info", "--format", "{{.ServerVersion}}"], timeout=30)
    ui.info(f"{a.engine} {r.stdout.strip()} at {docker}")
    return docker


# ---------------------------------------------------------------- 2. container

def default_container_name():
    if IS_WIN:
        return "iic-osic-tools_xvnc"            # name used by start_vnc.bat
    return f"iic-osic-tools_xvnc_uid_{os.getuid()}"   # name used by start_vnc.sh


def default_designs():
    return str(Path(os.environ.get("USERPROFILE" if IS_WIN else "HOME", str(Path.home()))) / "eda" / "designs")


def list_containers(docker):
    r = run([docker, "ps", "-a", "--format", "{{.Names}}\t{{.Image}}\t{{.State}}"], timeout=30)
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and "iic-osic-tools" in (parts[0] + parts[1]).lower():
            out.append(dict(name=parts[0], image=parts[1], state=parts[2]))
    return out


def stage_container(ui, a, docker):
    ui.head(2, "IIC-OSIC-TOOLS container")
    existing = list_containers(docker)
    if existing:
        for c in existing:
            ui.info(f"found container {c['name']} ({c['image']}, {c['state']})")
        target = next((c for c in existing if c["name"] == a.container_name), None) or existing[0]
        if target["state"] == "running":
            ui.info(f"using running container {target['name']}")
            return target["name"]
        if ui.yes(f"start the existing container {target['name']}?", True):
            r = act(ui, [docker, "start", target["name"]], capture=True)
            if r.returncode != 0:
                ui.warn("start failed: " + (r.stderr or "").strip())
                return None
            return target["name"]
        if not ui.yes("create a new container instead?", False):
            return None

    tag = ui.ask("image tag (latest, or a release such as 2026.11)", a.tag)
    designs = ui.ask("designs folder on this computer (mounted at /foss/designs)", a.designs)
    name = ui.ask("container name", a.container_name)
    web = ui.ask("noVNC web port on this computer (0 = none)", str(a.web_port))
    vnc = ui.ask("VNC port on this computer (0 = none)", str(a.vnc_port))
    pdk = ui.ask("default PDK inside the container (empty = image default ihp-sg13g2)", a.pdk or "")
    vnc_pw = a.vnc_password
    if a.interactive and not vnc_pw:
        vnc_pw = ui.ask("VNC password (empty = image default 'abc123')", "")

    free = shutil.disk_usage(Path(designs).anchor or "/").free / 1e9
    ui.info(f"image {IMAGE}:{tag} is ~4 GB compressed and needs ~20 GB free; free here: {free:.0f} GB")
    if free < 20:
        ui.warn("less than 20 GB free: the pull may fail.")
    if not ui.dry:
        Path(designs).mkdir(parents=True, exist_ok=True)
    r = act(ui, [docker, "pull", f"{IMAGE}:{tag}"], timeout=None)
    if r.returncode != 0:
        ui.warn("pull failed")
        return None

    cmd = [docker, "run", "-d", "--name", name]
    if IS_WIN or SYSTEM == "Darwin":
        cmd += ["--user", "1000:1000"]
    else:
        cmd += ["--user", f"{os.getuid()}:{os.getgid()}"]
        if run(["selinuxenabled"]).returncode == 0:
            cmd += ["--security-opt", "label=disable"]
    cmd += ["--security-opt", "seccomp=unconfined"]
    if a.engine == "podman" and not IS_WIN and SYSTEM != "Darwin":
        cmd += ["--userns=keep-id"]
    if int(web or 0) > 0:
        cmd += ["-p", f"{web}:80"]
    if int(vnc or 0) > 0:
        cmd += ["-p", f"{vnc}:5901"]
    if pdk:
        cmd += ["-e", f"PDK={pdk}"]
    if vnc_pw:
        cmd += ["-e", f"VNC_PW={vnc_pw}"]
    if SYSTEM == "Darwin" and platform.machine() == "arm64":
        cmd += ["-e", "OPENSSL_armcap=0"]
    cmd += ["-v", f"{designs}:/foss/designs:rw", f"{IMAGE}:{tag}"]
    r = act(ui, cmd, capture=True)
    if r.returncode != 0:
        ui.warn("docker run failed: " + (r.stderr or "").strip())
        if "port is already allocated" in (r.stderr or ""):
            ui.info("another program uses that port: re-run with --web-port 8080 (or 0) / --vnc-port 0")
        return None
    if int(web or 0) > 0:
        ui.info(f"desktop in the browser: http://localhost:{web} (VNC password: "
                f"{'the one you set' if vnc_pw else 'abc123'})")
    return name


# ---------------------------------------------------------------- 3. MCP registration

def desktop_config_path():
    if IS_WIN:
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Claude" / "claude_desktop_config.json"
    if SYSTEM == "Darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "Claude" / "claude_desktop_config.json"


def real_python(p):
    if "WindowsApps" in p:  # Microsoft Store stub: Claude can't start it
        for c in ("py",):
            w = shutil.which(c)
            if w:
                r = run([w, "-3", "-c", "import sys; print(sys.executable)"])
                if r.returncode == 0 and "WindowsApps" not in r.stdout:
                    return r.stdout.strip()
    return p


def server_env(a, docker, container):
    env = {}
    if docker:
        env["IIC_DOCKER"] = docker              # Claude Desktop often starts without docker on PATH
    if a.container_name_given and container:
        env["IIC_CONTAINER"] = container
    if a.pdk:
        env["IIC_PDK"] = a.pdk
    return env


def stage_mcp(ui, a, docker, container):
    ui.head(3, "MCP server")
    home = Path(a.home).expanduser()
    target = home / "server" / SERVER_SRC.name
    py = real_python(a.python)
    if SERVER_SRC.resolve() != target.resolve():
        ui.info(f"copy {SERVER_SRC} -> {target}")
        if not ui.dry:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SERVER_SRC, target)
    env = server_env(a, docker, container)
    entry = {"command": py, "args": [str(target).replace("\\", "/")]}
    if env:
        entry["env"] = env
    clients = a.client
    if clients == "auto":
        found = []
        if desktop_config_path().parent.exists():
            found.append("desktop")
        if shutil.which("claude"):
            found.append("code")
        clients = ",".join(found) or "desktop"
        ui.info(f"Claude clients found: {clients}")
    done = []
    if any(c in clients for c in ("desktop", "all")) and ui.yes("register with Claude Desktop?", True):
        cfg_path = desktop_config_path()
        cfg = {}
        if cfg_path.exists():
            txt = cfg_path.read_text(encoding="utf-8").strip()
            try:
                cfg = json.loads(txt) if txt else {}
            except json.JSONDecodeError as e:
                ui.warn(f"{cfg_path} is not valid JSON ({e}); fix it first. Entry to add:")
                ui.info(json.dumps({SERVER_KEY: entry}, indent=2))
                cfg = None
        if cfg is not None:
            servers = cfg.setdefault("mcpServers", {})
            ui.info(f"config {cfg_path}: " + ("replace" if SERVER_KEY in servers else "add")
                    + f" '{SERVER_KEY}', keep {sorted(k for k in servers if k != SERVER_KEY) or 'no other servers'}")
            ui.info("entry " + json.dumps(entry))
            servers[SERVER_KEY] = entry
            if not ui.dry:
                cfg_path.parent.mkdir(parents=True, exist_ok=True)
                if cfg_path.exists():
                    shutil.copy2(cfg_path, cfg_path.with_suffix(".json.bak"))
                cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
            done.append("Claude Desktop")
    if any(c in clients for c in ("code", "all")):
        claude = shutil.which("claude")
        envs = []
        for k, v in env.items():
            envs += ["-e", f"{k}={v}"]
        # -e/--env takes several KEY=value pairs, so a name right after it is read as another pair:
        # keep --transport (or any option) between the env pairs and the server name.
        cmd = ["claude", "mcp", "add", "--scope", "user", *envs, "--transport", "stdio",
               SERVER_KEY, "--", py, str(target)]
        if not claude:
            ui.info("Claude Code CLI not found; to register later run:")
            ui.info("  " + " ".join(cmd))
        elif ui.yes("register with Claude Code (user scope)?", True):
            if not ui.dry:
                run([claude, "mcp", "remove", "--scope", "user", SERVER_KEY])
            r = act(ui, [claude] + cmd[1:], capture=True)
            if r.returncode == 0:
                done.append("Claude Code")
            else:
                ui.warn("claude mcp add failed: " + (r.stderr or r.stdout or "").strip())
    if done:
        ui.info("registered with: " + ", ".join(done) + ". Fully quit and reopen the app to load it.")
    return target


# ---------------------------------------------------------------- 4. skills

def package_skill(skill_dir, out, server):
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(skill_dir.rglob("*")):
            if p.is_file() and not (set(p.parts) & SKIP) and p.suffix != ".pyc":
                z.write(p, Path(skill_dir.name) / p.relative_to(skill_dir))
                n += 1
        if skill_dir.name == "iic-osic-tools" and server.exists():  # ship the server with the core skill
            z.write(server, Path(skill_dir.name) / "scripts" / server.name)
            n += 1
    return n


def stage_skills(ui, a):
    ui.head(4, "Skills")
    skills = sorted(p for p in SKILLS_DIR.iterdir() if (p / "SKILL.md").exists())
    dist = REPO / "dist"
    if not ui.dry:
        dist.mkdir(exist_ok=True)
    for s in skills:
        out = dist / f"{s.name}.skill"
        if ui.dry:
            ui.info(f"(dry run) package {out}")
        else:
            n = package_skill(s, out, SERVER_SRC)
            ui.info(f"packaged {out} ({n} files)")
    ui.info("claude.ai / Claude Desktop: upload these .skill files under Settings > Capabilities > Skills")
    want_code = a.client in ("code", "all") or (a.client == "auto" and (shutil.which("claude") or (Path.home() / ".claude").exists()))
    if want_code and ui.yes("install the skills for Claude Code (~/.claude/skills)?", True):
        for s in skills:
            dst = Path.home() / ".claude" / "skills" / s.name
            ui.info(("(dry run) " if ui.dry else "") + f"install {dst}")
            if not ui.dry:
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(s, dst, ignore=shutil.ignore_patterns(*SKIP, "*.pyc"))
                if s.name == "iic-osic-tools":
                    shutil.copy2(SERVER_SRC, dst / "scripts" / SERVER_SRC.name)


# ---------------------------------------------------------------- 5. kits, 6. check

def build_kits(tmp):
    """Assemble the example kits in tmp: analog single-ended, analog fully differential, digital."""
    analog, digital = SKILLS_DIR / "iic-osic-analog-flow", SKILLS_DIR / "iic-osic-digital-flow"
    se, fd, dg = Path(tmp) / "_iic_flow_kit", Path(tmp) / "_iic_flow_kit_fd", Path(tmp) / "_iic_digital_kit"
    shutil.copytree(analog / "scripts" / "kit", se)
    shutil.copytree(analog / "scripts" / "kit", fd)
    shutil.copytree(analog / "scripts" / "kit_fd", fd, dirs_exist_ok=True)
    shutil.copytree(digital / "scripts" / "kit", dg)
    return [se, fd, dg]


def stage_kits(ui, a, docker, container):
    ui.head(5, "Example kits")
    if not (a.deploy_kits or ui.yes("copy the example kits into the container (/foss/designs/"
                                    "_iic_flow_kit, _iic_flow_kit_fd, _iic_digital_kit)?", False)):
        ui.info("skipped (the agent can write the kit files itself when needed; --deploy-kits to include)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        for kit in build_kits(tmp):
            act(ui, [docker, "exec", "-u", "0", container, "rm", "-rf", f"/foss/designs/{kit.name}"], capture=True)
            act(ui, [docker, "cp", str(kit), f"{container}:/foss/designs/{kit.name}"], capture=True)
            act(ui, [docker, "exec", "-u", "0", container, "chown", "-R", "1000:1000", f"/foss/designs/{kit.name}"], capture=True)


def stage_check(ui, a, server, docker, container):
    ui.head(6, "Check")
    if ui.dry or not container:
        ui.info("skipped" + (" (dry run)" if ui.dry else " (no container)"))
        return True
    env = dict(os.environ, **server_env(a, docker, container))
    if a.container_name_given:
        env["IIC_CONTAINER"] = container
    r = run([sys.executable, str(server), "--check"], timeout=120, env=env)
    if r.returncode == 0:
        for line in r.stdout.splitlines()[:9]:
            ui.info(line)
        return True
    ui.warn("self-check failed: " + (r.stderr or r.stdout).strip()[-800:])
    return False


# ---------------------------------------------------------------- other MCP clients

def print_configs(a):
    """Print ready-to-paste entries for MCP clients the installer does not edit itself."""
    home = Path(a.home).expanduser()
    target = home / "server" / SERVER_SRC.name
    if not target.exists():
        target = SERVER_SRC
    py = real_python(a.python).replace("\\", "/")
    srv = str(target).replace("\\", "/")
    docker = engine_path(a.engine)
    env = server_env(a, docker.replace("\\", "/") if docker else None, None)
    entry = {"command": py, "args": [srv]}
    if env:
        entry["env"] = env
    print("# Generic stdio MCP entry (Claude Desktop/Code, Cursor, Windsurf, Gemini CLI, Cline, ...):")
    print(json.dumps({"mcpServers": {SERVER_KEY: entry}}, indent=2))
    print("\n# VS Code (.vscode/mcp.json or the user mcp.json):")
    print(json.dumps({"servers": {SERVER_KEY: dict(type="stdio", **entry)}}, indent=2))
    print("\n# OpenAI Codex (~/.codex/config.toml):")
    print(f"[mcp_servers.{SERVER_KEY}]\ncommand = {json.dumps(py)}\nargs = [{json.dumps(srv)}]")
    if env:
        print(f"[mcp_servers.{SERVER_KEY}.env]")
        for k, v in env.items():
            print(f"{k} = {json.dumps(v)}")
    envs = " ".join(f"--env {k}={v}" for k, v in env.items())
    print("\n# Command-line registration:")
    print(f"codex mcp add {SERVER_KEY} {envs} -- {py} {srv}".replace("  ", " "))
    print(f"claude mcp add --scope user {' '.join(f'-e {k}={v}' for k, v in env.items())} --transport stdio {SERVER_KEY} -- {py} {srv}".replace("  ", " "))


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-i", "--interactive", action="store_true", help="ask at every stage")
    ap.add_argument("--dry-run", action="store_true", help="show what would happen, change nothing")
    ap.add_argument("--no-container", action="store_true", help="skip pulling/creating/starting the container")
    ap.add_argument("--no-mcp", action="store_true", help="skip the MCP registration")
    ap.add_argument("--no-skills", action="store_true", help="skip packaging/installing the skills")
    ap.add_argument("--deploy-kits", action="store_true", help="copy the analog and digital example kits into the container")
    ap.add_argument("--client", default="auto", choices=["auto", "desktop", "code", "all", "none"],
                    help="Claude client(s) the installer registers itself (default: those found); other AI tools: --print-config")
    ap.add_argument("--engine", default="docker", choices=["docker", "podman"])
    ap.add_argument("--tag", default="latest", help="image tag (default latest)")
    ap.add_argument("--designs", default=default_designs(), help="host designs folder")
    ap.add_argument("--container-name", default=None, help=f"default {default_container_name()}")
    ap.add_argument("--pdk", default="", help="default PDK (container and IIC_PDK for the server), e.g. sky130A")
    ap.add_argument("--web-port", type=int, default=80, help="noVNC port, 0 = none (default 80)")
    ap.add_argument("--vnc-port", type=int, default=5901, help="VNC port, 0 = none (default 5901)")
    ap.add_argument("--vnc-password", default=os.environ.get("VNC_PW", ""), help="VNC password for a new container")
    ap.add_argument("--python", default=sys.executable, help="python the AI client should start the server with")
    ap.add_argument("--home", default=str(Path.home() / ".iic-osic-mcp"), help="stable folder for the server")
    ap.add_argument("--print-config", action="store_true",
                    help="print MCP config entries for other AI tools (generic JSON, VS Code, Codex) and exit")
    a = ap.parse_args()
    a.container_name_given = a.container_name is not None
    a.container_name = a.container_name or default_container_name()
    ui = UI(a.interactive, a.dry_run)
    if a.print_config:
        print_configs(a)
        return

    print(f"IIC-OSIC-TOOLS MCP setup ({'interactive' if a.interactive else 'quick'}"
          f"{', dry run' if a.dry_run else ''}) on {SYSTEM}, repo {REPO}")
    docker = container = None
    if not a.no_container or not a.no_mcp:
        docker = stage_prereq(ui, a)
    if not a.no_container and docker and ui.yes("set up the IIC-OSIC-TOOLS container?", True):
        container = stage_container(ui, a, docker)
    elif docker:
        running = [c for c in list_containers(docker) if c["state"] == "running"]
        container = running[0]["name"] if running else None
    server = SERVER_SRC
    if not a.no_mcp and a.client != "none" and ui.yes("register the MCP server with Claude Desktop / Claude Code?", True):
        server = stage_mcp(ui, a, docker, container)
    if not a.no_skills and ui.yes("package and install the skills?", True):
        stage_skills(ui, a)
    if docker and container:
        stage_kits(ui, a, docker, container)
    ok = stage_check(ui, a, server, docker, container)

    print("\nNext steps:")
    if not docker:
        print("  - install/start Docker, then run this setup again")
    print("  - restart your AI tool (Claude Desktop: tray > Quit, then reopen) so it starts the MCP server")
    print("  - other AI tools (Cursor, VS Code, Codex, Gemini CLI, Windsurf, ...): python install/setup.py --print-config")
    print("  - skills: upload dist/*.skill where supported (claude.ai / Claude Desktop), or point your tool's")
    print("    rules/instructions at skills/iic-osic-tools/SKILL.md")
    print("  - then ask: \"Check the IIC-OSIC-TOOLS environment and list the PDKs\"")
    sys.exit(0 if (docker or a.no_container) and ok else 1)


if __name__ == "__main__":
    main()
