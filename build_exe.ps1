# Builds the standalone Windows app: dist\AutobattlerHelper.exe (one file, no Python needed),
# plus the two files a release publishes:
#   dist\AutobattlerHelper-windows-x64.exe          a copy under the release's name
#   dist\AutobattlerHelper-windows-x64.exe.sha256   its checksum (the app's updater checks it)

# The build tool goes into a private .venv-build folder here, at the versions pinned in
# requirements-build.txt. The app is not signed (that costs money): Windows SmartScreen may say
# "unknown publisher" the first time (More info > Run anyway).
# Optional: the app also runs fine straight from source via "python -m autobattle".
#
# Run:  powershell -ExecutionPolicy Bypass -File build_exe.ps1

param([switch]$NoShortcuts)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$release = "AutobattlerHelper-windows-x64.exe"

if (-not (Test-Path ".venv-build\Scripts\python.exe")) { python -m venv .venv-build }
$py = Join-Path $root ".venv-build\Scripts\python.exe"
& $py -m pip install --quiet -r requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw "Installing the build tools failed." }
if (-not (Test-Path "assets\app.ico")) { & $py tools\make_icon.py }

$env:PYINSTALLER_CONFIG_DIR = Join-Path $root "build\.pyinstaller-cache"
# The licence and the third-party texts that go inside the app; the build stops when one is missing.
& $py tools\licence_texts.py collect build\licences
if ($LASTEXITCODE -ne 0) { throw "Licence texts are missing." }
& $py -m PyInstaller --noconfirm --clean --windowed --onefile `
    --name AutobattlerHelper `
    --icon assets\app.ico `
    --add-data "assets;assets" `
    --add-data "build/licences;licenses" `
    --add-data "autobattle/example_effects;autobattle/example_effects" `
    --collect-submodules autobattle `
    --collect-submodules workspace_shared `
    run.py
if ($LASTEXITCODE -ne 0) { throw "The build failed." }
& $py tools\licence_texts.py check build\AutobattlerHelper\Analysis-00.toc build\licences
if ($LASTEXITCODE -ne 0) { throw "Licence texts don't cover what was built." }

# The built app must start and pass its own check (no window opens). A windowed program has no
# console, so it writes its answer to a file.
$report = Join-Path $root "dist\self-test.txt"
Remove-Item $report -ErrorAction SilentlyContinue
$test = Start-Process -FilePath "dist\AutobattlerHelper.exe" -ArgumentList "--self-test", "`"$report`"" -Wait -PassThru
if ($test.ExitCode -ne 0) { throw "The built app failed its self-test: $(Get-Content $report -Raw)" }
# A best-order search starts copies of the app. Not part of --self-test: the updater runs that one.
$test = Start-Process -FilePath "dist\AutobattlerHelper.exe" -ArgumentList "--check-helpers", "`"$report`"" -Wait -PassThru
if ($test.ExitCode -ne 0) { throw "The built app can't start its helpers: $(Get-Content $report -Raw)" }

Copy-Item "dist\AutobattlerHelper.exe" "dist\$release" -Force
$hash = (Get-FileHash "dist\$release" -Algorithm SHA256).Hash.ToLower()
Set-Content -Path "dist\$release.sha256" -Value "$hash  $release" -Encoding ascii

