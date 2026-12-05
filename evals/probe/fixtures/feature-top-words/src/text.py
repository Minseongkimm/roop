from __future__ import annotations

import re


def tokenize(text):
    return re.findall(r"[a-z']+", text.lower())
