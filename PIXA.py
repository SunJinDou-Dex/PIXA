"""PIXA - turn prompts.txt into numbered images (FLUX 3 Klein, FLUX.2 [klein] 4B or online). GUI; logic lives in pixa_prompts / pixa_engine."""
from __future__ import annotations

import ctypes
import os
import queue
import shutil
import sys
import threading
import time
import tkinter as tk
import traceback
from collections import deque
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

# pythonw has no console: tqdm (model download bars) would crash on a None stderr
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

FROZEN = bool(getattr(sys, "frozen", False))  # installed program (Pixa.exe) instead of the source code
APP_DIR = Path(__file__).resolve().parent  # what PIXA brings along
EXE_DIR = Path(sys.executable).resolve().parent if FROZEN else APP_DIR  # where setup puts gpu and models
if FROZEN:
    sys.path.append(str(EXE_DIR / "gpu"))  # PyTorch and diffusers, an optional part of the setup

import pixa_chapters as chp
import pixa_engine as eng
import pixa_online as onl
from pixa_design import THEMES, UI_DIR, Design, cardify, dark_titlebar, prepare_windows
from pixa_lang import UI_LANGS, Problem, T, set_ui_lang, system_ui_lang, ui_lang
from pixa_prompts import MAX_REFS, find_ref, parse_prompts, pick_style, read_lines, read_styles
from pixa_report import APP_VERSION, report_details, send_report
from pixa_settings import load_settings, save_settings
from progressbar import ProgressBar

# the user's own files; PIXA_DATA_DIR is for tests
DATA_DIR = Path(os.environ.get("PIXA_DATA_DIR") or (Path(os.environ["LOCALAPPDATA"]) / "Pixa" if FROZEN else APP_DIR))
MODELS_DIR = DATA_DIR / "models"
SETTINGS = DATA_DIR / "settings.json"
STYLES = DATA_DIR / "styles.txt"
ERROR_LOG = DATA_DIR / "pixa_error.log"
RUN_LOG = DATA_DIR / "pixa.log"  # what PIXA did since the last start; the one before is pixa.log.old
PROBLEM_LOG = DATA_DIR / "pixa_problems.txt"  # every list of problems that was shown
MODEL_FLUX3 = "FLUX 3 Klein (quality)"
MODEL_FLUX2 = "FLUX.2 klein (fast)"
PREVIEW = (480, 270)
THUMB = (214, 214)


def flux3_models() -> Path:
    """The models folder with FLUX 3: from the setup, otherwise the user's own."""
    return EXE_DIR / "models" if eng.flux3_is_downloaded(EXE_DIR / "models") else MODELS_DIR


def thumb(img: Image.Image, size: tuple[int, int]) -> ImageTk.PhotoImage:
    img = img.copy()
    img.thumbnail(size, Image.LANCZOS)
    return ImageTk.PhotoImage(img)


class Eta:
    """Remaining time from the last 20 steps that did real work."""
    def __init__(self):
        self.times: deque = deque(maxlen=20)
        self.last = None

    def step(self, left: int, real: bool, now: float) -> str:
        """After every step. left: steps still to do. real: False for descriptions before the images."""
        if real and self.last is not None and now - self.last > 0.5:  # skipping existing files takes no time
            self.times.append(now - self.last)
        self.last = now
        if not self.times or left <= 0:
            return ""
        m = max(1, -int(-left * sum(self.times) / len(self.times) // 60))
        return " · " + T("status.left", time=f"{m // 60}:{m % 60:02d} h" if m >= 60 else f"{m} min")


def report_error(exc: BaseException) -> None:
    """Unexpected error: pythonw shows nothing, so write the traceback to a file and tell the user."""
    summary = f"{type(exc).__name__}: {exc}".splitlines()[0][:200]
    where = T("err.details" if eng.append_error_log(ERROR_LOG, exc) else "err.no_log", file=ERROR_LOG)
    try:
        messagebox.showerror("PIXA", f"{T("err.unexpected")}\n{summary}\n\n{where}")
    except Exception:
        pass  # Tk itself may not work; the log is written


def keep_awake(on: bool) -> None:
    """Keep Windows from sleeping while a job runs. Call from the worker thread (the state is per thread)."""
    if sys.platform == "win32":
        try:  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED, then ES_CONTINUOUS alone to release
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)
        except Exception:
            pass


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.report_callback_exception = self.on_error
        self.cfg = load_settings(SETTINGS)
        set_ui_lang(self.cfg["lang"] or system_ui_lang())
        try:
            root.iconbitmap(default=str(UI_DIR / "pixa.ico"))
        except tk.TclError:
            pass
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            if not STYLES.exists():  # installed: the user's own copy, updates leave it alone
                shutil.copyfile(APP_DIR / "styles.txt", STYLES)
            self.styles = read_styles(STYLES)
        except OSError:
            self.styles = {}
        self.q: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.busy = False
        self.worker: threading.Thread | None = None
        self.gen_fn = None  # pipeline is loaded once, on first use, and kept
        self.gen_model = None  # image model that gen_fn belongs to
        self.variants: list[tuple[int, Image.Image]] = []
        self.selected: int | None = None
        self.photos: list = []  # keep PhotoImage references alive
        self.preview_photo = None
        self.chapter_run = False
        self.problems: list[str] = []  # of the current run, shown in a window at its end
        self.problem_win = self.problem_text = None
        self.opt_win = self.err_win = self.cost_win = None
        self.ollama_run = ""  # Ollama model of the running chapter job
        try:
            if RUN_LOG.is_file():
                os.replace(RUN_LOG, RUN_LOG.with_name(RUN_LOG.name + ".old"))
        except OSError:
            pass

        cfg = self.cfg  # the variables outlive the widgets: a language switch builds the window again
        self.dark = tk.BooleanVar(value=cfg["theme"] != "light")
        self.lib = tk.StringVar(value=cfg["library"])
        self.proj = tk.StringVar(value=cfg["project"])
        self.fmt = tk.StringVar(value=cfg["format"] if cfg["format"] in eng.TARGET else "16:9")
        self.style = tk.StringVar(value=cfg["style"])
        self.image_model = tk.StringVar(
            value=cfg["image_model"] if cfg["image_model"] in self.image_names() else MODEL_FLUX3)
        self.image_model.trace_add("write", lambda *_: self.on_model_change())
        self.kind = tk.StringVar(value="character")
        self.name = tk.StringVar()
        self.look = tk.StringVar(value="default")
        self.chdir = tk.StringVar(value=cfg["chapters"])
        self.ch_from, self.ch_to = tk.StringVar(), tk.StringVar()  # range is not saved: reset per folder
        self.wpi = tk.StringVar(value=cfg["words_per_image"])
        self.model = tk.StringVar(value=cfg["model"])  # of Ollama; also describes the images for FLUX 3
        self.provider = tk.StringVar(value=cfg["provider"] if cfg["provider"] in onl.PROVIDERS else "ollama")
        self.models = {k: tk.StringVar(value=cfg[f"model_{k}"] or next(iter(p.prices))) for k, p in onl.PROVIDERS.items()}
        self.image_models = {k: tk.StringVar(value=cfg[f"image_model_{k}"] or next(iter(p.images)))
                             for k, p in onl.IMAGE_PROVIDERS.items()}
        self.keys = {k: tk.StringVar(value=onl.unprotect(cfg[f"key_{k}"])) for k in onl.PROVIDERS}
        self.model_lists: dict[tuple[str, bool], list[str]] = {}  # (provider, images): loaded from the providers since the start
        self.text_model = tk.StringVar()
        for var in (self.model, self.provider, *self.models.values()):
            var.trace_add("write", lambda *_: self.show_text_model())
        self.show_text_model()
        if self.chdir.get().strip():
            self.refresh_range()

        self.design = Design(root)
        self.build()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(1040, sw - 40), min(840, sh - 110)  # title bar and taskbar stay visible
        root.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(0, (sh - 80 - h) // 2)}")
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self.poll)

    # ---- layout ----
    def build(self):
        """The whole window (again after a language switch)."""
        r = self.root
        for w in r.winfo_children():
            if w is not self.problem_win:  # an open list of problems stays
                w.destroy()
        r.title(T("app.title", app="PIXA"))
        self.design.make_fonts()
        if self.style.get() not in self.styles:
            self.style.set(T("opt.library_style"))
        self.build_header()
        self.nb = nb = ttk.Notebook(r)
        nb.pack(fill="both", expand=True, padx=22, pady=(14, 16))
        self.build_batch(nb)
        self.build_reference(nb)
        self.build_chapters(nb)
        cardify(r)
        self.apply_theme()
        r.update_idletasks()
        r.minsize(min(max(960, r.winfo_reqwidth()), r.winfo_screenwidth() - 40), 640)

    def build_header(self):
        """Logo, name, slogan and aura as in VOXA and TEXA."""
        hdr = self.header = tk.Canvas(self.root, height=78, highlightthickness=0, borderwidth=0)
        hdr.pack(fill="x")
        H = self.hdr = {"aura": hdr.create_image(0, 0, anchor="nw")}
        x = 24
        if self.design.logo:
            hdr.create_image(x, 39, anchor="w", image=self.design.logo)
            x += self.design.logo.width() + 10
        H["title"] = hdr.create_text(x, 38, anchor="w", text="Pixa", font="PixaTitle")
        x += self.design.fonts["PixaTitle"].measure("Pixa") + 20
        H["div"] = hdr.create_line(x, 29, x, 51)
        H["kick"] = hdr.create_text(x + 18, 40, anchor="w", text=T("app.slogan").upper(), font="PixaKicker")
        H["line"] = hdr.create_line(0, 77, 6000, 77)
        right = ttk.Frame(hdr)
        ttk.Checkbutton(right, text=T("chk.dark"), variable=self.dark, style="Switch.TCheckbutton",
                        command=self.toggle_theme).pack(side="right")
        ttk.Button(right, text=T("btn.options"), command=self.open_options).pack(side="right", padx=(0, 18))
        win = hdr.create_window(1200, 39, anchor="e", window=right)
        hdr.bind("<Configure>", lambda e: hdr.coords(win, e.width - 24, 39))

    def tab(self, nb, title):
        f = ttk.Frame(nb)
        nb.add(f, text=title)
        return f

    def card(self, parent, title, **pack):
        c = ttk.Frame(parent, style="Card.TFrame", padding=(16, 12, 16, 14))
        c.pack(fill="x", **pack)
        c.columnconfigure(1, weight=1)
        ttk.Label(c, text=title.upper(), style="Kicker.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        return c

    def folder_row(self, parent, label, var, row):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4, padx=(0, 14))
        ttk.Entry(parent, textvariable=var).grid(row=row, column=1, sticky="we", pady=4)
        ttk.Button(parent, text="…", width=3, command=lambda: self.browse(var)).grid(row=row, column=2, padx=(8, 0))

    def build_batch(self, nb):
        f = self.tab(nb, T("tab.batch"))
        c = self.card(f, T("sec.folders"))
        self.folder_row(c, T("lbl.library"), self.lib, 1)
        self.folder_row(c, T("lbl.project"), self.proj, 2)
        c = self.card(f, T("sec.images"), pady=(12, 0))
        bar = ttk.Frame(c)
        bar.grid(row=1, column=0, columnspan=3, sticky="w")
        ttk.Label(bar, text=T("lbl.format")).pack(side="left", padx=(0, 8))
        ttk.Combobox(bar, textvariable=self.fmt, values=list(eng.TARGET), width=6, state="readonly").pack(side="left")
        self.style_box(bar)
        ttk.Label(bar, text=T("lbl.image_model")).pack(side="left", padx=(20, 8))
        names = self.image_names()
        self.model_box = ttk.Combobox(bar, values=list(names.values()), width=22, state="readonly")
        self.model_box.set(names[self.image_model.get()])
        self.model_box.bind("<<ComboboxSelected>>", lambda _: self.image_model.set(
            list(names)[self.model_box.current()]))
        self.model_box.pack(side="left")

        act = ttk.Frame(f)
        act.pack(fill="x", pady=(16, 8))
        self.btn_start = ttk.Button(act, text=T("btn.start"), style="Accent.TButton", command=self.start_batch)
        self.btn_stop = ttk.Button(act, text=T("btn.stop"), command=self.on_stop, state="disabled")
        self.btn_check = ttk.Button(act, text=T("btn.check"), command=self.check)
        self.btn_redo = ttk.Button(act, text=T("btn.redo"), command=self.start_redo)
        self.btn_start.pack(side="right", ipadx=10)
        self.btn_stop.pack(side="right", padx=8)
        self.btn_check.pack(side="right")
        self.btn_redo.pack(side="right", padx=8)
        self.count, self.progress = self.progress_row(f)

        pc = ttk.Frame(f, style="Card.TFrame", padding=8)
        pc.pack(fill="both", expand=True, pady=(14, 0))
        hold = ttk.Frame(pc, width=PREVIEW[0], height=PREVIEW[1])  # fixed size: nothing jumps with the first image
        hold.pack(expand=True)
        hold.pack_propagate(False)
        self.preview = ttk.Label(hold, text=T("status.no_image"), style="Muted.TLabel", anchor="center")
        self.preview.pack(fill="both", expand=True)

    def progress_row(self, parent):
        """Status text over a progress bar."""
        box = ttk.Frame(parent)
        box.pack(fill="x")
        status = ttk.Label(box, text=T("status.ready"), style="Muted.TLabel")
        status.pack(anchor="w")
        bar = ProgressBar(box, "PixaKicker")
        bar.pack(fill="x", pady=(6, 0))
        return status, bar

    def style_box(self, parent):
        ttk.Label(parent, text=T("lbl.style")).pack(side="left", padx=(20, 8))
        ttk.Combobox(parent, textvariable=self.style, values=[T("opt.library_style"), *self.styles],
                     width=24, state="readonly").pack(side="left")

    def build_reference(self, nb):
        f = self.tab(nb, T("tab.ref"))
        c = self.card(f, T("sec.ref"))
        row = ttk.Frame(c)
        row.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 4))
        for value in ("character", "location"):
            ttk.Radiobutton(row, text=T("opt." + value), variable=self.kind, value=value).pack(side="left", padx=(0, 16))
        self.style_box(row)  # same variable as Batch: references should match the images' style
        for i, (label, var) in enumerate(((T("lbl.name"), self.name), (T("lbl.look"), self.look)), 2):
            ttk.Label(c, text=label).grid(row=i, column=0, sticky="w", pady=4, padx=(0, 14))
            ttk.Entry(c, textvariable=var).grid(row=i, column=1, columnspan=2, sticky="we", pady=4)
        ttk.Label(c, text=T("lbl.desc")).grid(row=4, column=0, sticky="nw", pady=8, padx=(0, 14))
        self.desc = tk.Text(c, height=4, width=20, wrap="word", font="PixaBody", relief="flat", borderwidth=0,
                            highlightthickness=1, padx=10, pady=6)
        self.desc.grid(row=4, column=1, columnspan=2, sticky="we", pady=4)
        act = ttk.Frame(f)
        act.pack(fill="x", pady=(16, 10))
        self.btn_save = ttk.Button(act, text=T("btn.save"), command=self.save_ref, state="disabled")
        self.btn_save.pack(side="right")
        self.btn_gen = ttk.Button(act, text=T("btn.generate"), style="Accent.TButton", command=self.start_variants)
        self.btn_gen.pack(side="right", padx=8)
        self.ref_status = ttk.Label(act, style="Muted.TLabel")
        self.ref_status.pack(side="left")
        grid = ttk.Frame(f, style="Card.TFrame", padding=10)
        grid.pack(fill="x")
        self.cells = []
        self.no_photo = tk.PhotoImage(master=self.root, width=THUMB[0], height=THUMB[1])  # keeps empty cells in shape
        for i in range(4):
            grid.columnconfigure(i, weight=1)
            cell = tk.Label(grid, image=self.no_photo, borderwidth=0, highlightthickness=3)
            cell.grid(row=0, column=i)
            cell.bind("<Button-1>", lambda e, i=i: self.select(i))
            self.cells.append(cell)

    def build_chapters(self, nb):
        f = self.tab(nb, T("tab.chapters"))
        c = self.card(f, T("sec.folders"))
        self.folder_row(c, T("lbl.chapters"), self.chdir, 1)
        # same variables as the Batch tab: prompts.txt written here is what Batch reads
        self.folder_row(c, T("lbl.library_cast"), self.lib, 2)
        self.folder_row(c, T("lbl.images_prompts"), self.proj, 3)
        ttk.Label(c, text=T("lbl.shared"), style="Muted.TLabel").grid(row=4, column=1, columnspan=2, sticky="w")
        c = self.card(f, T("sec.prompts"), pady=(12, 0))
        bar = ttk.Frame(c)
        bar.grid(row=1, column=0, columnspan=3, sticky="w")
        for label, box, opts in ((T("lbl.from"), ttk.Spinbox, dict(textvariable=self.ch_from, from_=1, to=99999, width=6)),
                                 (T("lbl.to"), ttk.Spinbox, dict(textvariable=self.ch_to, from_=1, to=99999, width=6)),
                                 (T("lbl.wpi"), ttk.Entry, dict(textvariable=self.wpi, width=6)),
                                 (T("lbl.model"), ttk.Label, dict(textvariable=self.text_model))):
            ttk.Label(bar, text=label).pack(side="left", padx=(0, 8))
            box(bar, **opts).pack(side="left", padx=(0, 18))
        act = ttk.Frame(f)
        act.pack(fill="x", pady=(16, 8))
        self.btn_cast = ttk.Button(act, text=T("btn.cast"), style="Accent.TButton",
                                   command=lambda: self.start_chapters("cast"))
        self.btn_refs = ttk.Button(act, text=T("btn.refs"), style="Accent.TButton", command=self.start_refs)
        self.btn_write = ttk.Button(act, text=T("btn.write"), style="Accent.TButton",
                                    command=lambda: self.start_chapters("prompts"))
        self.btn_chstop = ttk.Button(act, text=T("btn.stop"), command=self.on_stop, state="disabled")
        for b in (self.btn_cast, self.btn_refs, self.btn_write):
            b.pack(side="left", padx=(0, 8))
        self.btn_chstop.pack(side="right")
        self.chstatus, self.chprogress = self.progress_row(f)

    # ---- design and language ----
    def apply_theme(self):
        dark = self.dark.get()
        c = self.design.apply(dark)
        hdr, H = self.header, self.hdr
        hdr.configure(background=c["bg"])
        aura = self.design.aura["dark" if dark else "light"]
        if aura:
            hdr.itemconfigure(H["aura"], image=aura)
        for item, colour in (("title", "fg"), ("div", "line2"), ("kick", "gold_text"), ("line", "line")):
            hdr.itemconfigure(H[item], fill=c[colour])
        for bar in (self.progress, self.chprogress):
            bar.recolor(c)
        self.colour_text(self.desc, c)
        if self.problem_win and self.problem_win.winfo_exists():
            self.colour_text(self.problem_text, c)
        for win in (self.problem_win, self.opt_win, self.err_win, self.cost_win):
            if win and win.winfo_exists():
                win.configure(background=c["bg"])
                dark_titlebar(win, dark)
        for cell in self.cells:
            cell.configure(background=c["bg3"])
        self.mark_cells()

    def colour_text(self, widget, c):
        widget.configure(background=c["field_fill"], foreground=c["fg"], insertbackground=c["fg"],
                         selectbackground=c["select"], selectforeground=c["fg"],
                         highlightbackground=c["line2"], highlightcolor=c["gold"])

    def mark_cells(self):
        """Gold frame around the chosen image."""
        c = THEMES["dark" if self.dark.get() else "light"]
        for k, cell in enumerate(self.cells):
            cell.configure(highlightbackground=c["gold"] if k == self.selected else c["bg2"])

    def toggle_theme(self):
        self.apply_theme()
        self.save_cfg()

    def change_lang(self, _e=None):
        code = UI_LANGS[self.lang_box.current()][0]
        if code == ui_lang() or self.busy:
            return
        desc = self.desc.get("1.0", "end-1c")
        tab = self.nb.index("current")
        done = [b.target for b in (self.progress, self.chprogress)]
        if self.style.get() not in self.styles:
            self.style.set("")  # build() enters the name in the new language
        self.cfg["lang"] = set_ui_lang(code)
        self.build()
        self.desc.insert("1.0", desc)
        for b, value in zip((self.progress, self.chprogress), done):
            b.set(value)
        if self.preview_photo:
            self.preview.configure(image=self.preview_photo, text="")
        for cell, photo in zip(self.cells, self.photos):
            cell.configure(image=photo)
        if self.selected is not None:
            self.btn_save.configure(state="normal")
        self.nb.select(tab)
        self.save_cfg()
        self.open_options()  # build() closed it

    # ---- helpers (main thread only) ----
    def browse(self, var):
        d = filedialog.askdirectory(initialdir=var.get() or None)
        if d:
            var.set(d)
            if var is self.chdir:
                self.refresh_range()

    def refresh_range(self):
        try:
            n = len(chp.list_chapters(Path(self.chdir.get())))
        except (OSError, ValueError):
            n = 0
        self.ch_from.set("1")
        self.ch_to.set(str(n))

    def image_names(self) -> dict[str, str]:
        """Image models as shown; settings.json keeps the keys."""
        return {MODEL_FLUX3: T("opt.flux3"), MODEL_FLUX2: T("opt.flux2")} | {
            k: p.name for k, p in onl.IMAGE_PROVIDERS.items()}

    def on_model_change(self):
        self.model_box.set(self.image_names()[self.image_model.get()])
        if self.gen_fn is not None and self.gen_model != self.image_model.get():
            self.gen_fn = None
            eng._free_vram()
            self.say(T("log.model_changed"))

    def ollama_model(self) -> str:
        return self.model.get().strip() or chp.DEFAULT_MODEL

    def image_setup(self):
        """Main thread: (image model, captioner). Only FLUX 3 uses the Ollama prompt upsampler."""
        im = self.image_model.get()
        if im in onl.PROVIDERS:  # made anew for every run: model and key may have changed
            log = "chlog" if self.chapter_run else "log"
            self.gen_fn = chp.patient(
                onl.make_online_image(im, self.image_models[im].get().strip(), self.keys[im].get().strip()),
                self.stop, lambda s: self.q.put((log, s)))
            self.gen_model = im
            return im, None
        cap = chp.make_captioner(
            self.ollama_model(), DATA_DIR / "captions_cache.json",
            before_ask=lambda: getattr(self.gen_fn, "offload", lambda: None)()) if im == MODEL_FLUX3 else None
        return im, cap

    def on_error(self, exc_type, exc, tb):
        self.show_error(exc)
        if self.busy and not (self.worker and self.worker.is_alive()):
            self.set_busy(False)  # no worker left to send "idle": never leave the buttons disabled
            self.show_problems()

    def on_stop(self):
        self.stop.set()
        if self.chapter_run:
            self.chsay(T("log.stopping_chapter"))
        else:
            self.say(T("log.stopping"))

    def note(self, label, text: str, step: str = "", left: str = ""):
        """The log runs in the background (pixa.log); the window shows only the newest line of it."""
        try:
            with open(RUN_LOG, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')}  {text}\n")
        except OSError:
            pass
        if label:
            line = step + text.split("\n")[0]
            label.configure(text=(line if len(line) <= 120 else line[:119] + "…") + left)
        if isinstance(text, Problem):
            self.problems.append(text)

    def say(self, text: str, left: str = ""):
        self.note(self.count, text, left=left)

    def chsay(self, text: str, step: str = "", left: str = ""):
        self.note(self.chstatus, text, step, left)

    def chfail(self, text: str):
        """A chapter job that cannot start."""
        self.chsay(Problem(text))
        self.show_problems()

    def show_problems(self):
        """Window with all problems since the last call, to read and copy. Nothing to report: no window."""
        if not self.problems:
            return
        text, self.problems = "\n".join(self.problems), []
        try:
            with open(PROBLEM_LOG, "a", encoding="utf-8") as f:
                f.write(f"--- {time.strftime('%Y-%m-%d %H:%M')}\n{text}\n\n")
        except OSError:
            pass
        if self.problem_win:
            self.problem_win.destroy()
        win, box = self.window("PIXA")
        self.problem_win = win
        win.resizable(True, True)
        ttk.Label(box, text=T("sec.problems").upper(), style="Kicker.TLabel").pack(anchor="w", pady=(0, 8))
        row = ttk.Frame(box)
        row.pack(side="bottom", fill="x", pady=(14, 0))

        def copy():
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
            b_copy.configure(text=T("status.copied") + " ✓")
        b_copy = ttk.Button(row, text=T("btn.copy"), style="Accent.TButton", command=copy)
        b_copy.pack(side="right")
        ttk.Button(row, text=T("btn.close"), command=win.destroy).pack(side="right", padx=8)
        ttk.Button(row, text=T("btn.report"), command=lambda: self.open_report(
            f"{text[:4000]}\n\n{self.log_tail()}")).pack(side="left")
        t = self.problem_text = tk.Text(box, height=14, width=84, font="PixaMono", wrap="word", relief="flat",
                                        borderwidth=0, highlightthickness=1, padx=10, pady=8)
        sb = ttk.Scrollbar(box, command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=(6, 0))
        t.pack(fill="both", expand=True)
        t.insert("1.0", text)
        t.configure(state="disabled")
        t.bind("<Button-1>", lambda e: t.focus_set())  # so that marking and Ctrl+C work in the read-only text
        self.colour_text(t, THEMES["dark" if self.dark.get() else "light"])
        self.place(win)

    def window(self, title):
        """A small hidden window in the design of PIXA; place() shows it."""
        win = tk.Toplevel(self.root, background=THEMES["dark" if self.dark.get() else "light"]["bg"])
        win.withdraw()
        win.title(title)
        win.resizable(False, False)
        box = ttk.Frame(win, padding=(22, 18, 22, 18))
        box.pack(fill="both", expand=True)
        return win, box

    def place(self, win, close=None):
        win.bind("<Escape>", lambda e: (close or win.destroy)())
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        win.geometry(f"+{(win.winfo_screenwidth() - w) // 2}+{(win.winfo_screenheight() - h) // 3}")
        dark_titlebar(win, self.dark.get())
        win.deiconify()
        win.attributes("-topmost", True)  # in front once, even if PIXA is minimised
        win.after(300, lambda: win.attributes("-topmost", False))

    # ---- options ----
    def show_text_model(self):
        """Name of the text model on the Chapters tab."""
        p = self.provider.get()
        self.text_model.set(f"{self.ollama_model()} (Ollama)" if p == "ollama" else
                            f"{self.models[p].get().strip()} ({onl.PROVIDERS[p].name})")

    def open_options(self):
        if self.opt_win and self.opt_win.winfo_exists():
            self.opt_win.lift()
            self.opt_win.focus_force()
            return
        win, body = self.window(T("opt.title"))
        self.opt_win = win
        win.transient(self.root)

        def section(title):
            ttk.Label(body, text=title.upper(), style="Kicker.TLabel").pack(anchor="w", pady=(0, 6))
            f = ttk.Frame(body, style="Card.TFrame", padding=(16, 12, 16, 14))
            f.pack(fill="x", pady=(0, 16))
            return f

        f = section(T("opt.lang_section") + ("" if ui_lang() == "en" else " / Language"))
        ttk.Label(f, text=T("opt.ui_lang")).pack(side="left")
        self.lang_box = ttk.Combobox(f, values=[n for _, n in UI_LANGS], width=22,
                                     state="disabled" if self.busy else "readonly")
        self.lang_box.set(dict(UI_LANGS)[ui_lang()])
        self.lang_box.bind("<<ComboboxSelected>>", self.change_lang)
        self.lang_box.pack(side="left", padx=10)

        self.model_section(win, section(T("lbl.model").rstrip(" :：")), images=False)
        self.model_section(win, section(T("lbl.image_model").rstrip(" :：")), images=True)
        warn = ttk.Frame(body)
        warn.pack(fill="x", pady=(0, 16))
        ttk.Button(warn, text=T("btn.costs"), command=self.open_costs).pack(side="right", padx=(16, 0))
        ttk.Label(warn, text="⚠  " + T("opt.cost_warn"), style="Warn.TLabel", wraplength=430, justify="left").pack(side="left")

        def close():
            self.save_cfg()
            win.destroy()
        row = ttk.Frame(body)
        row.pack(fill="x")
        ttk.Label(row, text=f"PIXA {APP_VERSION}", style="Muted.TLabel").pack(side="left")
        ttk.Button(row, text=T("btn.close"), style="Accent.TButton", command=close).pack(side="right")
        ttk.Button(row, text=T("btn.report_option"), command=self.open_report).pack(side="right", padx=(16, 8))
        cardify(win)
        win.protocol("WM_DELETE_WINDOW", close)
        self.place(win, close)

    def open_costs(self):
        """Calculator: what the chapters and images would cost with every online model."""
        if self.cost_win and self.cost_win.winfo_exists():
            self.cost_win.lift()
            self.cost_win.focus_force()
            return
        try:  # filled in from the chosen chapters; every number can be changed
            a, b = int(self.ch_from.get()), int(self.ch_to.get())
            chapters = chp.list_chapters(Path(self.chdir.get()))[max(a, 1) - 1:b] if self.chdir.get().strip() else []
        except (OSError, ValueError):
            chapters = []
        words = sum(len(c.text.split()) for c in chapters)
        per_word = sum(len(c.text) for c in chapters) / words if words else 6  # characters
        win, body = self.window(T("cost.title"))
        self.cost_win = win
        win.transient(self.root)
        f = ttk.Frame(body, style="Card.TFrame", padding=(16, 12, 16, 14))
        f.pack(fill="x", pady=(0, 14))
        fields = [tk.StringVar(value=str(v)) for v in (len(chapters) or 100, round(words / len(chapters)) if words else 1500,
                                                       self.wpi.get())]
        for label, var in zip(("cost.chapters", "cost.words", "lbl.wpi"), fields):
            ttk.Label(f, text=T(label)).pack(side="left", padx=(0, 8))
            ttk.Entry(f, textvariable=var, width=7).pack(side="left", padx=(0, 18))
        total = ttk.Label(f, width=22)
        total.pack(side="left")
        tables = ttk.Frame(body)
        tables.pack(fill="x")
        cells = []  # (label, function of (chapters, characters, images) -> US dollars)

        def table(title, heads, rows):
            f = ttk.Frame(tables, style="Card.TFrame", padding=(16, 12, 16, 14))
            f.pack(side="left", anchor="n", padx=(0, 14) if len(heads) > 1 else 0)
            ttk.Label(f, text=title.rstrip(" :：").upper(), style="Kicker.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))
            for i, head in enumerate(heads, 1):
                ttk.Label(f, text=head, style="Muted.TLabel").grid(row=0, column=i, sticky="e", padx=(18, 0), pady=(0, 6))
            for r, (name, costs) in enumerate(rows, 1):
                ttk.Label(f, text=name).grid(row=r, column=0, sticky="w")
                for i, cost in enumerate(costs, 1):
                    cell = ttk.Label(f, width=9, anchor="e")
                    cell.grid(row=r, column=i, sticky="e", padx=(18, 0))
                    cells.append((cell, cost))
        free = lambda n, chars, images: 0
        text = lambda p, m, step: lambda n, chars, images: onl.estimate(p, m, n, chars, step, images)
        table(T("lbl.model"), (T("btn.cast"), T("btn.write")), [("Ollama", (free, free))] + [
            (m if "/" in m else f"{p.name.split(' (')[0]}: {m}", (text(k, m, "cast"), text(k, m, "prompts")))
            for k, p in onl.PROVIDERS.items() for m in p.prices])
        table(T("lbl.image_model"), (T("sec.images"),), [("FLUX", (free,))] + [
            (m if "/" in m else f"{p.name.split(' (')[0]}: {m}", (lambda n, chars, images, k=k, m=m: onl.estimate_images(k, m, images),))
            for k, p in onl.IMAGE_PROVIDERS.items() for m in p.images])

        def update(*_):
            try:
                n, per_chapter, wpi = (int(v.get()) for v in fields)
                if min(n, per_chapter, wpi) < 1:
                    raise ValueError
            except ValueError:
                total.configure(text="")
                for cell, _cost in cells:
                    cell.configure(text="–")
                return
            images = n * max(1, round(per_chapter / wpi))
            total.configure(text=T("cost.images", count=images))
            for cell, cost in cells:
                usd = cost(n, n * per_chapter * per_word, images)
                cell.configure(text="$0" if not usd else f"${max(usd, 0.01):,.{2 if usd < 10 else 0}f}")
        for var in fields:
            var.trace_add("write", update)
        update()
        ttk.Label(body, text=T("cost.note", date=onl.PRICES_FROM), style="Warn.TLabel", wraplength=820, justify="left").pack(
            anchor="w", pady=(14, 0))
        ttk.Button(body, text=T("btn.close"), style="Accent.TButton", command=win.destroy).pack(anchor="e", pady=(12, 0))
        cardify(win)
        self.place(win)

    def model_section(self, win, f, images: bool):
        """Provider, API key and model for the texts or for the images. A key belongs to its provider: both
        sections show the same one."""
        f.columnconfigure(1, weight=1)
        chosen = self.image_model if images else self.provider
        models = self.image_models if images else self.models
        names = self.image_names() if images else {"ollama": "Ollama"} | {k: p.name for k, p in onl.PROVIDERS.items()}
        prov = ttk.Combobox(f, values=list(names.values()), width=30,
                            state="disabled" if images and self.busy else "readonly")
        if images:
            self.image_box = prov
        prov.set(names[chosen.get()])
        key = ttk.Entry(f, show="•", width=48)
        load = ttk.Button(f, text=T("btn.load_models"))
        model = ttk.Combobox(f, width=36)
        key_label, model_label = ttk.Label(f, text=T("lbl.api_key")), ttk.Label(f, text=T("lbl.model_name"))
        for row, label, field in ((0, ttk.Label(f, text=T("lbl.provider")), prov), (1, key_label, key),
                                  (2, model_label, model)):
            label.grid(row=row, column=0, sticky="w")
            field.grid(row=row, column=1, sticky="we" if field is key else "w", padx=10, pady=3)
        load.grid(row=1, column=2)
        info = ttk.Label(f, style="Muted.TLabel", wraplength=600, justify="left")
        info.grid(row=3, column=0, columnspan=3, sticky="nw", pady=(6, 0))

        def show(p):
            online = p in onl.PROVIDERS
            for w in (key_label, key, load, *((model_label, model) if images else ())):
                w.grid() if online else w.grid_remove()
            scope = T("opt.scope", cast=T("btn.cast"), write=T("btn.write"))
            if online:
                key.configure(textvariable=self.keys[p])
                known = onl.PROVIDERS[p].images if images else onl.PROVIDERS[p].prices
                model.configure(textvariable=models[p], values=self.model_lists.get((p, images)) or list(known))
                where = T("opt.help_gemini") if p == "gemini" else T("opt.help_key", url=onl.PROVIDERS[p].keys_at)
                info.configure(text=f"{where}\n{T("opt.images_online") if images else T("opt.key_note") + chr(10) + scope}")
            elif images:
                info.configure(text=T("opt.help_flux"))
            else:
                model.configure(textvariable=self.model, values=[chp.DEFAULT_MODEL])
                info.configure(text=f"{T("opt.help_ollama")}\n{scope}")

        def pick(_e=None):
            chosen.set(list(names)[prov.current()])
            show(chosen.get())
        prov.bind("<<ComboboxSelected>>", pick)

        def loaded(p, found, error):
            if found:
                self.model_lists[p, images] = found
            if win.winfo_exists():
                load.configure(state="normal")
                if chosen.get() == p:
                    show(p)
                    info.configure(text=error or T("status.models", count=len(found)))

        def load_models():
            p, k = chosen.get(), self.keys[chosen.get()].get().strip()

            def work():
                found, error = [], ""
                try:
                    found = onl.list_models(p, k, images)
                except Exception as e:
                    error = str(e) or type(e).__name__
                self.q.put(("call", loaded, p, found, error))
            load.configure(state="disabled")
            info.configure(text=T("status.loading"))
            threading.Thread(target=work, daemon=True).start()
        load.configure(command=load_models)
        # room for the longest help text and the key row, so the window never changes its size
        heights = []
        for p in names:
            show(p)
            win.update_idletasks()
            heights.append(info.winfo_reqheight())
        for i in (1, 2):
            f.rowconfigure(i, minsize=load.winfo_reqheight() + 6)
        f.rowconfigure(3, minsize=max(heights) + 6)
        f.columnconfigure(0, minsize=key_label.winfo_reqwidth())
        f.columnconfigure(2, minsize=load.winfo_reqwidth())
        show(chosen.get())

    # ---- errors and reports ----
    def log_tail(self) -> str:
        try:
            return "\n".join(RUN_LOG.read_text(encoding="utf-8").splitlines()[-40:])
        except OSError:
            return ""

    def show_error(self, exc: BaseException):
        """An unexpected error: short message with the choice to send a report."""
        logged = eng.append_error_log(ERROR_LOG, exc)
        if self.err_win and self.err_win.winfo_exists():
            return  # one window is enough; the log has every error
        details = "".join(traceback.format_exception(exc))
        win, box = self.window(T("err.title"))
        self.err_win = win
        text = f"{type(exc).__name__}: {exc}".splitlines()[0][:200]
        where = T("err.details" if logged else "err.no_log", file=ERROR_LOG)
        ttk.Label(box, text=f"{text}\n\n{where}", wraplength=460, justify="left").pack(anchor="w", pady=(0, 18))
        ttk.Button(box, text=T("btn.close"), style="Accent.TButton", command=win.destroy).pack(side="right")
        ttk.Button(box, text=T("btn.report"), command=lambda: (win.destroy(), self.open_report(details))).pack(
            side="right", padx=(24, 8))
        self.place(win)

    def open_report(self, error=""):
        c = THEMES["dark" if self.dark.get() else "light"]
        win, body = self.window(T("report.title"))

        def box(label, content=""):
            ttk.Label(body, text=label).pack(anchor="w", pady=(0, 4))
            f = ttk.Frame(body)
            f.pack(fill="x", pady=(0, 12))
            t = tk.Text(f, height=7, width=72, wrap="word", undo=True, font="PixaBody", padx=10, pady=8,
                        relief="flat", borderwidth=0, highlightthickness=1)
            self.colour_text(t, c)
            sb = ttk.Scrollbar(f, command=t.yview)
            t.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            t.pack(side="left", fill="both", expand=True)
            t.insert("1.0", content)
            t.bind("<Tab>", lambda e: (t.tk_focusNext().focus_set(), "break")[1])  # keyboard: on to the buttons
            return t
        text = box(T("report.describe"))
        info = box(T("report.details"), report_details(error, {
            str(DATA_DIR): "<data>", str(EXE_DIR): "<PIXA>", self.lib.get(): "<library>", self.proj.get(): "<images>", self.chdir.get(): "<chapters>"}))

        def limit(_e):  # the website accepts 5000 characters
            if len(text.get("1.0", "end-1c")) > 5000:
                text.delete("1.0+5000c", "end")
                self.root.bell()
        text.bind("<KeyRelease>", limit)
        text.bind("<<Paste>>", lambda e: self.root.after_idle(limit, e), add="+")
        ttk.Label(body, text=T("report.note"), style="Muted.TLabel", wraplength=540, justify="left").pack(anchor="w")

        def done(failed):
            if failed:
                self.note(None, f"Report not sent: {failed}")
            if win.winfo_exists():
                b_send.configure(state="normal")
                messagebox.showinfo(T("report.title"), T("report.send_failed" if failed else "report.sent"), parent=win)
                if not failed:
                    win.destroy()
            elif failed:  # closed while sending: only a failure is worth a message
                messagebox.showinfo(T("report.title"), T("report.send_failed"), parent=self.root)

        def send():
            said, tech = text.get("1.0", "end").strip(), info.get("1.0", "end").strip()
            if not said and not (error and tech):
                messagebox.showinfo(T("report.title"), T("report.empty"), parent=win)
                return
            title = f"PIXA {APP_VERSION}: {(said or T('err.title')).splitlines()[0][:80]}"
            b_send.configure(state="disabled")
            threading.Thread(target=lambda: self.q.put(("call", done, send_report(title, said, tech))), daemon=True).start()
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(16, 0))
        b_send = ttk.Button(row, text=T("btn.report_send"), style="Accent.TButton", command=send)
        b_send.pack(side="right")
        ttk.Button(row, text=T("btn.cancel"), command=win.destroy).pack(side="left")
        self.place(win)
        win.grab_set()
        text.focus_set()

    def set_busy(self, busy: bool):
        self.busy = busy
        st = "disabled" if busy else "normal"
        for b in (self.btn_check, self.btn_redo, self.btn_start, self.btn_gen, self.btn_cast, self.btn_refs, self.btn_write):
            b.configure(state=st)
        for b in (self.model_box, *([self.lang_box, self.image_box] if self.opt_win and self.opt_win.winfo_exists() else [])):
            b.configure(state="disabled" if busy else "readonly")
        for b in (self.btn_stop, self.btn_chstop):
            b.configure(state="normal" if busy else "disabled")

    def ready(self, count: int) -> bool:
        """Before any worker starts: GPU check, Ollama check (FLUX 3) and download consent, or key and cost (online).
        count: images to make."""
        if self.busy:
            return False
        im = self.image_model.get()
        if im in onl.PROVIDERS:
            name, model = onl.PROVIDERS[im].name, self.image_models[im].get().strip()
            if not self.keys[im].get().strip() or not model:
                messagebox.showerror("PIXA", T("err.no_key", name=name))
                self.open_options()
                return False
            return not count or messagebox.askyesno("PIXA", T(
                "ask.images", count=count, name=name, model=model, price=self.price(onl.estimate_images(im, model, count))))
        flux3 = self.image_model.get() == MODEL_FLUX3
        if self.gen_fn is None:
            err = eng.check_gpu()
            if err:
                messagebox.showerror("PIXA", err)
                return False
        if flux3:  # checked on every start: Ollama may have been closed since the last run
            model = self.ollama_model()
            running, installed = chp.check_ollama(model)
            if not running:
                messagebox.showerror("PIXA", T("err.ollama_flux3"))
                return False
            if not installed:
                messagebox.showerror("PIXA", T("err.ollama_missing", model=model, cast=T("btn.cast")))
                return False
        if self.gen_fn is not None:
            return True
        if flux3:
            if not eng.flux3_is_downloaded(flux3_models()):
                return messagebox.askyesno(
                    "PIXA", T("ask.flux3", gb=eng.FLUX3_DOWNLOAD_GB, folder=MODELS_DIR))
        elif not eng.model_is_downloaded(MODELS_DIR):
            return messagebox.askyesno("PIXA", T("ask.flux2", repo=eng.MODEL_ID, folder=MODELS_DIR))
        return True

    def prepare(self):
        """Check prompts.txt; return (jobs, style, out_dir) or None (the caller shows the problems)."""
        lib, out = Path(self.lib.get()), Path(self.proj.get())
        if not self.lib.get().strip() or not lib.is_dir():
            self.say(Problem(T("err.library")))
            return None
        prompts = out / "prompts.txt"
        if not self.proj.get().strip() or not prompts.is_file():
            self.say(Problem(T("err.no_prompts", folder=out)))
            return None
        try:
            jobs, errors, notes = parse_prompts(read_lines(prompts), lib)
            style = pick_style(self.style.get(), self.styles, lib)
        except OSError as e:
            self.say(Problem(T("err.read", error=e)))
            return None
        for n in notes:
            self.say(Problem(T("log.note", text=n)))
        if errors:
            head = T("err.problems", count=len(errors))
            for line in (head, *("  " + e for e in errors)):
                self.say(Problem(line))
            self.count.configure(text=head)
            return None
        self.say(T("log.prompts_ok", count=len(jobs), style=self.style.get() if style else T("word.no_style"),
                   max=MAX_REFS))
        return jobs, style, out

    def check(self):
        self.prepare()
        self.show_problems()

    def run_worker(self, target):
        def run():
            keep_awake(True)
            try:
                target()
            finally:
                keep_awake(False)

        self.save_cfg()  # now, not only on closing: a crash or restart at night must not lose the folders
        self.eta = Eta()
        self.set_busy(True)
        self.stop.clear()
        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    # ---- worker side: only posts to the queue, never touches widgets ----
    def load_gen(self, im):
        if self.gen_fn is not None and self.gen_model != im:  # model was switched: free the old pipeline first
            self.gen_fn = None
            eng._free_vram()
        if self.gen_fn is None:
            if im == MODEL_FLUX3:
                if not eng.flux3_is_downloaded(flux3_models()):
                    self.q.put(("log", T("log.flux3_download", gb=eng.FLUX3_DOWNLOAD_GB)))
                    try:
                        eng.download_flux3(MODELS_DIR)
                    except Exception as e:
                        raise OSError(T("err.flux3_download", error=e)) from e
                self.q.put(("log", T("log.flux3_load")))
                self.gen_fn = eng.make_gen_fn_flux3(eng.load_pipeline_flux3(flux3_models()))
            else:
                self.q.put(("log", T("log.flux2_load")))
                self.gen_fn = eng.make_gen_fn(eng.load_pipeline(MODELS_DIR))
            self.gen_model = im

    def batch_worker(self, jobs, style, out, fmt, im, cap, redo):
        try:
            self.load_gen(im)
            res = eng.run_batch(jobs, out, style, fmt, self.gen_fn, self.stop,
                                lambda i, n, path, msg: self.q.put(("progress", i, n, path, msg)), captioner=cap,
                                redo=redo)
            for w in res.warnings:
                self.q.put(("log", Problem(T("log.warning", text=w))))
            tail = T("word.stopped") if self.stop.is_set() else ""
            self.q.put(("log", T("log.finished", tail=tail, done=res.done, skipped=res.skipped, failed=res.failed)))
        except Exception as e:
            self.q.put(("log", Problem(T("log.error", error=f"{type(e).__name__}: {e}"))))
        self.q.put(("idle",))

    def variants_worker(self, desc, style, im, cap):
        msg = None
        try:
            self.load_gen(im)
            self.q.put(("variants", eng.make_variants(self.gen_fn, desc, style, captioner=cap)))
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
        if msg:  # after the except block so the traceback no longer holds tensors
            eng._free_vram()
            self.q.put(("log", Problem(T("log.error", error=msg))))
            self.q.put(("refstatus", T("status.gen_failed")))
        self.q.put(("idle",))

    def chapters_worker(self, step, chapters, lib, prompts, wpi, model, pull, online=None):
        """online: the chat of an online provider; without it the local Ollama model writes the texts."""
        start, share = 0, 0.8 if step == "cast" else 1  # one bar for reading the chapters and combining the looks

        def progress(i, n, msg):
            self.q.put(("chprogress", i, n, msg, start + share * i / max(n, 1), True))

        try:
            try:
                if pull:
                    self.q.put(("chlog", T("log.pull", model=model)))
                    chp.pull_model(model, lambda s: self.q.put(("chstatus", s)))
                chat = online or chp.make_chat(model)
                cast_path = lib / "cast.txt"
                if step == "cast" or online:  # online, "too many requests" is normal: wait and go on
                    chat = chp.patient(chat, self.stop, lambda s: self.q.put(("chlog", s)))
                if step == "cast":
                    hits = chp.find_cast(chapters, chat, self.stop, progress,
                                         notes=lib / chp.NOTES_NAME, model=model)
                    if self.stop.is_set():  # looks from half the story would stay in cast.txt for good
                        self.q.put(("chlog", T("log.cast_stopped", cast=T("btn.cast"))))
                        return
                    self.q.put(("chlog", T("log.combining")))
                    start, share = 0.8, 0.2
                    self.q.put(("neweta",))  # one look takes longer than one chapter
                    existing = {e.name.casefold() for e in chp.read_cast(cast_path)}  # never rewritten
                    # most frequent names first: each one is saved as soon as it is done
                    hits = dict(sorted(hits.items(), key=lambda kv: (-kv[1].chapters, kv[0])))
                    undone = [hits.pop(k).name for k in
                              chp.merge_looks(hits, chat, self.stop, progress, skip=existing,
                                              on_done=lambda k: chp.update_cast(cast_path, {k: hits[k]}))]
                    chp.update_cast(cast_path, hits)  # names without any note
                    n = len({e.name.casefold() for e in chp.read_cast(cast_path)} - existing)
                    tail = T("word.stopped") if self.stop.is_set() else ""
                    self.q.put(("chlog", T("log.cast_done", count=n, tail=tail)))
                    if undone:
                        more = T("word.more", count=len(undone) - 20) if len(undone) > 20 else ""
                        msg = T("log.cast_undone", names=", ".join(undone[:20]), more=more, cast=T("btn.cast"))
                        self.q.put(("chlog", msg if self.stop.is_set() else Problem(msg)))
                else:
                    n = chp.write_prompts(chapters, prompts, chp.library_names(lib), chp.read_cast(cast_path),
                                          wpi, chat, self.stop, progress, library=lib)
                    tail = T("word.stopped") if self.stop.is_set() else ""
                    self.q.put(("chlog", T("log.prompts_done", tail=tail, count=n)))
            except (chp.ChapterError, chp.ProviderError) as e:
                self.q.put(("chlog", Problem(e)))
                if step == "cast":
                    self.q.put(("chlog", T("log.notes_saved", cast=T("btn.cast"))))
            except Exception as e:
                self.q.put(("chlog", Problem(T("log.error", error=f"{type(e).__name__}: {e}"))))
        finally:
            try:
                if not online:
                    chp.unload_model(model)  # give the GPU back to PIXA
            finally:
                self.q.put(("idle",))

    # ---- actions ----
    def refs_worker(self, entries, lib, style, im, cap):
        try:
            if self.gen_fn is None:
                self.q.put(("chlog", T("log.flux3_load" if im == MODEL_FLUX3 else "log.flux2_load")))
            self.load_gen(im)

            def progress(i, n, path, msg):
                self.q.put(("chprogress", i, n, msg, i / max(n, 1), path is not None))

            res = eng.make_references(entries, lib, style, self.gen_fn, self.stop, progress, captioner=cap)
            tail = T("word.stopped") if self.stop.is_set() else ""
            self.q.put(("chlog", T("log.refs_done", tail=tail, done=res.done, skipped=res.skipped, failed=res.failed)))
        except Exception as e:
            self.q.put(("chlog", Problem(T("log.error", error=f"{type(e).__name__}: {e}"))))
        self.q.put(("idle",))

    def start_refs(self):
        if self.busy:
            return
        lib = self.lib.get().strip()
        if not lib or not Path(lib).is_dir():
            self.chfail(T("err.library"))
            return
        try:
            entries = chp.read_cast(Path(lib) / "cast.txt")
        except (OSError, ValueError) as e:
            self.chfail(T("err.read_cast", error=e))
            return
        if not entries:
            self.chfail(T("err.no_cast", cast=T("btn.cast")))
            return
        missing = sum(find_ref(Path(lib), e.name, None if e.look_name == "default" else e.look_name)[0] is None for e in entries)
        if not self.ready(missing):
            return
        style = pick_style(self.style.get(), self.styles, Path(lib))
        self.chapter_run = True  # Stop reports in the Chapters log
        self.chprogress.set(0)
        self.chsay(T("log.refs_start", count=len(entries), style=self.style.get()))
        im, cap = self.image_setup()
        self.ollama_run = self.ollama_model()
        self.run_worker(lambda: self.refs_worker(entries, Path(lib), style, im, cap))

    def start_chapters(self, step):
        if self.busy:
            return
        lib, proj = self.lib.get().strip(), self.proj.get().strip()
        if not lib or not Path(lib).is_dir():
            self.chfail(T("err.library"))
            return
        if step == "prompts" and (not proj or not Path(proj).is_dir()):
            self.chfail(T("err.project"))
            return
        try:
            chapters = chp.list_chapters(Path(self.chdir.get())) if self.chdir.get().strip() else []
        except (OSError, ValueError) as e:
            self.chfail(T("err.read_chapters", error=e))
            return
        if not chapters:
            self.chfail(T("err.no_chapters"))
            return
        try:
            wpi = int(self.wpi.get())
            if wpi < 50:
                raise ValueError
        except ValueError:
            self.chfail(T("err.wpi"))
            return
        try:
            a, b = int(self.ch_from.get()), int(self.ch_to.get())
            if not 1 <= a <= b <= len(chapters):
                raise ValueError
        except ValueError:
            self.chfail(T("err.range", count=len(chapters)))
            return
        sel = chapters[a - 1:b]  # widgets are read here; the worker only gets plain values
        provider, online, pull = self.provider.get(), None, False
        if provider == "ollama":
            model = self.ollama_model()
            running, installed = chp.check_ollama(model)
            if not running:
                messagebox.showerror("PIXA", T("err.ollama_off"))
                return
            pull = not installed
            if pull and not messagebox.askyesno("PIXA", T("ask.pull", model=model)):
                return
        else:
            model, key = self.models[provider].get().strip(), self.keys[provider].get().strip()
            if not key or not model:
                messagebox.showerror("PIXA", T("err.no_key", name=onl.PROVIDERS[provider].name))
                self.open_options()
                return
            online = onl.make_online_chat(provider, model, key)
        prompts = Path(proj) / "prompts.txt"
        ans = True
        if step == "prompts" and prompts.is_file():
            ans = messagebox.askyesnocancel("PIXA", T("ask.prompts_exist"))
            if ans is None:
                return
        if online and not self.accept_cost(provider, model, sel, step, wpi, prompts if ans else None):
            return
        if not ans:  # Overwrite
            try:
                chp.backup_prompts(prompts)
                eng.retire_images(prompts.parent)
                prompts.write_text("", encoding="utf-8")
                timeline = prompts.with_name(chp.TIMELINE_NAME)
                if timeline.is_file():
                    timeline.write_text("", encoding="utf-8")
            except OSError as e:
                self.chfail(T("err.backup", error=e))
                return
        if self.gen_fn is not None and self.gen_model not in onl.PROVIDERS and not online:  # FLUX holds ~8-12 GB VRAM; Ollama would spill to CPU
            self.gen_fn = self.gen_model = None
            eng._free_vram()
            self.chsay(T("log.released"))
        self.chapter_run = True
        self.chprogress.set(0)
        self.ollama_run = "" if online else model
        name = f"{provider}/{model}" if online else model  # part of the key of the saved notes
        self.run_worker(lambda: self.chapters_worker(step, sel, Path(lib), prompts, wpi, name, pull, online))

    @staticmethod
    def price(usd: float | None) -> str:
        return T("ask.no_price") if usd is None else T("ask.cost", usd=f"{max(usd, 0.01):.{2 if usd < 10 else 0}f}")

    def accept_cost(self, provider, model, chapters, step, wpi, prompts) -> bool:
        """An online run costs money: say how many chapters and roughly how much, before it starts."""
        if step == "prompts" and prompts:  # Continue: only the missing chapters
            done = chp.existing_chapters(prompts)
            chapters = [c for c in chapters if c.number not in done]
        if not chapters:
            return True
        cost = onl.estimate(provider, model, len(chapters), sum(len(c.text) for c in chapters), step,
                            sum(chp.image_count(c.text, wpi) for c in chapters))
        return messagebox.askyesno("PIXA", T("ask.online", count=len(chapters), name=onl.PROVIDERS[provider].name,
                                             model=model, price=self.price(cost)))

    def start_redo(self):
        self.start_batch(redo=True)

    def start_batch(self, redo=False):
        if self.busy:
            return
        p = self.prepare()
        if p and redo:
            jobs, style, out = p
            try:
                jobs = eng.to_redo(jobs, out, style)
            except (OSError, KeyError) as e:
                self.say(Problem(T("err.read", error=f"{eng.LOG_NAME}: {type(e).__name__}")))
                p = None
            else:
                p = (jobs, style, out) if jobs else None
                if not jobs:
                    self.say(T("log.redo_none"))
                elif not messagebox.askyesno("PIXA", T("ask.redo", count=len(jobs))):
                    p = None
        if not p or not self.ready(sum(redo or not (p[2] / j.filename).exists() for j in p[0])):
            self.show_problems()
            return
        jobs, style, out = p
        fmt = self.fmt.get()  # read widgets on the main thread only
        im, cap = self.image_setup()
        self.progress.set(0)
        self.run_worker(lambda: self.batch_worker(jobs, style, out, fmt, im, cap, redo))

    def start_variants(self):
        desc = self.desc.get("1.0", "end").strip()
        if not desc:
            self.ref_status.configure(text=T("status.no_desc"))
            return
        if not self.ready(4):
            return
        try:
            style = pick_style(self.style.get(), self.styles, Path(self.lib.get()) if self.lib.get().strip() else None)
        except OSError:
            style = ""
        self.variants, self.selected = [], None
        self.mark_cells()
        self.btn_save.configure(state="disabled")
        self.ref_status.configure(text=T("status.generating"))
        im, cap = self.image_setup()
        self.run_worker(lambda: self.variants_worker(desc, style, im, cap))

    def select(self, i):
        if i >= len(self.variants):
            return
        self.selected = i
        self.mark_cells()
        self.btn_save.configure(state="normal")

    def save_ref(self):
        if self.selected is None or not self.lib.get().strip():
            self.ref_status.configure(text=T("status.pick"))
            return
        img = self.variants[self.selected][1]
        args = (img, Path(self.lib.get()), self.kind.get(), self.name.get(), self.look.get())
        try:
            try:
                path = eng.save_reference(*args)
            except FileExistsError as e:
                if not messagebox.askyesno("PIXA", f"{e}\n\n{T("ask.overwrite")}"):
                    return
                path = eng.save_reference(*args, overwrite=True)
        except (ValueError, OSError) as e:
            messagebox.showerror("PIXA", str(e))
            return
        self.ref_status.configure(text=T("status.saved", file=path))

    # ---- queue pump ----
    def poll(self):
        last = None
        try:
            while not self.q.empty():  # only this thread takes from the queue
                m = self.q.get_nowait()
                if m[0] == "log":
                    self.say(m[1])
                elif m[0] == "refstatus":
                    self.ref_status.configure(text=m[1])
                elif m[0] == "progress":
                    _, i, n, path, msg = m
                    self.progress.set(i / max(n, 1))
                    self.say(msg, self.eta.step(n - i, path is not None, time.monotonic()))
                    if path:
                        last = path
                elif m[0] == "variants":
                    self.variants = m[1]
                    self.photos = [thumb(img, THUMB) for _, img in self.variants]
                    for c, p in zip(self.cells, self.photos):
                        c.configure(image=p)
                    self.ref_status.configure(text=T("status.click"))
                elif m[0] == "chlog":
                    self.chsay(m[1])
                elif m[0] == "chstatus":
                    self.chstatus.configure(text=m[1])
                elif m[0] == "chprogress":
                    _, i, n, msg, value, real = m
                    self.chprogress.set(value)
                    self.chsay(msg, f"{i} / {n} · ", self.eta.step(n - i, real, time.monotonic()))
                elif m[0] == "call":  # result of a small background job for its window
                    m[1](*m[2:])
                elif m[0] == "neweta":
                    self.eta = Eta()
                elif m[0] == "idle":
                    self.chapter_run = False
                    self.set_busy(False)
                    self.show_problems()
            if last:  # decode only the newest image: a resume skips hundreds of existing PNGs at once
                try:
                    with Image.open(last) as im:
                        self.preview_photo = thumb(im, PREVIEW)
                    self.preview.configure(image=self.preview_photo, text="")
                except OSError:
                    pass
        finally:  # an unexpected error must not stop the queue pump
            self.root.after(100, self.poll)

    def on_close(self):
        if self.busy:
            if not messagebox.askyesno("PIXA", T("ask.close")):
                return
            self.stop.set()
            if self.chapter_run and self.ollama_run:  # the worker thread dies with the window; free the GPU here
                chp.unload_model(self.ollama_run)
        self.save_cfg()
        self.root.destroy()

    def save_cfg(self):
        self.cfg.update(library=self.lib.get(), project=self.proj.get(), format=self.fmt.get(),
                        chapters=self.chdir.get(), model=self.model.get(), words_per_image=self.wpi.get(),
                        style=self.style.get() if self.style.get() in self.styles else "",
                        image_model=self.image_model.get(), theme="dark" if self.dark.get() else "light",
                        provider=self.provider.get(),
                        **{f"model_{k}": v.get().strip() for k, v in self.models.items()},
                        **{f"image_model_{k}": v.get().strip() for k, v in self.image_models.items()},
                        **{f"key_{k}": onl.protect(v.get().strip()) for k, v in self.keys.items()})
        save_settings(SETTINGS, self.cfg)


def selftest(args: list[str]) -> None:
    """--selftest [gpu | image FILE.png]: the window with all texts, the graphics part, one image with FLUX 3."""
    prepare_windows()
    root = tk.Tk()
    app = App(root)
    assert app.styles and chp.SYSTEM_PROMPTS_FILE.is_file() and eng.FLUX3_FILES.is_file()
    for code, _ in UI_LANGS:
        assert set_ui_lang(code) == code and (code == "en" or T("chk.dark") != "Dark mode"), code
    root.update()
    root.destroy()
    if args:
        import diffusers
        import torch
        import transformers
        print("torch", torch.__version__, "diffusers", diffusers.__version__, "transformers", transformers.__version__)
        assert (err := eng.check_gpu()) is None, err
    if args[:1] == ["image"]:
        gen = eng.make_gen_fn_flux3(eng.load_pipeline_flux3(flux3_models()))
        gen("A red fox sits in fresh snow at sunrise, photograph.", [], eng.GEN_SIZE["16:9"], 1).save(args[1])
    print("PIXA", APP_VERSION, "OK")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--selftest"]:
        selftest(sys.argv[2:])
        sys.exit()
    try:
        prepare_windows()
        tk_root = tk.Tk()
        App(tk_root)
        tk_root.mainloop()
    except Exception as e:  # e.g. a bad theme in settings.json: without this the window just never opens
        report_error(e)
        sys.exit(1)
