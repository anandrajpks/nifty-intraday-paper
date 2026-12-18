"""Extra information for the dashboard. Reads the ledger and stored candles only: it changes no rule and no record."""
import numpy as np
import pandas as pd
import strategy as S

PRACTICE_DAYS = 5                       # days before the test shown on the chart, clearly marked and never counted


def _r(v, n=2):
    return None if v is None or pd.isna(v) else round(float(v), n)


def trade_details(ledger, f, daily):
    """What the rules saw at entry and exit, and how far the index ran for and against each trade."""
    vix = daily.vix.dropna()
    days = pd.DatetimeIndex(f.index.normalize().unique())
    out = []
    for t in ledger.to_dict("records"):
        a, b = pd.Timestamp(t["entry_time"]), pd.Timestamp(t["exit_time"])
        d = dict(t)
        p0, p1 = t.get("model_entry"), t.get("model_exit")
        if p0 is not None and p1 is not None and not (pd.isna(p0) or pd.isna(p1)):      # display only: how the net rupees are made up
            lot, pr = S.CFG["lot_size"], S.CFG["pricing"]
            v0, v1 = p0 * lot, p1 * lot
            brok, exch = 2 * pr["brokerage_per_order"], pr["exchange_txn"] * (v0 + v1)
            d.update(gross=_r((p1 - p0) * lot), slippage=_r(sum(max(pr["slippage_min_points"], pr["slippage_pct"] * x) for x in (p0, p1)) * lot),
                     charges=_r(S.fees(p0, True) + S.fees(p1, False)), c_brok=_r(brok), c_stt=_r(pr["stt_sell"] * v1), c_exch=_r(exch),
                     c_stamp=_r(pr["stamp_buy"] * v0), c_gst=_r(pr["gst"] * (brok + exch)), c_sebi=_r((v0 + v1) * 10 / 1e7, 3))
        if a in f.index and b in f.index:
            e, x = f.loc[a], f.loc[b]
            sign = 1 if t["side"] == "CALL" else -1
            held = f[(f.index > a) & (f.index <= b)]
            up = (held.high.max() if sign == 1 else held.low.min()) if len(held) else e.close
            dn = (held.low.min() if sign == 1 else held.high.max()) if len(held) else e.close
            level, band = (e.r1, e.bb_up) if sign == 1 else (e.s1, e.bb_lo)
            before = vix[vix.index < a.normalize()]
            d.update(
                minutes=int((b - a).total_seconds() // 60), weekday=a.day_name()[:3],
                days_to_expiry=int((pd.Timestamp(t["expiry"]) - a.normalize()).days),
                vix=_r(before.iloc[-1] * 100) if len(before) else None,
                mfe=_r(max(sign * (up - e.close), 0)), mae=_r(max(-sign * (dn - e.close), 0)),
                e_close=_r(e.close), e_st=_r(e.st_line), e_rsi=_r(e.rsi), e_level=_r(level), e_band=_r(band),
                x_close=_r(x.close), x_st=_r(x.st_line), x_rsi=_r(x.rsi), x_trend="UP" if x.st == 1 else "DOWN",
                ok_trend=bool(e.st == sign), ok_rsi=bool(e.rsi > 70 if sign == 1 else e.rsi < 30),
                ok_level=bool(sign * (e.close - level) > 0), ok_band=bool(sign * (e.close - band) > 0))
        out.append(d)
    return out


def day_log(candles, f, daily, recorded, ledger, start):
    """One line for every stored day of the test, including the days with no trade and why."""
    done = {r["date"]: r for r in recorded.to_dict("records")} if len(recorded) else {}
    all_days = pd.DatetimeIndex(candles.index.normalize().unique())
    out = []
    for day in all_days[all_days >= start]:
        key, x = f"{day:%Y-%m-%d}", f[f.index.normalize() == day]
        mine = ledger[ledger.date == key] if len(ledger) else ledger
        r1, s1 = x.r1.iloc[0], x.s1.iloc[0]
        calls, puts = int(x.call_signal.sum()), int(x.put_signal.sum())
        expiry = S.is_expiry(day, all_days)
        if key not in done:
            why = "Not recorded yet"
        elif expiry:
            why = "Expiry day: no trading by rule"
        elif len(mine):
            why = ""
        elif x.close.max() <= r1 and x.close.min() >= s1:
            why = "Price never closed above R1 or below S1"
        elif x.rsi.max() <= 70 and x.rsi.min() >= 30:
            why = "RSI never went above 70 or below 30"
        elif not calls and not puts:
            why = "The four conditions never met on the same candle"
        else:
            why = "Signal only after 15:00 (no new entry)"
        out.append(dict(date=key, recorded=key in done, expiry=bool(expiry), candles=int(len(x)), trades=int(len(mine)),
                        pnl=_r(mine.model_pnl.sum()) if len(mine) else 0, open=_r(x.open.iloc[0]), high=_r(x.high.max()),
                        low=_r(x.low.min()), close=_r(x.close.iloc[-1]), r1=_r(r1), s1=_r(s1),
                        rsi_max=_r(x.rsi.max(), 1), rsi_min=_r(x.rsi.min(), 1), call_candles=calls, put_candles=puts, why=why))
    return out


def charts(candles, f, daily, start):
    """Candles with indicator lines for each test day, plus a few practice days from before the test."""
    days = pd.DatetimeIndex(candles.index.normalize().unique())
    keep = list(days[days < start][-PRACTICE_DAYS:]) + list(days[days >= start])
    if not keep:
        return {}
    practice = S.run(f, daily.vix.dropna(), start=keep[0])
    out = {}
    for day in keep:
        x, key = f[f.index.normalize() == day], f"{day:%Y-%m-%d}"
        mine = practice[practice.date == key] if len(practice) else practice
        out[key] = dict(
            practice=bool(day < start), r1=_r(x.r1.iloc[0]), s1=_r(x.s1.iloc[0]),
            bars=[[f"{i:%H:%M}", _r(b.open), _r(b.high), _r(b.low), _r(b.close), _r(b.st_line), int(b.st), _r(b.rsi, 1),
                   _r(b.bb_up), _r(b.bb_lo)] for i, b in zip(x.index, x.itertuples())],
            trades=[dict(side=t.side, entry=f"{t.entry_time:%H:%M}", exit=f"{t.exit_time:%H:%M}", points=_r(t.points))
                    for t in mine.itertuples()])
    return out
