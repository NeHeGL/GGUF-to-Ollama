# -*- mode: python ; coding: utf-8 -*-
# The one build recipe used on Windows, Linux and macOS.
import os
from PyInstaller.utils.hooks import collect_all

datas = [('icon.ico', '.'), ('icon.png', '.')]
if os.path.isdir('vcrt'):   # the Visual C++ runtime, which only build_windows.bat gathers
    datas.append(('vcrt', 'vcrt'))
if os.name != 'nt':   # libgomp goes along for the llama.cpp tools, as the Visual C++ runtime does on Windows
    import glob
    datas += [(lib, 'libs') for lib in glob.glob('/usr/lib/*-linux-gnu/libgomp.so.1')]
dnd_datas, binaries, hiddenimports = collect_all('tkinterdnd2')

a = Analysis(['app.py'], datas=datas + dnd_datas, binaries=binaries, hiddenimports=hiddenimports)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='GGUF-to-Ollama', console=False, icon=['icon.ico'])
