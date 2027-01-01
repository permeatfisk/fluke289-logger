"""Kontrollerar att språkfilerna i fluke289/lang är kompletta."""

import ast
import json
import string
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fluke289 import export, gui, i18n, protocol  # noqa: E402


def texts_in_code() -> set[str]:
    """Alla texter som programmet kan visa: det som står i tr(...) och i tabellerna."""
    found = {*protocol.MeterRejected.TEXTS.values(), *protocol.STATES.values(),
             *protocol.KIND_TEXT.values(), *protocol.FUNCTIONS.values(), *export.LOG_COLUMNS, *export.RECORDING_COLUMNS,
             *export.READING_COLUMNS, *export.READING_NAMES.values(), *gui.FILTERS,
             *gui.MemoryTab.COLUMNS, *(x[0] for x in gui.WINDOWS), *(x[0] for x in gui.THEMES),
             *(x[0] for x in gui.STOPS), *(x[0] for x in gui.STATS)}
    for path in (*(ROOT / "fluke289").glob("*.py"), ROOT / "tools" / "diagnos.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr":
                first = node.args[0]
                parts = [first.body, first.orelse] if isinstance(first, ast.IfExp) else [first]
                found |= {p.value for p in parts if isinstance(p, ast.Constant)}
    return found


def placeholders(text: str) -> list[str]:
    return sorted(name for _, name, _, _ in string.Formatter().parse(text) if name)


class LanguageTest(unittest.TestCase):
    def tearDown(self):
        i18n.load(i18n.SOURCE)

    def test_files_are_complete(self):
        wanted = texts_in_code()
        files = list(i18n.FOLDER.glob("*.json"))
        self.assertTrue(files)
        for path in files:
            with self.subTest(path.name):
                texts = json.loads(path.read_text(encoding="utf-8"))["texts"]
                self.assertEqual(sorted(wanted - texts.keys()), [], "saknas i språkfilen")
                self.assertEqual(sorted(texts.keys() - wanted), [], "används inte längre")
                for source, text in texts.items():
                    self.assertTrue(text.strip(), source)
                    self.assertEqual(placeholders(text), placeholders(source), source)

    def test_choice_of_language(self):
        self.assertEqual(i18n.choose(None, "sv"), "sv")
        self.assertEqual(i18n.choose("en", "sv"), "en")
        self.assertEqual(i18n.choose("finns-inte", "xx"), "en")

    def test_english(self):
        i18n.load("en")
        self.assertEqual(i18n.tr("Hämtar {name}", name="Save 7"), "Downloading Save 7")
        self.assertEqual(i18n.tr("Finns inte i filen"), "Finns inte i filen")
        self.assertEqual(i18n.number("1.5"), "1.5")
        i18n.load("sv")
        self.assertEqual(i18n.number("1.5"), "1,5")


if __name__ == "__main__":
    unittest.main()
