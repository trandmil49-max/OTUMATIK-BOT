import math, random, sys, time
sys.path.insert(0, ".")
from coldbot import backtest as B, config as C

IV15 = 900_000


def agg(k, f):
    return [(ch[0][0], ch[0][1], max(x[2] for x in ch), min(x[3] for x in ch), ch[-1][4], sum(x[5] for x in ch))
            for i in range(0, len(k) - f + 1, f) for ch in [k[i:i + f]]]


def bouncing_range(n, seed, period=40, amp=2.5, base=102.5):
    """Yatay bant; dip/tepelerde belirgin reddedilme mumları (uzun fitil + hacim) olan temiz test piyasası."""
    rnd = random.Random(seed)
    out, prev = [], base - amp
    t0 = int(time.time() * 1000) // IV15 * IV15 - n * IV15
    for i in range(n):
        ph = i % period
        c = base - amp * math.cos(2 * math.pi * i / period) + rnd.gauss(0, 0.08)
        o, v = prev, 1000 * (1 + rnd.random() * 0.3)
        h, l = max(o, c) + abs(rnd.gauss(0, 0.08)), min(o, c) - abs(rnd.gauss(0, 0.08))
        if ph == period // 2 + 1:            # üst bandın hemen sonrası: dirençten reddedilme mumu
            h, c, v = base + amp + 0.35, c - 0.25, 2200.0
        if ph == 1:                           # alt bandın hemen sonrası: destekten reddedilme mumu
            l, c, v = base - amp - 0.35, c + 0.25, 2200.0
        h, l = max(h, o, c), min(l, o, c)
        out.append((t0 + i * IV15, o, h, l, c, v))
        prev = c
    return out


def test_backtest_plumbing_on_clean_range_market():
    trades = []
    for sd in range(3):
        k15 = bouncing_range(3000, sd)
        b15 = bouncing_range(3000, 50 + sd, amp=0.15, period=400)   # sakin BTC
        trades += B.simulate(k15, agg(k15, 4), agg(k15, 16), b15, agg(b15, 4))
    assert len(trades) >= 5, "temiz bounce piyasasında hiç işlem çıkmadı"
    assert all(t["side"] in ("LONG", "SHORT") and t["R"] == t["R"] for t in trades)
    assert {t["trigger"] for t in trades} & {"bounce", "retest", "pullback"}
    txt = B.report([("Taban", trades)], 3, 30)
    assert "Taban" in txt and "tetikleyiciye göre" in txt
    print("\n" + txt)


def test_variants_report_and_no_global_mutation():
    before = (C.MIN_SCORE, C.NO_DERIV_EXTRA)
    k15 = bouncing_range(3000, 1)
    b15 = bouncing_range(3000, 51, amp=0.15, period=400)
    sigs = B.collect(k15, agg(k15, 4), agg(k15, 16), b15, agg(b15, 4))
    assert sigs and (C.MIN_SCORE, C.NO_DERIV_EXTRA) == before          # canlı ayarlara dokunulmaz
    results = [(name, B.replay(k15, sigs, **opts)) for name, opts in B.VARIANTS]
    txt = B.report(results, 1, 30)
    assert "Taban" in txt and "İstikrar" in txt and "Sadece bounce" in txt
    only_bounce = dict(results)["Sadece bounce"]
    assert only_bounce and all(t["trigger"] == "bounce" for t in only_bounce)
    assert not dict(results)["Sadece çift tepe/dip"]
