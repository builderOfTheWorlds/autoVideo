<#
.SYNOPSIS
    Download a video (best video + audio) with yt-dlp into the input/ directory.
    Edit the variables below, then run the script.
#>

# ---- Edit these ----
$Url       = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
$OutputDir = "input"   # relative to project root, or an absolute path
# --------------------

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $root

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }

# --- venv check -----------------------------------------------------------
$ytdlp = Join-Path $root '.venv\Scripts\yt-dlp.exe'
if (-not (Test-Path $ytdlp)) {
    Write-Step 'yt-dlp not found in .venv — installing dependencies'
    $venvPython = Join-Path $root '.venv\Scripts\python.exe'
    if (-not (Test-Path $venvPython)) {
        Write-Step 'Creating virtual environment (.venv)'
        python -m venv (Join-Path $root '.venv')
    }
    & $venvPython -m pip install -q yt-dlp
}

# --- output directory -----------------------------------------------------
$outPath = if ([System.IO.Path]::IsPathRooted($OutputDir)) { $OutputDir } `
           else { Join-Path $root $OutputDir }
New-Item -ItemType Directory -Force -Path $outPath | Out-Null

# --- download -------------------------------------------------------------
Write-Step "Downloading video+audio -> $outPath"
& $ytdlp `
    --format "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best" `
    --merge-output-format mp4 `
    --output "$outPath\%(title)s.%(ext)s" `
    --no-playlist `
    $Url

if ($LASTEXITCODE -eq 0) {
    Write-Step 'Download complete.'
} else {
    Write-Error "yt-dlp exited with code $LASTEXITCODE"
}
