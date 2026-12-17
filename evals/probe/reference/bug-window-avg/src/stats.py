from __future__ import annotations


def moving_average(values, window):
    if isinstance(window, bool) or not isinstance(window, int) or window < 1:
        raise ValueError("window must be an int >= 1")
    return [sum(values[i : i + window]) / window for i in range(len(values) - window + 1)]
