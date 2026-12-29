"""Larm när mätvärdet går under eller över en gräns: rutan i fönstret och ljudet."""

from __future__ import annotations

import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QApplication, QCheckBox, QGridLayout, QGroupBox, QLabel, QLineEdit

from .i18n import number, tr
from .protocol import Reading, unit_text

SOUND_STEP = 3.0  # sekunder mellan ljuden så länge larmet pågår
FACTORS = {"": 1.0, "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3,
           "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}
LIMIT = re.compile(r"([+-]?(?:\d+[.,]?\d*|[.,]\d+))\s*([pnuµμmkKMG]?)(?:V|A|Ω|ohm|F|S|s|Hz|°C|°F|%)?")


def parse_limit(text: str) -> float | None:
    """'11,5', '5 mV' eller '4.7k' -> tal i grundenhet. Tomt = ingen gräns (None)."""
    text = text.strip().replace("−", "-")
    if not text:
        return None
    match = LIMIT.fullmatch(text)
    if not match:
        raise ValueError(text)
    return float(match[1].replace(",", ".")) * FACTORS[match[2]]


class Sound:
    """Två korta pip. Spelas i bakgrunden så att fönstret inte fryser."""

    def __init__(self):
        self._folder: tempfile.TemporaryDirectory | None = None
        self._process: subprocess.Popen | None = None

    def _file(self) -> str:
        if self._folder is None:
            self._folder = tempfile.TemporaryDirectory(prefix="fluke289-")
            rate, tone, gap = 44100, 0.16, 0.08
            samples = []
            for start in (0.0, tone + gap):
                samples += [0] * (round(start * rate) - len(samples))
                for i in range(round(tone * rate)):
                    t = i / rate
                    fade = min(1.0, t / 0.01, (tone - t) / 0.01)  # annars knäpper det
                    samples.append(round(13000 * fade * math.sin(2 * math.pi * 988 * t)))
            with wave.open(str(Path(self._folder.name) / "larm.wav"), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(rate)
                out.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        return str(Path(self._folder.name) / "larm.wav")

    def play(self) -> None:
        if self._process and self._process.poll() is None:
            return  # förra ljudet spelas fortfarande
        try:
            if sys.platform == "win32":
                import winsound
                winsound.PlaySound(self._file(), winsound.SND_FILENAME | winsound.SND_ASYNC)
                return
            player = next(filter(None, map(shutil.which, ("pw-play", "paplay", "aplay", "afplay"))), None)
            if player:
                self._process = subprocess.Popen(
                    [player, self._file()], stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
        except (OSError, RuntimeError):
            pass
        QApplication.beep()


class AlarmBox(QGroupBox):
    def __init__(self):
        super().__init__(tr("Larm"))
        self.sound = Sound()
        self.sound_on = True
        self.active = False
        self._limits: tuple[float | None, float | None] = (None, None)
        self._unit: str | None = None  # enheten som gränserna gäller, från första mätvärdet
        self._count = 0
        self._last = ""
        self._next_sound = 0.0

        self.enabled = QCheckBox(tr("Larm på"))
        self.low, self.high = QLineEdit(), QLineEdit()
        for edit in (self.low, self.high):
            edit.setMaximumWidth(90)
            edit.setPlaceholderText(tr("ingen gräns"))
            edit.setToolTip(tr("Till exempel 11,5 eller 5 mV eller 4,7 k. Lämna tomt för ingen gräns."))
            edit.editingFinished.connect(self._limits_edited)
        self.unit = QLabel()
        self.status = QLabel(tr("Larmet är av."))
        self.status.setWordWrap(True)
        fields = QGridLayout(self)
        fields.addWidget(QLabel(tr("Under")), 0, 0)
        fields.addWidget(self.low, 1, 0)
        fields.addWidget(QLabel(tr("Över")), 0, 1)
        fields.addWidget(self.high, 1, 1)
        fields.addWidget(self.unit, 1, 2)
        fields.addWidget(self.enabled, 1, 3)
        fields.addWidget(self.status, 2, 0, 1, 5)
        fields.setColumnStretch(4, 1)
        self.enabled.toggled.connect(self._toggled)

    def _toggled(self, on: bool) -> None:
        self.active = False
        self._unit = None
        if not on:
            self.status.setText(tr("Larmet är av."))
            return
        self._count, self._next_sound = 0, 0.0
        self._read_limits()

    def _limits_edited(self) -> None:
        if self.enabled.isChecked():
            self._read_limits()

    def _read_limits(self) -> None:
        try:
            low, high = parse_limit(self.low.text()), parse_limit(self.high.text())
        except ValueError as err:
            self._turn_off(tr("Förstår inte gränsen {text}", text=repr(str(err))))
            return
        if low is None and high is None:
            self._turn_off(tr("Skriv minst en gräns först."))
        elif low is not None and high is not None and low >= high:
            self._turn_off(tr("Den undre gränsen måste vara lägre än den övre."))
        else:
            self._limits = low, high
            self._show_quiet()

    def _turn_off(self, reason: str) -> None:
        self.enabled.setChecked(False)
        self.status.setText(reason)

    def _show_quiet(self) -> None:
        self.status.setText(tr("Larmat {count} gånger, senast {last}", count=self._count, last=self._last)
                            if self._count else tr("Larmet är på."))

    def pause(self) -> None:
        """Inget mätvärde just nu."""
        if self.active:
            self.active = False
            self._show_quiet()

    def check(self, r: Reading) -> bool:
        """Jämför med gränserna. Ger True medan larmet pågår."""
        self.unit.setText(unit_text(r.unit))
        if not self.enabled.isChecked():
            return False
        if self._unit is None:
            self._unit = r.unit
        elif r.unit != self._unit:
            self._turn_off(tr("Larmet stängdes av: mätaren bytte storhet."))
            return False
        value = {"OL": math.inf, "OL_MINUS": -math.inf}.get(r.state, r.value)
        if value is None:
            self.pause()
            return False
        low, high = self._limits
        under, over = low is not None and value < low, high is not None and value > high
        if not under and not over:
            self.pause()
            return False
        if not self.active:
            self.active = True
            self._count += 1
            QApplication.alert(self.window())  # markera programmet i aktivitetsfältet
        self._last = f"{datetime.now():%H:%M:%S} ({number(r.text)})"
        self.status.setText("⚠ " + (tr("LARM: under {limit}", limit=self.low.text().strip()) if under
                                    else tr("LARM: över {limit}", limit=self.high.text().strip())))
        if self.sound_on and time.monotonic() >= self._next_sound:
            self._next_sound = time.monotonic() + SOUND_STEP
            self.sound.play()
        return True
