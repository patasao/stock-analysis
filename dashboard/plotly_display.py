"""Show Plotly charts so they don't make the page jump on phones.

Streamlit redraws a Plotly chart each time the chart's layout changes:
a zoom, an axis reset, a legend toggle. On a phone those happen by accident.
A swipe that starts on a chart is read as a zoom box, and a double tap resets
the axes. On iPhone Safari the redraw makes the page jump back to the top.

So on phones and tablets the charts here can't zoom or toggle traces: every
axis is fixed, double tap does nothing, legend taps do nothing and the toolbar
is hidden. A tap still shows the values under the finger. Desktop charts keep
zoom, pan, legend toggles and the toolbar.
"""

import re

import streamlit as st

_MOBILE_UA = re.compile(r"Mobi|Android|iPhone|iPad|iPod|Silk|Kindle|Opera Mini", re.IGNORECASE)

# Plotly config for touch screens: no toolbar, no scroll or double-tap zoom.
TOUCH_CONFIG = {"displayModeBar": False, "scrollZoom": False, "doubleClick": False}


def is_touch_device():
    """True when the browser's User-Agent looks like a phone or tablet."""
    try:
        ua = st.context.headers.get("User-Agent", "") or ""
    except Exception:
        return False
    return bool(_MOBILE_UA.search(ua))


def make_touch_friendly(fig):
    """Fix every axis and turn off legend toggles, keeping hover."""
    fig.update_xaxes(fixedrange=True)
    fig.update_yaxes(fixedrange=True)
    fig.update_layout(legend=dict(itemclick=False, itemdoubleclick=False))
    return fig


def show_chart(fig, config=None, **kwargs):
    """st.plotly_chart, made touch friendly on phones and tablets."""
    config = dict(config or {})
    if is_touch_device():
        make_touch_friendly(fig)
        config.update(TOUCH_CONFIG)
    kwargs.setdefault("width", "stretch")
    st.plotly_chart(fig, config=config, **kwargs)
