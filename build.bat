@echo off
rem build.bat - builds dist\GGUF-to-Ollama.exe (one file, no console window) and copies it next to this script.
rem Uses Python 3.9 or newer (with tkinter) from the PATH, in its own .venv.
rem The GitHub "Release" workflow runs this same script, then zips the .exe with README.md and app_image.jpg.
setlocal
cd /d "%~dp0"

set "PYBASE=python"
python -c "import tkinter" >nul 2>&1
if errorlevel 1 (
    echo Python with tkinter was not found on the PATH ^(install Python and tick "tcl/tk and IDLE"^).
    goto :fail
)

set "PY=.venv\Scripts\python.exe"
if exist "%PY%" (
    "%PY%" -m pip --version >nul 2>&1
    if errorlevel 1 (
        echo The existing .venv is broken; rebuilding it...
        rmdir /s /q .venv
    )
)
if not exist "%PY%" (
    if exist .venv rmdir /s /q .venv
    echo Creating the virtual environment ^(.venv^)...
    "%PYBASE%" -m venv .venv
    if errorlevel 1 goto :fail
)

echo Installing the build requirements...
"%PY%" -m pip install --quiet --upgrade pip
"%PY%" -m pip install --quiet -r requirements-build.txt
if errorlevel 1 goto :fail

echo Building GGUF-to-Ollama.exe...
"%PY%" make_icon.py
if errorlevel 1 goto :fail
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed --name GGUF-to-Ollama --icon icon.ico --add-data "icon.ico;." --collect-all tkinterdnd2 app.py
if errorlevel 1 goto :fail
copy /y dist\GGUF-to-Ollama.exe . >nul

echo.
echo Done: %cd%\dist\GGUF-to-Ollama.exe
if not defined CI pause
exit /b 0

:fail
echo.
echo Build failed - see the messages above.
if not defined CI pause
exit /b 1
