# Fluke 289 Logger

[Svenska](README.sv.md)

![The program in demo mode](docs/screenshot-en.png)

Reads a Fluke 287/289 multimeter through the IR cable: shows the reading live, logs to a file
on the computer and downloads what is saved in the meter's memory. Everything is saved as CSV
tables that open in LibreOffice Calc or Excel.

The program only asks the meter questions. It never changes or deletes anything in it.

Tested with a Fluke 289 (V1.41) on Linux Mint. The Fluke 287 and Windows have not been tested
yet. This project is not affiliated with Fluke Corporation.

## Getting started on Linux (Ubuntu, Debian, Mint)

1. Download **Source code (zip)** from the [latest release](https://github.com/permeatfisk/fluke289-logger/releases/latest),
   unpack it and open the folder.
2. Right-click in the folder, choose **Open in Terminal** and install the Python extras:

   ```bash
   sudo apt install python3-venv libxcb-cursor0
   ```

3. Give yourself permission to use the serial port (only needed once):

   ```bash
   sudo usermod -aG dialout $USER
   ```

   **Then restart the computer**, otherwise the change has no effect.

4. Install the program:

   ```bash
   bash install-linux.sh
   ```

This downloads about 100 MB and takes a few minutes. Then search for **Fluke** in the start menu.
The program is installed for you only, in `~/.local/share/fluke289-logger`, and the downloaded
folder can be deleted.

**Update:** download the new version and run `install-linux.sh` again. Your settings are kept.
Do the same if the program stops starting after a system upgrade.

**Uninstall:** your logs are kept, and you are asked whether to keep your settings.

```bash
bash ~/.local/share/fluke289-logger/uninstall-linux.sh
```

**Just want to try it?** Skip step 4 and run `bash start-linux.sh`. Nothing is added to the start
menu, and everything stays in the downloaded folder.

## Getting started on Windows

1. Install Python from <https://www.python.org/downloads/>.
2. Download **Source code (zip)** from the [latest release](https://github.com/permeatfisk/fluke289-logger/releases/latest),
   unpack it and double-click `start-windows.bat`.

If no port shows up, the USB chip in the IR cable needs a driver (from the cable manufacturer).

## Using the program

Just want a look? Choose the port **Demo** and click **Connect**.

**With the meter:** attach the IR adapter to the back, switch the meter on, choose the port
(often `/dev/ttyUSB0` on Linux, `COM3` or similar on Windows) and click **Connect**.

**Log to the computer:** choose how often to save a value (0.2 s to 1 h) and click **Start
logging**. Every row is written to the file at once. If the meter stops replying for a while,
the rows get the status "No reply", and logging carries on by itself when contact is back.

Under **Stop** you choose whether logging runs until you stop it (**Manually**) or ends by
itself after a number of minutes, hours or rows.

**Alarm:** show it with **Settings → Alarm → Show alarm**. Enter a limit under **Below** or
**Above** (or both) and tick **Alarm on**. When the reading is outside, it turns red and the
computer beeps every three seconds. Limits can be written as `11.5`, `5 mV` or `4.7 k`. Test or
mute the sound under **Settings → Alarm**. If the meter starts measuring something else, such
as ohms instead of volts, the alarm turns off. The alarm is silent if contact with the meter is
lost, so do not rely on it for anything dangerous.

**Download the meter's logs:** on the **Meter memory** tab, click **Read list**, select an item
and click **Download selected** or **Save selected as CSV**. **Save all to folder** takes
everything at once.

**Min, max and average** count from the latest reset; the time is shown below Average. With
**Settings → Display → Average → Follow chart** they cover the time chosen at **Chart** instead.

**Theme and language:** **Settings → Display**. The theme changes at once, the language the next
time the program starts. The language also sets the column headings in the CSV files.

**Connect by itself:** tick **Settings → Connect automatically at startup** to connect to the
port you used last. The program always remembers the logging interval, stop choice, chart time
and window size.

**Skip choosing a file every time:** tick **Settings → Logging → Save logs without asking** and
choose a folder. Files get names like `fluke_2026-12-29_180000.csv`. You can change the
beginning of the name in the same menu. Date and time are always added, so an old log is never
overwritten.

### Before a long log

- The meter switches itself off after 15 minutes. Turn Auto Off off in the meter's Setup menu.
- Turn off sleep mode on the computer.
- The fastest choice, 0.2 s, gives 18,000 rows an hour. Choose a longer interval if you do not
  need to see fast changes.

### Good to know

- Values in the files are in base units: 5.029 mV is saved as 0.005029 V.
- On overload (OL) the value is empty and the status shows OL.
- In recordings, one row is a period of time with min, max and average. "Event" means that the
  meter started a new row by itself because the signal changed.
- Times from the memory come from the meter's own clock.

## If something does not work

| Problem | Try |
|---|---|
| The port is missing | Plug in the USB connector, click Refresh |
| "You do not have permission" | Step 3 above, and restart the computer |
| "The meter is not responding" | Is it on? Is the adapter the right way round and all the way in? |
| The memory cannot be read | Stop any recording and leave the View Memory menu on the meter |

## For the technically curious

- `fluke289/protocol.py` – the conversation with the meter, `simulator.py` – the simulated
  meter, `worker.py` – the background thread, `gui.py`, `plot.py` and `alarm.py` – the window,
  `export.py` – CSV. `linux/common.sh` – shared by the Linux scripts. Comments in the code are in Swedish.
- New language: copy `fluke289/lang/en.json` to for example `de.json` in the same folder, change
  `name` and `decimal` and translate the text to the right of each colon. Leave words in {braces}
  unchanged. The language shows up in the menu by itself. The tests tell you if a text is missing.
- Tests: `.venv/bin/python -m unittest discover -s tests`
- Troubleshooting: `.venv/bin/python tools/diagnos.py` reads the meter and writes the report
  `tools/diagnos.txt`. The serial number is left out, but names and values from saved recordings are
  included. Look through the file before you share it.
- Live values follow Fluke's protocol description. It does not describe how to read the memory;
  that part builds on the mapping done in [dmm_util](https://github.com/fvaleur/dmm_util) by
  Fredrik Valeur and the [Python version](https://github.com/N0ury/dmm_util) by N0ury (both MIT
  license).

## License

MIT, see [LICENSE](LICENSE). Parts build on other projects, see
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
