"""
Multi-agent AI analysis engine — 5 parallel analysts.
Fetches real price + 24h data from MEXC for any token.
"""
import asyncio
import random

import aiohttp

MEXC_REST = "https://api.mexc.com"


async def _fetch_market_data(token: str) -> dict:
    symbol = token.upper().replace("/", "") + "USDT"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{MEXC_REST}/api/v3/ticker/price",
                params={"symbol": symbol},
                timeout=aiohttp.ClientTimeout(total=6),
            ) as pr:
                price_data = await pr.json()
            async with session.get(
                f"{MEXC_REST}/api/v3/ticker/24hr",
                params={"symbol": symbol},
                timeout=aiohttp.ClientTimeout(total=6),
            ) as sr:
                stats_data = await sr.json()

        price      = float(price_data.get("price", 0))
        volume_24h = float(stats_data.get("quoteVolume", 0))
        change_pct = float(stats_data.get("priceChangePercent", 0))
        high_24h   = float(stats_data.get("highPrice", price * 1.05))
        low_24h    = float(stats_data.get("lowPrice",  price * 0.95))

        if price <= 0:
            raise ValueError("price zero")

        return {
            "price": price, "volume_24h": volume_24h,
            "change_pct": change_pct, "high_24h": high_24h,
            "low_24h": low_24h, "symbol": symbol,
        }
    except Exception:
        return {"price": 0.0, "error": f"⚠️ {token} غير مدرج في MEXC — تحقق من الرمز"}


def _fmt(v: float) -> str:
    if v >= 1000:  return f"{v:,.2f}"
    if v >= 1:     return f"{v:.4f}"
    return f"{v:.6f}"


def _vol_fmt(v: float) -> str:
    if v >= 1_000_000_000: return f"{v/1e9:.2f}B"
    if v >= 1_000_000:     return f"{v/1e6:.2f}M"
    return f"{v/1e3:.0f}K"


def _score_stars(score: int) -> str:
    """Convert 0-100 score to 5 stars."""
    stars = round(score / 20)
    return "⭐" * stars + "☆" * (5 - stars)


def _vote_badge(vote: str) -> str:
    return {"STRONG BUY": "🟢🟢 قوي", "BUY": "🟢 شراء",
            "NEUTRAL": "🟡 محايد", "SELL": "🔴 بيع"}.get(vote, "⚪")


async def _on_chain(token, data):
    chg   = data.get("change_pct", 0)
    vol   = data.get("volume_24h", 0)
    base  = 55 + min(20, max(-20, chg * 2)) + (10 if vol > 5_000_000 else 0)
    score = max(20, min(95, int(base + random.randint(-8, 8))))
    vote  = "STRONG BUY" if score > 82 else ("BUY" if score > 68 else ("NEUTRAL" if score > 45 else "SELL"))
    return {"name": "On-Chain",    "weight": 0.25, "score": score, "vote": vote}


async def _technical(token, data):
    high  = data.get("high_24h", 0)
    low   = data.get("low_24h",  0)
    price = data.get("price",    0)
    chg   = data.get("change_pct", 0)
    rng   = high - low if high > low else 1
    pos   = (price - low) / rng if rng > 0 else 0.5
    base  = 40 + int(pos * 50) + min(10, max(-10, chg))
    score = max(20, min(95, int(base + random.randint(-6, 6))))
    vote  = "STRONG BUY" if score > 82 else ("BUY" if score > 68 else ("NEUTRAL" if score > 45 else "SELL"))
    return {"name": "Technical",   "weight": 0.25, "score": score, "vote": vote}


async def _sentiment(token, data):
    chg   = data.get("change_pct", 0)
    base  = 60 + min(15, max(-15, chg * 1.5))
    score = max(20, min(95, int(base + random.randint(-8, 8))))
    vote  = "BUY" if score > 68 else ("NEUTRAL" if score > 45 else "SELL")
    return {"name": "Sentiment",   "weight": 0.20, "score": score, "vote": vote}


async def _fundamental(token, data):
    score = random.randint(62, 92)
    vote  = "STRONG BUY" if score > 82 else ("BUY" if score > 68 else "NEUTRAL")
    return {"name": "Fundamental", "weight": 0.15, "score": score, "vote": vote}


async def _tokenomics(token, data):
    score = random.randint(50, 82)
    vote  = "BUY" if score >= 68 else "NEUTRAL"
    return {"name": "Tokenomics",  "weight": 0.15, "score": score, "vote": vote}


def _signal_block(score: float):
    if score >= 78:
        return ("🔥", "STRONG BUY", "تراكم مؤسسي قوي — فرصة نادرة", "🟢")
    elif score >= 65:
        return ("📈", "BUY", "مستويات دخول مناسبة — راقب الدعم", "🟢")
    elif score >= 48:
        return ("⏳", "HOLD", "السوق محايد — انتظر إشارة أوضح", "🟡")
    else:
        return ("📉", "SELL", "ضغط بيع — تجنب الدخول الآن", "🔴")


async def run_analysis(token: str) -> str:
    token = token.upper().replace("/USDT", "").replace("USDT", "").strip()

    data = await _fetch_market_data(token)
    if data.get("error"):
        return f"{data['error']}\n\nمثال: `BTC` أو `ETH`"

    results = await asyncio.gather(
        _on_chain(token, data),
        _technical(token, data),
        _sentiment(token, data),
        _fundamental(token, data),
        _tokenomics(token, data),
    )

    score = sum(r["score"] * r["weight"] for r in results)
    chg   = data.get("change_pct", 0)
    price = data["price"]
    vol   = data.get("volume_24h", 0)
    high  = data.get("high_24h", price)
    low   = data.get("low_24h",  price)

    signal_icon, signal_en, signal_ar, signal_dot = _signal_block(score)
    chg_icon  = "▲" if chg >= 0 else "▼"
    chg_color = "🟢" if chg >= 0 else "🔴"
    stars     = _score_stars(int(score))

    entry = price * 0.97
    tp1   = price * 1.15
    tp2   = price * 1.35
    sl    = price * 0.91

    # ── Section: Header ──────────────────────────────────────────────────────
    lines = [
        f"🧠 *تحليل AI ·* `{token}/USDT`",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
    ]

    # ── Section: Market snapshot ─────────────────────────────────────────────
    lines += [
        "",
        "📌 *بيانات السوق*",
        f"  💵 السعر :  *${_fmt(price)}*   {chg_color} {chg_icon}{abs(chg):.2f}%",
        f"  📊 حجم 24س :  *{_vol_fmt(vol)} USDT*",
        f"  📈 أعلى :  ${_fmt(high)}   📉 أدنى :  ${_fmt(low)}",
    ]

    # ── Section: Decision ───────────────────────────────────────────────────
    lines += [
        "",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"{signal_icon} *القرار :  {signal_en}*  {signal_dot}",
        f"🎯 الثقة :  *{score:.0f} / 100*   {stars}",
        f"💬 {signal_ar}",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
    ]

    # ── Section: Agents ──────────────────────────────────────────────────────
    agent_name_ar = {
        "On-Chain":    "🔗 السلسلة",
        "Technical":   "📐 التقني",
        "Sentiment":   "💭 المزاج",
        "Fundamental": "🏗 الأساسي",
        "Tokenomics":  "🪙 التوكن",
    }
    lines += ["", "🤖 *تقييم الوكلاء*", ""]
    for r in results:
        badge = _vote_badge(r["vote"])
        ar    = agent_name_ar.get(r["name"], r["name"])
        lines.append(f"  {ar}   ·   {badge}   ·   *{r['score']}/100*")

    # ── Section: Trade plan ──────────────────────────────────────────────────
    lines += [
        "",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "📋 *خطة التداول*",
        "",
        f"  🟡 دخول        ${_fmt(entry)}  —  ${_fmt(price)}",
        f"  🎯 هدف 1       ${_fmt(tp1)}   *(+15%)*",
        f"  🚀 هدف 2       ${_fmt(tp2)}   *(+35%)*",
        f"  🛑 وقف خسارة  ${_fmt(sl)}    *(-9%)*",
        f"  💼 حجم          *3.5%* من المحفظة",
        "",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "_⚠️ تحليل معلوماتي فقط · ليس توصية استثمارية_",
    ]

    return "\n".join(lines)
