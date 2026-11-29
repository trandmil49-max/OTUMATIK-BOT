import copy, sys, time
sys.path.insert(0, ".")
from coldbot import strategy as S, config as C, exits
from coldbot.indicators import adx, atr, ema, rsi, macd_hist
from tests.synth import make_trend, make_double_top, make_range_bounce, _candles

IV15, IV1H = 15 * 60_000, 3_600_000
NOW = int(time.time() * 1000)
E15, E1H = (NOW // IV15) * IV15, (NOW // IV1H) * IV1H
BTC_UP = dict(trend=1, mom=0.1, mom1h=0.2, status="Healthy")
BTC_DN = dict(trend=-1, mom=-0.1, mom1h=-0.2, status="Healthy")
BTC_N = dict(trend=0, mom=0.0, mom1h=0.0, status="Healthy")
DV = dict(funding=0.00005, funding_hist=[0.0001] * 10, top_pos=[1.1, 1.2, 1.3], global_ls=[1.1],
          taker=[1.15, 1.2, 1.2], oi=[100, 103])
DV_BEAR = dict(funding=0.00005, funding_hist=[0.0001] * 10, top_pos=[0.9, 0.85, 0.8], global_ls=[0.9],
               taker=[0.85, 0.8, 0.8], oi=[100, 103])
# 1sa verisi 15dk ölçeğinden uzakta (seviyeler birbirine karışmasın)
C1H_FAR = make_trend(120, 150.0, 0.0, 0.003, IV1H, E1H, seed=5, breakout=False)


def mirror(candles, c=200.0):
    return [(k[0], c - k[1], c - k[3], c - k[2], c - k[4], k[5]) for k in candles]


def test_indicators_shapes():
    c = [100 + i * 0.1 for i in range(100)]
    h = [x + 0.2 for x in c]; l = [x - 0.2 for x in c]
    for arr in (ema(c, 10), rsi(c), atr(h, l, c), adx(h, l, c), macd_hist(c)):
        assert len(arr) == 100
    assert rsi(c)[-1] > 90 and adx(h, l, c)[-1] > 40


def _valid_long(triggers=("bounce", "retest", "pullback"), btc=BTC_UP):
    for sd in range(1500):
        c15 = make_trend(120, 100.0, 0.0002, 0.0025, IV15, E15, seed=sd, breakout=False)
        c1h = make_trend(120, 90.0, 0.0008, 0.004, IV1H, E1H, seed=sd + 500, breakout=False)
        p = S.prepare(list(c15), c15[-1][4], list(c1h))
        sig, _ = S.final_signal(p, btc, DV, True, ("LONG",))
        if sig and sig["trigger"] in triggers and p["pattern"] is None:
            return p, sig, (c15, c1h)
    raise AssertionError("geçerli sinyal bulunamadı")


def test_trend_signal_is_sane():
    p, sig, _ = _valid_long()
    assert sig["side"] == "LONG" and sig["score"] >= C.MIN_SCORE
    assert 0 < sig["sl_pct"] < 0.03 and sig["tp_pct"] >= sig["sl_pct"] * C.MIN_RR


def test_bounce_long_from_support_and_short_from_resistance():
    c15 = make_range_bounce(E15, IV15)
    p = S.prepare(list(c15), c15[-1][4], list(C1H_FAR))
    sig, why = S.final_signal(p, BTC_N, DV, True, ("LONG",))
    assert sig and sig["trigger"] == "bounce", why
    assert sig["sl_pct"] > 0 and sig["tp_pct"] >= sig["sl_pct"] * C.MIN_RR
    # destekte SHORT açılmamalı
    assert S.final_signal(p, BTC_N, DV_BEAR, True, ("SHORT",))[0] is None

    c15 = make_range_bounce(E15, IV15, invert=True)
    p = S.prepare(list(c15), c15[-1][4], list(mirror(C1H_FAR)))
    sig, why = S.final_signal(p, BTC_N, DV_BEAR, True, ("SHORT",))
    assert sig and sig["trigger"] == "bounce", why
    assert S.final_signal(p, BTC_N, DV, True, ("LONG",))[0] is None   # dirençte LONG yok


def test_no_short_at_support_no_long_at_resistance():
    p, sig, (c15, c1h) = _valid_long(("retest", "pullback"))
    q = copy.deepcopy(p); q["levels"] = p["levels"] + [(q["price"] + 0.4 * q["atr"], 4)]
    assert S._eval_side("LONG", q, BTC_UP, DV, True)[1] == "at_resistance"
    # simetrik short senaryosu (aynı veri ters çevrilmiş)
    p2 = S.prepare(mirror(c15), 200.0 - c15[-1][4], mirror(c1h))
    sig2, why = S.final_signal(p2, BTC_DN, DV_BEAR, True, ("SHORT",))
    assert sig2, why
    q = copy.deepcopy(p2); q["levels"] = p2["levels"] + [(q["price"] - 0.4 * q["atr"], 4)]
    assert S._eval_side("SHORT", q, BTC_DN, DV_BEAR, True)[1] == "at_support"


def test_chop_rarely_passes():
    n = 0
    for sd in range(100):
        c15 = make_trend(120, 100.0, 0.0, 0.002, IV15, E15, seed=sd, breakout=False)
        c1h = make_trend(120, 100.0, 0.0, 0.003, IV1H, E1H, seed=sd + 1000, breakout=False)
        p = S.prepare(list(c15), c15[-1][4], list(c1h))
        n += bool(S.hard_pass(p, BTC_N, True))
    assert n <= 8


def test_chase_filter_blocks_extremes_but_allows_pullbacks():
    p, _, _ = _valid_long(("retest", "pullback"))
    q = copy.deepcopy(p); q["net6"] = 0.08; q["max6"] = q["price"]
    assert S._eval_side("LONG", q, BTC_UP, DV, True)[1] == "pump_6c"       # zirvede kovalama yok
    q = copy.deepcopy(p); q["net6"] = 0.08; q["max6"] = q["price"] + 3 * q["atr"]
    assert S._eval_side("LONG", q, BTC_UP, DV, True)[1] != "pump_6c"        # geri çekilmişse serbest
    q = copy.deepcopy(p); q["chg4h"] = 0.12; q["max16"] = q["price"]
    assert S._eval_side("LONG", q, BTC_UP, DV, True)[1] == "pump_4h"
    q = copy.deepcopy(p); q["vr3"] = 6.0
    assert S._eval_side("LONG", q, BTC_UP, DV, True)[1] == "volume_climax"


def test_funding_is_enforced():
    p, _, _ = _valid_long()
    assert S._eval_side("LONG", p, BTC_UP, dict(DV, funding=0.0006), True)[1] == "funding_extreme"
    crowded = dict(DV, funding=0.0003, funding_hist=[0.0001, 0.00011, 0.00009, 0.0001, 0.00012, 0.00008, 0.0001, 0.0001])
    assert S._eval_side("LONG", p, BTC_UP, crowded, True)[1] == "funding_crowded"
    assert S._eval_side("LONG", p, BTC_UP, dict(DV, funding=-0.0002), True)[0]


def test_h4_and_btc_against():
    p, _, _ = _valid_long(("retest", "pullback"))
    q = copy.deepcopy(p); q["h4"] = dict(e20=90, e50=100, c=85)
    assert S._eval_side("LONG", q, BTC_UP, DV, True)[1] == "no_trigger_trend"
    assert S._eval_side("LONG", p, dict(trend=-1, mom=-0.8, mom1h=-0.5, status="x"), DV, True)[1] == "btc_against"
    assert S._eval_side("LONG", p, dict(trend=0, mom=0.0, mom1h=-1.5, status="x"), DV, True)[1] == "btc_1h_against"


def _pat(invert):
    c15 = make_double_top(E15, IV15, invert)
    c1h = make_trend(120, 150.0, 0.0, 0.003, IV1H, E1H, seed=5, breakout=False)
    return S.prepare(list(c15), c15[-1][4], list(c1h))


def test_double_top_detected_and_short_reversal():
    p = _pat(False)
    assert p["pattern"]["kind"] == "top" and p["pattern"]["confirmed"] and p["pattern"]["fresh"]
    sig, why = S.final_signal(p, BTC_DN, DV_BEAR, True, ("SHORT",))
    assert sig and sig["trigger"] == "double_top" and sig["tp_pct"] >= sig["sl_pct"] * C.MIN_RR, why
    assert S._eval_side("LONG", p, BTC_UP, DV, True)[1] == "double_top_against"


def test_double_bottom_detected_and_long_reversal():
    p = _pat(True)
    assert p["pattern"]["kind"] == "bottom" and p["pattern"]["confirmed"]
    sig, why = S.final_signal(p, BTC_UP, DV, True, ("LONG",))
    assert sig and sig["trigger"] == "double_bottom", why
    assert S._eval_side("SHORT", p, BTC_DN, DV_BEAR, True)[1] == "double_bottom_against"


def test_random_walk_rarely_produces_tradeable_double_top():
    any_p = tradeable = 0
    for sd in range(300):
        c15 = make_trend(120, 100.0, 0.0002, 0.0025, IV15, E15, seed=sd, breakout=False)
        c1h = make_trend(120, 90.0, 0.0008, 0.004, IV1H, E1H, seed=sd + 500, breakout=False)
        pt = S.prepare(list(c15), c15[-1][4], list(c1h))["pattern"]
        any_p += pt is not None
        tradeable += bool(pt and pt["confirmed"] and pt["fresh"])
    assert any_p <= 24 and tradeable <= 6


def _uptrend(n=60, step=0.1):
    cl, p = [], 100.0
    for i in range(n):
        p += step + (0.02 if i % 2 else -0.02)
        cl.append(p)
    return cl


def test_reversal_exit_reads_the_market():
    cl = _uptrend()
    calm = _candles(cl, E15, IV15)
    assert S.reversal_exit("LONG", calm)[0] is False                    # sakin yükseliş: tut
    # son mum: büyük kırmızı yutan mum + hacim
    k = list(calm)
    last = k[-1]
    k[-1] = (last[0], last[4] + 0.1, last[4] + 0.15, last[4] - 1.8, last[4] - 1.6, 2500.0)
    ok, why = S.reversal_exit("LONG", k)
    assert ok and "ters mum" in why
    # short pozisyonda aynı mum lehte -> çıkma
    assert S.reversal_exit("SHORT", k)[0] is False


def test_exit_rules_in_R():
    e, sl0 = 100.0, 99.0                       # long, R = 1
    assert exits.desired_stop("LONG", e, sl0, 100.8) is None          # +0.8R: stop oynamaz
    s, st = exits.desired_stop("LONG", e, sl0, 101.2)                 # +1.2R: girişe (+tampon)
    assert st == 1 and e < s < e + 0.3
    s, st = exits.desired_stop("LONG", e, sl0, 102.0)                 # +2R: kârın yarısı kilitli
    assert st == 2 and abs(s - 101.0) < 1e-9
    assert exits.desired_stop("SHORT", 100.0, 101.0, 98.0)[0] == 99.0
    assert not exits.giveback_exit(0.4, 0.0)                          # küçük kârda sabır
    assert exits.giveback_exit(1.2, 0.5) and not exits.giveback_exit(1.2, 0.8)
    assert exits.giveback_exit(0.8, 0.2)


def test_split_closed_and_noncrypto():
    now = 10 * IV15 + 5
    kl = [(i * IV15, 1, 1, 1, 1, 1) for i in range(11)]
    closed, live = S.split_closed(kl, IV15, now)
    assert len(closed) == 10 and live == 1
    assert not S.is_crypto("NCCOGOLD2USD-USDT") and S.is_crypto("BTC-USDT") and S.is_crypto("NCT-USDT")
