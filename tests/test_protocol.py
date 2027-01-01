"""Kör med:  python -m unittest discover -s tests

QRSI/QSRR är äkta svar från en Fluke 289, hämtade ur testerna i dmm_util
(github.com/fvaleur/dmm_util, MIT, (c) 2011 Fredrik Valeur).
"""

import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fluke289 import protocol as p  # noqa: E402
from fluke289.simulator import SimulatedPort  # noqa: E402

QRSI = bytes.fromhex("""
06 00 00 00 26 F9 D2 41 00 00 D4 30 26 F9 D2 41 00 B0 CB 33 00 20 8C 40 00 00 00 00 E1 7A A4 3F
7B 14 AE 47 07 00 00 00 02 00 00 00 01 00 00 00 01 00 02 00 00 00 14 40 00 00 00 00 00 00 01 00
00 00 00 00 00 00 00 00 20 00 00 00 01 00 02 00 D7 12 A2 3F 51 FC 18 73 02 00 00 00 04 00 05 00
02 00 00 00 26 F9 D2 41 00 B0 CB 33 42 61 74 74 65 72 79 20 31""")
QSRR = bytes.fromhex("""
26 F9 D2 41 00 00 D4 30 26 F9 D2 41 00 B0 CB 33 08 00 CE 88 A2 3F 7F FB 3A 70 02 00 00 00 04 00
05 00 02 00 00 00 26 F9 D2 41 00 10 01 31 07 00 4E D1 A1 3F A9 35 CD 3B 02 00 00 00 04 00 05 00
02 00 00 00 26 F9 D2 41 00 60 14 31 09 00 55 B0 10 40 1C 7C 61 32 02 00 00 00 04 00 05 00 02 00
00 00 26 F9 D2 41 00 00 D4 30 76 00 00 00 02 00 F2 1F A2 3F 72 8A 8E E4 02 00 00 00 04 00 05 00
02 00 00 00 26 F9 D2 41 00 00 D4 30 00 00 01 00 00 00""")
MAPS = p.Maps({
    "primfunction": {1: "V_AC"}, "unit": {2: "VAC"}, "state": {2: "NORMAL"}, "attribute": {0: "NONE"},
    "readingid": {2: "PRIMARY", 7: "MINIMUM", 8: "MAXIMUM", 9: "AVERAGE"},
    "recordtype": {0: "INPUT", 1: "INTERVAL"}, "isstableflag": {0: "UNSTABLE", 1: "STABLE"},
})

# De två exemplen i Flukes dokument
QDDA_1 = ("MV_AC,NONE,AUTO,VAC,50,-3,OFF,0.000,0,2,"
          "LIVE,0.005029,VAC,-3,3,5,NORMAL,NONE,1197308998.282,"
          "PRIMARY,0.005029,VAC,-3,3,5,NORMAL,NONE,1197308998.282")
QDDA_2 = ("MV_AC,PEAK_MIN_MAX,AUTO,VAC,50,-3,OFF,1197309132.612,1,MIN_MAX_AVG,5,"
          "LIVE,0.00515,VAC,-3,2,5,NORMAL,NONE,1197309141.806,"
          "PRIMARY,0.00515,VAC,-3,2,5,NORMAL,NONE,1197309141.806,"
          "MINIMUM,-0.0211,V,-3,2,5,NORMAL,NONE,1197309133.616,"
          "MAXIMUM,0.03055,V,-3,2,5,NORMAL,NONE,1197309133.366,"
          "AVERAGE,0.00529,VAC,-3,2,5,NORMAL,NONE,1197309141.806")


class FakePort:
    """Ger färdiga svar i småbitar, ett svar per kommando."""

    def __init__(self, *replies, chunk=7):
        self.replies, self.chunk, self.sent, self.data = list(replies), chunk, [], b""

    in_waiting = property(lambda self: min(len(self.data), self.chunk))

    def write(self, data):
        self.sent.append(data)
        self.data = self.replies.pop(0) if self.replies else b""

    def read(self, size):
        out, self.data = self.data[:size], self.data[size:]
        return out

    def reset_input_buffer(self):
        self.data = b""


class ParserTest(unittest.TestCase):
    def test_qdda_examples_from_fluke(self):
        d = p.parse_qdda(QDDA_1)
        self.assertEqual(d.primary.text, "5.029 mV AC")
        self.assertEqual(d.primary.time, datetime(2007, 12, 10, 17, 49, 58, 282000))
        self.assertEqual(d.range_text, "50 mV AC")
        d = p.parse_qdda(QDDA_2)
        self.assertEqual(d.modes, ["MIN_MAX_AVG"])
        self.assertEqual(d.readings["MINIMUM"].text, "-21.10 mV")

    def test_function_names(self):
        for code, text in (("TEMPERATURE", "Temperatur"), ("MV_AC", "mV AC"), ("UA_DC", "µA DC"),
                           ("V_AC_PLUS_DC", "V AC+DC"), ("V_AC_LOZ", "V AC LoZ"), ("#99", "#99")):
            self.assertEqual(p.function_text(code), text)

    def test_overload_has_no_value(self):
        r = p.parse_qdda(QDDA_1.replace("0.005029", "+9.99999999E+37").replace("NORMAL", "OL")).primary
        self.assertIsNone(r.value)
        self.assertEqual(r.number_text, "OL")

    def test_garbled_reply(self):
        for bad in ("", "V_DC", QDDA_1[:-40], QDDA_1.replace("0.005029", "0.0#5")):
            with self.assertRaises(p.MeterError):
                p.parse_qdda(bad)

    def test_real_recording(self):
        item = p.parse_item(p.RECORDING, 0, QRSI, MAPS)
        self.assertEqual((item.name, item.function, item.sample_interval), ("Battery 1", "V_AC", 900))
        self.assertEqual((item.reading_index, item.sample_count), (7, 2))
        self.assertEqual(item.start, datetime(2010, 5, 7, 22, 48, 35, 312500))
        self.assertAlmostEqual(item.readings[0].value, 0.0353)

    def test_real_sample(self):
        s = p.parse_sample(QSRR, MAPS)
        self.assertAlmostEqual(s.primary.value, 0.0354)
        self.assertAlmostEqual(s.minimum.value, 0.0348)
        self.assertAlmostEqual(s.maximum.value, 0.0362)
        self.assertAlmostEqual(s.average, 4.1722 / 118)
        self.assertEqual(s.value_count, 118)
        self.assertAlmostEqual(s.duration, 11.87, places=2)  # sluttid minus starttid
        self.assertEqual(s.type_text, "Händelse, stabil")

    def test_cable_before_other_usb_devices(self):
        def port(device, vid):
            return SimpleNamespace(device=device, vid=vid)

        ports = [port("/dev/ttyS0", None), port("/dev/ttyACM0", 0x07FD), port("/dev/ttyUSB0", 0x0403)]
        self.assertEqual([x.device for x in sorted(ports, key=p.port_order)],
                         ["/dev/ttyUSB0", "/dev/ttyACM0", "/dev/ttyS0"])

    def test_quoted_fields(self):
        self.assertEqual(p.split_fields("'it''s, me',\"a,b\",x"), ["it's, me", "a,b", "x"])


class ConnectionTest(unittest.TestCase):
    def meter(self, *replies):
        port = FakePort(*replies)
        return p.Fluke28x(port, timeout=0.05), port

    def test_cr_inside_binary_data(self):
        payload = bytearray(QSRR)
        payload[3] = payload[50] = payload[145] = 0x0D
        meter, _ = self.meter(b"0\r#0" + payload + b"\r")
        self.assertEqual(meter.ask_binary("qsrr 7,0", lambda b: 146), bytes(payload))

    def test_retries_after_broken_reply(self):
        meter, port = self.meter(b"0\r#0" + QRSI[:40], b"0\r#0" + QRSI + b"\r")
        meter._maps = MAPS
        self.assertEqual(meter.memory_item(p.RECORDING, 0).name, "Battery 1")
        self.assertEqual(port.sent, [b"qrsi 0\r"] * 2)

    def test_busy_then_ok(self):
        meter, _ = self.meter(b"8\r", b"0\r4,3,1,9\r")
        self.assertEqual(meter.memory_counts()[p.MEASUREMENT], 9)

    def test_error_code_and_silence(self):
        meter, _ = self.meter(b"5\r")
        with self.assertRaises(p.MeterRejected):
            meter.display()
        with self.assertRaises(p.MeterTimeout):
            meter.display()


class SimulatorTest(unittest.TestCase):
    def test_everything(self):
        meter = p.Fluke28x(SimulatedPort())
        self.assertEqual(meter.identify()[0], "FLUKE 289")
        self.assertIsNotNone(meter.display().primary.value)
        names = [meter.memory_item(kind, i).name
                 for kind, n in meter.memory_counts().items() for i in range(n)]
        self.assertEqual(names, ["Batteritest", "Frys", "Bilbatteri", "Uttag kök", "Rumstemp"])
        s = meter.sample(meter.memory_item(p.RECORDING, 0), 0)
        self.assertAlmostEqual(s.average, 4.15)


if __name__ == "__main__":
    unittest.main()
