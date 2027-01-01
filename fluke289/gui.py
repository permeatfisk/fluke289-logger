"""Programfönstret."""

from __future__ import annotations

import re
import sys
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PySide6.QtCore import QLibraryInfo, QLocale, QSettings, QStandardPaths, Qt, QThread, QTranslator, Signal
from PySide6.QtGui import QAction, QActionGroup, QIcon, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QInputDialog,
    QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton, QSpinBox, QSplitter, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)
from serial.tools import list_ports

from . import __version__, i18n
from .alarm import AlarmBox
from .export import INTERNATIONAL, LOG_COLUMNS, SWEDISH, memory_table, save_table
from .i18n import number, tr
from .plot import Plot
from .protocol import KIND_TEXT, RECORDING, Display, MemoryItem, Reading, function_text, port_order, unit_text
from .worker import DEMO, Worker

APP = "fluke289-logger"  # namnet som inställningarna sparas under
ICON = Path(__file__).resolve().parent / "icon.svg"
EPOCH = datetime(1970, 1, 1)
FILTERS = {
    "CSV för svenskt Excel/LibreOffice (*.csv)": SWEDISH,
    "CSV internationell, decimalpunkt (*.csv)": INTERNATIONAL,
}
# Mätaren tar fram ett nytt värde ungefär var 0,1 s (uppmätt i läget mV AC)
INTERVALS = [("0.2 s", 0.2), ("0.5 s", 0.5), ("1 s", 1), ("2 s", 2), ("5 s", 5), ("10 s", 10),
             ("30 s", 30), ("1 min", 60), ("5 min", 300), ("10 min", 600), ("30 min", 1800), ("1 h", 3600)]
WINDOWS = [("Senaste minuten", 60), ("Senaste 10 min", 600), ("Senaste timmen", 3600), ("Allt", 0)]
# Vilken tid min, max och medel gäller
STATS = [("Manuell nollställning", "manual"), ("Följ diagram", "chart")]
# När loggningen ska stoppa: (text, namn, sekunder per enhet)
STOPS = [("Manuellt", "manual", 0), ("Efter antal minuter", "minutes", 60),
         ("Efter antal timmar", "hours", 3600), ("Efter antal rader", "rows", 0)]
THEMES = [("Automatiskt", "auto", Qt.ColorScheme.Unknown), ("Ljust", "light", Qt.ColorScheme.Light),
          ("Mörkt", "dark", Qt.ColorScheme.Dark)]
MAX_LOG_ROWS_SHOWN = 500
DRAW_STEP = 0.45  # minsta tid mellan omritningar: långa kurvor tar tid att rita


def set_theme(name: str) -> None:
    hints = QApplication.styleHints()
    if hasattr(hints, "setColorScheme"):  # Qt 6.8 eller nyare
        hints.setColorScheme(next((s for _, n, s in THEMES if n == name), Qt.ColorScheme.Unknown))


def wall(t: datetime) -> float:
    return (t - EPOCH).total_seconds()


def cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, float):
        return number(f"{value:.6g}")
    return str(value)


def make_table(columns: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels([tr(c) for c in columns])
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    return table


def fill_row(table: QTableWidget, row: int, values: list) -> None:
    for column, value in enumerate(values):
        cell = QTableWidgetItem(cell_text(value))
        if isinstance(value, (int, float)):
            cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        table.setItem(row, column, cell)


class LiveTab(QWidget):
    def __init__(self):
        super().__init__()
        self._key = None
        self._drawn = 0.0
        self._times: deque[float] = deque(maxlen=200_000)
        self._values: deque[float] = deque(maxlen=200_000)
        self._stats_mode = "manual"
        self._shown: Reading | None = None  # senaste värdet, ger enhet och decimaler
        self._reset_stats()

        self.value = QLabel("– – –")
        font = self.value.font()
        font.setPointSize(48)
        font.setBold(True)
        self.value.setFont(font)
        self.second = QLabel()
        font = self.second.font()
        font.setPointSize(18)
        self.second.setFont(font)
        self.info = QLabel(tr("Välj port och klicka på Anslut."))
        self.stats = {name: QLabel("–") for name in ("Min", "Max", "Medel")}
        grid = QGridLayout()
        grid.setVerticalSpacing(3)
        for row, (name, label) in enumerate(self.stats.items()):
            grid.addWidget(QLabel(tr(name)), row, 0)
            label.setMinimumWidth(130)
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(label, row, 1)
        self.stats_note = QLabel()  # vilken tid värdena gäller
        font = self.stats_note.font()
        font.setPointSizeF(font.pointSizeF() * 0.85)
        self.stats_note.setFont(font)
        grid.addWidget(self.stats_note, 3, 0, 1, 2)
        self.reset = QPushButton(tr("Nollställ"))
        self.reset.setToolTip(tr("Börja om min, max, medel och diagrammet"))
        self.reset.clicked.connect(self.clear)
        grid.setRowMinimumHeight(4, 6)
        grid.addWidget(self.reset, 5, 0, 1, 2)
        grid.setRowStretch(6, 1)

        big = QVBoxLayout()
        big.addWidget(self.value)
        big.addWidget(self.second)
        big.addWidget(self.info)
        top = QHBoxLayout()
        top.addLayout(big, 1)
        top.addLayout(grid)

        self.interval = QComboBox()
        for text, seconds in INTERVALS:
            self.interval.addItem(number(text), float(seconds))
        self.interval.setCurrentIndex(self.interval.findData(1.0))
        self.log_button = QPushButton(tr("Starta loggning …"))
        self.log_info = QLabel(tr("Loggar inte."))
        self.log_info.setWordWrap(True)
        self.stop_mode = QComboBox()
        for text, name, _ in STOPS:
            self.stop_mode.addItem(tr(text), name)
        self.stop_count = QSpinBox()
        self.stop_count.setRange(1, 1_000_000)
        self.stop_count.setValue(10)
        self.stop_count.hide()
        self.stop_mode.currentIndexChanged.connect(
            lambda: self.stop_count.setVisible(self.stop_mode.currentData() != "manual"))
        self.window_box = QComboBox()
        for text, seconds in WINDOWS:
            self.window_box.addItem(tr(text), seconds)
        self.window_box.setCurrentIndex(1)
        self.window_box.currentIndexChanged.connect(self._draw)
        log_box = QGroupBox(tr("Loggning"))
        fields = QGridLayout(log_box)  # rubrik ovanför varje fält, läget längst ner
        fields.addWidget(QLabel(tr("Intervall")), 0, 0)
        fields.addWidget(self.interval, 1, 0)
        fields.addWidget(QLabel(tr("Stoppa")), 0, 1)
        fields.addWidget(self.stop_mode, 1, 1)
        fields.addWidget(self.stop_count, 1, 2)
        fields.addWidget(self.log_button, 1, 3)
        fields.addWidget(self.log_info, 2, 0, 1, 5)
        fields.setColumnStretch(4, 1)
        chart_bar = QHBoxLayout()
        chart_bar.addStretch(1)
        chart_bar.addWidget(QLabel(tr("Diagram:")))
        chart_bar.addWidget(self.window_box)

        self.alarm = AlarmBox()
        self.alarm.enabled.toggled.connect(lambda: self._show_alarm(False))
        self.plot = Plot()
        self.plot.view.setMouseEnabled(x=False, y=False)
        self.plot.view.hideButtons()
        self.table = make_table(LOG_COLUMNS)
        self.table.setColumnWidth(0, 150)
        self.table.setColumnWidth(9, 150)
        self.table.hide()  # visas när en loggning startar, tills dess får diagrammet platsen
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.plot)
        split.addWidget(self.table)
        split.setStretchFactor(0, 1)
        split.setSizes([380, 170])
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        for box in (log_box, self.alarm):
            box.setStyleSheet("QGroupBox { font-weight: bold; }")
        boxes = QHBoxLayout()
        boxes.addWidget(log_box, 3)
        boxes.addWidget(self.alarm, 2)
        layout.addLayout(boxes)
        layout.addLayout(chart_bar)
        layout.addWidget(split, 1)

    def stop_limits(self) -> tuple[float, int]:
        """(sekunder, rader) tills loggningen ska stoppa. 0 = ingen gräns."""
        name, count = self.stop_mode.currentData(), self.stop_count.value()
        seconds = next(s for _, n, s in STOPS if n == name)
        return float(seconds * count), count if name == "rows" else 0

    def _show_alarm(self, on: bool) -> None:
        """Rött mätvärde och röd larmtext medan larmet pågår."""
        dark = self.palette().color(QPalette.ColorRole.Window).lightness() < 128
        style = f"QLabel:enabled {{ color: {'#ff6b6b' if dark else '#c62828'}; }}" if on else ""
        for label in (self.value, self.alarm.status):
            if label.styleSheet() != style:
                label.setStyleSheet(style)

    def _reset_stats(self) -> None:
        self._min = self._max = None
        self._sum, self._count = 0.0, 0
        self._since: datetime | None = None  # första värdet efter nollställningen

    def set_stats_mode(self, name: str) -> None:
        self._stats_mode = name
        self.reset.setVisible(name == "manual")
        self._show_stats()

    def _show_stats(self) -> None:
        """Min, max och medel sedan nollställningen, eller för tiden som diagrammet visar."""
        values = None
        if self._stats_mode == "chart":
            note = tr("Följer diagram")
            x, y = self.plot.points()
            seconds = self.window_box.currentData()
            if seconds and x.size:
                y = y[x >= x[-1] - seconds]
            y = y[np.isfinite(y)]
            if y.size:
                values = y.min(), y.max(), y.mean()
        else:
            note = ""
            if self._count:
                today = self._since.date() == datetime.now().date()
                note = tr("sedan {time}", time=f"{self._since:{'%H:%M:%S' if today else '%Y-%m-%d %H:%M'}}")
                values = self._min, self._max, self._sum / self._count
        self.stats_note.setText(note)
        for i, label in enumerate(self.stats.values()):  # Min, Max, Medel
            if values is None or self._shown is None:
                label.setText("–")
            else:
                r = self._shown
                shown = f"{values[i] / 10 ** r.multiplier:.{min(max(r.decimals, 0), 9)}f}"
                label.setText(f"{number(shown)} {r.display_unit}")

    def clear(self) -> None:
        self._times.clear()
        self._values.clear()
        self._reset_stats()
        self._draw()
        self._show_stats()

    def show_display(self, d: Display) -> None:
        r = d.primary
        if r is None:
            self.lost(tr("Mätaren visar inget värde just nu"))
            return
        key = (d.primary_function, r.unit)
        if key != self._key:  # vredet har vridits: börja om
            self._key = key
            self.clear()
            self.plot.set_unit(function_text(d.primary_function), unit_text(r.unit))
        self.value.setText(number(r.text))
        self.value.setEnabled(True)
        self._show_alarm(self.alarm.check(r))
        self.second.setText(number(d.secondary.text) if d.secondary else "")
        parts = [function_text(d.primary_function),
                 tr("Auto område {range}" if d.auto_range else "Manuellt område {range}", range=d.range_text)]
        parts += [m.replace("_", " ") for m in d.modes]
        if r.state != "NORMAL":
            parts.append(r.state_text)
        if d.lightning:
            parts.insert(0, "⚡ " + tr("FARLIG SPÄNNING"))
        self.info.setText("   ·   ".join(parts))

        self._times.append(wall(datetime.now()))
        self._values.append(float("nan") if r.value is None else r.value)
        if r.value is not None:
            self._min = r.value if self._min is None else min(self._min, r.value)
            self._max = r.value if self._max is None else max(self._max, r.value)
            self._sum += r.value
            self._count += 1
            self._since = self._since or datetime.now()
            self._shown = r
            if self._stats_mode == "manual":
                self._show_stats()
        if time.monotonic() - self._drawn >= DRAW_STEP:
            self._draw()

    def lost(self, message: str) -> None:
        self.value.setEnabled(False)  # gråa ut: värdet är gammalt
        self.alarm.pause()
        self._show_alarm(False)
        self.info.setText(message)
        if self._times:  # avbrott i kurvan
            self._times.append(wall(datetime.now()))
            self._values.append(float("nan"))

    def _draw(self) -> None:
        self._drawn = time.monotonic()
        self.plot.set_data(self._times, self._values)
        seconds = self.window_box.currentData()
        if seconds and self._times:
            start = max(self._times[0], self._times[-1] - seconds)
            self.plot.view.setXRange(start, max(self._times[-1], start + 10), padding=0.01)
            self.plot.view.getPlotItem().vb.setAutoVisible(y=True)
            self.plot.view.enableAutoRange(axis="y")
        else:
            self.plot.view.enableAutoRange()
        if self._stats_mode == "chart":
            self._show_stats()

    def add_log_row(self, row: list, count: int) -> None:
        self.table.insertRow(0)
        fill_row(self.table, 0, row)
        if self.table.rowCount() > MAX_LOG_ROWS_SHOWN:
            self.table.removeRow(MAX_LOG_ROWS_SHOWN)


class MemoryTab(QWidget):
    COLUMNS = ["Typ", "Namn", "Funktion", "Start", "Slut", "Rader"]

    def __init__(self):
        super().__init__()
        self.items: list[MemoryItem] = []
        self.samples: dict[int, list] = {}  # hämtade poster: plats i listan -> rader
        self.shown: int | None = None

        self.list_button = QPushButton(tr("Läs in lista"))
        self.get_button = QPushButton(tr("Hämta vald"))
        self.save_button = QPushButton(tr("Spara vald som CSV …"))
        self.all_button = QPushButton(tr("Spara alla till mapp …"))
        self.cancel_button = QPushButton(tr("Avbryt"))
        self.bar = QProgressBar()
        self.bar.setMinimumWidth(260)
        self.hint = QLabel(tr("Klicka på Läs in lista för att se vad som finns sparat i mätaren."))
        row = QHBoxLayout()
        for w in (self.list_button, self.get_button, self.save_button, self.all_button):
            row.addWidget(w)
        row.addWidget(self.hint, 1)
        row.addWidget(self.bar)
        row.addWidget(self.cancel_button)
        self.bar.hide()
        self.cancel_button.hide()

        self.list = make_table(self.COLUMNS)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        for column, width in enumerate((150, 150, 120, 150, 150, 60)):
            self.list.setColumnWidth(column, width)
        self.plot = Plot(band=True)
        self.legend = QLabel(tr("Linje = medelvärde, skuggat = min till max. Zooma med mushjulet, "
                                "dubbelklicka för att visa allt."))
        plot_box = QWidget()
        box = QVBoxLayout(plot_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.legend)
        box.addWidget(self.plot, 1)
        self.plot_box = plot_box
        self.plot.view.scene().sigMouseClicked.connect(
            lambda e: self.plot.view.enableAutoRange() if e.double() else None)
        self.table = make_table([])
        split = QSplitter(Qt.Orientation.Vertical)
        for w in (self.list, plot_box, self.table):
            split.addWidget(w)
        split.setStretchFactor(1, 1)
        split.setSizes([170, 320, 170])
        plot_box.hide()
        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(split, 1)

    def set_items(self, items: list[MemoryItem]) -> None:
        self.items, self.samples, self.shown = items, {}, None
        self.list.setRowCount(len(items))
        for i, item in enumerate(items):
            fill_row(self.list, i, [
                tr(KIND_TEXT[item.kind]), item.name, function_text(item.function), item.start, item.end,
                item.sample_count if item.kind == RECORDING else len(item.readings)])
        self.table.setRowCount(0)
        self.plot_box.hide()
        self.hint.setText(tr("{count} poster i minnet.", count=len(items)) if items else tr("Mätarens minne är tomt."))
        if items:
            self.list.selectRow(0)

    def selected(self) -> int | None:
        rows = self.list.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def table_for(self, i: int) -> tuple[list[str], list[list]]:
        return memory_table(self.items[i], self.samples.get(i, []))

    def show_item(self, i: int) -> None:
        self.shown = i
        item = self.items[i]
        header, rows = self.table_for(i)
        self.table.setUpdatesEnabled(False)
        self.table.setColumnCount(len(header))
        self.table.setHorizontalHeaderLabels(header)
        self.table.setRowCount(len(rows))
        for n, values in enumerate(rows):
            fill_row(self.table, n, values)
        self.table.resizeColumnsToContents()
        self.table.setUpdatesEnabled(True)

        points = [s for s in self.samples.get(i, []) if s.start]
        self.plot_box.setVisible(bool(points))
        if points:
            nan = float("nan")

            def number(r):
                return nan if r is None or r.value is None else r.value

            unit = next((unit_text(r.unit) for s in points
                         for r in (s.primary, s.maximum) if r), "")
            self.plot.set_unit(function_text(item.function), unit)
            self.plot.set_data([wall(s.start) for s in points],
                               [nan if s.average is None else s.average for s in points],
                               [number(s.minimum) for s in points], [number(s.maximum) for s in points])
            self.plot.view.enableAutoRange()


class Window(QMainWindow):
    # Önskemål till bakgrundstråden
    want_open = Signal(str)
    want_close = Signal()
    want_shutdown = Signal()
    want_log = Signal(str, str, float, float, int)
    want_log_stop = Signal()
    want_list = Signal()
    want_download = Signal(list)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Fluke 289-logger {__version__}")
        self.resize(1100, 780)
        self.settings = QSettings(APP, APP)
        self.is_connected = self.is_logging = self.is_busy = False
        self._stop_text = ""  # visas efter antalet rader medan loggningen pågår
        self._save_to: tuple[Path, str] | None = None  # mapp vid "Spara alla"
        self._save_after: tuple[str, str] | None = None  # fil vid "Spara vald"

        self.port = QComboBox()
        self.port.setMinimumWidth(360)
        self.refresh = QPushButton(tr("Uppdatera"))
        self.connect_button = QPushButton(tr("Anslut"))
        self.status = QLabel(tr("Inte ansluten"))
        bar = QHBoxLayout()
        bar.addWidget(QLabel(tr("Port:")))
        for w in (self.port, self.refresh, self.connect_button):
            bar.addWidget(w)
        bar.addWidget(self.status, 1)
        self.live, self.memory = LiveTab(), MemoryTab()
        self.tabs = QTabWidget()
        self.tabs.addTab(self.live, tr("Livevärden och loggning"))
        self.tabs.addTab(self.memory, tr("Mätarens minne"))
        center = QWidget()
        layout = QVBoxLayout(center)
        layout.addLayout(bar)
        layout.addWidget(self.tabs, 1)
        self.setCentralWidget(center)
        self._build_menu()
        self._restore_choices()

        self.thread_ = QThread(self)
        self.worker = Worker()
        self.worker.moveToThread(self.thread_)
        w = self.worker
        self.want_open.connect(w.open)
        self.want_close.connect(w.close)
        self.want_shutdown.connect(w.close, Qt.ConnectionType.BlockingQueuedConnection)
        self.want_log.connect(w.start_log)
        self.want_log_stop.connect(w.stop_log)
        self.want_list.connect(w.list_memory)
        self.want_download.connect(w.download)
        w.connected.connect(self.on_connected)
        w.disconnected.connect(self.on_disconnected)
        w.display.connect(self.live.show_display)
        w.contact_lost.connect(self.live.lost)
        w.failed.connect(self.on_failed)
        w.log_started.connect(self.on_log_started)
        w.logged.connect(self.on_logged)
        w.log_stopped.connect(self.on_log_stopped)
        w.memory_listed.connect(self.memory.set_items)
        w.progress.connect(self.on_progress)
        w.downloaded.connect(self.on_downloaded)
        w.memory_done.connect(self.on_memory_done)
        self.thread_.start()

        self.refresh.clicked.connect(self.find_ports)
        self.connect_button.clicked.connect(self.toggle_connection)
        self.live.log_button.clicked.connect(self.toggle_log)
        m = self.memory
        m.list_button.clicked.connect(self.list_memory)
        m.get_button.clicked.connect(self.get_selected)
        m.list.doubleClicked.connect(self.get_selected)
        m.save_button.clicked.connect(self.save_selected)
        m.all_button.clicked.connect(self.save_all)
        m.cancel_button.clicked.connect(w.cancel.set)
        m.list.itemSelectionChanged.connect(self.on_selection)
        self.find_ports()
        self.update_buttons()
        last = self.settings.value("port", "")
        if self.autoconnect.isChecked() and last != DEMO and last == self.port.currentData():
            self.toggle_connection()

    # -- inställningar

    def _build_menu(self) -> None:
        menu = self.menuBar().addMenu(tr("Inställningar"))
        view = menu.addMenu(tr("Visning"))
        themes = [(tr(text), name) for text, name, _ in THEMES]
        self._add_choices(view.addMenu(tr("Tema")), themes,
                          self.settings.value("theme", "auto"), self.change_theme)
        self.language = i18n.choose(self.settings.value("language"), QLocale.system().name()[:2])
        self._add_choices(view.addMenu(tr("Språk (Language)")),
                          [(name, code) for code, name in i18n.languages().items()],
                          self.language, self.change_language)

        average = view.addMenu(tr("Medelvärde"))
        wanted = self.settings.value("stats_mode", "manual", type=str)
        mode = wanted if wanted in [name for _, name in STATS] else "manual"
        self._add_choices(average, [(tr(text), name) for text, name in STATS], mode, self.change_stats_mode)
        self.live.set_stats_mode(mode)

        logs = menu.addMenu(tr("Loggning"))
        self.auto_save = QAction(tr("Spara loggar utan att fråga"), logs, checkable=True)
        self.auto_save.setChecked(self.settings.value("auto_save", False, type=bool))
        self.auto_save.triggered.connect(self.change_auto_save)
        self.folder_item = QAction(logs)
        self.folder_item.triggered.connect(self.choose_log_folder)
        self.name_item = QAction(logs)
        self.name_item.triggered.connect(self.choose_log_name)
        logs.addActions([self.auto_save, self.folder_item, self.name_item])
        self._show_log_place()

        alarms = menu.addMenu(tr("Larm"))
        self.alarm_shown = QAction(tr("Visa larm"), alarms, checkable=True)
        self.alarm_shown.setChecked(self.settings.value("alarm_shown", False, type=bool))
        self.live.alarm.setVisible(self.alarm_shown.isChecked())
        self.alarm_shown.toggled.connect(self.change_alarm_shown)
        self.alarm_sound = QAction(tr("Ljud vid larm"), alarms, checkable=True)
        self.alarm_sound.setChecked(self.settings.value("alarm_sound", True, type=bool))
        self.live.alarm.sound_on = self.alarm_sound.isChecked()
        self.alarm_sound.toggled.connect(self.change_alarm_sound)
        try_sound = QAction(tr("Prova ljudet"), alarms)
        try_sound.triggered.connect(lambda: self.live.alarm.sound.play())
        alarms.addActions([self.alarm_shown, self.alarm_sound, try_sound])

        menu.addSeparator()
        self.autoconnect = QAction(tr("Anslut automatiskt vid start"), menu, checkable=True)
        self.autoconnect.setChecked(self.settings.value("autoconnect", False, type=bool))
        self.autoconnect.toggled.connect(lambda on: self.settings.setValue("autoconnect", on))
        menu.addAction(self.autoconnect)

    def change_alarm_shown(self, on: bool) -> None:
        self.settings.setValue("alarm_shown", on)
        if not on:
            self.live.alarm.enabled.setChecked(False)  # ett dolt larm ska inte låta
        self.live.alarm.setVisible(on)

    def change_alarm_sound(self, on: bool) -> None:
        self.settings.setValue("alarm_sound", on)
        self.live.alarm.sound_on = on

    def _show_log_place(self) -> None:
        folder = self.settings.value("log_folder", "", type=str)
        shown = self.fontMetrics().elidedText(folder, Qt.TextElideMode.ElideMiddle, 350)
        self.folder_item.setText(tr("Mapp för loggar: {folder} …", folder=shown or tr("inte vald")).replace("&", "&&"))
        self.name_item.setText(tr("Filnamn: {name}_datum_tid.csv …", name=self._log_name()))

    def change_auto_save(self, on: bool) -> None:
        if on and not self.settings.value("log_folder", "", type=str) and not self.choose_log_folder():
            self.auto_save.setChecked(False)  # ingen mapp vald: fortsätt fråga
            on = False
        self.settings.setValue("auto_save", on)

    def choose_log_folder(self) -> bool:
        now = self.settings.value("log_folder", "", type=str) or self._folder()
        folder = QFileDialog.getExistingDirectory(self, tr("Välj mapp för loggar"), now)
        if folder:
            self.settings.setValue("log_folder", folder)
            self._show_log_place()
        return bool(folder)

    def choose_log_name(self) -> None:
        name, ok = QInputDialog.getText(
            self, tr("Filnamn för loggar"),
            tr("Början på filnamnet. Datum och tid läggs till automatiskt."), text=self._log_name())
        if ok:
            self.settings.setValue("log_name", name)
            self._show_log_place()

    def _log_name(self) -> str:
        """Början på loggfilernas namn, utan tecken som inte får finnas i filnamn."""
        name = re.sub(r"[^\w\- ]", "_", self.settings.value("log_name", "", type=str)).strip()
        return name[:100] or "fluke"

    def _restore_choices(self) -> None:
        """Ta fram förra gångens val och spara dem när de ändras."""
        for box, key, kind in ((self.live.interval, "interval", float),
                               (self.live.window_box, "chart_window", int),
                               (self.live.stop_mode, "stop_mode", str)):
            at = box.findData(self.settings.value(key, box.currentData(), type=kind))
            if at >= 0:
                box.setCurrentIndex(at)
            box.currentIndexChanged.connect(
                lambda _, box=box, key=key: self.settings.setValue(key, box.currentData()))
        count = self.live.stop_count
        count.setValue(self.settings.value("stop_count", count.value(), type=int))
        count.valueChanged.connect(lambda n: self.settings.setValue("stop_count", n))
        # Gränserna sparas, men larmet är alltid avstängt när programmet startar
        for edit, key in ((self.live.alarm.low, "alarm_low"), (self.live.alarm.high, "alarm_high")):
            edit.setText(self.settings.value(key, "", type=str))
            edit.textChanged.connect(lambda text, key=key: self.settings.setValue(key, text))
        geometry = self.settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)

    def _add_choices(self, menu, choices: list[tuple[str, str]], current: str, action) -> None:
        group = QActionGroup(menu)  # bara ett val i taget kan vara ikryssat
        for text, value in choices:
            item = QAction(text, group, checkable=True, checked=value == current)
            item.triggered.connect(lambda _=False, v=value: action(v))
            menu.addAction(item)

    def change_theme(self, name: str) -> None:
        self.settings.setValue("theme", name)
        set_theme(name)

    def change_stats_mode(self, name: str) -> None:
        self.settings.setValue("stats_mode", name)
        self.live.set_stats_mode(name)

    def change_language(self, code: str) -> None:
        self.settings.setValue("language", code)
        if code != self.language:
            QMessageBox.information(self, tr("Språk (Language)"),
                                    tr("Språket byts nästa gång du startar programmet."))

    # -- anslutning

    def find_ports(self) -> None:
        wanted = self.port.currentData() or self.settings.value("port", "")
        self.port.clear()
        # Troliga IR-kablar först, sedan andra USB-portar; gamla inbyggda ttyS-portar utan hårdvara döljs
        for p in sorted(list_ports.comports(), key=port_order):
            if p.vid is None and p.hwid == "n/a":
                continue
            text = p.device if p.device in (p.description or "") else f"{p.device} – {p.description}"
            self.port.addItem(p.description if p.device in (p.description or "") else text, p.device)
        self.port.addItem(tr("Demo – låtsasmätare (ingen Fluke behövs)"), DEMO)
        # Förval: senast använda, men aldrig demo framför en riktig port
        at = self.port.findData(wanted)
        self.port.setCurrentIndex(at if at >= 0 and wanted != DEMO else 0)

    def toggle_connection(self) -> None:
        if self.is_connected:
            if self.is_logging and not self.confirm(tr("Loggning pågår. Vill du avsluta den och koppla från?")):
                return
            self.worker.cancel.set()
            self.want_close.emit()
            return
        self.status.setText(tr("Ansluter …"))
        self.connect_button.setEnabled(False)
        self.want_open.emit(self.port.currentData())

    def on_connected(self, identity: tuple) -> None:
        self.is_connected = True
        self.settings.setValue("port", self.port.currentData())
        demo = "DEMO – " if self.port.currentData() == DEMO else ""
        self.status.setText(demo + tr("{model}, version {version}, serienr {serial}", model=identity[0],
                                      version=identity[1], serial=identity[2]))
        self.memory.set_items([])
        self.memory.hint.setText(tr("Klicka på Läs in lista för att se vad som finns sparat i mätaren."))
        self.update_buttons()

    def on_disconnected(self) -> None:
        self.is_connected = self.is_busy = False
        self.status.setText(tr("Inte ansluten"))
        self.live.lost(tr("Inte ansluten."))
        self.update_buttons()

    def on_failed(self, message: str) -> None:
        self._save_to = self._save_after = None
        QMessageBox.warning(self, tr("Det gick inte"), message)

    def confirm(self, question: str) -> bool:
        return QMessageBox.question(self, tr("Säker?"), question) == QMessageBox.StandardButton.Yes

    def update_buttons(self) -> None:
        idle = self.is_connected and not self.is_busy
        self.port.setEnabled(not self.is_connected)
        self.refresh.setEnabled(not self.is_connected)
        self.connect_button.setEnabled(True)
        self.connect_button.setText(tr("Koppla från") if self.is_connected else tr("Anslut"))
        self.live.log_button.setEnabled(idle)
        self.live.log_button.setText(tr("Stoppa loggning") if self.is_logging else tr("Starta loggning …"))
        for box in (self.live.interval, self.live.stop_mode, self.live.stop_count):
            box.setEnabled(not self.is_logging)
        m = self.memory
        free = idle and not self.is_logging  # annars blir det hål i loggen
        m.list_button.setEnabled(free)
        i = m.selected()
        m.get_button.setEnabled(free and i is not None)
        m.save_button.setEnabled(i is not None and not self.is_busy and (free or i in m.samples))
        m.all_button.setEnabled(free and bool(m.items))
        m.list.setEnabled(not self.is_busy)
        m.bar.setVisible(self.is_busy)
        m.cancel_button.setVisible(self.is_busy)
        tip = tr("Stoppa loggningen först") if self.is_logging else ""
        for b in (m.list_button, m.get_button, m.all_button):
            b.setToolTip(tip)

    # -- loggning

    def _folder(self) -> str:
        documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        folder = self.settings.value("folder", documents)
        return folder if Path(folder).is_dir() else str(Path.home())

    def _style(self) -> str:
        """Senast använda CSV-format, annars det som passar språket."""
        return self.settings.value("style", SWEDISH if i18n.decimal_comma() else INTERNATIONAL)

    def ask_file(self, suggestion: str) -> tuple[str, str] | None:
        filters = {tr(text): style for text, style in FILTERS.items()}
        style = self._style()
        chosen = next((k for k, v in filters.items() if v == style), "")
        path, used = QFileDialog.getSaveFileName(
            self, tr("Spara som"), str(Path(self._folder()) / suggestion), ";;".join(filters), chosen)
        if not path:
            return None
        if not path.lower().endswith(".csv"):
            path += ".csv"
            if Path(path).exists() and not self.confirm(tr("{name} finns redan. Skriva över?", name=Path(path).name)):
                return None
        style = filters.get(used, style)
        self.settings.setValue("folder", str(Path(path).parent))
        self.settings.setValue("style", style)
        return path, style

    def log_target(self) -> tuple[str, str] | None:
        """(fil, CSV-format) för en ny logg. Frågar bara om det behövs."""
        name = f"{self._log_name()}_{datetime.now():%Y-%m-%d_%H%M%S}"
        if not self.auto_save.isChecked():
            return self.ask_file(name + ".csv")
        folder = self.settings.value("log_folder", "", type=str)
        if not folder or not Path(folder).is_dir():
            QMessageBox.warning(self, tr("Det gick inte"), tr(
                "Mappen för loggar finns inte:\n{folder}\n\nVälj själv var den här loggen ska sparas.",
                folder=folder))
            return self.ask_file(name + ".csv")
        path, n = Path(folder) / f"{name}.csv", 2
        while path.exists():  # skriv aldrig över en gammal logg
            path, n = Path(folder) / f"{name}_{n}.csv", n + 1
        return str(path), self._style()

    def toggle_log(self) -> None:
        if self.is_logging:
            self.want_log_stop.emit()
            return
        target = self.log_target()
        if target and self.is_connected:
            self.want_log.emit(*target, self.live.interval.currentData(), *self.live.stop_limits())

    def on_log_started(self, path: str) -> None:
        self.is_logging = True
        self.live.table.setRowCount(0)
        self.live.table.show()
        seconds, rows = self.live.stop_limits()
        self._stop_text = ""
        if seconds:
            end = datetime.now() + timedelta(seconds=seconds)
            today = end.date() == datetime.now().date()
            self._stop_text = ", " + tr("stoppar {time}", time=f"{end:%H:%M}" if today else f"{end:%Y-%m-%d %H:%M}")
        elif rows:
            self._stop_text = ", " + tr("stoppar vid {rows}", rows=rows)
        self.live.log_info.setText("● " + tr("Loggar till {name}", name=Path(path).name) + self._stop_text)
        self.live.log_info.setToolTip(path)
        self.update_buttons()

    def on_logged(self, row: list, count: int) -> None:
        self.live.add_log_row(row, count)
        name = Path(self.live.log_info.toolTip()).name
        self.live.log_info.setText("● " + tr("Loggar till {name} – {count} rader", name=name, count=count)
                                   + self._stop_text)

    def on_log_stopped(self, path: str, count: int, automatic: bool) -> None:
        self.is_logging = False
        self.live.log_info.setText(
            tr("Stoppade automatiskt: {count} rader sparade i {name}" if automatic
               else "Klart: {count} rader sparade i {name}", count=count, name=Path(path).name))
        self.live.log_info.setToolTip(path)
        self.update_buttons()

    # -- minnet

    def _start_job(self) -> None:
        self.is_busy = True
        self.worker.cancel.clear()
        self.memory.bar.setRange(0, 0)
        self.live.lost(tr("Pausad medan mätarens minne läses …"))
        self.update_buttons()

    def list_memory(self) -> None:
        self._start_job()
        self.want_list.emit()

    def get_selected(self) -> None:
        i = self.memory.selected()
        if i is None or not self.memory.get_button.isEnabled():
            return
        if i in self.memory.samples:
            self.memory.show_item(i)
            return
        self._start_job()
        self.want_download.emit([self.memory.items[i]])

    def on_selection(self) -> None:
        i = self.memory.selected()
        if i is not None and i in self.memory.samples:
            self.memory.show_item(i)
        elif i is not None:  # visa inte en annan posts data under den valda raden
            self.memory.table.setRowCount(0)
            self.memory.plot_box.hide()
        self.update_buttons()

    def suggested_name(self, item: MemoryItem) -> str:
        start = f"_{item.start:%Y-%m-%d_%H%M}" if item.start else ""
        name = re.sub(r"[^\w\- ]", "_", item.name).strip()
        return f"{tr(KIND_TEXT[item.kind]).replace('/', '-')}_{item.index + 1:03d}_{name}{start}.csv"

    def write(self, i: int, path: str | Path, style: str) -> bool:
        try:
            save_table(path, style, *self.memory.table_for(i))
            return True
        except OSError as err:
            self.worker.cancel.set()
            self.on_failed(tr("Kunde inte spara filen: {error}", error=err))
            return False

    def save_selected(self) -> None:
        i = self.memory.selected()
        if i is None:
            return
        target = self.ask_file(self.suggested_name(self.memory.items[i]))
        if not target:
            return
        if i in self.memory.samples:
            if self.write(i, *target):
                self.memory.hint.setText(tr("Sparade {name}", name=Path(target[0]).name))
        else:  # hämta först, spara sedan
            self._save_after = target
            self._start_job()
            self.want_download.emit([self.memory.items[i]])

    def save_all(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("Välj mapp för alla poster"), self._folder())
        if not folder:
            return
        self.settings.setValue("folder", folder)
        # Egen undermapp, så att inget som redan finns skrivs över
        target = Path(folder) / f"{tr('Fluke-minne')}_{datetime.now():%Y-%m-%d_%H%M%S}"
        try:
            target.mkdir()
        except OSError as err:
            self.on_failed(tr("Kunde inte skapa mappen: {error}", error=err))
            return
        self._save_to = (target, self._style())
        missing = []
        for i, item in enumerate(self.memory.items):
            if i not in self.memory.samples:
                missing.append(item)
            elif not self.write(i, target / self.suggested_name(item), self._save_to[1]):
                return
        self._start_job()
        self.want_download.emit(missing)

    def on_progress(self, text: str, done: int, total: int) -> None:
        self.memory.hint.setText(text)
        self.memory.bar.setRange(0, total)
        self.memory.bar.setValue(done)

    def on_downloaded(self, item: MemoryItem, samples: list) -> None:
        i = next((n for n, x in enumerate(self.memory.items) if x is item), None)
        if i is None:
            return
        self.memory.samples[i] = samples
        if i == self.memory.selected():
            self.memory.show_item(i)
        if self._save_to:
            folder, style = self._save_to
            self.write(i, folder / self.suggested_name(item), style)
        elif self._save_after:
            self.write(i, *self._save_after)

    def on_memory_done(self, ok: bool) -> None:
        self.is_busy = False
        if ok and self._save_to:
            self.memory.hint.setText(tr("Alla poster sparade i {folder}", folder=self._save_to[0]))
        elif ok and self._save_after:
            self.memory.hint.setText(tr("Sparade {name}", name=Path(self._save_after[0]).name))
        elif not ok:
            self.memory.hint.setText(tr("Avbrutet."))
        elif self.memory.samples:
            self.memory.hint.setText(tr("Klart."))
        self._save_to = self._save_after = None
        self.update_buttons()

    def closeEvent(self, event) -> None:
        if self.is_logging and not self.confirm(tr("Loggning pågår. Vill du avsluta den och stänga programmet?")):
            event.ignore()
            return
        self.settings.setValue("geometry", self.saveGeometry())
        self.worker.cancel.set()
        self.want_shutdown.emit()  # väntar tills loggfil och port är stängda
        self.thread_.quit()
        self.thread_.wait()
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setDesktopFileName(APP)  # kopplar fönstret till posten i startmenyn
    app.setWindowIcon(QIcon(str(ICON)))
    app.setStyle("Fusion")
    settings = QSettings(APP, APP)
    language = i18n.choose(settings.value("language"), QLocale.system().name()[:2])
    i18n.load(language)
    qt_texts = QTranslator(app)  # Ja, Nej, Avbryt och annat som Qt självt skriver
    if qt_texts.load(f"qtbase_{language}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(qt_texts)
    set_theme(settings.value("theme", "auto"))
    window = Window()
    window.show()
    return app.exec()
