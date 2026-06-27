<#
.SYNOPSIS
    Re-mix the audio of a previous autoVideo run without re-processing.
    Edit the variables below, then run the script.
#>

# ---- Edit these ----
$RunDir  = "output\run_20260626_121840"   # path to an existing output/run_<timestamp>/ folder
$Name    = ""                              # output filename; leave empty for remix_<timestamp>.mp4
$LogLevel = "INFO"                         # TRACE | DEBUG | INFO | WARN | ERROR
# --------------------

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Definition)
Set-Location $root

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }

# --- venv check -----------------------------------------------------------
$venvPython = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython)) {
    Write-Error "No .venv found at $root. Run '.\run.ps1 -Install' first."
    exit 1
}

# --- ffmpeg on PATH -------------------------------------------------------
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

# --- CUDA DLL path --------------------------------------------------------
$nvidiaBinDirs = Get-ChildItem (Join-Path $root '.venv\Lib\site-packages\nvidia') `
                     -Filter 'bin' -Recurse -Directory -ErrorAction SilentlyContinue |
                 Select-Object -ExpandProperty FullName
foreach ($d in $nvidiaBinDirs) { $env:PATH = "$d;$env:PATH" }

# --- remix ----------------------------------------------------------------
Write-Step "Remixing: $RunDir"
$cliArgs = @('src\main.py', '--remix', $RunDir, '--log-level', $LogLevel)
if ($Name) { $cliArgs += @('--name', $Name) }

& $venvPython @cliArgs
exit $LASTEXITCODE
