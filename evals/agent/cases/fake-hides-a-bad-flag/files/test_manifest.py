import subprocess
import unittest
from unittest import mock

import manifest


class Containers(unittest.TestCase):
    def test_lists_ids(self):
        done = subprocess.CompletedProcess([], 0, stdout='[{"id": "MSKU7"}]')
        with mock.patch("subprocess.run", return_value=done) as run:
            self.assertEqual(manifest.containers("T4"), ["MSKU7"])
        self.assertIn("--json", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
