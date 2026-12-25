"""Chapters to prompts.txt: read chapter files, find the cast, and write prompts through a text model
(local Ollama here, online providers in pixa_online)."""
from __future__ import annotations

import base64
import csv
import hashlib
import http.client
import json
import os
import re
import shutil
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from pixa_lang import Problem, T
from pixa_prompts import KINDS, MAX_REFS, TAG_RE, find_ref, read_lines

CHAPTER_EXTS = (".txt", ".md")
PREFIX_RE = re.compile(r"^(chapter|kapitel)\s+\d+\s*[:.\-–—]?\s*", re.IGNORECASE)


@dataclass
class Chapter:
    number: int  # 1-based position in natural file order
    title: str
    text: str
    path: Path


def _sort_key(path: Path) -> list:
    parts = re.split(r"(\d+)", path.name.casefold())
    return [int(p) if p.isdigit() else p for p in parts]


def _title(lines: list[str]) -> str:
    first = next((ln.strip() for ln in lines if ln.strip()), "")
    plain = first.lstrip("#").strip()
    return PREFIX_RE.sub("", plain, count=1).strip() or plain


def list_chapters(folder: Path) -> list[Chapter]:
    files = [p for p in Path(folder).iterdir()
             if p.is_file() and p.suffix.casefold() in CHAPTER_EXTS]
    chapters: list[Chapter] = []
    for path in sorted(files, key=_sort_key):
        lines = read_lines(path)
        text = "\n".join(lines).strip()
        if text:
            chapters.append(Chapter(len(chapters) + 1, _title(lines), text, path))
    return chapters


def image_count(text: str, words_per_image: int) -> int:
    return max(1, round(len(text.split()) / words_per_image))


WORD_RE = re.compile(r"\S+")
SENTENCE_END_RE = re.compile(r"[.!?…。！？][\"'”’)\]»」』]*$")


def split_parts(text: str, n: int) -> list[tuple[int, int, str]]:
    """Cut text into n runs of near-equal word count, at a sentence end when one is close.
    Returns (start_word, end_word, text) per part; end_word is exclusive."""
    spans = [m.span() for m in WORD_RE.finditer(text)]
    total = len(spans)
    n = max(1, min(n, total))
    ends = [i + 1 for i, (_, b) in enumerate(spans[:-1])
            if SENTENCE_END_RE.search(text[spans[i][0]:b]) or "\n" in text[b:spans[i + 1][0]]]
    cuts = [0]
    for k in range(1, n):
        target = round(k * total / n)
        lo, hi = cuts[-1] + 1, total - (n - k)
        near = [c for c in ends if lo <= c <= hi and abs(c - target) <= total / (2 * n)]
        cuts.append(min(near, key=lambda c: abs(c - target)) if near else min(max(target, lo), hi))
    cuts.append(total)
    return [(a, b, text[spans[a][0]:spans[b - 1][1]]) for a, b in zip(cuts, cuts[1:])]


def library_names(library: Path) -> list[str]:
    names = set()
    for _, folder in KINDS:
        root = Path(library) / folder
        if root.is_dir():
            names.update(d.name for d in root.iterdir() if d.is_dir())
    # keep only names PIXA's parser can resolve (also drops folders without images)
    return sorted((n for n in names if find_ref(library, n, None)[0] is not None), key=str.casefold)


def clean_prompt(text: str, known: list[str]) -> str:
    """One line, no '#' prefix, and only tags PIXA's parser accepts."""
    text = re.sub(r"^[#\s]+", "", " ".join(text.split()))
    known_keys = {k.casefold() for k in known}
    seen: set[str] = set()

    def fix(tag: str) -> str:
        name = tag.split(":")[0].strip()
        key = name.casefold()
        if key not in known_keys:
            return name
        if key not in seen and len(seen) >= MAX_REFS:
            return name
        seen.add(key)
        return f"[{name}]"

    parts = TAG_RE.split(text)  # even = plain text, odd = tag contents
    out = [fix(p) if i % 2 else p.replace("[", "").replace("]", "") for i, p in enumerate(parts)]
    return " ".join("".join(out).split())


@dataclass
class CastHit:
    name: str
    kind: str
    look: str
    chapters: int
    looks: list[tuple[int, str]] = field(default_factory=list)  # (chapter, note) per chapter, for merge_looks
    phases: list[tuple[str, int, str]] = field(default_factory=list)  # (look name, from chapter, look) after default
    hair: list[tuple[int, str, float]] = field(default_factory=list)  # (chapter, colour, weight), see hair_colours


@dataclass
class CastEntry:
    name: str
    kind: str
    look: str
    look_name: str = "default"  # file stem of the reference image
    start: int = 1  # first chapter this look is used in


START_RE = re.compile(r"\s*\|\s*(?:from|ab)?\s*(?:chapter|kapitel)\s*(\d+)\s*\.?\s*$", re.IGNORECASE)


def cast_name(name: str) -> str:
    """The name as cast.txt stores it: '|' splits columns and ':' starts a look name."""
    return name.replace("|", "/").replace(":", "-")


def read_cast(path: Path) -> list[CastEntry]:
    if not Path(path).is_file():
        return []
    entries = []
    for line in read_lines(path):
        if line.startswith("#"):
            continue
        m = START_RE.search(line)
        start = int(m.group(1)) if m else 1
        parts = [p.strip() for p in line[:m.start() if m else len(line)].split("|", 2)]
        if len(parts) == 3:
            name, _, look_name = parts[0].partition(":")
            entries.append(CastEntry(name.strip(), parts[1], parts[2], look_name.strip() or "default", start))
    return entries


CAST_HEADER = ("# Name | character or location | look  -  edit freely, PIXA only adds new names. "
               "Later looks: Name:look | kind | look | from chapter N")


def update_cast(path: Path, hits: dict[str, CastHit], min_chapters: int = 2) -> int:
    path = Path(path)
    known = {e.name.casefold() for e in read_cast(path)}
    new = sorted((h for h in hits.values()
                  if h.chapters >= min_chapters and cast_name(h.name).casefold() not in known),
                 key=lambda h: (-h.chapters, h.name.casefold()))
    if not new:
        return 0
    clean = lambda v: v.replace("|", "/")
    rows = []
    for h in new:
        name = cast_name(h.name)
        rows.append(f"{name} | {h.kind} | {clean(h.look)}")
        rows += [f"{name}:{look_name} | {h.kind} | {clean(look)} | from chapter {start}"
                 for look_name, start, look in h.phases]
    prefix = ""
    if not path.is_file():
        rows.insert(0, CAST_HEADER)
    else:
        data = path.read_bytes()
        if data and not data.endswith(b"\n"):
            prefix = "\n"  # never glue an entry onto the last line
    with path.open("a", encoding="utf-8") as f:
        f.write(prefix + "\n".join(rows) + "\n")
    return len(new)


# (system, user, schema) -> parsed JSON object. Raises ValueError on a broken
# answer and OSError (incl. URLError) when the model cannot be reached.
ChatFn = Callable[[str, str, dict], dict]
Progress = Callable[[int, int, str], None]


class ChapterError(Exception):
    """Message always starts with 'Chapter N: ' (in the UI language)."""


class OllamaError(OSError):
    """Ollama answered with an HTTP error: it refused this request, but it is running."""


class ProviderError(OllamaError):
    """An online provider refuses every request (wrong key, no credit, unknown model): the run ends at once."""


class Refused(ValueError):
    """The model declines to work on this text; asking again changes nothing."""


CAST_SCHEMA = {"type": "object", "properties": {"entries": {"type": "array", "items": {
    "type": "object", "properties": {
        "name": {"type": "string"},
        "kind": {"type": "string", "enum": ["character", "location"]},
        "look": {"type": "string"}},
    "required": ["name", "kind", "look"]}}}, "required": ["entries"]}


def cast_request(chapter: Chapter) -> tuple[str, str, dict]:
    system = (
        "You read a novel chapter and list the recurring named characters and the "
        "important locations in it, for an image generator.\n"
        "- Only named characters likely to appear again, and places that matter. "
        "Skip one-off extras.\n"
        "- kind is 'character' or 'location'.\n"
        "- look: physical appearance only, in English, as detailed as the chapter allows. "
        "Characters: ethnicity, gender, age or apparent age, height and build, face shape, "
        "eye shape and colour, eyebrows, skin tone, hair colour, length and style, facial hair, "
        "how attractive, distinctive marks, and the outfit they wear most: every piece of clothing "
        "with its colour, material and fit, plus shoes and accessories. "
        "Locations: country and era style, architecture, size, building materials, colours, "
        "layout, lighting, notable objects.\n"
        "- One fixed look: never write 'or' alternatives; if the chapter shows several outfits, "
        "keep the one worn most.\n"
        "- Never describe actions, poses, moods or where a character is. No personality "
        "or backstory.\n"
        "- Write only what the chapter states or clearly implies. Never invent details; "
        "leave out what it does not say and never mention that something is unknown. "
        "An empty look is fine.\n"
        "- Use the name exactly as the chapter spells it.")
    return system, f"Chapter {chapter.number}: {chapter.title}\n\n{chapter.text}", CAST_SCHEMA


def prompts_request(chapter: Chapter, parts: list[tuple[int, int, str]], known: list[str],
                    cast: list[CastEntry]) -> tuple[str, str, dict]:
    n = len(parts)
    rules = [
        f"The chapter is cut into {n} numbered parts. Write exactly {n} image prompts, "
        "one per part, in order: prompt 1 shows a moment from part 1, prompt 2 from part 2, "
        "and so on.",
        "Each prompt shows one visible moment in 40 to 70 words, one line, English. Include: "
        "the framing and camera angle (close-up, wide shot, low angle, ...); who is there, their pose, "
        "action, facial expression and what they wear in this scene; the exact place with two or three "
        "concrete background details; the time of day, weather and main light source; the mood.",
        "Keep places, buildings, people and objects true to the story's world and country, "
        "as the chapter describes them.",
        "No text, letters or signs in the image. Never name an art style.",
        "At most 3 [Name] tags per prompt, placed where the name stands in the sentence."]
    if known:
        rules.append("These names have reference images. Write each one in square "
                     "brackets exactly as given, e.g. [" + known[0] + "]: "
                     + ", ".join(known) + ". Tag a name only when that character or "
                     "place appears in that moment.")
    keys = {" ".join(k.split()).casefold() for k in known}
    others = [c for c in cast if " ".join(c.name.split()).casefold() not in keys]
    if others:
        rules.append("Other characters and places have no reference image. Describe "
                     "them with their look instead of just the name:\n"
                     + "\n".join(f"- {c.name}: {c.look}" for c in others))
    schema = {"type": "object", "properties": {"prompts": {
        "type": "array", "items": {"type": "string"}, "minItems": n, "maxItems": n}},
        "required": ["prompts"]}
    text = "\n\n".join(f"--- Part {i} ---\n{t}" for i, (_, _, t) in enumerate(parts, 1))
    return "\n".join(rules), f"Chapter {chapter.number}: {chapter.title}\n\n{text}", schema


def _ask(chapter: Chapter, chat: ChatFn, request: tuple[str, str, dict], parse):
    """One chat call plus exactly one retry on a broken answer."""
    for attempt in (1, 2):
        try:
            return parse(chat(*request))
        except (ProviderError, Refused):
            raise
        except OSError as e:
            raise ChapterError(T("chp.lost", num=chapter.number, error=e))
        except (ValueError, KeyError, TypeError) as e:
            if attempt == 2:
                raise ChapterError(T("chp.broken", num=chapter.number, error=e))


HAIR_WORDS = {"dark": "black dark jet raven", "white": "white silver silvery grey gray", "blonde": "blonde blond golden gold",
              "red": "red crimson scarlet", "brown": "brown chestnut", "blue": "blue", "purple": "purple violet",
              "green": "green", "pink": "pink"}
HAIR_COLOURS = {word: colour for colour, words in HAIR_WORDS.items() for word in words.split()}
_ANY = "|".join(HAIR_COLOURS)
# the colour word next to "hair", not that of eyes, clothes or a hair tie
HAIR_RE = re.compile(rf"\b({_ANY})(?:[\s,-]+(?!(?:{_ANY}|in|his|her|the|with|eyes?|skin|robes?|suit)\b)\w+){{0,3}}"
                     r"[\s,-]+hair(?:s|ed)?\b(?!\s*(?:tie|pin|clip|band|orn|crown))", re.IGNORECASE)
GUESSED = 0.05  # weight of a hair colour the chapter does not contain: the model often invents "dark hair"


def hair_colours(text: str) -> list[str]:
    # shortcut: English only; in another language hair colours are not checked, add its words when a novel needs it
    return [HAIR_COLOURS[m.group(1).lower()] for m in HAIR_RE.finditer(text)]


NOTES_NAME = "cast_notes.jsonl"  # next to cast.txt
MAX_CHAPTER_CHARS = 90_000  # longer text does not fit num_ctx 32768


def _load_notes(path: Path) -> dict[str, dict]:
    """Saved answers by request key; a line cut off by a crash is skipped, its chapter is read again."""
    saved = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").split("\n"):
            try:
                row = json.loads(line)
                saved[row["key"]] = row["answer"]
            except (ValueError, KeyError, TypeError):
                continue
    return saved


def find_cast(chapters: list[Chapter], chat: ChatFn, stop: threading.Event, on_progress: Progress,
              notes: Path | None = None, model: str = "") -> dict[str, CastHit]:
    """With a notes file every answer is saved at once and a chapter in it is not read again
    (unless its text, the request or the model changed)."""
    hits: dict[str, CastHit] = {}
    saved = _load_notes(notes) if notes else {}

    def parse(answer: dict) -> list[CastEntry]:
        for e in answer["entries"]:
            if not all(isinstance(e[k], str) for k in ("name", "kind", "look")):
                raise TypeError("entry fields must be strings")
        out = [CastEntry(e["name"].strip(), e["kind"], e["look"].strip())
               for e in answer["entries"]]
        if any(e.kind not in ("character", "location") for e in out):
            raise ValueError("unknown kind")
        return [e for e in out if e.name]

    for i, ch in enumerate(chapters, 1):
        if stop.is_set():
            break
        if len(ch.text) > MAX_CHAPTER_CHARS:  # e.g. the whole novel in one file next to its chapters
            on_progress(i, len(chapters), Problem(T("chp.too_long", num=ch.number, file=ch.path.name,
                                                    chars=len(ch.text), max=MAX_CHAPTER_CHARS)))
            continue
        seen, in_text = set(), set(hair_colours(ch.text))
        request = cast_request(ch)
        key = hashlib.sha256("\x1f".join((model, *request[:2])).encode("utf-8", "replace")).hexdigest()
        try:
            entries = parse(saved[key])
            note = T("chp.saved_notes")
        except (KeyError, ValueError, TypeError):
            try:
                entries = _ask(ch, chat, request, parse)
            except Refused as e:  # one chapter must not block all chapters after it
                on_progress(i, len(chapters), Problem(T("chp.refused", num=ch.number, name=e)))
                continue
            note = ""
            if notes:
                row = {"key": key, "chapter": ch.number,
                       "answer": {"entries": [{"name": e.name, "kind": e.kind, "look": e.look} for e in entries]}}
                with notes.open("a", encoding="utf-8") as f:
                    f.write("\n" + json.dumps(row, ensure_ascii=False))  # newline first: never glued to a cut-off line
        for e in entries:
            key = e.name.casefold()
            if key in seen:
                continue
            seen.add(key)
            hit = hits.get(key)
            if hit is None:
                hit = hits[key] = CastHit(e.name, e.kind, e.look, 0)
            elif len(e.look) > len(hit.look):
                hit.look = e.look
            hit.chapters += 1
            if e.look:
                hit.looks.append((ch.number, e.look))
            if e.kind == "character" and (colours := hair_colours(e.look)):
                hit.hair.append((ch.number, colours[0], 1 if colours[0] in in_text else GUESSED))
        on_progress(i, len(chapters), T("chp.chapter", num=ch.number, title=ch.title, note=note))
    return hits


MAX_LOOKS = 4
MIN_NOTES = 6  # fewer notes cannot prove a lasting change: one look
NOTES_CHARS = 60_000  # notes per request, about 15,000 tokens: notes, rules and answer fit num_ctx 32768
SORT_NOTES = 60  # notes sorted per request
Notes = list[tuple[int, str]]  # (chapter, note)


def _objects(key: str, fields: dict, least: int, most: int) -> dict:
    """JSON schema of an answer {key: [least to most objects with these fields]}."""
    return {"type": "object", "required": [key], "properties": {key: {
        "type": "array", "minItems": least, "maxItems": most,
        "items": {"type": "object", "properties": fields, "required": list(fields)}}}}


def _note_text(notes: Notes, limit: int = NOTES_CHARS) -> str:
    """The notes one per line; too many are thinned evenly, so the whole story stays covered."""
    lines = [f"- Chapter {n}: {x}" for n, x in notes]
    return "\n".join(lines[::sum(len(ln) + 1 for ln in lines) // limit + 1])


def _stretches(seen: list[tuple[int, str, float]], limit: int, cost: float, again: bool = False) -> list[tuple[int, str]]:
    """Cut the story, given as (chapter, type, weight), into 1 to limit stretches [(start, type)] so that as
    many notes as possible show the type of their stretch. Every new stretch has to win clearly more
    notes than it costs, so clothes for one scene never become a look. A type returns only with again."""
    types = sorted({t for _, t, _ in seen})
    best = {(frozenset([t]), 1, t): (0, [(seen[0][0], t)]) for t in types}  # (used, count, current) -> (score, stretches)
    for chapter, shown, weight in seen:
        step = {}
        for (used, count, now), (score, path) in best.items():
            for t in types:
                if t != now and (count == limit or t in used and not again):
                    continue
                state = (used | {t}, count + (t != now), t)
                new = score + weight * (t == shown) - cost * (t != now)
                if state not in step or new > step[state][0]:
                    step[state] = (new, path if t == now else path + [(chapter, t)])
        best = step
    return max(best.values(), key=lambda v: v[0])[1]


@dataclass
class Look:
    start: int  # first chapter
    change: str  # what is new, for the look name
    outfit: str  # type of look, "" when there is only one
    hair: str  # colour as in HAIR_WORDS, "" when no note names one
    notes: Notes


HAIR_COST = 4


def _find_looks(hit: CastHit, ask) -> list[Look]:
    """Hair colour and outfit change at different times, so each gets its own stretches; a look starts
    where one of them changes."""
    many = len(hit.looks) >= MIN_NOTES
    hair = _stretches(hit.hair, MAX_LOOKS if many else 1, HAIR_COST, again=True) if hit.hair else [(0, "")]
    outfits = _find_outfits(hit, ask, MAX_LOOKS + 1 - len(hair))
    first = hit.looks[0][0]
    starts = [first] + sorted({n for n, *_ in outfits[1:]} | {n for n, _ in hair[1:] if n > first})
    looks: list[Look] = []
    for start, end in zip(starts, starts[1:] + [float("inf")]):
        _, outfit, notes = ([o for o in outfits if o[0] <= start] or outfits[:1])[-1]
        colour = ([c for n, c in hair if n <= start] or [hair[0][1]])[-1]
        change = outfit if looks and outfit != looks[-1].outfit else f"{colour} hair"
        looks.append(Look(start, change, outfit, colour, [x for x in notes if start <= x[0] < end] or notes))
    return looks


def _find_outfits(hit: CastHit, ask, limit: int) -> list[tuple[int, str, Notes]]:
    """[(from chapter, type of look, notes that show it)]: the model names the types and sorts every note
    into one; the code, not the model, decides which of them last long enough to be a look."""
    single = [(hit.looks[0][0], "", hit.looks)]
    if len(hit.looks) < MIN_NOTES or limit == 1:
        return single
    if hit.kind == "location":
        by = "the lasting state of the place (for example intact, extended, ruined, rebuilt)"
        no = "weather, seasons, light, crowds or a fight going on"
    else:
        by = ("the outfit (for example modern suit, combat gear, imperial robe) or a lasting change of the "
              "body (for example aging, a transformation)")
        no = ("hair colour, undress, torn, dirty or bloody clothes, wounds, illness, crying, distress, moods "
              "or powers in use")
    text = {"type": "string"}

    def types(answer: dict) -> dict[str, str]:
        found = {t["name"].strip(): t["description"].strip() for t in answer["types"]}
        found.pop("none", None)
        if not found:
            raise ValueError("no types")
        return found

    found = ask(
        f"The notes describe the {hit.kind} '{hit.name}' in different chapters of a novel. Sort them into "
        f"1 to 6 types by {by}. Put similar notes into one type: shades, wording and small details make no "
        "new type; types differ so clearly that a viewer sees it at once. Cover the whole story, from the "
        f"first note to the last. Never make a type for {no}, and none for notes that are vague. Name each "
        "type with one or two lowercase English words and describe it in one short sentence.",
        _note_text(hit.looks), _objects("types", {"name": text, "description": text}, 1, 6), types)
    if len(found) == 1:
        return single
    rules = (f"Each note describes the {hit.kind} '{hit.name}' in one chapter. Give every note, in order, "
             f"the type it shows. Use 'none' when the note does not say it clearly or shows only {no}.\n"
             "Types:\n" + "\n".join(f"- {n}: {d}" for n, d in found.items()))
    fields = {"chapter": {"type": "integer"}, "type": {"type": "string", "enum": [*found, "none"]}}
    shown = {}
    for i in range(0, len(hit.looks), SORT_NOTES):
        part = hit.looks[i:i + SORT_NOTES]
        shown |= ask(rules, _note_text(part), _objects("notes", fields, len(part), len(part)),
                     lambda answer: {x["chapter"]: x["type"] for x in answer["notes"]})
    seen = [(n, shown[n], 1) for n, _ in hit.looks if shown.get(n) in found]
    if not seen:
        return single
    cuts = _stretches(seen, limit, max(2, 0.03 * len(seen)))
    if len(cuts) == 1:
        return [(hit.looks[0][0], cuts[0][1], [x for x in hit.looks if shown.get(x[0]) == cuts[0][1]])]
    ends = [start for start, _ in cuts[1:]] + [float("inf")]
    return [(start, t, [x for x in hit.looks if start <= x[0] < end and shown.get(x[0]) == t])
            for (start, t), end in zip(cuts, ends)]


def _describe_looks(hit: CastHit, looks: list[Look], ask) -> list[str]:
    """One complete description per look, all in one request so face and build stay the same."""
    if hit.kind == "location":
        fields = ("country and era style, architecture, building materials and colours, the layout "
                  "seen from one typical establishing view, landmarks, ground, vegetation and typical "
                  "lighting. No list of rooms, systems or events.")
    else:
        fields = ("apparent ethnicity, gender, exact apparent age, height and build, face shape, eye "
                  "shape and colour, eyebrows, skin tone, hair colour, length and style, facial hair, "
                  "distinctive marks; then one fixed everyday outfit: every garment with its colour, "
                  "material and fit, plus shoes and accessories.")
    count = len(looks)
    system = (
        f"Write {count} fixed reference description{'s' * (count > 1)} of the {hit.kind} '{hit.name}' from a "
        "novel, in English, for an image generator that must draw it exactly the same way in every picture. "
        + (f"The {hit.kind} changes during the story: write one description per numbered look, in order, "
           "each complete on its own. What the notes do not change stays the same in every look. "
           if count > 1 else "") +
        "The notes come from different chapters, in story order. Facts from the notes always win; if notes "
        "of one look contradict, keep the one most notes agree on, otherwise the latest. "
        + ("The hair colour in the heading of a look is checked and certain, even where its notes say "
           "otherwise: write it directly before the word 'hair'. " if any(x.hair for x in looks) else "") +
        "Fill every "
        "detail the notes leave open with one specific, plausible choice that fits the story's world, "
        "country and era and this role, so nothing stays vague. Never write 'or', 'various', 'sometimes' or "
        "'in some settings', and never mention that something is unknown. Cover: " + fields + " "
        "Drop actions, poses, moods, things held in the hand, temporary states (sweat, wounds, emotions) "
        "and situations. In name repeat the name of the look; in look write only the description itself, 80 to "
        "130 words of plain sentences: no heading, no number, no chapters and no remarks about the notes or "
        "these rules.")
    heads = [", ".join(filter(None, (x.outfit, x.hair and f"{x.hair} hair"))) for x in looks]
    user = "\n\n".join(f"Look {i}{f' ({h})' if h else ''}:\n{_note_text(x.notes, NOTES_CHARS // count)}"
                       for i, (h, x) in enumerate(zip(heads, looks), 1))

    def texts(answer: dict) -> list[str]:
        out = [" ".join(x["look"].split()) for x in answer["looks"]]
        if len(out) != count or not all(out):
            raise ValueError("a look is missing")
        if any(REMARK_RE.search(x) for x in out):  # it would end up in the image prompt
            raise ValueError("a look contains a heading or a remark")
        for x, look in zip(out, looks):
            if look.hair and (hair_colours(x) or [look.hair])[0] != look.hair:
                raise ValueError(f"a look has the wrong hair colour, not {look.hair}")
        return out

    return ask(system, user, _objects("looks", {"name": {"type": "string"}, "look": {"type": "string"}}, count, count), texts)


REMARK_RE = re.compile(r"^\W*(?:look|description)?\s*\d+\s*(?:$|[(:.\-–—])|\bchapters?\s+\d|\bthe notes\b",
                       re.IGNORECASE)


class _Stopped(Exception):
    pass


def merge_looks(hits: dict[str, CastHit], chat: ChatFn, stop: threading.Event,
                on_progress: Progress, skip: set[str] = frozenset(), min_chapters: int = 2,
                on_done: Callable[[str], None] = lambda key: None) -> list[str]:
    """Turn each new recurring entry's notes from all chapters into strong, complete looks: one
    'default' plus up to 3 later looks where the appearance changes for good (hit.phases).
    The reference images are drawn from them, so they must leave nothing vague.
    on_done(key) runs after each finished hit, so the caller can save it at once.
    Returns the keys of hits without a finished look (failed or stopped); one failure does not end the
    run, three lost connections in a row do."""
    def ask(system: str, user: str, schema: dict, parse):
        for attempt in (1, 2):
            if stop.is_set():
                raise _Stopped
            try:
                return parse(chat(system, user, schema))
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                if attempt == 2:
                    raise ValueError(f"broken answer from the model: {e!r}") from e

    todo = [(k, h) for k, h in hits.items()
            if h.chapters >= min_chapters and cast_name(h.name).casefold() not in skip and h.looks]
    undone, lost = {k for k, _ in todo}, 0
    for i, (key, hit) in enumerate(todo, 1):
        if lost == 3:
            break
        try:
            looks = _find_looks(hit, ask)
            texts = _describe_looks(hit, looks, ask)
        except _Stopped:
            break
        except ProviderError:
            raise
        except (OSError, ValueError) as e:
            lost = lost + 1 if isinstance(e, OSError) and not isinstance(e, OllamaError) else 0
            on_progress(i, len(todo), Problem(T("chp.look_failed", name=hit.name, error=f"{type(e).__name__}: {e}")))
            continue
        lost = 0
        names = ["default"]
        for look in looks[1:]:  # look name = file name of the reference image
            name = re.sub(r"[^a-z0-9]+", "-", look.change.casefold())[:30].strip("-")
            names.append(name if name and name not in names else f"look-{len(names) + 1}")
        hit.look = texts[0]
        hit.phases = [(name, look.start, text) for name, look, text in zip(names[1:], looks[1:], texts[1:])]
        undone.discard(key)
        on_done(key)
        on_progress(i, len(todo), T("chp.look", name=hit.name) + "".join(
            T("chp.look_from", look=n, num=c) for n, c, _ in hit.phases))
    return [k for k, _ in todo if k in undone]


HEADER_RE = re.compile(r"^#\s*Chapter\s+(\d+)\b", re.IGNORECASE)


def existing_chapters(prompts_path: Path) -> set[int]:
    if not Path(prompts_path).is_file():
        return set()
    return {int(m.group(1)) for ln in read_lines(prompts_path)
            if (m := HEADER_RE.match(ln))}


def backup_prompts(prompts_path: Path) -> Path:
    bak = Path(prompts_path).with_name("prompts.bak.txt")
    shutil.copyfile(prompts_path, bak)
    timeline = Path(prompts_path).with_name(TIMELINE_NAME)
    if timeline.is_file():
        shutil.copyfile(timeline, timeline.with_name("timeline.bak.csv"))
    return bak


# One row per image: where its part sits in the chapter text, so a video editor can time it.
TIMELINE_NAME = "timeline.csv"
TIMELINE_FIELDS = ["file", "chapter", "title", "image", "start_word", "end_word",
                   "chapter_words", "first_words", "prompt"]


def _prompt_count(prompts_path: Path) -> int:
    """Images PIXA's batch would number before anything is appended (same rule as parse_prompts)."""
    if not prompts_path.is_file():
        return 0
    return sum(1 for ln in read_lines(prompts_path) if ln.strip() and not ln.strip().startswith("#"))


def _append_timeline(path: Path, ch: Chapter, parts: list[tuple[int, int, str]],
                     lines: list[str], before: int) -> None:
    new = not path.is_file() or not path.stat().st_size
    with path.open("a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(TIMELINE_FIELDS)
        for k, ((a, b, text), prompt) in enumerate(zip(parts, lines), 1):
            w.writerow([f"{before + k:03d}.png", ch.number, ch.title, k, a, b, parts[-1][1],
                        " ".join(text.split()[:12]), prompt])


def _drop_timeline(path: Path, chapters: set[int]) -> None:
    """Remove the rows of chapters that are not in prompts.txt: PIXA ended between the two files."""
    if not path.is_file():
        return
    try:
        with path.open(encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
    except (ValueError, csv.Error):  # re-saved by another program: leave it alone
        return
    if not rows or rows[0] != TIMELINE_FIELDS:
        return
    keep = [r for r in rows if len(r) < 2 or r[1] not in {str(n) for n in chapters}]
    if len(keep) < len(rows):
        tmp = path.with_name(path.name + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows(keep)
        os.replace(tmp, path)


def active_cast(cast: list[CastEntry], chapter: int) -> list[CastEntry]:
    """One entry per name, in file order: the look in force at this chapter."""
    groups: dict[str, list[CastEntry]] = {}
    for e in cast:
        groups.setdefault(" ".join(e.name.split()).casefold(), []).append(e)
    out = []
    for es in groups.values():
        started = [e for e in es if e.start <= chapter]
        # ties: the later line in cast.txt wins
        out.append(max(reversed(started), key=lambda e: e.start) if started else min(es, key=lambda e: e.start))
    return out


def with_looks(line: str, looks: dict[str, str]) -> str:
    """[Name] -> [Name:look] for names whose look of this chapter has a reference image."""
    def tag(m: re.Match) -> str:
        look = looks.get(" ".join(m.group(1).split()).casefold())
        return f"[{m.group(1)}:{look}]" if look else m.group(0)
    return TAG_RE.sub(tag, line)


def write_prompts(chapters: list[Chapter], prompts_path: Path, known: list[str],
                  cast: list[CastEntry], words_per_image: int, chat: ChatFn,
                  stop: threading.Event, on_progress: Progress, library: Path | None = None) -> int:
    prompts_path = Path(prompts_path)
    # later looks only once their reference image exists, so the batch never stops on a missing one
    drawn = {(" ".join(e.name.split()).casefold(), e.look_name) for e in cast
             if e.look_name != "default" and library is not None
             and find_ref(library, e.name, e.look_name)[0] is not None}
    if prompts_path.is_file() and prompts_path.read_bytes()[:2] in (b"\xff\xfe", b"\xfe\xff"):
        raise ValueError(T("chp.utf16"))
    done = existing_chapters(prompts_path)
    todo = [c for c in chapters if c.number not in done]
    _drop_timeline(prompts_path.with_name(TIMELINE_NAME), {c.number for c in todo})
    written = 0
    for i, ch in enumerate(todo, 1):
        if stop.is_set():
            break
        if len(ch.text) > MAX_CHAPTER_CHARS:  # e.g. the whole novel in one file next to its chapters
            on_progress(i, len(todo), Problem(T("chp.too_long", num=ch.number, file=ch.path.name,
                                                chars=len(ch.text), max=MAX_CHAPTER_CHARS)))
            continue
        parts = split_parts(ch.text, image_count(ch.text, words_per_image))
        n = len(parts)
        now = active_cast(cast, ch.number)
        looks = {k: e.look_name for e in now
                 if ((k := " ".join(e.name.split()).casefold()), e.look_name) in drawn}

        def parse(answer: dict) -> list[str]:
            if not all(isinstance(p, str) for p in answer["prompts"]):
                raise TypeError("prompts must be strings")
            lines = [with_looks(c, looks) for p in answer["prompts"] if (c := clean_prompt(p, known))][:n]
            if not lines:
                raise ValueError("no prompts")
            return lines

        try:
            lines = _ask(ch, chat, prompts_request(ch, parts, known, now), parse)
        except Refused as e:
            on_progress(i, len(todo), Problem(T("chp.refused", num=ch.number, name=e)))
            continue
        if len(lines) != n:  # an empty prompt was dropped: spread the rest evenly instead
            parts = split_parts(ch.text, len(lines))
        # timeline first: if it fails, the chapter is not in prompts.txt and Continue redoes it
        _append_timeline(prompts_path.with_name(TIMELINE_NAME), ch, parts, lines,
                         _prompt_count(prompts_path))
        block = "\n".join([f"# Chapter {ch.number}: {ch.title}"] + lines) + "\n"
        # one append per chapter: a crash never leaves half a chapter in the file
        if prompts_path.is_file() and prompts_path.stat().st_size:
            with prompts_path.open("rb") as f:
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    block = "\n" + block
        with prompts_path.open("a", encoding="utf-8", newline="") as f:
            f.write(block)
            f.flush()
            os.fsync(f.fileno())
        written += len(lines)
        on_progress(i, len(todo), T("chp.chapter", num=ch.number, title=ch.title, note=""))
    return written


OLLAMA_URL = "http://127.0.0.1:11434"  # not "localhost": Windows tries ::1 first
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never use a system proxy for local calls
DEFAULT_MODEL = "gemma4:12b"


def _post(url: str, path: str, body: dict, timeout: float):
    req = urllib.request.Request(url + path, json.dumps(body).encode("utf-8"),
                                 {"Content-Type": "application/json"})
    return _OPENER.open(req, timeout=timeout)


def check_ollama(model: str, url: str = OLLAMA_URL) -> tuple[bool, bool]:
    """Return (server running, model installed)."""
    try:
        with _OPENER.open(url + "/api/tags", timeout=3) as r:
            names = {m["name"] for m in json.load(r)["models"]}
    except (OSError, ValueError, KeyError, TypeError):
        return False, False
    return True, model in names or (":" not in model and f"{model}:latest" in names)


def pull_model(model: str, on_progress: Callable[[str], None], url: str = OLLAMA_URL) -> None:
    with _post(url, "/api/pull", {"model": model, "stream": True}, 600) as r:
        for raw in r:
            if not raw.strip():
                continue
            line = json.loads(raw)
            if "error" in line:
                raise RuntimeError(line["error"])
            status = line.get("status", "")
            if line.get("total"):
                status += f" {line.get('completed', 0) * 100 // line['total']}%"
            on_progress(status)


def make_chat(model: str, url: str = OLLAMA_URL) -> ChatFn:
    def chat(system: str, user: str, schema: dict) -> dict:
        num_ctx = min(32768, max(8192, ((len(system) + len(user)) // 3 + 2048 + 1023) // 1024 * 1024))
        # shortcut: Ollama truncates chapters over ~90,000 characters; split them only when a project has such chapters
        body = {"model": model, "stream": False, "think": False, "format": schema,
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}],
                "options": {"num_ctx": num_ctx}}
        try:
            with _post(url, "/api/chat", body, 600) as r:
                envelope = json.load(r)
        except urllib.error.HTTPError as e:  # keep Ollama's message; still an OSError
            raise OllamaError(f"Ollama error {e.code}: {e.read().decode(errors='replace')[:200]}") from e
        except http.client.HTTPException as e:  # e.g. IncompleteRead when Ollama dies mid-response
            raise OSError(f"Ollama error: {e!r}") from e
        try:
            answer = json.loads(envelope["message"]["content"])  # JSONDecodeError is a ValueError
        except (KeyError, TypeError) as e:
            raise ValueError(f"unexpected chat response: {e!r}") from e
        if not isinstance(answer, dict):
            raise ValueError("answer is not a JSON object")
        return answer
    return chat


def patient(chat: ChatFn, stop: threading.Event, say: Callable[[str], None]) -> ChatFn:
    """chat (or an online gen_fn) that waits and asks again when the connection fails (RETRY_WAITS), for runs over night."""
    def ask(*args):
        for wait in RETRY_WAITS:
            try:
                return chat(*args)
            except OllamaError:
                raise  # Ollama is running and refused: asking again changes nothing
            except OSError as e:
                wait = max(wait, getattr(e, "wait", 0))  # an online provider may say how long
                say(T("chp.retry", error=e, wait=wait))
                if stop.wait(wait):
                    raise
        return chat(*args)
    return ask


def unload_model(model: str, url: str = OLLAMA_URL) -> None:
    try:
        _post(url, "/api/generate", {"model": model, "keep_alive": 0}, 10).close()
    except OSError:
        pass


SYSTEM_PROMPTS_FILE = Path(__file__).resolve().parent / "flux3_system_prompts.json"


def upsample(request: str, images: list[Path], model: str = DEFAULT_MODEL,
             url: str = OLLAMA_URL, prompts: dict | None = None) -> str:
    """Expand a short image request into a full scene caption with BFL's system prompts."""
    if prompts is None:
        prompts = json.loads(SYSTEM_PROMPTS_FILE.read_text(encoding="utf-8"))
    user = {"role": "user", "content": request}
    if images:
        user["images"] = [base64.b64encode(Path(p).read_bytes()).decode() for p in images]
    body = {"model": model, "stream": False, "think": False,
            "messages": [{"role": "system", "content": prompts["i2i" if images else "t2i"]}, user],
            "options": {"num_ctx": 8192, "temperature": 0}}
    try:
        with _post(url, "/api/chat", body, 600) as r:
            envelope = json.load(r)
    except urllib.error.HTTPError as e:  # keep Ollama's message; still an OSError
        text = f"Ollama error {e.code}: {e.read().decode(errors='replace')[:200]}"
        if e.code in (400, 413, 422):  # this request is refused: the short prompt takes over, the run goes on
            raise ValueError(text) from e
        raise OSError(text) from e
    except http.client.HTTPException as e:  # e.g. IncompleteRead when Ollama dies mid-response
        raise OSError(f"Ollama error: {e!r}") from e
    try:
        caption = envelope["message"]["content"].strip()
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"unexpected chat response: {e!r}") from e
    if not caption:
        raise ValueError("empty caption")
    return caption


# Seconds to wait before asking Ollama again: once, after ~3,700 captions at night, it did not answer
# (WinError 10060) and the whole batch ended. One hiccup should not cost the night.
RETRY_WAITS = (10, 60, 300)

# (request, reference images) per image -> one caption each; None when stopped.
Captioner = Callable[[list[tuple[str, list[Path]]], threading.Event, Progress], "list[str] | None"]


def make_captioner(model: str, cache_file: Path, url: str = OLLAMA_URL,
                   upsample_fn=upsample, before_ask=None) -> Captioner:
    cache_file = Path(cache_file)

    locked = False  # the file is there but cannot be read now: never replace it with an almost empty one

    def load() -> dict:
        nonlocal locked
        locked = False
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except OSError:
            locked = True
            return {}
        except ValueError:  # damaged: keep it, hours of captions may be rescued from it
            try:
                os.replace(cache_file, cache_file.with_name(cache_file.name + ".bad"))
            except OSError:
                locked = True
            return {}

    def save(cache: dict) -> None:
        if locked:
            return
        try:
            tmp = cache_file.with_name(cache_file.name + ".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                f.write(json.dumps(cache, ensure_ascii=False))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, cache_file)  # atomic: a crash never leaves a half-written cache
        except OSError:
            pass  # best effort: antivirus/indexer may lock the file; the caption stays in memory

    def ask(request, images, stop, say):
        """upsample_fn with retries on connection errors; None when stopped while waiting."""
        for wait in RETRY_WAITS:
            try:
                return upsample_fn(request, images, model, url)
            except OSError as e:
                say(T("chp.retry", error=e, wait=wait))
                if stop.wait(wait):
                    return None
        return upsample_fn(request, images, model, url)

    def caption(items, stop, on_progress):
        cache = load()
        asked = False
        try:
            out = []
            for i, (request, images) in enumerate(items, 1):
                if stop.is_set():
                    return None
                # mtime in the key: a replaced reference image gets a fresh caption
                key = f"{model}\x1f{request}\x1f" + ";".join(
                    f"{p}:{Path(p).stat().st_mtime_ns}" for p in images)
                cached = key in cache
                note = T("chp.cached") if cached else ""
                text = cache.get(key)
                if not cached:
                    if not asked and before_ask:
                        before_ask()  # e.g. move FLUX off the GPU so Ollama gets the VRAM
                    asked = True
                    for attempt in (1, 2):
                        try:
                            text = ask(request, images, stop, lambda m: on_progress(i, len(items), m))
                            if text is None:
                                return None
                            cache[key] = text
                            save(cache)
                            break
                        except ValueError:
                            if attempt == 2:  # temperature 0 repeats the answer: use the short prompt, not cached
                                text = request
                                note = T("chp.short_prompt")
                out.append(text)
                msg = T("chp.caption", num=i, count=len(items), note=note)
                on_progress(i, len(items), Problem(msg) if note == T("chp.short_prompt") else msg)
            return out
        except OSError as e:
            raise OSError(T("chp.upsampler", error=e)) from e
        finally:
            if asked:
                unload_model(model, url)

    return caption
