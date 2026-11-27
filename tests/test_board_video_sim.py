import tempfile
import unittest
from pathlib import Path

from src.commands import board_video_sim as video


def frame_text(index, cycle, decisions, pixel="f0a"):
    header = f"F {index} {cycle} {decisions}\n"
    return header + "".join(pixel * video.WIDTH + "\n" for _ in range(video.HEIGHT))


class ParseFramesTest(unittest.TestCase):
    def parse(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "frames.txt"
            path.write_text(text, encoding="ascii")
            return list(video.parse_frames(path))

    def test_whole_frames_decode_to_8_bit_rgb(self):
        frames = self.parse(frame_text(0, 100, 0) + frame_text(1, 840100, 7, "123"))
        self.assertEqual([f[:3] for f in frames], [(0, 100, 0), (1, 840100, 7)])
        self.assertEqual(frames[0][3].shape, (video.HEIGHT, video.WIDTH, 3))
        self.assertEqual(frames[0][3][0, 0].tolist(), [255, 0, 170])
        self.assertEqual(frames[1][3][479, 639].tolist(), [17, 34, 51])

    def test_cut_short_or_unknown_frame_ends_the_iteration(self):
        cut = frame_text(1, 5, 0)[: -video.WIDTH * 3]
        self.assertEqual(len(self.parse(frame_text(0, 1, 0) + cut)), 1)
        self.assertEqual(self.parse(frame_text(0, 1, 0, "x0a")), [])

    def test_stimulus_matches_run_system_spacing(self):
        lines = video.stimulus([b"\x01\x02", b"\x03"], first_gap_cycles=10, gap_cycles=5)
        self.assertEqual(lines, ["1 01 3", "2 02 d", "3 03 8"])


if __name__ == "__main__":
    unittest.main()
