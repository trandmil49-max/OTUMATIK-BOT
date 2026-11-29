"""Günlük / haftalık / aylık istatistikler (events.jsonl üzerinden)."""
from collections import OrderedDict
from datetime import timedelta

from .state import ts_tr


def compute(events, start_ts, end_ts, open_now, by_day=False):
    opens = [e for e in events if e.get("ev") == "open" and start_ts <= e["ts"] < end_ts]
    closes = [e for e in events if e.get("ev") == "close" and start_ts <= e["ts"] < end_ts]
    wins = [c for c in closes if c["pnl"] > 0]
    st = dict(
        opened=len(opens),
        long=sum(1 for o in opens if o["side"] == "LONG"),
        short=sum(1 for o in opens if o["side"] == "SHORT"),
        tp=sum(1 for c in closes if c["result"] == "TP"),
        protect=sum(1 for c in closes if c["result"] == "PROTECT"),
        sl=sum(1 for c in closes if c["result"] == "SL"),
        closed=len(closes),
        open_now=open_now,
        win_rate=(100 * len(wins) / len(closes)) if closes else 0.0,
        pnl=sum(c["pnl"] for c in closes),
        avg_score=(sum(o.get("score", 0) for o in opens) / len(opens)) if opens else 0.0,
        best=max(closes, key=lambda c: c["pnl"], default=None),
        worst=min(closes, key=lambda c: c["pnl"], default=None),
    )
    if by_day:
        days = OrderedDict()
        for c in sorted(closes, key=lambda c: c["ts"]):
            d = ts_tr(c["ts"]).strftime("%d.%m")
            days[d] = days.get(d, 0.0) + c["pnl"]
        st["daily"] = list(days.items())
    return st


def day_range(now):
    s = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return s.timestamp(), (s + timedelta(days=1)).timestamp(), s.strftime("%d.%m.%Y")


def week_range(now):
    s = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    e = s + timedelta(days=7)
    return s.timestamp(), e.timestamp(), f"{s.strftime('%d.%m')} – {(e - timedelta(days=1)).strftime('%d.%m.%Y')}"


def month_range(now):
    s = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    e = (s + timedelta(days=32)).replace(day=1)
    return s.timestamp(), e.timestamp(), s.strftime("%m.%Y")
