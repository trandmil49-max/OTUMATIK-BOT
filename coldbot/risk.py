"""Pozisyon büyüklüğü, kaldıraç ve işlem limitleri."""
import math

from . import config as C


def tier(equity):
    """Küçük hesapta az ve kaliteli işlem; büyüdükçe işlem sayısı artar."""
    if equity < C.SMALL_ACCOUNT_LIMIT:
        return dict(margin=min(10.0, equity * 0.40), max_open=2, max_daily=C.MAX_DAILY_SMALL)
    return dict(margin=equity * 0.10, max_open=8, max_daily=C.MAX_DAILY_BIG)


def pick_leverage(atr_pct, sl_pct, margin, equity, max_lev_exchange):
    """Volatiliteye göre sınırlı, SL'de hedef risk kadar kayıp verecek kaldıraç."""
    a = atr_pct * 100
    vol_cap = 10 if a < 0.5 else 7 if a < 1.0 else 5 if a < 2.0 else 3
    risk_usd = equity * C.RISK_PCT / 100
    lev_risk = (risk_usd / sl_pct) / margin if margin > 0 and sl_pct > 0 else 1
    liq_cap = int(60 / (sl_pct * 100)) if sl_pct > 0 else 1   # likidasyon SL'den çok uzakta kalsın
    return max(1, int(min(vol_cap, lev_risk, max_lev_exchange, liq_cap)))


def floor_to(x, prec):
    f = 10 ** prec
    return math.floor(x * f + 1e-9) / f


def size_qty(spec, margin, lev, price):
    qty = floor_to(margin * lev / price, spec["qty_prec"])
    if qty <= 0 or qty < spec["min_qty"]:
        return None
    if qty * price < max(spec["min_usdt"], 1.0):
        return None
    return qty
