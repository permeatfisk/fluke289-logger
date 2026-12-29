"""Bakgrundstråden: den enda del av programmet som pratar med mätaren.

Fönstret skickar önskemål hit och får svar som Qt-signaler, så att det
aldrig fryser medan vi väntar på IR-kabeln.
"""

from __future__ import annotations

import errno
import math
import sys
import threading
import time
from datetime import datetime

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot

from .export import LOG_COLUMNS, CsvFile, log_row
from .i18n import tr
from .protocol import PORT_ERRORS, RECORDING, Fluke28x, MeterError, MeterRejected, MeterTimeout
from .simulator import SimulatedPort

DEMO = "demo"
LIVE_STEP = 0.5  # sekunder mellan avläsningar
RECONNECT_STEP = 3.0


def explain(err: Exception) -> str:
    """Begripligt felmeddelande."""
    if isinstance(err, MeterTimeout):
        return tr("Mätaren svarar inte. Kontrollera att den är påslagen och att IR-adaptern "
                  "sitter ordentligt på mätarens baksida.")
    if isinstance(err, MeterError):
        return str(err)
    code = getattr(err, "errno", None)
    text = str(err)
    if code in (errno.EACCES, errno.EPERM) or "Permission" in text or "PermissionError" in text:
        if sys.platform.startswith("linux"):
            return tr("Du saknar behörighet till serieporten.\n\nÖppna en terminal, kör\n"
                      "    sudo usermod -aG dialout $USER\noch starta sedan om datorn. "
                      "(I Arch/Manjaro heter gruppen uucp i stället för dialout.)")
        return tr("Porten är upptagen. Stäng andra program som använder den, t.ex. FlukeView Forms.")
    if code in (errno.EBUSY, errno.EAGAIN):
        return tr("Porten används redan av ett annat program.")
    if code == errno.ENOENT or "FileNotFoundError" in text:
        return tr("Porten finns inte längre. Sitter USB-kontakten i?")
    return tr("Fel på serieporten: {error}", error=text)


class Worker(QObject):
    connected = Signal(tuple)  # (modell, version, serienummer)
    disconnected = Signal()
    display = Signal(object)  # Display
    contact_lost = Signal(str)
    failed = Signal(str)  # visas i en dialogruta

    log_started = Signal(str)
    logged = Signal(list, int)  # (raden, antal rader)
    log_stopped = Signal(str, int, bool)  # (filen, antal rader, True om den stoppade av sig själv)

    memory_listed = Signal(list)
    progress = Signal(str, int, int)
    downloaded = Signal(object, list)  # (MemoryItem, [Sample])
    memory_done = Signal(bool)  # True om allt gick bra

    def __init__(self):
        super().__init__()
        self.cancel = threading.Event()  # sätts från fönstret
        self._meter: Fluke28x | None = None
        self._port_name = ""
        self._timer: QTimer | None = None
        self._next = 0.0
        self._step = LIVE_STEP
        self._log: CsvFile | None = None
        self._log_interval = 1.0
        self._log_start = self._log_next = 0.0
        self._stop_seconds, self._stop_rows = 0.0, 0  # 0 = ingen gräns

    # -- anslutning

    def _open(self) -> tuple[str, str, str]:
        meter = Fluke28x(SimulatedPort()) if self._port_name == DEMO else Fluke28x.open(self._port_name)
        try:
            identity = meter.identify()
        except Exception:
            meter.close()
            raise
        self._meter = meter
        return identity

    def _drop(self) -> None:
        if self._meter:
            try:
                self._meter.close()
            except PORT_ERRORS:
                pass
        self._meter = None

    @Slot(str)
    def open(self, port_name: str) -> None:
        self._port_name = port_name
        try:
            identity = self._open()
        except (*PORT_ERRORS, MeterError, ValueError) as err:
            self.failed.emit(explain(err))
            self.disconnected.emit()
            return
        self.connected.emit(identity)
        if self._timer is None:
            self._timer = QTimer(self)
            self._timer.setSingleShot(True)
            self._timer.setTimerType(Qt.TimerType.PreciseTimer)
            self._timer.timeout.connect(self._tick)
        self._next = time.monotonic()
        self._timer.start(0)

    @Slot()
    def close(self) -> None:
        if self._timer:
            self._timer.stop()
        self.stop_log()
        self._drop()
        self.disconnected.emit()

    # -- löpande avläsning

    @Slot()
    def _tick(self) -> None:
        display = None
        step = self._step
        try:
            if self._meter is None:
                self._open()  # kabeln var urdragen: försök igen
            display = self._meter.display()
            self.display.emit(display)
        except MeterRejected as err:
            self.contact_lost.emit(str(err))
        except MeterError as err:
            self.contact_lost.emit(tr("{problem} – försöker igen …", problem=explain(err).split(". ")[0]))
        except PORT_ERRORS:
            self._drop()
            self.contact_lost.emit(tr("Tappade kontakten med porten – försöker igen …"))
            step = max(step, RECONNECT_STEP) if not self._log else step
        self._write_log(display)

        now = time.monotonic()
        self._next += step
        if self._next < now:  # vi hann inte med: hoppa över, men behåll takten
            self._next += math.ceil((now - self._next) / step) * step
        self._timer.start(max(0, round((self._next - now) * 1000)))

    # -- loggning till datorn

    @Slot(str, str, float, float, int)
    def start_log(self, path: str, style: str, interval: float,
                  stop_seconds: float, stop_rows: int) -> None:
        self.stop_log()
        try:
            self._log = CsvFile(path, style)
            self._log.header([tr(c) for c in LOG_COLUMNS])
        except OSError as err:
            self._log = None
            self.failed.emit(tr("Kunde inte skapa filen: {error}", error=err))
            return
        self._log_interval = interval
        self._stop_seconds, self._stop_rows = stop_seconds, stop_rows
        self._step = interval / math.ceil(interval / LIVE_STEP)
        self._log_start = self._log_next = self._next = time.monotonic()
        self.log_started.emit(path)
        self._timer.start(0)

    def _write_log(self, display) -> None:
        now = time.monotonic()
        if self._log is None:
            return
        if self._stop_seconds and now - self._log_start >= self._stop_seconds - 0.01:
            self.stop_log(automatic=True)
            return
        if now < self._log_next - 0.01:
            return
        row = log_row(datetime.now(), now - self._log_start, display)
        try:
            self._log.row(row)
        except OSError as err:
            self.stop_log()
            self.failed.emit(tr("Loggningen avbröts, kunde inte skriva till filen: {error}", error=err))
            return
        self.logged.emit(row, self._log.rows)
        if self._stop_rows and self._log.rows >= self._stop_rows:
            self.stop_log(automatic=True)
            return
        while self._log_next <= now + 0.01:
            self._log_next += self._log_interval

    @Slot()
    def stop_log(self, automatic: bool = False) -> None:
        if self._log is None:
            return
        log, self._log = self._log, None
        try:
            log.close()
        except OSError:
            pass
        self._step = LIVE_STEP
        self.log_stopped.emit(str(log.path), log.rows, automatic)

    # -- mätarens minne

    def _memory_job(self, job) -> None:
        ok = False
        try:
            if self._meter is None:
                self._open()
            ok = job()
        except (MeterError, *PORT_ERRORS) as err:
            if not isinstance(err, MeterError):
                self._drop()
            self.failed.emit(tr(
                "Läsningen av minnet avbröts.\n\n{problem}\n\nTips: mätaren får inte vara "
                "mitt i en inspelning eller stå i menyn Visa minne.", problem=explain(err)))
        self.memory_done.emit(ok)

    @Slot()
    def list_memory(self) -> None:
        def job():
            items = []
            counts = self._meter.memory_counts()
            total = sum(counts.values())
            for kind, count in counts.items():
                for i in range(count):
                    if self.cancel.is_set():
                        return False
                    self.progress.emit(tr("Läser innehållsförteckning"), len(items), total)
                    items.append(self._meter.memory_item(kind, i))
            self.memory_listed.emit(items)
            return True

        self._memory_job(job)

    @Slot(list)
    def download(self, items: list) -> None:
        def job():
            for item in items:
                samples = []
                if item.kind == RECORDING:
                    # Numreringen ändras om något raderats i mätaren sedan listan lästes
                    fresh = self._meter.memory_item(item.kind, item.index)
                    if (fresh.start, fresh.name, fresh.sample_count) != (
                            item.start, item.name, item.sample_count):
                        raise MeterError(tr("Minnet har ändrats. Läs in listan igen."))
                    for i in range(item.sample_count):
                        if self.cancel.is_set():
                            return False
                        samples.append(self._meter.sample(item, i))
                        if i % 10 == 0 or i == item.sample_count - 1:
                            self.progress.emit(tr("Hämtar {name}", name=item.name), i + 1, item.sample_count)
                self.downloaded.emit(item, samples)
            return True

        self._memory_job(job)
