import asyncio
import signal

from app.config import get_settings
from app.db.session import dispose_engine
from app.extraction.browser_pool import close_browser_pool
from app.extraction.http_client import close_http_client
from app.logging_config import configure_logging, get_logger
from app.scheduler.engine import PersistentScheduler


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    logger = get_logger(__name__)

    scheduler = PersistentScheduler()
    loop = asyncio.get_running_loop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, scheduler.request_stop)
        except NotImplementedError:
            # Windows event loop fallback
            signal.signal(sig, lambda *_: scheduler.request_stop())

    try:
        await scheduler.run_forever()
    finally:
        logger.info("scheduler_worker_cleanup")
        await close_browser_pool()
        await close_http_client()
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
