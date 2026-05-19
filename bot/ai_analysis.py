"""
Market Scanner — شارت هابط + حجم صاعد + RSI Divergence
Scans top 500 MEXC USDT pairs on 1h timeframe.
"""
import asyncio
import aiohttp

MEXC_REST  = "https://api.mexc.com"
_SEM_LIMIT = 50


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


# ── Technical Indicators ──────────────────────────────────────────────────────

def _ema(values: list, period: int) -> float:
    if not values: return 0.0
    if len(values) < period: return sum(values) / len(values)
    k = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    for v in values[period:]:
        ema = v * k + ema * (1 - k)
    return ema


def _slope_pct(values: list, price: float) -> float:
    n = len(values)
    if n < 2 or price <= 0: return 0.0
    xm = (n - 1) / 2.0
    ym = sum(values) / n
    num = sum((i - xm) * (v - ym) for i, v in enumerate(values))
    den = sum((i - xm) ** 2 for i in range(n))
    return ((num / den) if den else 0.0) / price * 100.0


def _calc_rsi(closes: list, period: int = 14) -> list:
    """
    Wilder's RSI. Returns a list of RSI values same length as closes.
    First `period` entries are filled with 50.0 (no data yet).
    """
    n = len(closes)
    if n <= period:
        return [50.0] * n

    rsi = [50.0] * period

    # Seed: first `period` deltas
    deltas = [closes[i + 1] - closes[i] for i in range(period)]
    avg_g = sum(d for d in deltas if d > 0) / period
    avg_l = sum(-d for d in deltas if d < 0) / period

    rs = avg_g / avg_l if avg_l > 0 else 100.0
    rsi.append(100.0 - 100.0 / (1.0 + rs))

    for i in range(period, n - 1):
        d = closes[i + 1] - closes[i]
        avg_g = (avg_g * (period - 1) + max(d, 0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0)) / period
        rs = avg_g / avg_l if avg_l > 0 else 100.0
        rsi.append(100.0 - 100.0 / (1.0 + rs))

    return rsi


def _divergence(closes: list, rsi_vals: list, qvols: list) -> dict:
    """
    Detect bullish RSI divergence and bullish volume divergence.

    Bullish RSI divergence  : price makes lower low, RSI makes higher low
    Bullish volume divergence: price at lows, but volume higher than before

    Looks at last 24 candles split into two windows of 12.
    Returns a dict with divergence flags and scores.
    """
    n = len(closes)
    if n < 24:
        return {"rsi_div": False, "vol_div": False, "rsi_score": 0.0, "vol_score": 0.0,
                "rsi_low1": 50.0, "rsi_low2": 50.0}

    # Two windows: older = [-24:-12], newer = [-12:]
    c1 = closes[-24:-12];   c2 = closes[-12:]
    r1 = rsi_vals[-24:-12]; r2 = rsi_vals[-12:]
    v1 = qvols[-24:-12];    v2 = qvols[-12:]

    # Price swings lows
    i1 = c1.index(min(c1));  i2 = c2.index(min(c2))
    plo1, plo2 = c1[i1], c2[i2]
    rlo1, rlo2 = r1[i1], r2[i2]

    # ── RSI divergence ────────────────────────────────────────────────────
    # Price: newer low < older low  →  price still falling
    # RSI:   newer RSI > older RSI  →  momentum improving
    price_lower = plo2 < plo1 * 0.998       # price at least 0.2% lower
    rsi_higher  = rlo2 > rlo1 + 1.5         # RSI at least 1.5 pts higher
    rsi_div     = price_lower and rsi_higher

    rsi_score = 0.0
    if rsi_higher:
        # Score grows with RSI improvement relative to price decline
        rsi_delta = rlo2 - rlo1
        rsi_score = min(rsi_delta / 5.0, 3.0)
    if not price_lower and rlo2 > rlo1 + 3.0:
        # Weak divergence: RSI improving even if price flat
        rsi_score = min((rlo2 - rlo1) / 10.0, 1.0)

    # ── Volume divergence ─────────────────────────────────────────────────
    # Price making lower lows but volume is RISING → accumulation
    avg_v1 = sum(v1) / len(v1) if v1 else 1.0
    avg_v2 = sum(v2) / len(v2) if v2 else 0.0
    vol_ratio_div = avg_v2 / avg_v1 if avg_v1 > 0 else 1.0

    # Must have price at low + volume increasing
    vol_div   = (plo2 <= plo1 * 1.005) and (vol_ratio_div >= 1.25)
    vol_score = min(vol_ratio_div, 4.0) if vol_div else min(vol_ratio_div * 0.3, 0.5)

    return {
        "rsi_div":   rsi_div,
        "vol_div":   vol_div,
        "rsi_score": round(rsi_score, 2),
        "vol_score": round(vol_score, 2),
        "rsi_low1":  round(rlo1, 1),
        "rsi_low2":  round(rlo2, 1),
    }


# ── MEXC API helpers ──────────────────────────────────────────────────────────

async def _fetch_kline_vol_ratio(session, symbol, sem) -> float:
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
            today = float(candles[-1][7])
            past  = [float(c[7]) for c in candles[:-1]]
            avg7  = sum(past) / len(past) if past else 1
            return round(today / avg7, 2) if avg7 > 0 else 1.0
        except Exception:
            return 1.0


async def _fetch_1h_klines(session, symbol, sem) -> list:
    """MEXC 1h candles via '60m' interval (MEXC rejects '1h').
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
    async with aiohttp.ClientSession() as session:
        async with session.get(
            f"{MEXC_REST}/api/v3/ticker/24hr",
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            tickers = await resp.json()

    if not isinstance(tickers, list):
        return [], 0

    parsed = []
    for t in tickers:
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
        if price <= 0 or vol < min_vol:
            continue
        parsed.append({"symbol": sym, "token": sym.replace("USDT", ""),
                       "price": price, "vol": vol, "chg": chg, "high": high, "low": low})

    parsed.sort(key=lambda x: x["vol"], reverse=True)
    return parsed[:500], len(parsed)


# ─────────────────────────────────────────────────────────────────────────────
#  SCANNER 1: Daily accumulation (شارت هابط يومي + حجم)
# ─────────────────────────────────────────────────────────────────────────────

async def scan_accumulation(top_n: int = 15) -> str:
    try:
        top500, total = await _get_top500(min_vol=10_000)
    except Exception as e:
        return f"❌ خطأ في جلب البيانات: `{e}`"
    if not top500:
        return "❌ لا توجد بيانات من MEXC"

    sem = asyncio.Semaphore(_SEM_LIMIT)
    async with aiohttp.ClientSession() as session:
        ratios = await asyncio.gather(
            *[_fetch_kline_vol_ratio(session, c["symbol"], sem) for c in top500]
        )
    for c, r in zip(top500, ratios):
        c["vol_ratio"] = r
        rng = c["high"] - c["low"] if c["high"] > c["low"] else c["price"] * 0.01
        c["pos"] = (c["price"] - c["low"]) / rng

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
        drop  = abs(c["chg"])
        ds    = min(drop / 10, 1.5) if c["chg"] < 0 else 0.3
        ss    = 1 - c["pos"]
        vs    = min(c["vol_ratio"], 5.0)
        c["acc_score"] = vs * (ds + 0.5) * (ss + 0.3)

    result.sort(key=lambda x: x["acc_score"], reverse=True)
    top = result[:top_n]

    tf  = len([c for c in top500 if c["chg"] < -0.1])
    tvu = len([c for c in top500 if c["vol_ratio"] >= 1.3])

    labels = {
        "ideal":   ("💎 *شارت ↓ + حجم ↑ — تراكم مثالي*",   "_(smart money يشتري في الهبوط)_"),
        "relaxed": ("📉 *عملات في منطقة هبوط*",             "_(حجم غير حاسم — راقب التأكيد)_"),
        "volume":  ("🔥 *حجم تداول استثنائي*",              "_(السوق صاعد — أعلى نشاط حجم اليوم)_"),
        "fallback":("📊 *أعلى عملات حجماً*",               "_(السوق مستقر — عرض أعلى سيولة)_"),
    }
    ml, mn = labels[mode]
    medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 30

    lines = [
        "📡 *مسح التراكم الذكي — يومي*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"  🔍 تحليل عميق لأعلى *{len(top500)}* عملة من *{total}*",
        f"  📉 هابطة: *{tf}*   ·   📈 حجم صاعد: *{tvu}*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "", ml, mn, "",
    ]
    for i, c in enumerate(top):
        r   = c["vol_ratio"]
        bar = _strength_bar(r)
        room = round((1 - c["pos"]) * 100)
        vs  = _vol_fmt(c["vol"])
        ci  = "📉" if c["chg"] < 0 else "📈"
        if r >= 3.0:   st = "🔥 ضخم جداً"
        elif r >= 2.0: st = "⚡ قوي"
        elif r >= 1.5: st = "✅ واضح"
        elif r >= 1.2: st = "🟡 معتدل"
        else:          st = "⚪ عادي"
        tv = f"https://www.tradingview.com/chart/?symbol=MEXC:{c['symbol']}"
        lines.append(
            f"{medals[i]} *{c['token']}*   {st}\n"
            f"     {ci} *{c['chg']:+.2f}%*   `${_fmt(c['price'])}`\n"
            f"     📊 {vs}   ·   حجم/متوسط `{r:.1f}x`  `{bar}`\n"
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
#  SCANNER 2: 1H Downtrend + High Volume + RSI Divergence + Vol Divergence
# ─────────────────────────────────────────────────────────────────────────────

async def scan_downtrend_1h(top_n: int = 15) -> str:
    """
    Full top-500 scanner on 1h timeframe with:
      - Bearish trend (EMA20 + linear slope)
      - Bullish RSI Divergence: price lower low + RSI higher low
      - Bullish Volume Divergence: price at lows + rising volume
      - High real hourly volume

    MEXC kline interval: '60m'  (NOT '1h')
    Kline fields (8): open_time · open · high · low · close · base_vol · close_time · quote_vol
    """
    # ── Step 1: top 500 by volume ─────────────────────────────────────────
    try:
        top500, total = await _get_top500(min_vol=10_000)
    except Exception as e:
        return f"❌ خطأ في جلب البيانات: `{e}`"
    if not top500:
        return "❌ لا توجد بيانات من MEXC"

    # ── Step 2: pre-filter — keep negative 24h change ────────────────────
    pre = [c for c in top500 if c["chg"] < 0]
    if len(pre) < 30:
        pre = top500   # market broadly up → analyse all

    # ── Step 3: fetch 60m klines for all pre-filtered ────────────────────
    sem = asyncio.Semaphore(_SEM_LIMIT)
    async with aiohttp.ClientSession() as session:
        all_klines = await asyncio.gather(
            *[_fetch_1h_klines(session, c["symbol"], sem) for c in pre]
        )

    # ── Step 4: analyse ───────────────────────────────────────────────────
    def _analyse(c: dict, klines: list) -> dict | None:
        if not isinstance(klines, list) or len(klines) < 25:
            return None
        try:
            closes = [float(k[4]) for k in klines]
            highs  = [float(k[2]) for k in klines]
            qvols  = [float(k[7]) for k in klines]
            cur    = closes[-1]
            if cur <= 0:
                return None

            ema20  = _ema(closes, 20)
            sp     = _slope_pct(closes[-12:], cur)

            # Hourly volume ratio: last 3h vs prev 20h
            rv = sum(qvols[-3:]) / 3.0
            bs = qvols[-23:-3]
            bv = sum(bs) / len(bs) if bs else rv
            vr = rv / bv if bv > 0 else 1.0

            # Lower highs count (bearish structure)
            h12 = highs[-12:]
            lh  = sum(1 for i in range(1, len(h12)) if h12[i] < h12[i - 1])

            # Below EMA20 %
            be = (ema20 - cur) / ema20 * 100.0 if ema20 > 0 else 0.0

            # RSI (14-period Wilder)
            rsi_vals = _calc_rsi(closes, 14)
            rsi_now  = rsi_vals[-1]

            # Divergence analysis
            div = _divergence(closes, rsi_vals, qvols)

            return {
                **c,
                "ema20":       ema20,
                "slope_pct":   sp,
                "vol_ratio":   round(vr, 2),
                "below_ema":   round(be, 2),
                "lower_highs": lh,
                "recent_qvol": rv,
                "rsi_now":     round(rsi_now, 1),
                **{f"div_{k}": v for k, v in div.items()},
            }
        except Exception:
            return None

    analysed = [r for c, k in zip(pre, all_klines) if (r := _analyse(c, k))]
    if not analysed:
        return "❌ تعذّر تحليل بيانات الـ 1h — حاول مرة أخرى"

    # ── Step 5: score ─────────────────────────────────────────────────────
    def _score(c: dict) -> float:
        return (
            min(c["vol_ratio"], 8.0)          * 0.30
            + min(abs(c["slope_pct"]) * 8, 4) * 0.20
            + min(c["below_ema"], 12.0)        * 0.10
            + c["lower_highs"]                 * 0.05
            + c["div_rsi_score"]               * 0.20  # RSI divergence
            + c["div_vol_score"]               * 0.15  # Volume divergence
        )

    # ── Step 6: adaptive passes ───────────────────────────────────────────
    # Pass 1 — strict: downtrend + BOTH divergences
    pass1 = [c for c in analysed
             if c["slope_pct"] < -0.05
             and c["div_rsi_div"] and c["div_vol_div"]
             and c["vol_ratio"] >= 1.2]

    if pass1:
        mode, result = "full_div", pass1
    else:
        # Pass 2 — either divergence
        pass2 = [c for c in analysed
                 if c["slope_pct"] < -0.03
                 and (c["div_rsi_div"] or c["div_vol_div"])
                 and c["vol_ratio"] >= 1.1]
        if pass2:
            mode, result = "one_div", pass2
        else:
            # Pass 3 — RSI score or vol score (partial divergence)
            pass3 = [c for c in analysed
                     if c["slope_pct"] < 0
                     and (c["div_rsi_score"] > 0.5 or c["div_vol_score"] > 0.8)]
            if pass3:
                mode, result = "partial_div", pass3
            else:
                # Pass 4 — downtrend + high volume only
                pass4 = [c for c in analysed
                         if c["slope_pct"] < -0.03 and c["vol_ratio"] >= 1.2]
                if pass4:
                    mode, result = "trend_vol", pass4
                else:
                    # Pass 5 — fallback: all downtrend
                    down = [c for c in analysed if c["slope_pct"] < 0]
                    mode, result = ("any_down", down) if down else ("vol_only", analysed)

    for c in result:
        c["score"] = _score(c)
    result.sort(key=lambda x: x["score"], reverse=True)
    top = result[:top_n]

    td = len([c for c in analysed if c["slope_pct"] < 0])
    tv = len([c for c in analysed if c["vol_ratio"] >= 1.5])
    rd = len([c for c in analysed if c["div_rsi_div"]])
    vd = len([c for c in analysed if c["div_vol_div"]])

    mode_labels = {
        "full_div":   ("🎯 *دايفرجنس مزدوج — RSI + فوليو + هابط ١ساعة*",
                       "_(أقوى إشارة: السعر بيهبط لكن RSI والحجم بيقولوا العكس)_"),
        "one_div":    ("⚡ *دايفرجنس جزئي + شارت هابط ١ساعة*",
                       "_(RSI أو فوليو بيديور — إشارة جيدة)_"),
        "partial_div":("🟡 *بداية دايفرجنس + هابط ١ساعة*",
                       "_(إشارة ضعيفة — راقب للتأكيد)_"),
        "trend_vol":  ("📉 *شارت هابط ١ساعة + فوليو مرتفع*",
                       "_(انحدار واضح مع حجم — بدون دايفرجنس كامل)_"),
        "any_down":   ("📉 *عملات هابطة على ١ساعة*",
                       "_(السوق هادئ — مرتبة بأقوى انحدار)_"),
        "vol_only":   ("🔥 *أعلى فوليو على ١ساعة*",
                       "_(السوق صاعد — أعلى نشاط حجم)_"),
    }
    ml, mn = mode_labels[mode]
    medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 30

    lines = [
        "⏱️ *مسح ١ ساعة — دايفرجنس RSI + فوليو + شارت هابط*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        f"  🔍 تحليل *{len(analysed)}* عملة من أصل top {len(top500)} حجماً",
        f"  📉 هابطة: *{td}*  ·  🔥 فوليو↑: *{tv}*  ·  📊 RSI div: *{rd}*  ·  💧 Vol div: *{vd}*",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "", ml, mn, "",
    ]

    for i, c in enumerate(top):
        vr   = c["vol_ratio"]
        sp   = c["slope_pct"]
        lh   = c["lower_highs"]
        be   = c["below_ema"]
        vs   = _vol_fmt(c["recent_qvol"])
        rn   = c["rsi_now"]
        bar  = _strength_bar(vr)
        rd_  = c["div_rsi_div"]
        vd_  = c["div_vol_div"]
        rl1  = c["div_rsi_low1"]
        rl2  = c["div_rsi_low2"]

        if vr >= 4.0:   vst = "🔥 ضخم"
        elif vr >= 2.5: vst = "⚡ قوي"
        elif vr >= 1.5: vst = "✅ واضح"
        elif vr >= 1.2: vst = "🟡 معتدل"
        else:           vst = "⚪ عادي"

        rsi_div_tag = "✅ RSI div" if rd_ else "⬜ RSI"
        vol_div_tag = "✅ Vol div" if vd_ else "⬜ Vol"
        rsi_line    = f"`{rl1:.0f}→{rl2:.0f}`" if rd_ else f"`{rn:.0f}`"

        tv = f"https://www.tradingview.com/chart/?symbol=MEXC:{c['symbol']}"
        lines.append(
            f"{medals[i]} *{c['token']}*   {vst}\n"
            f"     📉 ميل *{sp:+.3f}%/شمعة*  ·  تحت EMA20 *{be:.1f}%*  ·  قمم هابطة *{lh}/11*\n"
            f"     🔥 {vs}  ·  حجم/متوسط `{vr:.1f}x`  `{bar}`\n"
            f"     📊 RSI الآن: `{rn:.0f}`  ·  {rsi_div_tag} {rsi_line}  ·  {vol_div_tag}\n"
            f"     [📈 افتح في TradingView]({tv})"
        )
        if i < len(top) - 1:
            lines.append("")

    lines += [
        "", "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
        "_💡 دايفرجنس = السعر بيهبط لكن RSI/الحجم بيتحسن → إشارة انعكاس_",
        "_⚠️ تحليل تقني فقط · ليس توصية استثمارية_",
    ]
    return "\n".join(lines)
