<#
groovekeys installer for Windows.

    powershell -ExecutionPolicy Bypass -File install.ps1              # install and turn it on
    powershell -ExecutionPolicy Bypass -File install.ps1 -NoLaunch    # install; it starts at next login

Once installed, groovekeys is part of the laptop: it runs from every login on, with
no window, and flashes the keyboard whenever music plays. Uninstalling (uninstall.ps1)
is the off switch.

What it does (all inside your user account, no admin needed):
  1. Finds the official python.org Python 3.12 (signed, so Windows Smart App
     Control allows it), or installs it with winget.
  2. Creates a private Python environment in %LOCALAPPDATA%\groovekeys\venv
     (stopping a running groovekeys first when updating).
  3. Installs groovekeys (from this folder) and its libraries into it.
  4. Gets the Beat This! model (83 MB): copied from .\models if present, else
     downloaded from Hugging Face; checked against its SHA-256 fingerprints.
  5. Adds groovekeys to your Startup folder (runs at login, no window).
  6. Starts it now.
#>
param([switch]$NoLaunch)

$ErrorActionPreference = 'Stop'
$App    = Join-Path $env:LOCALAPPDATA 'groovekeys'
$Venv   = Join-Path $App 'venv'
$Models = Join-Path $App 'models\beat_this'
$Source = $PSScriptRoot
# The model: OpenMIRLab's export of the official final0 weights (takes any length of audio, so a
# short window is fast); the mel filterbank from musetric's export. File = (SHA-256, where from).
$ModelFiles = [ordered]@{
    'mel-filterbank.bin'   = @('1ee975d96f44ccf2c3bfe37825c1c1f0b089f5703c7a12a84b1f0a3bce004533',
                               'https://huggingface.co/musetric/beat-this-onnx/resolve/main')
    'beat_this_final0.onnx' = @('44405c59fe2448e89bada9b2aba865268f510a4e7643cec91023fdf92497981d',
                               'https://huggingface.co/openmirlab/beat-this-onnx/resolve/main')
}

function Step($n, $text) { Write-Host "`n[$n/6] $text" -ForegroundColor Cyan }
function Fail($text) { Write-Host "`n$text" -ForegroundColor Red; exit 1 }

function Find-Python {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'),
        (Join-Path $env:ProgramFiles 'Python312\python.exe')
    )
    foreach ($c in $candidates) { if (Test-Path $c) { return $c } }
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        $exe = & $py.Source -3.12 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $exe -and (Test-Path $exe)) { return $exe }
    }
    return $null
}

function Hash-Ok($path, $sha) {
    (Test-Path $path) -and ((Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -eq $sha)
}

Write-Host "groovekeys installer" -ForegroundColor Yellow
if (-not (Test-Path (Join-Path $Source 'pyproject.toml'))) { Fail "Run this from the groovekeys folder (pyproject.toml not found next to install.ps1)." }

# ---------------------------------------------------------------- 1. Python
Step 1 "Python 3.12 (official, signed)"
$Python = Find-Python
if (-not $Python) {
    Write-Host "  Not found; installing it with winget (this can take a few minutes)..."
    winget install --id Python.Python.3.12 -e --scope user --silent --accept-source-agreements --accept-package-agreements | Out-Null
    $Python = Find-Python
    if (-not $Python) { Fail "Couldn't install Python 3.12. Install it from https://www.python.org/downloads/ and run this again." }
}
$sig = Get-AuthenticodeSignature $Python
if ($sig.Status -ne 'Valid') {
    Write-Host "  Warning: $Python isn't validly signed ($($sig.Status)); Smart App Control may block it." -ForegroundColor Yellow
}
Write-Host "  $Python ($(& $Python --version))"

# ---------------------------------------------------------------- 2. private environment
Step 2 "Private Python environment in $Venv"
New-Item -ItemType Directory -Force $App | Out-Null
$VenvPy = Join-Path $Venv 'Scripts\python.exe'
# updating: stop the running copy first (it puts the light back), or end an old version
if (Test-Path $VenvPy) { & $VenvPy -m groovekeys --quit 2>$null | Out-Null }
$run = Join-Path $App 'running.json'
if (Test-Path $run) {
    try {
        $old = Get-Process -Id ((Get-Content $run -Raw | ConvertFrom-Json).pid) -ErrorAction Stop
        if ($old.ProcessName -like 'python*') { Stop-Process -Id $old.Id -Force; Start-Sleep -Milliseconds 500 }
    } catch { }
}
if (-not (Test-Path $VenvPy)) { & $Python -m venv $Venv; if ($LASTEXITCODE) { Fail "Couldn't create the environment." } }
Write-Host "  ok"

# ---------------------------------------------------------------- 3. groovekeys + libraries
Step 3 "Installing groovekeys and its libraries (numpy, onnxruntime, ...)"
# 'python -m pip', never pip.exe: Smart App Control blocks unsigned launcher .exe files.
# Libraries: exactly the tested versions, each checked against its SHA-256 (requirements.lock.txt,
# made with `uv export --no-dev --no-emit-project`), so a tampered or surprise-updated package is refused.
$Lock = Join-Path $Source 'requirements.lock.txt'
& $VenvPy -m pip install --disable-pip-version-check --quiet --require-hashes -r $Lock
if ($LASTEXITCODE) { Fail "Installing the libraries failed (see the messages above)." }
# groovekeys itself (force: same version number but newer code after an update)
& $VenvPy -m pip install --disable-pip-version-check --quiet --force-reinstall --no-deps $Source
if ($LASTEXITCODE) { Fail "Installing groovekeys failed (see the messages above)." }
Write-Host "  ok"

# ---------------------------------------------------------------- 4. beat model
Step 4 "Beat model (Beat This!, MIT, ~83 MB)"
New-Item -ItemType Directory -Force $Models | Out-Null
$Local = Join-Path $Source 'models\beat_this'
foreach ($f in $ModelFiles.Keys) {
    $dest = Join-Path $Models $f
    $sha, $url = $ModelFiles[$f]
    if (Hash-Ok $dest $sha) { Write-Host "  $f already there"; continue }
    $here = Join-Path $Local $f
    if (Hash-Ok $here $sha) { Copy-Item $here $dest -Force; Write-Host "  $f copied from this folder"; continue }
    Write-Host "  downloading $f ..."
    curl.exe -L --fail --retry 3 -s -S -o $dest "$url/$f"
    if (-not (Hash-Ok $dest $sha)) {
        Remove-Item $dest -ErrorAction SilentlyContinue
        Write-Host "  $f didn't download correctly. Beat following will be off; kick flashes still work." -ForegroundColor Yellow
    }
}

# ---------------------------------------------------------------- 5. shortcuts
Step 5 "Runs at every login (Startup folder, no window)"
& $VenvPy -c "from groovekeys.startup import install_autostart; install_autostart()"
if ($LASTEXITCODE) { Fail "Couldn't add groovekeys to the Startup folder." }
Write-Host "  ok"

# ---------------------------------------------------------------- 6. go
Step 6 "Turning it on"
if ($NoLaunch) {
    Write-Host "  It starts by itself the next time you log in."
} else {
    Start-Process -FilePath (Join-Path $Venv 'Scripts\pythonw.exe') -ArgumentList @('-m', 'groovekeys')
    Write-Host "  groovekeys is on. Play some music: your keyboard follows the beat."
}
Write-Host "  To check on it:  & '$VenvPy' -m groovekeys --status"
Write-Host "  To remove it:    powershell -ExecutionPolicy Bypass -File uninstall.ps1"
