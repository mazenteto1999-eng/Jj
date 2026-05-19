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


def _ema(values: list, period: int) -> float:
    """Exponential Moving Average."""
    if not values:
        return 0.0
    if len(values) < period:
        return sum(values) / len(values)
    k = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    for v in values[period:]:
        ema = v * k + ema * (1 - k)
    return ema


def _slope_pct(values: list, price: float) -> float:
    """Linear regression slope normalised as % per candle."""
    n = len(values)
    if n < 2 or price <= 0:
        return 0.0
    x_mean = (n - 1) / 2.0
    y_mean = sum(values) / n
    num = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
    den = sum((i - x_mean) ** 2 for i in range(n))
    slope = num / den if den else 0.0
    return (slope / price) * 100.0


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


async def _fetch_1h_klines(session: aiohttp.ClientSession, symbol: str) -> list:
    """Fetch last 50 hourly candles. Returns [] on failure.
    MEXC uses '60m' not '1h' — any other value returns Invalid interval error.
    Candle fields (8 total): [open_time, open, high, low, close, base_vol, close_time, quote_vol]
    """
    try:
        async with session.get(
            f"{MEXC_REST}/api/v3/klines",
            params={"symbol": symbol, "interval": "60m", "limit": 50},
            timeout=aiohttp.ClientTimeout(total=10),
        ) as resp:
            data = await resp.json()
        return data if isinstance(data, list) else []
    except Exception:
        return []


# ─────────────────────────────────────────────────────────────────────────────
#  SCANNER 1: Daily accumulation (existing)
# ─────────────────────────────────────────────────────────────────────────────

async def scan_accumulation(top_n: int = 12) -> str:
    """
    Adaptive scanner:
    - Pass 1: price -0.5% to -25%  + vol_ratio >= 1.3  (ideal accumulation)
    - Pass 2: price -0.1% to -30%  + vol_ratio >= 1.0  (any falling + any volume)
    - Pass 3: any direction         + vol_ratio >= 1.5  (high volume regardless)
    Always returns results.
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
    top500        = candidates[:500]
    total_scanned = len(candidates)

    batch = top500[:80]
    async with aiohttp.ClientSession() as session:
        ratios = await asyncio.gather(
            *[_fetch_kline_vol_ratio(session, c["symbol"]) for c in batch]
        )
    for c, ratio in zip(batch, ratios):
        c["vol_ratio"] = ratio
    for c in top500[80:]:
        c["vol_ratio"] = 1.0

    mode = "ideal"
    result = [c for c in top500 if -25 <= c["chg"] <= -0.5 and c["vol_ratio"] >= 1.3]

    if not result:
        mode = "relaxed"
        result = [c for c in top500 if -30 <= c["chg"] <= -0.1 and c["vol_ratio"] >= 1.0]

    if not result:
        mode = "volume"
        result = [c for c in top500 if c["vol_ratio"] >= 1.4]

    if not result:
        mode = "fallback"
        result = top500[:top_n]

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

        if ratio >= 3.0:   strength = "🔥 ضخم جداً"
        elif ratio >= 2.0: strength = "⚡ قوي"
        elif ratio >= 1.5: strength = "✅ واضح"
        elif ratio >= 1.2: strength = "🟡 معتدل"
        else:              strength = "⚪ عادي"

        tv_url = f"https://www.tradingview.com/chart/?symbol=MEXC:{c['symbol']}"
        lines.append(
            f"{medals[i]} *{c['token']}*   {strength}\n"
            f"     {chg_icon} *{c['chg']:+.2f}%*   `${_fmt(c['price'])}`\n"
            f"     📊 {vol_s}   ·   حجم/متوسط `{ratio:.1f}x`  `{bar}`\n"
            f"     📍 موقع السعر *{round(c['pos']*100)}%*   ·   متبقي للسقف *{room}%*\n"
            f"     [📈 افتح في TradingView]({tv_url})"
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


# ─────────────────────────────────────────────────────────────────────────────
#  SCANNER 2: 1H Downtrend + High Volume (NEW)
# ─────────────────────────────────────────────────────────────────────────────

async def scan_downtrend_1h(top_n: int = 12) -> str:
    """
    1-Hour Downtrend + High Volume Scanner.
    Finds coins with: descending chart on 1h (lower highs, price < EMA20)
    AND real elevated volume — like the pattern in the TradingView screenshot.

    Adaptive passes:
    - Pass 1 (strict):   slope < -0.08%/candle  + below EMA20 + vol_ratio >= 1.5
    - Pass 2 (relaxed):  slope < -0.03%/candle  + vol_ratio >= 1.2
    - Pass 3 (vol-only): highest vol_ratio regardless of direction
    Always returns results.
    """
    # ── Fetch all 24h tickers ─────────────────────────────────────────────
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

    # ── Parse & filter top 500 USDT by 24h volume ─────────────────────────
    candidates = []
    for t in all_tickers:
        sym = t.get("symbol", "")
        if not sym.endswith("USDT"):
            continue
        try:
            price   = float(t.get("lastPrice", 0) or 0)
            vol_24h = float(t.get("quoteVolume", 0) or 0)
            chg_24h = float(t.get("priceChangePercent", 0) or 0)
        except (ValueError, TypeError):
            continue
        if price <= 0 or vol_24h < 200_000:
            continue
        candidates.append({
            "symbol":  sym,
            "token":   sym.replace("USDT", ""),
            "price":   price,
            "vol_24h": vol_24h,
            "chg_24h": chg_24h,
        })

    if not candidates:
        return "❌ لا توجد بيانات من MEXC"

    candidates.sort(key=lambda x: x["vol_24h"], reverse=True)
    top500        = candidates[:500]
    total_scanned = len(candidates)

    # ── Fetch 1h klines for top 150 by volume ────────────────────────────
    batch = top500[:150]
    async with aiohttp.ClientSession() as session:
        all_klines = await asyncio.gather(
            *[_fetch_1h_klines(session, c["symbol"]) for c in batch]
        )

    # ── Analyse each coin ─────────────────────────────────────────────────
    def _analyse(c: dict, klines: list) -> dict | None:
        if not isinstance(klines, list) or len(klines) < 25:
            return None
        try:
            closes = [float(k[4]) for k in klines]   # close
            highs  = [float(k[2]) for k in klines]   # high
            qvols  = [float(k[7]) for k in klines]   # quote vol (USDT)

            current_close = closes[-1]
            if current_close <= 0:
                return None

            # EMA20 of closes
            ema20 = _ema(closes, 20)

            # Trend slope over last 12 candles, normalised as % per candle
            sp = _slope_pct(closes[-12:], current_close)

            # Volume ratio: avg of last 3h vs avg of previous 20h
            recent_vol   = sum(qvols[-3:]) / 3.0
            base_slice   = qvols[-23:-3]
            baseline_vol = sum(base_slice) / len(base_slice) if base_slice else recent_vol
            vol_ratio    = recent_vol / baseline_vol if baseline_vol > 0 else 1.0

            # Count lower highs in last 12 candles (bearish structure)
            h12 = highs[-12:]
            lower_highs = sum(
                1 for i in range(1, len(h12)) if h12[i] < h12[i - 1]
            )

            # How far price is below EMA20 (%)
            below_ema_pct = (
                (ema20 - current_close) / ema20 * 100.0
                if ema20 > 0 else 0.0
            )

            return {
                **c,
                "ema20":       ema20,
                "slope_pct":   sp,
                "vol_ratio":   round(vol_ratio, 2),
                "below_ema":   round(below_ema_pct, 2),
                "lower_highs": lower_highs,
                "recent_qvol": recent_vol,
            }
        except Exception:
            return None

    analysed = [r for c, k in zip(batch, all_klines) if (r := _analyse(c, k))]

    if not analysed:
        return "❌ تعذّر تحليل بيانات الـ 1h — حاول مرة أخرى"

    # ── Scoring ───────────────────────────────────────────────────────────
    def _score(c: dict) -> float:
        return (
            min(c["vol_ratio"], 8.0) * 0.45
            + min(abs(c["slope_pct"]) * 8.0, 4.0) * 0.30
            + min(c["below_ema"], 12.0) * 0.15
            + c["lower_highs"] * 0.10
        )

    # ── Adaptive passes ───────────────────────────────────────────────────
    pass1 = [
        c for c in analysed
        if c["slope_pct"] < -0.08
        and c["below_ema"] > 0.3
        and c["vol_ratio"] >= 1.5
    ]

    if pass1:
        mode, result = "strict", pass1
    else:
        pass2 = [
            c for c in analysed
            if c["slope_pct"] < -0.03 and c["vol_ratio"] >= 1.2
        ]
        if pass2:
            mode, result = "relaxed", pass2
        else:
            mode, result = "vol_only", sorted(
                analysed, key=lambda x: x["vol_ratio"], reverse=True
            )[:top_n * 2]

    for c in result:
        c["score"] = _score(c)
    result.sort(key=lambda x: x["score"], reverse=True)
    top = result[:top_n]

    total_down     = len([c for c in analysed if c["slope_pct"] < 0])
    total_vol_high = len([c for c in analysed if c["vol_ratio"] >= 1.5])

    # ── Mode label ────────────────────────────────────────────────────────
    if mode == "strict":
        mode_label = "📉 *شارت هابط ١ ساعة + فوليو عالي حقيقي*"
        mode_note  = "_(السعر تحت EMA20 · انحدار واضح · حجم مرتفع)_"
    elif mode == "relaxed":
        mode_label = "📉 *شارت هابط ١ ساعة — معتدل*"
        mode_note  = "_(انحدار معتدل — راقب الفوليو للتأكيد)_"
    else:
        mode_label = "🔥 *أعلى فوليو على فريم ١ ساعة*"
        mode_note  = "_(السوق مستقر — أعلى نشاط حجم)_"

    medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 20

    lines = [
        "⏱️ *مسح ١ ساعة — شارت هابط + فوليو عالي*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"  🔍 تحليل عميق لأعلى *{len(batch)}* عملة من *{total_scanned}*",
        f"  📉 هابطة ١ساعة: *{total_down}*   ·   🔥 فوليو مرتفع: *{total_vol_high}*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "",
        mode_label,
        mode_note,
        "",
    ]

    for i, c in enumerate(top):
        vr    = c["vol_ratio"]
        bar   = _strength_bar(vr)
        sp    = c["slope_pct"]
        lh    = c["lower_highs"]
        be    = c["below_ema"]
        vol_s = _vol_fmt(c["recent_qvol"])

        if vr >= 4.0:   vol_strength = "🔥 ضخم جداً"
        elif vr >= 2.5: vol_strength = "⚡ قوي"
        elif vr >= 1.5: vol_strength = "✅ واضح"
        elif vr >= 1.2: vol_strength = "🟡 معتدل"
        else:           vol_strength = "⚪ عادي"

        tv_url = f"https://www.tradingview.com/chart/?symbol=MEXC:{c['symbol']}"
        lines.append(
            f"{medals[i]} *{c['token']}*   {vol_strength}\n"
            f"     📉 ميل ١ساعة *{sp:+.3f}%/شمعة*   ·   تحت EMA20 *{be:.1f}%*\n"
            f"     🔥 {vol_s}   ·   حجم/متوسط `{vr:.1f}x`  `{bar}`\n"
            f"     📊 قمم هابطة: *{lh}/11*   ·   سعر `${_fmt(c['price'])}`\n"
            f"     [📈 افتح في TradingView]({tv_url})"
        )
        if i < len(top) - 1:
            lines.append("")

    lines += [
        "",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "_💡 حجم/متوسط = آخر 3 ساعات مقارنة بمتوسط آخر 20 ساعة_",
        "_⚠️ تحليل تقني فقط · ليس توصية استثمارية_",
    ]

    return "\n".join(lines)
