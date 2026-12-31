@echo off
rem GGUF to Ollama: setup for Windows. Double-click for the menu, or name what you want: setup.bat app | build | shortcuts
rem It prepares what is needed the first time. The GitHub release is built with: setup.bat build
setlocal
cd /d "%~dp0"
set "DO=%~1"
if defined DO goto :go
echo.
echo   GGUF to Ollama
echo.
echo     1. Start app
echo     2. Build .exe
echo     3. Add to Start menu and desktop
echo.
choice /c 123Q /n /m "  Pick a number, or Q to quit: "
if errorlevel 4 exit /b 0
if errorlevel 3 set "DO=shortcuts" & goto :go
if errorlevel 2 set "DO=build" & goto :go
if errorlevel 1 set "DO=app" & goto :go
:go
call :dispatch %2
set RC=%errorlevel%
rem a double-clicked window must not vanish before the problem can be read
if not "%RC%"=="0" if "%~1"=="" if not defined CI (
    echo.
    echo Something did not work. The messages above say why.
    pause
)
exit /b %RC%

:dispatch
set "DO=%DO:-=_%"
if /i "%DO%"=="app" goto :do_app
if /i "%DO%"=="build" goto :do_build
if /i "%DO%"=="shortcuts" goto :do_shortcuts
echo Use: setup.bat app | build | shortcuts
exit /b 2

:do_app
call :env
if errorlevel 1 (pause & exit /b 1)
start "" ".venv\Scripts\pythonw.exe" app.py
exit /b 0

:do_build
call :build %1
set RC=%errorlevel%
exit /b %RC%

:do_shortcuts
goto :shortcuts

rem ---- Python and the program's packages, in .venv ----
:env
set "PYBASE=python"
python -c "import sys" >nul 2>&1
if not errorlevel 1 goto :have_python
echo Python was not found. It is needed once, to run from the source code.
choice /m "Install Python 3.13 now with winget"
if errorlevel 2 exit /b 1
winget install -e --id Python.Python.3.13 --accept-package-agreements --accept-source-agreements
set "PYBASE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
:have_python
if not exist ".venv\Scripts\python.exe" "%PYBASE%" -m venv .venv
if not exist ".venv\Scripts\python.exe" exit /b 1
echo Checking packages...
".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
if errorlevel 1 exit /b 1
exit /b 0

:shortcuts
if not exist "dist\GGUF-to-Ollama.exe" call :build
if not exist "dist\GGUF-to-Ollama.exe" exit /b 1
set "TARGET=%~dp0dist\GGUF-to-Ollama.exe"
set "ARGS="
powershell -NoProfile -Command "$w = New-Object -ComObject WScript.Shell; $to = if ($env:SETUP_SHORTCUT_DIR) { $env:SETUP_SHORTCUT_DIR } else { $null }; foreach ($p in 'Programs','Desktop') { $f = if ($to) { $to } else { [Environment]::GetFolderPath($p) }; $l = $w.CreateShortcut((Join-Path $f 'GGUF to Ollama.lnk')); $l.TargetPath = $env:TARGET; $l.Arguments = $env:ARGS; $l.WorkingDirectory = (Get-Location).Path; $l.IconLocation = (Join-Path (Get-Location).Path 'icon.ico'); $l.Save() }; 'Shortcuts added: Start menu and desktop'"
if not defined CI pause
exit /b 0

rem ---- build the program ----
:build
setlocal
cd /d "%~dp0"

rem -- Microsoft's C++ build tools supply the runtime DLLs packed with the program; offered when missing --
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
set "VSDIR="
if exist "%VSWHERE%" for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSDIR=%%i"
if not defined VSDIR if not defined CI (
    echo Microsoft's C++ build tools are needed to build the .exe.
    choice /m "Install them now with winget, about 2 GB"
    if not errorlevel 2 winget install -e --id Microsoft.VisualStudio.2022.BuildTools --accept-package-agreements --accept-source-agreements --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
)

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

"%PY%" -m PyInstaller --noconfirm --clean GGUF-to-Ollama.spec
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
exit /b %errorlevel%
