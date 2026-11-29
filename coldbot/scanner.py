"""7/24 tarama: BingX evreni -> aday seçimi -> kline/türev analizi -> sinyal."""
import asyncio
import logging
import math
import time
from collections import Counter

from . import config as C
from . import strategy as S
from .exchanges import ExchangeError

log = logging.getLogger("coldbot.scan")

IV15, IV1H, IV4H = 15 * 60_000, 60 * 60_000, 4 * 60 * 60_000
MANUAL_MAP = {"NCCOGOLD2USD": "XAUUSDT", "NCCOSILVER2USD": "XAGUSDT"}


class Scanner:
    def __init__(self, bx, bn):
        self.bx, self.bn = bx, bn
        self.specs, self.bn_set = {}, set()
        self._t_spec = self._t_bn = 0.0
        self._h1_cache = {}
        self._h4_cache = {}
        self.sem = asyncio.Semaphore(8)
        self.last_counts = Counter()

    # ---------------- evren ----------------
    async def refresh(self):
        now = time.time()
        if now - self._t_spec > 900 or not self.specs:
            self.specs = await self.bx.contracts()
            self._t_spec = now
            log.info("BingX evreni: %d USDT perpetual", len(self.specs))
        if self.bn.available() and (now - self._t_bn > 1800 or not self.bn_set):
            try:
                self.bn_set = await self.bn.symbols()
                self._t_bn = now
            except ExchangeError as e:
                log.warning("Binance sembolleri alınamadı: %s", e)

    def bn_symbol(self, bx_sym):
        if not self.bn.available() or not self.bn_set:
            return None
        base = bx_sym[:-5]
        for cand in (MANUAL_MAP.get(base), base + "USDT", "1000" + base + "USDT"):
            if cand and cand in self.bn_set:
                return cand
        return None

    async def candidates(self):
        bn_t = {}
        if self.bn.available():
            try:
                bn_t = await self.bn.tickers()
            except ExchangeError as e:
                log.warning("Binance ticker: %s", e)
        bx_t = {t["symbol"]: t for t in await self.bx.tickers() if "symbol" in t}
        out = []
        for sym in self.specs:
            bns = self.bn_symbol(sym)
            crypto = S.is_crypto(sym)
            if bns and bns in bn_t:
                t = bn_t[bns]
                vol, hi, lo, last = t["vol"], t["hi"], t["lo"], t["last"]
            elif sym in bx_t:
                t = bx_t[sym]
                try:
                    vol, hi, lo, last = (float(t["quoteVolume"]), float(t["highPrice"]),
                                         float(t["lowPrice"]), float(t["lastPrice"]))
                except (KeyError, TypeError, ValueError):
                    continue
            else:
                continue
            if last <= 0 or vol < (C.MIN_QUOTE_VOL if crypto else C.MIN_QUOTE_VOL_NONCRYPTO):
                continue
            rng = (hi - lo) / last
            if rng < 0.01:
                continue
            out.append(dict(sym=sym, bns=bns, crypto=crypto, score=rng * math.log10(max(vol, 10))))
        out.sort(key=lambda c: -c["score"])
        return out[:C.TOP_N]

    # ---------------- kline ----------------
    async def _klines(self, c, interval, limit=120):
        async with self.sem:
            if c["bns"] and self.bn.available():
                try:
                    return await self.bn.klines(c["bns"], interval, limit)
                except ExchangeError:
                    pass
            return await self.bx.klines(c["sym"], interval, limit)

    async def _klines_1h(self, c):
        hit = self._h1_cache.get(c["sym"])
        if hit and time.time() - hit[0] < 300:
            return hit[1]
        kl = await self._klines(c, "1h")
        self._h1_cache[c["sym"]] = (time.time(), kl)
        return kl

    async def _klines_4h(self, c):
        hit = self._h4_cache.get(c["sym"])
        if hit and time.time() - hit[0] < 900:
            return hit[1]
        try:
            kl = await self._klines(c, "4h")
        except Exception as e:   # 4sa verisi yoksa filtre devre dışı kalır, parite elenmez
            log.debug("4h %s: %r", c["sym"], e)
            kl = []
        self._h4_cache[c["sym"]] = (time.time(), kl)
        return kl

    async def closed_15m(self, sym):
        c = dict(sym=sym, bns=self.bn_symbol(sym))
        kl = await self._klines(c, "15m", 60)
        return S.split_closed(kl, IV15, int(time.time() * 1000))[0]

    async def _btc(self):
        c = dict(sym="BTC-USDT", bns="BTCUSDT" if "BTCUSDT" in self.bn_set else None)
        try:
            k15, k1h = await asyncio.gather(self._klines(c, "15m", 30), self._klines_1h(c))
        except Exception as e:  # BTC bağlamı alınamazsa bot BTC filtresiz devam eder
            log.warning("BTC bağlamı alınamadı: %r", e)
            return None
        now_ms = int(time.time() * 1000)
        a, _ = S.split_closed(k15, IV15, now_ms)
        b, _ = S.split_closed(k1h, IV1H, now_ms)
        return S.btc_context(a, b)

    # ---------------- ana tarama ----------------
    async def scan(self):
        """Sinyal listesi döndürür (en yüksek puan önce)."""
        await self.refresh()
        cands = await self.candidates()
        btc = await self._btc()
        fmap = {}
        if self.bn.available():
            try:
                fmap = await self.bn.premium_all()
            except ExchangeError:
                pass
        counts = Counter()
        signals = []

        async def work(c):
            try:
                await analyze(c)
            except Exception as e:  # tek parite hatası taramayı durdurmasın
                counts["parite_hatası"] += 1
                log.warning("analiz hatası %s: %r", c["sym"], e)

        async def analyze(c):
            try:
                k15, k1h, k4h = await asyncio.gather(self._klines(c, "15m"), self._klines_1h(c),
                                                     self._klines_4h(c))
            except ExchangeError as e:
                counts["veri_hatası"] += 1
                log.debug("kline %s: %s", c["sym"], e)
                return
            now_ms = int(time.time() * 1000)
            c15, live = S.split_closed(k15, IV15, now_ms)
            c1h, _ = S.split_closed(k1h, IV1H, now_ms)
            c4h, _ = S.split_closed(k4h, IV4H, now_ms)
            p = S.prepare(c15, live, c1h, c4h)
            if not p:
                counts["yetersiz_veri"] += 1
                return
            sides = S.hard_pass(p, btc, c["crypto"])
            if not sides:
                counts["filtre_elendi"] += 1
                return
            dv = None
            if c["bns"] and self.bn.available():
                dv = await self.bn.deriv(c["bns"], fmap)
            sig, reasons = S.final_signal(p, btc, dv, c["crypto"], sides)
            if not sig:
                for why in reasons.values():
                    counts[f"red_{why}"] += 1
                return
            sig.update(sym=c["sym"], bns=c["bns"])
            signals.append(sig)

        await asyncio.gather(*(work(c) for c in cands))
        self.last_counts = counts
        log.info("tarama: %d aday, %d sinyal | %s", len(cands), len(signals), dict(counts))
        signals.sort(key=lambda s: -s["score"])
        return signals
