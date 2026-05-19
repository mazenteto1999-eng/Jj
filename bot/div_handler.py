"""
Telegram command handlers for the 15m RSI Divergence Monitor.
Commands:
  /div15       — toggle monitor on / off
  /divstatus   — show active signals + last RSI values
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import CommandHandler, ContextTypes

from config.settings import ALLOWED_USER_IDS

logger = logging.getLogger(__name__)


def _allowed(update: Update) -> bool:
    if not ALLOWED_USER_IDS:
        return True
    uid = update.effective_user.id if update.effective_user else None
    return uid in ALLOWED_USER_IDS


def _fmt(v: float) -> str:
    if v >= 1000:  return f"{v:,.2f}"
    if v >= 1:     return f"{v:.4f}"
    return f"{v:.6f}"


def _elapsed(dt: datetime) -> str:
    diff = datetime.now(tz=timezone.utc) - dt
    m = int(diff.total_seconds() // 60)
    if m < 60:
        return f"{m}د"
    return f"{m // 60}س {m % 60}د"


async def cmd_div15(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """/div15 — start or stop the 15m RSI divergence monitor."""
    if not _allowed(update):
        await update.message.reply_text("⛔ غير مصرح.")
        return

    monitor = ctx.bot_data.get("div_monitor")
    if not monitor:
        await update.message.reply_text("❌ المراقب غير مُهيأ — تواصل مع المشرف.")
        return

    if monitor.is_running:
        await monitor.stop()
        await update.message.reply_text(
            "⏹️ *تم إيقاف مراقبة الدايفرجنس*\n"
            f"📋 إشارات نشطة محذوفة: `{monitor.signal_count()}`",
            parse_mode=ParseMode.MARKDOWN,
        )
    else:
        await monitor.start()
        await update.message.reply_text(
            "✅ *تم تشغيل مراقبة الدايفرجنس*\n"
            "─────────────────────────\n"
            "📐 الفريم:  ١٥ دقيقة\n"
            "🔍 عملات:  ٢٠٠ (أعلى حجماً)\n"
            "🎯 دخول:   دايفرجنس RSI صاعد\n"
            "🚪 خروج:   RSI ≥ 75\n"
            "⛔ ستوب:   لا يوجد\n"
            "─────────────────────────\n"
            "_سيصلك تنبيه فور اكتشاف أي إشارة_",
            parse_mode=ParseMode.MARKDOWN,
        )


async def cmd_divstatus(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """/divstatus — show monitor status and all active divergence signals."""
    if not _allowed(update):
        await update.message.reply_text("⛔ غير مصرح.")
        return

    monitor = ctx.bot_data.get("div_monitor")
    if not monitor:
        await update.message.reply_text("❌ المراقب غير مُهيأ.")
        return

    status = "🟢 يعمل" if monitor.is_running else "🔴 متوقف"
    signals = monitor.get_signals()

    lines = [
        "📊 *حالة مراقبة الدايفرجنس*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"  الحالة:       {status}",
        f"  إشارات نشطة:  *{len(signals)}*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
    ]

    if not signals:
        lines.append("_لا توجد إشارات نشطة حالياً_")
    else:
        lines.append("")
        medals = ["🥇","🥈","🥉"] + ["🔹"] * 50
        for i, (sym, sig) in enumerate(signals.items()):
            token    = sym.replace("USDT", "")
            rsi_now  = monitor.get_rsi(sym)
            elapsed  = _elapsed(sig["entry_time"])
            entry    = sig["entry_price"]
            rsi_lo1  = sig["rsi_lo1"]
            rsi_lo2  = sig["rsi_lo2"]
            tv       = f"https://www.tradingview.com/chart/?symbol=MEXC:{sym}"

            lines.append(
                f"{medals[i]} *{token}*\n"
                f"     💰 دخول: `${_fmt(entry)}`  ·  منذ *{elapsed}*\n"
                f"     📊 RSI div: `{rsi_lo1:.0f}→{rsi_lo2:.0f}`  ·  الآن `{rsi_now:.1f}`\n"
                f"     [📈 TradingView]({tv})"
            )
            if i < len(signals) - 1:
                lines.append("")

    lines += [
        "",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "_/div15 لتشغيل أو إيقاف المراقبة_",
    ]

    await update.message.reply_text(
        "\n".join(lines),
        parse_mode=ParseMode.MARKDOWN,
        disable_web_page_preview=True,
    )


def register_div_handlers(app) -> None:
    app.add_handler(CommandHandler("div15",     cmd_div15))
    app.add_handler(CommandHandler("divstatus", cmd_divstatus))
