"""Translate cut-relative record seconds to absolute media seconds."""
import math
import struct
from uuid import uuid4

from premieresolve.readers.resolve_audio import read_keyed_dictionary
from premieresolve.readers.resolve_markers import _fields
from premieresolve.writers.resolve_codec import dictionary, fields


def curve_points(clip, source_rate, extent):
    points = clip.time_map
    duration = clip.record_end.seconds - clip.record_start.seconds
    if (not 2 <= len(points) < 100000 or points[0][0] != 0 or points[-1][0] != duration
            or any(right[0] <= left[0] for left, right in zip(points, points[1:]))):
        raise ValueError('Invalid record range for retime')
    limit = extent - 1 / source_rate
    if clip.reverse_exclusive_trim:
        if len(points) != 2 or points[0][1] <= points[1][1]:
            raise ValueError('Exclusive reverse trim requires a descending constant-speed range')
        points = tuple((time, value - 1 / source_rate) for time, value in points)
    if limit < 0 or not 0 <= points[0][1] <= limit:
        raise ValueError('Invalid initial retime source frame')
    result = [points[0]]
    for (start, first), (end, last) in zip(points, points[1:]):
        if last > extent or last < -1 / source_rate:
            raise ValueError('Time map exceeds media extent')
        for boundary in ((0, limit) if first < last else (limit, 0)):
            if min(first, last) < boundary < max(first, last) and limit:
                result.append((start + (end - start) * (boundary - first) / (last - first), boundary))
        result.append((end, min(limit, max(0, last))))
    return tuple(result)


def write_curve(points, limit):
    duration = float(points[-1][0])
    source = float(points[0][1])
    if any(not 0 <= value <= limit + 1e-9 for _, value in points):
        raise ValueError('Time map exceeds media extent')
    metadata = dict(UniqueId=str(uuid4()), DbType='Sm2TimeMap', LastValidYOffset=float(limit))
    if all(value == points[0][1] for _, value in points):
        keys = {str(index): dictionary(X=time, Y=source, XIn=0., YIn=0., XOut=0., YOut=0., interp=0)
                for index, time in enumerate((0., 60000.))}
        return dictionary(**metadata, YMin=source, YMax=source, XMax=60000., KeyframesBA=dictionary(**keys))
    body = bytearray(fields({160: 0}))
    for record, position in points:
        if record == position == 0:
            continue
        key = b''.join(struct.pack('<Bd', tag, float(value)) for tag, value in ((9, record), (17, position)) if value)
        body.extend(fields({1: key}))
    return dictionary(**metadata, YMin=-1., YMax=-1., XMax=duration, KeyframesBA=bytes(body))


def read_curve(raw, duration, limit, *, frame_period=0):
    metadata = read_keyed_dictionary(raw)
    if (metadata.get('DbType') != 'Sm2TimeMap' or not metadata.get('UniqueId')
            or not math.isclose(metadata.get('LastValidYOffset', -1), limit, rel_tol=0, abs_tol=1e-8)):
        raise ValueError('Invalid Resolve retime extent')
    body = metadata.get('KeyframesBA')
    if not isinstance(body, bytes):
        raise ValueError('Missing Resolve retime data')
    if metadata.get('YMin') != -1:
        source = metadata.get('YMin')
        keys = read_keyed_dictionary(body)
        if (not isinstance(source, float) or not 0 <= source <= limit + 1e-9 or metadata.get('YMax') != source
                or metadata.get('XMax') != 60000 or set(keys) != {'0', '1'}):
            raise ValueError('Invalid freeze frame')
        for index, time in enumerate((0, 60000)):
            point = read_keyed_dictionary(keys[str(index)])
            if point != dict(X=time, Y=source, XIn=0, YIn=0, XOut=0, YOut=0, interp=0):
                raise ValueError('Invalid freeze point')
        return ((0., source), (duration, source))
    entries = _fields(body)
    if (not entries or entries[0] != (160, 0, 0) or metadata.get('YMax') != -1
            or not math.isclose(metadata.get('XMax', -1), duration, rel_tol=0, abs_tol=1e-8)):
        raise ValueError('Invalid Resolve retime domain')
    points = []
    for tag, wire, data in entries[1:]:
        if (tag, wire) != (1, 2) or len(data) not in (9, 18):
            raise ValueError('Invalid Resolve retime point')
        values = dict(struct.iter_unpack('<Bd', data))
        if len(values) * 9 != len(data) or not values.keys() <= {9, 17}:
            raise ValueError('Invalid Resolve retime coordinates')
        record, source = values.get(9, 0.), values.get(17, 0.)
        if not points and record > 0:
            points.append((0., 0.))
        maximum = limit + (frame_period if record == metadata['XMax'] else 0)
        if not 0 <= source <= maximum + 1e-9 or not 0 <= record <= duration + 1e-8 or (points and record <= points[-1][0]):
            raise ValueError('Invalid Resolve retime coordinates')
        points.append((record, source))
    if len(points) < 2 or points[-1][0] != metadata['XMax']:
        raise ValueError('Incomplete Resolve retime')
    return tuple(points)
