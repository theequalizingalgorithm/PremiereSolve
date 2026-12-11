from __future__ import annotations

from pathlib import Path
import struct
import zlib

ROOT = Path(__file__).resolve().parents[1]
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data)) + kind + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _read_rgba(path: Path) -> tuple[int, int, bytes]:
    data = path.read_bytes()
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError(f"Not a PNG: {path}")
    offset = len(PNG_SIGNATURE)
    compressed = bytearray()
    width = height = 0
    while offset < len(data):
        length = struct.unpack_from(">I", data, offset)[0]
        kind = data[offset + 4:offset + 8]
        payload = data[offset + 8:offset + 8 + length]
        checksum = struct.unpack_from(">I", data, offset + 8 + length)[0]
        if zlib.crc32(kind + payload) & 0xFFFFFFFF != checksum:
            raise ValueError(f"Invalid PNG checksum in {path}")
        offset += length + 12
        if kind == b"IHDR":
            width, height, depth, color, compression, filtering, interlace = struct.unpack(
                ">IIBBBBB", payload
            )
            if (depth, color, compression, filtering, interlace) != (8, 6, 0, 0, 0):
                raise ValueError("Icon source must be a non-interlaced 8-bit RGBA PNG")
        elif kind == b"IDAT":
            compressed.extend(payload)
        elif kind == b"IEND":
            break
    if not width or not height or not compressed:
        raise ValueError("Icon PNG is missing required image data")
    raw = zlib.decompress(compressed)
    stride = width * 4
    if len(raw) != (stride + 1) * height:
        raise ValueError("Unexpected PNG image size")
    decoded = bytearray()
    previous = bytearray(stride)
    for row in range(height):
        start = row * (stride + 1)
        filter_type = raw[start]
        scanline = bytearray(raw[start + 1:start + 1 + stride])
        for i in range(stride):
            left = scanline[i - 4] if i >= 4 else 0
            above = previous[i]
            upper_left = previous[i - 4] if i >= 4 else 0
            if filter_type == 0:
                predictor = 0
            elif filter_type == 1:
                predictor = left
            elif filter_type == 2:
                predictor = above
            elif filter_type == 3:
                predictor = (left + above) // 2
            elif filter_type == 4:
                p = left + above - upper_left
                distances = (abs(p - left), abs(p - above), abs(p - upper_left))
                predictor = (left, above, upper_left)[distances.index(min(distances))]
            else:
                raise ValueError(f"Unsupported PNG filter {filter_type}")
            scanline[i] = (scanline[i] + predictor) & 255
        decoded.extend(scanline)
        previous = scanline
    return width, height, bytes(decoded)


def _resize_png(width: int, height: int, pixels: bytes, size: int) -> bytes:
    scale = size / max(width, height)
    scaled_width = max(1, round(width * scale))
    scaled_height = max(1, round(height * scale))
    x_offset = (size - scaled_width) // 2
    y_offset = (size - scaled_height) // 2
    x_indices = [min(width - 1, x * width // scaled_width) for x in range(scaled_width)]
    raw = bytearray()
    for y in range(size):
        raw.append(0)
        if not y_offset <= y < y_offset + scaled_height:
            raw.extend(bytes(size * 4))
            continue
        source_y = (y - y_offset) * height // scaled_height
        raw.extend(bytes(x_offset * 4))
        for source_x in x_indices:
            i = (source_y * width + source_x) * 4
            raw.extend(pixels[i:i + 4])
        raw.extend(bytes((size - x_offset - scaled_width) * 4))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        PNG_SIGNATURE + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + _chunk(b"IEND", b"")
    )


def main() -> None:
    width, height, pixels = _read_rgba(ROOT / "assets" / "premieresolve-icon.png")
    sizes = (16, 32, 48, 64, 128, 256, 512, 1024)
    images = {size: _resize_png(width, height, pixels, size) for size in sizes}

    ico_sizes = (16, 32, 48, 64, 128, 256)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(ico_sizes)))
    offset = 6 + 16 * len(ico_sizes)
    for size in ico_sizes:
        image = images[size]
        dimension = size if size < 256 else 0
        directory.extend(struct.pack("<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(image), offset))
        offset += len(image)
    (ROOT / "assets" / "premieresolve.ico").write_bytes(
        bytes(directory) + b"".join(images[size] for size in ico_sizes)
    )

    types = (
        (b"icp4", 16), (b"icp5", 32), (b"icp6", 64), (b"ic07", 128),
        (b"ic08", 256), (b"ic09", 512), (b"ic10", 1024),
        (b"ic11", 32), (b"ic12", 64), (b"ic13", 256), (b"ic14", 512),
    )
    chunks = b"".join(kind + struct.pack(">I", len(images[size]) + 8) + images[size] for kind, size in types)
    (ROOT / "assets" / "premieresolve.icns").write_bytes(
        b"icns" + struct.pack(">I", len(chunks) + 8) + chunks
    )


if __name__ == "__main__":
    main()
