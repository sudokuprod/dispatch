# Radar

Open **Radar** and select a connected project to compare its dependency declarations with local lockfile versions. The same inventory is available as JSON from the Dispatch folder.

```sh
python3 dispatch.py radar /path/to/connected-project
```

You can use `@<project-id>` instead of the folder. Reading the inventory runs no package tools, makes no registry requests and writes no project files. Use the root of a connected checkout. Different worktrees have separate reports.

## Read the inventory

| Field | What it tells you |
| --- | --- |
| Declared | The range or exact version requested by the root manifest. |
| Locked | A resolved version recorded in the lockfile. Installed packages can differ. |
| Scope | Runtime, development, optional or peer dependency. |
| Mismatch | The lockfile records a different request, or the resolved version conflicts with a simple exact, caret or tilde constraint. |
| Unresolved | A declaration or resolution could not be read safely. Check the original manifest and package manager. |
| Latest | A different version named in an imported report. Blank means no comparison is available for that row. |

For example, a declaration of `^2.1.0` and a lock at `2.2.1` agree. A report listing `3.1.0` as latest describes a release outside that range. Review the change before upgrading. Radar never edits a lockfile or installs packages.

Dispatch reads direct declarations in the root `package.json`. It supports npm lockfiles and shrinkwrap versions 1–3, and the block-style root importer in pnpm locks, including a separate YAML document for package manager dependencies. It skips nested workspace importers. Yarn and Bun markers identify the package manager only. Conflicting markers suppress version matching. Without a Node manifest, Radar can list simple entries in `requirements.txt` and `requirements-dev.txt`.

The parser handles common numeric versions and ranges. It does not evaluate arbitrary ranges, resolve aliases, traverse includes, or load a package manager configuration. Unsupported entries, URL and path specifications and names resembling credentials can be omitted. Package names can reveal internal information. Review the inventory before sharing it.

## Bring existing npm reports

Use trusted JSON exports for the selected checkout. Producing these reports outside Dispatch can send package names and versions to a registry. Keep exports in a private folder outside the checkout. The command below **imports existing files**. Either option may be used on its own.

```sh
python3 dispatch.py radar /path/to/connected-project \
  --outdated /path/to/reports/outdated.json \
  --audit /path/to/reports/audit.json
```

- **Outdated.** Use the direct dependency output of `npm outdated --json`. Every entry must name a known dependency with a matching `current` lockfile version and a concrete `latest` version. A simple example is `{"alpha":{"current":"2.2.1","latest":"3.1.0"}}`.
- **Audit.** Use a version 2 report from `npm audit --json` with an npm v2 or v3 lockfile. Keep a byte-identical copy of the checkout’s `package-lock.json` or `npm-shrinkwrap.json` beside the report. Preserve the lockfile timestamp when copying. The report must be at least as recent as that copy. npm audit identifies package locations, so Dispatch matches each reported location and name to a resolved package in the lockfile. Findings can include transitive dependencies.

Empty, malformed and incompatible reports are rejected. When importing both files, a failure leaves the previous import intact. A report can cover only a subset of dependencies. A blank field means the package’s update or advisory status is unknown. A passing project check does not verify dependencies against a registry. Dispatch can check consistency with local inputs but cannot authenticate the exporter or verify the date of registry data.

## Freshness and storage

Each import is bound to the project ID and the contents of the root manifest and selected lockfile. A changed input makes the report **stale** and hides its findings and version suggestions. Import a matching report to refresh it. The JSON fields `at` and `sourceAt` record the import time and the export file’s modification time. Check those dates even if the local files still match. No automatic registry refresh runs.

Dispatch stores reduced report data under `radar/` in its private state directory. It retains package names, version suggestions, severity, direct dependency flags, dates and input fingerprints. Report paths, package URLs, advisory prose and raw JSON stay out of the saved records. Disconnecting a project removes access through the dashboard and CLI. Previously imported summaries remain in private state.

Inputs must be ordinary files without links. The limits are 1 MiB per manifest, 8 MiB per lockfile and 4 MiB per report. The inventory shows up to 512 entries. Imports accept up to 512 direct dependencies and 512 audit findings, subject to the 128 KiB limit for the combined private record.
