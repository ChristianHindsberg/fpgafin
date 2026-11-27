import unittest

from src.research.preregistration import mark_exploratory, registered_card


class PreregistrationTest(unittest.TestCase):
    def test_registered_card_matches_day_sets_in_any_order(self):
        registered = {"A": ("d1", "d2"), "B": ("d3",)}
        self.assertEqual(registered_card(["d2", "d1"], registered), "A")
        self.assertEqual(registered_card(("d3",), registered), "B")
        self.assertIsNone(registered_card(["d1"], registered))
        self.assertIsNone(registered_card(["d1", "d2", "d3"], registered))

    def test_mark_exploratory_keeps_the_criteria_status(self):
        out = mark_exploratory({"status": "confirmed", "failing": []})
        self.assertEqual(out, {"status": "exploratory", "criteria_status": "confirmed",
                               "failing": []})


if __name__ == "__main__":
    unittest.main()
