#!/bin/sh
# Offline check for either a checkout or an unpacked release.
set -eu
cd "$(dirname "$0")/.."
if [ "$#" -gt 1 ] || { [ "$#" = 1 ] && [ "$1" != "--require-linux" ]; }; then
  echo 'Usage: sh tools/verify.sh [--require-linux]' >&2
  exit 2
fi
if [ "$#" = 1 ]; then
  PATH=/usr/bin:/bin
  export PATH
fi
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PYTHONUTF8=1
python3 -BS dispatch.py --version
if [ -f REVISION ]; then
  printf 'Source revision '
  cat REVISION
fi
python3 -BS tools/accept.py "$@"
python3 -BS -m unittest discover -v
