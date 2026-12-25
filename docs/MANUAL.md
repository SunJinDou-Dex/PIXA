# PIXA manual

Turns a `prompts.txt` into numbered images with FLUX 3 Klein (default; FLUX.2 klein optional) on your NVIDIA GPU (runs locally, never on the CPU), or with an online provider.

## Start

Installed: run `Pixa-<version>-Setup.exe` (see `README.txt`). From the source code: run `install.bat` once, then `start.bat`. If FLUX 3 Klein is missing (15.5 GB), PIXA asks before loading it from sunjindou.de.

Where things are: the installed program keeps settings, logs, `styles.txt` and models it loads itself in `%LOCALAPPDATA%\Pixa`; the source code keeps them in its own folder. "PIXA folder" below means that place.

## Build the installer

`build.bat` runs the tests and makes `dist\Pixa\Pixa.exe`, `Installer\Pixa-<version>-Setup.exe` (needs Inno Setup 7) and `Downloads\`. The setup is small and loads the large parts from https://sunjindou.de/pixa/, so the contents of `Downloads\` must be there before anybody uses the setup. Raise `APP_VERSION` in `pixa_report.py` for a new version. After changing packages in `.venv` raise `GPU_VERSION` in `tools\downloads.py`; the old file stays on the website for older setups. Never change the `AppId` in `installer.iss`.

## Language and look

Top right: "Options" and the dark mode switch. Options holds the language of the window (14 languages; the first start uses the Windows language), the text model and the image model. Everything is saved. The language box is locked while a job runs. Names and messages change with the language; `cast.txt`, `prompts.txt` and `pixa_log.csv` stay the same in every language. Tab and button names in this file are the English ones. The texts are in `lang\<code>.json`, English is built into `pixa_lang.py`.

## Online providers

Under Options, "Text model" and "Image model" each have a provider. The local ones (Ollama, FLUX) are the default and cost nothing.

- Text model, used by "1. Find cast" and "3. Write prompts": Ollama, Claude, ChatGPT, Gemini, Mistral or OpenRouter. The image descriptions for FLUX 3 always come from Ollama.
- Image model, used by the Batch tab, "New reference" and "2. Create references": FLUX 3, FLUX.2, ChatGPT, Gemini or OpenRouter. Claude cannot make images. Online images need no GPU and no Ollama; reference images are sent along.
- Enter the API key of the provider and pick a model. "Load models" tests the key and lists the models it can use. A key belongs to its provider, so both sections show the same one. Keys are encrypted for your Windows account in `settings.json`; on another PC you enter them again.
- "Calculate costs" under Options shows what your chapters and images would cost with every listed model. It starts with the chapters chosen on the Chapters tab; all numbers can be changed.
- Before every online run PIXA shows how many chapters or images it will send and a rough price. The prices are those of 24 December 2026 and stand in `pixa_online.py`; the provider's bill counts. An API is billed separately from a ChatGPT or Claude subscription.
- Busy or unreachable provider: PIXA waits 10 s, 1 min and 5 min (or as long as the provider asks). Invalid key or no credit: the run stops at once. A chapter or image the provider refuses is skipped and listed at the end.
- Another text model reads all chapters again in "1. Find cast", because the notes belong to the model that wrote them.

## Folders

```
Library\                 any folder you choose ("Library folder")
  style.txt              optional: added to every prompt
  Characters\<Name>\<look>.png
  Locations\<Name>\<look>.png
<project images folder>\ the folder that contains prompts.txt
  prompts.txt            one line = one image
  001.png, 002.png ...   results (same folder)
  pixa_log.csv           what was made, with seeds
```

## Progress and problems

The bar and the line above it show the running job. The full log runs in the background: `pixa.log` in the PIXA folder, new on every start. If something failed or needs a look, one window at the end of the run lists it; "Copy all" copies the whole list. No problems, no window. The log of the start before is kept as `pixa.log.old`, every list of problems in `pixa_problems.txt`. The report button in that window, in the error window or under Options opens a report to the developer: you see and can edit everything before you send it, and your folder names are replaced. The remaining time is an estimate from the last 20 steps.

"Redo failed" on the Batch tab makes only the images again that failed or whose prompt or style changed. The old image moves to `old_images\<date and time>\` as soon as the new one is ready. "Overwrite" in "3. Write prompts" moves all numbered images and `pixa_log.csv` there, because the new prompts start at 001 again.

After 5 failed images in a row the run stops: then the GPU, the disk or the online provider is the problem. Start again after fixing it; finished images are kept.

## prompts.txt

- One non-empty line = one image, numbered in order (`001.png`, `002.png`, ...). Lines starting with `#` are ignored.
- `[Name]` uses `Name/default.png` as a reference image; `[Name:look]` uses `look.png`. Max 3 references per line.
- Example: `[Gu Tian] stands on a cliff at sunrise, [Mountain Temple:night] behind him`

## New reference

Tab "New reference": pick Character or Location, enter a name, a look (default: `default`) and a description. "Generate 4", click your favourite, "Save" -> `Characters\<Name>\<look>.png`.

## Chapters

Tab "Chapters" turns your chapter texts into `prompts.txt` with a local Ollama model (default `gemma4:12b`, about 8 GB) or an online provider.

1. Install Ollama from ollama.com and start it. PIXA offers to download the model on first use.
2. Pick the chapters folder (`.txt`/`.md` files, one per chapter, sorted by file name) and the range. The Library folder and Project images folder come from the Batch tab.
3. "1. Find cast": the model lists characters and locations that appear in at least 2 chapters and writes them to `cast.txt` in the Library folder. Each look is a physical description (age, hair, eyes, build, clothing; for places how they look), combined from all chapters; details the novel never mentions are left out, add them by hand. Existing lines are never changed, only new names are added, so delete all lines of a name (or the whole file) to get a fresh look. The notes of every chapter are saved in `cast_notes.jsonl` next to `cast.txt`: a stopped or failed run continues where it ended, finished names are written to `cast.txt` at once, and a fresh look needs no new reading. A file over 90,000 characters (such as the whole novel in one file) is skipped and reported at the end of the run. Delete `cast_notes.jsonl` to read the chapters again; a changed chapter or another model is read again by itself. Names whose looks could not be finished are listed at the end of the run and left out of `cast.txt`; the next "1. Find cast" does only these. When a character or place changes for good during the story (a new everyday outfit for a longer part, a scar, aging, a transformation; a place built up, destroyed or rebuilt), the model adds up to 3 later looks, each from the chapter where it starts (see "Looks that change" below). Hair colour is checked against the chapter text (English chapters only) and may change back. A name needs notes from at least 6 chapters for a later look, and the new appearance must show in clearly more notes than the old one from then on.
4. "2. Create references": makes one reference image (`default.png`, 1024x1024, in the chosen Style) for every `cast.txt` entry that has none yet: characters full body on a plain grey background, places without people. Later looks become `<look>.png` in the same folder and are drawn after all defaults, with `default.png` as reference image so the person or place stays recognisable. Entries with a reference are skipped, so the run can be stopped and continued. Delete unimportant lines from `cast.txt` first to save time (about 10 s per image). Do not like one? Delete its `default.png` and run again, or make it by hand in "New reference" (folder name = name in `cast.txt`).
5. "3. Write prompts": one request per chapter, about one image per "Words per image" words. PIXA cuts each chapter into that many parts at sentence ends, and the model writes one prompt per part. Names with a reference become `[Name]` tags; from the chapter where a later look starts, `[Name:look]`, but only once that look's image exists (otherwise `[Name]`, so the Batch never stops on a missing image). Each chapter starts with a `# Chapter N: Title` comment line. If `prompts.txt` exists you choose Continue (skip chapters already in it) or Overwrite (old files saved as `prompts.bak.txt` and `timeline.bak.csv`).
6. `timeline.csv` (next to `prompts.txt`) has one row per image: `file` (the Batch file name, e.g. `004.png`), `chapter`, `title`, `image` (number inside the chapter), `start_word`, `end_word`, `chapter_words`, `first_words` and `prompt`. With one audio file per chapter, an image starts at `audio length × start_word ÷ chapter_words` and ends at `audio length × end_word ÷ chapter_words`. `file` only matches if the Batch runs on the whole `prompts.txt` and you did not add or delete prompt lines; otherwise match by `prompt`.
6. Press Start on the Batch tab.

`cast.txt` format, one entry per line: `Name | character | short English look` or `Name | location | short English look`. Lines starting with `#` are ignored. Stop ends a run after the current chapter. When a run ends, the model is unloaded from GPU memory.

### Looks that change

A later look is one more line: `Name:look | character | look | from chapter N`, for example `Su Wu:winter | character | fur coat, ... | from chapter 45`. From chapter 45 on, "3. Write prompts" writes `[Su Wu:winter]`; before it, `[Su Wu]` (the `default` look). Look names are lowercase English words joined by `-`. Scene-only clothes are no new look: the scene prompt describes them. You can add, change or delete such lines by hand; for prompts already in `prompts.txt`, replace the tags yourself or redo the chapters with Overwrite. A later look is drawn only once `default.png` exists; if it is missing, "2. Create references" makes it first and the later look on the next run.

## FLUX 3 Klein

"Image model" (Batch tab) picks the model. FLUX 3 Klein (quality) is the default; FLUX.2 klein (fast) is the earlier, faster model. Changing it frees the old model; the new one loads on the next start.

- Download: 15.5 GB (FP8 weights only) from sunjindou.de, by the setup or by PIXA on the first start; no account needed. A stopped download in PIXA continues where it ended.
- Licence: FLUX Kommunity License by Black Forest Labs (`LICENSE.md` and `NOTICE.md` are next to the model). Read it before commercial use.
- Ollama is needed: FLUX 3 expects long image descriptions, so the Ollama model from Options (default `gemma4:12b`) writes one per image. Start Ollama before Start; PIXA checks it every time.
- The descriptions are cached in `captions_cache.json` in the PIXA folder, so a stopped batch or a re-roll does not write them twice. A replaced reference image gets a new description.
- If Ollama does not answer (connection error or timeout), PIXA tries again after 10 s, 1 min and 5 min before the batch stops. Stop also works during these waits.
- A re-rolled image reuses its saved description; to get a new description delete `captions_cache.json` (or change the line in `prompts.txt`).
- Speed: about 40-75 s per image; loading takes 3-4 minutes; peak VRAM 13.7 GB.
- Need speed? Choose FLUX.2 klein (fast): about 16-43 s per image and no Ollama.

## Styles

"Style" (Batch and New reference tab, one shared setting) picks how images look: Korean Manhwa, Chinese Manhua, Anime Semi-Realistic, Anime Realistic, Realistic, Cinematic, or "From Library (style.txt)". The chosen text is added to every prompt. The list comes from `styles.txt` in the PIXA folder (`Name = text` per line); add your own lines and restart PIXA. Make references in the same style as the images, otherwise the reference pulls the picture towards its own look.

## Tips

- Location reference images must not show any character, otherwise the person appears twice in the result.
- "New reference" saves into the Library folder set on the Batch tab.
- Up to 3 references per image (the same name twice in one line counts once).
- Write tags inline where the name belongs in the sentence, e.g. `[Gu Tian] sits in front of [Shelter] at night`. PIXA puts the name back in place of the tag.

## Re-rolling

Existing images are skipped. To make an image again, delete its `NNN.png` and press Start. Stop ends the batch after the current image; Start continues where it left off.

## Measured on RTX 5080 Laptop

- Mode: for each prompt the transformer is moved to RAM while the text encoder runs on the GPU, then moved back (both together do not fit in 16 GB VRAM).
- First model load up to ~7-10 min from the E: drive (measured 395 s in a script, ~7 min in the GUI); afterwards fast while Windows still caches the files.
- 1920x1080: ~16 s per image without references, ~22 s with 1 reference, ~29-32 s with 2, ~43 s with 3; ~18 s for a German prompt.
- 1344x768: ~8 s without references, ~22 s with 2 references.
- Peak VRAM 12.2 GB; RAM use ~10 GB.
- English prompts are safest, German works.
- Chapters (gemma4:12b, Ollama 0.40.22): first request ~83 s while the model loads, then ~2-2.5 s per chapter for both "Find cast" and "Write prompts" (measured on chapters 1-3 of "Doomsday disaster", 11 prompts). A 76-chapter novel takes roughly 4-5 minutes per step. After a run `ollama ps` is empty.
