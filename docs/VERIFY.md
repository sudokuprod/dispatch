# Verify Dispatch

**Choose the download you want to test.** The ZIP from **Code → Download ZIP** follows the current branch. For the exact build tested below, use the `dispatch-0.1.0-rc.6.tar.gz` asset and its `.sha256` file from the **v0.1.0-rc.6** pre-release. GitHub’s automatic source archives have a different layout and digest.

## Tested archive

| Item | Value |
| --- | --- |
| Git revision | `e25e80bae0e32d04fee3ffdefa810241cef72049` |
| Archive size | 2,087,137 bytes |
| SHA-256 | `783773624af7cee7d12aa087e04b7a0fafec297a12ac0338722fe19fa972ceb8` |

The archive is unchanged. Its bundled README predates the independent Linux run on December 16, 2026.

| Tested system | Python / Git | Tests | First preview | Both live | Both after restart |
| --- | --- | --- | --- | --- | --- |
| macOS 27.2.1 arm64 | 3.9.6 / 2.54.0 | 132 passed | 1.422 s | 1.423 s | 0.775 s |
| Ubuntu 24.04.5 LTS x86_64 | 3.12.3 / 2.43.0 | 132 passed | 0.898 s | 0.899 s | 0.494 s |

Each run used an empty home and system tools. Ubuntu ran on a separate VPS with an isolated user and network. Times measure one run per machine from CLI launch to matching HTTP responses for the sample app. They exclude browser rendering and setup of your own project.

## Run from the release archive

Use macOS or Linux with Python 3.9+ including SQLite, Git 2.28+ and a modern browser. Put the two files in an empty directory and compare the checksum file to a trusted copy of the digest above. On macOS run

```sh
shasum -a 256 -c dispatch-0.1.0-rc.6.tar.gz.sha256
```

On Linux run

```sh
sha256sum -c dispatch-0.1.0-rc.6.tar.gz.sha256
```

Only continue if verification prints `OK`.

```sh
tar -xzf dispatch-0.1.0-rc.6.tar.gz
cd dispatch-0.1.0-rc.6
cat REVISION
```

Compare the revision with the table. Then run `python3 dispatch.py demo`, open the printed URL and [try the two previews](../README.md#try-the-demo). Press Ctrl+C to stop. Use `python3 dispatch.py --state /absolute/path/to/new-folder demo` to keep demo state elsewhere. Put `--state` before the subcommand.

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

From a clean checkout run `python3 -IBS tools/release.py ../release-output` with a fresh output directory outside the checkout. The builder checks an explicit file list, writes `REVISION` and produces a SHA-256 file. Only a build from the exact tested commit can carry the revision above. The workflow compares two builds on each runner separately.

[Contributing](../CONTRIBUTING.md) · [Source and distribution review](PROVENANCE.md) · [Security](../SECURITY.md)
