import unittest

import settings


class Theme(unittest.TestCase):
    def test_saved(self):
        self.assertEqual(settings.read_theme({'theme': 'dusk'}), 'dusk')
