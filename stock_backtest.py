"""Backtest of the Technicals tab's Buy setup as real stock trades on daily bars.

summarize_backtest() in analysis_core only reports how prices moved after each
Buy. This module trades it: it places the planned entry as a buy limit order,
holds one position at a time, and sells at the setup's own stop or targets, a
time limit, or the end of the data, so you get trade-by-trade P/L in dollars.

No Streamlit dependency, so it is unit-tested directly.

How one trade works:
- On a day whose close gives "Buy" (same rules as the Technicals tab), a buy
  limit order is placed at the setup's suggested entry for the next N days.
- It fills at the entry price, or at the open if the stock opens below it.
  An open at or below the stop cancels the order: the setup is already broken.
- On the fill day only the stop is checked (the order of that day's high and
  low is unknown). After that, each day: a gap through the stop or target
  exits at the open; otherwise the stop is checked before the target, so a day
  that touches both counts as a loss.
- "Half at TP1, rest at TP2" sells half at TP1 and moves the stop on the rest
  to the entry price (break-even).
"""
import math

import pandas as pd

from analysis_core import evaluate_strategy_row, finite_float

WARMUP_BARS = 252  # one year, for the 52-week and 200-day lookbacks

TARGETS = {
    "tp1": "TP1 (nearest resistance)",
    "tp2": "TP2 (next resistance)",
    "split": "Half at TP1, rest at TP2",
}

DEFAULTS = dict(
    target="tp1",
    entry_window_days=5,     # how long the buy limit order stays open
    max_hold_days=20,
    capital_per_trade=10_000.0,
    slippage=0.0005,         # 0.05% worse fill each way
    fee_per_trade=0.0,       # $ per order (buy and sell each)
)


def scan_buy_signals(data, start=WARMUP_BARS):
    """Every day the Technicals rules said Buy, with the plan's levels.

    data: daily OHLCV with calculate_indicators() columns (and benchmark
    closes for the relative-strength checks), oldest first. Slow (one full
    rule check per day), so callers should cache it.
    """
    rows = []
    for idx in range(max(start, 1), len(data) - 1):
        sig = evaluate_strategy_row(data, idx)
        if sig["entry_level"] != "Buy":
            continue
        entry, stop = sig["suggested_entry"], sig["stop_loss"]
        if not entry or stop is None or stop >= entry or sig["tp1"] is None:
            continue
        rows.append({
            "idx": idx,
            "date": data.index[idx],
            "setup": sig["setup_type"],
            "entry": float(entry),
            "stop": float(stop),
            "tp1": float(sig["tp1"]),
            "tp2": None if sig["tp2"] is None else float(sig["tp2"]),
            "score": int(sig["core_score"] + sig["supp_score"]),
        })
    return rows


def _fill(data, sig, window):
    """Return (bar position, price) where the buy limit fills, or None."""
    entry, stop = sig["entry"], sig["stop"]
    last = min(sig["idx"] + window, len(data) - 1)
    for j in range(sig["idx"] + 1, last + 1):
        o, lo = float(data["Open"].iat[j]), float(data["Low"].iat[j])
        if o <= stop:
            return None  # opened through the stop: setup broken before we got in
        if o <= entry:
            return j, o
        if lo <= entry:
            return j, entry
    return None


def simulate_stock_trades(data, signals, **settings):
    """Trade the Buy signals one position at a time. Returns a list of trade dicts."""
    cfg = {**DEFAULTS, **settings}
    target_mode = cfg["target"]
    trades = []
    busy_until = -1  # bar position of the last exit (or order expiry)
    n = len(data)
    for sig in signals:
        if sig["idx"] <= busy_until:
            continue
        tp1, tp2 = sig["tp1"], sig["tp2"] if sig["tp2"] is not None else sig["tp1"]
        filled = _fill(data, sig, int(cfg["entry_window_days"]))
        if filled is None:
            busy_until = max(busy_until, min(sig["idx"] + int(cfg["entry_window_days"]), n - 1))
            continue
        fill_i, fill_px = filled
        paid = fill_px * (1 + cfg["slippage"])
        shares = math.floor(cfg["capital_per_trade"] / paid)
        if shares < 1:
            continue

        stop = sig["stop"]
        target = tp1 if target_mode in ("tp1", "split") else tp2
        open_frac = 1.0          # share of the position still held
        sells = []               # (fraction, price, reason)
        exit_i, reason = None, None
        worst_low = float(data["Low"].iat[fill_i])
        best_high = float(data["High"].iat[fill_i])

        def take_targets(j, price_at):
            """Sell at any target the day reached. Returns True when the position is closed."""
            nonlocal open_frac, stop, target, exit_i, reason
            while price_at(target) is not None:
                px, gap = price_at(target)
                if target_mode == "split" and open_frac == 1:
                    sells.append((0.5, px, "TP1" + gap))
                    open_frac, stop, target = 0.5, paid, tp2  # rest: break-even stop, aim for TP2
                    continue
                label = ("TP1" if target_mode == "tp1" else "TP2") + gap
                sells.append((open_frac, px, label))
                exit_i, reason = j, label
                return True
            return False

        j = fill_i
        while j < n:
            o, hi, lo, close = (float(data[c].iat[j]) for c in ("Open", "High", "Low", "Close"))
            worst_low, best_high = min(worst_low, lo), max(best_high, hi)
            if j > fill_i:
                stop_label = "Break-even stop" if open_frac < 1 else "Stop"
                if o <= stop:  # gapped through the stop
                    sells.append((open_frac, o, f"{stop_label} (gap)"))
                    exit_i, reason = j, f"{stop_label} (gap)"
                    break
                if take_targets(j, lambda lvl: (o, " (gap)") if o >= lvl else None):
                    break
            # Daily bars don't show whether the high or the low came first, so
            # the stop is checked before an intraday target (the cautious read).
            # The fill day checks only the stop.
            stop_label = "Break-even stop" if open_frac < 1 else "Stop"
            if lo <= stop:
                sells.append((open_frac, stop, stop_label))
                exit_i, reason = j, stop_label
                break
            if j > fill_i and take_targets(j, lambda lvl: (lvl, "") if hi >= lvl else None):
                break
            if j - fill_i + 1 >= cfg["max_hold_days"]:
                sells.append((open_frac, close, "Time limit"))
                exit_i, reason = j, "Time limit"
                break
            if j == n - 1:
                sells.append((open_frac, close, "Still open"))
                exit_i, reason = j, "Still open"
                break
            j += 1

        got = sum(frac * px for frac, px, _ in sells) * (1 - cfg["slippage"])
        orders = 1 + len(sells)
        pnl = shares * (got - paid) - orders * cfg["fee_per_trade"]
        if any(r.startswith("TP1") for _, _, r in sells) and reason.startswith("Break-even"):
            reason = "TP1, then break-even stop"
        elif target_mode == "split" and any(r.startswith("TP1") for _, _, r in sells) and reason == "Time limit":
            reason = "TP1, then time limit"
        trades.append({
            "signal_date": sig["date"].date(),
            "entry_date": data.index[fill_i].date(),
            "exit_date": data.index[exit_i].date(),
            "setup": sig["setup"],
            "score": sig["score"],
            "shares": shares,
            "entry": round(paid, 2),
            "stop": round(sig["stop"], 2),
            "tp1": round(tp1, 2),
            "tp2": round(tp2, 2),
            "exit": round(got, 2),
            "exit_reason": reason,
            "days_held": exit_i - fill_i + 1,
            "return_pct": got / paid - 1,
            "r_multiple": (got - paid) / (paid - sig["stop"]) if paid > sig["stop"] else 0.0,
            "pnl": round(pnl, 2),
            "worst_pct": worst_low / paid - 1,
            "best_pct": best_high / paid - 1,
            "still_open": reason == "Still open",
        })
        busy_until = exit_i
    return trades


def summarize(trades, data=None, start=WARMUP_BARS, capital=DEFAULTS["capital_per_trade"]):
    """Headline numbers. With data, also buy-and-hold over the tested days for comparison."""
    if not trades:
        return {}
    t = pd.DataFrame(trades)
    wins, losses = t[t["pnl"] > 0], t[t["pnl"] <= 0]
    gross_win, gross_loss = wins["pnl"].sum(), -losses["pnl"].sum()
    equity = t["pnl"].cumsum()
    out = {
        "trades": len(t),
        "win_rate": float((t["pnl"] > 0).mean()),
        "avg_win": float(wins["pnl"].mean()) if len(wins) else 0.0,
        "avg_loss": float(losses["pnl"].mean()) if len(losses) else 0.0,
        "total_pnl": float(t["pnl"].sum()),
        "avg_return": float(t["return_pct"].mean()),
        "avg_r": float(t["r_multiple"].mean()),
        "profit_factor": float(gross_win / gross_loss) if gross_loss > 0 else math.inf,
        "max_drawdown": float(min((equity - equity.cummax()).min(), 0.0)),
        "avg_days": float(t["days_held"].mean()),
        "exit_reasons": t["exit_reason"].value_counts().to_dict(),
        "by_setup": {
            setup: {"trades": len(g), "win_rate": float((g["pnl"] > 0).mean()), "pnl": float(g["pnl"].sum())}
            for setup, g in t.groupby("setup")
        },
    }
    if data is not None and len(data) > start:
        first, last = finite_float(data["Close"].iat[start]), finite_float(data["Close"].iat[-1])
        out["buy_hold_pnl"] = capital * (last / first - 1) if first else 0.0
        out["tested_days"] = len(data) - start
        out["days_in_trade"] = int(t["days_held"].sum())
    return out


def run_stock_backtest(data, signals=None, **settings):
    """Scan (unless signals are given), trade and summarize."""
    if data is None or len(data) <= WARMUP_BARS + 1:
        return {"signals": [], "trades": [], "summary": {}}
    if signals is None:
        signals = scan_buy_signals(data)
    cfg = {**DEFAULTS, **settings}
    trades = simulate_stock_trades(data, signals, **cfg)
    return {
        "signals": signals,
        "trades": trades,
        "summary": summarize(trades, data, capital=cfg["capital_per_trade"]),
    }


def verdict(summary, signal_count=0):
    """Plain-English headline, explanation and tone for the result banner."""
    if not summary:
        if signal_count:
            return ("No trades filled",
                    f"The rules said Buy on {signal_count} days, but price never came back to the planned entry "
                    "before the order expired. Try a longer order window.", "neutral")
        return ("No Buy signals",
                "The Technicals rules never gave a Buy on these years, so there is nothing to test.", "neutral")
    n, pf, wr = summary["trades"], summary["profit_factor"], summary["win_rate"]
    small = " Under 30 trades is a small sample, so treat this as a first look." if n < 30 else ""
    pf_text = "no losing trades" if math.isinf(pf) else f"wins outweighed losses {pf:.1f} to 1"
    if pf >= 1.3:
        return "Made money in the test", f"{n} trades, {wr:.0%} winners, and {pf_text}.{small}", "bullish_strong"
    if pf >= 1.0:
        return ("About break-even",
                f"{n} trades, {wr:.0%} winners. Wins and losses nearly cancel out ({pf:.2f} to 1).{small}", "moderate")
    return ("Lost money in the test",
            f"{n} trades, {wr:.0%} winners. Losses outweighed wins ({pf:.2f} to 1).{small}", "bearish")
