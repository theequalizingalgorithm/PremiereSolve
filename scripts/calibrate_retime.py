"""Build offline measurement plans; never rewrite a project or select a curve."""

import argparse
from collections import defaultdict
from fractions import Fraction
import gzip
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

from premieresolve.readers.premiere import TICKS_PER_SECOND, _ObjectGraph, read_premiere_project
if __package__:
    from .retime_models import diagnostics, models
else:
    from retime_models import diagnostics, models


def intervals(path):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with gzip.open(path) as stream:
        graph = _ObjectGraph(ET.parse(stream).getroot())
    project = read_premiere_project(path).project
    assets = {item.id: item for item in project.assets}
    for sequence in project.sequences:
        for track in sequence.tracks:
            if track.kind != 'video':
                continue
            for clip in track.clips:
                item = graph.by_uid.get(clip.id, graph.by_id.get(clip.id))
                if item is None or clip.media_id not in assets:
                    continue
                subclip = graph.resolve(item.find('ClipTrackItem/SubClip'))
                video = graph.resolve(subclip.find('Clip'))
                core = video.find('Clip')
                remap = graph.resolve(core.find('TimeRemapping'))
                if remap is None:
                    continue
                parameter = graph.resolve(remap.find('Keyframes'))
                source = graph.resolve(core.find('Source'))
                media = graph.resolve(source.find('MediaSource/Media'))
                stream = graph.resolve(media.find('VideoStream'))
                asset = assets[clip.media_id]
                rate = asset.video_frame_rate
                if stream.findtext('IsFrameRateOverridden') in ('true', '1'):
                    period = stream.findtext('OveriddenFrameRate') or stream.findtext('OverriddenFrameRate')
                    rate = Fraction(TICKS_PER_SECOND, int(period))
                entries = [key.strip().split(',') for key in parameter.findtext('Keyframes', '').split(';') if key.strip()]
                for index in range(1, len(entries) - 2):
                    before, left, right, after = entries[index - 1:index + 3]
                    if left[2] != '7' or right[2] != '8':
                        continue
                    if len(left) != 8 or left[4] != left[6]:
                        raise ValueError('Unrecognized or asymmetric handle fields')
                    reverse = core.findtext('PlayBackwards', 'false').lower() in ('true', '1')
                    constant = Fraction(core.findtext('PlaybackSpeed', '1'))
                    identity = f'{digest}:{sequence.id}:{clip.id}:{parameter.get("ObjectID")}:{index}'
                    context = dict(id=identity, sequence=sequence.id, track=track.index, clip=clip.id,
                                   parameter=parameter.get('ObjectID'), key=index, raw_keys=[before, left, right, after],
                                   current_value=parameter.findtext('CurrentValue'), version=parameter.get('Version'),
                                   sequence_fps=str(sequence.frame_rate), physical_fps=str(asset.video_frame_rate),
                                   interpreted_fps=str(rate), reverse=reverse, constant_speed=str(constant),
                                   trim_seconds=str(clip.source_in.seconds), record_seconds=str(clip.record_start.seconds),
                                   zero_point_seconds=str(sequence.zero_point.seconds if sequence.zero_point else 0),
                                   source_origin_seconds=str(asset.start_time or 0),
                                   interpolation=clip.time_interpolation, enabled=clip.enabled)
                    yield analyze(context, clip.record_end.seconds)


def analyze(context, record_end):
    before, left, right, after = context['raw_keys']

    def span(first, last):
        return Fraction(int(last[0]) - int(first[0]), TICKS_PER_SECOND)

    def slope(first, last):
        return float((Fraction(last[1]) - Fraction(first[1])) / span(first, last))

    entering, exiting = slope(before, left), slope(right, after)
    duration = span(left, right)
    source_rate = float(Fraction(context['interpreted_fps']))
    timeline_rate = Fraction(context['sequence_fps'])
    record = Fraction(context['record_seconds'])
    start = record + Fraction(int(left[0]), TICKS_PER_SECOND) - Fraction(context['trim_seconds'])
    eligible = not context['reverse'] and Fraction(context['constant_speed']) == 1 and context['enabled']
    curves = models(entering, exiting, float(left[4]))
    displacement = float(Fraction(right[1]) - Fraction(left[1]))
    checks = {name: diagnostics(curve, entering, exiting, float(duration), source_rate, displacement)
              for name, curve in curves.items()}

    def sample(time):
        fraction = float((time - start) / duration)
        predictions = {name: (float(left[1]) + float(duration) * curve(fraction)) * source_rate
                       for name, curve in curves.items()}
        comparable = [value for name, value in predictions.items()
                      if checks[name]['saved_endpoint_error_frames'] < 1e-5]
        return dict(ticks=str(round(time * TICKS_PER_SECOND)), fraction=fraction,
                    frame=str(time * timeline_rate), visible=record <= time < record_end,
                    probe=eligible and record <= time < record_end and 0 < fraction < 1,
                    spread=max(comparable) - min(comparable) if comparable else None, predictions=predictions)

    frames = [sample(Fraction(frame, timeline_rate)) for frame in range(
        math.ceil(start * timeline_rate), math.floor((start + duration) * timeline_rate) + 1)]
    landmarks = [sample(start + duration * percent / 100) for percent in (10, 25, 50, 75, 90)]
    interior = [row for row in frames if 0 < row['fraction'] < 1]
    visible = [row for row in interior if row['probe']]
    peaks = []
    for first, second in combinations(curves, 2):
        def difference(row):
            return abs(row['predictions'][first] - row['predictions'][second])

        pair = {'models': [first, second]}
        for label, rows in [('saved', interior), ('probe', visible)]:
            if rows:
                peak = max(rows, key=difference)
                pair[label] = {'frame': peak['frame'], 'difference': difference(peak)}
        peaks.append(pair)
    return dict(**context, duration_seconds=str(duration), entering=entering, exiting=exiting,
                clock='forward' if eligible else 'hypothetical-forward-only', diagnostics=checks,
                frames=frames, landmarks=landmarks, pairwise_peaks=peaks)


def score(reports, observations):
    lookup = {(interval['id'], row['ticks']): row for interval in reports
              for row in interval['frames'] + interval['landmarks'] if row['probe']}
    groups = defaultdict(list)
    splits, seen = {}, set()
    for observation in observations:
        identity = observation['id']
        key = identity, observation['ticks']
        split = observation['split']
        project = identity.split(':')[0]
        if split not in ('calibration', 'held-out') or splits.setdefault(project, split) != split:
            raise ValueError('Calibration and validation require distinct projects')
        if key not in lookup or key in seen or not observation['premiere_version']:
            raise ValueError('Duplicate, missing version, or ineligible observation')
        seen.add(key)
        row = lookup[key]
        actual = observation.get('source_frame')
        displayed = observation.get('displayed_frame')
        if actual is None and displayed is None:
            raise ValueError('Missing independent measurement')
        if actual is not None and not math.isfinite(actual):
            raise ValueError('Invalid continuous position')
        if displayed is not None and (not isinstance(displayed, int) or observation.get('sampling') not in ('floor', 'nearest')):
            raise ValueError('A verified displayed-frame sampling rule is required')
        for name, predicted in row['predictions'].items():
            error = None if actual is None else abs(predicted - actual)
            discrete = math.floor(predicted + (.5 if observation.get('sampling') == 'nearest' else 0))
            mismatch = None if displayed is None else discrete != displayed
            groups[split, name].append((error, mismatch, row['fraction']))
    result = {}
    for (split, name), values in groups.items():
        errors = [error for error, _, _ in values if error is not None]
        mids = [error for error, _, fraction in values if fraction == .5 and error is not None]
        mismatches = [flag for _, flag, _ in values if flag is not None]
        result.setdefault(split, {})[name] = dict(
            count=len(errors), maximum=max(errors, default=None), mean=sum(errors) / len(errors) if errors else None,
            rms=math.sqrt(sum(error ** 2 for error in errors) / len(errors)) if errors else None,
            midpoint_mean=sum(mids) / len(mids) if mids else None, displayed_count=len(mismatches),
            displayed_mismatches=sum(mismatches) if mismatches else None)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('projects', nargs='+', type=Path)
    parser.add_argument('--observations', type=Path)
    args = parser.parse_args()
    reports = [item for path in args.projects for item in intervals(path)]
    observations = json.loads(args.observations.read_text()) if args.observations else []
    probes = [dict(id=item['id'], ticks=row['ticks'], frame=row['frame'], spread=row['spread'])
              for item in reports for row in item['frames'] if row['probe'] and row['spread'] is not None]
    print(json.dumps(dict(intervals=reports, probes=sorted(probes, key=lambda row: -row['spread']),
                          measured=score(reports, observations)), allow_nan=False, indent=2))


if __name__ == '__main__':
    main()
