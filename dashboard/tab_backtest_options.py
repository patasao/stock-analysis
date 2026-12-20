import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.components import init_widget_state, score_banner
from dashboard.data import fetch_intraday_5m_history
from dashboard.plotly_display import show_chart
from dashboard.theme import is_dark_theme
from day_trade_backtest import DEFAULTS, run_backtest, verdict

STRIKE_OPTIONS = {0.0: "At the money", 0.005: "0.5% out of the money", 0.01: "1% out of the money", 0.02: "2% out of the money"}
EXPIRY_OPTIONS = {0: "Same day (0DTE)", 1: "1 day", 2: "2 days", 3: "3 days", 7: "1 week"}


@st.cache_data(ttl=3600, show_spinner=False)
def _run(symbol, settings_items):
    bars = fetch_intraday_5m_history(symbol)
    if bars is None or bars.empty:
        return None
    spy = fetch_intraday_5m_history("SPY")
    qqq = fetch_intraday_5m_history("QQQ")
    out = run_backtest(bars, spy=spy, qqq=qqq, **dict(settings_items))
    signals = out["signals"]
    out["signal_counts"] = signals["side"].value_counts().to_dict()
    out["first_day"], out["last_day"] = bars.index[0].date(), bars.index[-1].date()
    out["sessions"] = len(set(bars.index.date))
    out.pop("signals")  # big; not needed on screen
    return out


def render(symbol):
    st.caption(
        "Tests the **Day Trade Signal** with short-dated options. Replays the CALL / PUT / SKIP checklist on every "
        "5-minute bar of about the last 60 trading days (Yahoo keeps 5-minute data that long), buys the option the "
        "bar after each signal, and sells it at your take profit, stop loss, time limit, or the close. "
        "Option prices are **estimated** from the stock move, not real option quotes."
    )

    init_widget_state({
        "bt_op_tp": round(DEFAULTS["take_profit"] * 100), "bt_op_sl": round(DEFAULTS["stop_loss"] * 100),
        "bt_op_hold": DEFAULTS["max_hold_bars"] * 5, "bt_op_per_day": DEFAULTS["max_trades_per_day"],
        "bt_op_expiry": DEFAULTS["days_to_expiry"], "bt_op_strike": DEFAULTS["strike_offset"],
        "bt_op_iv": round(DEFAULTS["iv"] * 100), "bt_op_slip": DEFAULTS["slippage"] * 100,
    })
    with st.form("bt_form"):
        st.markdown(f"Ticker from the top bar: **{symbol or '—'}**")
        a, b, c, d = st.columns(4)
        tp = a.number_input("Take profit, % of premium", 5, 500, step=5, key="bt_op_tp")
        sl = b.number_input("Stop loss, % of premium", 5, 100, step=5, key="bt_op_sl")
        hold = c.number_input("Max hold, minutes", 5, 390, step=5, key="bt_op_hold")
        per_day = d.number_input("Max trades a day", 1, 20, key="bt_op_per_day")
        a, b, c, d = st.columns(4)
        expiry = a.selectbox("Expiry", list(EXPIRY_OPTIONS), format_func=EXPIRY_OPTIONS.get, key="bt_op_expiry")
        strike = b.selectbox("Strike", list(STRIKE_OPTIONS), format_func=STRIKE_OPTIONS.get, key="bt_op_strike")
        iv = c.number_input(
            "Implied volatility %", 5, 300, step=5, key="bt_op_iv",
            help="Use the IV your broker shows for this ticker's near-term options. Higher IV = pricier options.",
        )
        slip = d.number_input(
            "Spread cost, % each way", 0.0, 20.0, step=0.5, key="bt_op_slip",
            help="Buying at the ask and selling at the bid costs about half the bid-ask spread each way.",
        )
        run = st.form_submit_button("Run backtest", type="primary", width="stretch", disabled=not symbol)

    if run:
        settings = dict(
            take_profit=tp / 100, stop_loss=sl / 100, max_hold_bars=max(1, int(hold // 5)),
            max_trades_per_day=int(per_day), days_to_expiry=expiry, strike_offset=strike,
            iv=iv / 100, slippage=slip / 100,
        )
        with st.spinner(f"Downloading 60 days of 5-minute bars for {symbol}, SPY and QQQ, then replaying the signal…"):
            out = _run(symbol, tuple(sorted(settings.items())))
        st.session_state["bt_result"] = (symbol, out)

    saved = st.session_state.get("bt_result")
    if not saved:
        st.info("Pick your settings and tap **Run backtest**. It takes a few seconds the first time for a ticker.")
        _render_explainer()
        return
    ran_symbol, out = saved
    if out is None:
        st.error(f"No 5-minute bars came back for {ran_symbol} from Yahoo.")
        return
    _render_result(ran_symbol, out)
    _render_explainer()


def _money(x):
    return f"-${abs(x):,.0f}" if x < 0 else f"${x:,.0f}"


def _render_result(symbol, out):
    s, trades = out["summary"], out["trades"]
    head, text, tone = verdict(s)
    score_banner(f"{symbol}: {head}", text, tone)
    counts = out["signal_counts"]
    st.caption(
        f"{out['sessions']} trading days, {out['first_day']:%b %d} to {out['last_day']:%b %d}. "
        f"The checklist said CALL on {counts.get('CALL', 0)} bars, PUT on {counts.get('PUT', 0)} and SKIP on "
        f"{counts.get('SKIP', 0)}. One contract per trade, $0.65 fee each way."
    )
    if not trades:
        return

    st.write("")
    m = st.columns(5)
    m[0].metric("Total P/L", _money(s["total_pnl"]), help="Sum of all trades, one contract each, after spread and fees.")
    m[1].metric("Win rate", f"{s['win_rate']:.0%}", help="Share of trades that made money.")
    m[2].metric("Avg win / avg loss", f"{_money(s['avg_win'])} / {_money(s['avg_loss'])}".replace("$", "\\$"))
    m[3].metric("Worst drawdown", _money(s["max_drawdown"]),
                help="The biggest drop from a high point of running P/L to a later low. How deep a losing streak got.")
    m[4].metric("Stock went the right way", f"{s['stock_right_rate']:.0%}",
                help="How often the stock moved in the signal's direction by the exit, ignoring the option. "
                     "Above 50% means the signal picks direction better than a coin flip.")

    a, b = st.columns([3, 2], gap="medium")
    with a:
        t = pd.DataFrame(trades)
        fig = go.Figure(go.Scatter(x=list(range(1, len(t) + 1)), y=t["pnl"].cumsum(), mode="lines+markers",
                                   line=dict(width=2), customdata=t[["date", "side", "pnl"]],
                                   hovertemplate="Trade %{x}: %{customdata[0]} %{customdata[1]}, "
                                                 "%{customdata[2]:$.0f}<br>Running total %{y:$.0f}<extra></extra>"))
        fig.add_hline(y=0, line_dash="dot", line_color="#888")
        fig.update_layout(title="Running P/L, trade by trade", xaxis_title="Trade number", yaxis_title="$",
                          height=320, margin=dict(l=10, r=10, t=40, b=10),
                          template="plotly_dark" if is_dark_theme() else "plotly_white")
        show_chart(fig)
    with b:
        st.markdown("**By side**")
        side_rows = [
            {"Side": side, "Trades": v["trades"], "Win rate": f"{v['win_rate']:.0%}", "P/L": _money(v["pnl"])}
            for side, v in s["by_side"].items()
        ]
        st.dataframe(pd.DataFrame(side_rows), hide_index=True, width="stretch")
        st.markdown("**How trades ended**")
        names = {"TP": "Take profit", "SL": "Stop loss", "Time": "Max hold reached", "End of day": "Closed at end of day"}
        st.dataframe(
            pd.DataFrame([{"Exit": names.get(k, k), "Trades": v} for k, v in s["exit_reasons"].items()]),
            hide_index=True, width="stretch",
        )
        st.caption(f"Average estimated cost per contract: {_money(s['avg_cost'])}.")

    with st.expander(f"All {len(trades)} trades"):
        t = pd.DataFrame(trades)
        view = pd.DataFrame({
            "Date": t["date"], "In": t["entry_time"], "Out": t["exit_time"], "Side": t["side"],
            "Score": t.apply(lambda r: f"{r['call_score'] if r['side'] == 'CALL' else r['put_score']}/5", axis=1),
            "RSI": t["rsi"], "Stock in": t["stock_entry"], "Stock out": t["stock_exit"], "Strike": t["strike"],
            "Delta": t["delta"], "Premium in": t["premium_in"], "Premium out": t["premium_out"],
            "Exit": t["exit_reason"], "Return": t["return_pct"].map("{:+.0%}".format), "P/L $": t["pnl"],
        })
        st.dataframe(view, hide_index=True, width="stretch")
        st.download_button("Download trades (CSV)", view.to_csv(index=False), f"{symbol}_signal_backtest.csv", "text/csv")


def _render_explainer():
    with st.expander("How this test works, and what it can't tell you"):
        st.markdown(
            "**What it does**\n"
            "1. For every 5-minute bar from 10:00 ET on, it reads the chart the same way the Prefill button on the "
            "Day Trade Signal (Options tab) does: price vs VWAP, higher highs / lower lows, RSI now and 30 minutes ago, "
            "trend since the open, and SPY/QQQ.\n"
            "2. The **Entry** check can't be read by a program the way you read it, so it uses a rule: the bar dipped "
            "to VWAP (or the last swing level) and closed back on the trend side, and it wasn't an oversized candle.\n"
            "3. On a CALL or PUT it buys one contract at the **next** bar's open, so it never uses a price it couldn't "
            "have known. One trade at a time, none in the last 30 minutes.\n"
            "4. It prices the option with the Black-Scholes formula from the stock price, the IV you set, and the time "
            "left to expiry, so the option gains when the stock moves your way and loses value as time passes.\n\n"
            "**What it can't tell you**\n"
            "- Real option prices. IV changes during the day (it often drops after the open), and real spreads can be "
            "wider than the setting. Check a few trades against your broker's option chart history.\n"
            "- How you'd trade it. Your own entries and the news you'd skip aren't in here.\n"
            "- The future. 60 days is one market mood. A result that only works in one month may not last.\n\n"
            "**How to use it**: change one setting at a time (for example the stop loss) and see if the result "
            "holds up. If the stock went the right way under 50% of the time, no exit setting will fix the signal."
        )
