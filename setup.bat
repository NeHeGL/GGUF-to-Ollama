@echo off
rem Sets up GGUF to Ollama: creates the .venv and installs what it needs.
rem   setup.bat          set up to run from source (then double-click run.vbs)
rem   setup.bat build    also install the build tools and make GGUF-to-Ollama.exe
setlocal
cd /d "%~dp0"
echo.
echo  GGUF to Ollama - setup
echo.
set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY where python >nul 2>&1 && set "PY=python"
if not defined PY (
    echo  Python 3.9 or newer was not found. Install it from https://www.python.org/downloads/
    echo  ^(tick "tcl/tk and IDLE" and "Add python.exe to PATH"^), then run this again.
    goto :fail
)
if not exist ".venv\Scripts\python.exe" (
    echo  Creating the virtual environment...
    %PY% -m venv .venv || goto :fail
)
.venv\Scripts\python.exe -c "import tkinter" >nul 2>&1 || (
    echo  This Python has no tkinter. Re-run the Python installer and tick "tcl/tk and IDLE".
    goto :fail
)
echo  Installing requirements...
.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
if /i "%~1"=="build" (
    .venv\Scripts\python.exe -m pip install --quiet -r requirements-build.txt || goto :fail
    set "CI=1"
    call build_windows.bat
) else (
    .venv\Scripts\python.exe -m pip install --quiet -r requirements.txt || goto :fail
)
where ollama >nul 2>&1 || echo  Note: Ollama was not found on PATH. Install it from https://ollama.com before converting.
echo.
echo  Done. Start the app by double-clicking run.vbs
echo.
pause
exit /b 0
:fail
echo.
echo  Setup did not finish.
pause
exit /b 1
