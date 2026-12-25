"""Read prompts.txt and resolve [Name] / [Name:look] tags to reference images."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from pixa_lang import T

MAX_REFS = 3
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
KINDS = (("character", "Characters"), ("location", "Locations"))
TAG_RE = re.compile(r"\[([^\[\]]+)\]")


@dataclass
class Ref:
    kind: str  # "character" or "location"
    name: str  # folder name as written on disk
    look: str  # file stem as written on disk
    path: Path


@dataclass
class Job:
    number: int  # image number, counts only prompt lines
    line_no: int  # 1-based line in prompts.txt
    text: str  # prompt with each tag replaced by its folder name
    refs: list[Ref]
    filename: str


def read_lines(path: Path) -> list[str]:
    data = Path(path).read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16")  # Notepad "Unicode"
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")  # Notepad "ANSI"
    return text.splitlines()


def read_style(library: Path) -> str:
    p = Path(library) / "style.txt"
    if not p.is_file():
        return ""
    return " ".join(line.strip() for line in read_lines(p) if line.strip())


def read_styles(path: Path) -> dict[str, str]:
    """styles.txt: one 'Name = prompt text' per line, '#' lines ignored. Missing file = no presets."""
    styles: dict[str, str] = {}
    if Path(path).is_file():
        for line in read_lines(path):
            name, sep, text = line.partition("=")
            if sep and name.strip() and not line.lstrip().startswith("#"):
                styles[name.strip()] = " ".join(text.split())
    return styles


def pick_style(choice: str, styles: dict[str, str], library: Path | None) -> str:
    """Preset text for the chosen style; anything else uses the Library's style.txt."""
    if choice in styles:
        return styles[choice]
    return read_style(library) if library else ""


def _key(s: str) -> str:
    return " ".join(s.split()).casefold()


def _images(folder: Path) -> list[Path]:
    return sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS),
                  key=lambda p: p.name.casefold())


def find_ref(library: Path, name: str, look: str | None) -> tuple[Ref | None, str | None]:
    """Return (ref, note). ref is None when not found; note then says why."""
    for kind, sub in KINDS:
        base = Path(library) / sub
        if not base.is_dir():
            continue
        folder = next((d for d in base.iterdir() if d.is_dir() and _key(d.name) == _key(name)), None)
        if folder is None:
            continue
        images = _images(folder)
        if not images:
            return None, T("prm.no_images", name=folder.name)
        if look:
            hit = next((p for p in images if _key(p.stem) == _key(look)), None)
            if hit is None:
                return None, T("prm.no_look", name=folder.name, look=look)
            return Ref(kind, folder.name, hit.stem, hit), None
        hit = next((p for p in images if p.stem.casefold() == "default"), None)
        if hit is not None:
            return Ref(kind, folder.name, hit.stem, hit), None
        first = images[0]
        return Ref(kind, folder.name, first.stem, first), T(
            "prm.no_default", name=folder.name, file=first.name)
    return None, T("prm.unknown", name=name)


def parse_prompts(lines: list[str], library: Path) -> tuple[list[Job], list[str], list[str]]:
    """Return (jobs, errors, notes). Do not start a batch while errors is not empty."""
    jobs: list[Job] = []
    errors: list[str] = []
    notes: list[str] = []
    for line_no, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        refs: list[Ref] = []

        def resolve(m: re.Match) -> str:
            name, _, look = m.group(1).partition(":")
            ref, note = find_ref(library, name.strip(), look.strip() or None)
            if ref is None:
                errors.append(T("prm.line", line=line_no, text=note))
                return m.group(0)
            if all(r.path != ref.path for r in refs):  # same tag twice = one reference image
                if note:
                    notes.append(T("prm.line", line=line_no, text=note))
                refs.append(ref)
            return ref.name  # keep the name where it stands in the sentence

        text = " ".join(TAG_RE.sub(resolve, line).split())
        if len(refs) > MAX_REFS:
            errors.append(T("prm.line", line=line_no, text=T("prm.max_refs", max=MAX_REFS, count=len(refs))))
        number = len(jobs) + 1
        jobs.append(Job(number, line_no, text, refs, f"{number:03d}.png"))
    return jobs, errors, notes


def build_prompt(job: Job, style: str) -> str:
    parts = [f"Image {i} shows {ref.name}." for i, ref in enumerate(job.refs, start=1)]
    if job.text:
        parts.append(job.text.rstrip(". ") + "." if style else job.text)
    if style:
        parts.append(style)
    return " ".join(parts)
