"""Today's trade plan for the Technicals Buy setup, and its quick backtest check.

Shown on the Backtest tab (Shares, Swing), next to the full swing backtest.
"""
import pandas as pd
import streamlit as st

from analysis_core import explain_missing_plan, is_finite
from dashboard.data import SET_SECTOR_PROXY_STOCKS, get_analysis, get_fundamental_snapshot
from dashboard.help_text import TECH_HELP


def _final_trade_action(technical_action, is_thai):
    if technical_action != "Buy":
        return technical_action, "The technical setup does not currently qualify as Buy."
    expected_market = "Thailand" if is_thai else "US"
    if st.session_state.get("regime_market", "US") != expected_market:
        return "Wait", f"Select {expected_market} in Market Regime Assessment so the market/sector review matches this ticker."

    required = {
        "rate_assessment": "Not reviewed",
        "economic_events": "Not reviewed",
        "earnings_window": "Not reviewed",
        "macro_risk": "Not reviewed",
        "rotation_catalyst": "Not reviewed",
    }
    if is_thai:
        required["thai_flows"] = "Not reviewed"
    missing = [key for key, default in required.items() if st.session_state.get(key, default) == default]
    if not st.session_state.get("company_catalyst", "").strip():
        missing.append("company catalyst review")
    if missing:
        return "Wait", "Complete the Market Regime Assessment and record the company catalyst before finalizing the trade."
    if st.session_state.get("macro_risk") == "High":
        return "No Trade", "Macro/geopolitical risk is marked High."
    if st.session_state.get("economic_events") == "High uncertainty" or st.session_state.get("earnings_window") == "High uncertainty":
        return "Wait", "Event timing or risk is uncertain; reassess before entry."
    if st.session_state.get("economic_events") == "Event within 7 days" or st.session_state.get("earnings_window") == "Earnings within 7 days":
        return "Wait", "A major event is within 7 days; reassess after the event or reduce event exposure."
    return "Buy", "Technical, relative-strength, sector, and manual event/catalyst reviews are complete."


def render(symbol, period, interval, ema_short, ema_long):
    if not symbol:
        return
    analysis = get_analysis(symbol, period, interval, ema_short, ema_long)
    if not analysis:
        st.error(f"Ticker '{symbol}' not found or data unavailable.")
        return
    currency = "฿" if symbol.upper().endswith(".BK") else "$"
    is_thai = symbol.upper().endswith(".BK")
    fund = get_fundamental_snapshot(symbol)

    st.markdown("#### Trade plan for today")
    setup = analysis.get("setup_type", "No confirmed setup")
    st.caption(f"Setup: {setup} · Technical levels use the selected {interval} regular-session bars. Entry reference is the setup level/zone, not automatically the latest close. Verify catalyst and event risk in Market Regime Assessment before acting.")
    final_action, final_reason = _final_trade_action(analysis["entry_level"], is_thai)
    p1, p2, p3, p4, p5 = st.columns(5)
    confirmed_entry = is_finite(analysis.get("suggested_entry"))
    conditional_plan = not confirmed_entry and is_finite(analysis.get("watch_entry"))
    display_entry_value = analysis.get("suggested_entry") if confirmed_entry else analysis.get("watch_entry") if conditional_plan else None
    display_stop_value = analysis.get("stop_loss") if confirmed_entry else analysis.get("watch_stop") if conditional_plan else None
    display_tp1_value = analysis.get("tp1") if confirmed_entry else analysis.get("watch_tp1") if conditional_plan else None
    display_tp2_value = analysis.get("tp2") if confirmed_entry else analysis.get("watch_tp2") if conditional_plan else None
    display_rr1 = analysis.get("rr_tp1") if confirmed_entry else analysis.get("watch_rr_tp1") if conditional_plan else None
    display_rr2 = analysis.get("rr_tp2") if confirmed_entry else analysis.get("watch_rr_tp2") if conditional_plan else None
    entry_display = f"{currency}{display_entry_value:,.2f}" if is_finite(display_entry_value) else "N/A"
    stop_display = f"{currency}{display_stop_value:,.2f}" if is_finite(display_stop_value) else "N/A"
    rr1_display = f"{display_rr1:.2f}R" if is_finite(display_rr1) and is_finite(display_tp1_value) else "N/A"
    rr2_display = f"{display_rr2:.2f}R" if is_finite(display_rr2) and is_finite(display_tp2_value) else "N/A"
    rr_display = f"{rr1_display} / {rr2_display}" if rr1_display != "N/A" or rr2_display != "N/A" else "N/A"
    entry_label = "Setup Entry Reference" if confirmed_entry else "Conditional Entry Watch" if conditional_plan else "Setup Entry Reference"
    stop_label = "Technical Stop" if confirmed_entry else "Stop if Triggered" if conditional_plan else "Technical Stop"
    tp1_display = f"{currency}{display_tp1_value:,.2f}" if is_finite(display_tp1_value) else "N/A"
    tp2_display = f"{currency}{display_tp2_value:,.2f}" if is_finite(display_tp2_value) else "N/A"
    p1.metric(entry_label, entry_display, help="Pullback/retest: support or moving-average zone. Breakout: prior resistance after confirmation. Conditional watch levels require the stated price and volume confirmation before entry.")
    p2.metric(stop_label, stop_display, help=TECH_HELP["Stop"])
    p3.metric("TP1" + (" if triggered" if conditional_plan else ""), tp1_display, help="First overhead resistance or other identifiable technical target. If R/R is below 1.5R, the setup is not qualified.")
    p4.metric("TP2" + (" if triggered" if conditional_plan else ""), tp2_display, help="Next major overhead resistance, higher-timeframe level, or a labeled measured-move target. If unavailable or below 2R, the setup is not qualified.")
    p5.metric("R/R (TP1 / TP2)", rr_display, help=TECH_HELP["Reward/Risk"])
    st.write(f"**Technical action: {analysis['entry_level']} · Final action: {final_action}.** {final_reason}")
    if confirmed_entry:
        st.caption("Trade management: if the technical stop trades, exit and do not widen it. After TP1, consider tightening the stop toward breakeven based on price action; TP2 is the next technical target.")
    elif conditional_plan:
        st.caption(f"Conditional watch plan only — not a confirmed entry. {analysis.get('watch_condition', '')} The current action remains Wait until the setup confirms and the TP1/TP2 reward-to-risk rules are met.")
    else:
        st.caption("No confirmed setup or nearby constructive support zone. Prices stay N/A until a pullback, breakout, or retest meets its confirmation rules; the latest close is never used as an entry.")
        st.markdown("**Why there's no plan today**\n" + "\n".join(f"- {r}" for r in explain_missing_plan(analysis)))
    if is_thai:
        ticker = symbol.upper().removesuffix(".BK")
        proxy_sector = next((name for name, names in SET_SECTOR_PROXY_STOCKS.items() if ticker in names), None)
        if proxy_sector:
            sector_name = proxy_sector
        elif "Error" not in fund:
            sector_name = f"{fund.get('Industry') or fund.get('Sector') or 'Not available'} (verify SET group)"
        else:
            sector_name = "Not available; verify SET group"
    else:
        sector_name = fund.get("Sector", "N/A") if "Error" not in fund else "N/A"
    company = fund.get("Name") if "Error" not in fund else None
    catalyst_note = st.session_state.get("company_catalyst", "").strip() or "Not reviewed"
    risk_note = "Price reaching the technical stop invalidates the setup; verify liquidity, overhead resistance, and event risk."
    plan = pd.DataFrame([
        ("Stock", f"{symbol} / {company}" if company else symbol),
        ("Sector", sector_name),
        ("Setup", f"{setup} / {analysis.get('watch_setup_type')} (conditional)" if conditional_plan else setup),
        ("Entry", entry_display + (" (conditional; wait for confirmation)" if conditional_plan else "")),
        ("Stop Loss", stop_display),
        ("TP1", tp1_display),
        ("TP2", tp2_display + (" (measured move)" if analysis.get("tp2_measured_move") else "")),
        ("R/R", rr_display),
        ("Catalyst", catalyst_note),
        ("Risk", risk_note),
        ("Action", final_action),
    ], columns=["Item", "Plan"])
    st.dataframe(plan, width="stretch", hide_index=True)

    st.markdown("#### Backtest check: what happened 5 and 20 days after past Buys")
    _render_backtest_check(analysis)


def _render_backtest_check(analysis):
    bt = analysis.get("backtest", {})
    if bt.get("entry_count", 0) == 0:
        st.info(bt.get("message", "No backtest entries available."))
        return
    st.caption("Backtest includes technical setup, stop/target, volume, and historical broad-market/sector relative-strength checks. Company catalysts and event risk are reviewed manually and cannot be backtested from this data feed.")
    b1, b2, b3, b4 = st.columns(4)
    b1.metric("Backtest Entries", bt["entry_count"], help=TECH_HELP["Backtest Entries"])
    b2.metric("20D Win Rate", f"{bt['win_rate_20d']:.1f}%", help=TECH_HELP["20D Win Rate"])
    b3.metric("Avg 20D Return", f"{bt['avg_return_20d']:+.2f}%", help=TECH_HELP["Avg 20D Return"])
    b4.metric("Worst 20D Adverse", f"{bt['worst_adverse_20d']:.2f}%", help=TECH_HELP["Worst 20D Adverse"])
    b5, b6, b7 = st.columns(3)
    b5.metric("20D Stop Hit Rate", f"{bt['stop_hit_rate_20d']:.1f}%")
    b6.metric("20D TP1 Hit Rate", f"{bt['tp1_hit_rate_20d']:.1f}%")
    b7.metric("20D TP2 Hit Rate", f"{bt['tp2_hit_rate_20d']:.1f}%")
    with st.expander("Backtest by setup type"):
        st.dataframe(bt["by_level"], width="stretch", hide_index=True)

