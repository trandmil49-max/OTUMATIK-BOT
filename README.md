# COLD BOT — BingX otomatik day-trade botu

Veri: Binance Futures (smart money / funding / long-short / OI) · İşlem: BingX Futures · Bildirim: Telegram

## Kurulum (Railway)
1. Zipi GitHub'a yükle, Railway'de "Deploy from GitHub repo" ile bağla.
2. **Settings → Region: Europe West veya Southeast Asia** seç (ABD bölgesi Binance/BingX'e erişemez).
3. **Volume** ekle, mount path `/data` ve değişken `DATA_DIR=/data` (yeniden deploy'da işlem geçmişi/rapor kaybolmasın).
4. Variables: `.env.example` içindeki değerleri gir.
5. İlk hafta **TRADING_MODE=demo** (BingX VST sahte para hesabı, bot 12$'lık hesabı simüle eder). Memnun kalırsan `live` yap.
   `paper` modu borsaya hiç bağlanmadan bot içinde simüle eder (API anahtarı gerekmez).

## BingX API anahtarı (live için)
Sadece **Futures işlem** izni ver, **Withdraw/çekim iznini KAPALI** bırak. Mümkünse Railway IP'sine kısıtla.
Hesapta Perpetual Futures cüzdanında USDT olmalı. Pozisyon modu (Hedge / One-way) otomatik algılanır.

## Davranış (v3 — yer odaklı)
- 7/24 tarama; her 30 sn'de en hareketli ~40 parite 15dk + 1sa + 4sa analiz edilir.
- **Giriş türleri:** `bounce` (güçlü destekten LONG / dirençten SHORT, reddedilme mumu şart), `retest` (kırılan seviyeye geri test),
  `pullback` (trendde EMA21 geri çekilişi), `double_top/bottom` (boyun çizgisi kırılımı, ters yön).
- **Yasaklar:** destek dibinde SHORT, direnç dibinde LONG yok. Hareketin zirvesinde/dibinde kovalama yok (geri çekilmişse serbest).
  Hedefe giden yolda güçlü seviye varsa işlem yok. BTC aleyhteyken işlem yok. Funding aşırı/kalabalıksa işlem yok. Puan < 90 ise işlem yok. TP hedefi bir sonraki seviyenin hemen önünde (TP/SL ≥ 1.1).
- **Kâr koruma (R = stop mesafesi):** +1R'den önce stop oynamaz; +1R'de stop girişin hemen üstüne (tek mesaj), +1.5R'de kârın yarısı kilitlenir.
  Zirvedeki kâr belli oranda erirse piyasadan çıkar. Kârdayken yeni kapanan 15dk mum ters dönüş gösterirse (güçlü/yutan ters mum,
  EMA9 kırılımı + momentum zayıflaması...) TP beklemeden kârda çıkar.
- SL borsada durur; TP tek hedef. Kaldıraç volatiliteye göre 1x-10x, SL'de bakiyenin ~%4'ü kaybedilecek şekilde.
- Küçük hesap (<100$): max 2 açık, günde max 6 işlem (büyüyünce 10).
- **Devre kesici:** son 10 işlemin 8'i zararsa ya da bakiye zirveden %20 düşerse bot 12 saat yeni işlem açmaz ve Telegram'a yazar. Günlük kayıp limiti, üst üste 2 SL'de mola, aynı yönde 6 saatte 2 SL'de o yön 6 saat kapalı.
- Raporlar: her gün 23:00 (TR), pazar haftalık, ayın son günü aylık.

## Backtest (geçmiş veriyle test)
Railway Variables'a `RUN_BACKTEST=1` ekle ve deploy et: bot normal çalışırken arka planda son ~15-45 günün Binance verisiyle
stratejiyi dener ve sonucu Telegram'a yazar. Tek seferde 11 varyantı karşılaştırır (erken çıkış açık/kapalı, tetikleyici bazlı,
puan eşikleri, yön bazlı) ve ilk %60 / son %40 dönem istikrarını gösterir. Canlı ayarlara dokunmaz.
Bitince değişkeni sil. `BACKTEST_SYMBOLS` (varsayılan 20) ve `BACKTEST_PAGES` (1 sayfa = ~15 gün, varsayılan 3) ile ayarlanır.

## Test
`pip install -r requirements.txt pytest && python -m pytest tests`
