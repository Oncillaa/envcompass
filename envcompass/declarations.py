"""Conservative parsers for a few declarative Docker, Git and Actions lines."""
import fnmatch
import re
from typing import Iterator


def env_ignore_rule(text: str) -> bool | None:
    """Last matching root rule wins; None means the subset cannot decide."""
    result = False
    for original in text.splitlines():
        line = original.rstrip(" ")
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        rule = line[1:] if negated else line
        if not rule or rule.endswith("/"):
            continue
        rule = rule.removeprefix("/")
        if rule.startswith("**/"):
            rule = rule[3:]
        if "/" in rule:
            continue
        if "\\" in rule or "[" in rule or "]" in rule:
            result = None
        elif fnmatch.fnmatchcase(".env", rule):
            result = not negated
    return result


_IMAGE = re.compile(
    r"(?:(?:docker\.io|index\.docker\.io)/)?(?:library/)?"
    r"(python|node):([0-9.]+)(?:-(?:slim|alpine(?:[0-9]+(?:\.[0-9]+)*)?"
    r"|bookworm|bullseye|buster|trixie)){0,2}(?:@sha256:[0-9a-f]{64})?"
)
_FROM = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", re.IGNORECASE)


def docker_versions(text: str) -> Iterator[tuple[str, str, int]]:
    continuation = False
    heredoc = None
    for index, line in enumerate(text.splitlines(), 1):
        if heredoc is not None:
            marker, strip_tabs = heredoc
            if (line.lstrip("\t") if strip_tabs else line) == marker:
                heredoc = None
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        next_continuation = line.rstrip().endswith(("\\", chr(96)))
        if not continuation and not next_continuation:
            match = _FROM.match(line)
            if match:
                image = _IMAGE.fullmatch(match[1])
                if image:
                    yield image[1], image[2], index
                else:
                    unknown = re.match(
                        r"(?:(?:docker\.io|index\.docker\.io)/)?(?:library/)?(python|node)(?=[:@]|$)", match[1]
                    )
                    if unknown:
                        yield unknown[1], "", index
        if re.match(r"^\s*(?:RUN|COPY|ADD)\s", line, re.IGNORECASE):
            marker = re.search(r"<<(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_.-]*)\2", line)
            if marker:
                heredoc = (marker[3], marker[1] == "-")
        continuation = next_continuation


_ACTION = re.compile(
    r"^( *)(- +)?uses:\s*(['\"]?)actions/setup-(python|node)@[^ #'\"\t]+\3\s*(?:#.*)?$"
)
_BLOCK = re.compile(r"(?::\s*|-\s+)[|>](?:[+-]?[1-9]?|[1-9][+-])(?:\s*#.*)?\s*$")


def _yaml_lines(text: str) -> list[tuple[int, str]]:
    """Hide the body of common block scalars, notably shell script text."""
    result = []
    block_indent = None
    for index, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if block_indent is not None:
            if indent > block_indent:
                continue
            block_indent = None
        result.append((index, line))
        if _BLOCK.search(line):
            content = line.lstrip(" ")
            marker = re.match(r"- +", content)
            block_indent = indent + (len(marker[0]) if marker and ":" in content else 0)
    return result


def _scalar(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if value[0] in ('"', "'"):
        match = re.fullmatch(r"(['\"])([^'\"]+)\1\s*(?:#.*)?", value)
        return match[2] if match else ""
    return re.split(r"\s+#", value, maxsplit=1)[0].strip()


def actions_versions(text: str) -> Iterator[tuple[str, str, int]]:
    """Extract scalar versions from ordinary uses/with step blocks."""
    lines = _yaml_lines(text)
    for position, (_, line) in enumerate(lines):
        action = _ACTION.fullmatch(line)
        if not action:
            continue
        indent = len(action[1]) + len(action[2] or "")
        ecosystem = action[4]
        key = f"{ecosystem}-version"
        in_with = False
        with_key_indent = None
        following = position + 1
        while following < len(lines):
            child_lineno, child = lines[following]
            following += 1
            depth = len(child) - len(child.lstrip(" "))
            stripped = child.lstrip(" ")
            if depth < indent or (depth == indent and stripped.startswith("- ")):
                break
            if depth == indent:
                in_with = bool(re.fullmatch(r"with:\s*(?:#.*)?", stripped))
                if re.match(r"with:\s*\S", stripped) and not in_with:
                    yield ecosystem, "", child_lineno
                with_key_indent = None
                continue
            if not in_with:
                continue
            if with_key_indent is None:
                with_key_indent = depth
            if depth == with_key_indent:
                match = re.fullmatch(re.escape(key) + r"\s*:\s*(.*)", stripped)
                if match:
                    yield ecosystem, _scalar(match[1]), child_lineno
