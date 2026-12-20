import math
import unittest

import numpy as np
import pandas as pd

from day_trade_backtest import (
    bs_delta,
    bs_price,
    read_all_bars,
    run_backtest,
    simulate_share_trades,
    simulate_trades,
    summarize,
    verdict,
    years_left,
)
from day_trade_core import read_intraday


def random_days(days=3, seed=1, drift=0.0, start=100.0):
    """Regular-session 5-minute bars (78 a day) as a random walk."""
    rng = np.random.default_rng(seed)
    frames = []
    price = start
    for d in pd.bdate_range("2026-12-01", periods=days):
        index = pd.date_range(f"{d.date()} 09:30", periods=78, freq="5min", tz="America/New_York")
        steps = rng.normal(drift, 0.002, size=78)
        close = price * np.exp(np.cumsum(steps))
        open_ = np.concatenate([[price], close[:-1]])
        spread = np.abs(rng.normal(0, 0.001, size=78)) * close
        frames.append(pd.DataFrame({
            "Open": open_,
            "High": np.maximum(open_, close) + spread,
            "Low": np.minimum(open_, close) - spread,
            "Close": close,
            "Volume": rng.integers(1000, 5000, size=78).astype(float),
        }, index=index))
        price = close[-1]
    return pd.concat(frames)


class ReadAllBarsTests(unittest.TestCase):
    def test_matches_read_intraday_bar_by_bar(self):
        df = random_days(days=3, seed=7)
        reads = read_all_bars(df)
        # Check every bar of the last day plus a few of the first.
        for pos in list(range(0, 10)) + list(range(156, 234)):
            expected = read_intraday(df.iloc[: pos + 1])
            if expected is None:
                continue
            got = reads.iloc[pos]
            for field in ["price", "vwap", "open_price", "price_30m"]:
                self.assertAlmostEqual(got[field], expected[field], places=6, msg=f"{field} at bar {pos}")
            for field in ["hold", "structure", "push"]:
                self.assertEqual(got[field], expected[field], msg=f"{field} at bar {pos}")
            for field in ["rsi_now", "rsi_30m"]:
                if expected[field] is None:
                    self.assertTrue(pd.isna(got[field]))
                else:
                    self.assertAlmostEqual(got[field], expected[field], places=6)
            self.assertEqual(got["bars_today"], expected["bars_today"])


class OptionModelTests(unittest.TestCase):
    def test_put_call_parity(self):
        s, k, t, iv, r = 100, 101, 5 / 365, 0.4, 0.04
        lhs = bs_price(s, k, t, iv, r, "CALL") - bs_price(s, k, t, iv, r, "PUT")
        self.assertAlmostEqual(lhs, s - k * math.exp(-r * t), places=8)

    def test_atm_delta_near_half(self):
        self.assertAlmostEqual(bs_delta(100, 100, 2 / 365, 0.4, 0.0, "CALL"), 0.5, delta=0.02)
        self.assertAlmostEqual(bs_delta(100, 100, 2 / 365, 0.4, 0.0, "PUT"), -0.5, delta=0.02)

    def test_years_left_same_day(self):
        stamp = pd.Timestamp("2026-12-14 15:00", tz="America/New_York")
        self.assertAlmostEqual(years_left(stamp, 0) * 365 * 24 * 60, 60)
        self.assertAlmostEqual(years_left(stamp, 2) * 365 * 24 * 60, 60 + 2 * 1440)


def forced_signals(df, side_at):
    """A signals frame that is SKIP everywhere except the given bar positions."""
    reads = read_all_bars(df)
    reads["side"] = "SKIP"
    reads["call_score"] = 0
    reads["put_score"] = 0
    for pos, side in side_at.items():
        reads.iloc[pos, reads.columns.get_loc("side")] = side
    return reads


def trending_day(step):
    index = pd.date_range("2026-12-14 09:30", periods=78, freq="5min", tz="America/New_York")
    close = 100 + step * np.arange(1, 79)
    open_ = close - step
    return pd.DataFrame({
        "Open": open_, "High": np.maximum(open_, close) + 0.01, "Low": np.minimum(open_, close) - 0.01,
        "Close": close, "Volume": 1000.0,
    }, index=index)


class SimulateTradesTests(unittest.TestCase):
    def test_call_in_an_uptrend_hits_take_profit(self):
        df = trending_day(0.1)
        trades = simulate_trades(df, forced_signals(df, {10: "CALL"}), days_to_expiry=0, iv=0.3)
        self.assertEqual(len(trades), 1)
        trade = trades[0]
        self.assertEqual(trade["exit_reason"], "TP")
        self.assertEqual(trade["entry_time"], "10:25")  # next bar after the 10:20 signal
        self.assertGreater(trade["pnl"], 0)

    def test_put_in_an_uptrend_hits_stop(self):
        df = trending_day(0.1)
        trades = simulate_trades(df, forced_signals(df, {10: "PUT"}), days_to_expiry=0, iv=0.3)
        self.assertEqual(trades[0]["exit_reason"], "SL")
        self.assertLess(trades[0]["pnl"], 0)

    def test_flat_day_exits_on_time_with_small_loss(self):
        df = trending_day(0.0)
        trades = simulate_trades(df, forced_signals(df, {10: "CALL"}), max_hold_bars=6, days_to_expiry=3)
        self.assertEqual(trades[0]["exit_reason"], "Time")
        self.assertEqual(trades[0]["bars_held"], 6)
        self.assertLess(trades[0]["pnl"], 0)  # time decay + slippage + fees

    def test_no_entries_in_first_30_min_or_last_30_min(self):
        df = trending_day(0.0)
        trades = simulate_trades(df, forced_signals(df, {3: "CALL", 73: "CALL"}))
        self.assertEqual(trades, [])

    def test_one_trade_at_a_time(self):
        df = trending_day(0.0)
        trades = simulate_trades(df, forced_signals(df, {10: "CALL", 11: "CALL", 12: "CALL"}), max_hold_bars=6)
        self.assertEqual(len(trades), 1)

    def test_max_trades_per_day(self):
        df = trending_day(0.0)
        signals = forced_signals(df, {10: "CALL", 20: "CALL", 30: "CALL"})
        self.assertEqual(len(simulate_trades(df, signals, max_hold_bars=2, max_trades_per_day=2)), 2)

    def test_summary(self):
        trades = [
            {"date": 1, "side": "CALL", "pnl": 50.0, "return_pct": 0.5, "stock_move_pct": 0.01, "premium_in": 1.0, "exit_reason": "TP"},
            {"date": 1, "side": "PUT", "pnl": -30.0, "return_pct": -0.3, "stock_move_pct": -0.01, "premium_in": 1.0, "exit_reason": "SL"},
            {"date": 2, "side": "CALL", "pnl": -30.0, "return_pct": -0.3, "stock_move_pct": 0.001, "premium_in": 1.0, "exit_reason": "SL"},
        ]
        s = summarize(trades)
        self.assertEqual(s["trades"], 3)
        self.assertAlmostEqual(s["win_rate"], 1 / 3)
        self.assertAlmostEqual(s["total_pnl"], -10)
        self.assertAlmostEqual(s["profit_factor"], 50 / 60)
        self.assertAlmostEqual(s["max_drawdown"], -60)
        self.assertAlmostEqual(s["stock_right_rate"], 2 / 3)
        self.assertEqual(s["by_side"]["CALL"]["trades"], 2)


class VerdictTests(unittest.TestCase):
    def test_verdicts(self):
        self.assertEqual(verdict({})[0], "No trades")
        base = {"trades": 40, "win_rate": 0.5}
        self.assertEqual(verdict({**base, "profit_factor": 1.5})[2], "bullish_strong")
        self.assertEqual(verdict({**base, "profit_factor": 1.1})[2], "moderate")
        self.assertEqual(verdict({**base, "profit_factor": 0.7})[2], "bearish")
        self.assertIn("small sample", verdict({**base, "trades": 10, "profit_factor": 0.7})[1])


class RunBacktestTests(unittest.TestCase):
    def test_runs_end_to_end(self):
        df = random_days(days=5, seed=3, drift=0.0004)
        spy = random_days(days=5, seed=4, drift=0.0003, start=600)
        out = run_backtest(df, spy=spy, qqq=spy)
        self.assertEqual(len(out["signals"]), len(df))
        self.assertTrue(set(out["signals"]["side"]).issubset({"CALL", "PUT", "SKIP"}))
        for trade in out["trades"]:
            self.assertIn(trade["exit_reason"], {"TP", "SL", "Time", "End of day"})

    def test_empty_input(self):
        self.assertEqual(run_backtest(None)["trades"], [])


class SimulateShareTradesTests(unittest.TestCase):
    NO_COSTS = dict(slippage=0.0, fee_per_trade=0.0, capital_per_trade=10_000)

    def test_call_buys_shares_and_hits_take_profit(self):
        df = trending_day(0.1)
        t = simulate_share_trades(df, forced_signals(df, {10: "CALL"}), take_profit=0.01, **self.NO_COSTS)[0]
        self.assertEqual(t["side"], "LONG")
        self.assertEqual(t["entry_time"], "10:25")
        self.assertEqual(t["exit_reason"], "TP")
        entry = float(df["Open"].iat[11])
        self.assertAlmostEqual(t["exit"], round(entry * 1.01, 2), places=2)
        self.assertAlmostEqual(t["pnl"], t["shares"] * entry * 0.01, delta=1)

    def test_put_sells_short_and_profits_in_a_downtrend(self):
        df = trending_day(-0.1)
        t = simulate_share_trades(df, forced_signals(df, {10: "PUT"}), take_profit=0.01, **self.NO_COSTS)[0]
        self.assertEqual(t["side"], "SHORT")
        self.assertEqual(t["exit_reason"], "TP")
        self.assertGreater(t["pnl"], 0)
        self.assertGreater(t["return_pct"], 0)

    def test_short_in_an_uptrend_hits_stop(self):
        df = trending_day(0.1)
        t = simulate_share_trades(df, forced_signals(df, {10: "PUT"}), stop_loss=0.005, **self.NO_COSTS)[0]
        self.assertEqual(t["exit_reason"], "SL")
        self.assertLess(t["pnl"], 0)

    def test_longs_only_skips_puts(self):
        df = trending_day(-0.1)
        self.assertEqual(simulate_share_trades(df, forced_signals(df, {10: "PUT"}), puts_as="skip"), [])

    def test_flat_day_exits_on_time_and_costs_cut_pnl(self):
        df = trending_day(0.0)
        sig = forced_signals(df, {10: "CALL"})
        free = simulate_share_trades(df, sig, max_hold_bars=6, **self.NO_COSTS)[0]
        self.assertEqual(free["exit_reason"], "Time")
        self.assertEqual(free["bars_held"], 6)
        self.assertAlmostEqual(free["pnl"], 0.0, delta=0.01)
        paid = simulate_share_trades(df, sig, max_hold_bars=6, slippage=0.001, fee_per_trade=1.0)[0]
        self.assertLess(paid["pnl"], -1.9)

    def test_entry_rules_match_option_backtest(self):
        df = trending_day(0.0)
        self.assertEqual(simulate_share_trades(df, forced_signals(df, {3: "CALL", 73: "CALL"})), [])
        signals = forced_signals(df, {10: "CALL", 20: "CALL", 30: "CALL"})
        self.assertEqual(len(simulate_share_trades(df, signals, max_hold_bars=2, max_trades_per_day=2)), 2)

    def test_summary_and_run_backtest_with_shares(self):
        df = random_days(days=4, seed=3)
        out = run_backtest(df, instrument="shares")
        if out["trades"]:
            self.assertIn("avg_cost", out["summary"])
            self.assertTrue(set(out["summary"]["by_side"]) <= {"LONG", "SHORT"})


if __name__ == "__main__":
    unittest.main()
