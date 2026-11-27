import unittest

from boards.nexys_a7.check_uart import check_link, samples


class FakePort:
    def __init__(self, corrupt=False):
        self.buffer = bytearray()
        self.corrupt = corrupt

    def write(self, payload):
        self.buffer.extend(payload)
        return len(payload)

    def read(self, length):
        result = bytes(self.buffer[:length])
        del self.buffer[:length]
        if self.corrupt:
            return result[:-1] + bytes([result[-1] ^ 1])
        return result


class NexysUartCheckerTests(unittest.TestCase):
    def test_all_lengths_and_transcript(self):
        transcript = check_link(FakePort())
        self.assertEqual([t["length"] for t in transcript], [len(x) for x in samples()])
        self.assertTrue(all(t["sent_hex"] == t["received_hex"] for t in transcript))

    def test_corruption_fails(self):
        with self.assertRaisesRegex(ValueError, "mismatch"):
            check_link(FakePort(corrupt=True))


if __name__ == "__main__":
    unittest.main()
