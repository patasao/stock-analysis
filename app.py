import streamlit as st

from dashboard import (
    tab_backtest, tab_day_trade, tab_market_regime, tab_multi_stock, tab_option_studio, tab_overview, tab_technicals,
)
from dashboard.config_bar import render_config_bar

st.set_page_config(page_title="Stock Analysis Dashboard", layout="wide")

st.title("📈 Stock Insight Dashboard")

symbol, period, interval, ema_short, ema_long = render_config_bar()

# With lazy tabs, a tab that isn't open doesn't render its widgets, and
# Streamlit would then drop their values. Re-saving them keeps the Market
# Regime review (which Technicals reads), Day Trade inputs and Option Studio
# setup across tab switches.
PERSISTENT_KEYS = (
    "regime_market", "rate_assessment", "economic_events", "earnings_window", "thai_flows",
    "macro_risk", "rotation_catalyst", "company_catalyst", "macro_notes",
)
for _key in list(st.session_state.keys()):
    if _key in PERSISTENT_KEYS or str(_key).startswith(("dt_", "bt_", "os_")):
        st.session_state[_key] = st.session_state[_key]

# Lazy tabs: only the selected tab's code runs, so opening the app no longer
# downloads data for every tab (Multi-Stock alone analyses 7 tickers).
tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs(
    [
        "📊 Overview", "🔍 Technicals", "📋 Multi-Stock Analysis", "🌐 Market Regime Assessment",
        "⚡ Day Trade Signal", "🧪 Signal Backtest", "🧮 Option Studio",
    ],
    key="main_tab",
    on_change="rerun",
)

if tab1.open:
    with tab1:
        tab_overview.render(symbol, period, interval, ema_short, ema_long)

if tab2.open:
    with tab2:
        tab_technicals.render(symbol, period, interval, ema_short, ema_long)

if tab3.open:
    with tab3:
        tab_multi_stock.render(period, interval, ema_short, ema_long)

if tab4.open:
    with tab4:
        tab_market_regime.render()

if tab5.open:
    with tab5:
        tab_day_trade.render(symbol)

if tab6.open:
    with tab6:
        tab_backtest.render(symbol)

if tab7.open:
    with tab7:
        tab_option_studio.render(symbol)

st.divider()
st.markdown(
    """
    <div style="text-align: center; color: #888888; font-size: 0.8em;">
        Stock Insight Dashboard | Built with Streamlit & yfinance | Powered by Claude, Gemini, Codex
    </div>
    """,
    unsafe_allow_html=True
)
