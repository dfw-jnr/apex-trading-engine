"""Breaks of structure and the external range, the way @thesuitedtrader's two videos teach them.

Everything here is written for sells; negate the prices (and swap highs and lows) for buys. Tested with
tools/bos_test.py and tools/external_test.py, and run as practice trials by apex/structure_trial.py.
"""

from __future__ import annotations

import numpy as np

TOP = 0.62  # the part of the external range, from its low, where the supply near the external high begins


def swing_highs(h, k):
    return [p for p in range(k, len(h) - k) if h[p] == h[p - k : p + k + 1].max()]


def breaks(o, h, lo, c, atr, k):
    """Every close below the last swing low: (i, valid, top candle, low broken, kept high before it)."""
    out, highs, low_at, done = [], [], -1, True
    for i in range(2 * k, len(c)):
        p = i - k
        if h[p] == h[p - k : i + 1].max():
            highs.append(p)
        if lo[p] == lo[p - k : i + 1].min():
            low_at, done = p, False
        if done or low_at < 0 or c[i] >= lo[low_at]:
            continue
        done = True
        top = low_at + 1 + int(np.argmax(h[low_at + 1 : i + 1]))
        before = next((x for x in reversed(highs) if x < low_at), None)
        if before is None or h[top] - lo[low_at] < atr[i]:
            continue
        out.append((i, bool(h[top] > h[before]), top, low_at))
    return out


def external(h, lo, c, big):
    """For every candle: trend (-1, 0, +1), external high, external low and where each was made."""
    n = len(c)
    trend, top, low = np.zeros(n, int), np.zeros(n, int), np.zeros(n, int)
    highs, lows = set(swing_highs(h, big)), set(swing_highs(-lo, big))
    side, t, b, last_high, last_low = 0, 0, 0, None, None  # last_*: the newest big swings
    for i in range(n):
        last_high = i - big if i - big in highs else last_high
        last_low = i - big if i - big in lows else last_low
        if side == 0:
            if last_low is not None and c[i] < lo[last_low]:
                side, t = -1, last_low + int(np.argmax(h[last_low : i + 1]))
                b = t + int(np.argmin(lo[t : i + 1]))
            elif last_high is not None and c[i] > h[last_high]:
                side, b = 1, last_high + int(np.argmin(lo[last_high : i + 1]))
                t = b + int(np.argmax(h[b : i + 1]))
        elif side < 0:
            if c[i] > h[t]:  # through the external high: the trend turns up from the external low
                side, t = 1, i
            elif lo[i] < lo[b]:
                if last_low == b:  # a new low after a real pull-back: its top is the new external high
                    t = b + int(np.argmax(h[b : i + 1]))
                b = i
        else:
            if c[i] < lo[b]:
                side, b = -1, i
            elif h[i] > h[t]:
                if last_high == t:
                    b = t + int(np.argmin(lo[t : i + 1]))
                t = i
        trend[i], top[i], low[i] = side, t, b
    return trend, top, low


def supply(o, c, peak, start):
    """The candle whose open is the edge of the supply under a high: the last one that rose into it."""
    return next((x for x in range(peak, start - 1, -1) if c[x] > o[x]), peak)


def zones(h, lo, c, atr, trend, top, low):
    """(candle, entry, stop, goal): the first time price is 70% of the way back to the external high."""
    out, used = [], None
    for i in range(100, len(c) - 1):
        t, b = top[i], low[i]
        if trend[i] >= 0 or h[t] - lo[b] < 4 * atr[i]:
            continue
        level = lo[b] + 0.7 * (h[t] - lo[b])
        if used != (t, b) and h[i + 1] >= level and c[i] < level and b < i:
            used = (t, b)
            out.append((i, level, h[t] + 0.1 * atr[i], lo[b]))
    return out


def sweeps(h, lo, c, atr, trend, top, low, swing):
    """(candle, stop, goal): price took an internal high near the external high and closed back under it."""
    out = []
    small = np.array(swing_highs(h, swing), dtype=int)
    leg, inside, taken = None, [], {}
    for i in range(100, len(c)):
        t, b = top[i], low[i]
        hi, bottom = h[t], lo[b]
        if trend[i] >= 0 or hi - bottom < 4 * atr[i]:
            continue
        if leg != (t, b):
            leg, taken = (t, b), {}
            between = small[np.searchsorted(small, t, "right") : np.searchsorted(small, b)]
            inside = [x for x in between if h[x] >= bottom + TOP * (hi - bottom)]
        for x in list(inside):
            if x not in taken and h[i] > h[x]:
                taken[x] = i
            if x in taken:
                if i - taken[x] > 6 or h[i] > hi:
                    inside.remove(x)
                elif c[i] < h[x]:
                    out.append((i, h[taken[x] : i + 1].max() + 0.1 * atr[i], bottom))
                    inside = []
                    break
    return out
