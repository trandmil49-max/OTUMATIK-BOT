import asyncio, os, sys, tempfile, time
sys.path.insert(0, ".")
os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["TRADING_MODE"] = "paper"

from coldbot import config as C, notify as N
from coldbot.bot import Bot
from coldbot.broker import PaperBroker
from coldbot.state import Store, now_tr
from tests.synth import make_trend

IV = {"15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}


class FakeBingX:
    def __init__(self, seed=0):
        self.px = None
        self.seed = seed
        self.hedge = True

    def _kl(self, interval, limit):
        now = int(time.time() * 1000)
        end = (now // IV[interval]) * IV[interval]
        if interval == "15m":
            kl = make_trend(120, 100.0, 0.0002, 0.0025, IV[interval], end, seed=self.seed, breakout=False)
        elif interval == "1h":
            kl = make_trend(120, 90.0, 0.0008, 0.004, IV[interval], end, seed=self.seed + 500, breakout=False)
        else:
            kl = make_trend(120, 70.0, 0.0016, 0.006, IV[interval], end, seed=self.seed + 900, breakout=False)
        return kl[-limit:]

    async def contracts(self):
        return {"TEST-USDT": dict(sym="TEST-USDT", qty_prec=1, price_prec=4, min_qty=0.1, min_usdt=1.0, max_lev=20)}

    async def tickers(self):
        return [dict(symbol="TEST-USDT", quoteVolume="90000000", highPrice="105", lowPrice="98", lastPrice="101")]

    async def klines(self, sym, interval, limit=120):
        return self._kl(interval, limit)

    async def price(self, sym):
        if self.px is None:
            self.px = self._kl("15m", 5)[-1][4]
        return self.px


class FakeBinance:
    enabled, disabled_reason = True, ""
    def available(self): return True
    async def symbols(self): return {"TESTUSDT"}
    async def tickers(self): return {"TESTUSDT": dict(vol=9e7, chg=2.0, hi=105, lo=98, last=101)}
    async def klines(self, sym, interval, limit=120):
        return FakeBingX(self_seed)._kl(interval, limit)
    async def premium_all(self): return {"TESTUSDT": 0.00005}
    async def deriv(self, sym, fmap):
        return dict(funding=0.00005, funding_hist=[0.0001] * 10, top_pos=[1.1, 1.2, 1.3], global_ls=[1.1], taker=[1.2, 1.2, 1.2], oi=[100, 103])


class FakeTG:
    def __init__(self): self.msgs = []
    async def send(self, t): self.msgs.append(t)


self_seed = 0


def make_bot(seed):
    global self_seed
    self_seed = seed
    store = Store(tempfile.mkdtemp())
    bx, bn, tg = FakeBingX(seed), FakeBinance(), FakeTG()
    bot = Bot(bx, bn, PaperBroker(bx, store), store, tg)
    return bot, bx, tg, store


_SEED = {}


async def open_trade():
    seeds = [_SEED["s"]] if "s" in _SEED else range(0, 2500)
    for sd in seeds:
        bot, bx, tg, store = make_bot(sd)
        await bot.startup()
        await bot.scan_once()
        if store.positions():
            _SEED["s"] = sd
            return bot, bx, tg, store
    raise AssertionError("hiç sinyal üretilmedi")


def levels_of(pos):
    R = abs(pos.entry - pos.sl_init)
    return R, abs(pos.tp - pos.entry) / R


def test_open_trade_message_and_sizing():
    async def run():
        bot, bx, tg, store = await open_trade()
        pos = store.positions()[0]
        assert pos.side == "LONG" and pos.sl < pos.entry < pos.tp and pos.margin <= 5.0 + 1e-6
        assert "YENİ İŞLEM AÇILDI" in tg.msgs[-1]
        print("\n" + tg.msgs[-1])
    asyncio.run(run())


def test_breakeven_once_then_tp():
    async def run():
        bot, bx, tg, store = await open_trade()
        pos = store.positions()[0]
        R, tpR = levels_of(pos)
        eq0 = store.s["paper_equity"]
        bx.px = pos.entry + 1.15 * R
        for _ in range(4):                       # art arda tick: mesaj TEK olmalı
            await bot.manage_once()
        assert sum("STOP GİRİŞE ÇEKİLDİ" in m for m in tg.msgs) == 1
        pos = store.positions()[0]
        assert pos.stage == 1 and pos.entry < pos.sl < pos.entry + 0.5 * R
        bx.px = pos.tp * 1.001
        await bot.manage_once()
        assert not store.positions() and "TP1 HIT" in tg.msgs[-1] and store.s["paper_equity"] > eq0
        print("\n" + tg.msgs[-1])
    asyncio.run(run())


def test_failed_stop_move_is_not_hammered():
    async def run():
        from coldbot.exchanges import ExchangeError
        bot, bx, tg, store = await open_trade()
        pos = store.positions()[0]
        R, _ = levels_of(pos)
        calls = {"n": 0}
        async def broken(p, s):
            calls["n"] += 1
            raise ExchangeError("bingx 100500 boom")
        bot.broker.move_sl = broken
        bx.px = pos.entry + 1.15 * R
        for _ in range(5):
            await bot.manage_once()
        assert calls["n"] == 1                   # 15 sn bekleme kaydedildi, saniyede bir denemiyor
        assert not any("STOP GİRİŞE" in m for m in tg.msgs) and store.positions()[0].stage == 0
    asyncio.run(run())


def test_stop_loss_and_cooldown():
    async def run():
        bot, bx, tg, store = await open_trade()
        pos = store.positions()[0]
        eq0 = store.s["paper_equity"]
        bx.px = pos.sl * 0.999
        await bot.manage_once()
        assert not store.positions() and "STOP LOSS HIT" in tg.msgs[-1]
        assert (eq0 - store.s["paper_equity"]) / eq0 < 0.07
        assert store.s["cooldown"]["TEST-USDT"] > time.time()
    asyncio.run(run())


def test_giveback_exit_keeps_profit():
    async def run():
        bot, bx, tg, store = await open_trade()
        pos = store.positions()[0]
        R, _ = levels_of(pos)
        eq0 = store.s["paper_equity"]
        bx.px = pos.entry + 1.3 * R
        await bot.manage_once()                  # +1.3R: stop girişe
        bx.px = pos.entry + 0.5 * R              # kâr eriyor (zirvenin <%55'i)
        await bot.manage_once()
        assert not store.positions() and "KÂR ERİYORDU" in tg.msgs[-1]
        assert store.s["paper_equity"] > eq0     # zararda değil, kârda çıktı
        print("\n" + tg.msgs[-1])
    asyncio.run(run())


def test_market_read_exit_on_reversal_candle():
    async def run():
        from tests.synth import _candles
        bot, bx, tg, store = await open_trade()
        pos = store.positions()[0]
        R, _ = levels_of(pos)
        cl, p = [], 100.0
        for i in range(60):
            p += 0.1 + (0.02 if i % 2 else -0.02); cl.append(p)
        k = _candles(cl, int(time.time() * 1000) + 5000, 900_000)
        last = k[-1]
        k[-1] = (last[0], last[4] + 0.1, last[4] + 0.15, last[4] - 1.8, last[4] - 1.6, 2500.0)
        async def fake_closed(sym): return k
        bot.scanner.closed_15m = fake_closed
        eq0 = store.s["paper_equity"]
        bx.px = pos.entry + 0.6 * R              # kârda ama TP uzak; piyasa tersine dönüyor
        await bot.manage_once()
        assert not store.positions() and "TERSİNE DÖNDÜ" in tg.msgs[-1] and "Neden" in tg.msgs[-1]
        assert store.s["paper_equity"] > eq0
        print("\n" + tg.msgs[-1])
    asyncio.run(run())


def test_max_open_and_report():
    async def run():
        bot, bx, tg, store = await open_trade()
        await bot.scan_once()
        assert len(store.positions()) == 1       # aynı sembol tekrar açılmaz
        pos = store.positions()[0]
        bx.px = pos.tp * 1.001
        await bot.manage_once()
        C.REPORT_HOUR = now_tr().hour
        await bot.reports_once()
        rep = next(m for m in tg.msgs if "GÜNLÜK ÖZET" in m)           # pazar günleri haftalık özet de gelir
        assert "Açılan işlem: 1" in rep and "TP oldu: 1" in rep
        n = len(tg.msgs)
        await bot.reports_once()
        assert len(tg.msgs) == n
        print("\n" + rep)
    asyncio.run(run())


def test_daily_loss_limit_blocks():
    async def run():
        bot, bx, tg, store = await open_trade()
        store.s["day_pnl"] = -store.s["day_start_equity"] * 0.2
        ok, why = bot.gate(store.s["paper_equity"])
        assert not ok and why == "daily_loss_limit"
    asyncio.run(run())


def test_startup_retries_on_api_error(monkeypatch):
    from coldbot.exchanges import ExchangeError
    async def run():
        bot, bx, tg, store = make_bot(0)
        calls = {"n": 0}
        orig = bot.broker.start
        async def flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                raise ExchangeError("bingx code=100413 msg=Incorrect apiKey")
            await orig()
        bot.broker.start = flaky
        async def nosleep(*a, **k): return None
        monkeypatch.setattr("coldbot.bot.asyncio.sleep", nosleep)
        await bot.startup()
        assert calls["n"] == 2
        assert any("bağlantı hatası" in m for m in tg.msgs) and any("COLD BOT başladı" in m for m in tg.msgs)
    asyncio.run(run())


def test_scan_survives_bad_symbol():
    async def run():
        bot, bx, tg, store = make_bot(0)
        async def boom(*a, **k): raise KeyError("beklenmedik")
        bx.klines = boom
        bot.bn.available = lambda: False
        await bot.startup()
        sigs = await bot.scanner.scan()
        assert sigs == [] and bot.scanner.last_counts["parite_hatası"] >= 1
    asyncio.run(run())


def test_direction_block_after_two_long_stops():
    async def run():
        import dataclasses
        bot, bx, tg, store = await open_trade()
        pos = store.positions()[0]
        assert pos.side == "LONG"
        clone = dataclasses.replace(pos, id=pos.id + "-b", symbol="OTHER-USDT")
        store.put(clone)
        await bot.finalize(pos, "SL", pos.sl)
        await bot.finalize(clone, "SL", clone.sl)
        assert store.s["dir_block"]["LONG"] > time.time()
        assert any("LONG yönü" in m for m in tg.msgs)
        sig = dict(sym="TEST-USDT", side="LONG", sl_pct=0.01, tp_pct=0.02, atr_pct=0.004, score=90,
                   rr=2.0, confirms=[], btc_status="Healthy", ctx={})
        store.s["cooldown"] = {}
        store.s["pause_until"] = 0
        assert await bot.try_open(sig, store.s["paper_equity"]) is False
    asyncio.run(run())


def test_circuit_breaker_pauses_after_losing_streak():
    async def run():
        bot, bx, tg, store = await open_trade()
        pos = store.positions()[0]
        store.s["recent"] = [0] * 9                       # son 9 işlem zararda
        await bot.finalize(pos, "SL", pos.sl)             # 10. işlem de zarar
        assert store.s["pause_until"] > time.time() + 11 * 3600
        assert any("DEVRE KESİCİ" in m and "Son 10 işlemin" in m for m in tg.msgs)
        ok, why = bot.gate(store.s["paper_equity"])
        assert not ok and why == "pause"
    asyncio.run(run())


def test_circuit_breaker_on_drawdown():
    async def run():
        bot, bx, tg, store = await open_trade()
        pos = store.positions()[0]
        store.s["peak_equity"] = store.s["paper_equity"] * 1.5      # zirveden %33 aşağıda
        await bot.finalize(pos, "SL", pos.sl)
        assert any("DEVRE KESİCİ" in m and "zirveden" in m for m in tg.msgs)
    asyncio.run(run())
