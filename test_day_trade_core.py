import unittest

import pandas as pd

from day_trade_core import market_read, read_intraday, score_day_trade_signal

CALL_SETUP = dict(
    price=412.4, vwap=410.85, hold="above", structure="hhhl", push="no",
    rsi_now=58, rsi_30m=51, spy_vwap="above", market="up", entry="retest",
    open_price=409.1, price_30m=410.9,
)
PUT_SETUP = dict(
    price=400, vwap=405, hold="below", structure="lhll", push="no",
    rsi_now=40, rsi_30m=48, spy_vwap="below", market="down", entry="retest",
    open_price=410, price_30m=402,
)


def make_5m(closes, day="2026-12-14", start_open=None):
    index = pd.date_range(f"{day} 09:30", periods=len(closes), freq="5min", tz="America/New_York")
    close = pd.Series(closes, index=index, dtype=float)
    open_ = close.shift(1).fillna(start_open if start_open is not None else close.iloc[0])
    return pd.DataFrame({
        "Open": open_,
        "High": pd.concat([open_, close], axis=1).max(axis=1) + 0.1,
        "Low": pd.concat([open_, close], axis=1).min(axis=1) - 0.1,
        "Close": close,
        "Volume": 1000.0,
    })


class DayTradeSignalTests(unittest.TestCase):
    def test_call_setup_scores_call(self):
        result = score_day_trade_signal(**CALL_SETUP)
        self.assertEqual(result["side"], "CALL")
        self.assertEqual(result["call_score"], 5)
        self.assertIn("RSI turned up from about 50: the best call pattern.", result["notes"])

    def test_put_setup_scores_put(self):
        result = score_day_trade_signal(**PUT_SETUP)
        self.assertEqual(result["side"], "PUT")
        self.assertEqual(result["put_score"], 5)

    def test_three_of_five_is_skip(self):
        result = score_day_trade_signal(**{**CALL_SETUP, "structure": "mixed", "entry": "chase"})
        self.assertEqual(result["side"], "SKIP")
        self.assertEqual(result["call_score"], 3)

    def test_chop_around_vwap_skips(self):
        result = score_day_trade_signal(**{**CALL_SETUP, "hold": "cross", "rsi_now": 52, "rsi_30m": 49})
        self.assertEqual(result["side"], "SKIP")
        self.assertTrue(result["skip_reasons"])

    def test_overbought_while_pushing_skips(self):
        result = score_day_trade_signal(**{**CALL_SETUP, "rsi_now": 74, "rsi_30m": 62, "push": "hi"})
        self.assertEqual(result["side"], "SKIP")
        self.assertIn("lower high", result["skip_reasons"][0])

    def test_oversold_while_pushing_skips(self):
        result = score_day_trade_signal(**{**PUT_SETUP, "rsi_now": 26, "rsi_30m": 38, "push": "lo"})
        self.assertEqual(result["side"], "SKIP")

    def test_last_30_minutes_wins_over_trend_since_open(self):
        # Down since the open but up over the last 30 min: a put is blocked.
        blocked = score_day_trade_signal(**{**PUT_SETUP, "open_price": 410, "price_30m": 398})
        self.assertEqual(blocked["side"], "SKIP")
        self.assertEqual(blocked["put_score"], 5)
        # Down since the open but up over the last 30 min still allows the call.
        allowed = score_day_trade_signal(**{**CALL_SETUP, "open_price": 415})
        self.assertEqual(allowed["side"], "CALL")

    def test_news_is_context_only(self):
        result = score_day_trade_signal(**CALL_SETUP, news_pos=20, news_neg=45)
        self.assertEqual(result["side"], "CALL")
        self.assertEqual(result["news"]["label"], "Negative")
        self.assertEqual(result["news"]["fit"], "goes against the signal")
        neutral = score_day_trade_signal(**CALL_SETUP, news_pos=30, news_neg=25)
        self.assertEqual(neutral["news"]["label"], "Neutral")

    def test_missing_inputs_skip(self):
        result = score_day_trade_signal()
        self.assertEqual(result["side"], "SKIP")
        self.assertEqual(result["call_score"], 0)

    def test_read_intraday_uptrend(self):
        prior = make_5m([100 + (i % 5) * 0.1 for i in range(78)], day="2026-12-11")
        today = make_5m([101 + i * 0.2 + (0.15 if i % 2 else 0) for i in range(20)])
        read = read_intraday(pd.concat([prior, today]))
        self.assertEqual(read["bars_today"], 20)
        self.assertEqual(read["hold"], "above")
        self.assertEqual(read["structure"], "hhhl")
        self.assertGreater(read["price"], read["vwap"])
        self.assertAlmostEqual(read["open_price"], 101.0)
        self.assertAlmostEqual(read["price_30m"], today["Close"].iloc[-7])
        self.assertTrue(0 <= read["rsi_now"] <= 100)
        self.assertIsNotNone(read["rsi_30m"])

    def test_read_intraday_downtrend_and_market(self):
        today = make_5m([200 - i * 0.3 for i in range(30)])
        read = read_intraday(today)
        self.assertEqual(read["hold"], "below")
        self.assertEqual(read["structure"], "lhll")
        self.assertEqual(read["push"], "lo")
        self.assertEqual(market_read(read, read), {"spy_vwap": "below", "market": "down"})

    def test_read_intraday_needs_bars(self):
        self.assertIsNone(read_intraday(None))
        self.assertIsNone(read_intraday(make_5m([100])))


if __name__ == "__main__":
    unittest.main()
