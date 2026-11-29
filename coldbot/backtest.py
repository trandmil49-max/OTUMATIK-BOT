"""Geçmiş veriyle strateji testi + varyant karşılaştırması. Railway'de RUN_BACKTEST=1 ile çalışır, Telegram'a yazar.

Tek geçişte tüm sinyaller toplanır, sonra farklı kurallarla (eşik, tetikleyici, erken çıkış açık/kapalı...) tekrar oynatılır.
Not: türev verisi (funding/smart money) geçmişte yok -> yalnızca teknik sinyal. Giriş, sinyal mumunun ardındaki mumun
açılışında; aynı mumda SL+TP varsa SL varsayılır (kötümser); giveback/piyasa okuması mum kapanışında uygulanır.
Canlı botun ayarlarına DOKUNMAZ (global ayar değiştirmez)."""
import asyncio
import bisect
import logging
from collections import defaultdict

from . import config as C
from . import exits
from . import strategy as S
from .exchanges import Binance, ExchangeError

log = logging.getLogger("coldbot.bt")
IV15, IV1H, IV4H = 900_000, 3_600_000, 14_400_000
COST = 2 * C.FEE_RATE + 0.0006          # komisyon (2 yön) + kayma
WARMUP = 120


def collect(k15, k1h, k4h, b15, b1h, crypto=True):
    """Her mumda (eşik 0 ile) sinyal adaylarını topla: [{i, side, trigger, score, sl_pct, tp_pct}]."""
    out = []
    t1, t4 = [k[0] for k in k1h], [k[0] for k in k4h]
    tb15, tb1 = [k[0] for k in b15], [k[0] for k in b1h]
    for i in range(WARMUP, len(k15) - 1):
        ct = k15[i][0] + IV15
        j1, j4 = bisect.bisect_right(t1, ct - IV1H), bisect.bisect_right(t4, ct - IV4H)
        jb, jb1 = bisect.bisect_right(tb15, ct - IV15), bisect.bisect_right(tb1, ct - IV1H)
        p = S.prepare(k15[max(0, i - 199):i + 1], k15[i][4], k1h[max(0, j1 - 120):j1], k4h[max(0, j4 - 120):j4])
        if not p:
            continue
        btc = S.btc_context(b15[max(0, jb - 40):jb], b1h[max(0, jb1 - 120):jb1]) if crypto else None
        sides = S.hard_pass(p, btc, crypto)
        if not sides:
            continue
        sig, _ = S.final_signal(p, btc, None, crypto, sides, min_score=0, no_deriv_extra=0)
        if sig:
            out.append(dict(i=i, side=sig["side"], trigger=sig["trigger"], score=sig["score"],
                            sl_pct=sig["sl_pct"], tp_pct=sig["tp_pct"]))
    return out


def _close(pos, i, px, result, n):
    pnl_pct = pos["dr"] * (px / pos["entry"] - 1) - COST
    return dict(trigger=pos["trigger"], side=pos["side"], result=result, R=pnl_pct / pos["sl_pct"],
                bars=i - pos["i0"], frac=pos["i0"] / n)


def replay(k15, sigs, min_score=None, triggers=None, sides=None, giveback=True, reversal=True):
    min_score = C.MIN_SCORE if min_score is None else min_score
    by_i = {s["i"]: s for s in sigs}
    trades, pos, cool, n = [], None, 0, len(k15)
    for i in range(WARMUP, n - 1):
        o, h, l, c = k15[i][1], k15[i][2], k15[i][3], k15[i][4]
        if pos:
            dr = pos["dr"]
            hit_sl = (l <= pos["sl"]) if dr > 0 else (h >= pos["sl"])
            hit_tp = (h >= pos["tp"]) if dr > 0 else (l <= pos["tp"])
            res = None
            if hit_sl:
                res = _close(pos, i, pos["sl"], "PROTECT" if pos["stage"] else "SL", n)
            elif hit_tp:
                res = _close(pos, i, pos["tp"], "TP", n)
            else:
                pos["peak"] = max(pos["peak"], h) if dr > 0 else min(pos["peak"], l)
                cur_R, peak_R, R = exits.r_values(pos["side"], pos["entry"], pos["sl0"], pos["peak"], c)
                if giveback and exits.giveback_exit(peak_R, cur_R):
                    res = _close(pos, i, c, "GIVEBACK", n)
                elif reversal and cur_R >= 0.3 and S.reversal_exit(pos["side"], k15[max(0, i - 199):i + 1])[0]:
                    res = _close(pos, i, c, "REVERSAL", n)
                else:
                    want = exits.desired_stop(pos["side"], pos["entry"], pos["sl0"], pos["peak"])
                    if want and dr * (want[0] - pos["sl"]) > 0.05 * R and dr * (c - want[0]) > 0.1 * R:
                        pos["sl"], pos["stage"] = want[0], max(pos["stage"], want[1])
            if res:
                trades.append(res)
                pos, cool = None, i + 12            # 3 saat bekleme
        if pos is not None or i < cool:
            continue
        s = by_i.get(i)
        if not s or s["score"] < min_score or (triggers and s["trigger"] not in triggers) \
                or (sides and s["side"] not in sides):
            continue
        entry, dr = k15[i + 1][1], (1 if s["side"] == "LONG" else -1)
        pos = dict(side=s["side"], dr=dr, entry=entry, sl=entry * (1 - dr * s["sl_pct"]),
                   tp=entry * (1 + dr * s["tp_pct"]), sl0=entry * (1 - dr * s["sl_pct"]),
                   sl_pct=s["sl_pct"], peak=entry, stage=0, trigger=s["trigger"], i0=i + 1)
    return trades


def simulate(k15, k1h, k4h, b15, b1h, crypto=True):
    return replay(k15, collect(k15, k1h, k4h, b15, b1h, crypto))


VARIANTS = [
    ("Taban (bot şu anki ayarları)", {}),
    ("Erken çıkış KAPALI (yalnız SL/TP/BE)", dict(giveback=False, reversal=False)),
    ("Piyasa okuması kapalı", dict(reversal=False)),
    ("Kâr-eriyor çıkışı kapalı", dict(giveback=False)),
    ("Sadece bounce", dict(triggers={"bounce"})),
    ("Sadece pullback+retest", dict(triggers={"pullback", "retest"})),
    ("Sadece çift tepe/dip", dict(triggers={"double_top", "double_bottom"})),
    ("Puan ≥ 78", dict(min_score=78)),
    ("Puan ≥ 92", dict(min_score=92)),
    ("Sadece LONG", dict(sides={"LONG"})),
    ("Sadece SHORT", dict(sides={"SHORT"})),
]


def stats(ts):
    if not ts:
        return "işlem yok"
    w = [t for t in ts if t["R"] > 0]
    gp, gl = sum(t["R"] for t in w), -sum(t["R"] for t in ts if t["R"] <= 0)
    pf = f"{gp / gl:.2f}" if gl > 0 else "∞"
    return (f"{len(ts)} işlem | kazanma %{100 * len(w) / len(ts):.0f} | ort {sum(t['R'] for t in ts) / len(ts):+.2f}R | "
            f"toplam {sum(t['R'] for t in ts):+.1f}R | PF {pf}")


def report(results, n_syms, days):
    base = results[0][1]
    out = [f"🧪 BACKTEST — {n_syms} parite, ~{days:.0f} gün, 15dk (yalnızca teknik sinyal, komisyon+kayma dahil)", ""]
    for name, ts in results:
        out.append(f"• {name}: {stats(ts)}")
    by = defaultdict(list)
    for t in base:
        by[t["trigger"]].append(t)
    out += ["", "Taban — tetikleyiciye göre:"] + [f"• {k}: {stats(v)}" for k, v in sorted(by.items())]
    first = [t for t in base if t["frac"] < 0.6]
    last = [t for t in base if t["frac"] >= 0.6]
    out += ["", "İstikrar (taban):", f"• ilk %60: {stats(first)}", f"• son %40: {stats(last)}",
            "", "R = stop mesafesi. Pozitif ort R + iki dönemde de pozitif toplam = umut verici; biri bile negatifse güvenme.",
            "Aynı mumda SL+TP = SL varsayıldı. Funding/smart-money filtresi canlıda ek olarak var."]
    return "\n".join(out)


async def _fetch(bn, sem, sym, iv, limit, pages=1):
    out, end = [], None
    for _ in range(pages):
        async with sem:
            kl = await bn.klines(sym, iv, limit, end)
        if not kl:
            break
        out = kl + out
        end = kl[0][0] - 1
    return out


async def run(session, tg):
    try:
        await _run(session, tg)
    except Exception as e:  # noqa
        log.exception("backtest hatası")
        await tg.send(f"⚠️ Backtest hata verdi: {e!r}"[:300])


async def _run(session, tg):
    bn = Binance(session)
    await tg.send("🧪 Backtest başladı (5-10 dk sürer). Bot bu sırada normal çalışır.")
    perp, tick = await bn.symbols(), await bn.tickers()
    syms = [s for s in sorted(tick, key=lambda s: -tick[s]["vol"]) if s in perp and s != "BTCUSDT"][:C.BACKTEST_SYMBOLS]
    sem = asyncio.Semaphore(4)

    async def load(sym):
        return await asyncio.gather(_fetch(bn, sem, sym, "15m", 1500, C.BACKTEST_PAGES),
                                    _fetch(bn, sem, sym, "1h", 1000), _fetch(bn, sem, sym, "4h", 500))
    btc = await load("BTCUSDT")
    data, days = [], 0
    for sym in syms:
        try:
            k15, k1h, k4h = await load(sym)
        except ExchangeError as e:
            log.warning("veri alınamadı %s: %s", sym, e)
            continue
        if len(k15) < 400:
            continue
        days = max(days, len(k15) * 15 / 1440)
        sigs = await asyncio.to_thread(collect, k15, k1h, k4h, btc[0], btc[1])
        data.append((k15, sigs))
        log.info("backtest %s: %d aday sinyal", sym, len(sigs))
    results = []
    for name, opts in VARIANTS:
        ts = []
        for k15, sigs in data:
            ts += await asyncio.to_thread(replay, k15, sigs, **opts)
        results.append((name, ts))
    await tg.send(report(results, len(data), days))
