# Creates the Python environment used by `backend/` and `ai-engine/`.
# D25 targets Python 3.11+; the interpreter on PATH must satisfy it.

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root '.venv'
$python = Join-Path $venv 'Scripts\python.exe'

if (-not (Test-Path $python)) {
    python -m venv $venv
}

& $python -m pip install --upgrade pip
& $python -m pip install -e "$root\backend[dev]"
& $python -m pip install -r "$root\ai-engine\requirements.txt"

Write-Host "Environment ready: $python"
