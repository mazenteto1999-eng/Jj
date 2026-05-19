"""
Volume Divergence Scanner — شارت هابط + حجم صاعد = تراكم ذكي
Scans top 500 MEXC USDT pairs, finds coins where price is falling
but volume is rising above its 7-day average (accumulation signal).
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
    """Visual bar showing volume ratio vs average (1.0 = normal)."""
    level = min(int(ratio), 5)
    return "█" * level + "░" * (5 - level)


async def _fetch_kline_vol_ratio(session: aiohttp.ClientSession, symbol: str) -> float:
    """
    Fetch last 8 daily candles and return today_volume / avg_7day.
    Returns 1.0 on failure (neutral).
    """
    try:
        async with session.get(
            f"{MEXC_REST}/api/v3/klines",
            params={"symbol": symbol, "interval": "1d", "limit": 8},
            timeout=aiohttp.ClientTimeout(total=8),
        ) as resp:
            candles = await resp.json()
        if not isinstance(candles, list) or len(candles) < 2:
            return 1.0
        # candle format: [openTime, open, high, low, close, volume, closeTime, quoteVol, ...]
        today_vol = float(candles[-1][7])          # today quoteVolume
        past_vols = [float(c[7]) for c in candles[:-1]]  # last 7 days
        avg_7 = sum(past_vols) / len(past_vols) if past_vols else 1
        return round(today_vol / avg_7, 2) if avg_7 > 0 else 1.0
    except Exception:
        return 1.0


async def scan_accumulation(top_n: int = 12) -> str:
    """
    1. Fetch all USDT tickers from MEXC
    2. Sort by volume, keep top 500
    3. Filter: price down (-1% to -25%) — chart falling
    4. For top 60 candidates fetch daily klines → volume ratio vs 7-day avg
    5. Filter: vol_ratio > 1.3 → volume is rising
    6. Score and return top_n
    """
    # ── Step 1: All tickers ───────────────────────────────────────────────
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

    # ── Step 2: Filter USDT pairs with meaningful volume ──────────────────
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
        if price <= 0 or vol < 300_000:    # min $300K daily volume
            continue
        token = sym.replace("USDT", "")
        rng   = high - low if high > low else 1
        pos   = (price - low) / rng        # 0=at low, 1=at high
        candidates.append({
            "symbol": sym, "token": token,
            "price": price, "chg": chg,
            "vol": vol, "pos": pos, "high": high, "low": low,
        })

    if not candidates:
        return "❌ لا توجد عملات مناسبة"

    # ── Step 3: Sort by volume → top 500 → filter: price falling ─────────
    candidates.sort(key=lambda x: x["vol"], reverse=True)
    top500 = candidates[:500]
    total_scanned = len(candidates)

    # Chart falling: -1% to -25% (not crashed, not flat)
    falling = [c for c in top500 if -25 <= c["chg"] <= -0.8]

    if not falling:
        return "📊 لا توجد عملات بشارت هابط وحجم كافٍ حالياً"

    # ── Step 4: Fetch klines for top 60 falling candidates ───────────────
    # Sort by volume first to prioritize high-liquidity coins
    falling.sort(key=lambda x: x["vol"], reverse=True)
    batch = falling[:60]

    async with aiohttp.ClientSession() as session:
        ratios = await asyncio.gather(
            *[_fetch_kline_vol_ratio(session, c["symbol"]) for c in batch]
        )

    for c, ratio in zip(batch, ratios):
        c["vol_ratio"] = ratio

    # ── Step 5: Filter vol_ratio > 1.3 (volume UP while price DOWN) ──────
    divergence = [c for c in batch if c.get("vol_ratio", 1.0) >= 1.3]

    if not divergence:
        # Relax threshold if nothing found
        divergence = [c for c in batch if c.get("vol_ratio", 1.0) >= 1.0]

    if not divergence:
        return "📊 لا توجد إشارات تراكم واضحة حالياً"

    # ── Step 6: Score = vol_ratio × drop_depth × support_proximity ────────
    # drop_depth: coins down 5-15% score higher (sweet spot for accumulation)
    # support_proximity: price near daily low = more accumulation potential
    for c in divergence:
        drop   = abs(c["chg"])
        drop_score    = min(drop / 10, 1.5)         # peaks at -15%
        support_score = 1 - c["pos"]                # near low = high score
        vol_score     = min(c["vol_ratio"], 4.0)
        c["acc_score"] = vol_score * drop_score * support_score

    divergence.sort(key=lambda x: x["acc_score"], reverse=True)
    top = divergence[:top_n]

    # ── Format output ─────────────────────────────────────────────────────
    medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 20

    lines = [
        "📡 *مسح التراكم الذكي*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"  🔍 فُحص *{total_scanned}* عملة   ·   تحليل عميق لأعلى *500*",
        f"  📉 شارت هابط :  *{len(falling)}*   ·   📈 حجم صاعد :  *{len(divergence)}*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "",
        "💎 *إشارة تراكم — شارت ↓ + حجم ↑*",
        "_(smart money يشتري في الهبوط)_",
        "",
    ]

    for i, c in enumerate(top):
        ratio = c.get("vol_ratio", 1.0)
        bar   = _strength_bar(ratio)
        room  = round((1 - c["pos"]) * 100)
        vol_s = _vol_fmt(c["vol"])

        # Signal strength label
        if ratio >= 3.0:
            strength = "🔥 تراكم قوي جداً"
        elif ratio >= 2.0:
            strength = "⚡ تراكم قوي"
        elif ratio >= 1.5:
            strength = "✅ تراكم واضح"
        else:
            strength = "🟡 بداية تراكم"

        lines.append(
            f"{medals[i]} *{c['token']}*   {strength}\n"
            f"     📉 *{c['chg']:.2f}%*   `${_fmt(c['price'])}`\n"
            f"     📊 {vol_s}   ·   حجم/متوسط `{ratio:.1f}x`  `{bar}`\n"
            f"     📍 السعر عند *{round(c['pos']*100)}%* من النطاق   ·   متبقي *{room}%*"
        )
        if i < len(top) - 1:
            lines.append("")

    lines += [
        "",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "_💡 حجم/متوسط = الحجم اليوم مقارنة بمتوسط آخر 7 أيام_",
        "_⚠️ تحليل تقني فقط · ليس توصية استثمارية_",
    ]

    return "\n".join(lines)
