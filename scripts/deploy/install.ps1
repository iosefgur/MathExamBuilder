<#
  MathExamBuilder installer (Windows, Docker Desktop).
  Run from the unzipped package folder:
      powershell -ExecutionPolicy Bypass -File install.ps1
  Options:
      -WebPort 8790        port of the web app (http://localhost:<port>)
      -DbPort 55432        port of PostgreSQL on localhost
      -ProjectName mathexam  Docker Compose project name (use another name for a side-by-side test install)
      -ReplaceData         overwrite an existing database with the package snapshot
      -NoBrowser           don't open the browser at the end
      -NoShortcut          don't create the desktop shortcut
  Re-running is safe: an existing database is kept unless -ReplaceData is given.
#>
param(
    [int]$WebPort = 8790,
    [int]$DbPort = 55432,
    [string]$ProjectName = "mathexam",
    [switch]$ReplaceData,
    [switch]$NoBrowser,
    [switch]$NoShortcut
)
$ErrorActionPreference = 'Continue'  # native tools write warnings to stderr; failures are checked via $LASTEXITCODE
$Pkg = $PSScriptRoot
$App = Join-Path $Pkg 'app'

function Step($m) { Write-Host "`n== $m" -ForegroundColor Cyan }
function Fail($m) { Write-Host "ERROR: $m" -ForegroundColor Red; exit 1 }
function Dc { & docker compose --project-directory $App @args; if ($LASTEXITCODE -ne 0) { Fail "docker compose $($args -join ' ') failed" } }
function DcOut { $o = & docker compose --project-directory $App @args 2>$null; return ($o -join "`n").Trim() }
function Wait-Healthy($svc, $sec) {
    for ($i = 0; $i -lt $sec; $i += 2) {
        if ((DcOut ps $svc --format '{{.Health}}') -eq 'healthy') { return }
        Start-Sleep -Seconds 2
    }
    Fail "$svc did not become healthy in $sec s (docker compose --project-directory `"$App`" logs $svc)"
}
function Test-PortFree($p) { -not (Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue) }

# ------------------------------------------------------------------ checks
Step "Checking Docker"
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Fail "Docker isn't installed. Install Docker Desktop: https://www.docker.com/products/docker-desktop/" }
& docker version --format '{{.Server.Version}}' *> $null
if ($LASTEXITCODE -ne 0) { Fail "Docker isn't running. Start Docker Desktop and run this script again." }
& docker compose version *> $null
if ($LASTEXITCODE -ne 0) { Fail "Docker Compose v2 is missing (update Docker Desktop)." }
if (-not (Test-Path (Join-Path $App 'docker-compose.yml'))) { Fail "Run this script from the unzipped package folder (app\ not found)." }
$manifest = Get-Content (Join-Path $Pkg 'MANIFEST.json') -Raw -Encoding UTF8 | ConvertFrom-Json
Write-Host "Package $($manifest.package) | $($manifest.counts.exercises) exercises"

$running = (& docker ps --filter "label=com.docker.compose.project=$ProjectName" -q) -ne $null
if (-not $running) {
    foreach ($p in @($WebPort, $DbPort)) { if (-not (Test-PortFree $p)) { Fail "Port $p is in use. Pick another: -WebPort / -DbPort" } }
}

# ------------------------------------------------------------------ settings
Step "Writing settings (app\.env)"
$envFile = Join-Path $App '.env'
$lines = Get-Content $envFile -Encoding UTF8
$set = @{ COMPOSE_PROJECT_NAME = $ProjectName; HOST_PROJECT_DIR = $App; POSTGRES_HOST_PORT = $DbPort; WEB_HOST_PORT = $WebPort }
$lines = $lines | ForEach-Object {
    if ($_ -match '^([A-Z_]+)=' -and $set.ContainsKey($Matches[1])) { "$($Matches[1])=$($set[$Matches[1]])" } else { $_ }
}
[IO.File]::WriteAllText($envFile, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))
foreach ($d in 'data\nas_offline', 'data\exports', 'library', '.secrets') { New-Item -ItemType Directory -Force (Join-Path $App $d) | Out-Null }

# ------------------------------------------------------------------ images
$images = Join-Path $Pkg 'images'
$offline = Test-Path (Join-Path $images 'app.tar')
if ($offline) {
    Step "Loading Docker images (offline package)"
    foreach ($t in 'app.tar', 'postgres.tar', 'ollama.tar') {
        Write-Host "docker load $t"
        & docker load -i (Join-Path $images $t) | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail "docker load $t failed" }
    }
    foreach ($svc in 'mcp', 'web') { & docker tag $manifest.app_image "$ProjectName-${svc}:latest" }
} else {
    Step "Building the app image (needs internet; a few minutes the first time)"
    Dc build mcp web
}

# ------------------------------------------------------------------ database
Step "Starting the database"
Dc up -d db
Wait-Healthy db 120
$hasData = (DcOut exec -T db psql -U mathadmin -d math_exams -At -c "SELECT to_regclass('public.exercises') IS NOT NULL") -eq 't'
if ($hasData -and -not $ReplaceData) {
    $n = DcOut exec -T db psql -U mathadmin -d math_exams -At -c "SELECT count(*) FROM exercises"
    Write-Host "Existing database kept ($n exercises). Use -ReplaceData to load the package snapshot instead."
} else {
    Step "Restoring the exercise bank"
    & docker compose --project-directory $App stop mcp web *> $null
    Dc cp (Join-Path $Pkg 'db\mathexam.dump') db:/tmp/mathexam.dump
    & docker compose --project-directory $App exec -T db pg_restore -U mathadmin -d math_exams --clean --if-exists --no-owner /tmp/mathexam.dump
    if ($LASTEXITCODE -ne 0) { Write-Host "pg_restore reported warnings (usually harmless on a fresh database)." -ForegroundColor Yellow }
    & docker compose --project-directory $App exec -T db rm -f /tmp/mathexam.dump *> $null
    $n = DcOut exec -T db psql -U mathadmin -d math_exams -At -c "SELECT count(*) FROM exercises"
    Write-Host "Restored $n exercises."
}

# ------------------------------------------------------------------ embedding model
Step "Embedding model (bge-m3)"
Dc up -d ollama
Wait-Healthy ollama 180
if ((DcOut exec -T ollama ollama list) -notmatch 'bge-m3') {
    $model = Join-Path $images 'ollama-bge-m3.tar'
    if (Test-Path $model) {
        Dc cp $model ollama:/tmp/bge.tar
        Dc exec -T ollama sh -c "mkdir -p /root/.ollama/models && tar xf /tmp/bge.tar -C /root/.ollama/models && rm /tmp/bge.tar"
    } else {
        Write-Host "Downloading bge-m3 (1.2 GB)..."
        Dc exec -T ollama ollama pull bge-m3
    }
}
Write-Host "bge-m3 ready."

# ------------------------------------------------------------------ app
Step "Starting the app"
if ($offline) { Dc up -d --no-build } else { Dc up -d }
& (Join-Path $Pkg 'start.ps1') -NoBrowser:$NoBrowser
if ($LASTEXITCODE -ne 0) { Fail "The app did not start (diagnosis above)." }

if (-not $NoShortcut) {
    try {
        $sh = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'MathExamBuilder.lnk'))
        $sh.TargetPath = Join-Path $Pkg 'Start MathExamBuilder.cmd'
        $sh.WorkingDirectory = $Pkg
        $sh.IconLocation = "$env:SystemRoot\System32\shell32.dll,165"
        $sh.Save()
        Write-Host "Desktop shortcut created: MathExamBuilder"
    } catch { Write-Host "Could not create a desktop shortcut: $($_.Exception.Message)" -ForegroundColor Yellow }
}
Write-Host ""
Write-Host "Daily use: double-click 'Start MathExamBuilder' (desktop shortcut) or 'Stop MathExamBuilder' in $Pkg"
Write-Host "Uninstall: docker compose --project-directory `"$App`" down -v   (deletes the database)"
