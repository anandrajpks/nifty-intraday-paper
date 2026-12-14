"""Daily forward (paper) test. Places no orders.

  python paper.py             fetch new data, record finished days, rebuild the page data
  python paper.py offline     rebuild the page data from stored files only (after editing real_fills.csv)
  python paper.py selftest    replay stored candles in a temporary folder and compare with strategy.py (no internet)

A day is written to the ledger once, after it is complete, and never recalculated.
"""
import json, os, shutil, sys, tempfile
import numpy as np
import pandas as pd
import analytics as A
import strategy as S

DATA = os.path.join(S.HERE, "data")
DOCS = os.path.join(S.HERE, "docs")
FINAL_AFTER = "15:45"            # India time; before this, today's candles are a preview and are not stored
MIN_CANDLES = 70                 # a full day has 75


def now_ist():
    return pd.Timestamp.now(tz="Asia/Kolkata").tz_localize(None)


def read(name, **kw):
    path = os.path.join(DATA, name)
    return pd.read_csv(path, **kw) if os.path.exists(path) and os.path.getsize(path) else pd.DataFrame()


def load_candles():
    return read("candles.csv", parse_dates=["time"], index_col="time")


def load_daily():
    return read("daily.csv", parse_dates=["date"], index_col="date")


# ----------------------------------------------------------- fetching ----------------------------------------------------------
def fetch(now):
    """Yahoo Finance: 5-minute candles (it keeps about 60 days), daily Nifty and India VIX."""
    import yfinance as yf

    def hist(symbol, period, interval):
        x = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=False)
        if x is None or not len(x):
            raise SystemExit(f"Yahoo returned no data for {symbol} ({interval}). Nothing was recorded. Run again later.")
        if x.index.tz is not None:
            x.index = x.index.tz_convert("Asia/Kolkata").tz_localize(None)
        return x.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()

    c = hist("^NSEI", "60d", "5m").between_time("09:15", "15:29")
    c.index = c.index + pd.Timedelta(minutes=5)                     # label each candle by the time it CLOSES
    c = c[c.index <= now]                                           # never use a candle that is still forming
    c.index.name = "time"
    d = hist("^NSEI", "2y", "1d")
    vix = hist("^INDIAVIX", "2y", "1d").close / 100
    d.index, vix.index = d.index.normalize(), vix.index.normalize()
    d = d.assign(vix=vix.reindex(d.index))[["high", "low", "close", "vix"]]
    d.index.name = "date"
    return c.round(2), d.round(4)


def merge(old, new):
    """Stored rows win: history does not change under the ledger."""
    if not len(old):
        return new.sort_index()
    return pd.concat([old, new[~new.index.isin(old.index)]]).sort_index()


# ----------------------------------------------------------- recording ---------------------------------------------------------
def complete(x):
    return len(x) >= MIN_CANDLES and x.index[-1].strftime("%H:%M") >= S.SQUARE_OFF


def record(candles, daily, now):
    """Append finished days (from forward_start) to the ledger. Returns (preview_trades, problems)."""
    start = pd.Timestamp(S.CFG["forward_start"])
    f = S.prepare(candles, daily)
    vix = daily.vix.dropna()
    days_log, ledger = read("days.csv", dtype={"date": str}), read("trades.csv")
    done = set(days_log.date) if len(days_log) else set()
    all_days = list(candles.index.normalize().unique())
    trades = S.run(f, vix, start=start, live_day=now.normalize())
    problems, new_days, new_trades, preview = [], [], [], pd.DataFrame()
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
        if prev is None or prev not in daily.index or prev not in vix.index:
            problems.append(f"{key}: previous day's daily Nifty/VIX is missing, so the pivot would be wrong. Not recorded.")
            continue
        if not complete(x):
            problems.append(f"{key}: only {len(x)} of 75 candles. Not recorded; it will be retried.")
            continue
        expiry = S.is_expiry(day, pd.DatetimeIndex(all_days))
        new_days.append(dict(date=key, candles=len(x), trades=len(todays), expiry_day=int(expiry), recorded_at=f"{now:%Y-%m-%d %H:%M}"))
        if len(todays):
            new_trades.append(todays)
    if new_days:
        pd.concat([days_log, pd.DataFrame(new_days)]).to_csv(os.path.join(DATA, "days.csv"), index=False)
    if new_trades:
        t = pd.concat(new_trades)
        for col in ("entry_time", "exit_time"):
            t[col] = t[col].dt.strftime("%Y-%m-%d %H:%M")
        pd.concat([ledger, t]).drop_duplicates("trade_id", keep="first").to_csv(os.path.join(DATA, "trades.csv"), index=False)
    return preview, problems


# ------------------------------------------------------------ the page ----------------------------------------------------------
def clean(v):
    if isinstance(v, (float, np.floating)):
        return None if np.isnan(v) else round(float(v), 2)
    if isinstance(v, (np.integer, np.bool_)):
        return int(v)
    if isinstance(v, pd.Timestamp):
        return f"{v:%Y-%m-%d %H:%M}"
    return v


def records(t):
    return [{k: clean(v) for k, v in r.items()} for r in t.to_dict("records")]


def publish(candles, daily, preview, problems, now):
    ledger, fills, days = read("trades.csv"), read("real_fills.csv"), read("days.csv")
    lot = S.CFG["lot_size"]
    if len(ledger):
        ledger["real_pnl"], ledger["real_entry"], ledger["real_exit"], ledger["note"] = np.nan, np.nan, np.nan, ""
        for r in (fills.dropna(subset=["trade_id", "entry_premium", "exit_premium"]).itertuples() if len(fills) else []):
            m = ledger.trade_id == r.trade_id
            if not m.any():
                problems.append(f"real_fills.csv: no trade called {r.trade_id}")
                continue
            a, b = float(r.entry_premium), float(r.exit_premium)
            ledger.loc[m, "note"] = "" if pd.isna(getattr(r, "note", "")) else str(r.note)
            ledger.loc[m, ["real_entry", "real_exit", "real_pnl"]] = [a, b, round((b - a) * lot - S.fees(a, True) - S.fees(b, False), 2)]
    totals = {"trades": int(len(ledger)), "days": int(len(days))}
    status, why = "RUNNING", ""
    if len(ledger):
        best = ledger.real_pnl.fillna(ledger.model_pnl)         # real where you entered it, otherwise modelled
        eq = best.cumsum()
        real = ledger.dropna(subset=["real_pnl"])
        totals.update(model_total=float(ledger.model_pnl.sum()), win_pct=float(100 * (best > 0).mean()),
                      total=float(best.sum()), worst_fall=float((eq - eq.cummax().clip(lower=0)).min()),
                      real_count=int(len(real)), real_total=float(real.real_pnl.sum()),
                      model_total_same_trades=float(real.model_pnl.sum()))
        if totals["total"] <= -S.CFG["stop_if_loss_reaches"]:
            status, why = "STOP", "The loss limit set before the test has been reached."
        elif len(ledger) >= S.CFG["review_after_trades"]:
            status, why = "REVIEW", f"{len(ledger)} trades recorded: compare with the backtest and decide."
    levels = None
    stored = candles.index.normalize().unique()
    if len(stored) > 1 and stored[-2] in daily.index:          # no levels rather than stale pivot levels
        last = S.prepare(candles, daily).iloc[-1]
        levels = {k: clean(last[k]) for k in ("close", "r1", "s1", "rsi", "bb_up", "bb_lo", "st_line")}
        levels.update(time=clean(last.name), trend="UP" if last.st == 1 else "DOWN")
    start, chart, daylog, details = pd.Timestamp(S.CFG["forward_start"]), {}, [], records(ledger) if len(ledger) else []
    if len(stored) > 1:
        f = S.prepare(candles, daily)
        chart = A.charts(candles, f, daily, start)
        daylog = A.day_log(candles, f, daily, days, ledger, start)
        if len(ledger):
            details = [{k: clean(v) for k, v in r.items()} for r in A.trade_details(ledger, f, daily)]
    out = {"updated": f"{now:%Y-%m-%d %H:%M} IST", "status": status, "why": why, "problems": problems,
           "forward_start": S.CFG["forward_start"], "config": S.CFG, "totals": {k: clean(v) for k, v in totals.items()},
           "levels": levels, "today": records(preview) if len(preview) else [],
           "trades": details, "days": daylog}
    os.makedirs(DOCS, exist_ok=True)
    json.dump(out, open(os.path.join(DOCS, "data.json"), "w"), indent=1, allow_nan=False)
    json.dump(chart, open(os.path.join(DOCS, "charts.json"), "w"), separators=(",", ":"), allow_nan=False)
    return out


def main(mode="run", now=None):
    now = now or now_ist()
    os.makedirs(DATA, exist_ok=True)
    candles, daily = load_candles(), load_daily()
    if mode == "run":
        c, d = fetch(now)
        candles, daily = merge(candles, c), merge(daily, d)
        final_today = now.strftime("%H:%M") >= FINAL_AFTER
        keep_c = candles if final_today else candles[candles.index.normalize() < now.normalize()]
        keep_d = daily if final_today else daily[daily.index < now.normalize()]
        keep_c.to_csv(os.path.join(DATA, "candles.csv"))
        keep_d.to_csv(os.path.join(DATA, "daily.csv"))
    preview, problems = record(candles, daily, now)
    out = publish(candles, daily, preview, problems, now)
    print(f"{out['updated']}  status {out['status']}  ledger trades {out['totals']['trades']}")
    for p in problems:
        print("PROBLEM:", p)


def selftest():
    """Record the last stored days into a temporary folder and compare with a direct run of the rules."""
    global DATA, DOCS
    candles, daily = load_candles(), load_daily()
    candles = candles[candles.index.normalize() <= daily.index[-1]]      # only days with complete daily data
    real = (DATA, DOCS, S.CFG["forward_start"])
    tmp = tempfile.mkdtemp()
    try:
        DATA, DOCS = os.path.join(tmp, "data"), os.path.join(tmp, "docs")
        os.makedirs(DATA)
        days = candles.index.normalize().unique()
        S.CFG["forward_start"] = f"{days[-30]:%Y-%m-%d}"
        for day in days[-30:]:                                  # one run per day, as GitHub would do it
            upto = candles[candles.index <= day + pd.Timedelta(hours=16)]
            preview, problems = record(upto, daily, day + pd.Timedelta(hours=18))
            publish(upto, daily, preview, problems, day + pd.Timedelta(hours=18))
        ledger = read("trades.csv")
        direct = S.run(S.prepare(candles, daily), daily.vix.dropna(), start=days[-30])
        same = len(ledger) == len(direct) and (not len(direct) or (ledger.trade_id.tolist() == direct.trade_id.tolist()
                                               and np.allclose(ledger.model_pnl, direct.model_pnl)))
        record(candles, daily, days[-1] + pd.Timedelta(hours=19))      # a second run must add nothing
        unchanged = len(read("trades.csv")) == len(ledger)
        print(f"last 30 stored days: {len(direct)} trades")
        print("day-by-day ledger equals direct run:", "PASS" if same else "FAIL")
        print("running twice adds nothing:", "PASS" if unchanged else "FAIL")
        return 0 if same and unchanged else 1
    finally:
        DATA, DOCS, S.CFG["forward_start"] = real
        shutil.rmtree(tmp)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    sys.exit(selftest() if mode == "selftest" else main(mode))
