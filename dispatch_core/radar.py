"""Read bounded local package inventories and optional, explicit npm exports."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .handoffs import _open_directory, _read, _write
from .projects import Projects
from .workspace import now


_SCOPES = {"dependencies": "runtime", "devDependencies": "dev",
           "optionalDependencies": "optional", "peerDependencies": "peer"}
_LOCKS = {"package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "pnpm-lock.yaml": "pnpm",
          "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun"}
_LEVELS = ("critical", "high", "moderate", "low", "info")
_LIMIT = 512
_NAME = re.compile(r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*", re.I | re.ASCII)
_SECRET = re.compile(r"gh[pousr]_|github_pat_|sk-[a-z0-9_-]{8,}|AKIA[A-Z0-9]{12}|npm_[a-z0-9]{16}", re.I)
_VERSION = re.compile(r"\d{1,9}\.\d{1,9}\.\d{1,9}(?:[-+][0-9a-zA-Z.-]{1,36})?", re.ASCII)
_RANGE = re.compile(r"[0-9xX~^=<>*., |!-]{1,64}")
_INVALID = (ValueError, OSError, TypeError, RecursionError, OverflowError)


def _identifier(name):
    return (isinstance(name, str) and len(name) <= 150 and _NAME.fullmatch(name)
            and ".." not in name and not _SECRET.search(name))


def _version(value):
    if isinstance(value, str) and _VERSION.fullmatch(value) and not _SECRET.search(value):
        return value
    return None


def _declaration(value):
    if isinstance(value, str) and (_RANGE.fullmatch(value) or _version(value)):
        return value.strip() or None
    return None


def _file(path, limit=1024 * 1024):
    """Reject links, devices and concurrent modifications before parsing any text."""
    folder = _open_directory(path.absolute().parent, False)
    try:
        info = os.stat(path.name, dir_fd=folder, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise ValueError
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=folder)
    finally:
        os.close(folder)
    with os.fdopen(fd, "rb") as stream:
        if not os.path.samestat(info, os.fstat(fd)):
            raise ValueError
        raw = stream.read(limit + 1)
        if len(raw) != info.st_size or os.fstat(fd).st_ctime_ns != info.st_ctime_ns:
            raise ValueError
    return raw, info.st_mtime


def _object(raw):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError
        return obj

    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError
    return data


def _scalar(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _pnpm(raw):
    # A separate YAML document for the package manager can precede the project.
    documents = re.split(r"(?m)^---[ \t]*\r?$", raw.decode("utf-8-sig"), maxsplit=4)
    if len(documents) > 4:
        raise ValueError
    inventories = [items for doc in documents if (items := _importer(doc))]
    if len(inventories) != 1:
        raise ValueError
    return inventories[0]


def _importer(document):
    """Read only pnpm's block-style root importer, never another workspace."""
    section = package = None
    root = True
    base = 0
    data = {}
    for line in io.StringIO(document):
        content = line.lstrip(" ")
        if not content.strip() or content.startswith("#"):
            continue
        indent = len(line) - len(content)
        field, colon, value = content.partition(":")
        field, value = _scalar(field), _scalar(value)
        if not indent:
            if field in ("packages", "snapshots") or (base and field != "importers"):
                break
            if field == "importers":
                root, base = False, 4
                section = package = None
                data.clear()
                continue
        if base and indent == 2:
            root = field == "." and not value
            section = package = None
        if not root or not colon:
            continue
        if indent == base:
            section = field if field in _SCOPES or field == "specifiers" else None
            package = None
        elif section and indent == base + 2:
            package = field
            data.setdefault(package, {})
            if value:
                data[package]["specifier" if section == "specifiers" else "version"] = value
        elif section and package and indent == base + 4 and field in ("version", "specifier"):
            data[package][field] = value
    return {name: (_version(item.get("version", "").partition("(")[0]), item.get("specifier"))
            for name, item in data.items()}


def _npm(raw):
    lock = _object(raw)
    if lock.get("lockfileVersion") == 1:
        deps = lock.get("dependencies")
        if not isinstance(deps, dict):
            raise ValueError
        return {name: (_version(item.get("version")), None)
                for name, item in deps.items() if isinstance(item, dict)}, {}
    nodes = lock.get("packages")
    if not isinstance(nodes, dict) or lock.get("lockfileVersion") not in (2, 3):
        raise ValueError
    root = nodes.get("", {})
    if not isinstance(root, dict):
        raise ValueError
    specs = {name: spec for section in _SCOPES if isinstance(root.get(section), dict)
             for name, spec in root[section].items()}
    versions = {}
    for path, item in nodes.items():
        if isinstance(item, dict) and path.startswith("node_modules/"):
            name = path.removeprefix("node_modules/")
            if _identifier(name) and not item.get("link") and item.get("name", name) == name:
                versions[name] = (_version(item.get("version")), specs.get(name))
    return versions, nodes


def _mismatch(request, locked, spec):
    if spec is not None and request != spec:
        return True
    if _version(request):
        return request != locked
    if request.startswith(("^", "~")) and _version(request[1:]) and "-" not in request + locked:
        minimum = tuple(map(int, request[1:].partition("+")[0].split(".")))
        current = tuple(map(int, locked.partition("+")[0].split(".")))
        if request[0] == "~":
            return current < minimum or current[:2] != minimum[:2]
        prefix = 1 if minimum[0] else 2 if minimum[1] else 3
        return current < minimum or current[:prefix] != minimum[:prefix]
    return False


def _add(view, name, scope, request, locked=None, spec=None):
    if not _identifier(name):
        view["warnings"].add("Some package names were omitted.")
        return
    view["total"] += 1
    if view["total"] > _LIMIT:
        return
    request = _declaration(request)
    status = "declared"
    if not request or (view["lockfile"] and not locked):
        status = "unresolved"
    elif locked:
        status = "mismatch" if _mismatch(request, locked, spec) else "locked"
    view["packages"].append(dict(name=name, scope=scope, declared=request, locked=locked,
                                 status=status, latest=None, severity=None))


def _python(root, view):
    view.update(manager="pip", manifest="requirements.txt")
    for filename, scope in (("requirements.txt", "runtime"), ("requirements-dev.txt", "dev")):
        try:
            raw, _ = _file(root / filename)
        except FileNotFoundError:
            continue
        for line in io.StringIO(raw.decode("utf-8-sig")):
            item = line.partition("#")[0].strip()
            if not item:
                continue
            match = re.fullmatch(r"([a-zA-Z0-9._-]+)(?:\[[a-zA-Z0-9._,-]+\])?\s*([<>!=~][0-9., !=<>~]+)?", item)
            if not match:
                view["warnings"].add("Some Python requirements use unsupported syntax.")
                continue
            _add(view, match[1], scope, match[2] or "*")


def _node(root, view, key):
    raw, _ = _file(root / "package.json")
    package = _object(raw)
    view["manifest"] = "package.json"
    declarations = {}
    for field, scope in _SCOPES.items():
        names = package.get(field, {})
        if not isinstance(names, dict):
            raise ValueError
        for name, request in names.items():
            declarations.setdefault(name, (scope, request))

    # File presence alone never determines whether a lock is usable.
    markers = [name for name in _LOCKS if os.path.lexists(root / name)]
    declared = str(package.get("packageManager", "")).partition("@")[0]
    manager = _LOCKS[markers[0]] if len(markers) == 1 else None
    view["manager"] = manager or (declared if declared in _LOCKS.values() else None)
    versions, nodes, lock = {}, {}, b""
    if len(markers) > 1 or (manager and declared and manager != declared):
        view["warnings"].add("Conflicting package manager markers. Locked versions are unavailable.")
    elif manager:
        view["lockfile"] = markers[0]
        if manager in ("pnpm", "npm"):
            try:
                lock, _ = _file(root / markers[0], 8 * 1024 * 1024)
                if manager == "npm":
                    versions, nodes = _npm(lock)
                else:
                    versions = _pnpm(lock)
            except _INVALID:
                view["warnings"].add("Cannot read supported versions from this lockfile.")
        else:
            view["warnings"].add("This lockfile format is not supported.")
    else:
        view["warnings"].add("No root lockfile found. Showing manifest declarations.")
    for name, (scope, request) in declarations.items():
        _add(view, name, scope, request, *versions.get(name, (None, None)))
    if not versions:
        return None, {}, b""
    digest = hashlib.sha256(key.encode() + b"\0" + raw + b"\0" + markers[0].encode() + b"\0" + lock)
    return digest.hexdigest(), nodes, lock


def _inventory(root, key):
    view = dict(manager=None, manifest=None, lockfile=None, total=0, warnings=set(), packages=[], findings=[])
    digest, nodes, lock = None, {}, b""
    try:
        if os.path.lexists(root / "package.json"):
            digest, nodes, lock = _node(root, view, key)
        elif os.path.lexists(root / "requirements.txt"):
            _python(root, view)
        else:
            view["warnings"].add("No supported root manifest found.")
    except _INVALID:
        view["warnings"].add("Could not read the root manifest. Check its size and format.")
    if any(row["status"] == "unresolved" for row in view["packages"]):
        view["warnings"].add("Some declarations or locked versions could not be resolved.")
    if view["total"] > _LIMIT:
        view["warnings"].add(f"Showing the first {_LIMIT} packages only.")
    view["warnings"] = sorted(view["warnings"])
    return view, digest, nodes, lock


def _outdated(data, packages):
    current = {row["name"]: row["locked"] for row in packages if row["status"] == "locked"}
    versions = {}
    if not data:
        raise ValueError("An empty outdated report cannot be matched to this project.")
    for name, item in data.items():
        if (name not in current or not isinstance(item, dict)
                or item.get("current") != current[name] or not _version(item.get("latest"))):
            raise ValueError("Use direct npm outdated entries with current versions matching the lockfile.")
        if item["latest"] != current[name]:
            versions[name] = item["latest"]
    return versions


def _audit(data, nodes, packages):
    rows = data.get("vulnerabilities")
    metadata = data.get("metadata")
    counts = metadata.get("vulnerabilities") if isinstance(metadata, dict) else None
    if (data.get("auditReportVersion") != 2 or not isinstance(rows, dict)
            or not 0 < len(rows) <= _LIMIT or not isinstance(counts, dict) or counts.get("total") != len(rows)):
        raise ValueError("Use a complete, nonempty npm audit v2 export with vulnerability counts.")
    direct = {row["name"] for row in packages}
    findings = {}
    for name, item in rows.items():
        if (not _identifier(name) or not isinstance(item, dict) or item.get("name") != name
                or item.get("severity") not in _LEVELS
                or not isinstance(item.get("nodes"), list) or not item["nodes"]):
            raise ValueError("Invalid npm audit vulnerability entry.")
        for path in item["nodes"]:
            node = nodes.get(path) if isinstance(path, str) else None
            if (not isinstance(node, dict) or not ("/" + path).endswith("/node_modules/" + name)
                    or node.get("name", name) != name or not _version(node.get("version")) or node.get("link")):
                raise ValueError("Audit packages do not match this lockfile.")
        findings[name] = [item["severity"], name in direct and "node_modules/" + name in item["nodes"]]
    return findings


def _load_report(path, kind, view, digest, nodes, lock):
    try:
        path = Path(path).expanduser().absolute()
        raw, stamp = _file(path, 4 * 1024 * 1024)
        data = _object(raw)
    except _INVALID + (RuntimeError,):
        raise ValueError("Use a readable local JSON report up to 4 MiB without links.") from None
    if kind == "outdated":
        entries = _outdated(data, view["packages"])
    else:
        # npm audit v2 reports node locations, not their resolved versions.
        if not nodes:
            raise ValueError("Audit imports require an npm v2 or v3 lockfile.")
        try:
            sibling, modified = _file(path.parent / view["lockfile"], 8 * 1024 * 1024)
            if sibling != lock or stamp < modified:
                raise ValueError
        except _INVALID:
            raise ValueError("Keep the matching npm lockfile beside the audit report, dated at or before it.") from None
        entries = _audit(data, nodes, view["packages"])
    return dict(digest=digest, imported=now(), modified=stamp, entries=entries)


def _cached(state, key, update=None):
    if not isinstance(key, str) or str(uuid.UUID(key)) != key:
        raise ValueError("Use a connected project identifier.")
    name = key + ".json"
    with Projects(Path(state) / "radar")._store(write=bool(update), create=bool(update)) as folder:
        if folder is None:
            return {}
        try:
            data = _read(folder, name)
            if data is not None and not isinstance(data, dict):
                raise ValueError
        except _INVALID:
            if not update:
                raise
            data = {}
        if update:
            data = {**(data or {}), **update}
            _write(folder, name, data)
        return data or {}


def _show_report(view, kind, saved, digest):
    info = view[kind] = dict(state="missing", at=None, sourceAt=None)
    if saved is None:
        return
    info["state"] = "invalid"
    if not isinstance(saved, dict) or not isinstance(saved.get("entries"), dict):
        return
    try:
        imported = datetime.fromisoformat(saved["imported"]).astimezone(timezone.utc)
        source = datetime.fromtimestamp(saved["modified"], timezone.utc)
    except (ValueError, KeyError, TypeError, OSError, OverflowError):
        return
    info.update(at=imported.isoformat(timespec="seconds"), sourceAt=source.isoformat(timespec="seconds"))
    if not digest or digest != saved.get("digest"):
        info["state"] = "stale"
        return
    items = saved["entries"]
    if len(items) > _LIMIT:
        return
    if kind == "outdated":
        if not all(_version(value) for value in items.values()):
            return
        for row in view["packages"]:
            row["latest"] = items.get(row["name"])
    else:
        if not items or not all(_identifier(name) and isinstance(item, list) and len(item) == 2
                                and item[0] in _LEVELS and type(item[1]) is bool for name, item in items.items()):
            return
        for name, (level, direct) in items.items():
            view["findings"].append(dict(name=name, severity=level, direct=direct))
        view["findings"].sort(key=lambda row: (_LEVELS.index(row["severity"]), row["name"]))
        for row in view["packages"]:
            finding = items.get(row["name"])
            if finding and finding[1]:
                row["severity"] = finding[0]
    info["state"] = "imported"


def inspect_project(root: Path, state: Path, key: str) -> dict:
    """Inspect an approved checkout. No network, process launch or state creation."""
    view, digest, _, _ = _inventory(Path(root), key)
    try:
        data = _cached(state, key)
    except _INVALID:
        data = {"outdated": False, "audit": False}
    for kind in ("outdated", "audit"):
        _show_report(view, kind, data.get(kind), digest)
    return view


def import_reports(root: Path, state: Path, key: str, *, outdated=None, audit=None) -> dict:
    """CLI only. Validate every selected report before replacing any saved data."""
    view, digest, nodes, lock = _inventory(Path(root), key)
    if not digest or view["total"] > _LIMIT:
        raise ValueError("Use a supported Node project with a readable lockfile and up to 512 direct dependencies.")
    update = {kind: _load_report(path, kind, view, digest, nodes, lock)
              for kind, path in (("outdated", outdated), ("audit", audit)) if path is not None}
    if not update:
        raise ValueError("Choose an outdated or audit report.")
    try:
        _cached(state, key, update)
    except _INVALID:
        raise ValueError("Could not save reports in the private Dispatch state directory.") from None
    return inspect_project(root, state, key)
