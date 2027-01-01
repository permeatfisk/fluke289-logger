"""Diagrammet: en kurva, med min–max-band och avläsning under muspekaren."""

from __future__ import annotations

import math
from datetime import datetime, timezone

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QEvent
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from .i18n import number, tr

SI_UNITS = ("V", "A", "Ω", "F", "Hz", "S", "s")


class ValueAxis(pg.AxisItem):
    def tickStrings(self, values, scale, spacing):
        return [number(s) for s in super().tickStrings(values, scale, spacing)]


class Plot(QWidget):
    """Tiderna anges som "väggtid": sekunder sedan 1970 utan tidszon, som i mätaren."""

    def __init__(self, band: bool = False):
        super().__init__()
        self._dark: bool | None = None  # None: diagrammet är inte färdigbyggt än
        self.unit = ""
        self._x = self._y = np.array([])

        axis = ValueAxis("left")
        self.view = pg.PlotWidget(axisItems={
            "bottom": pg.DateAxisItem(utcOffset=0), "left": axis})
        self.view.showGrid(x=True, y=True, alpha=0.15)
        self.view.setMenuEnabled(False)
        self._low = pg.PlotCurveItem(pen=None)
        self._high = pg.PlotCurveItem(pen=None)
        self._band = pg.FillBetweenItem(self._low, self._high)
        self._curve = pg.PlotDataItem(connect="finite")
        self._curve.setClipToView(True)
        self._curve.setDownsampling(auto=True, method="peak")  # snabbt även för långa loggar
        self._dot = pg.ScatterPlotItem(size=9)
        self._cross = pg.InfiniteLine(angle=90)
        items = [self._low, self._high, self._band] if band else []
        for item in (*items, self._curve, self._cross, self._dot):
            self.view.addItem(item, ignoreBounds=item in (self._cross, self._dot))
        self._cross.hide()
        self._dot.hide()

        self.readout = QLabel(" ")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.readout)
        self.view.scene().sigMouseMoved.connect(self._hover)
        self._set_colors()

    def _set_colors(self) -> None:
        self._dark = self.palette().color(QPalette.ColorRole.Window).lightness() < 128
        surface, ink, line = (("#1a1a19", "#c3c2b7", "#3987e5") if self._dark
                              else ("#fcfcfb", "#52514e", "#2a78d6"))
        self.view.setBackground(surface)
        for name in ("left", "bottom"):
            self.view.getAxis(name).setTextPen(ink)
            self.view.getAxis(name).setPen(QColor(128, 128, 128, 110))
        shade = QColor(line)
        shade.setAlpha(55)
        self._band.setBrush(shade)
        self._curve.setPen(pg.mkPen(line, width=2))
        self._curve.setSymbolBrush(line)
        self._dot.setBrush(line)
        self._dot.setPen(pg.mkPen(surface, width=2))
        self._cross.setPen(pg.mkPen(ink, width=1))

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and getattr(self, "_dark", None) is not None:
            if self._dark != (self.palette().color(QPalette.ColorRole.Window).lightness() < 128):
                self._set_colors()  # temat byttes medan programmet var igång

    def set_unit(self, label: str, unit: str) -> None:
        self.unit = unit
        axis = self.view.getAxis("left")
        prefix = unit.split(" ")[0] in SI_UNITS
        axis.enableAutoSIPrefix(prefix)
        axis.setLabel("" if label == unit else label, units=unit)
        if not prefix:  # annars ligger skalan från förra enheten kvar, t.ex. µV när man byter till °C
            axis.autoSIPrefixScale = 1.0
            axis.picture = None
            axis.update()

    def points(self) -> tuple[np.ndarray, np.ndarray]:
        """Punkterna som ritades senast: (tider, värden)."""
        return self._x, self._y

    def set_data(self, x, y, low=None, high=None) -> None:
        self._x, self._y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
        # En ensam punkt ger ingen linje, så visa den som en prick
        single = np.count_nonzero(np.isfinite(self._y)) == 1
        self._curve.setData(self._x, self._y, symbol="o" if single else None)
        if low is not None:
            low, high = np.asarray(low, dtype=float), np.asarray(high, dtype=float)
            ok = np.isfinite(low) & np.isfinite(high)
            self._low.setData(self._x[ok], low[ok])
            self._high.setData(self._x[ok], high[ok])

    def _hover(self, pos) -> None:
        inside = self.view.sceneBoundingRect().contains(pos) and self._x.size > 0
        self._cross.setVisible(inside)
        self._dot.setVisible(False)
        if not inside:
            self.readout.setText(" ")
            return
        x = self.view.getPlotItem().vb.mapSceneToView(pos).x()
        i = int(np.argmin(np.abs(self._x - x)))
        value = float(self._y[i])
        when = datetime.fromtimestamp(self._x[i], timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        self._cross.setPos(self._x[i])
        if math.isfinite(value):
            self._dot.setData([self._x[i]], [value])
            self._dot.setVisible(True)
            self.readout.setText(f"{when}    {number(f'{value:.6g}')} {self.unit}")
        else:
            self.readout.setText(f"{when}    {tr('inget värde')}")
