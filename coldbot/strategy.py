"""Day-trader stratejisi v3 — YER (destek/direnç) odaklı.

Giriş türleri:
  bounce    : güçlü destekten LONG / dirençten SHORT (seviyeye değip reddedilen mum)
  retest    : kırılan seviyeye geri dönüş testi (trend yönünde)
  pullback  : trend içinde EMA21 geri çekilişi (karşı seviyeden uzakta)
  double_*  : çift tepe / çift dip boyun çizgisi kırılımı (ters yön)
Kural: destekte short, dirençte long YOK. Pump/dump'ın zirvesinde kovalama YOK.

Mum: (t_ms, open, high, low, close, volume).  Seviyeler yüzde olarak üretilir (sl_pct/tp_pct).
"""
import re

from . import config as C
from .indicators import adx, atr, ema, macd_hist, rsi

NONCRYPTO_RE = re.compile(r"^NC(CO|SK|FX|SI)")


def is_crypto(bx_symbol: str) -> bool:
    return not NONCRYPTO_RE.match(bx_symbol)


def split_closed(kl, iv_ms, now_ms):
    if not kl:
        return [], None
    return [k for k in kl if k[0] + iv_ms <= now_ms], kl[-1][4]


# ---------------------------------------------------------------- yapı
def pivots(h, l, k=3):
    hi, lo = [], []
    for i in range(k, len(h) - k):
        if h[i] > max(h[i - k:i]) and h[i] >= max(h[i + 1:i + k + 1]):
            hi.append(i)
        if l[i] < min(l[i - k:i]) and l[i] <= min(l[i + 1:i + k + 1]):
            lo.append(i)
    return hi, lo


def key_levels(pts15, pts1h, tol):
    """[(fiyat, ağırlık)]: 15dk pivot=1, 1sa pivot=2; ağırlık>=2 anlamlı seviye."""
    items = sorted([(p, 1) for p in pts15] + [(p, 2) for p in pts1h])
    clusters = []
    for p, w in items:
        if clusters and p - clusters[-1]["hi"] <= tol:
            c = clusters[-1]
            c["ps"].append(p); c["w"] += w; c["hi"] = p
        else:
            clusters.append(dict(ps=[p], w=w, hi=p))
    return [(sum(c["ps"]) / len(c["ps"]), c["w"]) for c in clusters if c["w"] >= 2]


def double_pattern(h, l, c, atrv, hi_idx, lo_idx):
    n, price = len(c), c[-1]
    base = max(0, n - 90)
    tol = max(0.4 * atrv, 0.002 * price)
    found = []
    hs = [i for i in hi_idx if i >= base]
    if len(hs) >= 2:
        i1, i2 = hs[-2], hs[-1]
        top = max(h[i1], h[i2])
        if 8 <= i2 - i1 <= 40 and abs(h[i1] - h[i2]) <= tol and n - 1 - i2 <= 45 \
                and top >= max(h[base:]) - 0.3 * atrv \
                and top - min(l[max(0, i1 - 30):i1 + 1]) >= 3.0 * atrv:
            neck = min(l[i1:i2 + 1])
            if top - neck >= 2.0 * atrv and price <= top + 0.3 * atrv:
                j = next((x for x in range(i2 + 1, n) if c[x] < neck), None)
                found.append(dict(kind="top", level=top, neck=neck, i2=i2,
                                  confirmed=j is not None and price < neck, fresh=j is not None and j >= n - 4))
    ls = [i for i in lo_idx if i >= base]
    if len(ls) >= 2:
        i1, i2 = ls[-2], ls[-1]
        bot = min(l[i1], l[i2])
        if 8 <= i2 - i1 <= 40 and abs(l[i1] - l[i2]) <= tol and n - 1 - i2 <= 45 \
                and bot <= min(l[base:]) + 0.3 * atrv \
                and max(h[max(0, i1 - 30):i1 + 1]) - bot >= 3.0 * atrv:
            neck = max(h[i1:i2 + 1])
            if neck - bot >= 2.0 * atrv and price >= bot - 0.3 * atrv:
                j = next((x for x in range(i2 + 1, n) if c[x] > neck), None)
                found.append(dict(kind="bottom", level=bot, neck=neck, i2=i2,
                                  confirmed=j is not None and price > neck, fresh=j is not None and j >= n - 4))
    return max(found, key=lambda x: x["i2"]) if found else None


# ---------------------------------------------------------------- hazırlık
def prepare(c15, live, c1h, c4h=None):
    if len(c15) < 60 or len(c1h) < 55 or not live:
        return None
    n = len(c15)
    o = [x[1] for x in c15]; h = [x[2] for x in c15]; l = [x[3] for x in c15]
    c = [x[4] for x in c15]; v = [x[5] for x in c15]
    e9, e21, e50 = ema(c, 9), ema(c, 21), ema(c, 50)
    a, ad, r, mh = atr(h, l, c), adx(h, l, c), rsi(c), macd_hist(c)
    atrv, price = a[-1], c[-1]
    avg_v = sum(v[-21:-1]) / 20
    c1 = [x[4] for x in c1h]

    hi_idx, lo_idx = pivots(h, l, 3)
    pts15 = [h[i] for i in hi_idx if i >= n - 120] + [l[i] for i in lo_idx if i >= n - 120]
    h1h, h1l = [x[2] for x in c1h], [x[3] for x in c1h]
    hi1, lo1 = pivots(h1h, h1l, 2)
    m1 = len(c1h)
    pts1h = [h1h[i] for i in hi1 if i >= m1 - 100] + [h1l[i] for i in lo1 if i >= m1 - 100]
    levels = key_levels(pts15, pts1h, max(0.5 * atrv, 0.0015 * price))

    h4 = None
    if c4h and len(c4h) >= 55:
        c4 = [x[4] for x in c4h]
        h4 = dict(e20=ema(c4, 20)[-1], e50=ema(c4, 50)[-1], c=c4[-1])

    return dict(
        price=price, live=live, open=o[-1], high=h[-1], low=l[-1], prev_close=c[-2],
        prev_open=o[-2], prev_high=h[-2], prev_low=l[-2],
        e9=e9[-1], e21=e21[-1], e50=e50[-1],
        rsi=r[-1], atr=atrv, adx=ad[-1], mh=mh[-1], mh_prev=mh[-2],
        vr=(v[-1] / avg_v) if avg_v > 0 else 1.0,
        vr3=(max(v[-3:]) / avg_v) if avg_v > 0 else 1.0,
        hi_s=max(h[-12:]), lo_s=min(l[-12:]),
        highs4=h[-4:], lows4=l[-4:], closes=c[-30:],
        rng3=max(h[i] - l[i] for i in (-1, -2, -3)),
        atr_pct=atrv / price,
        net6=price / c[-7] - 1, max6=max(c[-7:]), min6=min(c[-7:]),
        chg4h=price / c[-17] - 1, max16=max(c[-17:]), min16=min(c[-17:]),
        h1_e20=ema(c1, 20)[-1], h1_e50=ema(c1, 50)[-1], h1_c=c1[-1],
        h4=h4, levels=levels, pattern=double_pattern(h, l, c, atrv, hi_idx, lo_idx),
    )


def btc_context(c15, c1h):
    if len(c15) < 10 or len(c1h) < 55:
        return None
    c1 = [x[4] for x in c1h]
    e20, e50 = ema(c1, 20)[-1], ema(c1, 50)[-1]
    trend = 1 if (e20 > e50 and c1[-1] > e50) else -1 if (e20 < e50 and c1[-1] < e50) else 0
    c = [x[4] for x in c15]
    mom = (c[-1] / c[-4] - 1) * 100
    mom1h = (c1[-1] / c1[-4] - 1) * 100
    status = "Healthy" if (abs(mom) < 0.5 and abs(mom1h) < 1.2) else ("Strong Up" if mom + mom1h > 0 else "Strong Down")
    return dict(trend=trend, mom=mom, mom1h=mom1h, status=status)


# ---------------------------------------------------------------- tetikleyiciler
def _bounce(dr, p):
    """Güçlü seviyeye değip reddedilen mum: destekten LONG, dirençten SHORT."""
    atrv = p["atr"]
    o, h, l, c = p["open"], p["high"], p["low"], p["price"]
    rng = h - l
    if rng < 0.5 * atrv or p["vr"] < 0.8:
        return None
    best = None
    for L, w in p["levels"]:
        if w < 4:                      # yalnızca çok güçlü seviyeler
            continue
        if dr > 0:
            lo2 = min(l, p["prev_low"])
            touched = L - 0.8 * atrv <= lo2 <= L + 0.3 * atrv
            held = c > L + 0.1 * atrv
            rej = (min(o, c) - l) / rng >= 0.5 and c > o and (c - l) / rng >= 0.65
            engulf = c > o and p["prev_close"] < p["prev_open"] and c > p["prev_open"]
            ok = touched and held and (rej or engulf) and p["rsi"] <= 55
        else:
            hi2 = max(h, p["prev_high"])
            touched = L - 0.3 * atrv <= hi2 <= L + 0.8 * atrv
            held = c < L - 0.1 * atrv
            rej = (h - max(o, c)) / rng >= 0.5 and c < o and (h - c) / rng >= 0.65
            engulf = c < o and p["prev_close"] > p["prev_open"] and c < p["prev_open"]
            ok = touched and held and (rej or engulf) and p["rsi"] >= 45
        if ok and (best is None or w > best[1]):
            best = (L, w)
    return best


def _retest(dr, p):
    """Kırılan seviyeye geri test (kırılım gerçek: >=0.4 ATR ötesinde kapanış var, öncesi diğer tarafta)."""
    atrv = p["atr"]
    o, h, l, c = p["open"], p["high"], p["low"], p["price"]
    rng = h - l
    if rng < 0.4 * atrv:
        return None
    closes = p["closes"]
    for L, w in p["levels"]:
        if w < 3:
            continue
        beyond = [i for i, cl in enumerate(closes[:-1]) if dr * (cl - L) > 0.4 * atrv]
        if not beyond or not any(dr * (cl - L) < 0 for cl in closes[:beyond[0]][-10:]):
            continue
        if dr > 0:
            touched = min(l, p["prev_low"]) <= L + 0.3 * atrv
            conf = c > o and (c - l) / rng >= 0.55
        else:
            touched = max(h, p["prev_high"]) >= L - 0.3 * atrv
            conf = c < o and (h - c) / rng >= 0.55
        if touched and conf and dr * (c - L) > 0.05 * atrv and dr * (c - L) <= 1.2 * atrv:
            return (L, w)
    return None


# ---------------------------------------------------------------- ana değerlendirme
def _eval_side(side, p, btc, dv, crypto, final=True, min_score=None, no_deriv_extra=None):
    dr = 1 if side == "LONG" else -1
    atrv, price = p["atr"], p["price"]
    pat = p["pattern"]

    if pat:
        if dr > 0 and pat["kind"] == "top" and (pat["confirmed"] or pat["level"] - price <= 1.5 * atrv):
            return None, "double_top_against"
        if dr < 0 and pat["kind"] == "bottom" and (pat["confirmed"] or price - pat["level"] <= 1.5 * atrv):
            return None, "double_bottom_against"
    rev = None
    if pat and pat["confirmed"] and pat["fresh"] and \
            ((dr < 0 and pat["kind"] == "top") or (dr > 0 and pat["kind"] == "bottom")):
        if dr * (pat["neck"] - price) <= 0.8 * atrv and p["vr"] >= 1.0 and \
                ((dr < 0 and p["rsi"] <= 55) or (dr > 0 and p["rsi"] >= 45)):
            rev = pat

    if not 0.0025 <= p["atr_pct"] <= 0.03:
        return None, "atr_range"
    drift = dr * (p["live"] - price)
    if drift > 0.8 * atrv or drift < -0.5 * atrv:
        return None, "drift"

    # --- tetikleyici seçimi ---
    trig, lvl = None, None
    if rev:
        trig = "double_top" if dr < 0 else "double_bottom"
    else:
        b = _bounce(dr, p)
        if b:
            trig, lvl = "bounce", b
    if not trig:
        h4 = p["h4"]
        trend_ok = (dr * (p["h1_e20"] - p["h1_e50"]) > 0 and dr * (p["h1_c"] - p["h1_e50"]) > 0
                    and not (h4 and dr * (h4["e20"] - h4["e50"]) < 0 and dr * (h4["c"] - h4["e50"]) < 0))
        if not trend_ok:
            return None, "no_trigger_trend"
        rt = _retest(dr, p)
        if rt:
            trig, lvl = "retest", rt
        elif dr * (p["e21"] - p["e50"]) > 0 and dr * (price - p["e21"]) >= -0.2 * atrv and p["adx"] >= 25 \
                and (not h4 or dr * (h4["e20"] - h4["e50"]) > 0) \
                and ((dr > 0 and 50 <= p["rsi"] <= 66) or (dr < 0 and 34 <= p["rsi"] <= 50)) \
                and dr * (price - p["e21"]) <= 1.6 * atrv:
            if dr > 0:
                pull = (min(p["lows4"]) <= p["e21"] + 0.3 * atrv and price > p["e9"]
                        and price > p["open"] and price > p["prev_close"])
            else:
                pull = (max(p["highs4"]) >= p["e21"] - 0.3 * atrv and price < p["e9"]
                        and price < p["open"] and price < p["prev_close"])
            if pull:
                trig = "pullback"
        if not trig:
            return None, "no_trigger"

    # --- kovalama filtresi: hareketin zirvesinde/dibinde yeni pozisyon yok (geri çekilmişse serbest) ---
    if trig != "bounce":
        if p["rng3"] > 2.2 * atrv and dr * (price - p["prev_close"]) > 0:
            return None, "spike"
        if p["vr3"] > 4.0 and dr * (price - p["prev_close"]) > 0:
            return None, "volume_climax"
    if dr * p["net6"] > max(0.025, 5 * p["atr_pct"]):
        if (dr > 0 and price >= p["max6"] - 0.8 * atrv) or (dr < 0 and price <= p["min6"] + 0.8 * atrv):
            return None, "pump_6c"
    if dr * p["chg4h"] > max(0.05, 10 * p["atr_pct"]):
        if (dr > 0 and price >= p["max16"] - 1.0 * atrv) or (dr < 0 and price <= p["min16"] + 1.0 * atrv):
            return None, "pump_4h"

    # --- BTC / piyasa rejimi ---
    btc_pts = None
    if crypto and btc:
        if dr * btc["mom"] < -0.5 or (dr * btc["trend"] < 0 and abs(btc["mom"]) > 0.3 and trig != "bounce"):
            return None, "btc_against"
        if dr * btc["mom1h"] < -1.2:
            return None, "btc_1h_against"
        btc_pts = 10 if dr * btc["trend"] > 0 else 6 if btc["trend"] == 0 else 3

    # --- YER filtresi: karşı seviyenin dibinde işlem yok (destekte short / dirençte long) ---
    ahead = sorted(((abs(L - price), L, w) for L, w in p["levels"] if dr * (L - price) > 0))
    if trig not in ("double_top", "double_bottom") and ahead and ahead[0][0] < 0.9 * atrv:
        return None, "at_resistance" if dr > 0 else "at_support"

    # --- SL / TP ---
    nxt = ahead[0][0] if ahead else None
    if rev:
        height = abs(rev["level"] - rev["neck"])
        sl_price = (rev["neck"] + 0.4 * height + 0.2 * atrv) if dr < 0 else (rev["neck"] - 0.4 * height - 0.2 * atrv)
        tp_price = rev["neck"] - height if dr < 0 else rev["neck"] + height
        sl_dist, tp_dist = abs(sl_price - price), abs(tp_price - price)
        if dr * (tp_price - price) <= 0 or dr * (price - sl_price) <= 0 or tp_dist < C.MIN_RR * sl_dist:
            return None, "rr_poor"
        tp_dist = min(tp_dist, 2.5 * sl_dist)
    elif trig in ("bounce", "retest"):
        L = lvl[0]
        extreme = min(p["low"], p["prev_low"]) if dr > 0 else max(p["high"], p["prev_high"])
        stop_at = min(extreme, L) - 0.3 * atrv if dr > 0 else max(extreme, L) + 0.3 * atrv
        sl_dist = min(max(abs(price - stop_at), 1.0 * atrv), 2.5 * atrv)
        tp_dist = sl_dist * C.TARGET_RR
        if nxt is not None:
            tp_dist = min(tp_dist, nxt * 0.95)       # bir sonraki seviyenin önünde çık
        if tp_dist < C.MIN_RR * sl_dist:
            return None, "rr_poor"
    else:
        struct = ((price - p["lo_s"]) if dr > 0 else (p["hi_s"] - price)) + 0.2 * atrv
        sl_dist = min(max(struct, 1.4 * atrv), 2.5 * atrv)
        tp_dist = sl_dist * C.TARGET_RR
        if nxt is not None and nxt < 0.9 * tp_dist:
            return None, "no_room"
    sl_pct, tp_pct = sl_dist / price, tp_dist / price
    if sl_pct * 100 > C.MAX_SL_PCT:
        return None, "sl_too_wide"
    if tp_pct * 100 < C.MIN_TP_PCT:
        return None, "tp_too_small"
    room = (nxt / tp_dist) if nxt is not None else None

    if not final:
        return True, trig

    # --- puanlama ---
    comps = {}
    if trig in ("pullback", "retest"):
        t = 10 + (10 if (dr * (p["e9"] - p["e21"]) > 0 and dr * (p["e21"] - p["e50"]) > 0) else 5)
        comps["Trend"] = (t, 20)
    r = p["rsi"]
    m = 6 if (dr * p["mh"] > 0 and dr * (p["mh"] - p["mh_prev"]) > 0) else 3 if dr * p["mh"] > 0 else 0
    m += 4 if ((dr > 0 and 52 <= r <= 64) or (dr < 0 and 36 <= r <= 48)) else 2
    vr = p["vr"]
    if trig == "bounce":
        comps["Reversal Candle"] = (15 if (lvl[1] >= 4 or vr >= 1.3) else 12, 15)
        m = 10 if ((dr > 0 and r <= 45) or (dr < 0 and r >= 55)) else 6     # bounce'ta momentum = aşırılıktan dönüş
    elif trig == "retest":
        comps["Retest"] = (14, 15)
    elif trig in ("double_top", "double_bottom"):
        comps["Pattern"] = (15 if vr >= 1.3 else 12, 15)
    else:
        comps["Structure"] = (10, 15)
    comps["Momentum"] = (m, 10)
    comps["Volume"] = (10 if vr >= 2 else 8 if vr >= 1.5 else 5 if vr >= 1.2 else 3, 10)
    ax = p["adx"]
    if trig not in ("bounce",):
        comps["Trend Strength"] = (10 if ax >= 30 else 8 if ax >= 25 else 5, 10)
    if lvl:
        comps["Levels"] = (10 if lvl[1] >= 4 else 8 if lvl[1] >= 3 else 6, 10)
    else:
        comps["Levels"] = (8 if room is None else 10 if room >= 2 else 7 if room >= 1.3 else 4, 10)
    if btc_pts is not None:
        comps["BTC"] = (btc_pts, 10)

    deriv_used = False
    if dv:
        f = dv.get("funding")
        if f is not None:
            cost = dr * f
            if cost > 0.0004:
                return None, "funding_extreme"
            hist = dv.get("funding_hist")
            if hist and len(hist) >= 8:
                mean = sum(hist) / len(hist)
                sd = max((sum((x - mean) ** 2 for x in hist) / len(hist)) ** 0.5, 1e-5)
                if dr * (f - mean) / sd > 1.5 and cost > 0.0001:
                    return None, "funding_crowded"
            comps["Funding"] = (10 if cost <= -0.0001 else 8 if cost <= 0.0001 else 5 if cost <= 0.0002 else 2, 10)
        g = dv.get("global_ls")
        if g and g[-1] > 0:
            crowd = g[-1] if dr > 0 else 1 / g[-1]
            if crowd > 2.2:
                return None, "crowded"
            comps["Long/Short Ratio"] = (5 if crowd <= 1.2 else 3 if crowd <= 1.7 else 1, 5)
        sm = smx = 0
        tp = dv.get("top_pos")
        if tp and len(tp) >= 2:
            cur, prev = tp[-1], tp[0]
            align = cur > 1 if dr > 0 else cur < 1
            rising = cur > prev if dr > 0 else cur < prev
            sm += 8 if (align and rising) else 5 if align else 3 if rising else 0
            smx += 8
        tk = dv.get("taker")
        if tk:
            avg = sum(tk[-3:]) / len(tk[-3:])
            good = avg > 1.1 if dr > 0 else avg < 0.9
            ok = avg > 1.0 if dr > 0 else avg < 1.0
            sm += 7 if good else 4 if ok else 0
            smx += 7
        if smx:
            if smx == 15 and sm <= 3 and trig != "bounce":
                return None, "smart_money_against"
            comps["Smart Money"] = (sm, smx)
        oi = dv.get("oi")
        if oi and len(oi) >= 2 and oi[0] > 0 and trig in ("pullback", "retest"):
            d_oi = oi[-1] / oi[0] - 1
            moved = dr * p["net6"] > 0
            comps["Open Interest"] = (5 if (d_oi > 0.01 and moved) else 2 if moved else 1, 5)
        deriv_used = any(k in comps for k in ("Funding", "Long/Short Ratio", "Smart Money", "Open Interest"))

    total = sum(x[0] for x in comps.values())
    mx = sum(x[1] for x in comps.values())
    if mx < 45:
        return None, "low_coverage"
    score = 100.0 * total / mx
    base = C.MIN_SCORE if min_score is None else min_score
    extra = C.NO_DERIV_EXTRA if no_deriv_extra is None else no_deriv_extra
    thr = base + (0 if deriv_used else extra)
    if score < thr:
        return None, "score"

    confirms = ["Volatility Confirmed"]
    for name, (pts, mxp) in comps.items():
        if pts >= 0.6 * mxp:
            confirms.append(f"{name} Confirmed")
    ctx = dict(trigger=trig, adx=round(ax, 1), rsi=round(r, 1), vr=round(vr, 2), atr_pct=round(p["atr_pct"] * 100, 3),
               room=None if room is None else round(room, 2), level_w=lvl[1] if lvl else None,
               h4=None if not p["h4"] else (1 if p["h4"]["e20"] > p["h4"]["e50"] else -1),
               pattern=pat["kind"] if pat else None)
    return dict(
        side=side, score=round(score), sl_pct=sl_pct, tp_pct=tp_pct, rr=round(tp_dist / sl_dist, 2),
        atr_pct=p["atr_pct"], trigger=trig, confirms=confirms, ctx=ctx,
        btc_status=(btc["status"] if (btc and crypto) else "n/a"), deriv_used=deriv_used,
    ), "ok"


def hard_pass(p, btc, crypto):
    return [s for s in ("LONG", "SHORT") if _eval_side(s, p, btc, None, crypto, final=False)[0]]


def final_signal(p, btc, dv, crypto, sides=("LONG", "SHORT"), min_score=None, no_deriv_extra=None):
    best, reasons = None, {}
    for s in sides:
        sig, why = _eval_side(s, p, btc, dv, crypto, final=True, min_score=min_score, no_deriv_extra=no_deriv_extra)
        if sig:
            if best is None or sig["score"] > best["score"]:
                best = sig
        else:
            reasons[s] = why
    return best, reasons


# ---------------------------------------------------------------- çıkış okuması
def reversal_exit(side, c15):
    """Kârdaki pozisyonda piyasa tersine dönüyor mu? Kapanmış 15dk mumlara göre (bool, neden)."""
    if len(c15) < 30:
        return False, ""
    dr = 1 if side == "LONG" else -1
    o = [x[1] for x in c15]; h = [x[2] for x in c15]; l = [x[3] for x in c15]
    c = [x[4] for x in c15]; v = [x[5] for x in c15]
    a = atr(h, l, c)[-1]
    e9 = ema(c, 9)
    mh = macd_hist(c)
    avg_v = sum(v[-21:-1]) / 20 or 1.0
    body, pbody = c[-1] - o[-1], c[-2] - o[-2]
    sigs, strong = [], False
    if dr * body < -0.9 * a:
        sigs.append("güçlü ters mum"); strong = True
    if dr * body < 0 and dr * pbody > 0 and abs(body) > abs(pbody) and v[-1] > 1.2 * avg_v:
        sigs.append("yutan ters mum"); strong = True
    if dr * (c[-1] - e9[-1]) < 0 and dr * (c[-2] - e9[-2]) >= 0:
        sigs.append("EMA9 kırıldı")
    if dr * (mh[-1] - mh[-2]) < 0 and dr * (mh[-2] - mh[-3]) < 0:
        sigs.append("momentum zayıflıyor")
    if dr * body < 0 and dr * pbody < 0:
        sigs.append("2 ters mum")
    return (strong or len(sigs) >= 2), ", ".join(sigs)
