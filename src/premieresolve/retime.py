"""Integrate a normalized cubic speed envelope on its elapsed-time axis."""

import math


def _coefficients(first, second):
    return 3 * first, 3 * (second - 2 * first), 1 + 3 * (first - second)


def speed_area(elapsed, controls):
    """Return the integral of normalized velocity, not its instantaneous value."""
    first_time, first_speed, second_time, second_speed = controls
    if not (0 <= elapsed <= 1 and 0 <= first_time <= 1 and 0 <= second_time <= 1
            and math.isfinite(first_speed) and math.isfinite(second_speed)):
        raise ValueError('Invalid normalized speed envelope')
    clock = _coefficients(first_time, second_time)
    velocity = _coefficients(first_speed, second_speed)
    lower, upper = 0., 1.
    parameter = elapsed
    if 0 < elapsed < 1:
        for _ in range(55):
            parameter = (lower + upper) / 2
            time = parameter * (clock[0] + parameter * (clock[1] + parameter * clock[2]))
            if time == elapsed:
                break
            if time < elapsed:
                lower = parameter
            else:
                upper = parameter
    return math.fsum(speed * coefficient * degree * parameter ** (power + degree) / (power + degree)
                     for power, speed in enumerate(velocity, 1)
                     for degree, coefficient in enumerate(clock, 1))


def source_delta(elapsed, duration, entering, exiting, controls):
    """Return source seconds traversed since the start of a speed change."""
    if duration <= 0 or not all(math.isfinite(value) for value in (duration, entering, exiting)):
        raise ValueError('Invalid speed transition')
    return entering * elapsed + duration * (exiting - entering) * speed_area(elapsed / duration, controls)
