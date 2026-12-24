<p align="center">
  <img src="docs/assets/banner.png" alt="IIC-OSIC-MCP：让 AI 智能体用开源 EDA 端到端地设计芯片" width="100%">
</p>

<p align="center">
  <a href="README.md">English</a> · <b>简体中文</b>
</p>

<p align="center">
  <a href="https://auroraldiffraction.github.io/projects/iic-osic-mcp/page-zh.html"><b>项目主页</b></a> ·
  <a href="#quick-install">快速安装</a> ·
  <a href="#other-ai-tools">接入其他 AI 工具</a> ·
  <a href="#examples">示例</a>
</p>

<p align="center">
  <a href="https://doi.org/10.5281/zenodo.25585879"><img src="https://zenodo.org/badge/DOI/10.5281/zenodo.25585879.svg" alt="DOI 10.5281/zenodo.25585879"></a>
</p>

# IIC-OSIC-MCP

一个 MCP 服务器和一组智能体技能（agent skills），把 AI 助手直接连接到
[IIC-OSIC-TOOLS](https://github.com/iic-jku/IIC-OSIC-TOOLS) 容器（这是由奥地利林茨约翰内斯·开普勒大学（JKU）集成电路与量子计算研究所
制作的现成 Docker 镜像，把开源芯片设计工具和开源 PDK 打包在一起，让整套芯片设计工具链在 Windows、macOS
或 Linux 上从一个容器里运行，自带 VNC 桌面，并把你的设计文件夹挂载进容器）。连接之后，智能体就能用开源工具和
开源 PDK 完成 **智能体驱动的、全流程的模拟、数字和混合信号芯片设计**：

- **PDK：** SkyWater **sky130A**、GlobalFoundries **gf180mcuD**、IHP **ihp-sg13g2** 和
  **ihp-sg13cmos5l**、ICsprout **ics55**（仅数字）、ASAP7（预测性工艺）
- **模拟 / 全定制：** xschem、ngspice、Xyce、Qucs-S、magic、KLayout、netgen、OpenVAF
- **数字：** Icarus Verilog、Verilator、cocotb、Yosys、LibreLane/OpenROAD、OpenSTA

智能体可以确定器件尺寸并仿真电路，编写 RTL 和测试平台，把设计从 RTL 实现到 GDS，完成单元版图并验证
（DRC、LVS、PEX），做后仿真，查看曲线和版图，并撰写结果报告，全部在你自己的容器里进行。任何通过 stdio 支持
[Model Context Protocol](https://modelcontextprotocol.io)（MCP）的 AI 工具都可以使用它。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture-zh-dark.svg">
    <img src="docs/assets/architecture-zh-light.svg" alt="MCP 客户端通过 stdio 调用服务器；本项目编写的工具通过 docker exec 在 IIC-OSIC-TOOLS 容器中运行其他项目开发的开源 EDA 程序，并返回解析后的结果。" width="100%">
  </picture>
</p>

*图中列出了服务器 63 个 MCP 工具中的一部分，以及它们背后的程序。MCP 工具由本项目编写：运行这些程序，检查并解析输出，
并提供分析和自动确定尺寸的功能。EDA 程序和 PDK 是各自项目的成果，由 IIC-OSIC-TOOLS 打包在一个镜像中：见[致谢](#credits)。*

<a id="quick-install"></a>
## 快速安装

一行命令。安装程序会检查 Python 和 Docker（如果没有 Docker，会提供运行 IIC-OSIC-TOOLS 官方的依赖安装程序），
拉取并启动容器，向它找到的受支持 AI 客户端注册 MCP 服务器，打包并安装技能，最后运行自检。

**Linux / macOS**
```bash
curl -fsSL https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.sh | bash -s -- --lang zh
```
**Windows（PowerShell）**
```powershell
$env:IIC_LANG='zh'; irm https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.ps1 | iex
```

以上命令以中文显示安装提示（`--lang zh` / `IIC_LANG=zh`；不指定时按系统语言自动选择）。IIC-OSIC-TOOLS 官方安装程序
（仅在缺少 Docker 时运行）的提示仍为英文。

**分步安装**（会询问镜像版本、设计文件夹、端口、默认 PDK、VNC 密码、要注册的客户端、技能和示例工具包）：
```bash
curl -fsSL https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.sh | bash -s -- --interactive --lang zh
```
```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.ps1))) -Interactive -Lang zh
```

在克隆的仓库里效果相同：`python install/setup.py [--interactive]`。常用选项（放在 `bash -s --` 之后，或在
PowerShell 中通过 `-SetupArgs` 传入）：

| 选项 | 作用 |
|---|---|
| `--dry-run` | 显示每一步，但不做任何改动 |
| `--pdk sky130A` | 容器和服务器的默认 PDK（`IIC_PDK`） |
| `--tag 2026.11` | 固定镜像版本（默认 `latest`） |
| `--designs PATH` | 主机上的设计文件夹（默认 `~/eda/designs`） |
| `--web-port 8080`、`--vnc-port 0` | 更改或关闭 noVNC / VNC 端口 |
| `--client desktop,code,pi,omp,dsh` | 要注册 MCP 服务器的 AI 工具：Claude Desktop、Claude Code、pi、omp（oh-my-pi）、dsh（DeepSeek Harness）；`auto`（默认：已安装的工具）、`all` 或 `none` |
| `--skills-to agents,claude,pi,omp,dsh,codex` | 技能文件夹（见下文）；`auto`（默认：`~/.agents/skills`，已安装时再加上 Claude Code 和 dsh 的文件夹）、`all` 或 `none` |
| `--skills-path DIR` | 另外把技能安装到这个文件夹（可重复） |
| `--dsh-profile web` | 要注册的 dsh 配置档（默认 `web`，没有则用第一个） |
| `--no-container`、`--no-mcp`、`--no-skills` | 跳过某个阶段（例如你已经在运行容器） |
| `--deploy-kits` | 把模拟和数字示例工具包复制进容器 |
| `--engine podman` | 用 Podman 代替 Docker |
| `--print-config` | 输出可直接粘贴的其他 AI 工具 MCP 配置，路径已填好 |
| `--lang zh` / `--lang en` | 安装提示的语言（默认：`IIC_LANG` 环境变量，其次是系统语言） |

安装完成后重启你的 AI 工具，让它启动 MCP 服务器。

系统要求：Docker Desktop / Docker Engine 或 Podman，镜像约需 20 GB 磁盘空间，主机上有 Python 3.8+
（无需额外的包）。

### 浏览器中的桌面（VNC）

容器里还运行着一个带图形界面工具（xschem、KLayout、magic、GTKWave 等）的 Linux 桌面。在浏览器中打开
**http://localhost:80**（或直接 `http://localhost`），即可通过 noVNC 使用它。默认 VNC 密码为 **`abc123`**。
安装程序可以设置你自己的密码（`--vnc-password`，或在分步安装中设置）和其他端口（`--web-port 8080`）；原生 VNC
客户端可以连接 `localhost:5901`。这个密码是给你用的：AI 智能体通过 MCP 服务器工作，永远不需要它。

<a id="other-ai-tools"></a>
## 接入其他 AI 工具

安装程序会自动把服务器注册到 **Claude Desktop**（`claude_desktop_config.json`）、**Claude Code**（`claude mcp add`）、
**pi**（`~/.pi/agent/mcp.json`）、**omp** / oh-my-pi（`~/.omp/agent/mcp.json`）和 **dsh** / DeepSeek Harness
（在 `~/.dsh/profiles/<profile>/cordis.patch.yml` 中添加一条 `@deepseek-ai/dsh-mcp-client` 条目；如果找到 `dsh`
命令行，还会用 `dsh plugin add` 安装该客户端插件）。它会保留这些文件中的其他服务器，并先写一份 `.bak` 备份。
其他 MCP 客户端都只需要同样三项信息：
**command** 是一个 Python 3.8+ 解释器，**args** 是 `iic_osic_mcp.py` 的路径，以及可选的 **env** 环境变量。
先只安装容器和服务器、不注册任何客户端，再输出填好真实路径的配置：

```bash
python install/setup.py --client none          # 容器 + 服务器副本（+ 技能），不修改客户端配置
python install/setup.py --print-config         # 输出下列工具的配置
```

服务器会被复制到 `~/.iic-osic-mcp/server/iic_osic_mcp.py`（Windows：
`%USERPROFILE%\.iic-osic-mcp\server\iic_osic_mcp.py`）。在 Windows 上，请使用真实 `python.exe` 的完整路径
（用 `where python` 查看；不要用 Microsoft Store 的占位程序），路径中使用正斜杠或转义的反斜杠。
如果 AI 工具启动时 PATH 里没有 Docker，把 `IIC_DOCKER` 设为 `docker` 的完整路径即可。

**通用 `mcpServers` JSON**：Cursor（`~/.cursor/mcp.json` 或 `.cursor/mcp.json`）、Windsurf
（`~/.codeium/windsurf/mcp_config.json`）、Gemini CLI（`~/.gemini/settings.json` 或
`.gemini/settings.json`）、Cline、Claude Desktop 以及大多数其他客户端：
```json
{
  "mcpServers": {
    "iic-osic-tools": {
      "command": "python3",
      "args": ["/home/<you>/.iic-osic-mcp/server/iic_osic_mcp.py"],
      "env": { "IIC_PDK": "sky130A" }
    }
  }
}
```

**VS Code**（GitHub Copilot 智能体模式；`.vscode/mcp.json` 或用户级 `mcp.json`）使用带 `type` 的 `servers` 对象：
```json
{
  "servers": {
    "iic-osic-tools": {
      "type": "stdio",
      "command": "python3",
      "args": ["/home/<you>/.iic-osic-mcp/server/iic_osic_mcp.py"],
      "env": { "IIC_PDK": "sky130A" }
    }
  }
}
```

**OpenAI Codex**（CLI、IDE 扩展；`~/.codex/config.toml`）：
```toml
[mcp_servers.iic-osic-tools]
command = "python3"
args = ["/home/<you>/.iic-osic-mcp/server/iic_osic_mcp.py"]

[mcp_servers.iic-osic-tools.env]
IIC_PDK = "sky130A"
```
或者 `codex mcp add iic-osic-tools --env IIC_PDK=sky130A -- python3 ~/.iic-osic-mcp/server/iic_osic_mcp.py`。

**Claude Code**：`claude mcp add --scope user iic-osic-tools -- python3 ~/.iic-osic-mcp/server/iic_osic_mcp.py`，
或者把本仓库作为插件安装（MCP 服务器 + 技能；需要 PATH 中有 `python3`）：
`/plugin marketplace add AuroralDiffraction/IIC-OSIC-MCP`，然后 `/plugin install iic-osic-mcp@iic-osic-mcp`。

其他任何客户端：用上面的命令和参数添加一个 stdio 服务器即可。不借助任何 AI 工具也可以检查连接：
`python ~/.iic-osic-mcp/server/iic_osic_mcp.py --check`。

### 给智能体加上技能
技能是普通的 Markdown 说明加上参考文件和脚本（`skills/<name>/SKILL.md` + `references/`），采用 Agent Skills
文件夹格式：
- 能加载技能文件夹的工具：安装程序会询问要装到哪里（`--skills-to`）：

  | 名称 | 文件夹 | 读取它的工具 |
  |---|---|---|
  | `agents` | `~/.agents/skills` | 共享的 Agent Skills 文件夹：pi、omp、Codex 等智能体 |
  | `claude` | `~/.claude/skills` | Claude Code |
  | `pi` | `~/.pi/agent/skills` | 仅 pi |
  | `omp` | `~/.omp/agent/skills` | 仅 omp |
  | `dsh` | `~/.dsh/skills` | dsh |
  | `codex` | `~/.codex/skills` | 仅 Codex |

  默认是 `agents`，已安装 Claude Code 和 dsh 时再加上 `claude` 和 `dsh`。只有想让技能只出现在 pi 或 omp 中时，才选
  `pi` 或 `omp` 代替 `agents`：它们也会读取 `~/.agents/skills`，两处都装的话每个技能会加载两次。其他文件夹：
  `--skills-path DIR`。
- 支持上传技能的应用（例如 claude.ai / Claude Desktop 的 Settings → Capabilities → Skills）：上传
  `dist/iic-osic-tools.skill`、`dist/iic-osic-sim-daemon.skill`、`dist/iic-osic-analog-flow.skill` 和 `dist/iic-osic-digital-flow.skill`
  （由安装程序或 `python install/package_skill.py` 生成的 zip 文件）。
- 不支持技能的工具：在项目规则或自定义指令（`AGENTS.md`、`.cursor/rules`、`GEMINI.md`、Copilot 指令等）中
  指向 `skills/iic-osic-tools/SKILL.md`，或者粘贴它的前两节。服务器在连接时也会向每个客户端发送简短的使用说明，
  而且工具描述本身就很清楚，所以没有技能也能用，只是对已知的坑了解得少一些。

## 使用

例如可以这样问你的 AI 助手：
- “检查 IIC-OSIC-TOOLS 环境并列出所有 PDK。”
- “用 Verilog 写一个 8 位 SPI 从机，用 cocotb 验证，再用 LibreLane 在 gf180mcuD 上实现，报告面积、时序裕量和
  DRC/LVS 结果。”
- “在 ihp-sg13g2 上仿真一个五管 OTA 的各个工艺角，并画出增益曲线。”
- “在 sky130A 上设计一个套筒式全差分 OTA 并完成到后仿真”，或者“设计一个 UART，在 sky130A 上以 100 MHz 实现”
  （即下面的示例）。

每个项目都放在 `/foss/designs/<project>`（即你的设计文件夹）中，并附有记录复现命令的 README。

## MCP 服务器

**原生 EDA 工具。** “原生”是指智能体把它们作为 MCP 工具直接调用，不必自己编写包装脚本。这些工具由本项目编写，其中大多数以
批处理方式运行容器中的一个或多个开源程序（见[致谢](#credits)），返回解析后的摘要，需要时附带图片。所有工具都接受 `pdk=` 和 `workdir=`；耗时较长的工具接受 `background=true`。

| 工具 | 返回内容 |
|---|---|
| `tool_guide` | 在 100 多个已安装的程序中查找适合当前任务的工具，附经过测试的命令行和已知问题 |
| `pdk_info` | 从已安装的 PDK 读取模型引用语句、器件、标准单元、图层和工艺角 |
| `gmid_lookup` | 基于 PDK 模型的 gm/Id 表格和仿真得到的器件尺寸 |
| `xschem_netlist` / `xschem_export` | SPICE / Verilog / LVS 网表及子电路和提示信息；原理图的 PNG / SVG / PDF |
| `ngspice_run` | 错误、每个 `.meas` 的结果（以及没有输出结果的 `.meas`）、包含全部分析的 raw 文件 |
| `xyce_run` / `veriloga_compile` | 用 Xyce 仿真（对照验证、谐波平衡）；把 Verilog-A 编译为 OSDI |
| `op_report` | 每个晶体管的工作区、电流、gm、gds 和饱和裕量；处于线性区的器件、浮空节点、功耗 |
| `measure_waveform` | 增益、GBW、相位裕度、压摆率、建立时间、频率、抖动、SNDR、THD、积分噪声 |
| `plot_waveforms` | 从 raw / VCD / CSV 绘制信号的 PNG，支持 `db()`、`ph()`、`a-b`，并给出最小 / 最大 / 末值 |
| `magic_drc` / `klayout_drc` / `gdscheck_drc` | 按规则统计的违例及位置；KLayout 使用各 PDK 的签核规则文件（sky130A、gf180mcu、IHP） |
| `klayout_lvs` / `erc_check` | 使用 PDK 的 KLayout 规则做 LVS；浮空栅极、电源短路、错误的衬底连接、过压 |
| `magic_extract` / `netgen_lvs` | LVS、C 或 RC 提取网表；MATCH / MISMATCH、器件和网络数量以及不匹配处的上下文 |
| `parasitic_report` | 每个网络的电容、最大耦合电容、匹配网络对（outp/outn）的对称性及其破坏来源 |
| `kpex_extract` | 第二种寄生提取（2.5D 或场求解器），用于对照 magic 的结果 |
| `gds_diff` / `gds_fill` / `macro_export` | 按图层比较两个版图；密度填充；为 LibreLane 生成模拟模块的 LEF、黑盒模型和 liberty |
| `layout_render` / `layout_info` | 按 PDK 图层颜色渲染的版图 PNG（可筛选图层、放大区域）；单元、尺寸、图层、引脚标签 |
| `verilog_lint` / `sv_lint` / `cdc_check` | 按类型汇总的 Verilator、slang 和 verible 检查结果；每一处跨时钟域路径是否已同步 |
| `verilog_sim` / `cocotb_run` / `vhdl_sim` | PASS/FAIL 结论、失败的检查及其时间；Icarus（RTL 或门级）、Verilator、GHDL、NVC |
| `coverage_report` / `formal_verify` | 从未执行的代码行和分支；断言得到证明，或给出反例 |
| `hdl_convert` / `riscv_run` | 把 SystemVerilog、VHDL、Veryl 转换为 Verilog-2005；在 RISC-V 模拟器上运行 C 程序或生成存储器镜像 |
| `yosys_synth` | 基于 PDK 典型工艺角 liberty 的面积和单元统计 |
| `equiv_check` / `sta_run` | 证明网表与 RTL 等价；多个工艺角下的时序裕量、最高频率和最差路径 |
| `fpga_build` | iCE40 和 ECP5 的比特流、资源占用和最高频率 |
| `librelane_run` / `librelane_report` | 以后台任务运行 RTL 到 GDS；各工艺角时序裕量、slew/cap/fanout、天线、DRC/LVS/XOR、结论和版图渲染 |
| `sparam_report` / `fit_lumped` | 检查并绘制 Touchstone 文件；把 S 参数转换为 SPICE 子电路 |
| `inductance_extract` / `capacitance_extract` | R、L、Q 和互感（FastHenry）；三维电容矩阵（FasterCap） |

其他工作使用 shell 和文件工具：

| 工具 | 用途 |
|---|---|
| `environment` | 容器、镜像版本、当前及已安装的 PDK、工具、核数、显示模式、已有项目 |
| `run_command` | 在容器中运行 bash（登录 shell），可选 `pdk=` 切换 PDK；输出截断为 30 kB |
| `start_job` / `job_status` / `stop_job` | 后台运行长任务（LibreLane、工艺角、蒙特卡洛、后仿真）并记录日志 |
| `write_file` / `read_file` | 写入和读取文本文件（可按行范围读取） |
| `view_image` | 从容器返回 PNG/JPEG/SVG 图像（曲线、版图渲染、LibreLane 的 `final/render`） |
| `launch_gui` / `screenshot` | 在 VNC 桌面或无头 Xvfb 上显示 xschem、KLayout、magic、GTKWave |

通过环境变量配置（`IIC_CONTAINER`、`IIC_PDK`、`IIC_DOCKER`、`IIC_WORKDIR`、`IIC_DISPLAY` 等），详见
[`skills/iic-osic-tools/references/container-and-mcp.md`](skills/iic-osic-tools/references/container-and-mcp.md)。

安全性：在主机上，服务器只会执行 `docker ps`、`docker inspect`，以及对唯一匹配的容器执行 `docker exec`。智能体
永远不需要、也不应该输入 VNC 密码。

## 技能

| 技能 | 内容 |
|---|---|
| [`iic-osic-tools`](skills/iic-osic-tools/SKILL.md) | 通用技能：MCP 工具的用法（原生工具参考）、PDK 选择以及各 PDK 的模型引用方式（在 2026.11 上测试过）、模拟和数字流程要点、LibreLane、混合信号集成、**模拟版图指南**（匹配、共质心、dummy 器件、WPE/LOD、对称布线、保护环、电迁移/IR 压降、天线效应）及评判版图质量的检查清单、故障排查 |
| [`iic-osic-sim-daemon`](skills/iic-osic-sim-daemon/SKILL.md) | 后台批量仿真和自动确定器件尺寸：参数扫描、工艺角、参数范围、搜索方法、结果评判、多个智能体共用、连接失败时的处理 |
| [`iic-osic-analog-flow`](skills/iic-osic-analog-flow/SKILL.md) | **模拟流程示例**：sky130A 上的运放和 OTA，从 gm/Id 尺寸设计到 RC 寄生提取后的验证和 IEEE 报告，附经过调试的工具包脚本（设计、仿真套件、原理图生成、带布线器的版图生成、诊断、报告模板） |
| [`iic-osic-digital-flow`](skills/iic-osic-digital-flow/SKILL.md) | **数字流程示例**：在 sky130A 上用 LibreLane 把 Verilog RTL 实现为通过签核的 GDS，附经过调试的工具包脚本（lint + 自检仿真、门级仿真、配置模板、时序诊断、多工艺角时序收敛、版图渲染、VCD 波形图、报告模板） |

<a id="examples"></a>
## 示例流程

示例技能及其报告工具都作为完整示例收录在仓库中。每个设计都由 AI 智能体走完整个流程，并写成一份 IEEE 格式的报告。

### 后台仿真：智能体工作的同时确定放大器尺寸
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/sim-daemon-zh-dark.svg">
    <img src="docs/assets/sim-daemon-zh-light.svg" alt="仿真管理器的架构。智能体通过 docker exec 和连接程序调用它，连接程序会找到或启动管理器。调度器在槽位和内存允许时启动仿真；尺寸搜索根据结果选择下一组尺寸。每次仿真都是独立进程，并把结果写入磁盘，因此管理器、容器或智能体停止后结果仍然保留。" width="100%">
  </picture>
</p>

智能体把电路、参数范围和指标交给仿真管理器，然后继续其他工作。第一次调用时管理器自动启动。每次仿真都是独立进程，
自己写入结果，因此管理器、容器或智能体会话停止后，已完成的工作仍然保留。

**实际记录：** ihp-sg13g2 工艺的五管 OTA，在 28 个逻辑 CPU 上用 ngspice 仿真。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/sim-daemon-results-zh-dark.svg">
    <img src="docs/assets/sim-daemon-results-zh-light.svg" alt="实际记录。左：45 个工艺角在 26 个槽位中运行，2.8 秒内完成，44 个通过，1 个未满足指标。右：对 240 个设计的尺寸搜索，其中 42 个在全部 4 个工艺角中满足指标。" width="100%">
  </picture>
</p>

- **搜索（右图）：** 240 个设计、960 次仿真，用时 21 秒。42 个设计在给定的全部 4 个工艺角中满足指标。
- **检查（左图）：** 最佳设计在 45 个工艺角中仿真，2.8 秒后返回结果，44 个通过。有一个搜索时没有给出的工艺角未满足电压裕量指标，
  所以找到的设计仍然需要这一步检查。

调用方式、网表、数据和后续结果见 [`docs/examples/sim-daemon`](docs/examples/sim-daemon/README.md)（英文）。

### 数字：UART 控制器，从 RTL 到 GDS

<img src="docs/examples/uart/uart_layout.jpg" align="right" width="230" alt="UART 版图">

一个带 16 位波特率分频器、16 级 FIFO、可配置校验位和停止位的 UART，用 LibreLane 在 sky130A 上以 100 MHz
实现，共七次流程迭代：213.1 × 223.9 µm，2140 个单元，在全部九个签核工艺角下建立时间裕量 +1.149 ns、保持时间
裕量 +0.111 ns，没有转换时间/负载电容/扇出违例，DRC/LVS/XOR/天线检查全部通过，RTL 和布线后门级网表都通过
152/152 项检查。包括逐次时序收敛过程的详细说明：[`docs/examples/uart/`](docs/examples/uart/README.md)；报告：
[`uart_report.pdf`](docs/examples/uart/uart_report.pdf)。

<br clear="right">

### 模拟：从 gm/Id 尺寸设计到后仿真的 OTA

**带共模反馈的套筒式共源共栅全差分 OTA**（27 个器件，sky130A）：每个阶段、背后的 MCP 调用以及设计如何收敛，见
[`docs/examples/telescopic-ota/`](docs/examples/telescopic-ota/README.md)；
报告：[`tele_ota_report.pdf`](docs/examples/telescopic-ota/tele_ota_report.pdf)。

| | 原理图 | RC 寄生提取后 |
|---|---|---|
| 直流增益 A0 | 82.8 dB | 82.9 dB |
| 增益带宽积（每端 2 pF） | 87.0 MHz | 84.9 MHz |
| 相位裕度 | 80.7° | 80.2° |
| 功耗 | 342 µW | 338 µW |
| 失调 σ（200 次蒙特卡洛） | 1.16 mV | 1.18 mV |
| 验证 | 45 个 PVT 工艺角、共模反馈环路增益 | DRC 0、LVS 一致、45 个工艺角、蒙特卡洛 |

**单端折叠式共源共栅运放**（20 个器件，sky130A）：
[`docs/examples/folded-cascode-opamp/`](docs/examples/folded-cascode-opamp/README.md)；
报告：[`fc_opamp_report.pdf`](docs/examples/folded-cascode-opamp/fc_opamp_report.pdf)。
原理图 → RC 提取后：A0 76.1 → 76.1 dB，GBW 49.4 → 48.6 MHz，PM 72.8° → 71.6°，功耗约 390 µW，DRC 0，LVS 一致。

（示例的详细说明和报告为英文。）

## 仓库结构
```
server/iic_osic_mcp.py         MCP 服务器
server/eda_*.py                原生 EDA 工具的容器端（首次使用时复制进容器）
server/tool_catalog.json       已安装程序的目录，供 tool_guide 使用
tests/                         原生工具的实机测试（需要正在运行的容器）
install/                       install.sh、install.ps1（一行安装）、setup.py（快速 / --interactive /
                               --print-config）、package_skill.py、deploy_kit.py
skills/iic-osic-tools/         通用技能（+ 参考：原生工具、容器、PDK、模拟、版图指南、数字、故障排查）
skills/iic-osic-sim-daemon/    后台仿真和自动确定尺寸
skills/iic-osic-analog-flow/   模拟流程示例（工具包、报告模板、参考设计）
skills/iic-osic-digital-flow/  数字流程示例（工具包、报告模板、UART 参考设计）
docs/examples/                 uart/、telescopic-ota/、folded-cascode-opamp/、sim-daemon/：详细说明和报告
docs/assets/                   README 横幅和插图，以及生成它们的脚本
.claude-plugin/                Claude Code 插件和插件市场清单
```

<a id="citation"></a>
## 引用
如果你在工作中使用了本项目，请引用：

```bibtex
@misc{yao_iic_osic_mcp,
  author       = {Yao, Zhiyuan},
  title        = {{IIC-OSIC-MCP}: an {MCP} server and agent skills for {IC} design in {IIC-OSIC-TOOLS}},
  year         = {2026},
  howpublished = {Zenodo},
  note         = {Version 3.2.1},
  doi          = {10.5281/zenodo.25585879},
  url          = {https://doi.org/10.5281/zenodo.25585879}
}
```

请把 `note` 中的版本改为你使用的版本。该 DOI 涵盖所有版本；每个发布版本在
[Zenodo](https://doi.org/10.5281/zenodo.25585879) 上另有自己的 DOI。也请引用 IIC-OSIC-TOOLS 以及你用到的 EDA 程序和 PDK（见[致谢](#credits)）。

<a id="credits"></a>
## 致谢
**本项目**编写了 MCP 服务器及其 63 个工具（`server/`）、仿真管理器和基于下列库的尺寸搜索、安装程序、技能以及示例设计。

**[IIC-OSIC-TOOLS](https://github.com/iic-jku/IIC-OSIC-TOOLS)** 制作了运行这一切的容器镜像，作者是 Harald Pretl、Georg Zachl、
Simon Dorrer 及其他贡献者，来自 JKU 林茨集成电路与量子计算研究所。如果你在工作中使用它，作者希望你引用：
[10.5281/zenodo.14387234](https://doi.org/10.5281/zenodo.14387234)。

**真正完成 EDA 工作的程序**属于各自的项目。MCP 工具运行或导入了以下项目：

| 领域 | 项目 |
|---|---|
| 原理图与仿真 | [xschem](https://github.com/StefanSchippers/xschem)、[ngspice](https://ngspice.sourceforge.io)、[Xyce](https://github.com/Xyce/Xyce)、[OpenVAF-reloaded](https://github.com/arpadbuermen/OpenVAF) |
| 版图与验证 | [magic](https://github.com/rtimothyedwards/magic)、[netgen](https://github.com/rtimothyedwards/netgen)、[KLayout](https://github.com/KLayout/klayout)、[gdscheck](https://github.com/aesc-silicon/gdscheck)、[gdsfill](https://github.com/aesc-silicon/gdsfill)、[KPEX](https://github.com/iic-jku/kpex)、[CVC](https://github.com/d-m-bailey/cvc) |
| HDL 仿真与检查 | [Verilator](https://github.com/verilator/verilator)、[Icarus Verilog](https://github.com/steveicarus/iverilog)、[cocotb](https://github.com/cocotb/cocotb)、[GHDL](https://github.com/ghdl/ghdl)、[NVC](https://github.com/nickg/nvc)、[slang](https://github.com/MikePopoloski/slang)、[Verible](https://github.com/chipsalliance/verible)、[sv2v](https://github.com/zachjs/sv2v)、[Veryl](https://github.com/veryl-lang/veryl)、[OpenCDC](https://github.com/Ayoubbelguellaoui/CDC) |
| 综合、形式验证与实现 | [Yosys](https://github.com/YosysHQ/yosys)（含 [ABC](https://github.com/berkeley-abc/abc) 和 [yosys-slang](https://github.com/povik/yosys-slang)）、[SymbiYosys](https://github.com/YosysHQ/sby)、[LibreLane](https://github.com/librelane/librelane)、[OpenROAD](https://github.com/The-OpenROAD-Project/OpenROAD)、[OpenSTA](https://github.com/parallaxsw/OpenSTA)、[nextpnr](https://github.com/YosysHQ/nextpnr)、[IceStorm](https://github.com/YosysHQ/icestorm)、[Trellis](https://github.com/YosysHQ/prjtrellis) |
| 射频、提取、RISC-V | [scikit-rf](https://github.com/scikit-rf/scikit-rf)、[snp2le](https://github.com/iic-jku/snp2le)、[FastHenry2](https://github.com/ediloren/FastHenry2)、[FasterCap](https://github.com/iic-jku/FasterCap)、[Spike](https://github.com/riscv-software-src/riscv-isa-sim)、[RISC-V GNU toolchain](https://github.com/riscv/riscv-gnu-toolchain) |
| Python 库 | [NumPy](https://github.com/numpy/numpy)、[SciPy](https://github.com/scipy/scipy)、[scikit-learn](https://github.com/scikit-learn/scikit-learn)、[pycma](https://github.com/CMA-ES/pycma)、[Matplotlib](https://github.com/matplotlib/matplotlib) |

镜像中还有更多程序，见 [IIC-OSIC-TOOLS 的 README](https://github.com/iic-jku/IIC-OSIC-TOOLS#3-installed-tools)。PDK 及其模型、单元和
DRC、LVS 规则文件同样是他人的成果，见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。本项目是独立项目，未获得上述任何一方的认可或背书。

## 许可
本仓库采用 MIT 许可（`LICENSE`）。IIC-OSIC-TOOLS 采用 Apache-2.0 许可（JKU 林茨）。本仓库不重新分发它：安装程序会拉取
官方发布的镜像，并可以运行官方安装程序。sky130、gf180mcu 和 IHP 的 PDK 采用 Apache-2.0 许可；ics55 仅限教育和科研
流片；asap7 是预测性工艺。详情（包括镜像内各工具的许可）见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
