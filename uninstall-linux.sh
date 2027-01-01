#!/usr/bin/env bash
# Removes Fluke 289 Logger from the start menu and your home folder. Your logs are kept.
# Tar bort Fluke 289-logger från startmenyn och din hemkatalog. Dina loggar finns kvar.

main() {  # allt i en funktion: skriptet kan ligga i mappen som tas bort
    cd "$(dirname "$(readlink -f "$0")")" || exit 1
    . linux/common.sh

    if ! [ -e "$APP_DIR" ] && ! [ -e "$MENU_FILE" ] && ! [ -e "$ICON_FILE" ]; then
        say "Programmet är inte installerat." "The program is not installed."
        wait_for_enter
        exit 0
    fi
    if [ -e "$APP_DIR" ]; then
        [ -f "$APP_DIR/fluke289/protocol.py" ] && [ -f "$APP_DIR/linux/common.sh" ] \
            || fail "Känner inte igen innehållet i $APP_DIR. Inget togs bort." \
                    "Does not recognise the contents of $APP_DIR. Nothing was removed."
        logs="$(find "$APP_DIR" -path "$APP_DIR/.venv" -prune -o -iname '*.csv' -print)"
        [ -z "$logs" ] \
            || fail "Det ligger loggar i programmets mapp. Flytta dem först. Inget togs bort.
$logs" \
                    "There are logs in the program folder. Move them first. Nothing was removed.
$logs"
    fi

    cd / || exit 1
    rm -f "$MENU_FILE" "$ICON_FILE"
    rm -rf "$APP_DIR"
    command -v update-desktop-database >/dev/null \
        && update-desktop-database -q "$(dirname "$MENU_FILE")" 2>/dev/null
    say "Programmet är borttaget. Dina loggar finns kvar." "The program is removed. Your logs are kept."

    if [ -d "$SETTINGS_DIR" ]; then
        answer=""
        [ -t 0 ] && read -r -p "$(say "Ta bort dina inställningar också? (j/N) " \
                                      "Remove your settings too? (y/N) ")" answer
        case "$answer" in
            [jJyY]*) rm -rf "$SETTINGS_DIR"
                     say "Inställningarna är borttagna." "The settings are removed." ;;
            *) say "Inställningarna finns kvar i $SETTINGS_DIR" "The settings are kept in $SETTINGS_DIR" ;;
        esac
    fi
    wait_for_enter
    exit 0
}
main "$@"
