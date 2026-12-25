"""Command-line entry point; all inspected files are data, never Python code."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

from . import __version__
from .doctor import Report, audit
from .html_report import html_text


def _terminal_label(value: str) -> str:
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in value)


def _text(report: Report) -> str:
    summary = report.counts()
    lines = ["EnvCompass | project configuration"]
    for finding in report.findings:
        evidence = ", ".join(_terminal_label(source) for source in finding.sources)
        sources = f" ({evidence})" if evidence else ""
        lines.append(f"{finding.level.upper():7} {finding.code}: {finding.message}{sources}")
    if not report.findings:
        lines.append("No differences found within the supported checks.")
    lines.append(
        f"{summary['error']} errors, {summary['warning']} warnings, {summary['info']} notes | "
        f"{len(report.read_files)} text files read, {len(report.metadata_files)} metadata-only entries"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="envcompass",
        description="Inspect project declarations without installs, execution, or network access.",
    )
    parser.add_argument("path", nargs="?", type=Path, default=Path("."), help="project root (default: current directory)")
    parser.add_argument("--format", choices=("text", "json", "html"), default="text", help="report format")
    parser.add_argument("--strict", action="store_true", help="warnings also return exit status 1")
    parser.add_argument("--version", action="version", version=f"EnvCompass {__version__}")
    arguments = parser.parse_args(argv)
    try:
        report = audit(arguments.path)
    except (OSError, RuntimeError, ValueError):
        message = "Project path is not a readable directory."
        if arguments.format == "json":
            print(json.dumps({"schema_version": 1, "error": message, "exit_code": 2}))
        else:
            print(f"envcompass: {message}", file=sys.stderr)
        return 2
    code = report.exit_code(arguments.strict)
    if arguments.format == "json":
        print(json.dumps({"schema_version": 1, "exit_code": code, "summary": report.counts(), **asdict(report)}, indent=2))
    elif arguments.format == "html":
        sys.stdout.write(html_text(report, code))
    else:
        print(_text(report))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
