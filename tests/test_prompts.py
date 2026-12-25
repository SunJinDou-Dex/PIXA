import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image

from pixa_prompts import build_prompt, parse_prompts, pick_style, read_lines, read_styles


def make_library(root: Path) -> Path:
    lib = root / "Library"
    files = [
        "Characters/Gu Tian/default.png",
        "Characters/Gu Tian/robe_band2.png",
        "Characters/Song Meifeng/a.png",
        "Characters/Song Meifeng/b.jpg",
        "Locations/Shelter/default.png",
    ]
    for f in files:
        p = lib / f
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8)).save(p)
    return lib


class PromptTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.lib = make_library(self.tmp)

    def tearDown(self):
        self._tmp.cleanup()

    def test_tag_default_and_look(self):
        jobs, errs, notes = parse_prompts(["[Gu Tian] [Shelter] sits by the fire",
                                           "[Gu Tian:robe_band2] walks"], self.lib)
        assert errs == []
        assert jobs[0].refs[0].path.name == "default.png" and jobs[0].refs[1].kind == "location"
        assert jobs[0].text == "Gu Tian Shelter sits by the fire"
        assert jobs[1].refs[0].look == "robe_band2"
        assert [j.filename for j in jobs] == ["001.png", "002.png"]

    def test_blank_and_comment_lines_do_not_count(self):
        jobs, _, _ = parse_prompts(["", "# note", "[Gu Tian] a", "  ", "b"], self.lib)
        assert [(j.number, j.line_no) for j in jobs] == [(1, 3), (2, 5)]

    def test_name_matching_ignores_case_and_spaces(self):  # Review focus 2
        jobs, errs, _ = parse_prompts(["[ gu tian : ROBE_BAND2 ] x"], self.lib)
        assert errs == [] and jobs[0].refs[0].path.name == "robe_band2.png"

    def test_no_default_takes_first_with_note(self):
        jobs, errs, notes = parse_prompts(["[Song Meifeng] x"], self.lib)
        assert errs == [] and jobs[0].refs[0].path.name == "a.png" and len(notes) == 1

    def test_unknown_name_and_look_collected(self):
        _, errs, _ = parse_prompts(["[Nobody] x", "[Gu Tian:pyjama] y"], self.lib)
        assert len(errs) == 2 and "line 1" in errs[0] and "line 2" in errs[1]

    def test_tag_replaced_in_place_by_folder_name(self):  # the subject must stay in the sentence
        jobs, errs, _ = parse_prompts(["[gu tian] stands on a cliff, [Shelter] behind him"], self.lib)
        assert errs == [] and jobs[0].text == "Gu Tian stands on a cliff, Shelter behind him"

    def test_same_tag_twice_adds_one_reference(self):
        jobs, errs, _ = parse_prompts(["[Gu Tian] waves, [Shelter] behind [Gu Tian]"], self.lib)
        assert errs == [] and [r.name for r in jobs[0].refs] == ["Gu Tian", "Shelter"]
        assert build_prompt(jobs[0], "") == \
            "Image 1 shows Gu Tian. Image 2 shows Shelter. Gu Tian waves, Shelter behind Gu Tian"
        jobs, errs, _ = parse_prompts(["[Gu Tian] [Song Meifeng] [Shelter], [Gu Tian] smiles"], self.lib)
        assert errs == [] and len(jobs[0].refs) == 3  # the limit counts references, not tags

    def test_too_many_refs(self):
        _, errs, _ = parse_prompts(["[Gu Tian] [Song Meifeng] [Shelter] [Gu Tian:robe_band2] x"], self.lib)
        assert len(errs) == 1 and "max 3" in errs[0]

    def test_read_lines_bom_and_ansi(self):  # Review focus 1
        p = self.tmp / "p.txt"
        p.write_bytes("﻿[Gu Tian] Hütte\n".encode("utf-8"))
        assert read_lines(p) == ["[Gu Tian] Hütte"]
        p.write_bytes("Hütte\n".encode("cp1252"))
        assert read_lines(p) == ["Hütte"]

    def test_read_lines_utf16_from_notepad_unicode(self):
        p = self.tmp / "p.txt"
        p.write_bytes("[Gu Tian] Hütte\r\nb\r\n".encode("utf-16"))
        assert read_lines(p) == ["[Gu Tian] Hütte", "b"]

    def test_build_prompt(self):
        jobs, _, _ = parse_prompts(["[Gu Tian] [Shelter] sits by the fire"], self.lib)
        assert build_prompt(jobs[0], "ink painting style") == \
            "Image 1 shows Gu Tian. Image 2 shows Shelter. Gu Tian Shelter sits by the fire. ink painting style"
        assert build_prompt(parse_prompts(["plain"], self.lib)[0][0], "") == "plain"


class StyleTests(unittest.TestCase):
    def test_read_styles_and_pick(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "styles.txt").write_text(
                "# comment = ignored\nKorean Manhwa = manhwa style,  clean line art\n\nbroken line\n= no name\n"
                "Realistic = photorealistic = sharp\n", encoding="utf-8")
            styles = read_styles(d / "styles.txt")
            self.assertEqual(styles, {"Korean Manhwa": "manhwa style, clean line art",
                                      "Realistic": "photorealistic = sharp"})
            self.assertEqual(read_styles(d / "missing.txt"), {})
            lib = d / "Library"
            lib.mkdir()
            (lib / "style.txt").write_text("from library", encoding="utf-8")
            self.assertEqual(pick_style("Korean Manhwa", styles, lib), "manhwa style, clean line art")
            self.assertEqual(pick_style("", styles, lib), "from library")
            self.assertEqual(pick_style("Gone", styles, lib), "from library")  # removed preset: fall back
            self.assertEqual(pick_style("", styles, None), "")


if __name__ == "__main__":
    unittest.main()
