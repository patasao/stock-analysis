import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.components import init_widget_state, score_banner
from dashboard.data import get_daily_backtest_data
from dashboard.plotly_display import show_chart
from dashboard.theme import is_dark_theme
from stock_backtest import DEFAULTS, TARGETS, WARMUP_BARS, run_stock_backtest, scan_buy_signals, verdict

WINDOW_OPTIONS = {1: "1 day", 3: "3 days", 5: "5 days (1 week)", 10: "10 days", 20: "20 days"}


@st.cache_data(ttl=3600, show_spinner=False)
def _signals(symbol, ema_short, ema_long):
    """The slow part (one full rule check per day), cached apart from the trade settings."""
    data = get_daily_backtest_data(symbol, ema_short, ema_long)
    if data is None or len(data) <= WARMUP_BARS + 1:
        return None, []
    return data, scan_buy_signals(data)


def render(symbol, ema_short, ema_long):
    st.caption(
        "Tests the **Buy setup from the Technicals tab** (pullback, breakout or breakout retest) as real share "
        "trades on about 5 years of daily bars. Each Buy places a limit order at the planned entry; the trade "
        "exits at the setup's own stop or targets, your time limit, or the end of the data. One position at a time."
    )

    init_widget_state({
        "bt_sw_target": DEFAULTS["target"], "bt_sw_window": DEFAULTS["entry_window_days"],
        "bt_sw_hold": DEFAULTS["max_hold_days"], "bt_sw_capital": int(DEFAULTS["capital_per_trade"]),
        "bt_sw_slip": DEFAULTS["slippage"] * 100, "bt_sw_fee": float(DEFAULTS["fee_per_trade"]),
    })
    with st.form("bt_stock_form"):
        st.markdown(f"Ticker from the top bar: **{symbol or '—'}** · EMA spans {ema_short} / {ema_long}")
        a, b, c = st.columns(3)
        target = a.selectbox("Take profit at", list(TARGETS), format_func=TARGETS.get, key="bt_sw_target",
                             help="The half-and-half option moves the stop on the rest to your entry price after TP1.")
        window = b.selectbox("Buy order good for", list(WINDOW_OPTIONS), format_func=WINDOW_OPTIONS.get,
                             key="bt_sw_window",
                             help="How many days the limit order waits for price to come back to the entry.")
        hold = c.number_input("Max hold, trading days", 1, 250, step=1, key="bt_sw_hold",
                              help="Sell at the close on this day if no stop or target was hit.")
        a, b, c = st.columns(3)
        capital = a.number_input("Dollars per trade", 100, 10_000_000, step=1000, key="bt_sw_capital")
        slip = b.number_input("Slippage, % each way", 0.0, 2.0, step=0.05, format="%.2f", key="bt_sw_slip",
                              help="How much worse than the planned price you fill, buying and selling.")
        fee = c.number_input("Commission per order, $", 0.0, 100.0, step=0.5, key="bt_sw_fee")
        run = st.form_submit_button("Run swing backtest", type="primary", width="stretch", disabled=not symbol)

    if run:
        settings = dict(target=target, entry_window_days=int(window), max_hold_days=int(hold),
                        capital_per_trade=float(capital), slippage=slip / 100, fee_per_trade=float(fee))
        with st.spinner(f"Downloading 5 years of daily bars for {symbol} and checking the Buy rules on every day…"):
            data, signals = _signals(symbol, ema_short, ema_long)
            out = None if data is None else run_stock_backtest(data, signals, **settings)
            if out is not None:
                out["close"] = data["Close"].iloc[WARMUP_BARS:]
        st.session_state["bt_stock_result"] = (symbol, out)

    saved = st.session_state.get("bt_stock_result")
    if not saved:
        st.info("Pick your settings and tap **Run swing backtest**. The first run for a ticker takes a little while; "
                "changing only the trade settings after that is quick.")
        _render_explainer()
        return
    ran_symbol, out = saved
    if out is None:
        st.error(f"Not enough daily history came back for {ran_symbol} from Yahoo (it needs over a year).")
        return
    _render_result(ran_symbol, out)
    _render_explainer()


def _money(x):
    return f"-${abs(x):,.0f}" if x < 0 else f"${x:,.0f}"


def _render_result(symbol, out):
    s, trades, close = out["summary"], out["trades"], out["close"]
    head, text, tone = verdict(s, len(out["signals"]))
    score_banner(f"{symbol}: {head}", text, tone)
    st.caption(
        f"Tested {close.index[0]:%b %d, %Y} to {close.index[-1]:%b %d, %Y}. The rules said Buy on "
        f"{len(out['signals'])} days; trades that overlap an open position are skipped."
    )
    if not trades:
        return

    st.write("")
    m = st.columns(5)
    m[0].metric("Total P/L", _money(s["total_pnl"]),
                help="Sum of all trades, after slippage and commissions. A trade still open at the end counts at the last close.")
    m[1].metric("Win rate", f"{s['win_rate']:.0%}", help="Share of trades that made money.")
    m[2].metric("Avg win / avg loss", f"{_money(s['avg_win'])} / {_money(s['avg_loss'])}".replace("$", "\\$"))
    m[3].metric("Worst drawdown", _money(s["max_drawdown"]),
                help="The biggest drop from a high point of running P/L to a later low.")
    m[4].metric("Buy and hold", _money(s.get("buy_hold_pnl", 0.0)),
                help="The same dollars bought on the first tested day and held to the end, for comparison. "
                     f"The strategy was in a trade on {s.get('days_in_trade', 0)} of {s.get('tested_days', 0)} days.")

    a, b = st.columns([3, 2], gap="medium")
    with a:
        show_chart(_price_chart(close, trades))
    with b:
        m = st.columns(2)
        m[0].metric("Average R", f"{s['avg_r']:+.2f}R",
                    help="Average result in units of the planned risk (entry minus stop). +1R = made what you risked.")
        m[1].metric("Average days held", f"{s['avg_days']:.1f}")
        st.markdown("**By setup**")
        st.dataframe(pd.DataFrame([
            {"Setup": k, "Trades": v["trades"], "Win rate": f"{v['win_rate']:.0%}", "P/L": _money(v["pnl"])}
            for k, v in s["by_setup"].items()
        ]), hide_index=True, width="stretch")
        st.markdown("**How trades ended**")
        st.dataframe(pd.DataFrame([{"Exit": k, "Trades": v} for k, v in s["exit_reasons"].items()]),
                     hide_index=True, width="stretch")

    with st.expander(f"All {len(trades)} trades"):
        t = pd.DataFrame(trades)
        view = pd.DataFrame({
            "Signal": t["signal_date"], "Bought": t["entry_date"], "Sold": t["exit_date"], "Setup": t["setup"],
            "Score": t["score"].map("{}/14".format), "Shares": t["shares"], "Entry": t["entry"], "Stop": t["stop"],
            "TP1": t["tp1"], "TP2": t["tp2"], "Exit": t["exit"], "Exit reason": t["exit_reason"],
            "Days": t["days_held"], "Return": t["return_pct"].map("{:+.1%}".format),
            "R": t["r_multiple"].map("{:+.2f}".format), "P/L $": t["pnl"],
        })
        st.dataframe(view, hide_index=True, width="stretch")
        st.download_button("Download trades (CSV)", view.to_csv(index=False), f"{symbol}_stock_backtest.csv",
                           "text/csv")


def _price_chart(close, trades):
    t = pd.DataFrame(trades)
    fig = go.Figure(go.Scatter(x=close.index, y=close, mode="lines", name="Close", line=dict(width=1.5, color="#8A94A6"),
                               hovertemplate="%{x|%b %d, %Y}: %{y:$.2f}<extra></extra>"))
    win = t["pnl"] > 0
    fig.add_trace(go.Scatter(
        x=pd.to_datetime(t["entry_date"]), y=t["entry"], mode="markers", name="Buy",
        marker=dict(symbol="triangle-up", size=10, color="#3B82F6"),
        customdata=t[["setup"]], hovertemplate="Buy %{x|%b %d, %Y} at %{y:$.2f} (%{customdata[0]})<extra></extra>",
    ))
    for mask, name, color in ((win, "Sell, win", "#1FAD4A"), (~win, "Sell, loss", "#E5484D")):
        part = t[mask]
        fig.add_trace(go.Scatter(
            x=pd.to_datetime(part["exit_date"]), y=part["exit"], mode="markers", name=name,
            marker=dict(symbol="triangle-down", size=10, color=color),
            customdata=part[["exit_reason", "pnl"]],
            hovertemplate="Sell %{x|%b %d, %Y} at %{y:$.2f}<br>%{customdata[0]}, %{customdata[1]:$,.0f}<extra></extra>",
        ))
    fig.update_layout(title="Trades on the price chart", yaxis_title="$", height=360,
                      margin=dict(l=10, r=10, t=40, b=10), legend=dict(orientation="h", y=-0.12),
                      template="plotly_dark" if is_dark_theme() else "plotly_white")
    return fig


def _render_explainer():
    with st.expander("How this test works, and what it can't tell you"):
        st.markdown(
            "**What it does**\n"
            "1. For every day after the first year (needed for the 52-week and 200-day lines), it runs the same Buy "
            "rules as the Technicals tab: a confirmed pullback, breakout or breakout retest, a score of at least 10 "
            "of 14, beating SPY and the sector over 50 days, and targets that give at least 1.5R and 2R.\n"
            "2. A Buy places a **limit order at the planned entry** for the window you pick. It fills at the entry, "
            "or at the open if the stock opens below it. If it opens at or below the stop, the order is cancelled.\n"
            "3. After the fill it sells at the **stop**, at **TP1 / TP2**, at the close on your max-hold day, or "
            "leaves the trade open at the end. A gap past the stop or target fills at the open.\n"
            "4. Daily bars don't show whether the high or the low came first, so on a day that touches both the stop "
            "and a target, it counts the stop. On the fill day only the stop is checked.\n\n"
            "**What it can't tell you**\n"
            "- Catalysts and event risk. The Technicals tab asks you to review those by hand; this test can't, so "
            "it also takes trades into earnings.\n"
            "- Survivorship. A ticker you pick today is one that did well enough to be on your radar.\n"
            "- The future. Change one setting at a time and see whether the result holds up, and compare it with "
            "buy and hold before trusting it."
        )
