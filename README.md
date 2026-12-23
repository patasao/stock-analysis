# Stock Insight Dashboard

A Streamlit dashboard for technical stock screening, setup scoring, market-regime and sector assessment, and watchlist comparison.

## Features

- Real-time OHLCV data through `yfinance`.
- Candlestick charts with EMA (20/50/100/200 by default, dropdown-selectable), Bollinger Bands, support/resistance, RSI, MACD, and ADX overlays.
- Wilder-style RSI, ATR, and ADX calculations.
- Shared rule engine for single-stock analysis, multi-stock comparison, tests, and historical checks.
- Setup scoring outputs Buy Candidate / Wait / Avoid from price structure, pullback/breakout/retest confirmation, volume, moving-average trend, momentum, and relative strength versus the broad market and own-sector proxy.
- Final trade action stays at Wait until event risk and catalyst review is completed; this data feed does not provide dependable event calendars.
- Exit review based on technical invalidation at support, EMA structure, MACD deterioration, and extension.
- Data-quality warnings for stale bars, missing OHLCV data, short history, and unreliable volume.
- Fundamentals and valuation snapshot: market cap, P/E, PEG, revenue growth, debt/equity, sector, and industry.
- US relative strength versus SPY and the stock's sector ETF; Thai relative strength versus SET stock-basket and own-sector proxies.
- US market-regime assessment using index trends, a breadth proxy, VIX, and 10-year Treasury yield. Thai market context uses SET stock-basket trend, constituent-basket breadth, and realized volatility proxies.
- Trade plan shows confirmed setup levels when rules trigger and a separately labeled conditional pullback watch plan when structure is constructive; it never substitutes the latest close for an entry, and Buy qualification still requires identifiable targets meeting the 1.5R/2R rules.
- Historical check of Buy setups showing 20D return, adverse move, stop-hit rate, and target-hit rates.
- Sector screening across all 11 US S&P 500 sectors and major SET groups.
- Color-coded technical setup and exit signals, adapting to the active light/dark theme.
- Day Bias: one bullish / bearish / neutral read for the whole session, so a 5-minute data delay doesn't matter. Seven checks vote: daily trend (20/50-day averages), last 2 weeks of highs and lows, daily RSI, the opening gap, price vs yesterday's high/low, price vs today's VWAP, and SPY. A net +3 favors CALLS, -3 favors PUTS, anything in between says skip. Before the open it plans the next session from the 4 daily checks. It explains the result in plain words, with the levels that would change it.
- Day Trade Options Signal: enter what you read off the 5-minute chart (price vs VWAP, highs/lows, RSI now and 30 min ago, SPY/QQQ, entry type, trend since the open) and it scores CALL / PUT / SKIP against a 4-of-5 trend + RSI checklist. An optional prefill reads Yahoo 5-minute bars, which may be delayed.
- Backtest, day trades as shares: the same Day Trade Signal replay, trading the stock instead of options. A CALL buys shares and a PUT sells short (or is skipped), exiting at a take-profit or stop-loss % of the stock price, a max hold or the close.
- Backtest, day trades as options: replays the Day Trade Signal on every 5-minute bar of about the last 60 trading days (Yahoo's limit for 5-minute data), buys an option the bar after each CALL / PUT, and sells at a take-profit %, stop-loss %, max hold time or the close. Option prices are estimated with Black-Scholes from the stock move, an IV you set and time to expiry, with a spread cost and fees; they are not real option quotes.
- Backtest, swing trades as shares: trades the Technicals tab's Buy setup (pullback, breakout, breakout retest) as shares on about 5 years of daily bars. Each Buy places a limit order at the planned entry for a window you pick; it fills at the entry (or the open on a gap down), is cancelled if the stock opens through the stop, and exits at the setup's stop, TP1, TP2 or half at each (with a break-even stop on the rest), a max hold, or the end of the data. Shows P/L in dollars, win rate, average R, drawdown, buy-and-hold for comparison, and every trade on the price chart.
- Option Studio: an option strategy builder and analyzer. Pick from 34 ready-made strategies (spreads, straddles, strangles, iron condors and butterflies, condors, ratios, calendars, diagonals, covered call, collar, the wheel and more) or edit and add your own legs. It charts P/L at expiry, today and on a what-if date with a shifted IV, marks breakevens and the ±1 standard deviation move, and shows max profit, max loss, chance of profit, reward:risk, position Greeks, a P/L table by price and date, and a side-by-side comparison with other strategies. Prices are Black-Scholes estimates, not live quotes.

## Layout

All configuration (ticker, period, interval, Short/Long EMA Span) lives in one control bar at the top of the page — there is no sidebar. EMA spans are dropdown selects with common periods (5–50 for Short, 20–200 for Long); a fixed EMA 50 always appears too, even if the Long EMA Span dropdown is set elsewhere. Below the config bar, six tabs cover the workflow:

- **📊 Overview** — price snapshot, entry/exit signal at a glance, price chart.
- **🔍 Technicals** — full indicator/fundamentals breakdown, 20-day drawdown and volatility, buy/sell score checklists, and an interactive multi-indicator chart (defaults to EMAs, RSI, and MACD).
- **📋 Multi-Stock Analysis** — side-by-side comparison table for a custom ticker list.
- **🌐 Market Regime Assessment** — major index trend, breadth proxy, volatility, rates, sector rotation, sector screening, and manual event-risk review.
- **🎯 Options** — two views, switched with the buttons at the top of the tab:
  - **⚡ Day Trade Signal** — tap **Get day bias** first to see whether today favors calls, puts or neither. Below it, the 5-minute input form times the entry and flags a signal that goes against the day bias. The 5-minute form is for short-dated options: fill in the chart readings, then tap **Score signal** to get CALL / PUT / SKIP from intraday trend and RSI. Optional Yahoo 5-minute prefill for the ticker in the top bar.
  - **🧮 Strategy Studio** — pick a strategy, set the stock price (or tap **Use last close** for the ticker in the top bar), IV and days to expiry, then edit the legs table. In **Try a scenario**, type a stock price (its % change from the last close shows below) and use the sliders for days from today and IV change, and open **Compare strategies** to overlay up to four others.
- **🧪 Backtest** — two views:
  - **📈 Shares** — pick a trade style:
    - **Swing** — shows today's trade plan (entry, stop, TP1/TP2, R/R, final action, and the reasons when there is no plan) and the quick backtest check of past Buys, then tap **Run swing backtest** to test the Technicals Buy setup as share trades on the ticker in the top bar over about 5 years of daily bars. The first run for a ticker checks the rules on every day; after that, changing only the trade settings is quick.
    - **Day trade** — tap **Run day-trade backtest** to test the Day Trade Signal with the stock itself: a CALL buys shares and a PUT sells short (or is skipped for longs only), with take profit and stop loss as a % of the stock price, a max hold, and no overnight holds.
  - **⚡ Options** — tap **Run backtest** to test the Day Trade Signal checklist on the ticker in the top bar over ~60 days: win rate, total P/L per contract, worst drawdown, how often the stock moved the signal's way, and every trade. Runs only when you tap the button, and results are cached for an hour.

Tabs load lazily: only the open tab runs and fetches data, and analysis results are cached for an hour, so switching tickers or tabs doesn't recompute every tab.

The default theme is light (`.streamlit/config.toml`); charts and score colors adapt automatically if you switch to Streamlit's dark theme from the settings menu.

## Local Setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

## Tests

```bash
.venv\Scripts\python.exe -m unittest test_analysis_core.py test_day_trade_core.py test_day_trade_backtest.py test_option_studio_core.py test_stock_backtest.py
```

## Project Structure

- `app.py` - Thin entrypoint: page config, top configuration bar, tab layout.
- `dashboard/trade_plan.py` - Today's trade plan and backtest check, shown on the Backtest tab.
- `analysis_core.py` - Pure indicator, scoring, risk, data-quality, and backtest logic (fully unit-tested, no Streamlit dependency).
- `test_analysis_core.py` - Unit tests for the reusable analysis engine.
- `day_trade_core.py` - Pure Day Trade Options Signal scoring and 5-minute bar reads (VWAP, RSI, structure), no Streamlit dependency.
- `test_day_trade_core.py` - Unit tests for the day-trade signal.
- `day_trade_backtest.py` - Replays the day-trade signal on historical 5-minute bars and estimates option P/L (Black-Scholes), no Streamlit dependency.
- `test_day_trade_backtest.py` - Unit tests for the backtest, including a bar-by-bar check that its chart reads match the Prefill reads.
- `stock_backtest.py` - Trades the Technicals Buy setup as shares on daily bars (limit entry, stop, TP1/TP2, time limit), no Streamlit dependency.
- `test_stock_backtest.py` - Unit tests for the stock backtest's fills and exits.
- `option_studio_core.py` - Option Studio math: Black-Scholes prices and Greeks, the 34 strategy templates, position P/L, breakevens, max profit/loss and chance of profit. No Streamlit dependency.
- `test_option_studio_core.py` - Unit tests for Option Studio.
- `requirements.txt` - Python dependencies.
- `.streamlit/config.toml` - Native theme configuration.
- `dashboard/` - Streamlit UI layer, split by responsibility:
  - `config_bar.py` - Renders the top configuration bar (symbol, period, interval, EMA span dropdowns).
  - `data.py` - All `yfinance`-backed fetchers (cached) plus `get_analysis()`, which composes `analysis_core` into a single result dict.
  - `charts.py` - Plotly figure builders (candlestick, multi-indicator, volatility scale). No Streamlit dependency, theme-aware via a `dark` flag.
  - `tab_options.py` - The Options tab: switches between the Day Trade Signal and the Strategy Studio.
  - `tab_backtest.py` - The Backtest tab: switches between the swing, day-share and day-option backtests (`tab_backtest_stock.py`, `tab_backtest_day_shares.py`, `tab_backtest_options.py`).
  - `tab_day_trade.py` - Day Trade Options Signal input form and result panel.
  - `tab_option_studio.py` - Option Studio: strategy picker, legs editor, scenario inputs, payoff and Greek charts, P/L table and strategy comparison.
  - `theme.py` - Detects the active Streamlit light/dark theme for chart styling.
  - `components.py` - Shared UI pieces: the color-coded score banner, condition checklist, and tone-to-color maps.
  - `help_text.py` - Tooltip copy shown throughout the app.
  - `tab_overview.py`, `tab_technicals.py`, `tab_multi_stock.py`, `tab_market_regime.py` - One `render()` per tab.

## Strategy Notes

The scoring model is rule-based. It should be treated as a decision-support tool, not a trading recommendation. The backtest summary is intentionally simple and should be expanded before using the strategy with real capital.

Important limitations:

- Yahoo Finance data can be delayed, incomplete, or unavailable. OHLC prices are requested without dividend/split adjustment so plan prices reflect quoted regular-session bars.
- The breadth figure is an index-level proxy, not the percentage of individual stocks above their moving averages.
- Thai sector trends use equally weighted baskets of selected liquid stocks because Yahoo Finance does not provide reliable historical sector-index series; basket returns are proxies rather than official SET sector-index returns.
- Economic, earnings, and geopolitical calendars are not supplied automatically; review event dates and risks manually. The final action remains Wait until this review and a catalyst note are entered.
- Technical signals should be validated against fundamentals, liquidity, events, and position-level risk.
- Backtest stop and target hit rates compare future highs/lows independently; they do not model execution order, costs, or slippage.

## Disclaimer

This project is for education and research only. It is not financial advice.
