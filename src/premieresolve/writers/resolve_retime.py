"""Translate cut-relative record seconds to absolute media seconds."""
import struct
from uuid import uuid4

from premieresolve.readers.resolve_retime import read_curve as read_curve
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
