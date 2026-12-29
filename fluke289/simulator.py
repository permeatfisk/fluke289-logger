"""En låtsasmätare, så att programmet kan provas utan Fluke och IR-kabel.

Den beter sig som en serieport och svarar med samma byte-format som mätaren.
"""

from __future__ import annotations

import math
import random
import struct
import time
from datetime import datetime

MAPS = {
    "primfunction": {0: "LIMBO", 1: "V_AC", 3: "V_DC", 25: "TEMPERATURE"},
    "unit": {0: "NONE", 1: "VDC", 2: "VAC", 4: "V", 12: "CEL"},
    "readingid": {1: "LIVE", 2: "PRIMARY", 3: "SECONDARY", 7: "MINIMUM", 8: "MAXIMUM", 9: "AVERAGE"},
    "state": {1: "INVALID", 2: "NORMAL", 5: "OL"},
    "attribute": {0: "NONE"},
    "recordtype": {0: "INPUT", 1: "INTERVAL"},
    "isstableflag": {0: "UNSTABLE", 1: "STABLE"},
}
VDC, CEL = 1, 12
PRIMARY, MINIMUM, MAXIMUM, AVERAGE = 2, 7, 8, 9


def _f64(x: float) -> bytes:
    high, low = struct.unpack(">II", struct.pack(">d", x))
    return struct.pack("<II", high, low)


def _reading(rid: int, value: float, unit: int, t: float, decimals: int = 4) -> bytes:
    return (struct.pack("<H", rid) + _f64(value)
            + struct.pack("<HhhhHH", unit, 0, decimals, 5, 2, 0) + _f64(t))


def _range(unit: int) -> bytes:
    return struct.pack("<HH", 1, unit) + _f64(5) + struct.pack("<hH", 0, 0)


class SimulatedPort:
    """Har samma metoder som serial.Serial, i den mån programmet använder dem."""

    def __init__(self):
        self._out = bytearray()
        self._t0 = time.time()
        now = datetime.now()
        # Mätarens klocka: lokal väggtid räknad som sekunder sedan 1970
        self._offset = (now - datetime(1970, 1, 1)).total_seconds() - time.time()
        t = self._clock()
        self._recordings = [
            ("Batteritest", VDC, 3, t - 90000, 60.0, 240,
             lambda i: 4.15 - 0.9 * (i / 240) ** 1.6),
            ("Frys", CEL, 25, t - 30000, 30.0, 400,
             lambda i: -18 + 2.5 * math.sin(i / 14)),
        ]

    def _clock(self) -> float:
        return time.time() + self._offset

    # -- det som serial.Serial har

    @property
    def in_waiting(self) -> int:
        return len(self._out)

    def read(self, size: int = 1) -> bytes:
        if not self._out:
            time.sleep(0.005)
        data = bytes(self._out[:size])
        del self._out[:size]
        return data

    def write(self, data: bytes) -> None:
        name, _, args = data.decode("ascii").strip().lower().partition(" ")
        handler = getattr(self, "_cmd_" + name, None)
        try:
            reply = handler(args) if handler else None
        except (IndexError, KeyError, ValueError):
            reply = None
        time.sleep(0.002)
        self._out += b"1\r" if reply is None else b"0\r" + reply + b"\r"

    def reset_input_buffer(self) -> None:
        self._out.clear()

    def close(self) -> None:
        pass

    # -- kommandon

    def _cmd_id(self, _):
        return b"FLUKE 289,V1.41,00000000"

    def _cmd_qdda(self, _):
        now = self._clock()
        age = time.time() - self._t0
        v = 5 + 0.05 * math.sin(age / 6) + random.gauss(0, 0.004)
        parts = ["V_DC,NONE,AUTO,VDC,50,0,OFF,0.000,0,2"]
        parts += [f"{rid},{v:.4f},VDC,0,3,5,NORMAL,NONE,{now:.3f}" for rid in ("LIVE", "PRIMARY")]
        return ",".join(parts).encode()

    def _cmd_qemap(self, name):
        m = MAPS[name]
        return ",".join([str(len(m))] + [f"{k},{v}" for k, v in m.items()]).encode()

    def _cmd_qsls(self, _):
        return f"{len(self._recordings)},1,0,2".encode()

    def _cmd_qrsi(self, args):
        i = int(args)
        name, unit, function, start, interval, count, curve = self._recordings[i]
        end = start + interval * count
        return (b"#0" + struct.pack("<HH", i + 1, 0) + _f64(start) + _f64(end) + _f64(interval)
                + _f64(0.04) + struct.pack("<HHHHHH", i, 0, count, 0, function, 0) + _range(unit)
                + _f64(0) + struct.pack("<HHH", 32, 0, 1)
                + _reading(PRIMARY, curve(count - 1), unit, end) + name.encode("latin-1"))

    def _cmd_qsrr(self, args):
        i, n = (int(x) for x in args.split(","))
        _, unit, _, start, interval, count, curve = self._recordings[i]
        if n >= count:
            return None
        a, v, w = start + n * interval, curve(n), abs(curve(n + 1) - curve(n)) / 2 + 0.01
        ticks = int(interval * 10)
        return (b"#0" + _f64(a) + _f64(a + interval) + _reading(MAXIMUM, v + w, unit, a + 3)
                + _reading(MINIMUM, v - w, unit, a + 5) + _reading(AVERAGE, v * ticks, unit, a)
                + struct.pack("<HH", ticks, 0) + _reading(PRIMARY, v, unit, a)
                + struct.pack("<HHH", 1, 1, 0))

    def _cmd_qmmsi(self, args):
        if int(args) != 0:
            return None
        a, b = self._recordings[0][3], self._recordings[0][3] + 600
        return (b"#0" + struct.pack("<HH", 9, 0) + _f64(a) + _f64(b) + struct.pack("<HH", 3, 0)
                + _range(VDC) + _f64(a) + struct.pack("<HHH", 16, 0, 4)
                + _reading(PRIMARY, 12.31, VDC, b, 2) + _reading(MAXIMUM, 14.42, VDC, a + 60, 2)
                + _reading(AVERAGE, 13.10, VDC, b, 2) + _reading(MINIMUM, 9.87, VDC, a + 5, 2)
                + b"Bilbatteri")

    def _cmd_qsmr(self, args):
        i = int(args)
        value, unit, function, name = [(230.4, 2, 1, "Uttag kök"), (21.5, CEL, 25, "Rumstemp")][i]
        t = self._recordings[1][3] + i * 60
        return (b"#0" + struct.pack("<HHHH", i + 1, 0, function, 0) + _range(unit) + _f64(0)
                + struct.pack("<HHH", 0, 0, 1) + _reading(PRIMARY, value, unit, t, 1)
                + name.encode("latin-1"))
