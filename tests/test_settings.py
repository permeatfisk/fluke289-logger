"""Kontrollerar att programmet minns inställningar och kan ansluta av sig självt.

Fönstret är osynligt och inställningarna sparas i en tillfällig mapp, inte bland dina egna.
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from fluke289 import gui  # noqa: E402
from fluke289.protocol import Fluke28x  # noqa: E402
from fluke289.simulator import SimulatedPort  # noqa: E402

PORT = "/dev/ttyLATSAS"


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, folder.name)
        self.settings = QSettings(gui.APP, gui.APP)
        self.assertTrue(self.settings.fileName().startswith(folder.name))
        # Rör aldrig en riktig port, även om mätaren är inkopplad
        self.ports = [SimpleNamespace(device=PORT, vid=0x0403, hwid="USB", description="IR-kabel")]
        self.open = mock.Mock(side_effect=lambda name: Fluke28x(SimulatedPort()))
        for patch in (mock.patch.object(gui.list_ports, "comports", lambda: self.ports),
                      mock.patch("fluke289.worker.Fluke28x.open", self.open)):
            patch.start()
            self.addCleanup(patch.stop)

    def window(self, seconds: float = 0.0, until=lambda w: False):
        w = gui.Window()
        self.addCleanup(w.close)
        w.show()
        self.spin(seconds, lambda: until(w))
        return w

    def spin(self, seconds, until):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not until():
            self.app.processEvents()
            time.sleep(0.005)

    def test_icon(self):
        self.assertFalse(gui.QIcon(str(gui.ICON)).pixmap(48, 48).isNull())

    def test_chart_scale_after_new_unit(self):
        """19,6 °C ska inte visas som 1,96e+07 efter en mätning i mikrovolt."""
        plot = gui.Plot()
        self.addCleanup(plot.close)
        plot.show()
        axis = plot.view.getAxis("left")
        for unit, value, scale in (("V AC", 5e-5, 1e6), ("°C", 19.6, 1), ("Ω", 5e6, 1e-6), ("%", 50, 1),
                                   ("°F", 67, 1), ("V DC", 5e-3, 1e3)):
            plot.set_data([], [])
            plot.set_unit("X", unit)
            plot.set_data([0, 1, 2], [value, value * 1.01, value * 0.99])
            plot.view.enableAutoRange()
            self.app.processEvents()
            self.app.processEvents()
            self.assertAlmostEqual(axis.autoSIPrefixScale, scale, msg=unit)

    def test_defaults(self):
        w = self.window(0.2)
        self.assertEqual((w.live.interval.currentData(), w.live.window_box.currentData()), (1.0, 600))
        self.assertFalse(w.is_connected)
        self.open.assert_not_called()

    def test_choices_are_remembered(self):
        w = self.window()
        w.live.interval.setCurrentIndex(w.live.interval.findData(0.2))
        w.live.window_box.setCurrentIndex(w.live.window_box.findData(0))
        w.resize(900, 700)
        w.close()
        w = self.window()
        self.assertEqual((w.live.interval.currentData(), w.live.window_box.currentData()), (0.2, 0))
        self.assertEqual(w.height(), 700)  # bredden begränsas av testets låtsasskärm, 800 punkter

    def log(self, w, seconds, rows):
        """Logga i demoläget tills det stoppar av sig självt (eller i högst 4 s)."""
        self.stopped = []
        self.assertFalse(w.live.table.isVisible())
        w.worker.log_stopped.connect(lambda *result: self.stopped.append(result))
        w.want_open.emit(gui.DEMO)
        self.spin(5, lambda: w.is_connected)
        path = str(Path(self.folder) / "logg.csv")
        w.want_log.emit(path, "sv", 0.2, seconds, rows)
        self.spin(4, lambda: self.stopped and not w.is_logging)
        self.assertFalse(w.is_logging)
        self.assertTrue(w.live.table.isVisible())
        lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(self.stopped, [(path, len(lines) - 1, True)])
        return len(lines) - 1

    def test_stops_after_rows(self):
        self.assertEqual(self.log(self.window(), 0.0, 4), 4)

    def test_stops_after_time(self):
        self.assertEqual(self.log(self.window(), 1.0, 0), 5)  # 1 s, en rad var 0,2 s

    def test_stop_limits(self):
        w = self.window()
        for name, limits in (("manual", (0, 0)), ("minutes", (420, 0)), ("hours", (25200, 0)), ("rows", (0, 7))):
            w.live.stop_mode.setCurrentIndex(w.live.stop_mode.findData(name))
            w.live.stop_count.setValue(7)
            self.assertEqual(w.live.stop_limits(), limits)
            self.assertEqual(w.live.stop_count.isVisible(), name != "manual")
        w.close()
        self.assertEqual(self.window().live.stop_limits(), (0, 7))  # valet är ihågkommet

    def test_saves_without_asking(self):
        logs = Path(self.folder) / "Mina & loggar"
        logs.mkdir()
        w = self.window()
        w.ask_file = mock.Mock(return_value=None)
        with mock.patch.object(gui.QFileDialog, "getExistingDirectory", return_value="") as dialog:
            w.auto_save.trigger()  # användaren ångrar sig i mappdialogen
            self.assertFalse(w.auto_save.isChecked())
            dialog.return_value = str(logs)
            w.auto_save.trigger()
        with mock.patch.object(gui.QInputDialog, "getText", return_value=("bil/batteri", True)):
            w.name_item.trigger()
        w.close()

        w = self.window()  # allt ska vara ihågkommet
        w.ask_file = mock.Mock(return_value=None)
        first, style = w.log_target()
        self.assertRegex(first, r"/Mina & loggar/bil_batteri_\d{4}-\d\d-\d\d_\d{6}\.csv$")
        self.assertEqual(style, gui.SWEDISH)
        with mock.patch.object(gui, "datetime") as clock:  # samma sekund två gånger
            clock.now.return_value = gui.EPOCH
            old = Path(w.log_target()[0])
            old.write_text("gammal logg")
            self.assertEqual(Path(w.log_target()[0]).name, old.stem + "_2.csv")
        w.ask_file.assert_not_called()

        old.unlink()
        logs.rmdir()  # t.ex. en urdragen USB-sticka: varna och fråga
        with mock.patch.object(gui.QMessageBox, "warning") as warning:
            self.assertIsNone(w.log_target())
        warning.assert_called_once()
        w.ask_file.assert_called_once()

    def test_alarm(self):
        w = self.window()
        w.live.alarm.sound = mock.Mock()
        self.assertFalse(w.live.alarm.isVisible())  # dolt från början
        w.alarm_shown.trigger()
        self.assertTrue(w.live.alarm.isVisible())
        w.live.alarm.high.setText("1")  # låtsasmätaren visar cirka 5 V
        w.live.alarm.enabled.setChecked(True)
        w.want_open.emit(gui.DEMO)
        self.spin(3, lambda: w.live.alarm.active)
        self.assertTrue(w.live.alarm.active)
        self.assertIn("color", w.live.value.styleSheet())
        w.live.alarm.sound.play.assert_called_once()
        w.live.lost("Inget svar")
        self.assertEqual((w.live.alarm.active, w.live.value.styleSheet()), (False, ""))
        w.alarm_sound.trigger()
        w.close()
        w = self.window()
        self.assertEqual((w.live.alarm.high.text(), w.live.alarm.enabled.isChecked(), w.live.alarm.sound_on),
                         ("1", False, False))
        self.assertTrue(w.live.alarm.isVisible())
        w.live.alarm.enabled.setChecked(True)
        w.alarm_shown.trigger()  # dölj: då stängs larmet av
        self.assertFalse(w.live.alarm.isVisible() or w.live.alarm.enabled.isChecked())

    def test_average(self):
        w = self.window()
        live = w.live
        self.assertTrue(live.reset.isVisible())
        display = Fluke28x(SimulatedPort()).display()

        def show(value, seconds):
            """Ett mätvärde vid en påhittad tid, sekunder efter 1970."""
            display.primary.raw_value = value
            with mock.patch.object(gui, "datetime") as clock:
                clock.now.return_value = gui.EPOCH + gui.timedelta(seconds=seconds)
                live.show_display(display)
                live._draw()

        def average():
            return live.stats["Medel"].text(), live.stats_note.text()

        live.window_box.setCurrentIndex(live.window_box.findData(60))
        for value, seconds in ((2.0, 0), (4.0, 100), (6.0, 130)):
            show(value, seconds)
        self.assertEqual(average(), ("4,000 V DC", "sedan 00:00:00"))
        w.change_stats_mode("chart")  # senaste minuten: bara 4 och 6
        self.assertEqual(average(), ("5,000 V DC", "Följer diagram"))
        self.assertEqual(live.stats["Min"].text(), "4,000 V DC")
        self.assertFalse(live.reset.isVisible())
        live.window_box.setCurrentIndex(live.window_box.findData(0))  # Allt
        self.assertEqual(average()[0], "4,000 V DC")
        show(8.0, 140)
        self.assertEqual(average()[0], "5,000 V DC")
        w.change_stats_mode("manual")  # räknades vidare i bakgrunden
        self.assertEqual(average()[0], "5,000 V DC")
        live.reset.click()
        self.assertEqual(average(), ("–", ""))
        w.change_stats_mode("chart")
        w.close()
        self.assertEqual(self.window().live.stats_note.text(), "Följer diagram")  # ihågkommet

    def test_asks_by_default(self):
        w = self.window()
        w.ask_file = mock.Mock(return_value=None)
        w.log_target()
        self.assertRegex(w.ask_file.call_args[0][0], r"^fluke_.*\.csv$")

    def test_unknown_values_give_defaults(self):
        self.settings.setValue("interval", 0.37)
        self.settings.setValue("chart_window", 12345)
        w = self.window()
        self.assertEqual((w.live.interval.currentData(), w.live.window_box.currentData()), (1.0, 600))

    def test_connects_to_last_port(self):
        self.settings.setValue("autoconnect", True)
        self.settings.setValue("port", PORT)
        w = self.window(5, lambda w: w.is_connected)
        self.assertTrue(w.is_connected)
        self.open.assert_called_once_with(PORT)

    def test_does_not_connect_to_another_port(self):
        self.settings.setValue("autoconnect", True)
        for last in ("/dev/ttyBORTA", gui.DEMO, ""):
            with self.subTest(last):
                self.settings.setValue("port", last)
                self.assertFalse(self.window(0.2).is_connected)
        self.open.assert_not_called()


if __name__ == "__main__":
    unittest.main()
