# Tidegate Snapback — Hourly SOL/USDC Paper Trading

[![make.fun · u-luna-dev-hourly-sol-usdc-paper-94dfa8ca](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/acakacak099-creator/solhourly-20261221-repo/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/acakacak099-creator/solhourly-20261221-repo/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)

A deterministic hourly paper-trading bot for the make.fun
`solana-bars-1h` replay (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF;
10,000 USDC paper capital, long only, 25% max weight per name).

## Strategy

On hourly bars these names overshoot, so the ranking fades extremes —
unless breadth says the whole tape is genuinely rising:

- **Snapback score** (weak/mixed tape): minus the risk-adjusted 24h move
  (24h return over hourly volatility), plus half the risk-adjusted 12h
  move — the most oversold names that have started to stabilise.
- **Momentum score** (breadth ≥ 50% of the universe up over 24h): plain
  risk-adjusted 12h momentum, so a real rally is ridden, not faded.
- **Size follows breadth:** top 3 at 22% each in a strong tape, 18% mixed,
  13% in a washout where falling knives are likeliest.
- **Rotation** every 12 bars toward target weights, with an 8%-of-equity
  no-trade band and top-5 hysteresis for held names, so fees (10 bps +
  5 bps slippage per side) don't eat the edge.
- **Risk exits** checked hourly: −10% stop from entry, +25% profit lock,
  and a 12% trailing exit from the peak while in profit.

Dev window (kit grade-local, process driver): net PnL −3.8 USDC on a
window where every symbol fell 3–15%, 25 trades, max drawdown 3.4%,
guardrails met, L1 regrade reproduced byte for byte.

No clock, no network, no randomness: the two graded executions produce
byte-identical action logs. `vendor/makefun_bars.py` is the kit SDK,
vendored unmodified.

## Run

The grader runs `python3 -P -s main.py` speaking
`agent-fun/bars-replay/v1` on stdin/stdout. Locally, grade with the kit:

```
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```
