import unittest

import numpy as np
import pandas as pd

from day_bias_core import bias_fit, day_bias
from test_day_trade_core import make_5m

NY = "America/New_York"


def make_daily(closes, end="2026-12-14"):
    index = pd.bdate_range(end=end, periods=len(closes))
    close = pd.Series(closes, index=index, dtype=float)
    open_ = close.shift(1).fillna(close.iloc[0])
    return pd.DataFrame({
        "Open": open_,
        "High": np.maximum(open_, close) + 0.5,
        "Low": np.minimum(open_, close) - 0.5,
        "Close": close,
        "Volume": 1e6,
    })


UP = [100 + i * 0.5 for i in range(80)]
DOWN = [200 - i * 0.5 for i in range(80)]
LIVE_NOW = pd.Timestamp("2026-12-15 11:00", tz=NY)
CLOSED_NOW = pd.Timestamp("2026-12-15 20:00", tz=NY)


class DayBiasTests(unittest.TestCase):
    def test_uptrend_gap_up_is_bullish(self):
        daily = make_daily(UP)  # last close 139.5, high 140
        today = make_5m([141 + i * 0.1 for i in range(24)], day="2026-12-15", start_open=141)
        result = day_bias(daily, today, make_daily(UP), make_5m([141 + i * 0.1 for i in range(24)], day="2026-12-15"), now=LIVE_NOW)
        self.assertTrue(result["live"])
        self.assertEqual(result["bias"], "BULLISH")
        self.assertTrue(result["strong"])
        self.assertEqual(result["score"], 7)
        self.assertEqual(len(result["checks"]), 7)
        self.assertIn("CALLS", result["headline"])
        self.assertAlmostEqual(result["levels"]["prev_close"], 139.5)
        self.assertGreater(result["gap"], 0)

    def test_downtrend_gap_down_is_bearish(self):
        daily = make_daily(DOWN)  # last close 160.5, low 160
        today = make_5m([158 - i * 0.1 for i in range(24)], day="2026-12-15", start_open=158)
        result = day_bias(daily, today, make_daily(DOWN), today, now=LIVE_NOW)
        self.assertEqual(result["bias"], "BEARISH")
        self.assertEqual(result["score"], -7)
        self.assertIn("PUTS", result["headline"])

    def test_mixed_is_neutral(self):
        flat = [100 + (1 if i % 2 else -1) for i in range(80)]
        daily = make_daily(flat)
        today = make_5m([100 + (0.2 if i % 2 else -0.2) for i in range(24)], day="2026-12-15", start_open=100)
        result = day_bias(daily, today, None, None, now=LIVE_NOW)
        self.assertEqual(result["bias"], "NEUTRAL")
        self.assertIn("skip", result["headline"])

    def test_closed_market_plans_next_session_from_daily(self):
        daily = make_daily(UP)
        today = make_5m([140 + i * 0.02 for i in range(78)], day="2026-12-15")  # full session
        result = day_bias(daily, today, make_daily(UP), None, now=CLOSED_NOW)
        self.assertFalse(result["live"])
        self.assertEqual(len(result["checks"]), 4)  # trend, swings, RSI, market
        self.assertEqual(result["need"], 2)
        self.assertEqual(result["bias"], "BULLISH")
        # The finished 5-minute session became yesterday's levels.
        self.assertAlmostEqual(result["levels"]["prev_close"], today["Close"].iloc[-1])
        self.assertIn("market is closed", result["cautions"][0])

    def test_today_daily_bar_is_replaced_by_5m_session(self):
        daily = make_daily(UP + [999], end="2026-12-15")  # bad partial daily bar for today
        today = make_5m([141 + i * 0.1 for i in range(24)], day="2026-12-15", start_open=141)
        result = day_bias(daily, today, None, None, now=LIVE_NOW)
        self.assertAlmostEqual(result["price"], today["Close"].iloc[-1])
        self.assertAlmostEqual(result["open_price"], 141)

    def test_needs_history(self):
        self.assertIsNone(day_bias(make_daily(UP[:10]), None, now=LIVE_NOW))
        self.assertIsNone(day_bias(None))

    def test_bias_fit(self):
        bull = {"bias": "BULLISH"}
        self.assertEqual(bias_fit(bull, "CALL"), "agrees")
        self.assertEqual(bias_fit(bull, "PUT"), "against")
        self.assertEqual(bias_fit({"bias": "NEUTRAL"}, "PUT"), "neutral")
        self.assertIsNone(bias_fit(bull, "SKIP"))
        self.assertIsNone(bias_fit(None, "CALL"))


if __name__ == "__main__":
    unittest.main()
