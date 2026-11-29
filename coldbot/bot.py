"""Ana bot: tarama döngüsü + pozisyon yönetimi + raporlar."""
import asyncio
import logging
import time
from datetime import timedelta

from . import config as C
from . import notify as N
from . import exits, risk, stats
from . import strategy as S
from .exchanges import ExchangeError
from .scanner import Scanner
from .state import Position, now_tr

log = logging.getLogger("coldbot")


class Bot:
    def __init__(self, bx, bn, broker, store, tg):
        self.bx, self.bn, self.broker, self.store, self.tg = bx, bn, broker, store, tg
        self.scanner = Scanner(bx, bn)
        self.bn_warned = False
        self.open_lock = asyncio.Lock()
        self._next_read, self._last_read = {}, {}

    # ------------------------------------------------------------------
    # Başlangıç
    # ------------------------------------------------------------------
    async def startup(self):
        warned = False
        while True:
            try:
                await self.broker.start()
                eq = await self.broker.equity()
                await self.scanner.refresh()
                break
            except ExchangeError as e:
                log.error("başlangıç hatası: %s", e)
                if not warned:
                    warned = True
                    await self.tg.send(f"⚠️ BingX bağlantı hatası [{self.broker.tag}]\n{str(e)[:250]}\n\n"
                                       "API anahtarını ve TRADING_MODE ayarını kontrol et. "
                                       "Bot 60 sn'de bir tekrar deniyor.")
                await asyncio.sleep(60)
        self.store.roll_day(eq)
        if C.LIVE:
            try:
                snap = await self.broker.snapshot()
            except ExchangeError:
                snap = []
            known = {(p.symbol, p.side) for p in self.store.positions()}
            for p in snap or []:
                if abs(float(p.get("positionAmt", 0) or 0)) > 0 and \
                        (p.get("symbol"), p.get("positionSide", "")) not in known:
                    await self.tg.send(f"⚠️ BingX'te bota ait olmayan açık pozisyon var: {p.get('symbol')} "
                                       f"{p.get('positionSide')} — bot bunu yönetmeyecek, elle kontrol et.")
        bn = "aktif" if self.bn.available() else f"PASİF ({self.bn.disabled_reason or 'ulaşılamadı'})"
        await self.tg.send(
            f"🤖 COLD BOT başladı [{self.broker.tag}]\n\n💼 Bakiye: {N.usd(eq)}\n"
            f"📡 Binance veri: {bn}\n🔎 Taranan evren: {len(self.scanner.specs)} parite\n"
            f"🎯 Minimum sinyal puanı: {C.MIN_SCORE:.0f}\n🕒 {N.stamp()}")

    # ------------------------------------------------------------------
    # Tarama
    # ------------------------------------------------------------------
    def gate(self, equity):
        s = self.store.s
        t = risk.tier(equity)
        if time.time() < s["pause_until"]:
            return False, "pause"
        if s["day_start_equity"] and s["day_pnl"] <= -C.DAILY_LOSS_LIMIT_PCT / 100 * s["day_start_equity"]:
            return False, "daily_loss_limit"
        if len(self.store.positions()) >= t["max_open"]:
            return False, "slots_full"
        if s["day_trades"] >= t["max_daily"]:
            return False, "daily_trade_limit"
        return True, ""

    async def scan_once(self):
        eq = await self.broker.equity()
        self.store.roll_day(eq)
        if not self.bn.enabled and not self.bn_warned:
            self.bn_warned = True
            await self.tg.send(f"⚠️ Binance verisine erişilemiyor: {self.bn.disabled_reason}.\n"
                               "Bot yalnızca BingX verisiyle ve daha yüksek eşikle çalışıyor. "
                               "Railway bölgesini Avrupa/Singapur yapmayı dene.")
        ok, why = self.gate(eq)
        if not ok:
            log.info("tarama atlandı: %s", why)
            return
        signals = await self.scanner.scan()
        for sig in signals:
            if await self.try_open(sig, eq):
                break  # tarama başına en fazla 1 yeni işlem

    async def try_open(self, sig, equity):
        sym = sig["sym"]
        async with self.open_lock:
            s = self.store.s
            held = self.store.positions()
            if any(p.symbol == sym for p in held):
                return False
            if time.time() < s["cooldown"].get(sym, 0):
                return False
            if time.time() < s.setdefault("dir_block", {}).get(sig["side"], 0):
                return False
            ok, _ = self.gate(equity)
            if not ok:
                return False
            spec = self.scanner.specs.get(sym)
            if not spec:
                return False
            try:
                price = await self.broker.price(sym)
                t = risk.tier(equity)
                used = sum(p.margin for p in held)
                avail = (await self.broker.available()) if (C.LIVE and not C.DEMO) else equity - used
                margin = min(t["margin"], avail * 0.95)
                if margin < 1.0:
                    return False
                lev = risk.pick_leverage(sig["atr_pct"], sig["sl_pct"], margin, equity, spec["max_lev"])
                qty = risk.size_qty(spec, margin, lev, price)
                if not qty:
                    log.info("%s: minimum işlem büyüklüğü sağlanamadı, atlandı", sym)
                    s["cooldown"][sym] = time.time() + 1800
                    return False
                r = await self.broker.open(spec, sig["side"], qty, lev, sig["sl_pct"], sig["tp_pct"])
            except (ExchangeError, ValueError, KeyError) as e:
                log.error("işlem açılamadı %s: %s", sym, e)
                s["cooldown"][sym] = time.time() + 1800
                await self.tg.send(f"⚠️ İşlem açılamadı: {sym.replace('-', '')} {sig['side']}\n{str(e)[:200]}")
                return False
            pos = Position(
                id=f"{sym}-{int(time.time())}", symbol=sym, side=sig["side"], qty=r["qty"], lev=lev,
                entry=r["entry"], sl=r["sl"], tp=r["tp"], sl_init=r["sl"],
                margin=r["qty"] * r["entry"] / lev, open_ts=time.time(), peak_price=r["entry"],
                score=sig["score"], sl_id=r["sl_id"], tp_id=r["tp_id"], qty_prec=spec["qty_prec"],
                price_prec=spec["price_prec"], last_price=r["entry"], confirms=sig["confirms"],
                mode=self.broker.tag.lower())
            self.store.put(pos)
            s["day_trades"] += 1
            self.store.save()
            self.store.log_event(dict(ev="open", id=pos.id, symbol=sym, coin=pos.coin, side=pos.side,
                                      score=pos.score, entry=pos.entry, lev=lev, rr=sig["rr"],
                                      sl_pct=round(sig["sl_pct"] * 100, 3), ctx=sig.get("ctx")))
            await self.tg.send(N.open_msg(pos, sig, equity))
            log.info("AÇILDI %s %s x%d @ %s sl=%s tp=%s", pos.side, sym, lev, pos.entry, pos.sl, pos.tp)
            return True

    # ------------------------------------------------------------------
    # Pozisyon yönetimi
    # ------------------------------------------------------------------
    async def manage_once(self):
        positions = self.store.positions()
        if not positions:
            return
        try:
            snap = await self.broker.snapshot()
        except ExchangeError as e:
            log.warning("pozisyon listesi alınamadı: %s", e)
            return
        for pos in positions:
            try:
                price = await self.broker.price(pos.symbol)
            except ExchangeError as e:
                log.warning("fiyat alınamadı %s: %s", pos.symbol, e)
                continue
            try:
                await self.process(pos, price, snap)
            except ExchangeError as e:
                log.warning("yönetim hatası %s: %s", pos.symbol, e)

    async def process(self, pos, price, snap):
        dr = pos.dr
        pos.last_price = price
        pos.peak_price = max(pos.peak_price, price) if dr > 0 else min(pos.peak_price, price)

        closed = await self.broker.check_closed(pos, price, snap)
        if closed:
            await self.finalize(pos, closed["reason"], closed["exit"])
            return

        cur_R, peak_R, R = exits.r_values(pos.side, pos.entry, pos.sl_init, pos.peak_price, price)

        # 1) Kâr eriyorsa (zirveden belli oranda geri verdiyse) piyasadan çık
        if exits.giveback_exit(peak_R, cur_R):
            px = await self.broker.close_market(pos)
            await self.finalize(pos, "GIVEBACK", px)
            return

        # 2) Piyasa okuması: kârdayken yeni kapanan 15dk mumda ters dönüş varsa kârda çık (TP bekleme)
        if cur_R >= 0.3 and time.time() >= self._next_read.get(pos.id, 0):
            self._next_read[pos.id] = time.time() + 20
            try:
                c15 = await self.scanner.closed_15m(pos.symbol)
            except Exception as e:
                log.debug("okuma verisi alınamadı %s: %r", pos.symbol, e)
                c15 = []
            if c15 and c15[-1][0] != self._last_read.get(pos.id) and c15[-1][0] + 900_000 > pos.open_ts * 1000:
                self._last_read[pos.id] = c15[-1][0]
                rev, why = S.reversal_exit(pos.side, c15)
                if rev:
                    px = await self.broker.close_market(pos)
                    await self.finalize(pos, "REVERSAL", px, why)
                    return

        # 3) Stop yönetimi (+1R'de girişe, +1.5R'de kârın yarısı kilitli). Her başarılı adım ANINDA kaydedilir.
        want = exits.desired_stop(pos.side, pos.entry, pos.sl_init, pos.peak_price)
        if want and time.time() - pos.last_sl_move >= 15:
            new_sl, stage = want
            if dr * (new_sl - pos.sl) > 0.05 * R and dr * (price - new_sl) > 0.1 * R:
                pos.last_sl_move = time.time()
                try:
                    await self.broker.move_sl(pos, new_sl)
                except ExchangeError as e:
                    log.warning("stop çekilemedi %s: %s", pos.symbol, e)
                else:
                    first = stage > pos.stage
                    pos.stage = max(pos.stage, stage)
                    self.store.put(pos)
                    if first:
                        await self.tg.send(N.protect_msg(pos, pos.sl, "be" if stage == 1 else "lock"))
                    return
        self.store.put(pos)

    async def finalize(self, pos, reason, exit_px, why=""):
        dr = pos.dr
        gross = dr * (exit_px - pos.entry) * pos.qty
        fees = C.FEE_RATE * (pos.entry + exit_px) * pos.qty
        pnl = gross - fees
        pnl_pct = pnl / (pos.entry * pos.qty) * 100   # komisyon dahil net fiyat yüzdesi
        kind = "TP" if reason == "TP" else "PROTECT" if (reason in ("REVERSAL", "GIVEBACK") or pos.stage >= 1) else "SL"
        head = extra = None
        if reason == "REVERSAL":
            head, extra = "🔄 PİYASA TERSİNE DÖNDÜ — KÂRDA ÇIKIŞ", (f"Neden: {why}" if why else None)
        elif reason == "GIVEBACK":
            head, extra = "🛡️ KÂR ERİYORDU — KORUMALI ÇIKIŞ", "Zirvedeki kârın büyük kısmı geri verilmeden çıkıldı."
        s = self.store.s
        if C.DEMO or not C.LIVE:
            s["paper_equity"] += pnl   # sanal bakiye (paper/demo)
        s["day_pnl"] += pnl
        s["cooldown"][pos.symbol] = time.time() + C.SYMBOL_COOLDOWN_MIN * 60
        paused = False
        if pnl < 0:
            s["consec_losses"] += 1
            if s["consec_losses"] >= C.MAX_CONSEC_LOSSES:
                s["pause_until"] = time.time() + C.PAUSE_MIN * 60
                s["consec_losses"] = 0
                paused = True
        else:
            s["consec_losses"] = 0
        peak_prog = pos.dr * (pos.peak_price - pos.entry) / abs(pos.tp - pos.entry)
        blocked = None
        if kind == "SL":        # aynı yönde art arda stop -> o yönü bir süre kapat
            dl = s.setdefault("dir_losses", {"LONG": [], "SHORT": []})
            dl[pos.side] = [t for t in dl.get(pos.side, []) if time.time() - t < C.DIR_WINDOW_H * 3600] + [time.time()]
            if len(dl[pos.side]) >= 2:
                s.setdefault("dir_block", {})[pos.side] = time.time() + C.DIR_BLOCK_H * 3600
                dl[pos.side] = []
                blocked = pos.side
        self.store.remove(pos.id)
        close_ts = time.time()
        self.store.log_event(dict(ev="close", id=pos.id, symbol=pos.symbol, coin=pos.coin, side=pos.side,
                                  result=kind, pnl=pnl, pnl_pct=pnl_pct, lev=pos.lev, exit=exit_px,
                                  score=pos.score, peak_prog=round(peak_prog, 2), stage=pos.stage))
        try:
            bal = await self.broker.equity()
        except ExchangeError:
            bal = s["paper_equity"]
        await self.tg.send(N.close_msg(pos, kind, exit_px, pnl, pnl_pct, bal, close_ts, head, extra))
        # --- devre kesici: son N işlemin çoğu zararsa ya da zirveden büyük düşüş varsa uzun mola ---
        rec = s.setdefault("recent", [])
        rec.append(1 if pnl > 0 else 0)
        del rec[:-C.CIRCUIT_N]
        peak = max(s.get("peak_equity", bal), bal)
        s["peak_equity"] = peak
        breaker = None
        if len(rec) >= C.CIRCUIT_N and rec.count(0) >= C.CIRCUIT_LOSSES:
            breaker = f"Son {C.CIRCUIT_N} işlemin {rec.count(0)} tanesi zararla kapandı"
        elif peak > 0 and bal <= peak * (1 - C.MAX_DD_PCT / 100):
            breaker = f"Bakiye zirveden %{(1 - bal / peak) * 100:.0f} düştü"
        if breaker:
            s["pause_until"] = max(s["pause_until"], time.time() + C.CIRCUIT_PAUSE_H * 3600)
            rec.clear()
            s["peak_equity"] = bal
            await self.tg.send(f"🛑 DEVRE KESİCİ — {breaker}.\nBot {C.CIRCUIT_PAUSE_H:.0f} saat yeni işlem açmayacak. "
                               f"Strateji bu piyasada çalışmıyor olabilir; ayarlara bak.\n🕒 {N.stamp()}")
        self.store.save()
        if blocked:
            await self.tg.send(f"⛔ Son {C.DIR_WINDOW_H:.0f} saatte 2 {blocked} stop oldu — {blocked} yönü "
                               f"{C.DIR_BLOCK_H:.0f} saat kapalı (piyasa bu yöne uygun değil).\n🕒 {N.stamp()}")
        if paused:
            await self.tg.send(f"⏸️ Üst üste {C.MAX_CONSEC_LOSSES} zarar — bot {C.PAUSE_MIN} dk yeni işlem "
                               f"açmayacak (sermaye koruma).\n🕒 {N.stamp()}")
        log.info("KAPANDI %s %s %s pnl=%.3f", pos.symbol, pos.side, kind, pnl)

    # ------------------------------------------------------------------
    # Raporlar
    # ------------------------------------------------------------------
    async def reports_once(self):
        now = now_tr()
        if now.hour != C.REPORT_HOUR:   # saat boyunca denenir; gönderildi bayrağı tekrarı engeller
            return
        sent = self.store.s["reports"]
        ev = self.store.events()
        n_open = len(self.store.positions())
        bal = None

        async def send(key, title, rng, by_day):
            nonlocal bal
            if sent.get(key):
                return
            if bal is None:
                bal = await self.broker.equity()
            a, b, label = rng
            await self.tg.send(N.report_msg(title, label, stats.compute(ev, a, b, n_open, by_day), bal))
            sent[key] = True
            self.store.save()

        await send(f"d{now:%Y-%m-%d}", "GÜNLÜK ÖZET", stats.day_range(now), False)
        if now.weekday() == 6:
            await send(f"w{now:%G-%V}", "HAFTALIK ÖZET", stats.week_range(now), True)
        if (now + timedelta(days=1)).month != now.month:
            await send(f"m{now:%Y-%m}", "AYLIK ÖZET", stats.month_range(now), True)

    # ------------------------------------------------------------------
    # Döngüler
    # ------------------------------------------------------------------
    async def _loop(self, name, fn, interval):
        while True:
            try:
                await fn()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("%s döngüsünde hata", name)
                await asyncio.sleep(5)
            await asyncio.sleep(interval)

    async def run(self):
        await self.startup()
        await asyncio.gather(
            self._loop("scan", self.scan_once, C.SCAN_INTERVAL),
            self._loop("manage", self.manage_once, C.MANAGE_INTERVAL),
            self._loop("report", self.reports_once, 30),
        )
