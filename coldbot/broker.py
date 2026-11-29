"""Canlı (BingX) ve kağıt (paper) işlem uygulayıcıları — aynı arayüz."""
import asyncio
import logging
import time

from . import config as C
from .exchanges import ExchangeError

log = logging.getLogger("coldbot.broker")

SLIP = 0.0003  # paper modda simüle kayma


def levels(entry, side, sl_pct, tp_pct, prec):
    dr = 1 if side == "LONG" else -1
    return round(entry * (1 - dr * sl_pct), prec), round(entry * (1 + dr * tp_pct), prec)


class LiveBroker:

    def __init__(self, bx, store=None):
        self.bx, self.store = bx, store
        self.tag = "DEMO" if C.DEMO else "LIVE"

    async def start(self):
        hedge = await self.bx.detect_mode()
        log.info("BingX pozisyon modu: %s", "hedge" if hedge else "one-way")

    async def equity(self):
        if C.DEMO:   # VST hesabında 100k sahte bakiye var; 12$'lık hesabı simüle et
            return self.store.s["paper_equity"]
        return (await self.bx.balance())["equity"]

    async def available(self):
        if C.DEMO:
            return self.store.s["paper_equity"]
        return (await self.bx.balance())["available"]

    async def price(self, sym):
        return await self.bx.price(sym)

    async def snapshot(self):
        return await self.bx.positions()

    def _find(self, snap, sym, side):
        for p in snap:
            if p.get("symbol") != sym:
                continue
            if self.bx.hedge and p.get("positionSide") != side:
                continue
            if abs(float(p.get("positionAmt", 0) or 0)) > 0:
                return p
        return None

    async def open(self, spec, side, qty, lev, sl_pct, tp_pct):
        sym = spec["sym"]
        await self.bx.set_margin_isolated(sym)
        await self.bx.set_leverage(sym, lev)
        await self.bx.market_open(sym, side, qty, spec["qty_prec"])
        entry, got_qty = None, qty
        for _ in range(6):
            await asyncio.sleep(0.7)
            p = self._find(await self.bx.positions(), sym, side)
            if p:
                entry = float(p.get("avgPrice") or 0) or None
                got_qty = abs(float(p["positionAmt"]))
                break
        if entry is None:
            entry = await self.bx.price(sym)
        sl, tp = levels(entry, side, sl_pct, tp_pct, spec["price_prec"])
        try:
            sl_id = await self.bx.place_sl(sym, side, got_qty, spec["qty_prec"], sl, spec["price_prec"])
        except ExchangeError as e:
            log.error("SL konamadı, pozisyon kapatılıyor: %s", e)
            await self.bx.market_close(sym, side, got_qty, spec["qty_prec"])
            raise ExchangeError(f"SL emri yerleşmedi, pozisyon geri kapatıldı: {e}")
        tp_id = ""
        try:
            tp_id = await self.bx.place_tp(sym, side, got_qty, spec["qty_prec"], tp, spec["price_prec"])
        except ExchangeError as e:
            log.warning("TP emri konamadı (bot takip edecek): %s", e)
        return dict(entry=entry, qty=got_qty, sl=sl, tp=tp, sl_id=sl_id, tp_id=tp_id)

    async def move_sl(self, pos, new_sl):
        new_sl = round(new_sl, pos.price_prec)
        new_id = await self.bx.place_sl(pos.symbol, pos.side, pos.qty, pos.qty_prec, new_sl, pos.price_prec)
        await self.bx.cancel(pos.symbol, pos.sl_id)
        pos.sl_id, pos.sl = new_id, new_sl

    async def close_market(self, pos):
        await self.bx.market_close(pos.symbol, pos.side, pos.qty, pos.qty_prec)
        await self.bx.cancel(pos.symbol, pos.sl_id)
        await self.bx.cancel(pos.symbol, pos.tp_id)
        return await self.bx.price(pos.symbol)

    async def check_closed(self, pos, price, snap):
        """None = hâlâ açık; dict(reason, exit) = kapanmış."""
        if time.time() - pos.open_ts < 8:
            return None
        if self._find(snap, pos.symbol, pos.side):
            # TP emri konamadıysa bot-side TP
            if not pos.tp_id and pos.dr * (price - pos.tp) >= 0:
                px = await self.close_market(pos)
                return dict(reason="TP", exit=px)
            return None
        tp_i = await self.bx.order_info(pos.symbol, pos.tp_id)
        sl_i = await self.bx.order_info(pos.symbol, pos.sl_id)
        await self.bx.cancel(pos.symbol, pos.sl_id)
        await self.bx.cancel(pos.symbol, pos.tp_id)
        if tp_i and tp_i["status"] == "FILLED":
            return dict(reason="TP", exit=tp_i["avg"] or pos.tp)
        if sl_i and sl_i["status"] == "FILLED":
            return dict(reason="SL", exit=sl_i["avg"] or pos.sl)
        reason = "TP" if pos.dr * (price - pos.tp) >= 0 else "SL"
        return dict(reason=reason, exit=pos.tp if reason == "TP" else (pos.sl if pos.stage else price))


class PaperBroker:
    tag = "PAPER"

    def __init__(self, bx, store):
        self.bx, self.store = bx, store

    async def start(self):
        pass

    async def equity(self):
        return self.store.s["paper_equity"]

    async def available(self):
        return self.store.s["paper_equity"]

    async def price(self, sym):
        return await self.bx.price(sym)

    async def snapshot(self):
        return None

    async def open(self, spec, side, qty, lev, sl_pct, tp_pct):
        dr = 1 if side == "LONG" else -1
        entry = await self.bx.price(spec["sym"]) * (1 + dr * SLIP)
        sl, tp = levels(entry, side, sl_pct, tp_pct, spec["price_prec"])
        return dict(entry=entry, qty=qty, sl=sl, tp=tp, sl_id="", tp_id="")

    async def move_sl(self, pos, new_sl):
        pos.sl = round(new_sl, pos.price_prec)

    async def close_market(self, pos):
        return await self.bx.price(pos.symbol) * (1 - pos.dr * SLIP)

    async def check_closed(self, pos, price, snap):
        if pos.dr * (price - pos.tp) >= 0:
            return dict(reason="TP", exit=pos.tp)
        if pos.dr * (price - pos.sl) <= 0:
            return dict(reason="SL", exit=pos.sl * (1 - pos.dr * SLIP))
        return None
