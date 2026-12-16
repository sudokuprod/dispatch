# Verify Dispatch

For the RC9 preview, use the ZIP and SHA-256 file from the same local build and substitute `rc.9` for `rc.8` in the commands below. The offline suite includes mixed-client hooks on synthetic payloads, an independent foreground process, a JSON stream and a real Git remote on disk. A successful run does not certify third-party clients, accounts or networks.

Use the [RC8 release](https://github.com/sudokuprod/dispatch/releases/tag/v0.1.0-rc.8) for a specific, reproducible build. Download [dispatch-0.1.0-rc.8.zip](https://github.com/sudokuprod/dispatch/releases/download/v0.1.0-rc.8/dispatch-0.1.0-rc.8.zip) and its [SHA-256 file](https://github.com/sudokuprod/dispatch/releases/download/v0.1.0-rc.8/dispatch-0.1.0-rc.8.zip.sha256) into an empty directory. GitHub’s automatic source archives have a different layout and digest. **Code → Download ZIP** follows the branch.

## Run from the release archive

Use macOS or Linux with Python 3.9+ including SQLite, Git 2.28+ and a modern browser. Compare the digest in the checksum file to the one published in the release notes. On macOS run

```sh
shasum -a 256 -c dispatch-0.1.0-rc.8.zip.sha256
```

On Linux run

```sh
sha256sum -c dispatch-0.1.0-rc.8.zip.sha256
```

Only continue if verification prints `OK`.

```sh
unzip -q dispatch-0.1.0-rc.8.zip
cd dispatch-0.1.0-rc.8
cat REVISION
```

Compare the revision with the commit in the release notes. Then run `python3 dispatch.py demo`, open the printed URL and [try the two previews](../README.md#try-the-demo). Press Ctrl+C to stop. Use `python3 dispatch.py --state /absolute/path/to/new-folder demo` to keep demo state elsewhere. Put `--state` before the subcommand.

## Repeat the acceptance tests

From the unpacked folder, run the offline suite. It needs Python and Git on `/usr/bin:/bin` and permission to bind loopback sockets.

```sh
sh tools/verify.sh
```

The acceptance test launches the CLI with an empty home, checks both Git branches and HTTP bodies, edits one version, checks rejection of browser-supplied commands, stops the servers and repeats after a restart. Tests use disposable data. They also create a fresh project outside Dispatch and drive the same folder approval and HTTP controls as the dashboard. They verify the actual page, introduce a failure, repair the page and check the new preview. The log reports `project_launch_to_preview_ms` and `project_approval_to_preview_ms`. These timings exclude download and dependency setup.

For a smaller repeatable check from the extracted folder, use this command.

```sh
python3 -BS -m unittest -v tests.test_first_run tests.test_agent_interop
```

The second test delivers commits from a separate local Git clone. It uses no cloud accounts. For a human first-use study, ask an engineer to follow the README with their own prepared checkout, locate a failed check, fix it and open the new revision. Record time to first useful preview and where they needed help. Keep repository paths, prompts and credentials private.

For independent verification use a separate clean Linux x86_64 machine and the same archive. Record its digest, `REVISION`, tool versions, test output and exit status.

```sh
env -i HOME="$(mktemp -d)" PATH=/usr/bin:/bin sh tools/verify.sh --require-linux
```

## Build from Git

From a clean checkout run `python3 -IBS tools/release.py ../release-output` with a fresh output directory outside the checkout. The builder checks an explicit file list, writes `REVISION` and produces a SHA-256 file. For RC8, check out the commit tagged `v0.1.0-rc.8` and compare your ZIP with the published digest. The [workflow](../.github/workflows/verify.yml) compares two builds per runner, extracts the ZIP and tests the extracted files on macOS and Ubuntu. When a release is published, both runners download the public ZIP and checksum without credentials, compare them byte for byte with their own builds, then run the suite from the downloaded ZIP. To repeat that path manually, run the workflow on the release tag.

[Contributing](../CONTRIBUTING.md) · [Source and distribution review](PROVENANCE.md) · [Security](../SECURITY.md)
