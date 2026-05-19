import random

  def fetch_market_data(token):
      """Simulating live CCXT order book data pipeline"""
      prices = {"BTC": 92450.0, "ETH": 3420.0, "SOL": 162.5, "AITECH": 0.18}
      base_price = prices.get(token, random.uniform(1.0, 250.0))
      return {
          "price": base_price,
          "volume_24h": random.uniform(1000000, 50000000),
          "trend_30d": "Bullish structure"
      }

  def fetch_web_research(token):
      """Simulating Tavily API financial web search scrapers"""
      return {
          "recent_mentions_count": random.randint(500, 10000),
          "dominant_news_sentiment": "Positive"
      }
  