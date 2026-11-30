<#
  docker compose wrapper. It loads the NAS credentials from .secrets/nas_docs_viewer.txt
  into process-only env vars (never printed), then forwards all arguments.
  Usage:  .\scripts\dc.ps1 up -d --build   |   .\scripts\dc.ps1 ps   |   .\scripts\dc.ps1 exec mcp pytest -q
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$credFile = Join-Path $root '.secrets\nas_docs_viewer.txt'

if (Test-Path -LiteralPath $credFile) {
    foreach ($line in Get-Content -LiteralPath $credFile -Encoding UTF8) {
        if ($line -match '^\s*(user|username)\s*[=:]\s*(.+?)\s*$') { $env:NAS_USER = $Matches[2] }
        elseif ($line -match '^\s*(pwd|pass|password)\s*[=:]\s*(.+?)\s*$') { $env:NAS_PASS = $Matches[2] }
    }
    if (-not $env:NAS_USER -or -not $env:NAS_PASS) { throw "nas_docs_viewer.txt must contain 'user=' and 'pwd=' lines" }
    if ($env:NAS_PASS.Contains(',') -or $env:NAS_USER.Contains(',')) {
        throw "NAS user/password contains a comma, which breaks the CIFS mount options. Use a NAS account without commas."
    }
} else {
    Write-Warning "No .secrets\nas_docs_viewer.txt; the NAS volume will not mount."
}

docker compose --project-directory $root @args
exit $LASTEXITCODE
