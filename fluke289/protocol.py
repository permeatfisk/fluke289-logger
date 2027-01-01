"""Kommunikation med Fluke 287/289 (ingen grafik här).

Livevärden (ID, QDDA) följer Flukes "289/287 Remote Interface Specification".

Minneskommandona (qsls, qrsi, qsrr, qmmsi, qpsi, qsmr, qemap) finns INTE i
Flukes dokument. Formatet är kartlagt av Fredrik Valeur (dmm_util, MIT,
github.com/fvaleur/dmm_util) och N0ury (github.com/N0ury/dmm_util, MIT).

Modulen skickar bara frågor. Den ändrar eller raderar aldrig något i mätaren.
"""

from __future__ import annotations

import math
import struct
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .i18n import tr

try:  # i Linux ger en urdragen USB-kabel ibland termios.error i stället för OSError
    from termios import error as _termios_error
    PORT_ERRORS: tuple = (OSError, _termios_error)
except ImportError:  # Windows
    PORT_ERRORS = (OSError,)

BAUDRATE = 115200

# Tillverkare av USB-serie-kretsar: FTDI, Prolific, Silicon Labs, WCH
SERIAL_CHIPS = (0x0403, 0x067B, 0x10C4, 0x1A86)


def port_order(port) -> tuple:
    """Sorteringsnyckel: troliga IR-kablar först, sedan annan USB (t.ex. ljudkort), sist övriga."""
    return port.vid not in SERIAL_CHIPS, port.vid is None, port.device


class MeterError(Exception):
    """Något gick fel i samtalet med mätaren."""


class MeterTimeout(MeterError):
    """Mätaren svarade inte (i tid)."""


class MeterRejected(MeterError):
    """Mätaren svarade med en felkod."""

    TEXTS = {
        "1": "mätaren förstod inte kommandot",
        "2": "mätaren kunde inte utföra kommandot",
        "5": "ingen data finns",
        "8": "mätaren är upptagen",
    }

    def __init__(self, command: str, code: str):
        self.code = code
        text = tr(self.TEXTS[code]) if code in self.TEXTS else tr("felkod {code}", code=repr(code))
        super().__init__(f"{command}: {text}")


# ---------------------------------------------------------------- mätvärden

PREFIX = {-12: "p", -9: "n", -6: "µ", -3: "m", 0: "", 3: "k", 6: "M", 9: "G"}

UNITS = {
    "NONE": "", "VDC": "V DC", "VAC": "V AC", "ADC": "A DC", "AAC": "A AC",
    "VAC_PLUS_DC": "V AC+DC", "AAC_PLUS_DC": "A AC+DC", "V": "V", "A": "A",
    "OHM": "Ω", "SIE": "S", "Hz": "Hz", "S": "s", "F": "F", "CEL": "°C",
    "FAR": "°F", "PCT": "%", "dBm": "dBm", "dBV": "dBV", "dB": "dB",
    "CREST_FACTOR": "CF",
}

STATES = {
    "NORMAL": "OK", "INVALID": "Ogiltigt", "BLANK": "Tomt",
    "DISCHARGE": "Urladdar", "OL": "OL", "OL_MINUS": "-OL",
    "OPEN_TC": "Termoelement saknas",
}


def unit_text(unit: str) -> str:
    return UNITS.get(unit, unit)


FUNCTIONS = {
    "TEMPERATURE": "Temperatur", "OHMS": "Resistans", "OHMS_LOW": "Resistans (låg)",
    "CONDUCTANCE": "Konduktans", "CONTINUITY": "Kontinuitet", "CAPACITANCE": "Kapacitans",
    "DIODE_TEST": "Diodtest",
}
FUNCTION_PARTS = {"MV": "mV", "MA": "mA", "UA": "µA", "LOZ": "LoZ"}


def function_text(function: str) -> str:
    """Mätarens kodnamn som läsbar text: TEMPERATURE -> Temperatur, MV_AC -> mV AC."""
    if function in FUNCTIONS:
        return tr(FUNCTIONS[function])
    text = " ".join(FUNCTION_PARTS.get(part, part) for part in function.split("_"))
    return text.replace(" PLUS ", "+")


def meter_time(seconds: float) -> datetime | None:
    """Mätarens klocka saknar tidszon: den räknar sekunder i lokal väggtid."""
    if not math.isfinite(seconds) or not 0 < seconds < 4102444800:  # till år 2100
        return None
    return datetime(1970, 1, 1) + timedelta(seconds=seconds)


@dataclass
class Reading:
    id: str
    raw_value: float
    unit: str
    multiplier: int
    decimals: int
    digits: int
    state: str
    attribute: str
    time: datetime | None

    @property
    def value(self) -> float | None:
        """Värdet i grundenhet (V, A, Ω ...), None vid överlast/ogiltigt."""
        if self.state != "NORMAL" or not math.isfinite(self.raw_value):
            return None
        return None if abs(self.raw_value) > 9e37 else self.raw_value

    @property
    def state_text(self) -> str:
        return tr(STATES.get(self.state, self.state))

    @property
    def number_text(self) -> str:
        """Siffrorna så som de visas på mätarens display."""
        if self.value is None:
            return {"OL": "OL", "OL_MINUS": "-OL"}.get(self.state, "----")
        decimals = min(max(self.decimals, 0), 9)
        return f"{self.value / 10 ** self.multiplier:.{decimals}f}"

    @property
    def display_unit(self) -> str:
        if self.multiplier in PREFIX:
            return PREFIX[self.multiplier] + unit_text(self.unit)
        return f"×10^{self.multiplier} {unit_text(self.unit)}"

    @property
    def text(self) -> str:
        return f"{self.number_text} {self.display_unit}".strip()


@dataclass
class Display:
    """Allt som just nu syns på mätarens display (svaret på QDDA)."""

    primary_function: str
    secondary_function: str
    auto_range: bool
    range_text: str
    lightning: bool
    modes: list[str]
    readings: dict[str, Reading]

    @property
    def primary(self) -> Reading | None:
        return self.readings.get("PRIMARY") or self.readings.get("LIVE")

    @property
    def secondary(self) -> Reading | None:
        return self.readings.get("SECONDARY")


# --------------------------------------------------------- minnets innehåll

RECORDING, MINMAX, PEAK, MEASUREMENT = "recording", "minmax", "peak", "measurement"
KIND_TEXT = {
    RECORDING: "Inspelning", MINMAX: "Min/Max", PEAK: "Peak",
    MEASUREMENT: "Enskild mätning",
}


@dataclass
class MemoryItem:
    kind: str
    index: int
    name: str
    function: str
    start: datetime | None
    end: datetime | None
    readings: list[Reading] = field(default_factory=list)
    # Bara för inspelningar:
    sample_interval: float = 0.0
    reading_index: int = 0
    sample_count: int = 0


@dataclass
class Sample:
    """En rad i en inspelning: ett tidsavsnitt med min, max och medel."""

    start: datetime | None
    end: datetime | None
    primary: Reading | None
    minimum: Reading | None
    maximum: Reading | None
    average: float | None
    value_count: int  # antal mätvärden som medelvärdet bygger på
    duration: float  # sekunder
    record_type: str
    stable: bool

    @property
    def type_text(self) -> str:
        if self.record_type == "INTERVAL":
            return tr("Intervall")
        return tr("Händelse, stabil") if self.stable else tr("Händelse, instabil")


# ------------------------------------------------------------ tolka svaren

def split_fields(text: str) -> list[str]:
    """Dela vid kommatecken, men respektera '...' och "..."."""
    fields, current, quote, i = [], "", None, 0
    while i < len(text):
        c = text[i]
        if quote:
            if c == quote:
                if text[i + 1:i + 2] == quote:  # dubblat citattecken = ett tecken
                    current += c
                    i += 1
                else:
                    quote = None
            else:
                current += c
        elif c in "'\"" and not current:
            quote = c
        elif c == ",":
            fields.append(current.strip())
            current = ""
        else:
            current += c
        i += 1
    return fields + [current.strip()]


def parse_qdda(line: str) -> Display:
    f = split_fields(line)
    try:
        mode_count = int(f[8])
        first = 10 + mode_count
        reading_count = int(f[first - 1])
        if mode_count < 0 or len(f) != first + 9 * reading_count:
            raise ValueError(tr("fel antal fält"))
        readings = {}
        for i in range(first, len(f), 9):
            r = Reading(f[i], float(f[i + 1]), f[i + 2], int(f[i + 3]), int(f[i + 4]),
                        int(f[i + 5]), f[i + 6], f[i + 7], meter_time(float(f[i + 8])))
            readings[r.id] = r
        prefix = PREFIX.get(int(f[5]), "")
        return Display(f[0], f[1], f[2] == "AUTO", f"{f[4]} {prefix}{unit_text(f[3])}".strip(),
                       f[6] == "ON", f[9:9 + mode_count], readings)
    except (ValueError, IndexError) as err:
        raise MeterError(tr("Kunde inte tolka mätarens svar ({error})", error=err)) from err


def _u16(b: bytes, at: int) -> int:
    return struct.unpack_from("<H", b, at)[0]


def _s16(b: bytes, at: int) -> int:
    return struct.unpack_from("<h", b, at)[0]


def _f64(b: bytes, at: int) -> float:
    """Decimaltal lagras som två 32-bitarsord, det mest signifikanta först."""
    high, low = struct.unpack_from("<II", b, at)
    return struct.unpack(">d", struct.pack(">II", high, low))[0]


READING_SIZE = 30
SAMPLE_SIZE = 146

# Per typ: (kommando, plats för antal mätvärden, huvudets längd,
#           plats för funktion, plats för starttid)
LAYOUT = {
    RECORDING: ("qrsi", 76, 78, 44, 4),
    MINMAX: ("qmmsi", 52, 54, 20, 4),
    PEAK: ("qpsi", 52, 54, 20, 4),
    MEASUREMENT: ("qsmr", 36, 38, 4, None),
}

MAP_NAMES = ("primfunction", "unit", "readingid", "state", "attribute",
             "recordtype", "isstableflag")


class Maps:
    """Mätarens egna översättningstabeller, t.ex. unit: 1 -> VDC."""

    def __init__(self, maps: dict[str, dict[int, str]]):
        self._maps = maps

    @staticmethod
    def parse(fields: list[str]) -> dict[int, str]:
        try:
            if len(fields) != 1 + 2 * int(fields[0]):
                raise ValueError
            return {int(k): v for k, v in zip(fields[1::2], fields[2::2])}
        except ValueError:
            raise MeterError(tr("Kunde inte tolka mätarens kodtabell")) from None

    def get(self, name: str, code: int) -> str:
        return self._maps.get(name, {}).get(code, f"#{code}")


def parse_reading(b: bytes, at: int, maps: Maps) -> Reading:
    return Reading(
        id=maps.get("readingid", _u16(b, at)),
        raw_value=_f64(b, at + 2),
        unit=maps.get("unit", _u16(b, at + 10)),
        multiplier=_s16(b, at + 12),
        decimals=_s16(b, at + 14),
        digits=_s16(b, at + 16),
        state=maps.get("state", _u16(b, at + 18)),
        attribute=maps.get("attribute", _u16(b, at + 20)),
        time=meter_time(_f64(b, at + 22)),
    )


def parse_item(kind: str, index: int, b: bytes, maps: Maps) -> MemoryItem:
    _, count_at, header, function_at, start_at = LAYOUT[kind]
    end = header + _u16(b, count_at) * READING_SIZE if len(b) >= header else header
    if len(b) < end:
        raise MeterError(tr("Ofullständigt svar från mätarens minne"))
    readings = [parse_reading(b, at, maps) for at in range(header, end, READING_SIZE)]
    item = MemoryItem(
        kind=kind, index=index,
        name=b[end:].replace(b"\0", b"").decode("latin-1").strip() or f"{tr(KIND_TEXT[kind])} {index + 1}",
        function=maps.get("primfunction", _u16(b, function_at)),
        start=None, end=None, readings=readings,
    )
    if start_at is None:
        item.start = item.end = next((r.time for r in readings if r.id == "PRIMARY"), None)
    else:
        item.start, item.end = meter_time(_f64(b, 4)), meter_time(_f64(b, 12))
    if kind == RECORDING:
        item.sample_interval = _f64(b, 20)
        item.reading_index = _u16(b, 36)
        item.sample_count = _u16(b, 40)
    return item


def parse_sample(b: bytes, maps: Maps) -> Sample:
    if len(b) != SAMPLE_SIZE:
        raise MeterError(tr("Ofullständig rad från mätarens minne"))
    readings = {}
    for at in (16, 46, 76, 110):
        r = parse_reading(b, at, maps)
        readings[r.id] = r
    # Antal mätvärden i avsnittet. Mätaren tar knappt 10 per sekund (uppmätt cirka 9,6),
    # så antalet duger inte som tidsmått.
    count = _u16(b, 106)
    # AVERAGE är summan av mätvärdena, inte själva medelvärdet.
    total = readings.get("AVERAGE")
    average = total.value / count if total and total.value is not None and count else None
    start, end = meter_time(_f64(b, 0)), meter_time(_f64(b, 8))
    duration = (end - start).total_seconds() if start and end else count / 10
    return Sample(
        start=start, end=end,
        primary=readings.get("PRIMARY"), minimum=readings.get("MINIMUM"),
        maximum=readings.get("MAXIMUM"), average=average,
        value_count=count, duration=duration,
        record_type=maps.get("recordtype", _u16(b, 140)),
        stable=maps.get("isstableflag", _u16(b, 142)) == "STABLE",
    )


# ------------------------------------------------------------- själva mätaren

class Fluke28x:
    """Pratar med mätaren via `port`, en öppen serieport (eller simulatorn)."""

    def __init__(self, port, timeout: float = 1.5):
        self.port = port
        self.timeout = timeout
        self._buffer = bytearray()
        self._maps: Maps | None = None

    @classmethod
    def open(cls, name: str) -> "Fluke28x":
        import serial

        port = serial.Serial(name, BAUDRATE, bytesize=8, parity="N", stopbits=1,
                             timeout=0.02, write_timeout=1, exclusive=True)
        return cls(port)

    def close(self) -> None:
        self.port.close()

    # -- grundläggande in/ut

    def _wait(self, deadline: float, find):
        """Läs tills find() ger något annat än None."""
        while (result := find()) is None:
            if time.monotonic() > deadline:
                raise MeterTimeout(tr("Mätaren svarar inte"))
            self._buffer += self.port.read(max(1, self.port.in_waiting))
        return result

    def _line(self, deadline: float) -> str:
        def find():
            while self._buffer[:1] in (b"\r", b"\n"):
                del self._buffer[0]
            end = self._buffer.find(b"\r")
            return None if end < 0 else end

        end = self._wait(deadline, find)
        line = self._buffer[:end].decode("latin-1").strip()
        del self._buffer[:end + 1]
        return line

    def _send(self, command: str) -> float:
        """Skicka kommandot, vänta in kvittensen '0'."""
        for _ in range(20):
            self._buffer.clear()
            self.port.reset_input_buffer()
            self.port.write(command.encode("ascii") + b"\r")
            deadline = time.monotonic() + self.timeout
            ack = self._line(deadline)
            if ack != "8":  # 8 = upptagen, försök igen strax
                break
            time.sleep(0.05)
        if ack == "0":
            return deadline
        if len(ack) == 1 and ack.isdigit():
            raise MeterRejected(command, ack)
        raise MeterError(tr("Obegripligt svar från mätaren: {reply}", reply=repr(ack[:20])))

    def _retry(self, action, attempts: int = 4):
        """IR-länken kan störas: gör om läsningen vid trasiga svar."""
        for attempt in range(attempts):
            try:
                return action()
            except MeterRejected:
                raise
            except MeterError:
                if attempt == attempts - 1:
                    raise
                time.sleep(0.1)  # låt resten av ett trasigt svar passera

    def ask(self, command: str) -> str:
        return self._line(self._send(command))

    def ask_binary(self, command: str, minimum) -> bytes:
        """Binärt svar: #0<data><CR>.

        Datan kan själv innehålla CR, så minimum(data) talar om hur många byte
        som säkert hör till svaret (None = vet inte än).
        """
        deadline = self._send(command)
        self._wait(deadline, lambda: True if len(self._buffer) >= 2 else None)
        if self._buffer[:2] != b"#0":
            raise MeterError(tr("{command}: väntade mig binär data", command=command))
        del self._buffer[:2]

        def find():
            size = minimum(self._buffer)
            if size is None:
                return None
            end = self._buffer.find(b"\r", size)
            return None if end < 0 else end

        end = self._wait(deadline, find)
        return bytes(self._buffer[:end])

    # -- kommandon

    def identify(self) -> tuple[str, str, str]:
        """(modell, programversion, serienummer)"""
        def action():
            fields = split_fields(self.ask("ID"))
            if len(fields) < 3 or not fields[0].upper().startswith("FLUKE"):
                raise MeterError(tr("Enheten på porten verkar inte vara en Fluke 287/289"))
            return fields[0], fields[1], fields[2]

        return self._retry(action, 3)

    def display(self) -> Display:
        return self._retry(lambda: parse_qdda(self.ask("QDDA")), 2)

    def maps(self) -> Maps:
        if self._maps is None:
            self._maps = Maps({
                name: self._retry(lambda n=name: Maps.parse(split_fields(self.ask(f"qemap {n}"))))
                for name in MAP_NAMES
            })
        return self._maps

    def memory_counts(self) -> dict[str, int]:
        def action():
            try:
                counts = [int(x) for x in split_fields(self.ask("qsls"))[:4]]
                return dict(zip((RECORDING, MINMAX, PEAK, MEASUREMENT), counts, strict=True))
            except ValueError:
                raise MeterError(tr("Kunde inte tolka minnets innehåll")) from None

        return self._retry(action)

    def memory_item(self, kind: str, index: int) -> MemoryItem:
        command, count_at, header, _, _ = LAYOUT[kind]
        maps = self.maps()

        def minimum(b):
            return header + _u16(b, count_at) * READING_SIZE if len(b) >= header else None

        return self._retry(lambda: parse_item(
            kind, index, self.ask_binary(f"{command} {index}", minimum), maps))

    def sample(self, item: MemoryItem, number: int) -> Sample:
        maps = self.maps()
        return self._retry(lambda: parse_sample(self.ask_binary(
            f"qsrr {item.reading_index},{number}", lambda b: SAMPLE_SIZE), maps))
