$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$version = (Select-String -Path "$root\src\app.py" -Pattern '^VERSION = "(.+)"').Matches[0].Groups[1].Value

if (-not (Test-Path "$root\assets\icon.ico")) { py -3.13 "$root\scripts\make_icon.py" }
Remove-Item "$root\dist\LinkSwitch.exe" -ErrorAction SilentlyContinue

py -3.13 -m PyInstaller --noconfirm --clean --onedir --windowed --uac-admin --name LinkSwitch `
  --icon "$root\assets\icon.ico" `
  --add-data "$root\src\ui.html;." `
  --add-data "$root\assets\scidev.png;assets" `
  --paths "$root\src" `
  --exclude-module PyQt5 --exclude-module PyQt6 --exclude-module PySide2 --exclude-module PySide6 `
  --exclude-module qtpy --exclude-module gi --exclude-module cefpython3 --exclude-module cryptography --exclude-module bcrypt `
  --exclude-module tkinter --exclude-module PIL `
  --distpath "$root\dist" --workpath "$root\build" --specpath "$root\build" `
  "$root\src\app.py"
if ($LASTEXITCODE) { throw "PyInstaller failed" }

$makensis = @(
  (Get-Command makensis -ErrorAction SilentlyContinue).Source,
  "${env:ProgramFiles(x86)}\NSIS\makensis.exe",
  "$env:ProgramFiles\NSIS\makensis.exe"
) + (Get-ChildItem "$env:LOCALAPPDATA\electron-builder\Cache" -Recurse -Filter makensis.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty FullName) |
  Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $makensis) { throw "NSIS not found. Install it from https://nsis.sourceforge.io or with: winget install NSIS.NSIS" }

& $makensis /V2 "/DVERSION=$version" "$root\installer\LinkSwitch.nsi"
if ($LASTEXITCODE) { throw "makensis failed" }
Write-Host "Built $root\dist\LinkSwitch-Setup-$version.exe"
