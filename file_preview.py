"""Bounded, read-only previews. Rendering stays on the Tk thread."""
import codecs
import os
import re
import stat
import struct
from pathlib import Path

TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".tsv", ".log", ".ini", ".json", ".xml",
                   ".yaml", ".yml", ".py", ".html", ".css", ".js"}
IMAGE_EXTENSIONS = {".png": "png", ".gif": "gif"}
TEXT_LIMIT = 32 * 1024
IMAGE_LIMIT = 4 * 1024 * 1024


def read_preview(path):
    """Return a display kind and plain text or validated raster bytes."""
    path = Path(path)
    ext = path.suffix.lower()
    image_format = IMAGE_EXTENSIONS.get(ext)
    if ext not in TEXT_EXTENSIONS and image_format is None:
        return "message", "Preview unavailable for this file type."

    limit = IMAGE_LIMIT if image_format else TEXT_LIMIT
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            return "message", "Preview requires a regular file."
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) |
                     getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return "message", "Preview requires a regular file."
            data = stream.read(limit + 1)
    except OSError:
        return "message", "This file could not be read."

    if image_format:
        if len(data) > limit:
            return "message", "This image is too large to preview."
        if image_format == "png" and data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR") and len(data) >= 24:
            width, height = struct.unpack_from(">II", data, 16)
        elif image_format == "gif" and data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
            width, height = struct.unpack_from("<HH", data, 6)
        else:
            return "message", "This image could not be previewed."
        if not (0 < width <= 2048 and 0 < height <= 2048):
            return "message", "This image is too large to preview."
        # Tk's GIF decoder also uses the frame descriptor dimensions. Limit
        # those before passing the data to Tk.
        if image_format == "gif" and not _gif_frame_fits(data, width, height):
            return "message", "This image could not be previewed."
        return image_format, data

    truncated = len(data) > limit
    encoding = "utf-16" if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
    try:
        content = codecs.getincrementaldecoder(encoding)().decode(data[:limit], final=not truncated)
    except UnicodeError:
        return "message", "This file is not supported plain text."
    if "\0" in content:
        return "message", "This file is not supported plain text."
    content = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", "\ufffd", content)
    if truncated:
        content += "\n\n[Preview truncated]"
    return "text", content


def _gif_frame_fits(data, width, height):
    if len(data) < 13:
        return False
    flags = data[10]
    pos = 13 + (3 * (2 << (flags & 7)) if flags & 128 else 0)
    while pos < len(data):
        if data[pos] == 0x2c and pos + 10 <= len(data):
            x, y, frame_width, frame_height = struct.unpack_from("<HHHH", data, pos + 1)
            return 0 < frame_width <= width - x and 0 < frame_height <= height - y
        if data[pos] != 0x21:
            break
        pos += 2
        while pos < len(data) and data[pos]:
            pos += data[pos] + 1
        pos += 1
    return False
