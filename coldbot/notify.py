"""Telegram gönderimi + mesaj şablonları (ChatGPT botu formatına benzer)."""
import asyncio
import logging
import math

import aiohttp

from . import config as C
from .state import now_tr, ts_tr

log = logging.getLogger("coldbot.tg")


def fp(x):
    if not x:
        return "0"
    mag = math.floor(math.log10(abs(x)))
    return f"{x:.{max(2, min(8, 4 - mag))}f}"


def usd(x, sign=False):
    s = f"{abs(x):,.2f}"
    if sign:
        return f"{'+' if x >= 0 else '-'}${s}"
    return f"${s}" if x >= 0 else f"-${s}"


def dur(a, b):
    m = max(0, int((b - a) // 60))
    return f"{m // 60} sa {m % 60} dk"


def stamp(ts=None):
    t = ts_tr(ts) if ts else now_tr()
    return t.strftime("%Y-%m-%d %H:%M") + " (TR)"


class Telegram:
    def __init__(self, session):
        self.s = session

    async def send(self, text):
        if not (C.TG_TOKEN and C.TG_CHAT):
            log.info("[TG yok] %s", text.replace("\n", " | ")[:200])
            return
        url = f"https://api.telegram.org/bot{C.TG_TOKEN}/sendMessage"
        for i in range(3):
            try:
                async with self.s.post(url, json={"chat_id": C.TG_CHAT, "text": text,
                                                  "disable_web_page_preview": True},
                                       timeout=aiohttp.ClientTimeout(total=15)) as r:
                    if r.status == 200:
                        return
                    log.warning("Telegram HTTP %s: %s", r.status, (await r.text())[:150])
            except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                log.warning("Telegram hata: %s", e)
            await asyncio.sleep(2 * (i + 1))


def _tag():
    return " [DEMO]" if C.DEMO else ("" if C.LIVE else " [PAPER]")


def open_msg(pos, sig, equity):
    icon = "🟢" if pos.side == "LONG" else "🔴"
    risk_pct = abs(pos.entry - pos.sl_init) / pos.entry * 100
    lines = [
        f"🚨 YENİ İŞLEM AÇILDI{_tag()}", "",
        f"{icon} {pos.side}", "",
        f"🪙 Coin: {pos.coin}",
        f"⭐ Confidence: {pos.score}/100",
        f"💰 Giriş: {fp(pos.entry)}",
        f"🛑 Stop Loss: {fp(pos.sl_init)}",
        f"🎯 TP1: {fp(pos.tp)} (komple kapanış)", "",
        f"⚡ Kaldıraç: {pos.lev}x",
        f"💵 Marjin: {usd(pos.margin)}",
        f"📊 Risk/Reward: {sig['rr']}",
        f"📉 SL mesafesi: %{risk_pct:.2f} (kaldıraçlı ~%{risk_pct * pos.lev:.1f})",
        f"💼 Bakiye: {usd(equity)}",
        f"₿ BTC Status: {sig['btc_status']}", "",
    ]
    lines += [f"✅ {c}" for c in pos.confirms]
    lines += ["", f"🕒 Signal Time: {stamp(pos.open_ts)}"]
    return "\n".join(lines)


def protect_msg(pos, new_sl, kind):
    head = "🛡️ STOP GİRİŞE ÇEKİLDİ" if kind == "be" else "🔒 KÂR KİLİTLENDİ (stop yukarı alındı)"
    return "\n".join([
        f"{head}{_tag()}", "",
        f"🪙 Coin: {pos.coin}", f"Yön: {pos.side}",
        f"💰 Giriş: {fp(pos.entry)}",
        f"🛑 Yeni Stop: {fp(new_sl)}",
        f"🎯 TP1: {fp(pos.tp)}", "",
        "ℹ️ Artık bu işlemde zarar etme riski düşük, TP için takip devam ediyor.", "",
        f"🕒 {stamp()}",
    ])


def close_msg(pos, kind, exit_px, pnl, pnl_pct, balance, close_ts, head=None, extra=None):
    lev_pct = pnl_pct * pos.lev
    if kind == "TP":
        h, label = "🎯 TP1 HIT", "TP1 Fiyatı"
    elif kind == "PROTECT":
        h, label = head or "🛡️ KORUMALI ÇIKIŞ (stop girişte)", "Çıkış Fiyatı"
    else:
        h, label = "🛑 STOP LOSS HIT", "Stop Fiyatı"
    word = "Kazanç" if pnl >= 0 else "Kayıp"
    lines = [
        f"{h}{_tag()}", "",
        f"🪙 Coin: {pos.coin}",
        f"{'🟢' if pos.side == 'LONG' else '🔴'} Yön: {pos.side}",
        f"💰 Giriş: {fp(pos.entry)}",
        f"🎯 {label}: {fp(exit_px)}",
        f"{'📈' if pnl >= 0 else '📉'} {word}: {pnl_pct:+.2f}% (kaldıraçlı ~{lev_pct:+.2f}%, {pos.lev}x)",
        f"💵 PnL: {usd(pnl, sign=True)}",
        f"💼 Bakiye: {usd(balance)}",
    ]
    if extra:
        lines += ["", f"ℹ️ {extra}"]
    lines += ["", "✅ Pozisyon kapandı.", "",
              f"🕒 Açılış: {stamp(pos.open_ts)}",
              f"🕒 Kapanış: {stamp(close_ts)}",
              f"⏱️ Süre: {dur(pos.open_ts, close_ts)}"]
    return "\n".join(lines)


def report_msg(title, period_txt, st, balance):
    wr = f"{st['win_rate']:.0f}%" if st["closed"] else "—"
    lines = [
        f"📅 {title} — {period_txt}{_tag()}", "",
        f"📡 Açılan işlem: {st['opened']} (LONG {st['long']} / SHORT {st['short']})",
        f"🎯 TP oldu: {st['tp']}",
        f"🛡️ Korumalı çıkış: {st['protect']}",
        f"🛑 SL oldu: {st['sl']}",
        f"⏳ Hâlâ açık: {st['open_now']}",
        f"🏆 Kazanma oranı: {wr} (kâr eden / kapanan)",
        f"💵 Net PnL: {usd(st['pnl'], sign=True)}",
        f"💼 Bakiye: {usd(balance)}",
        f"⭐ Ortalama confidence: {st['avg_score']:.0f}" if st["opened"] else "⭐ Ortalama confidence: —", "",
    ]
    b, w = st["best"], st["worst"]
    lines.append(f"🥇 En iyi işlem: {b['coin']} {b['side']} ({usd(b['pnl'], True)})" if b and b["pnl"] > 0
                 else "🥇 En iyi işlem: bu dönemde kâr eden işlem olmadı")
    lines.append(f"🥈 En kötü işlem: {w['coin']} {w['side']} ({usd(w['pnl'], True)})" if w and w["pnl"] < 0
                 else "🥈 En kötü işlem: yok")
    if st.get("daily"):
        lines += ["", "Gün gün:"] + [f"• {d}: {usd(v, True)}" for d, v in st["daily"]]
    lines += ["", f"🕒 {stamp()}"]
    return "\n".join(lines)
