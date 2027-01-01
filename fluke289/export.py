"""Spara tabeller som CSV, som kan öppnas i LibreOffice Calc och Excel."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from .i18n import tr
from .protocol import RECORDING, MemoryItem, Reading, Sample, function_text, unit_text

SWEDISH = "sv"  # semikolon och decimalkomma
INTERNATIONAL = "en"  # komma och decimalpunkt


class CsvFile:
    """Skriver rad för rad direkt till disk, så att inget går förlorat vid avbrott."""

    def __init__(self, path: str | Path, style: str):
        self.path = Path(path)
        self._comma = style == SWEDISH
        # BOM gör att Excel visar å, ä, ö och Ω rätt
        self._file = open(self.path, "w", newline="", encoding="utf-8-sig")
        self._writer = csv.writer(self._file, delimiter=";" if self._comma else ",")
        self.rows = 0

    def _cell(self, value) -> str:
        if value is None:
            return ""
        if isinstance(value, datetime):
            text = value.isoformat(sep=" ", timespec="milliseconds")
        elif isinstance(value, float):
            text = f"{value:.9g}"
        else:
            return str(value)
        return text.replace(".", ",") if self._comma else text

    def header(self, names: list[str]) -> None:
        self._writer.writerow(names)
        self._file.flush()

    def row(self, values: list) -> None:
        self._writer.writerow([self._cell(v) for v in values])
        self._file.flush()
        self.rows += 1

    def close(self) -> None:
        self._file.close()


LOG_COLUMNS = ["Tid (dator)", "Sekunder", "Värde", "Enhet", "Andra värdet", "Andra enheten",
               "Funktion", "Lägen", "Status", "Tid (mätare)"]
RECORDING_COLUMNS = ["Start", "Slut", "Värde", "Min", "Max", "Medel", "Enhet", "Status",
                     "Längd (s)", "Typ", "Tid för min", "Tid för max"]
READING_COLUMNS = ["Mätvärde", "Värde", "Enhet", "Visning", "Status", "Tid"]
READING_NAMES = {"PRIMARY": "Värde", "SECONDARY": "Andra värdet", "MINIMUM": "Min", "MAXIMUM": "Max",
                 "AVERAGE": "Medel", "LIVE": "Live", "REL_REFERENCE": "Referens"}


def log_row(now: datetime, elapsed: float, display) -> list:
    """En rad i datorloggen. display är None om mätaren inte svarade."""
    r = display.primary if display else None
    if r is None:
        return [now, round(elapsed, 3), None, "", None, "", "", "", tr("Inget svar"), None]
    second = display.secondary
    return [now, round(elapsed, 3), r.value, unit_text(r.unit),
            second.value if second else None, unit_text(second.unit) if second else "",
            function_text(display.primary_function), " ".join(display.modes), r.state_text, r.time]


def memory_table(item: MemoryItem, samples: list[Sample]) -> tuple[list[str], list[list]]:
    """Rubriker och rader för en post ur mätarens minne. Värden i grundenhet."""
    def value(r: Reading | None):
        return r.value if r else None

    if item.kind == RECORDING:
        rows = []
        for s in samples:
            unit = next((unit_text(r.unit) for r in (s.primary, s.maximum, s.minimum) if r), "")
            # Överlast under avsnittet ska synas även om det sista värdet var normalt
            shown = [r for r in (s.primary, s.minimum, s.maximum) if r]
            status = next((r.state_text for r in shown if r.state != "NORMAL"), tr("OK"))
            rows.append([s.start, s.end, value(s.primary), value(s.minimum), value(s.maximum),
                         s.average, unit, status, s.duration, s.type_text,
                         s.minimum.time if s.minimum else None,
                         s.maximum.time if s.maximum else None])
        return [tr(c) for c in RECORDING_COLUMNS], rows
    return ([tr(c) for c in READING_COLUMNS],
            [[tr(READING_NAMES.get(r.id, r.id)), r.value, unit_text(r.unit), r.text, r.state_text, r.time]
             for r in item.readings])


def save_table(path: str | Path, style: str, header: list[str], rows: list[list]) -> None:
    out = CsvFile(path, style)
    try:
        out.header(header)
        for row in rows:
            out.row(row)
    finally:
        out.close()
