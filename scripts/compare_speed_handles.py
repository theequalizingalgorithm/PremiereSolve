"""Compare hypothetical symmetric handle units without exporting any timeline."""

import argparse
import gzip
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from premieresolve.readers.premiere import TICKS_PER_SECOND
from premieresolve.retime import source_delta


def compare(path):
    with gzip.open(path) as stream:
        root = ET.parse(stream).getroot()
    for parameter in root.findall('TimeComponentParam'):
        entries = [entry.split(',') for entry in parameter.findtext('Keyframes', '').split(';') if entry.strip()]
        for index in range(1, len(entries) - 2):
            before, left, right, after = entries[index - 1:index + 3]
            if left[2] != '7' or right[2] != '8' or len(left) != 8 or left[4] != left[6]:
                continue
            width = float(left[4]) / 100
            if not 0 < width <= 1:
                continue
            def span(first, last):
                return (int(last[0]) - int(first[0])) / TICKS_PER_SECOND

            entering = (float(left[1]) - float(before[1])) / span(before, left)
            exiting = (float(after[1]) - float(right[1])) / span(right, after)
            duration = span(left, right)
            expected = float(right[1]) - float(left[1])
            candidates = [(arm, 0., 1 - arm, 1.) for arm in (width, width / 2)]
            ends = [source_delta(duration, duration, entering, exiting, controls) for controls in candidates]
            centers = [source_delta(duration / 2, duration, entering, exiting, controls) for controls in candidates]
            yield {'parameter': parameter.get('ObjectID'), 'key': index, 'fields': left[3:],
                   'max_endpoint_error_seconds': max(abs(end - expected) for end in ends),
                   'midpoint_difference_seconds': abs(centers[0] - centers[1])}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    print(json.dumps(list(compare(parser.parse_args().project)), indent=2))
