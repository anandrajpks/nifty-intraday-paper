"""Forward (paper) test of the SAME rules on Bank Nifty and Sensex, beside the Nifty test. Places no orders.

  python indices.py             record finished days from the captured candles, rebuild docs/indices.json
  python indices.py selftest    replay stored candles from an earlier start in a temporary folder (no internet)

Signals come from strategy.py unchanged (SuperTrend 10,3 + RSI 14 + daily pivot R1/S1 + Bollinger 20,2, 5-minute closes, exit on SuperTrend
flip or 15:15, no entry after 15:00, up to 5 trades a day, stop after a winning trade). The only differences from the Nifty test:
  * each index skips ITS OWN expiry day: Sensex weekly (Thursday from Sep 2025), Bank Nifty monthly (last Tuesday from Sep 2025; it has no weeklies);
  * the record is in INDEX POINTS and percent. Yahoo has no option prices, so there is no modelled rupee result. Write the real premiums you
    paid and got in data/<index>/real_fills.csv and the page shows your real rupees.
Reads data/extra/<index>_5m.csv and _1d.csv (written by capture.py). Never touches the Nifty ledger, config.json or strategy.py.
"""
import json, os, shutil, sys, tempfile
import numpy as np
import pandas as pd
import strategy as S

HERE = S.HERE
DATA = os.path.join(HERE, "data")
DOCS = os.path.join(HERE, "docs")
CFG = json.load(open(os.path.join(HERE, "indices_config.json")))
FINAL_AFTER, MIN_CANDLES = "15:45", 70
SW_THU = pd.Timestamp("2025-09-01")


def now_ist():
    return pd.Timestamp.now(tz="Asia/Kolkata").tz_localize(None)


def holidays():
    return {pd.Timestamp(x) for x in S.CFG["holidays"]}


def _shift_back(e, lo, trading_days):
    hol = holidays()
    while e >= lo:
        gone = e in hol or (trading_days is not None and len(trading_days) and e <= trading_days.max() and e not in trading_days)
        if not gone:
            break
        e -= pd.Timedelta(days=1)
    return e


def sensex_expiry_on_or_after(day, trading_days=None):
    day = pd.Timestamp(day).normalize()
    while True:
        monday = day - pd.Timedelta(days=day.weekday())
        e = _shift_back(monday + pd.Timedelta(days=3 if monday >= SW_THU else 4), monday, trading_days)
        if e >= day:
            return e
        day = monday + pd.Timedelta(days=7)


def sensex_is_expiry(day, trading_days=None):
    return pd.Timestamp(day).normalize() == sensex_expiry_on_or_after(day, trading_days)


def _last_weekday(year, month, weekday):
    d = pd.Timestamp(year=year, month=month, day=1) + pd.offsets.MonthEnd(0)
    return d - pd.Timedelta(days=(d.weekday() - weekday) % 7)


def banknifty_expiry_on_or_after(day, trading_days=None):
    day = pd.Timestamp(day).normalize()
    for k in range(3):
        m = day + pd.DateOffset(months=k)
        planned = _last_weekday(m.year, m.month, 1 if planned_tuesday(m) else 3)
        e = _shift_back(planned, planned.replace(day=1), trading_days)
        if e >= day:
            return e
    raise ValueError("no expiry found")


def planned_tuesday(m):
    return pd.Timestamp(year=m.year, month=m.month, day=1) >= pd.Timestamp("2025-09-01")


def banknifty_is_expiry(day, trading_days=None):
    return pd.Timestamp(day).normalize() == banknifty_expiry_on_or_after(day, trading_days)


EXPIRY = {"banknifty": (banknifty_is_expiry, banknifty_expiry_on_or_after), "sensex": (sensex_is_expiry, sensex_expiry_on_or_after)}


def read(path, **kw):
    return pd.read_csv(path, **kw) if os.path.exists(path) and os.path.getsize(path) else pd.DataFrame()


def load(name, data=DATA):
    c = read(os.path.join(data, "extra", f"{name}_5m.csv"), parse_dates=["time"], index_col="time")
    d = read(os.path.join(data, "extra", f"{name}_1d.csv"), parse_dates=["date"], index_col="date")
    if len(c):
        c = c[["open", "high", "low", "close"]].between_time("09:20", "15:30")
    if len(d):
        d = d[["high", "low", "close"]].dropna()
    return c, d


def run_rules(name, candles, daily, start, live_day=None):
    """Same S.run as the Nifty test, with this index's own expiry calendar. Pricing columns are Nifty's and are dropped."""
    S.is_expiry = EXPIRY[name][0]
    f = S.prepare(candles, daily)
    t = S.run(f, pd.Series(0.15, index=daily.index), start=start, live_day=live_day)
    if len(t):
        t = t[["trade_id", "date", "side", "number_today", "entry_time", "exit_time", "entry_index", "exit_index", "points", "reason", "status"]].copy()
        t["pct"] = (t.points / t.entry_index * 100).round(3)
        t["minutes"] = ((pd.to_datetime(t.exit_time) - pd.to_datetime(t.entry_time)).dt.total_seconds() // 60).astype(int)
    return f, t


def fees(price, lot, buying):
    p = S.CFG["pricing"]
    v = price * lot
    txn = p["exchange_txn"] * v
    return p["brokerage_per_order"] + txn + (p["stamp_buy"] if buying else p["stt_sell"]) * v + p["gst"] * (p["brokerage_per_order"] + txn)


def contract_hint(name, side, spot, day, trading_days):
    c = CFG[name]
    exp = EXPIRY[name][1](day, trading_days)
    kind = "CE" if side == "CALL" else "PE"
    step = c["strike_step"]
    atm = int(round(spot / step) * step)
    if name == "sensex":
        return f"{exp:%d %b} {kind}: the strike whose premium is nearest Rs {c['target_premium']} (about {atm} {kind} is at the money; deeper in the money costs more)"
    want = spot * (1 - c["itm_fraction"]) if side == "CALL" else spot * (1 + c["itm_fraction"])
    itm = int(round(want / step) * step)
    return f"monthly {exp:%d %b} {itm} {kind} (about {c['itm_fraction'] * 100:.1f}% in the money; no option-price test exists for this index)"


def record(name, candles, daily, now, data=DATA):
    folder = os.path.join(data, name)
    os.makedirs(folder, exist_ok=True)
    start = pd.Timestamp(CFG[name]["forward_start"])
    days_log, ledger = read(os.path.join(folder, "days.csv"), dtype={"date": str}), read(os.path.join(folder, "trades.csv"))
    done = set(days_log.date) if len(days_log) else set()
    all_days = list(candles.index.normalize().unique())
    problems, preview = [], pd.DataFrame()
    if not len(candles) or not len(daily):
        return None, preview, [f"{name}: no captured data yet"]
    f, trades = run_rules(name, candles, daily, start, live_day=now.normalize())
    new_days, new_trades = [], []
    for i, day in enumerate(all_days):
        key = f"{day:%Y-%m-%d}"
        if day < start or key in done:
            continue
        x = candles[candles.index.normalize() == day]
        todays = trades[trades.date == key] if len(trades) else trades
        final = day < now.normalize() or now.strftime("%H:%M") >= FINAL_AFTER
        if not final:
            preview = todays
            continue
        prev = all_days[i - 1] if i else None
        if prev is None or prev not in daily.index:
            problems.append(f"{name} {key}: previous day's daily bar is missing, so the pivot would be wrong. Not recorded.")
            continue
        if len(x) < MIN_CANDLES or x.index[-1].strftime("%H:%M") < S.SQUARE_OFF:
            problems.append(f"{name} {key}: only {len(x)} of 75 candles. Not recorded; it will be retried.")
            continue
        exp = EXPIRY[name][0](day, pd.DatetimeIndex(all_days))
        new_days.append(dict(date=key, candles=len(x), trades=len(todays), expiry_day=int(exp), recorded_at=f"{now:%Y-%m-%d %H:%M}"))
        if len(todays):
            new_trades.append(todays)
    if new_days:
        pd.concat([days_log, pd.DataFrame(new_days)]).to_csv(os.path.join(folder, "days.csv"), index=False)
    if new_trades:
        t = pd.concat(new_trades)
        for col in ("entry_time", "exit_time"):
            t[col] = pd.to_datetime(t[col]).dt.strftime("%Y-%m-%d %H:%M")
        t["contract"] = [contract_hint(name, r.side, r.entry_index, pd.Timestamp(r.date), pd.DatetimeIndex(all_days)) for r in t.itertuples()]
        pd.concat([ledger, t]).drop_duplicates("trade_id", keep="first").to_csv(os.path.join(folder, "trades.csv"), index=False)
    return f, preview, problems


def clean(v):
    if isinstance(v, (float, np.floating)):
        return None if np.isnan(v) else round(float(v), 3)
    if isinstance(v, (np.integer, np.bool_)):
        return int(v)
    if isinstance(v, pd.Timestamp):
        return f"{v:%Y-%m-%d %H:%M}"
    return v


def records(t):
    return [{k: clean(v) for k, v in r.items()} for r in t.to_dict("records")]


def summarize(t, pts="points", pct="pct"):
    if not len(t):
        return dict(trades=0)
    p, eq = t[pts], t[pts].cumsum()
    return dict(trades=int(len(t)), win_pct=round(float(100 * (p > 0).mean()), 1), points=round(float(p.sum()), 1), avg_pct=round(float(t[pct].mean()), 3),
                best=round(float(p.max()), 1), worst=round(float(p.min()), 1), worst_fall_points=round(float((eq - eq.cummax().clip(lower=0)).min()), 1))


def publish(results, nifty, now, data=DATA, docs=DOCS):
    out = {"updated": f"{now:%Y-%m-%d %H:%M} IST", "indices": {}}
    for name, (f, preview, problems) in results.items():
        c = CFG[name]
        folder = os.path.join(data, name)
        ledger, days, fills = read(os.path.join(folder, "trades.csv")), read(os.path.join(folder, "days.csv")), read(os.path.join(folder, "real_fills.csv"))
        if len(ledger):
            ledger["real_entry"], ledger["real_exit"], ledger["real_pnl"] = np.nan, np.nan, np.nan
            for r in (fills.dropna(subset=["trade_id", "entry_premium", "exit_premium"]).itertuples() if len(fills) else []):
                m = ledger.trade_id == r.trade_id
                if not m.any():
                    problems.append(f"{name} real_fills.csv: no trade called {r.trade_id}")
                    continue
                a, b = float(r.entry_premium), float(r.exit_premium)
                ledger.loc[m, ["real_entry", "real_exit", "real_pnl"]] = [a, b, round((b - a) * c["lot"] - fees(a, c["lot"], True) - fees(b, c["lot"], False), 2)]
        s = summarize(ledger)
        real = ledger.dropna(subset=["real_pnl"]) if len(ledger) else ledger
        if len(real):
            s.update(real_count=int(len(real)), real_total=round(float(real.real_pnl.sum()), 2))
        out["indices"][name] = dict(label=c["label"], lot=c["lot"], rule=c["rule"], expiry_rule=c["expiry_rule"], forward_start=c["forward_start"],
                                    backtest=c["backtest"], summary=s, trades=records(ledger) if len(ledger) else [], days=records(days) if len(days) else [],
                                    today=records(preview) if len(preview) else [], problems=problems,
                                    levels=None if f is None else {k: clean(f.iloc[-1][k]) for k in ("close", "r1", "s1", "rsi", "bb_up", "bb_lo", "st_line")} | {"time": clean(f.index[-1]), "trend": "UP" if f.iloc[-1].st == 1 else "DOWN"})
    nl = pd.read_csv(os.path.join(data, "trades.csv")) if os.path.exists(os.path.join(data, "trades.csv")) and os.path.getsize(os.path.join(data, "trades.csv")) else pd.DataFrame()
    if len(nl):
        nl["pct"] = nl.points / nl.entry_index * 100
    out["nifty"] = dict(label="Nifty 50", lot=S.CFG["lot_size"], forward_start=S.CFG["forward_start"], summary=summarize(nl), trades=records(nl[["trade_id", "date", "side", "points", "pct"]]) if len(nl) else [])
    os.makedirs(docs, exist_ok=True)
    json.dump(out, open(os.path.join(docs, "indices.json"), "w"), indent=1, allow_nan=False)
    return out


def main(now=None):
    now = now or now_ist()
    results = {}
    for name in EXPIRY:
        c, d = load(name)
        try:
            results[name] = record(name, c, d, now) if len(c) else (None, pd.DataFrame(), [f"{name}: no captured data yet"])
        except Exception as e:                                   # one index failing must not hide the other
            results[name] = (None, pd.DataFrame(), [f"{name}: {type(e).__name__}: {e}"])
    out = publish(results, None, now)
    for n, v in out["indices"].items():
        print(f"{n}: {v['summary']}", *v["problems"], sep="\n  ")


def selftest():
    """Replay stored candles from an earlier start in a temporary folder and check nothing breaks and expiry days are skipped."""
    tmp = tempfile.mkdtemp()
    try:
        shutil.copytree(os.path.join(DATA, "extra"), os.path.join(tmp, "extra"))
        now = pd.Timestamp("2026-12-17 22:00")
        old = {k: dict(v) for k, v in CFG.items()}
        for name in EXPIRY:
            CFG[name]["forward_start"] = "2026-09-24"
            c, d = load(name, tmp)
            f, prev, problems = record(name, c, d, now, tmp)
            t = read(os.path.join(tmp, name, "trades.csv"))
            days = read(os.path.join(tmp, name, "days.csv"))
            exp_days = set(days[days.expiry_day == 1].date) if len(days) else set()
            assert not (set(t.date) & exp_days) if len(t) else True, f"{name}: traded on an expiry day"
            print(name, "days", len(days), "expiry days", sorted(exp_days)[:4], "trades", len(t), "problems", problems[:2])
        CFG.update(old)
    finally:
        shutil.rmtree(tmp)
    print("selftest ok")


if __name__ == "__main__":
    selftest() if sys.argv[1:] == ["selftest"] else main()
