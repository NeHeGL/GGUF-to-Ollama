#!/bin/sh
# build_linux.sh - builds GGUF to Ollama as a single program on Linux: dist/GGUF-to-Ollama
# Needs Python 3.11+ with venv and tkinter. Tested on Ubuntu only; the Windows build is build_windows.bat.
set -e
cd "$(dirname "$0")"
# missing system packages are installed with apt (Ubuntu, Debian, Mint); sudo asks for your password
if command -v apt-get >/dev/null 2>&1; then
    need=""
    "${PYTHON:-python3}" -c "import ensurepip" 2>/dev/null || need="$need python3-venv"
    "${PYTHON:-python3}" -c "import tkinter" 2>/dev/null || need="$need python3-tk"
    command -v objdump >/dev/null 2>&1 || need="$need binutils"
    dpkg -s libgomp1 >/dev/null 2>&1 || need="$need libgomp1"   # llama.cpp's tools use it
    if [ -n "$need" ]; then
        echo "Installing:$need"
        sudo apt-get install -y $need || echo "Could not install. Run: sudo apt update && sudo apt install$need"
    fi
fi
PY=.venv-unix/bin/python
# a half-made environment (no pip) is rebuilt
"$PY" -m pip --version >/dev/null 2>&1 || { rm -rf .venv-unix; "${PYTHON:-python3}" -m venv .venv-unix; }
"$PY" -m pip install --quiet --upgrade pip
"$PY" -m pip install --quiet -r requirements-build.txt
"$PY" -m PyInstaller --noconfirm --clean GGUF-to-Ollama.spec
echo "Built: dist/GGUF-to-Ollama"
