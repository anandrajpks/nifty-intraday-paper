# Backtest of the frozen rules

2019-02-12 to 2023-02-28. One lot of 30. Rupees after costs, before income tax. Option prices are MODELLED (not real quotes).

| trades | win_pct | total | per_trade | best | worst | worst_fall | losses_in_a_row | without_best_5 | t |
|---|---|---|---|---|---|---|---|---|---|
| 659 | 49.6 | 571,233 | 867 | 48,717 | -16,354 | -47,418 | 8 | 393,043 | 3.77 |

Months in profit: 39 of 49.

## Year by year

| year | trades | win_pct | total | calls | puts |
|---|---|---|---|---|---|
| 2,019 | 122 | 55 | 205,689 | 111,450 | 94,239 |
| 2,020 | 180 | 55 | 256,523 | 92,722 | 163,801 |
| 2,021 | 167 | 44 | 65,177 | 78,009 | -12,831 |
| 2,022 | 163 | 48 | 73,285 | 61,188 | 12,096 |
| 2,023 | 27 | 33 | -29,440 | -17,861 | -11,579 |

## By trade number in the day

| trade_of_the_day | trades | total |
|---|---|---|
| 1 | 601 | 527,027 |
| 2 | 58 | 44,206 |

## Stress

| case | total |
|---|---|
| as modelled | 571,233 |
| time decay doubled | 571,233 |
| slippage tripled | 397,858 |
| both | 397,858 |

## Checks

- same trades when future data is removed: PASS
- same trades with only 30 days of warm-up (what the daily run has): PASS
- every trade opens and closes on the same day: PASS
- no trade on an expiry day: PASS
