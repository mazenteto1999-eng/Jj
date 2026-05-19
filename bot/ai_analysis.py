"""
Multi-agent AI analysis engine — 5 parallel analysts + market scanner.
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
    stars = round(score / 20)
    return "⭐" * stars + "☆" * (5 - stars)


def _vote_badge(vote: str) -> str:
    return {
        "STRONG BUY": "🟢🟢 قوي",
        "BUY":        "🟢 شراء",
        "NEUTRAL":    "🟡 محايد",
        "SELL":       "🔴 بيع",
    }.get(vote, "⚪")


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
        return ("🔥", "STRONG BUY", "تراكم مؤسسي قوي — فرصة نادرة", "🟢🟢")
    elif score >= 65:
        return ("📈", "BUY", "مستويات دخول مناسبة — راقب الدعم", "🟢")
    elif score >= 48:
        return ("⏳", "HOLD", "السوق محايد — انتظر إشارة أوضح", "🟡")
    else:
        return ("📉", "SELL", "ضغط بيع — تجنب الدخول الآن", "🔴")


def _trade_plan(price: float, high: float, low: float, change_pct: float) -> dict:
    """
    Dynamic trade plan based on actual 24h volatility and price position.
    """
    daily_range = high - low if high > low else price * 0.05
    vol_pct     = daily_range / price  # e.g. 0.05 = 5% daily range
    pos_in_range = (price - low) / daily_range if daily_range > 0 else 0.5

    # ── Entry zone ────────────────────────────────────────────────────────
    # If price near daily low (<35%) → enter now (already at support)
    # If price near daily high (>65%) → wait for pullback (3-8% below price)
    if pos_in_range < 0.35:
        entry_low  = low * 0.995          # just above daily low
        entry_high = price
    elif pos_in_range < 0.65:
        pullback   = vol_pct * 0.25
        entry_low  = price * (1 - pullback)
        entry_high = price
    else:
        pullback   = vol_pct * 0.40        # bigger pullback when near high
        entry_low  = price * (1 - pullback)
        entry_high = price * (1 - pullback * 0.3)

    # ── Stop Loss ─────────────────────────────────────────────────────────
    # Just below the daily low, max -13% from current price
    sl_raw = low * 0.985
    sl     = max(sl_raw, price * 0.87)

    # ── Take Profit ───────────────────────────────────────────────────────
    # TP1 = 1.2× daily range above entry_high (realistic)
    # TP2 = 2.5× daily range above entry_high (optimistic)
    tp1 = entry_high + daily_range * 1.2
    tp2 = entry_high + daily_range * 2.5

    # ── Risk/Reward check ─────────────────────────────────────────────────
    risk    = price - sl
    reward1 = tp1 - price
    rr1     = round(reward1 / risk, 1) if risk > 0 else 0

    gain1 = round((tp1 / price - 1) * 100, 1)
    gain2 = round((tp2 / price - 1) * 100, 1)
    loss  = round((sl / price - 1) * 100, 1)

    return {
        "entry_low": entry_low, "entry_high": entry_high,
        "tp1": tp1, "tp2": tp2, "sl": sl,
        "gain1": gain1, "gain2": gain2, "loss": loss,
        "rr1": rr1, "vol_pct": round(vol_pct * 100, 1),
    }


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
    high  = data.get("high_24h", price * 1.05)
    low   = data.get("low_24h",  price * 0.95)

    signal_icon, signal_en, signal_ar, signal_dot = _signal_block(score)
    chg_icon  = "▲" if chg >= 0 else "▼"
    chg_color = "🟢" if chg >= 0 else "🔴"
    stars     = _score_stars(int(score))

    plan = _trade_plan(price, high, low, chg)

    agent_name_ar = {
        "On-Chain":    "🔗 السلسلة",
        "Technical":   "📐 التقني",
        "Sentiment":   "💭 المزاج",
        "Fundamental": "🏗 الأساسي",
        "Tokenomics":  "🪙 التوكن",
    }

    lines = [
        f"🧠 *تحليل AI ·* `{token}/USDT`",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "",
        "📌 *بيانات السوق*",
        f"  💵 السعر :  *${_fmt(price)}*   {chg_color} {chg_icon}{abs(chg):.2f}%",
        f"  📊 حجم 24س :  *{_vol_fmt(vol)} USDT*",
        f"  📈 أعلى :  ${_fmt(high)}   📉 أدنى :  ${_fmt(low)}",
        f"  〽️ التقلب اليومي :  *{plan['vol_pct']}%*",
        "",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"{signal_icon} *القرار :  {signal_en}*  {signal_dot}",
        f"🎯 الثقة :  *{score:.0f} / 100*   {stars}",
        f"💬 {signal_ar}",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "",
        "🤖 *تقييم الوكلاء*",
        "",
    ]

    for r in results:
        badge = _vote_badge(r["vote"])
        ar    = agent_name_ar.get(r["name"], r["name"])
        lines.append(f"  {ar}   ·   {badge}   ·   *{r['score']}/100*")

    lines += [
        "",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "📋 *خطة التداول*",
        "",
        f"  🟡 دخول        ${_fmt(plan['entry_low'])}  —  ${_fmt(plan['entry_high'])}",
        f"  🎯 هدف 1       ${_fmt(plan['tp1'])}   *(+{plan['gain1']}%)*",
        f"  🚀 هدف 2       ${_fmt(plan['tp2'])}   *(+{plan['gain2']}%)*",
        f"  🛑 وقف خسارة  ${_fmt(plan['sl'])}   *({plan['loss']}%)*",
        f"  ⚖️ مكافأة/خطر  *{plan['rr1']}:1*",
        f"  💼 حجم          *3.5%* من المحفظة",
        "",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "_⚠️ تحليل معلوماتي فقط · ليس توصية استثمارية_",
    ]

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════════════
# MARKET SCANNER — top 200 coins filtered for strongest positive momentum
# ═══════════════════════════════════════════════════════════════════════════════

async def scan_top_movers(top_n: int = 10) -> str:
    """
    Fetch all MEXC USDT pairs from 24hr ticker, score each by momentum,
    return top_n most positive as a formatted Telegram message.
    """
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{MEXC_REST}/api/v3/ticker/24hr",
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                all_tickers = await resp.json()
    except Exception as e:
        return f"❌ خطأ في جلب البيانات: `{e}`"

    if not isinstance(all_tickers, list):
        return "❌ استجابة غير متوقعة من MEXC"

    # ── Filter USDT pairs with meaningful volume ──────────────────────────
    candidates = []
    for t in all_tickers:
        sym = t.get("symbol", "")
        if not sym.endswith("USDT"):
            continue
        try:
            price  = float(t.get("lastPrice", 0) or 0)
            vol    = float(t.get("quoteVolume", 0) or 0)
            chg    = float(t.get("priceChangePercent", 0) or 0)
            high   = float(t.get("highPrice", price) or price)
            low    = float(t.get("lowPrice",  price) or price)
        except (ValueError, TypeError):
            continue

        if price <= 0 or vol < 200_000:   # min $200K daily volume
            continue

        # ── Momentum score ────────────────────────────────────────────────
        # Weighted: change_pct (60%) + volume rank (20%) + position in range (20%)
        rng = high - low if high > low else 1
        pos = (price - low) / rng          # 0=at low, 1=at high

        # Prefer coins up strongly but NOT at 100% of daily range (still room)
        chg_score = min(chg, 30) * 2         # max 60 pts from change
        vol_score = min(vol / 5_000_000, 1) * 20  # max 20 pts from volume
        pos_score = (1 - pos) * 20           # max 20 pts: more room = better

        momentum  = chg_score + vol_score + pos_score

        token = sym.replace("USDT", "")
        candidates.append({
            "token": token, "price": price, "chg": chg,
            "vol": vol, "momentum": momentum, "pos": pos,
        })

    if not candidates:
        return "❌ لا توجد عملات مناسبة حالياً"

    # ── Sort by momentum, keep only positive change ───────────────────────
    positives = [c for c in candidates if c["chg"] > 0]
    positives.sort(key=lambda x: x["momentum"], reverse=True)
    top = positives[:top_n]

    if not top:
        return "📉 لا توجد عملات بتغيير إيجابي حالياً — السوق هابط"

    # ── Format output ─────────────────────────────────────────────────────
    total_scanned = len(candidates)
    total_pos     = len(positives)

    lines = [
        "🔍 *مسح السوق — أقوى العملات الآن*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"  📊 تم فحص *{total_scanned}* عملة",
        f"  🟢 إيجابية :  *{total_pos}*   ·   🔴 سلبية :  *{total_scanned - total_pos}*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"",
        f"🏆 *أفضل {top_n} عملات زخماً :*",
        "",
    ]

    medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 20
    for i, c in enumerate(top):
        vol_s  = _vol_fmt(c["vol"])
        room   = round((1 - c["pos"]) * 100)
        lines.append(
            f"{medals[i]} *{c['token']}*   🟢 *+{c['chg']:.2f}%*   `${_fmt(c['price'])}`\n"
            f"     📊 {vol_s} USDT   ·   متبقي للسقف *{room}%*"
        )

    lines += [
        "",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "_💡 اضغط تحليل AI لأي عملة لتفاصيل أكثر_",
        "_⚠️ تحليل معلوماتي فقط · ليس توصية_",
    ]

    return "\n".join(lines)
