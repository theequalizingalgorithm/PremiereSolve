"""Read unambiguous MOV/MP4 display dimensions without decoding media frames."""
from pathlib import Path
import struct
from typing import BinaryIO


def _boxes(stream: BinaryIO, start: int, end: int):
    remaining = 4096
    while start < end:
        if end - start < 8 or not remaining:
            raise ValueError("Truncated box")
        remaining -= 1
        stream.seek(start)
        size, kind = struct.unpack(">I4s", stream.read(8))
        if size == 1:
            size, = struct.unpack(">Q", stream.read(8))
        elif size == 0:
            size = end - start
        if size < stream.tell() - start or size > end - start:
            raise ValueError("Invalid box length")
        yield kind, stream.tell(), start + size
        start += size


def local_video_size(path: Path) -> tuple[int, int] | None:
    if path.suffix.lower() not in {".mov", ".mp4", ".m4v"} or not path.is_absolute():
        return None
    try:
        if not path.is_file():
            return None
        with path.open("rb") as stream:
            end = stream.seek(0, 2)
            boxes = _boxes(stream, 0, end)
            movie = next(((start, stop) for kind, start, stop in boxes if kind == b"moov"), None)
            if movie is None:
                return None
            sizes = set()
            for kind, start, stop in _boxes(stream, *movie):
                if kind != b"trak":
                    continue
                for tag, offset, limit in _boxes(stream, start, stop):
                    if tag != b"tkhd" or limit - offset not in (84, 96):
                        continue
                    stream.seek(limit - 44)
                    matrix = struct.unpack(">9i", stream.read(36))
                    width, height = struct.unpack(">II", stream.read(8))
                    if not width or not height:
                        continue
                    if matrix != (65536, 0, 0, 0, 65536, 0, 0, 0, 1 << 30) or (width | height) & 65535:
                        return None
                    sizes.add((width >> 16, height >> 16))
            return sizes.pop() if len(sizes) == 1 else None
    except (ValueError, OSError, struct.error):
        return None
