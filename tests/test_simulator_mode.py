import json
import unittest

from src.research.simulator_mode import saving_variant_record, simulator_record


class SimulatorRecordTests(unittest.TestCase):
    def test_defaults_are_itch_v1(self):
        record = simulator_record()
        self.assertEqual(record["preset"], "itch-v1")
        self.assertEqual(list(record)[0], "preset")
        self.assertFalse(record["sweep_cap"] or record["move_fix"] or record["take_latency"])
        self.assertEqual((record["shortfall_ticks"], record["routes"], record["fee_regime"]),
                         (0, 0, "contract"))

    def test_f2_and_f4_only_is_f2f4(self):
        self.assertEqual(simulator_record(sweep_cap=True, take_latency=True)["preset"], "f2f4")

    def test_anything_else_is_custom(self):
        for options in ({"sweep_cap": True}, {"take_latency": True}, {"move_fix": True},
                        {"sweep_cap": True, "take_latency": True, "move_fix": True},
                        {"sweep_cap": True, "take_latency": True, "shortfall_ticks": 1},
                        {"sweep_cap": True, "take_latency": True, "route_delays_ns": (0,)},
                        {"fee_regime": "cap10_rebate8"}, {"haircut_ticks": 0.5}):
            with self.subTest(options=options):
                self.assertEqual(simulator_record(**options)["preset"], "custom")

    def test_saving_variants(self):
        self.assertEqual(saving_variant_record("baseline")["preset"], "itch-v1")
        self.assertEqual(saving_variant_record("f2f4")["preset"], "f2f4")
        short = saving_variant_record("f2f4", shortfall_ticks=1, fee_regime="cap10_rebate8")
        self.assertEqual((short["preset"], short["shortfall_ticks"], short["fee_regime"]),
                         ("custom", 1, "cap10_rebate8"))

    def test_json_serialisable(self):
        record = simulator_record(sweep_cap=True, take_latency=True, shortfall_ticks=1,
                                  route_delays_ns=(350_000,), haircut_ticks=0.5)
        self.assertEqual(json.loads(json.dumps(record)), record)
        self.assertEqual(record["route_delays_ns"], [350_000])
        self.assertEqual(record["routes"], 1)


if __name__ == "__main__":
    unittest.main()
