"""
Entry point. Validates env, initialises DB + MEXC client, wires the
GridEngine to the Telegram bot, then starts long-polling.

Portfolio management is embedded in the same bot via portfolio_bridge.
15m RSI Divergence Monitor is wired in via DivergenceMonitor.
"""
import logging

from config.settings import LOG_LEVEL, validate_env
from core.mexc_client import MexcClient
from core.grid_engine import GridEngine, set_notifiers as grid_set_notifiers
from bot.telegram_bot import (
    build_application,
    send_notification,
    notify_buy_filled,
    notify_sell_filled,
    notify_grid_rebuild,
    notify_grid_expansion,
    notify_error,
    notify_balance_drift,
)
from bot.divergence_monitor import init_monitor
from utils.db_manager import (
    init_db, close_db,
    get_all_active_grids,
)

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


async def _upgrade_existing_grids(engine: GridEngine) -> None:
    symbols = engine.active_symbols()
    if not symbols:
        return
    logger.info("Upgrading %d grid(s)...", len(symbols))
    ok, failed = [], []
    for sym in symbols:
        try:
            await engine.upgrade_grid(sym)
            ok.append(sym)
        except Exception as exc:
            logger.error("upgrade_grid %s failed: %s", sym, exc)
            failed.append(sym)
    logger.info("Upgrade complete — ok=%s failed=%s", ok, failed)


async def _on_startup(application) -> None:
    logger.info("Bot starting up...")

    await init_db()

    client = application.bot_data["client"]
    await client.load_markets()

    engine: GridEngine = application.bot_data["engine"]
    active = await get_all_active_grids()
    recovered, upgraded, failed = 0, 0, 0

    if active:
        logger.info("Recovering %d active grid(s) from DB...", len(active))
        for row in active:
            symbol = row["symbol"]
            try:
                state = await engine.start(
                    symbol=symbol,
                    total_investment=float(row["total_investment"]),
                    risk=row["risk_level"],
                    num_grids=int(row["grid_count"]) // 2,
                    upper_pct=float(row.get("upper_pct") or 3.0),
                    lower_pct=float(row.get("lower_pct") or 3.0),
                    skip_orders=True,
                )
                db_avg = float(row.get("avg_buy_price") or 0.0)
                if db_avg > 0:
                    state.avg_buy_price = db_avg
                state.held_qty     = float(row.get("held_qty")     or 0.0)
                state.realized_pnl = float(row.get("realized_pnl") or 0.0)
                state.sell_count   = int(row.get("sell_count")     or 0)
                logger.info(
                    "Restored P&L for %s: avg_buy=%.4f held=%.6f realized=%.4f sells=%d",
                    symbol, state.avg_buy_price, state.held_qty,
                    state.realized_pnl, state.sell_count,
                )
                recovered += 1
            except Exception as exc:
                logger.error("Failed to recover grid %s: %s", symbol, exc)
                failed += 1
                continue
        await _upgrade_existing_grids(engine)
        upgraded = recovered

    # ── Wire 15m RSI Divergence Monitor ───────────────────────────────────
    monitor = application.bot_data.get("div_monitor")
    if monitor is None:
        async def _div_notify(text: str) -> None:
            await send_notification(text, application=application)

        monitor = init_monitor(_div_notify)
        application.bot_data["div_monitor"] = monitor
        logger.info("DivergenceMonitor initialised (not started — use /div15)")

    status = "🟢 جاهز" if not failed else f"⚠️ جاهز مع `{failed}` خطأ"
    await send_notification(
        f"🤖 *AI Grid Bot — تم التشغيل*\n"
        f"─────────────────────────\n"
        f"✅ مستردة:  `{recovered}`\n"
        f"🔄 مُرقاة:  `{upgraded}`\n"
        f"❌ فشلت:   `{failed}`\n"
        f"─────────────────────────\n"
        f"📡 الحالة: {status}\n"
        f"اكتب /menu للقائمة · /div15 للدايفرجنس\n",
        application=application,
    )
    logger.info("Startup complete. Grids=%d", recovered)


async def _on_shutdown(application) -> None:
    logger.info("Shutting down...")
    engine: GridEngine = application.bot_data["engine"]
    client: MexcClient = application.bot_data["client"]

    # Stop divergence monitor if running
    monitor = application.bot_data.get("div_monitor")
    if monitor and monitor.is_running:
        await monitor.stop()
        logger.info("DivergenceMonitor stopped on shutdown")

    for symbol in list(engine.active_symbols()):
        try:
            await engine.stop(symbol, market_sell=False)
        except Exception as exc:
            logger.error("Error stopping grid %s: %s", symbol, exc)

    await client.close()
    await close_db()
    logger.info("Shutdown complete.")


def main() -> None:
    validate_env()

    client = MexcClient()
    _notify_ref: dict = {}

    async def notify(text: str) -> None:
        app = _notify_ref.get("app")
        await send_notification(text, application=app)

    engine = GridEngine(client=client, notify=notify)

    app = build_application(engine, client)
    _notify_ref["app"] = app

    grid_set_notifiers(
        buy_filled     = notify_buy_filled,
        sell_filled    = notify_sell_filled,
        grid_rebuild   = notify_grid_rebuild,
        grid_expansion = notify_grid_expansion,
        error          = notify_error,
        balance_drift  = notify_balance_drift,
    )

    app.bot_data["client"] = client
    app.bot_data["engine"] = engine

    app.post_init     = _on_startup
    app.post_shutdown = _on_shutdown

    logger.info("Starting Telegram long-polling...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
