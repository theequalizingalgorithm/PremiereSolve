"""Fairlight 491-row channel strips and a single stereo main bus."""
import struct
import zlib

from premieresolve.writers.resolve_codec import decode_mixer
from premieresolve.writers.resolve_mixer_defaults import STEREO_BUS, STRIP_ROWS, STUDIO_CLIENTS


_FIXED_BANKS = {24, 28, 758}
_BINDINGS = ((90856, 1112, 1), (92868, 804, 1), (92884, 815, 0), (93780, 1112, 0))


def _channel_order(widths):
    if not widths or any(width not in (1, 2) for width in widths):
        raise ValueError('Fairlight requires mono or stereo strips')
    return tuple((track, side) for track, width in enumerate(widths)
                 for side in ((0,) if width == 1 else (1, 2)))


def studio_model(widths):
    channels = _channel_order(widths)
    data = bytearray(STUDIO_CLIENTS)
    for field, mono, left, right in STRIP_ROWS:
        if field in _FIXED_BANKS:
            cells = (0,) * 48
        elif field == 1112:
            cells = tuple(-1 if side == 2 else track for track, side in channels)
        else:
            values = mono, left, right
            cells = tuple(values[side] for track, side in channels)
        data.extend(struct.pack(f'<3I{len(cells)}i', 1, field, len(cells), *cells))
    bus = bytearray(STEREO_BUS)
    for offset, field, delta in _BINDINGS:
        if struct.unpack_from('<3I', bus, offset) != (1, field, 1):
            raise ValueError('Invalid Fairlight bus schema')
        struct.pack_into('<I', bus, offset + 12, len(widths) + delta)
    data.extend(bus)
    struct.pack_into('<I', data, 8, len(data) - 12)
    return struct.pack('>I', len(data)) + zlib.compress(data)


def verify_studio_model(raw, widths, *, neutral=False):
    channels = _channel_order(widths)
    _, data = decode_mixer(raw, expected_channels=len(channels))
    offset = len(STUDIO_CLIENTS)
    for field, mono, left, right in STRIP_ROWS:
        width = 48 if field in _FIXED_BANKS else len(channels)
        if offset + 12 + 4 * width > len(data) or struct.unpack_from('<3I', data, offset) != (1, field, width):
            raise ValueError('Invalid Fairlight strip row')
        offset += 12
        if field == 1112:
            expected = tuple(value for index, size in enumerate(widths) for value in ((index, -1) if size == 2 else (index,)))
            if struct.unpack_from(f'<{width}i', data, offset) != expected:
                raise ValueError('Invalid Fairlight strip ownership')
        elif neutral or field in (184, 185, 186):
            expected = (0,) * 48 if field in _FIXED_BANKS else tuple((mono, left, right)[side] for track, side in channels)
            if struct.unpack_from(f'<{width}i', data, offset) != expected:
                if field in (184, 185, 186):
                    raise ValueError('Invalid Fairlight stereo pairing')
                raise ValueError(f'Invalid Fairlight strip control {field}')
        offset += 4 * width
    if len(data) - offset != len(STEREO_BUS):
        raise ValueError('Invalid Fairlight bus table length')
    for position, field, delta in _BINDINGS:
        if struct.unpack_from('<4I', data, offset + position) != (1, field, 1, len(widths) + delta):
            raise ValueError('Invalid Fairlight bus binding')
