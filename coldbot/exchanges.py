"""BingX (işlem) ve Binance (sadece veri) istemcileri."""
import asyncio
import hashlib
import hmac
import json
import logging
import time

import aiohttp
from yarl import URL

log = logging.getLogger("coldbot.ex")


def fnum(x, prec=None):
    """Bilimsel gösterim olmadan sayı -> metin."""
    if prec is not None:
        return f"{x:.{prec}f}"
    return f"{x:.10f}".rstrip("0").rstrip(".")


class ExchangeError(Exception):
    pass


# ======================================================================
# BingX
# ======================================================================
class BingX:
    BASE = "https://open-api.bingx.com"

    def __init__(self, session, key="", secret="", trade_base=None):
        self.s, self.key, self.secret = session, key, secret
        self.trade_base = trade_base or self.BASE  # imzalı (hesap/emir) istekler; demo'da VST
        self.hedge = True  # start() içinde gerçek değer okunur

    async def _req(self, method, path, params=None, signed=False, retries=2):
        for attempt in range(retries + 1):
            p = dict(params or {})
            if signed:
                p["timestamp"] = int(time.time() * 1000)
                p["recvWindow"] = 5000
            qs = "&".join(f"{k}={v}" for k, v in p.items())
            if signed:
                sig = hmac.new(self.secret.encode(), qs.encode(), hashlib.sha256).hexdigest()
                qs += f"&signature={sig}"
            url = (self.trade_base if signed else self.BASE) + path + (f"?{qs}" if qs else "")
            headers = {"X-BX-APIKEY": self.key} if self.key else {}
            try:
                async with self.s.request(method, URL(url, encoded=True), headers=headers,
                                          timeout=aiohttp.ClientTimeout(total=15)) as r:
                    data = json.loads(await r.text())
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
                if attempt >= retries:
                    raise ExchangeError(f"bingx network {path}: {e}")
                await asyncio.sleep(0.6 * (attempt + 1))
                continue
            code = data.get("code", 0)
            if code == 0:
                return data.get("data")
            msg = str(data.get("msg", ""))
            transient = code == 100410 or "dial tcp" in msg or "db has err" in msg   # rate limit / BingX iç hata
            if transient and attempt < retries:
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            raise ExchangeError(f"bingx {path} code={code} msg={msg}")

    # ---------------- piyasa verisi (imzasız) ----------------
    async def contracts(self):
        data = await self._req("GET", "/openApi/swap/v2/quote/contracts")
        specs = {}
        for c in data or []:
            sym = c.get("symbol", "")
            if not sym.endswith("-USDT"):
                continue
            try:
                if int(c.get("status", 1)) != 1:
                    continue
            except (TypeError, ValueError):
                pass
            if str(c.get("apiStateOpen", "true")).lower() != "true":
                continue
            levs = []
            for k in ("maxLongLeverage", "maxShortLeverage"):
                try:
                    if c.get(k):
                        levs.append(int(float(c[k])))
                except (TypeError, ValueError):
                    pass
            specs[sym] = dict(
                sym=sym,
                qty_prec=int(c.get("quantityPrecision", 0) or 0),
                price_prec=int(c.get("pricePrecision", 4) or 4),
                min_qty=float(c.get("tradeMinQuantity", 0) or 0),
                min_usdt=float(c.get("tradeMinUSDT", 0) or 0),
                max_lev=min(levs) if levs else 20,
            )
        return specs

    async def klines(self, sym, interval, limit=120):
        data = await self._req("GET", "/openApi/swap/v3/quote/klines",
                               {"symbol": sym, "interval": interval, "limit": limit})
        out = [(int(k["time"]), float(k["open"]), float(k["high"]), float(k["low"]),
                float(k["close"]), float(k["volume"])) for k in (data or [])]
        out.sort()
        return out

    async def tickers(self):
        return await self._req("GET", "/openApi/swap/v2/quote/ticker") or []

    async def price(self, sym):
        d = await self._req("GET", "/openApi/swap/v2/quote/price", {"symbol": sym})
        if isinstance(d, list):
            d = d[0]
        return float(d["price"])

    async def funding(self, sym):
        d = await self._req("GET", "/openApi/swap/v2/quote/premiumIndex", {"symbol": sym})
        if isinstance(d, list):
            d = d[0]
        return float(d.get("lastFundingRate", 0))

    # ---------------- hesap (imzalı) ----------------
    async def balance(self):
        d = await self._req("GET", "/openApi/swap/v2/user/balance", signed=True)
        b = d["balance"] if isinstance(d, dict) and "balance" in d else d
        if isinstance(b, list):
            b = b[0]
        return dict(equity=float(b.get("equity", b.get("balance", 0))),
                    available=float(b.get("availableMargin", 0)))

    async def positions(self):
        return await self._req("GET", "/openApi/swap/v2/user/positions", signed=True) or []

    async def detect_mode(self):
        d = await self._req("GET", "/openApi/swap/v1/positionSide/dual", signed=True)
        self.hedge = str((d or {}).get("dualSidePosition", "true")).lower() == "true"
        return self.hedge

    async def set_margin_isolated(self, sym):
        try:
            await self._req("POST", "/openApi/swap/v2/trade/marginType",
                            {"symbol": sym, "marginType": "ISOLATED"}, signed=True, retries=1)
        except ExchangeError as e:
            log.info("marginType %s: %s (zaten isolated olabilir)", sym, e)

    async def set_leverage(self, sym, lev):
        sides = ["LONG", "SHORT"] if self.hedge else ["BOTH"]
        for s in sides:
            await self._req("POST", "/openApi/swap/v2/trade/leverage",
                            {"symbol": sym, "side": s, "leverage": int(lev)}, signed=True, retries=3)

    def _pos_side(self, side):
        return side if self.hedge else "BOTH"

    async def market_open(self, sym, side, qty, qty_prec):
        p = {"symbol": sym, "type": "MARKET", "side": "BUY" if side == "LONG" else "SELL",
             "positionSide": self._pos_side(side), "quantity": fnum(qty, qty_prec)}
        d = await self._req("POST", "/openApi/swap/v2/trade/order", p, signed=True, retries=0)
        return str(((d or {}).get("order") or d or {}).get("orderId", ""))

    async def _conditional(self, sym, side, qty, qty_prec, otype, stop, price_prec):
        p = {"symbol": sym, "type": otype, "side": "SELL" if side == "LONG" else "BUY",
             "positionSide": self._pos_side(side), "quantity": fnum(qty, qty_prec),
             "stopPrice": fnum(stop, price_prec), "workingType": "MARK_PRICE"}
        if not self.hedge:
            p["reduceOnly"] = "true"
        d = await self._req("POST", "/openApi/swap/v2/trade/order", p, signed=True, retries=0)
        return str(((d or {}).get("order") or d or {}).get("orderId", ""))

    async def place_sl(self, sym, side, qty, qty_prec, stop, price_prec):
        return await self._conditional(sym, side, qty, qty_prec, "STOP_MARKET", stop, price_prec)

    async def place_tp(self, sym, side, qty, qty_prec, stop, price_prec):
        return await self._conditional(sym, side, qty, qty_prec, "TAKE_PROFIT_MARKET", stop, price_prec)

    async def market_close(self, sym, side, qty, qty_prec):
        p = {"symbol": sym, "type": "MARKET", "side": "SELL" if side == "LONG" else "BUY",
             "positionSide": self._pos_side(side), "quantity": fnum(qty, qty_prec)}
        if not self.hedge:
            p["reduceOnly"] = "true"
        await self._req("POST", "/openApi/swap/v2/trade/order", p, signed=True, retries=0)

    async def cancel(self, sym, order_id):
        if not order_id:
            return
        try:
            await self._req("DELETE", "/openApi/swap/v2/trade/order",
                            {"symbol": sym, "orderId": order_id}, signed=True, retries=0)
        except ExchangeError as e:
            log.info("cancel %s %s: %s", sym, order_id, e)

    async def order_info(self, sym, order_id):
        if not order_id:
            return None
        try:
            d = await self._req("GET", "/openApi/swap/v2/trade/order",
                                {"symbol": sym, "orderId": order_id}, signed=True)
            o = (d or {}).get("order") or d or {}
            return dict(status=str(o.get("status", "")).upper(), avg=float(o.get("avgPrice", 0) or 0))
        except (ExchangeError, ValueError, TypeError):
            return None


# ======================================================================
# Binance Futures (yalnızca public veri)
# ======================================================================
class Binance:
    BASE = "https://fapi.binance.com"
    CACHE_TTL = 240

    def __init__(self, session):
        self.s = session
        self.enabled = True
        self.disabled_reason = ""
        self.pause_until = 0.0
        self._cache = {}

    def available(self):
        return self.enabled and time.time() >= self.pause_until

    async def _get(self, path, params=None):
        if not self.available():
            raise ExchangeError("binance unavailable")
        try:
            async with self.s.get(self.BASE + path, params=params,
                                  timeout=aiohttp.ClientTimeout(total=12)) as r:
                if r.status in (451, 403):
                    self.enabled = False
                    self.disabled_reason = f"HTTP {r.status} (bölge engeli)"
                    raise ExchangeError(self.disabled_reason)
                if r.status in (418, 429):
                    self.pause_until = time.time() + 90
                    raise ExchangeError(f"binance rate limit {r.status}")
                if r.status != 200:
                    raise ExchangeError(f"binance {path} HTTP {r.status}")
                return await r.json()
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            raise ExchangeError(f"binance network {path}: {e}")

    async def symbols(self):
        d = await self._get("/fapi/v1/exchangeInfo")
        return {s["symbol"] for s in d["symbols"]
                if s.get("contractType") == "PERPETUAL" and s.get("status") == "TRADING"
                and s.get("quoteAsset") == "USDT"}

    async def tickers(self):
        d = await self._get("/fapi/v1/ticker/24hr")
        return {t["symbol"]: dict(vol=float(t["quoteVolume"]), chg=float(t["priceChangePercent"]),
                                  hi=float(t["highPrice"]), lo=float(t["lowPrice"]),
                                  last=float(t["lastPrice"])) for t in d}

    async def klines(self, sym, interval, limit=120, end=None):
        params = {"symbol": sym, "interval": interval, "limit": limit}
        if end:
            params["endTime"] = int(end)
        d = await self._get("/fapi/v1/klines", params)
        return [(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])) for k in d]

    async def premium_all(self):
        d = await self._get("/fapi/v1/premiumIndex")
        return {x["symbol"]: float(x["lastFundingRate"]) for x in d if x.get("lastFundingRate") not in (None, "")}

    async def _series(self, path, sym, field, period="15m", limit=6):
        key = (path, sym, period)
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < self.CACHE_TTL:
            return hit[1]
        try:
            d = await self._get(path, {"symbol": sym, "period": period, "limit": limit})
            vals = [float(x[field]) for x in d]
        except (ExchangeError, KeyError, ValueError, TypeError):
            vals = None
        self._cache[key] = (time.time(), vals)
        return vals

    async def funding_hist(self, sym):
        key = ("fh", sym)
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < 3600:
            return hit[1]
        try:
            d = await self._get("/fapi/v1/fundingRate", {"symbol": sym, "limit": 21})
            vals = [float(x["fundingRate"]) for x in d]
        except (ExchangeError, KeyError, ValueError, TypeError):
            vals = None
        self._cache[key] = (time.time(), vals)
        return vals

    async def deriv(self, sym, funding_map):
        fh = await self.funding_hist(sym)
        top, glob, tk, oi = await asyncio.gather(
            self._series("/futures/data/topLongShortPositionRatio", sym, "longShortRatio"),
            self._series("/futures/data/globalLongShortAccountRatio", sym, "longShortRatio"),
            self._series("/futures/data/takerlongshortRatio", sym, "buySellRatio"),
            self._series("/futures/data/openInterestHist", sym, "sumOpenInterest"),
        )
        return dict(funding=funding_map.get(sym), funding_hist=fh, top_pos=top, global_ls=glob, taker=tk, oi=oi)
