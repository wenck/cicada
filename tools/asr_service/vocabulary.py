"""The user's word list, from what the app sends to what the model hears as a hint.

The app sends every term, one per line, and bounds only the payload (LingClient.vocabularyPrompt).
How many terms the model takes is decided here, once: terms are joined with spaces and cut at a
whole term when the budget runs out, so the hint never ends in a fragment of one.

The character budget is adaptive: it is derived from the segment duration so the hint's latency
stays a small share of the segment. Two slopes are measured on this machine, warm Qwen3-ASR, 8 s
clip, real weights through the HTTP contract:
  - sweep (hint chars -> added latency): 100 -> 307 ms; 500 -> 435; 1000 -> 680; 1500 -> 948;
    2000 -> 1251; 2500 -> 1579; 3000 -> 1666; 4000 -> 2740. Least squares: intercept ~112 ms,
    slope ~0.60 ms per character. This is the conservative end and drives the 20%-of-segment guard.
  - multi-point calibration on the same 8 s window (new daemon, hints of 195, 1175 and 1987 chars,
    3 interleaved requests each): least squares over the 9 requests gives total request latency
    = 206.7 + 0.288 * chars (max residual 15.1 ms). That predicts 263.7 ms at the old daemon's
    198-char hint (old side measured 270 ms). This is the measured end and drives the 8 s bar:
    300 ms over the old side allows 198 + 300/0.288 = 1,240 chars, i.e. a total of ~570 ms.
The 8 s budget is 1,232 chars (44 two-heard-form terms, 1,231 chars), estimated total
206.7 + 0.288*1232 = 561 ms, under the 570 ms bar. A fixed 32,768-character budget made a 300-term
list cost ~4.2 s on an 8 s segment, a live-subtitle regression.
"""

import math
import re

# Latency model for the hint (measured, see module docstring). The conservative slope backs the
# 20%-of-segment guard; the calibrated slope backs the 8 s 300 ms delta target.
HINT_MS_PER_CHAR = 0.60
HINT_MS_PER_CHAR_MEASURED = 0.288
HINT_FIXED_MS = 112.0

# The old daemon (741236e) cut the hint at 200 characters (198 chars after the whole-term trim at
# 8 s); the 300 ms bar is the extra hint latency the new daemon may add over that baseline.
BASELINE_HINT_CHARS = 198
HINT_DELTA_BAR_MS = 300.0

# Share of the segment duration the hint may cost. The 8 s bar allows 198 + 300/0.288 = 1,240
# chars; 0.1064 gives floor((8000*0.1064 - 112) / 0.60) = 1,232 chars (44 terms, 1,231 chars),
# estimated delta 0.288*(1232 - 198) = 298 ms (total 561 ms <= 570 ms bar), and keeps every
# duration under the 20% hard guard the tests enforce at 2, 4, 8, 15 and 30 s.
HINT_LATENCY_SHARE = 0.1064

# Bounds on the budget.
#   FLOOR = 400 characters (~352 ms conservative: 112 + 0.60*400): even a very short segment keeps a
#     useful hint, and below ~1.4 s the fixed intercept dominates anyway. At 2 s the 20% guard
#     allows (400 - 112) / 0.60 = 480 characters, so 400 stays under it (352 ms = 17.6%).
#   CEILING = 5,100 characters (~3,172 ms conservative: 112 + 0.60*5100): a 30 s segment at 10.64%
#     affords floor((30000*0.1064 - 112) / 0.60) = 5,133 characters; the cap sits just below that
#     (3,172 ms = 10.6% of 30 s), so a hint never costs more than ~10.6% of the longest segment.
FLOOR = 400
CEILING = 5100

# Segment length used when a caller does not pass one: the app's configured max segment (8 s).
DEFAULT_SEGMENT_SECONDS = 8.0

# One term per line from the app. Only line breaks split: a term may contain spaces and commas
# inside parentheses (`Morpho (heard as 莫拉, 莫法)` is one term, not three).
_SPLIT = re.compile(r"[\r\n]+")


def terms(prompt):
    if not prompt:
        return []
    return [p.strip() for p in _SPLIT.split(prompt) if p.strip()]


def budget_for(segment_seconds=None):
    """Character budget for a hint on a segment of this many seconds.

    budget(s) = floor((s*1000*HINT_LATENCY_SHARE - HINT_FIXED_MS) / HINT_MS_PER_CHAR), clamped to
    [FLOOR, CEILING]. A missing duration uses DEFAULT_SEGMENT_SECONDS (8 s).
    """
    if segment_seconds is None:
        segment_seconds = DEFAULT_SEGMENT_SECONDS
    raw = (segment_seconds * 1000.0 * HINT_LATENCY_SHARE - HINT_FIXED_MS) / HINT_MS_PER_CHAR
    return max(FLOOR, min(CEILING, int(math.floor(raw))))


def hint_ms(budget):
    """Estimated hint latency in milliseconds for a character budget (the conservative model)."""
    return HINT_FIXED_MS + HINT_MS_PER_CHAR * budget


def hint_delta_ms(budget):
    """Estimated added hint latency over the old daemon's 198-char hint (the measured A/B slope)."""
    return HINT_MS_PER_CHAR_MEASURED * (budget - BASELINE_HINT_CHARS)


def context(prompt, segment_seconds=None, budget=None):
    """The model's domain hint and what it took: (context, offered, used).

    `used` counts whole terms only. A term longer than the budget on its own is dropped rather than
    split, which is the difference between a usable hint and a dangling fragment — and it is
    dropped *alone*: the rest of the list still goes. The app sends most-recently-used first, so a
    single over-long term at the head must not cost the user every other term they have.
    With no explicit budget, the budget comes from `segment_seconds` (default 8 s).
    """
    if budget is None:
        budget = budget_for(segment_seconds)
    offered = terms(prompt)
    kept, length = [], 0
    for term in offered:
        add = len(term) + (1 if kept else 0)
        if length + add > budget:
            continue  # this term does not fit; a shorter one after it still might
        kept.append(term)
        length += add
    return (" ".join(kept) or None, len(offered), len(kept))
