# One-line installer for IIC-OSIC-TOOLS + the iic-osic-tools MCP server + skills (Windows).
#
#   quick (defaults):  irm https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.ps1 | iex
#   step by step:      & ([scriptblock]::Create((irm https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.ps1))) -Interactive
#   preview:           & ([scriptblock]::Create((irm <url>))) -DryRun
#   other options:     & ([scriptblock]::Create((irm <url>))) -SetupArgs '--pdk','sky130A','--deploy-kits'
#   Chinese messages:  & ([scriptblock]::Create((irm <url>))) -Lang zh      (or $env:IIC_LANG='zh' before | iex)
#   (with `| iex`, set $env:IIC_INTERACTIVE=1 or $env:IIC_SETUP_ARGS='--pdk sky130A' first)
#
# What it does
#   1. finds Python 3.8+ (offers winget install of Python 3.12 if missing)
#   2. checks Docker; if missing, offers to run the official IIC-OSIC-TOOLS prerequisites installer
#      (irm https://osic.tools/install.ps1 | iex: WSL2, Docker Desktop or Podman, git; asks at each step)
#   3. clones or downloads this repository into %USERPROFILE%\.iic-osic-mcp
#   4. runs install\setup.py: pulls and starts the container, registers the MCP server with Claude
#      Desktop / Claude Code, packages and installs the skills, runs a self-check
param(
    [switch]$Interactive,
    [switch]$DryRun,
    [string]$Lang = '',
    [string[]]$SetupArgs = @()
)
$ErrorActionPreference = 'Stop'
$RepoUrl = if ($env:IIC_MCP_REPO) { $env:IIC_MCP_REPO } else { 'https://github.com/AuroralDiffraction/IIC-OSIC-MCP' }
$Ref     = if ($env:IIC_MCP_REF)  { $env:IIC_MCP_REF }  else { 'main' }
$Dest    = if ($env:IIC_MCP_HOME) { $env:IIC_MCP_HOME } else { Join-Path $env:USERPROFILE '.iic-osic-mcp' }
if ($env:IIC_INTERACTIVE -eq '1') { $Interactive = $true }
if ($env:IIC_SETUP_ARGS) { $SetupArgs += ($env:IIC_SETUP_ARGS -split '\s+' | Where-Object { $_ }) }

# Message language: -Lang, then $env:IIC_LANG, then the Windows display language (setup.py: same rule).
if (-not $Lang) { $Lang = $env:IIC_LANG }
if (-not $Lang) { try { if ((Get-UICulture).Name -like 'zh*') { $Lang = 'zh' } } catch {} }
$Lang = if ($Lang -like 'zh*') { 'zh' } else { 'en' }
$env:IIC_LANG = $Lang
# Chinese texts are stored as \uXXXX escapes so that this file stays pure ASCII: Windows PowerShell 5.1
# reads a script file without a BOM in the system code page, which would garble them. The template is
# decoded first and values (paths, URLs) are filled in afterwards with -f, so backslashes in them are safe.
function T([string]$en, [string]$zh, [object[]]$v = @()) {
    $f = if ($Lang -eq 'zh') { [regex]::Unescape($zh) } else { $en }
    if ($v.Count) { return ($f -f $v) } else { return $f }
}
function Say($m)  { Write-Host "==> $m" -ForegroundColor Cyan }
function Warn($m) { Write-Host "  ! $m" -ForegroundColor Yellow }
function AskYes($q, $default = $true) {
    if (-not $Interactive) { return $default }
    $d = if ($default) { 'Y/n' } else { 'y/N' }
    $a = Read-Host "  ? $q [$d]"
    if (-not $a) { return $default }
    return ($a -match '^[Yy]') -or ($a.StartsWith([regex]::Unescape('\u662f')))
}

# --- python (avoid the Microsoft Store stub, which Claude cannot start)
function Find-Python {
    # The probe must not contain double quotes: Windows PowerShell 5.1 (powershell.exe, which
    # `irm | iex` runs in) mangles embedded quotes in arguments to native programs, which broke an
    # earlier version of this check on every Python. It also must not stop on stderr output.
    $probe = 'import sys; print(sys.executable) if sys.version_info >= (3, 8) else None'
    $cands = @(
        @{ Exe = 'py';      Pre = @('-3') },
        @{ Exe = 'python';  Pre = @() },
        @{ Exe = 'python3'; Pre = @() }
    )
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        foreach ($c in $cands) {
            if (-not (Get-Command $c.Exe -ErrorAction SilentlyContinue)) { continue }
            $argv = $c.Pre + @('-c', $probe)
            try { $out = & $c.Exe @argv 2>$null } catch { continue }
            if ($LASTEXITCODE -ne 0 -or -not $out) { continue }
            $exe = ("$out" -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 1).Trim()
            # Running the probe proves it is a real interpreter; the Microsoft Store *stub* never
            # gets here (it prints nothing). A Store-installed Python (WindowsApps alias) is fine.
            if ($exe) { return $exe }
        }
    } finally { $ErrorActionPreference = $old }
    return $null
}
$Py = Find-Python
if (-not $Py) {
    Warn (T 'Python 3.8+ not found.' '\u672a\u627e\u5230 Python 3.8+\u3002')
    if ($DryRun) { Warn (T '(dry run) would run: winget install -e --id Python.Python.3.12' '\uff08\u6f14\u7ec3\uff09\u5c06\u8fd0\u884c\uff1awinget install -e --id Python.Python.3.12') }
    elseif ((Get-Command winget -ErrorAction SilentlyContinue) -and (AskYes (T 'install Python 3.12 with winget?' '\u7528 winget \u5b89\u88c5 Python 3.12\uff1f'))) {
        winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
        $Py = Find-Python
    }
    if (-not $Py -and -not $DryRun) { Warn (T 'Install Python 3 from python.org (tick "Add to PATH"), then re-run.' '\u8bf7\u4ece python.org \u5b89\u88c5 Python 3\uff08\u52fe\u9009 \u201cAdd to PATH\u201d\uff09\uff0c\u7136\u540e\u91cd\u65b0\u8fd0\u884c\u3002'); return }
}
Say (T 'python: {0}' 'Python\uff1a{0}' @($Py))

# --- docker
# Continue: under Stop, Windows PowerShell 5.1 turns a mere warning on stderr into an exception
function Test-Docker { $ErrorActionPreference = 'Continue'; try { docker info --format '{{.ServerVersion}}' *> $null; return $LASTEXITCODE -eq 0 } catch { return $false } }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Warn (T 'Docker is not installed.' 'Docker \u672a\u5b89\u88c5\u3002')
    if ($DryRun) { Warn (T '(dry run) would offer: irm https://osic.tools/install.ps1 | iex' '\uff08\u6f14\u7ec3\uff09\u5c06\u63d0\u4f9b\u8fd0\u884c\uff1airm https://osic.tools/install.ps1 | iex') }
    elseif (AskYes (T 'run the official IIC-OSIC-TOOLS prerequisites installer now (WSL2, Docker Desktop, git; may need a reboot)?' '\u73b0\u5728\u8fd0\u884c IIC-OSIC-TOOLS \u5b98\u65b9\u7684\u524d\u7f6e\u6761\u4ef6\u5b89\u88c5\u7a0b\u5e8f\uff08WSL2\u3001Docker Desktop\u3001git\uff1b\u53ef\u80fd\u9700\u8981\u91cd\u542f\uff09\uff1f')) {
        Say (T 'running the official IIC-OSIC-TOOLS installer (it asks before each step)' '\u6b63\u5728\u8fd0\u884c IIC-OSIC-TOOLS \u5b98\u65b9\u5b89\u88c5\u7a0b\u5e8f\uff08\u6bcf\u4e00\u6b65\u90fd\u4f1a\u5148\u5f81\u6c42\u540c\u610f\uff0c\u63d0\u793a\u4e3a\u82f1\u6587\uff09')
        Invoke-Expression (Invoke-RestMethod 'https://osic.tools/install.ps1')
    }
    if (-not $DryRun) { Warn (T 'After the installation (and reboot, if asked), start Docker Desktop and run this installer again.' '\u5b89\u88c5\u5b8c\u6210\u540e\uff08\u5982\u679c\u63d0\u793a\u91cd\u542f\uff0c\u8bf7\u5148\u91cd\u542f\uff09\uff0c\u542f\u52a8 Docker Desktop\uff0c\u518d\u91cd\u65b0\u8fd0\u884c\u672c\u5b89\u88c5\u7a0b\u5e8f\u3002'); return }
} elseif (-not (Test-Docker)) {
    $dd = 'C:\Program Files\Docker\Docker\Docker Desktop.exe'
    if ((Test-Path $dd) -and -not $DryRun) {
        Say (T 'starting Docker Desktop ...' '\u6b63\u5728\u542f\u52a8 Docker Desktop \u2026\u2026')
        Start-Process $dd
        for ($i = 0; $i -lt 60 -and -not (Test-Docker); $i++) { Start-Sleep 3 }
    }
    if (-not (Test-Docker) -and -not $DryRun) { Warn (T 'Docker is installed but not running: start Docker Desktop and re-run.' 'Docker \u5df2\u5b89\u88c5\uff0c\u4f46\u6ca1\u6709\u8fd0\u884c\uff1a\u8bf7\u542f\u52a8 Docker Desktop\uff0c\u7136\u540e\u91cd\u65b0\u8fd0\u884c\u3002'); return }
}

# --- this repository
$Here = if ($PSScriptRoot) { $PSScriptRoot } else { '' }
if ($Here -and (Test-Path (Join-Path $Here 'setup.py')) -and -not $env:IIC_MCP_FORCE_CLONE) {
    $Src = Split-Path $Here -Parent
    Say (T 'using the local repository {0}' '\u4f7f\u7528\u672c\u5730\u4ed3\u5e93 {0}' @($Src))
} else {
    # a dry run works on a temporary copy and leaves $Dest alone
    $Src = if ($DryRun) { Join-Path $env:TEMP "iic-osic-mcp-preview-$PID" } else { $Dest }
    if (Test-Path (Join-Path $Src '.git')) {
        Say (T 'updating {0}' '\u6b63\u5728\u66f4\u65b0 {0}' @($Src))
        if (git -C $Src status --porcelain) {   # e.g. setup.py of another clone copied its server here
            Warn (T 'local changes in {0} are kept in git stash' '{0} \u4e2d\u7684\u672c\u5730\u4fee\u6539\u5df2\u4fdd\u5b58\u5230 git stash' @($Src))
            git -C $Src -c user.name=iic-osic-mcp -c user.email=installer@localhost stash push -q -u
        }
        git -C $Src fetch -q --depth 1 origin $Ref; if ($LASTEXITCODE -eq 0) { git -C $Src checkout -q FETCH_HEAD }
        if ($LASTEXITCODE -ne 0) { Warn (T 'update failed, using the existing copy' '\u66f4\u65b0\u5931\u8d25\uff0c\u4f7f\u7528\u73b0\u6709\u526f\u672c') }
    } elseif (Get-Command git -ErrorAction SilentlyContinue) {
        Say (T 'cloning {0} ({1}) into {2}' '\u6b63\u5728\u628a {0}\uff08{1}\uff09\u514b\u9686\u5230 {2}' @($RepoUrl, $Ref, $Src))
        if (Test-Path $Src) { Rename-Item $Src "$Src.old.$([DateTimeOffset]::Now.ToUnixTimeSeconds())" }
        git clone -q --depth 1 --branch $Ref $RepoUrl $Src
    } else {
        Say (T 'downloading {0} ({1}) into {2}' '\u6b63\u5728\u628a {0}\uff08{1}\uff09\u4e0b\u8f7d\u5230 {2}' @($RepoUrl, $Ref, $Src))
        $zip = Join-Path $env:TEMP 'iic-osic-mcp.zip'; $tmp = Join-Path $env:TEMP 'iic-osic-mcp-src'
        Invoke-WebRequest "$RepoUrl/archive/$Ref.zip" -OutFile $zip -UseBasicParsing
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        Expand-Archive $zip $tmp
        if (Test-Path $Src) { Rename-Item $Src "$Src.old.$([DateTimeOffset]::Now.ToUnixTimeSeconds())" }
        Move-Item (Get-ChildItem $tmp | Select-Object -First 1).FullName $Src
        Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

if (-not (Test-Path (Join-Path $Src 'install\setup.py'))) {
    Warn (T 'Could not get the repository from {0} ({1}). Check the URL and your network, or set' '\u65e0\u6cd5\u4ece {0}\uff08{1}\uff09\u83b7\u53d6\u4ed3\u5e93\u3002\u8bf7\u68c0\u67e5\u7f51\u5740\u548c\u7f51\u7edc\uff0c\u6216\u8005\u8bbe\u7f6e' @($RepoUrl, $Ref))
    Warn (T '$env:IIC_MCP_REPO / $env:IIC_MCP_REF, or clone it yourself and run install\install.ps1 from the clone.' '$env:IIC_MCP_REPO / $env:IIC_MCP_REF\uff0c\u6216\u8005\u81ea\u5df1\u514b\u9686\u540e\u5728\u514b\u9686\u76ee\u5f55\u4e2d\u8fd0\u884c install\\install.ps1\u3002')
    return
}

# --- the rest is the same on every platform
$a = @((Join-Path $Src 'install\setup.py'), '--home', $Dest, '--python', $Py)
if ($Interactive) { $a += '--interactive' }
# the language reaches setup.py through $env:IIC_LANG (set above), so no --lang is passed
if ($DryRun) { $a += '--dry-run' }
$a += $SetupArgs
Say (T 'running setup' '\u6b63\u5728\u8fd0\u884c\u5b89\u88c5\u7a0b\u5e8f')
& $Py @a
# no `exit` anywhere: under `irm | iex` it would close the user's PowerShell window
