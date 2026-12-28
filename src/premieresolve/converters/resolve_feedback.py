"""Build an editable feedback sheet without copying private project strings."""
from collections import Counter
import platform

from premieresolve import __version__
from premieresolve.model import Project


def review_summary(entry: dict) -> str:
    labels = {'review-master-limiter': 'Master limiter not applied',
              'transition-preset': 'Transition presets to check',
              'custom-fade-curve': 'Custom fade curves not reproduced',
              'transition-quantized': 'Transition boundaries rounded',
              'trimmed-motion': 'Motion keys outside visible edit',
              'marker-time-quantized': 'Marker times rounded',
              'marker-color-default': 'Unknown marker colors mapped to blue',
              'local-lut': 'Local LUTs to verify',
              'review-clip-restoration': 'Clip restoration not applied',
              'review-white-balance': 'Lumetri white balance not applied',
              'review-rotation': 'Rotation not applied',
              'mapped-rotation': 'Check centered rotation',
              'mapped-anchor': 'Check pivot converted to position',
              'unmapped-video-effect': 'Video effects not applied',
              'multi-source-master': 'Check multi-source master sync',
              'custom-matrix': 'Custom mixer matrices in inventory only',
              'clip-markers': 'Clip markers in inventory only (clips)',
              'search-bin': 'Dynamic bin rules in inventory only',
              'title-style': 'Check editable title styling',
              'generator-color': 'Check generator color',
              'retime': 'Check retime cadence and pitch',
              'retime-handle': 'Transition handles outside retime curves',
              'time-interpolation': 'Frame interpolation settings not applied',
              'track-controls': 'Track controls in inventory only (sequences)',
              'drop-display': 'Set timeline drop-frame display in Resolve',
              'resolve-frame-rate': 'Check playback rate without output preset',
              'sampled-volume': 'Check frame-sampled clip volume',
              'disabled-mix': 'Disabled cuts missing mix on re-enable',
              'linked-mix': 'Cuts with additional linked mix tracks',
              'muted-pan-law': 'Muted mixes: verify mono pan levels before unmuting',
              'discrete-levels': 'Independent channel levels on linked multicam lanes',
              'adaptive-recording': 'Linked WAV groups on adaptive tracks',
              'camera-bank': 'Nested camera banks exposed on outer multicams',
              'camera-gap': 'Selected camera cuts with incomplete enabled picture',
              'nested-camera-review': 'Nested camera banks requiring angle review',
              'video-alias': 'Same-bin video aliases sharing media',
              'sole-angle': 'Check inferred single active angles',
              'paired-angles': 'Multicams with empty counterpart tracks; check audio follows video',
              'unused-mixer-tail': 'Multicams with unused trailing mixer slots excluded',
              'compound-audio': 'Check compound audio outputs',
              'mixed-rate-end': 'Mixed-rate out points adjusted',
              'recording-origin': 'Full recording trims rebased',
              'historical-source': 'Overruns matched to prior media paths; verify picture',
              'audio-tail': 'Audio ends trimmed to source',
              'composed-motion': 'Motion stacks combined'}
    counts = Counter(issue['code'] for issue in entry.get('issues', ()))
    return '; '.join(f'{label}: {counts[code]}' for code, label in labels.items() if counts[code])


def _status(entry: dict) -> str:
    if entry.get('succeeded'):
        review = review_summary(entry)
        silent = sum(issue['code'] == 'silent-output' for issue in entry.get('issues', ()))
        preserved = f' | Silent multicam outputs: {silent} (routed to empty source tracks)' if silent else ''
        unpatched = sum(issue['code'] == 'unpatched-output' for issue in entry.get('issues', ()))
        if unpatched:
            preserved += f' | Declared outputs with no source patch: {unpatched} (kept silent)'
        return 'written, import not verified' + preserved + (f' | Review: {review}' if review else '')
    reason = entry.get('error', '')
    labels = ('Unsupported adjustment effects', 'Unsupported generator clip', 'Unsupported title clip',
              'Invalid explicit multicam selection', 'Unmapped editorial track balance',
              'Animated Lumetri correction', 'Unmapped Lumetri controls', 'Unsupported Lumetri shader',
              'Conflicting or missing Lumetri shader', 'Unresolved Lumetri binary reference',
              'Multiple Lumetri nodes require serial routing', 'Stacked motion effects require composition',
              'Stacked rotation or skew requires composition', 'Incomplete stacked motion controls',
              'Animated transform requires a centered anchor', 'Incomplete Lumetri controls',
              'Conflicting Lumetri LUT references', 'Unsupported Lumetri LUT reference',
              'Unmapped audio automation', 'Invalid Premiere volume level', 'Unmapped mixer automation',
              'trim exceeds the source duration', 'unsupported retime or invalid duration',
              'Unreadable Premiere time map', 'Retimed sequence or animated processing requires composition',
              'invalid retime source or range', 'Missing anchor source dimensions',
              'missing source dimensions or duration',
              'Unmapped mixer fader', 'Unmapped master mute', 'Audio level outside supported range',
              'Independent stereo levels require channel processing', 'Missing Premiere volume level',
              'Surround or unknown master requires verified speaker routing',
              'Unsupported transition preset', 'Invalid transition span', 'Ambiguous transition cut',
              'Transition does not match the edit',
              'Missing multicam video angle', 'Unresolved nested sequence output', 'Missing multicam audio matrix',
              'Expected one multicam audio output', 'Unresolved multicam audio balance or channel layout',
              'Simultaneous mono contributors require a calibrated pan law',
              'Ambiguous or unassigned multicam audio output')
    labels += tuple(f'{name} not mapped ({scope})' for name in ('Limiter', 'Reverb', 'Audio restoration', 'Audio insert')
                    for scope in ('clip', 'track', 'master'))
    counts = entry.get('blockers', {})
    details = [f'{label}: {counts[label]}' for label in labels if type(counts.get(label)) is int]
    if details:
        return 'blocked: ' + '; '.join(details)
    for phrase, label in (
        ('one editorial root', 'multiple or missing editorial roots'),
        ('Timeline marker', 'timeline marker encoding'),
        ('without nests or multicams', 'nested, multicam or multiple sequences'),
        ('Resolve archive profile requires', 'unsupported timeline frame rate'),
        ('dimensions or frame count', 'missing source dimensions or duration'),
        ('missing video duration', 'missing source dimensions or duration'),
        ('absolute media file path', 'missing absolute source path'),
        ('audio channel', 'audio channel mapping'), ('mono or stereo', 'audio metadata or layout'),
        ('whole-frame', 'fractional or negative edit point'), ('retime', 'retime or invalid duration'),
        ('trim', 'source trim'), ('mixed frame rates', 'mixed frame rates'),
        ('bin', 'bin structure'), ('read-back', 'archive verification'),
        ('direct media', 'disabled or synthetic clip'), ('monitoring state', 'track state'),
        ('link group', 'clip link group'), ('nonempty', 'empty timeline'),
        ('planning', 'source validation'),
    ):
        if phrase in reason:
            return 'blocked: ' + label
    return 'not written; see private report locally'


def feedback_text(project: Project, summary: dict) -> str:
    media = summary['media_availability']
    availability = (f"Project-only conversion: {media['total']} media references; relink in Resolve"
                    if media.get('mode') == 'project-only' else f"Media found: {media['found']}/{media['total']}")
    if media.get('mode') == 'auto':
        availability = f"Auto media: {media['found']}/{media['total']} source paths matched; original paths preserved"
    lines = [f'PremiereSolve {__version__} | Premiere to Resolve | {platform.system()} {platform.machine()}',
             'Review your answers for private details before sharing this file. Nothing is uploaded.',
             '', 'Resolve version and build:', 'DRP import / exact error:', 'DRT import / timeline number / exact error:',
             'Relink and missing media:', 'Playback / sync / selected audio channels:',
             'Fairlight clip levels, mute, fades and crossfades / track and master processing:',
             'Retiming, transition frames, frame blending or optical flow artifacts:',
             'Framing, scale and keyframe timing:', 'Adjustment clips / local color nodes / LUT relink:',
             'Title text and styling / transition presets and cut alignment:',
             'Editing, linked selection, save and reopen:', 'First difference (timeline number and timecode):',
             'Expected vs actual:', '', 'Automatic conversion results',
             f"Source reader warnings: {len(summary.get('reader_warnings', ()))} (details in private report)",
             f"Source omissions: {len(summary.get('reader_omissions', ()))} | Clip marker entries in inventory only: "
             f"{sum(len(clip.markers) for sequence in project.sequences for track in sequence.tracks for clip in track.clips)}",
             f"{availability} | Bins: {len(project.bins)} | "
             f'Multicams: {len(project.multicam_sources)} | Link groups: {len(project.sync_groups)}',
             'XML: ' + _status(summary['project']), 'DRP: ' + _status(summary['resolve_archives']['drp'])]
    edits = [sequence for sequence in project.sequences if sequence.is_editorial]
    pool = summary['resolve_archives']['drp'].get('media_pool', [])
    if pool:
        counts = Counter(item['kind'] for item in pool)
        lines.append(f"DRP Media Pool read-back: {counts['timeline']} timelines, {counts['multicam']} multicams. "
                     'Check that both are selectable before importing a DRT.')
    lines.append(f'Editorial timelines: {len(edits)} | Compound sources: '
                 f'{sum(sequence.is_compound for sequence in project.sequences)}')
    channels = summary.get('recording_channels', [])
    if channels:
        named = sum(bool(entry['name']) for entry in channels)
        lines.append(f'WAV stream records with labels: {named}/{len(channels)}. '
                     'Unlabeled channels retain their physical indices. Check microphone labels after relinking.')
    for index, (sequence, entry) in enumerate(zip(edits, summary['timelines'], strict=True), 1):
        counts = Counter(track.kind for track in sequence.tracks for clip in track.clips)
        transitions = sum(len(track.transitions) for track in sequence.tracks)
        grades = sum(effect.enabled and effect.native_identifier == 'AE.ADBE Lumetri'
                     for track in sequence.tracks for clip in track.clips for effect in clip.effects)
        lines.append(f'Timeline {index}: {sequence.width}x{sequence.height} @ {sequence.frame_rate} fps | '
                     f"video {counts['video']}, audio {counts['audio']}, markers {len(sequence.markers)}, "
                     f"transitions {transitions}, source Lumetri effects {grades} | DRT: {_status(entry['report'])}")
        if 'timeline_project' in entry:
            lines.append(f"Timeline {index} only — DRP: {_status(entry['timeline_project'])}")
    return '\n'.join(lines) + '\n'
