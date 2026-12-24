"""Conservative parsers for a few declarative Docker, Git and Actions lines."""
from collections import deque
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


# Common literal heredoc delimiters. A queue is important: Docker allows
# multiple heredocs in one instruction, including continuation lines.
_HEREDOC = re.compile(r"""(?<!<)<<(?!<)(-?)\s*(['"]?)([A-Za-z_][A-Za-z0-9_.-]*)\2""")


def docker_versions(text: str) -> Iterator[tuple[str, str, int]]:
    continuation = False
    accepts_heredoc = False
    queued = deque()
    for index, line in enumerate(text.splitlines(), 1):
        if queued and not continuation:
            marker, strip_tabs = queued[0]
            if (line.lstrip("\t") if strip_tabs else line) == marker:
                queued.popleft()
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        next_continuation = line.rstrip().endswith(("\\", chr(96)))
        if not continuation:
            accepts_heredoc = bool(re.match(r"^\s*(?:RUN|COPY|ADD)\s", line, re.IGNORECASE))
            if not next_continuation:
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
        if accepts_heredoc:
            for marker in _HEREDOC.finditer(line):
                queued.append((marker[3], marker[1] == "-"))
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


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def actions_versions(text: str) -> Iterator[tuple[str, str, int]]:
    """Recognize ordinary mapping-style step inputs in either key order."""
    lines = _yaml_lines(text)
    position = 0
    while position < len(lines):
        action = _ACTION.fullmatch(lines[position][1])
        if not action:
            position += 1
            continue
        depth = len(action[1])
        field_depth = depth + len(action[2] or "")
        first = position
        if action[2] is None:
            # Siblings may precede uses. Stop at the nearest enclosing
            # sequence item, and require consistent mapping indentation.
            while first > 0 and _indent(lines[first - 1][1]) >= field_depth:
                first -= 1
            if first == 0:
                position += 1
                continue
            candidate = lines[first - 1][1]
            dash = re.match(r"^( *)- +", candidate)
            if dash is None or len(dash[0]) != field_depth:
                position += 1
                continue
            first -= 1

        # Do not cross sequence item or mapping boundaries. A YAML flow map
        # or alias remains outside our recognized syntax.
        end = position + 1
        while end < len(lines):
            line = lines[end][1]
            indentation = _indent(line)
            if indentation < field_depth or (
                indentation == field_depth and line.lstrip(" ").startswith("- ")
            ):
                break
            end += 1
        position = end

        uses_count = 0
        with_count = 0
        values = []
        ecosystem = action[4]
        key = f"{ecosystem}-version"
        in_with = False
        with_key_indent = None
        for line_no, line in lines[first:end]:
            indentation = _indent(line)
            stripped = line.lstrip(" ")
            if indentation < field_depth:
                # The initial dash changes the physical indentation only.
                marker = re.match(r"- +", stripped)
                if not marker or indentation + len(marker[0]) != field_depth:
                    continue
                stripped = stripped[len(marker[0]):]
                indentation = field_depth
            if indentation == field_depth:
                if re.match(r"uses:\s*", stripped):
                    uses_count += 1
                if re.match(r"with:\s*", stripped):
                    with_count += 1
                in_with = bool(re.fullmatch(r"with:\s*(?:#.*)?", stripped))
                if re.match(r"with:\s*\S", stripped) and not in_with:
                    values.append(("", line_no))
                with_key_indent = None
                continue
            if not in_with:
                continue
            if with_key_indent is None:
                with_key_indent = indentation
            if indentation == with_key_indent:
                match = re.fullmatch(re.escape(key) + r"\s*:\s*(.*)", stripped)
                if match:
                    values.append((_scalar(match[1]), line_no))
        if uses_count == 1 and with_count == 1:
            if len(values) == 1:
                yield ecosystem, values[0][0], values[0][1]
            elif len(values) > 1:
                yield ecosystem, "", values[0][1]
