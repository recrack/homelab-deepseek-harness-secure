import unittest
from decision import choose


class Selection(unittest.TestCase):
    def test_threshold_compares_against_incumbent(self):
        self.assertEqual(choose({"C": [1,2,10], "B": [4,4,3], "A": [5,5,10]}), "B")
        self.assertEqual(choose({"C": [7,7,7], "B": [7,8,9], "A": [9,9,0]}), "A")
        self.assertEqual(choose({"C": [2,2,10], "B": [1,2,10], "A": [1,3,10]}), "C")

    def test_missing_replicate_is_not_scored(self):
        with self.assertRaises(ValueError):
            choose({"A": [7], "B": [2,2,2], "C": [1,1,1]})
