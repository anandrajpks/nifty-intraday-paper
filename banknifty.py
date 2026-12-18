"""Forward (paper) test of the SAME rules on Bank Nifty, beside the Nifty test. Places no orders.

  python banknifty.py             record finished days from the captured candles and rebuild docs/banknifty/*.json
  python banknifty.py selftest    replay stored candles from an earlier start in a temporary folder (no internet)

It runs paper.py's own recording and page code (the same ledger rules, day log, charts, trade details and totals), with these differences only:
  * the candles and daily bars come from data/extra/banknifty_5m.csv and _1d.csv (written by capture.py); India VIX comes from the Nifty daily file;
  * Bank Nifty skips ITS OWN expiry day: the monthly expiry (last Tuesday from Sep 2025; it has no weekly options);
  * it buys the monthly option 500 points in the money (about Nifty's 0.8%), lot 30, strikes 100 apart;
  * the option price is MODELLED with the same Black-Scholes steps and costs, but implied volatility is an assumption (banknifty_config.json),
    because no Bank Nifty option prices exist to calibrate it.
Files go to data/banknifty/ and docs/banknifty/. The Nifty ledger, config.json and strategy.py are not touched.
"""
import copy, json, os, shutil, sys, tempfile
import pandas as pd
import paper, strategy as S

HERE = S.HERE
BN = json.load(open(os.path.join(HERE, "banknifty_config.json")))
NIFTY_CFG = copy.deepcopy(S.CFG)
SW = pd.Timestamp("2025-09-01")                              # NSE moved monthly expiries from Thursday to Tuesday


def _closed(e, trading_days):
    gone = e in {pd.Timestamp(x) for x in S.CFG["holidays"]}
    return gone or (trading_days is not None and len(trading_days) and e <= trading_days.max() and e not in trading_days)


def _last_weekday(year, month, weekday):
    d = pd.Timestamp(year=year, month=month, day=1) + pd.offsets.MonthEnd(0)
    return d - pd.Timedelta(days=(d.weekday() - weekday) % 7)


def expiry_on_or_after(day, trading_days=None):
    """Monthly expiry on or after this date. A holiday moves it to the previous trading day."""
    day = pd.Timestamp(day).normalize()
    for k in range(4):
        m = day.replace(day=1) + pd.DateOffset(months=k)
        e = _last_weekday(m.year, m.month, 1 if m >= SW else 3)
        while e >= m and _closed(e, trading_days):
            e -= pd.Timedelta(days=1)
        if e >= day:
            return e
    raise ValueError("no expiry found")


def is_expiry(day, trading_days=None):
    return pd.Timestamp(day).normalize() == expiry_on_or_after(day, trading_days)


def strike_for(side, spot):
    step = BN["strike_step"]
    atm = int(round(spot / step) * step)
    return atm - S.CFG["strike_itm_points"] if side == "CALL" else atm + S.CFG["strike_itm_points"]


def setup(data, docs):
    """Point strategy.py and paper.py at Bank Nifty. Done in this process only; the files on disk are unchanged."""
    cfg = copy.deepcopy(NIFTY_CFG)
    for k, v in BN.items():
        if k == "pricing":
            cfg["pricing"].update(v)
        else:
            cfg[k] = v
    S.CFG.clear(); S.CFG.update(cfg)
    S.is_expiry, S.expiry_on_or_after, S.strike_for = is_expiry, expiry_on_or_after, strike_for
    paper.DATA, paper.DOCS = data, docs


def load_inputs(source):
    ex = os.path.join(source, "extra")
    c = pd.read_csv(os.path.join(ex, "banknifty_5m.csv"), parse_dates=["time"], index_col="time")[["open", "high", "low", "close"]]
    d = pd.read_csv(os.path.join(ex, "banknifty_1d.csv"), parse_dates=["date"], index_col="date")[["high", "low", "close"]].dropna()
    n = pd.read_csv(os.path.join(source, "daily.csv"), parse_dates=["date"], index_col="date")
    return c.between_time("09:20", "15:30").round(2), d.assign(vix=n.vix.reindex(d.index)).round(4)


def run(now=None, source=None, data=None, docs=None):
    now = now or paper.now_ist()
    source = source or os.path.join(HERE, "data")
    data = data or os.path.join(source, "banknifty")
    docs = docs or os.path.join(HERE, "docs", "banknifty")
    setup(data, docs)
    os.makedirs(data, exist_ok=True)
    c, d = load_inputs(source)
    stored_c, stored_d = paper.load_candles(), paper.load_daily()
    candles, daily = paper.merge(stored_c, c), paper.merge(stored_d, d)          # stored rows win, as in the Nifty test
    final = now.strftime("%H:%M") >= paper.FINAL_AFTER
    keep_c = candles if final else candles[candles.index.normalize() < now.normalize()]
    keep_d = daily if final else daily[daily.index < now.normalize()]
    keep_c.to_csv(os.path.join(data, "candles.csv")); keep_d.to_csv(os.path.join(data, "daily.csv"))
    preview, problems = paper.record(candles, daily, now)
    out = paper.publish(candles, daily, preview, problems, now)
    print(f"Bank Nifty  {out['updated']}  status {out['status']}  ledger trades {out['totals']['trades']}")
    for p in problems:
        print("PROBLEM:", p)
    return out


def selftest():
    """Replay stored candles from an earlier start in a temp folder: it runs, trades appear, none falls on an expiry day, a second run adds nothing."""
    tmp = tempfile.mkdtemp()
    try:
        src = os.path.join(tmp, "src"); os.makedirs(src)
        shutil.copytree(os.path.join(HERE, "data", "extra"), os.path.join(src, "extra"))
        shutil.copy(os.path.join(HERE, "data", "daily.csv"), os.path.join(src, "daily.csv"))
        BN["forward_start"] = "2026-09-24"
        now = pd.Timestamp("2026-12-17 22:00")
        out = run(now, src, os.path.join(tmp, "bn"), os.path.join(tmp, "docs"))
        t, days = pd.read_csv(os.path.join(tmp, "bn", "trades.csv")), pd.read_csv(os.path.join(tmp, "bn", "days.csv"))
        bad = set(t.date) & set(days[days.expiry_day == 1].date)
        assert not bad, f"traded on an expiry day: {bad}"
        n1 = len(t)
        run(now, src, os.path.join(tmp, "bn"), os.path.join(tmp, "docs"))
        assert len(pd.read_csv(os.path.join(tmp, "bn", "trades.csv"))) == n1, "second run changed the ledger"
        print("days", len(days), "expiry days", sorted(days[days.expiry_day == 1].date), "trades", n1, "net", round(out["totals"]["total"]))
        print("selftest ok")
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    selftest() if sys.argv[1:] == ["selftest"] else run()
