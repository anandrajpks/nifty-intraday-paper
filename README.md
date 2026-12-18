# Nifty intraday paper test

A forward test of one fixed intraday rule set on Nifty options. **It places no orders.** Not financial advice.

## Set up on GitHub (once)

1. On github.com: **New repository**, name it `nifty-intraday-paper`, Public.
2. Upload everything in this folder (**Add file → Upload files**, drag the contents in). Check that
   `.github/workflows/paper.yml` arrived; on some computers hidden folders are skipped. If it is missing, use
   **Add file → Create new file**, type that path as the name and paste the file's contents.
3. **Settings → Actions → General → Workflow permissions → Read and write permissions → Save.**
4. **Settings → Pages → Deploy from a branch → `main`, folder `/docs` → Save.**
5. **Actions → Daily paper run → Run workflow.** This first run is also the first real test of the Yahoo download.

The page is then at `https://<your-username>.github.io/nifty-intraday-paper/`.

## Each trading day

- **Live:** add `signals.pine` to a 5-minute NIFTY chart in TradingView (Pine Editor → paste → Add to chart) and
  create an alert on "Any alert() function call". At each BUY or SELL, write down the option's real premium.
- **After 4 pm:** GitHub records the day. Open the page.
- **Your real premiums:** edit `data/real_fills.csv` on GitHub, one line per trade:
  `trade_id,entry_premium,exit_premium,note` (the trade id is in the last column of the log). Then run the workflow.

The page does not update minute by minute. GitHub's timer is too unreliable for that; TradingView is the live part.
TradingView and Yahoo prices differ slightly, so a signal near a threshold can appear in one and not the other.
The Python ledger is the official record.

## What to judge, decided in advance

- Stop if the total loss reaches ₹1,10,000 per lot.
- Review after 50 trades (roughly four to five months).
- The thing to check is **your real premiums against the model**. If real results are clearly worse on the same
  trades, the backtest was too kind.

## Files

| File | What it does |
|---|---|
| `strategy.py` | the rules, used by both of the files below |
| `backtest.py` | full history test → `BACKTEST.md`, `docs/backtest.json` |
| `paper.py` | daily run → `data/trades.csv`, `docs/data.json`. `python paper.py selftest` checks it |
| `config.json` | lot size, strike distance, trade limit, holidays, pricing constants |
| `capture.py` | saves 5-minute and daily candles of Bank Nifty, Fin Nifty, Midcap Select, Nifty Next 50, Sensex, Gift Nifty and India VIX into `data/extra/` for later backtests. Capture only; `data/extra/status.json` shows which symbols Yahoo served |
| `banknifty.py`, `banknifty_config.json`, `backtest_banknifty.py` | forward test of the same rules on Bank Nifty beside Nifty, run through paper.py's own record and publish code (Sensex was dropped: it moves with Nifty, so it adds no independent evidence). Bank Nifty has only a monthly option (NSE stopped weekly in Nov 2024), so it uses the monthly, 500 points ITM, lot 30. Rupees are modelled with an assumed volatility ratio because no Bank Nifty option prices exist. Skips its own monthly expiry day; started 18 Dec 2026. Shown on the same dashboard via the Nifty 50 / Bank Nifty switch (`?index=banknifty`). Never touches the Nifty ledger, `config.json` or `strategy.py` |
| `analytics.py` | extra dashboard information (rule values per trade, day log, charts). Changes no rule or record |
| `docs/index.html` | the dashboard: Overview, Decision, Trades, Days, Chart, Checks, Risk & maths, Backtest, Rules & data |

**Keep up to date:** add NSE holidays to `holidays` in `config.json` (a holiday on a Tuesday moves expiry to Monday),
and change `lot_size` if NSE changes it. Changing a rule during the test means starting a new test.

## What is modelled

No free source of intraday option prices was used. Premiums are calculated from the index and India VIX, with
volatility and extra time decay measured from real end-of-day option prices (June 2024 to July 2026). Real in-the-money
options trade less, so the gap between buy and sell prices may be wider than assumed.
