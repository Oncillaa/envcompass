"""Collect findings without executing, mutating or installing anything."""
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import tomllib

from .declarations import actions_versions, docker_versions, env_ignore_rule
from .tree import SafeTree, Skipped
from .versions import Intervals, node_range, overlaps, pin, python_range


NODE_LOCKS = {
    "package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun",
}
PY_LOCKS = {"uv.lock": "uv", "poetry.lock": "poetry", "pdm.lock": "pdm", "Pipfile.lock": "pipenv"}
ROOT_TEXT = ("pyproject.toml", "package.json", ".python-version", ".node-version", ".nvmrc", "Dockerfile", ".gitignore")
METADATA_ONLY = (".env", ".env.example", "Pipfile", "requirements.txt", *NODE_LOCKS, *PY_LOCKS)


@dataclass(frozen=True)
class Finding:
    level: str
    code: str
    message: str
    sources: tuple[str, ...]


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    read_files: list[str] = field(default_factory=list)
    metadata_files: list[str] = field(default_factory=list)

    def add(self, level: str, code: str, message: str, *sources: str) -> None:
        self.findings.append(Finding(level, code, message, tuple(dict.fromkeys(sources))))

    def counts(self) -> dict[str, int]:
        return {level: sum(f.level == level for f in self.findings) for level in ("error", "warning", "info")}

    def exit_code(self, strict: bool = False) -> int:
        return int(any(f.level == "error" or (strict and f.level == "warning") for f in self.findings))


@dataclass(frozen=True)
class Version:
    ecosystem: str
    source: str
    intervals: Intervals
    role: str


def _field(data: dict, first: str, second: str):
    parent = data.get(first)
    return parent.get(second) if isinstance(parent, dict) else None


def _unique_json(pairs: list[tuple[str, object]]) -> dict:
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key")
        obj[key] = value
    return obj


def _non_json_number(_: str):
    raise ValueError("non-JSON number")


def _manifest(text: str, source: str, report: Report) -> dict:
    try:
        if source.endswith(".json"):
            result = json.loads(text, object_pairs_hook=_unique_json, parse_constant=_non_json_number)
        else:
            result = tomllib.loads(text)
        if isinstance(result, dict):
            return result
    except (ValueError, RecursionError):
        pass
    report.add("error", "INVALID_MANIFEST", "Manifest is invalid or does not contain a top-level object.", source)
    return {}


def _versions(contents: dict[str, str], manifests: dict[str, dict], report: Report) -> list[Version]:
    found = []

    def add(ecosystem: str, value, source: str, role: str, parser) -> None:
        if role == "manifest" and value is None:
            return
        intervals = parser(value) if isinstance(value, str) else None
        if intervals is None:
            report.add("info", "VERSION_NOT_EVALUATED",
                       "Version is dynamic or outside the supported stable-release syntax.", source)
        elif not intervals:
            report.add("error" if role in {"manifest", "local"} else "warning",
                       "EMPTY_VERSION_RANGE", "No stable release satisfies this version range.", source)
        else:
            found.append(Version(ecosystem, source, intervals, role))

    add("python", _field(manifests.get("pyproject.toml", {}), "project", "requires-python"),
        "pyproject.toml:[project].requires-python", "manifest", python_range)
    add("node", _field(manifests.get("package.json", {}), "engines", "node"),
        "package.json:engines.node", "manifest", node_range)
    for source, ecosystem in ((".python-version", "python"), (".node-version", "node"), (".nvmrc", "node")):
        if source not in contents:
            continue
        value = contents[source].strip()
        if source == ".python-version" and len(value.split()) > 1:
            report.add("info", "VERSION_NOT_EVALUATED", "Multiple Python versions in one file are not compared.", source)
            continue
        add(ecosystem, value, source, "local", pin)
    if "Dockerfile" in contents:
        for index, (ecosystem, value, line) in enumerate(docker_versions(contents["Dockerfile"])):
            if index >= 24:
                report.add("warning", "DOCKER_LIMIT", "Only the first 24 matching FROM lines were checked.", "Dockerfile")
                break
            add(ecosystem, value, f"Dockerfile:{line}", "container", pin)
    for source, contents_text in contents.items():
        if not source.startswith(".github/workflows/"):
            continue
        for index, (ecosystem, value, lineno) in enumerate(actions_versions(contents_text)):
            if index >= 24:
                report.add("warning", "WORKFLOW_LIMIT", "Only the first 24 matching inputs were checked.", source)
                break
            add(ecosystem, value, f"{source}:{lineno}", "ci", node_range if ecosystem == "node" else pin)
    return found


def _cross_check(versions: list[Version], report: Report) -> None:
    for ecosystem, label in (("python", "Python"), ("node", "Node.js")):
        current = [version for version in versions if version.ecosystem == ecosystem]
        manifests = [version for version in current if version.role == "manifest"]
        locals_ = [version for version in current if version.role == "local"]
        for declaration in current:
            if declaration.role == "manifest":
                continue
            for manifest in manifests:
                if not overlaps(declaration.intervals, manifest.intervals):
                    report.add(
                        "error" if declaration.role == "local" else "warning", "VERSION_CONFLICT",
                        f"{label} {declaration.role} declaration has no stable version in common with the manifest range.",
                        declaration.source, manifest.source,
                    )
        external = [v for v in current if v.role in ("ci", "container")]
        # Infra-only check: without a manifest or local reference, warn only
        # if *every* recognized CI channel is incompatible with *every*
        # recognized container channel. A matching matrix member is enough
        # to avoid claiming that a difference is necessarily problematic.
        if not manifests and not locals_:
            ci = [v for v in external if v.role == "ci"]
            containers = [v for v in external if v.role == "container"]
            if ci and containers and not any(
                overlaps(job.intervals, image.intervals) for job in ci for image in containers
            ):
                report.add(
                    "warning", "RUNTIME_DRIFT",
                    f"{label} CI and container declarations have no recognized stable release in common; confirm whether intentional.",
                    *(v.source for v in ci + containers),
                )
        for first, local in enumerate(locals_):
            for other in locals_[first + 1:] + external:
                if not overlaps(local.intervals, other.intervals):
                    report.add(
                        "error" if other.role == "local" else "warning", "RUNTIME_DRIFT",
                        f"{label} declarations select different release channels; confirm whether intentional.",
                        local.source, other.source,
                    )


def _managers(contents: dict[str, str], statuses: dict[str, str], package: dict, report: Report) -> None:
    node_locks = {name: manager for name, manager in NODE_LOCKS.items() if statuses.get(name) == "file"}
    python_locks = {name: manager for name, manager in PY_LOCKS.items() if statuses.get(name) == "file"}
    for kind, locks in (("Node.js", node_locks), ("Python", python_locks)):
        if len(set(locks.values())) > 1:
            report.add("warning", "MULTIPLE_LOCK_MANAGERS",
                       f"Multiple {kind} package managers have lockfiles at the project root.", *locks)
    node_sources = [name for name in (".node-version", ".nvmrc") if name in contents] + list(node_locks)
    if node_sources and "package.json" not in contents:
        report.add("warning", "NODE_MANIFEST_MISSING", "Node.js tooling declarations found without a readable package.json.",
                   *node_sources, "package.json")
    py_base = [name for name in python_locks if name != "Pipfile.lock"]
    if ".python-version" in contents:
        py_base.insert(0, ".python-version")
    known_py_manifest = "pyproject.toml" in contents or any(
        statuses.get(name) == "file" for name in ("requirements.txt", "Pipfile")
    )
    if py_base and not known_py_manifest:
        report.add("warning", "PYTHON_MANIFEST_MISSING",
                   "Python tooling declarations found without a readable pyproject.toml, requirements.txt or Pipfile.", *py_base)
    if "Pipfile.lock" in python_locks and statuses.get("Pipfile") != "file":
        report.add("warning", "PIPFILE_MISSING", "Pipfile.lock is present without a regular Pipfile.",
                   "Pipfile.lock", "Pipfile")

    declared = package.get("packageManager")
    if declared is None:
        return
    manager_pin = re.fullmatch(r"(npm|pnpm|yarn|bun)@[^\s]+", declared) if isinstance(declared, str) else None
    if manager_pin is None:
        report.add("info", "MANAGER_NOT_EVALUATED", "packageManager is not a recognized npm, pnpm, yarn or Bun declaration.",
                   "package.json:packageManager")
        return
    manager = manager_pin[1]
    mismatched = [name for name, other in node_locks.items() if other != manager]
    if mismatched:
        report.add("warning" if manager in node_locks.values() else "error", "MANAGER_LOCK_MISMATCH",
                   f"packageManager selects {manager}, but other managers have lockfiles.", "package.json:packageManager",
                   *mismatched)
    if not node_locks:
        report.add("info", "MANAGER_LOCK_MISSING", f"packageManager selects {manager}, but no recognized root lockfile was found.",
                   "package.json:packageManager")


def _dotenv(contents: dict[str, str], statuses: dict[str, str], report: Report) -> None:
    if statuses.get(".env") not in {"file", "link"}:
        return
    if statuses.get(".env.example") != "file":
        report.add("warning", "ENV_EXAMPLE_MISSING",
                   "A root .env entry exists without a regular .env.example. Use placeholder values in the example.",
                   ".env", ".env.example")
    if ".gitignore" not in contents or env_ignore_rule(contents[".gitignore"]) is not True:
        report.add("warning", "ENV_IGNORE_NOT_SHOWN",
                   "Supported root .gitignore rules do not demonstrate that .env is ignored.",
                   ".env", ".gitignore")
    else:
        report.add("info", "ENV_IGNORE_RULE_PRESENT",
                   "A root rule ignores .env; tracked state and other Git rules were not checked.",
                   ".env", ".gitignore")


def audit(path: Path) -> Report:
    tree = SafeTree(path)
    report = Report()
    try:
        workflows, limited = tree.workflows()
        if limited:
            report.add("warning", "WORKFLOW_LIMIT", "Workflow listing exceeded its limit; check coverage is partial.",
                       ".github/workflows")
    except Skipped as issue:
        report.add("warning", "INPUT_SKIPPED", str(issue).capitalize() + ".", ".github/workflows")
        workflows = []
    contents = {}
    for source in (*ROOT_TEXT, *workflows):
        try:
            content = tree.read(source)
        except Skipped as issue:
            report.add("warning", "INPUT_SKIPPED", str(issue).capitalize() + ".", source)
            continue
        if content is not None:
            contents[source] = content
            report.read_files.append(source)
    statuses = {}
    for source in METADATA_ONLY:
        try:
            status = tree.inspect(source)
        except Skipped as issue:
            report.add("warning", "INPUT_SKIPPED", str(issue).capitalize() + ".", source)
            continue
        statuses[source] = status
        if status != "absent":
            report.metadata_files.append(source)
        if status == "special" or (status == "link" and source != ".env"):
            report.add("warning", "INPUT_SKIPPED", "Entry is a link or not a regular file; it was not inspected further.", source)
    manifests = {name: _manifest(contents[name], name, report) for name in ("package.json", "pyproject.toml") if name in contents}
    _cross_check(_versions(contents, manifests, report), report)
    _managers(contents, statuses, manifests.get("package.json", {}), report)
    _dotenv(contents, statuses, report)
    if not contents and not report.metadata_files and not report.findings:
        report.add("info", "NO_INPUTS", "No recognized project declarations were found at this path.")
    report.findings.sort(key=lambda f: (("error", "warning", "info").index(f.level), f.code, f.sources))
    return report
