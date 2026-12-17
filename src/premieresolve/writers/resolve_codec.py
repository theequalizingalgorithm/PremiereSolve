"""Binary fields used in Resolve media and sequence XML records."""
import struct
from datetime import datetime
from fractions import Fraction
from pathlib import PurePosixPath, PureWindowsPath


def _sized(data: bytes) -> bytes:
    return struct.pack('>I', len(data)) + data


def dictionary(**values) -> bytes:
    result = bytearray(struct.pack('>II', 1, len(values)))
    for key, value in sorted(values.items(), reverse=True):
        result.extend(_sized(key.encode('utf-16-be')))
        if value is None:
            kind, payload = 12, struct.pack('>I', 0xffffffff)
        elif isinstance(value, datetime):
            day = value.toordinal() + 1721425
            millis = ((value.hour * 60 + value.minute) * 60 + value.second) * 1000 + value.microsecond // 1000
            kind, payload = 16, struct.pack('>IIb', day, millis, -1)
        elif isinstance(value, bytes):
            kind, payload = 12, _sized(value)
        elif isinstance(value, str):
            kind, payload = 10, _sized(value.encode('utf-16-be'))
        elif isinstance(value, bool):
            kind, payload = 1, bytes([value])
        elif isinstance(value, float):
            kind, payload = 6, struct.pack('>d', value)
        elif key == 'ProjectFeatures':
            kind, payload = 5, struct.pack('>Q', value)
        elif key in ('Type', 'SampleRate'):
            kind, payload = 3, struct.pack('>I', value)
        elif key in ('Duration', 'ProjectDbMigrationState') or not -(2**31) <= value < 2**31:
            kind, payload = 4, struct.pack('>q', value)
        else:
            kind, payload = 2, struct.pack('>i', value)
        result.extend(struct.pack('>IB', kind, 0) + payload)
    return bytes(result)


def _varint(value: int) -> bytes:
    if value < 0:
        raise ValueError('Negative unsigned Resolve field')
    result = bytearray()
    while value >= 128:
        result.append(128 | (value & 127))
        value >>= 7
    result.append(value)
    return bytes(result)


def fields(values: dict[int, int | bytes]) -> bytes:
    result = bytearray()
    for number, value in sorted(values.items()):
        if isinstance(value, bytes):
            result.extend(_varint(number * 8 + 2) + _varint(len(value)) + value)
        else:
            result.extend(_varint(number * 8) + _varint(value))
    return bytes(result)


def envelope(payload: bytes, version: int = 2) -> bytes:
    return struct.pack('>I', version) + _sized(b'\x80' + payload)


def channel_vector(identity, indices):
    return dictionary(**{str(slot): dictionary(MediaRef=identity, **({'ChannelIdx': index} if index else {}))
                         for slot, index in enumerate(indices)})


def timeline_media(identity, extents, multicam_channels=None):
    channels = channel_vector(identity, range(multicam_channels or 2))
    output = dictionary(Type=256 + multicam_channels if multicam_channels else 0,
                        MediaExtents=extents, ChannelVecBA=channels)
    source = fields({1: fields({6: 4}), 5: dictionary(**{'0': output})})
    return envelope(fields({1: fields({1: source, 2: struct.pack('>qq', 5, -1)})}))


def output_setup(width, height, rate):
    if rate not in (24, Fraction(24000, 1001)):
        raise ValueError('Unsupported Resolve sequence setup rate')
    fractional = int(rate != 24)
    geometry = struct.pack('>4Q', width, height, 0, 0) + struct.pack('<f', 1)
    return (struct.pack('>11Q', 5, 43 + fractional, 0, 0, 0, 0, 0, 10, 0, 0, 0) + geometry +
            struct.pack('>8q', -1, 1, 545, 0, 0, 0, 0, 0) + struct.pack('<ff', .5, .5))


def sequence_setup(width, height, rate):
    output = output_setup(width, height, rate)
    geometry = struct.pack('>4Q', width, height, 0, 0) + struct.pack('<f', 1)
    timing = (struct.pack('>Q', 6) + geometry +
              struct.pack('>7q', int(rate), 0, -1, int(rate != 24), -2, 1, 0))
    options = fields({2: 14, 3: 0, 4: 14, 45: 2, 48: 4, 52: 1})
    return struct.pack('>3Q', 3, 0, 0) + b''.join(
        struct.pack('>Q', len(block)) + block for block in (timing, output, options))


def sequence_version(width, height, revision):
    aspect = struct.pack('<f', 1)
    geometry = (fields({1: width, 2: height}) + b'\x1d' + aspect + fields({4: width, 5: height})
                + b'\x35' + aspect + fields({7: width, 8: height, 9: 0xffffffff}))
    graph = fields({2: 1, 3: geometry, 12: revision})
    return b'\x80' + fields({1: graph, 2: 1, 4: revision})


def marker_blob(markers, rate):
    from premieresolve.readers.resolve_markers import _COLORS

    colors = {name.casefold(): code for code, name in _COLORS.items()}
    entries = bytearray()
    for marker in sorted(markers, key=lambda item: item.time.seconds):
        frame = marker.time.in_rate(rate)
        duration = marker.duration.in_rate(rate) if marker.duration else 1
        if frame.denominator != 1 or duration.denominator != 1:
            raise ValueError('Timeline marker requires a whole-frame position and duration')
        position = int(frame) * 2 if frame >= 0 else -int(frame) * 2 - 1
        body = fields({1: colors.get((marker.color or 'Blue').casefold(), 2)})
        for text in (marker.comment or '', str(max(1, duration)), marker.name):
            body += fields({3: text.encode('utf-8')})
        if marker.custom_data is not None:
            body += fields({6: marker.custom_data.encode('utf-8')})
        wrapped = struct.pack('>I', 2) + _sized(fields({1: body}))
        entries.extend(fields({2: fields({1: fields({1: position}), 2: wrapped})}))
    payload = fields({2: bytes(entries)})
    try:
        import zstandard
    except ImportError:
        try:
            from compression import zstd
        except ImportError as exc:
            raise ValueError('Timeline markers require zstandard') from exc
        compressed = zstd.compress(payload)
    else:
        compressed = zstandard.ZstdCompressor().compress(payload)
    return dictionary(BlobData=struct.pack('>I', 10001) + _sized(b'\x81' + compressed))


def locator(path: str, *, video_id=None, embedded=False) -> str:
    source = PureWindowsPath(path) if PureWindowsPath(path).drive else PurePosixPath(path)
    if not source.is_absolute() or not source.name or '\0' in path:
        raise ValueError('Resolve requires an absolute media file path')
    values = {1: str(source.parent).encode(), 2: source.name.encode(), 15: 12, 16: 100,
              18: 16384 if video_id or embedded else 32768}
    if video_id:
        values.update({6: source.name.encode(), 7: video_id.encode()})
    return envelope(fields(values)).hex()


def selector(channels: tuple[int, ...], *, discrete=False) -> bytes:
    words = [((channel + 1) << 14) | 1 if discrete else 0x4001 + channel for channel in channels]
    vector = struct.pack(f'>{2 + len(words)}I', 2, len(words), *words)
    return dictionary(ChannelsBA=vector, AudioType=int(len(words) == 1))
