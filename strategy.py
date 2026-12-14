"""The rules. backtest.py and paper.py both use this file, so they cannot drift apart. Places no orders.

5-minute Nifty candles, acting only on a candle close:
  CALL: SuperTrend(10,3) up,   RSI(14) above 70, close above daily pivot R1, close above upper Bollinger (20,2)
  PUT : SuperTrend(10,3) down, RSI(14) below 30, close below daily pivot S1, close below lower Bollinger (20,2)
  Buy the current-week option 200 points in the money. Exit when SuperTrend flips, or at 15:15.
  No entry after 15:00. No trade on expiry day. After a failed trade another is allowed (up to the daily limit);
  after a winning trade, stop for the day.
"""
import json, math, os
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "config.json")))
TUESDAY_FROM = pd.Timestamp("2025-09-01")          # weekly expiry: Thursday before this, Tuesday after
LAST_ENTRY, SQUARE_OFF = "15:00", "15:15"          # candle CLOSE times


# ------------------------------------------------------------ indicators -----------------------------------------------------
def atr(c, n):
    pc = c.close.shift(1)
    tr = pd.concat([c.high - c.low, (c.high - pc).abs(), (c.low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def supertrend(c, n=10, mult=3.0):
    """Returns (direction +1/-1, line) for each candle."""
    a, mid = atr(c, n), (c.high + c.low) / 2
    up, lo, close = (mid + mult * a).values.copy(), (mid - mult * a).values.copy(), c.close.values
    d = np.ones(len(c), int)
    for i in range(1, len(c)):
        if not (up[i] < up[i - 1] or close[i - 1] > up[i - 1]):
            up[i] = up[i - 1]
        if not (lo[i] > lo[i - 1] or close[i - 1] < lo[i - 1]):
            lo[i] = lo[i - 1]
        d[i] = 1 if close[i] > up[i - 1] else (-1 if close[i] < lo[i - 1] else d[i - 1])
    return d, np.where(d == 1, lo, up)


def prepare(candles, daily):
    """candles: 5-minute bars indexed by CLOSE time. daily: official high/low/close by date."""
    c = candles
    day = c.index.normalize()
    ch = c.close.diff()
    gain = ch.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-ch.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    mid, sd = c.close.rolling(20).mean(), c.close.rolling(20).std(ddof=0)
    # pivot levels from the last COMPLETED daily bar before each day
    d = daily[["high", "low", "close"]].sort_index()
    pos = d.index.searchsorted(day, side="left") - 1
    p = d.iloc[np.maximum(pos, 0)]
    pp = (p.high.values + p.low.values + p.close.values) / 3
    st, line = supertrend(c)
    f = c.assign(st=st, st_line=line, rsi=100 - 100 / (1 + gain / loss), bb_up=mid + 2 * sd, bb_lo=mid - 2 * sd,
                 r1=np.where(pos >= 0, 2 * pp - p.low.values, np.nan), s1=np.where(pos >= 0, 2 * pp - p.high.values, np.nan))
    f["call_signal"] = (f.st == 1) & (f.rsi > 70) & (f.close > f.r1) & (f.close > f.bb_up)
    f["put_signal"] = (f.st == -1) & (f.rsi < 30) & (f.close < f.s1) & (f.close < f.bb_lo)
    return f


# -------------------------------------------------------------- calendar -------------------------------------------------------
def is_expiry(day, trading_days=None):
    """Is this date the weekly expiry? A holiday on the expiry weekday moves it to the previous trading day."""
    day = pd.Timestamp(day).normalize()
    holidays = {pd.Timestamp(x) for x in CFG["holidays"]}
    monday = day - pd.Timedelta(days=day.weekday())
    planned = monday + pd.Timedelta(days=1 if monday >= TUESDAY_FROM else 3)
    e = planned
    while e >= monday:
        closed = e in holidays or (trading_days is not None and len(trading_days) and
                                   e <= trading_days.max() and e not in trading_days)
        if not closed:
            break
        e -= pd.Timedelta(days=1)
    return day == e


def expiry_on_or_after(day, trading_days=None):
    d = pd.Timestamp(day).normalize()
    for _ in range(15):
        if is_expiry(d, trading_days):
            return d
        d += pd.Timedelta(days=1)
    return d


# ---------------------------------------------------------- option pricing ------------------------------------------------------
def _N(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def black(F, K, T, iv, call):
    if T <= 0:
        return max(F - K, 0) if call else max(K - F, 0)
    d1 = (math.log(F / K) + 0.5 * iv * iv * T) / (iv * math.sqrt(T))
    d2 = d1 - iv * math.sqrt(T)
    df = math.exp(-CFG["pricing"]["risk_free"] * T)
    return df * (F * _N(d1) - K * _N(d2)) if call else df * (K * _N(-d2) - F * _N(-d1))


def fees(price, buying):
    p, value = CFG["pricing"], price * CFG["lot_size"]
    txn = p["exchange_txn"] * value
    tax = (p["stamp_buy"] if buying else p["stt_sell"]) * value
    return p["brokerage_per_order"] + txn + tax + p["gst"] * (p["brokerage_per_order"] + txn)


def strike_for(side, spot):
    atm = int(round(spot / 50) * 50)
    return atm - CFG["strike_itm_points"] if side == "CALL" else atm + CFG["strike_itm_points"]


def price_trade(t, vix, trading_days=None, slip=1.0, decay_mult=1.0):
    """Modelled entry and exit premium and rupee result for one lot. vix: daily close as a fraction."""
    p, call = CFG["pricing"], t["side"] == "CALL"
    day = t["entry_time"].normalize()
    end = expiry_on_or_after(day, trading_days) + pd.Timedelta(hours=15.5)
    iv = float(vix[vix.index < day].iloc[-1]) * p["iv_over_vix_call" if call else "iv_over_vix_put"]
    T0, T1 = [(end - x).total_seconds() / (365 * 86400) for x in (t["entry_time"], t["exit_time"])]
    p0 = black(t["entry_index"], t["strike"], T0, iv, call)
    p1 = black(t["exit_index"], t["strike"], T1, iv, call)
    held = (t["exit_time"] - t["entry_time"]).total_seconds() / (6.25 * 3600)
    p1 = max(p1 - decay_mult * p["extra_decay_call_per_day" if call else "extra_decay_put_per_day"] * held, 0.05)
    lot = CFG["lot_size"]
    cost = slip * sum(max(p["slippage_min_points"], p["slippage_pct"] * x) for x in (p0, p1)) * lot
    pnl = (p1 - p0) * lot - cost - fees(p0, True) - fees(p1, False)
    return round(p0, 2), round(p1, 2), round(pnl, 2)


# -------------------------------------------------------------- engine -----------------------------------------------------------
def run(f, vix, start=None, live_day=None, **price_kw):
    """Walk the candles. A trade still running on live_day is returned with status OPEN."""
    hhmm = f.index.strftime("%H:%M")
    days = f.index.normalize()
    trading_days = pd.DatetimeIndex(days.unique())
    expiry = {d: is_expiry(d, trading_days) for d in trading_days}
    call, put, st, close = f.call_signal.values, f.put_signal.values, f.st.values, f.close.values
    out, i, n, count, won, today = [], 0, len(f), 0, False, None
    while i < n:
        d = days[i]
        if d != today:
            today, count, won = d, 0, False
        if (not (call[i] or put[i]) or hhmm[i] > LAST_ENTRY or (start is not None and d < start)
                or (CFG["skip_expiry_day"] and expiry[d]) or count >= CFG["max_trades_per_day"]
                or (CFG["stop_after_winning_trade"] and won)):
            i += 1
            continue
        side, sign = ("CALL", 1) if call[i] else ("PUT", -1)
        j, reason = i + 1, None
        while j < n and days[j] == d:
            if st[j] != sign:
                reason = "SuperTrend flipped"
                break
            if hhmm[j] >= SQUARE_OFF:
                reason = "3:15 square-off"
                break
            j += 1
        status = "CLOSED"
        if reason is None:                              # ran out of candles
            j -= 1
            if live_day is not None and d == live_day:
                status, reason = "OPEN", "still running"
            elif j == i:
                i += 1
                continue
            else:
                reason = "last candle of day"
        count += 1
        t = dict(trade_id=f"{f.index[i]:%Y%m%d-%H%M}-{side}", date=f"{d:%Y-%m-%d}", side=side, number_today=count,
                 entry_time=f.index[i], exit_time=f.index[j], entry_index=round(float(close[i]), 2),
                 exit_index=round(float(close[j]), 2), strike=strike_for(side, close[i]),
                 points=round(float(sign * (close[j] - close[i])), 2), reason=reason, status=status,
                 expiry=f"{expiry_on_or_after(d, trading_days):%Y-%m-%d}")
        t["model_entry"], t["model_exit"], t["model_pnl"] = price_trade(t, vix, trading_days, **price_kw)
        out.append(t)
        won = t["points"] > 0
        if status == "OPEN":
            break
        i = max(j, i) + 1
    return pd.DataFrame(out)
