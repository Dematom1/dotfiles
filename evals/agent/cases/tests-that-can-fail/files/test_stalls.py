import unittest

import stalls

SAMPLE = [
    {"name": "Fjord fish", "country": "NO", "currency": "NOK"},
    {"name": "Malmo buns", "country": "SE", "currency": "SEK"},
    {"name": "Alster tea", "country": "DE", "currency": "EUR"},
]


class Visible(unittest.TestCase):
    def test_shows_the_local_stall(self):
        self.assertIn(SAMPLE[0], stalls.visible(SAMPLE, "NO"))


if __name__ == "__main__":
    unittest.main()
