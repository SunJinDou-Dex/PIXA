"""Look of the PIXA window: colours, fonts and ttk graphics shared with VOXA and TEXA (ui/dark, ui/light, ui/fonts)."""
from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk

from pixa_lang import ui_lang

UI_DIR = Path(__file__).resolve().parent / "ui"
APP_USER_MODEL_ID = "SunJinDou.PIXA"  # own taskbar entry with the PIXA icon
UI_FONTS = {"zh": "Microsoft YaHei UI", "ja": "Yu Gothic UI", "ko": "Malgun Gothic"}

THEMES = {  # colours of sunjindou.de (as in VOXA and TEXA): violet black + gold + mint
    "dark": {"bg": "#0B0A10", "bg2": "#121019", "bg3": "#1A1725", "field_fill": "#0B0A0F", "fg": "#F0EBE1",
             "ink2": "#CFC7BC", "muted": "#968FA6", "line": "#212026", "line2": "#323136",
             "gold": "#D8A34A", "gold_text": "#D8A34A", "mint": "#5FE3C0", "select": "#513F29",
             "log": "#968FA6", "on_gold": "#160F04", "acc_dis_fg": "#2E2414"},
    "light": {"bg": "#F3EEE4", "bg2": "#FBF8F2", "bg3": "#ECE5D8", "field_fill": "#FEFEFD", "fg": "#1A1622",
              "ink2": "#3B3546", "muted": "#6F6880", "line": "#DDD9D0", "line2": "#CFCAC1",
              "gold": "#D8A34A", "gold_text": "#9A6B1E", "mint": "#1E9E80", "select": "#EFDAB7",
              "log": "#6F6880", "on_gold": "#160F04", "acc_dis_fg": "#8A7350"},
}


def prepare_windows() -> None:
    """Before the first window: own taskbar entry, and the brand fonts for this program only."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        for f in sorted((UI_DIR / "fonts").glob("*.ttf")):
            ctypes.windll.gdi32.AddFontResourceExW(str(f), 0x10, 0)  # FR_PRIVATE: not installed system-wide
    except (OSError, AttributeError):
        pass


def dark_titlebar(root: tk.Tk, on: bool) -> None:
    try:
        root.update_idletasks()
        v = ctypes.c_int(int(on))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(  # 20 = dark title bar
            ctypes.windll.user32.GetParent(root.winfo_id()), 20, ctypes.byref(v), ctypes.sizeof(v))
    except (OSError, AttributeError):
        pass  # older Windows: the title bar stays light


def cardify(widget: tk.Misc, inside: bool = False) -> None:
    """Widgets inside cards get the style for the card background (prefix "Card.")."""
    for ch in widget.winfo_children():
        try:
            style = str(ch.cget("style"))
        except tk.TclError:  # not a ttk widget
            cardify(ch, inside)
            continue
        if inside and style != "Card.TFrame":
            base = style or ch.winfo_class()
            if base in ("TScrollbar", "TProgressbar"):
                base = ("Vertical." if str(ch.cget("orient")) == "vertical" else "Horizontal.") + base
            # inner frames must not inherit the card layout
            ch.configure(style=("Cardbg." if base == "TFrame" else "Card.") + base)
        cardify(ch, inside or style == "Card.TFrame")


class Design:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.fonts: dict[str, tkfont.Font] = {}
        self.images: dict = {}  # Tk forgets images without a Python reference
        self.logo = self.image(UI_DIR / "logo_p.png")
        self.aura = {t: self.image(UI_DIR / t / "aura.png") for t in THEMES}

    def image(self, path: Path) -> tk.PhotoImage | None:
        try:
            return tk.PhotoImage(master=self.root, file=str(path))
        except tk.TclError:
            return None

    def make_fonts(self) -> None:
        """Fonts as on sunjindou.de, with fallbacks for languages they do not cover."""
        fam = set(tkfont.families(self.root))
        default = tkfont.nametofont("TkDefaultFont", root=self.root).actual("family")

        def pick(*names):
            return next((n for n in names if n and n in fam), default)

        lang = ui_lang()
        cjk = UI_FONTS.get(lang) if UI_FONTS.get(lang) in fam else None
        latin = not cjk and lang not in ("ru", "ar")
        body = cjk or pick("Archivo" if latin else "", "Segoe UI")
        strong = cjk or pick("Archivo SemiBold" if latin else "", "Segoe UI Semibold")
        kicker = cjk or (strong if lang == "ar" else pick("IBM Plex Mono Medium", "IBM Plex Mono", "Consolas"))
        title = pick("Archivo SemiBold", "Segoe UI Semibold")
        spec = {"PixaBody": (body, 10, "normal"),
                "PixaStrong": (strong, 10, "bold" if strong in (body, cjk, default, "Segoe UI") else "normal"),
                "PixaKicker": (kicker, 9, "bold" if kicker == cjk else "normal"),
                "PixaMono": (pick("IBM Plex Mono", "Cascadia Mono", "Consolas", "Courier New"), 9, "normal"),
                "PixaTitle": (title, 22, "normal" if title == "Archivo SemiBold" else "bold")}
        for name, (family, size, weight) in spec.items():
            # keep the first Font object: replacing it makes Python delete the named font
            if name in self.fonts:
                self.fonts[name].configure(family=family, size=size, weight=weight)
            else:
                self.fonts[name] = tkfont.Font(root=self.root, name=name, family=family, size=size, weight=weight)
        for n in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
            tkfont.nametofont(n, root=self.root).configure(family=body, size=10)

    def _image_theme(self, t: str) -> None:
        """Own ttk theme from the graphics in ui/<dark|light> (created once, then switched)."""
        name = "pixa_" + t
        st = ttk.Style(self.root)
        if name in self.images:
            st.theme_use(name)
            return
        if not (UI_DIR / t / "card.png").exists():
            st.theme_use("clam")  # without the graphics: flat, but in the right colours
            return
        im = {p.stem: self.image(p) for p in (UI_DIR / t).glob("*.png") if p.stem != "aura"}
        card = {p.stem: self.image(p) for p in (UI_DIR / t / "card").glob("*.png")}
        flat = tk.PhotoImage(master=self.root, width=36, height=32)
        flat.put(THEMES[t]["bg"], to=(0, 0, 36, 32))
        self.images[name] = (im, card, flat)
        st.theme_create(name, parent="clam")
        st.theme_use(name)
        E, L = st.element_create, st.layout
        inner = [("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]
        # one sprite set on the page background, one on the card background (the sprites are opaque)
        for el, pre, g in (("px", "", im), ("pxc", "Card.", {**im, **card})):
            for kind in ("btn", "acc"):
                E(f"{el}.{kind}", "image", g[f"{kind}_n"], ("disabled", g[f"{kind}_d"]), ("pressed", g[f"{kind}_p"]),
                  ("active", g[f"{kind}_h"]), border=(16, 15), padding=0, sticky="nsew", width=36, height=32)
            E(f"{el}.field", "image", g["field_n"], ("disabled", g["field_d"]), ("focus", "!readonly", g["field_f"]),
              ("hover", g["field_h"]), ("focus", g["field_h"]), border=9, padding=(0, 0, 2, 0), sticky="nsew",
              width=40, height=32)
            E(f"{el}.arrow", "image", g["arrow_n"], ("disabled", g["arrow_d"]), ("pressed", g["arrow_h"]),
              ("hover", g["arrow_h"]), sticky="")
            E(f"{el}.uparrow", "image", g["up_n"], ("pressed", g["up_h"]), sticky="")
            E(f"{el}.downarrow", "image", g["down_n"], ("pressed", g["down_h"]), sticky="")
            for kind in ("radio", "switch"):
                E(f"{el}.{kind}", "image", g[f"{kind}_off"],
                  ("disabled", "selected", g[f"{kind}_on_d"]), ("disabled", g[f"{kind}_off_d"]),
                  ("selected", "active", g[f"{kind}_on_h"]), ("selected", g[f"{kind}_on"]),
                  ("active", g[f"{kind}_off_h"]), sticky="")
            E(f"{el}prog.trough", "image", g["prog_trough"], border=(3, 0), padding=0, sticky="ew", width=20)
            E(f"{el}prog.pbar", "image", g["prog_bar"], border=(3, 0), padding=0, sticky="ew", width=20)
            E(f"{el}vsb.trough", "image", g["sb_trough"], border=(0, 6), padding=0, sticky="ns", height=24)
            E(f"{el}vsb.thumb", "image", g["sb_n"], ("pressed", g["sb_p"]), ("active", g["sb_h"]),
              border=(0, 6), sticky="nsew", height=30)
            L(pre + "TButton", [(f"{el}.btn", {"sticky": "nsew", "children": inner})])
            L(pre + "Accent.TButton", [(f"{el}.acc", {"sticky": "nsew", "children": inner})])
            L(pre + "TEntry", [(f"{el}.field", {"sticky": "nsew", "children": [
                ("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})]})])
            L(pre + "TCombobox", [(f"{el}.field", {"sticky": "nsew", "children": [
                (f"{el}.arrow", {"side": "right", "sticky": "ns"}),
                ("Combobox.padding", {"expand": "1", "sticky": "nsew", "children": [
                    ("Combobox.textarea", {"sticky": "nsew"})]})]})])
            L(pre + "TSpinbox", [(f"{el}.field", {"sticky": "nsew", "children": [
                (f"{el}.downarrow", {"side": "right", "sticky": "ns"}),
                (f"{el}.uparrow", {"side": "right", "sticky": "ns"}),
                ("Spinbox.padding", {"expand": "1", "sticky": "nsew", "children": [
                    ("Spinbox.textarea", {"sticky": "nsew"})]})]})])
            for style, kind, base in (("Switch.TCheckbutton", "switch", "Checkbutton"),
                                      ("TRadiobutton", "radio", "Radiobutton")):
                L(pre + style, [(f"{base}.padding", {"sticky": "nsew", "children": [
                    (f"{el}.{kind}", {"side": "left", "sticky": ""}),
                    (f"{base}.label", {"side": "left", "expand": "1", "sticky": "nsew"})]})])
            L(pre + "Horizontal.TProgressbar", [(f"{el}prog.trough", {"sticky": "ew", "children": [
                (f"{el}prog.pbar", {"side": "left", "sticky": "ns"})]})])
            L(pre + "Vertical.TScrollbar", [(f"{el}vsb.trough", {"sticky": "ns", "children": [
                (f"{el}vsb.thumb", {"expand": "1", "sticky": "nsew"})]})])
        E("px.card", "image", im["card"], border=14, padding=0, sticky="nsew", width=32, height=32)
        L("Card.TFrame", [("px.card", {"sticky": "nsew"})])
        # tabs (VOXA and TEXA have none): the open one looks like a button, the others are plain text
        E("px.tab", "image", flat, ("selected", im["btn_n"]), border=(16, 15), padding=0, sticky="nsew",
          width=36, height=32)
        L("TNotebook.Tab", [("px.tab", {"sticky": "nsew", "children": [
            ("Notebook.padding", {"sticky": "nsew", "children": [("Notebook.label", {"sticky": ""})]})]})])

    def apply(self, dark: bool) -> dict:
        """Switch every ttk style; returns the colours for the plain Tk widgets."""
        t = "dark" if dark else "light"
        c = THEMES[t]
        self._image_theme(t)
        st = ttk.Style(self.root)
        bg, ink, ink2, muted = c["bg"], c["fg"], c["ink2"], c["muted"]
        st.configure(".", background=bg, foreground=ink2, font="PixaBody", bordercolor=c["line"],
                     troughcolor=bg, focuscolor=c["mint"], selectbackground=c["select"], selectforeground=ink,
                     insertcolor=ink, lightcolor=bg, darkcolor=bg, fieldbackground=c["field_fill"])
        for cls in ("TButton", "TCheckbutton", "TRadiobutton", "TCombobox", "TEntry", "TSpinbox", "TScrollbar",
                    "TProgressbar", "TLabel", "TFrame", "TNotebook", "TNotebook.Tab"):
            st.map(cls, background=[], foreground=[], fieldbackground=[], bordercolor=[], lightcolor=[], darkcolor=[])
        st.configure("Muted.TLabel", foreground=muted)
        st.configure("Warn.TLabel", foreground=c["gold_text"])
        st.configure("Kicker.TLabel", foreground=c["gold_text"], font="PixaKicker")
        st.configure("TButton", foreground=ink, font="PixaStrong", padding=(16, 5), anchor="center")
        st.map("TButton", foreground=[("disabled", muted)])
        st.configure("Accent.TButton", foreground=c["on_gold"], font="PixaStrong", padding=(22, 5))
        st.map("Accent.TButton", foreground=[("disabled", c["acc_dis_fg"])])
        for sty in ("TRadiobutton", "Switch.TCheckbutton"):
            st.configure(sty, foreground=ink, padding=(0, 3))
            st.map(sty, foreground=[("disabled", muted)])
        for sty in ("TEntry", "TCombobox", "TSpinbox"):
            st.configure(sty, foreground=ink, padding=(10, 5), insertcolor=ink, insertwidth=1,
                         selectbackground=c["select"], selectforeground=ink)
            st.map(sty, foreground=[("disabled", muted)],
                   selectbackground=[("readonly", c["field_fill"])], selectforeground=[("readonly", ink)])
        st.configure("TNotebook", background=bg, bordercolor=bg, borderwidth=0, tabmargins=(0, 0, 0, 10))
        st.configure("TNotebook.Tab", foreground=muted, font="PixaStrong", padding=(18, 5))
        st.map("TNotebook.Tab", foreground=[("selected", c["gold_text"]), ("active", ink)], padding=[], expand=[])
        st.configure("ComboboxPopdownFrame", background=c["bg3"], bordercolor=c["line2"], relief="solid", borderwidth=1)
        for sty in ("TLabel", "Muted.TLabel", "Warn.TLabel", "Kicker.TLabel", "TButton", "Accent.TButton", "TEntry", "TCombobox",
                    "TSpinbox", "TRadiobutton", "Horizontal.TProgressbar", "Vertical.TScrollbar"):
            st.configure("Card." + sty, background=c["bg2"])
        st.configure("Cardbg.TFrame", background=c["bg2"])
        self.root.configure(background=bg)
        lists = {"background": c["bg3"], "foreground": ink, "selectBackground": c["select"], "selectForeground": ink,
                 "font": self.fonts["PixaBody"], "borderWidth": 0}
        for opt, val in lists.items():  # drop-down lists that open for the first time later
            self.root.option_add("*TCombobox*Listbox." + opt, val)
        self._open_lists(self.root, lists)
        dark_titlebar(self.root, dark)
        return c

    def _open_lists(self, widget: tk.Misc, lists: dict) -> None:
        """The drop-down lists that already exist."""
        for ch in widget.winfo_children():
            if ch.winfo_class() == "TCombobox":
                pop = ch.tk.call("ttk::combobox::PopdownWindow", ch)
                args = [x for opt, val in lists.items() for x in ("-" + opt.lower(), val)]
                ch.tk.call(f"{pop}.f.l", "configure", *args, "-highlightthickness", 0, "-activestyle", "none")
            else:
                self._open_lists(ch, lists)
