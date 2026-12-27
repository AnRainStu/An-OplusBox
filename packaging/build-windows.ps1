# 在 Windows 上打包免安装版：dist\AnsOPlusBox\AnsOPlusBox.exe
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    py -3 -m venv .venv
    .venv\Scripts\python.exe -m pip install --upgrade pip
    .venv\Scripts\python.exe -m pip install -e .
}

.venv\Scripts\python.exe -m pip install --quiet pyinstaller pillow
.venv\Scripts\pyinstaller.exe --noconfirm --clean --windowed --icon packaging\icon.png --name AnsOPlusBox --paths . packaging\entry.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
.venv\Scripts\python.exe packaging\fetch_platform_tools.py dist\AnsOPlusBox
if ($LASTEXITCODE) { exit $LASTEXITCODE }

Write-Host "完成：dist\AnsOPlusBox\AnsOPlusBox.exe"
