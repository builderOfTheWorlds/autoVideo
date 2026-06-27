<#
.SYNOPSIS
    Scan the input directory and update the video cache.

.DESCRIPTION
    Runs main.py --scan: probes every video in the configured input dir,
    writes results to .cache/scan_cache.json, and prints a summary table.
    No pipeline stages are executed.

.PARAMETER Config
    Path to a config.yaml (defaults to config.yaml in the project root).

.PARAMETER LogLevel
    TRACE | DEBUG | INFO | WARN | ERROR (default INFO).

.EXAMPLE
    .\scan.ps1
    .\scan.ps1 -LogLevel DEBUG
    .\scan.ps1 -Config config.yaml
#>
[CmdletBinding()]
param(
    [string]$Config,
    [ValidateSet('TRACE', 'DEBUG', 'INFO', 'WARN', 'ERROR')]
    [string]$LogLevel = 'INFO'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Definition)
Set-Location $root

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }

# --- 1. venv -------------------------------------------------------------
$venvPython = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython)) {
    Write-Error "No .venv found at $root. Run '.\run.ps1 -Install' first."
    exit 1
}

# --- 2. ffmpeg on PATH ---------------------------------------------------
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    $pkgRoot = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages'
    $ff = $null
    if (Test-Path $pkgRoot) {
        $ff = Get-ChildItem $pkgRoot -Recurse -Filter ffmpeg.exe -ErrorAction SilentlyContinue |
              Select-Object -First 1
    }
    if ($ff) {
        Write-Step "Adding ffmpeg to PATH for this session: $($ff.DirectoryName)"
        $env:PATH = "$($ff.DirectoryName);$env:PATH"
    }
    else {
        Write-Warning 'ffmpeg not found. Install with: winget install --id Gyan.FFmpeg -e'
    }
}

# --- 3. CUDA DLL path ----------------------------------------------------
$nvidiaBinDirs = Get-ChildItem (Join-Path $root '.venv\Lib\site-packages\nvidia') `
                     -Filter 'bin' -Recurse -Directory -ErrorAction SilentlyContinue |
                 Select-Object -ExpandProperty FullName
foreach ($d in $nvidiaBinDirs) { $env:PATH = "$d;$env:PATH" }

# --- 4. scan -------------------------------------------------------------
Write-Step 'Scanning input directory'
$cliArgs = @('src\main.py', '--scan', '--log-level', $LogLevel)
if ($Config) { $cliArgs += @('--config', $Config) }

& $venvPython @cliArgs
exit $LASTEXITCODE
