#!/usr/bin/env bash
# Starts Fluke 289 Logger. The first run downloads what is needed (about 100 MB).
# Startar Fluke 289-logger. Första gången hämtas det som behövs.
cd "$(dirname "$(readlink -f "$0")")" || exit 1

# say "svenska" "English": visar texten på datorns språk
say() {
    case "${LC_ALL:-${LC_MESSAGES:-$LANG}}" in
        sv*) echo "$1" ;;
        *) echo "$2" ;;
    esac
}

fail() {
    echo
    say "$1" "$2"
    echo
    read -r -p "$(say "Tryck Enter för att stänga." "Press Enter to close.")"
    exit 1
}

command -v python3 >/dev/null \
    || fail "Python saknas. Kör:  sudo apt install python3 python3-venv" \
            "Python is missing. Run:  sudo apt install python3 python3-venv"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' \
    || fail "Programmet behöver Python 3.10 eller nyare. Du har $(python3 --version)." \
            "The program needs Python 3.10 or newer. You have $(python3 --version)."

if ! cmp -s requirements.txt .venv/klar; then
    say "Första starten: hämtar det som behövs. Det tar några minuter ..." \
        "First run: downloading what is needed. This takes a few minutes ..."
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

packages="libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-keysyms1 libxcb-xkb1"
.venv/bin/python -m fluke289 \
    || fail "Programmet avslutades med ett fel (se texten ovan).
Står det något om \"xcb\", kör:  sudo apt install $packages" \
            "The program ended with an error (see the text above).
If it mentions \"xcb\", run:  sudo apt install $packages"
