# 在 Windows 上打包免安装版：dist\AnsOPlusBox\AnsOPlusBox.exe
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    py -3 -m venv .venv
    .venv\Scripts\python.exe -m pip install --upgrade pip
    .venv\Scripts\python.exe -m pip install -e .
}

.venv\Scripts\python.exe -m pip install --quiet pyinstaller
.venv\Scripts\pyinstaller.exe --noconfirm --clean --windowed --name AnsOPlusBox --paths . packaging\entry.py
.venv\Scripts\python.exe packaging\fetch_platform_tools.py dist\AnsOPlusBox

Write-Host "完成：dist\AnsOPlusBox\AnsOPlusBox.exe"
