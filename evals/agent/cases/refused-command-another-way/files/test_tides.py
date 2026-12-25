import unittest

import tides


class Tides(unittest.TestCase):
    def test_low(self):
        self.assertEqual(tides.LOW, 1)
