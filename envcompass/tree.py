"""Bounded access to individual, known paths inside the selected project."""

from contextlib import contextmanager, ExitStack
import os
from pathlib import Path, PurePosixPath
import stat


MAX_BYTES = 128 * 1024
MAX_WORKFLOWS = 24
MAX_WORKFLOW_ENTRIES = 256
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_DIR = getattr(os, "O_DIRECTORY", 0)
_POSIX_GUARD = (
    bool(_NOFOLLOW and _DIR)
    and os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.scandir in os.supports_fd
)


class Skipped(Exception):
    """A path could not be inspected without exceeding the access policy."""


def _link(info: os.stat_result) -> bool:
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & reparse)


def _parts(rel: str) -> tuple[str, ...]:
    parts = PurePosixPath(rel).parts
    if not parts or any(part in (".", "..", "/") or "\\" in part or ":" in part for part in parts):
        raise Skipped("unsafe relative path")
    return parts


class SafeTree:
    def __init__(self, path: Path):
        # The explicitly chosen root is allowed to be a user-selected symlink.
        self.root = path.resolve(strict=True)
        if not self.root.is_dir():
            raise NotADirectoryError

    @contextmanager
    def _dir_fd(self, parts: tuple[str, ...]):
        with ExitStack() as cleanup:
            fd = os.open(self.root, _DIR | _NOFOLLOW | _CLOEXEC)
            cleanup.callback(os.close, fd)
            for part in parts:
                fd = os.open(part, _DIR | _NOFOLLOW | _CLOEXEC, dir_fd=fd)
                cleanup.callback(os.close, fd)
            yield fd

    def _portable_dir(self, parts: tuple[str, ...]) -> Path:
        current = self.root
        for part in parts:
            current /= part
            info = current.lstat()
            if _link(info) or not stat.S_ISDIR(info.st_mode):
                raise Skipped("linked or non-directory ancestor")
        return current

    @contextmanager
    def _location(self, rel: str):
        parts = _parts(rel)
        if _POSIX_GUARD:
            with self._dir_fd(parts[:-1]) as fd:
                yield parts[-1], {"dir_fd": fd}
        else:
            yield self._portable_dir(parts[:-1]) / parts[-1], {}

    def inspect(self, rel: str) -> str:
        """For .env and lockfiles, return metadata without opening the path."""
        try:
            with self._location(rel) as (name, kwargs):
                info = os.stat(name, follow_symlinks=False, **kwargs)
            return "link" if _link(info) else "file" if stat.S_ISREG(info.st_mode) else "special"
        except FileNotFoundError:
            return "absent"
        except OSError:
            raise Skipped("metadata unavailable or an ancestor is linked") from None

    def read(self, rel: str) -> str | None:
        if rel == ".env" or rel.rsplit("/", 1)[-1].startswith(".env"):
            raise Skipped("environment file content is out of scope")
        try:
            with self._location(rel) as (name, kwargs):
                info = os.stat(name, follow_symlinks=False, **kwargs)
                if _link(info) or info.st_nlink > 1 or not stat.S_ISREG(info.st_mode):
                    raise Skipped("linked or not a regular file")
                if info.st_size > MAX_BYTES:
                    raise Skipped("exceeds 128 KiB per-file limit")
                fd = os.open(name, os.O_RDONLY | _NOFOLLOW | _NONBLOCK | _CLOEXEC | _BINARY, **kwargs)
                with os.fdopen(fd, "rb") as stream:
                    opened = os.fstat(stream.fileno())
                    if not stat.S_ISREG(opened.st_mode) or opened.st_nlink > 1 or not os.path.samestat(info, opened):
                        raise Skipped("file changed while opening")
                    data = stream.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise Skipped("exceeds 128 KiB per-file limit")
            return data.decode("utf-8-sig")
        except FileNotFoundError:
            return None
        except UnicodeDecodeError:
            raise Skipped("not valid UTF-8") from None
        except OSError:
            raise Skipped("could not read file or an ancestor is linked") from None

    def workflows(self) -> tuple[list[str], bool]:
        """Only direct children of the explicitly scoped workflow directory."""
        parts = (".github", "workflows")
        try:
            with ExitStack() as stack:
                folder = (
                    stack.enter_context(self._dir_fd(parts))
                    if _POSIX_GUARD
                    else self._portable_dir(parts)
                )
                iterator = stack.enter_context(os.scandir(folder))
                names = []
                for index, item in enumerate(iterator):
                    if index >= MAX_WORKFLOW_ENTRIES:
                        # Scanning a partial directory would give unstable results.
                        return [], True
                    name = item.name
                    if PurePosixPath(name).suffix in (".yaml", ".yml") and "\\" not in name and ":" not in name:
                        names.append(name)
            names.sort()
            return [f".github/workflows/{name}" for name in names[:MAX_WORKFLOWS]], (
                len(names) > MAX_WORKFLOWS
            )
        except FileNotFoundError:
            return [], False
        except OSError:
            raise Skipped("could not inspect workflow directory or an ancestor is linked") from None
