<#
.SYNOPSIS
    Download a list of URLs as audio (MP3) with yt-dlp.
    Edit the variables below, then run the script.
#>

# ---- Edit these ----
$Urls = @(
    "https://www.youtube.com/watch?v=NRwARpJ0ntw",
    "https://www.youtube.com/watch?v=V2AfXNJImSo",
    "https://www.youtube.com/watch?v=qweRFd_Cu-0",
    "https://www.youtube.com/watch?v=sEkT_tE0_9s",
    "https://www.youtube.com/watch?v=9HH8S2D20UQ",
    "https://www.youtube.com/watch?v=TZCE6PfaUWA",
    "https://www.youtube.com/watch?v=ZUOCI6iwq_k",
    "https://www.youtube.com/watch?v=TlxfdBevAcI",
    "https://www.youtube.com/watch?v=Mv_gXjo8jDs",
    "https://www.youtube.com/watch?v=rg1CEKM0nd0",
    "https://www.youtube.com/watch?v=evJ6gX1lp2o",
    "https://www.youtube.com/watch?v=S5oBbW56Z-E",
    "https://www.youtube.com/watch?v=pXC3XQX6mlA",
    "https://www.youtube.com/watch?v=XSMyVWMB3rA",
    "https://www.youtube.com/watch?v=w8ysW-C4RPA"
)
$OutputDir = "music"   # relative to project root, or an absolute path
$Format    = "mp3"     # mp3 | m4a | wav | flac
# --------------------

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $root

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }

# --- venv check -----------------------------------------------------------
$ytdlp = Join-Path $root '.venv\Scripts\yt-dlp.exe'
if (-not (Test-Path $ytdlp)) {
    Write-Step 'yt-dlp not found in .venv - installing'
    $venvPython = Join-Path $root '.venv\Scripts\python.exe'
    if (-not (Test-Path $venvPython)) {
        Write-Step 'Creating virtual environment (.venv)'
        python -m venv (Join-Path $root '.venv')
    }
    & $venvPython -m pip install -q yt-dlp
}

# --- output directory -----------------------------------------------------
$outPath = if ([System.IO.Path]::IsPathRooted($OutputDir)) { $OutputDir } else { Join-Path $root $OutputDir }
New-Item -ItemType Directory -Force -Path $outPath | Out-Null

$archiveFile    = Join-Path $outPath '.downloaded.txt'
$outputTemplate = Join-Path $outPath '%(title)s.%(ext)s'

# --- download loop --------------------------------------------------------
$total  = $Urls.Count
$failed = 0

for ($i = 0; $i -lt $Urls.Count; $i++) {
    $url = $Urls[$i].Trim()
    Write-Step "[$($i+1)/$total] $url"

    $ytdlpArgs = @(
        '--extract-audio',
        '--audio-format', $Format,
        '--audio-quality', '0',
        '--output', $outputTemplate,
        '--no-playlist',
        '--download-archive', $archiveFile,
        $url
    )

    & $ytdlp @ytdlpArgs

    if ($LASTEXITCODE -ne 0) {
        Write-Warning "  Failed (exit $LASTEXITCODE) - continuing with next URL"
        $failed++
    }
}

Write-Host ""
Write-Step "Done. $($total - $failed) succeeded, $failed failed."
Write-Host "  Archive: $archiveFile" -ForegroundColor DarkGray
