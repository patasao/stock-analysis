import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import option_studio_core as osc
from dashboard.data import fetch_daily_bars
from dashboard.plotly_display import show_chart
from dashboard.theme import is_dark_theme

TYPE_LABEL = {"call": "Call", "put": "Put", "stock": "Stock"}
TYPE_KIND = {v: k for k, v in TYPE_LABEL.items()}
COLUMNS = ["Action", "Type", "Qty", "Strike", "Days to expiry", "IV %", "Entry price"]
PROFIT, LOSS = "#1FAD4A", "#E5484D"
COMPARE_COLORS = ["#3B82F6", "#F2A93B", "#A855F7", "#14B8A6"]
GREEK_INFO = {
    "delta": ("Delta", "Shares-equivalent: how many dollars the position gains when the stock rises \\$1."),
    "gamma": ("Gamma", "How much delta changes when the stock rises \\$1."),
    "theta": ("Theta", "Dollars the position gains (+) or loses (-) per day from time passing alone."),
    "vega": ("Vega", "Dollars the position gains when implied volatility rises 1 point."),
}


# ---------------------------------------------------------------- state

def _legs_to_df(legs):
    return pd.DataFrame([
        {
            "Action": "Buy" if leg["side"] > 0 else "Sell",
            "Type": TYPE_LABEL[leg["kind"]],
            "Qty": int(leg["qty"]),
            "Strike": None if leg["kind"] == "stock" else float(leg["strike"]),
            "Days to expiry": None if leg["kind"] == "stock" else int(leg["dte"]),
            "IV %": None if leg["kind"] == "stock" else round(leg["iv"] * 100, 1),
            "Entry price": float(leg["price"]),
        }
        for leg in legs
    ], columns=COLUMNS)


def _df_to_legs(df, spot, iv, dte, rate):
    """Edited table -> legs. Blank cells get sensible defaults so a half-typed row still works."""
    legs = []
    for _, row in df.iterrows():
        kind = TYPE_KIND.get(row.get("Type"))
        if kind is None:
            continue
        side = -1 if row.get("Action") == "Sell" else 1
        qty = _num(row.get("Qty"), 1)
        if qty <= 0:
            continue
        if kind == "stock":
            legs.append(osc.make_leg("stock", side, qty=qty, price=_num(row.get("Entry price"), spot), spot=spot))
            continue
        strike = _num(row.get("Strike"), osc.round_strike(spot, spot))
        days = int(_num(row.get("Days to expiry"), dte))
        leg_iv = _num(row.get("IV %"), iv * 100) / 100
        price = row.get("Entry price")
        price = None if price is None or pd.isna(price) else float(price)
        legs.append(osc.make_leg(kind, side, strike, max(days, 0), max(leg_iv, 0.01), qty, price, spot, rate))
    return legs


def _num(value, default):
    try:
        if value is None or pd.isna(value):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _last_close(symbol):
    if not symbol:
        return None
    bars = fetch_daily_bars(symbol)
    if bars is None or bars.empty:
        return None
    return round(float(bars["Close"].iloc[-1]), 2)


def _completed_close(symbol):
    """Close of the last finished session, so it isn't today's live price while the market is open."""
    if not symbol:
        return None
    tz, close_time = ("Asia/Bangkok", "16:40") if symbol.upper().endswith(".BK") else ("America/New_York", "16:00")
    return osc.last_completed_close(fetch_daily_bars(symbol), pd.Timestamp.now(tz=tz), close_time)


def _load_template():
    """Rebuild the legs table from the chosen template, spot, IV and days."""
    s = st.session_state
    legs = osc.build_template(s["os_template"], s["os_spot"], s["os_iv"] / 100, int(s["os_dte"]), s["os_rate"] / 100)
    s["os_base_df"] = _legs_to_df(legs)
    s["os_saved_df"] = s["os_base_df"]
    s["os_editor_version"] = s.get("os_editor_version", 0) + 1
    s["os_price"] = s["os_spot"]
    s["os_days"] = 0
    s["os_iv_shift"] = 0


def _use_last_close(symbol):
    price = _last_close(symbol)
    if price is None:
        st.session_state["os_status"] = f"No price came back for {symbol} from Yahoo. Type the price in instead."
        return
    st.session_state["os_spot"] = price
    st.session_state["os_symbol"] = symbol
    _load_template()


def _reprice():
    """Set every option's entry price to today's fair value at its own IV."""
    s = st.session_state
    df = s["os_saved_df"].copy()
    legs = _df_to_legs(df.assign(**{"Entry price": None}), s["os_spot"], s["os_iv"] / 100, int(s["os_dte"]),
                       s["os_rate"] / 100)
    s["os_base_df"] = _legs_to_df(legs)
    s["os_saved_df"] = s["os_base_df"]
    s["os_editor_version"] = s.get("os_editor_version", 0) + 1


def _init_state(symbol):
    s = st.session_state
    if "os_spot" not in s:
        s["os_spot"] = _last_close(symbol) or 100.0
        s["os_symbol"] = symbol
    s.setdefault("os_template", "Bull Call Spread")
    s.setdefault("os_iv", 30)
    s.setdefault("os_dte", 30)
    s.setdefault("os_rate", 4.0)
    s.setdefault("os_compare", [])
    s.setdefault("os_days", 0)
    s.setdefault("os_iv_shift", 0)
    if "os_base_df" not in s:
        _load_template()


# ---------------------------------------------------------------- render

@st.fragment
def render(symbol):
    _init_state(symbol)
    s = st.session_state

    st.subheader("Option Strategy Builder & Analyzer")
    st.caption(
        "Pick one of 34 strategies or build your own legs, then see the payoff at expiry, the P/L before expiry, "
        "breakevens, chance of profit and the Greeks. Try what-ifs on price, time and implied volatility. "
        "Option prices are **Black-Scholes estimates** from the IV you enter, not live quotes."
    )

    # ---- setup bar
    names = list(osc.TEMPLATES)
    a, b, c, d, e = st.columns([3, 1.3, 1, 1, 1.4], vertical_alignment="bottom")
    a.selectbox(
        "Strategy", names, key="os_template", on_change=_load_template,
        format_func=lambda n: f"{n}  ·  {osc.TEMPLATES[n]['outlook']}",
    )
    b.number_input("Stock price", min_value=0.01, step=1.0, format="%.2f", key="os_spot", on_change=_load_template)
    c.number_input("IV %", 1, 300, step=1, key="os_iv", on_change=_load_template,
                   help="Implied volatility for new legs. Use the IV your broker shows for this expiry.")
    d.number_input("Days to expiry", 1, 1000, step=1, key="os_dte", on_change=_load_template,
                   help="Calendars and diagonals put the long leg at twice this.")
    e.button(f"Use {symbol} last close" if symbol else "Use ticker price", on_click=_use_last_close,
             args=(symbol,), disabled=not symbol, width="stretch")
    if s.get("os_status"):
        st.warning(s.pop("os_status"))
    if symbol and s.get("os_symbol") and s["os_symbol"] != symbol:
        st.caption(f"Prices are for {s['os_symbol']}. Tap the button to switch to {symbol}.")

    tpl = osc.TEMPLATES[s["os_template"]]
    st.markdown(f"**{s['os_template']}** · {tpl['group']} · _{tpl['outlook']}_ — {tpl['text']}")

    # ---- legs editor
    editor_key = f"studio_editor_{s['os_editor_version']}"
    # The editor's own state is dropped when the tab is closed (lazy tabs), so
    # its first draw after a tab switch starts from the last edits instead.
    if editor_key not in s:
        s["os_base_df"] = s["os_saved_df"]
    with st.container(border=True):
        top_l, top_r = st.columns([4, 1], vertical_alignment="center")
        top_l.markdown("**Legs** — edit any cell, add rows at the bottom, or select a row and delete it. "
                       "Leave *Entry price* blank to use fair value.")
        top_r.button("Reset prices to fair value", on_click=_reprice, width="stretch",
                     help="Reprice every option at today's Black-Scholes value with its own IV.")
        edited = st.data_editor(
            s["os_base_df"], key=editor_key, num_rows="dynamic", hide_index=True, width="stretch",
            column_config={
                "Action": st.column_config.SelectboxColumn(options=["Buy", "Sell"], required=True, default="Buy"),
                "Type": st.column_config.SelectboxColumn(options=["Call", "Put", "Stock"], required=True,
                                                         default="Call",
                                                         help="Stock also stands in for a futures contract."),
                "Qty": st.column_config.NumberColumn(min_value=1, max_value=1000, step=1, default=1,
                                                    help="Contracts. 1 contract = 100 shares; Stock qty 1 = 100 shares."),
                "Strike": st.column_config.NumberColumn(min_value=0.01, format="%.2f"),
                "Days to expiry": st.column_config.NumberColumn(min_value=0, max_value=2000, step=1),
                "IV %": st.column_config.NumberColumn(min_value=1, max_value=500, format="%.1f"),
                "Entry price": st.column_config.NumberColumn(min_value=0.0, format="%.2f",
                                                            help="Price per share you paid or received."),
            },
        )
    s["os_saved_df"] = edited
    rate = s["os_rate"] / 100
    legs = _df_to_legs(edited, s["os_spot"], s["os_iv"] / 100, int(s["os_dte"]), rate)
    if not legs:
        st.info("Add at least one leg to analyze.")
        return

    spot = float(s["os_spot"])
    stats = osc.analyze(legs, spot, rate)
    _render_metrics(stats)

    # ---- scenario
    expiry = stats["expiry_days"]
    if "os_price" not in s:
        s["os_price"] = spot
    if s.get("os_days", 0) > expiry:
        s["os_days"] = expiry
    with st.container(border=True):
        st.markdown("**Try a scenario**")
        a, b, c = st.columns(3)
        # value=None makes a cleared box come back empty (= today's price) instead of jumping to the minimum.
        a.number_input("Stock price", min_value=0.01, value=None, step=1.0 if spot >= 20 else 0.1, format="%.2f",
                       key="os_price", placeholder=f"{spot:.2f}")
        sc_price = spot if s["os_price"] is None else float(s["os_price"])
        a.markdown(_change_text(sc_price, spot, s.get("os_symbol")))
        b.slider("Days from today", 0, int(expiry), key="os_days",
                 help=f"The first option expires in {expiry} days.")
        c.slider("IV change, points", -50, 100, key="os_iv_shift",
                 help="Add to every leg's IV, e.g. -10 for the IV drop after earnings.")
        sc_days, sc_iv = float(s["os_days"]), s["os_iv_shift"] / 100
        sc_pnl = float(osc.position_pnl(legs, [sc_price], sc_days, sc_iv, rate)[0])
        sc_greeks = {k: float(v[0]) for k, v in osc.position_greeks(legs, [sc_price], sc_days, sc_iv, rate).items()}
        m = st.columns(5)
        m[0].metric("Scenario P/L", _money(sc_pnl, sign=True),
                    f"{sc_pnl / abs(stats['net_premium']):+.0%} of premium"
                    if abs(stats["net_premium"]) > 1 and abs(sc_pnl) >= 1 else None)
        for col, key in zip(m[1:], GREEK_INFO):
            col.metric(GREEK_INFO[key][0], _greek_fmt(key, sc_greeks[key]), help=GREEK_INFO[key][1])

    # ---- charts
    grid = osc.price_grid(spot, 0.4 if expiry > 20 else 0.25, include=sc_price)
    _render_payoff(legs, grid, spot, stats, sc_price, sc_days, sc_iv, rate)

    left, right = st.columns([3, 2], gap="medium")
    with left:
        _render_greek_chart(legs, grid, spot, sc_days, sc_iv, rate)
    with right:
        _render_leg_table(legs, spot, sc_price, sc_days, sc_iv, rate)

    _render_pnl_table(legs, spot, expiry, sc_iv, rate)
    _render_compare(legs, spot, rate)
    _render_explainer()


def _change_text(price, spot, symbol):
    """Scenario price's % change from the ticker's last close, or from the price above if there is none."""
    close = _completed_close(symbol)
    base, label = (close, f"{symbol} last close") if close else (spot, "the stock price above")
    pct = round((price / base - 1) * 100, 2) + 0.0
    color = "green" if pct > 0 else ("red" if pct < 0 else "gray")
    return f":{color}[**{pct:+,.2f}%**] from {label} (\\${base:,.2f})"


def _render_metrics(stats):
    prem = stats["net_premium"]
    m = st.columns([1, 1, 1, 1.7, 1, 1])
    m[0].metric("Net debit" if prem >= 0 else "Net credit", _money(abs(prem)),
                help="What it costs to open (debit) or what you collect (credit), options only.")
    m[1].metric("Max profit", "Unlimited" if stats["max_profit"] is None else _money(stats["max_profit"], sign=True),
                help="At the first expiry.")
    m[2].metric("Max loss", "Unlimited" if stats["max_loss"] is None else _money(stats["max_loss"], sign=True),
                help="At the first expiry.")
    bes = stats["breakevens"]
    m[3].metric("Breakeven" if len(bes) <= 1 else "Breakevens",
                " / ".join(f"\\${b:,.2f}" for b in bes[:3]) if bes else "None")
    m[4].metric("Chance of profit", f"{stats['pop']:.0%}",
                help="Chance the stock ends where the trade makes money at the first expiry, if it moves "
                     "randomly with the legs' average IV. A model estimate, not a forecast.")
    mp, ml = stats["max_profit"], stats["max_loss"]
    if mp is None:
        rr = "Unlimited"
    elif ml is None or ml >= 0:
        rr = "—"
    else:
        rr = f"{mp / abs(ml):.2f} : 1"
    m[5].metric("Reward : risk", rr, help="Max profit divided by max loss.")


def _render_payoff(legs, grid, spot, stats, sc_price, sc_days, sc_iv, rate):
    dark = is_dark_theme()
    expiry = stats["expiry_days"]
    at_exp = osc.position_pnl(legs, grid, expiry, 0.0, rate)
    today = osc.position_pnl(legs, grid, 0, 0.0, rate)
    fig = go.Figure()

    # One-standard-deviation expected move by expiry.
    move = osc.expected_move(spot, stats["iv"], expiry)
    fig.add_vrect(x0=spot - move, x1=spot + move, fillcolor="#888", opacity=0.08, line_width=0,
                  annotation_text="±1 SD move", annotation_position="top left", annotation_font_size=11)

    for y, color, name in ((np.where(at_exp > 0, at_exp, 0), PROFIT, "Profit zone"),
                           (np.where(at_exp < 0, at_exp, 0), LOSS, "Loss zone")):
        fig.add_trace(go.Scatter(x=grid, y=y, fill="tozeroy", mode="none", name=name, hoverinfo="skip",
                                 fillcolor=_rgba(color, 0.10),
                                 fillpattern=dict(shape="/" if name == "Loss zone" else "", fgcolor=_rgba(color, 0.45),
                                                  size=8, solidity=0.15),
                                 showlegend=False))
    fig.add_trace(go.Scatter(x=grid, y=at_exp, name=f"At expiry ({expiry}d)", line=dict(width=3, color="#3B82F6"),
                             hovertemplate="%{y:$,.0f}"))
    fig.add_trace(go.Scatter(x=grid, y=today, name="Today", line=dict(width=2, dash="dot", color="#9CA3AF"),
                             hovertemplate="%{y:$,.0f}"))
    if sc_days > 0 or sc_iv != 0:
        sc = osc.position_pnl(legs, grid, sc_days, sc_iv, rate)
        fig.add_trace(go.Scatter(x=grid, y=sc, name=f"Scenario (day {sc_days:.0f}, IV {sc_iv * 100:+.0f})",
                                 line=dict(width=2, dash="dash", color="#F2A93B"), hovertemplate="%{y:$,.0f}"))
    bes = [b for b in stats["breakevens"] if grid[0] <= b <= grid[-1]]
    if bes:
        fig.add_trace(go.Scatter(x=bes, y=[0] * len(bes), mode="markers", name="Breakeven",
                                 marker=dict(size=11, symbol="circle-open", line=dict(width=2.5),
                                             color="#111" if not dark else "#EEE"),
                                 hovertemplate="Breakeven %{x:$,.2f}<extra></extra>"))
    fig.add_hline(y=0, line_color="#888", line_width=1)
    fig.add_vline(x=spot, line_dash="dot", line_color="#888",
                  annotation_text=f"Now ${spot:,.2f}", annotation_position="bottom right")
    if abs(sc_price - spot) > 1e-9:
        fig.add_vline(x=sc_price, line_dash="dash", line_color="#F2A93B",
                      annotation_text=f"Scenario ${sc_price:,.2f}", annotation_position="top right")
    fig.update_layout(
        title="Profit / loss by stock price", hovermode="x unified", height=460,
        xaxis_title="Stock price", yaxis_title="P/L ($)", xaxis_tickprefix="$", yaxis_tickprefix="$",
        xaxis_hoverformat="$,.2f",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=1, xanchor="right"),
        margin=dict(l=10, r=10, t=60, b=10), template="plotly_dark" if dark else "plotly_white",
    )
    show_chart(fig)


def _render_greek_chart(legs, grid, spot, sc_days, sc_iv, rate):
    choice = st.segmented_control("Greek by stock price", list(GREEK_INFO), default="delta",
                                  format_func=lambda k: GREEK_INFO[k][0], key="os_greek") or "delta"
    curve = osc.position_greeks(legs, grid, sc_days, sc_iv, rate)[choice]
    fig = go.Figure(go.Scatter(x=grid, y=curve, line=dict(width=2, color="#A855F7"),
                               hovertemplate="$%{x:,.2f}: %{y:,.2f}<extra></extra>"))
    fig.add_hline(y=0, line_color="#888", line_width=1)
    fig.add_vline(x=spot, line_dash="dot", line_color="#888")
    fig.update_layout(height=300, margin=dict(l=10, r=10, t=30, b=10), xaxis_tickprefix="$",
                      title=f"{GREEK_INFO[choice][0]} on day {sc_days:.0f}",
                      template="plotly_dark" if is_dark_theme() else "plotly_white")
    show_chart(fig)
    st.caption(GREEK_INFO[choice][1])


def _render_leg_table(legs, spot, sc_price, sc_days, sc_iv, rate):
    st.markdown("**Each leg at the scenario**")
    rows = []
    for leg in legs:
        scale = leg["side"] * leg["qty"] * osc.MULTIPLIER
        value = float(osc.leg_value(leg, [sc_price], sc_days, sc_iv, rate)[0])
        g = osc.position_greeks([leg], [sc_price], sc_days, sc_iv, rate)
        name = TYPE_LABEL[leg["kind"]] if leg["kind"] == "stock" else f"{leg['strike']:g} {TYPE_LABEL[leg['kind']]}"
        rows.append({
            "Leg": f"{'+' if leg['side'] > 0 else '-'}{leg['qty']:g} {name}",
            "Days": "" if leg["kind"] == "stock" else max(leg["dte"] - int(sc_days), 0),
            "Entry": f"${leg['price']:,.2f}", "Now": f"${value:,.2f}",
            "P/L": _money(scale * (value - leg["price"]), sign=True),
            "Delta": round(float(g["delta"][0]), 1), "Theta": round(float(g["theta"][0]), 2),
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _render_pnl_table(legs, spot, expiry, sc_iv, rate):
    with st.expander("P/L table by price and date", expanded=False):
        steps = sorted({0, round(expiry * 0.25), round(expiry * 0.5), round(expiry * 0.75), expiry})
        prices, table = osc.pnl_table(legs, spot, steps, iv_shift=sc_iv, rate=rate)
        df = pd.DataFrame(
            {("Today" if d == 0 else ("Expiry" if d == expiry else f"Day {d}")): v for d, v in table.items()},
            index=[f"${p:,.2f} ({p / spot - 1:+.0%})" for p in prices],
        )
        df.index.name = "Stock price"
        limit = max(float(np.abs(df.values).max()), 1.0)
        styled = df.style.format(lambda v: _money(v, sign=True)).map(
            lambda v: f"background-color: {_rgba(PROFIT if v > 0 else LOSS, 0.08 + 0.5 * min(abs(v) / limit, 1))}")
        st.dataframe(styled, width="stretch")
        st.caption("Rows are stock prices, columns are days from today, with the scenario's IV change applied.")


def _render_compare(legs, spot, rate):
    with st.expander("Compare strategies", expanded=bool(st.session_state.get("os_compare"))):
        s = st.session_state
        others = [n for n in osc.TEMPLATES if n != s["os_template"]]
        s["os_compare"] = [n for n in s.get("os_compare", []) if n in others]
        picks = st.multiselect("Compare your position with (same price, IV and days)", others, key="os_compare",
                               max_selections=4)
        grid = osc.price_grid(spot, 0.4 if s["os_dte"] > 20 else 0.25)
        expiry = osc.first_expiry(legs)
        fig = go.Figure(go.Scatter(x=grid, y=osc.position_pnl(legs, grid, expiry, 0, rate), name="Your position",
                                   line=dict(width=3, color="#3B82F6"), hovertemplate="%{y:$,.0f}"))
        rows = [_compare_row("Your position", legs, spot, rate)]
        for name, color in zip(picks, COMPARE_COLORS[1:] + COMPARE_COLORS[:1]):
            other = osc.build_template(name, spot, s["os_iv"] / 100, int(s["os_dte"]), rate)
            fig.add_trace(go.Scatter(x=grid, y=osc.position_pnl(other, grid, osc.first_expiry(other), 0, rate),
                                     name=name, line=dict(width=2, color=color), hovertemplate="%{y:$,.0f}"))
            rows.append(_compare_row(name, other, spot, rate))
        fig.add_hline(y=0, line_color="#888", line_width=1)
        fig.add_vline(x=spot, line_dash="dot", line_color="#888")
        fig.update_layout(title="P/L at each strategy's first expiry", hovermode="x unified", height=380,
                          xaxis_tickprefix="$", yaxis_tickprefix="$", xaxis_hoverformat="$,.2f",
                          margin=dict(l=10, r=10, t=50, b=10),
                          legend=dict(orientation="h", yanchor="bottom", y=1.02, x=1, xanchor="right"),
                          template="plotly_dark" if is_dark_theme() else "plotly_white")
        show_chart(fig)
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _compare_row(name, legs, spot, rate):
    a = osc.analyze(legs, spot, rate)
    return {
        "Strategy": name,
        "Debit / credit": ("Debit " if a["net_premium"] >= 0 else "Credit ") + _money(abs(a["net_premium"])),
        "Max profit": "Unlimited" if a["max_profit"] is None else _money(a["max_profit"], sign=True),
        "Max loss": "Unlimited" if a["max_loss"] is None else _money(a["max_loss"], sign=True),
        "Breakevens": " / ".join(f"${b:,.2f}" for b in a["breakevens"]) or "None",
        "Chance of profit": f"{a['pop']:.0%}",
        "Delta": round(a["greeks"]["delta"], 1),
        "Theta / day": _money(a["greeks"]["theta"], sign=True),
    }


def _render_explainer():
    with st.expander("How the numbers are worked out, and their limits"):
        st.number_input("Interest rate %", 0.0, 20.0, step=0.25, key="os_rate", on_change=_load_template,
                        help="Risk-free rate used in pricing. Changing it reloads the strategy.")
        st.markdown(
            "- **Option prices** come from the Black-Scholes formula (European style, no dividends) using the "
            "stock price, strike, days left, the leg's IV and the interest rate above. Real quotes differ, especially "
            "far from the money, near earnings, or for American options that can be exercised early. Type your "
            "broker's fill into *Entry price* to use real costs.\n"
            "- **At expiry** means the first option's expiry. For calendars and diagonals, the later option is "
            "valued with the time it still has left, so its line is curved.\n"
            "- **Chance of profit** assumes the stock moves randomly with the legs' average IV. It ignores trends, "
            "news and skew, so treat it as a rough guide.\n"
            "- **Greeks** are for the whole position in dollars: delta in share-equivalents, theta in $ per day, "
            "vega in $ per IV point.\n"
            "- **Stock** legs are 100 shares per qty and also stand in for a futures contract, with no margin or "
            "carrying cost.\n"
            "- Fees, bid-ask spread and assignment risk are not included."
        )


# ---------------------------------------------------------------- formatting

def _money(x, sign=False):
    if sign:
        return f"+${x:,.0f}" if x > 0.5 else (f"-${abs(x):,.0f}" if x < -0.5 else "$0")
    return f"-${abs(x):,.0f}" if x < 0 else f"${x:,.0f}"


def _greek_fmt(key, value):
    if key == "delta":
        return f"{value:+,.1f}"
    if key == "gamma":
        return f"{value:+,.2f}"
    return _money(value, sign=True)


def _rgba(hex_color, alpha):
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"
