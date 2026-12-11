import unittest

from paper.timing import wilder_rsi14


class PaperTimingTests(unittest.TestCase):
    def test_requires_fifteen_closes(self):
        self.assertIsNone(wilder_rsi14(list(range(1, 15))))

    def test_boundaries_and_flat_series(self):
        self.assertEqual(wilder_rsi14(list(range(1, 16))), 100)
        self.assertEqual(wilder_rsi14(list(range(15, 0, -1))), 0)
        self.assertIsNone(wilder_rsi14([5.0] * 24))

    def test_wilder_seed_and_smoothing(self):
        closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42,
                  45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28, 46.00]
        self.assertAlmostEqual(wilder_rsi14(closes[:15]), 70.464135, places=5)
        self.assertAlmostEqual(wilder_rsi14(closes), 66.249619, places=5)

    def test_rejects_corrupted_bars(self):
        for invalid in (0, -1, True, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                wilder_rsi14([3] * 14 + [invalid])
