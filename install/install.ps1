# One-line installer for IIC-OSIC-TOOLS + the iic-osic-tools MCP server + skills (Windows).
#
#   quick (defaults):  irm https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.ps1 | iex
#   step by step:      & ([scriptblock]::Create((irm https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.ps1))) -Interactive
#   preview:           & ([scriptblock]::Create((irm <url>))) -DryRun
#   other options:     & ([scriptblock]::Create((irm <url>))) -SetupArgs '--pdk','sky130A','--deploy-kits'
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
    [string[]]$SetupArgs = @()
)
$ErrorActionPreference = 'Stop'
$RepoUrl = if ($env:IIC_MCP_REPO) { $env:IIC_MCP_REPO } else { 'https://github.com/AuroralDiffraction/IIC-OSIC-MCP' }
$Ref     = if ($env:IIC_MCP_REF)  { $env:IIC_MCP_REF }  else { 'main' }
$Dest    = if ($env:IIC_MCP_HOME) { $env:IIC_MCP_HOME } else { Join-Path $env:USERPROFILE '.iic-osic-mcp' }
if ($env:IIC_INTERACTIVE -eq '1') { $Interactive = $true }
if ($env:IIC_SETUP_ARGS) { $SetupArgs += ($env:IIC_SETUP_ARGS -split '\s+' | Where-Object { $_ }) }

function Say($m)  { Write-Host "==> $m" -ForegroundColor Cyan }
function Warn($m) { Write-Host "  ! $m" -ForegroundColor Yellow }
function AskYes($q, $default = $true) {
    if (-not $Interactive) { return $default }
    $d = if ($default) { 'Y/n' } else { 'y/N' }
    $a = Read-Host "  ? $q [$d]"
    if (-not $a) { return $default }
    return $a -match '^[Yy]'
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
    Warn 'Python 3.8+ not found.'
    if ($DryRun) { Warn '(dry run) would run: winget install -e --id Python.Python.3.12' }
    elseif ((Get-Command winget -ErrorAction SilentlyContinue) -and (AskYes 'install Python 3.12 with winget?')) {
        winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
        $Py = Find-Python
    }
    if (-not $Py -and -not $DryRun) { Warn 'Install Python 3 from python.org (tick "Add to PATH"), then re-run.'; return }
}
Say "python: $Py"

# --- docker
function Test-Docker { try { docker info --format '{{.ServerVersion}}' *> $null; return $LASTEXITCODE -eq 0 } catch { return $false } }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Warn 'Docker is not installed.'
    if ($DryRun) { Warn '(dry run) would offer: irm https://osic.tools/install.ps1 | iex' }
    elseif (AskYes 'run the official IIC-OSIC-TOOLS prerequisites installer now (WSL2, Docker Desktop, git; may need a reboot)?') {
        Say 'running the official IIC-OSIC-TOOLS installer (it asks before each step)'
        Invoke-Expression (Invoke-RestMethod 'https://osic.tools/install.ps1')
    }
    if (-not $DryRun) { Warn 'After the installation (and reboot, if asked), start Docker Desktop and run this installer again.'; return }
} elseif (-not (Test-Docker)) {
    $dd = 'C:\Program Files\Docker\Docker\Docker Desktop.exe'
    if ((Test-Path $dd) -and -not $DryRun) {
        Say 'starting Docker Desktop ...'
        Start-Process $dd
        for ($i = 0; $i -lt 60 -and -not (Test-Docker); $i++) { Start-Sleep 3 }
    }
    if (-not (Test-Docker) -and -not $DryRun) { Warn 'Docker is installed but not running: start Docker Desktop and re-run.'; return }
}

# --- this repository
$Here = if ($PSScriptRoot) { $PSScriptRoot } else { '' }
if ($Here -and (Test-Path (Join-Path $Here 'setup.py')) -and -not $env:IIC_MCP_FORCE_CLONE) {
    $Src = Split-Path $Here -Parent
    Say "using the local repository $Src"
} else {
    $Src = $Dest
    if (Test-Path (Join-Path $Dest '.git')) {
        Say "updating $Dest"
        git -C $Dest fetch -q --depth 1 origin $Ref; if ($LASTEXITCODE -eq 0) { git -C $Dest checkout -q FETCH_HEAD }
    } elseif (Get-Command git -ErrorAction SilentlyContinue) {
        Say "cloning $RepoUrl ($Ref) into $Dest"
        if (Test-Path $Dest) { Rename-Item $Dest "$Dest.old.$([DateTimeOffset]::Now.ToUnixTimeSeconds())" }
        git clone -q --depth 1 --branch $Ref $RepoUrl $Dest
    } else {
        Say "downloading $RepoUrl ($Ref) into $Dest"
        $zip = Join-Path $env:TEMP 'iic-osic-mcp.zip'; $tmp = Join-Path $env:TEMP 'iic-osic-mcp-src'
        Invoke-WebRequest "$RepoUrl/archive/$Ref.zip" -OutFile $zip -UseBasicParsing
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        Expand-Archive $zip $tmp
        if (Test-Path $Dest) { Rename-Item $Dest "$Dest.old.$([DateTimeOffset]::Now.ToUnixTimeSeconds())" }
        Move-Item (Get-ChildItem $tmp | Select-Object -First 1).FullName $Dest
        Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

if (-not (Test-Path (Join-Path $Src 'install\setup.py'))) {
    Warn "Could not get the repository from $RepoUrl ($Ref). Check the URL and your network, or set"
    Warn '$env:IIC_MCP_REPO / $env:IIC_MCP_REF, or clone it yourself and run install\install.ps1 from the clone.'
    return
}

# --- the rest is the same on every platform
$a = @((Join-Path $Src 'install\setup.py'), '--home', $Dest, '--python', $Py)
if ($Interactive) { $a += '--interactive' }
if ($DryRun) { $a += '--dry-run' }
$a += $SetupArgs
Say 'running setup'
& $Py @a
# no `exit` anywhere: under `irm | iex` it would close the user's PowerShell window
