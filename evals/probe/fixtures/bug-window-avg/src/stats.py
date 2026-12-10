from __future__ import annotations


def moving_average(values, window):
    """Mean of each consecutive window of `values`."""
    result = []
    for i in range(len(values) - window):
        chunk = values[i : i + window]
        result.append(sum(chunk) // window)
    return result
