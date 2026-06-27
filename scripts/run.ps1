<#
.SYNOPSIS
    Launcher for the autoVideo pipeline.

.DESCRIPTION
    Prepares the environment and runs main.py:
      * ensures the project .venv exists and is used
      * puts the WinGet-installed ffmpeg/ffprobe on PATH for this session
      * (with -Install) installs Python dependencies into the venv
      * downloads the configured Piper voice model if missing
      * forwards any extra arguments to main.py

.PARAMETER Install
    Install/upgrade Python dependencies from requirements.txt before running.

.PARAMETER Story
    Path to a story .txt/.md (defaults to the first file in stories/).

.PARAMETER Name
    Output filename (defaults to a timestamped name).

.PARAMETER LogLevel
    TRACE | DEBUG | INFO | WARN | ERROR (default INFO).

.EXAMPLE
    .\run.ps1 -Install
    .\run.ps1 -Story stories\sample.txt -Name demo.mp4 -LogLevel DEBUG
#>
[CmdletBinding()]
param(
    [switch]$Install,
    [string]$Story,
    [string]$Name,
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
    Write-Step 'Creating virtual environment (.venv)'
    python -m venv (Join-Path $root '.venv')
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

# --- 3. dependencies -----------------------------------------------------
if ($Install) {
    Write-Step 'Installing Python dependencies'
    & $venvPython -m pip install -r (Join-Path $root 'requirements.txt')
}

# --- 3b. Piper binary ----------------------------------------------------
# piper-tts has no Windows wheel on PyPI, so we download the standalone binary.
$piperExe = Join-Path $root '.venv\Scripts\piper.exe'
if ($Install -and -not (Test-Path $piperExe)) {
    Write-Step 'Downloading Piper TTS binary (Windows standalone)'
    $piperZip     = Join-Path $env:TEMP 'piper_windows_amd64.zip'
    $piperExtract = Join-Path $env:TEMP 'piper_extract'
    Invoke-WebRequest -Uri 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip' `
                      -OutFile $piperZip
    Expand-Archive -Path $piperZip -DestinationPath $piperExtract -Force
    Get-ChildItem (Join-Path $piperExtract 'piper') |
        Copy-Item -Destination (Join-Path $root '.venv\Scripts') -Recurse -Force
    Remove-Item $piperZip, $piperExtract -Recurse -Force
    Write-Step 'Piper binary installed'
}

# --- 4. Piper voice model ------------------------------------------------
# Read tts.model from config.yaml (simple line match; falls back to a default).
$configPath = Join-Path $root 'config\config.yaml'
$modelRel = 'voices/en_US-lessac-medium.onnx'
if (Test-Path $configPath) {
    $line = Select-String -Path $configPath -Pattern '^\s*model:\s*(.+?)\s*$' |
            Select-Object -First 1
    if ($line) { $modelRel = $line.Matches[0].Groups[1].Value.Trim() }
}
$modelPath = Join-Path $root ($modelRel -replace '/', '\')
$modelDir = Split-Path -Parent $modelPath

if (-not (Test-Path $modelPath)) {
    Write-Step "Downloading Piper voice model -> $modelRel"
    New-Item -ItemType Directory -Force -Path $modelDir | Out-Null
    # Derive the HuggingFace path from the voice id (e.g. en_US-lessac-medium).
    $voiceId = [System.IO.Path]::GetFileNameWithoutExtension($modelPath)  # en_US-lessac-medium
    $parts = $voiceId -split '-'        # [en_US, lessac, medium]
    if ($parts.Count -ge 3) {
        $lang = $parts[0]; $loc = $lang.Split('_')[0]
        $base = "https://huggingface.co/rhasspy/piper-voices/resolve/main/$loc/$lang/$($parts[1])/$($parts[2])/$voiceId"
        Invoke-WebRequest -Uri "$base.onnx"      -OutFile $modelPath
        Invoke-WebRequest -Uri "$base.onnx.json" -OutFile "$modelPath.json"
        Write-Step 'Voice model downloaded'
    }
    else {
        Write-Warning "Could not parse voice id '$voiceId'. Download the .onnx manually into $modelDir."
    }
}

# --- 5. CUDA DLL path ----------------------------------------------------
# nvidia-cublas-cu12 / nvidia-cudnn-cu12 install DLLs under site-packages\nvidia\*\bin\.
# Windows LoadLibrary won't find them unless those dirs are on PATH.
$nvidiaBinDirs = Get-ChildItem (Join-Path $root '.venv\Lib\site-packages\nvidia') `
                     -Filter 'bin' -Recurse -Directory -ErrorAction SilentlyContinue |
                 Select-Object -ExpandProperty FullName
foreach ($d in $nvidiaBinDirs) { $env:PATH = "$d;$env:PATH" }

# --- 6. run --------------------------------------------------------------
Write-Step 'Starting autoVideo pipeline'
$cliArgs = @('src\main.py', '--log-level', $LogLevel)
if ($Story) { $cliArgs += @('--story', $Story) }
if ($Name)  { $cliArgs += @('--name', $Name) }

& $venvPython @cliArgs
exit $LASTEXITCODE
