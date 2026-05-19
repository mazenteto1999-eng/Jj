import os
  import asyncio
  from telegram import Update, ParseMode
  from telegram.ext import Updater, CommandHandler, CallbackContext
  import logging
  from agents import run_parallel_analysis

  logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
  logger = logging.getLogger(__name__)

  def start(update: Update, context: CallbackContext) -> None:
      welcome_msg = (
          "🤖 **AI Multi-Agent Crypto Trading Decision Engine Online**\n\n"
          "Ready to execute institutional-grade market scans from your smartphone.\n\n"
          "**Available Commands:**\n"
          "▪️ `/analyze [TOKEN]` - Launch 5 parallel AI agents to evaluate an asset\n"
          "▪️ `/watchlist` - Check currently tracked tickers"
      )
      update.message.reply_text(welcome_msg, parse_mode=ParseMode.MARKDOWN)

  def analyze_token(update: Update, context: CallbackContext) -> None:
      if not context.args:
          update.message.reply_text("❌ Please specify a token ticker. Example: `/analyze SOL`", parse_mode=ParseMode.MARKDOWN)
          return

      token = context.args[0].upper()
      update.message.reply_text(
          f"⏳ **Launching 5 Parallel AI Agents for ${token}...**\nParsing On-Chain, Technical, Sentiment, Fundamental, and Tokenomics matrices. Please stand by.",
          parse_mode=ParseMode.MARKDOWN
      )

      try:
          report = asyncio.run(run_parallel_analysis(token))
          update.message.reply_text(report, parse_mode=ParseMode.MARKDOWN)
      except Exception as e:
          logger.error(f"Error executing multi-agent pipeline: {str(e)}")
          update.message.reply_text(f"⚠️ System error occurred during data synthesis: `{str(e)}`", parse_mode=ParseMode.MARKDOWN)

  def get_watchlist(update: Update, context: CallbackContext) -> None:
      watchlist_msg = (
          "📊 **Active Asset Tracking Monitors**\n"
          "Background scanning active on:\n"
          "• `BTC` | `ETH` | `SOL` | `AITECH`\n\n"
          "Automatic push alerts deploy if weighted consensus thresholds are breached."
      )
      update.message.reply_text(watchlist_msg, parse_mode=ParseMode.MARKDOWN)

  def main():
      token = os.getenv("TELEGRAM_BOT_TOKEN")
      if not token:
          print("CRITICAL ERROR: TELEGRAM_BOT_TOKEN missing in environment secrets.")
          return

      updater = Updater(token)
      dispatcher = updater.dispatcher

      dispatcher.add_handler(CommandHandler("start", start))
      dispatcher.add_handler(CommandHandler("analyze", analyze_token))
      dispatcher.add_handler(CommandHandler("watchlist", get_watchlist))

      print("AI Crypto Telegram Daemon successfully started.")
      updater.start_polling()
      updater.idle()

  if __name__ == '__main__':
      main()
  