from __future__ import annotations

import unittest

from .helpers import Sequence


class SequenceTests(unittest.TestCase):
    def test_the_same_seed_gives_the_same_values_and_another_seed_another(self) -> None:
        first = [Sequence(7).random() for _ in range(3)]
        again = [Sequence(7).random() for _ in range(3)]
        self.assertEqual(first, again)
        seq_a, seq_b = Sequence(7), Sequence(8)
        self.assertNotEqual([seq_a.random() for _ in range(5)], [seq_b.random() for _ in range(5)])

    def test_the_values_stay_in_their_ranges(self) -> None:
        seq = Sequence(20260308)
        floats = [seq.random() for _ in range(2000)]
        self.assertTrue(all(0.0 <= value < 1.0 for value in floats))
        self.assertGreater(len({round(value, 6) for value in floats}), 1900)
        ints = [seq.randint(3, 6) for _ in range(500)]
        self.assertEqual({3, 4, 5, 6}, set(ints))
        self.assertEqual({"a", "b", "c"}, {seq.choice(["a", "b", "c"]) for _ in range(200)})


if __name__ == "__main__":
    unittest.main()
