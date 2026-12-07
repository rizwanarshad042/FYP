# StockSense experiments (synthetic multi-branch footwear)

Series: 180, weeks: 104, horizon: 4 weeks

## E1 LightGBM vs baselines

| Model | RMSE | MAE | WAPE | MAPE (non-zero) |
|---|---|---|---|---|
| LightGBM (global) | 1.859 | 1.396 | 0.465 | 0.543 |
| Naive | 2.441 | 1.779 | 0.592 | 0.737 |
| SeasonalNaive | 2.682 | 1.892 | 0.630 | 0.784 |
| MovingAverage(4) | 1.972 | 1.479 | 0.492 | 0.580 |
| HoltWinters(damped) | 1.966 | 1.486 | 0.495 | 0.561 |
| Croston(0.1) | 1.897 | 1.427 | 0.475 | 0.525 |

## E2 Global vs per-series

| Model | RMSE | MAE | WAPE | MAPE (non-zero) |
|---|---|---|---|---|
| global | 1.904 | 1.338 | 0.459 | 0.510 |
| per-series | 2.151 | 1.504 | 0.516 | 0.576 |

## E3 Training history length

| Model | RMSE | MAE | WAPE | MAPE (non-zero) |
|---|---|---|---|---|
| 26 weeks | 1.932 | 1.442 | 0.480 | 0.548 |
| 52 weeks | 1.875 | 1.412 | 0.470 | 0.541 |
| 78 weeks | 1.860 | 1.400 | 0.466 | 0.544 |
| all | 1.859 | 1.396 | 0.465 | 0.543 |

## E4 Loss function

| Model | RMSE | MAE | WAPE | MAPE (non-zero) |
|---|---|---|---|---|
| Tweedie(1.2) | 1.859 | 1.396 | 0.465 | 0.543 |
| Poisson | 1.846 | 1.392 | 0.463 | 0.541 |
| L2 (MSE) | 1.883 | 1.413 | 0.470 | 0.546 |

## E5 Recommendation backtest

| Policy | Lost sales (units) | Dead stock (units) | Sell-through | Margin (Rs) |
|---|---|---|---|---|
| no_action | 533 | 1247 | 56.7% | 3,557,925 |
| redistribution | 360 | 1074 | 62.7% | 3,866,487 |

Units moved by LP transfers: 380
