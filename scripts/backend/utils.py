from __future__ import annotations


def clip(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def scale(value: float, low: float, high: float) -> float:
    if high <= low:
        return 0.0
    return clip((value - low) / (high - low), 0.0, 1.0)


def symmetric_scale(value: float, bound: float) -> float:
    if bound <= 0:
        return 0.5
    return clip((value + bound) / (2 * bound), 0.0, 1.0)
