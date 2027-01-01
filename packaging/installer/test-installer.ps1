<#
Prüft VOCIX-Setup.exe: installieren, darüber installieren, deinstallieren.

    pwsh packaging/installer/test-installer.ps1 -Setup dist/VOCIX-Setup.exe -Version 1.6.0

Gedacht für einen frischen GitHub-Runner oder ein Testkonto. Das Skript legt
Einstellungen in %APPDATA%\VOCIX an und löscht sie wieder. Es bricht deshalb ab,
wenn dort schon etwas liegt oder VOCIX installiert ist.
#>
param(
    [Parameter(Mandatory)] [string] $Setup,
    [Parameter(Mandatory)] [string] $Version
)
$ErrorActionPreference = 'Stop'

$app = Join-Path $env:LOCALAPPDATA 'Programs\VOCIX'
$data = Join-Path $env:APPDATA 'VOCIX'
$entry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{92500733-206C-4134-A803-CF95D60EB29B}_is1'
$startMenu = Join-Path ([Environment]::GetFolderPath('Programs', 'DoNotVerify')) 'VOCIX.lnk'
$desktop = Join-Path ([Environment]::GetFolderPath('Desktop', 'DoNotVerify')) 'VOCIX.lnk'
$autostart = Join-Path ([Environment]::GetFolderPath('Startup', 'DoNotVerify')) 'VOCIX.lnk'

foreach ($path in $app, $data, $entry, $startMenu, $desktop, $autostart) {
    if (Test-Path -LiteralPath $path) { throw "Abbruch, hier gibt es VOCIX schon: $path" }
}

$failed = 0
function Assert-That([bool] $Condition, [string] $Text) {
    if ($Condition) { Write-Host "  ok      $Text" }
    else { Write-Host "  FEHLER  $Text"; $script:failed++ }
}
function Assert-Exists([string[]] $Paths) { foreach ($p in $Paths) { Assert-That (Test-Path -LiteralPath $p) "da:  $p" } }
function Assert-Missing([string[]] $Paths) { foreach ($p in $Paths) { Assert-That (-not (Test-Path -LiteralPath $p)) "weg: $p" } }
function Invoke-Silent([string] $Exe, [string[]] $Options = @()) {
    $arguments = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART') + $Options
    $process = Start-Process -FilePath $Exe -ArgumentList $arguments -PassThru -Wait
    Assert-That ($process.ExitCode -eq 0) "Exitcode 0 von $(Split-Path -Leaf $Exe)"
}

Write-Host 'Erste Installation'
Invoke-Silent (Resolve-Path -LiteralPath $Setup).Path
Assert-Exists "$app\VOCIX.exe", "$app\_internal", $entry, $startMenu
Assert-Missing $desktop, $autostart
Assert-That ((Get-ItemProperty -LiteralPath $entry).DisplayVersion -eq $Version) "Version $Version unter Installierte Apps"
Assert-That ((Get-Item -LiteralPath "$app\VOCIX.exe").VersionInfo.ProductVersion -eq $Version) "Version $Version in VOCIX.exe"
Assert-That ((Get-Item -LiteralPath $Setup).VersionInfo.ProductVersion.Trim() -eq $Version) "Version $Version in VOCIX-Setup.exe"

Write-Host 'Installation über eine vorhandene'
$userFiles = "$app\models\merker", "$app\.env", "$app\vocix.log", "$data\state.json"
$oldFiles = "$app\_internal\alt.dll", "$app\update-old\VOCIX.exe"
foreach ($file in $userFiles + $oldFiles) {
    New-Item -ItemType Directory -Force (Split-Path -Parent $file) | Out-Null
    Set-Content -LiteralPath $file 'Test'
}
Invoke-Silent (Resolve-Path -LiteralPath $Setup).Path '/TASKS=autostart'
Assert-Exists ($userFiles + "$app\VOCIX.exe" + $autostart)
Assert-Missing ($oldFiles + "$app\update-old")

Write-Host 'Noch einmal, ohne Autostart'
Invoke-Silent (Resolve-Path -LiteralPath $Setup).Path '/TASKS=""'
Assert-Exists $userFiles
Assert-Missing $autostart

Write-Host 'Deinstallation'
Set-Content -LiteralPath "$app\_internal\aus-update.dll" 'Test'  # kennt das Protokoll des Installers nicht
Invoke-Silent "$app\unins000.exe"
# Die Deinstallation löscht sich selbst kurz nach ihrem Ende
for ($i = 0; $i -lt 60 -and (Test-Path -LiteralPath "$app\unins000.exe"); $i++) { Start-Sleep -Milliseconds 500 }
Assert-Missing "$app\VOCIX.exe", "$app\_internal", "$app\models", "$app\vocix.log", "$app\unins000.exe", $entry, $startMenu
Assert-Exists "$app\.env", "$data\state.json"
Assert-That (@(Get-ChildItem -LiteralPath $app -Force).Count -eq 1) 'sonst nichts übrig'

Remove-Item -LiteralPath $app, $data -Recurse -Force
if ($failed) { throw "$failed Prüfungen fehlgeschlagen" }
Write-Host 'Alles in Ordnung'
