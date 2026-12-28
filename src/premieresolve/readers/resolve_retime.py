import math
import struct
from fractions import Fraction

from premieresolve.readers.resolve_audio import read_keyed_dictionary
from premieresolve.readers.resolve_markers import _fields


def decode_time_map(raw, duration, source_rate, extent):
    if not source_rate or not extent or len(raw) > 16 * 1024 * 1024:
        raise ValueError('Missing retime media clock or invalid payload size')
    limit = max(0, extent - 1 / source_rate)
    points = read_curve(raw, float(duration), float(limit), frame_period=float(1 / source_rate))
    if len(points) > 100000 or points[0][0] != 0:
        raise ValueError('Invalid retime key count or origin')
    result = tuple((Fraction(time).limit_denominator(100000000), Fraction(value).limit_denominator(100000000))
                   for time, value in points[:-1]) + ((duration, Fraction(points[-1][1]).limit_denominator(100000000)),)
    if any(left[0] >= right[0] for left, right in zip(result, result[1:])):
        raise ValueError('Indistinguishable retime keys')
    return result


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
