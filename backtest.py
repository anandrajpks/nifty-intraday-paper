"""Full backtest of the frozen rules in strategy.py. Writes BACKTEST.md and docs/backtest.json.

Run:  python backtest.py          (downloads the data from GitHub on first run, a few hundred MB)
"""
import glob, json, math, os, subprocess
import numpy as np
import pandas as pd
import strategy as S


def fetch(path, url):
    if not os.path.isdir(path):
        subprocess.run(["git", "clone", "-q", "--depth", "1", url, path], check=True)


def load(minute_dir="bt_minute", daily_dir="bt_daily"):
    fetch(minute_dir, "https://github.com/technovusin/nifty50-historical-data")
    fetch(daily_dir, "https://github.com/BennyThadikaran/eod2_data")
    files = sorted(glob.glob(os.path.join(minute_dir, "1min", "*", "*.csv")))
    m = pd.concat([pd.read_csv(f, usecols=["Timestamp", "Open", "High", "Low", "Close"]) for f in files])
    m.index = pd.to_datetime(m.pop("Timestamp").str[:19])
    m = m[~m.index.duplicated()].sort_index().between_time("09:15", "15:29")
    m.columns = ["open", "high", "low", "close"]
    good = [d for d, x in m.groupby(m.index.normalize()) if len(x) >= 300 and x.index[0].strftime("%H:%M") <= "09:20"]
    m = m[m.index.normalize().isin(good)]
    end = m.index.floor("5min") + pd.Timedelta(minutes=5)
    c = m.groupby(end).agg({"open": "first", "high": "max", "low": "min", "close": "last"})

    def daily(name):
        x = pd.read_csv(os.path.join(daily_dir, "daily", name + ".csv"), usecols=["Date", "High", "Low", "Close"],
                        parse_dates=["Date"])
        return x.dropna().drop_duplicates("Date").set_index("Date").sort_index().rename(columns=str.lower)
    return c, daily("nifty 50"), daily("india vix").close / 100


def summary(t, col="pnl"):
    p = t[col]
    eq = p.cumsum()
    streak = best = 0
    for x in p:
        streak = streak + 1 if x <= 0 else 0
        best = max(best, streak)
    return {"trades": int(len(t)), "win_pct": round(float(100 * (p > 0).mean()), 1), "total": round(float(p.sum())),
            "per_trade": round(float(p.mean())), "best": round(float(p.max())), "worst": round(float(p.min())),
            "worst_fall": round(float((eq - eq.cummax().clip(lower=0)).min())), "losses_in_a_row": int(best),
            "without_best_5": round(float(p.sum() - p.nlargest(5).sum())),
            "t": round(float(p.mean() / (p.std() / math.sqrt(len(p)))), 2)}


def md_table(rows):
    cols = list(rows[0])
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    out += ["| " + " | ".join(f"{r[c]:,}" if isinstance(r[c], int) else str(r[c]) for c in cols) + " |" for r in rows]
    return "\n".join(out)


def reference(t, months):
    """What runs of N trades looked like in the past, so the forward test can be compared like with like."""
    p, blocks = t.pnl.values, {}
    for n in [5] + list(range(10, 210, 10)):
        w = np.lib.stride_tricks.sliding_window_view(p, n)
        eq = np.cumsum(w, axis=1)
        fall = (eq - np.maximum(np.maximum.accumulate(eq, axis=1), 0)).min(axis=1)
        pct = lambda x, q: [round(float(v), 1) for v in np.percentile(x, q)]
        blocks[n] = {"total": pct(eq[:, -1], [5, 50, 95]), "win": pct(100 * (w > 0).mean(axis=1), [5, 50, 95]),
                     "fall": pct(fall, [5, 50])}
    win, loss = p[p > 0], p[p <= 0]
    return {"blocks": blocks, "per_trade": round(float(p.mean())), "sd": round(float(p.std(ddof=1))),
            "avg_win": round(float(win.mean())), "avg_loss": round(float(loss.mean())),
            "profit_factor": round(float(win.sum() / -loss.sum()), 2), "trades_per_month": round(len(p) / months, 1),
            "month_worst": round(float(t.groupby(t.entry_time.dt.strftime("%Y-%m")).pnl.sum().min()))}


def main():
    candles, daily, vix = load()
    f = S.prepare(candles, daily)
    weekly = pd.Timestamp("2019-02-11")               # weekly Nifty options did not exist before this

    def run(**kw):
        t = S.run(f, vix, start=weekly, **kw)
        return t.assign(pnl=t.model_pnl)

    t = run()
    base = summary(t)
    yearly = [{"year": int(y), "trades": int(len(x)), "win_pct": round(float(100 * (x.pnl > 0).mean())),
               "total": round(float(x.pnl.sum())), "calls": round(float(x.pnl[x.side == "CALL"].sum())),
               "puts": round(float(x.pnl[x.side == "PUT"].sum()))} for y, x in t.groupby(t.entry_time.dt.year)]
    month = t.groupby(t.entry_time.dt.strftime("%Y-%m")).pnl.sum()
    by_number = [{"trade_of_the_day": int(k), "trades": int(len(x)), "total": round(float(x.pnl.sum()))}
                 for k, x in t.groupby("number_today")]
    stress = [{"case": name, "total": round(float(run(**kw).pnl.sum()))} for name, kw in
              [("as modelled", {}), ("time decay doubled", {"decay_mult": 2}), ("slippage tripled", {"slip": 3}),
               ("both", {"decay_mult": 2, "slip": 3})]]
    cut = pd.Timestamp("2024-06-04")
    early = S.run(S.prepare(candles[candles.index < cut], daily[daily.index < cut]), vix, start=weekly)
    no_peek = early.trade_id.tolist() == t[t.entry_time < cut].trade_id.tolist()
    recent = candles.index[-1] - pd.Timedelta(days=90)
    short = S.run(S.prepare(candles[candles.index >= recent - pd.Timedelta(days=30)], daily), vix, start=recent)
    same_short = short.trade_id.tolist() == t[t.entry_time >= recent].trade_id.tolist()
    checks = {"same trades when future data is removed": bool(no_peek),
              "same trades with only 30 days of warm-up (what the daily run has)": bool(same_short),
              "every trade opens and closes on the same day": bool((t.entry_time.dt.date == t.exit_time.dt.date).all()),
              "no trade on an expiry day": bool(not any(S.is_expiry(d, pd.DatetimeIndex(f.index.normalize().unique()))
                                                       for d in t.entry_time.dt.normalize().unique()))}
    out = {"from": f"{t.entry_time.min():%Y-%m-%d}", "to": f"{candles.index[-1]:%Y-%m-%d}", "summary": base,
           "yearly": yearly, "months_up": int((month > 0).sum()), "months": int(len(month)), "by_number": by_number,
           "stress": stress, "checks": checks, "reference": reference(t, len(month)),
           "equity": [[f"{d:%Y-%m-%d}", round(float(v))] for d, v in
                      t.groupby(t.entry_time.dt.normalize()).pnl.sum().cumsum().items()]}
    os.makedirs("docs", exist_ok=True)
    json.dump(out, open("docs/backtest.json", "w"))
    md = ["# Backtest of the frozen rules", "",
          f"{out['from']} to {out['to']}. One lot of {S.CFG['lot_size']}. Rupees after costs, before income tax. "
          "Option prices are MODELLED (not real quotes).", "",
          md_table([base]), "", f"Months in profit: {out['months_up']} of {out['months']}.", "", "## Year by year", "",
          md_table(yearly), "", "## By trade number in the day", "", md_table(by_number), "", "## Stress", "",
          md_table(stress), "", "## Checks", ""] + [f"- {k}: {'PASS' if v else 'FAIL'}" for k, v in checks.items()]
    open("BACKTEST.md", "w").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
