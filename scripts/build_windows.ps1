$ErrorActionPreference = "Stop"

Write-Host "Building Highlander Windows application..."

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    py -3.12 -m venv .venv
}

& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt

& .\.venv\Scripts\python.exe -m py_compile `
    .\app\main_window.py `
    .\agent\coding_engine.py `
    .\agent\gemini_client.py `
    .\agent\file_manager.py `
    .\integrations\vscode_typing.py

& .\.venv\Scripts\python.exe -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --name Highlander `
    --onedir `
    --collect-all PySide6 `
    --collect-all google.genai `
    --collect-all keyring `
    --hidden-import win32timezone `
    .\app\main.py

Write-Host ""
Write-Host "Build complete: .\dist\Highlander\Highlander.exe"
Write-Host "Note: VS Code must be installed separately."
