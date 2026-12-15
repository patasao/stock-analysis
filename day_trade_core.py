"""Day Trade Options Signal: pure scoring for short-dated CALL / PUT / SKIP.

Scores the trend + RSI checklist read off the last 30-60 minutes of a
5-minute chart. No Streamlit dependency, so it is unit-tested directly.

CALL (need 4 of 5): price above VWAP and holding; higher highs / higher lows
over the last 3-6 bars; RSI 50-70 and rising; SPY/QQQ above VWAP or rising;
entry on a pullback or breakout retest, not after a big candle.
PUT (need 4 of 5): the mirror, with RSI 30-50 and falling.
SKIP: chop around VWAP with RSI 45-55; RSI > 70 or < 30 while price is still
pushing; the side that goes against the last 30 minutes when the trend since
the open disagrees with it (go with the last 30 minutes).
"""
import math

import pandas as pd

NEED = 4
BARS_30_MIN = 6  # six 5-minute bars

HOLD_OPTIONS = {"above": "Holding above VWAP", "below": "Holding below VWAP", "cross": "Crossing back and forth"}
STRUCTURE_OPTIONS = {"hhhl": "Higher highs, higher lows", "lhll": "Lower highs, lower lows", "mixed": "Mixed / sideways"}
PUSH_OPTIONS = {"no": "Not making a new extreme", "hi": "Still pushing to new highs", "lo": "Still pushing to new lows"}
SPY_OPTIONS = {"above": "Above", "at": "Right at it", "below": "Below"}
MARKET_OPTIONS = {"up": "Rising", "flat": "Flat or mixed", "down": "Falling"}
ENTRY_OPTIONS = {
    "retest": "Pullback / retest of a level",
    "chase": "Right after a big candle",
    "none": "Middle of a move, no level",
}


def _num(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _direction(now, then):
    if now is None or then is None:
        return None
    return "up" if now > then else "down" if now < then else "flat"


def score_day_trade_signal(
    price=None, vwap=None, hold="above", structure="mixed", push="no",
    rsi_now=None, rsi_30m=None, spy_vwap="at", market="flat", entry="none",
    open_price=None, price_30m=None, news_pos=None, news_neg=None,
):
    """Return the CALL / PUT / SKIP decision with both checklists and reasons."""
    px, vw = _num(price), _num(vwap)
    r0, r30 = _num(rsi_now), _num(rsi_30m)
    rsi_up = r0 is not None and r30 is not None and r0 > r30
    rsi_down = r0 is not None and r30 is not None and r0 < r30

    call = [
        ("Price above VWAP and holding", px is not None and vw is not None and px > vw and hold == "above"),
        ("Higher highs, higher lows", structure == "hhhl"),
        ("RSI 50–70 and rising", r0 is not None and 50 <= r0 <= 70 and rsi_up),
        ("SPY/QQQ above VWAP or rising", spy_vwap == "above" or market == "up"),
        ("Pullback or retest entry", entry == "retest"),
    ]
    put = [
        ("Price below VWAP and holding", px is not None and vw is not None and px < vw and hold == "below"),
        ("Lower highs, lower lows", structure == "lhll"),
        ("RSI 30–50 and falling", r0 is not None and 30 <= r0 <= 50 and rsi_down),
        ("SPY/QQQ below VWAP or falling", spy_vwap == "below" or market == "down"),
        ("Bounce or retest entry", entry == "retest"),
    ]
    call_score = sum(ok for _, ok in call)
    put_score = sum(ok for _, ok in put)

    skip_reasons = []
    if hold == "cross" and r0 is not None and 45 <= r0 <= 55:
        skip_reasons.append("Chop: price crossing VWAP with RSI 45–55.")
    if r0 is not None and r0 > 70 and push == "hi":
        skip_reasons.append("RSI above 70 while price is still pushing up. Wait for a lower high.")
    if r0 is not None and r0 < 30 and push == "lo":
        skip_reasons.append("RSI below 30 while price is still pushing down. Wait for a higher low.")

    notes = []
    blocked = None
    trend_open = _direction(px, _num(open_price))
    trend_30m = _direction(px, _num(price_30m))
    if trend_open in ("up", "down") and trend_30m in ("up", "down") and trend_open != trend_30m:
        blocked = "PUT" if trend_30m == "up" else "CALL"
        notes.append(
            f"Since the open price is {trend_open}, but the last 30 min is {trend_30m}. "
            f"Going with the last 30 min, so a {blocked} is blocked."
        )
    if not skip_reasons and r0 is not None and r30 is not None and 45 <= r30 <= 55:
        if rsi_up and r0 <= 70:
            notes.append("RSI turned up from about 50: the best call pattern.")
        elif rsi_down and r0 >= 30:
            notes.append("RSI turned down from about 50: the best put pattern.")

    call_ok = call_score >= NEED and blocked != "CALL"
    put_ok = put_score >= NEED and blocked != "PUT"
    side = "SKIP"
    if skip_reasons:
        reason = "A skip rule is on. Stand aside until it clears."
    elif call_ok and not put_ok:
        side, reason = "CALL", f"{call_score} of 5 call conditions met."
    elif put_ok and not call_ok:
        side, reason = "PUT", f"{put_score} of 5 put conditions met."
    elif call_ok and put_ok:
        reason = "Both sides score 4+, which means the inputs conflict. Recheck them."
    elif call_score >= NEED or put_score >= NEED:
        reason = "The side that scores 4+ goes against the last 30 min."
    else:
        reason = f"Neither side has 4 of 5 (call {call_score}, put {put_score})."

    news = None
    pos, neg = _num(news_pos), _num(news_neg)
    if pos is not None and neg is not None:
        net = pos - neg
        label = "Positive" if net > 10 else "Negative" if net < -10 else "Neutral"
        fit = None
        if side != "SKIP":
            if (side, label) in (("CALL", "Positive"), ("PUT", "Negative")):
                fit = "agrees with the signal"
            elif (side, label) in (("CALL", "Negative"), ("PUT", "Positive")):
                fit = "goes against the signal"
            else:
                fit = "is neutral"
        news = {"net": net, "label": label, "fit": fit}

    return {
        "side": side,
        "reason": reason,
        "call_score": call_score,
        "put_score": put_score,
        "call_checks": call,
        "put_checks": put,
        "skip_reasons": skip_reasons,
        "notes": notes,
        "news": news,
    }


def _wilder_rsi(close, period=14):
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rsi = 100 - 100 / (1 + gain / loss.replace(0, float("nan")))
    rsi[(loss == 0) & (gain > 0)] = 100
    return rsi


def latest_session(df):
    """Bars of the most recent trading day in a 5-minute OHLCV frame."""
    if df is None or df.empty:
        return df
    days = pd.Index(df.index.date)
    return df[days == days[-1]]


def read_intraday(df):
    """Read the checklist fields from 5-minute OHLCV bars (oldest first).

    Uses earlier days only to warm up RSI(14); VWAP, structure and the open
    come from the latest session. Returns None when there are under 2 bars.
    """
    if df is None or len(df) < 2:
        return None
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    today = latest_session(df)
    if today is None or len(today) < 2:
        return None

    volume = today["Volume"].fillna(0)
    typical = (today["High"] + today["Low"] + today["Close"]) / 3
    cum_volume = volume.cumsum()
    vwap = ((typical * volume).cumsum() / cum_volume.replace(0, float("nan"))).fillna(today["Close"])

    rsi = _wilder_rsi(df["Close"])
    last3 = today.tail(3)
    above = bool((last3["Close"] > vwap.tail(3)).all())
    below = bool((last3["Close"] < vwap.tail(3)).all())

    structure = "mixed"
    if len(today) >= 6:
        first, second = today.iloc[-6:-3], today.iloc[-3:]
        if second["High"].max() > first["High"].max() and second["Low"].min() > first["Low"].min():
            structure = "hhhl"
        elif second["High"].max() < first["High"].max() and second["Low"].min() < first["Low"].min():
            structure = "lhll"

    push = "no"
    prior = today.iloc[-6:-1]
    if len(prior):
        new_high = today["High"].iloc[-1] > prior["High"].max()
        new_low = today["Low"].iloc[-1] < prior["Low"].min()
        if new_high and not new_low:
            push = "hi"
        elif new_low and not new_high:
            push = "lo"

    back = min(BARS_30_MIN, len(today) - 1)

    def clean(value):
        return None if value is None or pd.isna(value) else float(value)

    return {
        "price": float(today["Close"].iloc[-1]),
        "vwap": float(vwap.iloc[-1]),
        "hold": "above" if above else "below" if below else "cross",
        "structure": structure,
        "push": push,
        "rsi_now": clean(rsi.iloc[-1]),
        "rsi_30m": clean(rsi.iloc[-1 - BARS_30_MIN]) if len(rsi) > BARS_30_MIN else None,
        "open_price": float(today["Open"].iloc[0]),
        "price_30m": float(today["Close"].iloc[-1 - back]),
        "last_bar": today.index[-1],
        "bars_today": len(today),
    }


def market_read(spy_read, qqq_read=None):
    """SPY-vs-VWAP and SPY/QQQ 30-minute direction from read_intraday() results."""
    if not spy_read:
        return None
    gap = (spy_read["price"] - spy_read["vwap"]) / spy_read["vwap"]
    spy_vwap = "at" if abs(gap) < 0.0003 else "above" if gap > 0 else "below"
    dirs = [_direction(r["price"], r["price_30m"]) for r in (spy_read, qqq_read) if r]
    market = "up" if all(d == "up" for d in dirs) else "down" if all(d == "down" for d in dirs) else "flat"
    return {"spy_vwap": spy_vwap, "market": market}
