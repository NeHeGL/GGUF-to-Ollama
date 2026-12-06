@echo off
rem Builds GGUF-to-Ollama.exe (one file, no console). Easiest: run "setup.bat build".
cd /d "%~dp0"
.venv\Scripts\python.exe make_icon.py
.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --name GGUF-to-Ollama --icon icon.ico --add-data "icon.ico;." --collect-all tkinterdnd2 app.py
copy /y dist\GGUF-to-Ollama.exe . >nul
