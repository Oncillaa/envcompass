"""A deliberately bounded grammar for stable release declarations.

Versions are represented as intervals. A minor-channel pin such as 3.12
can overlap 3.12.4 without claiming that every 3.12 patch is compatible.
"""

import re

_BASE = 10**6
_LIMIT = _BASE**3
_ALL = [(0, _LIMIT)]
Interval = tuple[int, int]
Intervals = list[Interval]


def _parts(raw: str) -> tuple[int, ...] | None:
    if re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){0,2}", raw):
        return tuple(int(part) for part in raw.split("."))
    return None


def _bounds(parts: tuple[int, ...]) -> Interval:
    value = sum(number * _BASE ** (2 - index) for index, number in enumerate(parts))
    return value, value + _BASE ** (3 - len(parts))


def _part_prefix(raw: str) -> tuple[int, ...] | None:
    """Parse numeric components with optional terminal wildcards."""
    if raw in ("x", "X", "*"):
        return ()
    prefix = re.fullmatch(r"([0-9.]+)(\.(?:x|X|\*)){1,2}", raw)
    if prefix:
        parts = _parts(prefix[1])
        if parts is not None and len(raw.split(".")) <= 3:
            return parts
        return None
    return _parts(raw)


def _intersect(a: Intervals, b: Intervals) -> Intervals:
    return [(max(i, m), min(j, n)) for i, j in a for m, n in b if max(i, m) < min(j, n)]


def overlaps(a: Intervals, b: Intervals) -> bool:
    return any(max(i, m) < min(j, n) for i, j in a for m, n in b)


def pin(raw: str) -> Intervals | None:
    """Recognize only a numeric release or a minor/major channel."""
    parts = _parts(raw.strip().removeprefix("v"))
    return [_bounds(parts)] if parts is not None else None


def python_range(raw: str) -> Intervals | None:
    """Stable-release subset of PEP 440: no epochs, prereleases or local versions."""
    if not raw or len(raw) > 160 or len(raw.split(",")) > 12:
        return None
    result = _ALL
    for term in raw.split(","):
        match = re.fullmatch(r"\s*(~=|==|!=|>=|<=|>|<)\s*([0-9.]+)(\.\*)?\s*", term)
        if not match:
            return None
        op, numeric, wildcard = match.groups()
        parts = _parts(numeric)
        if parts is None or (wildcard and op not in ("==", "!=")):
            return None
        lo, prefix_hi = _bounds(parts)
        hi = prefix_hi if wildcard else lo + 1
        if op == "~=":
            if len(parts) < 2:
                return None
            section = [(lo, _bounds(parts[:-1])[1])]
        else:
            section = {
                "==": [(lo, hi)],
                "!=": [(0, lo), (hi, _LIMIT)],
                ">": [(lo + 1, _LIMIT)],
                ">=": [(lo, _LIMIT)],
                "<": [(0, lo)],
                "<=": [(0, lo + 1)],
            }[op]
        result = _intersect(result, section)
    return result


def _node_term(op: str, raw: str) -> Intervals | None:
    parts = _part_prefix(raw.removeprefix("v"))
    if parts is None:
        return None
    lo, hi = _bounds(parts)
    if not parts:
        return [] if op in ("<", ">") else _ALL
    if op == "^":
        first_nonzero = next((i + 1 for i, value in enumerate(parts) if value), len(parts))
        return [(lo, _bounds(parts[:first_nonzero])[1])]
    if op == "~":
        return [(lo, _bounds(parts[:2])[1])]
    return {
        "": [(lo, hi)],
        "=": [(lo, hi)],
        ">": [(hi, _LIMIT)],
        ">=": [(lo, _LIMIT)],
        "<": [(0, lo)],
        "<=": [(0, hi)],
    }[op]


def node_range(raw: str) -> Intervals | None:
    """Stable npm semver subset, including OR, comparator sets and hyphen ranges."""
    if len(raw) > 160:
        return None
    branches = raw.split("||")
    if len(branches) > 8:
        return None
    result = []
    for branch in branches:
        branch = branch.strip()
        # A completely empty npm range matches anything; reject dangling ORs.
        if not branch:
            return _ALL if len(branches) == 1 else None
        hyphen = re.fullmatch(r"(\S+)\s+-\s+(\S+)", branch)
        if hyphen:
            left = _part_prefix(hyphen[1].removeprefix("v"))
            right = _part_prefix(hyphen[2].removeprefix("v"))
            if left is None or right is None:
                return None
            low, high = _bounds(left)[0], _bounds(right)[1]
            if low < high:
                result.append((low, high))
            continue
        terms = re.sub(r"([<>=~^])\s+", r"\1", branch).split()
        if len(terms) > 12:
            return None
        section = _ALL
        for term in terms:
            match = re.fullmatch(r"(>=|<=|[<>=~^])?(v?(?:[0-9xX*]+(?:\.[0-9xX*]+){0,2}))", term)
            if not match:
                return None
            scope = _node_term(match[1] or "", match[2])
            if scope is None:
                return None
            section = _intersect(section, scope)
        result.extend(section)
    return result
