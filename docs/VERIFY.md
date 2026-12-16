# Verify Dispatch

Use the [RC7 release](https://github.com/sudokuprod/dispatch/releases/tag/v0.1.0-rc.7) for a specific, reproducible build. Download [dispatch-0.1.0-rc.7.zip](https://github.com/sudokuprod/dispatch/releases/download/v0.1.0-rc.7/dispatch-0.1.0-rc.7.zip) and its [SHA-256 file](https://github.com/sudokuprod/dispatch/releases/download/v0.1.0-rc.7/dispatch-0.1.0-rc.7.zip.sha256) into an empty directory. GitHub’s automatic source archives have a different layout and digest. **Code → Download ZIP** follows the branch.

## Run from the release archive

Use macOS or Linux with Python 3.9+ including SQLite, Git 2.28+ and a modern browser. Compare the digest in the checksum file to the one published in the release notes. On macOS run

```sh
shasum -a 256 -c dispatch-0.1.0-rc.7.zip.sha256
```

On Linux run

```sh
sha256sum -c dispatch-0.1.0-rc.7.zip.sha256
```

Only continue if verification prints `OK`.

```sh
unzip -q dispatch-0.1.0-rc.7.zip
cd dispatch-0.1.0-rc.7
cat REVISION
```

Compare the revision with the commit in the release notes. Then run `python3 dispatch.py demo`, open the printed URL and [try the two previews](../README.md#try-the-demo). Press Ctrl+C to stop. Use `python3 dispatch.py --state /absolute/path/to/new-folder demo` to keep demo state elsewhere. Put `--state` before the subcommand.

## Repeat the acceptance tests

From the unpacked folder, run the offline suite. It needs Python and Git on `/usr/bin:/bin` and permission to bind loopback sockets.

```sh
sh tools/verify.sh
```

The acceptance test launches the CLI with an empty home, checks both Git branches and HTTP bodies, edits one version, checks rejection of browser-supplied commands, stops the servers and repeats after a restart. Tests use disposable data.

For independent verification use a separate clean Linux x86_64 machine and the same archive. Record its digest, `REVISION`, tool versions, test output and exit status.

```sh
env -i HOME="$(mktemp -d)" PATH=/usr/bin:/bin sh tools/verify.sh --require-linux
```

## Build from Git

From a clean checkout run `python3 -IBS tools/release.py ../release-output` with a fresh output directory outside the checkout. The builder checks an explicit file list, writes `REVISION` and produces a SHA-256 file. For RC7, check out the commit tagged `v0.1.0-rc.7` and compare your ZIP with the published digest. The [workflow](../.github/workflows/verify.yml) compares two builds per runner, extracts the ZIP and tests the extracted files on macOS and Ubuntu.

[Contributing](../CONTRIBUTING.md) · [Source and distribution review](PROVENANCE.md) · [Security](../SECURITY.md)
