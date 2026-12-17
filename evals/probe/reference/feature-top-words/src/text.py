from __future__ import annotations

import re
from collections import Counter


def tokenize(text):
    return re.findall(r"[a-z']+", text.lower())


def top_words(text, n, stopwords=frozenset()):
    if n <= 0:
        return []
    skip = {word.lower() for word in stopwords}
    words = [word.strip("'") for word in tokenize(text)]
    counts = Counter(word for word in words if word and word not in skip)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return ordered[:n]
