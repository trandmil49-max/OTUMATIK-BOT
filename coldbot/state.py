"""Kalıcı durum (state.json) ve işlem günlüğü (events.jsonl)."""
import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config as C

TZ = ZoneInfo(C.TZ_NAME)


def now_tr():
    return datetime.now(TZ)


def ts_tr(ts):
    return datetime.fromtimestamp(ts, TZ)


@dataclass
class Position:
    id: str
    symbol: str          # BingX sembolü, ör. BTC-USDT
    side: str            # LONG | SHORT
    qty: float
    lev: int
    entry: float
    sl: float
    tp: float
    sl_init: float
    margin: float
    open_ts: float
    peak_price: float
    stage: int = 0       # 0 normal, 1 stop girişte, 2 kâr kilitli
    score: int = 0
    sl_id: str = ""
    tp_id: str = ""
    qty_prec: int = 4
    price_prec: int = 4
    last_price: float = 0.0
    last_sl_move: float = 0.0
    confirms: list = field(default_factory=list)
    mode: str = "paper"

    @property
    def dr(self):
        return 1 if self.side == "LONG" else -1

    @property
    def coin(self):
        return self.symbol.replace("-", "")


class Store:
    def __init__(self, path=None):
        self.dir = path or C.DATA_DIR
        os.makedirs(self.dir, exist_ok=True)
        self.state_path = os.path.join(self.dir, "state.json")
        self.events_path = os.path.join(self.dir, "events.jsonl")
        self.s = dict(positions={}, cooldown={}, paper_equity=C.PAPER_START, consec_losses=0,
                      pause_until=0.0, day_key="", day_start_equity=0.0, day_trades=0,
                      day_pnl=0.0, reports={})
        if os.path.exists(self.state_path):
            try:
                with open(self.state_path) as f:
                    self.s.update(json.load(f))
            except (OSError, ValueError):
                pass

    def save(self):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.s, f)
        os.replace(tmp, self.state_path)

    # ---- pozisyonlar ----
    def positions(self):
        return [Position(**d) for d in self.s["positions"].values()]

    def put(self, pos: Position):
        self.s["positions"][pos.id] = asdict(pos)
        self.save()

    def remove(self, pos_id):
        self.s["positions"].pop(pos_id, None)
        self.save()

    # ---- günlük sayaçlar ----
    def roll_day(self, equity):
        key = now_tr().strftime("%Y-%m-%d")
        if self.s["day_key"] != key:
            self.s.update(day_key=key, day_start_equity=equity, day_trades=0, day_pnl=0.0)
            self.save()

    # ---- olay günlüğü ----
    def log_event(self, ev: dict):
        ev["ts"] = time.time()
        with open(self.events_path, "a") as f:
            f.write(json.dumps(ev) + "\n")

    def events(self):
        out = []
        if os.path.exists(self.events_path):
            with open(self.events_path) as f:
                for line in f:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
        return out
