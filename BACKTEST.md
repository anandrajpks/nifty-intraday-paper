# Backtest of the frozen rules

2019-02-11 to 2026-12-11. One lot of 65. Rupees after costs, before income tax. Option prices are MODELLED (not real quotes).

| trades | win_pct | total | per_trade | best | worst | worst_fall | losses_in_a_row | without_best_5 | t |
|---|---|---|---|---|---|---|---|---|---|
| 1,069 | 42.1 | 307,188 | 287 | 56,163 | -11,764 | -102,533 | 10 | 154,269 | 1.92 |

Months in profit: 53 of 95.

## Year by year

| year | trades | win_pct | total | calls | puts |
|---|---|---|---|---|---|
| 2,019 | 109 | 40 | 42,567 | 50,332 | -7,766 |
| 2,020 | 154 | 42 | 55,954 | -31,255 | 87,210 |
| 2,021 | 149 | 37 | -37,921 | 12,153 | -50,074 |
| 2,022 | 148 | 39 | -10,673 | 41,708 | -52,381 |
| 2,023 | 130 | 45 | 39,855 | 31,947 | 7,908 |
| 2,024 | 122 | 47 | 145,552 | 38,100 | 107,452 |
| 2,025 | 125 | 43 | 3,629 | -12,552 | 16,181 |
| 2,026 | 132 | 45 | 68,227 | -4,074 | 72,301 |

## By trade number in the day

| trade_of_the_day | trades | total |
|---|---|---|
| 1 | 983 | 306,704 |
| 2 | 81 | 7,255 |
| 3 | 5 | -6,770 |

## Stress

| case | total |
|---|---|
| as modelled | 307,188 |
| time decay doubled | 63,781 |
| slippage tripled | 135,279 |
| both | -107,183 |

## Checks

- same trades when future data is removed: PASS
- same trades with only 30 days of warm-up (what the daily run has): PASS
- every trade opens and closes on the same day: PASS
- no trade on an expiry day: PASS
