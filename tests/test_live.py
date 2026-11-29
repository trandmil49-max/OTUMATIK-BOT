import asyncio, hashlib, hmac, json, sys, time
sys.path.insert(0, ".")
from coldbot.broker import LiveBroker
from coldbot.exchanges import BingX, ExchangeError
from coldbot.state import Position

SPEC = dict(sym="TEST-USDT", qty_prec=1, price_prec=4, min_qty=0.1, min_usdt=1.0, max_lev=20)


class Resp:
    def __init__(self, body): self.body = body
    async def __aenter__(self): return self
    async def __aexit__(self, *a): pass
    async def text(self): return json.dumps(self.body)


class Sess:
    def __init__(self, body): self.body, self.urls = body, []
    def request(self, method, url, **kw):
        self.urls.append((method, str(url)))
        return Resp(self.body)


def test_signature_matches():
    async def run():
        s = Sess({"code": 0, "data": {"balance": {"equity": "12.5", "availableMargin": "10"}}})
        bx = BingX(s, "KEY", "SECRET")
        b = await bx.balance()
        assert b["equity"] == 12.5
        m, url = s.urls[0]
        qs, sig = url.split("?")[1].rsplit("&signature=", 1)
        assert sig == hmac.new(b"SECRET", qs.encode(), hashlib.sha256).hexdigest()
        assert "timestamp=" in qs
    asyncio.run(run())


class FakeBx:
    hedge = True
    def __init__(self, fail_sl=False):
        self.calls, self.fail_sl = [], fail_sl
    async def set_margin_isolated(self, s): self.calls.append("isolated")
    async def set_leverage(self, s, l): self.calls.append(f"lev{l}")
    async def market_open(self, *a): self.calls.append("open")
    async def positions(self): return [dict(symbol="TEST-USDT", positionSide="LONG", positionAmt="5.0", avgPrice="100.0")]
    async def price(self, s): return 100.0
    async def place_sl(self, *a):
        if self.fail_sl: raise ExchangeError("boom")
        self.calls.append("sl"); return "SL1"
    async def place_tp(self, *a): self.calls.append("tp"); return "TP1"
    async def market_close(self, *a): self.calls.append("close")
    async def cancel(self, s, i): self.calls.append(f"cancel{i}")
    async def order_info(self, s, i): return dict(status="FILLED", avg=101.7) if i == "TP1" else dict(status="NEW", avg=0)


def test_live_open_places_protection():
    async def run():
        bx = FakeBx(); b = LiveBroker(bx)
        r = await b.open(SPEC, "LONG", 5.0, 5, 0.01, 0.018)
        assert r["entry"] == 100.0 and r["sl"] == 99.0 and r["tp"] == 101.8 and r["sl_id"] == "SL1"
        assert bx.calls[:3] == ["isolated", "lev5", "open"] and "sl" in bx.calls and "tp" in bx.calls
    asyncio.run(run())


def test_live_open_rolls_back_without_sl():
    async def run():
        bx = FakeBx(fail_sl=True); b = LiveBroker(bx)
        try:
            await b.open(SPEC, "LONG", 5.0, 5, 0.01, 0.018)
            assert False, "hata beklenirdi"
        except ExchangeError:
            pass
        assert "close" in bx.calls          # korumasız pozisyon bırakılmamalı
    asyncio.run(run())


def test_live_detects_tp_fill():
    async def run():
        bx = FakeBx(); b = LiveBroker(bx)
        pos = Position(id="x", symbol="TEST-USDT", side="LONG", qty=5, lev=5, entry=100, sl=99, tp=101.8,
                       sl_init=99, margin=100, open_ts=time.time() - 60, peak_price=100, sl_id="SL1", tp_id="TP1")
        assert await b.check_closed(pos, 100.5, [dict(symbol="TEST-USDT", positionSide="LONG", positionAmt="5")]) is None
        r = await b.check_closed(pos, 101.9, [])     # pozisyon yok -> kapanmış
        assert r["reason"] == "TP" and r["exit"] == 101.7
    asyncio.run(run())


def test_demo_uses_vst_for_signed_only():
    async def run():
        s = Sess({"code": 0, "data": {"balance": {"equity": "100000", "availableMargin": "100000"}}})
        bx = BingX(s, "K", "S", trade_base="https://open-api-vst.bingx.com")
        await bx.balance()
        await bx.tickers()
        assert s.urls[0][1].startswith("https://open-api-vst.bingx.com/openApi/swap/v2/user/balance")
        assert s.urls[1][1].startswith("https://open-api.bingx.com/openApi/swap/v2/quote/ticker")
    asyncio.run(run())


def test_demo_equity_is_virtual():
    from coldbot import config as C
    class St: s = {"paper_equity": 12.0}
    async def run():
        old = C.DEMO
        C.DEMO = True
        try:
            b = LiveBroker(FakeBx(), St())
            assert await b.equity() == 12.0 and b.tag == "DEMO"
        finally:
            C.DEMO = old
    asyncio.run(run())
