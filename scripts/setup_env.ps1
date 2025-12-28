# PowerShell setup script: create virtualenv and install requirements
# Run from repository root: .\scripts\setup_env.ps1

if (-not (Test-Path -Path .venv)) {
    python -m venv .venv
    Write-Output "Created virtual environment in .venv"
} else {
    Write-Output ".venv already exists"
}

Write-Output "Note: To activate the venv in this shell, run: .\\.venv\\Scripts\\Activate.ps1"

Write-Output "Upgrading pip and installing requirements..."
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\pip install -r requirements.txt

Write-Output "Setup complete. To activate the venv in your shell, run: .\\.venv\\Scripts\\Activate.ps1"
