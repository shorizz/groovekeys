<#
Removes groovekeys: Start menu + Startup entries and %LOCALAPPDATA%\groovekeys
(the private environment and the model). Your settings in %APPDATA%\groovekeys
are kept unless you add -Settings. Python itself is left installed.

    powershell -ExecutionPolicy Bypass -File uninstall.ps1 [-Settings]
#>
param([switch]$Settings)

$App = Join-Path $env:LOCALAPPDATA 'groovekeys'
$Programs = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$run = Join-Path $App 'running.json'
if (Test-Path $run) {
    try {
        $info = Get-Content $run -Raw | ConvertFrom-Json
        $url = $info.url
        $check = if ($info.check) { $info.check } else { $url }
        Invoke-WebRequest -Uri $check -UseBasicParsing -TimeoutSec 2 | Out-Null
        Write-Host "groovekeys is running. Open it ($url), press 'Quit groovekeys', then run this again." -ForegroundColor Yellow
        exit 1
    } catch { }   # not actually running
}
foreach ($lnk in (Join-Path $Programs 'groovekeys.lnk'), (Join-Path $Programs 'Startup\groovekeys.lnk')) {
    if (Test-Path $lnk) { Remove-Item $lnk -Force; Write-Host "removed $lnk" }
}
if (Test-Path $App) { Remove-Item $App -Recurse -Force; Write-Host "removed $App" }
if ($Settings) {
    $cfg = Join-Path $env:APPDATA 'groovekeys'
    if (Test-Path $cfg) { Remove-Item $cfg -Recurse -Force; Write-Host "removed $cfg" }
}
Write-Host "groovekeys is uninstalled."
