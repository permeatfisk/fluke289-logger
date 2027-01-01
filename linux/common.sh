# Gemensamt för start-, installations- och avinstallationsskripten.
# Shared by the start, install and uninstall scripts.

APP_ID="fluke289-logger"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_DIR="$DATA_HOME/$APP_ID"                                       # programmet
MENU_FILE="$DATA_HOME/applications/$APP_ID.desktop"                # posten i startmenyn
ICON_FILE="$DATA_HOME/icons/hicolor/scalable/apps/$APP_ID.svg"
SETTINGS_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/$APP_ID"           # valen i programmet

# say "svenska" "English": visar texten på datorns språk
say() {
    case "${LC_ALL:-${LC_MESSAGES:-$LANG}}" in
        sv*) echo "$1" ;;
        *) echo "$2" ;;
    esac
}

# Håller kvar terminalfönstret så att texten hinner läsas
wait_for_enter() {
    [ -t 0 ] || return 0
    echo
    read -r -p "$(say "Tryck Enter för att stänga." "Press Enter to close.")"
}

fail() {
    echo
    say "$1" "$2"
    wait_for_enter
    exit 1
}
