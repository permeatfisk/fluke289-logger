"""Kontrollerar larmet. Inget ljud spelas upp."""

import os
import sys
import unittest
import wave
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from fluke289 import alarm  # noqa: E402
from fluke289.protocol import Reading  # noqa: E402


def reading(value, unit="VDC", state="NORMAL"):
    return Reading("PRIMARY", value, unit, 0, 2, 5, state, "NONE", None)


class LimitTest(unittest.TestCase):
    def test_limits(self):
        for text, value in (("11,5", 11.5), ("11.5", 11.5), ("-3", -3), ("−3", -3), ("5 mV", 0.005),
                            ("4,7k", 4700), ("2 MΩ", 2e6), ("100 µA", 1e-4), ("25 °C", 25), ("0", 0),
                            ("50 Hz", 50), (",5", 0.5), ("3 F", 3)):
            self.assertAlmostEqual(alarm.parse_limit(text), value, places=12, msg=text)
        self.assertIsNone(alarm.parse_limit("  "))

    def test_nonsense(self):
        for text in ("abc", "1,2,3", "1 000", "nan", "inf", "5 x", "-", ","):
            with self.assertRaises(ValueError, msg=text):
                alarm.parse_limit(text)


class AlarmTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.bar = alarm.AlarmBox()
        self.bar.sound = mock.Mock()

    def arm(self, low="", high=""):
        self.bar.low.setText(low)
        self.bar.high.setText(high)
        self.bar.enabled.setChecked(True)

    def test_under_and_over(self):
        self.arm("11,5", "14,4")
        values = (12, 11.5, 11.49, 11.4, 12, 14.4, 14.41)
        self.assertEqual([self.bar.check(reading(v)) for v in values],
                         [False, False, True, True, False, False, True])
        self.assertIn("över 14,4", self.bar.status.text())
        self.bar.check(reading(12))
        self.assertIn("Larmat 2 gånger", self.bar.status.text())
        self.assertIn("14,41 V DC", self.bar.status.text())

    def test_overload(self):
        self.arm(high="100")
        self.assertTrue(self.bar.check(reading(9.9e37, state="OL")))
        self.assertFalse(self.bar.check(reading(9.9e37, state="OL_MINUS")))
        self.assertFalse(self.bar.check(reading(200, state="INVALID")))

    def test_sound_is_spaced_out(self):
        self.arm(high="1")
        with mock.patch.object(alarm.time, "monotonic") as clock:
            for t in (100, 100.2, 102.9, 103.1, 104):
                clock.return_value = t
                self.bar.check(reading(2))
        self.assertEqual(self.bar.sound.play.call_count, 2)
        self.bar.sound_on = False
        self.bar.enabled.setChecked(False)
        self.arm(high="1")
        self.assertTrue(self.bar.check(reading(2)))
        self.assertEqual(self.bar.sound.play.call_count, 2)

    def test_bad_limits_turn_it_off(self):
        for low, high in (("", ""), ("abc", ""), ("5", "4"), ("5", "5")):
            self.arm(low, high)
            self.assertFalse(self.bar.enabled.isChecked())
            self.assertTrue(self.bar.status.text())
            self.assertFalse(self.bar.check(reading(100)))

    def test_new_unit_turns_it_off(self):
        self.arm(high="10")
        self.assertFalse(self.bar.check(reading(5)))
        self.assertFalse(self.bar.check(reading(500, unit="OHM")))
        self.assertFalse(self.bar.enabled.isChecked())
        self.assertIn("stängdes av", self.bar.status.text())

    def test_sound_file(self):
        sound = alarm.Sound()
        with mock.patch.object(alarm.subprocess, "Popen") as popen, \
                mock.patch.object(alarm.shutil, "which", lambda name: name), \
                mock.patch.object(alarm.sys, "platform", "linux"):
            popen.return_value.poll.return_value = None
            sound.play()
            sound.play()  # spelas redan
        self.addCleanup(sound._folder.cleanup)
        popen.assert_called_once()
        with wave.open(popen.call_args[0][0][1]) as f:
            self.assertAlmostEqual(f.getnframes() / f.getframerate(), 0.4, places=2)


if __name__ == "__main__":
    unittest.main()
