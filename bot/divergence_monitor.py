"""
RSI Divergence Monitor — 15-minute timeframe
Watches top 200 MEXC USDT pairs continuously.
Fires BUY alert on bullish RSI divergence.
Fires SELL alert when RSI crosses 75 (overbought).
No stop loss.
"""
import asyncio
import logging
from datetime import datetime, timezone

import aiohttp

logger = logging.getLogger(__name__)

MEXC_REST  = "https://api.mexc.com"
_SEM_LIMIT = 30


def _fmt(v: float) -> str:
    if v >= 1000:  return f"{v:,.2f}"
    if v >= 1:     return f"{v:.4f}"
    return f"{v:.6f}"


def _vol_fmt(v: float) -> str:
    if v >= 1_000_000_000: return f"{v/1e9:.2f}B"
    if v >= 1_000_000:     return f"{v/1e6:.2f}M"
    return f"{v/1e3:.0f}K"


def _calc_rsi(closes: list, period: int = 14) -> list:
    """Wilder's smoothing RSI. Returns list same length as closes."""
    n = len(closes)
    if n <= period:
        return [50.0] * n

    rsi = [50.0] * period

    deltas = [closes[i + 1] - closes[i] for i in range(period)]
    avg_g = sum(d for d in deltas if d > 0) / period
    avg_l = sum(-d for d in deltas if d < 0) / period

    rs = avg_g / avg_l if avg_l > 0 else 100.0
    rsi.append(100.0 - 100.0 / (1.0 + rs))

    for i in range(period, n - 1):
        d = closes[i + 1] - closes[i]
        avg_g = (avg_g * (period - 1) + max(d, 0.0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0.0)) / period
        rs = avg_g / avg_l if avg_l > 0 else 100.0
        rsi.append(100.0 - 100.0 / (1.0 + rs))

    return rsi


def _bullish_divergence(closes: list, rsi: list) -> tuple[bool, float, float, float, float]:
    """
    Detect bullish RSI divergence over last 24 candles (two windows of 12).

    Condition:
        price makes LOWER low  →  newer low < older low
        RSI   makes HIGHER low →  RSI at newer low > RSI at older low + 1.5

    Returns (found, price_lo1, price_lo2, rsi_lo1, rsi_lo2)
    """
    if len(closes) < 24:
        return False, 0.0, 0.0, 50.0, 50.0

    c1 = closes[-24:-12];  c2 = closes[-12:]
    r1 = rsi[-24:-12];     r2 = rsi[-12:]

    i1 = c1.index(min(c1));  i2 = c2.index(min(c2))
    plo1, plo2 = c1[i1], c2[i2]
    rlo1, rlo2 = r1[i1], r2[i2]

    found = (plo2 < plo1 * 0.998) and (rlo2 > rlo1 + 1.5)
    return found, plo1, plo2, rlo1, rlo2


class DivergenceMonitor:
    """
    Runs a background asyncio task that scans top-200 MEXC USDT pairs
    on 15-minute candles every 5 minutes.

    On bullish RSI divergence  → sends entry alert with suggested price.
    When RSI ≥ 75 (overbought) → sends exit alert for active signals.
    """

    SCAN_INTERVAL = 300   # seconds between full scans
    TOP_N         = 200
    RSI_EXIT      = 75.0

    def __init__(self, notify_fn):
        """
        notify_fn: async callable(text: str) — Telegram sender
        """
        self._notify   = notify_fn
        self._task     = None
        self._running  = False
        # symbol → {entry_price, entry_time, rsi_entry, rsi_lo1, rsi_lo2}
        self._signals: dict[str, dict] = {}
        self._last_rsi: dict[str, float] = {}
        self._scan_count = 0

    # ── Public interface ──────────────────────────────────────────────────────

    @property
    def is_running(self) -> bool:
        return self._running

    def signal_count(self) -> int:
        return len(self._signals)

    def get_signals(self) -> dict:
        return dict(self._signals)

    def get_rsi(self, symbol: str) -> float:
        return self._last_rsi.get(symbol, 0.0)

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info("DivergenceMonitor started — top %d, interval %ds",
                    self.TOP_N, self.SCAN_INTERVAL)

    async def stop(self) -> None:
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        logger.info("DivergenceMonitor stopped")

    # ── Internal loop ─────────────────────────────────────────────────────────

    async def _loop(self) -> None:
        await self._notify(
            "📊 *مراقبة دايفرجنس RSI ١٥د — بدأت* ✅\n"
            "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
            f"🔍 عملات مراقبة:  *{self.TOP_N}*\n"
            f"📐 الفريم:         *١٥ دقيقة*\n"
            f"🎯 الدخول:        دايفرجنس RSI صاعد\n"
            f"🚪 الخروج:        RSI ≥ *{self.RSI_EXIT:.0f}* (تشبع شرائي)\n"
            f"⛔ ستوب لوز:      *لا يوجد*\n"
            f"⏱️ تفحص كل:       *{self.SCAN_INTERVAL // 60} دقائق*\n"
            "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
            "_سيصلك تنبيه فور اكتشاف دايفرجنس_"
        )

        while self._running:
            try:
                await self._scan()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error("DivergenceMonitor._scan error: %s", exc)

            # Interruptible sleep
            for _ in range(self.SCAN_INTERVAL // 5):
                if not self._running:
                    break
                await asyncio.sleep(5)

    # ── Data fetchers ─────────────────────────────────────────────────────────

    async def _fetch_top200(self) -> list[dict]:
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(
                    f"{MEXC_REST}/api/v3/ticker/24hr",
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    tickers = await resp.json()
        except Exception as exc:
            logger.error("fetch_top200 error: %s", exc)
            return []

        if not isinstance(tickers, list):
            return []

        parsed = []
        for t in tickers:
            sym = t.get("symbol", "")
            if not sym.endswith("USDT"):
                continue
            try:
                price = float(t.get("lastPrice", 0) or 0)
                vol   = float(t.get("quoteVolume", 0) or 0)
                chg   = float(t.get("priceChangePercent", 0) or 0)
            except (ValueError, TypeError):
                continue
            if price <= 0 or vol < 10_000:
                continue
            parsed.append({
                "symbol": sym,
                "token":  sym.replace("USDT", ""),
                "price":  price,
                "vol":    vol,
                "chg":    chg,
            })

        parsed.sort(key=lambda x: x["vol"], reverse=True)
        return parsed[:self.TOP_N]

    async def _fetch_15m(
        self,
        session: aiohttp.ClientSession,
        symbol: str,
        sem: asyncio.Semaphore,
    ) -> list:
        """MEXC 15m candles. Fields: [open_time,open,high,low,close,base_vol,close_time,quote_vol]"""
        async with sem:
            try:
                async with session.get(
                    f"{MEXC_REST}/api/v3/klines",
                    params={"symbol": symbol, "interval": "15m", "limit": 50},
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    data = await resp.json()
                return data if isinstance(data, list) else []
            except Exception:
                return []

    # ── Core scan ─────────────────────────────────────────────────────────────

    async def _scan(self) -> None:
        self._scan_count += 1
        coins = await self._fetch_top200()
        if not coins:
            logger.warning("DivergenceMonitor: empty ticker list")
            return

        sem = asyncio.Semaphore(_SEM_LIMIT)
        async with aiohttp.ClientSession() as session:
            all_klines = await asyncio.gather(
                *[self._fetch_15m(session, c["symbol"], sem) for c in coins]
            )

        entry_alerts = []
        exit_alerts  = []

        for coin, klines in zip(coins, all_klines):
            if not isinstance(klines, list) or len(klines) < 25:
                continue

            sym = coin["symbol"]

            try:
                closes  = [float(k[4]) for k in klines]
                cur     = closes[-1]
                if cur <= 0:
                    continue

                rsi_all  = _calc_rsi(closes, 14)
                rsi_now  = rsi_all[-1]
                self._last_rsi[sym] = rsi_now

                # ── Exit check for active signals ──────────────────────
                if sym in self._signals and rsi_now >= self.RSI_EXIT:
                    sig = self._signals.pop(sym)
                    gain = (cur - sig["entry_price"]) / sig["entry_price"] * 100
                    exit_alerts.append({
                        **coin,
                        "cur_price":    cur,
                        "entry_price":  sig["entry_price"],
                        "rsi_now":      rsi_now,
                        "rsi_entry":    sig["rsi_entry"],
                        "gain_pct":     gain,
                        "rsi_lo1":      sig["rsi_lo1"],
                        "rsi_lo2":      sig["rsi_lo2"],
                    })
                    continue

                # ── Already tracked — skip divergence re-check ─────────
                if sym in self._signals:
                    continue

                # ── Detect bullish RSI divergence ──────────────────────
                found, plo1, plo2, rlo1, rlo2 = _bullish_divergence(closes, rsi_all)

                if found:
                    self._signals[sym] = {
                        "entry_price": cur,
                        "entry_time":  datetime.now(tz=timezone.utc),
                        "rsi_entry":   rsi_now,
                        "rsi_lo1":     rlo1,
                        "rsi_lo2":     rlo2,
                        "plo1":        plo1,
                        "plo2":        plo2,
                    }
                    entry_alerts.append({
                        **coin,
                        "rsi_now":  rsi_now,
                        "rsi_lo1":  rlo1,
                        "rsi_lo2":  rlo2,
                        "plo1":     plo1,
                        "plo2":     plo2,
                    })

            except Exception as exc:
                logger.debug("DivergenceMonitor analyse %s: %s", sym, exc)

        # ── Send exit alerts ───────────────────────────────────────────
        for sig in exit_alerts:
            icon = "✅" if sig["gain_pct"] >= 0 else "⚠️"
            tv   = f"https://www.tradingview.com/chart/?symbol=MEXC:{sig['symbol']}"
            await self._notify(
                f"🚨 *إشارة خروج — {sig['token']}*\n"
                f"▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
                f"🚪 RSI وصل التشبع الشرائي\n"
                f"📊 RSI الآن:   `{sig['rsi_now']:.1f}` ≥ {self.RSI_EXIT:.0f}\n"
                f"─────────────────────────\n"
                f"💰 سعر الدخول: `${_fmt(sig['entry_price'])}`\n"
                f"💹 السعر الآن: `${_fmt(sig['cur_price'])}`\n"
                f"{icon} تغيّر السعر: `{sig['gain_pct']:+.2f}%`\n"
                f"─────────────────────────\n"
                f"[📈 TradingView]({tv})\n"
                f"_⚠️ تحليل تقني فقط · ليس توصية_"
            )

        # ── Send entry alerts ──────────────────────────────────────────
        for sig in entry_alerts:
            tv = f"https://www.tradingview.com/chart/?symbol=MEXC:{sig['symbol']}"
            await self._notify(
                f"🎯 *إشارة دخول — دايفرجنس RSI ١٥د*\n"
                f"▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
                f"🪙 *{sig['token']}*\n"
                f"─────────────────────────\n"
                f"📊 *دايفرجنس RSI صاعد:*\n"
                f"  السعر  `${_fmt(sig['plo1'])}` ← `${_fmt(sig['plo2'])}` *(أدنى)* 📉\n"
                f"  RSI    `{sig['rsi_lo1']:.1f}` → `{sig['rsi_lo2']:.1f}` *(أعلى)* 📈✅\n"
                f"─────────────────────────\n"
                f"🟢 *سعر الدخول:* `${_fmt(sig['price'])}`\n"
                f"📊 RSI الحالي:   `{sig['rsi_now']:.1f}`\n"
                f"📈 حجم ٢٤ساعة:  {_vol_fmt(sig['vol'])}\n"
                f"─────────────────────────\n"
                f"🚪 *الخروج:* RSI ≥ {self.RSI_EXIT:.0f} (تشبع شرائي)\n"
                f"⛔ ستوب لوز: لا يوجد\n"
                f"─────────────────────────\n"
                f"[📈 افتح في TradingView]({tv})\n"
                f"_⚠️ تحليل تقني فقط · ليس توصية_"
            )

        logger.info(
            "DivScan #%d — checked %d coins — new=%d exits=%d active=%d",
            self._scan_count, len(coins),
            len(entry_alerts), len(exit_alerts), len(self._signals),
        )


# ── Module-level singleton ────────────────────────────────────────────────────

_monitor: "DivergenceMonitor | None" = None


def init_monitor(notify_fn) -> "DivergenceMonitor":
    global _monitor
    _monitor = DivergenceMonitor(notify_fn)
    return _monitor


def get_monitor() -> "DivergenceMonitor | None":
    return _monitor
