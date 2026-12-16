"""Day Bias: one bullish / bearish / neutral read for the whole session.

The 5-minute Day Trade Signal goes stale fast when quotes are delayed. The
day bias instead leans on things that barely move during the day: the daily
trend, the last two weeks of swings, daily RSI, where the stock opened against
yesterday, where it trades against yesterday's range and today's VWAP, and the
market (SPY). Each check votes +1 (bullish), -1 (bearish) or 0 (no lean); the
net vote sets the bias. No Streamlit dependency, so it is unit-tested directly.
"""
import math

import pandas as pd

from day_trade_core import _wilder_rsi, latest_session, read_intraday

GAP_PCT = 0.003  # an open 0.3% away from yesterday's close counts as a gap
RSI_UP, RSI_DOWN = 55, 45
SWING_DAYS = 5
MIN_DAYS = 30
SESSION_CLOSE = pd.Timestamp("16:00").time()
LAST_BAR = pd.Timestamp("15:55").time()

BIAS_TONE = {"BULLISH": "bullish_strong", "BEARISH": "bearish", "NEUTRAL": "neutral"}


def _money(value):
    return f"${value:,.2f}"


def _daily(df):
    """Daily OHLCV with a plain date index, oldest first."""
    if df is None or df.empty:
        return None
    df = df.dropna(subset=["Open", "High", "Low", "Close"]).copy()
    index = df.index.tz_localize(None) if getattr(df.index, "tz", None) is not None else df.index
    df.index = pd.DatetimeIndex(index).normalize()
    return df[~df.index.duplicated(keep="last")].sort_index()


def _with_session(daily, intraday):
    """Put the latest 5-minute session into the daily bars as its own day.

    Yahoo's daily bar for today can lag or be missing; the 5-minute bars are
    fresher, so they win for that date.
    """
    today = latest_session(intraday) if intraday is not None and not intraday.empty else None
    if today is None or today.empty:
        return daily, None
    day = pd.Timestamp(today.index[-1].date())
    row = pd.DataFrame(
        {
            "Open": [float(today["Open"].iloc[0])],
            "High": [float(today["High"].max())],
            "Low": [float(today["Low"].min())],
            "Close": [float(today["Close"].iloc[-1])],
            "Volume": [float(today["Volume"].fillna(0).sum())],
        },
        index=pd.DatetimeIndex([day]),
    )
    daily = daily[daily.index != day] if daily is not None else None
    merged = row if daily is None or daily.empty else pd.concat([daily[row.columns], row])
    return merged.sort_index(), today


def _session_over(session_day, last_bar, now):
    """True when the latest session in the data has finished trading."""
    if now is None:
        return last_bar is not None and last_bar.time() >= LAST_BAR
    now = pd.Timestamp(now)
    now = now.tz_convert("America/New_York") if now.tzinfo else now
    if now.date() > session_day.date():
        return True
    return now.time() >= SESSION_CLOSE


def _vote(label, vote, detail):
    return {"label": label, "vote": vote, "detail": detail}


def _trend_check(closes):
    ema20 = closes.ewm(span=20, adjust=False).mean().iloc[-1]
    ema50 = closes.ewm(span=50, adjust=False).mean().iloc[-1]
    last = closes.iloc[-1]
    levels = f"close {_money(last)}, 20-day avg {_money(ema20)}, 50-day avg {_money(ema50)}"
    if last > ema20 > ema50:
        return _vote("Daily trend", 1, f"Uptrend: {levels}. Price is above both averages and the short one leads.")
    if last < ema20 < ema50:
        return _vote("Daily trend", -1, f"Downtrend: {levels}. Price is below both averages and the short one leads down.")
    return _vote("Daily trend", 0, f"Mixed: {levels}. The averages don't line up one way.")


def _swing_check(prior):
    recent, before = prior.iloc[-SWING_DAYS:], prior.iloc[-2 * SWING_DAYS:-SWING_DAYS]
    hi_up = recent["High"].max() > before["High"].max()
    lo_up = recent["Low"].min() > before["Low"].min()
    hi_dn = recent["High"].max() < before["High"].max()
    lo_dn = recent["Low"].min() < before["Low"].min()
    if hi_up and lo_up:
        return _vote("Last 2 weeks", 1, "Higher highs and higher lows over the last 5 days than the 5 before: buyers in control.")
    if hi_dn and lo_dn:
        return _vote("Last 2 weeks", -1, "Lower highs and lower lows over the last 5 days than the 5 before: sellers in control.")
    return _vote("Last 2 weeks", 0, "Highs and lows don't step one way: the stock is ranging.")


def _rsi_check(closes):
    rsi = _wilder_rsi(closes).iloc[-1]
    if pd.isna(rsi):
        return _vote("Daily RSI", 0, "Not enough history for daily RSI."), None
    rsi = float(rsi)
    if rsi >= RSI_UP:
        vote = _vote("Daily RSI", 1, f"RSI {rsi:.0f}: momentum is up (55 or more).")
    elif rsi <= RSI_DOWN:
        vote = _vote("Daily RSI", -1, f"RSI {rsi:.0f}: momentum is down (45 or less).")
    else:
        vote = _vote("Daily RSI", 0, f"RSI {rsi:.0f}: momentum is flat (between 45 and 55).")
    return vote, rsi


def _gap_check(open_price, prev_close):
    gap = (open_price - prev_close) / prev_close
    text = f"Opened {_money(open_price)} vs yesterday's close {_money(prev_close)} ({gap:+.1%})."
    if gap >= GAP_PCT:
        return _vote("Opening gap", 1, f"Gap up. {text}"), gap
    if gap <= -GAP_PCT:
        return _vote("Opening gap", -1, f"Gap down. {text}"), gap
    return _vote("Opening gap", 0, f"No real gap. {text}"), gap


def _range_check(price, prev):
    hi, lo = float(prev["High"]), float(prev["Low"])
    if price > hi:
        return _vote("Vs yesterday's range", 1, f"{_money(price)} is above yesterday's high {_money(hi)}: breaking out.")
    if price < lo:
        return _vote("Vs yesterday's range", -1, f"{_money(price)} is below yesterday's low {_money(lo)}: breaking down.")
    close = float(prev["Close"])
    side = "upper" if price >= close else "lower"
    return _vote(
        "Vs yesterday's range", 0,
        f"{_money(price)} is inside yesterday's range ({_money(lo)}–{_money(hi)}), in the {side} part. No breakout yet.",
    )


def _vwap_check(price, vwap):
    if vwap is None:
        return _vote("Vs today's VWAP", 0, "No intraday bars, so no VWAP.")
    if price > vwap:
        return _vote("Vs today's VWAP", 1, f"{_money(price)} is above today's VWAP {_money(vwap)}: buyers have paid up on average.")
    if price < vwap:
        return _vote("Vs today's VWAP", -1, f"{_money(price)} is below today's VWAP {_money(vwap)}: sellers have the upper hand.")
    return _vote("Vs today's VWAP", 0, f"Right at today's VWAP {_money(vwap)}.")


def _market_check(spy_daily, spy_intraday, live):
    """SPY: daily trend (close vs 20-day average) plus today's move."""
    spy = _daily(spy_daily)
    if spy is None or len(spy) < 21:
        return _vote("Market (SPY)", 0, "No SPY data, so the market isn't counted.")
    spy, _ = _with_session(spy, spy_intraday)
    prior, now = spy.iloc[:-1], float(spy["Close"].iloc[-1])
    move_text = "today" if live else "on the last day"
    ema20 = float(prior["Close"].ewm(span=20, adjust=False).mean().iloc[-1])
    prev_close = float(prior["Close"].iloc[-1])
    trend_up, trend_dn = prev_close > ema20, prev_close < ema20
    move_up, move_dn = now > prev_close, now < prev_close
    move = (now - prev_close) / prev_close
    text = f"SPY {move:+.1%} {move_text}; its close is {'above' if trend_up else 'below'} its 20-day average."
    if trend_up and move_up:
        return _vote("Market (SPY)", 1, f"Market is up. {text}")
    if trend_dn and move_dn:
        return _vote("Market (SPY)", -1, f"Market is down. {text}")
    return _vote("Market (SPY)", 0, f"Market is mixed. {text}")


def _need(available):
    """Net votes needed for a lean: 3 of 7 checks, 2 of 4 before the open."""
    return max(2, math.ceil(available * 0.4))


def day_bias(daily, intraday=None, spy_daily=None, spy_intraday=None, now=None):
    """Score the bias for the current session, or for the next one if the market is closed.

    daily: the stock's daily OHLCV (a year is plenty). intraday: its 5-minute
    bars, used for today's open, price and VWAP. now: the current time, to
    tell a live session from a finished one. Returns None without enough history.
    """
    daily = _daily(daily)
    if daily is None or len(daily) < MIN_DAYS:
        return None
    daily, today_bars = _with_session(daily, intraday)

    session_day = daily.index[-1]
    last_bar = today_bars.index[-1] if today_bars is not None else None
    live = not _session_over(session_day, last_bar, now)

    prior = daily.iloc[:-1] if live else daily
    prev = prior.iloc[-1]
    closes = prior["Close"]

    checks = [_trend_check(closes), _swing_check(prior)]
    rsi_vote, rsi = _rsi_check(closes)
    checks.append(rsi_vote)

    price = open_price = vwap = gap = None
    if live:
        price = float(daily["Close"].iloc[-1])
        open_price = float(daily["Open"].iloc[-1])
        read = read_intraday(intraday) if today_bars is not None and len(today_bars) >= 2 else None
        vwap = read["vwap"] if read else None
        gap_vote, gap = _gap_check(open_price, float(prev["Close"]))
        checks += [gap_vote, _range_check(price, prev), _vwap_check(price, vwap)]
    checks.append(_market_check(spy_daily, spy_intraday, live))

    score = sum(c["vote"] for c in checks)
    need = _need(len(checks))
    bias = "BULLISH" if score >= need else "BEARISH" if score <= -need else "NEUTRAL"
    strong = abs(score) >= need + 2

    return {
        "bias": bias,
        "strong": strong,
        "score": score,
        "need": need,
        "checks": checks,
        "live": live,
        "session_day": session_day.date(),
        "last_bar": last_bar,
        "bars_today": len(today_bars) if today_bars is not None and live else 0,
        "price": price,
        "open_price": open_price,
        "vwap": vwap,
        "gap": gap,
        "rsi": rsi,
        "levels": {
            "prev_high": float(prev["High"]),
            "prev_low": float(prev["Low"]),
            "prev_close": float(prev["Close"]),
        },
        "headline": _headline(bias, strong),
        "plain": _plain(bias, live),
        "flip": _flip(bias, prev, vwap if live else None),
        "cautions": _cautions(bias, rsi, checks, live, today_bars),
    }


def _headline(bias, strong):
    word = {"BULLISH": "Bullish", "BEARISH": "Bearish", "NEUTRAL": "Neutral"}[bias]
    side = {"BULLISH": "favor CALLS", "BEARISH": "favor PUTS", "NEUTRAL": "skip or stay small"}[bias]
    return f"{'Strong ' if strong and bias != 'NEUTRAL' else ''}{word} day · {side}"


def _plain(bias, live):
    when = "today" if live else "next session"
    if bias == "BULLISH":
        return (
            f"The stock leans up {when}. Look for CALL setups and pass on PUTs. "
            "Use the 5-minute signal below only to pick a better entry, like a pullback, not to switch sides."
        )
    if bias == "BEARISH":
        return (
            f"The stock leans down {when}. Look for PUT setups and pass on CALLs. "
            "Use the 5-minute signal below only to pick a better entry, like a bounce, not to switch sides."
        )
    return (
        f"No clear lean {when}: the checks point different ways. Days like this chop back and forth, "
        "which eats option premium. Sitting out is a fine trade."
    )


def _flip(bias, prev, vwap):
    lo, hi = _money(float(prev["Low"])), _money(float(prev["High"]))
    vw = f" or loses today's VWAP ({_money(vwap)})" if vwap else ""
    vw_up = f" or gets back above today's VWAP ({_money(vwap)})" if vwap else ""
    if bias == "BULLISH":
        return f"Rethink calls if price drops below yesterday's low ({lo}){vw}."
    if bias == "BEARISH":
        return f"Rethink puts if price climbs above yesterday's high ({hi}){vw_up}."
    return f"A move above yesterday's high ({hi}) or below its low ({lo}) can start a trend; check again then."


def _cautions(bias, rsi, checks, live, today_bars):
    out = []
    if not live:
        out.append(
            "The market is closed, so this is a plan for the next session from daily data only. "
            "Tap the button again after the open: the gap, yesterday's range and VWAP then count too."
        )
    elif today_bars is not None and len(today_bars) < 6:
        out.append("Under 30 minutes into the session. The open is noisy; the bias firms up after 10:00 ET.")
    if rsi is not None and rsi >= 70 and bias == "BULLISH":
        out.append(f"Daily RSI {rsi:.0f} is overbought. The trend is up, but a pullback day is more likely; don't chase.")
    if rsi is not None and rsi <= 30 and bias == "BEARISH":
        out.append(f"Daily RSI {rsi:.0f} is oversold. The trend is down, but a bounce day is more likely; don't chase.")
    market = next(c for c in checks if c["label"] == "Market (SPY)")
    if (bias == "BULLISH" and market["vote"] < 0) or (bias == "BEARISH" and market["vote"] > 0):
        out.append("The market is moving the other way. The stock can still go its own way, but trade smaller.")
    return out


def bias_fit(bias, side):
    """How a 5-minute CALL / PUT fits the day bias: 'agrees', 'against' or None."""
    if not bias or side not in ("CALL", "PUT"):
        return None
    lean = bias["bias"]
    if lean == "NEUTRAL":
        return "neutral"
    return "agrees" if (lean, side) in (("BULLISH", "CALL"), ("BEARISH", "PUT")) else "against"
