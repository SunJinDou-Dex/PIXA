import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pixa_lang import LANG_DIR, TEXTS_EN, UI_LANGS, T, set_ui_lang


class LangTest(unittest.TestCase):
    def tearDown(self):
        set_ui_lang("en")

    def test_files_are_complete_with_the_same_placeholders(self):
        ph = lambda s: sorted(set(re.findall(r"\{(\w+)\}", s)))
        for code, _ in UI_LANGS[1:]:
            data = json.loads((LANG_DIR / f"{code}.json").read_text(encoding="utf-8"))
            self.assertEqual(set(data), set(TEXTS_EN), code)
            for key, text in data.items():
                self.assertEqual(ph(text), ph(TEXTS_EN[key]), (code, key))
                self.assertEqual(text.count("\n"), TEXTS_EN[key].count("\n"), (code, key))

    def test_every_key_in_the_code_exists_and_is_used(self):
        code = "".join((ROOT / f"{n}.py").read_text(encoding="utf-8")
                       for n in ("PIXA", "pixa_engine", "pixa_chapters", "pixa_prompts", "pixa_online"))
        used = set(re.findall(r'"((?:app|chk|tab|sec|lbl|opt|btn|status|word|err|ask|log|eng|chp|prm|report|cost)\.[a-z0-9_]+)"', code))
        self.assertEqual(used - set(TEXTS_EN), set())
        self.assertEqual(set(TEXTS_EN) - used - {"opt.character", "opt.location"}, set())  # built as "opt." + kind

    def test_switch_and_fallback(self):
        self.assertEqual(set_ui_lang("de"), "de")
        self.assertEqual(T("btn.stop"), "Stopp")
        self.assertEqual(T("chp.look_from", look="winter", num=45), ", winter ab Kapitel 45")
        self.assertEqual(T("eng.done", name="{x}"), "{x} fertig")  # braces in a name are no placeholder
        self.assertEqual(set_ui_lang("xx"), "en")
        self.assertEqual(T("btn.stop"), "Stop")


if __name__ == "__main__":
    unittest.main()
