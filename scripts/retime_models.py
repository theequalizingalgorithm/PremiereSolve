"""Research hypotheses only. Never imported by the converter."""

import math

from premieresolve.retime import speed_area


def power_area(fraction, exponent):
    if not 0 <= fraction <= 1 or not math.isfinite(exponent) or exponent <= 0:
        raise ValueError('Expected unit time and a finite positive exponent')
    distance = min(fraction, 1 - fraction)
    return max(0, fraction - .5) + (2 * distance) ** (exponent + 1) / (4 * (exponent + 1))


def power_position(fraction, exponent, start, duration, entering, exiting):
    return start + duration * (entering * fraction + (exiting - entering) * power_area(fraction, exponent))


def inverse(function, target):
    if target in (0, 1):
        return target
    low, high = 0., 1.
    for _ in range(55):
        middle = (low + high) / 2
        if function(middle) < target:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def cubic(first, second, end, fraction):
    remaining = 1 - fraction
    return 3 * remaining * fraction * (remaining * first + fraction * second) + fraction ** 3 * end


def models(entering, exiting, raw):
    """Displacement in source seconds per second of transition duration."""
    change = exiting - entering
    mean = (entering + exiting) / 2

    def integrated(area):
        return lambda fraction: entering * fraction + change * area(fraction)

    curves = {
        'hard-midpoint': integrated(lambda fraction: max(0, fraction - .5)),
        'smoothstep': integrated(lambda fraction: fraction ** 3 * (1 - fraction / 2)),
        'smootherstep': integrated(lambda fraction: fraction ** 4 * (2.5 - 3 * fraction + fraction ** 2)),
    }
    powers = {'linear': 1, 'power-2': 2, 'power-4': 4}
    if raw > 0:
        powers.update({'power-raw': raw, 'power-reciprocal': 1 / raw})
    for name, exponent in powers.items():
        curves[name] = integrated(lambda fraction, power=exponent: power_area(fraction, power))
    if 0 < raw <= 100:
        for divisor in (100, 200):
            arm = raw / divisor
            curves[f'speed-bezier-{divisor}'] = integrated(
                lambda fraction, width=arm: speed_area(fraction, (width, 0, 1 - width, 1)))

        def source_bezier(fraction):
            width = raw / 200
            parameter = inverse(lambda value: cubic(width, 1 - width, 1, value), fraction)
            return cubic(width * entering, mean - width * exiting, mean, parameter)

        curves['source-bezier-200'] = source_bezier
    if entering * exiting > 0:
        harmonic = 2 * entering * exiting / (entering + exiting)

        def elapsed(distance):
            return power_position(distance, 2, 0, harmonic, 1 / entering, 1 / exiting)

        curves['source-clock-power-2'] = lambda fraction: harmonic * inverse(elapsed, fraction)
    return curves


def diagnostics(curve, entering, exiting, duration, scale, displacement):
    """Grid diagnostics only; never substitute for measured host errors."""
    steps = 128
    values = [curve(index / steps) for index in range(steps + 1)]
    velocities = [(right - left) * steps for left, right in zip(values, values[1:])]
    accelerations = [(right - left) * steps / duration for left, right in zip(velocities, velocities[1:])]
    return {
        'saved_endpoint_error_frames': abs(values[-1] * duration - displacement) * scale,
        'edge_velocity_residuals': [velocities[0] - entering, velocities[-1] - exiting],
        'midpoint_velocity_jump_estimate': velocities[steps // 2] - velocities[steps // 2 - 1],
        'acceleration_range_per_second': [min(accelerations), max(accelerations)],
        'velocity_overshoot': max(0, max(velocities) - max(entering, exiting), min(entering, exiting) - min(velocities)),
        'symmetry_error_speed': max(abs(left + right - entering - exiting)
                                    for left, right in zip(velocities, reversed(velocities))),
    }
