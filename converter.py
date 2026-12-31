"""GGUF -> Ollama: the conversion engine (no UI).

Finds GGUF models in a folder (single files or split shards), merges split ones into one file with llama.cpp's
llama-gguf-split, borrows the chat template / settings from an already-installed Ollama model of the same
architecture, and runs `ollama create`.  Can also be used from a command line:

    python converter.py <gguf folder or file> [name[:tag]] [--from donor-model]
"""
from __future__ import annotations

import contextlib
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import threading
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"
EXE = ".exe" if WINDOWS else ""
if WINDOWS:
    DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home()))
elif MAC:
    DATA_DIR = Path.home() / "Library" / "Application Support"
else:
    DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
TOOLS_DIR = DATA_DIR / "GGUF-to-Ollama" / "tools"
SHARD = re.compile(r"^(?P<prefix>.*)-(?P<n>\d{5})-of-(?P<total>\d{5})\.gguf$", re.I)
QUANT = re.compile(r"((?:UD-)?(?:I?Q\d(?:_[A-Z0-9]+)*|BF16|F16|F32))", re.I)
SPIN = re.compile(r"[⠀-⣿]")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

Progress = Callable[[float, str], None]


class Cancelled(Exception):
    pass


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW, **kw)


# ---- GGUF files ----------------------------------------------------------------------------------------------

_FMT = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}


def read_meta(path, want=("general.architecture", "general.name")) -> dict:
    """Reads a few keys from a GGUF header (stops as soon as it has them). `path` may be a path or an open binary file."""
    out: dict = {}
    try:
        with (contextlib.nullcontext(path) if hasattr(path, "read") else open(path, "rb")) as f:
            if f.read(4) != b"GGUF":
                return out
            f.read(4)
            _, nkv = struct.unpack("<QQ", f.read(16))

            def rstr() -> bytes:
                (n,) = struct.unpack("<Q", f.read(8))
                return f.read(n)

            def rval(t):
                if t == 8:
                    return rstr().decode("utf8", "replace")
                if t == 9:
                    (et,) = struct.unpack("<I", f.read(4))
                    (n,) = struct.unpack("<Q", f.read(8))
                    if et in _FMT:
                        f.seek(n * struct.calcsize(_FMT[et]), 1)
                    else:
                        for _ in range(n):
                            rval(et)
                    return None
                fmt = _FMT[t]
                return struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]

            for _ in range(min(nkv, 1024)):
                key = rstr().decode("utf8", "replace")
                (t,) = struct.unpack("<I", f.read(4))
                v = rval(t)
                if key in want:
                    out[key] = v
                if len(out) == len(want):
                    break
    except Exception:
        pass
    return out


@dataclass
class Model:
    """One model found on disk: a single .gguf, or a complete set of split shards."""
    files: list[Path]
    size: int
    quant: str
    base: str                      # e.g. "Qwen4-35B-A3B"
    arch: str = ""
    title: str = ""
    sharded: bool = False
    label: str = field(default="")

    @property
    def first(self) -> Path:
        return self.files[0]

    @property
    def default_name(self) -> str:
        clean = lambda s: re.sub(r"[^a-z0-9._-]+", "-", s.lower()).strip("-.") or "model"
        base = re.sub(r"[-_.]?gguf$", "", self.base, flags=re.I)
        return f"{clean(base)}_{clean(self.quant)}" if self.quant else clean(base)


def scan(path: str | Path) -> tuple[list[Model], list[str]]:
    """Finds the models in a folder (any depth) or for one file. Returns (models, notes about skipped files)."""
    p = Path(path)
    ggufs = [p] if p.is_file() else sorted(p.rglob("*.gguf"))
    if p.is_file() and SHARD.match(p.name):  # one shard dropped: use its siblings
        ggufs = sorted(p.parent.glob("*.gguf"))
    groups: dict[tuple, list[Path]] = {}
    notes: list[str] = []
    for g in ggufs:
        if "mmproj" in g.name.lower():
            notes.append(f"skipped {g.name} (vision projector, not a model)")
            continue
        m = SHARD.match(g.name)
        key = (g.parent, m["prefix"], int(m["total"])) if m else (g.parent, g.stem, 1)
        groups.setdefault(key, []).append(g)
    models: list[Model] = []
    for (parent, prefix, total), files in groups.items():
        files.sort()
        if total > 1 and len(files) != total:
            notes.append(f"skipped {prefix}: found {len(files)} of {total} shards")
            continue
        if p.is_file() and not SHARD.match(p.name) and files[0] != p:
            continue
        q = QUANT.search(prefix)
        quant = q.group(1) if q else ""
        base = (prefix[:q.start()] + prefix[q.end():]).strip("-_. ") if q else prefix
        meta = read_meta(files[0], ("general.architecture", "general.name", "general.file_type"))
        if meta.get("general.file_type") in FILE_TYPE:
            quant = FILE_TYPE[meta["general.file_type"]]   # the header is the truth; the file name can be wrong
        size = sum(f.stat().st_size for f in files)
        mdl = Model(files, size, quant, base or prefix, meta.get("general.architecture", ""),
                    meta.get("general.name", "") or "", total > 1)
        mdl.label = f"{prefix}  ({size / 1e9:.1f} GB{', ' + str(total) + ' files' if total > 1 else ''})"
        models.append(mdl)
    models.sort(key=lambda m: m.size, reverse=True)
    return models, notes


# ---- Ollama --------------------------------------------------------------------------------------------------

def models_dir() -> Path:
    """Where Ollama keeps its models (OLLAMA_MODELS, else the default)."""
    p = os.environ.get("OLLAMA_MODELS")
    if not p and os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                p = winreg.QueryValueEx(k, "OLLAMA_MODELS")[0]
        except OSError:
            p = None
    if p:
        return Path(os.path.expandvars(p))
    if not WINDOWS and not MAC:   # Ollama's Linux installer runs it as a service with its own account and models folder
        service = Path("/usr/share/ollama/.ollama/models")
        try:
            if service.is_dir():
                return service
        except OSError:
            pass
    return Path.home() / ".ollama" / "models"


def work_dir(mdir: Path) -> Path:
    """Where the in-between files go: beside the models, or in the user's own folder when that one is not writable."""
    near = mdir.parent
    while not near.exists() and near != near.parent:
        near = near.parent
    base = mdir.parent if os.access(near, os.W_OK) else DATA_DIR / "GGUF-to-Ollama"
    return base / "_gguf-to-ollama-tmp"


OLLAMA_SETUP_URL = "https://ollama.com/download/OllamaSetup.exe"
# Where Ollama's own installer puts it for the current user (no admin rights needed).
OLLAMA_HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / "Ollama"


def ollama_exe() -> str | None:
    """The ollama command: on PATH, or where its installer puts it (PATH may not include it yet)."""
    w = shutil.which("ollama")
    if w:
        return w
    places = [OLLAMA_HOME / "ollama.exe"] if WINDOWS else [
        Path("/usr/local/bin/ollama"), Path("/opt/homebrew/bin/ollama"), Path("/Applications/Ollama.app/Contents/Resources/ollama")]
    return next((str(p) for p in places if p.exists()), None)


def OLLAMA() -> str:
    return ollama_exe() or "ollama"


def _ollama_url() -> str:
    """The local Ollama server's address (OLLAMA_HOST, else the default 127.0.0.1:11434)."""
    from urllib.parse import urlsplit
    h = os.environ.get("OLLAMA_HOST", "").strip() or "127.0.0.1:11434"
    u = urlsplit(h if "://" in h else "http://" + h)
    host = u.hostname or "127.0.0.1"
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    return f"http://{host}:{u.port or 11434}"


def ollama_ok() -> bool:
    """True when the Ollama server answers. Asks the server directly: the `ollama` command, run while the server
    is down, launches Ollama's tray app, which inherits the output pipe and makes the call hang."""
    try:
        with urllib.request.urlopen(_ollama_url() + "/api/version", timeout=3) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


def start_ollama(wait: float = 45) -> bool:
    """Starts an installed Ollama that is not running (its tray app if present, else `ollama serve`)."""
    import time
    exe = ollama_exe()
    if not exe:
        return False
    if ollama_ok():
        return True
    tray = Path(exe).parent / "ollama app.exe"
    cmd = [str(tray)] if tray.exists() else [exe, "serve"]
    # left running after this app closes: DETACHED_PROCESS | NEW_PROCESS_GROUP, or its own session elsewhere
    alone = {"creationflags": NO_WINDOW | 0x00000008 | 0x00000200} if WINDOWS else {"start_new_session": True}
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **alone)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if ollama_ok():
            return True
        time.sleep(1)
    return False


def install_ollama(progress: Progress) -> None:
    """Downloads Ollama's official installer and runs it silently (per-user install, no admin prompt)."""
    if not WINDOWS:   # their installers for Linux and Mac ask for a password, so the user runs them
        raise RuntimeError("Install Ollama from ollama.com/download, then start this app again.")
    import tempfile
    setup = Path(tempfile.gettempdir()) / "OllamaSetup.exe"
    req = urllib.request.Request(OLLAMA_SETUP_URL, headers={"User-Agent": "gguf-to-ollama"})
    with urllib.request.urlopen(req, timeout=60) as r, open(setup, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            got += len(chunk)
            progress(got / total if total else 0, f"Downloading Ollama... {got / 1e6:.0f} MB")
    progress(1, "Installing Ollama...")
    try:
        rc = subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"],
                            creationflags=NO_WINDOW).returncode
    finally:
        setup.unlink(missing_ok=True)
    if rc != 0 or not ollama_exe():
        raise RuntimeError(f"Ollama's installer did not finish (code {rc}). Install it from ollama.com and try again.")


def installed() -> dict[str, str]:
    """{model name: architecture} for every installed Ollama model."""
    out: dict[str, str] = {}
    if not ollama_ok():  # never run the ollama command while the server is down (see ollama_ok)
        return out
    try:
        names = [ln.split()[0] for ln in _run([OLLAMA(), "list"], timeout=20).stdout.splitlines()[1:] if ln.strip()]
    except (OSError, subprocess.TimeoutExpired):
        return out
    for n in names:
        try:
            m = re.search(r"architecture\s+(\S+)", _run([OLLAMA(), "show", n], timeout=20).stdout)
        except (OSError, subprocess.TimeoutExpired):
            m = None
        out[n] = m.group(1) if m else ""
    return out


def best_donor(have: dict[str, str], arch: str, name: str) -> str:
    """The installed model most likely to share this model's chat template: same architecture, most similar name."""
    cand = [n for n, a in have.items() if arch and a == arch]
    if not cand:
        return ""
    def sim(n: str) -> int:
        a, b = n.lower(), name.lower()
        i = 0
        while i < min(len(a), len(b)) and a[i] == b[i]:
            i += 1
        return i
    return max(cand, key=sim)


def donor_settings(donor: str) -> str:
    """The donor's Modelfile without FROM, comments or its licence text (the licence belongs to the donor)."""
    text = _run([OLLAMA(), "show", donor, "--modelfile"], timeout=30).stdout
    keep: list[str] = []
    skipping = False
    for ln in text.splitlines():
        if skipping:
            skipping = '"""' not in ln
            continue
        s = ln.strip()
        if s.startswith("#") or s.upper().startswith(("FROM ", "ADAPTER ")):
            continue
        if s.upper().startswith("LICENSE"):
            skipping = s.count('"""') < 2
            continue
        keep.append(ln)
    return "\n".join(keep).strip()


# ---- llama-gguf-split ----------------------------------------------------------------------------------------

def add_runtime(folder: Path) -> None:
    """llama.cpp's tools need a system library that not every PC has (the Visual C++ runtime on Windows, libgomp on
    Linux). The packaged app carries it (vcrt/ from build_windows.bat, libs/ from the .spec on Linux); copy it next to
    the tools, which look in their own folder first. Only missing or different files are copied."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    for src in [*base.glob("vcrt/*.dll"), *base.glob("libs/*.so*")]:
        dst = folder / src.name
        try:
            if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                shutil.copy2(src, dst)
        except OSError:
            pass  # in use by a running tool: that copy is already loaded


def find_tool(name: str) -> Path | None:
    w = shutil.which(name)
    if not w and MAC:   # an app started from Finder does not have Homebrew on its PATH
        w = next((f"{d}/{name}" for d in ("/opt/homebrew/bin", "/usr/local/bin") if Path(f"{d}/{name}").exists()), None)
    if w:
        return Path(w)
    hits = list(TOOLS_DIR.rglob(name + EXE)) if TOOLS_DIR.exists() else []
    if hits:
        add_runtime(hits[0].parent)
    return hits[0] if hits else None


def missing_library(tool: Path) -> str:
    """The library that keeps `tool` from starting, or "" when it starts."""
    r = _run([str(tool), "--version"])
    if WINDOWS:
        return "the Visual C++ runtime" if r.returncode & 0xFFFFFFFF == 0xC0000135 else ""   # STATUS_DLL_NOT_FOUND
    found = re.search(r"error while loading shared libraries: (\S+?):", r.stderr)
    return found.group(1) if found else ""


def fetch_libgomp(folder: Path) -> None:
    """Ubuntu and Debian: take libgomp out of its package and put it beside the tools. Needs no password."""
    import tempfile
    if not shutil.which("apt-get") or not shutil.which("dpkg-deb"):
        return
    with tempfile.TemporaryDirectory() as tmp:
        _run(["apt-get", "download", "libgomp1"], cwd=tmp)
        for package in Path(tmp).glob("*.deb"):
            _run(["dpkg-deb", "-x", str(package), tmp])
        for lib in Path(tmp).rglob("libgomp.so.1*"):
            shutil.copy2(lib, folder / "libgomp.so.1")   # follows the link to the real file
            break


def fetch_vc_runtime() -> None:
    """Microsoft's own installer for the runtime; Windows asks for permission once."""
    import tempfile
    setup = Path(tempfile.gettempdir()) / "vc_redist.x64.exe"
    urllib.request.urlretrieve("https://aka.ms/vs/17/release/vc_redist.x64.exe", setup)
    try:
        subprocess.run([str(setup), "/install", "/quiet", "/norestart"])
    finally:
        setup.unlink(missing_ok=True)


def check_tool(tool: Path) -> Path:
    """A tool that cannot start is repaired here; if that fails, say what is missing."""
    lost = missing_library(tool)
    if not lost:
        return tool
    try:
        if WINDOWS:
            fetch_vc_runtime()
        elif lost.startswith("libgomp") and TOOLS_DIR in tool.parents:
            fetch_libgomp(tool.parent)
    except OSError:
        pass   # offline or not allowed: the message below says what to do
    lost = missing_library(tool)
    if lost:
        hint = (" Install it from https://aka.ms/vs/17/release/vc_redist.x64.exe" if WINDOWS else
                " On Ubuntu or Debian: sudo apt install libgomp1" if lost.startswith("libgomp") else "")
        raise RuntimeError(f"llama.cpp's tools need {lost}.{hint}")
    return tool


def find_split_tool() -> Path | None:
    return find_tool("llama-gguf-split")


# quantize targets offered by the app: type -> approximate bits per weight
QUANTS = {"Q8_0": 8.5, "Q6_K": 6.6, "Q5_K_M": 5.7, "Q4_K_M": 4.9, "Q3_K_M": 3.9}
BITS = {"F32": 32, "BF16": 16, "F16": 16, "Q8_0": 8.5, "Q6_K": 6.6, "Q5_K_M": 5.7, "Q5_K_S": 5.5, "Q5_1": 6.0, "Q5_0": 5.5,
        "Q4_K_M": 4.9, "Q4_K_S": 4.6, "Q4_1": 5.0, "Q4_0": 4.5, "Q3_K_L": 4.1, "Q3_K_M": 3.9, "Q3_K_S": 3.5, "Q2_K": 2.6,
        "IQ4_XS": 4.3, "IQ4_NL": 4.5, "IQ3_M": 3.7, "IQ3_S": 3.4, "IQ3_XS": 3.3, "IQ3_XXS": 3.1, "IQ2_M": 2.7, "IQ2_S": 2.5,
        "IQ2_XS": 2.3, "IQ2_XXS": 2.1, "IQ1_M": 1.75, "IQ1_S": 1.56}
# general.file_type values written in a GGUF header
FILE_TYPE = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1", 10: "Q2_K", 11: "Q3_K_S", 12: "Q3_K_M",
             13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S", 17: "Q5_K_M", 18: "Q6_K", 19: "IQ2_XXS", 20: "IQ2_XS",
             21: "Q2_K", 22: "IQ3_XS", 23: "IQ3_XXS", 24: "IQ1_S", 25: "IQ4_NL", 26: "IQ3_S", 27: "IQ3_M", 28: "IQ2_S",
             29: "IQ2_M", 30: "IQ4_XS", 31: "IQ1_M", 32: "BF16"}


def source_bits(quant: str) -> float | None:
    """Approximate bits per weight of a quant name (UD- prefix ignored); None when not known."""
    return BITS.get(quant.upper().replace("UD-", "").strip()) if quant else None


def can_go_to(src_quant: str, target: str) -> bool:
    """Only smaller is allowed: the target must have fewer bits than the source (same or larger is refused)."""
    sb = source_bits(src_quant)
    return sb is not None and target in QUANTS and QUANTS[target] < sb - 0.05


def quant_note(src_quant: str, target: str) -> str:
    """A one-line heads-up about re-quantizing an already compressed model."""
    sb = source_bits(src_quant)
    if not target or sb is None or sb >= 16:
        return ""
    return "Source is already compressed; going lower loses a bit more quality than starting from F16/BF16."


def tools_asset() -> str:
    """The name pattern of llama.cpp's CPU download for this system."""
    arm = platform.machine().lower() in ("arm64", "aarch64")
    if WINDOWS:
        return r"llama-b\d+-bin-win-cpu-x64\.zip"
    if MAC:
        if not arm:
            raise RuntimeError("llama.cpp has no download for Intel Macs. Install it with: brew install llama.cpp")
        return r"llama-b\d+-bin-macos-arm64\.tar\.gz"
    return rf"llama-b\d+-bin-ubuntu-{'arm64' if arm else 'x64'}\.tar\.gz"


def download_split_tool(progress: Progress, want: str = "llama-gguf-split") -> Path:
    """Downloads a CPU build of llama.cpp (small) from GitHub and unpacks it into the app's tools folder."""
    progress(0, "Looking up llama.cpp tools...")
    pattern = tools_asset()
    req = urllib.request.Request("https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10",
                                 headers={"User-Agent": "gguf-to-ollama"})
    url = None
    for rel in json.load(urllib.request.urlopen(req, timeout=30)):
        for a in rel["assets"]:
            if re.fullmatch(pattern, a["name"]):
                url = a["browser_download_url"]
                break
        if url:
            break
    if not url:
        raise RuntimeError("Could not find llama.cpp tools to download.")
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    zpath = TOOLS_DIR / ("llama.zip" if url.endswith(".zip") else "llama.tar.gz")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "gguf-to-ollama"}), timeout=60) as r, open(zpath, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            got += len(chunk)
            if total:
                progress(got / total, f"Downloading llama.cpp tools... {got / 1e6:.0f} MB")
    if zpath.suffix == ".zip":
        with zipfile.ZipFile(zpath) as z:
            z.extractall(TOOLS_DIR)
    else:   # a tar keeps the execute bits and the library links
        with tarfile.open(zpath) as tar:
            tar.extractall(TOOLS_DIR, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
    zpath.unlink(missing_ok=True)
    tool = find_tool(want)
    if not tool:
        raise RuntimeError(want + " was not in the download.")
    return tool


# ---- the conversion ------------------------------------------------------------------------------------------

def _free(path: Path) -> int:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def final_name(name: str, quant: str) -> str:
    """Make sure the model name says which quant it is (added after the conversion's format is known)."""
    q = re.sub(r"[^a-z0-9._-]+", "-", quant.lower()).strip("-")
    if not q or q in name.lower():
        return name
    base, _, tag = name.partition(":")
    return f"{base}_{q}" + (f":{tag}" if tag else "")


def convert(model: Model, name: str, donor: str, progress: Progress, cancel: threading.Event, quantize: str = "") -> str:
    """Merge (if split) -> write Modelfile -> ollama create. Raises Cancelled / RuntimeError."""
    def check():
        if cancel.is_set():
            raise Cancelled()

    if quantize and not can_go_to(model.quant, quantize):
        raise RuntimeError(f"Can't convert {model.quant or 'this model'} to {quantize}: only smaller sizes are allowed.")
    name = final_name(name, quantize or model.quant)
    mdir = models_dir()
    tmp = work_dir(mdir)
    need = model.size * (2 if model.sharded else 1) + (model.size if quantize else 0) + (1 << 30)
    if _free(mdir) < need and _free(tmp) < need:
        raise RuntimeError(f"Not enough free space: about {need / 1e9:.0f} GB needed while converting.")
    if not ollama_ok():
        progress(0, "Starting Ollama...")
        if not start_ollama():
            raise RuntimeError("Ollama could not be started. Start Ollama and try again." if ollama_exe() else
                               "Ollama isn't installed. Restart this app to install it, or get it from ollama.com.")
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        src = model.first
        weight = 0.0
        if model.sharded:
            tool = check_tool(find_split_tool() or download_split_tool(lambda f, m: progress(f * 0.05, m)))
            check()
            merged = tmp / (model.first.name.split("-0000")[0] + "-merged.gguf")
            proc = subprocess.Popen([str(tool), "--merge", str(model.first), str(merged)], stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
            while proc.poll() is None:
                if cancel.is_set():
                    proc.kill()
                    raise Cancelled()
                done = merged.stat().st_size if merged.exists() else 0
                progress(0.05 + 0.40 * min(1.0, done / model.size), f"Merging {len(model.files)} files into one... {done / 1e9:.1f} of {model.size / 1e9:.1f} GB")
                cancel.wait(0.5)
            if proc.returncode != 0 or not merged.exists():
                raise RuntimeError("Merging the split files failed.")
            src, weight = merged, 0.40
        if quantize:
            qtool = check_tool(find_tool("llama-quantize") or download_split_tool(lambda f, m: progress(weight * f * 0.1, m), "llama-quantize"))
            check()
            out = tmp / f"{model.base}-{quantize}.gguf"
            expect = max(1.0, model.size * QUANTS[quantize] / (source_bits(model.quant) or QUANTS[quantize]))
            cmd = [str(qtool)] + (["--allow-requantize"] if (source_bits(model.quant) or 0) < 16 else []) + [str(src), str(out), quantize]
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
            lo, hi = weight, weight + 0.35
            while proc.poll() is None:
                if cancel.is_set():
                    proc.kill()
                    raise Cancelled()
                done = out.stat().st_size if out.exists() else 0
                progress(lo + (hi - lo) * min(0.98, done / expect), f"Converting to {quantize}... {done / 1e9:.1f} GB written")
                cancel.wait(0.5)
            if proc.returncode != 0 or not out.exists():
                raise RuntimeError("Converting to " + quantize + " failed (this model type may not support it).")
            if src != model.first:
                src.unlink(missing_ok=True)   # free the merged copy
            src, weight = out, hi
        progress(weight, "Importing into Ollama...")
        body = donor_settings(donor) if donor else ""
        mf = tmp / "Modelfile"
        mf.write_text(f"FROM {src.as_posix()}\n{body}\n", encoding="utf-8")
        proc = subprocess.Popen([OLLAMA(), "create", name, "-f", str(mf)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=NO_WINDOW)
        tail = ""
        buf = ""
        while chunk := proc.stdout.read(128):
            if cancel.is_set():
                proc.kill()
                raise Cancelled()
            buf = (buf + chunk.decode("utf8", "replace"))[-600:]
            parts = [SPIN.sub("", ANSI.sub("", x)).strip() for x in re.split(r"[\r\n]+", buf)]
            parts = [x for x in parts if x]
            line = parts[-1] if parts else ""
            tail = line or tail
            m = re.search(r"(\d+)%", line)
            frac = int(m.group(1)) / 100 if m else 0
            progress(weight + (1 - weight) * 0.98 * frac, "Importing into Ollama..." + (f" {m.group(1)}%" if m else ""))
        if proc.wait() != 0:
            raise RuntimeError("ollama create failed: " + (tail or "unknown error")[:200])
        progress(1.0, f"Done — {name} is ready.")
        return name
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- Hugging Face pull ---------------------------------------------------------------------------------------

@dataclass
class HFVariant:
    label: str
    files: list[tuple[str, int]]   # (path in repo, bytes)
    size: int
    quant: str


def parse_repo(text: str) -> tuple[str, str]:
    """'hf.co/user/repo:Q4_K_M', 'https://huggingface.co/user/repo' or 'user/repo' -> ('user/repo', 'Q4_K_M' or '')."""
    t = text.strip().strip("/")
    t = re.sub(r"^(https?://)?(www\.)?(huggingface\.co|hf\.co)/", "", t)
    t = re.sub(r"/(tree|blob|resolve)/.*$", "", t)
    quant = ""
    if ":" in t:
        t, quant = t.split(":", 1)
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", t):
        raise ValueError("Enter a Hugging Face model like  user/repo  or  hf.co/user/repo:Q4_K_M")
    return t, quant


def _hf(url: str, **headers):
    tok = os.environ.get("HF_TOKEN")
    if tok:
        headers["Authorization"] = "Bearer " + tok
    return urllib.request.Request(url, headers={"User-Agent": "gguf-to-ollama", **headers})


def hf_variants(repo: str) -> list[HFVariant]:
    """The GGUF models in a Hugging Face repo (one entry per quant; split files grouped)."""
    try:
        items = json.load(urllib.request.urlopen(_hf(f"https://huggingface.co/api/models/{repo}/tree/main?recursive=1"), timeout=30))
    except urllib.error.HTTPError as e:
        raise RuntimeError("Repo not found." if e.code == 404 else f"Hugging Face said {e.code} (private or gated repos need an HF_TOKEN).")
    groups: dict[tuple, list[tuple[str, int]]] = {}
    for it in items:
        path = it.get("path", "")
        if it.get("type") != "file" or not path.lower().endswith(".gguf") or "mmproj" in path.lower():
            continue
        name = path.rsplit("/", 1)[-1]
        folder = path.rsplit("/", 1)[0] if "/" in path else ""
        m = SHARD.match(name)
        key = (folder, m["prefix"], int(m["total"])) if m else (folder, name[:-5], 1)
        groups.setdefault(key, []).append((path, it.get("lfs", {}).get("size") or it.get("size", 0)))
    out = []
    for (folder, prefix, total), files in groups.items():
        if total > 1 and len(files) != total:
            continue
        q = QUANT.search(prefix)
        size = sum(sz for _, sz in files)
        out.append(HFVariant(f"{prefix}  ({size / 1e9:.1f} GB{', ' + str(total) + ' files' if total > 1 else ''})",
                             sorted(files), size, q.group(1) if q else ""))
    return sorted(out, key=lambda v: v.size)


class RangeFile:
    """A read-only file-like view of a remote file: fetches 1 MB blocks on demand, so skipping costs nothing."""
    def __init__(self, url: str, block: int = 1 << 20) -> None:
        self.url, self.block, self.pos, self.buf, self.start = url, block, 0, b"", 0

    def read(self, n: int = -1) -> bytes:
        if n <= 0:
            return b""
        if not (self.start <= self.pos and self.pos + n <= self.start + len(self.buf)):
            want = max(n, self.block)
            with urllib.request.urlopen(_hf(self.url, Range=f"bytes={self.pos}-{self.pos + want - 1}"), timeout=30) as r:
                self.buf, self.start = r.read(), self.pos
        out = self.buf[self.pos - self.start: self.pos - self.start + n]
        self.pos += len(out)
        return out

    def seek(self, off: int, whence: int = 0) -> int:
        self.pos = off if whence == 0 else self.pos + off
        return self.pos

    def tell(self) -> int:
        return self.pos


def hf_header_quant(repo: str, v: HFVariant) -> str:
    """Reads the real format from the remote file's header (a few MB at most) and stores it on the variant."""
    try:
        meta = read_meta(RangeFile(f"https://huggingface.co/{repo}/resolve/main/{v.files[0][0]}"), ("general.file_type",))
        q = FILE_TYPE.get(meta.get("general.file_type"))
        if q:
            v.quant = q
    except Exception:
        pass
    return v.quant


def pick_variant(vs: list[HFVariant], quant: str) -> HFVariant | None:
    q = quant.lower().replace("-", "_")
    for v in vs:
        if q and q in v.label.lower().replace("-", "_"):
            return v
    return None


def hf_download(repo: str, v: HFVariant, dest: Path, progress: Progress, cancel: threading.Event) -> None:
    """Downloads a variant's files into dest; resumes partly downloaded files."""
    dest.mkdir(parents=True, exist_ok=True)
    done_before = 0
    for path, size in v.files:
        out = dest / path.rsplit("/", 1)[-1]
        have = out.stat().st_size if out.exists() else 0
        if size and have == size:
            done_before += size
            continue
        req = _hf(f"https://huggingface.co/{repo}/resolve/main/{path}", Range=f"bytes={have}-") if have else _hf(f"https://huggingface.co/{repo}/resolve/main/{path}")
        with urllib.request.urlopen(req, timeout=60) as r, open(out, "ab" if have and r.status == 206 else "wb") as f:
            if have and r.status != 206:
                have = 0
            got = have
            while chunk := r.read(1 << 20):
                if cancel.is_set():
                    raise Cancelled()
                f.write(chunk)
                got += len(chunk)
                progress((done_before + got) / max(1, v.size), f"Downloading... {(done_before + got) / 1e9:.1f} of {v.size / 1e9:.1f} GB")
        done_before += got


def staging_dir(repo: str) -> Path:
    return models_dir().parent / "_gguf-to-ollama-dl" / repo.replace("/", "__")


def pull(repo: str, v: HFVariant, name: str | None, donor: str | None, progress: Progress, cancel: threading.Event, keep: bool = False, quantize: str = "") -> str:
    """Download from Hugging Face, then convert. Download is the first 40% of the progress."""
    dest = staging_dir(repo)
    hf_download(repo, v, dest, lambda f, m: progress(f * 0.4, m), cancel)
    found, _ = scan(dest)
    if not found:
        raise RuntimeError("The download did not contain a usable model.")
    mdl = found[0]
    name = name or mdl.default_name
    if donor is None:  # auto: an installed model with the same architecture
        donor = best_donor(installed(), mdl.arch, name)
    final = convert(mdl, name, donor, lambda f, m: progress(0.4 + 0.6 * f, m), cancel, quantize)
    if not keep:
        shutil.rmtree(dest, ignore_errors=True)
        try:
            dest.parent.rmdir()   # the shared staging folder, once empty
        except OSError:
            pass
    return final


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    if args[0] == "pull":
        repo, quant = parse_repo(args[1])
        vs = hf_variants(repo)
        v = pick_variant(vs, quant) if quant else None
        if not v:
            sys.exit("Pick one:  pull " + repo + ":<quant>" + chr(10) + "  " + (chr(10) + "  ").join(x.label for x in vs))
        dn = sys.argv[sys.argv.index("--from") + 1] if "--from" in sys.argv else None
        nm = args[2] if len(args) > 2 else None
        pull(repo, v, nm, dn, lambda f, m: print(f"{f * 100:5.1f}%  {m}", flush=True), threading.Event())
        sys.exit(0)
    found, notes = scan(args[0])
    for n in notes:
        print("note:", n)
    if not found:
        sys.exit("No GGUF models found.")
    mdl = found[0]
    nm = args[1] if len(args) > 1 else mdl.default_name
    dn = sys.argv[sys.argv.index("--from") + 1] if "--from" in sys.argv else best_donor(installed(), mdl.arch, nm)
    print(f"model {mdl.label}\narch {mdl.arch}  name {nm}  settings from {dn or '(none)'}\nmodels folder {models_dir()}")
    convert(mdl, nm, dn, lambda f, m: print(f"{f * 100:5.1f}%  {m}", flush=True), threading.Event())
