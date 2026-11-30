<#
  Extraction progress at a glance.
    .\scripts\progress.ps1          one-screen report
    .\scripts\progress.ps1 -Follow  then follow the worker log live (Ctrl+C to stop)
#>
param([switch]$Follow)
$root = Split-Path $PSScriptRoot -Parent
[Console]::OutputEncoding = [Text.Encoding]::UTF8
docker compose --project-directory $root exec -T mcp python -m mathexam progress
if ($Follow) {
    docker compose --project-directory $root logs -f --since 24h mcp |
        Select-String -Pattern 'extracted \[|auto-resume|quota|overloaded|failed|job \d+'
}
