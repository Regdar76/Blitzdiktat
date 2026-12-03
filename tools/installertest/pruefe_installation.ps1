# Copyright (c) 2026 Thorben Meier. MIT License.
#
# Zeigt, was das Blitzdiktat-Setup auf diesem Rechner hinterlassen hat. Liest nur, aendert nichts.
#
#   .\pruefe_installation.ps1                                   nur anzeigen
#   .\pruefe_installation.ps1 -Erwartet installiert             nach dem Setup
#   .\pruefe_installation.ps1 -Erwartet entfernt                nach der Deinstallation (LM Studio war schon vorher da)
#   .\pruefe_installation.ps1 -Erwartet entfernt-samt-lmstudio  nach der Deinstallation (LM Studio kam vom Setup)
#
# Ende mit 1, wenn eine Erwartung nicht erfuellt ist. (Ohne Umlaute: Windows PowerShell 5.1
# liest Skripte ohne BOM nicht als UTF-8.)

param(
    [ValidateSet('', 'installiert', 'entfernt', 'entfernt-samt-lmstudio')]
    [string]$Erwartet = '',
    [string]$Version = '2.2.0'
)

$GemmaBytes = 3427880384
$uninst  = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Blitzdiktat_is1'
$runKey  = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$appData = Join-Path $env:APPDATA 'Blitzdiktat'
$lmExe   = Join-Path $env:LOCALAPPDATA 'Programs\LM Studio\LM Studio.exe'
$lmHome  = Join-Path $env:USERPROFILE '.lmstudio'
$gemma   = Join-Path $lmHome 'models\lmstudio-community\gemma-4-E2B-it-GGUF\gemma-4-E2B-it-Q4_K_M.gguf'
$marker  = Join-Path $appData 'lokale_ki_installiert.json'

$reg     = Get-ItemProperty $uninst -ErrorAction SilentlyContinue
# Aeltere Installation "fuer alle Benutzer" (bis 2.1.x, mit Administratorrechten). Das Setup
# kann sie nicht entfernen; es weist nur darauf hin und behandelt den Lauf als Update.
$alt     = @('HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Blitzdiktat_is1',
             'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Blitzdiktat_is1') |
           ForEach-Object { Get-ItemProperty $_ -ErrorAction SilentlyContinue } | Select-Object -First 1
$appExe  = if ($reg) { Join-Path $reg.InstallLocation 'Blitzdiktat.exe' } else { '' }
$run     = (Get-ItemProperty $runKey -ErrorAction SilentlyContinue).Blitzdiktat
$whisper = Join-Path $appData 'whisper_models\models--Systran--faster-whisper-small'
$links   = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('CommonDesktopDirectory')) |
           Where-Object { $_ } | ForEach-Object { Join-Path $_ 'LM Studio.lnk' } | Where-Object { Test-Path $_ }
$gemmaOk = (Test-Path $gemma) -and ((Get-Item $gemma).Length -eq $GemmaBytes)
$server  = $false
try {
    $tcp = New-Object Net.Sockets.TcpClient
    $server = $tcp.ConnectAsync('127.0.0.1', 1234).Wait(1500) -and $tcp.Connected
    $tcp.Close()
} catch {}

# Name, Ist-Zustand, Anzeige, Soll bei "installiert", Soll bei "entfernt", Soll bei "entfernt-samt-lmstudio"
# Soll: $true = muss da sein, $false = muss weg sein, $null = wird nicht bewertet
$rows = @(
    @('Blitzdiktat eingetragen',        [bool]$reg,                                  "$($reg.DisplayVersion)",              $true,  $false, $false),
    @("Version $Version",               ($reg.DisplayVersion -eq $Version),          "$($reg.DisplayVersion)",              $true,  $null,  $null),
    @('Alte Inst. fuer alle Benutzer',  [bool]$alt,                                  "$($alt.DisplayVersion) $($alt.InstallLocation)", $null, $null, $null),
    @('Blitzdiktat.exe vorhanden',      ($appExe -and (Test-Path $appExe)),          $appExe,                               $true,  $false, $false),
    @('Autostart-Eintrag',              [bool]$run,                                  "$run",                                $null,  $false, $false),
    @('Blitzdiktat laeuft',             [bool](Get-Process Blitzdiktat -ErrorAction SilentlyContinue), '',                  $null,  $false, $false),
    @('Whisper-Modell small',           (Test-Path $whisper),                        $whisper,                              $true,  $null,  $null),
    @('Merkdatei lokale KI',            (Test-Path $marker),                         $(if (Test-Path $marker) { Get-Content $marker -Raw } else { '' }), $true, $null, $null),
    @('LM Studio installiert',          (Test-Path $lmExe),                          $lmExe,                                $true,  $null,  $false),
    @('LM Studio laeuft',               [bool](Get-Process 'LM Studio' -ErrorAction SilentlyContinue), '',                  $null,  $null,  $false),
    @('lms vorhanden',                  (Test-Path (Join-Path $lmHome 'bin\lms.exe')), '',                                  $null,  $null,  $null),
    @('Datenordner .lmstudio',          (Test-Path $lmHome),                         $lmHome,                               $null,  $null,  $null),
    @('Gemma 4 E2B vollstaendig',       $gemmaOk,                                    $gemma,                                $true,  $null,  $null),
    @('Verknuepfung LM Studio (Desktop)', [bool]$links,                              "$links",                              $false, $null,  $false),
    @('Server auf Port 1234',           $server,                                     '',                                    $null,  $null,  $null)
)

$col = @{ 'installiert' = 3; 'entfernt' = 4; 'entfernt-samt-lmstudio' = 5 }[$Erwartet]
$failed = 0
foreach ($r in $rows) {
    $state = if ($r[1]) { 'ja  ' } else { 'nein' }
    $mark = '      '
    if ($col -and $null -ne $r[$col]) {
        if ([bool]$r[1] -eq $r[$col]) { $mark = 'ok    ' } else { $mark = 'FEHLER'; $failed++ }
    }
    $detail = "$($r[2])".Trim()
    if ($detail.Length -gt 90) { $detail = $detail.Substring(0, 90) + '...' }
    '{0} {1} {2,-34} {3}' -f $mark, $state, $r[0], $detail
}
if ($Erwartet) {
    ''
    if ($failed) { "Erwartung '$Erwartet': $failed Abweichung(en)."; exit 1 }
    "Erwartung '$Erwartet': erfuellt."
}
exit 0
