import math
import unittest

import pandas as pd

from analysis_core import calculate_indicators
from stock_backtest import (
    run_stock_backtest,
    scan_buy_signals,
    simulate_stock_trades,
    summarize,
    verdict,
)


def bars(rows):
    """rows: list of (open, high, low, close) tuples, one per business day."""
    index = pd.bdate_range("2026-01-05", periods=len(rows))
    df = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=index, dtype=float)
    df["Volume"] = 1_000_000.0
    return df


def signal(df, idx=0, entry=100.0, stop=95.0, tp1=110.0, tp2=120.0, setup="Pullback"):
    return {"idx": idx, "date": df.index[idx], "setup": setup, "entry": entry, "stop": stop,
            "tp1": tp1, "tp2": tp2, "score": 11}


NO_COSTS = dict(slippage=0.0, fee_per_trade=0.0, capital_per_trade=10_000)


class SimulateStockTradesTests(unittest.TestCase):
    def test_fills_at_limit_and_exits_at_tp1(self):
        df = bars([(103, 104, 102, 103), (102, 103, 99, 101), (101, 111, 100, 109), (109, 112, 108, 110)])
        trades = simulate_stock_trades(df, [signal(df)], target="tp1", **NO_COSTS)
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual(t["entry"], 100.0)
        self.assertEqual(t["shares"], 100)
        self.assertEqual(t["exit_reason"], "TP1")
        self.assertEqual(t["exit"], 110.0)
        self.assertAlmostEqual(t["pnl"], 1000.0)
        self.assertAlmostEqual(t["r_multiple"], 2.0)

    def test_gap_below_entry_fills_at_open(self):
        df = bars([(103, 104, 102, 103), (98, 99, 97, 98), (98, 99, 97, 98)])
        t = simulate_stock_trades(df, [signal(df)], max_hold_days=2, **NO_COSTS)[0]
        self.assertEqual(t["entry"], 98.0)
        self.assertEqual(t["exit_reason"], "Time limit")

    def test_open_through_stop_cancels_order(self):
        df = bars([(103, 104, 102, 103), (94, 96, 93, 95), (95, 101, 94, 100)])
        self.assertEqual(simulate_stock_trades(df, [signal(df)], **NO_COSTS), [])

    def test_order_expires_when_price_never_returns(self):
        df = bars([(103, 104, 102, 103)] + [(105, 106, 104, 105)] * 6)
        self.assertEqual(simulate_stock_trades(df, [signal(df)], entry_window_days=5, **NO_COSTS), [])

    def test_stop_checked_before_target_on_same_day(self):
        df = bars([(103, 104, 102, 103), (101, 102, 99, 101), (101, 111, 94, 100)])
        t = simulate_stock_trades(df, [signal(df)], **NO_COSTS)[0]
        self.assertEqual(t["exit_reason"], "Stop")
        self.assertEqual(t["exit"], 95.0)
        self.assertAlmostEqual(t["r_multiple"], -1.0)

    def test_fill_day_checks_only_the_stop(self):
        # Fill day reaches TP1 too, but that can't count: the high may have come first.
        df = bars([(103, 104, 102, 103), (102, 111, 99, 108), (108, 109, 107, 108)])
        t = simulate_stock_trades(df, [signal(df)], max_hold_days=2, **NO_COSTS)[0]
        self.assertEqual(t["exit_reason"], "Time limit")

    def test_gap_through_stop_exits_at_open(self):
        df = bars([(103, 104, 102, 103), (101, 102, 99, 101), (92, 93, 90, 91)])
        t = simulate_stock_trades(df, [signal(df)], **NO_COSTS)[0]
        self.assertEqual(t["exit_reason"], "Stop (gap)")
        self.assertEqual(t["exit"], 92.0)

    def test_gap_over_target_exits_at_open(self):
        df = bars([(103, 104, 102, 103), (101, 102, 99, 101), (113, 114, 112, 113)])
        t = simulate_stock_trades(df, [signal(df)], target="tp1", **NO_COSTS)[0]
        self.assertEqual(t["exit_reason"], "TP1 (gap)")
        self.assertEqual(t["exit"], 113.0)

    def test_tp2_mode_rides_past_tp1(self):
        df = bars([(103, 104, 102, 103), (101, 102, 99, 101), (101, 111, 100, 110), (110, 121, 109, 120)])
        t = simulate_stock_trades(df, [signal(df)], target="tp2", **NO_COSTS)[0]
        self.assertEqual(t["exit_reason"], "TP2")
        self.assertEqual(t["exit"], 120.0)

    def test_split_sells_half_then_break_even_stop(self):
        df = bars([(103, 104, 102, 103), (101, 102, 99, 101), (101, 111, 100, 108), (108, 109, 99, 100)])
        t = simulate_stock_trades(df, [signal(df)], target="split", **NO_COSTS)[0]
        self.assertEqual(t["exit_reason"], "TP1, then break-even stop")
        self.assertAlmostEqual(t["exit"], 105.0)  # half at 110, half at 100
        self.assertAlmostEqual(t["pnl"], 500.0)

    def test_split_hits_both_targets(self):
        df = bars([(103, 104, 102, 103), (101, 102, 99, 101), (101, 111, 100, 108), (108, 121, 107, 120)])
        t = simulate_stock_trades(df, [signal(df)], target="split", **NO_COSTS)[0]
        self.assertEqual(t["exit_reason"], "TP2")
        self.assertAlmostEqual(t["exit"], 115.0)

    def test_one_position_at_a_time(self):
        df = bars([(103, 104, 102, 103), (101, 102, 99, 101), (101, 103, 100, 102), (102, 111, 101, 110),
                   (103, 104, 102, 103), (101, 102, 99, 101), (101, 102, 100, 101)])
        sigs = [signal(df, 0), signal(df, 2), signal(df, 4)]
        trades = simulate_stock_trades(df, sigs, target="tp1", max_hold_days=10, **NO_COSTS)
        self.assertEqual([t["signal_date"] for t in trades], [df.index[0].date(), df.index[4].date()])
        self.assertEqual(trades[-1]["exit_reason"], "Still open")

    def test_costs_reduce_pnl(self):
        df = bars([(103, 104, 102, 103), (102, 103, 99, 101), (101, 111, 100, 109)])
        free = simulate_stock_trades(df, [signal(df)], **NO_COSTS)[0]
        paid = simulate_stock_trades(df, [signal(df)], slippage=0.001, fee_per_trade=1.0,
                                     capital_per_trade=10_000)[0]
        self.assertLess(paid["pnl"], free["pnl"])


class SummaryTests(unittest.TestCase):
    def test_summary_and_verdict(self):
        trades = [
            {"pnl": 300.0, "return_pct": 0.03, "r_multiple": 1.5, "days_held": 4, "exit_reason": "TP1", "setup": "Pullback"},
            {"pnl": -100.0, "return_pct": -0.01, "r_multiple": -1.0, "days_held": 2, "exit_reason": "Stop", "setup": "Breakout"},
            {"pnl": 200.0, "return_pct": 0.02, "r_multiple": 1.0, "days_held": 6, "exit_reason": "TP1", "setup": "Pullback"},
        ]
        s = summarize(trades)
        self.assertEqual(s["trades"], 3)
        self.assertAlmostEqual(s["win_rate"], 2 / 3)
        self.assertAlmostEqual(s["total_pnl"], 400.0)
        self.assertAlmostEqual(s["profit_factor"], 5.0)
        self.assertAlmostEqual(s["max_drawdown"], -100.0)
        self.assertEqual(s["by_setup"]["Pullback"]["trades"], 2)
        self.assertEqual(verdict(s)[2], "bullish_strong")
        self.assertEqual(verdict({})[0], "No Buy signals")
        self.assertEqual(verdict({}, signal_count=3)[0], "No trades filled")
        self.assertTrue(math.isinf(summarize(trades[:1])["profit_factor"]))
        self.assertIn("no losing trades", verdict(summarize(trades[:1]))[1])


class EndToEndTests(unittest.TestCase):
    def test_scan_matches_rules_and_runs(self):
        from test_analysis_core import make_ohlcv
        df = calculate_indicators(make_ohlcv(rows=400))
        signals = scan_buy_signals(df)
        for s in signals:
            self.assertLess(s["stop"], s["entry"])
            self.assertGreaterEqual(s["idx"], 252)
        out = run_stock_backtest(df)
        self.assertEqual(len(out["signals"]), len(signals))
        self.assertEqual(run_stock_backtest(df.iloc[:100])["trades"], [])


if __name__ == "__main__":
    unittest.main()
