"""Pozisyon yönetimi kuralları (R = başlangıç stop mesafesi). Bot ve backtest aynı kuralları kullanır."""
from . import config as C


def r_values(side, entry, sl_init, peak_price, price):
    R = abs(entry - sl_init)
    dr = 1 if side == "LONG" else -1
    return dr * (price - entry) / R, dr * (peak_price - entry) / R, R


def desired_stop(side, entry, sl_init, peak_price):
    """(stop_fiyatı, stage) ya da None.  +1R'den önce stop oynamaz; sonra girişe, +1.5R'de kârın yarısını kilitler."""
    cur, peak_R, R = r_values(side, entry, sl_init, peak_price, peak_price)
    if peak_R < C.BE_R:
        return None
    dr = 1 if side == "LONG" else -1
    lock = 0.65 if peak_R >= 2.5 else 0.5 if peak_R >= 1.5 else 0.0
    dist = dr * (peak_price - entry)
    buf = entry * C.BE_BUFFER_PCT / 100
    return entry + dr * max(buf, lock * dist), (2 if lock > 0 else 1)


def giveback_exit(peak_R, cur_R):
    """Kâr verilmeye başladıysa (zirvenin belli oranından fazlası eridiyse) piyasadan çık."""
    if peak_R < 0.6:
        return False
    keep = 0.4 if peak_R < 1.0 else 0.55 if peak_R < 1.5 else 0.65
    return cur_R < keep * peak_R
