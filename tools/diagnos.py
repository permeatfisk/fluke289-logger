"""Kontrollerar programmet mot en riktig mätare och skriver rapporten diagnos.txt.

Skickar bara läsande kommandon. Mätarens serienummer tas inte med i rapporten.
Kör:  .venv/bin/python tools/diagnos.py               (hittar USB-porten själv)
      .venv/bin/python tools/diagnos.py /dev/ttyUSB0

Checks the program against a real meter and writes the report diagnos.txt.
Only reads from the meter. The serial number is left out of the report, but the
names and values of saved recordings are included.
"""

import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QLocale
from serial.tools import list_ports

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # programmet ligger en mapp upp

from fluke289 import i18n
from fluke289.i18n import tr
from fluke289.protocol import KIND_TEXT, PORT_ERRORS, RECORDING, Fluke28x, MeterError, port_order
from fluke289.simulator import SimulatedPort
from fluke289.worker import explain

REPORT = Path(__file__).resolve().parent / "diagnos.txt"
lines: list[str] = []
problems: list[str] = []


def say(text=""):
    print(text)
    lines.append(str(text))


def note(text):  # bara i rapporten
    lines.append(str(text))


def problem(text):
    problems.append(text)
    say("  !! " + text)


def timed(action, count):
    """Kör action count gånger, returnera tiderna i ms och antal fel."""
    times, errors = [], 0
    for i in range(count):
        t = time.perf_counter()
        try:
            action(i)
            times.append((time.perf_counter() - t) * 1000)
        except MeterError as err:
            errors += 1
            note("  " + tr("fel: {error}", error=err))
    if times:
        say("  " + tr("{count} svar: min {low}, median {median}, max {high} ms. Fel: {errors}",
                      count=len(times), low=f"{min(times):.0f}", median=f"{statistics.median(times):.0f}",
                      high=f"{max(times):.0f}", errors=errors))
    if errors:
        problem(tr("{errors} av {count} avläsningar misslyckades", errors=errors, count=count))


def check_sample(name, n, s, item):
    where = f"{name}, {tr('rad {n}', n=n)}: "
    low = s.minimum.value if s.minimum else None
    high = s.maximum.value if s.maximum else None
    if None not in (low, high, s.average):
        slack = 1e-6 * max(abs(low), abs(high), 1e-9)
        if not low - slack <= s.average <= high + slack:
            problem(where + tr("medel {average} ligger inte mellan {low} och {high}",
                               average=f"{s.average:.6g}", low=f"{low:.6g}", high=f"{high:.6g}"))
    if s.start and s.end:
        # Mätaren tar knappt 10 värden per sekund, ibland färre (t.ex. vid områdesbyte)
        if s.duration < 0 or not 8 * s.duration - 15 <= s.value_count <= 10 * s.duration + 15:
            problem(where + tr("{count} mätvärden på {seconds} s är orimligt",
                               count=s.value_count, seconds=f"{s.duration:.1f}"))
        if item.start and item.end and not (
                (s.start - item.start).total_seconds() > -2 and (item.end - s.end).total_seconds() > -2):
            problem(where + tr("tiden ligger utanför inspelningen"))
    else:
        problem(where + tr("tid saknas"))


def run(meter):
    raw = []  # råsvar från minnet, sparas för felsökning
    ask_binary = meter.ask_binary

    def recording_ask(command, minimum):
        data = ask_binary(command, minimum)
        raw.append((command, data))
        return data

    meter.ask_binary = recording_ask

    model, version, _ = meter.identify()
    say(tr("Mätare: {model}, version {version}", model=model, version=version))

    say("\n" + tr("Livevärden, {count} avläsningar:", count=40))
    timed(lambda i: meter.display(), 40)
    line = meter.ask("QDDA")
    d = meter.display()
    say("  " + tr("Nu: {value} ({function}, lägen {modes})", value=d.primary.text if d.primary else "-",
                  function=d.primary_function, modes=d.modes))
    note("  " + tr("rått: {data}", data=line))
    if d.primary and d.primary.time:
        say("  " + tr("Mätarens klocka går {seconds} s mot datorn",
                      seconds=f"{(d.primary.time - datetime.now()).total_seconds():+.0f}"))

    note("\n" + tr("Kodtabeller:"))
    for name, table in meter.maps()._maps.items():
        note(f"  {name}: {table}")

    counts = meter.memory_counts()
    say("\n" + tr("Minnet:") + " " + ", ".join(f"{tr(KIND_TEXT[k])} {n}" for k, n in counts.items()))
    for kind, count in counts.items():
        for i in range(count):
            raw.clear()
            label = f"{tr(KIND_TEXT[kind])} {i + 1}"
            try:
                item = meter.memory_item(kind, i)
            except MeterError as err:
                problem(f"{label}: {err}")
                continue
            say(f"  {label}: {item.name!r} {item.function} {item.start} – {item.end}"
                + (", " + tr("{count} rader", count=item.sample_count) if kind == RECORDING else ""))
            for r in item.readings:
                note(f"      {r.id} {r.text} [{r.state}/{r.attribute}] {r.time}")
            unknown = [x for r in item.readings for x in (r.id, r.unit, r.state) if x.startswith("#")]
            if unknown or item.function.startswith("#") or item.start is None:
                problem(f"{label}: " + tr("okända koder eller saknad tid {codes}", codes=unknown))
            for command, data in raw:
                note(f"      {command}: {data.hex(' ')}")
            if kind == RECORDING and item.sample_count:
                n = item.sample_count
                wanted = sorted({*range(min(n, 30)), *range(max(0, n - 10), n)})

                def fetch(at):
                    raw.clear()
                    s = meter.sample(item, wanted[at])
                    parts = [f"{t}={r.text if r else None}" for t, r in
                             ((tr("Värde"), s.primary), (tr("Min"), s.minimum), (tr("Max"), s.maximum))]
                    note(f"      {tr('rad {n}', n=wanted[at])}: {s.start} {s.duration:.1f} s (n={s.value_count}) "
                         f"{' '.join(parts)} {tr('Medel')}={s.average} {s.type_text}")
                    if at < 3 or at >= len(wanted) - 2:
                        note("        " + tr("rått: {data}", data=raw[-1][1].hex(" ")))
                    check_sample(label, wanted[at], s, item)

                timed(fetch, len(wanted))


def main():
    i18n.load(i18n.choose(None, QLocale.system().name()[:2]))
    name = sys.argv[1] if len(sys.argv) > 1 else next(
        (p.device for p in sorted(list_ports.comports(), key=port_order) if p.vid is not None), None)
    if name is None:
        print(tr("Hittar ingen USB-serieport. Sitter IR-kabeln i datorn?"))
        return 1
    say(tr("Diagnos {time}, port {port}", time=f"{datetime.now():%Y-%m-%d %H:%M}", port=name))
    meter = None
    try:
        meter = Fluke28x(SimulatedPort()) if name == "demo" else Fluke28x.open(name)
        run(meter)
    except (MeterError, *PORT_ERRORS) as err:
        problem(explain(err))
    finally:
        if meter:
            meter.close()
    say("\n" + (tr("RESULTAT: {count} problem, se !! ovan", count=len(problems)) if problems
                else tr("RESULTAT: inga problem hittade")))
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print("\n" + tr("Rapporten finns i {file}", file=REPORT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
