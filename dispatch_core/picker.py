"""Choose one local folder without taking a path or command from the browser."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path


_PROMPT = "Choose a trusted Git project for Dispatch"
_APPLE = f"""
try
    return POSIX path of (choose folder with prompt "{_PROMPT}")
on error number -128
    return ""
end try
"""
# Tk needs its own main thread, independent of the dashboard request thread.
_TK = f"""
from tkinter import Tk, filedialog

root = Tk()
root.withdraw()
try:
    print(filedialog.askdirectory(parent=root, title="{_PROMPT}", mustexist=True) or "")
finally:
    root.destroy()
"""
_UNAVAILABLE = "No folder picker is available. Use a desktop session or connect the project from a terminal."
_FAILED = "Could not choose a folder. Try again or connect the project from a terminal."


def _dialog():
    """Return a fixed command and the exit code used for an empty selection."""
    if sys.platform == "darwin" and shutil.which("/usr/bin/osascript"):
        return ["/usr/bin/osascript", "-e", _APPLE], 0
    if sys.platform != "linux" or not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    # Never resolve a picker from a checkout or its additions to PATH.
    zenity = shutil.which("zenity", path="/usr/bin:/bin")
    if zenity:
        return [zenity, "--file-selection", "--directory", "--title", _PROMPT], 1
    kdialog = shutil.which("kdialog", path="/usr/bin:/bin")
    if kdialog:
        return [kdialog, "--title", _PROMPT, "--getexistingdirectory"], 1
    if (os.environ.get("DISPLAY") and sys.executable and os.path.isabs(sys.executable)
            and find_spec("tkinter") and find_spec("_tkinter")):
        return [sys.executable, "-IBS", "-X", "utf8", "-c", _TK], 0
    return None


def availability() -> bool:
    """Check prerequisites without starting a GUI or probing the display."""
    return _dialog() is not None


def choose() -> Path | None:
    """Return the chosen absolute path, or None if the user cancelled."""
    dialog = _dialog()
    if dialog is None:
        raise ValueError(_UNAVAILABLE)
    command, cancel = dialog
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        path = result.stdout.decode("utf-8").removesuffix("\n")
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ValueError(_FAILED) from None
    # A Linux tool can also exit 1 with diagnostics when the display is unusable.
    if result.returncode == cancel and not path and (cancel == 0 or not result.stderr):
        return None
    if result.returncode or not path.isprintable() or not Path(path).is_absolute():
        raise ValueError(_FAILED)
    return Path(path)
