#!/usr/bin/env python3
"""Copy the analog example kits into the running IIC-OSIC-TOOLS container (host side, uses `docker cp`).

  /foss/designs/_iic_flow_kit     single-ended kit          (scripts/kit)
  /foss/designs/_iic_flow_kit_fd  fully differential kit    (scripts/kit + scripts/kit_fd overlay)

Afterwards, inside the container (or through Claude):
  bash /foss/designs/_iic_flow_kit_fd/scripts/new_project.sh /foss/designs/_iic_flow_kit_fd /foss/designs/<proj> <cell>

usage: python install/deploy_kit.py [--container NAME] [--docker EXE] [--dry-run]
"""
import argparse, shutil, subprocess, sys, tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "skills" / "iic-osic-analog-flow"


def run(cmd, dry, check=True):
    print("+", " ".join(str(c) for c in cmd))
    if not dry:
        return subprocess.run(cmd, check=check, capture_output=True, text=True)


def find_container(docker):
    out = subprocess.run([docker, "ps", "--format", "{{.Names}}"], capture_output=True, text=True, check=True).stdout
    names = [n for n in out.split() if "iic-osic-tools" in n.lower()]
    if not names:
        sys.exit("no running container whose name contains 'iic-osic-tools' (start it first, or pass --container)")
    return names[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--container")
    ap.add_argument("--docker", default=shutil.which("docker") or "docker")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    cont = a.container or (None if a.dry_run else find_container(a.docker)) or "<container>"
    with tempfile.TemporaryDirectory() as tmp:
        se = Path(tmp) / "_iic_flow_kit"
        fd = Path(tmp) / "_iic_flow_kit_fd"
        shutil.copytree(SKILL / "scripts" / "kit", se)
        shutil.copytree(SKILL / "scripts" / "kit", fd)
        shutil.copytree(SKILL / "scripts" / "kit_fd", fd, dirs_exist_ok=True)
        for kit in (se, fd):
            run([a.docker, "exec", "-u", "0", cont, "rm", "-rf", f"/foss/designs/{kit.name}"], a.dry_run, check=False)
            run([a.docker, "cp", str(kit), f"{cont}:/foss/designs/{kit.name}"], a.dry_run)
            run([a.docker, "exec", "-u", "0", cont, "chown", "-R", "1000:1000", f"/foss/designs/{kit.name}"],
                a.dry_run, check=False)
    print(f"kits deployed to {cont}:/foss/designs/_iic_flow_kit and _iic_flow_kit_fd")


if __name__ == "__main__":
    main()
