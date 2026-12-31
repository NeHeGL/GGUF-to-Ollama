"""GGUF to Ollama - drop a GGUF model folder (or pull one from Hugging Face), check the details, click Convert."""
from __future__ import annotations

import ctypes
import os
import re
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from tkinterdnd2 import DND_FILES, TkinterDnD

import converter as cv

# ---- palette (same dark layout as DMG Converter, teal instead of blue) -------------------------------------
BG, PANEL, FIELD = "#0f1b1d", "#1b2f31", "#122123"
BORDER, DROP_BDR = "#3a5a5c", "#5eead4"
ACCENT, ACCENT_HI, ACCENT_DIS = "#14b8a6", "#2dd4bf", "#2b4547"
TEXT, DIM, STAT = "#ffffff", "#9fb8b8", "#6f8f90"
ERR, OK, TRACK = "#fca5a5", "#86efac", "#2b4547"
FONT = "Segoe UI" if os.name == "nt" else "Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans"
MONO = "Consolas" if os.name == "nt" else "Menlo" if sys.platform == "darwin" else "DejaVu Sans Mono"


QUANT_HELP = {
    "Q8_0": "Q8_0 is close to lossless — about half the size of 16-bit with almost no visible quality loss.",
    "Q6_K": "Q6_K is very close to the original; hard to tell apart in everyday use.",
    "Q5_K_M": "Q5_K_M is a strong balance — a small quality loss for a good size saving.",
    "Q4_K_M": "Q4_K_M is the popular sweet spot — roughly a quarter of 16-bit size with a small quality loss.",
    "Q3_K_M": "Q3_K_M is much smaller and faster, but quality drops, most noticeably in careful reasoning and maths.",
}


def resource(name: str) -> str:
    return str(Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / name)


def rrect(c: tk.Canvas, x0, y0, x1, y1, r, **kw):
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, **kw)


def elide(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n // 2 - 1] + "…" + s[-(n // 2):]


class App:
    def __init__(self) -> None:
        if os.name == "nt":
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:
                pass
        self.root = TkinterDnD.Tk()
        self.root.title("GGUF to Ollama")
        self.k = self.root.winfo_fpixels("1i") / 96
        self.root.geometry(f"{int(780 * self.k)}x{int(730 * self.k)}")
        self.root.minsize(int(640 * self.k), int(640 * self.k))
        self.root.configure(bg=BG)
        try:
            if os.name == "nt":
                self.root.iconbitmap(resource("icon.ico"))
            else:
                self.root.iconphoto(True, tk.PhotoImage(file=resource("icon.png")))
        except Exception:
            pass
        self.c = tk.Canvas(self.root, bg=BG, highlightthickness=0)
        self.c.pack(fill="both", expand=True)

        self.state = "empty"           # empty | ready | busy | done
        self.models: list[cv.Model] = []
        self.hf: tuple[str, list[cv.HFVariant]] | None = None   # (repo, variants) when pulling
        self.have: dict[str, str] = {}  # installed ollama models -> architecture
        self.status, self.status_col = "Ready — drop a GGUF model folder to begin", STAT
        self.frac = 0.0
        self.dragging = False
        self.cancel = threading.Event()
        self.hover = ""

        self.name_var, self.var_var, self.donor_var, self.repo_var, self.q_var = (tk.StringVar() for _ in range(5))
        self.styles()
        self.name_e = tk.Entry(self.root, textvariable=self.name_var, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat", font=(FONT, 11),
                               highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT,
                               disabledbackground=FIELD, disabledforeground=DIM)
        self.repo_e = tk.Entry(self.root, textvariable=self.repo_var, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat", font=(FONT, 10),
                               highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT)
        self.var_cb = ttk.Combobox(self.root, textvariable=self.var_var, state="readonly", style="T.TCombobox", font=(FONT, 10))
        self.donor_cb = ttk.Combobox(self.root, textvariable=self.donor_var, state="readonly", style="T.TCombobox", font=(FONT, 10))
        self.q_cb = ttk.Combobox(self.root, textvariable=self.q_var, state="readonly", style="T.TCombobox", font=(FONT, 10))
        self.q_cb.bind("<<ComboboxSelected>>", lambda e: self.pick_quant())
        self.var_cb.bind("<<ComboboxSelected>>", lambda e: self.pick_variant())
        self.repo_e.bind("<Return>", lambda e: self.lookup())
        self.name_var.trace_add("write", lambda *a: self.state == "ready" and self.redraw())
        self.c.bind("<Configure>", lambda e: self.redraw())
        self.c.bind("<Button-1>", self.click)
        self.c.bind("<Motion>", self.motion)
        for w in (self.c, self.root):
            w.drop_target_register(DND_FILES)
            w.dnd_bind("<<Drop>>", self.drop)
            w.dnd_bind("<<DropEnter>>", lambda e: self.set_drag(True))
            w.dnd_bind("<<DropLeave>>", lambda e: self.set_drag(False))
        threading.Thread(target=self.load_installed, daemon=True).start()
        self.redraw()

    # ---- styling -------------------------------------------------------------------------------------------
    def styles(self) -> None:
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure("T.TCombobox", fieldbackground=FIELD, background=PANEL, foreground=TEXT, bordercolor=BORDER, lightcolor=FIELD,
                     darkcolor=FIELD, arrowcolor=DROP_BDR, selectbackground=FIELD, selectforeground=TEXT, padding=5)
        st.map("T.TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)], bordercolor=[("focus", ACCENT)])
        self.root.option_add("*TCombobox*Listbox.background", FIELD)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.font", (FONT, 10))

    # ---- background data -----------------------------------------------------------------------------------
    def load_installed(self) -> None:
        if not cv.ollama_ok():
            if not cv.ollama_exe():
                self.root.after(0, self.offer_ollama)
                return
            self.root.after(0, self.say_draw, "Starting Ollama...", STAT)
            started = cv.start_ollama()
            self.root.after(0, self.say_draw, *(("Ready — drop a GGUF model folder to begin", STAT) if started else
                                                ("Ollama could not be started. Start Ollama, then restart this app.", ERR)))
        have = cv.installed()
        self.root.after(0, self.got_installed, have)

    def say_draw(self, msg: str, col: str = STAT) -> None:
        self.say(msg, col)
        self.redraw()

    def offer_ollama(self) -> None:
        """Ollama is required: offer to download and install it (per-user, no admin rights)."""
        if os.name != "nt":
            how = "ollama.com/download" if sys.platform == "darwin" else "curl -fsSL https://ollama.com/install.sh | sh"
            messagebox.showinfo("Ollama is needed", "GGUF-to-Ollama adds models to Ollama, which isn't installed.\n\n"
                                f"Install it, then start this app again:\n\n{how}")
            self.say_draw("Ollama isn't installed. Get it from ollama.com, then restart this app.", ERR)
            return
        if not messagebox.askyesno(
                "Ollama is needed",
                "GGUF-to-Ollama adds models to Ollama, which isn't installed on this PC.\n\n"
                "Download and install Ollama now? It is free, comes from ollama.com and needs no admin rights. "
                "The download is about 2 GB and takes a few minutes; progress shows at the bottom of this window."):
            self.say_draw("Ollama isn't installed. Get it from ollama.com, then restart this app.", ERR)
            return

        def work() -> None:
            try:
                cv.install_ollama(lambda f, m: self.root.after(0, self.say_draw, m, STAT))
            except Exception as ex:  # network or installer failure: show it, never fail silently
                self.root.after(0, self.say_draw, f"Installing Ollama failed: {ex}", ERR)
                return
            self.load_installed()
        threading.Thread(target=work, daemon=True).start()

    def got_installed(self, have: dict[str, str]) -> None:
        self.have = have
        if self.state == "ready":
            self.fill_donors()
            self.redraw()

    # ---- input ---------------------------------------------------------------------------------------------
    def set_drag(self, on: bool) -> None:
        self.dragging = on and self.state in ("empty", "done")
        self.redraw()

    def drop(self, e) -> None:
        self.set_drag(False)
        if self.state == "busy":
            return
        paths = self.root.tk.splitlist(e.data)
        if paths:
            self.load(paths[0])

    def browse(self) -> None:
        d = filedialog.askdirectory(title="Choose the folder that holds your GGUF model")
        if d:
            self.load(d)

    def browse_file(self) -> None:
        f = filedialog.askopenfilename(title="Choose a GGUF file", filetypes=[("GGUF models", "*.gguf")])
        if f:
            self.load(f)

    def load(self, path: str) -> None:
        models, notes = cv.scan(path)
        if not models:
            why = ("  —  " + "; ".join(notes[:2])) if notes else ""
            self.say("No usable GGUF model found in " + elide(path, 50) + why, ERR)
            self.state = "empty"
            self.redraw()
            return
        self.hf = None
        self.models = models
        self.notes = notes
        self.var_cb["values"] = [m.label for m in models]
        self.var_var.set(models[0].label)
        self.pick_variant()

    def pick_variant(self) -> None:
        i = max(0, list(self.var_cb["values"]).index(self.var_var.get())) if self.var_var.get() in self.var_cb["values"] else 0
        if self.hf:
            v = self.hf[1][i]
            self.say("Reading the model's header…")
            self.root.update_idletasks()
            cv.hf_header_quant(self.hf[0], v)
            self.name_var.set(cv.Model([], v.size, v.quant, v.label.split("  (")[0].replace(v.quant, "").strip("-_. ")).default_name)
        else:
            self.name_var.set(self.models[i].default_name)
        self.fill_donors()
        self.fill_quants()
        self.state = "ready"
        extra = getattr(self, "notes", None) if self.models else None
        self.say("Check the details, then click Convert." + (f"   (Note: {extra[0]})" if extra else ""), STAT)
        self.redraw()

    def lookup(self) -> None:
        text = self.repo_var.get().strip()
        if not text:
            return
        try:
            repo, quant = cv.parse_repo(text)
        except ValueError as ex:
            self.say(str(ex), ERR)
            return self.redraw()
        self.say(f"Looking up {repo}…", STAT)
        self.redraw()

        def work():
            try:
                vs = cv.hf_variants(repo)
                self.root.after(0, self.got_repo, repo, quant, vs, None)
            except Exception as ex:
                self.root.after(0, self.got_repo, repo, quant, [], str(ex))
        threading.Thread(target=work, daemon=True).start()

    def got_repo(self, repo, quant, vs, err) -> None:
        if err or not vs:
            self.say(err or "No GGUF files in that repo.", ERR)
            return self.redraw()
        self.hf = (repo, vs)
        self.models = []
        self.var_cb["values"] = [v.label for v in vs]
        v = cv.pick_variant(vs, quant) or next((x for x in vs if "q4_k_m" in x.label.lower()), vs[len(vs) // 2])
        self.var_var.set(v.label)
        self.pick_variant()

    def fill_donors(self) -> None:
        arch, name = "", self.name_var.get()
        if self.models:
            arch = self.models[self.sel_index()].arch
        elif self.hf:
            arch = ""   # unknown until downloaded: auto picks after download
        best = cv.best_donor(self.have, arch, name) if arch else ""
        opts = ["Automatic (match after download)" if (self.hf and not arch) else (f"Automatic — copy from {best}" if best else "None found — Ollama guesses the template")]
        opts += [f"Copy from {n}" for n in self.have]
        opts += ["Don't copy anything"]
        keep = self.donor_var.get()
        self.donor_cb["values"] = opts
        self.donor_var.set(keep if keep in opts and not keep.startswith(("Automatic", "None found")) else opts[0])

    def src_quant(self) -> str:
        if self.hf:
            return self.hf[1][self.sel_index()].quant
        return self.models[self.sel_index()].quant

    def fill_quants(self) -> None:
        keep = f"Keep as is ({self.src_quant() or 'unchanged'})"
        lower = [(q, b) for q, b in cv.QUANTS.items() if cv.can_go_to(self.src_quant(), q)]
        self.q_cb["values"] = [keep] + [f"{q}  (about {b:g} bits per weight)" for q, b in lower]
        self.q_var.set(keep)

    def quant_choice(self) -> str:
        v = self.q_var.get()
        return v.split()[0] if v and not v.startswith("Keep") else ""

    def pick_quant(self) -> None:
        """Name follows the chosen size: model_q8_0 -> model_q4_k_m."""
        q = (self.quant_choice() or self.src_quant()).lower()
        base, _, tag = self.name_var.get().partition(":")
        base = re.sub(r"_(?:ud-)?(?:i?q\d[a-z0-9_]*|bf16|f16|f32)$", "", base)
        self.name_var.set((f"{base}_{q}" if q else base) + (f":{tag}" if tag else ""))
        self.redraw()

    def sel_index(self) -> int:
        vals = list(self.var_cb["values"])
        return vals.index(self.var_var.get()) if self.var_var.get() in vals else 0

    def donor_choice(self) -> str | None:
        v = self.donor_var.get()
        if v.startswith("Copy from "):
            return v[len("Copy from "):]
        if v.startswith("Automatic — copy from "):
            return v[len("Automatic — copy from "):]
        if v.startswith("Automatic"):
            return None          # decided after download
        return ""

    # ---- actions -------------------------------------------------------------------------------------------
    def say(self, msg: str, col: str = STAT) -> None:
        self.status, self.status_col = msg, col

    def convert(self) -> None:
        name = self.name_var.get().strip().lower()
        if not name or any(ch in name for ch in " /\\"):
            self.say("Give the model a name without spaces, like  qwen4-35b:iq2_m", ERR)
            return self.redraw()
        if name in self.have or name + ":latest" in self.have:
            if not messagebox.askyesno("Model exists", f"'{name}' already exists in Ollama. Replace it?"):
                return
        self.state, self.frac = "busy", 0.0
        self.cancel.clear()
        donor = self.donor_choice()
        idx = self.sel_index()
        quant = self.quant_choice()

        def prog(f: float, m: str) -> None:
            self.root.after(0, self.progress, f, m)

        def work():
            try:
                if self.hf:
                    final = cv.pull(self.hf[0], self.hf[1][idx], name, donor, prog, self.cancel, quantize=quant)
                else:
                    final = cv.convert(self.models[idx], name, donor or "", prog, self.cancel, quant)
                self.root.after(0, self.finished, f"Done — {final} is ready. Try:  ollama run {final}", None, final)
            except cv.Cancelled:
                self.root.after(0, self.finished, "Cancelled.", ERR)
            except Exception as ex:
                self.root.after(0, self.finished, str(ex), ERR)
        threading.Thread(target=work, daemon=True).start()
        self.say("Starting…")
        self.redraw()

    def progress(self, f: float, msg: str) -> None:
        self.frac = max(self.frac, f)
        self.say(msg, DIM)
        self.redraw()

    def finished(self, msg: str, err: str | None, name: str = "") -> None:
        ok = err is None
        self.state = "done" if ok else "ready"
        self.frac = 1.0 if ok else 0.0
        self.say(msg, OK if ok else ERR)
        if ok:
            self.repo_var.set("")
        threading.Thread(target=self.load_installed, daemon=True).start()
        self.redraw()
        if ok and name:
            self.ready_dialog(name)

    def ready_dialog(self, name: str) -> None:
        """'Your model is ready' pop-up: the name, and a button that copies the command that runs it."""
        k, cmd = self.k, f"ollama run {name}"
        d = tk.Toplevel(self.root)
        d.title("Model ready")
        d.configure(bg=BG)
        d.transient(self.root)
        try:
            d.iconbitmap(resource("icon.ico"))
        except Exception:
            pass
        w, h = int(540 * k), int(250 * k)
        d.geometry(f"{w}x{h}+{self.root.winfo_rootx() + (self.root.winfo_width() - w) // 2}+{self.root.winfo_rooty() + int(120 * k)}")
        d.resizable(False, False)
        tk.Label(d, text="Your model is ready", bg=BG, fg=TEXT, font=(FONT, 15, "bold")).pack(anchor="w", padx=int(28 * k), pady=(int(24 * k), int(4 * k)))
        tk.Label(d, text=f"{name} should now be available in Ollama. To test it, run:", bg=BG, fg=DIM, font=(FONT, 10), wraplength=w - int(56 * k),
                 justify="left").pack(anchor="w", padx=int(28 * k))
        box = tk.Entry(d, bg=FIELD, fg=ACCENT_HI, readonlybackground=FIELD, relief="flat", font=(MONO, 11), highlightthickness=1,
                       highlightbackground=BORDER)
        box.insert(0, cmd)
        box.configure(state="readonly")
        box.pack(fill="x", padx=int(28 * k), pady=int(16 * k), ipady=int(7 * k))
        row = tk.Frame(d, bg=BG)
        row.pack(fill="x", padx=int(28 * k))

        def copy() -> None:
            self.root.clipboard_clear()
            self.root.clipboard_append(cmd)
            self.root.update()
            cp.configure(text="Copied ✓")

        def btn(parent, text, cmd_, primary):
            return tk.Button(parent, text=text, command=cmd_, relief="flat", cursor="hand2", font=(FONT, 11, "bold"), bd=0, padx=int(22 * k), pady=int(8 * k),
                             bg=ACCENT if primary else FIELD, fg="#06201c" if primary else TEXT,
                             activebackground=ACCENT_HI if primary else BORDER, activeforeground="#06201c" if primary else TEXT)
        ok_b = btn(row, "OK", d.destroy, True)
        ok_b.pack(side="right")
        cp = btn(row, "Copy command", copy, False)
        cp.pack(side="right", padx=(0, int(12 * k)))
        d.bind("<Return>", lambda e: d.destroy())
        d.bind("<Escape>", lambda e: d.destroy())
        d.grab_set()
        ok_b.focus_set()

    def reset(self) -> None:
        self.state, self.frac, self.hf, self.models = "empty", 0.0, None, []
        self.repo_var.set("")
        self.say("Ready — drop a GGUF model folder to begin", STAT)
        self.redraw()

    # ---- mouse ---------------------------------------------------------------------------------------------
    def hit(self, x, y) -> str:
        for tag, (x0, y0, x1, y1) in self.zones.items():
            if x0 <= x <= x1 and y0 <= y <= y1:
                return tag
        return ""

    def motion(self, e) -> None:
        h = self.hit(e.x, e.y)
        if h != self.hover:
            self.hover = h
            self.c.configure(cursor="hand2" if h else "")
            self.redraw()

    def click(self, e) -> None:
        h = self.hit(e.x, e.y)
        if h == "drop" and self.state in ("empty", "done"):
            self.browse()
        elif h == "file":
            self.browse_file()
        elif h == "lookup":
            self.lookup()
        elif h == "convert" and self.state == "ready":
            self.convert()
        elif h == "cancel" and self.state == "busy":
            self.cancel.set()
        elif h == "again":
            self.reset()
        elif h == "other":
            self.reset()

    # ---- drawing -------------------------------------------------------------------------------------------
    def redraw(self) -> None:
        c, k = self.c, self.k
        c.delete("all")
        self.zones: dict[str, tuple] = {}
        W, H = c.winfo_width(), c.winfo_height()
        if W < 50:
            return
        m = int(38 * k)
        c.create_text(m, int(40 * k), text="GGUF to Ollama", anchor="w", fill=TEXT, font=(FONT, int(20 * 0.75 * 1.0), "bold"))
        c.create_text(W - m, int(42 * k), text="GGUF model folder  →  Ollama model", anchor="e", fill=DIM, font=(FONT, 10))
        px0, py0, px1, py1 = m, int(78 * k), W - m, H - int(110 * k)
        rrect(c, px0, py0, px1, py1, int(14 * k), fill=PANEL, outline="")
        hide = lambda *ws: [w.place_forget() for w in ws]
        if self.state in ("empty", "done"):
            hide(self.name_e, self.var_cb, self.donor_cb, self.q_cb)
            self.draw_drop(px0, py0, px1, py1)
        else:
            hide(self.repo_e)
            self.draw_details(px0, py0, px1, py1)
        # progress + status
        ty = H - int(72 * k)
        rrect(c, m, ty, W - m, ty + int(12 * k), int(6 * k), fill=TRACK, outline="")
        if self.frac > 0:
            rrect(c, m, ty, m + max(int(12 * k), int((W - 2 * m) * min(1.0, self.frac))), ty + int(12 * k), int(6 * k), fill=ACCENT, outline="")
        c.create_text(W // 2, H - int(36 * k), text=elide(self.status, 110), fill=self.status_col, font=(FONT, 10), width=W - 2 * m)

    def draw_drop(self, x0, y0, x1, y1) -> None:
        c, k = self.c, self.k
        ix0, iy0, ix1, iy1 = x0 + int(16 * k), y0 + int(16 * k), x1 - int(16 * k), y1 - int(16 * k)
        col = DROP_BDR if (self.dragging or self.hover == "drop") else BORDER
        rrect(c, ix0, iy0, ix1, iy1, int(14 * k), fill=PANEL, outline=col, width=2, dash=(6, 5))
        cx, cy = (ix0 + ix1) // 2, (iy0 + iy1) // 2 - int(60 * k)
        s = int(30 * k)   # folder icon
        c.create_line(cx - s, cy + 0.7 * s, cx - s, cy - 0.8 * s, cx - 0.25 * s, cy - 0.8 * s, cx - 0.05 * s, cy - 0.4 * s, cx + s, cy - 0.4 * s,
                      cx + s, cy + 0.7 * s, cx - s, cy + 0.7 * s, fill=TEXT, width=3, joinstyle="round", capstyle="round")
        big = "Done — drop another model here" if self.state == "done" else "Drop your GGUF model folder here"
        c.create_text(cx, cy + int(70 * k), text=big, fill=TEXT, font=(FONT, 15, "bold"))
        c.create_text(cx, cy + int(100 * k), text="or click to browse  —  nothing happens until you click Convert", fill=DIM, font=(FONT, 10))
        self.zones["drop"] = (ix0, iy0, ix1, iy1 - int(110 * k))
        # pull from Hugging Face
        ly = iy1 - int(100 * k)
        c.create_text(cx, ly, text="…or pull one from Hugging Face", fill=DIM, font=(FONT, 10))
        ew, eh = int(380 * k), int(30 * k)
        self.repo_e.place(x=cx - ew // 2 - int(40 * k), y=ly + int(16 * k), width=ew, height=eh)
        bx0, by0, bx1, by1 = cx + ew // 2 - int(30 * k), ly + int(16 * k), cx + ew // 2 + int(60 * k), ly + int(16 * k) + eh
        self.button("lookup", bx0, by0, bx1, by1, "Look up", True)
        c.create_text(cx, ly + int(64 * k), text="e.g.  unsloth/Qwen4-35B-A3B-GGUF:UD-IQ2_M", fill=STAT, font=(FONT, 9))
        c.create_text(ix0 + int(14 * k), iy1 - int(14 * k), text="choose a single .gguf file instead", anchor="w", fill=DROP_BDR if self.hover == "file" else STAT, font=(FONT, 9, "underline"))
        self.zones["file"] = (ix0, iy1 - int(28 * k), ix0 + int(240 * k), iy1)
        c.create_text(ix1 - int(14 * k), iy1 - int(14 * k), text="2026 Jeff Molofee", anchor="e", fill=STAT, font=(FONT, 9))

    def label(self, x, y, t) -> None:
        self.c.create_text(x, y, text=t, anchor="w", fill=STAT, font=(FONT, 8, "bold"))

    def draw_details(self, x0, y0, x1, y1) -> None:
        c, k = self.c, self.k
        L, R = x0 + int(24 * k), x1 - int(24 * k)
        w = R - L
        y = y0 + int(26 * k)
        busy = self.state == "busy"
        self.label(L, y, "MODEL NAME IN OLLAMA")
        self.name_e.configure(state="disabled" if busy else "normal")
        self.name_e.place(x=L, y=y + int(12 * k), width=w, height=int(32 * k))
        y += int(64 * k)
        src = self.hf[0] if self.hf else str(self.models[self.sel_index()].first.parent)
        self.label(L, y, "SOURCE" + ("  (Hugging Face)" if self.hf else ""))
        c.create_text(L, y + int(22 * k), text=elide(src, 90), anchor="w", fill=TEXT, font=(FONT, 10))
        many = len(self.var_cb["values"]) > 1
        if self.hf:
            v = self.hf[1][self.sel_index()]
            info = f"{v.size / 1e9:.1f} GB to download" + (f" · {len(v.files)} files" if len(v.files) > 1 else "")
        else:
            mm = self.models[self.sel_index()]
            info = f"{mm.size / 1e9:.1f} GB" + (f" · {len(mm.files)} files, merged into one" if mm.sharded else "") + (f" · {mm.arch}" if mm.arch else "")
        c.create_text(L, y + int(44 * k), text=info, anchor="w", fill=DIM, font=(FONT, 10))
        y += int(66 * k)
        if many:
            self.label(L, y, "WHICH ONE  (the repo has several)" if self.hf else "WHICH ONE  (the folder holds several)")
            self.var_cb.configure(state="disabled" if busy else "readonly")
            self.var_cb.place(x=L, y=y + int(12 * k), width=w, height=int(30 * k))
            y += int(60 * k)
        else:
            self.var_cb.place_forget()
        self.label(L, y, "CHAT TEMPLATE & SETTINGS")
        self.donor_cb.configure(state="disabled" if busy else "readonly")
        self.donor_cb.place(x=L, y=y + int(12 * k), width=w, height=int(30 * k))
        y += int(60 * k)
        self.label(L, y, "BIT DEPTH  (optional — shrinks the model)")
        self.q_cb.configure(state="disabled" if busy else "readonly")
        self.q_cb.place(x=L, y=y + int(12 * k), width=w, height=int(30 * k))
        y += int(50 * k)
        if len(self.q_cb["values"]) < 2:
            c.create_text(L, y, text="Nothing smaller to offer (or the current size is unknown) — you can only go down, never up.", anchor="w", fill=STAT, font=(FONT, 9))
            y += int(30 * k)
        elif self.quant_choice():
            y = self.draw_compare(L, y, w)
        else:
            c.create_text(L, y, text="Fewer bits = smaller file and less memory, with some quality loss. You can only go down, never back up.", anchor="w", fill=STAT, font=(FONT, 9))
            y += int(30 * k)
        mdir = cv.models_dir()
        free = ""
        try:
            free = f"   ({cv._free(mdir) / 1e9:.0f} GB free)"
        except Exception:
            pass
        deficit = y + int(118 * k) - y1      # room still needed for the line below plus the buttons
        if deficit > 0 and not getattr(self, "_growing", False):
            self._growing = True
            self.root.after_idle(self.grow, deficit)
        self.label(L, y, "WILL BE SAVED TO")
        c.create_text(L, y + int(22 * k), text=elide(str(mdir), 90) + free, anchor="w", fill=TEXT, font=(FONT, 10))
        # buttons
        by1 = y1 - int(22 * k)
        bh = int(38 * k)
        if busy:
            self.button("cancel", R - int(140 * k), by1 - bh, R, by1, "Cancel", False)
        else:
            self.button("convert", R - int(170 * k), by1 - bh, R, by1, "Convert", True)
            self.button("other", R - int(330 * k), by1 - bh, R - int(184 * k), by1, "Start over", False)

    def grow(self, deficit: int) -> None:
        self.root.geometry(f"{self.root.winfo_width()}x{self.root.winfo_height() + deficit}")
        self._growing = False

    def draw_compare(self, L, y, w) -> int:
        c, k = self.c, self.k
        q = self.quant_choice()
        sq = self.src_quant() or "?"
        size = self.hf[1][self.sel_index()].size if self.hf else self.models[self.sel_index()].size
        sb, tb = cv.source_bits(self.src_quant()), cv.QUANTS[q]
        after = size * tb / sb
        h = int(150 * k)
        rrect(c, L, y, L + w, y + h, int(10 * k), fill=FIELD, outline=BORDER)
        mid = L + w // 2
        for x, head, fmt, sz, bits, col in ((L + int(16 * k), "NOW", sq, size, sb, DIM), (mid + int(8 * k), "AFTER", q, after, tb, ACCENT_HI)):
            c.create_text(x, y + int(16 * k), text=head, anchor="w", fill=col, font=(FONT, 8, "bold"))
            c.create_text(x, y + int(38 * k), text=fmt, anchor="w", fill=TEXT, font=(FONT, 12, "bold"))
            c.create_text(x, y + int(62 * k), text=("about " if head == "AFTER" else "") + f"{sz / 1e9:.1f} GB  ·  ~{bits:g} bits per weight", anchor="w", fill=DIM, font=(FONT, 9))
        c.create_text(mid - int(4 * k), y + int(38 * k), text="→", fill=ACCENT_HI, font=(FONT, 14, "bold"))
        c.create_text(L + int(16 * k), y + int(100 * k), text=f"{QUANT_HELP.get(q, '')}  Smaller files load faster and need less memory. Going back up isn't possible — the lost detail can't return.",
                      anchor="nw", fill=DIM, font=(FONT, 9), width=w - int(32 * k))
        note = cv.quant_note(self.src_quant(), q)
        return y + h + int(14 * k)

    def button(self, tag, x0, y0, x1, y1, text, primary) -> None:
        c = self.c
        hot = self.hover == tag
        fill = (ACCENT_HI if hot else ACCENT) if primary else (BORDER if hot else FIELD)
        rrect(c, x0, y0, x1, y1, int(8 * self.k), fill=fill, outline="" if primary else BORDER)
        c.create_text((x0 + x1) // 2, (y0 + y1) // 2, text=text, fill="#06201c" if primary else TEXT, font=(FONT, 11, "bold"))
        self.zones[tag] = (x0, y0, x1, y1)

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    app = App()
    if len(sys.argv) > 1 and Path(sys.argv[1]).exists():   # a path given on the command line (or dropped on the .exe) is loaded
        app.root.after(300, app.load, sys.argv[1])
    app.run()
