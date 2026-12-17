"""Convert Premiere audio controls without moving processing between mixer stages."""
from dataclasses import replace
import math

from premieresolve.model import Time


_UNITY = 0.177827939391
_VOLUME = {'Internal Volume Mono', 'Internal Volume Stereo'}
_INSERTS = {
    'e0b23f05-f1a7-4ef7-9b50-7ec3e3002058': 'Limiter',
    '7ea99d31-ca8f-454f-acd7-81a258efb336': 'Reverb',
    'c6762838-e451-4d22-9c90-b0eaa734605a': 'Audio restoration',
}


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


def _envelope(control, clip):
    keys = control.keyframes
    if len(keys) < 2 or len({key.value for key in keys}) == 1:
        return _level(_static(control)), None, None
    if not clip.source_in or not clip.source_out:
        raise ValueError('Missing audio envelope trim')
    start, end = clip.source_in.seconds, clip.source_out.seconds
    times = [key.time.seconds for key in keys]
    levels = [_level(key.value) for key in keys]
    if (times != sorted(set(times)) or times[0] < start or times[-1] > end
            or any(key.interpolation not in ('linear', 'premiere:0') for key in keys)):
        raise ValueError('Unmapped audio automation')
    peak = max(levels)
    incoming = levels[0] == 0 and times[0] == start
    outgoing = levels[-1] == 0 and times[-1] == end
    plateau = levels[int(incoming):len(levels)-int(outgoing)]
    if not plateau or any(value != peak for value in plateau):
        raise ValueError('Unmapped audio automation')
    return peak, Time(times[1] - start) if incoming else None, Time(end - times[-2]) if outgoing else None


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


def map_clip_levels(clip):
    gain = clip.audio_gain_db
    incoming, outgoing = clip.fade_in, clip.fade_out
    enabled = clip.enabled
    for effect in clip.effects:
        if not effect.enabled:
            continue
        controls = {param.name: param for param in effect.parameters}
        if _static(controls.get('Bypass')) in ('true', 1):
            continue
        if effect.native_identifier in _VOLUME:
            if _static(controls.get('Mute')) in ('true', 1):
                enabled = False
            if 'Level' not in controls:
                raise ValueError('Missing Premiere volume level')
            level, attack, release = _envelope(controls['Level'], clip)
            if (attack and incoming) or (release and outgoing):
                raise ValueError('Overlapping volume envelopes')
            incoming, outgoing = attack or incoming, release or outgoing
        elif effect.native_identifier == 'Internal Channel Volume Stereo':
            level = _level(_static(controls.get('Left')))
            if level != _level(_static(controls.get('Right'))):
                raise ValueError('Independent stereo levels require channel processing')
        else:
            continue
        if level == 0:
            enabled = False
        elif not math.isclose(level, _UNITY, rel_tol=1e-7):
            gain += _volume_db(level)
    if not -150 <= gain <= 60:
        raise ValueError('Audio level outside supported range')
    return replace(clip, enabled=enabled, audio_gain_db=gain, fade_in=incoming, fade_out=outgoing)
