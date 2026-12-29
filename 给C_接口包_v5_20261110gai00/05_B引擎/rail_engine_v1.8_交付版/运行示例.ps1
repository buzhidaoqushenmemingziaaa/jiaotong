$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$projectPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $projectPython)) {
    & py -3.13 -m venv (Join-Path $PSScriptRoot '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 is required.' }
    & $projectPython -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Check network and Python environment.' }
}
& $projectPython -X utf8 -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw 'Regression tests failed.' }
foreach ($peak in @('morning','evening')) {
    & $projectPython -X utf8 run_case.py --config data/line14.json --peak $peak --tau 1
    if ($LASTEXITCODE -ne 0) { throw "Case failed: $peak" }
}
Write-Host 'Done. See results/SZ14 and the delivery report.'
