"""Interface languages: catalog completeness, English flow and language selection."""
import os
import re
import tempfile
import unittest
from pathlib import Path

import fakeboard
import fwflash
import hexfile
import i18n
import oplog
from fakeboard import CDC_FILES, FakeBoard, install

PT_ONLY = re.compile(r"[ãõçÃÕÇ]|\b(não|placa|gravação)\b", re.I)


class TestCatalog(unittest.TestCase):
    def test_every_key_has_both_languages_with_same_placeholders(self):
        for key, entry in i18n.MESSAGES.items():
            self.assertEqual(set(entry), set(i18n.LANGUAGES), key)
            self.assertTrue(all(v.strip() for v in entry.values()), key)
            self.assertEqual(i18n.placeholders(entry["pt"]), i18n.placeholders(entry["en"]), key)

    def test_english_texts_have_no_portuguese(self):
        for key, entry in i18n.MESSAGES.items():
            if key != "app_language":
                self.assertIsNone(PT_ONLY.search(entry["en"]), (key, entry["en"]))

    def test_every_key_used_in_the_code_exists(self):
        used = set()
        for f in list(fakeboard.ROOT.glob("*.py")) + list(fakeboard.ROOT.glob("*.pyw")):
            used |= set(re.findall(r"""\bt\(\s*["']([a-z0-9_]+)["']""", f.read_text(encoding="utf-8")))
        used = {k for k in used if not k.endswith("_")}         # prefixes joined in code
        used |= {"stage_" + k for k in oplog.STAGE_KEYS}
        used |= {f"res_{c}" for c in range(14)}
        used |= {"f_" + k for k in ("firmware", "usb", "manufacturer", "product", "serial", "mhz",
                                    "interfaces", "connection")}
        self.assertTrue(used)
        self.assertEqual(sorted(used - set(i18n.MESSAGES)), [])

    def test_stages_follow_the_language(self):
        try:
            i18n.set_language("en")
            self.assertEqual(oplog.stages()[0], ("detect", "Identify the board"))
            i18n.set_language("pt")
            self.assertEqual(oplog.stages()[0], ("detect", "Identificar a placa"))
        finally:
            i18n.set_language("pt")


class TestEnglishFlow(unittest.TestCase):
    def setUp(self):
        self.board = FakeBoard()
        self.steps = install(self.board, self)
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, "pt")

    def test_flash_messages_in_english(self):
        self.assertEqual(fwflash.flash(CDC_FILES, expect="cdc"), fwflash.OK)
        self.assertIn("Arduino is now in Serial mode!", self.steps)
        self.assertIn("Looking for the Arduino...", self.steps)
        for s in self.steps:
            self.assertIsNone(PT_ONLY.search(s), s)

    def test_simulation_in_english(self):
        self.assertEqual(fwflash.flash(CDC_FILES, dry_run=True), fwflash.OK)
        self.assertIn(i18n.MESSAGES["sim_done"]["en"], self.steps)

    def test_hex_error_in_english(self):
        f = Path(tempfile.mkdtemp(dir=fakeboard._TMP_ROOT)) / "t.hex"
        f.write_text(":0400000000000000FF\n:00000001FF\n", encoding="ascii")
        with self.assertRaisesRegex(hexfile.HexError, "invalid HEX checksum"):
            hexfile.read_hex(f)


class TestLanguageSelection(unittest.TestCase):
    def setUp(self):
        self.old_env = {k: os.environ.get(k) for k in ("PROMICRO_DATA_DIR", "PROMICRO_LANG")}
        os.environ["PROMICRO_DATA_DIR"] = tempfile.mkdtemp(prefix="i18n_", dir=fakeboard._TMP_ROOT)
        os.environ.pop("PROMICRO_LANG", None)

    def tearDown(self):
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        i18n.set_language("pt")

    def reload(self):
        i18n._current = None
        return i18n.get_language()

    def test_saved_choice_is_remembered(self):
        i18n.set_language("en", save=True)
        self.assertEqual(self.reload(), "en")
        i18n.set_language("pt", save=True)
        self.assertEqual(self.reload(), "pt")

    def test_environment_overrides_saved_choice(self):
        i18n.set_language("pt", save=True)
        os.environ["PROMICRO_LANG"] = "en"
        self.assertEqual(self.reload(), "en")

    def test_system_language_is_used_without_a_choice(self):
        self.assertIn(self.reload(), i18n.LANGUAGES)
        self.assertEqual(i18n.get_language(), i18n._system_language())

    def test_unsupported_language_refused(self):
        with self.assertRaises(ValueError):
            i18n.set_language("fr")


if __name__ == "__main__":
    unittest.main()
