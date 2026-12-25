![EnvCompass — Oncilla Digital Archive, illustrative cover](docs/brand/cover.jpg)

**[Interactive sample report](https://oncillaa.github.io/envcompass/index.html)** · **[Download release v0.1.0](https://github.com/Oncillaa/envcompass/releases/tag/v0.1.0)** · [CI tests](https://github.com/Oncillaa/envcompass/actions/workflows/test.yml)

# EnvCompass

**Find where your local, container and CI runtimes disagree before you install anything.**

EnvCompass is a read-only Python and Node.js project doctor. Point it at one
project root and get a short report with the files behind every finding.
No dependencies to install, no network, no project code execution.

[Русский README](README.ru.md) · [MIT License](LICENSE)

## Visual report

![EnvCompass HTML report from the synthetic drift example, captured in Chromium](docs/screenshot.png)

```sh
python3 -B -m envcompass examples/drift --format html > env-report.html
```

Open `env-report.html` locally in a browser. The demo intentionally returns exit code 1, just like JSON and text. This standalone report contains the actual findings, evidence source paths, and inspection coverage; it uses no JavaScript, network requests or external assets. Review real report paths before sharing it.

## Quick start

From the EnvCompass repository directory, with Python 3.11 or newer:

~~~sh
python3 -B -m envcompass examples/drift
python3 -B -m envcompass /path/to/your/project --format json
~~~

On Windows PowerShell, use the Python launcher:

~~~powershell
py -3 -B -m envcompass "C:\Projects\my-app" --strict
~~~

Pass the actual project/package root, not its parent. With no path, EnvCompass
inspects the current directory. Keep the tool outside the target directory
when inspecting an unfamiliar project; do not invoke a Python module from
that project's source tree.

The synthetic demo intentionally returns exit code 1:

~~~text
ERROR   MANAGER_LOCK_MISMATCH: packageManager selects pnpm, but other managers have lockfiles. (package.json:packageManager, package-lock.json)
ERROR   VERSION_CONFLICT: Node.js local declaration has no stable version in common with the manifest range. (.node-version, package.json:engines.node)
2 errors, 3 warnings, 0 notes | 6 text files read, 1 metadata-only entries
~~~

## What it checks

| Question | Inputs |
| --- | --- |
| Do local runtime pins fit the manifest? | Python: pyproject.toml [project].requires-python and .python-version. Node: package.json engines.node, .node-version and .nvmrc. |
| Does deployment select a different runtime? | Static official Python/Node Dockerfile FROM tags, and scalar version inputs in ordinary actions/setup-python or actions/setup-node GitHub Actions steps. |
| Does the package manager match its root lockfile? | package.json packageManager compared with npm, pnpm, Yarn and Bun filenames. Reports competing Python lockfiles for uv, Poetry, PDM and Pipenv. |
| Is the setup missing a manifest? | Runtime pins or lockfiles with no matching root manifest. requirements.txt and Pipfile are recognized Python alternatives by presence only. |
| Do new contributors have an environment example? | Presence of .env and .env.example, plus a conservative check of the matching root .gitignore rule. The contents of neither environment file are opened. |

## Interpreting a report

- **Error:** invalid manifest, mutually incompatible local declarations,
  impossible stable manifest range, or a declared Node manager with only
  other managers' locks.
- **Warning:** discrepancies in CI or containers, missing setup files or
  incomplete coverage. A test matrix or multiple runtimes can be intentional.
- **Info:** coverage notes, including unsupported syntax, or non-fatal
  diagnostics.

| Exit code | Meaning |
| --- | --- |
| 0 | No errors; if --strict is set, also no warnings. |
| 1 | At least one error, or a warning in --strict mode. |
| 2 | Invalid input path or CLI arguments. |

JSON output includes schema_version (currently 1), exit_code, summary,
findings (level, code, message, sources), read_files, and metadata_files.
Invalid paths produce a separate JSON error response with exit code 2
if JSON format was requested; CLI usage errors use argparse's plain text.

## Scope and limits

EnvCompass opens only the named root text files and up to 24 direct workflow
files. Reads are capped at 128 KiB per file. It does not recursively crawl,
read dependency lock contents, inspect the installed runtime, evaluate CI
expressions, build containers, use Git, or edit the target directory. Runtime
values are not printed. Linked and non-regular input files are skipped. The
workflow directory is capped at 256 entries; if it is larger, no workflows
within it are read and coverage is reported as partial.

Version comparisons are for stable releases only. Python supports ordinary
PEP 440 comparison operators, comma-separated constraints, compatible releases
and equality prefixes. Node supports numerical npm comparator sets, OR, caret,
tilde, common wildcards and hyphen ranges. Prereleases, version-manager aliases
and dynamic expressions are deliberately not resolved. A partial runtime pin
(e.g. 3.12) is a release channel; a conflict is reported only if none of its
supported versions could fit. If there is no usable manifest or local pin,
container and CI declarations are compared together; they receive an advisory
only when none of their recognized channels overlap. Docker and workflow readers cover common static
syntax, not all Dockerfile/YAML grammar. Nested workspaces can be checked
individually.

The .gitignore finding concerns **only supported rules in the root file**.
It does not prove that .env is untracked, and does not evaluate global rules
or .git/info/exclude. This is a configuration check, not a vulnerability or
secret scan.

## Tests

~~~sh
python3 -B -m unittest discover -s tests -v
~~~

Tests use synthetic fixtures. The initial release was tested with Python 3.12
on Linux; the Windows command is provided but has not been run on Windows.

## Why this exists

The [2026 Stack Overflow Developer Survey](https://survey.stackoverflow.co/2026/technology/data/build-tool)
found that 77.3% of respondents to its team-tooling question built small scripts
or automations. [GitHub's dependency graph documentation](https://docs.github.com/en/code-security/concepts/supply-chain-security/dependency-graph)
explains why manifests and lockfiles matter for repository tooling. These
are signals that small developer utilities can be useful, not evidence that
this specific project will be popular.
