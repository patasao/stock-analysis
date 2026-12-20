import streamlit as st

from dashboard import tab_backtest_options, tab_backtest_stock

VIEWS = {
    "stock": "📈 Stock trades · swing Buy setup",
    "options": "⚡ Option trades · Day Trade Signal",
}


# A fragment: switching views, changing settings or running reruns only this tab.
@st.fragment
def render(symbol, ema_short, ema_long):
    st.subheader("Backtest")
    # Clicking the selected option clears it; keep a view selected instead.
    if st.session_state.get("bt_view") is None:
        st.session_state["bt_view"] = "stock"
    view = st.segmented_control("Backtest", list(VIEWS), format_func=VIEWS.get, key="bt_view",
                                label_visibility="collapsed", width="stretch") or "stock"
    if view == "stock":
        tab_backtest_stock.render(symbol, ema_short, ema_long)
    else:
        tab_backtest_options.render(symbol)
