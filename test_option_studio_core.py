import math
import unittest

import numpy as np
import pandas as pd

import option_studio_core as osc


class BlackScholesTests(unittest.TestCase):
    def test_put_call_parity(self):
        s, k, t, iv, r = 100.0, 105.0, 0.25, 0.3, 0.04
        call = float(osc.bs_price(s, k, t, iv, r, "call"))
        put = float(osc.bs_price(s, k, t, iv, r, "put"))
        self.assertAlmostEqual(call - put, s - k * math.exp(-r * t), places=6)

    def test_known_value(self):
        # Hull's textbook example: S=42, K=40, r=10%, sigma=20%, T=0.5 -> call 4.76, put 0.81
        self.assertAlmostEqual(float(osc.bs_price(42, 40, 0.5, 0.2, 0.1, "call")), 4.76, places=2)
        self.assertAlmostEqual(float(osc.bs_price(42, 40, 0.5, 0.2, 0.1, "put")), 0.81, places=2)

    def test_expired_is_intrinsic(self):
        self.assertEqual(float(osc.bs_price(110, 100, 0, 0.3, 0.04, "call")), 10.0)
        self.assertEqual(float(osc.bs_price(110, 100, 0, 0.3, 0.04, "put")), 0.0)

    def test_greeks_match_finite_differences(self):
        s, k, t, iv, r = 100.0, 100.0, 30 / 365, 0.3, 0.04
        g = osc.bs_greeks(s, k, t, iv, r, "call")
        h = 0.01
        price = lambda s_=s, t_=t, iv_=iv: float(osc.bs_price(s_, k, t_, iv_, r, "call"))
        self.assertAlmostEqual(float(g["delta"]), (price(s + h) - price(s - h)) / (2 * h), places=4)
        self.assertAlmostEqual(float(g["gamma"]), (price(s + h) - 2 * price() + price(s - h)) / h ** 2, places=3)
        self.assertAlmostEqual(float(g["vega"]), (price(iv_=iv + 0.0001) - price(iv_=iv - 0.0001)) / 0.02, places=4)
        one_day = 1 / 365
        self.assertAlmostEqual(float(g["theta"]), price(t_=t - one_day) - price(), places=3)


class PositionTests(unittest.TestCase):
    def test_long_call_at_expiry(self):
        leg = osc.make_leg("call", 1, 100, 30, 0.3, price=2.5)
        pnl = osc.position_pnl([leg], [90, 100, 110], days_passed=30)
        np.testing.assert_allclose(pnl, [-250, -250, 750])

    def test_bull_call_spread_numbers(self):
        legs = [osc.make_leg("call", 1, 100, 30, 0.3, price=4.0), osc.make_leg("call", -1, 110, 30, 0.3, price=1.0)]
        a = osc.analyze(legs, 100)
        self.assertAlmostEqual(a["net_premium"], 300)
        self.assertAlmostEqual(a["max_profit"], 700, places=6)
        self.assertAlmostEqual(a["max_loss"], -300, places=6)
        self.assertEqual(len(a["breakevens"]), 1)
        self.assertAlmostEqual(a["breakevens"][0], 103.0, places=2)

    def test_unlimited_sides(self):
        long_call = osc.analyze(osc.build_template("Long Call", 100), 100)
        self.assertIsNone(long_call["max_profit"])
        self.assertIsNotNone(long_call["max_loss"])
        short_straddle = osc.analyze(osc.build_template("Short Straddle", 100), 100)
        self.assertIsNone(short_straddle["max_loss"])

    def test_iron_condor_two_breakevens_and_credit(self):
        a = osc.analyze(osc.build_template("Iron Condor", 100), 100)
        self.assertLess(a["net_premium"], 0)
        self.assertEqual(len(a["breakevens"]), 2)
        self.assertAlmostEqual(a["max_profit"], -a["net_premium"], places=6)
        self.assertGreater(a["pop"], 0.5)

    def test_pnl_today_is_zero_at_fair_entry(self):
        for name in osc.TEMPLATES:
            legs = osc.build_template(name, 100)
            pnl = osc.position_pnl(legs, [100.0], 0)
            self.assertLess(abs(pnl[0]), 5 * len(legs), name)  # only rounding of entry prices to cents

    def test_every_template_builds(self):
        self.assertEqual(len(osc.TEMPLATES), 34)
        for name in osc.TEMPLATES:
            legs = osc.build_template(name, 250, 0.4, 45)
            self.assertTrue(legs, name)
            a = osc.analyze(legs, 250)
            self.assertTrue(0 <= a["pop"] <= 1, name)

    def test_calendar_uses_two_expiries(self):
        legs = osc.build_template("Call Calendar Spread", 100, dte=30)
        self.assertEqual(sorted(leg["dte"] for leg in legs), [30, 60])
        self.assertEqual(osc.first_expiry(legs), 30)
        a = osc.analyze(legs, 100)
        self.assertGreater(a["max_profit"], 0)
        self.assertGreaterEqual(a["max_loss"], -a["net_premium"] - 1e-6)

    def test_stock_delta(self):
        g = osc.position_greeks([osc.make_leg("stock", 1, spot=50, price=50)], [50])
        self.assertEqual(float(g["delta"][0]), 100)

    def test_probability_of_profit_long_stock_about_half(self):
        legs = [osc.make_leg("stock", 1, spot=100, price=100), osc.make_leg("call", 1, 1000, 30, 0.3, price=0.0)]
        a = osc.analyze(legs, 100, rate=0.0)
        self.assertAlmostEqual(a["pop"], 0.5, delta=0.03)

    def test_strike_rounding(self):
        self.assertEqual(osc.round_strike(103.4, 100), 102.5)
        self.assertEqual(osc.round_strike(12.3, 12), 12.5)

    def test_price_grid_stretches_to_include_a_far_price(self):
        self.assertAlmostEqual(osc.price_grid(100, 0.4, include=120)[-1], 140)
        for price in (0.01, 5, 300, 50000):
            grid = osc.price_grid(100, 0.4, include=price)
            self.assertTrue(grid[0] <= price <= grid[-1])
            self.assertLessEqual(len(grid), 4010)

    def test_last_completed_close_skips_a_session_in_progress(self):
        bars = pd.DataFrame({"Close": [100.0, 110.0]}, index=pd.to_datetime(["2026-12-21", "2026-12-22"]))
        tz = "America/New_York"
        self.assertEqual(osc.last_completed_close(bars, pd.Timestamp("2026-12-22 11:00", tz=tz)), 100.0)
        self.assertEqual(osc.last_completed_close(bars, pd.Timestamp("2026-12-22 16:05", tz=tz)), 110.0)
        self.assertEqual(osc.last_completed_close(bars, pd.Timestamp("2026-12-23 09:00", tz=tz)), 110.0)
        self.assertIsNone(osc.last_completed_close(None, pd.Timestamp("2026-12-23", tz=tz)))
        self.assertIsNone(osc.last_completed_close(bars.iloc[1:], pd.Timestamp("2026-12-22 11:00", tz=tz)))


if __name__ == "__main__":
    unittest.main()
