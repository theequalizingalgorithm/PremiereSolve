"""Compare like-for-like tagged output frames without assuming a grading transform."""
import argparse
import json
import math
from pathlib import Path


def _encoding(image):
    if image.format != 'PNG' or image.mode != 'RGB' or getattr(image, 'is_animated', False):
        raise ValueError('Expected a single opaque RGB PNG frame')
    if 'transparency' in image.info:
        raise ValueError('Transparent frames need an explicit compositing background')
    profile = image.info.get('icc_profile')
    if not profile and 'srgb' not in image.info:
        raise ValueError('Missing ICC or sRGB output profile')
    return tuple(image.info.get(key) for key in ('icc_profile', 'srgb', 'gamma', 'chromaticity', 'cicp'))


def compare_frames(reference, candidate):
    from PIL import Image, ImageChops

    for path in (reference, candidate):
        with Path(path).open('rb') as stream:
            header = stream.read(26)
        if header[:8] != b'\x89PNG\r\n\x1a\n' or header[24:26] != b'\x08\x02':
            raise ValueError('Expected 8-bit RGB PNG; do not silently reduce reference precision')
    with Image.open(reference) as original, Image.open(candidate) as translated:
        if original.size != translated.size:
            raise ValueError('Frame dimensions differ')
        encoding = _encoding(original)
        if encoding != _encoding(translated):
            raise ValueError('Output profiles differ; export in the same color space')
        difference = ImageChops.difference(original, translated)
        pixels = original.width * original.height
        metrics = {}
        for channel in ('R', 'G', 'B'):
            histogram = difference.getchannel(channel).histogram()
            squared = sum(value * value * count for value, count in enumerate(histogram))
            metrics[channel] = dict(peak=max(value for value, count in enumerate(histogram) if count),
                                    rms=math.sqrt(squared / pixels), changed_pixels=pixels - histogram[0])
        return dict(size=original.size, profile='ICC' if encoding[0] else 'sRGB',
                    units='8-bit encoded RGB code values', channels=metrics,
                    changed_bounds=difference.getbbox())


def calibration_chart(destination):
    from PIL import Image, ImageDraw, PngImagePlugin

    frame = Image.new('RGB', (1920, 1080))
    draw = ImageDraw.Draw(frame)
    for index in range(512):
        color = tuple(round(255 * ((index >> shift) & 7) / 7) for shift in (6, 3, 0))
        left, top = index % 32 * 60, index // 32 * 60
        draw.rectangle((left, top, left + 59, top + 59), fill=color)
    for column in range(frame.width):
        value = round(255 * column / (frame.width - 1))
        draw.line((column, 960, column, 1079), fill=(value, value, value))
    tags = PngImagePlugin.PngInfo()
    tags.add(b'sRGB', bytes([0]))
    with Path(destination).open('xb') as stream:
        frame.save(stream, format='PNG', pnginfo=tags)


def calibrate_control(manifest):
    """Select a measured setting, never extrapolating beyond the supplied renders."""
    from PIL import Image, ImageChops

    path = Path(manifest)
    config = json.loads(path.read_text(encoding='utf-8'))
    limit = config['peak_limit']
    if type(limit) is not int or not 0 <= limit < 255:
        raise ValueError('Expected an explicit 8-bit peak error limit')
    samples = [config['training'], config['validation']]
    settings = set(samples[0]['candidates'])
    if len(settings) < 2 or settings != set(samples[1]['candidates']):
        raise ValueError('Use the same sweep of at least two settings on both images')
    results = []
    baseline = None
    for sample in samples:
        reference = path.parent / sample['premiere']
        neutral = path.parent / sample['premiere_neutral']
        if compare_frames(neutral, path.parent / sample['resolve_neutral'])['changed_bounds']:
            raise ValueError('Neutral renders differ before grading')
        if not compare_frames(neutral, reference)['changed_bounds']:
            raise ValueError('Control has no visible effect on this image')
        if baseline is not None:
            with Image.open(baseline) as first, Image.open(neutral) as second:
                if _encoding(first) != _encoding(second):
                    raise ValueError('Training and validation profiles differ')
                if first.size == second.size and not ImageChops.difference(first, second).getbbox():
                    raise ValueError('Validation requires a different image')
        baseline = neutral
        scores = {}
        for setting, render in sample['candidates'].items():
            channels = compare_frames(reference, path.parent / render)['channels'].values()
            scores[setting] = dict(rms=math.sqrt(sum(channel['rms'] ** 2 for channel in channels) / 3),
                                   peak=max(channel['peak'] for channel in channels))
        results.append(scores)
    training, validation = results
    best, runner_up = sorted(settings, key=lambda setting: training[setting]['rms'])[:2]
    if math.isclose(training[best]['rms'], training[runner_up]['rms']):
        raise ValueError('Training renders do not distinguish the best setting')
    accepted = all(scores[best]['peak'] <= limit for scores in results)
    return dict(control=config['control'], source_value=config['source_value'], peak_limit=limit,
                measured_setting=best if accepted else None, training=training, validation=validation)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('frames', nargs='*')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--chart')
    modes.add_argument('--calibrate')
    arguments = parser.parse_args()
    if arguments.chart and not arguments.frames:
        calibration_chart(arguments.chart)
    elif arguments.calibrate and not arguments.frames:
        print(json.dumps(calibrate_control(arguments.calibrate), indent=2))
    elif len(arguments.frames) == 2 and not (arguments.chart or arguments.calibrate):
        print(json.dumps(compare_frames(*arguments.frames), indent=2))
    else:
        parser.error('Provide two frames, --chart output.png, or --calibrate manifest.json')
