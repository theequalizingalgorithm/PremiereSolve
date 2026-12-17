"""Encode editable Resolve timeline filters independently of source archives."""
import math
import struct
from dataclasses import replace

from premieresolve.model import ClipKind, EffectParameter, Keyframe, Time, Transform
from premieresolve.writers.resolve_codec import envelope, fields


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError('Invalid transform parameter') from exc
    if not math.isfinite(number):
        raise ValueError('Nonfinite transform parameter')
    return number


def _constant(value):
    return b'\x0a\x09\x11' + struct.pack('<d', _number(value))


def _block(kind, slots):
    body = fields({1: kind, 7: 0 if kind == 124 else 2})
    for parameter in slots:
        body += fields({9: parameter})
    return fields({1: body})


def _axis(identifier, parameter, rate, origin):
    keys = parameter.keyframes
    if not keys:
        return fields({1: identifier, 3: _constant(parameter.value)})
    frames = [key.time.in_rate(rate) + origin for key in keys]
    if any(frame.denominator != 1 for frame in frames) or frames != sorted(set(frames)):
        raise ValueError('Motion requires distinct, ordered whole-frame keys')
    payload = b''.join(struct.pack('<iId', int(frame), 0x000c0000, key.value)
                       for frame, key in zip(frames, keys, strict=True))
    return fields({1: identifier, 10: struct.pack('>i', -len(payload)) + payload})


def _point(value, index):
    parts = value.split(':') if isinstance(value, str) else value
    if not isinstance(parts, (tuple, list)) or len(parts) != 2:
        raise ValueError('Invalid Premiere position')
    return _number(parts[index])


def compose_motion(effects, source, sequence):
    if [effect.native_identifier for effect in effects] != ['AE.ADBE Motion', 'AE.ADBE Geometry2']:
        raise ValueError('Stacked motion effects require composition')
    outer, inner = ({param.parameter_id: param for param in effect.parameters} for effect in effects)
    if not {1, 2, 3, 4, 6} <= outer.keys() or not {1, 2, 3, 4, 11} <= inner.keys():
        raise ValueError('Incomplete stacked motion controls')
    if any(param.keyframes for param in outer.values()) or any(
            param.keyframes for code, param in inner.items() if code not in (2, 3, 4)):
        raise ValueError('Stacked motion effects require composition')
    if any(_number(controls[code].value) for controls, codes in ((outer, (5,)), (inner, (5, 7)))
           for code in codes if code in controls):
        raise ValueError('Stacked rotation or skew requires composition')
    if not source or not source.width or not source.height:
        raise ValueError('Missing stacked motion source size')
    uniform = ('true', 1, '1')
    horizontal = _number(outer[2 if outer[4].value in uniform else 3].value) / 100
    vertical = _number(outer[2].value) / 100
    ratios = (horizontal * source.width / sequence.width, vertical * source.height / sequence.height)
    if any(_point(inner[1].value, index) != 0.5 for index in (0, 1)):
        raise ValueError('Animated transform requires a centered anchor')

    def position(value):
        return tuple(_point(outer[1].value, index) + ratio * (_point(value, index) - _point(outer[6].value, index))
                     for index, ratio in enumerate(ratios))

    def mapped(parameter, name, convert):
        return EffectParameter(name, convert(parameter.value), tuple(
            replace(key, value=convert(key.value)) for key in parameter.keyframes))

    width = inner[3 if inner[11].value in uniform else 4]
    return Transform(position=(mapped(inner[2], 'Position', position),), uniform_scale=False,
                     scale=(mapped(inner[3], 'Scale Height', lambda value: _number(value) * vertical),
                            mapped(width, 'Scale Width', lambda value: _number(value) * horizontal)))


def _visible_keys(keys, duration):
    if not keys:
        return ()
    if any(left.time.seconds >= right.time.seconds for left, right in zip(keys, keys[1:])):
        raise ValueError('Motion requires distinct, ordered keys')
    if keys[0].time.seconds >= duration:
        return (Keyframe(Time(0), keys[0].value),)
    if keys[-1].time.seconds <= 0:
        return (Keyframe(Time(0), keys[-1].value),)
    visible = [key for key in keys if 0 <= key.time.seconds <= duration]
    for left, right in zip(keys, keys[1:]):
        start, end = left.time.seconds, right.time.seconds
        for boundary in (0, duration):
            if start < boundary < end:
                fraction = float((boundary - start) / (end - start))
                value = left.value + fraction * (right.value - left.value)
                visible.append(Keyframe(Time(boundary), value))
    return tuple(sorted(visible, key=lambda key: key.time.seconds))


def resolve_motion(clip, fit):
    transform = clip.transform
    if clip.scale_to_frame_policy == 1:
        fit = 1
    elif clip.scale_to_frame_policy not in (None, 0):
        raise ValueError('Unknown Premiere frame scaling policy')
    if not transform or not (transform.scale or transform.position):
        if fit == 1:
            return None
        transform = Transform(scale=(EffectParameter('Scale', 100),))
    controls = {param.name.casefold(): param for param in (*transform.scale, *transform.position)}
    height = controls.get('scale height') or controls.get('scale')
    width = height if transform.uniform_scale else controls.get('scale width') or height
    position = controls.get('position')
    if not height and not width and not position:
        raise ValueError('Unknown Premiere motion controls')
    trim = clip.source_in.seconds if clip.source_in else 0

    def axis(parameter, default, convert):
        if parameter is None:
            return EffectParameter('', default)
        keys = tuple(Keyframe(Time(key.time.seconds - trim), convert(key.value)) for key in parameter.keyframes)
        keys = _visible_keys(keys, clip.record_end.seconds - clip.record_start.seconds)
        value = keys[0].value if keys else convert(parameter.value)
        return EffectParameter('', value, keys if len(keys) > 1 else ())

    def zoom(value):
        return _number(value) / (100 * fit)

    return Transform(scale=(axis(width, 1 / fit, zoom), axis(height, 1 / fit, zoom)),
                     position=(axis(position, 0, lambda value: _point(value, 0) - 0.5),
                               axis(position, 0, lambda value: 0.5 - _point(value, 1))))


def _motion(clip, rate, fit):
    motion = resolve_motion(clip, fit)
    if motion is None:
        return b''
    origin = clip.source_in.in_rate(rate) if clip.source_in else 0
    if clip.kind == ClipKind.TITLE:
        origin = (clip.record_start.seconds - clip.record_end.seconds) * rate
    elif clip.kind == ClipKind.GENERATOR:
        origin = 0
    horizontal, vertical = motion.position
    width, height = motion.scale
    return _block(4, [_axis(42, width, rate, origin), _axis(43, height, rate, origin), b'',
                      _axis(40, horizontal, rate, origin), _axis(41, vertical, rate, origin), *([b''] * 8)])


def _rich(clip):
    def string(text):
        data = text.encode('utf-16-le')
        return struct.pack('<I', len(data) + 4) + data
    text = clip.title_text.replace('\r\n', '\r').replace('\n', '\r')
    lines = text.split('\r')
    body = struct.pack('<IIHHHIII', 0xb10b, 10, 98, 97, 96, 15, 8, len(lines)) + b'\x38\x04\x00'
    for line in lines:
        data = string(line)
        body += struct.pack('<I', len(data) + 10) + data + struct.pack('<IH', 2, 1)
    body += struct.pack('<I', 75) + string('Open Sans') + struct.pack('<f', clip.title_size or 45)
    body += string('Semibold') + b'\x04\x3f\x00' + string('#ffffff') + b'\xe8\xf7\x1e\x03'
    rich = fields({1: fields({8: struct.pack('<I', len(body) + 4) + body})})
    horizontal, vertical = clip.title_center
    center = fields({1: fields({7: struct.pack('>dd', horizontal, 1 - vertical)})})
    return _block(48, [b'', fields({1: 15, 3: rich}), b'', fields({1: 17, 3: center}), *([b''] * 4)])


def filters(clip, rate, *, audio=False, fit=1):
    if audio:
        values = {95: clip.audio_gain_db, 97: clip.fade_in.in_rate(rate) if clip.fade_in else 0,
                  98: clip.fade_out.in_rate(rate) if clip.fade_out else 0}
        if not any(values.values()):
            return None
        slots = [fields({1: key, 3: _constant(values[key])}) if values.get(key) else b''
                 for key in (95, 97, 98, 99, 100)]
        return envelope(_block(124, slots))
    body = _rich(clip) if clip.kind == ClipKind.TITLE else b''
    body += _motion(clip, rate, fit)
    return envelope(body) if body else None
