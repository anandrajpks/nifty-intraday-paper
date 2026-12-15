"""Saves 5-minute and daily candles of other Indian indices for later backtests. Capture only: it reads no rule, writes no ledger,
and cannot change the paper test. A symbol Yahoo does not serve is skipped and noted in data/extra/status.json.

Candles are labelled by the time they CLOSE, like data/candles.csv. Today's candles are kept only after 15:45 IST.
Run:  python capture.py
"""
import json, os
import pandas as pd
import paper

EXTRA = os.path.join(paper.DATA, "extra")
# name -> Yahoo symbols to try in order (first one that returns data is used and recorded)
INDICES = {
    "banknifty": ["^NSEBANK"],
    "finnifty": ["NIFTY_FIN_SERVICE.NS", "^CNXFIN"],
    "midcpnifty": ["NIFTY_MID_SELECT.NS"],
    "niftynext50": ["^NSMIDCP"],
    "sensex": ["^BSESN"],
    "giftnifty": ["GIFTNIFTY.NS", "^GIFTNIFTY"],
    "indiavix": ["^INDIAVIX"],
}
COLS = ["open", "high", "low", "close", "volume"]


def yahoo(symbol, period, interval):
    import yfinance as yf
    x = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=False)
    if x is None or not len(x):
        return None
    if x.index.tz is not None:
        x.index = x.index.tz_convert("Asia/Kolkata").tz_localize(None)
    x = x.rename(columns=str.lower)
    return x[[c for c in COLS if c in x]].dropna(subset=["open", "high", "low", "close"])


def one(name, symbols, now, get=yahoo):
    note = {"symbol": None, "state": "missing"}
    for s in symbols:
        try:
            m5, d1 = get(s, "60d", "5m"), get(s, "2y", "1d")
        except Exception as e:                                       # one bad symbol must not stop the others
            note["error"] = f"{s}: {type(e).__name__}"
            continue
        if m5 is None or not len(m5):
            continue
        m5 = m5.between_time("09:15", "15:29")
        m5.index = m5.index + pd.Timedelta(minutes=5)
        m5 = m5[m5.index <= now]
        if now.strftime("%H:%M") < paper.FINAL_AFTER:
            m5 = m5[m5.index.normalize() < now.normalize()]
        m5.index.name = "time"
        paths = {"5m": os.path.join(EXTRA, f"{name}_5m.csv"), "1d": os.path.join(EXTRA, f"{name}_1d.csv")}
        old5 = pd.read_csv(paths["5m"], parse_dates=["time"], index_col="time") if os.path.exists(paths["5m"]) else pd.DataFrame()
        new5 = paper.merge(old5, m5.round(2))
        new5.to_csv(paths["5m"])
        if d1 is not None and len(d1):
            d1.index = d1.index.normalize()
            d1.index.name = "date"
            if now.strftime("%H:%M") < paper.FINAL_AFTER:
                d1 = d1[d1.index < now.normalize()]
            old1 = pd.read_csv(paths["1d"], parse_dates=["date"], index_col="date") if os.path.exists(paths["1d"]) else pd.DataFrame()
            paper.merge(old1, d1.round(2)).to_csv(paths["1d"])
        per_day = new5.groupby(new5.index.normalize()).size()
        note = {"symbol": s, "state": "ok", "days": int(len(per_day)), "candles": int(len(new5)),
                "first": f"{new5.index[0]:%Y-%m-%d}" if len(new5) else None, "last": f"{new5.index[-1]:%Y-%m-%d %H:%M}" if len(new5) else None,
                "days_short_of_75_candles": [f"{d:%Y-%m-%d}" for d, n in per_day.items() if n < 75][-10:]}
        return note
    return note


def main(now=None, get=yahoo):
    now = now or paper.now_ist()
    os.makedirs(EXTRA, exist_ok=True)
    status = {n: one(n, s, now, get) for n, s in INDICES.items()}
    json.dump(status, open(os.path.join(EXTRA, "status.json"), "w"), indent=1, sort_keys=True)
    for n, v in status.items():
        print(f"{n:12s} {v['state']:8s} {v.get('symbol') or '-':22s} days {v.get('days', 0):3d} last {v.get('last')}"
              + (f"  short days: {v['days_short_of_75_candles']}" if v.get("days_short_of_75_candles") else ""))


if __name__ == "__main__":
    main()
