import pandas as pd
import streamlit as st

from day_bias_core import BIAS_TONE, bias_fit, day_bias
from day_trade_core import (
    ENTRY_OPTIONS,
    HOLD_OPTIONS,
    MARKET_OPTIONS,
    PUSH_OPTIONS,
    SPY_OPTIONS,
    STRUCTURE_OPTIONS,
    market_read,
    read_intraday,
    score_day_trade_signal,
)
from dashboard.components import score_banner
from dashboard.data import fetch_daily_bars, fetch_intraday_5m

SIDE_TONE = {"CALL": "bullish_strong", "PUT": "bearish", "SKIP": "neutral"}

NUMBER_FIELDS = ["price", "vwap", "rsi_now", "rsi_30m", "open_price", "price_30m", "news_pos", "news_neg", "news_neu"]
CHOICE_FIELDS = {
    "hold": ("above", HOLD_OPTIONS),
    "structure": ("mixed", STRUCTURE_OPTIONS),
    "push": ("no", PUSH_OPTIONS),
    "spy_vwap": ("at", SPY_OPTIONS),
    "market": ("flat", MARKET_OPTIONS),
    "entry": ("none", ENTRY_OPTIONS),
}


def _key(field):
    return f"dt_{field}"


def _init_state():
    for field in NUMBER_FIELDS:
        st.session_state.setdefault(_key(field), None)
    for field, (default, _) in CHOICE_FIELDS.items():
        st.session_state.setdefault(_key(field), default)


def _prefill(symbol):
    """Button callback: fill chart fields from Yahoo 5-minute bars before widgets render."""
    bars = fetch_intraday_5m(symbol)
    read = read_intraday(bars)
    if not read:
        st.session_state["dt_status"] = ("error", f"No 5-minute bars came back for {symbol} from Yahoo.")
        return
    for field in ["price", "vwap", "open_price", "price_30m"]:
        st.session_state[_key(field)] = round(read[field], 2)
    for field in ["rsi_now", "rsi_30m"]:
        st.session_state[_key(field)] = None if read[field] is None else round(read[field], 1)
    for field in ["hold", "structure", "push"]:
        st.session_state[_key(field)] = read[field]

    spy, qqq = read_intraday(fetch_intraday_5m("SPY")), read_intraday(fetch_intraday_5m("QQQ"))
    market = market_read(spy, qqq)
    if market:
        st.session_state[_key("spy_vwap")] = market["spy_vwap"]
        st.session_state[_key("market")] = market["market"]

    last = read["last_bar"]
    stamp = last.strftime("%b %d, %H:%M %Z") if hasattr(last, "strftime") else str(last)
    thin = " Under 30 minutes of bars today, so RSI and trend reads are thin." if read["bars_today"] < 7 else ""
    st.session_state.pop("dt_result", None)  # numbers changed: score again
    st.session_state["dt_status"] = (
        "info",
        f"Filled from Yahoo 5-minute bars, last bar {stamp}. Yahoo intraday data can be delayed, "
        f"so check the numbers against your live chart and set the entry yourself.{thin}",
    )


def _select(container, label, field):
    default, options = CHOICE_FIELDS[field]
    container.selectbox(label, list(options), format_func=options.get, key=_key(field))


def _number(container, label, field, **kwargs):
    container.number_input(label, value=None, key=_key(field), format="%.2f", **kwargs)


def _checklist(title, score, checks):
    st.markdown(f"**{title} · {score}/5**")
    for label, ok in checks:
        st.markdown(f"{'✅' if ok else '▫️'} {label}")


def _score():
    state = st.session_state
    return score_day_trade_signal(
        price=state[_key("price")], vwap=state[_key("vwap")], hold=state[_key("hold")],
        structure=state[_key("structure")], push=state[_key("push")],
        rsi_now=state[_key("rsi_now")], rsi_30m=state[_key("rsi_30m")],
        spy_vwap=state[_key("spy_vwap")], market=state[_key("market")], entry=state[_key("entry")],
        open_price=state[_key("open_price")], price_30m=state[_key("price_30m")],
        news_pos=state[_key("news_pos")], news_neg=state[_key("news_neg")],
    )


def _get_bias(symbol):
    """Button callback: score the day bias from daily + 5-minute bars (all cached)."""
    result = day_bias(
        fetch_daily_bars(symbol), fetch_intraday_5m(symbol),
        fetch_daily_bars("SPY"), fetch_intraday_5m("SPY"),
        now=pd.Timestamp.now(tz="America/New_York"),
    )
    if result is None:
        st.session_state.pop("dt_bias", None)
        st.session_state["dt_bias_error"] = f"Not enough daily data came back for {symbol} from Yahoo."
        return
    result["symbol"] = symbol
    st.session_state["dt_bias"] = result


def _md(text):
    """Escape $ so Streamlit markdown doesn't read dollar amounts as math."""
    return text.replace("$", "\\$")


def _render_bias(symbol):
    st.subheader("Day Bias: which side to trade today")
    st.caption(
        "One read for the whole session, from daily charts, yesterday's levels, the open and the market. "
        "It changes slowly, so a 5-minute data delay doesn't matter here. Decide the side with this; "
        "use the 5-minute signal further down only to time the entry."
    )
    c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
    c1.markdown(f"Ticker from the top bar: **{symbol or '—'}**")
    c2.button("Get day bias", type="primary", on_click=_get_bias, args=(symbol,), disabled=not symbol, width="stretch")

    error = st.session_state.pop("dt_bias_error", None)
    if error:
        st.error(error)
    bias = st.session_state.get("dt_bias")
    if not bias:
        st.info("Tap **Get day bias** once after the open (10:00 ET or later is best) to see if today favors calls, puts or neither.")
        return
    if bias.get("symbol") != symbol:
        st.warning(f"This bias is for **{bias.get('symbol')}**. Tap Get day bias for {symbol}.")

    left, right = st.columns([2, 3], gap="medium")
    with left:
        need = bias["need"]
        score_banner(
            bias["headline"],
            f"Net score {bias['score']:+d} of {len(bias['checks'])} checks (±{need} needed for a lean)",
            BIAS_TONE[bias["bias"]],
        )
        st.write("")
        st.markdown(bias["plain"])
        st.markdown(_md(f"**What would change it:** {bias['flip']}"))
        lv = bias["levels"]
        st.markdown(_md(
            f"**Levels to watch:** yesterday's high ${lv['prev_high']:,.2f} · low ${lv['prev_low']:,.2f} · "
            f"close ${lv['prev_close']:,.2f}" + (f" · today's VWAP ${bias['vwap']:,.2f}" if bias.get("vwap") else "")
        ))
        for caution in bias["cautions"]:
            st.warning(_md(caution))
    with right:
        icon = {1: "🟢", -1: "🔴", 0: "⚪"}
        for check in bias["checks"]:
            st.markdown(_md(f"{icon[check['vote']]} **{check['label']}** · {check['detail']}"))
        last = bias.get("last_bar")
        stamp = last.strftime("%b %d, %H:%M ET") if hasattr(last, "strftime") else str(bias["session_day"])
        when = "Live session" if bias["live"] else "Before the next session"
        st.caption(f"🟢 bullish · 🔴 bearish · ⚪ no lean. {when}; data through {stamp} (Yahoo, may be delayed).")


# A fragment: the buttons rerun only this tab, not the whole app.
@st.fragment
def render(symbol):
    _init_state()
    with st.container(border=True):
        _render_bias(symbol)

    st.subheader("5-minute entry timing (optional)")
    st.caption(
        "Read the last 30–60 minutes of the 5-minute chart and enter what you see. "
        "Fill in every field, then tap Score signal. A side needs 4 of 5 checks; any skip rule overrides both. "
        "Take only signals on the day bias's side."
    )

    with st.container(border=True):
        c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
        c1.markdown(f"Ticker from the top bar: **{symbol or '—'}**")
        c2.button(
            "Prefill from Yahoo 5-min (may be delayed)",
            on_click=_prefill, args=(symbol,), disabled=not symbol, width="stretch",
        )
        status = st.session_state.pop("dt_status", None)
        if status:
            (st.error if status[0] == "error" else st.info)(status[1])

    form_col, result_col = st.columns([3, 2], gap="medium")

    with form_col:
        # A form: typing doesn't trigger any loading; everything is scored at once on submit.
        with st.form("dt_form"):
            st.markdown("**Price vs VWAP**")
            a, b, c = st.columns(3)
            _number(a, "Price now", "price", min_value=0.0)
            _number(b, "VWAP", "vwap", min_value=0.0)
            _select(c, "Last few bars", "hold")

            st.markdown("**Structure, last 3–6 bars**")
            a, b = st.columns(2)
            _select(a, "Highs and lows", "structure")
            _select(b, "Last bar", "push")

            st.markdown("**RSI (14, 5-min)**")
            a, b = st.columns(2)
            _number(a, "RSI now", "rsi_now", min_value=0.0, max_value=100.0)
            _number(b, "RSI 30 min ago", "rsi_30m", min_value=0.0, max_value=100.0)

            st.markdown("**Market**")
            a, b = st.columns(2)
            _select(a, "SPY vs its VWAP", "spy_vwap")
            _select(b, "SPY / QQQ last 30 min", "market")

            st.markdown("**Entry**")
            _select(st, "Where you'd get in", "entry")
            st.caption("For a call: a pullback or breakout retest. For a put: a bounce or breakdown retest.")

            st.markdown("**Trend since the open**")
            a, b = st.columns(2)
            _number(a, "Today's open", "open_price", min_value=0.0)
            _number(b, "Price 30 min ago", "price_30m", min_value=0.0)

            st.markdown("**News sentiment (optional context)**")
            a, b, c = st.columns(3)
            _number(a, "Positive %", "news_pos", min_value=0.0, max_value=100.0)
            _number(b, "Negative %", "news_neg", min_value=0.0, max_value=100.0)
            _number(c, "Neutral %", "news_neu", min_value=0.0, max_value=100.0)
            st.caption("Not scored. Net = Positive − Negative; within ±10% counts as neutral.")
            submitted = st.form_submit_button("Score signal", type="primary", width="stretch")

    if submitted:
        st.session_state["dt_result"] = _score()
    result = st.session_state.get("dt_result")

    with result_col:
        if result is None:
            st.info("Enter the chart readings, then tap **Score signal** to see CALL, PUT or SKIP.")
        else:
            _render_result(result)

    _render_rules()


def _render_result(result):
    score_banner(result["side"], result["reason"], SIDE_TONE[result["side"]])
    st.write("")
    bias = st.session_state.get("dt_bias")
    fit = bias_fit(bias, result["side"])
    if fit == "agrees":
        st.success(f"Matches the day bias ({bias['bias'].lower()}).")
    elif fit == "against":
        st.error(f"Goes against the day bias ({bias['bias'].lower()}). Skip this one.")
    elif fit == "neutral":
        st.warning("The day bias is neutral, so this signal has no daily backing. Trade small or skip.")
    a, b = st.columns(2)
    with a:
        _checklist("CALL", result["call_score"], result["call_checks"])
    with b:
        _checklist("PUT", result["put_score"], result["put_checks"])
    for reason in result["skip_reasons"]:
        st.warning(reason)
    for note in result["notes"]:
        st.info(note)
    news = result["news"]
    if news:
        fit = f", which {news['fit']}" if news["fit"] else ""
        st.caption(f"News: **{news['label']}**, net {news['net']:+.0f}%{fit}. Not part of the score.")


def _render_rules():
    with st.expander("The checklist this tab scores"):
        a, b, c = st.columns(3)
        a.markdown(
            "**CALL, need 4 of 5**\n1. Price above VWAP and holding\n2. Higher highs and higher lows, last 3–6 bars\n"
            "3. RSI 50–70 and rising (best: pullback to ~50 that turns up)\n4. SPY/QQQ above VWAP or rising\n"
            "5. Entry on a pullback or breakout retest, not after a big green candle"
        )
        b.markdown(
            "**PUT, need 4 of 5**\n1. Price below VWAP and holding\n2. Lower highs and lower lows, last 3–6 bars\n"
            "3. RSI 30–50 and falling (best: bounce to ~50 that turns down)\n4. SPY/QQQ below VWAP or falling\n"
            "5. Entry on a bounce or breakdown retest, not after a big red candle"
        )
        c.markdown(
            "**SKIP when**\n1. Chop around VWAP with RSI 45–55\n"
            "2. RSI above 70 or below 30 while price is still pushing: wait for a lower high or higher low\n"
            "3. Trend since the open disagrees with the last 30 min: go with the last 30 min, so the side against it is blocked"
        )
        st.caption("'Rising' or 'falling' RSI compares RSI now with 30 minutes ago. Prefill uses Wilder RSI(14) and session VWAP from regular-hours bars.")
