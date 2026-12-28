"""Inspect one numbered-footage control run, without fitting an origin or rounding rule."""

import argparse
from collections import defaultdict
import csv
from fractions import Fraction
import json
from pathlib import Path


def inspect(rows, rendered, origin):
    groups = defaultdict(dict)
    errors = []
    for kind, layer, ticks, sound, transform, offset, status, value, period in rows:
        if int(status):
            errors.append(dict(kind=kind, ticks=ticks, status=status, layer=layer))
            continue
        if kind not in ('media', 'timecode') or (kind == 'media' and int(period) <= 0):
            raise ValueError('Unknown probe record or invalid media clock')
        channel = ':'.join((kind, layer, sound, transform, offset))
        position = Fraction(int(value), int(period)) if kind == 'media' else Fraction(int(value))
        if ticks in groups[channel]:
            raise ValueError('Use one run and layer per numbered-footage comparison')
        groups[channel][ticks] = position
    summary = {}
    for channel, values in groups.items():
        paired = [(position - origin, rendered[ticks]) for ticks, position in values.items() if ticks in rendered]
        residuals = [float(position - number) for position, number in paired]
        remainders = {position % 1 for position in values.values()}
        summary[channel] = dict(samples=len(values), distinct_fractional_phases=len(remainders),
                                changing_subframe_phase=len(remainders) > 1, compared=len(paired),
                                residual_range=[min(residuals), max(residuals)] if paired else None,
                                floor_mismatches=sum(position // 1 != number for position, number in paired) if paired else None,
                                nearest_mismatches=sum((position + Fraction(1, 2)) // 1 != number
                                                       for position, number in paired) if paired else None)
    return dict(channels=summary, errors=errors)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    parser.add_argument('rendered', type=Path, help='JSON object: sequence tick string to visible frame number')
    parser.add_argument('--origin', type=Fraction, default=Fraction(0), help='Known frame origin, not a fitted offset')
    options = parser.parse_args()
    with options.capture.open(newline='') as stream:
        print(json.dumps(inspect(csv.reader(stream), json.loads(options.rendered.read_text()), options.origin), indent=2))
