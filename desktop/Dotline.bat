@echo off
setlocal
cd /d "%~dp0.."

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "run_dotline.py"
    exit /b 0
)

if exist ".venv\Scripts\python.exe" (
    start "" ".venv\Scripts\python.exe" "run_dotline.py"
    exit /b 0
)

where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "run_dotline.py"
    exit /b 0
)

where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw "run_dotline.py"
    exit /b 0
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 "run_dotline.py"
    exit /b 0
)

python "run_dotline.py"
