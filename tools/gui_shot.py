"""Open PIXA, save a screenshot of every tab, the options and the report window, close. python tools/gui_shot.py [language] [dark|light] [out folder]
Needs no GPU and leaves settings.json alone."""
import sys
import time
import tkinter as tk
from pathlib import Path

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import PIXA

lang, theme, out = (sys.argv[1:] + ["en", "dark", str(Path(__file__).resolve().parent)][len(sys.argv) - 1:])[:3]
load = PIXA.load_settings
PIXA.load_settings = lambda path: load(path) | {"lang": lang, "theme": theme}
PIXA.save_settings = lambda path, cfg: None
PIXA.prepare_windows()
root = tk.Tk()
app = PIXA.App(root)
root.attributes("-topmost", True)  # grab PIXA, not whatever window is in front


def shot(win, name):
    for _ in range(15):
        root.update()
        time.sleep(0.03)
    x, y = win.winfo_rootx(), win.winfo_rooty()
    ImageGrab.grab((x, y, x + win.winfo_width(), y + win.winfo_height()), all_screens=True).save(
        Path(out) / f"{lang}_{theme}_{name}.png")


for tab in range(3):
    app.nb.select(tab)
    shot(root, f"tab{tab}")
root.attributes("-topmost", False)
for text, images in (("ollama", PIXA.MODEL_FLUX3), ("claude", "openai")):
    app.provider.set(text)
    app.image_model.set(images)
    app.open_options()
    app.opt_win.attributes("-topmost", True)
    shot(app.opt_win, f"options_{text}")
    app.opt_win.destroy()
app.open_costs()
app.cost_win.attributes("-topmost", True)
shot(app.cost_win, "costs")
app.cost_win.destroy()
app.open_report("Traceback: example")
report = root.winfo_children()[-1]
report.attributes("-topmost", True)
shot(report, "report")
report.destroy()
root.destroy()
