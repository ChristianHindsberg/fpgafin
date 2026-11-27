import random
import unittest

import numpy as np

from src.data.itch import (
    ActivityCounter,
    ItchScanner,
    encode_message,
    events_as_columns,
    frame,
    stock_code,
    stock_name,
)
from src.data.l3_book import ACTION_CANCEL, ACTION_EXECUTE, BookConfig, replay_book
from src.replay.itch_queue_sim import (
    STATUS_OK,
    STATUS_REJECTED,
    simulate_orders,
)
from tests.itch_fixtures import CLOSE, OPEN

SYM = "TEST"
LOC = 7


def message(kind, t, **fields):
    locate = 0 if kind == "S" else LOC
    return encode_message(kind, locate=locate, timestamp_ns=t, **fields)


def session(body, *, close=True):
    """Wrap per-test messages in directory, open, trading state, and close."""
    messages = [
        message("S", 1, event="O"),
        message("R", 2, symbol=SYM),
        message("H", 3, symbol=SYM, state="T"),
        message("S", OPEN, event="Q"),
        # Resting book: bid 10.00 x 300 (two orders), ask 10.02 x 200.
        message("A", OPEN + 10, ref=1, side="B", shares=100, symbol=SYM, price=100_000),
        message("A", OPEN + 20, ref=2, side="B", shares=200, symbol=SYM, price=100_000),
        message("A", OPEN + 30, ref=3, side="S", shares=200, symbol=SYM, price=100_200),
        message("A", OPEN + 40, ref=4, side="B", shares=500, symbol=SYM, price=99_900),
    ] + list(body)
    if close:
        messages.append(message("S", CLOSE, event="M"))
    return frame(messages)


def decode(stream, chunk=None):
    scanner = ItchScanner(locates=[LOC])
    rows = []
    if chunk is None:
        rows.append(scanner.feed(stream))
    else:
        for start in range(0, len(stream), chunk):
            rows.append(scanner.feed(stream[start:start + chunk]))
    scanner.finish()
    return events_as_columns(np.concatenate(rows))


def replay(stream):
    config = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0, decision_spacing_ns=1)
    return replay_book(decode(stream), config)


def sim(book, decision, side, price, ahead, *, latency=1_000, bound=0, size=100,
        horizons=(1_000_000_000,), markouts=(1_000,)):
    return simulate_orders(book, decision=[decision], side=[side], price=[price],
                           size=[size], ahead=[ahead], latency_ns=[latency],
                           bound=[bound], horizons_ns=horizons, markouts_ns=markouts)


class EncodingTests(unittest.TestCase):
    def test_symbol_codes_round_trip(self):
        self.assertEqual(stock_name(stock_code("AAPL")), "AAPL")
        self.assertEqual(stock_name(stock_code("ABCDEFGH")), "ABCDEFGH")

    def test_chunk_boundaries_do_not_change_decoding(self):
        stream = session([])
        whole = decode(stream)
        rng = random.Random(4)
        scanner = ItchScanner(locates=[LOC])
        rows, position = [], 0
        while position < len(stream):
            step = rng.randint(1, 9)
            rows.append(scanner.feed(stream[position:position + step]))
            position += step
        scanner.finish()
        pieces = events_as_columns(np.concatenate(rows))
        for name, values in whole.items():
            np.testing.assert_array_equal(values, pieces[name])

    def test_fields_decode_exactly(self):
        events = decode(session([message("U", OPEN + 50, ref=1, new_ref=9, shares=70,
                                         price=100_100)]))
        add = np.flatnonzero(events["kind"] == ord("A"))[0]
        self.assertEqual(events["ref"][add], 1)
        self.assertEqual(events["side"][add], 1)
        self.assertEqual(events["shares"][add], 100)
        self.assertEqual(events["price"][add], 100_000)
        self.assertEqual(stock_name(events["stock"][add]), SYM)
        replace = np.flatnonzero(events["kind"] == ord("U"))[0]
        self.assertEqual((events["ref"][replace], events["new_ref"][replace],
                          events["shares"][replace], events["price"][replace]),
                         (1, 9, 70, 100_100))

    def test_other_symbols_are_filtered_but_system_events_kept(self):
        other = encode_message("A", locate=8, timestamp_ns=OPEN + 5, ref=50, side="B",
                               shares=1, symbol="OTHR", price=1)
        events = decode(session([]) + frame([other]))
        self.assertNotIn(50, events["ref"].tolist())
        self.assertEqual(int(np.sum(events["kind"] == ord("S"))), 3)

    def test_malformed_length_is_rejected(self):
        bad = frame([message("D", OPEN, ref=1) + b"\x00"])
        with self.assertRaises(ValueError):
            ItchScanner().feed(bad)
        with self.assertRaises(ValueError):
            scanner = ItchScanner()
            scanner.feed(session([])[:-3])
            scanner.finish()

    def test_activity_counter(self):
        counter = ActivityCounter()
        counter.feed(session([message("E", OPEN + 50, ref=3, shares=20)]))
        counter.finish()
        self.assertEqual(counter.counts[LOC, 0], 4)
        self.assertEqual(counter.counts[LOC, 1], 1)
        self.assertEqual(counter.counts[LOC, 2], 20)
        self.assertEqual(stock_name(counter.counts[LOC, 5]), SYM)
        self.assertEqual(counter.counts[LOC, 6], 100)


class BookTests(unittest.TestCase):
    def test_resolution_and_touch(self):
        book = replay(session([
            message("E", OPEN + 50, ref=1, shares=40),
            message("X", OPEN + 60, ref=2, shares=50),
            message("U", OPEN + 70, ref=3, new_ref=30, shares=100, price=100_100),
            message("D", OPEN + 80, ref=1),
        ]))
        events = book.timestamp_ns
        index = {int(t): i for i, t in enumerate(events)}
        execute = index[OPEN + 50]
        self.assertEqual((book.action[execute], book.side[execute], book.price[execute],
                          book.shares[execute], book.entry[execute]),
                         (ACTION_EXECUTE, 1, 100_000, 40, index[OPEN + 10]))
        cancel = index[OPEN + 60]
        self.assertEqual((book.action[cancel], book.shares[cancel]), (ACTION_CANCEL, 50))
        replace = index[OPEN + 70]
        self.assertEqual((book.action[replace], book.side[replace], book.price[replace],
                          book.shares[replace]), (ACTION_CANCEL, -1, 100_200, 200))
        self.assertEqual((book.new_entry[replace], book.new_price[replace],
                          book.new_shares[replace]), (replace, 100_100, 100))
        self.assertEqual(book.best_ask[replace], 100_100)
        delete = index[OPEN + 80]
        self.assertEqual(book.shares[delete], 60)      # remaining after the execution
        self.assertEqual(book.best_bid[delete], 100_000)  # ref 2 still has 150
        self.assertEqual(sum(book.anomalies.values()), 0)

    def test_best_bid_recomputes_when_level_empties(self):
        book = replay(session([message("D", OPEN + 50, ref=1), message("D", OPEN + 60, ref=2)]))
        self.assertEqual(book.best_bid[-2], 99_900)
        self.assertTrue(book.tradable[-2])
        self.assertFalse(book.tradable[-1])   # after the close event

    def test_unknown_reference_is_counted(self):
        book = replay(session([message("D", OPEN + 50, ref=999)]))
        self.assertEqual(book.anomalies["unknown_reference"], 1)

    def test_decisions_and_side_normalized_features(self):
        book = replay(session([message("A", OPEN + 50, ref=5, side="S", shares=300,
                                       symbol=SYM, price=100_200)]))
        self.assertGreater(book.decision_index.size, 0)
        last = book.decision_features[-1]
        buy_join, sell_join = last[0], last[2]
        self.assertEqual(buy_join[0], 2)          # spread in ticks
        self.assertEqual(buy_join[1], 300)        # near (bid) touch shares
        self.assertEqual(buy_join[2], 500)        # far (ask) touch shares
        self.assertEqual(sell_join[1], 500)
        self.assertEqual(sell_join[2], 300)
        self.assertEqual(buy_join[7], -sell_join[7])
        self.assertEqual(buy_join[8], 300)        # queue ahead at 10.00
        self.assertEqual(last[1][8], 500)         # offset one tick: 9.99 level
        self.assertEqual(book.decision_price[-1].tolist(), [100_000, 99_900, 100_200, 100_300])

    def test_replay_is_deterministic(self):
        stream = session([message("E", OPEN + 50, ref=1, shares=40)])
        self.assertEqual(replay(stream).state_hash(), replay(stream).state_hash())


class QueueSimulatorTests(unittest.TestCase):
    def setUp(self):
        self.base = OPEN + 40   # last resting add; book bid 10.00 x 300

    def _book(self, body):
        book = replay(session(body))
        decision = int(np.flatnonzero(book.timestamp_ns == self.base)[0])
        return book, decision

    def test_fills_only_after_queue_ahead_executes(self):
        book, d = self._book([
            message("E", self.base + 5_000, ref=1, shares=100),
            message("E", self.base + 6_000, ref=2, shares=200),
            message("A", self.base + 7_000, ref=6, side="B", shares=100, symbol=SYM,
                    price=100_000),
            message("E", self.base + 8_000, ref=6, shares=60),
        ])
        out = sim(book, d, 1, 100_000, 300)
        self.assertEqual(out.status[0], STATUS_OK)
        self.assertEqual(out.ahead_at_arrival[0], 300)
        self.assertEqual(out.filled[0, 0], 60)
        self.assertEqual(out.first_fill_ns[0], self.base + 8_000)

    def test_cancels_ahead_advance_the_queue(self):
        book, d = self._book([
            message("D", self.base + 5_000, ref=2),
            message("A", self.base + 6_000, ref=6, side="B", shares=100, symbol=SYM,
                    price=100_000),
            message("E", self.base + 7_000, ref=1, shares=100),
            message("E", self.base + 8_000, ref=6, shares=100),
        ])
        out = sim(book, d, 1, 100_000, 300)
        self.assertEqual(out.filled[0, 0], 100)

    def test_events_before_arrival_join_the_queue_ahead(self):
        book, d = self._book([
            message("A", self.base + 500, ref=6, side="B", shares=50, symbol=SYM,
                    price=100_000),
            message("E", self.base + 5_000, ref=1, shares=100),
            message("E", self.base + 6_000, ref=2, shares=200),
            message("E", self.base + 7_000, ref=6, shares=50),
        ])
        out = sim(book, d, 1, 100_000, 300, latency=1_000)
        self.assertEqual(out.ahead_at_arrival[0], 350)
        self.assertEqual(out.filled[0, 0], 0)

    def test_race_bounds_at_equal_timestamp(self):
        arrival = self.base + 1_000
        book, d = self._book([
            message("D", arrival, ref=1),
            message("D", arrival, ref=2),
            message("A", arrival, ref=6, side="B", shares=100, symbol=SYM, price=100_000),
            message("E", arrival + 1_000, ref=6, shares=100),
        ])
        optimistic = sim(book, d, 1, 100_000, 300, bound=0)
        pessimistic = sim(book, d, 1, 100_000, 300, bound=1)
        self.assertEqual(optimistic.filled[0, 0], 100)   # we were ahead of ref 6
        self.assertEqual(pessimistic.filled[0, 0], 0)

    def test_sweep_through_fills_everything(self):
        book, d = self._book([
            message("E", self.base + 5_000, ref=4, shares=100),   # 9.99 trades
        ])
        out = sim(book, d, 1, 100_000, 300)
        self.assertEqual(out.filled[0, 0], 100)

    def test_post_only_rejection_when_crossing(self):
        book, d = self._book([])
        out = sim(book, d, 1, 100_200, 0)
        self.assertEqual(out.status[0], STATUS_REJECTED)

    def test_horizon_and_markout(self):
        book, d = self._book([
            message("E", self.base + 5_000, ref=1, shares=100),
            message("E", self.base + 6_000, ref=2, shares=200),
            message("A", self.base + 7_000, ref=6, side="B", shares=100, symbol=SYM,
                    price=100_000),
            message("E", self.base + 2_000_000, ref=6, shares=100),
            # bid level empties, best bid becomes 9.99: mid falls to 10.005 -> 9.995
            message("D", self.base + 2_000_500, ref=6),
        ])
        out = sim(book, d, 1, 100_000, 300, horizons=(1_000_000, 10_000_000),
                  markouts=(0, 1_000))
        self.assertEqual(out.filled[0].tolist(), [0, 100])
        # At the fill: bid 10.00 (ref 6 partially remains? no: fully executed),
        # so the level is gone; best bid 9.99, ask 10.02 -> mid2 = 200_100.
        self.assertEqual(out.covered[0, 1].tolist(), [100, 100])
        self.assertEqual(out.adverse_half[0, 1, 0], 100 * (200_000 - 200_100))


if __name__ == "__main__":
    unittest.main()
