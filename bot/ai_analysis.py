"""
Volume Divergence Scanner — شارت هابط + حجم صاعد = تراكم ذكي
Scans top 500 MEXC USDT pairs. Always returns results using adaptive thresholds.
"""
import asyncio
import aiohttp

MEXC_REST = "https://api.mexc.com"


def _fmt(v: float) -> str:
    if v >= 1000:  return f"{v:,.2f}"
    if v >= 1:     return f"{v:.4f}"
    return f"{v:.6f}"


def _vol_fmt(v: float) -> str:
    if v >= 1_000_000_000: return f"{v/1e9:.2f}B"
    if v >= 1_000_000:     return f"{v/1e6:.2f}M"
    return f"{v/1e3:.0f}K"


def _strength_bar(ratio: float) -> str:
    level = min(int(ratio), 5)
    return "█" * level + "░" * (5 - level)


async def _fetch_kline_vol_ratio(session: aiohttp.ClientSession, symbol: str) -> float:
    """Today's volume / 7-day avg. Returns 1.0 on failure."""
    try:
        async with session.get(
            f"{MEXC_REST}/api/v3/klines",
            params={"symbol": symbol, "interval": "1d", "limit": 8},
            timeout=aiohttp.ClientTimeout(total=8),
        ) as resp:
            candles = await resp.json()
        if not isinstance(candles, list) or len(candles) < 2:
            return 1.0
        today_vol = float(candles[-1][7])
        past_vols = [float(c[7]) for c in candles[:-1]]
        avg_7 = sum(past_vols) / len(past_vols) if past_vols else 1
        return round(today_vol / avg_7, 2) if avg_7 > 0 else 1.0
    except Exception:
        return 1.0


async def scan_accumulation(top_n: int = 12) -> str:
    """
    Adaptive scanner:
    - Pass 1: price -0.5% to -25%  + vol_ratio >= 1.3  (ideal accumulation)
    - Pass 2: price -0.1% to -30%  + vol_ratio >= 1.0  (any falling + any volume)
    - Pass 3: any direction         + vol_ratio >= 1.5  (high volume regardless)
    Always returns results.
    """
    # ── Fetch all tickers ─────────────────────────────────────────────────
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

    # ── Parse all USDT pairs ──────────────────────────────────────────────
    candidates = []
    for t in all_tickers:
        sym = t.get("symbol", "")
        if not sym.endswith("USDT"):
            continue
        try:
            price = float(t.get("lastPrice", 0) or 0)
            vol   = float(t.get("quoteVolume", 0) or 0)
            chg   = float(t.get("priceChangePercent", 0) or 0)
            high  = float(t.get("highPrice", price) or price)
            low   = float(t.get("lowPrice",  price) or price)
        except (ValueError, TypeError):
            continue
        if price <= 0 or vol < 100_000:
            continue
        token = sym.replace("USDT", "")
        rng   = high - low if high > low else price * 0.01
        pos   = (price - low) / rng
        candidates.append({
            "symbol": sym, "token": token,
            "price": price, "chg": chg,
            "vol": vol, "pos": pos, "high": high, "low": low,
        })

    if not candidates:
        return "❌ لا توجد بيانات من MEXC"

    candidates.sort(key=lambda x: x["vol"], reverse=True)
    top500     = candidates[:500]
    total_scanned = len(candidates)

    # ── Fetch klines for top 80 by volume ────────────────────────────────
    batch = top500[:80]
    async with aiohttp.ClientSession() as session:
        ratios = await asyncio.gather(
            *[_fetch_kline_vol_ratio(session, c["symbol"]) for c in batch]
        )
    for c, ratio in zip(batch, ratios):
        c["vol_ratio"] = ratio

    # remaining coins get ratio=1.0
    for c in top500[80:]:
        c["vol_ratio"] = 1.0

    # ── Adaptive passes ───────────────────────────────────────────────────
    mode = "ideal"
    # Pass 1: ideal — falling + vol spike
    result = [c for c in top500 if -25 <= c["chg"] <= -0.5 and c["vol_ratio"] >= 1.3]

    if not result:
        # Pass 2: relaxed — any fall + any volume
        mode = "relaxed"
        result = [c for c in top500 if -30 <= c["chg"] <= -0.1 and c["vol_ratio"] >= 1.0]

    if not result:
        # Pass 3: volume spike mode — high vol regardless of direction
        mode = "volume"
        result = [c for c in top500 if c["vol_ratio"] >= 1.4]

    if not result:
        # Pass 4: absolute fallback — top by volume only
        mode = "fallback"
        result = top500[:top_n]

    # ── Score ─────────────────────────────────────────────────────────────
    for c in result:
        drop          = abs(c["chg"])
        drop_score    = min(drop / 10, 1.5) if c["chg"] < 0 else 0.3
        support_score = 1 - c["pos"]
        vol_score     = min(c.get("vol_ratio", 1.0), 5.0)
        c["acc_score"] = vol_score * (drop_score + 0.5) * (support_score + 0.3)

    result.sort(key=lambda x: x["acc_score"], reverse=True)
    top = result[:top_n]

    total_falling = len([c for c in top500 if c["chg"] < -0.1])
    total_vol_up  = len([c for c in top500 if c.get("vol_ratio", 1.0) >= 1.3])

    # ── Mode label ────────────────────────────────────────────────────────
    if mode == "ideal":
        mode_label = "💎 *شارت ↓ + حجم ↑ — تراكم مثالي*"
        mode_note  = "_(smart money يشتري في الهبوط)_"
    elif mode == "relaxed":
        mode_label = "📉 *عملات في منطقة هبوط*"
        mode_note  = "_(حجم غير حاسم — راقب التأكيد)_"
    elif mode == "volume":
        mode_label = "🔥 *حجم تداول استثنائي*"
        mode_note  = "_(السوق صاعد — أعلى نشاط حجم اليوم)_"
    else:
        mode_label = "📊 *أعلى عملات حجماً*"
        mode_note  = "_(السوق مستقر — عرض أعلى سيولة)_"

    # ── Format output ─────────────────────────────────────────────────────
    medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 20

    lines = [
        "📡 *مسح التراكم الذكي*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"  🔍 فُحص *{total_scanned}* عملة   ·   تحليل عميق لأعلى *{len(batch)}*",
        f"  📉 هابطة :  *{total_falling}*   ·   📈 حجم صاعد :  *{total_vol_up}*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "",
        mode_label,
        mode_note,
        "",
    ]

    for i, c in enumerate(top):
        ratio    = c.get("vol_ratio", 1.0)
        bar      = _strength_bar(ratio)
        room     = round((1 - c["pos"]) * 100)
        vol_s    = _vol_fmt(c["vol"])
        chg_icon = "📉" if c["chg"] < 0 else "📈"

        if ratio >= 3.0:
            strength = "🔥 ضخم جداً"
        elif ratio >= 2.0:
            strength = "⚡ قوي"
        elif ratio >= 1.5:
            strength = "✅ واضح"
        elif ratio >= 1.2:
            strength = "🟡 معتدل"
        else:
            strength = "⚪ عادي"

        lines.append(
            f"{medals[i]} *{c['token']}*   {strength}\n"
            f"     {chg_icon} *{c['chg']:+.2f}%*   `${_fmt(c['price'])}`\n"
            f"     📊 {vol_s}   ·   حجم/متوسط `{ratio:.1f}x`  `{bar}`\n"
            f"     📍 موقع السعر *{round(c['pos']*100)}%*   ·   متبقي للسقف *{room}%*"
        )
        if i < len(top) - 1:
            lines.append("")

    lines += [
        "",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "_💡 حجم/متوسط = اليوم مقارنة بمتوسط آخر 7 أيام_",
        "_⚠️ تحليل تقني فقط · ليس توصية استثمارية_",
    ]

    return "\n".join(lines)
