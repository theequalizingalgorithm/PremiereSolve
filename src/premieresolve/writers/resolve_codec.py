"""Binary fields used in Resolve media and sequence XML records."""
import struct
from datetime import datetime
from fractions import Fraction
from pathlib import PurePosixPath, PureWindowsPath


def _sized(data: bytes) -> bytes:
    return struct.pack('>I', len(data)) + data


def _display_variant(value):
    if isinstance(value, dict):
        return struct.pack('>IB', 8, 0) + _map(value, display=True)
    if isinstance(value, float):
        rounded, = struct.unpack('>f', struct.pack('>f', value))
        return struct.pack('>IBd', 135, 0, rounded)
    raise ValueError('Invalid Resolve display value')


def dictionary(**values) -> bytes:
    return struct.pack('>I', 1) + _map(values)


def _map(values, *, display=False):
    result = bytearray(struct.pack('>I', len(values)))
    order = int if all(key.isdecimal() for key in values) else str
    for key in sorted(values, key=order, reverse=True):
        value = values[key]
        result.extend(_sized(key.encode('utf-16-be')))
        if isinstance(value, (list, tuple)):
            kind = 9
            payload = struct.pack('>I', len(value)) + b''.join(_display_variant(entry) for entry in value)
        elif display and isinstance(value, float):
            result.extend(_display_variant(value))
            continue
        elif value is None:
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
        elif key in ('Type', 'SampleRate', 'BitDepth'):
            kind, payload = 3, struct.pack('>I', value)
        elif key in ('Duration', 'ProjectDbMigrationState', 'LastModTimeForCache') or not -(2**31) <= value < 2**31:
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


def _compress(payload):
    try:
        import zstandard
    except ImportError:
        try:
            from compression import zstd
        except ImportError:
            return None
        return zstd.compress(payload)
    return zstandard.ZstdCompressor().compress(payload)


def envelope(payload: bytes, version: int = 2, *, compress=False) -> bytes:
    if compress and (compressed := _compress(payload)) is not None:
        return struct.pack('>I', version) + _sized(b'\x81' + compressed)
    return struct.pack('>I', version) + _sized(b'\x80' + payload)


def channel_vector(identity, indices, *, explicit_zero=False):
    return dictionary(**{str(slot): dictionary(MediaRef=identity, **({'ChannelIdx': index} if index or explicit_zero else {}))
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
    compressed = _compress(payload)
    if compressed is None:
        raise ValueError('Timeline markers require zstandard')
    return dictionary(BlobData=struct.pack('>I', 10001) + _sized(b'\x81' + compressed))


XAVC_VIDEO_CODECS = frozenset(('xavc_intra', 'xavc_intraRaw', 'xavcRaw'))


def media_path(path: str):
    source = PureWindowsPath(path) if PureWindowsPath(path).drive else PurePosixPath(path)
    if not source.is_absolute() or not source.name or '\0' in path:
        raise ValueError('Resolve requires an absolute media file path')
    return source


def locator(path: str, *, video_id=None, embedded=False, codec=None, audio_codec=None) -> str:
    source = media_path(path)
    values = {1: str(source.parent).encode(), 2: source.name.encode(), 15: 12, 16: 100,
              18: 16384 if video_id or embedded else 32768}
    if embedded and audio_codec:
        values[5] = audio_codec.encode('ascii')
    if video_id:
        values.update({6: source.name.encode(), 7: video_id.encode()})
        if codec:
            values[5] = codec.encode('ascii')
    if (video_id and codec in XAVC_VIDEO_CODECS) or (embedded and codec == 'xavc_intra'):
        values[18] = 16396
    return envelope(fields(values)).hex()


def _verify_mixer_channels(data, offset, expected_channels):
    if len(data) - offset < 56 or struct.unpack_from('<3I', data, offset) != (0, 1, 0x70000):
        raise ValueError('Unsupported Fairlight channel model')
    offset += 52
    for table in ('processor', 'port'):
        if offset + 4 > len(data):
            raise ValueError('Truncated Fairlight name table')
        count, = struct.unpack_from('<I', data, offset)
        offset += 4
        identities = set()
        for _ in range(count):
            if offset + 8 > len(data):
                raise ValueError('Truncated Fairlight name record')
            identity, length = struct.unpack_from('<II', data, offset)
            offset += 8 + length
            if identity in identities or offset > len(data):
                raise ValueError(f'Invalid Fairlight {table} record')
            identities.add(identity)
    offset += 8
    parameters = set()
    while True:
        if offset + 12 > len(data):
            raise ValueError('Truncated Fairlight channel table')
        version, index, width = struct.unpack_from('<3I', data, offset)
        if (version, index) == (1, 24):
            if not {1, 2, 3, 4, 18} <= parameters or offset + 12 + 4 * width > len(data):
                raise ValueError('Incomplete Fairlight channel table')
            return
        offset += 12 + 4 * width
        if version != 1 or not 0 < index < 24 or width != expected_channels or offset > len(data):
            raise ValueError('Fairlight channel width does not match audio track layout')
        parameters.add(index)


def mixer_sections(raw: bytes, *, expected_channels=None) -> tuple[str, ...]:
    """Validate the compressed Resolve studio model and its versioned client table."""
    return decode_mixer(raw, expected_channels=expected_channels)[0]


def decode_mixer(raw: bytes, *, expected_channels=None) -> tuple[tuple[str, ...], bytes]:
    import zlib

    size = int.from_bytes(raw[:4], 'big')
    if not 68 <= size <= 16 * 1024 * 1024:
        raise ValueError('Invalid Fairlight model length')
    decoder = zlib.decompressobj()
    try:
        data = decoder.decompress(raw[4:], size + 1)
    except zlib.error as exc:
        raise ValueError('Invalid Fairlight model compression') from exc
    if not decoder.eof or decoder.unused_data or len(data) != size:
        raise ValueError('Truncated or trailing Fairlight model data')
    header = struct.unpack_from('<5I', data)
    if header != (0x77668866, 1, size - 12, 0x98745612, 1):
        raise ValueError('Invalid Fairlight model header')
    offset = 20
    sections = []
    while offset + 48 <= size:
        label, version, magic, flag, length = struct.unpack_from('<32s4I', data, offset)
        name = label.rstrip(b'\0').decode('ascii')
        if name == 'LastClient':
            if version or magic != 0x11223344 or not sections or offset + 48 >= size:
                raise ValueError('Invalid Fairlight client boundary')
            if expected_channels is not None:
                _verify_mixer_channels(data, offset + 48, expected_channels)
            return tuple(sections), data
        if not name or name in sections or magic != 0x77668866 or flag != 1:
            raise ValueError('Invalid Fairlight client record')
        sections.append(name)
        offset += 48 + length
    raise ValueError('Missing Fairlight client boundary')


def selector(channels: tuple[int, ...], *, discrete=False) -> bytes:
    words = [((channel + 1) << 14) | 1 if discrete else 0x4001 + channel for channel in channels]
    vector = struct.pack(f'>{2 + len(words)}I', 2, len(words), *words)
    layout = 256 + len(words) if len(words) > 2 else int(len(words) == 1)
    return dictionary(ChannelsBA=vector, AudioType=layout)
