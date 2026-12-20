import streamlit as st

from dashboard.help_text import TECH_HELP

# Background/text color pair per tone. Chosen so text stays legible on its
# own background instead of the old hardcoded black-on-everything approach.
TONE_COLORS = {
    "bullish_strong": ("#1FAD4A", "#FFFFFF"),
    "bullish": ("#3DD16F", "#0B1F13"),
    "moderate": ("#F2A93B", "#1F1300"),
    "weak": ("#F2D93B", "#1F1A00"),
    "bearish": ("#E5484D", "#FFFFFF"),
    "neutral": ("#5B6270", "#FFFFFF"),
}

# Single source of truth for entry_level / exit_level -> tone, replacing the
# three separate ad-hoc color schemes that used to live in app.py.
ENTRY_LEVEL_TONE = {
    "Buy": "bullish_strong",
    "Buy Candidate": "bullish_strong",
    "Wait": "moderate",
    "Avoid": "bearish",
}

EXIT_LEVEL_TONE = {
    "Hold": "neutral",
    "CAUTION": "moderate",
    "SELL / REDUCE": "bearish",
}

# st.badge only accepts a fixed palette (blue/green/orange/red/violet/gray/primary),
# so tones map down to the closest native badge color for the small tab1 teaser.
TONE_BADGE_COLOR = {
    "bullish_strong": "green",
    "bullish": "green",
    "moderate": "orange",
    "weak": "orange",
    "bearish": "red",
    "neutral": "gray",
}


def score_banner(headline, subtext, tone):
    """Render a headline-style colored banner (buy/sell score, growth-scanner card)."""
    bg, fg = TONE_COLORS.get(tone, TONE_COLORS["neutral"])
    st.markdown(
        f"""
        <div style="background-color: {bg}; padding: 16px; border-radius: 10px; text-align: center; color: {fg};">
            <h2 style="margin: 0;">{headline}</h2>
            <p style="margin: 0; font-weight: bold;">{subtext}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def condition_checkbox(label, passed, value_text, help_key, key=None):
    st.checkbox(
        f"{label} ({value_text})",
        value=bool(passed),
        disabled=True,
        help=TECH_HELP[help_key],
        key=key,
    )


def quality_warnings(warnings):
    for warning in warnings:
        st.warning(warning)


def init_widget_state(defaults):
    """Give keyed widgets their starting values through Session State.

    Pass a widget its starting value this way, never as value=/index= read
    from settings that change on submit: a changed value= makes Streamlit
    treat it as a new widget, which drops what the user typed on the next
    submit (the second run would silently reuse the first run's numbers).
    """
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def keep_widget_state(prefixes):
    """Re-save Session State keys that start with any of prefixes.

    Streamlit drops a widget's value on any run that doesn't draw it. app.py
    does this for whole tabs; a fragment that switches between views must do
    it too, because a fragment rerun skips app.py.
    """
    for key in list(st.session_state.keys()):
        if str(key).startswith(prefixes):
            st.session_state[key] = st.session_state[key]
