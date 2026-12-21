"""Tidegate: an hourly paper-trading bot for agent-fun/bars-replay/v1.

The scored window is a forward 72 hours that does not exist when entries
close, so the design goal is robustness across market directions, not a fit
to the dev window. Parameters were picked on rolling 72-bar windows of the
kit dev data plus a return-mirrored copy of it (so a down-trending dev set
cannot teach the bot to simply hide in cash):

- Open 55% invested, equal weight across every priced symbol, keeping 45%
  dry powder. Equal weight is the buy-and-hold baseline's shape; starting
  lighter means a falling first day hurts less than it hurts the baseline,
  and the cash funds later tilts without forced selling.
- Let that basket run for 24 bars. From bar 24, rebalance every 12 bars
  toward the top 5 symbols by volatility-normalised log momentum
  (12-bar return weighted 2, 24- and 48-bar weighted 1, each divided by
  hourly volatility times sqrt(lookback)). Only positive scores are held.
- Gross exposure follows breadth: 15% when no symbol scores positive,
  rising linearly to 95% when all do. In a broad rally the bot is nearly
  fully invested like the baseline; in a broad slide it mostly sits out,
  which is where it can beat buy-and-hold.
- A 3%-of-equity no-trade band keeps turnover (10 bps fee + 5 bps slippage
  + pool impact per fill) from eating the edge. The band is dropped at the
  bar-48 rebalance if fewer than 12 orders have been sent, so the entry
  comfortably clears the 8-trade guardrail even in a quiet window.
- Rebalances are two-step: sells go out on the rebalance bar, the buys they
  fund on the next bar, because a sell's proceeds never fund a buy in the
  same reply.

Orders decided on bar k fill at bar k+1's open, so every decision uses only
closes already seen (warm-up bars included, for history). No clock, no
environment, no randomness: two executions produce identical order logs.
"""

import math
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

INITIAL_GROSS = 0.55
FIRST_REBALANCE = 24
REBALANCE_EVERY = 12
LOOKBACKS = ((12, 2.0), (24, 1.0), (48, 1.0))
TOP_K = 5
GROSS_MIN = 0.15
GROSS_MAX = 0.95
BAND = 0.03
MAX_WEIGHT = 0.25
MAX_SLIPPAGE_BPS = 1000
MIN_ORDER_FRACTION = 0.002  # of equity; smaller trades are not worth fees
GUARDRAIL_CHECK_BAR = 48
GUARDRAIL_MIN_ORDERS = 12

history = {}           # symbol -> [close, ...] in arrival order
started = False        # initial allocation sent
deferred_target = None  # {symbol: target weight} buys to send after sells
orders_sent = 0
peak_equity = 0        # highest equity seen, for the drawdown brake
DRAWDOWN_BRAKE = 0.12  # past this drawdown from peak, halve gross exposure


def record_closes(state, batch):
    """Append this batch's fresh close per symbol; return priced symbols.

    Only symbols with a bar in this batch get a new history point: repeating
    a stale close would damp measured volatility and momentum with flat
    fake hours.
    """
    fresh = {bar["symbol"] for bar in batch.get("bars", [])}
    priced = []
    for info in state.hello["symbols"]:
        symbol = info["symbol"]
        raw = state.close(symbol)
        if raw is None:
            continue
        priced.append(symbol)
        if symbol in fresh:
            history.setdefault(symbol, []).append(raw / 10 ** info["price_scale"])
    return priced


def momentum_score(symbol):
    """Volatility-normalised momentum, or None without enough history."""
    closes = history.get(symbol, [])
    total = 0.0
    weight_sum = 0.0
    for lookback, weight in LOOKBACKS:
        if len(closes) <= lookback:
            continue
        ret = math.log(closes[-1] / closes[-1 - lookback])
        hourly = [math.log(closes[j] / closes[j - 1])
                  for j in range(len(closes) - lookback, len(closes))]
        vol = statistics.pstdev(hourly) if len(hourly) > 2 else 0.01
        vol = max(vol, 0.002)
        total += weight * ret / (vol * math.sqrt(lookback))
        weight_sum += weight
    if weight_sum == 0:
        return None
    return total / weight_sum


def target_weights(priced):
    """{symbol: weight} from scores and breadth, or None if unscored."""
    scores = {}
    for symbol in priced:
        value = momentum_score(symbol)
        if value is not None:
            scores[symbol] = value
    if not scores:
        return None
    breadth = sum(1 for value in scores.values() if value > 0) / len(scores)
    gross = GROSS_MIN + (GROSS_MAX - GROSS_MIN) * breadth
    ranked = sorted(scores, key=lambda s: (-scores[s], s))
    candidates = [s for s in ranked[:TOP_K] if scores[s] > 0]
    if not candidates:
        return {}
    each = min(MAX_WEIGHT, gross / len(candidates))
    return {s: each for s in candidates}


def current_weights(state):
    equity = state.equity
    if equity <= 0:
        return {}
    return {symbol: state.value(symbol, holding.qty) / equity
            for symbol, holding in state.positions.items()}


def min_order_units(state):
    return max(int(state.hello["fees"]["min_notional_quote_units"]),
               int(MIN_ORDER_FRACTION * state.equity))


def buy_orders(state, target, current, band):
    """Buys moving current weights toward target, limited by cash and caps."""
    equity = state.equity
    wanted = []
    for symbol in sorted(target):
        diff = target[symbol] - current.get(symbol, 0.0)
        if diff > band:
            wanted.append((symbol, int(diff * equity)))
    total = sum(amount for _, amount in wanted)
    if total > state.cash and total > 0:
        wanted = [(s, amount * state.cash // total) for s, amount in wanted]
    orders = []
    for symbol, amount in wanted:
        amount = min(amount, state.weight_room(symbol))
        if amount >= min_order_units(state):
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": amount,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
    return orders


def sell_orders(state, target, current, band):
    """Sells trimming overweight or dropped symbols toward target."""
    equity = state.equity
    orders = []
    for symbol in sorted(current):
        excess = current[symbol] - target.get(symbol, 0.0)
        if excess <= band:
            continue
        holding = state.positions[symbol]
        value = state.value(symbol, holding.qty)
        if value <= 0:
            continue
        sell_value = min(value, int(excess * equity))
        if sell_value < min_order_units(state):
            continue
        qty = holding.qty if sell_value >= value * 0.999 else holding.qty * sell_value // value
        if qty > 0:
            orders.append({"side": "sell", "symbol": symbol, "qty": qty,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
    return orders


def opening_orders(state, priced):
    """The first allocation: INITIAL_GROSS split equally, band bypassed."""
    if not priced:
        return []
    each = INITIAL_GROSS / len(priced)
    target = {s: each for s in priced}
    return buy_orders(state, target, {}, band=0.0)


def on_batch(state, batch):
    global started, deferred_target, orders_sent, peak_equity
    priced = record_closes(state, batch)
    peak_equity = max(peak_equity, state.equity)
    if state.warming_up:
        return []
    bar = state.seq - state.warmup_bars

    if not started:
        orders = opening_orders(state, priced)
        if orders:
            started = True
        orders_sent += len(orders)
        return orders

    if deferred_target is not None:
        target = deferred_target
        deferred_target = None
        band = 0.0 if bar > GUARDRAIL_CHECK_BAR and orders_sent < GUARDRAIL_MIN_ORDERS else BAND
        orders = buy_orders(state, target, current_weights(state), band)
        orders_sent += len(orders)
        return orders

    if bar < FIRST_REBALANCE or (bar - FIRST_REBALANCE) % REBALANCE_EVERY != 0:
        return []
    target = target_weights(priced)
    if target is None:
        return []
    if peak_equity > 0 and state.equity < peak_equity * (1 - DRAWDOWN_BRAKE):
        # Drawdown brake: protect the 25% max-drawdown guardrail by halving
        # exposure while equity sits well below its peak.
        target = {s: w / 2 for s, w in target.items()}
    band = 0.0 if bar >= GUARDRAIL_CHECK_BAR and orders_sent < GUARDRAIL_MIN_ORDERS else BAND
    current = current_weights(state)
    sells = sell_orders(state, target, current, band)
    if sells:
        deferred_target = target
        orders_sent += len(sells)
        return sells
    orders = buy_orders(state, target, current, band)
    orders_sent += len(orders)
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
