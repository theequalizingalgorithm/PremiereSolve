from __future__ import annotations

import struct
from pathlib import PurePosixPath, PureWindowsPath

from premieresolve.model import AudioSourceReference
from premieresolve.readers.resolve_markers import _decompress, _fields

_MAX_BLOB = 16 * 1024 * 1024
_Value = int | float | str | bytes | None


def read_custom_audio_references(
    text: str, media_by_info_id: dict[str, str]
) -> tuple[AudioSourceReference, ...]:
    payload = _audio_payload(text)
    first = _field_bytes(payload, 1)
    second = _field_bytes(first, 1)
    groups = read_keyed_dictionary(_field_bytes(second, 5))
    result: list[AudioSourceReference] = []
    for group, group_data in groups.items():
        if not isinstance(group_data, bytes):
            raise ValueError("invalid audio source group")
        source = read_keyed_dictionary(group_data)
        if source.get("Origin") != 1:
            continue
        channels = source.get("ChannelVecBA")
        if not isinstance(channels, bytes):
            raise ValueError("custom audio source has no channel mapping")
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
            result.append(AudioSourceReference(
                native_media_ref=reference,
                source_group=group,
                channel_slot=slot,
                media_id=media_by_info_id.get(reference),
                native_channel_index=index,
                native_sample_offset=offset,
            ))
    return tuple(result)


def read_audio_pool_path(text: str) -> str:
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


def _audio_payload(text: str) -> bytes:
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
        payload = _decompress(data[9:])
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
