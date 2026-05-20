"""
Interactive menu for Grid Bot — /menu command with inline keyboards.
Includes 15m RSI Divergence Monitor controls.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import (
    CommandHandler,
    CallbackQueryHandler,
    ConversationHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from config.settings import ALLOWED_USER_IDS

logger = logging.getLogger(__name__)

(
    AWAIT_GRID_PAIR,
    AWAIT_GRID_AMOUNT,
    AWAIT_GRID_COUNT,
    AWAIT_GRID_UPPER_PCT,
    AWAIT_GRID_LOWER_PCT,
    AWAIT_ADJUST_INV,
) = range(6)


def _authorized(update: Update) -> bool:
    if not ALLOWED_USER_IDS:
        return True
    uid = update.effective_user.id if update.effective_user else None
    return uid in ALLOWED_USER_IDS


async def _deny(update: Update) -> None:
    if update.message:
        await update.message.reply_text("⛔ غير مصرح لك باستخدام هذا البوت.")
    elif update.callback_query:
        await update.callback_query.answer("⛔ غير مصرح.", show_alert=True)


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


def _main_menu_text(ctx=None) -> str:
    engine  = ctx.bot_data.get("engine") if ctx and hasattr(ctx, "bot_data") else None
    symbols = engine.active_symbols() if engine else []
    active  = len(symbols)
    if active:
        status_line = f"🟢 *{active}* شبكة نشطة"
        grids_text  = "\n".join(f"  ▸ `{s}`" for s in symbols)
    else:
        status_line = "⚪ لا توجد شبكات نشطة"
        grids_text  = "  _ابدأ شبكة جديدة من القائمة أدناه_"
    return (
        "┌─────────────────────────┐\n"
        "│  🤖  *AI Grid Bot*      │\n"
        "│  📍  *MEXC Spot*        │\n"
        "└─────────────────────────┘\n\n"
        f"📡 *الحالة:* {status_line}\n"
        f"{grids_text}\n\n"
        "─────────────────────────"
    )


def _kb_main(ctx=None) -> InlineKeyboardMarkup:
    monitor = ctx.bot_data.get("div_monitor") if ctx and hasattr(ctx, "bot_data") else None
    div_status = "🟢 دايفرجنس نشط" if (monitor and monitor.is_running) else "📡 مراقبة الدايفرجنس"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🚀 شبكة جديدة",    callback_data="menu:grid"),
         InlineKeyboardButton("📊 إدارة الشبكات", callback_data="menu:manage")],
        [InlineKeyboardButton("💼 المحافظ الذكية", callback_data="portfolio:home")],
        [InlineKeyboardButton(div_status,           callback_data="menu:div")],
    ])


def _kb_back() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🔙 رجوع", callback_data="menu:back")
    ]])


def _kb_div(monitor) -> InlineKeyboardMarkup:
    """Divergence monitor submenu keyboard."""
    if monitor and monitor.is_running:
        toggle_btn = InlineKeyboardButton("🔴 إيقاف المراقبة",  callback_data="menu:div_stop")
    else:
        toggle_btn = InlineKeyboardButton("🟢 تشغيل المراقبة",  callback_data="menu:div_start")

    signals = monitor.signal_count() if monitor else 0
    sig_label = f"📋 الإشارات النشطة ({signals})" if signals > 0 else "📋 الإشارات النشطة"

    return InlineKeyboardMarkup([
        [toggle_btn],
        [InlineKeyboardButton(sig_label, callback_data="menu:div_signals")],
        [InlineKeyboardButton("🔙 القائمة الرئيسية", callback_data="menu:back")],
    ])


def _div_home_text(monitor) -> str:
    if not monitor:
        return "❌ المراقب غير مُهيأ"
    status = "🟢 *يعمل الآن*" if monitor.is_running else "🔴 *متوقف*"
    sigs   = monitor.signal_count()
    return (
        "📡 *مراقبة دايفرجنس RSI — ١٥ دقيقة*\n"
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
        f"  الحالة:         {status}\n"
        f"  عملات مراقبة:  *٢٠٠*\n"
        f"  الفريم:         *١٥ دقيقة*\n"
        f"  إشارات نشطة:   *{sigs}*\n"
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
        "🎯 *الدخول:*  دايفرجنس RSI صاعد\n"
        "🚪 *الخروج:*  RSI ≥ 75 (تشبع شرائي)\n"
        "⛔ *ستوب:*    لا يوجد"
    )


async def _edit(query, text: str, kb: InlineKeyboardMarkup) -> None:
    await query.edit_message_text(
        text, reply_markup=kb,
        parse_mode=ParseMode.MARKDOWN,
        disable_web_page_preview=True,
    )


async def cmd_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        return await _deny(update)
    await update.message.reply_text(
        _main_menu_text(ctx),
        reply_markup=_kb_main(ctx),
        parse_mode=ParseMode.MARKDOWN,
    )


async def _cb_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> Optional[int]:
    query  = update.callback_query
    await query.answer()
    action = query.data.split(":")[1]

    # ── Main menu back ────────────────────────────────────────────────────
    if action == "back":
        await _edit(query, _main_menu_text(ctx), _kb_main(ctx))
        return ConversationHandler.END

    # ── Grid setup ────────────────────────────────────────────────────────
    if action == "grid":
        await _edit(query,
            "🚀 *شبكة جديدة*\n\nأرسل اسم العملة (مثال: `BTC` أو `SOLUSDT`):",
            _kb_back(),
        )
        ctx.user_data["grid_step"] = "pair"
        return AWAIT_GRID_PAIR

    if action == "manage":
        engine  = ctx.bot_data.get("engine")
        symbols = engine.active_symbols() if engine else []
        if not symbols:
            await query.answer("لا توجد شبكات نشطة حالياً.", show_alert=True)
            return None
        rows = [[InlineKeyboardButton(f"⚙️ {s}", callback_data=f"detail_{s}")] for s in symbols]
        rows.append([InlineKeyboardButton("🔙 رجوع", callback_data="menu:back")])
        await _edit(query, "📊 *اختر الشبكة للمتابعة والإدارة:*", InlineKeyboardMarkup(rows))
        return None

    # ── Divergence monitor home ───────────────────────────────────────────
    if action == "div":
        monitor = ctx.bot_data.get("div_monitor")
        await _edit(query, _div_home_text(monitor), _kb_div(monitor))
        return None

    if action == "div_start":
        monitor = ctx.bot_data.get("div_monitor")
        if not monitor:
            await query.answer("❌ المراقب غير متاح.", show_alert=True)
            return None
        if monitor.is_running:
            await query.answer("المراقب يعمل بالفعل!", show_alert=False)
        else:
            await monitor.start()
            await query.answer("✅ تم تشغيل المراقبة", show_alert=False)
        await _edit(query, _div_home_text(monitor), _kb_div(monitor))
        return None

    if action == "div_stop":
        monitor = ctx.bot_data.get("div_monitor")
        if not monitor:
            await query.answer("❌ المراقب غير متاح.", show_alert=True)
            return None
        if not monitor.is_running:
            await query.answer("المراقب متوقف بالفعل.", show_alert=False)
        else:
            await monitor.stop()
            await query.answer("⏹️ تم إيقاف المراقبة", show_alert=False)
        await _edit(query, _div_home_text(monitor), _kb_div(monitor))
        return None

    if action == "div_signals":
        monitor = ctx.bot_data.get("div_monitor")
        if not monitor:
            await query.answer("❌ المراقب غير متاح.", show_alert=True)
            return None

        signals = monitor.get_signals()
        if not signals:
            await _edit(query,
                "📋 *الإشارات النشطة*\n"
                "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
                "_لا توجد إشارات دايفرجنس نشطة حالياً_\n\n"
                "_المراقب يتفحص كل 5 دقائق_",
                InlineKeyboardMarkup([[
                    InlineKeyboardButton("🔙 رجوع", callback_data="menu:div")
                ]]),
            )
            return None

        medals = ["🥇","🥈","🥉"] + ["🔹"] * 50
        lines  = [
            "📋 *الإشارات النشطة*",
            "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
            "",
        ]
        for i, (sym, sig) in enumerate(signals.items()):
            token   = sym.replace("USDT","")
            rsi_now = monitor.get_rsi(sym)
            elapsed = _elapsed(sig["entry_time"])
            rlo1    = sig["rsi_lo1"]
            rlo2    = sig["rsi_lo2"]
            entry   = sig["entry_price"]
            tv      = f"https://www.tradingview.com/chart/?symbol=MEXC:{sym}"
            lines.append(
                f"{medals[i]} *{token}*  ·  منذ *{elapsed}*\n"
                f"     💰 دخول: `${_fmt(entry)}`\n"
                f"     📊 RSI div: `{rlo1:.0f}→{rlo2:.0f}`  ·  الآن `{rsi_now:.0f}`\n"
                f"     [📈 TradingView]({tv})"
            )
            if i < len(signals) - 1:
                lines.append("")

        lines += [
            "", "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
            "_خروج تلقائي عند RSI ≥ 75_",
        ]

        await _edit(query, "\n".join(lines),
            InlineKeyboardMarkup([[
                InlineKeyboardButton("🔄 تحديث", callback_data="menu:div_signals"),
                InlineKeyboardButton("🔙 رجوع",  callback_data="menu:div"),
            ]])
        )
        return None

    return None


async def _cb_gridstop(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    symbol = query.data.split(":", 1)[1]
    engine = ctx.bot_data.get("engine")
    if not engine:
        await query.answer("محرك الشبكة غير متاح.", show_alert=True)
        return
    try:
        pnl = await engine.stop(symbol, market_sell=True)
        pnl_str  = f"`{pnl:+.2f} USDT`" if pnl is not None else "غير محدد"
        pnl_icon = "📈" if (pnl or 0) >= 0 else "📉"
        await _edit(query,
            f"🛑 *تم إيقاف الشبكة*\n\n🪙 الزوج: `{symbol}`\n{pnl_icon} الربح / الخسارة: {pnl_str}",
            _kb_main(ctx),
        )
    except Exception as exc:
        await _edit(query, f"❌ خطأ في الإيقاف: `{exc}`", _kb_back())


async def _recv_grid_pair(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _authorized(update):
        return ConversationHandler.END
    raw  = (update.message.text or "").strip().upper()
    pair = raw if "/" in raw else raw.replace("USDT", "/USDT")
    if not pair.endswith("/USDT"):
        pair += "/USDT"
    ctx.user_data["grid_pending_pair"] = pair
    await update.message.reply_text(
        f"💵 *المبلغ — {pair}*\n\nأرسل مبلغ الاستثمار بـ USDT (مثال: `100`):",
        parse_mode=ParseMode.MARKDOWN,
    )
    return AWAIT_GRID_AMOUNT


async def _recv_grid_amount(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _authorized(update):
        return ConversationHandler.END
    try:
        amount = float((update.message.text or "").strip())
        assert amount > 0
    except (ValueError, AssertionError):
        await update.message.reply_text("❌ أدخل رقماً موجباً (مثال: `100`)", parse_mode=ParseMode.MARKDOWN)
        return AWAIT_GRID_AMOUNT
    ctx.user_data["grid_pending_amount"] = amount
    pair = ctx.user_data.get("grid_pending_pair", "")
    await update.message.reply_text(
        f"🔢 *عدد الشبكات — {pair} | {amount:.0f} USDT*\n\n"
        "كم شبكة من كل جانب؟ (1 إلى 10)\nمثال: `3` = 3 شراء + 3 بيع",
        parse_mode=ParseMode.MARKDOWN,
    )
    return AWAIT_GRID_COUNT


async def _recv_grid_count(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _authorized(update):
        return ConversationHandler.END
    try:
        count = int((update.message.text or "").strip())
        assert 1 <= count <= 10
    except (ValueError, AssertionError):
        await update.message.reply_text("❌ أدخل رقماً بين 1 و 10", parse_mode=ParseMode.MARKDOWN)
        return AWAIT_GRID_COUNT
    ctx.user_data["grid_pending_count"] = count
    pair = ctx.user_data.get("grid_pending_pair", "")
    await update.message.reply_text(
        f"📈 *نسبة الخروج العلوي — {pair}*\n\nكم % فوق السعر؟ (0.5–50)\nمثال: `3`",
        parse_mode=ParseMode.MARKDOWN,
    )
    return AWAIT_GRID_UPPER_PCT


async def _recv_grid_upper_pct(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _authorized(update):
        return ConversationHandler.END
    try:
        pct = float((update.message.text or "").strip().replace(",", "."))
        assert 0.5 <= pct <= 50
    except (ValueError, AssertionError):
        await update.message.reply_text("❌ أدخل رقماً بين 0.5 و 50", parse_mode=ParseMode.MARKDOWN)
        return AWAIT_GRID_UPPER_PCT
    ctx.user_data["grid_pending_upper_pct"] = pct
    pair = ctx.user_data.get("grid_pending_pair", "")
    await update.message.reply_text(
        f"📉 *نسبة الخروج السفلي — {pair}*\n\nكم % تحت السعر؟ (0.5–50)\nمثال: `3`",
        parse_mode=ParseMode.MARKDOWN,
    )
    return AWAIT_GRID_LOWER_PCT


async def _recv_grid_lower_pct(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _authorized(update):
        return ConversationHandler.END
    try:
        pct = float((update.message.text or "").strip().replace(",", "."))
        assert 0.5 <= pct <= 50
    except (ValueError, AssertionError):
        await update.message.reply_text("❌ أدخل رقماً بين 0.5 و 50", parse_mode=ParseMode.MARKDOWN)
        return AWAIT_GRID_LOWER_PCT
    ctx.user_data["grid_pending_lower_pct"] = pct
    pair      = ctx.user_data.get("grid_pending_pair", "")
    amount    = ctx.user_data.get("grid_pending_amount", 0)
    count     = ctx.user_data.get("grid_pending_count", 3)
    upper_pct = ctx.user_data.get("grid_pending_upper_pct", pct)
    await update.message.reply_text(f"⏳ جاري تشغيل شبكة `{pair}`...", parse_mode=ParseMode.MARKDOWN)
    engine = ctx.bot_data.get("engine")
    if not engine:
        await update.message.reply_text("❌ محرك الشبكة غير متاح.")
        return ConversationHandler.END
    try:
        await engine.start(symbol=pair, total_investment=amount, risk="medium",
            num_grids=count, upper_pct=upper_pct, lower_pct=pct)
        await update.message.reply_text(
            f"✅ *شبكة مُشغَّلة بنجاح*\n\n"
            f"🪙 `{pair}` | 💵 `{amount:.0f} USDT` | 🔢 `{count}+{count}` أوامر\n"
            f"📈 `+{upper_pct}%` | 📉 `-{pct}%`\n\n"
            "البوت يراقب السوق تلقائياً.",
            reply_markup=_kb_main(ctx), parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ فشل: `{exc}`", parse_mode=ParseMode.MARKDOWN)
    return ConversationHandler.END


def _kb_adjust_inv(symbol: str, current: float, usdt_free: float) -> InlineKeyboardMarkup:
    add10 = round(current * 0.10, 2)
    add25 = round(current * 0.25, 2)
    cut25 = round(current * 0.75, 2)
    cut50 = round(current * 0.50, 2)
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"➕ +10% (+{add10:.0f}$)", callback_data=f"adjinv:{symbol}:set:{current+add10:.2f}"),
         InlineKeyboardButton(f"➕ +25% (+{add25:.0f}$)", callback_data=f"adjinv:{symbol}:set:{current+add25:.2f}")],
        [InlineKeyboardButton(f"➖ -25% (-{add25:.0f}$)", callback_data=f"adjinv:{symbol}:set:{cut25:.2f}"),
         InlineKeyboardButton(f"➖ -50% (-{cut50:.0f}$)", callback_data=f"adjinv:{symbol}:set:{cut50:.2f}")],
        [InlineKeyboardButton(f"💰 رصيد كامل ({usdt_free:.0f}$)", callback_data=f"adjinv:{symbol}:set:{usdt_free:.2f}")],
        [InlineKeyboardButton("✏️ مبلغ مخصص", callback_data=f"adjinv:{symbol}:custom"),
         InlineKeyboardButton("🔙 رجوع",       callback_data=f"detail_{symbol}")],
    ])


async def _show_adjust_inv(query, ctx, symbol: str) -> None:
    engine = ctx.bot_data.get("engine")
    client = ctx.bot_data.get("client")
    state  = engine.get_state(symbol) if engine else None
    if not state:
        await query.answer("الشبكة غير نشطة.", show_alert=True)
        return
    try:
        usdt_free = await client.get_balance("USDT") if client else 0.0
    except Exception:
        usdt_free = 0.0
    await _edit(query,
        f"💰 *تعديل الاستثمار — `{symbol}`*\n\n"
        f"📊 الحالي: `{state.total_investment:.2f} USDT` | 🏦 المتاح: `{usdt_free:.2f} USDT`\n\n"
        "اختر نسبة أو أدخل مبلغاً:",
        _kb_adjust_inv(symbol, state.total_investment, usdt_free),
    )


async def _cb_adjinv(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> Optional[int]:
    query = update.callback_query
    await query.answer()
    parts  = query.data.split(":")
    symbol = parts[1]
    action = parts[2] if len(parts) > 2 else ""
    if action == "show":
        await _show_adjust_inv(query, ctx, symbol)
        return None
    if action == "custom":
        await _edit(query,
            f"✏️ *مبلغ مخصص — `{symbol}`*\n\nأرسل المبلغ الجديد بـ USDT:",
            _kb_back(),
        )
        ctx.user_data["adjinv_symbol"] = symbol
        return AWAIT_ADJUST_INV
    if action == "set" and len(parts) > 3:
        try:
            new_amount = float(parts[3])
        except ValueError:
            await query.answer("قيمة غير صالحة.", show_alert=True)
            return None
        engine = ctx.bot_data.get("engine")
        if not engine:
            await query.answer("محرك الشبكة غير متاح.", show_alert=True)
            return None
        try:
            await engine.adjust_investment(symbol, new_amount)
            await _edit(query,
                f"✅ *تم تعديل الاستثمار*\n\n🪙 `{symbol}` | 💵 `{new_amount:.2f} USDT`",
                _kb_main(ctx),
            )
        except Exception as exc:
            await _edit(query, f"❌ خطأ: `{exc}`", _kb_back())
    return None


async def _recv_adjust_inv(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _authorized(update):
        return ConversationHandler.END
    symbol = ctx.user_data.get("adjinv_symbol", "")
    try:
        new_amount = float((update.message.text or "").strip())
        assert new_amount > 0
    except (ValueError, AssertionError):
        await update.message.reply_text("❌ أدخل رقماً موجباً.", parse_mode=ParseMode.MARKDOWN)
        return AWAIT_ADJUST_INV
    engine = ctx.bot_data.get("engine")
    if not engine:
        await update.message.reply_text("❌ محرك الشبكة غير متاح.")
        return ConversationHandler.END
    try:
        await engine.adjust_investment(symbol, new_amount)
        await update.message.reply_text(
            f"✅ *تم تعديل الاستثمار*\n\n🪙 `{symbol}` | 💵 `{new_amount:.2f} USDT`",
            reply_markup=_kb_main(ctx), parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ خطأ: `{exc}`", parse_mode=ParseMode.MARKDOWN)
    return ConversationHandler.END


async def _cb_detail(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    symbol = query.data.replace("detail_", "", 1)
    engine = ctx.bot_data.get("engine")
    state  = engine.get_state(symbol) if engine else None
    if not state:
        await query.message.reply_text("❌ الشبكة غير نشطة.", parse_mode="Markdown")
        return
    pnl_icon = "📈" if (state.realized_pnl or 0) >= 0 else "📉"
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("💰 تعديل الاستثمار", callback_data=f"adjinv:{symbol}:show")],
        [InlineKeyboardButton(f"🛑 إيقاف {symbol}", callback_data=f"gridstop:{symbol}")],
        [InlineKeyboardButton("🔙 رجوع",            callback_data="menu:manage")],
    ])
    await _edit(query,
        f"⚙️ *تفاصيل الشبكة — `{symbol}`*\n\n"
        f"💵 الاستثمار: `{state.total_investment:.2f} USDT`\n"
        f"{pnl_icon} الربح: `{state.realized_pnl:+.4f} USDT`\n"
        f"📊 الصفقات: `{getattr(state, 'sell_count', 0)}` | 💲 متوسط شراء: `{getattr(state, 'avg_buy_price', 0.0):.6f}`",
        kb,
    )


def build_menu_handlers() -> list:
    conv = ConversationHandler(
        entry_points=[
            CommandHandler("menu", cmd_menu),
            CallbackQueryHandler(_cb_menu, pattern=r"^menu:"),
        ],
        states={
            AWAIT_GRID_PAIR:      [MessageHandler(filters.TEXT & ~filters.COMMAND, _recv_grid_pair)],
            AWAIT_GRID_AMOUNT:    [MessageHandler(filters.TEXT & ~filters.COMMAND, _recv_grid_amount)],
            AWAIT_GRID_COUNT:     [MessageHandler(filters.TEXT & ~filters.COMMAND, _recv_grid_count)],
            AWAIT_GRID_UPPER_PCT: [MessageHandler(filters.TEXT & ~filters.COMMAND, _recv_grid_upper_pct)],
            AWAIT_GRID_LOWER_PCT: [MessageHandler(filters.TEXT & ~filters.COMMAND, _recv_grid_lower_pct)],
            AWAIT_ADJUST_INV:     [MessageHandler(filters.TEXT & ~filters.COMMAND, _recv_adjust_inv)],
        },
        fallbacks=[CommandHandler("menu", cmd_menu)],
        per_message=False,
    )
    return [
        conv,
        CallbackQueryHandler(_cb_gridstop, pattern=r"^gridstop:"),
        CallbackQueryHandler(_cb_adjinv,   pattern=r"^adjinv:"),
        CallbackQueryHandler(_cb_detail,   pattern=r"^detail_"),
    ]


def register_menu_handlers(app) -> None:
    for handler in build_menu_handlers():
        app.add_handler(handler)
