import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pixa_settings import DEFAULTS, load_settings, save_settings


class SettingsTest(unittest.TestCase):
    def test_roundtrip_and_tolerance(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "settings.json"
            self.assertEqual(load_settings(p), DEFAULTS)  # missing
            p.write_text("{not json", encoding="utf-8")
            self.assertEqual(load_settings(p), DEFAULTS)  # corrupt
            p.write_text("[1]", encoding="utf-8")
            self.assertEqual(load_settings(p), DEFAULTS)  # wrong type
            save_settings(p, {"format": "9:16", "theme": 5, "junk": 1})
            got = load_settings(p)
            self.assertEqual(got["format"], "9:16")
            self.assertEqual(got["theme"], DEFAULTS["theme"])  # wrong value type ignored
            self.assertEqual(DEFAULTS["style"], "")
            self.assertNotIn("junk", got)
            self.assertEqual((DEFAULTS["chapters"], DEFAULTS["model"], DEFAULTS["words_per_image"]),
                             ("", "gemma4:12b", "400"))
            self.assertEqual(DEFAULTS["image_model"], "FLUX 3 Klein (quality)")
            save_settings(p, {"image_model": "FLUX.2 klein (fast)"})
            self.assertEqual(load_settings(p)["image_model"], "FLUX.2 klein (fast)")
            save_settings(p, {"chapters": "C:/x", "words_per_image": "300"})
            got = load_settings(p)
            self.assertEqual((got["chapters"], got["words_per_image"], got["model"]), ("C:/x", "300", "gemma4:12b"))


if __name__ == "__main__":
    unittest.main()
