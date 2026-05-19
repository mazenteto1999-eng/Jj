import os
import asyncio
from telegram import Update, ParseMode, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Updater, CommandHandler, CallbackContext,
    CallbackQueryHandler, MessageHandler, Filters, ConversationHandler
)
import logging
from agents import run_parallel_analysis

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

WAITING_CUSTOM_TOKEN = 1

def main_menu_keyboard():
    keyboard = [
        [
            InlineKeyboardButton('📊 تحليل عملة', callback_data='menu_analyze'),
            InlineKeyboardButton('👁 Watchlist', callback_data='menu_watchlist'),
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

def token_selection_keyboard():
    keyboard = [
        [
            InlineKeyboardButton('₿ BTC', callback_data='analyze_BTC'),
            InlineKeyboardButton('Ξ ETH', callback_data='analyze_ETH'),
        ],
        [
            InlineKeyboardButton('◎ SOL', callback_data='analyze_SOL'),
            InlineKeyboardButton('⚡ AITECH', callback_data='analyze_AITECH'),
        ],
        [
            InlineKeyboardButton('✏️ عملة أخرى', callback_data='analyze_custom'),
        ],
        [
            InlineKeyboardButton('🔙 رجوع', callback_data='menu_back'),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)

def back_keyboard():
    keyboard = [[InlineKeyboardButton('🔙 القائمة الرئيسية', callback_data='menu_back')]]
    return InlineKeyboardMarkup(keyboard)

def start(update: Update, context: CallbackContext) -> None:
    welcome_msg = (
        '🤖 *AI Multi-Agent Crypto Trading Engine*\n\n'
        'نظام تحليل مؤسسي يعمل بـ 5 وكلاء ذكاء اصطناعي متوازيين.\n\n'
        'اختر من القائمة:'
    )
    update.message.reply_text(welcome_msg, parse_mode=ParseMode.MARKDOWN, reply_markup=main_menu_keyboard())

def button_handler(update: Update, context: CallbackContext) -> int:
    query = update.callback_query
    query.answer()
    data = query.data

    if data == 'menu_back':
        query.edit_message_text(
            '🤖 *AI Multi-Agent Crypto Trading Engine*\n\nاختر من القائمة:',
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=main_menu_keyboard()
        )
        return ConversationHandler.END

    elif data == 'menu_analyze':
        query.edit_message_text(
            '📊 *اختر العملة للتحليل:*',
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=token_selection_keyboard()
        )
        return ConversationHandler.END

    elif data == 'menu_watchlist':
        watchlist_msg = (
            '👁 *Watchlist النشط:*\n\n'
            '• BTC | ETH | SOL | AITECH\n\n'
            'اضغط على عملة للتحليل الفوري:'
        )
        query.edit_message_text(watchlist_msg, parse_mode=ParseMode.MARKDOWN, reply_markup=token_selection_keyboard())
        return ConversationHandler.END

    elif data.startswith('analyze_') and data != 'analyze_custom':
        token_name = data.replace('analyze_', '')
        query.edit_message_text(
            f'⏳ *جاري تحليل {token_name}...*\nيتم تشغيل 5 وكلاء متوازيين. انتظر لحظة.',
            parse_mode=ParseMode.MARKDOWN
        )
        try:
            report = asyncio.run(run_parallel_analysis(token_name))
            query.message.reply_text(report, parse_mode=ParseMode.MARKDOWN, reply_markup=back_keyboard())
        except Exception as e:
            logger.error(f'Error: {str(e)}')
            query.message.reply_text(f'⚠️ خطأ أثناء التحليل: {str(e)}', parse_mode=ParseMode.MARKDOWN, reply_markup=back_keyboard())
        return ConversationHandler.END

    elif data == 'analyze_custom':
        query.edit_message_text(
            '✏️ *اكتب رمز العملة:*\n\nمثال: DOGE أو ADA أو AVAX',
            parse_mode=ParseMode.MARKDOWN
        )
        return WAITING_CUSTOM_TOKEN

    return ConversationHandler.END

def receive_custom_token(update: Update, context: CallbackContext) -> int:
    token_name = update.message.text.strip().upper()
    update.message.reply_text(
        f'⏳ *جاري تحليل {token_name}...*\nيتم تشغيل 5 وكلاء متوازيين. انتظر لحظة.',
        parse_mode=ParseMode.MARKDOWN
    )
    try:
        report = asyncio.run(run_parallel_analysis(token_name))
        update.message.reply_text(report, parse_mode=ParseMode.MARKDOWN, reply_markup=back_keyboard())
    except Exception as e:
        logger.error(f'Error: {str(e)}')
        update.message.reply_text(f'⚠️ خطأ: {str(e)}', parse_mode=ParseMode.MARKDOWN, reply_markup=back_keyboard())
    return ConversationHandler.END

def main():
    bot_token = os.getenv('TELEGRAM_BOT_TOKEN')
    if not bot_token:
        print('CRITICAL ERROR: TELEGRAM_BOT_TOKEN missing.')
        return

    updater = Updater(bot_token)
    dispatcher = updater.dispatcher

    conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(button_handler, pattern='^analyze_custom$')],
        states={
            WAITING_CUSTOM_TOKEN: [MessageHandler(Filters.text & ~Filters.command, receive_custom_token)],
        },
        fallbacks=[CommandHandler('start', start)],
    )

    dispatcher.add_handler(CommandHandler('start', start))
    dispatcher.add_handler(conv_handler)
    dispatcher.add_handler(CallbackQueryHandler(button_handler))

    print('AI Crypto Bot with Buttons started.')
    updater.start_polling()
    updater.idle()

if __name__ == '__main__':
    main()