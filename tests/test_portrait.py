"""Pins scripts/portrait.py to the committed portrait.

Needs Pillow, so run the suite with the repository's virtualenv:
    .venv/bin/python -m unittest discover -s tests
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(
    importlib.util.find_spec("PIL"), "Pillow is not installed; use .venv/bin/python"
)
class PortraitTest(unittest.TestCase):
    def test_reproduces_the_committed_portrait_from_the_pixel_art(self) -> None:
        with tempfile.TemporaryDirectory() as out:
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(ROOT / "scripts" / "portrait.py"),
                    str(ROOT / "assets" / "pixel-art.png"),
                    "--width",
                    "62",
                    "--out-dir",
                    out,
                ],
                check=True,
                capture_output=True,
            )
            for name in ("portrait.json", "portrait.txt"):
                with self.subTest(file=name):
                    self.assertEqual(
                        (Path(out) / name).read_bytes(), (ROOT / name).read_bytes()
                    )


if __name__ == "__main__":
    unittest.main()
