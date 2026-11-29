import math, random

def make_trend(n, start, drift, noise, iv_ms, end_ms, vol=1000.0, seed=1, breakout=True):
    """Kapanmış mumlar üretir; son mum breakout+hacim spike."""
    rnd = random.Random(seed)
    out, p = [], start
    t0 = end_ms - n * iv_ms
    for i in range(n):
        o = p
        move = drift * p + rnd.gauss(0, noise * p)
        c = o + move
        hi = max(o, c) + abs(rnd.gauss(0, noise * p * 0.4))
        lo = min(o, c) - abs(rnd.gauss(0, noise * p * 0.4))
        v = vol * (1 + rnd.random() * 0.3)
        out.append([t0 + i * iv_ms, o, hi, lo, c, v])
        p = c
    if breakout:
        k = out[-1]
        prev_hi = max(x[2] for x in out[-14:-1])
        k[4] = prev_hi * 1.0012; k[2] = k[4] * 1.0005; k[1] = k[4] * 0.9985; k[3] = k[1] * 0.9995; k[5] = vol * 2.5
    return [tuple(x) for x in out]


def _candles(closes, end_ms, iv_ms, vols=None, wick=0.15):
    n = len(closes)
    t0 = end_ms - n * iv_ms
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        o = prev
        out.append((t0 + i * iv_ms, o, max(o, c) + wick, min(o, c) - wick, c, (vols[i] if vols else 1000.0)))
        prev = c
    return out


def make_double_top(end_ms, iv_ms, invert=False):
    """Deterministik çift tepe (invert=True -> çift dip). Son mum boyun çizgisini kırar, hacim 2.5x."""
    cl = []
    p = 98.0
    for i in range(60):                     # yavaş yükseliş
        p += 0.083 + (0.03 if i % 2 else -0.03)
        cl.append(p)
    for _ in range(10): p += 0.2;  cl.append(p)     # 1. tepe
    for _ in range(10): p -= 0.25; cl.append(p)     # boyun
    for _ in range(10): p += 0.252; cl.append(p)    # 2. tepe
    for _ in range(8):  p -= 0.375; cl.append(p)    # boyun kırılımı
    vols = [1000.0] * len(cl)
    vols[-1] = 2500.0
    if invert:
        cl = [200.0 - x for x in cl]
    return _candles(cl, end_ms, iv_ms, vols)


def make_range_bounce(end_ms, iv_ms, invert=False):
    """Yatay bant 100-105 (5 temaslı destek/direnç), son mum destekten reddedilme (invert=True: dirençten)."""
    import math
    cl = [102.5 - 2.5 * math.cos(2 * math.pi * i / 20) for i in range(100)]
    vols = [1000.0] * 101
    vols[-1] = 2000.0
    out = _candles(cl, end_ms, iv_ms, vols[:-1])
    prev_close = cl[-1]
    t = out[-1][0] + iv_ms
    last = (t, prev_close, 100.95, 99.55, 100.85, 2000.0)
    out = out + [last]
    if invert:
        out = [(k[0], 205.0 - k[1], 205.0 - k[3], 205.0 - k[2], 205.0 - k[4], k[5]) for k in out]
    return out
