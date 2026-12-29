param(
    [string]$Peak = 'morning',
    [int]$Tau = 1,
    [ValidateSet('single', 'rolling')][string]$Mode = 'single'
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$localPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$sharedPython = Join-Path (Split-Path -Parent $PSScriptRoot) '.venv\Scripts\python.exe'
$projectPython = $null
foreach ($candidate in @($localPython, $sharedPython)) {
    if (Test-Path -LiteralPath $candidate) {
        try {
            & $candidate -c 'import pulp, numpy, matplotlib' 2>$null
            if ($LASTEXITCODE -eq 0) { $projectPython = $candidate; break }
        } catch { continue }
    }
}
if (-not $projectPython) {
    if (-not (Test-Path -LiteralPath $localPython)) {
        & py -3.13 -m venv (Join-Path $PSScriptRoot '.venv')
        if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 is required; virtual environment creation failed.' }
    }
    $projectPython = $localPython
    & $projectPython -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Check network access.' }
}
Write-Host "Python: $projectPython"
& $projectPython -X utf8 (Join-Path $PSScriptRoot 'run_case.py') --config (Join-Path $PSScriptRoot 'data\line14.json') --peak $Peak --tau $Tau --mode $Mode
if ($LASTEXITCODE -ne 0) { throw 'Model execution failed. See the error above.' }
