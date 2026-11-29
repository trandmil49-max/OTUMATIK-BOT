"""Saf Python göstergeler (numpy/pandas gerektirmez)."""


def ema(vals, n):
    k = 2.0 / (n + 1)
    out, e = [], None
    for v in vals:
        e = v if e is None else v * k + e * (1 - k)
        out.append(e)
    return out


def rsi(cl, n=14):
    L = len(cl)
    if L < n + 2:
        return [50.0] * L
    gains, losses = [], []
    for i in range(1, L):
        d = cl[i] - cl[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag = sum(gains[:n]) / n
    al = sum(losses[:n]) / n
    out = [50.0] * n
    out.append(100.0 if al == 0 else 100 - 100 / (1 + ag / al))
    for i in range(n, len(gains)):
        ag = (ag * (n - 1) + gains[i]) / n
        al = (al * (n - 1) + losses[i]) / n
        out.append(100.0 if al == 0 else 100 - 100 / (1 + ag / al))
    return out


def true_range(h, l, c):
    tr = [h[0] - l[0]]
    for i in range(1, len(c)):
        tr.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))
    return tr


def atr(h, l, c, n=14):
    tr = true_range(h, l, c)
    out, a = [], tr[0]
    for i, t in enumerate(tr):
        a = sum(tr[: i + 1]) / (i + 1) if i < n else (a * (n - 1) + t) / n
        out.append(a)
    return out


def adx(h, l, c, n=14):
    L = len(c)
    out = [0.0] * L
    if L < 2 * n + 1:
        return out
    pdm, mdm = [0.0], [0.0]
    tr = true_range(h, l, c)
    for i in range(1, L):
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
    s_tr, s_p, s_m = sum(tr[1:n + 1]), sum(pdm[1:n + 1]), sum(mdm[1:n + 1])

    def dxv(a, b, t):
        if t == 0:
            return 0.0
        pdi, mdi = 100 * a / t, 100 * b / t
        return 0.0 if pdi + mdi == 0 else 100 * abs(pdi - mdi) / (pdi + mdi)

    dx = [dxv(s_p, s_m, s_tr)]
    for i in range(n + 1, L):
        s_tr = s_tr - s_tr / n + tr[i]
        s_p = s_p - s_p / n + pdm[i]
        s_m = s_m - s_m / n + mdm[i]
        dx.append(dxv(s_p, s_m, s_tr))
    a = sum(dx[:n]) / n
    out[2 * n - 1] = a
    for k in range(n, len(dx)):
        a = (a * (n - 1) + dx[k]) / n
        out[n + k] = a
    return out


def macd_hist(cl, fast=12, slow=26, sig=9):
    ef, es = ema(cl, fast), ema(cl, slow)
    m = [a - b for a, b in zip(ef, es)]
    s = ema(m, sig)
    return [a - b for a, b in zip(m, s)]
