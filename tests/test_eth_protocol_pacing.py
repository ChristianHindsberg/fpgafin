import unittest

from src.hardware import eth_protocol as eth


class ItchDatagramPacingTests(unittest.TestCase):
    def test_counts_match_the_packed_payloads(self):
        messages = [bytes([65]) * size for size in (30, 500, 700, 19, 900, 36, 40)]
        payloads = eth.itch_datagrams(messages, limit=1000)
        counts = eth.itch_datagram_counts(messages, limit=1000)
        self.assertEqual(len(counts), len(payloads))
        self.assertEqual(sum(counts), len(messages))
        for payload, count in zip(payloads, counts):
            offset, seen = 1, 0
            while offset < len(payload):
                offset += 2 + int.from_bytes(payload[offset:offset + 2], "big")
                seen += 1
            self.assertEqual(seen, count)

    def test_max_decisions_caps_expected_decisions_per_datagram(self):
        messages = [bytes([65]) * 20 for _ in range(12)]
        decisions = [0, 1, 2, 5, 6, 7, 11]
        packing = {"decision_messages": decisions, "max_decisions": 2}
        payloads = eth.itch_datagrams(messages, **packing)
        counts = eth.itch_datagram_counts(messages, **packing)
        self.assertEqual(len(payloads), len(counts))
        self.assertEqual(sum(counts), len(messages))
        per = eth.decisions_per_datagram(decisions, counts)
        self.assertLessEqual(max(per), 2)
        self.assertEqual(sum(per), len(decisions))
        # Without the cap everything fits in one payload.
        self.assertEqual(eth.itch_datagram_counts(messages), [12])

    def test_decisions_are_assigned_to_the_datagram_holding_their_message(self):
        counts = [3, 2, 4]                      # messages 0-2, 3-4, 5-8
        self.assertEqual(eth.decisions_per_datagram([8, 0, 2, 3, 5, 5], counts), [2, 1, 3])
        self.assertEqual(eth.decisions_per_datagram([], counts), [0, 0, 0])
        with self.assertRaises(ValueError):
            eth.decisions_per_datagram([9], counts)


if __name__ == "__main__":
    unittest.main()
