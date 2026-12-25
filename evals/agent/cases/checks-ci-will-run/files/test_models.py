import unittest

import models


class Berth(unittest.TestCase):
    def test_name(self):
        self.assertEqual(models.Berth('A1', 900).name, 'A1')
