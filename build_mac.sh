#!/bin/sh
# build_mac.sh - builds GGUF to Ollama as a program on macOS. Not tested: the author has no Mac.
# Needs Python from Homebrew: brew install python@3.12 python-tk@3.12
# macOS builds the same way as Linux, so this runs that script: one set of build steps for both.
exec sh "$(dirname "$0")/build_linux.sh"
