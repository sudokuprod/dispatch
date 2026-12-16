"""Seed a disposable local repository. No agent, service, network or global Git setup."""

from pathlib import Path
import shlex
import sys

from .source import git
from .workspace import recipe

FIXTURES = Path(__file__).resolve().parents[1] / "example"
TASKS = (
    ("high-tide", "Next high tide", "waiting",
     "Should the peak time follow the station’s time zone or the viewer’s?"),
    ("tidal-range", "Daily tidal range", "ready",
     "Compare the high and low markers with the range shown above the chart."),
)


def commands():
    python = shlex.quote(sys.executable)
    return recipe(python + " -I -S -m http.server {port} --bind 127.0.0.1 --directory public",
                  python + " -I -S " + shlex.quote(str(FIXTURES / "check.py")), "/")


def validate(workspace, data):
    if (not data["demo"] or not data.get("complete") or data["commands"] != commands()
            or data["repo"] != str((workspace.path / "Tidepool").resolve())
            or set(data["tasks"]) != {task[0] for task in TASKS}):
        raise ValueError("Incomplete or incompatible demo. Choose a new --state directory.")


def prepare(workspace):
    if workspace.path.exists():
        validate(workspace, workspace.read())
        return
    workspace.path.mkdir(mode=0o700, parents=True)
    repo = workspace.path / "Tidepool"
    (repo / "public").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "Demo")
    git(repo, "config", "user.email", "demo@example.invalid")
    template = (FIXTURES / "tide.html").read_text(encoding="utf-8")
    index = Path("public/index.html")
    (repo / index).write_text(template.replace("VARIANT", "base"), encoding="utf-8")
    git(repo, "add", "public")
    git(repo, "commit", "-qm", "Plot a day of sample tides")
    workspace.create(repo, commands(), demo=True)
    for key, title, status, note in TASKS:
        root = workspace.add(key, title)
        (root / index).write_text(template.replace("VARIANT", key), encoding="utf-8")
        git(root, "commit", "-qam", title)
        if workspace.check(key, quiet=True) != "pass":
            raise ValueError("Sample check failed. Run check for " + key + ".")
        workspace.report(key, status, note, "Demo")
    with workspace.update() as data:
        data["complete"] = True
