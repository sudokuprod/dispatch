#!/bin/sh
# Double-click on macOS, or run this launcher from a terminal.
set -eu
cd "$(dirname "$0")"
exec python3 -BS dispatch.py "$@"
