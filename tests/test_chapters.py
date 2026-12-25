import base64
import csv
import os
import queue
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from urllib.error import URLError
import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pixa_chapters import (CastEntry, CastHit, Chapter, ChapterError, OllamaError, backup_prompts, cast_request,
                           check_ollama, clean_prompt, existing_chapters, find_cast,
                           image_count, library_names, list_chapters, make_chat, hair_colours, merge_looks, patient, _stretches,
                           prompts_request, split_parts, pull_model, read_cast, unload_model,
                           update_cast, write_prompts, make_captioner, upsample, active_cast)
import PIXA
from pixa_prompts import parse_prompts, read_lines
from tests.test_prompts import make_library


class ChaptersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, text, encoding="utf-8"):
        p = self.tmp / name
        p.write_bytes(text.encode(encoding))
        return p

    def test_natural_order_and_filter(self):
        self.write("10.txt", "ten")
        self.write("2.txt", "two")
        self.write("desktop.ini", "x")
        self.write("empty.txt", "\n\n  \n")
        self.write("notes.md", "notes")
        chs = list_chapters(self.tmp)
        self.assertEqual([c.path.name for c in chs], ["2.txt", "10.txt", "notes.md"])
        self.assertEqual([c.number for c in chs], [1, 2, 3])

    def test_title_cleanup(self):
        cases = {
            "\nChapter 1: A Shelter Starting From Zero\nBody": "A Shelter Starting From Zero",
            "Kapitel 7 – Der Berg\nBody": "Der Berg",
            "Chapter 3\nBody": "Chapter 3",
            "Prologue\nBody": "Prologue",
            "# Chapter 2. Hi\nBody": "Hi",
        }
        for i, (text, title) in enumerate(cases.items()):
            self.write(f"{i}.txt", text)
        self.assertEqual([c.title for c in list_chapters(self.tmp)], list(cases.values()))

    def test_encodings(self):
        self.write("1.txt", "Ärger", "utf-8-sig")
        self.write("2.txt", "grün", "cp1252")
        chs = list_chapters(self.tmp)
        self.assertIn("Ä", chs[0].text)
        self.assertIn("ü", chs[1].text)

    def test_image_count(self):
        self.assertEqual(image_count("w " * 1240, 400), 3)
        self.assertEqual(image_count("w " * 100, 400), 1)
        self.assertEqual(image_count("", 400), 1)
        self.assertEqual(image_count("w " * 600, 400), 2)  # round(1.5) == 2

    def test_library_names_skips_unresolvable(self):
        lib = self.tmp / "lib"
        for rel in ("Characters/Both/a.png", "Locations/Both/a.png", "Locations/OnlyLoc/a.png"):
            f = lib / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")
        (lib / "Characters" / "OnlyLoc").mkdir()  # shadows the Locations folder: find_ref fails
        self.assertEqual(library_names(lib), ["Both"])

    def test_library_names(self):
        lib = self.tmp / "lib"
        for rel in ("Characters/Su Wu/default.png", "Locations/Shelter/a.jpg",
                    "Locations/Notes/readme.txt"):
            f = lib / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")
        (lib / "Characters" / "Empty").mkdir()
        self.assertEqual(library_names(lib), ["Shelter", "Su Wu"])
        self.assertEqual(library_names(self.tmp / "missing"), [])

    def test_clean_prompt_tags(self):
        known = ["Su Wu", "Shelter"]
        self.assertEqual(clean_prompt("[su wu] waves at [Shelter:night]", known),
                         "[su wu] waves at [Shelter]")
        self.assertEqual(clean_prompt("[Unknown Guy] runs", known), "Unknown Guy runs")
        self.assertEqual(clean_prompt("[A] [B] [C] [D] meet", ["A", "B", "C", "D"]),
                         "[A] [B] [C] D meet")
        self.assertEqual(clean_prompt("[A] sees [a] in a mirror", ["A"]),
                         "[A] sees [a] in a mirror")

    def test_clean_prompt_nested_brackets_stay_parseable(self):
        lib = make_library(self.tmp)
        known = ["Gu Tian", "Shelter", "Song Meifeng"]
        for raw in ("[[Unknown]] runs", "[Gu Tian] [Shelter] [Song Meifeng] [[Nobody]] meet",
                    "# # x", "stray ] and [ here", "[[Gu Tian]] waves"):
            out = clean_prompt(raw, known)
            self.assertFalse(out.startswith("#"), out)
            jobs, errors, _ = parse_prompts([out], lib)
            self.assertEqual(errors, [], (raw, out))
            self.assertEqual(len(jobs), 1, (raw, out))

    def test_clean_prompt_one_line(self):
        self.assertEqual(clean_prompt("  # Su Wu\nstands  in rain \r\n", []), "Su Wu stands in rain")
        self.assertEqual(clean_prompt("### ", []), "")

    def test_update_cast_appends_only(self):
        p = self.tmp / "cast.txt"
        p.write_text("# kommentar\nSu Wu | character | tall, my own edit", encoding="utf-8")  # no trailing newline
        hits = {"su wu": CastHit("Su Wu", "character", "short black hair", 9),
                "shelter": CastHit("Shelter", "location", "concrete bunker", 5),
                "old man": CastHit("Old Man", "character", "white beard", 3),
                "cat": CastHit("Cat", "character", "grey cat", 1)}
        self.assertEqual(update_cast(p, hits), 2)
        lines = p.read_text(encoding="utf-8").splitlines()
        self.assertIn("Su Wu | character | tall, my own edit", lines)
        self.assertEqual(lines[-2:], ["Shelter | location | concrete bunker",
                                      "Old Man | character | white beard"])
        self.assertFalse(any(ln.startswith("Cat") for ln in lines))
        self.assertEqual([e.name for e in read_cast(p)], ["Su Wu", "Shelter", "Old Man"])

    def test_update_cast_new_file_has_header(self):
        p = self.tmp / "cast.txt"
        self.assertEqual(read_cast(p), [])
        hits = {"a|b": CastHit("A|B", "character", "x|y", 2)}
        self.assertEqual(update_cast(p, hits), 1)
        self.assertTrue(p.read_text(encoding="utf-8").startswith("# Name | character or location | look"))
        self.assertEqual(read_cast(p)[0].look, "x/y")
        self.assertEqual(read_cast(p)[0].name, "A/B")

    def test_read_cast_phase_rows(self):
        p = self.tmp / "cast.txt"
        p.write_text("Su Wu | character | black jacket\n"
                     "Su Wu:winter | character | fur coat | from chapter 45\n"
                     "Shelter : ruined | location | rubble |From Chapter 7\n", encoding="utf-8")
        e = read_cast(p)
        self.assertEqual([(x.name, x.look_name, x.start, x.look) for x in e],
                         [("Su Wu", "default", 1, "black jacket"),
                          ("Su Wu", "winter", 45, "fur coat"),
                          ("Shelter", "ruined", 7, "rubble")])

    def test_read_cast_loose_start_spellings(self):
        p = self.tmp / "cast.txt"
        p.write_text("A:x | character | a | from chapter45\nB:x | character | b | from chapter 46.\n"
                     "C:x | character | c | ab Kapitel 47\nD:x | character | d | chapter 48\n", encoding="utf-8")
        self.assertEqual([(e.look, e.start) for e in read_cast(p)], [("a", 45), ("b", 46), ("c", 47), ("d", 48)])

    def test_update_cast_and_merge_match_cleaned_names(self):
        p = self.tmp / "cast.txt"
        p.write_text("Station-Alpha | location | old\nA/B | character | old\n", encoding="utf-8")
        hits = {"station:alpha": CastHit("Station:Alpha", "location", "new", 3, [(1, "n"), (2, "m")]),
                "a|b": CastHit("A|B", "character", "new", 3, [(1, "n"), (2, "m")])}
        fake = FakeChat([])
        merge_looks(hits, fake, threading.Event(), noop, skip={e.name.casefold() for e in read_cast(p)})
        self.assertEqual(fake.calls, [])
        self.assertEqual(update_cast(p, hits), 0)

    def test_read_cast_pipe_in_look_is_not_a_start(self):
        p = self.tmp / "cast.txt"
        p.write_text("Old Man | character | white beard | grey robe\n", encoding="utf-8")
        e = read_cast(p)[0]
        self.assertEqual((e.look, e.look_name, e.start), ("white beard | grey robe", "default", 1))

    def test_update_cast_writes_phase_rows(self):
        p = self.tmp / "cast.txt"
        hit = CastHit("Su Wu", "character", "black jacket", 9)
        hit.phases = [("winter", 45, "fur coat"), ("scarred", 80, "scar|eye")]
        self.assertEqual(update_cast(p, {"su wu": hit, "x:y": CastHit("X:Y", "location", "z", 2)}), 2)
        lines = p.read_text(encoding="utf-8").splitlines()[1:]
        self.assertEqual(lines, ["Su Wu | character | black jacket",
                                 "Su Wu:winter | character | fur coat | from chapter 45",
                                 "Su Wu:scarred | character | scar/eye | from chapter 80",
                                 "X-Y | location | z"])
        self.assertEqual([(x.name, x.look_name, x.start) for x in read_cast(p)],
                         [("Su Wu", "default", 1), ("Su Wu", "winter", 45), ("Su Wu", "scarred", 80),
                          ("X-Y", "default", 1)])

    def test_update_cast_no_phases_for_known_names(self):
        p = self.tmp / "cast.txt"
        p.write_text("Su Wu | character | my edit\n", encoding="utf-8")
        hit = CastHit("Su Wu", "character", "new", 9)
        hit.phases = [("winter", 45, "fur coat")]
        self.assertEqual(update_cast(p, {"su wu": hit}), 0)
        self.assertEqual(p.read_text(encoding="utf-8"), "Su Wu | character | my edit\n")


def one_look(*looks):
    return {"looks": [{"look": x} for x in looks]}


def types(*names):
    return {"types": [{"name": n, "description": "d"} for n in names]}


def sorted_notes(pairs):
    return {"notes": [{"chapter": n, "type": t} for n, t in pairs]}


class FakeChat:
    """Answers from a list; an Exception item is raised. Records the calls."""
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, system, user, schema):
        self.calls.append((system, user, schema))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def noop(i, total, msg):
    pass


def read_timeline(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


class RunsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.p = self.tmp / "prompts.txt"
        self.c1 = Chapter(1, "A Shelter Starting From Zero", "word " * 1240, self.tmp / "1.txt")
        self.c2 = Chapter(2, "Second", "word " * 100, self.tmp / "2.txt")

    def tearDown(self):
        self._tmp.cleanup()

    def test_prompts_request_contents(self):
        parts = split_parts(self.c1.text, 3)
        sys_, user, schema = prompts_request(
            self.c1, parts, ["Su Wu"], [CastEntry("Old Man", "character", "white beard")])
        for i, (_, _, text) in enumerate(parts, 1):
            self.assertIn(f"--- Part {i} ---\n{text}", user)
        self.assertNotIn("Part 4", user)
        self.assertIn("one per part", sys_)
        self.assertIn("[Su Wu]", sys_ + user)
        self.assertIn("white beard", sys_ + user)
        self.assertEqual(schema["properties"]["prompts"]["maxItems"], 3)
        self.assertEqual(schema["properties"]["prompts"]["minItems"], 3)

    def test_prompts_request_known_name_not_in_look_rule(self):
        sys_, user, _ = prompts_request(
            self.c1, split_parts(self.c1.text, 3), ["Su Wu"], [CastEntry("Su Wu", "character", "black hair"),
                                    CastEntry("Old Man", "character", "white beard")])
        self.assertNotIn("black hair", sys_ + user)
        self.assertIn("white beard", sys_ + user)

    def test_prompts_request_asks_for_detailed_prompts(self):
        sys_, _, _ = prompts_request(self.c1, split_parts(self.c1.text, 3), [], [])
        for phrase in ("40 to 70 words", "facial expression", "what they wear", "time of day",
                       "light source", "background details", "true to the story"):
            self.assertIn(phrase, sys_)

    def test_find_cast_continues_from_saved_notes(self):
        notes = self.tmp / "cast_notes.jsonl"
        answer = lambda look: {"entries": [{"name": "Su Wu", "kind": "character", "look": look}]}
        run = lambda chapters, answers, model="m": find_cast(
            chapters, FakeChat(answers), threading.Event(), noop, notes=notes, model=model)
        with self.assertRaises(ChapterError):
            run([self.c1, self.c2], [answer("black\u2028hair"), URLError("down")])
        self.assertEqual(len(run([self.c1], [])), 1)
        with notes.open("a", encoding="utf-8") as f:
            f.write('\n{"key": "cut o')  # crash in the middle of a line
        hits = run([self.c1, self.c2], [answer("fur coat")])  # chapter 1 is not asked again
        self.assertEqual(hits["su wu"].looks, [(1, "black\u2028hair"), (2, "fur coat")])
        self.assertEqual(run([self.c1, self.c2], [])["su wu"].looks, hits["su wu"].looks)
        self.assertEqual(run([self.c1], [answer("other")], "m2")["su wu"].looks, [(1, "other")])
        self.c1.text += "changed"
        self.assertEqual(run([self.c1], [answer("new")])["su wu"].looks, [(1, "new")])

    def test_write_prompts_refuses_utf16_file(self):
        self.p.write_bytes("# Chapter 1: x\na\n".encode("utf-16"))
        before = self.p.read_bytes()
        with self.assertRaisesRegex(ValueError, "UTF-16"):
            write_prompts([self.c2], self.p, [], [], 400, FakeChat([{"prompts": ["d"]}]),
                          threading.Event(), noop)
        self.assertEqual(self.p.read_bytes(), before)

    def test_write_prompts_format_and_cleaning(self):
        lib = make_library(self.tmp)
        fake = FakeChat([{"prompts": ["[Gu Tian] in\nShelter", "[Nobody] runs", "wide view"]},
                         {"prompts": ["[Shelter] at night"]}])
        n = write_prompts([self.c1, self.c2], self.p, ["Gu Tian", "Shelter"], [], 400,
                          fake, threading.Event(), noop)
        self.assertEqual(n, 4)
        self.assertEqual(self.p.read_text(encoding="utf-8").splitlines(), [
            "# Chapter 1: A Shelter Starting From Zero",
            "[Gu Tian] in Shelter", "Nobody runs", "wide view",
            "# Chapter 2: Second", "[Shelter] at night"])
        jobs, errors, _ = parse_prompts(read_lines(self.p), lib)
        self.assertEqual(errors, [])
        self.assertEqual(len(jobs), 4)

    def test_too_many_prompts_truncated_empty_dropped(self):
        fake = FakeChat([{"prompts": ["a", "", "b", "c"]}])
        c = Chapter(1, "T", "word " * 800, self.tmp / "1.txt")
        write_prompts([c], self.p, [], [], 400, fake, threading.Event(), noop)
        self.assertEqual(self.p.read_text(encoding="utf-8").splitlines(), ["# Chapter 1: T", "a", "b"])

    def test_retry_once_then_error(self):
        fake = FakeChat([ValueError("bad json"), {"prompts": ["a", "b", "c"]},
                         {"prompts": [1, 2]}, {"nope": []}])
        with self.assertRaises(ChapterError) as cm:
            write_prompts([self.c1, self.c2], self.p, [], [], 400, fake, threading.Event(), noop)
        self.assertTrue(str(cm.exception).startswith("Chapter 2: "))
        self.assertEqual(len(fake.calls), 4)
        self.assertEqual(self.p.read_text(encoding="utf-8").splitlines(),
                         ["# Chapter 1: A Shelter Starting From Zero", "a", "b", "c"])

    def test_connection_lost_keeps_progress(self):
        fake = FakeChat([{"prompts": ["a", "b", "c"]}, URLError("down")])
        with self.assertRaises(ChapterError) as cm:
            write_prompts([self.c1, self.c2], self.p, [], [], 400, fake, threading.Event(), noop)
        self.assertTrue(str(cm.exception).startswith("Chapter 2:"))
        self.assertIn("lost connection", str(cm.exception))
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual(len(self.p.read_text(encoding="utf-8").splitlines()), 4)

    def test_continue_skips_existing(self):
        self.p.write_text("# Chapter 1: x\na\nb\nc", encoding="utf-8")  # no trailing newline
        self.assertEqual(existing_chapters(self.p), {1})
        self.assertEqual(existing_chapters(self.tmp / "none.txt"), set())
        fake = FakeChat([{"prompts": ["d"]}])
        n = write_prompts([self.c1, self.c2], self.p, [], [], 400, fake, threading.Event(), noop)
        self.assertEqual(n, 1)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(self.p.read_text(encoding="utf-8").splitlines()[3:],
                         ["c", "# Chapter 2: Second", "d"])

    def test_stop_between_chapters(self):
        stop = threading.Event()
        fake = FakeChat([{"prompts": ["a", "b", "c"]}, {"prompts": ["d"]}])
        n = write_prompts([self.c1, self.c2], self.p, [], [], 400, fake, stop,
                          lambda i, t, m: stop.set())
        self.assertEqual((n, len(fake.calls)), (3, 1))

    def test_find_cast_skips_a_file_too_long_for_one_chapter(self):
        whole = Chapter(2, "Whole novel", "w " * 50_000, Path("novel.txt"))
        fake = FakeChat([{"entries": [{"name": "Su Wu", "kind": "character", "look": "black hair"}]}])
        said = []
        hits = find_cast([self.c1, whole], fake, threading.Event(), lambda i, n, m: said.append(m))
        self.assertEqual((len(fake.calls), hits["su wu"].chapters), (1, 1))
        self.assertIn("novel.txt is too long", said[1])

    def test_find_cast_counts_chapters_and_keeps_longest_look(self):
        fake = FakeChat([
            {"entries": [{"name": "Su Wu", "kind": "character", "look": "black hair"}]},
            {"entries": [{"name": "su wu", "kind": "character", "look": "black hair, grey jacket"},
                         {"name": "Shelter", "kind": "location", "look": "bunker"},
                         {"name": " ", "kind": "location", "look": "x"}]}])
        hits = find_cast([self.c1, self.c2], fake, threading.Event(), noop)
        self.assertEqual(hits["su wu"].chapters, 2)
        self.assertEqual(hits["su wu"].look, "black hair, grey jacket")
        self.assertEqual(hits["su wu"].name, "Su Wu")
        self.assertEqual(hits["shelter"].chapters, 1)
        self.assertEqual(len(hits), 2)

    def test_cast_request_asks_for_physical_details_only(self):
        system, _, _ = cast_request(self.c1)
        for word in ("hair", "eye", "age", "build", "clothing", "architecture"):
            self.assertIn(word, system)
        self.assertIn("never invent", system.lower())

    def test_cast_request_asks_for_every_visible_detail(self):
        system, _, _ = cast_request(self.c1)
        for phrase in ("eye shape", "skin tone", "facial hair", "colour, material",
                       "shoes", "accessories", "the outfit they wear most", "never write 'or'"):
            self.assertIn(phrase, system)

    def test_find_cast_collects_every_distinct_look(self):
        fake = FakeChat([
            {"entries": [{"name": "Su Wu", "kind": "character", "look": "black hair"}]},
            {"entries": [{"name": "su wu", "kind": "character", "look": "Black hair"},
                         {"name": "Shelter", "kind": "location", "look": ""}]},
            {"entries": [{"name": "Su Wu", "kind": "character", "look": "brown eyes"}]}])
        hits = find_cast([self.c1, self.c2, self.c1], fake, threading.Event(), noop)
        self.assertEqual(hits["su wu"].looks, [(1, "black hair"), (2, "Black hair"), (1, "brown eyes")])
        self.assertEqual(hits["shelter"].looks, [])

    def test_merge_looks(self):
        hits = {"su wu": CastHit("Su Wu", "character", "black hair", 3, [(2, "black hair"), (5, "brown eyes")]),
                "old man": CastHit("Old Man", "character", "beard", 2, [(1, "beard"), (2, "tall")]),
                "cat": CastHit("Cat", "character", "grey", 1, [(1, "grey"), (1, "small")]),
                "hut": CastHit("Hut", "location", "wooden", 4, [(3, "wooden")])}
        fake = FakeChat([one_look("young man, black hair, brown eyes"), one_look("old wooden hut")])
        merge_looks(hits, fake, threading.Event(), noop, skip={"old man"})
        self.assertEqual(len(fake.calls), 2)  # Old Man skipped, Cat too rare; Hut's single note is strengthened too
        system, user, schema = fake.calls[0]
        self.assertIn("Chapter 2: black hair", user)
        self.assertIn("Chapter 5: brown eyes", user)
        self.assertEqual(schema["required"], ["looks"])
        self.assertEqual(schema["properties"]["looks"]["maxItems"], 1)
        self.assertEqual(hits["su wu"].look, "young man, black hair, brown eyes")
        self.assertEqual(hits["su wu"].phases, [])
        self.assertEqual((hits["old man"].look, hits["hut"].look), ("beard", "old wooden hut"))

    def test_merge_looks_splits_into_phases(self):
        notes = [(n, f"note {n}") for n in range(3, 23)]
        # a robe for one scene in chapter 6, then for good from 13; chapter 9 says nothing; 15 is a flashback
        shown = [(n, "none" if n == 9 else "Imperial Robe!" if n == 6 or n >= 13 and n != 15 else "suit")
                 for n, _ in notes]
        hits = {"su wu": CastHit("Su Wu", "character", "x", 20, notes)}
        fake = FakeChat([types("suit", "Imperial Robe!"), sorted_notes(shown), one_look("black  suit", "gold robe")])
        self.assertEqual(merge_looks(hits, fake, threading.Event(), noop), [])
        self.assertEqual(hits["su wu"].look, "black suit")
        self.assertEqual(hits["su wu"].phases, [("imperial-robe", 13, "gold robe")])
        self.assertIn("none", fake.calls[1][2]["properties"]["notes"]["items"]["properties"]["type"]["enum"])
        first, second = fake.calls[2][1].split("Look 2 (Imperial Robe!):")
        self.assertIn("Chapter 12: note 12", first)
        self.assertNotIn("Chapter 6:", first)  # the one scene does not spoil the look
        self.assertIn("Chapter 13: note 13", second)
        self.assertNotIn("Chapter 15:", second)

    def test_plain_descriptions_are_no_remarks(self):
        for text in ("25 years old, tall", "A man, 25, with a look 2 people notice", "Look: a tall man", "181 cm tall man"):
            fake = FakeChat([one_look(text)])
            self.assertEqual(merge_looks({"a": CastHit("A", "character", "x", 2, [(1, "x")])}, fake,
                                         threading.Event(), noop), [], text)

    def test_stretches(self):
        cut = lambda text, **kw: _stretches([(n, t, 1) for n, t in enumerate(text, 1)], 4, 2, **kw)
        self.assertEqual(cut("aaaaabaaaa"), [(1, "a")])
        self.assertEqual(cut("aaaabbabbbb"), [(1, "a"), (5, "b")])
        self.assertEqual(cut("aaaabbbbaaaa"), [(1, "a")])  # b was not for good
        self.assertEqual(cut("aaaaabbbbbaaaaa", again=True), [(1, "a"), (6, "b"), (11, "a")])
        self.assertEqual(len(cut("aaaaabbbbbbcccccddddddeeeee")), 4)
        self.assertEqual(len(cut("aaaaaabbbbbbaaaaaabbbbbbbaaaaaabbbbbbb", again=True)), 4)

    def test_hair_colours(self):
        for text, want in {"long, jet-black hair": ["dark"], "dark eyes and short white hair": ["white"],
                           "three thousand silvery-white hairs": ["white"], "A white-haired man": ["white"],
                           "a silver crown in his hair": [], "a gold hair tie": [], "black robe, hair loose": []}.items():
            self.assertEqual(hair_colours(text), want, text)

    def test_hair_changes_and_returns_despite_invented_colours(self):
        def chapter(n):  # the text names the colour in every second chapter only
            colour = "white" if 21 <= n <= 59 else "black"
            return Chapter(n, "T", f"His {colour} hair moved." if n % 2 else "He left.", Path(f"{n}.txt"))
        chapters = [chapter(n) for n in range(1, 81)]
        note = lambda c: "white hair" if "white" in c.text else "dark hair"  # invented where the text says nothing
        fake = FakeChat([{"entries": [{"name": "Ye", "kind": "character", "look": note(c)}]} for c in chapters])
        hits = find_cast(chapters, fake, threading.Event(), noop)
        labels = sorted_notes([(n, "none" if n == 1 else "suit" if n < 41 else "robe") for n in range(1, 81)])["notes"]
        good = one_look("black hair, suit", "white hair, suit", "white hair, robe", "black hair, robe")
        fake = FakeChat([types("suit", "robe"), {"notes": labels[:60]}, {"notes": labels[60:]},
                         one_look("black hair", "black hair", "white hair", "black hair"), good])
        self.assertEqual(merge_looks(hits, fake, threading.Event(), noop), [])
        self.assertEqual([p[:2] for p in hits["ye"].phases], [("white-hair", 21), ("robe", 41), ("dark-hair", 60)])
        self.assertIn("Look 3 (robe, white hair):", fake.calls[-1][1])

    def test_merge_looks_many_notes(self):
        notes = [(n, f"note {n} " + "x" * 300) for n in range(1, 1001)]
        hit = CastHit("Ye Junmo", "character", "x", 1000, notes)
        label = lambda n: "suit" if n < 300 else "robe"
        parts = [sorted_notes([(n, label(n)) for n, _ in notes[i:i + 60]]) for i in range(0, 1000, 60)]
        fake = FakeChat([types("suit", "robe")] + parts + [one_look("s", "r")])
        self.assertEqual(merge_looks({"y": hit}, fake, threading.Event(), noop), [])
        self.assertEqual((hit.look, hit.phases), ("s", [("robe", 300, "r")]))
        self.assertTrue(all(len(u) <= 61_000 for _, u, _ in fake.calls))
        sent = "\n".join(u for _, u, _ in fake.calls[1:-1])
        self.assertTrue(all(f"- Chapter {n}: note {n} " in sent for n in range(1, 1001)))  # every note is sorted
        self.assertIn("Chapter 1:", fake.calls[0][1])  # thinned, but over the whole story
        self.assertIn("Chapter 99", fake.calls[0][1])

    def test_look_names_are_usable_file_names(self):
        notes = [(n, "n") for n in range(1, 25)]
        t = ["a", "ÄÖ", "Default", "b c"]
        fake = FakeChat([types(*t), sorted_notes([(n, t[(n - 1) // 6]) for n, _ in notes]), one_look(*"wxyz")])
        hit = CastHit("A", "character", "x", 24, notes)
        merge_looks({"a": hit}, fake, threading.Event(), noop)
        self.assertEqual([p[:2] for p in hit.phases], [("look-2", 7), ("look-3", 13), ("b-c", 19)])

    def test_merge_looks_broken_answers(self):
        notes = [(n, "n") for n in range(1, 9)]
        ok = [types("a", "b"), sorted_notes([(n, "a") for n in range(1, 9)]), one_look("x")]
        for step in range(3):
            for bad in ({}, {"types": [], "notes": 5, "looks": []}, {"types": [{"name": 1}], "notes": ["x"], "looks": [{"look": None}]},
                        {"types": "x", "notes": [{}], "looks": [{"look": " "}]},
                        *[one_look(x) for x in ("Look 1 (suit)", "1 (suit) - tall man", "Description 2", "A man. Based on Chapter 12.",
                                                "A man. The notes say tall.")]):
                hit = CastHit("A", "character", "longest note here", 8, notes)
                fake = FakeChat(ok[:step] + [bad, bad])
                self.assertEqual(merge_looks({"a": hit}, fake, threading.Event(), noop), ["a"], (step, bad))
                self.assertEqual((hit.look, hit.phases), ("longest note here", []))

    def test_merge_looks_writes_a_complete_fixed_look(self):
        hits = {"su wu": CastHit("Su Wu", "character", "black hair", 2, [(1, "black hair")]),
                "hut": CastHit("Hut", "location", "wooden", 2, [(1, "wooden")])}
        fake = FakeChat([one_look("x"), one_look("y")])
        merge_looks(hits, fake, threading.Event(), noop)
        character, location = fake.calls[0][0], fake.calls[1][0]
        for phrase in ("fill every detail", "facts from the notes always win", "never write 'or'",
                       "80 to 130 words"):
            self.assertIn(phrase, character.lower())
        for phrase in ("eye shape", "skin tone", "one fixed everyday outfit", "colour, material"):
            self.assertIn(phrase, character)
        for phrase in ("architecture", "building materials", "establishing view"):
            self.assertIn(phrase, location)
        self.assertNotIn("outfit", location)

    def test_merge_looks_one_failure_does_not_stop_the_rest(self):
        hits = {k: CastHit(k.upper(), "character", "note", 2, [(1, "x"), (2, "note")]) for k in "abcdefgh"}
        log = []
        fake = FakeChat([OllamaError("Ollama error 400"), one_look("b2"), URLError("down"), one_look("d2"),
                         URLError("down"), URLError("down"), URLError("down")])
        undone = merge_looks(hits, fake, threading.Event(), lambda i, n, msg: log.append(msg))
        self.assertEqual(undone, ["a", "c", "e", "f", "g", "h"])  # h is not asked: Ollama is gone
        self.assertEqual((hits["b"].look, hits["d"].look, hits["a"].look), ("b2", "d2", "note"))
        self.assertIn("Look: A FAILED (OllamaError: Ollama error 400)", log)

    def test_patient_waits_and_asks_again(self):
        said, stop = [], threading.Event()
        with mock.patch("pixa_chapters.RETRY_WAITS", (0, 0)):
            ask = lambda answers: patient(FakeChat(answers), stop, said.append)("s", "u", {})
            self.assertEqual(ask([URLError("a"), URLError("b"), {"x": 1}]), {"x": 1})
            self.assertEqual(len(said), 2)
            with self.assertRaises(URLError):
                ask([URLError("a")] * 3)
            with self.assertRaises(OllamaError):
                ask([OllamaError("400"), {"x": 1}])
            stop.set()
            with self.assertRaises(URLError):
                ask([URLError("a"), {"x": 1}])

    def run_worker(self, answers, stop_after=None):
        """PIXA's Find cast on two chapters with a fake chat; returns the names in cast.txt."""
        stop, fake = threading.Event(), FakeChat(answers)

        def chat(*args):
            if len(fake.calls) + 1 == stop_after:
                stop.set()
            return fake(*args)

        app = SimpleNamespace(q=queue.Queue(), stop=stop)
        with mock.patch("pixa_chapters.make_chat", lambda model: chat), \
                mock.patch("pixa_chapters.unload_model"), mock.patch("pixa_chapters.RETRY_WAITS", ()):
            PIXA.App.chapters_worker(app, "cast", [self.c1, self.c2], self.tmp, None, 150, "m", False)
        self.assertEqual(app.q.queue[-1], ("idle",))
        return [e.name for e in read_cast(self.tmp / "cast.txt")]

    def test_worker_writes_only_finished_names(self):
        chapter = {"entries": [{"name": n, "kind": "character", "look": "note"} for n in ("A", "B", "C")]}
        self.assertEqual(self.run_worker([chapter], stop_after=1), [])  # stopped while reading
        self.assertEqual(self.run_worker([URLError("down")]), [])
        # B fails; an unexpected error at C must not lose A
        self.assertEqual(self.run_worker([chapter, one_look("a"), OllamaError("400"), RuntimeError("bug")]), ["A"])
        self.assertEqual(self.run_worker([one_look("b"), one_look("c")], stop_after=1), ["A", "B"])
        self.assertEqual(self.run_worker([one_look("c")]), ["A", "B", "C"])  # only the missing one, no reading

    def test_merge_looks_stop_leaves_the_rest_undone(self):
        stop = threading.Event()
        hits = {k: CastHit(k, "character", "x", 2, [(1, "x")]) for k in "ab"}
        undone = merge_looks(hits, FakeChat([one_look("y")]), stop, lambda *a: stop.set())
        self.assertEqual(undone, ["b"])

    def test_merge_looks_failures_keep_longest(self):
        hits = {"a": CastHit("A", "character", "much longer note", 2, [(1, "short"), (2, "much longer note")]),
                "b": CastHit("B", "character", "yy", 2, [(1, "x"), (2, "yy")]),
                "c": CastHit("C", "character", "zz", 2, [(1, "z"), (2, "zz")])}
        fake = FakeChat([ValueError("bad json"), ValueError("bad json"), {"look": 5}, {"look": 5}, URLError("down")])
        self.assertEqual(merge_looks(hits, fake, threading.Event(), noop), ["a", "b", "c"])  # must not raise
        self.assertEqual(hits["a"].look, "much longer note")
        self.assertEqual(hits["b"].look, "yy")
        self.assertEqual(hits["c"].look, "zz")
        self.assertEqual(len(fake.calls), 5)  # a broken answer is asked once more

    def test_find_cast_non_string_fields_retry_then_error(self):
        bad = {"entries": [{"name": None, "kind": "character", "look": "x"}]}
        good = {"entries": [{"name": "Su Wu", "kind": "character", "look": "black hair"}]}
        fake = FakeChat([bad, good])
        hits = find_cast([self.c1], fake, threading.Event(), noop)
        self.assertEqual((len(fake.calls), hits["su wu"].look), (2, "black hair"))
        with self.assertRaises(ChapterError) as cm:
            find_cast([self.c1], FakeChat([bad, bad]), threading.Event(), noop)
        self.assertTrue(str(cm.exception).startswith("Chapter 1: "))

    def test_backup_prompts(self):
        self.p.write_text("a", encoding="utf-8")
        (self.tmp / "prompts.bak.txt").write_text("old", encoding="utf-8")
        bak = backup_prompts(self.p)
        self.assertEqual(bak, self.tmp / "prompts.bak.txt")
        self.assertEqual(bak.read_text(encoding="utf-8"), "a")
        self.assertFalse((self.tmp / "timeline.bak.csv").exists())  # no timeline yet: nothing to copy
        (self.tmp / "timeline.csv").write_text("t", encoding="utf-8")
        backup_prompts(self.p)
        self.assertEqual((self.tmp / "timeline.bak.csv").read_text(encoding="utf-8"), "t")

    def test_split_parts_cuts_at_sentence_ends(self):
        text = "One two three. Four five six!\nSeven eight nine? Ten eleven twelve."
        parts = split_parts(text, 2)
        self.assertEqual([(a, b) for a, b, _ in parts], [(0, 6), (6, 12)])
        self.assertEqual(parts[0][2], "One two three. Four five six!")
        self.assertEqual(parts[1][2], "Seven eight nine? Ten eleven twelve.")

    def test_split_parts_cover_text_without_gaps(self):
        words = " ".join(f"w{i}." if i % 7 == 6 else f"w{i}" for i in range(1000))
        for n in (1, 3, 7, 25):
            parts = split_parts(words, n)
            self.assertEqual(len(parts), n)
            self.assertEqual(parts[0][0], 0)
            self.assertEqual(parts[-1][1], 1000)
            for (_, end, _), (start, _, _) in zip(parts, parts[1:]):
                self.assertEqual(end, start)
            self.assertEqual(" ".join(t for _, _, t in parts).split(), words.split())
            for a, b, _ in parts:  # near even: a sentence end is never more than 6 words away
                self.assertLessEqual(abs((b - a) - 1000 / n), 7)

    def test_split_parts_without_punctuation_splits_evenly(self):
        parts = split_parts("word " * 1240, 3)
        self.assertEqual([(a, b) for a, b, _ in parts], [(0, 413), (413, 827), (827, 1240)])
        self.assertEqual(len(split_parts("a b", 5)), 2)  # never more parts than words

    def test_write_prompts_writes_timeline(self):
        fake = FakeChat([{"prompts": ["a", "b", "c"]}, {"prompts": ["d"]}])
        write_prompts([self.c1, self.c2], self.p, [], [], 400, fake, threading.Event(), noop)
        rows = read_timeline(self.p.with_name("timeline.csv"))
        self.assertEqual([(r["file"], r["chapter"], r["image"], r["start_word"], r["end_word"],
                           r["chapter_words"], r["prompt"]) for r in rows], [
            ("001.png", "1", "1", "0", "413", "1240", "a"),
            ("002.png", "1", "2", "413", "827", "1240", "b"),
            ("003.png", "1", "3", "827", "1240", "1240", "c"),
            ("004.png", "2", "1", "0", "100", "100", "d")])
        self.assertEqual(rows[0]["title"], "A Shelter Starting From Zero")
        self.assertEqual(rows[0]["first_words"], " ".join(["word"] * 12))

    def test_active_cast_picks_phase_by_chapter(self):
        cast = [CastEntry("Su Wu", "character", "jacket"),
                CastEntry("Su Wu", "character", "fur", "winter", 45),
                CastEntry("Su Wu", "character", "scar", "scarred", 80),
                CastEntry("Hut", "location", "ruin", "ruined", 10)]  # only a later look
        look = lambda ch: [(e.name, e.look_name) for e in active_cast(cast, ch)]
        self.assertEqual(look(44), [("Su Wu", "default"), ("Hut", "ruined")])
        self.assertEqual(look(45), [("Su Wu", "winter"), ("Hut", "ruined")])
        self.assertEqual(look(200), [("Su Wu", "scarred"), ("Hut", "ruined")])

    def test_write_prompts_tags_active_look_with_image(self):
        lib = make_library(self.tmp)  # Gu Tian has robe_band2.png, Shelter has no 'ruined'
        cast = [CastEntry("Gu Tian", "character", "plain robe"),
                CastEntry("Gu Tian", "character", "band robe", "robe_band2", 2),
                CastEntry("Shelter", "location", "bunker"),
                CastEntry("Shelter", "location", "rubble", "ruined", 2),
                CastEntry("Old Man", "character", "grey beard"),
                CastEntry("Old Man", "character", "white beard", "white", 2)]
        known = ["Gu Tian", "Shelter"]
        fake = FakeChat([{"prompts": ["[Gu Tian] in [Shelter]", "b", "c"]},
                         {"prompts": ["[gu tian] in [Shelter], [Old Man]"]}])
        write_prompts([self.c1, self.c2], self.p, known, cast, 400, fake, threading.Event(), noop, library=lib)
        lines = [ln for ln in self.p.read_text(encoding="utf-8").splitlines() if not ln.startswith("#")]
        self.assertEqual(lines[0], "[Gu Tian] in [Shelter]")  # chapter 1: default looks
        self.assertEqual(lines[3], "[gu tian:robe_band2] in [Shelter], Old Man")  # no ruined.png -> plain tag
        jobs, errors, _ = parse_prompts(lines, lib)
        self.assertEqual(errors, [])
        self.assertEqual(jobs[3].refs[0].look, "robe_band2")
        # the model sees each name once, with the look of that chapter
        others = lambda call: [ln for ln in call[0].splitlines() if ln.startswith("- ")]
        self.assertEqual(others(fake.calls[0]), ["- Old Man: grey beard"])
        self.assertEqual(others(fake.calls[1]), ["- Old Man: white beard"])

    def test_timeline_numbering_continues_after_existing_prompts(self):
        self.p.write_text("# Chapter 1: x\na\n\n# note\nb\nc\n", encoding="utf-8")
        write_prompts([self.c1, self.c2], self.p, [], [], 400, FakeChat([{"prompts": ["d"]}]),
                      threading.Event(), noop)
        rows = read_timeline(self.p.with_name("timeline.csv"))
        self.assertEqual([(r["file"], r["chapter"]) for r in rows], [("004.png", "2")])

    def test_write_prompts_skips_a_whole_novel(self):
        big = Chapter(9, "Novel", "word " * 30000, Path("novel.txt"))
        msgs, fake = [], FakeChat([{"prompts": ["d"]}])
        write_prompts([big, self.c2], self.p, [], [], 400, fake, threading.Event(), lambda i, n, m: msgs.append(m))
        self.assertEqual(len(fake.calls), 1)
        self.assertIn("too long", msgs[0])

    def test_timeline_rows_without_prompts_are_replaced(self):
        run = lambda c, a: write_prompts([c], self.p, [], [], 400, FakeChat([a]), threading.Event(), noop)
        run(self.c1, {"prompts": ["a", "b", "c"]})
        kept = self.p.read_bytes()
        run(self.c2, {"prompts": ["lost"]})
        self.p.write_bytes(kept)  # PIXA ended after timeline.csv and before prompts.txt
        run(self.c2, {"prompts": ["d"]})
        rows = read_timeline(self.p.with_name("timeline.csv"))
        self.assertEqual([(r["file"], r["prompt"]) for r in rows],
                         [("001.png", "a"), ("002.png", "b"), ("003.png", "c"), ("004.png", "d")])

    def test_timeline_resplits_when_model_returns_fewer_prompts(self):
        fake = FakeChat([{"prompts": ["a", "", "c"]}])
        write_prompts([self.c1], self.p, [], [], 400, fake, threading.Event(), noop)
        rows = read_timeline(self.p.with_name("timeline.csv"))
        self.assertEqual([(r["prompt"], r["start_word"], r["end_word"]) for r in rows],
                         [("a", "0", "620"), ("c", "620", "1240")])

    def test_timeline_write_error_leaves_prompts_untouched(self):
        self.p.with_name("timeline.csv").mkdir()
        with self.assertRaises(OSError):
            write_prompts([self.c2], self.p, [], [], 400, FakeChat([{"prompts": ["d"]}]),
                          threading.Event(), noop)
        self.assertFalse(self.p.exists())


class FakeOllama:
    """Local HTTP server that records JSON bodies and replies with canned answers."""

    def __init__(self, replies):
        self.bodies = []
        self.replies = replies  # path -> (status, bytes)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self):
                status, data = outer.replies[self.path]
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._reply()

            def do_POST(self):
                outer.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self._reply()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class OllamaTest(unittest.TestCase):
    def serve(self, replies):
        fake = FakeOllama(replies)
        self.addCleanup(fake.close)
        return fake

    def test_check_ollama(self):
        tags = {"models": [{"name": "gemma4:12b"}, {"name": "llama3:latest"}]}
        fake = self.serve({"/api/tags": (200, json.dumps(tags).encode())})
        self.assertEqual(check_ollama("gemma4:12b", fake.url), (True, True))
        self.assertEqual(check_ollama("llama3", fake.url), (True, True))
        self.assertEqual(check_ollama("qwen3:14b", fake.url), (True, False))
        self.assertEqual(check_ollama("gemma4:12b", "http://127.0.0.1:9"), (False, False))

    def chat_reply(self, content):
        return {"/api/chat": (200, json.dumps({"message": {"content": content}}).encode())}

    def test_chat_request_and_parse(self):
        fake = self.serve(self.chat_reply('{"prompts": ["a"]}'))
        out = make_chat("gemma4:12b", fake.url)("SYS", "USER", {"type": "object"})
        self.assertEqual(out, {"prompts": ["a"]})
        body = fake.bodies[-1]
        self.assertIs(body["think"], False)
        self.assertIs(body["stream"], False)
        self.assertEqual(body["format"], {"type": "object"})
        self.assertEqual(body["options"]["num_ctx"], 8192)
        self.assertEqual(body["messages"], [{"role": "system", "content": "SYS"},
                                            {"role": "user", "content": "USER"}])

    def test_chat_num_ctx_grows_and_caps(self):
        fake = self.serve(self.chat_reply("{}"))
        chat = make_chat("m", fake.url)
        chat("", "x" * 30000, {})
        self.assertEqual(fake.bodies[-1]["options"]["num_ctx"], 12288)
        chat("", "x" * 300000, {})
        self.assertEqual(fake.bodies[-1]["options"]["num_ctx"], 32768)

    def test_chat_bad_answer_raises_value_error(self):
        for content in ("not json", "[1]"):
            fake = self.serve(self.chat_reply(content))
            with self.assertRaises(ValueError):
                make_chat("m", fake.url)("s", "u", {})

    def test_chat_http_error_keeps_body(self):
        fake = self.serve({"/api/chat": (500, b'{"error":"model not found"}')})
        with self.assertRaisesRegex(OllamaError, "500.*model not found"):
            make_chat("m", fake.url)("s", "u", {})

    def test_chat_cut_off_answer_is_os_error(self):
        with mock.patch("pixa_chapters.json.load", side_effect=http.client.IncompleteRead(b"")):
            fake = self.serve(self.chat_reply("{}"))
            with self.assertRaises(OSError):
                make_chat("m", fake.url)("s", "u", {})

    def test_chat_server_down_raises_os_error(self):
        with self.assertRaises(OSError):
            make_chat("m", "http://127.0.0.1:9")("s", "u", {})

    def test_pull_progress_and_error(self):
        lines = b'{"status":"pulling","completed":50,"total":100}\n{"status":"success"}\n'
        fake = self.serve({"/api/pull": (200, lines)})
        seen = []
        pull_model("m", seen.append, fake.url)
        self.assertEqual(fake.bodies[-1], {"model": "m", "stream": True})
        self.assertIn("50%", seen[0])
        self.assertEqual(seen[-1], "success")
        err = b'{"error":"pull model manifest: file does not exist"}\n'
        fake = self.serve({"/api/pull": (200, err)})
        with self.assertRaisesRegex(RuntimeError, "file does not exist"):
            pull_model("m", seen.append, fake.url)

    def test_unload_sends_keep_alive_zero(self):
        fake = self.serve({"/api/generate": (200, b"{}")})
        unload_model("gemma4:12b", fake.url)
        self.assertEqual(fake.bodies[-1], {"model": "gemma4:12b", "keep_alive": 0})
        unload_model("gemma4:12b", "http://127.0.0.1:9")  # errors are ignored


class UpsampleTest(unittest.TestCase):
    serve, chat_reply = OllamaTest.serve, OllamaTest.chat_reply  # reuse helpers without re-running its tests
    PROMPTS = {"t2i": "SYS-T", "i2i": "SYS-I"}

    def test_upsample_request_body(self):
        fake = self.serve(self.chat_reply("  A detailed caption.  "))
        out = upsample("a fox", [], "gemma4:12b", fake.url, prompts=self.PROMPTS)
        self.assertEqual(out, "A detailed caption.")
        b = fake.bodies[-1]
        self.assertIs(b["think"], False)
        self.assertIs(b["stream"], False)
        self.assertEqual(b["options"], {"num_ctx": 8192, "temperature": 0})
        self.assertEqual(b["messages"][0], {"role": "system", "content": "SYS-T"})
        self.assertNotIn("images", b["messages"][1])

    def test_upsample_with_images_uses_i2i(self):
        fake = self.serve(self.chat_reply("cap"))
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        img = tmp / "ref.png"
        img.write_bytes(b"\x89PNGdata")
        upsample("a fox", [img], "m", fake.url, prompts=self.PROMPTS)
        msgs = fake.bodies[-1]["messages"]
        self.assertEqual(msgs[0]["content"], "SYS-I")
        self.assertEqual(msgs[1]["images"], [base64.b64encode(b"\x89PNGdata").decode()])

    def test_upsample_empty_answer_is_value_error(self):
        fake = self.serve(self.chat_reply("   "))
        with self.assertRaises(ValueError):
            upsample("a fox", [], "m", fake.url, prompts=self.PROMPTS)

    def test_upsample_http_error_is_os_error(self):
        fake = self.serve({"/api/chat": (500, b'{"error":"model not found"}')})
        with self.assertRaisesRegex(OSError, "Ollama error 500.*model not found"):
            upsample("a fox", [], "m", fake.url, prompts=self.PROMPTS)

    def test_upsample_incomplete_read_is_os_error(self):
        import http.client
        with mock.patch("pixa_chapters._post", side_effect=http.client.IncompleteRead(b"")):
            with self.assertRaisesRegex(OSError, "Ollama error"):
                upsample("a fox", [], "m", prompts=self.PROMPTS)

    def test_upsample_default_prompts_file(self):
        fake = self.serve(self.chat_reply("cap"))
        upsample("a fox", [], "m", fake.url)
        self.assertGreater(len(fake.bodies[-1]["messages"][0]["content"]), 100)


class CaptionerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cache = self.tmp / "captions_cache.json"
        self.calls = []
        waits = mock.patch("pixa_chapters.RETRY_WAITS", (0, 0, 0))  # no real sleeping in tests
        waits.start()
        self.addCleanup(waits.stop)

    def fake(self, req, imgs, model, url):
        self.calls.append(req)
        return f"CAP {req}"

    def test_caches_and_skips_duplicates(self):
        cap = make_captioner("m", self.cache, upsample_fn=self.fake)
        noop = lambda *a: None
        self.assertEqual(cap([("a", []), ("b", []), ("a", [])], threading.Event(), noop),
                         ["CAP a", "CAP b", "CAP a"])
        self.assertEqual(self.calls, ["a", "b"])
        cap2 = make_captioner("m", self.cache, upsample_fn=self.fake)
        self.assertEqual(cap2([("a", []), ("b", [])], threading.Event(), noop), ["CAP a", "CAP b"])
        self.assertEqual(self.calls, ["a", "b"])  # served from cache_file
        cap3 = make_captioner("other", self.cache, upsample_fn=self.fake)
        cap3([("a", [])], threading.Event(), noop)
        self.assertEqual(self.calls, ["a", "b", "a"])  # model is part of the key

    def test_key_follows_reference_file(self):
        ref = self.tmp / "ref.png"
        ref.write_bytes(b"x")
        cap = make_captioner("m", self.cache, upsample_fn=self.fake)
        noop = lambda *a: None
        cap([("a", [ref])], threading.Event(), noop)
        cap([("a", [ref])], threading.Event(), noop)
        self.assertEqual(self.calls, ["a"])
        st = ref.stat()
        os.utime(ref, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        cap([("a", [ref])], threading.Event(), noop)
        self.assertEqual(self.calls, ["a", "a"])

    def test_stop_returns_none_and_keeps_done(self):
        stop = threading.Event()
        cap = make_captioner("m", self.cache, upsample_fn=self.fake)
        with mock.patch("pixa_chapters.unload_model"):
            out = cap([("a", []), ("b", [])], stop, lambda *a: stop.set())
        self.assertIsNone(out)
        self.assertEqual(self.calls, ["a"])
        self.assertEqual(list(json.loads(self.cache.read_text(encoding="utf-8")).values()), ["CAP a"])

    def test_error_keeps_done_and_unloads(self):
        def flaky(req, imgs, model, url):
            self.calls.append(req)
            if req == "b":
                raise URLError("refused")
            return f"CAP {req}"
        cap = make_captioner("m", self.cache, upsample_fn=flaky)
        with mock.patch("pixa_chapters.unload_model") as unload:
            with self.assertRaisesRegex(OSError, "Ollama"):
                cap([("a", []), ("b", [])], threading.Event(), lambda *a: None)
        unload.assert_called_once()
        self.assertEqual(self.calls, ["a", "b", "b", "b", "b"])  # 3 retries, then give up
        self.assertEqual(list(json.loads(self.cache.read_text(encoding="utf-8")).values()), ["CAP a"])

    def test_connection_error_retried_then_works(self):
        errors = [URLError("[WinError 10060] no answer"), TimeoutError("timed out")]

        def flaky(req, imgs, model, url):
            self.calls.append(req)
            if errors:
                raise errors.pop(0)
            return f"CAP {req}"
        msgs = []
        cap = make_captioner("m", self.cache, upsample_fn=flaky)
        with mock.patch("pixa_chapters.unload_model"):
            out = cap([("a", [])], threading.Event(), lambda i, n, m: msgs.append(m))
        self.assertEqual((out, len(self.calls)), (["CAP a"], 3))
        self.assertEqual(sum("trying again" in m for m in msgs), 2)

    def test_stop_during_retry_wait_returns_none(self):
        class StopOnWait(threading.Event):
            def wait(self, timeout=None):
                self.set()
                return True

        def down(req, imgs, model, url):
            self.calls.append(req)
            raise URLError("down")
        cap = make_captioner("m", self.cache, upsample_fn=down)
        with mock.patch("pixa_chapters.unload_model") as unload:
            self.assertIsNone(cap([("a", []), ("b", [])], StopOnWait(), lambda *a: None))
        self.assertEqual(self.calls, ["a"])
        unload.assert_called_once()

    def test_value_error_retried_once(self):
        n = []
        def once_bad(req, imgs, model, url):
            n.append(req)
            if len(n) == 1:
                raise ValueError("empty")
            return "ok"
        cap = make_captioner("m", self.cache, upsample_fn=once_bad)
        with mock.patch("pixa_chapters.unload_model"):
            self.assertEqual(cap([("a", [])], threading.Event(), lambda *a: None), ["ok"])
        self.assertEqual(len(n), 2)

    def test_bad_cache_file_is_ignored(self):
        self.cache.write_text("{oops", encoding="utf-8")
        cap = make_captioner("m", self.cache, upsample_fn=self.fake)
        with mock.patch("pixa_chapters.unload_model"):
            self.assertEqual(cap([("a", [])], threading.Event(), lambda *a: None), ["CAP a"])
        self.assertEqual(len(json.loads(self.cache.read_text(encoding="utf-8"))), 1)

    def test_all_cached_does_not_unload(self):
        cap = make_captioner("m", self.cache, upsample_fn=self.fake)
        with mock.patch("pixa_chapters.unload_model") as unload:
            cap([("a", [])], threading.Event(), lambda *a: None)
            unload.reset_mock()
            cap([("a", [])], threading.Event(), lambda *a: None)
        unload.assert_not_called()

    def test_before_ask_once_before_first_uncached_request(self):
        before = mock.Mock()
        cap = make_captioner("m", self.cache, upsample_fn=self.fake, before_ask=before)
        with mock.patch("pixa_chapters.unload_model"):
            cap([("a", []), ("b", [])], threading.Event(), lambda *a: None)
            self.assertEqual(before.call_count, 1)
            cap([("a", []), ("b", [])], threading.Event(), lambda *a: None)  # all cached
        self.assertEqual(before.call_count, 1)

    def test_two_bad_answers_fall_back_to_request(self):
        def bad_b(req, imgs, model, url):
            if req == "b":
                raise ValueError("empty")
            return f"CAP {req}"
        msgs = []
        cap = make_captioner("m", self.cache, upsample_fn=bad_b)
        with mock.patch("pixa_chapters.unload_model"):
            out = cap([("a", []), ("b", []), ("c", [])], threading.Event(),
                      lambda i, n, m: msgs.append(m))
        self.assertEqual(out, ["CAP a", "b", "CAP c"])
        self.assertEqual(sorted(json.loads(self.cache.read_text(encoding="utf-8")).values()), ["CAP a", "CAP c"])
        self.assertIn("Caption 2/3: no usable answer from Ollama, using the short prompt", msgs)

    def test_damaged_cache_is_kept(self):
        self.cache.write_text('{"a": "half', encoding="utf-8")
        cap = make_captioner("m", self.cache, upsample_fn=self.fake)
        with mock.patch("pixa_chapters.unload_model"):
            cap([("a", [])], threading.Event(), lambda *a: None)
        self.assertEqual(self.cache.with_name(self.cache.name + ".bad").read_text(encoding="utf-8"), '{"a": "half')
        self.assertEqual(len(json.loads(self.cache.read_text(encoding="utf-8"))), 1)

    def test_cache_write_failure_is_ignored(self):
        self.cache.mkdir()  # os.replace onto a directory fails
        cap = make_captioner("m", self.cache, upsample_fn=self.fake)
        with mock.patch("pixa_chapters.unload_model"):
            self.assertEqual(cap([("a", [])], threading.Event(), lambda *a: None), ["CAP a"])


if __name__ == "__main__":
    unittest.main()
