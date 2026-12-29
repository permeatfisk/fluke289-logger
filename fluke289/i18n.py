"""Språk. Svenska står direkt i koden; övriga språk ligger som filer i mappen lang.

Nytt språk: kopiera lang/en.json till t.ex. lang/de.json, ändra "name" och "decimal"
och översätt texterna till höger om kolon. Ord inom {klamrar} ska stå kvar oförändrade.
Språket dyker upp i menyn nästa gång programmet startas.

To add a language: copy lang/en.json to e.g. lang/de.json, change "name" and "decimal",
and translate the text to the right of each colon. Leave words in {braces} unchanged.
"""

from __future__ import annotations

import json
from pathlib import Path

FOLDER = Path(__file__).resolve().parent / "lang"
SOURCE = "sv"

_texts: dict[str, str] = {}
_decimal = ","


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data["name"], str) and isinstance(data["texts"], dict):
            return data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None  # trasig fil: låtsas att språket inte finns


def languages() -> dict[str, str]:
    """Språkkod -> språkets namn."""
    found = {SOURCE: "Svenska"}
    for path in sorted(FOLDER.glob("*.json")):
        if data := _read(path):
            found[path.stem] = data["name"]
    return found


def choose(wanted: str | None, system: str) -> str:
    """Valt språk, annars datorns språk, annars engelska."""
    found = languages()
    return next((code for code in (wanted, system, "en") if code in found), SOURCE)


def load(code: str) -> None:
    global _texts, _decimal
    data = _read(FOLDER / f"{code}.json") if code != SOURCE else None
    _texts = data["texts"] if data else {}
    _decimal = data.get("decimal", ".") if data else ","


def tr(text: str, /, **values) -> str:
    """Texten på valt språk. Saknas översättning visas den svenska."""
    translated = _texts.get(text) or text
    if not values:
        return translated
    try:
        return translated.format(**values)
    except (KeyError, IndexError, ValueError):  # fel i språkfilen
        return text.format(**values)


def number(text: str) -> str:
    """Byt decimalpunkt mot språkets decimaltecken."""
    return text.replace(".", _decimal)


def decimal_comma() -> bool:
    return _decimal == ","
