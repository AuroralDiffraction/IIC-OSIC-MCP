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
# the server, the container half of the native EDA tools and the catalog behind tool_guide
SERVER_FILES = [SERVER_SRC, *sorted((REPO / "server").glob("eda_*.py")), REPO / "server" / "tool_catalog.json"]
SKILLS_DIR = REPO / "skills"
SERVER_KEY = "iic-osic-tools"
IMAGE = "hpretl/iic-osic-tools"
SYSTEM = platform.system()
IS_WIN = SYSTEM == "Windows"
SKIP = {"__pycache__", ".DS_Store"}
UPSTREAM_SH = "curl -fsSL https://osic.tools/install.sh | bash"
UPSTREAM_PS = 'powershell -c "irm https://osic.tools/install.ps1 | iex"'

# ---------------------------------------------------------------- language

LANG = "en"   # "en" or "zh"; set in main() from --lang, IIC_LANG or the system locale


def detect_lang():
    """zh if the system language is Chinese, else en."""
    v = os.environ.get("IIC_LANG", "")
    if v:
        return "zh" if v.lower().startswith("zh") else "en"
    for k in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(k, "").lower().startswith("zh"):
            return "zh"
    if IS_WIN:
        try:
            import ctypes
            lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            if lid & 0x3FF == 0x04:          # LANG_CHINESE (any region)
                return "zh"
        except Exception:
            pass
    try:
        import locale
        loc = (locale.getlocale()[0] or "").lower()
        if loc.startswith("zh") or loc.startswith("chinese"):
            return "zh"
    except Exception:
        pass
    return "en"


def L(en, zh):
    """Pick the message for the current language."""
    return zh if LANG == "zh" else en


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
        return default if not a else (a.lower().startswith("y") or a.startswith("是"))


def run(cmd, check=False, capture=True, timeout=None, input_text=None, env=None):
    try:
        return subprocess.run(cmd, check=check, capture_output=capture, timeout=timeout,
                              encoding="utf-8", errors="replace",   # not the Windows code page: docker and claude print UTF-8
                              input=input_text, env=env)
    except FileNotFoundError:
        return subprocess.CompletedProcess(cmd, 127, "", f"not found: {cmd[0]}")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", "timeout")


def act(ui, cmd, desc=None, capture=False, timeout=None):
    """Run a mutating command, or print it under --dry-run."""
    shown = " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd)
    ui.info((L("(dry run) ", "（演练）") if ui.dry else "$ ") + shown)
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
        ui.info(L("starting Docker Desktop ...", "正在启动 Docker Desktop ……"))
        subprocess.Popen([str(exe)], creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    elif SYSTEM == "Darwin":
        ui.info(L("starting Docker Desktop ...", "正在启动 Docker Desktop ……"))
        run(["open", "-a", "Docker"])
    else:
        return False
    for _ in range(60):
        time.sleep(3)
        if run([engine_path(engine) or engine, "info"], timeout=20).returncode == 0:
            return True
    return False


def stage_prereq(ui, a):
    ui.head(1, L("Prerequisites", "前置条件"))
    docker = engine_path(a.engine)
    if not docker:
        ui.warn(L(f"{a.engine} not found.", f"未找到 {a.engine}。"))
        ui.info(L("Install the prerequisites with the official IIC-OSIC-TOOLS installer (it asks before",
                  "请用 IIC-OSIC-TOOLS 官方安装程序安装前置条件（每一步都会先征求同意，"))
        ui.info(L("each step and can install Docker Desktop / Podman, WSL2 and git):",
                  "可安装 Docker Desktop / Podman、WSL2 和 git）："))
        ui.info("  " + (UPSTREAM_PS if IS_WIN else UPSTREAM_SH))
        ui.info(L("then start Docker and re-run this setup. (The install/install.sh and install.ps1",
                  "然后启动 Docker，再重新运行本安装程序。（本仓库的 install/install.sh 和 install.ps1"))
        ui.info(L("one-liners of this repo offer to run it for you.)",
                  "一行命令安装脚本会提供代为运行。）"))
        return None
    r = run([docker, "info", "--format", "{{.ServerVersion}}"], timeout=30)
    if r.returncode != 0:
        ui.warn(L(f"{a.engine} is installed but not running.", f"{a.engine} 已安装，但没有运行。"))
        if not try_start_engine(ui, a.engine):
            ui.info(L("Start Docker Desktop (or the docker service: `sudo systemctl start docker`) and re-run.", "请启动 Docker Desktop（或 docker 服务：`sudo systemctl start docker`），然后重新运行。"))
            if "permission denied" in (r.stderr or "").lower():
                ui.info(L("Linux: add yourself to the docker group: sudo usermod -aG docker $USER, then log out/in.", "Linux：把自己加入 docker 用户组：sudo usermod -aG docker $USER，然后注销并重新登录。"))
            return None
        r = run([docker, "info", "--format", "{{.ServerVersion}}"], timeout=30)
    ui.info(L(f"{a.engine} {r.stdout.strip()} at {docker}", f"{a.engine} {r.stdout.strip()}，位于 {docker}"))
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
    ui.head(2, L("IIC-OSIC-TOOLS container", "IIC-OSIC-TOOLS 容器"))
    existing = list_containers(docker)
    if existing:
        for c in existing:
            ui.info(L(f"found container {c['name']} ({c['image']}, {c['state']})", f"找到容器 {c['name']}（{c['image']}，{c['state']}）"))
        # the named one if --container-name is given, else a running one: with two running the server cannot choose
        existing.sort(key=lambda c: (a.container_name_given and c["name"] != a.container_name, c["state"] != "running",
                                     c["name"] != a.container_name))
        target = existing[0]
        if target["state"] == "running":
            ui.info(L(f"using running container {target['name']}", f"使用正在运行的容器 {target['name']}"))
            return target["name"]
        if ui.yes(L(f"start the existing container {target['name']}?", f"启动已有的容器 {target['name']}？"), True):
            r = act(ui, [docker, "start", target["name"]], capture=True)
            if r.returncode != 0:
                ui.warn(L("start failed: ", "启动失败：") + (r.stderr or "").strip())
                return None
            return target["name"]
        if not ui.yes(L("create a new container instead?", "改为新建一个容器？"), False):
            return None

    tag = ui.ask(L("image tag (latest, or a release such as 2026.11)", "镜像版本（latest，或某个发布版本，如 2026.11）"), a.tag)
    designs = ui.ask(L("designs folder on this computer (mounted at /foss/designs)", "本机上的设计文件夹（挂载到 /foss/designs）"), a.designs)
    name = ui.ask(L("container name", "容器名称"), a.container_name)
    web = ui.ask(L("noVNC web port on this computer (0 = none)", "本机的 noVNC 网页端口（0 = 不开放）"), str(a.web_port))
    vnc = ui.ask(L("VNC port on this computer (0 = none)", "本机的 VNC 端口（0 = 不开放）"), str(a.vnc_port))
    pdk = ui.ask(L("default PDK inside the container (empty = image default ihp-sg13g2)", "容器内的默认 PDK（留空 = 镜像默认的 ihp-sg13g2）"), a.pdk or "")
    vnc_pw = a.vnc_password
    if a.interactive and not vnc_pw:
        vnc_pw = ui.ask(L("VNC password (empty = image default 'abc123')", "VNC 密码（留空 = 镜像默认的 abc123）"), "")

    free = shutil.disk_usage(Path(designs).anchor or "/").free / 1e9
    ui.info(L(f"image {IMAGE}:{tag} is ~4 GB compressed and needs ~20 GB free; free here: {free:.0f} GB", f"镜像 {IMAGE}:{tag} 压缩后约 4 GB，需要约 20 GB 可用空间；此处可用：{free:.0f} GB"))
    if free < 20:
        ui.warn(L("less than 20 GB free: the pull may fail.", "可用空间不足 20 GB：拉取可能失败。"))
    if not ui.dry:
        Path(designs).mkdir(parents=True, exist_ok=True)
    r = act(ui, [docker, "pull", f"{IMAGE}:{tag}"], timeout=None)
    if r.returncode != 0:
        ui.warn(L("pull failed", "拉取失败"))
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
        ui.warn(L("docker run failed: ", "docker run 失败：") + (r.stderr or "").strip())
        if "port is already allocated" in (r.stderr or ""):
            ui.info(L("another program uses that port: re-run with --web-port 8080 (or 0) / --vnc-port 0", "该端口已被其他程序占用：请加上 --web-port 8080（或 0）/ --vnc-port 0 重新运行"))
        return None
    if int(web or 0) > 0:
        ui.info(L(f"desktop in the browser: http://localhost:{web} (VNC password: "
                  f"{'the one you set' if vnc_pw else 'abc123'})",
                  f"浏览器中的桌面：http://localhost:{web}（VNC 密码：{'你设置的密码' if vnc_pw else 'abc123'}）"))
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
                r = run([w, "-3", "-X", "utf8", "-c", "import sys; print(sys.executable)"])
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


# ---------------------------------------------------------------- AI tools: where they keep MCP servers and skills

HOME = Path.home()


def pi_dir():
    return Path(os.environ.get("PI_CODING_AGENT_DIR") or HOME / ".pi" / "agent")


def omp_dir():
    return HOME / ".omp" / "agent"


def dsh_home():
    return Path(os.environ.get("DSH_HOME") or HOME / ".dsh")


MCP_CLIENTS = ["desktop", "code", "pi", "omp", "dsh"]
CLIENT_NAMES = {"desktop": "Claude Desktop", "code": "Claude Code", "pi": "pi", "omp": "omp (oh-my-pi)",
                "dsh": "dsh (DeepSeek Harness)", "codex": "OpenAI Codex", "agents": "~/.agents"}


def skill_targets():
    """key -> (folder, which agents read it)"""
    return {
        "agents": (HOME / ".agents" / "skills", L("shared Agent Skills folder, read by pi, omp, Codex and other agents",
                                                 "共享的 Agent Skills 文件夹，pi、omp、Codex 等智能体都会读取")),
        "claude": (HOME / ".claude" / "skills", "Claude Code"),
        "pi": (pi_dir() / "skills", L("pi only", "仅 pi")),
        "omp": (omp_dir() / "skills", L("omp only", "仅 omp")),
        "dsh": (dsh_home() / "skills", "dsh (DeepSeek Harness)"),
        "codex": (HOME / ".codex" / "skills", L("OpenAI Codex only", "仅 OpenAI Codex")),
    }


def detected(tool):
    """Is this AI tool installed (its CLI on PATH or its home folder present)?"""
    if tool == "desktop":
        return desktop_config_path().parent.exists()
    if tool in ("code", "claude"):
        return bool(shutil.which("claude")) or (HOME / ".claude").exists()
    if tool == "pi":
        return bool(shutil.which("pi")) or (HOME / ".pi").exists()
    if tool == "omp":
        return bool(shutil.which("omp")) or (HOME / ".omp").exists()
    if tool == "dsh":
        return bool(shutil.which("dsh")) or dsh_home().exists()
    if tool == "codex":
        return bool(shutil.which("codex")) or (HOME / ".codex").exists()
    return tool == "agents"


def parse_list(value, allowed, auto):
    """'auto', 'all', 'none' or a comma list -> list of keys (unknown keys are rejected)."""
    v = (value or "auto").strip().lower()
    if v == "none":
        return []
    if v == "auto":
        return auto()
    if v == "all":
        return list(allowed)
    keys = [k.strip() for k in v.split(",") if k.strip()]
    bad = [k for k in keys if k not in allowed]
    if bad:
        sys.exit(L(f"unknown value(s) {bad}; choose from {list(allowed)}, auto, all, none",
                   f"未知的取值 {bad}；可选：{list(allowed)}、auto、all、none"))
    return keys


def auto_clients():
    return [c for c in MCP_CLIENTS if detected(c)] or ["desktop"]


def auto_skill_targets():
    # ~/.agents/skills covers pi, omp and Codex; Claude Code and dsh use their own folders.
    # (pi and omp also read ~/.agents/skills, so installing to both would load every skill twice.)
    keys = ["agents"]
    if detected("claude"):
        keys.append("claude")
    if detected("dsh"):
        keys.append("dsh")
    return keys



def merge_json_servers(ui, path, entry, label):
    """Add or replace mcpServers[SERVER_KEY] in a JSON config, keeping everything else."""
    cfg = {}
    if path.exists():
        txt = path.read_text(encoding="utf-8-sig").strip()   # editors on Windows may add a BOM
        try:
            cfg = json.loads(txt) if txt else {}
        except json.JSONDecodeError as e:
            ui.warn(L(f"{path} is not valid JSON ({e}); fix it first. Entry to add:",
                      f"{path} 不是有效的 JSON（{e}），请先修正。要添加的条目："))
            ui.info(json.dumps({SERVER_KEY: entry}, indent=2))
            return False
    servers = cfg.setdefault("mcpServers", {})
    others = sorted(k for k in servers if k != SERVER_KEY)
    ui.info(L(f"{label}: {path}: " + ("replace" if SERVER_KEY in servers else "add")
              + f" '{SERVER_KEY}', keep {others or 'no other servers'}",
              f"{label}：{path}：" + ("替换" if SERVER_KEY in servers else "添加")
              + f" '{SERVER_KEY}'，保留 {others or '（没有其他服务器）'}"))
    servers[SERVER_KEY] = entry
    if not ui.dry:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return True


DSH_BEGIN = "# >>> iic-osic-mcp (written by IIC-OSIC-MCP install/setup.py; re-running setup replaces this block)"
DSH_END = "# <<< iic-osic-mcp"


def dsh_block(entry):
    q = lambda s: json.dumps(s, ensure_ascii=False)   # a JSON string is a valid YAML double-quoted scalar
    lines = [DSH_BEGIN, "- insert:", "    - id: mcp-" + SERVER_KEY,
             "      name: '@deepseek-ai/dsh-mcp-client'", "      config:",
             f"        serverName: {SERVER_KEY}", "        transport: stdio",
             f"        command: {q(entry['command'])}",
             "        args: [" + ", ".join(q(x) for x in entry["args"]) + "]"]
    if entry.get("env"):
        lines.append("        env:")
        lines += [f"          {k}: {q(v)}" for k, v in entry["env"].items()]
    return "\n".join(lines + [DSH_END]) + "\n"


def dsh_profiles():
    d = dsh_home() / "profiles"
    return sorted(p.name for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def register_dsh(ui, a, entry):
    profiles = dsh_profiles()
    default = a.dsh_profile or ("web" if "web" in profiles else (profiles[0] if profiles else "web"))
    profile = ui.ask(L(f"dsh profile (found: {', '.join(profiles) or 'none'})",
                       f"dsh 配置档（已有：{'、'.join(profiles) or '无'}）"), default)
    path = dsh_home() / "profiles" / profile / "cordis.patch.yml"
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    import re
    body = re.sub(re.escape(DSH_BEGIN) + r".*?" + re.escape(DSH_END) + r"\n?", "", old, flags=re.S)
    meaningful = [l for l in body.splitlines() if l.strip() and not l.strip().startswith("#")]
    if [l.strip() for l in meaningful] == ["[]"]:          # an empty flow list: make it a block list
        body = "\n".join(l for l in body.splitlines() if l.strip() != "[]") + "\n"
    new = (body.rstrip("\n") + "\n\n" if body.strip() else "") + dsh_block(entry)
    try:
        import yaml                                       # validate when PyYAML is available
        data = yaml.safe_load(new)
        assert isinstance(data, list), "top level is not a list"
    except ImportError:
        pass
    except Exception as e:
        ui.warn(L(f"{path} would not be valid YAML after the change ({e}); add this block yourself:",
                  f"修改后 {path} 将不是有效的 YAML（{e}）；请自己添加这一段："))
        ui.info(dsh_block(entry))
        return False
    ui.info(L(f"dsh: {path}: {'replace' if DSH_BEGIN in old else 'add'} the '{SERVER_KEY}' dsh-mcp-client entry",
              f"dsh：{path}：{'替换' if DSH_BEGIN in old else '添加'} '{SERVER_KEY}' 的 dsh-mcp-client 条目"))
    if not ui.dry:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        path.write_text(new, encoding="utf-8")
    dsh = shutil.which("dsh")
    plugin = ["dsh", "plugin", "--profile", profile, "add", "@deepseek-ai/dsh-mcp-client"]
    if not dsh:
        ui.info(L("dsh CLI not found; if the MCP client plugin is not installed yet, run:",
                  "未找到 dsh 命令行；如果还没有安装 MCP 客户端插件，请运行："))
        ui.info("  " + " ".join(plugin))
    elif ui.yes(L("install dsh's MCP client plugin (@deepseek-ai/dsh-mcp-client) in this profile?",
                  "在该配置档中安装 dsh 的 MCP 客户端插件（@deepseek-ai/dsh-mcp-client）？"), True):
        r = act(ui, [dsh] + plugin[1:], capture=True)
        if r.returncode != 0:
            ui.warn(L("dsh plugin add failed (it may already be installed): ", "dsh plugin add 失败（可能已经安装）：")
                    + (r.stderr or r.stdout or "").strip()[-400:])
    return True


def stage_mcp(ui, a, docker, container):
    ui.head(3, L("MCP server", "MCP 服务器"))
    home = Path(a.home).expanduser()
    target = home / "server" / SERVER_SRC.name
    py = real_python(a.python)
    if SERVER_SRC.resolve() != target.resolve():
        for src in SERVER_FILES:
            ui.info(L(f"copy {src} -> {target.parent / src.name}", f"复制 {src} -> {target.parent / src.name}"))
            if not ui.dry:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target.parent / src.name)
    env = server_env(a, docker, container)
    entry = {"command": py, "args": [str(target).replace("\\", "/")]}
    if env:
        entry["env"] = env
    clients = parse_list(a.client, MCP_CLIENTS, auto_clients)
    if a.interactive:
        found = [c for c in MCP_CLIENTS if detected(c)]
        ui.info(L("AI tools that can be registered: ", "可以注册的 AI 工具：")
                + ", ".join(f"{c} ({CLIENT_NAMES[c]}{L(', found', '，已找到') if c in found else ''})" for c in MCP_CLIENTS))
        ans = ui.ask(L("register with (comma-separated, 'all' or 'none')", "注册到（逗号分隔，或 all / none）"), ",".join(clients))
        clients = parse_list(ans, MCP_CLIENTS, auto_clients)
    else:
        ui.info(L("registering with: ", "注册到：") + (", ".join(CLIENT_NAMES[c] for c in clients) or L("none", "无")))
    done = []
    if "desktop" in clients and merge_json_servers(ui, desktop_config_path(), entry, "Claude Desktop"):
        done.append("Claude Desktop")
    if "code" in clients:
        claude = shutil.which("claude")
        envs = []
        for k, v in env.items():
            envs += ["-e", f"{k}={v}"]
        # -e/--env takes several KEY=value pairs, so a name right after it is read as another pair:
        # keep --transport (or any option) between the env pairs and the server name.
        cmd = ["claude", "mcp", "add", "--scope", "user", *envs, "--transport", "stdio",
               SERVER_KEY, "--", py, str(target)]
        if not claude:
            ui.info(L("Claude Code CLI not found; to register later run:", "未找到 Claude Code 命令行；以后要注册，请运行："))
            ui.info("  " + " ".join(cmd))
        else:
            if not ui.dry:
                run([claude, "mcp", "remove", "--scope", "user", SERVER_KEY])
            r = act(ui, [claude] + cmd[1:], capture=True)
            if r.returncode == 0:
                done.append("Claude Code")
            else:
                ui.warn(L("claude mcp add failed: ", "claude mcp add 失败：") + (r.stderr or r.stdout or "").strip())
    if "pi" in clients and merge_json_servers(ui, pi_dir() / "mcp.json", entry, "pi"):
        done.append("pi")
    if "omp" in clients and merge_json_servers(ui, omp_dir() / "mcp.json", entry, "omp"):
        done.append("omp")
    if "dsh" in clients and register_dsh(ui, a, entry):
        done.append("dsh")
    if done:
        ui.info(L("registered with: " + ", ".join(done) + ". Restart those apps (fully quit, then reopen) to load it.",
                  "已注册到：" + "、".join(done) + "。请重启这些应用（完全退出后重新打开）以加载它。"))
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
            for f in SERVER_FILES:
                if f.exists():
                    z.write(f, Path(skill_dir.name) / "scripts" / f.name)
                    n += 1
    return n


def choose_skill_folders(ui, a):
    """-> list of (label, folder). Keys from skill_targets(), plus any custom paths."""
    targets = skill_targets()
    keys = parse_list(a.skills_to, list(targets), auto_skill_targets)
    extra = list(a.skills_path or [])
    if a.interactive:
        for k, (folder, who) in targets.items():
            mark = "*" if k in keys else " "
            found = L(", found", "，已找到") if detected(k) else ""
            ui.info(f"[{mark}] {k:7s} {folder}  ({who}{found})")
        ans = ui.ask(L("install the skills to (comma-separated keys and/or folder paths, 'none' to skip)",
                       "把技能安装到（逗号分隔的名称和 / 或文件夹路径，none 表示跳过）"), ",".join(keys + extra))
        if ans.strip().lower() == "none":
            return []
        parts = [p.strip() for p in ans.split(",") if p.strip()]
        keys = [p for p in parts if p.lower() in targets]
        extra = [p for p in parts if p.lower() not in targets]
        bad = [p for p in extra if "/" not in p and "\\" not in p and not p.startswith("~")]
        if bad:
            ui.warn(L(f"ignored (not a key or a path): {bad}", f"已忽略（既不是名称也不是路径）：{bad}"))
            extra = [p for p in extra if p not in bad]
    if "agents" in keys and ("pi" in keys or "omp" in keys):
        ui.warn(L("pi and omp also read ~/.agents/skills: with both folders they would load every skill twice.",
                  "pi 和 omp 也会读取 ~/.agents/skills：两个文件夹都装的话，每个技能会加载两次。"))
    return [(k, targets[k][0]) for k in keys] + [(p, Path(p).expanduser()) for p in extra]


def stage_skills(ui, a):
    ui.head(4, L("Skills", "技能"))
    skills = sorted(p for p in SKILLS_DIR.iterdir() if (p / "SKILL.md").exists())
    dist = REPO / "dist"
    if not ui.dry:
        dist.mkdir(exist_ok=True)
    for s in skills:
        out = dist / f"{s.name}.skill"
        if ui.dry:
            ui.info(L(f"(dry run) package {out}", f"（演练）打包 {out}"))
        else:
            n = package_skill(s, out, SERVER_SRC)
            ui.info(L(f"packaged {out} ({n} files)", f"已打包 {out}（{n} 个文件）"))
    ui.info(L("claude.ai / Claude Desktop: upload these .skill files under Settings > Capabilities > Skills",
              "claude.ai / Claude Desktop：在 Settings > Capabilities > Skills 中上传这些 .skill 文件"))
    for label, root in choose_skill_folders(ui, a):
        for s in skills:
            dst = root / s.name
            ui.info((L("(dry run) ", "（演练）") if ui.dry else "") + L(f"install {dst}", f"安装 {dst}"))
            if not ui.dry:
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(s, dst, ignore=shutil.ignore_patterns(*SKIP, "*.pyc"))
                if s.name == "iic-osic-tools":
                    for f in SERVER_FILES:
                        shutil.copy2(f, dst / "scripts" / f.name)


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
    ui.head(5, L("Example kits", "示例工具包"))
    if not (a.deploy_kits or ui.yes(L("copy the example kits into the container (/foss/designs/"
                                      "_iic_flow_kit, _iic_flow_kit_fd, _iic_digital_kit)?",
                                      "把示例工具包复制进容器（/foss/designs/_iic_flow_kit、_iic_flow_kit_fd、_iic_digital_kit）？"), False)):
        ui.info(L("skipped (the agent can write the kit files itself when needed; --deploy-kits to include)", "已跳过（需要时智能体可以自己写入工具包文件；加上 --deploy-kits 可包含）"))
        return
    with tempfile.TemporaryDirectory() as tmp:
        for kit in build_kits(tmp):
            act(ui, [docker, "exec", "-u", "0", container, "rm", "-rf", f"/foss/designs/{kit.name}"], capture=True)
            act(ui, [docker, "cp", str(kit), f"{container}:/foss/designs/{kit.name}"], capture=True)
            act(ui, [docker, "exec", "-u", "0", container, "chown", "-R", "1000:1000", f"/foss/designs/{kit.name}"], capture=True)


def stage_check(ui, a, server, docker, container):
    ui.head(6, L("Check", "检查"))
    if ui.dry or not container:
        ui.info(L("skipped", "已跳过") + (L(" (dry run)", "（演练）") if ui.dry else L(" (no container)", "（没有容器）")))
        return True
    env = dict(os.environ, PYTHONUTF8="1", **server_env(a, docker, container))
    if a.container_name_given:
        env["IIC_CONTAINER"] = container
    r = run([sys.executable, str(server), "--check"], timeout=120, env=env)
    if r.returncode == 0:
        for line in r.stdout.splitlines()[:9]:
            ui.info(line)
        return True
    ui.warn(L("self-check failed: ", "自检失败：") + (r.stderr or r.stdout).strip()[-800:])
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
    print(L("# Generic stdio MCP entry (Claude Desktop/Code, Cursor, Windsurf, Gemini CLI, Cline, ...):", "# 通用 stdio MCP 配置（Claude Desktop/Code、Cursor、Windsurf、Gemini CLI、Cline 等）："))
    print(json.dumps({"mcpServers": {SERVER_KEY: entry}}, indent=2))
    print(L("\n# VS Code (.vscode/mcp.json or the user mcp.json):", "\n# VS Code（.vscode/mcp.json 或用户级 mcp.json）："))
    print(json.dumps({"servers": {SERVER_KEY: dict(type="stdio", **entry)}}, indent=2))
    print(L("\n# OpenAI Codex (~/.codex/config.toml):", "\n# OpenAI Codex（~/.codex/config.toml）："))
    print(f"[mcp_servers.{SERVER_KEY}]\ncommand = {json.dumps(py)}\nargs = [{json.dumps(srv)}]")
    if env:
        print(f"[mcp_servers.{SERVER_KEY}.env]")
        for k, v in env.items():
            print(f"{k} = {json.dumps(v)}")
    envs = " ".join(f"--env {k}={v}" for k, v in env.items())
    print(L("\n# pi: ~/.pi/agent/mcp.json   omp (oh-my-pi): ~/.omp/agent/mcp.json   (same mcpServers JSON as above)",
            "\n# pi：~/.pi/agent/mcp.json   omp（oh-my-pi）：~/.omp/agent/mcp.json   （与上面相同的 mcpServers JSON）"))
    print(L("\n# dsh (DeepSeek Harness): add to ~/.dsh/profiles/<profile>/cordis.patch.yml, then run\n"
            "#   dsh plugin --profile <profile> add @deepseek-ai/dsh-mcp-client",
            "\n# dsh（DeepSeek Harness）：加入 ~/.dsh/profiles/<profile>/cordis.patch.yml，然后运行\n"
            "#   dsh plugin --profile <profile> add @deepseek-ai/dsh-mcp-client"))
    print(dsh_block(entry), end="")
    print(L("\n# Command-line registration:", "\n# 命令行注册："))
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
    ap.add_argument("--client", default="auto",
                    help="AI tools to register the MCP server with: comma list of desktop (Claude Desktop), "
                         "code (Claude Code), pi, omp, dsh; or auto (those found, default), all, none. "
                         "Other tools: --print-config")
    ap.add_argument("--skills-to", default="auto",
                    help="skill folders: comma list of agents (~/.agents/skills, read by pi, omp, Codex...), "
                         "claude, pi, omp, dsh, codex; or auto (default: agents + claude/dsh if found), all, none")
    ap.add_argument("--skills-path", action="append", default=[], metavar="DIR",
                    help="also install the skills into this folder (repeatable)")
    ap.add_argument("--dsh-profile", default="", help="dsh profile to register with (default: web, else the first one)")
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
    ap.add_argument("--lang", choices=["en", "zh"], default=None,
                    help="language of the messages (default: IIC_LANG or the system language)")
    ap.add_argument("--print-config", action="store_true",
                    help="print MCP config entries for other AI tools (generic JSON, VS Code, Codex) and exit")
    a = ap.parse_args()
    global LANG
    LANG = a.lang or detect_lang()
    try:  # Chinese text on consoles that are not UTF-8
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    a.container_name_given = a.container_name is not None
    a.container_name = a.container_name or default_container_name()
    ui = UI(a.interactive, a.dry_run)
    if a.print_config:
        print_configs(a)
        return

    print(L(f"IIC-OSIC-TOOLS MCP setup ({'interactive' if a.interactive else 'quick'}"
            f"{', dry run' if a.dry_run else ''}) on {SYSTEM}, repo {REPO}",
            f"IIC-OSIC-TOOLS MCP 安装（{'分步' if a.interactive else '快速'}"
            f"{'，演练' if a.dry_run else ''}），系统 {SYSTEM}，仓库 {REPO}"))
    docker = container = None
    if not a.no_container or not a.no_mcp:
        docker = stage_prereq(ui, a)
    if not a.no_container and docker and ui.yes(L("set up the IIC-OSIC-TOOLS container?", "设置 IIC-OSIC-TOOLS 容器？"), True):
        container = stage_container(ui, a, docker)
    elif docker:
        running = [c for c in list_containers(docker) if c["state"] == "running"]
        container = running[0]["name"] if running else None
    server = SERVER_SRC
    # --client none still copies the server, for clients registered by hand
    if not a.no_mcp and (a.client.strip().lower() == "none" or ui.yes(L("register the MCP server with your AI tools?", "把 MCP 服务器注册到你的 AI 工具？"), True)):
        server = stage_mcp(ui, a, docker, container)
    if not a.no_skills and ui.yes(L("package and install the skills?", "打包并安装技能？"), True):
        stage_skills(ui, a)
    if docker and container:
        stage_kits(ui, a, docker, container)
    ok = stage_check(ui, a, server, docker, container)
    if docker and not container and not (a.no_container or a.dry_run or a.interactive):
        ok = False                                        # pulling, creating or starting the container failed

    print(L("\nNext steps:", "\n后续步骤："))
    if not docker:
        print(L("  - install/start Docker, then run this setup again", "  - 安装 / 启动 Docker，然后重新运行本安装程序"))
    print(L("  - restart your AI tool (Claude Desktop: tray > Quit, then reopen) so it starts the MCP server",
            "  - 重启你的 AI 工具（Claude Desktop：托盘图标 > Quit，然后重新打开），让它启动 MCP 服务器"))
    print(L("  - other AI tools (Cursor, VS Code, Codex, Gemini CLI, Windsurf, ...): python install/setup.py --print-config",
            "  - 其他 AI 工具（Cursor、VS Code、Codex、Gemini CLI、Windsurf 等）：python install/setup.py --print-config"))
    print(L("  - skills: upload dist/*.skill where supported (claude.ai / Claude Desktop), or point your tool's",
            "  - 技能：在支持的应用中上传 dist/*.skill（claude.ai / Claude Desktop），或在你的工具的"))
    print(L("    rules/instructions at skills/iic-osic-tools/SKILL.md",
            "    规则 / 自定义指令中指向 skills/iic-osic-tools/SKILL.md"))
    print(L("  - then ask: \"Check the IIC-OSIC-TOOLS environment and list the PDKs\"",
            "  - 然后提问：“检查 IIC-OSIC-TOOLS 环境并列出所有 PDK。”"))
    sys.exit(0 if (docker or a.no_container) and ok else 1)


if __name__ == "__main__":
    main()
