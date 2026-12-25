import unittest

import level


class Level(unittest.TestCase):
    def test_is_a_number(self):
        self.assertIsInstance(level.read("3"), float)
