from __future__ import annotations


def merge_intervals(intervals, gap=0):
    pairs = []
    for item in intervals:
        start, end = item
        if start > end:
            raise ValueError("start must be <= end")
        pairs.append((start, end))
    pairs.sort()
    merged = []
    for start, end in pairs:
        if merged and start <= merged[-1][1] + gap:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def free_slots(intervals, lo, hi):
    if lo > hi:
        raise ValueError("lo must be <= hi")
    slots = []
    cursor = lo
    for start, end in merge_intervals(intervals):
        if end <= lo or start >= hi:
            continue
        if start > cursor:
            slots.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < hi:
        slots.append((cursor, hi))
    return slots
