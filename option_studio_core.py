"""Option Studio: build multi-leg option strategies and analyze their P/L and Greeks.

Pure functions, no Streamlit. Option values use Black-Scholes (European, no
dividends) from the price, time and implied volatility you set, so every
number here is a model estimate, not a market quote.

A leg is a dict:
    kind    "call", "put" or "stock" (stock also stands in for a futures contract)
    side    +1 to buy, -1 to sell
    qty     contracts (1 contract = 100 shares; a stock leg of qty 1 = 100 shares)
    strike  option strike (ignored for stock)
    dte     calendar days to expiry (ignored for stock)
    iv      implied volatility as a decimal, e.g. 0.30
    price   entry price per share (option premium, or the stock's buy/sell price)
"""

import math

import numpy as np
import pandas as pd

MULTIPLIER = 100
DAYS_PER_YEAR = 365.0
DEFAULT_RATE = 0.04


# ---------------------------------------------------------------- Black-Scholes

def _ncdf(x):
    return 0.5 * (1.0 + np.vectorize(math.erf)(np.asarray(x, dtype=float) / math.sqrt(2.0)))


def _npdf(x):
    x = np.asarray(x, dtype=float)
    return np.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def bs_price(spot, strike, years, iv, rate, kind):
    """Black-Scholes price per share. spot may be a number or an array."""
    s = np.asarray(spot, dtype=float)
    intrinsic = np.maximum(s - strike, 0.0) if kind == "call" else np.maximum(strike - s, 0.0)
    if years <= 0 or iv <= 0:
        return intrinsic
    s = np.maximum(s, 1e-9)
    sd = iv * math.sqrt(years)
    d1 = (np.log(s / strike) + (rate + 0.5 * iv * iv) * years) / sd
    d2 = d1 - sd
    disc = math.exp(-rate * years)
    if kind == "call":
        return s * _ncdf(d1) - strike * disc * _ncdf(d2)
    return strike * disc * _ncdf(-d2) - s * _ncdf(-d1)


def bs_greeks(spot, strike, years, iv, rate, kind):
    """Per-share delta, gamma, theta (per calendar day) and vega (per 1 IV point)."""
    s = np.maximum(np.asarray(spot, dtype=float), 1e-9)
    if years <= 0 or iv <= 0:
        itm = s > strike if kind == "call" else s < strike
        delta = np.where(itm, 1.0 if kind == "call" else -1.0, 0.0)
        zero = np.zeros_like(s)
        return {"delta": delta, "gamma": zero, "theta": zero, "vega": zero}
    sq = math.sqrt(years)
    d1 = (np.log(s / strike) + (rate + 0.5 * iv * iv) * years) / (iv * sq)
    d2 = d1 - iv * sq
    disc = math.exp(-rate * years)
    pdf = _npdf(d1)
    gamma = pdf / (s * iv * sq)
    vega = s * pdf * sq / 100.0
    decay = -s * pdf * iv / (2.0 * sq)
    if kind == "call":
        delta = _ncdf(d1)
        theta = (decay - rate * strike * disc * _ncdf(d2)) / DAYS_PER_YEAR
    else:
        delta = _ncdf(d1) - 1.0
        theta = (decay + rate * strike * disc * _ncdf(-d2)) / DAYS_PER_YEAR
    return {"delta": delta, "gamma": gamma, "theta": theta, "vega": vega}


# ---------------------------------------------------------------- legs

def make_leg(kind, side, strike=0.0, dte=30, iv=0.30, qty=1, price=None, spot=None, rate=DEFAULT_RATE):
    """A leg priced at Black-Scholes fair value when no price is given."""
    leg = {"kind": kind, "side": side, "qty": qty, "strike": float(strike), "dte": int(dte), "iv": float(iv)}
    if price is None:
        if kind == "stock":
            price = spot
        else:
            price = float(bs_price(spot, strike, dte / DAYS_PER_YEAR, iv, rate, kind))
    leg["price"] = round(float(price), 2)
    return leg


def leg_value(leg, prices, days_passed=0.0, iv_shift=0.0, rate=DEFAULT_RATE):
    """Value per share of one long unit of the leg, at each price, after days_passed days."""
    prices = np.asarray(prices, dtype=float)
    if leg["kind"] == "stock":
        return prices.copy()
    years = max(leg["dte"] - days_passed, 0.0) / DAYS_PER_YEAR
    iv = max(leg["iv"] + iv_shift, 0.01)
    return bs_price(prices, leg["strike"], years, iv, rate, leg["kind"])


def position_pnl(legs, prices, days_passed=0.0, iv_shift=0.0, rate=DEFAULT_RATE):
    """Dollar P/L of the whole position at each price, versus the entry prices."""
    prices = np.asarray(prices, dtype=float)
    total = np.zeros_like(prices)
    for leg in legs:
        value = leg_value(leg, prices, days_passed, iv_shift, rate)
        total += leg["side"] * leg["qty"] * MULTIPLIER * (value - leg["price"])
    return total


def position_greeks(legs, prices, days_passed=0.0, iv_shift=0.0, rate=DEFAULT_RATE):
    """Dollar Greeks of the whole position: delta in shares, gamma in shares per $1,
    theta in $ per day, vega in $ per 1 IV point."""
    prices = np.asarray(prices, dtype=float)
    out = {g: np.zeros_like(prices) for g in ("delta", "gamma", "theta", "vega")}
    for leg in legs:
        scale = leg["side"] * leg["qty"] * MULTIPLIER
        if leg["kind"] == "stock":
            out["delta"] += scale
            continue
        years = max(leg["dte"] - days_passed, 0.0) / DAYS_PER_YEAR
        iv = max(leg["iv"] + iv_shift, 0.01)
        g = bs_greeks(prices, leg["strike"], years, iv, rate, leg["kind"])
        for name in out:
            out[name] += scale * g[name]
    return out


def first_expiry(legs):
    """Days until the nearest option expires (the date the payoff chart shows)."""
    days = [leg["dte"] for leg in legs if leg["kind"] != "stock"]
    return min(days) if days else 30


def net_premium(legs):
    """Cash paid (positive, a debit) or received (negative, a credit) to open, in $."""
    return sum(leg["side"] * leg["qty"] * MULTIPLIER * leg["price"] for leg in legs if leg["kind"] != "stock")


# ---------------------------------------------------------------- analysis

def price_grid(spot, width=0.5, points=401, include=None):
    """Evenly spaced prices around spot, stretched to cover `include` when it falls outside."""
    low, high = max(spot * (1 - width), 0.01), spot * (1 + width)
    if include is not None and not low <= include <= high:
        step = (high - low) / (points - 1)
        low, high = max(min(low, include * 0.95), 0.01), max(high, include * 1.05)
        points = min(int(np.ceil((high - low) / step)) + 1, points * 10)
    return np.linspace(low, high, points)


def last_completed_close(bars, now, close_time="16:00"):
    """Latest daily close, skipping today's bar while the session is still open.

    `now` is the current time in the exchange's timezone.
    """
    if bars is None or bars.empty:
        return None
    now = pd.Timestamp(now)
    in_progress = (pd.Timestamp(bars.index[-1]).date() == now.date()
                   and now.time() < pd.Timestamp(close_time).time())
    if in_progress:
        bars = bars.iloc[:-1]
    return None if bars.empty else round(float(bars["Close"].iloc[-1]), 2)


def breakevens(prices, pnl):
    """Prices where P/L crosses zero, by straight-line interpolation."""
    out = []
    for i in range(len(prices) - 1):
        a, b = pnl[i], pnl[i + 1]
        if a == 0 and (i == 0 or pnl[i - 1] != 0):
            out.append(float(prices[i]))
        elif a * b < 0:
            out.append(float(prices[i] - a * (prices[i + 1] - prices[i]) / (b - a)))
    return out


def probability_of_profit(legs, prices, pnl, spot, iv, days, rate=DEFAULT_RATE):
    """Chance the stock finishes where P/L > 0 after `days`, if it moves lognormally at `iv`."""
    if days <= 0 or iv <= 0:
        return float(np.mean(pnl[np.argmin(np.abs(prices - spot))] > 0))
    years = days / DAYS_PER_YEAR
    sd = iv * math.sqrt(years)
    edges = np.concatenate(([0.0], (prices[1:] + prices[:-1]) / 2, [np.inf]))
    with np.errstate(divide="ignore"):
        z = (np.log(edges / spot) - (rate - 0.5 * iv * iv) * years) / sd
    cdf = _ncdf(np.where(np.isfinite(z), z, np.sign(z) * 40))
    weights = np.diff(cdf)
    return float(np.sum(weights[pnl > 0]))


def analyze(legs, spot, rate=DEFAULT_RATE):
    """Headline numbers for the position, at the first expiry."""
    if not legs:
        return None
    expiry = first_expiry(legs)
    # Wide grid so the max and min are found; the ends tell us if a side is unlimited.
    wide = np.concatenate((np.linspace(0.0, spot * 4, 4001), [spot * 10]))
    pnl = position_pnl(legs, wide, expiry, 0.0, rate)
    slope_up = pnl[-1] - pnl[-2]
    unlimited_profit = slope_up > 1e-6 * max(1.0, abs(pnl[-2]))
    unlimited_loss = slope_up < -1e-6 * max(1.0, abs(pnl[-2]))
    core = pnl[:-1]
    iv = _avg_iv(legs)
    return {
        "expiry_days": expiry,
        "net_premium": net_premium(legs),
        "max_profit": None if unlimited_profit else float(core.max()),
        "max_loss": None if unlimited_loss else float(core.min()),
        "max_profit_at": float(wide[int(np.argmax(core))]),
        "max_loss_at": float(wide[int(np.argmin(core))]),
        "breakevens": breakevens(wide[:-1], core),
        "pop": probability_of_profit(legs, wide[:-1], core, spot, iv, expiry, rate),
        "greeks": {k: float(v[0]) for k, v in position_greeks(legs, [spot], 0.0, 0.0, rate).items()},
        "iv": iv,
    }


def _avg_iv(legs):
    opts = [leg for leg in legs if leg["kind"] != "stock"]
    if not opts:
        return 0.30
    weights = [leg["qty"] for leg in opts]
    return float(np.average([leg["iv"] for leg in opts], weights=weights))


def pnl_table(legs, spot, days_list, moves=(-0.15, -0.10, -0.05, -0.02, 0.0, 0.02, 0.05, 0.10, 0.15),
              iv_shift=0.0, rate=DEFAULT_RATE):
    """P/L at a few prices (rows, as % moves from spot) and dates (columns, days from today)."""
    prices = np.array([spot * (1 + m) for m in moves])
    return prices, {d: position_pnl(legs, prices, d, iv_shift, rate) for d in days_list}


def expected_move(spot, iv, days):
    """One standard deviation move by `days`, in $."""
    return spot * iv * math.sqrt(max(days, 0) / DAYS_PER_YEAR)


# ---------------------------------------------------------------- templates

def strike_step(spot):
    if spot < 25:
        return 0.5
    if spot < 100:
        return 1.0
    if spot < 250:
        return 2.5
    if spot < 1000:
        return 5.0
    return 10.0


def round_strike(x, spot):
    step = strike_step(spot)
    return round(round(x / step) * step, 2)


# Each template: (group, outlook, description, builder). A builder takes
# (spot, iv, dte, K) where K(pct) returns a rounded strike pct% from spot.
def _t(group, outlook, text, legs):
    return {"group": group, "outlook": outlook, "text": text, "legs": legs}


# Leg spec: (kind, side, strike % from spot, qty, dte multiple)
TEMPLATES = {
    "Long Call": _t("Basic", "Bullish", "Buy a call. Profit grows as the stock rises; the most you lose is the premium.",
                    [("call", 1, 0, 1, 1)]),
    "Long Put": _t("Basic", "Bearish", "Buy a put. Profit grows as the stock falls; the most you lose is the premium.",
                   [("put", 1, 0, 1, 1)]),
    "Short Call": _t("Basic", "Bearish", "Sell a call for premium. Keeps it if the stock stays below the strike; "
                     "losses have no cap if it rallies.", [("call", -1, 5, 1, 1)]),
    "Short Put": _t("Basic", "Bullish", "Sell a put for premium. Keeps it if the stock stays above the strike; "
                    "you may have to buy the stock at the strike.", [("put", -1, -5, 1, 1)]),
    "Covered Call": _t("Income", "Neutral to bullish", "Own 100 shares and sell a call above the price. "
                       "Extra income, but upside is capped at the strike.",
                       [("stock", 1, 0, 1, 1), ("call", -1, 5, 1, 1)]),
    "Cash-Secured Put": _t("Income", "Neutral to bullish", "Sell a put with cash set aside to buy the shares "
                           "if assigned. Get paid to wait for a lower entry.", [("put", -1, -5, 1, 1)]),
    "The Wheel": _t("Income", "Neutral to bullish", "Step 1 of the wheel: sell a cash-secured put. If assigned, "
                    "you own the shares and switch to Covered Call (step 2) until they are called away.",
                    [("put", -1, -5, 1, 1)]),
    "Protective Put": _t("Hedge", "Bullish, insured", "Own 100 shares and buy a put below the price. "
                         "Caps the downside for the cost of the put.",
                         [("stock", 1, 0, 1, 1), ("put", 1, -5, 1, 1)]),
    "Collar": _t("Hedge", "Neutral, insured", "Own shares, buy a put below and sell a call above. The call "
                 "pays for the put; both the loss and the gain are capped.",
                 [("stock", 1, 0, 1, 1), ("put", 1, -5, 1, 1), ("call", -1, 5, 1, 1)]),
    "Synthetic Long Stock": _t("Hedge", "Bullish", "Buy a call and sell a put at the same strike. "
                               "Moves like 100 shares for much less cash up front.",
                               [("call", 1, 0, 1, 1), ("put", -1, 0, 1, 1)]),
    "Futures + Call": _t("Hedge", "Bearish, insured", "Short a futures contract (shown as 100 shares) and buy a call "
                         "as insurance. Profits if price falls; the call caps the loss if it rallies.",
                         [("stock", -1, 0, 1, 1), ("call", 1, 2, 1, 1)]),
    "Bull Call Spread": _t("Vertical spreads", "Bullish", "Buy a call and sell a higher call. Cheaper than a "
                           "long call; profit capped at the upper strike.",
                           [("call", 1, 0, 1, 1), ("call", -1, 5, 1, 1)]),
    "Bear Put Spread": _t("Vertical spreads", "Bearish", "Buy a put and sell a lower put. Cheaper than a long "
                          "put; profit capped at the lower strike.",
                          [("put", 1, 0, 1, 1), ("put", -1, -5, 1, 1)]),
    "Bull Put Spread": _t("Vertical spreads", "Bullish", "Sell a put and buy a lower put for a credit. "
                          "Keep the credit if the stock stays above the short strike.",
                          [("put", -1, -3, 1, 1), ("put", 1, -8, 1, 1)]),
    "Bear Call Spread": _t("Vertical spreads", "Bearish", "Sell a call and buy a higher call for a credit. "
                           "Keep the credit if the stock stays below the short strike.",
                           [("call", -1, 3, 1, 1), ("call", 1, 8, 1, 1)]),
    "Long Straddle": _t("Volatility", "Big move either way", "Buy a call and a put at the same strike. "
                        "Profits from a large move in either direction.",
                        [("call", 1, 0, 1, 1), ("put", 1, 0, 1, 1)]),
    "Short Straddle": _t("Volatility", "Neutral", "Sell a call and a put at the same strike. Profits if the "
                         "stock stays still; losses have no cap.",
                         [("call", -1, 0, 1, 1), ("put", -1, 0, 1, 1)]),
    "Long Strangle": _t("Volatility", "Big move either way", "Buy an out-of-the-money call and put. Cheaper "
                        "than a straddle but needs a bigger move.",
                        [("call", 1, 5, 1, 1), ("put", 1, -5, 1, 1)]),
    "Short Strangle": _t("Volatility", "Neutral", "Sell an out-of-the-money call and put. Profits if the stock "
                         "stays between the strikes; losses have no cap.",
                         [("call", -1, 5, 1, 1), ("put", -1, -5, 1, 1)]),
    "Iron Condor": _t("Range", "Neutral", "Sell a put spread and a call spread for a credit. Profits if the "
                      "stock stays between the short strikes; risk is capped.",
                      [("put", 1, -10, 1, 1), ("put", -1, -5, 1, 1), ("call", -1, 5, 1, 1), ("call", 1, 10, 1, 1)]),
    "Reverse Iron Condor": _t("Range", "Big move either way", "Buy a put spread and a call spread. Profits from "
                              "a breakout either way; risk is capped at the debit.",
                              [("put", -1, -10, 1, 1), ("put", 1, -5, 1, 1), ("call", 1, 5, 1, 1),
                               ("call", -1, 10, 1, 1)]),
    "Iron Butterfly": _t("Range", "Neutral", "Sell an at-the-money straddle and buy wings. Bigger credit than "
                         "an iron condor but a narrower profit zone.",
                         [("put", 1, -7, 1, 1), ("put", -1, 0, 1, 1), ("call", -1, 0, 1, 1), ("call", 1, 7, 1, 1)]),
    "Long Call Butterfly": _t("Range", "Neutral", "Buy 1 lower call, sell 2 middle, buy 1 upper. Cheap bet the "
                              "stock pins near the middle strike.",
                              [("call", 1, -5, 1, 1), ("call", -1, 0, 2, 1), ("call", 1, 5, 1, 1)]),
    "Long Put Butterfly": _t("Range", "Neutral", "Buy 1 upper put, sell 2 middle, buy 1 lower. Same shape as "
                             "the call butterfly, built with puts.",
                             [("put", 1, 5, 1, 1), ("put", -1, 0, 2, 1), ("put", 1, -5, 1, 1)]),
    "Short Butterfly": _t("Range", "Big move either way", "Sell 1 lower call, buy 2 middle, sell 1 upper. "
                          "Small credit that pays if the stock moves away from the middle.",
                          [("call", -1, -5, 1, 1), ("call", 1, 0, 2, 1), ("call", -1, 5, 1, 1)]),
    "Broken Wing Butterfly": _t("Range", "Neutral to bullish", "A call butterfly with the upper wing further out. "
                                "Often opened for a credit; no risk if the stock falls.",
                                [("call", 1, -5, 1, 1), ("call", -1, 0, 2, 1), ("call", 1, 8, 1, 1)]),
    "Long Condor": _t("Range", "Neutral", "Like a butterfly with a wider flat top: buy 1 low call, sell 2 middle "
                      "calls at different strikes, buy 1 high call.",
                      [("call", 1, -8, 1, 1), ("call", -1, -3, 1, 1), ("call", -1, 3, 1, 1), ("call", 1, 8, 1, 1)]),
    "Short Condor": _t("Range", "Big move either way", "The reverse of a long condor. Pays if the stock leaves "
                       "the middle range.",
                       [("call", -1, -8, 1, 1), ("call", 1, -3, 1, 1), ("call", 1, 3, 1, 1), ("call", -1, 8, 1, 1)]),
    "Call Ratio Spread": _t("Ratio", "Neutral to mildly bullish", "Buy 1 call and sell 2 higher calls. Profits "
                            "most at the short strike; losses have no cap on a big rally.",
                            [("call", 1, 0, 1, 1), ("call", -1, 5, 2, 1)]),
    "Put Ratio Spread": _t("Ratio", "Neutral to mildly bearish", "Buy 1 put and sell 2 lower puts. Profits most "
                           "at the short strike; losses grow on a big drop.",
                           [("put", 1, 0, 1, 1), ("put", -1, -5, 2, 1)]),
    "Call Calendar Spread": _t("Time spreads", "Neutral", "Sell a near-term call and buy a later call at the same "
                               "strike. Earns from the near call's faster time decay.",
                               [("call", -1, 0, 1, 1), ("call", 1, 0, 1, 2)]),
    "Put Calendar Spread": _t("Time spreads", "Neutral", "Sell a near-term put and buy a later put at the same "
                              "strike. Earns from the near put's faster time decay.",
                              [("put", -1, 0, 1, 1), ("put", 1, 0, 1, 2)]),
    "Call Diagonal Spread": _t("Time spreads", "Mildly bullish", "Buy a later in-the-money call and sell a "
                               "near-term higher call. A cheaper covered-call style trade.",
                               [("call", 1, -5, 1, 2), ("call", -1, 5, 1, 1)]),
    "Put Diagonal Spread": _t("Time spreads", "Mildly bearish", "Buy a later in-the-money put and sell a "
                              "near-term lower put.",
                              [("put", 1, 5, 1, 2), ("put", -1, -5, 1, 1)]),
}


def build_template(name, spot, iv=0.30, dte=30, rate=DEFAULT_RATE):
    """Legs for a named template around `spot`, priced at fair value."""
    legs = []
    for kind, side, pct, qty, dte_mult in TEMPLATES[name]["legs"]:
        if kind == "stock":
            legs.append(make_leg("stock", side, qty=qty, spot=spot, price=spot))
        else:
            strike = round_strike(spot * (1 + pct / 100.0), spot)
            legs.append(make_leg(kind, side, strike, dte * dte_mult, iv, qty, spot=spot, rate=rate))
    return legs
