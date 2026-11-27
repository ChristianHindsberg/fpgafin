import unittest

from src.commands.itch_book_day import book_day
from src.data.l3_book import BookConfig
from src.hardware.book_sim import book_events, python_decisions, run_book
from tests.itch_fixtures import synthetic_day
from tests.rtl_sim import requires_iverilog

CONFIG = BookConfig(decision_spacing_ns=5_000_000, open_exclusion_ns=0, close_exclusion_ns=0)
BASE = 100_000 - 500 * 100


@requires_iverilog
class BookDayTests(unittest.TestCase):
    def test_synthetic_day_is_bit_exact(self):
        events = synthetic_day(seed=21, events=3000)
        result = book_day(events, "synthetic", "SYN", run_book, python_decisions, book_events,
                          config=CONFIG, base=BASE)
        self.assertGreater(result["python_decisions"], 10)
        self.assertEqual(result["rtl_decisions"], result["python_decisions"])
        self.assertEqual(result["rtl_status"]["fault"], 0)

    def test_mismatch_is_reported_not_raised(self):
        events = synthetic_day(seed=21, events=300)

        def runner(test, ev, **kw):
            got, status = run_book(test, ev, **kw)
            return got[:-1], status

        result = book_day(events, "synthetic", "SYN", runner, python_decisions, book_events,
                          config=CONFIG, base=BASE)
        self.assertFalse(result["exact_full_day"])
        self.assertIsNone(result["bit_exact"])


if __name__ == "__main__":
    unittest.main()
