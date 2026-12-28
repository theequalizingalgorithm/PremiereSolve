from __future__ import annotations

import struct
from pathlib import PurePosixPath, PureWindowsPath

from premieresolve.model import AudioSourceReference
from premieresolve.readers.resolve_markers import _decompress, _fields

_MAX_BLOB = 16 * 1024 * 1024
_Value = int | float | str | bytes | None


LINKED_SELECTOR_FLAG = 0x20000000
_SELECTOR_GROUP_SHIFT = 14
_SELECTOR_LOCAL_MASK = 0x3FFF


def read_custom_audio_groups(
    text: str, media_by_info_id: dict[str, str]
) -> tuple[dict[int, AudioSourceReference], ...]:
    """Return the linked camera-audio groups in native order.

    Groups are the source groups whose Origin is 1, ordered by their numeric key.
    Each group maps the numeric channel slot to its physical recording channel.
    """
    payload = _audio_payload(text)
    first = _field_bytes(payload, 1)
    second = _field_bytes(first, 1)
    groups = read_keyed_dictionary(_field_bytes(second, 5))
    result: list[dict[int, AudioSourceReference]] = []
    for group in sorted(groups, key=_numeric_key):
        group_data = groups[group]
        if not isinstance(group_data, bytes):
            raise ValueError("invalid audio source group")
        source = read_keyed_dictionary(group_data)
        if source.get("Origin") != 1:
            continue
        channels = source.get("ChannelVecBA")
        if not isinstance(channels, bytes):
            raise ValueError("custom audio source has no channel mapping")
        slots: dict[int, AudioSourceReference] = {}
        for slot, channel_data in read_keyed_dictionary(channels).items():
            if not isinstance(channel_data, bytes):
                raise ValueError("invalid custom audio channel")
            channel = read_keyed_dictionary(channel_data)
            reference = channel.get("MediaRef")
            if not isinstance(reference, str) or not reference:
                raise ValueError("custom audio channel has no media reference")
            offset = channel.get("SampleOffset")
            index = channel.get("ChannelIdx")
            if offset is not None and not isinstance(offset, int):
                raise ValueError("invalid native audio sample offset")
            if index is not None and (not isinstance(index, int) or index < 0):
                raise ValueError("invalid native audio channel index")
            slots[_numeric_key(slot)] = AudioSourceReference(
                native_media_ref=reference,
                source_group=group,
                channel_slot=slot,
                media_id=media_by_info_id.get(reference),
                native_channel_index=index,
                native_sample_offset=offset,
            )
        result.append(slots)
    return tuple(result)


def read_custom_audio_references(
    text: str, media_by_info_id: dict[str, str]
) -> tuple[AudioSourceReference, ...]:
    return tuple(
        reference
        for group in read_custom_audio_groups(text, media_by_info_id)
        for reference in group.values()
    )


def read_audio_selector_words(text: str) -> tuple[int, ...]:
    """Decode a clip's VirtualAudioTrackBA into its native channel selector words."""
    if not text or len(text) > _MAX_BLOB * 2:
        raise ValueError("audio channel selector is missing or exceeds the size limit")
    try:
        data = bytes.fromhex(text)
    except ValueError as exc:
        raise ValueError("audio channel selector is not hexadecimal") from exc
    vector = read_keyed_dictionary(data).get("ChannelsBA")
    if not isinstance(vector, bytes) or len(vector) < 8:
        raise ValueError("audio channel selector has no channel vector")
    version, count = struct.unpack_from(">II", vector)
    if version != 2 or count == 0 or len(vector) != 8 + 4 * count:
        raise ValueError("invalid audio channel selector vector")
    return struct.unpack_from(">" + "I" * count, vector, 8)


def decode_selector_address(word: int) -> tuple[bool, int, int]:
    """Return (linked, group index, local channel index) for one selector word."""
    linked = bool(word & LINKED_SELECTOR_FLAG)
    body = word & ~LINKED_SELECTOR_FLAG
    group = (body >> _SELECTOR_GROUP_SHIFT) - 1
    local = (body & _SELECTOR_LOCAL_MASK) - 1
    if group < 0 or local < 0:
        raise ValueError("invalid audio channel selector coordinates")
    return linked, group, local


def read_audio_info_sample_rate(text: str) -> int:
    """Return the sample rate shared by every track of a native audio-info record."""
    try:
        data = bytes.fromhex(text)
    except ValueError as exc:
        raise ValueError("audio track metadata is not hexadecimal") from exc
    rates: set[int] = set()
    for track_data in read_keyed_dictionary(data).values():
        if not isinstance(track_data, bytes):
            raise ValueError("invalid audio track metadata")
        rate = read_keyed_dictionary(track_data).get("SampleRate")
        if not isinstance(rate, int) or rate <= 0:
            raise ValueError("audio track has no valid sample rate")
        rates.add(rate)
    if len(rates) != 1:
        raise ValueError("audio tracks disagree on sample rate")
    return rates.pop()


def read_audio_info_channel_count(text: str, *, embedded: bool = False) -> int:
    """Count discrete embedded mono tracks, otherwise return the shared track width."""
    try:
        data = bytes.fromhex(text)
    except ValueError as exc:
        raise ValueError("audio track metadata is not hexadecimal") from exc
    counts: set[int] = set()
    tracks = read_keyed_dictionary(data)
    discrete = embedded and len(tracks) > 1 and set(tracks) == {str(index) for index in range(len(tracks))}
    for slot, track_data in tracks.items():
        if not isinstance(track_data, bytes):
            raise ValueError("invalid audio track metadata")
        track = read_keyed_dictionary(track_data)
        discrete = discrete and track.get('IdxTrack') == int(slot) and track.get('CodecName') == 'Linear PCM'
        count = track.get("NumChannels")
        if not isinstance(count, int) or count <= 0:
            raise ValueError("audio track has no valid channel count")
        counts.add(count)
    if len(counts) != 1:
        raise ValueError("audio tracks disagree on channel count")
    return len(tracks) if discrete and counts == {1} else counts.pop()


def read_audio_info_frame_count(text: str) -> int:
    """Return the sample count of a native audio-info record, shared by its tracks."""
    data = bytes.fromhex(text)
    counts: set[int] = set()
    for track_data in read_keyed_dictionary(data).values():
        if not isinstance(track_data, bytes):
            raise ValueError("invalid audio track metadata")
        count = read_keyed_dictionary(track_data).get("Duration")
        if not isinstance(count, int) or count <= 0:
            raise ValueError("audio track has no valid sample count")
        counts.add(count)
    if len(counts) != 1:
        raise ValueError("audio tracks disagree on sample count")
    return counts.pop()


def _numeric_key(value: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError("audio dictionary key is not numeric") from exc


def read_audio_pool_path(text: str) -> str:
    return read_media_pool_path(text)


def read_media_pool_path(text: str) -> str:
    """Read the shared BtVideoInfo/Clip and BtAudioInfo/Clip path fields."""
    payload = _audio_payload(text)
    try:
        directory = _field_bytes(payload, 1).decode("utf-8")
        filename = _field_bytes(payload, 2).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("audio source path is not UTF-8") from exc
    if not filename or filename in {".", ".."} or any(c in filename for c in "/\\\0"):
        raise ValueError("invalid audio source filename")
    if "\0" in directory:
        raise ValueError("invalid audio source directory")
    folder = (
        PureWindowsPath(directory)
        if "\\" in directory or PureWindowsPath(directory).drive
        else PurePosixPath(directory)
    )
    if not folder.is_absolute():
        raise ValueError("audio source directory is not absolute")
    return str(folder / filename)


def _audio_payload(text: str, *, decompress=_decompress) -> bytes:
    if not text or len(text) > _MAX_BLOB * 2:
        raise ValueError("audio metadata is missing or exceeds the size limit")
    try:
        data = bytes.fromhex(text)
    except ValueError as exc:
        raise ValueError("audio metadata is not hexadecimal") from exc
    if len(data) < 9:
        raise ValueError("audio metadata is truncated")
    version, length = struct.unpack_from(">II", data)
    if version != 2 or length != len(data) - 8:
        raise ValueError("unsupported audio metadata envelope")
    if data[8] == 0x80:
        payload = data[9:]
    elif data[8] == 0x81:
        payload = decompress(data[9:])
    else:
        raise ValueError("unsupported audio metadata compression")
    return payload


def _field_bytes(data: bytes, field: int) -> bytes:
    values = [value for number, wire, value in _fields(data) if (number, wire) == (field, 2)]
    if len(values) != 1 or not isinstance(values[0], bytes):
        raise ValueError("unsupported audio metadata structure")
    return values[0]


def read_keyed_dictionary(data: bytes) -> dict[str, _Value]:
    offset = 0

    def take(size: int) -> bytes:
        nonlocal offset
        if size < 0 or size > len(data) - offset:
            raise ValueError("truncated audio dictionary")
        value = data[offset:offset + size]
        offset += size
        return value

    def uint(size: int) -> int:
        return int.from_bytes(take(size), "big")

    if uint(4) != 1:
        raise ValueError("unsupported audio dictionary version")
    count = uint(4)
    if count > 100_000:
        raise ValueError("audio dictionary field count exceeds limit")
    result: dict[str, _Value] = {}
    for _ in range(count):
        key_length = uint(4)
        if not key_length or key_length % 2:
            raise ValueError("invalid audio dictionary key")
        try:
            key = take(key_length).decode("utf-16-be")
        except UnicodeDecodeError as exc:
            raise ValueError("invalid audio dictionary key") from exc
        kind, subtype = uint(4), uint(1)
        if subtype != 0:
            raise ValueError("unsupported audio dictionary subtype")
        if kind in (10, 12):
            length = uint(4)
            if length == 0xffffffff and kind == 12:
                value: _Value = None
            else:
                raw = take(length)
                try:
                    value = raw.decode("utf-16-be") if kind == 10 else raw
                except UnicodeDecodeError as exc:
                    raise ValueError("invalid audio dictionary string") from exc
        elif kind == 1:
            value = uint(1)
        elif kind in (2, 3):
            value = int.from_bytes(take(4), "big", signed=kind == 2)
        elif kind in (4, 5):
            value = int.from_bytes(take(8), "big", signed=True)
        elif kind == 6:
            value = struct.unpack(">d", take(8))[0]
        elif kind == 16:
            value = take(9)
        else:
            raise ValueError(f"unsupported audio dictionary value type {kind}")
        if key in result:
            raise ValueError("duplicate audio dictionary key")
        result[key] = value
    if offset != len(data):
        raise ValueError("trailing data in audio dictionary")
    return result
