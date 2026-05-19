# Multi-Agent Crypto Trading Decision Engine

  A fully automated, multi-agent cryptocurrency trading decision system powered by 5 parallel AI analyst agents, controlled via Telegram Bot.

  ---

  ## Architecture Overview

  ```
  Telegram Bot (main.py)
         │
         ▼
  Agent Orchestrator (agents.py)
         │
         ├── On-Chain Agent      (weight: 25%)
         ├── Technical Agent     (weight: 25%)
         ├── Sentiment Agent     (weight: 20%)
         ├── Fundamental Agent   (weight: 15%)
         └── Tokenomics Agent    (weight: 15%)
         │
         ▼
  Data Pipelines (utils.py)
    ├── Market Data (CCXT / Price Feed)
    └── Web Research (Tavily API)
  ```

  ---

  ## Files

  | File | Purpose |
  |------|---------|
  | `main.py` | Telegram Bot entry point & command handlers |
  | `agents.py` | 5 parallel async AI analyst agents + report generator |
  | `utils.py` | Market data & web research data pipelines |
  | `requirements.txt` | Python dependencies |

  ---

  ## Agent Breakdown

  ### 1. On-Chain Agent (25%)
  Monitors whale wallet movements, exchange reserve outflows, and on-chain accumulation patterns.

  ### 2. Technical Agent (25%)
  Analyzes EMA structure, support/resistance levels, and price action patterns.

  ### 3. Sentiment Agent (20%)
  Tracks social media volume anomalies across X (Twitter), Reddit, and news feeds.

  ### 4. Fundamental Agent (15%)
  Evaluates ecosystem health, developer activity, and protocol metrics.

  ### 5. Tokenomics Agent (15%)
  Reviews token unlock schedules, supply absorption, and emission schedules.

  ---

  ## Signal Thresholds

  | Weighted Score | Signal |
  |----------------|--------|
  | ≥ 75 | STRONG BUY |
  | ≥ 65 | BUY / ACCUMULATE |
  | ≥ 45 | HOLD / NEUTRAL |
  | < 45 | LIQUIDATE / SELL |

  ---

  ## Setup & Deployment

  ### 1. Environment Secrets
  Set the following in your hosting environment (Railway / Replit Secrets):

  ```
  TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
  ```

  ### 2. Create a Telegram Bot
  1. Open Telegram and search for `@BotFather`
  2. Send `/newbot` and follow the prompts
  3. Copy the token provided and set it as `TELEGRAM_BOT_TOKEN`

  ### 3. Install Dependencies
  ```bash
  pip install -r requirements.txt
  ```

  ### 4. Run
  ```bash
  python main.py
  ```

  ---

  ## Telegram Commands

  | Command | Description |
  |---------|-------------|
  | `/start` | Display welcome message and available commands |
  | `/analyze [TOKEN]` | Run full 5-agent analysis on any token (e.g. `/analyze BTC`) |
  | `/watchlist` | View currently monitored assets |

  ---

  ## Risk Parameters (per signal)

  - **Entry Zone:** Current price × 0.97 to current price
  - **Take Profit 1:** Current price × 1.15
  - **Take Profit 2:** Current price × 1.35
  - **Stop Loss:** Current price × 0.91
  - **Recommended Position Size:** 3.5% of portfolio

  ---

  ## Supported Tokens
  Default watchlist: `BTC`, `ETH`, `SOL`, `AITECH`

  Any ticker can be analyzed on-demand via `/analyze [TOKEN]`.

  ---

  ## Hosting on Railway
  1. Push this repo to GitHub (already done).
  2. Create a new Railway project and connect your GitHub repo.
  3. Set `TELEGRAM_BOT_TOKEN` in Railway environment variables.
  4. Set the start command to: `python main.py`
  5. Deploy — Railway keeps it running 24/7.
  