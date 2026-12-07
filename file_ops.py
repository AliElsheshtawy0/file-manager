"""
file_ops.py - Core file-system operations for the File Management System.

No GUI code lives here, so every function can be tested (and explained in the
report) on its own. Each function is a thin, safe wrapper around the OS file
APIs of Python's standard library (os, shutil, pathlib), which in turn call
system calls such as open(), unlink(), rename(), mkdir() and stat().
"""
from __future__ import annotations

import functools
import mimetypes
import os
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

try:  # optional: move to Recycle Bin / Trash instead of deleting forever
    from send2trash import send2trash
except ImportError:  # pragma: no cover
    send2trash = None

TRASH_AVAILABLE = send2trash is not None
INVALID_NAME_CHARS = set('<>:"/\\|?*')


class FileOpError(Exception):
    """Raised with a user-friendly message when an operation fails."""


@dataclass
class FileInfo:
    name: str
    path: str
    is_dir: bool
    size: int
    kind: str
    modified: datetime
    created: datetime
    permissions: str
    is_hidden: bool


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _friendly(func):
    """Convert low-level OS exceptions into FileOpError with clear messages."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except FileOpError:
            raise
        except PermissionError as e:
            raise FileOpError(f"Permission denied: {e.filename or ''}".strip()) from e
        except FileNotFoundError as e:
            raise FileOpError(f"Not found: {e.filename or ''}".strip()) from e
        except FileExistsError as e:
            raise FileOpError(f"Already exists: {e.filename or ''}".strip()) from e
        except (OSError, shutil.Error) as e:
            raise FileOpError(str(e)) from e

    return wrapper


def format_size(num_bytes: int | None) -> str:
    """Human-readable size, e.g. 1536 -> '1.5 KB'."""
    if num_bytes is None:
        return ""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def validate_name(name: str) -> str:
    """Return a cleaned file/folder name or raise FileOpError."""
    name = (name or "").strip()
    if not name:
        raise FileOpError("Name cannot be empty.")
    if name in (".", ".."):
        raise FileOpError(f"'{name}' is not a valid name.")
    if any(c in INVALID_NAME_CHARS or ord(c) < 32 for c in name):
        raise FileOpError('A name cannot contain any of: < > : " / \\ | ? *')
    if len(name) > 255:
        raise FileOpError("Name is too long (max 255 characters).")
    return name


def _is_hidden(path: Path, st: os.stat_result | None = None) -> bool:
    if path.name.startswith("."):
        return True
    if os.name == "nt":
        try:
            st = st or path.stat()
            return bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN)
        except OSError:
            return False
    return False


def _kind(path: Path, is_dir: bool) -> str:
    if is_dir:
        return "Folder"
    ext = path.suffix
    return f"{ext[1:].upper()} File" if ext else "File"


def _permissions(path: Path, st: os.stat_result) -> str:
    flags = []
    if os.access(path, os.R_OK):
        flags.append("Read")
    if os.access(path, os.W_OK):
        flags.append("Write")
    if os.access(path, os.X_OK):
        flags.append("Execute")
    return f"{', '.join(flags) or 'None'} ({stat.filemode(st.st_mode)})"


def _is_inside(child: Path, parent: Path) -> bool:
    child, parent = child.resolve(), parent.resolve()
    return child == parent or parent in child.parents


def unique_path(dest: Path, is_dir: bool = False) -> Path:
    """Return dest, or 'name - Copy', 'name - Copy (2)', ... if it exists."""
    dest = Path(dest)
    if not os.path.lexists(dest):
        return dest
    stem, suffix = (dest.name, "") if is_dir else (dest.stem, dest.suffix)
    n = 1
    while True:
        label = " - Copy" if n == 1 else f" - Copy ({n})"
        candidate = dest.with_name(f"{stem}{label}{suffix}")
        if not os.path.lexists(candidate):
            return candidate
        n += 1


# --------------------------------------------------------------------------- #
# Information
# --------------------------------------------------------------------------- #
@_friendly
def get_info(path) -> FileInfo:
    """Collect name, type, size, dates and permissions (uses the stat() call)."""
    p = Path(path)
    st = p.stat()
    is_dir = stat.S_ISDIR(st.st_mode)
    created = getattr(st, "st_birthtime", st.st_ctime)
    return FileInfo(
        name=p.name or str(p),
        path=str(p),
        is_dir=is_dir,
        size=0 if is_dir else st.st_size,
        kind=_kind(p, is_dir),
        modified=datetime.fromtimestamp(st.st_mtime),
        created=datetime.fromtimestamp(created),
        permissions=_permissions(p, st),
        is_hidden=_is_hidden(p, st),
    )


@_friendly
def list_dir(path, show_hidden: bool = False) -> list[FileInfo]:
    """List a folder's contents (uses the scandir()/getdents() call)."""
    p = Path(path)
    if not p.is_dir():
        raise FileOpError(f"'{p}' is not a folder.")
    with os.scandir(p) as it:
        entries = list(it)
    items = []
    for entry in entries:
        try:
            info = get_info(entry.path)
        except FileOpError:
            continue  # broken symlink, vanished file, no access ...
        if info.is_hidden and not show_hidden:
            continue
        items.append(info)
    return items


def folder_size(path) -> tuple[int, int]:
    """Total size in bytes and number of files inside a folder (recursive)."""
    total = count = 0
    for root, _dirs, files in os.walk(path, onerror=lambda e: None):
        for name in files:
            fp = os.path.join(root, name)
            try:
                if not os.path.islink(fp):
                    total += os.path.getsize(fp)
                    count += 1
            except OSError:
                pass
    return total, count


# --------------------------------------------------------------------------- #
# Create / delete
# --------------------------------------------------------------------------- #
@_friendly
def create_file(folder, name: str) -> Path:
    name = validate_name(name)
    path = Path(folder) / name
    if os.path.lexists(path):
        raise FileOpError(f"'{name}' already exists in this folder.")
    with open(path, "x"):  # open() with O_CREAT | O_EXCL
        pass
    return path


@_friendly
def create_folder(folder, name: str) -> Path:
    name = validate_name(name)
    path = Path(folder) / name
    if os.path.lexists(path):
        raise FileOpError(f"'{name}' already exists in this folder.")
    os.mkdir(path)  # mkdir() system call
    return path


@_friendly
def delete_item(path, use_trash: bool = True) -> bool:
    """Delete a file or folder. Returns True if it went to the Recycle Bin/Trash."""
    p = Path(path)
    if not os.path.lexists(p):
        raise FileOpError(f"'{p.name}' no longer exists.")
    if use_trash and TRASH_AVAILABLE:
        send2trash(str(p))
        return True
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    else:
        p.unlink()  # unlink() system call
    return False


# --------------------------------------------------------------------------- #
# Copy / move / rename
# --------------------------------------------------------------------------- #
@_friendly
def copy_item(src, dst_dir) -> Path:
    src, dst_dir = Path(src), Path(dst_dir)
    if not os.path.lexists(src):
        raise FileOpError(f"'{src.name}' no longer exists.")
    if not dst_dir.is_dir():
        raise FileOpError(f"'{dst_dir}' is not a folder.")
    if src.is_dir() and _is_inside(dst_dir, src):
        raise FileOpError("You cannot copy a folder into itself.")
    dst = unique_path(dst_dir / src.name, is_dir=src.is_dir())
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst)  # keeps timestamps
    return dst


@_friendly
def move_item(src, dst_dir) -> Path:
    src, dst_dir = Path(src), Path(dst_dir)
    if not os.path.lexists(src):
        raise FileOpError(f"'{src.name}' no longer exists.")
    if not dst_dir.is_dir():
        raise FileOpError(f"'{dst_dir}' is not a folder.")
    if src.parent.resolve() == dst_dir.resolve():
        return src  # already there
    if src.is_dir() and _is_inside(dst_dir, src):
        raise FileOpError("You cannot move a folder into itself.")
    dst = dst_dir / src.name
    if os.path.lexists(dst):
        raise FileOpError(f"'{src.name}' already exists in the destination folder.")
    shutil.move(str(src), str(dst))
    return dst


@_friendly
def rename_item(path, new_name: str) -> Path:
    p = Path(path)
    new_name = validate_name(new_name)
    target = p.with_name(new_name)
    if os.path.lexists(target):
        try:
            same = os.path.samefile(p, target)  # case-only rename on Windows/macOS
        except OSError:
            same = False
        if not same:
            raise FileOpError(f"'{new_name}' already exists in this folder.")
    os.rename(p, target)  # rename() system call
    return target


# --------------------------------------------------------------------------- #
# Open with the default application
# --------------------------------------------------------------------------- #
@_friendly
def open_default(path) -> None:
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])
