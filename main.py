"""Tidegate Snapback — hourly SOL/USDC paper-trading bot.

Idea: on hourly bars these names overshoot. A name that has fallen far
more than its own volatility over 24h, but has started to stabilise over
the last 12h, tends to snap back harder than the names that held up. So in
a weak or mixed tape the bot buys the three most oversold-but-stabilising
names. When breadth flips — most of the universe rising over 24h — the
same ranking switches to plain 12h momentum, so a genuine rally is ridden
instead of faded. Size follows breadth, and a hard per-position stop plus
a profit lock keep single-name blowups from eating the book.

Deterministic: no clock, no network, no randomness. Orders are decided on
bar k and fill at bar k+1 open (harness latency), so every signal uses only
closes already seen.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

HISTORY = {}          # symbol -> list of closes (ints, price_scale units)
ENTRY_REF = {}        # symbol -> close when the position was (re)opened
PEAK_REF = {}         # symbol -> highest close since entry
ORDERS_SENT = 0
TOP_K = 3
REBALANCE_EVERY = 12  # bars between rotation decisions (fees punish churn)
STOP_PCT = 0.10       # exit a position down this much from its entry ref
LOCK_PCT = 0.25       # exit a position up this much (may re-enter later)
TRAIL_PCT = 0.12      # exit if it falls this far from its peak while in profit
BAND = 0.08           # no-trade band, as a fraction of equity


def _ret(closes, n):
    if len(closes) <= n or closes[-1 - n] <= 0:
        return None
    return closes[-1] / closes[-1 - n] - 1.0


def _vol(closes, n=24):
    if len(closes) <= n:
        return None
    rets = [math.log(closes[j] / closes[j - 1]) for j in range(len(closes) - n, len(closes))
            if closes[j] > 0 and closes[j - 1] > 0]
    if len(rets) < 8:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets)
    return math.sqrt(var) or 1e-9


def _z(closes, n, v):
    r = _ret(closes, n)
    if r is None or v is None:
        return None
    return r / (v * math.sqrt(n))


def _score(closes, breadth_frac):
    """Snapback score in a weak tape, 12h momentum score in a strong one."""
    v = _vol(closes, 24)
    z24 = _z(closes, 24, v)
    z12 = _z(closes, 12, v)
    if z24 is None or z12 is None:
        return None
    if breadth_frac >= 0.5:
        return z12
    return -z24 + 0.5 * z12


def _target_weights(state):
    breadth = 0
    seen = 0
    for closes in HISTORY.values():
        r24 = _ret(closes, 24)
        if r24 is not None:
            seen += 1
            if r24 > 0:
                breadth += 1
    if seen == 0:
        return {}
    frac = breadth / seen
    scores = {}
    for sym, closes in HISTORY.items():
        s = _score(closes, frac)
        if s is not None:
            scores[sym] = s
    if not scores:
        return {}
    ranked = sorted(scores, key=lambda s: (-scores[s], s))
    # Hysteresis: a held name that is still in the top 5 keeps its slot, so
    # near-ties in the ranking don't churn the book and pay fees twice.
    chosen = [s for s in ranked[:5] if s in state.positions and scores[s] > 0][:TOP_K]
    for s in ranked:
        if len(chosen) >= TOP_K:
            break
        if s not in chosen and scores[s] > 0:
            chosen.append(s)
    if not chosen:
        return {}
    if frac >= 0.5:
        weight = 0.22       # tide in: ride momentum at size
    elif frac >= 0.25:
        weight = 0.18       # mixed: snapback, slightly smaller
    else:
        weight = 0.13       # washout: snapback probes, falling knives exist
    return {s: weight for s in chosen}


def on_batch(state, batch):
    global ORDERS_SENT
    for bar in batch["bars"]:
        HISTORY.setdefault(bar["symbol"], []).append(int(bar["c"]))
    if state.warming_up:
        return []

    orders = []
    equity = state.equity
    if equity <= 0:
        return []

    # Hourly risk exits, independent of the rotation clock.
    exiting = set()
    for sym, holding in list(state.positions.items()):
        closes = HISTORY.get(sym) or []
        if not closes:
            continue
        now = closes[-1]
        ref = ENTRY_REF.get(sym, now)
        PEAK_REF[sym] = max(PEAK_REF.get(sym, now), now)
        peak = PEAK_REF[sym]
        if now <= ref * (1 - STOP_PCT) or now >= ref * (1 + LOCK_PCT) or (
            now > ref and now <= peak * (1 - TRAIL_PCT)
        ):
            orders.append({"side": "sell", "symbol": sym, "qty": holding.qty,
                           "max_slippage_bps": 300})
            exiting.add(sym)
            ENTRY_REF.pop(sym, None)
            PEAK_REF.pop(sym, None)

    # Rotation decision every REBALANCE_EVERY bars once 25 closes exist;
    # late in the run, rotate more often if the trade guardrail is at risk.
    ready = any(len(c) >= 25 for c in HISTORY.values())
    cadence = REBALANCE_EVERY
    if state.seq >= 48 and ORDERS_SENT < 8:
        cadence = 3
    if ready and state.seq % cadence == 0:
        targets = _target_weights(state)
        # Trim or close positions that are out of the target set / oversized.
        for sym, holding in list(state.positions.items()):
            if sym in exiting:
                continue
            cur = state.value(sym, holding.qty)
            want = int(targets.get(sym, 0.0) * equity)
            if cur - want > BAND * equity and cur > 0:
                frac = min(1.0, (cur - want) / cur)
                qty = holding.qty if frac >= 0.98 else int(holding.qty * frac)
                if qty > 0:
                    orders.append({"side": "sell", "symbol": sym, "qty": qty,
                                   "max_slippage_bps": 300})
                    if frac >= 0.98:
                        ENTRY_REF.pop(sym, None)
                        PEAK_REF.pop(sym, None)
        # Buy toward target, respecting the weight cap and available cash.
        cash = state.cash
        for sym in sorted(targets, key=lambda s: -targets[s]):
            if sym in exiting:
                continue
            held = state.positions.get(sym)
            cur = state.value(sym, held.qty) if held else 0
            want = int(targets[sym] * equity)
            room = state.weight_room(sym)
            spend = min(want - cur, room, cash)
            if spend > BAND * equity and spend >= 1_000_000:
                orders.append({"side": "buy", "symbol": sym,
                               "notional_quote_units": int(spend),
                               "max_slippage_bps": 300})
                cash -= int(spend)
                closes = HISTORY.get(sym) or []
                if closes and sym not in ENTRY_REF:
                    ENTRY_REF[sym] = closes[-1]
                    PEAK_REF[sym] = closes[-1]

    ORDERS_SENT += len(orders)
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
