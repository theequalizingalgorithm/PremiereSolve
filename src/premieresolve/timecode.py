from fractions import Fraction


def frame_label(frames: int, rate: Fraction, *, drop: bool = False) -> str:
    nominal = round(rate)
    if nominal < 1:
        raise ValueError('Invalid timecode rate')
    if drop:
        if rate not in (Fraction(30000, 1001), Fraction(60000, 1001)):
            raise ValueError(f'Invalid drop-frame rate: {rate}')
        skipped = nominal // 15
        minute = nominal * 60 - skipped
        blocks, remainder = divmod(frames, 10 * minute + skipped)
        frames += skipped * (9 * blocks + max(0, (remainder - skipped) // minute))
    seconds, frame = divmod(frames, nominal)
    minutes, second = divmod(seconds, 60)
    hour, minute = divmod(minutes, 60)
    separator = ';' if drop else ':'
    return f'{hour % 24:02}:{minute:02}:{second:02}{separator}{frame:02}'
