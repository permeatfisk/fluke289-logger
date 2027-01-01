#!/usr/bin/env bash
# Installs Fluke 289 Logger in your home folder and adds it to the start menu.
# No administrator password is needed. Run again to update.
#
# Installerar Fluke 289-logger i din hemkatalog och lägger in det i startmenyn.
# Kräver inget administratörslösenord. Kör igen för att uppdatera.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
. linux/common.sh

[ "$(id -u)" -ne 0 ] \
    || fail "Kör utan sudo. Programmet installeras bara för dig." \
            "Run without sudo. The program is installed for you only."

say "Installerar i $APP_DIR" "Installing in $APP_DIR"
new=yes
[ -e "$APP_DIR" ] && new=no

# Filerna kopieras, så att den nedladdade mappen kan tas bort efteråt
if ! [ "$PWD" -ef "$APP_DIR" ]; then
    mkdir -p "$APP_DIR" \
        && cp -r fluke289 linux docs diagnos.py requirements.txt LICENSE THIRD-PARTY-NOTICES.md README.md README.sv.md \
                 start-linux.sh install-linux.sh uninstall-linux.sh "$APP_DIR/" \
        || fail "Kunde inte kopiera filerna." "Could not copy the files."
fi

bash "$APP_DIR/start-linux.sh" --setup </dev/null || {
    [ "$new" = yes ] && rm -rf "$APP_DIR"  # lämna inget halvfärdigt
    fail "Installationen avbröts, se texten ovan." "The installation was stopped, see the text above."
}

# Tecken som har särskild betydelse i menyfilen
value="${APP_DIR//\\/\\\\}"
command="${APP_DIR//\\/\\\\\\\\}"
command="${command//\"/\\\\\"}"
command="${command//\`/\\\\\`}"
command="${command//\$/\\\\\$}"
command="${command//%/%%}"

mkdir -p "$(dirname "$MENU_FILE")" "$(dirname "$ICON_FILE")" \
    && cp fluke289/icon.svg "$ICON_FILE" \
    && cat > "$MENU_FILE" <<END || fail "Kunde inte skapa menyposten." "Could not create the menu entry."
[Desktop Entry]
Type=Application
Name=Fluke 289 Logger
Name[sv]=Fluke 289-logger
Comment=Show and log readings from a Fluke 287/289 multimeter
Comment[sv]=Visa och logga mätvärden från en Fluke 287/289
Exec="$command/.venv/bin/python" -m fluke289
Path=$value
Icon=$APP_ID
Terminal=false
Categories=Utility;Electronics;
Keywords=multimeter;logger;DMM;
Keywords[sv]=multimeter;mätare;logga;mätvärden;
StartupWMClass=$APP_ID
END
touch "$DATA_HOME/icons/hicolor"  # så att menyn upptäcker ikonen
command -v update-desktop-database >/dev/null && update-desktop-database -q "$(dirname "$MENU_FILE")"

echo
say "Klart! Sök efter \"Fluke\" i startmenyn. Den nedladdade mappen behövs inte längre." \
    "Done! Search for \"Fluke\" in the start menu. The downloaded folder is no longer needed."

# Saker som kräver administratörslösenord gör användaren själv
if command -v ldconfig >/dev/null && ! ldconfig -p | grep -q libxcb-cursor; then
    echo
    say "Ett tillägg saknas. Kör:  sudo apt install libxcb-cursor0" \
        "One package is missing. Run:  sudo apt install libxcb-cursor0"
fi
for group in dialout uucp; do
    if getent group "$group" >/dev/null; then
        if ! id -nG "$(id -un)" | tr ' ' '\n' | grep -qx "$group"; then
            echo
            say "För att få använda IR-kabeln: kör kommandot nedan och starta sedan om datorn.
    sudo usermod -aG $group \$USER" \
                "To be allowed to use the IR cable: run the command below, then restart the computer.
    sudo usermod -aG $group \$USER"
        fi
        break
    fi
done

echo
say "Avinstallera med:  bash \"$APP_DIR/uninstall-linux.sh\"" \
    "Uninstall with:  bash \"$APP_DIR/uninstall-linux.sh\""
wait_for_enter
