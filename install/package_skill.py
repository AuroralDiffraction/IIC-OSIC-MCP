#!/usr/bin/env python3
"""Package the skills for upload or manual install (the same step install/setup.py runs).

  dist/iic-osic-tools.skill        generic skill (MCP usage, PDKs, analog/digital flows) + the MCP server
  dist/iic-osic-sim-daemon.skill   background simulations and automatic sizing
  dist/iic-osic-analog-flow.skill  example analog flow (telescopic FD OTA, folded-cascode op amp, kits)

claude.ai / Claude Desktop: Settings -> Capabilities -> Skills -> upload (a .skill file is a zip).
usage: python install/package_skill.py [--install-claude-code]
  --install-claude-code  also copy the skills to ~/.claude/skills/ (personal skills)
"""
import argparse, shutil, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup  # noqa: E402  (install/setup.py)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--install-claude-code", action="store_true")
    a = ap.parse_args()
    dist = setup.REPO / "dist"
    dist.mkdir(exist_ok=True)
    for s in sorted(p for p in setup.SKILLS_DIR.iterdir() if (p / "SKILL.md").exists()):
        out = dist / f"{s.name}.skill"
        n = setup.package_skill(s, out, setup.SERVER_SRC)
        print(f"{out}  ({n} files, {out.stat().st_size / 1024:.0f} kB)")
        if a.install_claude_code:
            dst = Path.home() / ".claude" / "skills" / s.name
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(s, dst, ignore=shutil.ignore_patterns(*setup.SKIP, "*.pyc"))
            if s.name == "iic-osic-tools":
                for f in setup.SERVER_FILES:
                    shutil.copy2(f, dst / "scripts" / f.name)
            print(f"  installed: {dst}")


if __name__ == "__main__":
    main()
