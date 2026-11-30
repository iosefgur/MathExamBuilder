<#
  Check whether the NAS accepts the credentials in .secrets/nas_docs_viewer.txt, from Windows.
  Uses the IP (a separate SMB session from \\MY-NAS), prints only the result, and removes the mapping.
#>
$root = Split-Path $PSScriptRoot -Parent
foreach ($line in Get-Content -LiteralPath (Join-Path $root '.secrets\nas_docs_viewer.txt') -Encoding UTF8) {
    if ($line -match '^\s*(user|username)\s*[=:]\s*(.+?)\s*$') { $u = $Matches[2] }
    elseif ($line -match '^\s*(pwd|pass|password)\s*[=:]\s*(.+?)\s*$') { $p = $Matches[2] }
}
$envFile = Get-Content -LiteralPath (Join-Path $root '.env')
$nasHost = (($envFile | Select-String '^NAS_HOST=(.+)$').Matches[0].Groups[1].Value).Trim()
$share = (($envFile | Select-String '^NAS_SHARE=(.+)$').Matches[0].Groups[1].Value).Trim()
$unc = "\\$nasHost\$share"

foreach ($who in @($u, "MY-NAS\$u")) {
    $out = net use $unc $p /user:$who /persistent:no 2>&1 | Out-String
    if ($LASTEXITCODE -eq 0) {
        $sub = (($envFile | Select-String '^NAS_LIBRARY_SUBPATH=(.+)$').Matches[0].Groups[1].Value).Trim() -replace '/', '\'
        $visible = Test-Path -LiteralPath (Join-Path $unc $sub)
        "LOGIN OK as '<user>' (form: $(if ($who -eq $u) {'plain'} else {'NAS\user'})); library folder visible: $visible"
        net use $unc /delete /y *> $null
        exit 0
    }
    "LOGIN FAILED (form: $(if ($who -eq $u) {'plain'} else {'NAS\user'})): " + (($out -replace [regex]::Escape($p), '***').Trim() -split "`r?`n" | Where-Object { $_ } | Select-Object -First 2) -join ' '
}
exit 1
