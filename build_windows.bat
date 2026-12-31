@echo off
rem build_windows.bat - builds dist\GGUF-to-Ollama.exe (one file, no console window) and copies it next to this script.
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

rem llama.cpp's tools (downloaded on first use) need the Visual C++ runtime. Pack Microsoft's redistributable
rem DLLs into the exe (vcrt\, app-local deployment); the app copies them next to the tools, so nobody has to
rem install the VC++ Redistributable. Needs Visual Studio or its Build Tools with the C++ workload (GitHub's
rem Windows runners have it).
echo Adding the Visual C++ runtime...
if exist vcrt rmdir /s /q vcrt
powershell -NoProfile -Command "$vs = & \"${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe\" -latest -products * -property installationPath; if (-not $vs) { exit 1 }; $v = (Get-Content \"$vs\VC\Auxiliary\Build\Microsoft.VCRedistVersion.default.txt\").Trim(); $r = \"$vs\VC\Redist\MSVC\$v\x64\"; $dlls = @(Get-ChildItem \"$r\Microsoft.VC*.CRT\*.dll\", \"$r\Microsoft.VC*.OpenMP\vcomp140.dll\"); if ($dlls.Count -lt 5) { exit 1 }; New-Item -ItemType Directory vcrt | Out-Null; $dlls | Copy-Item -Destination vcrt; Write-Host \"  $($dlls.Count) DLLs from $r\""
if errorlevel 1 (
    echo The Visual C++ runtime DLLs were not found. Install Visual Studio 2022 or its Build Tools with the
    echo "Desktop development with C++" workload, then build again.
    goto :fail
)

"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed --name GGUF-to-Ollama --icon icon.ico --add-data "icon.ico;." --add-data "vcrt;vcrt" --collect-all tkinterdnd2 app.py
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
