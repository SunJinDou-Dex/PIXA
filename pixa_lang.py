"""Texts of the window and the logs: English is built in, other languages are in lang/<code>.json (same system as TEXA)."""
from __future__ import annotations

import ctypes
import json
import locale
import sys
from pathlib import Path

LANG_DIR = Path(__file__).resolve().parent / "lang"
UI_LANGS = [("en", "English"), ("de", "Deutsch"), ("fr", "Français"), ("es", "Español"),
            ("it", "Italiano"), ("pt", "Português"), ("nl", "Nederlands"), ("pl", "Polski"),
            ("ru", "Русский"), ("tr", "Türkçe"), ("zh", "简体中文"), ("ja", "日本語"),
            ("ko", "한국어"), ("ar", "العربية")]

TEXTS_EN = {
    "app.title": "{app} – From Text to Image",
    "app.slogan": "From Text to Image",
    "chk.dark": "Dark mode",
    "tab.batch": "Batch",
    "tab.ref": "New reference",
    "tab.chapters": "Chapters",
    "sec.folders": "Folders",
    "sec.images": "Images",
    "sec.ref": "Reference",
    "sec.prompts": "Prompts",
    "sec.problems": "Problems in this run",
    "lbl.library": "Library folder:",
    "lbl.project": "Project images folder:",
    "lbl.chapters": "Chapters folder:",
    "lbl.library_cast": "Library folder (cast.txt):",
    "lbl.images_prompts": "Images folder (prompts.txt):",
    "lbl.shared": "Library and images folder are shared with the Batch tab.",
    "lbl.format": "Format:",
    "lbl.style": "Style:",
    "lbl.image_model": "Image model:",
    "lbl.name": "Name:",
    "lbl.look": "Look:",
    "lbl.desc": "Description:",
    "lbl.from": "Chapters from:",
    "lbl.to": "to:",
    "lbl.wpi": "Words per image:",
    "lbl.model": "Text model:",
    "lbl.provider": "Provider:",
    "lbl.api_key": "API key:",
    "lbl.model_name": "Model:",
    "opt.character": "Character",
    "opt.location": "Location",
    "opt.library_style": "From Library (style.txt)",
    "opt.flux3": "FLUX 3 Klein (quality)",
    "opt.flux2": "FLUX.2 klein (fast)",
    "opt.title": "Options",
    "opt.lang_section": "Language",
    "opt.ui_lang": "Interface language:",
    "opt.key_note": "Your text is sent to the provider, which may charge for it. Keys are stored encrypted for your Windows account.",
    "opt.help_gemini": "You will find the key on aistudio.google.com under “Get API key”. With a free key Google may use your texts to improve its products.",
    "opt.help_key": "You will find the key at {url}.",
    "opt.help_ollama": "Runs on your PC and costs nothing. Ollama must be installed (ollama.com).",
    "opt.scope": "The text model works on “{cast}” and “{write}”. The image descriptions for FLUX 3 always come from Ollama.",
    "opt.help_flux": "Runs on your PC and costs nothing.",
    "opt.images_online": "Prompts and reference images are sent to the provider. Every image costs money there.",
    "opt.cost_warn": "Online providers charge for every run. A whole novel can cost thousands of dollars in images. Set a spending limit in your account with the provider.",
    "btn.check": "Check",
    "btn.redo": "Redo failed",
    "btn.start": "Start",
    "btn.stop": "Stop",
    "btn.generate": "Generate 4",
    "btn.save": "Save",
    "btn.cast": "1. Find cast",
    "btn.refs": "2. Create references",
    "btn.write": "3. Write prompts",
    "btn.copy": "Copy all",
    "btn.close": "Close",
    "btn.options": "⚙  Options",
    "btn.report": "Send report …",
    "btn.report_option": "Report a problem or idea …",
    "btn.report_send": "Send",
    "btn.cancel": "Cancel",
    "btn.load_models": "Load models",
    "btn.costs": "Calculate costs",
    "status.ready": "Ready.",
    "status.no_image": "(no image yet)",
    "status.no_desc": "Enter a description first.",
    "status.generating": "Generating...",
    "status.gen_failed": "Generation failed.",
    "status.click": "Click an image, then Save.",
    "status.pick": "Pick an image and set the library folder (Batch tab).",
    "status.saved": "Saved: {file}",
    "status.copied": "Copied",
    "status.left": "about {time} left",
    "status.loading": "Loading …",
    "status.models": "The key works. {count} models loaded.",
    "word.stopped": " (stopped)",
    "word.more": " and {count} more",
    "word.no_style": "none",
    "err.unexpected": "Unexpected error:",
    "err.details": "Details: {file}",
    "err.no_log": "Could not write {file}.",
    "err.ollama_flux3": "Ollama is needed for FLUX 3 (it writes the full image descriptions). Start Ollama and try again.",
    "err.ollama_missing": "The Ollama model '{model}' is missing. Run '{cast}' once (it offers the download) or run: ollama pull {model}",
    "err.ollama_off": "Ollama is not running. Install it from ollama.com and start it.",
    "err.library": "Library folder not found (set it on the Batch tab).",
    "err.project": "Project images folder not found (set it on the Batch tab).",
    "err.no_prompts": "prompts.txt not found in the project images folder: {folder}",
    "err.read": "Could not read files: {error}",
    "err.problems": "{count} problem(s) in prompts.txt, not starting:",
    "err.flux3_download": "FLUX 3 download failed: {error}. Check the internet connection and start again: the download continues where it stopped.",
    "err.read_cast": "Could not read cast.txt: {error}",
    "err.no_cast": "cast.txt is missing or empty in the Library folder: run '{cast}' first.",
    "err.read_chapters": "Could not read the chapters folder: {error}",
    "err.no_chapters": "No chapters found in the chapters folder (.txt or .md files).",
    "err.wpi": "Words per image must be a number of at least 50.",
    "err.range": "Chapter range must be within 1 to {count}, from not above to.",
    "err.backup": "Could not back up or clear prompts.txt: {error}",
    "err.api_http": "{name} error {code}: {hint}{detail}",
    "err.api_401": "Invalid API key. ",
    "err.api_402": "Not enough credits or your plan does not allow this. ",
    "err.api_403": "This key has no access – the service may not be activated or billing may not be set up. ",
    "err.api_429": "Too many requests or the free quota is used up. ",
    "err.title": "Something went wrong",
    "err.no_key": "{name} needs an API key and a model. Enter both under ⚙ Options.",
    "err.api_404": "Unknown model. ",
    "err.image_refused": "{name} refuses to make this image. Change the prompt and start again.",
    "ask.flux3": "The model FLUX 3 Klein is not downloaded yet.\n\nIt is about {gb} GB and comes from sunjindou.de. It will be saved in the PIXA models folder:\n{folder}\n\nDownload it now?",
    "ask.flux2": "The model FLUX.2 [klein] 4B ({repo}) is not downloaded yet.\n\nIt is about 16 GB and comes from huggingface.co. It will be saved in the PIXA models folder:\n{folder}\n\nDownload it now?",
    "ask.pull": "Download model '{model}' with Ollama now? (gemma4:12b is about 8 GB)",
    "ask.prompts_exist": "prompts.txt already exists.\n\nYes = Continue (skip chapters already in it)\nNo = Overwrite (old files are saved as prompts.bak.txt and timeline.bak.csv; old images are moved to old_images)\nCancel = do nothing",
    "ask.overwrite": "This file already exists. Overwrite it?",
    "ask.redo": "Make {count} failed or changed image(s) again?\n\nThe old images are moved to the subfolder old_images.",
    "ask.close": "A job is still running. Stop it and close?",
    "ask.online": "{count} chapter(s) will be sent to {name} ({model}).\n\n{price}\n\nStart?",
    "ask.cost": "Rough estimate: about {usd} US dollars. The provider bills you for it.",
    "ask.no_price": "PIXA does not know the price of this model. The provider bills you for the use.",
    "ask.images": "Up to {count} image(s) will be made by {name} ({model}).\n\n{price}\n\nStart?",
    "log.error": "Error: {error}",
    "log.warning": "Warning: {text}",
    "log.note": "Note: {text}",
    "log.model_changed": "Image model changed; it loads on the next start.",
    "log.stopping": "Stopping after the current image...",
    "log.stopping_chapter": "Stopping after the current chapter or image...",
    "log.prompts_ok": "prompts.txt OK: {count} image(s), style: {style}, max {max} references each.",
    "log.redo_none": "No failed or changed images found.",
    "log.flux3_download": "Downloading FLUX 3 Klein (about {gb} GB)... please wait.",
    "log.flux3_load": "Loading model... FLUX 3 takes 3-4 minutes to load, please wait.",
    "log.flux2_load": "Loading model... the first start can take up to 10 minutes, please wait.",
    "log.finished": "Finished{tail}: {done} done, {skipped} skipped, {failed} failed.",
    "log.pull": "Downloading model '{model}'...",
    "log.cast_stopped": "Stopped. The notes are saved: '{cast}' continues from here.",
    "log.combining": "Combining the looks from all chapters...",
    "log.cast_done": "Cast: {count} new entries in cast.txt{tail}",
    "log.cast_undone": "Not finished and not in cast.txt: {names}{more}. Run '{cast}' again: it uses the saved notes and does only these.",
    "log.notes_saved": "The notes of the chapters before are saved: '{cast}' continues from here.",
    "log.prompts_done": "Finished{tail}: {count} prompts in prompts.txt",
    "log.refs_start": "Creating references for {count} cast entries, style: {style}. Entries that already have a reference are skipped.",
    "log.refs_done": "References finished{tail}: {done} made, {skipped} skipped, {failed} failed.",
    "log.released": "Image model released from GPU memory; Batch reloads it when needed.",
    "eng.no_torch": "The part for images on your own graphics card is missing. Run the PIXA setup again and select it (source code: install.bat), or choose an online image model under Options.",
    "eng.no_gpu": "No NVIDIA GPU available (CUDA not found). Check the graphics driver.",
    "eng.log_read": "Could not read {file} ({error}); prompt-change check skipped.",
    "eng.log_write": "{name}: could not write {file} ({error})",
    "eng.changed": "{name}: prompt on line {line} changed since this image was made. Delete the image to make it again.",
    "eng.exists": "{name} skipped (exists)",
    "eng.failed": "{name} failed - {error}",
    "eng.gave_up": "Stopped: {count} images in a row failed. Fix the cause, then start again; finished images are kept.",
    "eng.done": "{name} done",
    "eng.bad_name": "Invalid name: {name}",
    "eng.has_ref": "{name}: has a reference, skipped",
    "eng.no_default": "{name} failed - default image missing, make it first",
    "chp.lost": "Chapter {num}: lost connection to the text model ({error})",
    "chp.broken": "Chapter {num}: broken answer from the model ({error})",
    "chp.too_long": "Chapter {num}: skipped, {file} is too long for one chapter ({chars} characters, at most {max})",
    "chp.chapter": "Chapter {num}: {title}{note}",
    "chp.saved_notes": " (saved notes)",
    "chp.look": "Look: {name}",
    "chp.look_from": ", {look} from chapter {num}",
    "chp.look_failed": "Look: {name} FAILED ({error})",
    "chp.utf16": "prompts.txt is saved as Unicode (UTF-16). Save it as UTF-8 or choose Overwrite.",
    "chp.retry": "No answer ({error}); trying again in {wait} s",
    "chp.caption": "Caption {num}/{count}{note}",
    "chp.cached": " (cached)",
    "chp.short_prompt": ": no usable answer from Ollama, using the short prompt",
    "chp.upsampler": "Prompt upsampler (Ollama) failed: {error}",
    "chp.refused": "Chapter {num}: skipped, {name} refuses to work on this text",
    "prm.line": "line {line}: {text}",
    "prm.no_images": "'{name}' has no images",
    "prm.no_look": "'{name}' has no look '{look}'",
    "prm.no_default": "'{name}' has no default image, using '{file}'",
    "prm.unknown": "unknown name '{name}'",
    "prm.max_refs": "max {max} references per image (found {count})",
    "report.title": "Report a problem or idea",
    "report.describe": "What happened, or what should be improved?",
    "report.details": "Technical details (you can edit or delete them):",
    "report.note": "“Send” transmits the text above to the developer of PIXA (sunjindou.de) and nothing else.",
    "report.sent": "Thank you! The report has been sent.",
    "report.empty": "Please describe the problem or idea first.",
    "report.send_failed": "The report could not be sent. Please try again later.",
    "cost.title": "What does it cost?",
    "cost.chapters": "Chapters:",
    "cost.words": "Words per chapter:",
    "cost.images": "{count} images",
    "cost.note": "US dollars, rough estimates with prices from {date}. The provider's bill counts. Reference images, repeated runs and taxes come on top.",
}

_UI = {"lang": "en", "texts": {}}


def ui_lang() -> str:
    return _UI["lang"]


def set_ui_lang(code: str) -> str:
    """Set the UI language (missing texts fall back to English)."""
    code = code if code in dict(UI_LANGS) else "en"
    texts = {}
    if code != "en":
        try:
            texts = json.loads((LANG_DIR / f"{code}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    _UI["lang"], _UI["texts"] = code, texts
    return code


def T(key: str, **kw) -> str:
    s = _UI["texts"].get(key) or TEXTS_EN[key]
    if not kw:
        return s
    try:
        return s.format(**kw)
    except (KeyError, IndexError, ValueError):  # a broken translation must not stop a run
        return TEXTS_EN[key].format(**kw)


class Problem(str):
    """A progress message that the window shows again at the end of the run."""


def system_ui_lang() -> str:
    """Language chosen in the setup, otherwise the display language of Windows if PIXA offers it, otherwise English."""
    if sys.platform != "win32":
        return "en"
    if getattr(sys, "frozen", False):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\SunJinDou\PIXA") as key:
                code = str(winreg.QueryValueEx(key, "Language")[0])
            if code in dict(UI_LANGS):
                return code
        except OSError:
            pass
    code = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "").split("_")[0]
    return code if code in dict(UI_LANGS) else "en"
