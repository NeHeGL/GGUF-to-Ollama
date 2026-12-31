# GGUF to Ollama

**Runs on Windows, Linux and macOS.** The release download is for Windows; on Linux and macOS, build from source with `build_linux.sh` or `build_mac.sh`. macOS is untested.

## Easy setup (from the source code)

Download the source (**Code**, then **Download ZIP**) and unzip it. Then:

- **Windows:** double-click `setup.bat`.
- **Linux and macOS:** run `sh setup.sh`.

A small window offers **Start app**, **Build single program**, **Add shortcuts** and **Install / repair**. It installs what is needed, and asks before installing Python or other tools.

Convert any GGUF model into an Ollama model, and re-quantize it to a smaller size if you like — drop a folder on the window, check the details, click **Convert**.

![GGUF to Ollama](app_image.jpg)

## What's New

### v2.0.0

- **Added:** Linux support (tried on Ubuntu) and macOS build files (untested). The download is for Windows.
- **Added:** missing llama.cpp libraries are fetched automatically.
- The Windows build script is now `build_windows.bat` (was `build.bat`).

## What it does

- **Imports GGUF models into Ollama.** Drop a model folder (or a single `.gguf`) on the window. It finds the model, shows
  where it will be saved, and waits for you to click **Convert**.
- **Handles split models.** Models published as several files (`…-00001-of-00003.gguf`) are merged into one file first —
  something `ollama pull` can't do. If a folder holds several quants, you pick which one.
- **Pulls from Hugging Face.** Type `user/repo:quant` (or paste a `hf.co/…` link), click **Look up**, then Convert. It downloads,
  merges, imports, and removes the download afterwards.
- **Copies the chat template and settings** from an installed Ollama model with the same architecture, so the model answers
  properly. You can pick a different model to copy from, or none.
- **Shrinks models (optional).** Choose a smaller bit depth — Q8_0, Q6_K, Q5_K_M, Q4_K_M or Q3_K_M. The window shows the
  current format and size next to the new ones and explains the trade-off. Only smaller sizes are offered; a model can't be
  made bigger or better than it already is.
- **Trusts the file's header, not its name.** The real format is read from the GGUF header (for Hugging Face files, from the
  first few MB of the remote file), and the finished model name gets the correct quant added, e.g. `model_q4_k_m`.

## Requirements

- Windows 10 or 11, or Linux (tried on Ubuntu only). macOS build files are included but untested
- [Ollama](https://ollama.com). If it isn't installed, the app offers to download and install it for you (per-user, no admin rights); if it's installed but not running, the app starts it. On Linux and macOS you install Ollama yourself
- Free disk space of about twice the model's size while converting (about three times if you also shrink it)
- Internet on first use — only to fetch llama.cpp's small command-line tools (once, into
  `%LOCALAPPDATA%\GGUF-to-Ollama\tools`, or `~/.local/share/GGUF-to-Ollama/tools` on Linux) and for Hugging Face pulls
- To run from source: Python 3.9 or newer **with tkinter** ("tcl/tk and IDLE" ticked in the Python installer).
  The prebuilt `GGUF-to-Ollama.exe` needs nothing else.

Models are saved to your Ollama models folder (`OLLAMA_MODELS`, default `%USERPROFILE%\.ollama\models`); the window shows the
exact path and free space before you convert. Gated or private Hugging Face repos need an `HF_TOKEN` environment variable.

## Setup and run

Double-click `setup.bat` (Windows) or run `sh setup.sh` (Linux, macOS), then press **Start app** or **Build single program**.

Or by hand: `python -m venv .venv`, `.venv\Scripts\pip install -r requirements.txt`, `.venv\Scripts\python app.py [folder]`.
Passing a folder (or dropping one on the `.exe`) opens it straight away.

## Linux and macOS

```bash
sh build_linux.sh    # Linux: builds dist/GGUF-to-Ollama
sh build_mac.sh      # macOS
```

Windows, Linux and macOS build files are included, but only Windows has been tested thoroughly. The release download is for
Windows. On Ubuntu, Debian and Mint the script installs the system packages it needs (`sudo` asks for your password).
Install [Ollama](https://ollama.com/download) first. On a Mac, get Python from Homebrew
(`brew install python@3.12 python-tk@3.12`); Intel Macs also need `brew install llama.cpp`.

## Command line

```
python converter.py <folder or .gguf> [name] [--from donor-model]
python converter.py pull user/repo:Q4_K_M [name] [--from donor-model]
```

## Files

| File | Purpose |
|---|---|
| `app.py` | the window |
| `converter.py` | the engine: scan, merge, quantize, import, Hugging Face pull (no UI) |
| `setup.bat` / `setup.sh` | setup menu: install, start, build, shortcuts |
| `build_windows.bat` / `build_linux.sh` / `build_mac.sh` | build the program |
| `make_icon.py` | generates `icon.png` / `icon.ico` |
| `requirements.txt` / `requirements-build.txt` | Python packages (run / build) |

## Notes

- Shrinking a model that is already compressed (say Q8_0 → Q4_K_M) works but loses a little more quality than starting from an
  F16/BF16 file. Specialised quants such as Unsloth's "UD" dynamic quants use a calibration step this tool doesn't have, so a
  plain Q2/Q3 made here will be weaker than theirs.
- Converting raw Hugging Face weights (safetensors) to GGUF is not covered — start from a GGUF.

## License

Licensed under the **GNU General Public License v3.0** (GPL-3.0). Free to use and change; if you share a modified version, you must share its source under the same license. See [LICENSE](LICENSE).

© 2026 Jeff Molofee

## Releases

Releases are made by the GitHub **Release** workflow (`.github/workflows/release.yml`, run from the Actions tab with a version such as `v1.0.0`). It runs `build_windows.bat`, then publishes `GGUF-to-Ollama-vX.Y.Z-windows-x64.zip` holding the program, `README.md`, `LICENSE` and `app_image.jpg`.

## Support

If you find this project useful, you can support my work on [Ko-fi](https://ko-fi.com/nehegl).

[![Support me on Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/nehegl)
