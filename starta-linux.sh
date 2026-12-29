#!/usr/bin/env bash
# Samma sak som start-linux.sh, med svenskt namn.
exec bash "$(dirname "$(readlink -f "$0")")/start-linux.sh"
