"""Tüm ayarlar ortam değişkenlerinden (Railway Variables) okunur."""
import os


def _s(k, d=""):
    return os.getenv(k, d).strip()


def _f(k, d):
    try:
        return float(os.getenv(k, d))
    except (TypeError, ValueError):
        return float(d)


def _i(k, d):
    return int(_f(k, d))


# --- Mod ---------------------------------------------------------------
TRADING_MODE = _s("TRADING_MODE", "paper").lower()  # paper | demo | live
DEMO = TRADING_MODE == "demo"                       # BingX VST (sahte para) hesabı
LIVE = TRADING_MODE in ("live", "demo")             # borsaya gerçekten emir gönderen modlar
VST_BASE = "https://open-api-vst.bingx.com"

# --- Anahtarlar --------------------------------------------------------
BINGX_API_KEY = _s("BINGX_API_KEY")
BINGX_API_SECRET = _s("BINGX_API_SECRET")
TG_TOKEN = _s("TELEGRAM_BOT_TOKEN")
TG_CHAT = _s("TELEGRAM_CHAT_ID")

# --- Sermaye / risk ----------------------------------------------------
PAPER_START = _f("PAPER_START_BALANCE", 12)
RISK_PCT = _f("RISK_PER_TRADE_PCT", 4.0)      # SL'de bakiyenin % kaçı kaybedilir
DAILY_LOSS_LIMIT_PCT = _f("DAILY_LOSS_LIMIT_PCT", 12)
MAX_CONSEC_LOSSES = _i("MAX_CONSEC_LOSSES", 2)
PAUSE_MIN = _i("PAUSE_MINUTES", 120)
DIR_WINDOW_H = _f("DIR_WINDOW_H", 6)      # aynı yönde art arda 2 stop penceresi
DIR_BLOCK_H = _f("DIR_BLOCK_H", 6)        # o yön bu kadar saat kapalı
MAX_DAILY_SMALL = _i("MAX_DAILY_TRADES_SMALL", 6)    # küçük hesapta günlük işlem üst sınırı
MAX_DAILY_BIG = _i("MAX_DAILY_TRADES_BIG", 10)
CIRCUIT_N = _i("CIRCUIT_N", 10)                      # devre kesici: son N işlemin
CIRCUIT_LOSSES = _i("CIRCUIT_LOSSES", 8)             # ... en az bu kadarı zararsa uzun mola
CIRCUIT_PAUSE_H = _f("CIRCUIT_PAUSE_H", 12)
MAX_DD_PCT = _f("MAX_DRAWDOWN_PCT", 20)              # zirve bakiyeden bu kadar düşerse uzun mola
SYMBOL_COOLDOWN_MIN = _i("SYMBOL_COOLDOWN_MIN", 180)
SMALL_ACCOUNT_LIMIT = _f("SMALL_ACCOUNT_LIMIT", 100)  # bu bakiyenin altında az işlem

# --- Strateji ----------------------------------------------------------
MIN_SCORE = _f("MIN_SCORE", 90)
NO_DERIV_EXTRA = 5.0          # türev verisi yoksa eşik bu kadar yükselir
TARGET_RR = _f("TARGET_RR", 1.4)   # hedef daha yakın -> TP olasılığı yüksek
MIN_RR = _f("MIN_RR", 1.1)          # TP/SL oranı bunun altındaysa işlem yok
MAX_SL_PCT = _f("MAX_SL_PCT", 2.5)   # %
MIN_TP_PCT = _f("MIN_TP_PCT", 0.6)   # % (komisyonu yemesin)
FEE_RATE = 0.0005                    # taker, tek yön
SCAN_INTERVAL = _f("SCAN_INTERVAL_SEC", 30)
TOP_N = _i("TOP_CANDIDATES", 40)
MIN_QUOTE_VOL = _f("MIN_QUOTE_VOL_USD", 30_000_000)
MIN_QUOTE_VOL_NONCRYPTO = _f("MIN_QUOTE_VOL_NONCRYPTO_USD", 2_000_000)

# --- Kâr koruma (pozisyon yönetimi) ------------------------------------
BE_R = _f("BE_R", 1.0)                    # +1R kârdan sonra stop girişe
BE_TRIGGER = _f("BE_TRIGGER", 0.5)        # (eski, kullanılmıyor)
BE_BUFFER_PCT = _f("BE_BUFFER_PCT", 0.15)  # giriş üstü tampon (%) komisyonu karşılar
LOCK_TRIGGER = _f("LOCK_TRIGGER", 0.75)   # %75'te kâr kilitleme/iz sürme
LOCK_FRAC = _f("LOCK_FRAC", 0.5)          # zirve kârın yarısını kilitle
REVERSAL_PEAK = _f("REVERSAL_PEAK", 0.4)  # zirve en az %40 gitmişse
REVERSAL_EXIT = _f("REVERSAL_EXIT", 0.1)  # ve %10'a geri düşerse çık

# --- Zamanlama ---------------------------------------------------------
MANAGE_INTERVAL = _f("MANAGE_INTERVAL_SEC", 3)
TZ_NAME = _s("TZ_NAME", "Europe/Istanbul")
REPORT_HOUR = _i("REPORT_HOUR", 23)

RUN_BACKTEST = _s("RUN_BACKTEST", "0") == "1"      # 1 = açılışta geçmiş veriyle test çalıştır, Telegram'a yaz
BACKTEST_SYMBOLS = _i("BACKTEST_SYMBOLS", 20)
BACKTEST_PAGES = _i("BACKTEST_PAGES", 3)           # 1 sayfa = 1500 adet 15dk mum (~15,6 gün)

DATA_DIR = _s("DATA_DIR", "./data")
