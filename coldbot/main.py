import asyncio
import logging
import sys

import aiohttp

from . import config as C
from . import backtest
from .bot import Bot
from .broker import LiveBroker, PaperBroker
from .exchanges import Binance, BingX
from .notify import Telegram
from .state import Store


async def amain():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        stream=sys.stdout)
    log = logging.getLogger("coldbot")
    if C.LIVE and not (C.BINGX_API_KEY and C.BINGX_API_SECRET):
        log.error("TRADING_MODE=live ama BINGX_API_KEY / BINGX_API_SECRET tanımlı değil.")
        sys.exit(1)
    store = Store()
    async with aiohttp.ClientSession() as session:
        bx = BingX(session, C.BINGX_API_KEY, C.BINGX_API_SECRET,
                   trade_base=C.VST_BASE if C.DEMO else None)
        bn = Binance(session)
        tg = Telegram(session)
        broker = LiveBroker(bx, store) if C.LIVE else PaperBroker(bx, store)
        log.info("COLD BOT başlıyor — mod: %s", broker.tag)
        if C.RUN_BACKTEST:
            asyncio.create_task(backtest.run(session, tg))
        await Bot(bx, bn, broker, store, tg).run()


def main():
    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
