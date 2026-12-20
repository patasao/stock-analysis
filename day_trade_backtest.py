"""Backtest of the Day Trade Options Signal on historical 5-minute bars.

Free historical option prices are hard to get, so this replays the CALL / PUT
signal on stock 5-minute bars and *estimates* what the option would have done
with the Black-Scholes formula (stock price, an assumed IV, and the time left
to expiry). Real fills differ: IV moves, and the bid-ask spread costs extra.

No Streamlit dependency, so it is unit-tested directly.

How one test day works:
- From 30 minutes after the open (6 bars), every 5-minute bar is read the same
  way the Prefill button reads it (VWAP, highs/lows, RSI now and 30 min ago,
  trend since the open, SPY/QQQ) and scored with score_day_trade_signal().
- The "Entry" field can't be seen on the chart by a program, so it uses a
  mechanical stand-in: a pullback that touched VWAP (or the last swing level)
  and closed back on the trend side, on a bar that isn't oversized.
- A CALL or PUT signal buys the option at the *next* bar's open (no peeking).
- It sells at the take-profit %, the stop-loss %, after the max hold time, or
  at the last bar of the day. One trade at a time, at most 3 a day by
  default, and no new trades in the last 30 minutes.
"""
import math
from datetime import time

import numpy as np
import pandas as pd

from day_trade_core import BARS_30_MIN, _wilder_rsi, market_read, score_day_trade_signal

MINUTES_PER_YEAR = 365 * 24 * 60
SESSION_CLOSE = time(16, 0)
LAST_ENTRY = time(15, 30)
BIG_BAR_MULT = 2.0      # a bar this many times the average range counts as a chase
RETEST_TOUCH = 0.0015   # within 0.15% of VWAP or the swing level counts as a touch

DEFAULTS = dict(
    take_profit=0.50,     # +50% on the option premium
    stop_loss=0.30,       # -30% on the option premium
    max_hold_bars=12,     # 60 minutes
    max_trades_per_day=3,
    iv=0.45,              # 45% implied volatility
    days_to_expiry=0,     # 0 = expires the same day (0DTE)
    strike_offset=0.0,    # 0 = at the money; 0.01 = 1% out of the money
    rate=0.04,
    slippage=0.03,        # pay 3% of the premium extra on the way in, get 3% less on the way out
    fee_per_contract=0.65,
)


# ---------------------------------------------------------------- option model

def _norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_price(spot, strike, years, iv, rate, side):
    """Black-Scholes price of one option share. side is 'CALL' or 'PUT'."""
    if years <= 0 or iv <= 0:
        return max(spot - strike, 0.0) if side == "CALL" else max(strike - spot, 0.0)
    sd = iv * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + iv * iv / 2) * years) / sd
    d2 = d1 - sd
    disc = math.exp(-rate * years)
    if side == "CALL":
        return spot * _norm_cdf(d1) - strike * disc * _norm_cdf(d2)
    return strike * disc * _norm_cdf(-d2) - spot * _norm_cdf(-d1)


def bs_delta(spot, strike, years, iv, rate, side):
    if years <= 0 or iv <= 0:
        itm = spot > strike if side == "CALL" else spot < strike
        return (1.0 if itm else 0.0) * (1 if side == "CALL" else -1)
    d1 = (math.log(spot / strike) + (rate + iv * iv / 2) * years) / (iv * math.sqrt(years))
    return _norm_cdf(d1) if side == "CALL" else _norm_cdf(d1) - 1


def years_left(stamp, expiry_day_offset):
    """Years from a bar's timestamp to 4 pm on the expiry day (min one minute)."""
    close = stamp.replace(hour=SESSION_CLOSE.hour, minute=0, second=0, microsecond=0)
    minutes = (close - stamp).total_seconds() / 60 + expiry_day_offset * 1440
    return max(minutes, 1.0) / MINUTES_PER_YEAR


# ---------------------------------------------------------------- chart reads

def _session_ids(index):
    return pd.Index(index.date)


def read_all_bars(df):
    """read_intraday() for every bar at once, as a DataFrame indexed like df.

    Bar k of a session gets the same values read_intraday() would return if
    the data stopped at that bar, with RSI warmed up across earlier days.
    """
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    day = _session_ids(df.index)
    g = lambda s: s.groupby(day, sort=False)  # noqa: E731

    volume = df["Volume"].fillna(0)
    typical = (df["High"] + df["Low"] + df["Close"]) / 3
    cum_volume = g(volume).cumsum()
    vwap = (g(typical * volume).cumsum() / cum_volume.replace(0, np.nan)).fillna(df["Close"])

    k = g(df["Close"]).cumcount()
    above = g((df["Close"] > vwap).astype(float)).transform(lambda s: s.rolling(3, min_periods=1).min()) == 1
    below = g((df["Close"] < vwap).astype(float)).transform(lambda s: s.rolling(3, min_periods=1).min()) == 1
    hold = np.where(above, "above", np.where(below, "below", "cross"))

    hi3 = g(df["High"]).transform(lambda s: s.rolling(3).max())
    lo3 = g(df["Low"]).transform(lambda s: s.rolling(3).min())
    hi3_prev, lo3_prev = g(hi3).shift(3), g(lo3).shift(3)
    hhhl = (k >= 5) & (hi3 > hi3_prev) & (lo3 > lo3_prev)
    lhll = (k >= 5) & (hi3 < hi3_prev) & (lo3 < lo3_prev)
    structure = np.where(hhhl, "hhhl", np.where(lhll, "lhll", "mixed"))

    prior_hi = g(df["High"]).transform(lambda s: s.shift(1).rolling(5, min_periods=1).max())
    prior_lo = g(df["Low"]).transform(lambda s: s.shift(1).rolling(5, min_periods=1).min())
    new_high, new_low = df["High"] > prior_hi, df["Low"] < prior_lo
    push = np.where(new_high & ~new_low, "hi", np.where(new_low & ~new_high, "lo", "no"))

    rsi = _wilder_rsi(df["Close"])
    open_price = g(df["Open"]).transform("first")
    close_by_k = df["Close"].groupby(day, sort=False)
    price_30m = close_by_k.transform(lambda s: s.shift(BARS_30_MIN).fillna(s.iloc[0]))

    return pd.DataFrame({
        "price": df["Close"],
        "vwap": vwap,
        "hold": hold,
        "structure": structure,
        "push": push,
        "rsi_now": rsi,
        "rsi_30m": rsi.shift(BARS_30_MIN),
        "open_price": open_price,
        "price_30m": price_30m,
        "bars_today": k + 1,
    }, index=df.index)


def entry_type(df, reads):
    """Mechanical stand-in for the Entry field: 'retest', 'chase' or 'none'.

    Call side (price above VWAP): the bar's low dipped to within 0.15% of VWAP
    or of the swing high from 3-6 bars back, and it closed above that level.
    Put side mirrors it. A bar over 2x the average range of the last 12 bars
    is a chase.
    """
    day = _session_ids(df.index)
    rng = df["High"] - df["Low"]
    avg_rng = rng.groupby(day, sort=False).transform(lambda s: s.shift(1).rolling(12, min_periods=3).mean())
    chase = rng > BIG_BAR_MULT * avg_rng

    swing_hi = df["High"].groupby(day, sort=False).transform(lambda s: s.shift(3).rolling(3).max())
    swing_lo = df["Low"].groupby(day, sort=False).transform(lambda s: s.shift(3).rolling(3).min())
    vwap, close = reads["vwap"], df["Close"]

    def touched_from_above(level):
        return (df["Low"] <= level * (1 + RETEST_TOUCH)) & (close > level)

    def touched_from_below(level):
        return (df["High"] >= level * (1 - RETEST_TOUCH)) & (close < level)

    call_retest = (close > vwap) & (touched_from_above(vwap) | touched_from_above(swing_hi))
    put_retest = (close < vwap) & (touched_from_below(vwap) | touched_from_below(swing_lo))
    return pd.Series(
        np.where(chase, "chase", np.where(call_retest | put_retest, "retest", "none")), index=df.index
    )


def market_reads(spy, qqq, index):
    """market_read() for every timestamp in index, from SPY/QQQ bars up to that time."""
    if spy is None or spy.empty:
        return pd.DataFrame({"spy_vwap": "at", "market": "flat"}, index=index)
    s = read_all_bars(spy).reindex(index, method="ffill")
    q = read_all_bars(qqq).reindex(index, method="ffill") if qqq is not None and not qqq.empty else None
    rows = []
    for ts in index:
        sr = s.loc[ts]
        if pd.isna(sr["price"]):
            rows.append({"spy_vwap": "at", "market": "flat"})
            continue
        qr = None if q is None or pd.isna(q.loc[ts, "price"]) else q.loc[ts].to_dict()
        rows.append(market_read(sr.to_dict(), qr))
    return pd.DataFrame(rows, index=index)


def score_all_bars(df, spy=None, qqq=None):
    """CALL / PUT / SKIP for every bar, with the reads behind it."""
    reads = read_all_bars(df)
    reads["entry"] = entry_type(df.loc[reads.index], reads)
    reads = reads.join(market_reads(spy, qqq, reads.index))
    sides, call_scores, put_scores = [], [], []
    for row in reads.itertuples():
        result = score_day_trade_signal(
            price=row.price, vwap=row.vwap, hold=row.hold, structure=row.structure, push=row.push,
            rsi_now=row.rsi_now, rsi_30m=row.rsi_30m, spy_vwap=row.spy_vwap, market=row.market,
            entry=row.entry, open_price=row.open_price, price_30m=row.price_30m,
        )
        sides.append(result["side"])
        call_scores.append(result["call_score"])
        put_scores.append(result["put_score"])
    reads["side"] = sides
    reads["call_score"] = call_scores
    reads["put_score"] = put_scores
    return reads


# ---------------------------------------------------------------- trades

def _strike(spot, side, offset):
    return spot * (1 + offset) if side == "CALL" else spot * (1 - offset)


def simulate_trades(df, signals, **settings):
    """Walk the bars and trade the signals. Returns a list of trade dicts."""
    cfg = {**DEFAULTS, **settings}
    df = df.loc[signals.index]
    trades = []
    stamps = list(df.index)
    days = _session_ids(df.index)
    per_day = {}
    i, n = 0, len(stamps)
    while i < n - 1:
        side = signals["side"].iat[i]
        ts = stamps[i]
        tradable = (
            side in ("CALL", "PUT")
            and signals["bars_today"].iat[i] > BARS_30_MIN
            and ts.time() < LAST_ENTRY
            and days[i + 1] == days[i]
            and per_day.get(days[i], 0) < cfg["max_trades_per_day"]
        )
        if not tradable:
            i += 1
            continue

        entry_i = i + 1
        entry_ts = stamps[entry_i]
        spot0 = float(df["Open"].iat[entry_i])
        strike = _strike(spot0, side, cfg["strike_offset"])
        price = lambda spot, stamp: bs_price(  # noqa: E731
            spot, strike, years_left(stamp, cfg["days_to_expiry"]), cfg["iv"], cfg["rate"], side
        )
        mid0 = price(spot0, entry_ts)
        if mid0 <= 0.005:
            i += 1
            continue
        paid = mid0 * (1 + cfg["slippage"])
        tp_level, sl_level = paid * (1 + cfg["take_profit"]), paid * (1 - cfg["stop_loss"])

        best = worst = 0.0
        exit_i, exit_mid, reason = None, None, None
        j = entry_i
        while True:
            bar_end = stamps[j] + pd.Timedelta(minutes=5)
            hi, lo, close = (float(df[c].iat[j]) for c in ("High", "Low", "Close"))
            good, bad = (hi, lo) if side == "CALL" else (lo, hi)
            good_mid, bad_mid = price(good, bar_end), price(bad, bar_end)
            best = max(best, good_mid / paid - 1)
            worst = min(worst, bad_mid / paid - 1)
            last_of_day = j + 1 >= n or days[j + 1] != days[j]
            if bad_mid <= sl_level:  # if both hit in one bar, assume the stop came first
                exit_i, exit_mid, reason = j, sl_level, "SL"
            elif good_mid >= tp_level:
                exit_i, exit_mid, reason = j, tp_level, "TP"
            elif last_of_day:
                exit_i, exit_mid, reason = j, price(close, bar_end), "End of day"
            elif j - entry_i + 1 >= cfg["max_hold_bars"]:
                exit_i, exit_mid, reason = j, price(close, bar_end), "Time"
            if exit_i is not None:
                break
            j += 1

        per_day[days[i]] = per_day.get(days[i], 0) + 1
        got = exit_mid * (1 - cfg["slippage"])
        fees = 2 * cfg["fee_per_contract"]
        pnl = (got - paid) * 100 - fees
        exit_close = float(df["Close"].iat[exit_i])
        stock_move = (exit_close / spot0 - 1) * (1 if side == "CALL" else -1)
        trades.append({
            "date": entry_ts.date(),
            "entry_time": entry_ts.strftime("%H:%M"),
            "exit_time": (stamps[exit_i] + pd.Timedelta(minutes=5)).strftime("%H:%M"),
            "side": side,
            "call_score": int(signals["call_score"].iat[i]),
            "put_score": int(signals["put_score"].iat[i]),
            "rsi": None if pd.isna(signals["rsi_now"].iat[i]) else round(float(signals["rsi_now"].iat[i]), 1),
            "stock_entry": round(spot0, 2),
            "stock_exit": round(exit_close, 2),
            "strike": round(strike, 2),
            "delta": round(bs_delta(spot0, strike, years_left(entry_ts, cfg["days_to_expiry"]), cfg["iv"], cfg["rate"], side), 2),
            "premium_in": round(paid, 2),
            "premium_out": round(got, 2),
            "exit_reason": reason,
            "return_pct": (pnl / (paid * 100)),
            "pnl": round(pnl, 2),
            "stock_move_pct": stock_move,
            "best_pct": best,
            "worst_pct": worst,
            "bars_held": exit_i - entry_i + 1,
        })
        i = exit_i + 1
    return trades


SHARE_DEFAULTS = dict(
    take_profit=0.010,    # +1.0% stock move
    stop_loss=0.005,      # -0.5% stock move
    max_hold_bars=12,     # 60 minutes
    max_trades_per_day=3,
    puts_as="short",      # "short": a PUT signal sells the stock short; "skip": longs only
    capital_per_trade=10_000.0,
    slippage=0.0002,      # 0.02% worse fill each way
    fee_per_trade=0.0,    # $ per order
)


def simulate_share_trades(df, signals, **settings):
    """Trade the signals with the stock itself: CALL buys shares, PUT sells short (or is skipped).

    Same entry rules as simulate_trades (next bar's open, not in the first or
    last 30 minutes, one at a time, a daily cap); exits at a take-profit or
    stop-loss % of the stock price, the max hold, or the last bar of the day.
    """
    cfg = {**SHARE_DEFAULTS, **settings}
    df = df.loc[signals.index]
    trades = []
    stamps = list(df.index)
    days = _session_ids(df.index)
    per_day = {}
    i, n = 0, len(stamps)
    while i < n - 1:
        side = signals["side"].iat[i]
        ts = stamps[i]
        tradable = (
            (side == "CALL" or (side == "PUT" and cfg["puts_as"] == "short"))
            and signals["bars_today"].iat[i] > BARS_30_MIN
            and ts.time() < LAST_ENTRY
            and days[i + 1] == days[i]
            and per_day.get(days[i], 0) < cfg["max_trades_per_day"]
        )
        if not tradable:
            i += 1
            continue

        sign = 1 if side == "CALL" else -1
        entry_i = i + 1
        entry_ts = stamps[entry_i]
        open0 = float(df["Open"].iat[entry_i])
        paid = open0 * (1 + sign * cfg["slippage"])  # long pays more, short receives less
        shares = math.floor(cfg["capital_per_trade"] / paid)
        if shares < 1:
            i += 1
            continue
        tp_level = paid * (1 + sign * cfg["take_profit"])
        sl_level = paid * (1 - sign * cfg["stop_loss"])

        best = worst = 0.0
        exit_i, exit_px, reason = None, None, None
        j = entry_i
        while True:
            o, hi, lo, close = (float(df[c].iat[j]) for c in ("Open", "High", "Low", "Close"))
            good, bad = (hi, lo) if sign > 0 else (lo, hi)
            best = max(best, sign * (good / paid - 1))
            worst = min(worst, sign * (bad / paid - 1))
            last_of_day = j + 1 >= n or days[j + 1] != days[j]
            hit_sl = bad <= sl_level if sign > 0 else bad >= sl_level
            hit_tp = good >= tp_level if sign > 0 else good <= tp_level
            if hit_sl:  # if both hit in one bar, assume the stop came first
                gapped = o <= sl_level if sign > 0 else o >= sl_level
                exit_i, exit_px, reason = j, o if gapped and j > entry_i else sl_level, "SL"
            elif hit_tp:
                gapped = o >= tp_level if sign > 0 else o <= tp_level
                exit_i, exit_px, reason = j, o if gapped and j > entry_i else tp_level, "TP"
            elif last_of_day:
                exit_i, exit_px, reason = j, close, "End of day"
            elif j - entry_i + 1 >= cfg["max_hold_bars"]:
                exit_i, exit_px, reason = j, close, "Time"
            if exit_i is not None:
                break
            j += 1

        per_day[days[i]] = per_day.get(days[i], 0) + 1
        got = exit_px * (1 - sign * cfg["slippage"])
        pnl = sign * shares * (got - paid) - 2 * cfg["fee_per_trade"]
        trades.append({
            "date": entry_ts.date(),
            "entry_time": entry_ts.strftime("%H:%M"),
            "exit_time": (stamps[exit_i] + pd.Timedelta(minutes=5)).strftime("%H:%M"),
            "side": "LONG" if sign > 0 else "SHORT",
            "signal": side,
            "call_score": int(signals["call_score"].iat[i]),
            "put_score": int(signals["put_score"].iat[i]),
            "rsi": None if pd.isna(signals["rsi_now"].iat[i]) else round(float(signals["rsi_now"].iat[i]), 1),
            "shares": shares,
            "entry": round(paid, 2),
            "exit": round(got, 2),
            "exit_reason": reason,
            "return_pct": sign * (got / paid - 1),
            "pnl": round(pnl, 2),
            "cost": shares * paid,
            "stock_move_pct": sign * (float(df["Close"].iat[exit_i]) / open0 - 1),
            "best_pct": best,
            "worst_pct": worst,
            "bars_held": exit_i - entry_i + 1,
        })
        i = exit_i + 1
    return trades


def summarize(trades):
    """Headline numbers for a list of trades (empty dict when there are none)."""
    if not trades:
        return {}
    t = pd.DataFrame(trades)
    wins, losses = t[t["pnl"] > 0], t[t["pnl"] <= 0]
    gross_win, gross_loss = wins["pnl"].sum(), -losses["pnl"].sum()
    equity = t["pnl"].cumsum()
    by_side = {
        side: {"trades": len(g), "win_rate": float((g["pnl"] > 0).mean()), "pnl": float(g["pnl"].sum())}
        for side, g in t.groupby("side")
    }
    return {
        "trades": len(t),
        "days": t["date"].nunique(),
        "win_rate": float((t["pnl"] > 0).mean()),
        "avg_win": float(wins["pnl"].mean()) if len(wins) else 0.0,
        "avg_loss": float(losses["pnl"].mean()) if len(losses) else 0.0,
        "total_pnl": float(t["pnl"].sum()),
        "avg_return": float(t["return_pct"].mean()),
        "profit_factor": float(gross_win / gross_loss) if gross_loss > 0 else math.inf,
        "max_drawdown": float((equity - equity.cummax()).min()),
        "stock_right_rate": float((t["stock_move_pct"] > 0).mean()),
        "avg_cost": float(t["premium_in"].mean() * 100) if "premium_in" in t else float(t["cost"].mean()),
        "exit_reasons": t["exit_reason"].value_counts().to_dict(),
        "by_side": by_side,
    }


def run_backtest(df, spy=None, qqq=None, instrument="option", **settings):
    """Score every bar, trade the signals, and summarize. df: 5-min OHLCV, oldest first.

    instrument "option" buys calls and puts (simulate_trades); "shares" trades
    the stock itself (simulate_share_trades).
    """
    if df is None or df.empty:
        return {"signals": None, "trades": [], "summary": {}}
    signals = score_all_bars(df, spy, qqq)
    simulate = simulate_share_trades if instrument == "shares" else simulate_trades
    trades = simulate(df, signals, **settings)
    return {"signals": signals, "trades": trades, "summary": summarize(trades)}


def verdict(summary):
    """Plain-English headline, explanation and tone for the result banner."""
    if not summary:
        return "No trades", "The signal never said CALL or PUT on these days, so there is nothing to test.", "neutral"
    n, pf, wr = summary["trades"], summary["profit_factor"], summary["win_rate"]
    small = " Under 30 trades is a small sample, so treat this as a first look." if n < 30 else ""
    if pf >= 1.3:
        return ("Made money in the test",
                f"{n} trades, {wr:.0%} winners, and wins outweighed losses {pf:.1f} to 1.{small}", "bullish_strong")
    if pf >= 1.0:
        return ("About break-even",
                f"{n} trades, {wr:.0%} winners. Wins and losses nearly cancel out ({pf:.2f} to 1).{small}", "moderate")
    return ("Lost money in the test",
            f"{n} trades, {wr:.0%} winners. Losses outweighed wins ({pf:.2f} to 1).{small}", "bearish")
