"""
Market Scanner — شارت هابط + حجم صاعد
Scans top 500 MEXC USDT pairs. Always returns results using adaptive thresholds.
"""
import asyncio
import aiohttp

MEXC_REST = "https://api.mexc.com"
_SEM_LIMIT = 50   # max concurrent kline requests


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
    n = len(values)
    if n < 2 or price <= 0:
        return 0.0
    x_mean = (n - 1) / 2.0
    y_mean = sum(values) / n
    num = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
    den = sum((i - x_mean) ** 2 for i in range(n))
    return ((num / den) if den else 0.0) / price * 100.0


async def _fetch_kline_vol_ratio(
    session: aiohttp.ClientSession,
    symbol: str,
    sem: asyncio.Semaphore,
) -> float:
    """Daily volume / 7-day avg. Returns 1.0 on failure."""
    async with sem:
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


async def _fetch_1h_klines(
    session: aiohttp.ClientSession,
    symbol: str,
    sem: asyncio.Semaphore,
) -> list:
    """Fetch 50 hourly candles via MEXC '60m' interval.
    Fields: [open_time, open, high, low, close, base_vol, close_time, quote_vol]
    """
    async with sem:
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


async def _get_top500(min_vol: float = 10_000) -> tuple[list, int]:
    """Fetch all USDT tickers, return (top500_by_vol, total_count)."""
    async with aiohttp.ClientSession() as session:
        async with session.get(
            f"{MEXC_REST}/api/v3/ticker/24hr",
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            all_tickers = await resp.json()

    if not isinstance(all_tickers, list):
        return [], 0

    parsed = []
    for t in all_tickers:
        sym = t.get("symbol", "")
        if not sym.endswith("USDT"):
            continue
        try:
            price   = float(t.get("lastPrice", 0) or 0)
            vol     = float(t.get("quoteVolume", 0) or 0)
            chg     = float(t.get("priceChangePercent", 0) or 0)
            high    = float(t.get("highPrice", price) or price)
            low     = float(t.get("lowPrice",  price) or price)
        except (ValueError, TypeError):
            continue
        if price <= 0 or vol < min_vol:
            continue
        parsed.append({
            "symbol": sym,
            "token":  sym.replace("USDT", ""),
            "price":  price,
            "vol":    vol,
            "chg":    chg,
            "high":   high,
            "low":    low,
        })

    parsed.sort(key=lambda x: x["vol"], reverse=True)
    return parsed[:500], len(parsed)


# ─────────────────────────────────────────────────────────────────────────────
#  SCANNER 1: Daily accumulation
# ─────────────────────────────────────────────────────────────────────────────

async def scan_accumulation(top_n: int = 15) -> str:
    """
    Scans all top-500 MEXC USDT pairs for daily downtrend + high volume.
    Fetches daily klines for all 500 with concurrency control.
    Adaptive passes guarantee results.
    """
    try:
        top500, total_scanned = await _get_top500(min_vol=10_000)
    except Exception as e:
        return f"❌ خطأ في جلب البيانات: `{e}`"

    if not top500:
        return "❌ لا توجد بيانات من MEXC"

    # Enrich all top500 with vol_ratio using semaphore
    sem = asyncio.Semaphore(_SEM_LIMIT)
    async with aiohttp.ClientSession() as session:
        ratios = await asyncio.gather(
            *[_fetch_kline_vol_ratio(session, c["symbol"], sem) for c in top500]
        )
    for c, ratio in zip(top500, ratios):
        c["vol_ratio"] = ratio

    # Compute position in daily range
    for c in top500:
        rng = c["high"] - c["low"] if c["high"] > c["low"] else c["price"] * 0.01
        c["pos"] = (c["price"] - c["low"]) / rng

    # Adaptive passes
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
        result = list(top500[:top_n])

    for c in result:
        drop          = abs(c["chg"])
        drop_score    = min(drop / 10, 1.5) if c["chg"] < 0 else 0.3
        support_score = 1 - c["pos"]
        vol_score     = min(c["vol_ratio"], 5.0)
        c["acc_score"] = vol_score * (drop_score + 0.5) * (support_score + 0.3)

    result.sort(key=lambda x: x["acc_score"], reverse=True)
    top = result[:top_n]

    total_falling = len([c for c in top500 if c["chg"] < -0.1])
    total_vol_up  = len([c for c in top500 if c["vol_ratio"] >= 1.3])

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

    medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 30
    lines = [
        "📡 *مسح التراكم الذكي — يومي*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"  🔍 فُحص *{total_scanned}* ·  تحليل عميق لأعلى *{len(top500)}* عملة",
        f"  📉 هابطة: *{total_falling}*   ·   📈 حجم صاعد: *{total_vol_up}*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "", mode_label, mode_note, "",
    ]

    for i, c in enumerate(top):
        ratio    = c["vol_ratio"]
        bar      = _strength_bar(ratio)
        room     = round((1 - c["pos"]) * 100)
        vol_s    = _vol_fmt(c["vol"])
        chg_icon = "📉" if c["chg"] < 0 else "📈"
        if ratio >= 3.0:   strength = "🔥 ضخم جداً"
        elif ratio >= 2.0: strength = "⚡ قوي"
        elif ratio >= 1.5: strength = "✅ واضح"
        elif ratio >= 1.2: strength = "🟡 معتدل"
        else:              strength = "⚪ عادي"

        tv = f"https://www.tradingview.com/chart/?symbol=MEXC:{c['symbol']}"
        lines.append(
            f"{medals[i]} *{c['token']}*   {strength}\n"
            f"     {chg_icon} *{c['chg']:+.2f}%*   `${_fmt(c['price'])}`\n"
            f"     📊 {vol_s}   ·   حجم/متوسط `{ratio:.1f}x`  `{bar}`\n"
            f"     📍 موقع السعر *{round(c['pos']*100)}%*   ·   متبقي للسقف *{room}%*\n"
            f"     [📈 افتح في TradingView]({tv})"
        )
        if i < len(top) - 1:
            lines.append("")

    lines += [
        "", "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "_💡 حجم/متوسط = اليوم مقارنة بمتوسط آخر 7 أيام_",
        "_⚠️ تحليل تقني فقط · ليس توصية استثمارية_",
    ]
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
#  SCANNER 2: 1H Downtrend + High Volume — FULL 500
# ─────────────────────────────────────────────────────────────────────────────

async def scan_downtrend_1h(top_n: int = 15) -> str:
    """
    1-Hour Downtrend + High Volume Scanner across ALL top-500 MEXC USDT pairs.

    Strategy:
    1. Fetch all tickers → sort by volume → top 500
    2. Pre-filter: keep coins with negative 24h change (bearish pre-selection)
    3. Fetch 60m klines for ALL pre-filtered coins via asyncio.Semaphore
    4. Analyse: EMA20, slope, lower-highs, vol ratio (3h vs 20h avg)
    5. Adaptive passes → always returns results

    MEXC kline fields (8): [open_time, open, high, low, close, base_vol, close_time, quote_vol]
    MEXC 1h interval name: '60m'  (not '1h' — that returns Invalid interval)
    """
    # ── Step 1: Fetch top 500 ────────────────────────────────────────────
    try:
        top500, total_scanned = await _get_top500(min_vol=10_000)
    except Exception as e:
        return f"❌ خطأ في جلب البيانات: `{e}`"

    if not top500:
        return "❌ لا توجد بيانات من MEXC"

    # ── Step 2: Pre-filter (negative 24h) → reduces to ~300-350 ──────────
    pre = [c for c in top500 if c["chg"] < 0]
    if len(pre) < 30:
        pre = top500   # fallback: use all 500 if market is mostly green

    # ── Step 3: Fetch 60m klines for all pre-filtered with semaphore ─────
    sem = asyncio.Semaphore(_SEM_LIMIT)
    async with aiohttp.ClientSession() as session:
        all_klines = await asyncio.gather(
            *[_fetch_1h_klines(session, c["symbol"], sem) for c in pre]
        )

    # ── Step 4: Analyse ───────────────────────────────────────────────────
    def _analyse(c: dict, klines: list) -> dict | None:
        if not isinstance(klines, list) or len(klines) < 25:
            return None
        try:
            closes = [float(k[4]) for k in klines]
            highs  = [float(k[2]) for k in klines]
            qvols  = [float(k[7]) for k in klines]

            cur = closes[-1]
            if cur <= 0:
                return None

            ema20 = _ema(closes, 20)
            sp    = _slope_pct(closes[-12:], cur)

            recent_vol   = sum(qvols[-3:]) / 3.0
            base_slice   = qvols[-23:-3]
            baseline_vol = sum(base_slice) / len(base_slice) if base_slice else recent_vol
            vol_ratio    = recent_vol / baseline_vol if baseline_vol > 0 else 1.0

            h12 = highs[-12:]
            lower_highs = sum(1 for i in range(1, len(h12)) if h12[i] < h12[i - 1])

            below_ema = (ema20 - cur) / ema20 * 100.0 if ema20 > 0 else 0.0

            return {
                **c,
                "ema20":       ema20,
                "slope_pct":   sp,
                "vol_ratio":   round(vol_ratio, 2),
                "below_ema":   round(below_ema, 2),
                "lower_highs": lower_highs,
                "recent_qvol": recent_vol,
            }
        except Exception:
            return None

    analysed = [r for c, k in zip(pre, all_klines) if (r := _analyse(c, k))]

    if not analysed:
        return "❌ تعذّر تحليل بيانات الـ 1h — حاول مرة أخرى"

    # ── Step 5: Score ─────────────────────────────────────────────────────
    def _score(c: dict) -> float:
        return (
            min(c["vol_ratio"], 8.0) * 0.45
            + min(abs(c["slope_pct"]) * 8.0, 4.0) * 0.30
            + min(c["below_ema"], 12.0) * 0.15
            + c["lower_highs"] * 0.10
        )

    # ── Step 6: Adaptive passes ───────────────────────────────────────────
    pass1 = [c for c in analysed
             if c["slope_pct"] < -0.08 and c["below_ema"] > 0.3 and c["vol_ratio"] >= 1.5]
    if pass1:
        mode, result = "strict", pass1
    else:
        pass2 = [c for c in analysed if c["slope_pct"] < -0.03 and c["vol_ratio"] >= 1.2]
        if pass2:
            mode, result = "relaxed", pass2
        else:
            pass3 = [c for c in analysed if c["slope_pct"] < 0]
            if pass3:
                mode, result = "any_down", pass3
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

    if mode == "strict":
        mode_label = "📉 *شارت هابط ١ ساعة + فوليو عالي حقيقي*"
        mode_note  = "_(السعر تحت EMA20 · انحدار واضح · حجم مرتفع)_"
    elif mode == "relaxed":
        mode_label = "📉 *شارت هابط ١ ساعة — معتدل*"
        mode_note  = "_(انحدار معتدل — راقب الفوليو للتأكيد)_"
    elif mode == "any_down":
        mode_label = "📉 *عملات هابطة على ١ ساعة*"
        mode_note  = "_(السوق هادئ — كل الهابطة مرتبة بالحجم)_"
    else:
        mode_label = "🔥 *أعلى فوليو على فريم ١ ساعة*"
        mode_note  = "_(السوق صاعد — أعلى نشاط حجم)_"

    medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 30
    lines = [
        "⏱️ *مسح ١ ساعة — شارت هابط + فوليو عالي*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"  🔍 تحليل *{len(analysed)}* عملة من أصل *{len(pre)}* مرشحة (top {len(top500)} حجماً)",
        f"  📉 هابطة ١ساعة: *{total_down}*   ·   🔥 فوليو مرتفع: *{total_vol_high}*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "", mode_label, mode_note, "",
    ]

    for i, c in enumerate(top):
        vr    = c["vol_ratio"]
        bar   = _strength_bar(vr)
        sp    = c["slope_pct"]
        lh    = c["lower_highs"]
        be    = c["below_ema"]
        vol_s = _vol_fmt(c["recent_qvol"])

        if vr >= 4.0:   vs = "🔥 ضخم جداً"
        elif vr >= 2.5: vs = "⚡ قوي"
        elif vr >= 1.5: vs = "✅ واضح"
        elif vr >= 1.2: vs = "🟡 معتدل"
        else:           vs = "⚪ عادي"

        tv = f"https://www.tradingview.com/chart/?symbol=MEXC:{c['symbol']}"
        lines.append(
            f"{medals[i]} *{c['token']}*   {vs}\n"
            f"     📉 ميل ١ساعة *{sp:+.3f}%/شمعة*   ·   تحت EMA20 *{be:.1f}%*\n"
            f"     🔥 {vol_s}   ·   حجم/متوسط `{vr:.1f}x`  `{bar}`\n"
            f"     📊 قمم هابطة: *{lh}/11*   ·   سعر `${_fmt(c['price'])}`\n"
            f"     [📈 افتح في TradingView]({tv})"
        )
        if i < len(top) - 1:
            lines.append("")

    lines += [
        "", "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "_💡 حجم/متوسط = آخر 3 ساعات مقارنة بمتوسط آخر 20 ساعة_",
        "_⚠️ تحليل تقني فقط · ليس توصية استثمارية_",
    ]
    return "\n".join(lines)
