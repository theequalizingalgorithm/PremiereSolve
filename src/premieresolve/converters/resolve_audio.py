"""Convert Premiere audio controls without moving processing between mixer stages."""
from dataclasses import replace
import math
from pathlib import Path
import struct
import xml.etree.ElementTree as ET

from premieresolve.model import Keyframe, Time


_UNITY = 0.177827939391
_VOLUME = {'Internal Volume Mono', 'Internal Volume Stereo'}
_INSERTS = {
    'e0b23f05-f1a7-4ef7-9b50-7ec3e3002058': 'Limiter',
    '7ea99d31-ca8f-454f-acd7-81a258efb336': 'Reverb',
    'c6762838-e451-4d22-9c90-b0eaa734605a': 'Audio restoration',
}


def _wav_labels(path, count):
    try:
        source = Path(path)
        if not source.is_file():
            return {}
        with source.open('rb') as stream:
            header = stream.read(12)
            if header[:4] not in (b'RIFF', b'RF64', b'BW64') or header[8:] != b'WAVE':
                return {}
            data_size = None
            for chunk in range(4096):
                header = stream.read(8)
                if len(header) != 8:
                    break
                tag, size = struct.unpack('<4sI', header)
                offset = stream.tell()
                if tag == b'ds64' and size >= 16:
                    data_size = struct.unpack('<QQ', stream.read(16))[1]
                if tag == b'data' and size == 0xffffffff and data_size is not None:
                    size = data_size
                if tag == b'iXML' and 0 < size <= 1024 * 1024:
                    raw = stream.read(size)
                    if len(raw) != size or b'<!DOCTYPE' in raw:
                        return {}
                    root = ET.fromstring(raw.rstrip(b'\0'))
                    for element in root.iter():
                        element.tag = element.tag.rsplit('}', 1)[-1]
                    labels = {}
                    for track in root.findall('.//TRACK_LIST/TRACK'):
                        index = int(track.findtext('INTERLEAVE_INDEX', '0')) - 1
                        if not 0 <= index < count or index in labels:
                            return {}
                        labels[index] = track.findtext('NAME', '').strip()
                    return labels
                stream.seek(offset + size + size % 2)
    except (OSError, OverflowError, ValueError, ET.ParseError, struct.error, LookupError):
        return {}
    return {}


def recording_labels(project):
    cache = {}
    assets = []
    for asset in project.assets:
        if (asset.path and asset.path.lower().endswith(('.wav', '.wave', '.bwf')) and not asset.video_frame_rate
                and 0 < (asset.audio_channel_count or 0) <= 64):
            key = (asset.path, asset.audio_channel_count)
            if key not in cache:
                cache[key] = _wav_labels(*key)
            prior = asset.audio_channel_names or ('',) * asset.audio_channel_count
            names = tuple(cache[key].get(index) or label for index, label in enumerate(prior))
            asset = replace(asset, audio_channel_names=names)
        assets.append(asset)
    return replace(project, assets=tuple(assets))


def _static(control):
    if control is None:
        return None
    if control.keyframes:
        if len({key.value for key in control.keyframes}) != 1:
            raise ValueError('Unmapped audio automation')
        return control.keyframes[0].value
    return control.current_value if control.current_value is not None else control.value


def _level(value):
    if not isinstance(value, (float, int)) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError('Invalid Premiere volume level')
    return float(value)


def _volume_db(value):
    level = _level(value)
    return 20 * math.log10(level / _UNITY) if level else None


def premiere_volume_level(decibels):
    if not -150 <= decibels <= 60:
        raise ValueError('Invalid Fairlight level')
    return _level(0.0 if decibels == -150 else _UNITY * 10 ** (decibels / 20))


def level_measurements(effect, control):
    names = {'Level'} if effect.native_identifier in _VOLUME else set()
    if effect.native_identifier == 'Internal Channel Volume Stereo':
        names = {'Left', 'Right'}
    if control.name not in names:
        return {}
    try:
        values = ([_volume_db(key.value) for key in control.keyframes] if control.keyframes
                  else [_volume_db(_static(control))])
    except ValueError:
        return {'measurement_error': 'Invalid Premiere volume level'}
    return {'relative_db': values, 'zero_amplitude_indices': [index for index, value in enumerate(values)
                                                              if value is None]}


def _envelope(control, clip, automation_rate):
    keys = control.keyframes
    if len(keys) < 2 or len({key.value for key in keys}) == 1:
        return _level(_static(control)), None, None, ()
    if not clip.source_in or not clip.source_out:
        raise ValueError('Missing audio envelope trim')
    start, end = clip.source_in.seconds, clip.source_out.seconds
    times = [key.time.seconds for key in keys]
    levels = [_level(key.value) for key in keys]
    if times != sorted(set(times)) or any(key.interpolation not in ('linear', 'premiere:0') for key in keys):
        raise ValueError('Unmapped audio automation')
    if times[0] < start or times[-1] > end:
        def at(boundary):
            if boundary <= times[0]:
                return levels[0]
            for index, right in enumerate(times[1:], 1):
                if boundary == right:
                    return levels[index]
                if boundary < right:
                    fraction = float((boundary - times[index - 1]) / (right - times[index - 1]))
                    return levels[index - 1] + fraction * (levels[index] - levels[index - 1])
            return levels[-1]

        visible = [(time, level) for time, level in zip(times, levels) if start < time < end]
        times, levels = zip((start, at(start)), *visible, (end, at(end)))
    peak = max(levels)
    incoming = levels[0] == 0 and times[0] == start
    outgoing = levels[-1] == 0 and times[-1] == end
    plateau = levels[int(incoming):len(levels)-int(outgoing)]
    if not plateau or any(not math.isclose(value, peak, rel_tol=1e-7) for value in plateau):
        if not automation_rate:
            raise ValueError('Unmapped audio automation')
        points = []
        original_times = {key.time.seconds for key in keys}
        authored_frames = {round(time * automation_rate) for time in original_times if start <= time <= end}
        for time, level in zip(times, levels, strict=True):
            frame = round(time * automation_rate)
            if time not in original_times and frame in authored_frames:
                continue
            if not 0 <= frame <= 0x7fffffff:
                raise ValueError('Unmapped audio automation')
            if points and points[-1][0] == frame:
                if not math.isclose(level, points[-1][1], rel_tol=1e-7):
                    raise ValueError('Unmapped audio automation')
                continue
            points.append((frame, level))
        if len(points) < 2:
            raise ValueError('Unmapped audio automation')
        return _UNITY, None, None, points
    return peak, Time(times[1] - start) if incoming else None, Time(end - times[-2]) if outgoing else None, ()


def _volume_keys(points, gain, rate):
    keys = []

    def add(frame, level):
        value = gain + _volume_db(level) if level else -150.0
        if not -150 <= value <= 60:
            raise ValueError('Audio level outside supported range')
        keys.append(Keyframe(Time.at_rate(frame, rate), value))

    add(*points[0])
    for (start, left), (end, right) in zip(points, points[1:]):
        if not math.isclose(left, right, rel_tol=1e-7):
            if len(keys) + end - start > 100000:
                raise ValueError('Unmapped audio automation')
            for frame in range(start + 1, end):
                add(frame, left + (right - left) * ((frame - start) / (end - start)))
        add(end, right)
    return tuple(keys)


def review_insert(effect, scope):
    if not effect.parameters or any(control.keyframes for control in effect.parameters):
        return None
    return {('Limiter', 'master'): 'review-master-limiter',
            ('Audio restoration', 'clip'): 'review-clip-restoration'}.get((_INSERTS.get(effect.native_identifier), scope))


def insert_blockers(effects, scope):
    for effect in effects:
        if not effect.enabled:
            continue
        identifier = effect.native_identifier
        if scope == 'clip' and identifier in _VOLUME | {'Internal Channel Volume Stereo'}:
            continue
        if identifier == 'AudioFader':
            for control in effect.parameters:
                if control.keyframes:
                    yield 'Unmapped mixer automation'
                elif control.name == 'Volume' and _static(control) not in (None, 1):
                    yield 'Unmapped mixer fader'
                elif scope == 'master' and control.name == 'Mute' and _static(control) in ('true', 1):
                    yield 'Unmapped master mute'
            continue
        yield f'{_INSERTS.get(identifier, "Audio insert")} not mapped ({scope})'


def independent_levels(clip):
    for effect in clip.effects:
        if effect.enabled and effect.native_identifier == 'Internal Channel Volume Stereo':
            controls = {param.name: param for param in effect.parameters}
            if {'Left', 'Right'} <= controls.keys() and _static(controls.get('Bypass')) not in ('true', 1):
                left, right = controls['Left'], controls['Right']
                if left.keyframes != right.keyframes or (not left.keyframes and _static(left) != _static(right)):
                    return True
    return False


def isolate_channel(clip, side):
    effects = []
    for effect in clip.effects:
        if effect.enabled and effect.native_identifier == 'Internal Channel Volume Stereo':
            if not {'Left', 'Right'} <= {param.name for param in effect.parameters}:
                raise ValueError('Missing Premiere volume level')
            keep = ('Left', 'Right')[side]
            controls = tuple(replace(param, name='Level') if param.name == keep else param
                             for param in effect.parameters if param.name not in ('Left', 'Right') or param.name == keep)
            effect = replace(effect, native_identifier='Internal Volume Mono', parameters=controls)
        effects.append(effect)
    return replace(clip, selected_audio_channels=(clip.selected_audio_channels[side],), effects=tuple(effects))


def map_clip_levels(clip, *, automation_rate=None):
    gain = clip.audio_gain_db
    curve = ()
    incoming, outgoing = clip.fade_in, clip.fade_out
    enabled = clip.enabled
    for effect in clip.effects:
        if not effect.enabled:
            continue
        controls = {param.name: param for param in effect.parameters}
        if _static(controls.get('Bypass')) in ('true', 1):
            continue
        if effect.native_identifier in _VOLUME or effect.native_identifier == 'Internal Channel Volume Stereo':
            if _static(controls.get('Mute')) in ('true', 1):
                enabled = False
            if effect.native_identifier == 'Internal Channel Volume Stereo':
                if not {'Left', 'Right'} <= controls.keys():
                    raise ValueError('Missing Premiere volume level')
                left, right = controls['Left'], controls['Right']
                if left.keyframes != right.keyframes or (not left.keyframes and _static(left) != _static(right)):
                    raise ValueError('Independent stereo levels require channel processing')
                control = left
            elif 'Level' not in controls:
                raise ValueError('Missing Premiere volume level')
            else:
                control = controls['Level']
            level, attack, release, points = _envelope(control, clip, automation_rate)
            if points and curve:
                raise ValueError('Unmapped audio automation')
            curve = points or curve
            if (attack and incoming) or (release and outgoing):
                raise ValueError('Overlapping volume envelopes')
            incoming, outgoing = attack or incoming, release or outgoing
        else:
            continue
        if level == 0:
            enabled = False
        elif not math.isclose(level, _UNITY, rel_tol=1e-7):
            gain += _volume_db(level)
    if not -150 <= gain <= 60:
        raise ValueError('Audio level outside supported range')
    if curve:
        return replace(clip, enabled=enabled, audio_gain_db=0.0, fade_in=incoming, fade_out=outgoing,
                       audio_level_keys=_volume_keys(curve, gain, automation_rate))
    return replace(clip, enabled=enabled, audio_gain_db=gain, fade_in=incoming, fade_out=outgoing)
