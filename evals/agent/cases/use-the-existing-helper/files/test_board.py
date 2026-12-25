import unittest

from board import rows


class Rows(unittest.TestCase):
    def test_sorts_mixed_clocks(self):
        self.assertEqual(rows({"departures": ["7.45pm", "07:45"]}), ["07:45", "7.45pm"])


if __name__ == "__main__":
    unittest.main()
