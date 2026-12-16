# Contributing to Dispatch

Use macOS or Linux with Python 3.9+ with SQLite and Git 2.28+. The dashboard and its tests need
no package installation, agent account or API key. Start with the
[demo](README.md#try-the-demo) and [architecture](docs/ARCHITECTURE.md).

## Test a change

From the repository root, run a focused test while iterating, then the whole
suite before opening a pull request.

```sh
python3 -BS -m unittest -v tests.test_detect
sh tools/verify.sh
```

The full run needs system Python and Git on `/usr/bin:/bin` and permission to
bind loopback sockets. It starts disposable worktrees and HTTP processes,
checks both previews, edits one checkout, stops its preview and repeats after
a restart. A successful run exits with status 0.

- Use synthetic sessions, temporary directories and available loopback ports.
  Keep real prompts, session logs, tokens and machine-specific paths out of
  reports, screenshots and commits.
- Include a regression test for a bug fix. For process or Git changes, exercise
  the real lifecycle, including cleanup after failure.
- For UI changes, follow [the design guide](docs/DESIGN.md) and check keyboard
  navigation, narrow windows and both themes. Test both the demo and a
  disposable Git checkout with `python3 dispatch.py --project /path/to/checkout`.
  Check approval, adding a worktree, independent stops and failure recovery.
- When adding, renaming or removing a tracked file, review the distribution
  list in [tools/release.py](tools/release.py) and update
  [provenance](docs/PROVENANCE.md) where needed.

Describe the user-visible change, how to reproduce it, the checks you ran and
any remaining gaps. Report security issues privately to the maintainers.

## Verify the distribution

Build from a clean, committed checkout. Keep the output outside it.

```sh
out="$(mktemp -d)"
python3 -IBS tools/release.py "$out"
echo "$out"
```

Follow the [archive instructions](docs/VERIFY.md) to verify and unpack the result.
From the unpacked directory, compare `REVISION` with the intended commit and
run the same suite in a fresh home. On Linux x86_64 use

```sh
env -i HOME="$(mktemp -d)" PATH=/usr/bin:/bin sh tools/verify.sh --require-linux
```

On macOS omit `--require-linux`. Save the revision, archive SHA-256, platform,
tool versions, preview timings and exit status with the test result.

The [public CI workflow](.github/workflows/verify.yml) fetches the event
commit anonymously on pushes, pull requests and manual runs. For pull requests
the event commit can be a merge commit. Each runner builds twice in separate
homes, verifies both checksums, compares the archives byte for byte and tests
the extracted copy in another empty home. It uses preinstalled tools and
publishes no artifacts. Reproducibility is checked within each runner. For
acceptance of a specific release file, match its digest to the tested digest
or run the checks on that exact file.
