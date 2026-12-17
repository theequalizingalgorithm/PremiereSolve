"""Build an editable feedback sheet without copying private project strings."""
from collections import Counter
import platform

from premieresolve import __version__
from premieresolve.model import Project


def _status(entry: dict) -> str:
    if entry.get('succeeded'):
        return 'written, import not verified'
    reason = entry.get('error', '')
    for phrase, label in (
        ('without nests or multicams', 'nested, multicam or multiple sequences'),
        ('24 or 23.976', 'unsupported timeline frame rate'),
        ('dimensions or frame count', 'missing source dimensions or duration'),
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
    lines = [f'PremiereSolve {__version__} | Premiere to Resolve | {platform.system()} {platform.machine()}',
             'Review your answers for private details before sharing this file. Nothing is uploaded.',
             '', 'Resolve version and build:', 'DRP import / exact error:', 'DRT import / timeline number / exact error:',
             'Relink and missing media:', 'Playback / sync / selected audio channels:',
             'Editing, linked selection, save and reopen:', 'First difference (timeline number and timecode):',
             'Expected vs actual:', '', 'Automatic conversion results',
             f"Media found: {media['found']}/{media['total']} | Bins: {len(project.bins)} | "
             f'Multicams: {len(project.multicam_sources)} | Link groups: {len(project.sync_groups)}',
             'XML: ' + _status(summary['project']), 'DRP: ' + _status(summary['resolve_archives']['drp'])]
    edits = [sequence for sequence in project.sequences if sequence.is_editorial]
    for index, (sequence, entry) in enumerate(zip(edits, summary['timelines'], strict=True), 1):
        counts = Counter(track.kind for track in sequence.tracks for clip in track.clips)
        transitions = sum(len(track.transitions) for track in sequence.tracks)
        lines.append(f'Timeline {index}: {sequence.width}x{sequence.height} @ {sequence.frame_rate} fps | '
                     f"video {counts['video']}, audio {counts['audio']}, markers {len(sequence.markers)}, "
                     f"transitions {transitions} | DRT: {_status(entry['report'])}")
    return '\n'.join(lines) + '\n'
