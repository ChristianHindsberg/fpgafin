"""RTL order book (`rtl/itch_book.sv`) against the Python replay.

Set ``FPGAFIN_KEEP_SIM=1`` to keep each simulation directory (bench, inputs, `sim.vvp`
and outputs) instead of deleting it; the kept path is printed. The Nexys benches in
`tests/test_nexys_eth.py` and `tests/test_nexys_uart_itch.py` use the same switch
(`tests/rtl_sim.py`).
"""

import unittest
from pathlib import Path

import numpy as np

from src.data.l3_book import CANDIDATES, BookConfig, replay_book
from src.hardware.book_sim import book_events, python_decisions, run_book
from tests.itch_fixtures import synthetic_day
from tests.rtl_sim import requires_iverilog

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / "data" / "itch" / "derived" / "2025-12-08" / "QBTS.npz"


@requires_iverilog
class ItchBookRtlTests(unittest.TestCase):
    def check(self, events, *, base, spacing, open_exclusion, last_decision):
        for candidate, (side, offset) in enumerate(CANDIDATES):
            expected, _ = python_decisions(events, candidate=candidate, spacing=spacing,
                                           open_exclusion=open_exclusion,
                                           last_decision=last_decision)
            got, status = run_book(self, book_events(events), base=base,
                                   candidate_buy=side > 0, offset=offset, spacing=spacing,
                                   open_exclusion=open_exclusion, last_decision=last_decision)
            self.assertEqual(status["fault"], 0)
            self.assertGreater(len(expected), 10)
            self.assertEqual(len(got), len(expected), (side, offset))
            for row, (a, b) in enumerate(zip(got, expected)):
                self.assertEqual(a, b, f"candidate {(side, offset)} decision {row}")

    def test_synthetic_session_matches_python_replay(self):
        events = synthetic_day(seed=21, events=3000)
        self.check(events, base=100_000 - 500 * 100, spacing=5_000_000, open_exclusion=0,
                   last_decision=(1 << 48) - 1)

    @unittest.skipUnless(REAL.exists(), "extracted ITCH sample day not present")
    def test_real_qbts_slice_matches_python_replay(self):
        with np.load(REAL) as data:
            events = {name: data[name] for name in data.files}
        open_ns = 34_200_000_000_000
        stop = open_ns + 20 * 60 * 1_000_000_000          # first 20 minutes of trading
        keep = events["timestamp_ns"] <= stop
        events = {name: values[keep] for name, values in events.items()}
        replay = replay_book(events, BookConfig())
        bids = replay.best_bid[replay.tradable]
        base = int(np.median(bids)) - 1024 * 100
        self.check(events, base=base, spacing=1_000_000_000, open_exclusion=300_000_000_000,
                   last_decision=stop)


if __name__ == "__main__":
    unittest.main()
