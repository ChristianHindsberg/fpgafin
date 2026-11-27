import unittest
from unittest import mock

import numpy as np

from src.commands import itch_race_timing
from src.data.l3_book import ACTION_ADD, ACTION_CANCEL, ACTION_EXECUTE, BookConfig
from src.research.race_timing import (
    TIME_BUCKETS,
    discrete_hazard,
    event_pair_timing,
    excess_hazard,
    first_response,
    inject_responses,
    lag_edges,
    merge_bursts,
    placebo_anchors,
    pool_event_pairs,
    pool_reactions,
    pool_windows,
    window_anchors,
)

SECOND = 1_000_000_000


def poisson_times(rng, rate_per_ns, duration_ns):
    count = rng.poisson(rate_per_ns * duration_ns)
    return np.sort(rng.integers(0, duration_ns, count, dtype=np.int64))


class FirstResponseTests(unittest.TestCase):
    def test_first_response_strictly_after_and_censoring(self):
        anchors = np.array([100, 200, 1_000])
        responses = np.array([100, 150, 500, 5_000])
        lag, hit = first_response(anchors, responses, max_lag_ns=10_000)
        self.assertEqual(lag.tolist(), [50, 300, 4_000])
        self.assertEqual(hit.tolist(), [True, True, True])
        # The next anchor censors the previous one.
        lag, hit = first_response(anchors, responses, censor_ns=anchors, max_lag_ns=10_000)
        self.assertEqual(lag.tolist(), [50, 300, 4_000])
        lag, hit = first_response(np.array([100, 120]), responses, censor_ns=np.array([100, 120]),
                                  max_lag_ns=10_000)
        self.assertEqual(lag.tolist(), [20, 30])
        self.assertEqual(hit.tolist(), [False, True])
        # Beyond the maximum lag, or no response at all: censored at the maximum.
        lag, hit = first_response(np.array([6_000]), responses, max_lag_ns=1_000)
        self.assertEqual((lag.tolist(), hit.tolist()), ([1_000], [False]))

    def test_life_table_hazard(self):
        edges = np.array([0, 10, 20, 30])
        hazard = discrete_hazard(np.array([5, 15, 15, 25, 30]),
                                 np.array([True, True, False, True, False]), edges)
        self.assertEqual(hazard["at_risk"].tolist(), [5, 4, 2])
        self.assertEqual(hazard["events"].tolist(), [1, 1, 1])
        np.testing.assert_allclose(hazard["hazard"], [0.2, 0.25, 0.5])

    def test_merge_bursts(self):
        self.assertEqual(merge_bursts([5, 1, 5, 3]).tolist(), [1, 3, 5])


class EventPairTests(unittest.TestCase):
    def test_pairs_split_by_class_and_level(self):
        ts = np.array([0, 30_000, 30_000, 31_000, 2_000_000])
        action = np.array([ACTION_ADD, ACTION_EXECUTE, ACTION_EXECUTE, ACTION_CANCEL,
                           ACTION_ADD])
        side = np.array([1, 1, 1, 1, -1])
        price = np.array([10, 10, 10, 10, 11])
        out = event_pair_timing(ts, action, side, price, np.ones(5, dtype=bool))
        pairs = out["pairs"]
        self.assertEqual(pairs["add->execute/same_level"]["count"], 1)
        self.assertEqual(pairs["execute->execute/same_level"]["zero_gap"], 1)
        self.assertEqual(pairs["execute->cancel/same_level"]["count"], 1)
        self.assertEqual(pairs["cancel->add/other_level"]["count"], 1)
        self.assertAlmostEqual(pairs["add->execute/same_level"]["peak"]["mode_us"], 30, delta=5)
        self.assertEqual(pairs["all"]["count"], 4)
        # An excluded event breaks both pairs it belongs to.
        keep = np.array([True, True, False, True, True])
        self.assertEqual(event_pair_timing(ts, action, side, price, keep)["pairs"]["all"]["count"],
                         2)


class SyntheticAgentTests(unittest.TestCase):
    """The estimator must recover a known reaction-time distribution from noise."""

    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(7)
        cls.duration = 60 * SECOND
        cls.triggers = poisson_times(rng, 1 / 2_000_000, cls.duration)     # one per 2 ms
        cls.background = poisson_times(rng, 1 / 300_000, cls.duration)     # one per 300 us
        cls.edges = lag_edges(max_lag_ns=2_000_000, log_bins=10)

    def estimate(self, responses, kind="jitter"):
        placebo = placebo_anchors(self.triggers, kind=kind, seed=11, start_ns=0,
                                  end_ns=self.duration)
        return excess_hazard(self.triggers, responses, placebo_ns=placebo, edges=self.edges,
                             censor_ns=self.triggers)

    def test_recovers_injected_latency(self):
        # Floor 25 us plus gamma(4, 2.5 us): mean 35 us, median about 34 us.
        injected = inject_responses(self.triggers, seed=3, probability=0.3, floor_ns=25_000,
                                    shape=4.0, scale_ns=2_500)
        samples = 25_000 + np.random.default_rng(3).gamma(4.0, 2_500, 100_000)
        responses = np.sort(np.concatenate([self.background, injected]))
        for kind in ("jitter", "uniform"):
            result = self.estimate(responses, kind)
            self.assertAlmostEqual(result["peak_lag_ns"], np.median(samples), delta=6_000, msg=kind)
            density = np.asarray(result["excess_density"])
            centres = (self.edges[:-1] + self.edges[1:]) / 2
            window = (centres > 20_000) & (centres < 70_000)
            # Mass in the reaction window: the injected response probability.
            self.assertAlmostEqual(density[window].sum(), 0.3, delta=0.04, msg=kind)
            self.assertAlmostEqual(result["median_lag_ns"], np.median(samples), delta=6_000,
                                   msg=kind)
            # Nothing below the 25 us floor.
            self.assertLess(abs(density[centres < 20_000].sum()), 0.03, msg=kind)

    def test_no_reaction_gives_no_excess(self):
        result = self.estimate(self.background)
        density = np.asarray(result["excess_density"])
        centres = (self.edges[:-1] + self.edges[1:]) / 2
        self.assertLess(abs(density[centres < 200_000].sum()), 0.03)



class PoolingTests(unittest.TestCase):
    def reaction(self, density, triggers):
        return {"edges_ns": [0, 1_000, 10_000, 100_000], "excess_density": density,
                "triggers": triggers,
                "excess_mass_by_window_ns": {"0-1000": density[0], "1000-100000": sum(density[1:])}}

    def test_pool_is_trigger_weighted_and_after_share_uses_positive_mass(self):
        days = [self.reaction([0.0, 0.2, 0.2], 100), self.reaction([0.0, 0.6, -0.2], 300)]
        pooled = pool_reactions(days, latencies=(1_000, 10_000), bootstrap=50, seed=1)
        np.testing.assert_allclose(pooled["excess_density"], [0.0, 0.5, -0.1])
        self.assertEqual((pooled["symbol_days"], pooled["triggers"]), (2, 400))
        # Positive mass 0.5 + 0 after the negative bin is clipped; all of it is at >= 1 us.
        self.assertEqual(pooled["after_share"], [1.0, 0.0])
        self.assertEqual(pooled["peak_lag_ns"], 5_500.0)
        for low, high in pooled["after_share_band"]:
            self.assertLessEqual(low, high)

    def test_pool_rejects_mismatched_edges_and_empty_input(self):
        other = dict(self.reaction([0.1, 0.1, 0.1], 10), edges_ns=[0, 2_000, 10_000, 100_000])
        with self.assertRaises(ValueError):
            pool_reactions([self.reaction([0.1, 0.1, 0.1], 10), other], bootstrap=1)
        with self.assertRaises(ValueError):
            pool_reactions([self.reaction([0.1, 0.1, 0.1], 0)], bootstrap=1)

    def test_pool_windows_is_trigger_weighted(self):
        days = [self.reaction([0.1, 0.2, 0.2], 100), self.reaction([0.3, 0.6, 0.0], 300)]
        windows = pool_windows(days)
        self.assertAlmostEqual(windows["0-1000"], 0.25)
        self.assertAlmostEqual(windows["1000-100000"], 0.55)
        self.assertEqual(pool_windows([]), {})

    def test_pool_event_pairs_recovers_known_mode(self):
        rng = np.random.default_rng(3)
        reports = []
        for _ in range(8):
            # Alternating add / cancel at one level with gaps lognormal around 30 us.
            gaps = np.round(30_000 * np.exp(rng.normal(0, 0.15, 400))).astype(np.int64)
            ts = np.concatenate([[0], np.cumsum(gaps)])
            action = np.where(np.arange(ts.size) % 2 == 0, ACTION_ADD, ACTION_CANCEL)
            reports.append(event_pair_timing(ts, action, np.ones(ts.size), np.full(ts.size, 100),
                                             np.ones(ts.size, dtype=bool)))
        pooled = pool_event_pairs(reports, bootstrap=100, seed=1)
        pair = pooled["add->cancel/same_level"]
        self.assertEqual((pair["symbol_days"], pair["count"]), (8, 1600))
        self.assertLess(abs(pair["peak"]["mode_us"] / 30.0 - 1), 0.15)
        low, high = pair["mode_band_us"]
        self.assertLessEqual(low, pair["peak"]["mode_us"])
        self.assertGreaterEqual(high, pair["peak"]["mode_us"])
        self.assertLess(low, 30.0 * 1.15)
        self.assertGreater(high, 30.0 / 1.15)
        self.assertNotIn("execute->add/same_level", pooled)
        self.assertEqual(pooled["all"]["count"], 3200)
        with self.assertRaises(ValueError):
            pool_event_pairs([])


class TimeOfDayTests(unittest.TestCase):
    def test_buckets_tile_the_session(self):
        names = list(TIME_BUCKETS)
        self.assertEqual(names, ["open", "midday", "close"])
        minute = 60_000_000_000
        self.assertEqual(TIME_BUCKETS["open"][0], (9 * 60 + 35) * minute)
        self.assertEqual(TIME_BUCKETS["close"][1], (15 * 60 + 55) * minute)
        self.assertEqual(TIME_BUCKETS["open"][1], TIME_BUCKETS["midday"][0])
        self.assertEqual(TIME_BUCKETS["midday"][1], TIME_BUCKETS["close"][0])

    def test_window_anchors_half_open_and_none_keeps_all(self):
        anchors = np.array([5, 10, 15, 20])
        self.assertEqual(window_anchors(anchors, (10, 20)).tolist(), [10, 15])
        self.assertEqual(window_anchors(anchors, None).tolist(), [5, 10, 15, 20])


def sweep_day(iterations=300, seed=1):
    """A session where every iteration sweeps the one order at a touch, then a same-side cancel."""
    import random

    from src.data.itch import ItchScanner, encode_message, events_as_columns, frame
    from tests.itch_fixtures import CLOSE, OPEN
    rng = random.Random(seed)

    def m(kind, t, **fields):
        return encode_message(kind, locate=0 if kind == "S" else 1, timestamp_ns=t, **fields)
    messages = [m("S", 1, event="O"), m("R", 2, symbol="SYN"),
                m("H", 3, symbol="SYN", state="T"), m("S", OPEN, event="Q")]
    ref = [0]
    live = {}

    def add(t, side, price):
        ref[0] += 1
        messages.append(m("A", t, ref=ref[0], side=side, shares=100, symbol="SYN", price=price))
        live[(side, price)] = ref[0]

    t = OPEN + 1_000
    for side, price in (("B", 100_000), ("B", 99_900), ("S", 100_200), ("S", 100_300)):
        add(t, side, price)
        t += 1_000
    for _ in range(iterations):
        t += 3_000_000
        side, touch, behind = rng.choice((("B", 100_000, 99_900), ("S", 100_200, 100_300)))
        messages.append(m("E", t, ref=live.pop((side, touch)), shares=100))
        if rng.random() < 0.5:
            when = t + 40_000 + rng.randrange(20_000)
            messages.append(m("D", when, ref=live.pop((side, behind))))
            add(t + 150_000, side, behind)
        add(t + 200_000, side, touch)
    messages.append(m("S", CLOSE, event="M"))
    scanner = ItchScanner(locates=[1])
    rows = scanner.feed(frame(messages))
    scanner.finish()
    return events_as_columns(rows)


class AnalyzeWindowTests(unittest.TestCase):
    CONFIG = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0, decision_spacing_ns=20_000_000)

    @classmethod
    def setUpClass(cls):
        cls.events = sweep_day()

    def analyze(self, **options):
        with mock.patch.object(itch_race_timing, "BOOK_CONFIG", self.CONFIG):
            return itch_race_timing.analyze(self.events, seed=3, **options)

    def test_window_over_the_whole_session_reproduces_the_all_session_reactions(self):
        full = self.analyze()
        self.assertGreater(sum(full["sweeps"].values()), 20)
        whole = self.analyze(windows={"all": (full["session_ns"][0], full["session_ns"][1] + 1)})
        self.assertEqual(whole["windows"]["all"]["sweeps"], full["sweeps"])
        # the placebo draws cover [start, end + 1) instead of [start, end), so only the
        # trigger counts and the structure are identical; the excess mass stays close
        for name, entry in full["reactions"].items():
            other = whole["windows"]["all"]["reactions"][name]
            self.assertEqual(entry["triggers"], other["triggers"])
            self.assertAlmostEqual(entry["excess_mass"], other["excess_mass"], delta=0.05)

    def test_disjoint_windows_partition_the_sweeps(self):
        full = self.analyze()
        start, end = full["session_ns"]
        middle = (start + end) // 2
        parts = self.analyze(windows={"a": (start, middle), "b": (middle, end + 1)})["windows"]
        for side in ("buy_side_bid", "sell_side_ask"):
            self.assertEqual(parts["a"]["sweeps"][side] + parts["b"]["sweeps"][side],
                             full["sweeps"][side])
        self.assertNotIn("event_pairs", self.analyze(windows={"a": (start, middle)}))


if __name__ == "__main__":
    unittest.main()
