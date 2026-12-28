"""Translate Premiere transition spans and edit alignment to Resolve track items."""
from dataclasses import dataclass
from fractions import Fraction


_VIDEO = {
    'cross dissolve': 'Cross Dissolve', 'ae.ae_impact_dissolve': 'Cross Dissolve',
    'dissolve': 'Cross Dissolve', 'fade': 'Cross Dissolve', 'fade in': 'Cross Dissolve',
    'fade out': 'Cross Dissolve', 'film dissolve': 'Film Dissolve',
    'dip to black': 'Dip To Color Dissolve', 'dip to white': 'Dip To White',
    'ae.ae_impact_dip_to_black': 'Dip To Color Dissolve',
    'flash': 'Dip To White', 'white flash': 'Dip To White', 'flash to white': 'Dip To White',
    'wipe': 'Edge Wipe', 'edge wipe': 'Edge Wipe', 'barn doors': 'Barn Door',
    'slide': 'Slide', 'push': 'Push', 'split': 'Split',
    'wave': 'Wave', 'light leak': 'Light Leak',
}
_AUDIO = {'constant power': 'Cross Fade +3DB', 'constant gain': 'Cross Fade 0DB',
          'exponential fade': 'Cross Fade -3DB', 'custom fade': 'Cross Fade 0DB'}
_DISSOLVES = {'Cross Dissolve': (18, 4), 'Dip To Color Dissolve': (22, 3)}


@dataclass(frozen=True)
class TransitionPlacement:
    preset: str
    start: int
    duration: int
    cut: Fraction
    alignment: int
    position: int
    dissolve: tuple[int, int] | None = None
    progress: tuple[float, float] = (0.0, 1.0)
    two_sided: bool = False


def placement(transition, track, rate):
    audio = track.kind == 'audio'
    presets = _AUDIO if audio else _VIDEO
    preset = presets.get(transition.name.strip().casefold()) or presets.get(
        (transition.native_identifier or '').strip().casefold())
    if not preset:
        raise ValueError('Unsupported transition preset')
    begin = transition.record_start.in_rate(rate)
    finish = transition.record_end.in_rate(rate)
    start, end = round(begin), round(finish)
    if start < 0 or end <= start:
        raise ValueError('Invalid transition span')
    boundaries = {point.in_rate(rate) for clip in track.clips for point in (clip.record_start, clip.record_end)}
    if transition.alignment is not None:
        target = begin + transition.alignment.in_rate(rate)
        if target in boundaries:
            cut = target
        else:
            matches = {point for point in boundaries if round(point) == round(target)}
            if len(matches) > 1:
                raise ValueError('Ambiguous transition cut')
            if not matches or round(target) not in matches:
                raise ValueError('Transition does not match the edit')
            cut, = matches
    else:
        boundaries = {point for point in boundaries if begin <= point <= finish}
        if len(boundaries) != 1:
            raise ValueError('Ambiguous transition cut')
        cut, = boundaries
    sides = {param.name: str(param.value).casefold() in ('true', '1') for param in transition.parameters
             if param.name in ('HasOutgoingClip', 'HasIncomingClip')}
    incoming = any(clip.record_start.in_rate(rate) == cut for clip in track.clips)
    outgoing = any(clip.record_end.in_rate(rate) == cut for clip in track.clips)
    if (not start <= round(cut) <= end or not (incoming or outgoing)
            or (sides.get('HasIncomingClip') and not incoming) or (sides.get('HasOutgoingClip') and not outgoing)):
        raise ValueError('Transition does not match the edit')
    alignment = 0 if round(cut) == start else 1 if round(cut) == end else 2
    one_sided = transition.name.strip().casefold() in ('fade in', 'fade out')
    two_sided = incoming and outgoing and not one_sided and all(sides.values())
    dissolve = _DISSOLVES.get(preset) if two_sided else None
    position = 2 if audio or dissolve else 1
    if not dissolve and transition.progress != (0.0, 1.0):
        raise ValueError('Unsupported transition progress outside a two-sided dissolve')
    return TransitionPlacement(preset, start, end - start, cut, alignment, position, dissolve,
                               transition.progress, two_sided)
