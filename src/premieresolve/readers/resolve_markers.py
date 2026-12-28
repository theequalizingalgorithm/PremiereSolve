from __future__ import annotations

import ctypes
import ctypes.util
import json
from fractions import Fraction
from pathlib import Path
import struct
import sys

from premieresolve.model import Marker, Time

_MAX_MARKER_BYTES = 16 * 1024 * 1024
_COLORS = {
    2: "Blue", 4: "Cyan", 8: "Green", 16: "Yellow", 32: "Red",
    64: "Pink", 128: "Purple", 512: "Fuchsia", 1024: "Rose",
    2048: "Lavender", 4096: "Sky", 8192: "Mint", 16384: "Lemon",
    32768: "Sand", 65536: "Cocoa", 131072: "Cream",
}


def read_timeline_markers(
    text: str, rate: Fraction
) -> tuple[tuple[Marker, ...], tuple[str, ...]]:
    if len(text) > _MAX_MARKER_BYTES * 2:
        raise ValueError("marker blob exceeds size limit")
    try:
        data = bytes.fromhex(text)
    except ValueError as exc:
        raise ValueError("marker blob is not hexadecimal") from exc
    blob = _blob_data(data)
    if len(blob) < 9:
        raise ValueError("marker blob envelope is truncated")
    version, length = struct.unpack_from(">II", blob)
    if version != 10001 or length != len(blob) - 8 or blob[8] != 0x81:
        raise ValueError("unsupported marker blob envelope")
    payload = _decompress(blob[9:])
    outer = _fields(payload)
    if len(outer) != 1 or outer[0][:2] != (2, 2):
        raise ValueError("unsupported marker container")
    entries = _fields(outer[0][2])
    markers: list[Marker] = []
    warnings: list[str] = []
    for number, wire, entry in entries:
        if (number, wire) != (2, 2):
            raise ValueError("unsupported marker entry")
        parts = _fields(entry)
        if len(parts) != 2 or [part[:2] for part in parts] != [(1, 2), (2, 2)]:
            raise ValueError("unsupported marker position or data")
        position = _fields(parts[0][2])
        if len(position) != 1 or position[0][:2] != (1, 0):
            raise ValueError("unsupported marker position")
        encoded_frame = position[0][2]
        frame = (encoded_frame >> 1) ^ -(encoded_frame & 1)
        wrapped = parts[1][2]
        if len(wrapped) < 8:
            raise ValueError("marker data is truncated")
        version, length = struct.unpack_from(">II", wrapped)
        if version != 2 or length != len(wrapped) - 8:
            raise ValueError("unsupported marker data envelope")
        contents = _fields(wrapped[8:])
        if len(contents) != 1 or contents[0][:2] != (1, 2):
            raise ValueError("unsupported marker data")
        body = _fields(contents[0][2])
        if not body or body[0][:2] != (1, 0):
            raise ValueError("marker color is missing")
        color_code = body[0][2]
        color = _COLORS.get(color_code)
        if color is None:
            warnings.append(f"Resolve marker color code {color_code} is not mapped.")
        strings: list[str] = []
        custom_data: str | None = None
        for field, kind, value in body[1:]:
            if (field, kind) == (3, 2):
                try:
                    strings.append(value.decode("utf-8"))
                except UnicodeDecodeError as exc:
                    raise ValueError("marker text is not UTF-8") from exc
            elif (field, kind) == (6, 2):
                if custom_data is not None:
                    raise ValueError("marker has duplicate custom data")
                try:
                    custom_data = value.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise ValueError("marker custom data is not UTF-8") from exc
            else:
                warnings.append(f"Resolve marker field {field} is not preserved.")
        if len(strings) != 3:
            raise ValueError("unsupported marker text fields")
        note, duration_text, name = strings
        if not duration_text.isascii() or not duration_text.isdecimal():
            raise ValueError("marker duration is invalid")
        duration = int(duration_text)
        if duration < 1:
            raise ValueError("marker duration must be positive")
        metadata = {}
        if custom_data:
            try:
                decoded = json.loads(custom_data)
                if isinstance(decoded, dict) and isinstance(decoded.get('DVAMarker'), dict):
                    metadata = decoded['DVAMarker']
            except (ValueError, RecursionError):
                pass
            if not metadata:
                warnings.append('Resolve marker custom data retained; other applications may not interpret it.')
        markers.append(Marker(
            time=Time.at_rate(frame, rate),
            name=name,
            comment=note or None,
            color=color,
            duration=Time.at_rate(duration, rate),
            custom_data=custom_data,
            native_type=metadata.get('mType') if isinstance(metadata.get('mType'), str) else None,
            location=metadata.get('mLocation') if isinstance(metadata.get('mLocation'), str) else None,
            target=metadata.get('mTarget') if isinstance(metadata.get('mTarget'), str) else None,
        ))
    return tuple(markers), tuple(dict.fromkeys(warnings))


def _blob_data(data: bytes) -> bytes:
    if len(data) < 37:
        raise ValueError("marker dictionary is truncated")
    version, count, key_length = struct.unpack_from(">III", data)
    if version != 1 or count != 1 or key_length != 16:
        raise ValueError("unsupported marker dictionary")
    if data[12:28] != "BlobData".encode("utf-16-be"):
        raise ValueError("marker dictionary has no BlobData")
    value_type, subtype, length = struct.unpack_from(">IBI", data, 28)
    if value_type != 12 or subtype != 0 or length != len(data) - 37:
        raise ValueError("unsupported marker dictionary value")
    return data[37:]


def _load_first_library(candidates: list[str]) -> ctypes.CDLL:
    errors: list[OSError] = []
    for candidate in candidates:
        try:
            return ctypes.CDLL(candidate)
        except OSError as exc:
            errors.append(exc)
    raise ValueError("Zstandard library could not be loaded") from errors[-1]


def _zstd_library_candidates() -> list[str]:
    candidates = []
    library = ctypes.util.find_library("zstd")
    if library:
        candidates.append(library)
    # PyInstaller places bundled dylibs in the frozen app's support directory.
    bundle_dir = getattr(sys, "_MEIPASS", None)
    if bundle_dir:
        candidates.extend(str(path) for path in sorted(Path(bundle_dir).glob("libzstd*.dylib")))
    return candidates


def _decompress(data: bytes) -> bytes:
    if not data.startswith(b"\x28\xb5\x2f\xfd"):
        raise ValueError("data is not a Zstandard frame")
    try:
        import zstandard
    except ImportError:
        return _decompress_with_library(data)
    try:
        return zstandard.ZstdDecompressor().decompress(data, max_output_size=_MAX_MARKER_BYTES)
    except zstandard.ZstdError as exc:
        raise ValueError("Zstandard decompression failed or exceeded size limit") from exc


def _library_decoder():
    candidates = _zstd_library_candidates()
    if not candidates:
        raise ValueError("Zstandard library is unavailable")
    try:
        zstd = _load_first_library(candidates)
        decompress = zstd.ZSTD_decompress
        is_error = zstd.ZSTD_isError
    except (OSError, AttributeError) as exc:
        raise ValueError("Zstandard library could not be loaded") from exc
    decompress.argtypes = (
        ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t
    )
    decompress.restype = ctypes.c_size_t
    is_error.argtypes = (ctypes.c_size_t,)
    is_error.restype = ctypes.c_uint
    output = ctypes.create_string_buffer(_MAX_MARKER_BYTES)

    def decode(data: bytes) -> bytes:
        result = decompress(output, len(output), data, len(data))
        if is_error(result):
            raise ValueError("Zstandard decompression failed or exceeded size limit")
        return output[:result]

    return decode


def _decompress_with_library(data: bytes) -> bytes:
    return _library_decoder()(data)


def _fields(data: bytes) -> list[tuple[int, int, int | bytes]]:
    fields: list[tuple[int, int, int | bytes]] = []
    offset = 0

    def varint() -> int:
        nonlocal offset
        value = 0
        for shift in range(0, 70, 7):
            if offset >= len(data):
                raise ValueError("truncated marker varint")
            byte = data[offset]
            offset += 1
            if shift == 63 and byte > 1:
                raise ValueError("marker varint exceeds 64 bits")
            value |= (byte & 0x7f) << shift
            if byte < 0x80:
                return value
        raise ValueError("invalid marker varint")

    while offset < len(data):
        if len(fields) >= 100_000:
            raise ValueError("marker field count exceeds limit")
        tag = varint()
        number, wire = tag >> 3, tag & 7
        if not number:
            raise ValueError("invalid marker field number")
        if wire == 0:
            value: int | bytes = varint()
        elif wire == 2:
            length = varint()
            if length > len(data) - offset:
                raise ValueError("truncated marker field")
            value = data[offset:offset + length]
            offset += length
        else:
            raise ValueError(f"unsupported marker wire type {wire}")
        fields.append((number, wire, value))
    return fields
