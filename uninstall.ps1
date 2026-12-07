<#
Removes groovekeys, which is the only way to turn it off: stops it (putting your
keyboard light back), removes it from the Startup folder, and deletes
%LOCALAPPDATA%\groovekeys (the private environment, the model and the log).
Your settings in %APPDATA%\groovekeys are kept unless you add -Settings.
Python itself is left installed.

    powershell -ExecutionPolicy Bypass -File uninstall.ps1 [-Settings]
#>
param([switch]$Settings)

$App = Join-Path $env:LOCALAPPDATA 'groovekeys'
$VenvPy = Join-Path $App 'venv\Scripts\python.exe'
$Programs = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'

# 1. stop it nicely (light goes back), then make sure nothing is left running
if (Test-Path $VenvPy) { & $VenvPy -m groovekeys --quit 2>$null | Out-Null; Start-Sleep -Milliseconds 800 }
$run = Join-Path $App 'running.json'
if (Test-Path $run) {
    try {
        $p = Get-Process -Id ((Get-Content $run -Raw | ConvertFrom-Json).pid) -ErrorAction Stop
        if ($p.ProcessName -like 'python*') { Stop-Process -Id $p.Id -Force; Start-Sleep -Milliseconds 500 }
    } catch { }
}
Write-Host "stopped groovekeys"

# 2. no more starting at login (also the Start menu entry older versions had)
foreach ($lnk in (Join-Path $Programs 'Startup\groovekeys.lnk'), (Join-Path $Programs 'groovekeys.lnk')) {
    if (Test-Path $lnk) { Remove-Item $lnk -Force; Write-Host "removed $lnk" }
}

# 3. files
if (Test-Path $App) { Remove-Item $App -Recurse -Force; Write-Host "removed $App" }
if ($Settings) {
    $cfg = Join-Path $env:APPDATA 'groovekeys'
    if (Test-Path $cfg) { Remove-Item $cfg -Recurse -Force; Write-Host "removed $cfg" }
}
Write-Host "groovekeys is uninstalled."
