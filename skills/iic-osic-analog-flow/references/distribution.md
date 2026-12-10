# Distribution: repository, installers, packaging

This skill ships in the **IIC-OSIC-MCP** repository together with the generic MCP server, the
generic `iic-osic-tools` skill and the `iic-osic-digital-flow` example skill. The repository is also a Claude Code plugin and its own marketplace.

## Repository layout
```
iic-osic-mcp/                          repo root = plugin root = marketplace root
├── .claude-plugin/plugin.json         name iic-osic-mcp, version, description, licence, keywords
├── .claude-plugin/marketplace.json    one entry: {"name": "iic-osic-mcp", "source": "./"}
├── .mcp.json                          Claude Code: starts ${CLAUDE_PLUGIN_ROOT}/server/iic_osic_mcp.py
├── server/iic_osic_mcp.py             the MCP server (single source of truth)
├── skills/iic-osic-tools/             generic skill (the server is added to its .skill package)
├── skills/iic-osic-analog-flow/       THIS SKILL (SKILL.md, references/, scripts/kit*, assets/, examples/)
├── skills/iic-osic-digital-flow/      example digital flow (LibreLane kit, report template, UART example)
├── install/install.sh, install.ps1    one-line installers (quick, or --interactive / -Interactive)
├── install/setup.py                   cross-platform core: container, MCP registration, skills, kits, check
├── install/package_skill.py           dist/<skill>.skill for each skill; --install-claude-code
├── install/deploy_kit.py              docker cp the kits into the container (_iic_flow_kit[_fd], _iic_digital_kit)
├── docs/examples/                     uart/, telescopic-ota/, folded-cascode-opamp/: walkthroughs + reports
├── docs/assets/                       README banner + make_banner.py
├── .github/workflows/check.yml        compile, JSON, shell/PowerShell syntax, front matter, handshake, dry run
└── README.md, LICENSE (MIT), THIRD_PARTY_NOTICES.md, CHANGELOG.md
```
Plugin rules (Claude Code plugin reference): only `plugin.json` and `marketplace.json` go in
`.claude-plugin/`; components (`skills/`, `.mcp.json`) sit at the plugin root; manifest paths start
with `./`; names are kebab-case and don't start with `claude-`/`anthropic-`; bump `version` for every
release. `claude plugin validate .` is the authoritative check.

## Install paths for users
| client | steps |
|---|---|
| any (recommended) | one-line `install.sh` / `install.ps1`, or `python install/setup.py [--interactive]` from a clone |
| Claude Code (plugin) | `/plugin marketplace add AuroralDiffraction/IIC-OSIC-MCP`, `/plugin install iic-osic-mcp@iic-osic-mcp` |
| claude.ai / Claude Desktop skills | upload `dist/iic-osic-tools.skill`, `dist/iic-osic-analog-flow.skill` and `dist/iic-osic-digital-flow.skill` (Settings → Capabilities → Skills) |
| container kits | `setup.py --deploy-kits` or `python install/deploy_kit.py` (optional: Claude can write the kit itself) |

## Releasing a new version
1. Edit the skills; keep each `SKILL.md` front-matter `name` unchanged.
2. Bump `version` in `.claude-plugin/plugin.json` (and `SERVER_VERSION` if the server changed); add a
   `CHANGELOG.md` entry.
3. `python install/package_skill.py`; attach `dist/*.skill` to a GitHub release.
4. Tag (`git tag v2.0.0 && git push --tags`).
