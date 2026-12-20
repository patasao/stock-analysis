import streamlit as st

from dashboard import tab_backtest_day_shares, tab_backtest_options, tab_backtest_stock, trade_plan
from dashboard.components import init_widget_state, keep_widget_state

VIEWS = {
    "shares": "📈 Shares",
    "options": "⚡ Options",
}
STYLES = {
    "swing": "Swing: hold for days to weeks",
    "day": "Day trade: sold the same day",
}


# A fragment: switching views, changing settings or running reruns only this tab.
@st.fragment
def render(symbol, period, interval, ema_short, ema_long):
    keep_widget_state(("bt_",))  # settings of the views not shown this run
    st.subheader("Backtest")
    # Clicking the selected option clears it; keep a view selected instead.
    if st.session_state.get("bt_view") not in VIEWS:
        st.session_state["bt_view"] = "shares"
    view = st.segmented_control("Backtest", list(VIEWS), format_func=VIEWS.get, key="bt_view",
                                label_visibility="collapsed", width="stretch") or "shares"
    if view == "options":
        tab_backtest_options.render(symbol)
        return

    init_widget_state({"bt_shares_style": "swing"})
    style = st.radio(
        "Trade style", list(STYLES), format_func=STYLES.get, key="bt_shares_style", horizontal=True,
        help="Swing tests the Buy setup from the Technicals tab on 5 years of daily bars. "
             "Day trade tests the Day Trade Signal from the Options tab on 60 days of 5-minute bars, "
             "buying on CALL and shorting on PUT, and never holds overnight.",
    )
    if style == "swing":
        with st.container(border=True):
            trade_plan.render(symbol, period, interval, ema_short, ema_long)
        st.markdown("#### Full swing backtest")
        tab_backtest_stock.render(symbol, ema_short, ema_long)
    else:
        tab_backtest_day_shares.render(symbol)
