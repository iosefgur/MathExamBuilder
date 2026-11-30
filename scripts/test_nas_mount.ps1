<#
  Diagnose the NAS CIFS mount from inside Docker. Tries several SMB option sets and
  reports which ones mount and list the library folder. Credentials are loaded from
  .secrets/nas_docs_viewer.txt into process env only, and never printed.
#>
$ErrorActionPreference = 'Continue'
$root = Split-Path $PSScriptRoot -Parent
foreach ($line in Get-Content -LiteralPath (Join-Path $root '.secrets\nas_docs_viewer.txt') -Encoding UTF8) {
    if ($line -match '^\s*(user|username)\s*[=:]\s*(.+?)\s*$') { $u = $Matches[2] }
    elseif ($line -match '^\s*(pwd|pass|password)\s*[=:]\s*(.+?)\s*$') { $p = $Matches[2] }
}
$envFile = Get-Content -LiteralPath (Join-Path $root '.env')
$nasHost = (($envFile | Select-String '^NAS_HOST=(.+)$').Matches[0].Groups[1].Value).Trim()
$share = (($envFile | Select-String '^NAS_SHARE=(.+)$').Matches[0].Groups[1].Value).Trim()

"user length=$($u.Length), password length=$($p.Length), host=$nasHost, share=$share"
"password has special chars that need care: " + [bool]($p -match '[,=\s"''\\]')

$variants = @(
    'vers=3.1.1', 'vers=3.0', 'vers=2.1', 'vers=2.0',
    'vers=3.0,sec=ntlmssp', 'vers=3.1.1,sec=ntlmssp', 'vers=1.0'
)
foreach ($v in $variants) {
    $name = 'mathexam_nastest'
    docker volume rm -f $name *> $null
    $opts = "addr=$nasHost,username=$u,password=$p,ro,$v,iocharset=utf8,noperm"
    docker volume create --driver local --opt type=cifs --opt "device=//$nasHost/$share" --opt "o=$opts" $name *> $null
    $out = docker run --rm -v "${name}:/mnt/nas:ro" alpine:3.20 sh -c 'ls /mnt/nas | head -5 | wc -l' 2>&1
    $msg = ($out | Out-String).Trim()
    if ($LASTEXITCODE -eq 0) { "OK    $v  (top-level entries visible: $msg)" }
    else {
        $clean = ($msg -replace [regex]::Escape($p), '***' -replace 'password=[^,]*', 'password=***' -replace "`r?`n", ' | ')
        $clean = $clean -replace "Run 'docker run --help' for more information", ''
        "FAIL  $v  -> $clean"
    }
    docker volume rm -f $name *> $null
}
