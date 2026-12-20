import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.components import init_widget_state, score_banner
from dashboard.data import fetch_intraday_5m_history
from dashboard.plotly_display import show_chart
from dashboard.theme import is_dark_theme
from day_trade_backtest import SHARE_DEFAULTS, run_backtest, verdict

PUTS_OPTIONS = {"short": "Sell short", "skip": "Skip (longs only)"}


@st.cache_data(ttl=3600, show_spinner=False)
def _run(symbol, settings_items):
    bars = fetch_intraday_5m_history(symbol)
    if bars is None or bars.empty:
        return None
    spy = fetch_intraday_5m_history("SPY")
    qqq = fetch_intraday_5m_history("QQQ")
    out = run_backtest(bars, spy=spy, qqq=qqq, instrument="shares", **dict(settings_items))
    signals = out.pop("signals")  # big; not needed on screen
    out["signal_counts"] = signals["side"].value_counts().to_dict()
    out["first_day"], out["last_day"] = bars.index[0].date(), bars.index[-1].date()
    out["sessions"] = len(set(bars.index.date))
    return out


def render(symbol):
    st.caption(
        "Tests the **Day Trade Signal** with the stock itself instead of options. Replays the CALL / PUT / SKIP "
        "checklist on every 5-minute bar of about the last 60 trading days: a CALL buys shares, a PUT sells short "
        "(or is skipped), the bar after the signal. It sells at your take profit or stop loss (as a % of the stock "
        "price), the time limit, or the close. No overnight holds."
    )

    d0 = SHARE_DEFAULTS
    init_widget_state({
        "bt_ds_tp": d0["take_profit"] * 100, "bt_ds_sl": d0["stop_loss"] * 100,
        "bt_ds_hold": d0["max_hold_bars"] * 5, "bt_ds_per_day": d0["max_trades_per_day"], "bt_ds_puts": d0["puts_as"],
        "bt_ds_capital": int(d0["capital_per_trade"]), "bt_ds_slip": d0["slippage"] * 100,
        "bt_ds_fee": float(d0["fee_per_trade"]),
    })
    with st.form("bt_shares_form"):
        st.markdown(f"Ticker from the top bar: **{symbol or '—'}**")
        a, b, c, d = st.columns(4)
        tp = a.number_input("Take profit, % of price", 0.1, 20.0, step=0.1, format="%.1f", key="bt_ds_tp")
        sl = b.number_input("Stop loss, % of price", 0.1, 20.0, step=0.1, format="%.1f", key="bt_ds_sl")
        hold = c.number_input("Max hold, minutes", 5, 390, step=5, key="bt_ds_hold")
        per_day = d.number_input("Max trades a day", 1, 20, key="bt_ds_per_day")
        a, b, c, d = st.columns(4)
        puts = a.selectbox("PUT signals", list(PUTS_OPTIONS), format_func=PUTS_OPTIONS.get, key="bt_ds_puts",
                           help="Short selling needs a margin account and shares available to borrow.")
        capital = b.number_input("Dollars per trade", 100, 10_000_000, step=1000, key="bt_ds_capital")
        slip = c.number_input("Slippage, % each way", 0.0, 2.0, step=0.01, format="%.2f", key="bt_ds_slip",
                              help="How much worse than the bar's price you fill, buying and selling.")
        fee = d.number_input("Commission per order, $", 0.0, 100.0, step=0.5, key="bt_ds_fee")
        run = st.form_submit_button("Run day-trade backtest", type="primary", width="stretch", disabled=not symbol)

    if run:
        settings = dict(
            take_profit=tp / 100, stop_loss=sl / 100, max_hold_bars=max(1, int(hold // 5)),
            max_trades_per_day=int(per_day), puts_as=puts, capital_per_trade=float(capital),
            slippage=slip / 100, fee_per_trade=float(fee),
        )
        with st.spinner(f"Downloading 60 days of 5-minute bars for {symbol}, SPY and QQQ, then replaying the signal…"):
            out = _run(symbol, tuple(sorted(settings.items())))
        st.session_state["bt_shares_result"] = (symbol, out)

    saved = st.session_state.get("bt_shares_result")
    if not saved:
        st.info("Pick your settings and tap **Run day-trade backtest**. It takes a few seconds the first time for a ticker.")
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
        f"{counts.get('SKIP', 0)}."
    )
    if not trades:
        return

    st.write("")
    m = st.columns(5)
    m[0].metric("Total P/L", _money(s["total_pnl"]), help="Sum of all trades, after slippage and commissions.")
    m[1].metric("Win rate", f"{s['win_rate']:.0%}", help="Share of trades that made money.")
    m[2].metric("Avg win / avg loss", f"{_money(s['avg_win'])} / {_money(s['avg_loss'])}".replace("$", "\\$"))
    m[3].metric("Worst drawdown", _money(s["max_drawdown"]),
                help="The biggest drop from a high point of running P/L to a later low. How deep a losing streak got.")
    m[4].metric("Average trade", f"{s['avg_return']:+.2%}", help="Average return per trade on the dollars put in.")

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
        st.dataframe(pd.DataFrame([
            {"Side": side, "Trades": v["trades"], "Win rate": f"{v['win_rate']:.0%}", "P/L": _money(v["pnl"])}
            for side, v in s["by_side"].items()
        ]), hide_index=True, width="stretch")
        st.markdown("**How trades ended**")
        names = {"TP": "Take profit", "SL": "Stop loss", "Time": "Max hold reached", "End of day": "Closed at end of day"}
        st.dataframe(
            pd.DataFrame([{"Exit": names.get(k, k), "Trades": v} for k, v in s["exit_reasons"].items()]),
            hide_index=True, width="stretch",
        )

    with st.expander(f"All {len(trades)} trades"):
        t = pd.DataFrame(trades)
        view = pd.DataFrame({
            "Date": t["date"], "In": t["entry_time"], "Out": t["exit_time"], "Side": t["side"],
            "Score": t.apply(lambda r: f"{r['call_score'] if r['signal'] == 'CALL' else r['put_score']}/5", axis=1),
            "RSI": t["rsi"], "Shares": t["shares"], "Entry": t["entry"], "Exit": t["exit"],
            "Exit reason": t["exit_reason"], "Return": t["return_pct"].map("{:+.2%}".format), "P/L $": t["pnl"],
        })
        st.dataframe(view, hide_index=True, width="stretch")
        st.download_button("Download trades (CSV)", view.to_csv(index=False), f"{symbol}_day_share_backtest.csv",
                           "text/csv")


def _render_explainer():
    with st.expander("How this test works, and what it can't tell you"):
        st.markdown(
            "**What it does**\n"
            "1. It scores every 5-minute bar exactly like the Options view (same reads, same Entry stand-in).\n"
            "2. On a CALL it **buys shares** at the next bar's open; on a PUT it **sells short** there, or skips it "
            "if you pick longs only. One trade at a time, none in the first or last 30 minutes.\n"
            "3. It sells at your take profit or stop loss, measured as a % move of the stock, at the max hold, or at "
            "the last bar of the day. If one bar touches both, it counts the stop.\n\n"
            "**What it can't tell you**\n"
            "- Fills inside a fast bar. A stop can slip past its level more than the slippage setting.\n"
            "- Short-selling costs. Borrow fees and hard-to-borrow stocks aren't modeled.\n"
            "- The future. 60 days is one market mood. Compare with the Options view on the same settings "
            "to see whether options' leverage helps or hurts this signal."
        )
