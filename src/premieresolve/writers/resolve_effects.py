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
    body = fields({1: kind, 3: 0, 7: 0} if kind == 48 else {1: kind, 7: 0 if kind == 124 else 2})
    for parameter in slots:
        body += fields({9: parameter})
    return fields({1: body})


def _animated_axis(identifier, points):
    payload = b''.join(struct.pack('<iId', int(frame), 0x000c0000, value) for frame, value in points)
    return fields({1: identifier, 10: struct.pack('>i', -len(payload)) + payload})


def dissolve_filter(kind, slot, duration):
    slots = [b''] * 5
    slots[slot] = _animated_axis(139, ((0, 0.0), (duration, 1.0)))
    return envelope(_block(kind, slots))


def _axis(identifier, parameter, rate, origin):
    keys = parameter.keyframes
    if not keys:
        return fields({1: identifier, 3: _constant(parameter.value)})
    frames = [key.time.in_rate(rate) + origin for key in keys]
    if any(frame.denominator != 1 for frame in frames) or frames != sorted(set(frames)):
        raise ValueError('Motion requires distinct, ordered whole-frame keys')
    return _animated_axis(identifier, zip(frames, (key.value for key in keys), strict=True))


def _point(value, index):
    parts = value.split(':') if isinstance(value, str) else value
    if not isinstance(parts, (tuple, list)) or len(parts) != 2:
        raise ValueError('Invalid Premiere position')
    return _number(parts[index])


def sample(parameter, time, axis=None):
    convert = _number if axis is None else lambda value: _point(value, axis)
    keys = parameter.keyframes
    if not keys:
        return convert(parameter.value)
    if time <= keys[0].time.seconds:
        return convert(keys[0].value)
    for left, right in zip(keys, keys[1:]):
        if time <= right.time.seconds:
            fraction = float((time - left.time.seconds) / (right.time.seconds - left.time.seconds))
            return convert(left.value) + fraction * (convert(right.value) - convert(left.value))
    return convert(keys[-1].value)


def compose_motion(effects, source, sequence, clip=None, *, review_rotation=False):
    if [effect.native_identifier for effect in effects] != ['AE.ADBE Motion', 'AE.ADBE Geometry2']:
        raise ValueError('Stacked motion effects require composition')
    outer, inner = ({param.parameter_id: param for param in effect.parameters} for effect in effects)
    if not {1, 2, 3, 4, 6} <= outer.keys() or not {1, 2, 3, 4, 11} <= inner.keys():
        raise ValueError('Incomplete stacked motion controls')
    if any(param.keyframes for code, param in outer.items() if code not in (1, 2, 3)) or any(
            param.keyframes for code, param in inner.items() if code not in (2, 3, 4)):
        raise ValueError('Stacked motion effects require composition')
    rotated = 5 in outer and _number(outer[5].value) != 0
    if rotated and (not review_rotation or any(
            _point(control.value, axis) != _point(outer[6].value, axis)
            for control in (inner[2], *inner[2].keyframes) for axis in (0, 1))):
        raise ValueError('Stacked rotation or skew requires composition')
    if any(_number(inner[code].value) for code in (5, 7) if code in inner):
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
    if any(param.keyframes for param in outer.values()):
        for param in (*outer.values(), *inner.values()):
            if any(left.time.seconds >= right.time.seconds for left, right in zip(param.keyframes, param.keyframes[1:])):
                raise ValueError('Stacked motion effects require composition')
        if not clip or not clip.source_in or not clip.source_out:
            raise ValueError('Stacked motion effects require composition')
        first = clip.source_in.in_rate(sequence.frame_rate)
        last = clip.source_out.in_rate(sequence.frame_rate)
        if first.denominator != 1 or last.denominator != 1 or not 0 < last - first <= 100000:
            raise ValueError('Stacked motion effects require composition')

        positions, heights, widths = [], [], []
        for frame in range(int(first), int(last) + 1):
            time = Time.at_rate(frame, sequence.frame_rate)
            scale = (sample(outer[2 if outer[4].value in uniform else 3], time.seconds) / 100,
                     sample(outer[2], time.seconds) / 100)
            point = tuple(sample(outer[1], time.seconds, axis) + scale[axis] * ratio *
                          (sample(inner[2], time.seconds, axis) - _point(outer[6].value, axis))
                          for axis, ratio in enumerate((source.width / sequence.width, source.height / sequence.height)))
            positions.append(Keyframe(time, point))
            widths.append(Keyframe(time, scale[0] * sample(width, time.seconds)))
            heights.append(Keyframe(time, scale[1] * sample(inner[3], time.seconds)))

        def sampled(name, keys):
            return EffectParameter(name, keys[0].value, tuple(keys))

        return Transform(position=(sampled('Position', positions),), uniform_scale=False,
                         scale=(sampled('Scale Height', heights), sampled('Scale Width', widths)))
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


def compensate_anchor(clip, source, sequence):
    transform = clip.transform
    if not transform or len(transform.anchor) != 1:
        return clip
    anchor = transform.anchor[0]
    if not anchor.keyframes and all(_point(anchor.value, axis) == .5 for axis in (0, 1)):
        return clip
    if not source or not source.width or not source.height:
        raise ValueError('Missing anchor source dimensions')
    controls = {param.name.casefold(): param for param in (*transform.scale, *transform.position)}
    position = controls.get('position') or EffectParameter('Position', (.5, .5))
    height = controls.get('scale height') or controls.get('scale') or EffectParameter('Scale', 100)
    width = height if transform.uniform_scale else controls.get('scale width') or height
    rotation = next(iter(transform.rotation), EffectParameter('Rotation', 0))
    fit = min(sequence.width / source.width, sequence.height / source.height) if clip.scale_to_frame_policy == 1 else 1
    parameters = (position, anchor, width, height, rotation)
    for parameter in parameters:
        if any(left.time.seconds >= right.time.seconds for left, right in zip(parameter.keyframes, parameter.keyframes[1:])):
            raise ValueError('Motion requires distinct, ordered keys')

    def center(time):
        angle = math.radians(sample(rotation, time))
        horizontal = (.5 - sample(anchor, time, 0)) * source.width * fit * sample(width, time) / 100
        vertical = (.5 - sample(anchor, time, 1)) * source.height * fit * sample(height, time) / 100
        return (sample(position, time, 0) + (horizontal * math.cos(angle) - vertical * math.sin(angle)) / sequence.width,
                sample(position, time, 1) + (horizontal * math.sin(angle) + vertical * math.cos(angle)) / sequence.height)

    start = clip.source_in.seconds if clip.source_in else 0
    keys = ()
    if any(parameter.keyframes for parameter in parameters):
        duration = (clip.record_end.seconds - clip.record_start.seconds) * sequence.frame_rate
        if duration.denominator != 1 or not 0 < duration <= 100000:
            raise ValueError('Invalid anchor sampling duration')
        keys = tuple(Keyframe(Time(time), center(time)) for frame in range(int(duration) + 1)
                     for time in (start + frame / sequence.frame_rate,))
    adjusted = EffectParameter('Position', center(start), keys)
    return replace(clip, transform=replace(transform, position=(adjusted,), anchor=(EffectParameter('Anchor', (.5, .5)),)))


def resolve_rotation(clip):
    for effect in clip.effects:
        if not effect.enabled or effect.native_identifier not in ('AE.ADBE Motion', 'AE.ADBE Geometry2'):
            continue
        controls = {param.parameter_id: param for param in effect.parameters}
        rotation, anchor = ((controls.get(5), controls.get(6)) if effect.native_identifier == 'AE.ADBE Motion'
                            else (controls.get(7), controls.get(1)))
        if not rotation or not (rotation.value or rotation.keyframes):
            continue
        if clip.transform and len(clip.transform.anchor) == 1:
            anchor = clip.transform.anchor[0]
        if not anchor or anchor.keyframes or any(_point(anchor.value, axis) != .5 for axis in (0, 1)):
            return None
        trim = clip.source_in.seconds if clip.source_in else 0
        keys = tuple(Keyframe(Time(key.time.seconds - trim), -_number(key.value)) for key in rotation.keyframes)
        keys = _visible_keys(keys, clip.record_end.seconds - clip.record_start.seconds)
        return EffectParameter('Rotation', keys[0].value if keys else -_number(rotation.value),
                               keys if len(keys) > 1 else ())
    return None


def _motion(clip, rate, fit):
    motion = resolve_motion(clip, fit)
    rotation = resolve_rotation(clip)
    if motion is None and rotation is None:
        return b''
    origin = clip.source_in.in_rate(rate) if clip.source_in else 0
    if clip.kind == ClipKind.TITLE:
        origin = (clip.record_start.seconds - clip.record_end.seconds) * rate
    elif clip.kind == ClipKind.GENERATOR:
        origin = 0
    slots = [b''] * 12
    if motion:
        for slot, identifier, axis in zip((0, 1, 3, 4), (42, 43, 40, 41),
                                          (*motion.scale, *motion.position), strict=True):
            slots[slot] = _axis(identifier, axis, rate, origin)
    if rotation is not None:
        slots[5] = _axis(47, rotation, rate, origin)
    return _block(4, slots)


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
        if not any(values.values()) and not clip.audio_level_keys:
            return None
        slots = [fields({1: key, 3: _constant(values[key])}) if values.get(key) else b''
                 for key in (95, 97, 98, 99, 100)]
        if clip.audio_level_keys:
            slots[0] = _axis(95, EffectParameter('Level', keyframes=clip.audio_level_keys), rate, 0)
        return envelope(_block(124, slots))
    body = _rich(clip) if clip.kind == ClipKind.TITLE else b''
    body += _motion(clip, rate, fit)
    return envelope(body) if body else None
