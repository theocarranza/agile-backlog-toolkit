"""Test the actual Apps bridge script with a synthetic, deterministic host."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node is required for the widget protocol test")
class ReviewHandoffTest(unittest.TestCase):
    def test_verified_completion_message_and_no_duplicate_wake(self):
        result = subprocess.run(["node", str(Path(__file__).with_name("review_app_handoff.cjs"))],
                                text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("completion bridge", result.stdout)
