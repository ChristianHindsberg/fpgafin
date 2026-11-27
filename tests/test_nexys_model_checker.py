import struct
import unittest

from boards.nexys_a7.check_model import BUNDLE, check_model, crc16, frame, golden_vectors


class FakeBoard:
    def __init__(self, wrong_hash=False):
        self.bundle_sha, self.vectors = golden_vectors(BUNDLE)
        self.wrong_hash = wrong_hash
        self.pending = bytearray()

    def write(self, request):
        assert request[:2] == b"\xA5\x5A"
        assert int.from_bytes(request[-2:], "little") == crc16(request[2:-2])
        version, opcode, sequence, length = struct.unpack("<BBHH", request[2:8])
        assert version == 1 and len(request) == length + 10
        if opcode == 3:
            payload = bytes.fromhex(self.bundle_sha)
            if self.wrong_hash:
                payload = bytes([payload[0] ^ 1]) + payload[1:]
        else:
            assert opcode == 2 and length == 58
            features = request[16:-2]
            expected, answer = self.vectors[sequence - 1]
            assert features == expected
            payload = request[8:16] + answer + (1738).to_bytes(4, "little")
        self.pending.extend(frame(opcode | 0x80, sequence, payload))
        return len(request)

    def read(self, length):
        count = min(length, 3, len(self.pending))
        result = bytes(self.pending[:count])
        del self.pending[:count]
        return result


class NexysModelCheckerTests(unittest.TestCase):
    def test_all_golden_cases_with_short_serial_reads(self):
        result = check_model(FakeBoard())
        self.assertEqual(result["exact_matches"], 105)
        self.assertEqual(len(result["cases"]), 105)

    def test_rejects_wrong_board_identity(self):
        with self.assertRaisesRegex(ValueError, "bundle SHA-256"):
            check_model(FakeBoard(wrong_hash=True))


if __name__ == "__main__":
    unittest.main()
