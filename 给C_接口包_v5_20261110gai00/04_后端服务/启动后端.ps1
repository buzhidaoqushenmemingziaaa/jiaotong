param([string]$Python = "python", [int]$Port = 8017)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
& $Python -X utf8 api_server.py --port $Port
