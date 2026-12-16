"""Loopback preview for static HTML projects, invoked as an isolated script."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import stat
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

_MEDIA = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".svg": "image/svg+xml", ".ico": "image/x-icon",
    ".avif": "image/avif", ".woff": "font/woff", ".woff2": "font/woff2",
    ".ttf": "font/ttf", ".otf": "font/otf",
}
_FOLDERS = {"assets", "css", "fonts", "icons", "images", "img", "js", "media", "scripts",
            "static", "styles"}
_PRIVATE = re.compile(r"(?:^|[-_. ])(?:config|credentials?|keys?|local|passwords?|private|"
                      r"secrets?|tokens?|test|spec|node_modules|src)(?:[-_. ]|$)", re.I)


def _path(site, request):
    path = unquote(request.partition("?")[0], errors="strict")
    if not path.startswith("/") or "\\" in path or not path.isprintable():
        raise ValueError
    parts = (path[1:] + ("index.html" if path.endswith("/") else "")).split("/")
    if any(not p or p.startswith((".", "~")) or _PRIVATE.search(p) for p in parts):
        raise ValueError
    suffix = Path(parts[-1]).suffix.lower()
    if suffix not in _MEDIA:
        raise ValueError
    if site == ".":
        # The repository root may also contain build scripts and source files.
        if len(parts) > 1 and parts[0] not in _FOLDERS:
            raise ValueError
        if len(parts) == 1 and suffix == ".html" and parts[0] != "index.html":
            raise ValueError
        if len(parts) == 1 and suffix in (".js", ".mjs"):
            if Path(parts[0]).stem not in ("app", "main", "index", "script", "scripts"):
                raise ValueError
    return parts, _MEDIA[suffix]


def _asset(site, request):
    parts, media = _path(site, request)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    directory = os.open(site, flags | os.O_DIRECTORY)
    try:
        for folder in parts[:-1]:
            child = os.open(folder, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], flags, dir_fd=directory)
    finally:
        os.close(directory)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        raise ValueError
    return os.fdopen(fd, "rb"), media, info.st_size


class Handler(BaseHTTPRequestHandler):
    timeout = 8

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.headers.get_all("Host") != [f"127.0.0.1:{self.server.server_port}"]:
            return self.send_error(403)
        try:
            stream, mime, size = _asset(self.server.site, self.path)
        except (OSError, ValueError):
            return self.send_error(404)
        with stream:
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(size))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command == "GET":
                shutil.copyfileobj(stream, self.wfile)

    do_HEAD = do_GET


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--site", required=True, choices=[".", "public"])
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--port", type=int)
    mode.add_argument("--check", action="store_true")
    args = cli.parse_args()
    if args.check:
        try:
            with _asset(args.site, "/")[0] as page:
                if not page.read(65536).strip():
                    raise ValueError
        except (ValueError, OSError):
            cli.error("A readable, non-empty index.html is required.")
        return
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.site = args.site
        server.serve_forever()


if __name__ == "__main__":
    main()
