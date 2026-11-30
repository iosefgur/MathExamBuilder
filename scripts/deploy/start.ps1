<#
  MathExamBuilder launcher (Windows). Usually started by double-clicking "Start MathExamBuilder.cmd".
      start.ps1              start Docker Desktop if needed, start the app, wait until it answers, open the browser
      start.ps1 -Stop        stop the app (data is kept)
      start.ps1 -Status      show the containers and whether the app answers
      start.ps1 -NoBrowser   don't open the browser
  On failure it prints the container status, the web log and a hint, and exits with code 1.
#>
param([switch]$Stop, [switch]$Status, [switch]$NoBrowser, [int]$TimeoutSec = 180)
$ErrorActionPreference = 'Continue'  # native tools write progress to stderr; failures are checked explicitly
$Pkg = $PSScriptRoot
$App = Join-Path $Pkg 'app'

function Say($m, $c = 'Gray') { Write-Host $m -ForegroundColor $c }
function Dc { & docker compose --project-directory $App @args 2>&1 | ForEach-Object { "$_" } }

if (-not (Test-Path (Join-Path $App 'docker-compose.yml'))) { Say "app\docker-compose.yml not found next to this script." Red; exit 1 }

# Port and project from app\.env
$port = 8790
foreach ($line in Get-Content (Join-Path $App '.env') -Encoding UTF8) {
    if ($line -match '^WEB_HOST_PORT=(\d+)') { $port = [int]$Matches[1] }
}
$url = "http://localhost:$port"
$probe = "http://127.0.0.1:$port/api/meta"   # IPv4 explicitly: the port is published on 127.0.0.1 only

function Test-App {
    try { return (Invoke-WebRequest $probe -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 } catch { return $false }
}

function Show-Diagnosis([string]$upOut = '') {
    Say "`n---- Containers ----" Yellow
    Dc ps -a --format 'table {{.Service}}\t{{.State}}\t{{.Status}}\t{{.Ports}}' | Out-Host
    $log = (Dc logs web --tail 40) -join "`n"
    Say "`n---- web log (last 40 lines) ----" Yellow
    Say $log
    Say "`n---- Hint ----" Yellow
    $states = (Dc ps -a --format '{{.Service}}={{.State}}/{{.Health}}') -join ' '
    if ($log -match 'No module named .?mathexam' -or $log -match "can't open file") {
        Say "The app folder is not visible inside Docker. In Docker Desktop: Settings > Resources > File sharing, add the drive of $Pkg (or switch to the WSL 2 engine), then run Start again."
    } elseif ($states -match 'ollama=\w+/unhealthy' -or $states -match 'ollama=(exited|created)') {
        Say "The search model service (ollama) did not start. Restart Docker Desktop and run Start again; check free memory (about 2 GB needed)."
    } elseif ($states -match 'db=\w+/unhealthy' -or $states -match 'db=(exited|created)') {
        Say "The database did not start. See: docker compose --project-directory `"$App`" logs db"
    } elseif ("$log`n$upOut" -match 'address already in use|port is already allocated|ports are not available') {
        Say "Port $port is taken by another program. Change WEB_HOST_PORT in app\.env (e.g. 8800) and run Start again."
    } elseif ($states -notmatch 'web=running') {
        Say "The web service is not running. The log above shows why; send it to whoever maintains the system."
    } else {
        Say "The containers run but the app does not answer at $url yet. Wait a minute and refresh, or run Start again."
    }
}

# ------------------------------------------------------------------ Docker
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Say "Docker is not installed. Install Docker Desktop: https://www.docker.com/products/docker-desktop/" Red; exit 1
}
& docker version --format '{{.Server.Version}}' *> $null
if ($LASTEXITCODE -ne 0) {
    if ($Stop) { Say "Docker is not running, so the app is already stopped." Green; exit 0 }
    $dd = @("$env:ProgramFiles\Docker\Docker\Docker Desktop.exe", "${env:LOCALAPPDATA}\Docker\Docker Desktop.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $dd) { Say "Docker is not running. Start Docker Desktop and try again." Red; exit 1 }
    Say "Starting Docker Desktop..."
    Start-Process $dd
    $t0 = Get-Date
    do {
        Start-Sleep -Seconds 3
        & docker version --format '{{.Server.Version}}' *> $null
    } while ($LASTEXITCODE -ne 0 -and ((Get-Date) - $t0).TotalSeconds -lt 180)
    if ($LASTEXITCODE -ne 0) { Say "Docker Desktop did not become ready within 3 minutes. Open it, wait until it says 'running', and try again." Red; exit 1 }
    Say "Docker is ready." Green
}

# ------------------------------------------------------------------ actions
if ($Stop) {
    Say "Stopping MathExamBuilder..."
    Dc stop | Out-Null
    Say "Stopped. Your data is kept. Start again with 'Start MathExamBuilder'." Green
    exit 0
}

if ($Status) {
    Dc ps --format 'table {{.Service}}\t{{.State}}\t{{.Status}}' | Out-Host
    if (Test-App) { Say "`nThe app answers at $url" Green; exit 0 }
    Say "`nThe app does not answer at $url" Red; exit 1
}

if (Test-App) {
    Say "MathExamBuilder is already running: $url" Green
} else {
    Say "Starting MathExamBuilder..."
    $up = (Dc up -d) -join "`n"
    $t0 = Get-Date
    $ok = $false
    while (((Get-Date) - $t0).TotalSeconds -lt $TimeoutSec) {
        if (Test-App) { $ok = $true; break }
        Start-Sleep -Seconds 2
        Write-Host -NoNewline "."
    }
    Write-Host ""
    if (-not $ok) {
        Say "MathExamBuilder did not answer at $url within $TimeoutSec s." Red
        if ($up -match 'Error|error') { Say "`n---- docker compose up ----" Yellow; Say $up }
        Show-Diagnosis $up
        exit 1
    }
    Say "MathExamBuilder is running: $url" Green
}
try {
    $meta = (Invoke-WebRequest $probe -UseBasicParsing -TimeoutSec 5).Content | ConvertFrom-Json
    Say "$($meta.total) exercises in the bank."
} catch { }
if (-not $NoBrowser) { Start-Process $url }
exit 0
