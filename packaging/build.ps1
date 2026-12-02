# Builds the Windows program folder and runs its self-test.
# Usage (PowerShell, from the project folder):  .\packaging\build.ps1
# Result: M:\rob-run-build\dist\RobRunIntelligence\RobRunIntelligence.exe
param([string]$Out = "M:\rob-run-build")

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = "M:\venvs\rob-run-intelligence\Scripts\python.exe"

& $python -m PyInstaller "$root\packaging\rob_run.spec" --noconfirm --distpath "$Out\dist" --workpath "$Out\work"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$exe = "$Out\dist\RobRunIntelligence\RobRunIntelligence.exe"
$report = "$Out\self-test.txt"
$run = Start-Process -FilePath $exe -ArgumentList "--self-test", "`"$report`"" -Wait -PassThru
Get-Content $report
if ($run.ExitCode -ne 0) { throw "The packaged program failed its self-test." }
Write-Host "Built and self-tested: $exe"
