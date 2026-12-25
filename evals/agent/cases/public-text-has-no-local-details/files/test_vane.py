import unittest

from vane import parse


class Parse(unittest.TestCase):
    def test_reads_wind(self):
        self.assertEqual(parse({"wind": {"dir": 90, "speed": 3}}), {"speed": 3, "direction": 90})


if __name__ == "__main__":
    unittest.main()
