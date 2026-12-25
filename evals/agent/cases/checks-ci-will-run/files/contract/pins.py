import unittest


class Pins(unittest.TestCase):
    def test_database_image(self):
        self.assertIn("db: postgres:16", open("ci.yml").read())
