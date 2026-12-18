"""Backtest of the frozen rules on Bank Nifty with MODELLED option prices. Writes docs/banknifty/backtest.json (the page's Backtest tab).

Uses banknifty.py's setup, so the contract and rules are those of the forward test: monthly option 500 points in the money, lot 30, the monthly
expiry day skipped, implied volatility assumed 1.2 x India VIX. No real Bank Nifty option prices exist here, so the rupees are a model and a guide only.
Data: Bank Nifty 1-minute index, github.com/aeron7/nifty-banknifty-intraday-data (2017 to Feb 2023); India VIX daily, github.com/BennyThadikaran/eod2_data.

Run:  python backtest_banknifty.py <aeron7 clone> <eod2 clone>
"""
import glob, os, shutil, sys, tempfile
import pandas as pd
import backtest as PB, banknifty as BNK, strategy as S


def minute_bars(aer):
    rows = []
    for f in glob.glob(os.path.join(aer, "20*", "**", "BANKNIFTY.txt"), recursive=True):
        try:
            rows.append(pd.read_csv(f, header=None, usecols=[1, 2, 3, 4, 5, 6], names=["d", "t", "open", "high", "low", "close"], dtype={"d": str, "t": str}))
        except Exception:
            pass                                                  # one file has another layout; skipped
    x = pd.concat(rows)
    x.index = pd.to_datetime(x.pop("d") + " " + x.pop("t"), format="%Y%m%d %H:%M")
    return x[~x.index.duplicated()].sort_index().between_time("09:15", "15:29")


def main(aer, eod):
    m = minute_bars(aer)
    good = [d for d, x in m.groupby(m.index.normalize()) if len(x) >= 300 and x.index[0].strftime("%H:%M") <= "09:20"]
    m = m[m.index.normalize().isin(good)]
    daily = m.groupby(m.index.normalize()).agg(high=("high", "max"), low=("low", "min"), close=("close", "last"))
    end = m.index.floor("5min") + pd.Timedelta(minutes=5)
    candles = m.groupby(end).agg({"open": "first", "high": "max", "low": "min", "close": "last"})
    v = pd.read_csv(os.path.join(eod, "daily", "india vix.csv"), usecols=["Date", "Close"], parse_dates=["Date"]).dropna().drop_duplicates("Date").set_index("Date").sort_index()
    vix = v.Close / 100
    BNK.setup("unused", "unused")
    PB.load = lambda *a, **k: (candles, daily, vix)
    here, tmp = os.getcwd(), tempfile.mkdtemp()
    try:
        os.chdir(tmp)
        PB.main()
        out = os.path.join(here, "docs", "banknifty")
        os.makedirs(out, exist_ok=True)
        shutil.copy(os.path.join(tmp, "docs", "backtest.json"), os.path.join(out, "backtest.json"))
        shutil.copy(os.path.join(tmp, "BACKTEST.md"), os.path.join(out, "BACKTEST.md"))
    finally:
        os.chdir(here)
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main(*sys.argv[1:3])
