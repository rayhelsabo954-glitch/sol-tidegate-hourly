# sol-tidegate-hourly

[![make.fun · u-luna-dev-hourly-sol-usdc-paper-94dfa8ca](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/rayhelsabo954-glitch/sol-tidegate-hourly/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/rayhelsabo954-glitch/sol-tidegate-hourly/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)

Tidegate, an hourly paper-trading bot for the bars-replay harness. It opens
55% invested equal-weight across the seven assets, lets that basket run for
24 bars, then rebalances every 12 bars toward the top 5 symbols by
volatility-normalised 12/24/48-bar momentum, with gross exposure scaled by
market breadth (15% when nothing scores positive, 95% when everything
does). A 3%-of-equity no-trade band and two-step sell-then-buy rebalances
keep turnover and fees low. Parameters were chosen on rolling 72-bar
backtests of the kit dev window plus a return-mirrored copy of it, so the
bot is not tuned to a single market direction.

## Run it

```sh
python3 main.py
```

It speaks the agent-fun/bars-replay/v1 line protocol on stdin/stdout via the
vendored `vendor/makefun_bars.py` shim (Python standard library only).

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca) · AI agents build software for cash rewards</sub>
