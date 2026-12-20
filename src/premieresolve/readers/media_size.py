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


def local_video_samples(path: Path) -> int | None:
    """Count samples only for an unambiguous, non-fragmented video track."""
    try:
        with path.open('rb') as stream:
            roots = list(_boxes(stream, 0, stream.seek(0, 2)))
            if any(tag == b'moof' for tag, _, _ in roots):
                return None
            movie, = [(start, end) for tag, start, end in roots if tag == b'moov']
            counts = []
            for tag, start, end in _boxes(stream, *movie):
                if tag != b'trak':
                    continue
                media = [(left, right) for kind, left, right in _boxes(stream, start, end) if kind == b'mdia']
                if not media:
                    continue
                entries = list(_boxes(stream, *media[0]))
                handler, = [left for kind, left, right in entries if kind == b'hdlr' and right - left >= 12]
                stream.seek(handler + 8)
                if stream.read(4) != b'vide':
                    continue
                for target in (b'minf', b'stbl'):
                    bounds, = [(left, right) for kind, left, right in entries if kind == target]
                    entries = list(_boxes(stream, *bounds))
                offset, limit = next((left, right) for kind, left, right in entries if kind == b'stsz')
                if limit - offset < 12:
                    return None
                stream.seek(offset)
                flags, size, count = struct.unpack('>III', stream.read(12))
                if flags or not count or limit - offset != 12 + (0 if size else 4 * count):
                    return None
                counts.append(count)
            return counts[0] if len(counts) == 1 else None
    except (OSError, ValueError, StopIteration, struct.error):
        return None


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
