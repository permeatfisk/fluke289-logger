#!/usr/bin/env bash
# Starts Fluke 289 Logger. The first run downloads what is needed (about 100 MB).
# Startar Fluke 289-logger. Första gången hämtas det som behövs.
# Med --setup hämtas det som behövs utan att programmet startas.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
. linux/common.sh

command -v python3 >/dev/null \
    || fail "Python saknas. Kör:  sudo apt install python3 python3-venv" \
            "Python is missing. Run:  sudo apt install python3 python3-venv"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' \
    || fail "Programmet behöver Python 3.10 eller nyare. Du har $(python3 --version)." \
            "The program needs Python 3.10 or newer. You have $(python3 --version)."

# Tilläggen kan saknas trots märkfilen, t.ex. om datorn har fått en ny version av Python
ready() {
    cmp -s requirements.txt .venv/klar && .venv/bin/python -c '
import sys
from importlib.util import find_spec
sys.exit(not all(map(find_spec, ("PySide6", "pyqtgraph", "serial"))))' 2>/dev/null
}

if ! ready; then
    say "Hämtar det som behövs (cirka 100 MB). Det tar några minuter ..." \
        "Downloading what is needed (about 100 MB). This takes a few minutes ..."
    rm -rf .venv
    python3 -m venv .venv || {
        rm -rf .venv
        fail "Kör detta och försök igen:  sudo apt install python3-venv" \
             "Run this and try again:  sudo apt install python3-venv"
    }
    .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt \
        || fail "Hämtningen misslyckades. Är datorn ansluten till internet?" \
                "The download failed. Is the computer connected to the internet?"
    cp requirements.txt .venv/klar
fi
[ "$1" = "--setup" ] && exit 0

packages="libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-keysyms1 libxcb-xkb1"
.venv/bin/python -m fluke289 \
    || fail "Programmet avslutades med ett fel (se texten ovan).
Står det något om \"xcb\", kör:  sudo apt install $packages" \
            "The program ended with an error (see the text above).
If it mentions \"xcb\", run:  sudo apt install $packages"
