import streamlit as st

from dashboard import tab_day_trade, tab_option_studio
from dashboard.components import keep_widget_state

VIEWS = {
    "day_trade": "⚡ Day Trade Signal",
    "studio": "🧮 Strategy Studio",
}


# A fragment: switching views reruns only this tab. Each view is its own
# fragment too, so its buttons rerun only that view.
@st.fragment
def render(symbol):
    keep_widget_state(("dt_", "os_", "opt_"))  # inputs of the view not shown this run
    # Clicking the selected option clears it; keep a view selected instead.
    if st.session_state.get("opt_view") is None:
        st.session_state["opt_view"] = "day_trade"
    view = st.segmented_control("Options", list(VIEWS), format_func=VIEWS.get, key="opt_view",
                                label_visibility="collapsed", width="stretch") or "day_trade"
    if view == "day_trade":
        tab_day_trade.render(symbol)
    else:
        tab_option_studio.render(symbol)
