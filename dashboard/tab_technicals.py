import streamlit as st

from analysis_core import format_compact_number, format_percent, is_finite
from dashboard.charts import build_multi_indicator_chart, build_volatility_scale_figure
from dashboard.components import ENTRY_LEVEL_TONE, EXIT_LEVEL_TONE, condition_checkbox, quality_warnings, score_banner
from dashboard.data import get_analysis, get_fundamental_snapshot, get_market_regime, get_relative_strength, get_thai_market_context
from dashboard.help_text import TECH_HELP
from dashboard.plotly_display import show_chart
from dashboard.theme import is_dark_theme


def render(symbol, period, interval, ema_short, ema_long):
    if not symbol:
        return

    analysis = get_analysis(symbol, period, interval, ema_short, ema_long)
    if not analysis:
        st.error(f"Ticker '{symbol}' not found or data unavailable.")
        return

    data = analysis['df']
    currency = "฿" if symbol.upper().endswith(".BK") else "$"

    with st.container(border=True):
        st.subheader("Advanced Technical Indicators")

        t_col1, t_col2, t_col3, t_col4 = st.columns(4)
        rsi_status = "Overbought ⚠️" if analysis['rsi_val'] > 70 else "Oversold ⚠️" if analysis['rsi_val'] < 30 else "Neutral"
        atr_pct = (analysis['atr_val'] / analysis['curr_price'] * 100) if analysis['curr_price'] else 0.0
        t_col1.metric("RSI (14)", f"{analysis['rsi_val']:.2f}", rsi_status, help=TECH_HELP["RSI (14)"])
        t_col2.metric("Trend (EMA)", analysis['trend'], analysis['trend_detail'], help=TECH_HELP["Trend (EMA)"])
        t_col3.metric("Sentiment", analysis['sentiment'], analysis['sentiment_detail'], help=TECH_HELP["Sentiment"])
        t_col4.metric("ATR (14)", f"{currency}{analysis['atr_val']:,.2f}", f"{atr_pct:.1f}% of price", help=TECH_HELP["ATR (14)"])

        # Keyed by span so an adjustable Short/Long EMA that lands on 50, 100, or
        # 200 naturally dedupes against the fixed EMA card instead of showing
        # two identical cards.
        ema_by_span = {}
        ema_by_span[ema_short] = (f"EMA {ema_short}", analysis['ema_short_val'], TECH_HELP["EMA 20"])
        ema_by_span[ema_long] = (f"EMA {ema_long}", analysis['ema_long_val'], TECH_HELP["EMA 50"])
        ema_by_span.setdefault(50, ("EMA 50", analysis['ema_50_val'], TECH_HELP["EMA 50"]))
        ema_by_span.setdefault(100, ("EMA 100", analysis['ema_100_val'], TECH_HELP["EMA 100"]))
        ema_by_span.setdefault(200, ("EMA 200", analysis['ema_200_val'], TECH_HELP["EMA 200"]))

        ema_cols = st.columns(len(ema_by_span))
        for col, span in zip(ema_cols, sorted(ema_by_span)):
            label, value, help_text = ema_by_span[span]
            col.metric(label, f"{currency}{value:,.2f}", help=help_text)

        quality_warnings(analysis.get('quality_warnings', []))

    with st.container(border=True):
        st.subheader("Fundamentals, Relative Strength, and Market Regime")
        fund = get_fundamental_snapshot(symbol)
        rel_strength = get_relative_strength(symbol)
        is_thai = symbol.upper().endswith(".BK")
        regime = get_thai_market_context() if is_thai else get_market_regime()

        if "Error" in fund:
            st.warning(f"Fundamental data unavailable: {fund['Error']}")
        else:
            f1, f2, f3, f4, f5 = st.columns(5)
            f1.metric("Market Cap", format_compact_number(fund.get("Market Cap"), currency=currency), help=TECH_HELP["Market Cap"])
            f2.metric("Forward P/E", f"{fund.get('Forward P/E'):.2f}" if is_finite(fund.get("Forward P/E")) else "N/A", help=TECH_HELP["Forward P/E"])
            f3.metric("PEG", f"{fund.get('PEG'):.2f}" if is_finite(fund.get("PEG")) else "N/A", help=TECH_HELP["PEG"])
            f4.metric("Revenue Growth", format_percent(fund.get("Revenue Growth")), help=TECH_HELP["Revenue Growth"])
            f5.metric("Debt/Equity", f"{fund.get('Debt/Equity'):.1f}" if is_finite(fund.get("Debt/Equity")) else "N/A", help=TECH_HELP["Debt/Equity"])
            st.caption(f"Sector: {fund.get('Sector', 'N/A')} | Industry: {fund.get('Industry', 'N/A')}")

        r_cols = st.columns(4)
        if "Error" in rel_strength:
            r_cols[0].warning(f"Relative strength unavailable: {rel_strength['Error']}")
        else:
            keys = (["20D vs SET sector proxy", "50D vs SET sector proxy", "20D vs own sector basket", "50D vs own sector basket"]
                    if symbol.upper().endswith(".BK") else
                    ["20D vs SPY", "50D vs SPY", "100D vs SPY", "50D vs sector ETF"])
            for col, key in zip(r_cols, keys):
                value = rel_strength.get(key)
                col.metric(key, f"{value:+.1f}%" if is_finite(value) else "N/A", help=TECH_HELP["Relative Strength"])

        m_cols = st.columns(4)
        if "Error" in regime:
            m_cols[0].warning(f"Market regime unavailable: {regime['Error']}")
        elif is_thai:
            m_cols[0].metric("SET proxy regime", regime.get("Regime", "N/A"))
            m_cols[1].metric("SET proxy 20D", f"{regime['SET sector basket proxy 20D']:+.1f}%" if is_finite(regime.get("SET sector basket proxy 20D")) else "N/A")
            m_cols[2].metric("Breadth proxy", f"{regime['Breadth proxy (% above 50D)']:.1f}%" if is_finite(regime.get("Breadth proxy (% above 50D)")) else "N/A")
            m_cols[3].metric("Realized volatility", f"{regime['Realized volatility (annualized)']:.1f}%" if is_finite(regime.get("Realized volatility (annualized)")) else "N/A")
        else:
            m_cols[0].metric("Regime", regime.get("Regime", "N/A"), help=TECH_HELP["Regime"])
            m_cols[1].metric("SPY vs EMA200", f"{regime.get('SPY vs EMA200', 0.0):+.1f}%", help=TECH_HELP["SPY vs EMA200"])
            m_cols[2].metric("QQQ vs EMA200", f"{regime.get('QQQ vs EMA200', 0.0):+.1f}%", help=TECH_HELP["QQQ vs EMA200"])
            m_cols[3].metric("VIX", f"{regime.get('VIX'):.2f}" if is_finite(regime.get("VIX")) else "N/A", help=TECH_HELP["VIX"])

    with st.container(border=True):
        st.subheader("20-Day Drawdown and Volatility")
        st.caption("The trade plan and its backtest check are on the Backtest tab, under Shares → Swing.")
        d_col1, d_col2 = st.columns(2)
        d_col1.metric("20D Drawdown", f"{analysis['dd_20d']:.2f}%", help=TECH_HELP["20D Drawdown"])
        d_col2.metric("20D Drawup", f"{analysis['du_20d']:.2f}%", help=TECH_HELP["20D Drawup"])

        st.write("")
        st.markdown("#### 📊 Intraday Volatility Spectrum (20-Day)")
        vol_fig = build_volatility_scale_figure(
            analysis['lowest_dd'],
            analysis['avg_dd'],
            analysis['avg_du'],
            analysis['highest_du'],
            dark=is_dark_theme(),
        )
        if vol_fig is None:
            st.warning("Volatility scale data unavailable.")
        else:
            show_chart(vol_fig, config={"displayModeBar": False})

    with st.container(border=True):
        buy_col, sell_col = st.columns(2)

        with buy_col:
            st.subheader("🎯 Buying Score (Entry Rules)")

            with st.expander("ℹ️ How the Scoring System Works"):
                st.markdown("""
                **The Goal:** Rank setups using price structure, support, relative strength inputs, volume confirmation, trend and momentum. Market regime and sector strength add context; event risk must be reviewed separately. This score is not a prediction.
                """)

            score_banner(
                "Buy Candidate" if analysis['entry_level'] == "Buy" else analysis['entry_level'],
                analysis['pos_size'],
                ENTRY_LEVEL_TONE.get(analysis['entry_level'], "neutral"),
            )

            st.write("")
            st.write(f"**Setup checks:** {analysis['core_score']}/5 · **Trend/momentum/relative-strength checks:** {analysis['supp_score']}/9")
            if analysis['risk_fail_rsi']: st.error("Risk: RSI extended (>75); wait for a better entry.")
            if analysis['risk_fail_ema20']: st.error("Risk: Price extended more than 10% above short EMA; avoid chasing.")
            if analysis['wide_candle']: st.error("Risk: Today's high-low range exceeds 2 ATR; wait for a tighter setup and efficient stop.")

            with st.expander("🔍 View Checklist Details"):
                c_col1, c_col2 = st.columns(2)
                with c_col1:
                    st.write("**Core Conditions**")
                    condition_checkbox("Improving price structure", analysis['c1'], analysis['trend_detail'], "Trend (EMA)")
                    condition_checkbox("Holding meaningful support", analysis['c2'], f"support {currency}{analysis['sup_val']:,.2f}", "Support")
                    condition_checkbox("Momentum improving", analysis['c3'], f"RSI {analysis['rsi_val']:.1f}", "RSI (14)")
                    condition_checkbox("Volume appropriate for setup", analysis['c4'], f"{analysis['vol_ratio']:.2f}x average", "Volume Setup")
                    condition_checkbox("Trend confirmation", analysis['c5'], f"EMA{ema_short}/${ema_long}", "Trend (EMA)")

                with c_col2:
                    st.write("**Supporting Conditions**")
                    condition_checkbox(f"Above EMA{ema_long}", analysis['s1'], f"price > EMA{ema_long}", "Trend (EMA)")
                    condition_checkbox("Above EMA100", analysis['s2'], "price > EMA100", "Trend (EMA)")
                    condition_checkbox("Meaningful trend (ADX)", analysis['s3'], f"{analysis['adx_val']:.1f}", "ADX > 20")
                    condition_checkbox("Above Bollinger middle", analysis['s4'], "trend support", "Above BB Middle")
                    condition_checkbox("Healthy RSI range", analysis['s5'], f"{analysis['rsi_val']:.1f}", "RSI (14)")
                    condition_checkbox("Volume confirms setup", analysis['s6'], f"{analysis['vol_ratio']:.2f}x", "Volume Setup")
                    condition_checkbox("Above EMA200", analysis['s7'], "long-term trend", "Trend (EMA)")
                    condition_checkbox("Outperforming broad market", analysis['s8'], f"50D RS {analysis['rs_market_50']:+.2f}pp" if is_finite(analysis['rs_market_50']) else "RS unavailable", "Relative Strength")
                    condition_checkbox("Outperforming own sector", analysis['s9'], f"50D RS {analysis['rs_sector_50']:+.2f}pp" if is_finite(analysis['rs_sector_50']) else "sector RS unavailable", "Relative Strength")

        with sell_col:
            st.subheader("🚩 Selling Score (Exit Rules)")

            with st.expander("ℹ️ How the Exit Strategy Works"):
                st.markdown("""
                **The Goal:** To protect capital and lock in gains using a systematic approach.
                """)

            score_banner(
                analysis['exit_level'],
                analysis['exit_action'],
                EXIT_LEVEL_TONE.get(analysis['exit_level'], "neutral"),
            )

            st.write("")
            st.write(f"**Exit / review conditions:** {analysis['exit_score']}/5")
            condition_checkbox("Price below EMA20 and EMA50", analysis['ex1'], "trend deterioration", "Trend (EMA)")
            condition_checkbox("MACD bearish", analysis['ex2'], "momentum weakening", "MACD > Signal")
            condition_checkbox("RSI excessively extended", analysis['ex3'], ">75", "RSI (14)")
            condition_checkbox("Price at upper Bollinger Band", analysis['ex4'], "extension", "Above BB Middle")
            stop_value = f"stop {currency}{analysis['stop_loss']:,.2f}" if is_finite(analysis.get("stop_loss")) else "no active setup stop"
            condition_checkbox("Technical stop traded", analysis['ex5'], stop_value, "Stop")

    with st.container(border=True):
        st.subheader("📊 Interactive Multi-Indicator Analysis")

        selected_indicators = st.multiselect(
            "Select indicators to overlay or view:",
            options=["EMAs (20, 50, 100, 200)", "Bollinger Bands", "Support/Resistance", "RSI", "MACD", "ADX", "ATR"],
            default=["EMAs (20, 50, 100, 200)", "RSI", "MACD"],
            help="Choose which overlays and oscillator panels to show in the combined technical chart."
        )

        fig_multi = build_multi_indicator_chart(data, selected_indicators, ema_short=ema_short, ema_long=ema_long, dark=is_dark_theme(), currency="THB" if is_thai else "USD")
        show_chart(fig_multi)
